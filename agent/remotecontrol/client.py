"""Phone-side session logic, usable by tests and the bench.

The Android app implements the same protocol natively (see android/). This
module is the reference client: it measures latency and sends input.
"""
from __future__ import annotations

import hmac
import secrets
import socket
import sys
import struct
import time
from dataclasses import dataclass, field
from typing import Callable, Dict,List, Optional

from .crypto import (
    DIR_C2H,
    DIR_H2C,
    ReplayError,
    derive_master_key,
    derive_relay_key,
    relay_room_auth,
)
from .encoder import H264Decoder
from .inputs import InputEvent, encode_input
from .adaptive import QUALITY_STEPS, AdaptiveBitrate
from .protocol import (
    DEFAULT_MTU,
    HEADER_SIZE,
    T_CLIPBOARD_DATA,
    T_CLIPBOARD_GET,
    T_CLIPBOARD_SET,
    T_CURSOR,
    T_HELLO,
    T_HELLO_ACK,
    T_IDLE,
    T_INPUT,
    T_INPUT_ACK,
    T_KEYFRAME_REQ,
    T_PING,
    T_PONG,
    T_QUALITY,
    T_POWER,
    T_POWER_RESULT,
    T_MONITORS,
    T_MONITORS_RESULT,
    T_ROTATE_CODE,
    T_ROTATE_CODE_RESULT,
    T_STATS,
    T_VIDEO,
    FrameReassembler,
    ProtocolError,
    SecureChannel,
    encode_clipboard_text,
    pack_idle,
    pack_power,
    unpack_clipboard_data,
    unpack_power_result,
    unpack_monitors_result,
    unpack_header,
)
from .relay import encode_control, parse_control
from .stats import SessionStats

HELLO_ACK_FMT = "<HHHB"

INPUT_RESEND_MS = 30.0
INPUT_MAX_ATTEMPTS = 6


@dataclass
class _PendingInput:
    payload: bytes
    first_sent_ns: int
    last_sent_ns: int
    attempts: int = 1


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
    ):
        # Direct target (host:port) if given; with a relay room the host's
        # public address can also come from the relay.
        self.direct_addr: Optional[tuple] = None
        if host is not None and port is not None:
            self.direct_addr = (host, int(port))
        self.host_addr: Optional[tuple] = self.direct_addr
        self.relay_addr: Optional[tuple] = None
        if relay_addr is not None:
            self.relay_addr = (str(relay_addr[0]), int(relay_addr[1]))
        self.room = room
        self.direct_timeout_s = direct_timeout_s
        self.relay_host_addr: Optional[tuple] = None
        # "direct" or "relay" for the current session.
        self.path: Optional[str] = None
        self.code = code
        self.host_id = bytes.fromhex(host_id_hex)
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

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if sys.platform == "win32" and hasattr(socket, "SIO_UDP_CONNRESET"):
            try:
                self.sock.ioctl(socket.SIO_UDP_CONNRESET, False)
            except OSError:
                pass
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
        except OSError:
            pass
        self.sock.bind((bind, 0))
        self.sock.settimeout(0.02)

        self.session = secrets.randbits(32) or 1
        self.c2h = SecureChannel(self.master, self.session, DIR_C2H)
        self.h2c = SecureChannel(self.master, self.session, DIR_H2C)
        self.info = ClientInfo()
        self.connected = False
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
        self.last_pong_rtt_ms = 0.0
        self.latest_frame = None
        self.rotated_code = None
        # Power action replies (#50): [(action, status), ...].
        self.power_results: List[tuple] = []
        # Monitor list (#64): (current, [(width, height, primary), ...]).
        self.monitors = None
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
        w, h, fps, _ = struct.unpack_from(HELLO_ACK_FMT, payload, 0)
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

    def _hello_on_path(self, hello: bytes, target: tuple, t0: int, until: float) -> bool:
        """Send HELLO to one target until HELLO_ACK or the time runs out."""
        next_send = 0.0
        while True:
            now = time.monotonic()
            if now >= until:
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
        hello = self.c2h.seal(T_HELLO, b"\x01")
        if self.relay_addr is not None and self.room:
            self._join_relay(min(deadline, time.monotonic() + 1.0))
        direct = self.direct_addr or self.relay_host_addr
        if direct is not None:
            phase_end = deadline
            if self.relay_addr is not None:
                phase_end = min(deadline, time.monotonic() + self.direct_timeout_s)
            if self._hello_on_path(hello, direct, t0, phase_end):
                self.host_addr = direct
                self.path = "direct"
                return True
        if self.relay_addr is not None:
            if self._hello_on_path(hello, self.relay_addr, t0, deadline):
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

    def send_clipboard(self, text: str) -> int:
        """Put text on the laptop clipboard. Returns bytes sent (<= 8192)."""
        payload = encode_clipboard_text(text)
        self.sock.sendto(self.c2h.seal(T_CLIPBOARD_SET, payload), self.host_addr)
        return len(payload)

    def request_clipboard(self) -> None:
        """Ask the host for the laptop clipboard text (T_CLIPBOARD_DATA reply)."""
        self.sock.sendto(self.c2h.seal(T_CLIPBOARD_GET, b""), self.host_addr)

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
            if not frame.keyframe:
                self._request_keyframe()
        elif self._last_frame_id >= 0 and frame.frame_id <= self._last_frame_id:
            return
        self._last_frame_id = frame.frame_id
        self._adapt_received += 1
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
            self._request_keyframe()
            return
        t1 = time.monotonic_ns()
        self.stats.decode_ms.add((t1 - t0) / 1e6)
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
            elif t == T_CLIPBOARD_DATA:
                try:
                    self.clipboard_replies.append(unpack_clipboard_data(payload))
                except ProtocolError:
                    pass
            elif t == T_STATS:
                pass
        self._pump_input()
        self._maybe_send_idle()
        self._maybe_adapt()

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
