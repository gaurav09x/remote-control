"""Shared test helpers."""
from __future__ import annotations

import socket
import threading
import time
from typing import Optional

from remotecontrol.host import Host, HostConfig
from remotecontrol.injector import RecordingInjector
from remotecontrol.protocol import HEADER_SIZE, T_VIDEO, unpack_header


class LossyProxy:
    """UDP proxy between one client and the host that can drop video datagrams.

    drop_video_fragments: set of (frame_id, frag_index) to drop.
    drop_fragment_index: if set, drop that frag_index for every 3rd frame.
    """

    def __init__(
        self,
        host_addr: tuple,
        drop_video_fragments: Optional[set] = None,
        drop_fragment_index: Optional[int] = None,
        drop_every_nth_frame: int = 0,
        max_drops: Optional[int] = None,
    ):
        self.host_addr = host_addr
        self.drop_video_fragments = drop_video_fragments or set()
        self.drop_fragment_index = drop_fragment_index
        self.drop_every_nth_frame = drop_every_nth_frame
        self.max_drops = max_drops
        self.client_addr: Optional[tuple] = None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.05)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self.dropped = 0
        self.forwarded = 0
        self._frame_ids = {}

    def start(self) -> "LossyProxy":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        try:
            self.sock.close()
        except OSError:
            pass

    def _should_drop(self, data: bytes) -> bool:
        if len(data) < HEADER_SIZE:
            return False
        if self.max_drops is not None and self.dropped >= self.max_drops:
            return False
        pkt = unpack_header(data)
        if pkt.type != T_VIDEO:
            return False
        if (pkt.frame_id, pkt.frag_index) in self.drop_video_fragments:
            return True
        if self.drop_fragment_index is not None:
            base = self._frame_ids.setdefault(pkt.frame_id, None)
            if base is None:
                # Frame ids start at 1; only drop on frames divisible by N.
                if self.drop_every_nth_frame and pkt.frame_id % self.drop_every_nth_frame == 0:
                    self._frame_ids[pkt.frame_id] = True
                else:
                    self._frame_ids[pkt.frame_id] = False
            if self._frame_ids[pkt.frame_id] and pkt.frag_index == self.drop_fragment_index:
                return True
        return False

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            if addr == self.host_addr:
                # Downlink: video. Apply the configured drop rule here.
                if self.client_addr is not None:
                    if self._should_drop(data):
                        self.dropped += 1
                        continue
                    self.forwarded += 1
                    self.sock.sendto(data, self.client_addr)
            else:
                # Uplink: input and control.
                self.client_addr = addr
                self.forwarded += 1
                self.sock.sendto(data, self.host_addr)


def make_host(port: int = 0, width: int = 640, height: int = 360, fps: int = 30):
    cfg = HostConfig(
        port=port,
        width=width,
        height=height,
        fps=fps,
        bitrate=2_000_000,
        capture="synthetic",
        injector="recording",
        verbose=False,
    )
    host = Host(cfg)
    host.injector = RecordingInjector()
    return host


def wait_until(predicate, timeout_s: float = 2.0, step_s: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(step_s)
    return predicate()
