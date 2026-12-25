"""Phone-side session logic, usable by tests and the bench.

The Android app implements the same protocol natively (see android/). This
module is the reference client: it measures latency and sends input.
"""
from __future__ import annotations

import secrets
import socket
import sys
import struct
import time
from dataclasses import dataclass, field
from typing import Callable, Dict,List, Optional

from .crypto import DIR_C2H, DIR_H2C, ReplayError, derive_master_key
from .encoder import H264Decoder
from .inputs import InputEvent, encode_input
from .protocol import (
    DEFAULT_MTU,
    HEADER_SIZE,
    T_CURSOR,
    T_HELLO,
    T_HELLO_ACK,
    T_INPUT,
    T_INPUT_ACK,
    T_KEYFRAME_REQ,
    T_PING,
    T_PONG,
    T_QUALITY,
    T_STATS,
    T_VIDEO,
    FrameReassembler,
    ProtocolError,
    SecureChannel,
    unpack_header,
)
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
        host: str,
        port: int,
        code: str,
        host_id_hex: str,
        mtu: int = DEFAULT_MTU,
        bind: str = "0.0.0.0",
        decode: bool = True,
    ):
        self.host_addr = (host, port)
        self.code = code
        self.host_id = bytes.fromhex(host_id_hex)
        self.mtu = mtu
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
        self.last_pong_rtt_ms = 0.0
        self.latest_frame = None
        self._run_start = 0.0
        self._run_frames = 0

    # -- handshake ---------------------------------------------------------
    def connect(self, timeout_s: float = 2.0) -> bool:
        t0 = time.monotonic_ns()
        deadline = time.monotonic() + timeout_s
        hello = self.c2h.seal(T_HELLO, b"\x01")
        next_send = 0.0
        while time.monotonic() < deadline:
            now = time.monotonic()
            if now >= next_send:
                self.sock.sendto(hello, self.host_addr)
                next_send = now + 0.15
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            if addr[0] != self.host_addr[0] or addr[1] != self.host_addr[1]:
                continue
            try:
                pkt, payload = self.h2c.open(data)
            except Exception:
                continue
            if pkt.type == T_HELLO_ACK and len(payload) >= 7:
                w, h, fps, _ = struct.unpack_from(HELLO_ACK_FMT, payload, 0)
                self.info = ClientInfo(
                    width=w, height=h, fps=fps,
                    handshake_ms=(time.monotonic_ns() - t0) / 1e6,
                )
                self.connected = True
                return True
        return False

    # -- input -------------------------------------------------------------
    def send_input(self, event: InputEvent) -> int:
        self._input_seq += 1
        seq = self._input_seq
        payload = encode_input(seq, event)
        now = time.monotonic_ns()
        self.pending_input[seq] = _PendingInput(payload, now, now)
        self.sock.sendto(self.c2h.seal(T_INPUT, payload), self.host_addr)
        return seq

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
        self.sock.sendto(self.c2h.seal(T_PING, struct.pack("<QQ", ts, nonce)), self.host_addr)
        return ts

    def set_quality(self, fps: int, bitrate: int) -> None:
        """Ask the host for a new video fps and bitrate (bits/s)."""
        payload = struct.pack("<HI", fps, bitrate)
        self.sock.sendto(self.c2h.seal(T_QUALITY, payload), self.host_addr)

    # -- receive -----------------------------------------------------------
    def _request_keyframe(self) -> None:
        self.keyframe_requests += 1
        self.sock.sendto(self.c2h.seal(T_KEYFRAME_REQ, b""), self.host_addr)

    def _on_video(self, pkt, payload: bytes, recv_ns: int) -> None:
        frame = self.reassembler.add(pkt, payload)
        if frame is None:
            return
        # Detect a gap: a frame was lost, so the decoder references are broken.
        if self._last_frame_id >= 0 and frame.frame_id > self._last_frame_id + 1:
            lost = frame.frame_id - self._last_frame_id - 1
            self.stats.frames_dropped += lost
            if not frame.keyframe:
                self._request_keyframe()
        elif self._last_frame_id >= 0 and frame.frame_id <= self._last_frame_id:
            return
        self._last_frame_id = frame.frame_id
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
            elif t == T_STATS:
                pass
        self._pump_input()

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
