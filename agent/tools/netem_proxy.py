"""UDP network emulator: add delay, jitter, loss and reordering to a session.

    python tools/netem_proxy.py --listen-port 47830 --host 127.0.0.1 --host-port 47800 \
        --delay-ms 20 --jitter-ms 5 --loss 0.001 --duration 10

The phone/client connects to the proxy port instead of the host port. The proxy
forwards every datagram in both directions. It decides the direction from the
source address: datagrams from the host go to the learned client address, all
others go to the host. Non-JSON UDP payloads only; the relay is not used here.

Delay is one way, so a 20 ms delay gives about 40 ms extra round trip. Jitter
is uniform in [-jitter, +jitter] and clamped at 0. Loss is per datagram. Jitter
naturally reorders packets; the proxy also counts reordering.
"""
from __future__ import annotations

import argparse
import heapq
import json
import random
import socket
import threading
import time
from typing import Optional


class NetemProxy:
    def __init__(
        self,
        host_addr: tuple[str, int],
        listen: tuple[str, int] = ("127.0.0.1", 0),
        delay_ms: float = 0.0,
        jitter_ms: float = 0.0,
        loss: float = 0.0,
        seed: int = 1,
        duration_s: Optional[float] = None,
    ) -> None:
        self.host_addr = (host_addr[0], int(host_addr[1]))
        self.delay_ns = int(delay_ms * 1e6)
        self.jitter_ns = int(jitter_ms * 1e6)
        self.loss = max(0.0, min(1.0, loss))
        self.rng = random.Random(seed)
        self.duration_s = duration_s
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(listen)
        self.sock.settimeout(0.002)
        self.listen_addr = self.sock.getsockname()
        self.client_addr: Optional[tuple[str, int]] = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._seq = 0
        self._last_delivered = {"up": -1, "down": -1}
        self.stats = {
            "received": 0,
            "forwarded": 0,
            "dropped": 0,
            "reordered": 0,
            "queue_max": 0,
        }

    def start(self) -> "NetemProxy":
        self._thread.start()
        return self

    def stop(self) -> dict:
        self._stop.set()
        self._thread.join(timeout=2)
        try:
            self.sock.close()
        except OSError:
            pass
        return dict(self.stats)

    def _next_delivery(self, now: int) -> int:
        extra = self.rng.randint(-self.jitter_ns, self.jitter_ns) if self.jitter_ns else 0
        return now + max(0, self.delay_ns + extra)

    def _loop(self) -> None:
        start = time.monotonic_ns()
        heap: list[tuple[int, int, str, bytes, tuple]] = []
        while not self._stop.is_set():
            if self.duration_s is not None and time.monotonic() - start / 1e9 >= self.duration_s:
                break
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                data = None
            except OSError:
                break
            now = time.monotonic_ns()
            if data is not None:
                self.stats["received"] += 1
                if addr == self.host_addr:
                    direction = "down"
                    dst = self.client_addr
                else:
                    direction = "up"
                    self.client_addr = addr
                    dst = self.host_addr
                if dst is None:
                    # Host spoke before any client: drop, there is nowhere to send.
                    self.stats["dropped"] += 1
                elif self.loss > 0.0 and self.rng.random() < self.loss:
                    self.stats["dropped"] += 1
                else:
                    self._seq += 1
                    heapq.heappush(
                        heap,
                        (self._next_delivery(now), self._seq, direction, data, dst),
                    )
            # Deliver everything that is due, in due-time order.
            now = time.monotonic_ns()
            while heap and heap[0][0] <= now:
                _, seq, direction, payload, dst = heapq.heappop(heap)
                if seq < self._last_delivered[direction]:
                    self.stats["reordered"] += 1
                self._last_delivered[direction] = seq
                try:
                    self.sock.sendto(payload, dst)
                    self.stats["forwarded"] += 1
                except OSError:
                    pass
            self.stats["queue_max"] = max(self.stats["queue_max"], len(heap))
        # Flush whatever is still queued.
        while heap:
            _, seq, direction, payload, dst = heapq.heappop(heap)
            if seq < self._last_delivered[direction]:
                self.stats["reordered"] += 1
            self._last_delivered[direction] = seq
            try:
                self.sock.sendto(payload, dst)
                self.stats["forwarded"] += 1
            except OSError:
                pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="UDP network emulator (delay, jitter, loss)")
    ap.add_argument("--listen", default="127.0.0.1")
    ap.add_argument("--listen-port", type=int, default=47830)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--host-port", type=int, default=47800)
    ap.add_argument("--delay-ms", type=float, default=0.0, help="one-way delay")
    ap.add_argument("--jitter-ms", type=float, default=0.0, help="uniform +/- jitter")
    ap.add_argument("--loss", type=float, default=0.0, help="drop probability per datagram")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--duration", type=float, default=0.0, help="seconds; 0 = until Ctrl+C")
    args = ap.parse_args(argv)

    proxy = NetemProxy(
        (args.host, args.host_port),
        listen=(args.listen, args.listen_port),
        delay_ms=args.delay_ms,
        jitter_ms=args.jitter_ms,
        loss=args.loss,
        seed=args.seed,
        duration_s=args.duration if args.duration > 0 else None,
    )
    proxy.start()
    print("NETEM listening on %s:%d -> %s:%d delay=%.1fms jitter=+-%.1fms loss=%.3f"
          % (proxy.listen_addr[0], proxy.listen_addr[1], args.host, args.host_port,
             args.delay_ms, args.jitter_ms, args.loss), flush=True)
    try:
        while proxy._thread.is_alive():
            time.sleep(1.0)
            print("NETEM", json.dumps(proxy.stats), flush=True)
    except KeyboardInterrupt:
        pass
    print("NETEM_FINAL", json.dumps(proxy.stop()), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
