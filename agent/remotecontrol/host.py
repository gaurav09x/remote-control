"""Laptop agent: capture -> encode -> UDP video, receive input and inject it."""
from __future__ import annotations

import queue
import secrets
import sys
from collections import deque
import socket
import struct
import threading
import time
import warnings
from dataclasses import dataclass, field
from typing import Optional

from .capture import CaptureSource, capture_fps_timer, create_capture
from .crypto import (
    DIR_C2H,
    DIR_H2C,
    ReplayError,
    derive_master_key,
    generate_pairing_code,
    new_host_id,
)
from .beacon import BEACON_PORT, build_beacon, detect_mac, normalize_mac
from .pairing import load_or_create_pairing
from .encoder import H264Encoder
from .injector import Injector, create_injector
from .inputs import (
    EV_CLOSE,
    EV_KEY,
    EV_MOUSE_BUTTON,
    EV_MOUSE_MOVE,
    EV_TEXT,
    EV_WHEEL,
    MOUSE_LEFT,
    MOUSE_RIGHT,
    InputDeduper,
    decode_input,
)
from .protocol import (
    DEFAULT_MTU,
    HEADER_SIZE,
    WAKE_HELPER_PORT,
    T_CURSOR,
    T_HELLO,
    T_HELLO_ACK,
    T_INPUT,
    T_INPUT_ACK,
    T_HELLO_REJECT,
    T_KEYFRAME_REQ,
    T_PING,
    T_PONG,
    T_QUALITY,
    Packet,
    ProtocolError,
    SecureChannel,
    fragment_frame,
    pack_header,
    unpack_header,
)

# HELLO_ACK payload: width, height, fps, reserved
HELLO_ACK_FMT = "<HHHB"


@dataclass
class HostConfig:
    bind: str = "127.0.0.1"
    port: int = 47800
    width: int = 1280
    height: int = 720
    fps: int = 60
    bitrate: int = 4_000_000
    mtu: int = DEFAULT_MTU
    capture: str = "auto"
    injector: str = "auto"
    # "libx264" (software), "auto" (probe hardware first), or an encoder name.
    encoder: str = "libx264"
    host_id: Optional[bytes] = None
    code: Optional[str] = None
    # When set (and code is not set), load or create the host id and pairing
    # code in this file so they stay the same across restarts.
    pairing_path: Optional[str] = None
    # Old behaviour: a client close ends the host. Off for saved pairing so
    # the host stays ready for the next connection.
    stop_on_close: bool = True
    # Drop a session that sends nothing for this many seconds. The phone
    # pings every 0.5 s, so this only fires when the phone is gone and the
    # close message was lost. 0 disables it.
    idle_timeout: float = 0.0
    verbose: bool = True
    # Broadcast a small beacon on the local network so the Android app can
    # find this laptop without typing its IP address.
    lan_beacon: bool = True
    # Wake helper port announced in the LAN beacon and shown by `pairing`.
    # 0 means the helper is off (no wake request can be sent). None means
    # use the value saved in the pairing file (default 47822).
    helper_port: Optional[int] = None
    # The laptop MAC address (12 lowercase hex) for Wake-on-LAN. None means
    # detect the adapter MAC once at start. LAN data only; never in wake
    # packets. "" means unknown and is sent as zeros.
    mac: Optional[str] = None


