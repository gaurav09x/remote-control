"""UDP rendezvous + fallback relay.

Messages are small JSON datagrams:

    host   -> relay : {"t":"reg","room":"ABC123"}   (sent every 2 s to keep alive)
    relay  -> host  : {"t":"peer","host":[ip,port],"client":[ip,port]}
    client -> relay : {"t":"join","room":"ABC123"}
    relay  -> client: {"t":"peer","host":[ip,port]}
    relay  -> host  : {"t":"peer","client":[ip,port]}

After pairing, both sides know each other's public address and can try a
direct path (hole punching). If direct fails, either side can keep sending
datagrams to the relay: the relay forwards datagrams that are not JSON
control messages to the paired peer.

`auth` is an HMAC proof made with the pairing key (crypto.relay_room_auth).
The relay binds each room to that proof, so a request from another address
with a missing or different proof cannot claim or join the room, and peers
ignore `peer` notices whose proof does not match. The session crypto in
crypto.py protects the payload end to end either way.
"""
from __future__ import annotations

import hmac
import json
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

from .crypto import relay_room_auth


def encode_control(msg: dict) -> bytes:
    """Encode one relay control message (small JSON datagram)."""
    return json.dumps(msg).encode("utf-8")


def parse_control(data: bytes) -> Optional[dict]:
    """Return the control message in a datagram, or None for session data."""
    if not data or data[0:1] != b"{":
        return None
    try:
        msg = json.loads(data.decode("utf-8"))
    except Exception:
        return None
    if isinstance(msg, dict) and "t" in msg:
        return msg
    return None


@dataclass
class _Peer:
    host_addr: Tuple[str, int]
    auth: str = ""
    client_addr: Optional[Tuple[str, int]] = None
    last_seen: float = field(default_factory=time.monotonic)


class RelayServer:
    def __init__(self, bind: str = "0.0.0.0", port: int = 47801):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if sys.platform == "win32" and hasattr(socket, "SIO_UDP_CONNRESET"):
            try:
                self.sock.ioctl(socket.SIO_UDP_CONNRESET, False)
            except OSError:
                pass
        self.sock.bind((bind, port))
        self.sock.settimeout(0.05)
        self.address = self.sock.getsockname()
        self.rooms: Dict[str, _Peer] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.forwarded = 0
        self.lock = threading.Lock()

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="rc-relay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        try:
            self.sock.close()
        except OSError:
            pass

    def _send(self, addr: Tuple[str, int], msg: dict) -> None:
        try:
            self.sock.sendto(json.dumps(msg).encode("utf-8"), addr)
        except OSError:
            pass

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            msg = parse_control(data)
            if msg is not None:
                self._on_control(msg, addr)
                continue
            self._forward(data, addr)

    def _on_control(self, msg: dict, addr: Tuple[str, int]) -> None:
        t = msg.get("t")
        room = str(msg.get("room", ""))
        auth = str(msg.get("auth", ""))
        if t == "reg" and room:
            if not auth:
                return  # no proof of the pairing key: ignore
            with self.lock:
                peer = self.rooms.get(room)
                if peer is None:
                    peer = _Peer(host_addr=addr, auth=auth)
                    self.rooms[room] = peer
                elif not hmac.compare_digest(auth, peer.auth):
                    if addr != peer.host_addr:
                        return  # a stranger cannot claim or take over the room
                    peer.auth = auth  # host rotated its code from same address
                peer.host_addr = addr
                peer.last_seen = time.monotonic()
                client = peer.client_addr
                room_auth = peer.auth
            if client:
                self._send(addr, {"t": "peer", "client": list(client), "auth": room_auth})
            return
        if t == "join" and room:
            with self.lock:
                peer = self.rooms.get(room)
                # Same reply for a missing room and a wrong proof, so a
                # stranger cannot use the relay to test guesses.
                if peer is None or not auth or not hmac.compare_digest(auth, peer.auth):
                    self._send(addr, {"t": "error", "reason": "no such room"})
                    return
                peer.client_addr = addr
                peer.last_seen = time.monotonic()
                host = peer.host_addr
                room_auth = peer.auth
            self._send(addr, {"t": "peer", "host": list(host), "auth": room_auth})
            self._send(host, {"t": "peer", "client": list(addr), "auth": room_auth})
            return

    def _forward(self, data: bytes, addr: Tuple[str, int]) -> None:
        with self.lock:
            target = None
            for peer in self.rooms.values():
                if addr == peer.host_addr and peer.client_addr:
                    target = peer.client_addr
                    break
                if addr == peer.client_addr:
                    target = peer.host_addr
                    break
        if target is not None:
            self.forwarded += 1
            try:
                self.sock.sendto(data, target)
            except OSError:
                pass


class RelayClient:
    """Tiny helper for the host or client to register/join and punch a path."""

    def __init__(
        self,
        relay_addr: Tuple[str, int],
        bind: str = "0.0.0.0",
        port: int = 0,
        relay_key: Optional[bytes] = None,
    ):
        self.relay_addr = relay_addr
        self.relay_key = relay_key
        self._auth: Optional[str] = None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if sys.platform == "win32" and hasattr(socket, "SIO_UDP_CONNRESET"):
            try:
                self.sock.ioctl(socket.SIO_UDP_CONNRESET, False)
            except OSError:
                pass
        self.sock.bind((bind, port))
        self.sock.settimeout(0.05)

    def _auth_for(self, room: str) -> Optional[str]:
        if self.relay_key is None:
            return None
        return relay_room_auth(self.relay_key, room)

    def register(self, room: str) -> None:
        self._auth = self._auth_for(room)
        msg = {"t": "reg", "room": room}
        if self._auth is not None:
            msg["auth"] = self._auth
        self._send(msg)

    def join(self, room: str) -> None:
        self._auth = self._auth_for(room)
        msg = {"t": "join", "room": room}
        if self._auth is not None:
            msg["auth"] = self._auth
        self._send(msg)

    def _send(self, msg: dict) -> None:
        self.sock.sendto(json.dumps(msg).encode("utf-8"), self.relay_addr)

    def wait_peer(self, timeout_s: float = 2.0) -> Optional[Tuple[str, int]]:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            if addr != self.relay_addr:
                continue
            msg = parse_control(data)
            if not msg or msg.get("t") != "peer":
                continue
            if self._auth is not None:
                got = str(msg.get("auth", ""))
                if not hmac.compare_digest(got, self._auth):
                    continue
            for key in ("host", "client"):
                if key in msg:
                    return (str(msg[key][0]), int(msg[key][1]))
        return None

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass
