"""Phone-side session logic, usable by tests and the bench.

The Android app implements the same protocol natively (see android/). This
module is the reference client: it measures latency and sends input.
"""
from __future__ import annotations

import hmac
import secrets
import socket
import struct
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from .adaptive import QUALITY_STEPS, AdaptiveBitrate
from .crypto import (
    DIR_C2H,
    DIR_H2C,
    derive_master_key,
    derive_relay_key,
    relay_room_auth,
)
from .encoder import H264Decoder
from .inputs import InputEvent, encode_input
from .net import open_udp, resolve_host
from .protocol import (
    AUDIO_BITRATE_DEFAULT_KBPS,
    AUDIO_REASON_OK,
    CAP_AUDIO,
    CAP_CAPTURE_SIZE,
    CAP_CODEC_SWITCH,
    CAP_FEC,
    CAP_FEEDBACK,
    CAP_REJECT_REASON,
    CODEC_H264,
    CODEC_HEVC,
    CODEC_SWITCH_OK,
    DEFAULT_MTU,
    HEADER_SIZE,
    REJECT_APPROVAL,
    T_AUDIO,
    T_AUDIO_CONFIG,
    T_AUDIO_STATE,
    T_CAPTURE_SIZE,
    T_CAPTURE_SIZE_RESULT,
    T_CLIPBOARD_ACK,
    T_CLIPBOARD_DATA,
    T_CLIPBOARD_GET,
    T_CLIPBOARD_SET,
    T_CODEC_REQ,
    T_CODEC_STATE,
    T_CURSOR,
    T_HELLO,
    T_HELLO_ACK,
    T_HELLO_REJECT,
    T_IDLE,
    T_INPUT,
    T_INPUT_ACK,
    T_KEYFRAME_REQ,
    T_MONITORS,
    T_MONITORS_RESULT,
    T_PING,
    T_PONG,
    T_POWER,
    T_POWER_RESULT,
    T_QUALITY,
    T_ROTATE_CODE,
    T_ROTATE_CODE_RESULT,
    T_STATS,
    T_VIDEO,
    FrameReassembler,
    ProtocolError,
    SecureChannel,
    encode_clipboard_text,
    pack_audio_config,
    pack_audio_state,
    pack_capture_size,
    pack_codec_req,
    pack_hello,
    pack_idle,
    pack_power,
    pack_stats,
    parse_reject_reason,
    pick_codec,
    unpack_audio,
    unpack_audio_state,
    unpack_capture_size_result,
    unpack_clipboard_ack,
    unpack_clipboard_data,
    unpack_codec_state,
    unpack_header,
    unpack_hello_ack,
    unpack_monitors_result,
    unpack_power_result,
)
from .relay import encode_control, parse_control
from .stats import SessionStats

# Capabilities the reference phone advertises in HELLO.
# CAP_FEC: the phone can rebuild one lost video fragment from the host's
# repeat and parity datagrams (#135).
CLIENT_CAPS_FLAGS = (
    CAP_FEEDBACK | CAP_REJECT_REASON | CAP_AUDIO | CAP_FEC | CAP_CAPTURE_SIZE
    | CAP_CODEC_SWITCH
)
# The Python phone can decode HEVC too. Phones that cannot (Android today)
# send H.264 only and the host keeps H.264 for them.
CLIENT_CODECS = (CODEC_H264, CODEC_HEVC)

INPUT_RESEND_MS = 30.0
INPUT_MAX_ATTEMPTS = 6

# Clipboard retry (#127): one send plus one retry.
CLIPBOARD_RETRY_MIN_MS = 300.0


def clipboard_retry_ms(ping_ms: float) -> float:
    """Wait at least 300 ms, and at least one ping RTT when known (#127)."""
    if ping_ms and ping_ms > 0.0:
        return max(CLIPBOARD_RETRY_MIN_MS, float(ping_ms))
    return CLIPBOARD_RETRY_MIN_MS


@dataclass
class _PendingInput:
    payload: bytes
    first_sent_ns: int
    last_sent_ns: int
    attempts: int = 1


@dataclass
class _PendingClipboard:
    ptype: int
    payload: bytes
    sent_ns: int


@dataclass
class ClientInfo:
    width: int = 0
    height: int = 0
    fps: int = 0
    handshake_ms: float = 0.0


class PhoneClient:
    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        code: str = "",
        host_id_hex: str = "",
        mtu: int = DEFAULT_MTU,
        bind: str = "0.0.0.0",
        decode: bool = True,
        relay_addr: Optional[tuple] = None,
        room: Optional[str] = None,
        direct_timeout_s: float = 1.5,
        idle_after_s: float = 0.0,
        adaptive: bool = False,
        phone_id_hex: str = "",
        approval_timeout_s: float = 65.0,
    ):
        # Direct target (host:port) if given; with a relay room the host's
        # public address can also come from the relay.
        self.direct_addr: Optional[tuple] = None
        if host is not None and port is not None:
            self.direct_addr = resolve_host(host, int(port))
        self.host_addr: Optional[tuple] = self.direct_addr
        self.relay_addr: Optional[tuple] = None
        if relay_addr is not None:
            self.relay_addr = resolve_host(str(relay_addr[0]), int(relay_addr[1]))
        self.room = room
        self.direct_timeout_s = direct_timeout_s
        self.relay_host_addr: Optional[tuple] = None
        # "direct" or "relay" for the current session.
        self.path: Optional[str] = None
        self.code = code
        self.host_id = bytes.fromhex(host_id_hex)
        # Pairing approval (#58): the 8-byte id this phone sends in HELLO.
        # Empty sends the old HELLO with no id, so the host lets it in.
        self.phone_id = bytes.fromhex(phone_id_hex) if phone_id_hex else b""
        self.approval_timeout_s = approval_timeout_s
        self.approval_pending = False
        self.mtu = mtu
        # Idle-aware streaming: after this many seconds without input the
        # client sends T_IDLE(1); the next input sends T_IDLE(0). 0 = off.
        self.idle_after_s = idle_after_s
        self.idle = False
        self.idle_sent = 0
        self._last_input_ns = time.monotonic_ns()
        # Adaptive bitrate: step down on loss or high RTT, up on recovery.
        self.adaptive: Optional[AdaptiveBitrate] = None
        if adaptive:
            self.adaptive = AdaptiveBitrate(start_step=len(QUALITY_STEPS) - 1)
        self._adapt_received = 0
        self._adapt_lost = 0
        self.master = derive_master_key(code, self.host_id)

        self.sock = open_udp(bind, 0, buffers=True)
        self.sock.settimeout(0.02)

        self.session = secrets.randbits(32) or 1
        self.c2h = SecureChannel(self.master, self.session, DIR_C2H)
        self.h2c = SecureChannel(self.master, self.session, DIR_H2C)
        self.info = ClientInfo()
        self.connected = False
        self.caps = None  # negotiated capabilities from HELLO_ACK
        self.rejected = False
        self.reject_reason = None
        self.reassembler = FrameReassembler()
        self.decoder: Optional[H264Decoder] = H264Decoder() if decode else None

        self.stats = SessionStats()
        self.pending_input: Dict[int, _PendingInput] = {}
        self._acked: set = set()
        self._input_seq = 0
        self._last_frame_id = -1
        self.keyframe_requests = 0
        self.decode_errors = 0
        self.input_lost = 0
        self.pongs = 0
        self.cursor_updates = 0
        self.clipboard_replies: List[tuple] = []
        self.clipboard_acks: List[int] = []
        self.pending_clipboard: Dict[int, _PendingClipboard] = {}
        self.last_pong_rtt_ms = 0.0
        # Feedback to the host (T_STATS) once per feedback_period_s.
        self.feedback_period_s = 0.25
        self.feedback_sent = 0
        self.requested_bitrate = 0
        self._fb_last_ns = 0
        self._fb_frames = 0
        self._fb_lost = 0
        self._fb_jitter_us_sum = 0
        self._fb_jitter_n = 0
        self._fb_decode_us_sum = 0
        self._fb_decode_n = 0
        self._last_net_us = None
        self.latest_frame = None
        self.rotated_code = None
        # Power action replies (#50): [(action, status), ...].
        self.power_results: List[tuple] = []
        # Monitor list (#64): (current, [(width, height, primary), ...]).
        self.monitors = None
        # Capture size reply (#259): (width, height, status).
        self.capture_size = None
        # Audio (#137): state reply and the last AUDIO payload.
        self.audio_state = None
        self.audio_packets = 0
        self.audio_bytes = 0
        self.last_audio = None
        self._run_start = 0.0
        self._run_frames = 0

    # -- handshake ---------------------------------------------------------
    def _open_hello_ack(self, data: bytes, t0: int) -> bool:
        try:
            pkt, payload = self.h2c.open(data)
        except Exception:
            return False
        if pkt.type != T_HELLO_ACK or len(payload) < 7:
            return False
        w, h, fps, caps = unpack_hello_ack(payload)
        self.caps = caps
        chosen = pick_codec(caps)
        self.video_codec = chosen
        if self.decoder is not None and self.decoder.codec_name != (
            "hevc" if chosen == CODEC_HEVC else "h264"
        ):
            self.decoder.close()
            self.decoder = H264Decoder(codec="hevc" if chosen == CODEC_HEVC else "h264")
        self.info = ClientInfo(
            width=w, height=h, fps=fps,
            handshake_ms=(time.monotonic_ns() - t0) / 1e6,
        )
        self.connected = True
        self._last_input_ns = time.monotonic_ns()
        return True

    def _join_relay(self, deadline: float) -> None:
        """Ask the relay for the host's public address (room rendezvous)."""
        assert self.relay_addr is not None and self.room
        auth = relay_room_auth(derive_relay_key(self.master), self.room)
        join = encode_control({"t": "join", "room": self.room, "auth": auth})
        next_send = 0.0
        while time.monotonic() < deadline and self.relay_host_addr is None:
            now = time.monotonic()
            if now >= next_send:
                try:
                    self.sock.sendto(join, self.relay_addr)
                except OSError:
                    return
                next_send = now + 0.15
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                continue
            if addr != self.relay_addr:
                continue
            msg = parse_control(data)
            if not msg:
                continue
            if msg.get("t") == "peer" and "host" in msg:
                if not hmac.compare_digest(str(msg.get("auth", "")), auth):
                    continue
                try:
                    self.relay_host_addr = (str(msg["host"][0]), int(msg["host"][1]))
                except (TypeError, ValueError, IndexError, KeyError):
                    return
            elif msg.get("t") == "error":
                return

    def _hello_on_path(self, hello: bytes, target: tuple, t0: int,
                       until: float, approve_until: float = 0.0) -> bool:
        """Send HELLO to one target until HELLO_ACK or the time runs out."""
        next_send = 0.0
        while True:
            now = time.monotonic()
            # While the laptop asks its user (#58), keep waiting.
            end = approve_until if self.approval_pending else until
            if now >= max(until, end):
                return False
            if now >= next_send:
                try:
                    self.sock.sendto(hello, target)
                except OSError:
                    return False
                next_send = now + 0.15
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                return False
            if addr != target:
                continue
            if len(data) >= HEADER_SIZE:
                plain = unpack_header(data)
                if plain.type == T_HELLO_REJECT and plain.session == self.session:
                    reason = parse_reject_reason(data)
                    self.reject_reason = reason
                    if reason == REJECT_APPROVAL and time.monotonic() < approve_until:
                        # New phone (#58): the laptop asks its user. Keep
                        # sending HELLO until the user answers.
                        self.approval_pending = True
                        continue
                    self.rejected = True
                    return False
            if self._open_hello_ack(data, t0):
                return True

    def connect(self, timeout_s: float = 2.0) -> bool:
        """Handshake. Try a direct path first; fall back to the relay.

        With a relay room the phone joins the room to learn the host's public
        address, then sends HELLO directly (this also punches the NAT) for
        direct_timeout_s. If no HELLO_ACK arrives, it sends HELLO through the
        relay until the total timeout. self.path records the chosen path.
        """
        t0 = time.monotonic_ns()
        deadline = time.monotonic() + timeout_s
        approve_until = time.monotonic() + self.approval_timeout_s
        hello = self.c2h.seal(
            T_HELLO, pack_hello(CLIENT_CAPS_FLAGS, CLIENT_CODECS, self.phone_id)
        )
        if self.relay_addr is not None and self.room:
            self._join_relay(min(deadline, time.monotonic() + 1.0))
        direct = self.direct_addr or self.relay_host_addr
        if direct is not None:
            phase_end = deadline
            if self.relay_addr is not None:
                phase_end = min(deadline, time.monotonic() + self.direct_timeout_s)
            if self._hello_on_path(hello, direct, t0, phase_end, approve_until):
                self.host_addr = direct
                self.path = "direct"
                return True
            if self.rejected:
                return False
        if self.relay_addr is not None:
            if self._hello_on_path(hello, self.relay_addr, t0, deadline, approve_until):
                self.host_addr = self.relay_addr
                self.path = "relay"
                return True
        return False

    # -- input -------------------------------------------------------------
    def send_input(self, event: InputEvent) -> int:
        self._last_input_ns = time.monotonic_ns()
        if self.idle:
            # Input is back: tell the host to resume frames before the input.
            self.send_idle(False)
        self._input_seq += 1
        seq = self._input_seq
        payload = encode_input(seq, event)
        now = time.monotonic_ns()
        self.pending_input[seq] = _PendingInput(payload, now, now)
        if self.host_addr is not None:
            self.sock.sendto(self.c2h.seal(T_INPUT, payload), self.host_addr)
        return seq

    def send_idle(self, idle: bool) -> None:
        """Tell the host the phone has no input (idle) or has input again."""
        if self.host_addr is None:
            return
        self.sock.sendto(self.c2h.seal(T_IDLE, pack_idle(idle)), self.host_addr)
        if idle and not self.idle:
            self.idle_sent += 1
        self.idle = idle

    def _pump_input(self) -> None:
        now = time.monotonic_ns()
        resend_ns = int(INPUT_RESEND_MS * 1e6)
        for seq in list(self.pending_input):
            p = self.pending_input[seq]
            if now - p.last_sent_ns < resend_ns:
                continue
            if p.attempts >= INPUT_MAX_ATTEMPTS:
                del self.pending_input[seq]
                self.input_lost += 1
                continue
            p.attempts += 1
            p.last_sent_ns = now
            self.sock.sendto(self.c2h.seal(T_INPUT, p.payload), self.host_addr)

    def send_ping(self, nonce: int = 0) -> int:
        ts = time.monotonic_ns()
        if self.host_addr is not None:
            self.sock.sendto(self.c2h.seal(T_PING, struct.pack("<QQ", ts, nonce)), self.host_addr)
        return ts

    def set_quality(self, fps: int, bitrate: int) -> None:
        """Ask the host for a new video fps and bitrate (bits/s)."""
        self.requested_bitrate = int(bitrate)
        if self.adaptive is not None:
            for i, step in enumerate(QUALITY_STEPS):
                if step == (fps, bitrate):
                    self.adaptive.set_step(i)
                    break
        if self.host_addr is None:
            return
        payload = struct.pack("<HI", fps, bitrate)
        self.sock.sendto(self.c2h.seal(T_QUALITY, payload), self.host_addr)

    def request_rotate_code(self) -> None:
        """Ask the host to rotate the pairing code. The reply lands in
        ``rotated_code`` after ``poll()``."""
        self.rotated_code = None
        self.sock.sendto(self.c2h.seal(T_ROTATE_CODE, b""), self.host_addr)

    def send_power(self, action: int) -> None:
        """Ask the host to lock, sign out, sleep or restart. The answer lands
        in ``power_results`` after ``poll()``."""
        self.sock.sendto(self.c2h.seal(T_POWER, pack_power(action)), self.host_addr)

    def request_monitors(self) -> None:
        """Ask the host for its monitor list (T_MONITORS_RESULT reply)."""
        self.monitors = None
        self.sock.sendto(self.c2h.seal(T_MONITORS, b""), self.host_addr)

    def select_monitor(self, index: int) -> None:
        """Ask the host to share monitor `index`. The reply lands in
        ``monitors`` after ``poll()``."""
        self.monitors = None
        self.sock.sendto(self.c2h.seal(T_MONITORS, bytes([index & 0xFF])), self.host_addr)

    def send_audio_state(self, state: int, reason: int = AUDIO_REASON_OK) -> None:
        """Ask the host to turn audio on (1) or off (0)."""
        if self.host_addr is None:
            return
        self.sock.sendto(
            self.c2h.seal(T_AUDIO_STATE, pack_audio_state(state, reason)),
            self.host_addr,
        )

    def send_audio_config(
        self, bitrate_kbps: int = AUDIO_BITRATE_DEFAULT_KBPS, channels: int = 2
    ) -> None:
        """Set the audio bitrate (clamped to 16..128 kbps, stereo only)."""
        if self.host_addr is None:
            return
        self.sock.sendto(
            self.c2h.seal(T_AUDIO_CONFIG, pack_audio_config(bitrate_kbps, channels)),
            self.host_addr,
        )

    def request_capture_size(self, width: int, height: int) -> None:
        """Ask for a capture size; 0, 0 means native. Reply in capture_size."""
        self.capture_size = None
        self.sock.sendto(
            self.c2h.seal(T_CAPTURE_SIZE, pack_capture_size(width, height)), self.host_addr
        )

    def request_codec(self, codec: int) -> None:
        """Ask the host to switch the session codec (PR 4). Reply in codec_state."""
        self.codec_state = None
        self.sock.sendto(
            self.c2h.seal(T_CODEC_REQ, pack_codec_req(codec)), self.host_addr
        )

    def _send_clipboard(self, ptype: int, payload: bytes) -> None:
        if self.host_addr is None:
            return
        self.sock.sendto(self.c2h.seal(ptype, payload), self.host_addr)
        self.pending_clipboard[ptype] = _PendingClipboard(
            ptype, payload, time.monotonic_ns()
        )

    def send_clipboard(self, text: str) -> int:
        """Put text on the laptop clipboard. Returns bytes sent (<= 8192)."""
        payload = encode_clipboard_text(text)
        self._send_clipboard(T_CLIPBOARD_SET, payload)
        return len(payload)

    def request_clipboard(self) -> None:
        """Ask the host for the laptop clipboard text (T_CLIPBOARD_DATA reply)."""
        self._send_clipboard(T_CLIPBOARD_GET, b"")

    def _pump_clipboard(self) -> None:
        """Resend each waiting clipboard request once, then forget it (#127)."""
        if not self.pending_clipboard:
            return
        now = time.monotonic_ns()
        ping_ms = self.last_pong_rtt_ms if self.pongs > 0 else 0.0
        retry_ns = int(clipboard_retry_ms(ping_ms) * 1e6)
        for ptype in list(self.pending_clipboard):
            p = self.pending_clipboard[ptype]
            if now - p.sent_ns < retry_ns:
                continue
            del self.pending_clipboard[ptype]
            try:
                self.sock.sendto(self.c2h.seal(p.ptype, p.payload), self.host_addr)
            except OSError:
                pass

    # -- receive -----------------------------------------------------------
    def _request_keyframe(self) -> None:
        self.keyframe_requests += 1
        if self.host_addr is not None:
            self.sock.sendto(self.c2h.seal(T_KEYFRAME_REQ, b""), self.host_addr)

    def _on_video(self, pkt, payload: bytes, recv_ns: int) -> None:
        frame = self.reassembler.add(pkt, payload)
        if frame is None:
            return
        # Detect a gap: a frame was lost, so the decoder references are broken.
        if self._last_frame_id >= 0 and frame.frame_id > self._last_frame_id + 1:
            lost = frame.frame_id - self._last_frame_id - 1
            self.stats.frames_dropped += lost
            self._adapt_lost += lost
            self._fb_lost += lost
            if self.decoder is not None:
                self.decoder.mark_loss()
            if not frame.keyframe:
                self._request_keyframe()
        elif self._last_frame_id >= 0 and frame.frame_id <= self._last_frame_id:
            return
        self._last_frame_id = frame.frame_id
        self._adapt_received += 1
        self._fb_frames += 1
        # Jitter: how much the capture-to-receive time changes per frame.
        net_us = max(0, recv_ns - frame.capture_ns) // 1000
        if self._last_net_us is not None:
            self._fb_jitter_us_sum += abs(net_us - self._last_net_us)
            self._fb_jitter_n += 1
        self._last_net_us = net_us
        self.stats.net_ms.add((recv_ns - frame.capture_ns) / 1e6)
        self.stats.host_encode_ms.add((frame.encode_ns - frame.capture_ns) / 1e6)
        if frame.keyframe:
            self.stats.keyframes_received += 1

        if self.decoder is None:
            self.stats.e2e_ms.add((recv_ns - frame.capture_ns) / 1e6)
            self.stats.frames_received += 1
            return
        t0 = time.monotonic_ns()
        try:
            images = self.decoder.decode(frame.data)
        except Exception:
            self.decode_errors += 1
            self.decoder.mark_loss()
            self._request_keyframe()
            return
        t1 = time.monotonic_ns()
        self.stats.decode_ms.add((t1 - t0) / 1e6)
        self._fb_decode_us_sum += (t1 - t0) // 1000
        self._fb_decode_n += 1
        if not images:
            # Needs a keyframe (e.g. joined mid-stream).
            if not frame.keyframe:
                self._request_keyframe()
            return
        self.latest_frame = images[-1]
        self.stats.frames_received += 1
        self.stats.e2e_ms.add((t1 - frame.capture_ns) / 1e6)

    def poll(self, timeout_s: float = 0.01) -> None:
        """Receive and handle datagrams until the timeout expires."""
        self.sock.settimeout(timeout_s)
        deadline = time.monotonic() + timeout_s
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.sock.settimeout(remaining)
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                break
            except ConnectionResetError:
                continue
            except OSError:
                break
            recv_ns = time.monotonic_ns()
            if self.host_addr is None:
                continue
            if addr[0] != self.host_addr[0] or addr[1] != self.host_addr[1]:
                continue
            if len(data) < HEADER_SIZE:
                continue
            try:
                pkt = unpack_header(data)
                if pkt.session != self.session or pkt.type == T_HELLO_ACK:
                    continue
                pkt, payload = self.h2c.open(data)
            except Exception:
                continue
            t = pkt.type
            if t == T_VIDEO:
                self.stats.bytes_received += len(data)
                self._on_video(pkt, payload, recv_ns)
            elif t == T_INPUT_ACK and len(payload) >= 4:
                seq = struct.unpack_from("<I", payload, 0)[0]
                p = self.pending_input.pop(seq, None)
                if p is not None:
                    self._acked.add(seq)
                    self.stats.input_rtt_ms.add((recv_ns - p.first_sent_ns) / 1e6)
            elif t == T_PONG and len(payload) >= 16:
                sent_ns, _ = struct.unpack_from("<QQ", payload, 0)
                self.stats.input_rtt_ms.add((recv_ns - sent_ns) / 1e6)
                self.last_pong_rtt_ms = (recv_ns - sent_ns) / 1e6
                self.pongs += 1
            elif t == T_CURSOR:
                self.cursor_updates += 1
            elif t == T_ROTATE_CODE_RESULT:
                self.rotated_code = payload.decode("utf-8", "replace")
            elif t == T_POWER_RESULT:
                try:
                    self.power_results.append(unpack_power_result(payload))
                except ProtocolError:
                    pass
            elif t == T_MONITORS_RESULT:
                try:
                    self.monitors = unpack_monitors_result(payload)
                except ProtocolError:
                    pass
            elif t == T_CAPTURE_SIZE_RESULT:
                try:
                    self.capture_size = unpack_capture_size_result(payload)
                except ProtocolError:
                    pass
            elif t == T_CODEC_STATE:
                try:
                    self.codec_state = unpack_codec_state(payload)
                except ProtocolError:
                    pass
                else:
                    self._on_codec_state(*self.codec_state)
            elif t == T_AUDIO:
                self.stats.bytes_received += len(data)
                try:
                    self.last_audio = unpack_audio(payload)
                except ProtocolError:
                    pass
                else:
                    self.audio_packets += 1
                    self.audio_bytes += len(self.last_audio[3])
            elif t == T_AUDIO_STATE:
                try:
                    self.audio_state = unpack_audio_state(payload)
                except ProtocolError:
                    pass
            elif t == T_CLIPBOARD_ACK:
                try:
                    self.clipboard_acks.append(unpack_clipboard_ack(payload))
                    self.pending_clipboard.pop(T_CLIPBOARD_SET, None)
                except ProtocolError:
                    pass
            elif t == T_CLIPBOARD_DATA:
                try:
                    self.clipboard_replies.append(unpack_clipboard_data(payload))
                    self.pending_clipboard.pop(T_CLIPBOARD_GET, None)
                except ProtocolError:
                    pass
            elif t == T_STATS:
                pass
        self._pump_input()
        self._pump_clipboard()
        self._maybe_send_idle()
        self._maybe_adapt()
        self._maybe_send_feedback()

    def _on_codec_state(self, codec: int, status: int) -> None:
        """Rebuild the decoder after a codec switch (PR 4)."""
        if status != CODEC_SWITCH_OK or codec == self.video_codec:
            return
        self.video_codec = codec
        if self.decoder is not None:
            try:
                self.decoder.close()
            except Exception:
                pass
            self.decoder = H264Decoder(
                codec="hevc" if codec == CODEC_HEVC else "h264"
            )
            self._request_keyframe()

    def _maybe_send_idle(self) -> None:
        if self.idle_after_s <= 0 or self.idle or not self.connected:
            return
        if time.monotonic_ns() - self._last_input_ns >= int(self.idle_after_s * 1e9):
            self.send_idle(True)

    def _maybe_adapt(self) -> None:
        if self.adaptive is None or not self.connected:
            return
        new = self.adaptive.sample(
            time.monotonic(),
            self._adapt_received,
            self._adapt_lost,
            self.last_pong_rtt_ms if self.pongs > 0 else None,
        )
        self._adapt_received = 0
        self._adapt_lost = 0
        if new is not None:
            self.set_quality(*new)

    def _maybe_send_feedback(self) -> None:
        """Send T_STATS when the host agreed to CAP_FEEDBACK and a window passed."""
        if not self.connected or self.host_addr is None:
            return
        if self.caps is None or not (self.caps[0] & CAP_FEEDBACK):
            return
        now = time.monotonic_ns()
        if self._fb_last_ns and now - self._fb_last_ns < int(self.feedback_period_s * 1e9):
            return
        self._fb_last_ns = now
        self.send_feedback()

    def send_feedback(self) -> None:
        """Send one T_STATS packet with the counters of the current window."""
        if self.host_addr is None:
            return
        jitter_us = self._fb_jitter_us_sum // self._fb_jitter_n if self._fb_jitter_n else 0
        decode_us = self._fb_decode_us_sum // self._fb_decode_n if self._fb_decode_n else 0
        rtt_us = int(self.last_pong_rtt_ms * 1000)
        payload = pack_stats(
            self._fb_frames, self._fb_lost, jitter_us, decode_us,
            rtt_us, self.requested_bitrate,
        )
        self.sock.sendto(self.c2h.seal(T_STATS, payload), self.host_addr)
        self.feedback_sent += 1
        self._fb_frames = 0
        self._fb_lost = 0
        self._fb_jitter_us_sum = 0
        self._fb_jitter_n = 0
        self._fb_decode_us_sum = 0
        self._fb_decode_n = 0

    def run(
        self,
        duration_s: float,
        send_inputs: bool = True,
        input_every_s: float = 0.10,
        ping_every_s: float = 1.0,
        on_tick: Optional[Callable[[], None]] = None,
    ) -> SessionStats:
        if not self.connected:
            raise RuntimeError("not connected")
        start = time.monotonic()
        end = start + duration_s
        self._run_start = start
        next_input = start + 0.15
        next_ping = start + 0.1
        i = 0
        while True:
            now = time.monotonic()
            if now >= end:
                break
            self.poll(timeout_s=min(0.01, max(0.001, end - now)))
            now = time.monotonic()
            if send_inputs and now >= next_input:
                next_input += input_every_s
                i += 1
                x = (i * 4096) % 65535
                y = (i * 1024) % 65535
                self.send_input(InputEvent.mouse_move(x, y))
            if now >= next_ping:
                next_ping += ping_every_s
                self.send_ping(i)
            if on_tick:
                on_tick()
        elapsed = time.monotonic() - start
        self.stats.fps = self.stats.frames_received / elapsed if elapsed > 0 else 0.0
        return self.stats

    def close(self, send_close: bool = True) -> None:
        try:
            if self.connected and send_close:
                self.send_input(InputEvent.close())
        except OSError:
            pass
        if self.decoder is not None:
            self.decoder.close()
        try:
            self.sock.close()
        except OSError:
            pass
