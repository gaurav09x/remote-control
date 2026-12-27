"""Wake helper: a normal-user process on UDP 47822 that starts the host.

The phone sends a sealed T_WAKE packet (see docs/PROTOCOL.md). On a valid
request the helper checks the host lock. If the host is not running, it starts
the host with the same command as scripts/start_host.cmd. Then it sends
T_WAKE_ACK.

Security rules (docs/WAKE_PLAN.md, work item 2):
- Reject a T_WAKE whose unix_time_ns is more than 10 minutes from the helper
  wall clock.
- Nonce cache: 20 minutes, at most 8192 entries. A retry with the same sealed
  packet gets the cached ACK. A second different plaintext under the same
  nonce is never accepted.
- Wrong code, wrong host id, bad tag, old timestamp, blocked IP: silent drop,
  no reply.
- Rate limit: 10 failures in 60 s blocks that IP for 60 s (same as the host).
- Reuses pairing.json (same code and host id). A rotated code is picked up
  within about one second; the old code stops working at once.
- The saved helper_port is followed too: `pairing --helper-port N` moves a
  running helper to port N without a restart. Saved `0` (helper off) keeps
  the current socket; an explicit `--port` stays fixed.
"""
from __future__ import annotations

import socket
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from cryptography.exceptions import InvalidTag

from .crypto import DIR_C2H, DIR_H2C, derive_master_key
from .pairing import (
    acquire_instance_lock,
    default_pairing_path,
    load_or_create_pairing,
    read_pairing,
)
from .protocol import (
    HEADER_SIZE,
    T_WAKE,
    T_WAKE_ACK,
    WAKE_HELPER_PORT,
    WAKE_STATE_RUNNING,
    WAKE_STATE_STARTED,
    WAKE_STATE_STARTING,
    ProtocolError,
    WakeChannel,
    pack_wake_ack,
    unpack_header,
    unpack_wake,
)

# Time bound: reject a request that is more than this far from the helper clock.
WAKE_TIME_WINDOW_NS = 10 * 60 * 1_000_000_000
# Nonce cache: entries live 20 minutes, at most 8192 of them.
WAKE_NONCE_TTL_S = 20 * 60.0
WAKE_NONCE_MAX = 8192
# Same per-IP rate limit as the host.
WAKE_FAILURE_LIMIT = 10
WAKE_FAILURE_WINDOW_S = 60.0
WAKE_BLOCK_S = 60.0
# Bound the per-IP tables so spoofed source addresses cannot grow them forever.
WAKE_TRACK_MAX = 4096
# After a launch, give the host this long to take host.lock. A second wake in
# that gap gets WAKE_STATE_STARTING and does not launch a second host.
WAKE_START_GRACE_S = 15.0


class HostLock:
    """Checks if the host is running on this pairing, using the host lock file.

    The host holds an exclusive lock on host.lock while it runs. The helper
    tries the same lock: if it gets it, no host is running; it releases it
    at once so the host can start.
    """

    def __init__(self, pairing_path: Optional[Path] = None):
        p = Path(pairing_path) if pairing_path is not None else default_pairing_path()
        self.lock_path = p.with_name("host.lock")

    def is_running(self) -> bool:
        probe = acquire_instance_lock(self.lock_path)
        if probe is None:
            return True
        try:
            probe.close()
        except OSError:
            pass
        return False


def _host_start_command() -> list:
    """Same command as scripts/start_host.cmd."""
    agent_dir = Path(__file__).resolve().parent.parent
    root = agent_dir.parent
    venv_py = root / ".venv" / "Scripts" / "python.exe"
    exe = str(venv_py) if venv_py.exists() else sys.executable
    return [
        exe, "-u", "-m", "remotecontrol", "host",
        "--bind", "0.0.0.0", "--port", "47800", "--fps", "60",
        "--capture", "auto", "--injector", "win",
    ]