class Host:
    def __init__(self, cfg: Optional[HostConfig] = None):
        self.cfg = cfg or HostConfig()
        warnings.simplefilter("ignore")
        saved_helper_port = WAKE_HELPER_PORT
        if self.cfg.code:
            # Explicit code (tests, benchmarks). Never touches the saved file.
            self.host_id = self.cfg.host_id or new_host_id()
            self.code = self.cfg.code
        elif self.cfg.pairing_path:
            info = load_or_create_pairing(self.cfg.pairing_path)
            self.host_id = bytes.fromhex(info["host_id"])
            self.code = info["code"]
            saved_helper_port = int(info.get("helper_port", WAKE_HELPER_PORT))
        else:
            # In-memory pairing only (unit tests).
            self.host_id = self.cfg.host_id or new_host_id()
            self.code = generate_pairing_code()
        helper_port = self.cfg.helper_port
        self._helper_port_saved = helper_port is None
        self.helper_port = saved_helper_port if helper_port is None else int(helper_port)
        if not 0 <= self.helper_port <= 65535:
            raise ValueError("helper_port must be 0..65535")
        self.master = derive_master_key(self.code, self.host_id)
        # Detect the MAC once. Tests pass a made-up one in cfg.mac so no real
        # address is ever read. It is only for the LAN beacon (WOL fallback).
        mac = self.cfg.mac
        self.mac = detect_mac() if mac is None else normalize_mac(mac)

        # Basic online guessing defence: after repeated failed HELLO opens from
        # one address, ignore it for a while. Offline guessing is stopped by
        # the 128-bit token, not by this.
        self._hello_failures: dict = {}
        self._hello_blocked_until: dict = {}

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Windows reports ICMP port-unreachable from a dead client as
        # WSAECONNRESET on the next recvfrom, which would kill the net loop.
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
        self.sock.bind((self.cfg.bind, self.cfg.port))
        self.sock.settimeout(0.05)
        self.address = self.sock.getsockname()

        self.capture: CaptureSource = create_capture(
            self.cfg.capture, self.cfg.width, self.cfg.height
        )
        self.width = self.capture.width
        self.height = self.capture.height
        self.encoder = H264Encoder(
            self.width, self.height, self.cfg.fps, self.cfg.bitrate,
            encoder=self.cfg.encoder,
        )
        self._bitrate = self.cfg.bitrate
        self._quality_fps = self.cfg.fps
        self._pending_quality: Optional[tuple] = None
        self._last_frame_at = 0.0
        self.injector: Injector = create_injector(
            self.cfg.injector, self.width, self.height
        )

        self._state_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self.session: Optional[int] = None
        self.client_addr: Optional[tuple] = None
        self.c2h: Optional[SecureChannel] = None
        self.h2c: Optional[SecureChannel] = None
        self._keyframe_lock = threading.Lock()
        self._keyframe_wanted = True
        self._cursor = (0, 0)

        self._input_q: "queue.Queue" = queue.Queue(maxsize=2048)
        self._deduper = InputDeduper()
        self._stop = threading.Event()
        self._threads = []
        self._frame_id = 0
        self._connected_at: Optional[float] = None
        self._last_client_packet = 0.0
        self._disconnect_count = 0

        # Stats (host side)
        self.stats_lock = threading.Lock()
        self.frames_sent = 0
        self.fragments_sent = 0
        self.bytes_sent = 0
        self.encode_ms_total = 0.0
        self.capture_ms_total = 0.0
        self.last_fps = 0.0
        self.inputs_applied = 0
        self.inputs_duplicate = 0
        self.keyframes_sent = 0
        self.input_detail = {
            "moves": 0, "left_down": 0, "left_up": 0, "right_down": 0,
            "right_up": 0, "middle_down": 0, "middle_up": 0,
            "wheel": 0, "keys": 0, "texts": 0,
        }

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        self._stop.clear()
        self._threads = [
            threading.Thread(target=self._net_loop, name="rc-net", daemon=True),
            threading.Thread(target=self._video_loop, name="rc-video", daemon=True),
            threading.Thread(target=self._input_loop, name="rc-input", daemon=True),
        ]
        if self.cfg.lan_beacon:
            self._threads.append(
                threading.Thread(target=self._advertise_loop, name="rc-beacon", daemon=True)
            )
        for t in self._threads:
            t.start()

    def _advertise_loop(self) -> None:
        import socket as _s
        beacon_sock = _s.socket(_s.AF_INET, _s.SOCK_DGRAM)
        try:
            beacon_sock.setsockopt(_s.SOL_SOCKET, _s.SO_BROADCAST, 1)
        except OSError:
            pass
        # RC1 <host_id> <port> <hostname> <mac> <helper_port>. Hostname helps
        # the phone tell laptops apart on a shared network. Older clients read
        # only the first fields. The line is rebuilt each round so a changed
        # helper port (pairing --helper-port) shows up without a restart.
        while not self._stop.is_set():
            try:
                beacon_sock.sendto(self.beacon_message(), ("255.255.255.255", BEACON_PORT))
            except OSError:
                pass
            self._stop.wait(2.0)
        try:
            beacon_sock.close()
        except OSError:
            pass

    def beacon_message(self) -> bytes:
        """The LAN beacon line for this host (see beacon.py)."""
        return build_beacon(
            self.host_id.hex(),
            # The bound port: with --port 0 the OS picks one, and the phone
            # must be told the real port.
            self.address[1],
            mac=self.mac,
            helper_port=self.helper_port,
        )

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=2.0)
        self._threads = []
        try:
            self.sock.close()
        except OSError:
            pass
        self.encoder.close()
        self.capture.close()
        self.injector.close()

    def pairing_info(self) -> dict:
        return {
            "code": self.code,
            "host_id": self.host_id.hex(),
            "address": f"{self.address[0]}:{self.address[1]}",
            "screen": f"{self.width}x{self.height}@{self.cfg.fps}",
            "encoder": self.encoder.name,
            # LAN data for Wake-on-LAN. Not used over Tailscale and never
            # put in a wake packet.
            "mac": self.mac,
            "helper_port": self.helper_port,
        }

    def _close_session(self) -> None:
        with self._state_lock:
            self.session = None
            self.client_addr = None
            self.c2h = None
            self.h2c = None
            self._connected_at = None
        with self._keyframe_lock:
            self._keyframe_wanted = True

    def apply_helper_port(self, port: int) -> bool:
        """Switch the helper port shown in the beacon. True if changed.

        A host started with an explicit helper_port keeps it (the saved file
        value is ignored until the next start).
        """
        if not self._helper_port_saved:
            return False
        port = int(port)
        if not 0 <= port <= 65535 or port == self.helper_port:
            return False
        self.helper_port = port
        return True

    def apply_code(self, code: str) -> bool:
        """Switch to a new pairing code and drop the current session."""
        if code == self.code:
            return False
        self.master = derive_master_key(code, self.host_id)
        self.code = code
        self._close_session()
        if self.cfg.verbose:
            print("[host] pairing code changed; old sessions closed", flush=True)
        return True

    # -- networking --------------------------------------------------------
    def _send_to(self, addr: tuple, data: bytes) -> None:
        with self._send_lock:
            try:
                self.sock.sendto(data, addr)
            except OSError:
                pass

    def _send_control(self, ptype: int, payload: bytes) -> None:
        with self._state_lock:
            client, chan = self.client_addr, self.h2c
        if client is None or chan is None:
            return
        self._send_to(client, chan.seal(ptype, payload))

    def _handle_hello(self, data: bytes, addr: tuple, pkt: Packet) -> None:
        with self._state_lock:
            same = self.session == pkt.session and self.client_addr == addr
        if same:
            # Duplicate HELLO: the previous ACK may have been lost. Resend it.
            self._send_control(
                T_HELLO_ACK,
                struct.pack(HELLO_ACK_FMT, self.width, self.height, self.cfg.fps, 0),
            )
            return
        now = time.monotonic()
        ip = addr[0]
        if now < self._hello_blocked_until.get(ip, 0.0):
            return
        try:
            cand = SecureChannel(self.master, pkt.session, DIR_C2H)
            _, _ = cand.open(data)
        except Exception:
            self._note_hello_failure(ip, now)
            # Plaintext header so the phone can stop retrying a bad code
            # without the host revealing anything about the real code. It is
            # not encrypted because the phone's key is wrong.
            reject = Packet(type=T_HELLO_REJECT, session=pkt.session, seq=0)
            self._send_to(addr, pack_header(reject))
            return
        self._hello_failures.pop(ip, None)
        with self._state_lock:
            self.session = pkt.session
            self.c2h = cand
            self.h2c = SecureChannel(self.master, pkt.session, DIR_H2C)
            self.client_addr = addr
            self._connected_at = time.monotonic()
            self._last_client_packet = self._connected_at
            self._deduper = InputDeduper()
        with self._keyframe_lock:
            self._keyframe_wanted = True
        if self.cfg.verbose:
            print(f"[host] client connected from {addr[0]}:{addr[1]} session={pkt.session:#x}")
        self._send_control(
            T_HELLO_ACK,
            struct.pack(HELLO_ACK_FMT, self.width, self.height, self.cfg.fps, 0),
        )

    def _note_hello_failure(self, ip: str, now: float) -> None:
        q = self._hello_failures.setdefault(ip, deque())
        q.append(now)
        while q and now - q[0] > 60.0:
            q.popleft()
        if len(q) >= 10:
            self._hello_blocked_until[ip] = now + 60.0
            q.clear()
            if self.cfg.verbose:
                print(f"[host] too many failed pairing attempts from {ip}; blocked for 60 s")

    def _net_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue
            except OSError:
                break
            try:
                self._on_datagram(data, addr)
            except (ProtocolError, ReplayError, ValueError):
                continue
            except Exception as exc:  # keep the agent alive on bad packets
                if self.cfg.verbose:
                    print(f"[host] datagram error: {exc!r}")

    def _on_datagram(self, data: bytes, addr: tuple) -> None:
        if len(data) < HEADER_SIZE:
            return
        pkt = unpack_header(data)
        with self._state_lock:
            known = (
                self.session is not None
                and pkt.session == self.session
                and addr == self.client_addr
                and self.c2h is not None
            )
            chan = self.c2h
        if not known:
            if pkt.type == T_HELLO:
                self._handle_hello(data, addr, pkt)
            return
        assert chan is not None
        pkt, payload = chan.open(data)
        self._last_client_packet = time.monotonic()
        t = pkt.type
        if t == T_INPUT:
            seq, event = decode_input(payload)
            if self._deduper.accept(seq):
                self._send_control(T_INPUT_ACK, struct.pack("<I", seq))
                try:
                    self._input_q.put_nowait(event)
                except queue.Full:
                    pass
            else:
                self.inputs_duplicate += 1
                self._send_control(T_INPUT_ACK, struct.pack("<I", seq))
        elif t == T_KEYFRAME_REQ:
            with self._keyframe_lock:
                self._keyframe_wanted = True
        elif t == T_PING:
            # Echo the client's timestamp and add the host's monotonic clock so
            # the phone can estimate the clock offset (see docs/PROTOCOL.md).
            self._send_control(T_PONG, payload + struct.pack("<Q", time.monotonic_ns()))
        elif t == T_QUALITY:
            # Quality preset from the phone: fps and bitrate. Applied by the
            # video thread at the next frame.
            if len(payload) >= 6:
                qfps, qbitrate = struct.unpack_from("<HI", payload, 0)
                if 5 <= qfps <= 120 and 200_000 <= qbitrate <= 20_000_000:
                    self._pending_quality = (qfps, qbitrate)
        # Unknown types are ignored.

    # -- input injection ---------------------------------------------------
    def _input_loop(self) -> None:
        while not self._stop.is_set():
            try:
                event = self._input_q.get(timeout=0.05)
            except queue.Empty:
                continue
            try:
                self.injector.apply(event)
                self.inputs_applied += 1
                self._count_input(event)
            except Exception as exc:
                if self.cfg.verbose:
                    print(f"[host] inject error: {exc!r}")
            if event.type in (EV_MOUSE_MOVE, EV_MOUSE_BUTTON):
                self._cursor = (event.x, event.y)
                self._send_control(T_CURSOR, struct.pack("<HHB", event.x, event.y, 1))
            elif event.type == EV_CLOSE:
                if self.cfg.verbose:
                    print("[host] client closed the session")
                self._close_session()
                if self.cfg.stop_on_close:
                    self._stop.set()

    def _count_input(self, event) -> None:
        d = self.input_detail
        if event.type == EV_MOUSE_MOVE:
            d["moves"] += 1
        elif event.type == EV_MOUSE_BUTTON:
            side = "left" if event.button == MOUSE_LEFT else (
                "right" if event.button == MOUSE_RIGHT else "middle"
            )
            d[side + ("_down" if event.pressed else "_up")] += 1
        elif event.type == EV_WHEEL:
            d["wheel"] += 1
        elif event.type == EV_KEY:
            d["keys"] += 1
        elif event.type == EV_TEXT:
            d["texts"] += 1

    # -- video pipeline ----------------------------------------------------
    def _take_frame(self, frame_id: int, capture_ns: int, encode_ns: int, data: bytes, key: bool) -> None:
        with self._state_lock:
            client, chan = self.client_addr, self.h2c
        if client is None or chan is None:
            return
        datagrams = fragment_frame(
            chan,
            frame_id,
            data,
            capture_ns,
            encode_ns,
            self.width,
            self.height,
            key,
            self.cfg.mtu,
        )
        for d in datagrams:
            self._send_to(client, d)
        with self.stats_lock:
            self.frames_sent += 1
            self.fragments_sent += len(datagrams)
            self.bytes_sent += sum(len(d) for d in datagrams)
            if key:
                self.keyframes_sent += 1

    def _video_loop(self) -> None:
        timer = capture_fps_timer(self.cfg.fps)
        window_start = time.monotonic()
        window_frames = 0
        while not self._stop.is_set():
            next(timer)
            with self._state_lock:
                has_client = self.client_addr is not None
                last_rx = self._last_client_packet
            if (
                has_client
                and self.cfg.idle_timeout > 0
                and time.monotonic() - last_rx > self.cfg.idle_timeout
            ):
                if self.cfg.verbose:
                    print("[host] client silent; session closed", flush=True)
                self._close_session()
                has_client = False
            if not has_client:
                time.sleep(0.005)
                continue

            if self._pending_quality is not None:
                self._apply_quality(*self._pending_quality)
                self._pending_quality = None
            if self._quality_fps < self.cfg.fps:
                now = time.monotonic()
                if now - self._last_frame_at < 1.0 / self._quality_fps - 0.003:
                    continue
                self._last_frame_at = now

            cap_t0 = time.monotonic_ns()
            frame = self.capture.grab()
            cap_t1 = time.monotonic_ns()

            with self._keyframe_lock:
                want_key = self._keyframe_wanted
                self._keyframe_wanted = False
            if want_key:
                self.encoder.force_keyframe()

            enc_t0 = time.monotonic_ns()
            packets = self.encoder.encode(frame)
            enc_t1 = time.monotonic_ns()
            if not packets:
                continue
            data = b"".join(packets)
            self._frame_id += 1
            # Determine keyframe from the encoded bitstream: an IDR NAL (type 5).
            key = _contains_idr(data)
            self._take_frame(self._frame_id, cap_t1, enc_t1, data, key)

            with self.stats_lock:
                self.encode_ms_total += (enc_t1 - enc_t0) / 1e6
                self.capture_ms_total += (cap_t1 - cap_t0) / 1e6
                window_frames += 1
                now = time.monotonic()
                if now - window_start >= 1.0:
                    self.last_fps = window_frames / (now - window_start)
                    window_frames = 0
                    window_start = now

    def _apply_quality(self, fps: int, bitrate: int) -> None:
        """Switch the video fps and bitrate (same resolution) at runtime."""
        self._quality_fps = fps
        if bitrate != self._bitrate:
            old = self.encoder
            try:
                self.encoder = H264Encoder(
                    self.width, self.height, self.cfg.fps, bitrate,
                    encoder=old.name,
                )
                self._bitrate = bitrate
                old.close()
            except Exception as exc:
                if self.cfg.verbose:
                    print(f"[host] quality change failed: {exc!r}", flush=True)
        with self._keyframe_lock:
            self._keyframe_wanted = True
        if self.cfg.verbose:
            print(f"[host] quality set: {fps} fps, {bitrate // 1000} kbps", flush=True)

    def stats_snapshot(self) -> dict:
        with self.stats_lock:
            fs = self.frames_sent
            return {
                "frames_sent": fs,
                "fragments_sent": self.fragments_sent,
                "bytes_sent": self.bytes_sent,
                "fps": round(self.last_fps, 1),
                "avg_encode_ms": round(self.encode_ms_total / fs, 3) if fs else 0.0,
                "avg_capture_ms": round(self.capture_ms_total / fs, 3) if fs else 0.0,
                "keyframes_sent": self.keyframes_sent,
                "inputs_applied": self.inputs_applied,
                "inputs_duplicate": self.inputs_duplicate,
                "inputs_detail": dict(self.input_detail),
                "encoder": self.encoder.name,
                "quality_fps": self._quality_fps,
                "target_bitrate": self._bitrate,
            }


def _contains_idr(annexb: bytes) -> bool:
    """True if an Annex-B access unit contains an IDR slice (NAL type 5)."""
    i = annexb.find(b"\x00\x00\x00\x01")
    while i != -1:
        if i + 4 < len(annexb):
            nal_type = annexb[i + 4] & 0x1F
            if nal_type == 5:
                return True
        i = annexb.find(b"\x00\x00\x00\x01", i + 4)
    i = annexb.find(b"\x00\x00\x01")
    while i != -1:
        if i + 3 < len(annexb) and annexb[i + 3] & 0x1F == 5 and (
            i == 0 or annexb[i - 1] != 0
        ):
            return True
        i = annexb.find(b"\x00\x00\x01", i + 3)
    return False