def _spawn_host_detached() -> int:
    """Start the host as a detached process. Returns its process id."""
    agent_dir = Path(__file__).resolve().parent.parent
    cmd = _host_start_command()
    log_path = default_pairing_path().with_name("host.log")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    creationflags = 0
    if sys.platform == "win32":
        creationflags = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    with open(log_path, "ab") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=str(agent_dir),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
            close_fds=True,
        )
    return proc.pid


@dataclass
class _Ack:
    request: bytes  # T_WAKE payload (unix_time_ns, nonce) that created it
    payload: bytes  # plaintext T_WAKE_ACK payload (nonce, state, 0)
    expires: float  # time.monotonic() when this entry is dropped


class WakeHelper:
    """Authenticated wake listener on UDP 47822.

    `is_host_running` returns True if the host is already up. `launcher`
    starts the host and returns its process id (or any truthy value). Both
    can be injected by tests. `clock` returns unix time in nanoseconds and
    `monotonic` returns seconds; both default to the real clocks.
    """

    def __init__(
        self,
        bind: str = "0.0.0.0",
        port: Optional[int] = None,
        pairing_path: Optional[str] = None,
        is_host_running: Optional[Callable[[], bool]] = None,
        launcher: Optional[Callable[[], int]] = None,
        clock: Optional[Callable[[], int]] = None,
        monotonic: Optional[Callable[[], float]] = None,
        verbose: bool = True,
    ):
        self.pairing_path = Path(pairing_path) if pairing_path else default_pairing_path()
        info = load_or_create_pairing(self.pairing_path)
        self.host_id = bytes.fromhex(info["host_id"])
        self.code = info["code"]
        self.master = derive_master_key(self.code, self.host_id)
        self._pairing_mtime = self._stat_mtime()

        self.is_host_running = is_host_running or HostLock(self.pairing_path).is_running
        self.launcher = launcher or _spawn_host_detached
        self.clock = clock or time.time_ns
        self.monotonic = monotonic or time.monotonic
        self.verbose = verbose

        # port=None: use the saved helper_port and follow changes to it.
        # An explicit port (including 0 for an OS-picked test port) stays.
        self._bind = bind
        self._helper_port_saved = port is None
        if port is None:
            saved = int(info.get("helper_port") or 0)
            if saved == 0:
                raise ValueError("helper_port is 0 in pairing.json (helper off)")
            port = saved
        self.sock = self._open_socket(port)
        self.address = self.sock.getsockname()

        # Nonce cache: nonce -> _Ack, in insertion order (dict keeps it).
        self._acks: Dict[bytes, _Ack] = {}
        # Per-IP rate limit.
        self._failures: Dict[str, deque] = {}
        self._blocked_until: Dict[str, float] = {}
        self._start_lock = threading.Lock()
        self._last_launch: Optional[float] = None
        # Helper-side sequence for T_WAKE_ACK. Every ACK must use a new seq:
        # a repeated (session, seq) reuses the ChaCha20-Poly1305 nonce and key.
        self._ack_seq = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.acks_sent = 0
        self.dropped = 0
        self.hosts_started = 0

    def _open_socket(self, port: int) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if sys.platform == "win32":
            # Block another local process from binding the same port.
            sock.setsockopt(
                socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", -5), 1
            )
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if sys.platform == "win32" and hasattr(socket, "SIO_UDP_CONNRESET"):
            try:
                sock.ioctl(socket.SIO_UDP_CONNRESET, False)
            except OSError:
                pass
        try:
            sock.bind((self._bind, port))
            sock.settimeout(0.05)
        except OSError:
            sock.close()
            raise
        return sock

    def _stat_mtime(self) -> Optional[float]:
        try:
            return self.pairing_path.stat().st_mtime
        except OSError:
            return None

    def reload_pairing(self) -> bool:
        """Pick up a rotated pairing code or a changed saved helper_port.

        True if the code changed.
        """
        mtime = self._stat_mtime()
        if mtime is None or mtime == self._pairing_mtime:
            return False
        info = read_pairing(self.pairing_path)
        if info is None:
            # Keep the old mtime so the next pass retries the read.
            return False
        self._pairing_mtime = mtime
        if info["host_id"] != self.host_id.hex():
            return False
        changed = False
        if info["code"] != self.code:
            self.master = derive_master_key(info["code"], self.host_id)
            self.code = info["code"]
            changed = True
            if self.verbose:
                print("[helper] pairing code changed; old code no longer works", flush=True)
        self.follow_helper_port(info["helper_port"])
        return changed

    def follow_helper_port(self, port: int) -> bool:
        """Move to the saved helper_port without a restart. True if rebound.

        Only for a helper started without an explicit port: `helper --port N`
        stays on N. Saved 0 means helper off, so the current socket stays.
        """
        if not self._helper_port_saved:
            return False
        port = int(port)
        if not 0 < port <= 65535 or port == self.address[1]:
            return False
        try:
            new_sock = self._open_socket(port)
        except OSError as exc:
            if self.verbose:
                print(f"[helper] cannot listen on helper_port {port}: {exc}", flush=True)
            return False
        old, self.sock = self.sock, new_sock
        self.address = new_sock.getsockname()
        try:
            old.close()
        except OSError:
            pass
        if self.verbose:
            print(f"[helper] now listening on {self.address[0]}:{self.address[1]}", flush=True)
        return True

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="rc-wake", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        try:
            self.sock.close()
        except OSError:
            pass

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                self.reload_pairing()
                continue
            except OSError:
                # stop() closed the socket, or (if another thread rebound it)
                # self.sock is a newer socket: keep serving on that one.
                if self._stop.is_set() or self.sock.fileno() == -1:
                    break
                continue
            self.reload_pairing()
            try:
                self.handle_datagram(data, addr)
            except Exception as exc:  # keep the helper alive on bad packets
                if self.verbose:
                    print(f"[helper] datagram error: {exc!r}", flush=True)

    def _send(self, addr: tuple, data: bytes) -> None:
        try:
            self.sock.sendto(data, addr)
        except OSError:
            pass

    # -- rate limit --------------------------------------------------------
    def _prune_rate_maps(self, now: float) -> None:
        for ip in [i for i, until in self._blocked_until.items() if until <= now]:
            del self._blocked_until[ip]
        for ip in list(self._failures):
            q = self._failures[ip]
            while q and now - q[0] > WAKE_FAILURE_WINDOW_S:
                q.popleft()
            if not q:
                del self._failures[ip]
        while len(self._failures) >= WAKE_TRACK_MAX:
            del self._failures[next(iter(self._failures))]
        while len(self._blocked_until) >= WAKE_TRACK_MAX:
            del self._blocked_until[next(iter(self._blocked_until))]

    def _note_failure(self, ip: str, now: float) -> None:
        if len(self._failures) >= WAKE_TRACK_MAX or len(self._blocked_until) >= WAKE_TRACK_MAX:
            self._prune_rate_maps(now)
        q = self._failures.get(ip)
        if q is None:
            q = deque()
            self._failures[ip] = q
        q.append(now)
        while q and now - q[0] > WAKE_FAILURE_WINDOW_S:
            q.popleft()
        if len(q) >= WAKE_FAILURE_LIMIT:
            self._blocked_until[ip] = now + WAKE_BLOCK_S
            self._failures.pop(ip, None)
            if self.verbose:
                print(f"[helper] too many failed wake attempts from {ip}; blocked for {WAKE_BLOCK_S:.0f} s", flush=True)

    # -- nonce cache -------------------------------------------------------
    def _purge_acks(self, now: float) -> None:
        expired = [n for n, a in self._acks.items() if a.expires <= now]
        for n in expired:
            del self._acks[n]
        while len(self._acks) > WAKE_NONCE_MAX:
            oldest = next(iter(self._acks))
            del self._acks[oldest]

    def _remember_ack(self, nonce: bytes, request: bytes, payload: bytes, now: float) -> None:
        self._purge_acks(now)
        if nonce not in self._acks and len(self._acks) >= WAKE_NONCE_MAX:
            del self._acks[next(iter(self._acks))]
        self._acks[nonce] = _Ack(
            request=request, payload=payload, expires=now + WAKE_NONCE_TTL_S
        )

    # -- request handling --------------------------------------------------
    def _start_host(self) -> int:
        """Start the host if it is not running. Returns the wake state."""
        with self._start_lock:
            if self.is_host_running():
                self._last_launch = None
                return WAKE_STATE_RUNNING
            now = self.monotonic()
            if (
                self._last_launch is not None
                and now - self._last_launch < WAKE_START_GRACE_S
            ):
                # A host was launched a moment ago and has not taken host.lock
                # yet. Do not start a second one.
                return WAKE_STATE_STARTING
            pid = self.launcher()
            self._last_launch = now
            self.hosts_started += 1
            if self.verbose:
                print(f"[helper] host started (pid {pid})", flush=True)
            return WAKE_STATE_STARTED

    def handle_datagram(self, data: bytes, addr: Tuple[str, int]) -> Optional[bytes]:
        """Process one datagram. Sends T_WAKE_ACK on a valid request.

        Returns the reply datagram, or None for a silent drop. Every invalid
        case (short packet, bad type, bad tag, wrong session, old timestamp,
        bad payload, blocked IP) gets no reply and counts as one failure for
        the source IP (unless the IP is blocked already).
        """
        now = self.monotonic()
        ip = addr[0]
        if now < self._blocked_until.get(ip, 0.0):
            self.dropped += 1
            return None
        try:
            reply = self._handle_valid(data, addr, now)
        except (ProtocolError, InvalidTag, ValueError, OSError):
            reply = None
        if reply is None:
            self._note_failure(ip, now)
            self.dropped += 1
        return reply

    def _handle_valid(self, data: bytes, addr: Tuple[str, int], now: float) -> Optional[bytes]:
        if len(data) < HEADER_SIZE:
            raise ProtocolError("short header")
        pkt = unpack_header(data)
        if pkt.type != T_WAKE:
            raise ProtocolError("not a wake request")
        # The phone picks a random session for the wake attempt; the helper
        # reads it from the header and derives the wake keys for it.
        chan = WakeChannel(self.master, pkt.session, DIR_C2H)
        _, payload = chan.open(data)
        unix_time_ns, nonce = unpack_wake(payload)
        if abs(self.clock() - unix_time_ns) > WAKE_TIME_WINDOW_NS:
            raise ProtocolError("wake time out of window")

        cached = self._acks.get(nonce)
        if cached is not None:
            if cached.expires <= now:
                del self._acks[nonce]
            elif cached.request != payload:
                # Same nonce, different plaintext: never accept it.
                raise ProtocolError("nonce reused with a different request")
            else:
                reply = self._seal_ack(chan, pkt.session, cached.payload)
                self._send(addr, reply)
                self.acks_sent += 1
                return reply

        state = self._start_host()
        ack_payload = pack_wake_ack(nonce, state)
        self._remember_ack(nonce, payload, ack_payload, now)
        reply = self._seal_ack(chan, pkt.session, ack_payload)
        self._send(addr, reply)
        self.acks_sent += 1
        return reply

    def _seal_ack(self, chan: WakeChannel, session: int, ack_payload: bytes) -> bytes:
        self._ack_seq = (self._ack_seq + 1) & 0xFFFFFFFF
        if self._ack_seq == 0:
            # 2**32 ACKs with one master key: practically unreachable. Refuse
            # to wrap instead of reusing a nonce.
            raise ProtocolError("ack sequence exhausted; rotate the pairing code")
        tx = WakeChannel(self.master, session, DIR_H2C)
        tx.cipher.seq = self._ack_seq - 1
        return tx.seal(T_WAKE_ACK, ack_payload)
