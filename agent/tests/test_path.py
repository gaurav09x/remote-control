"""Direct vs relay path: direct first, relay fallback, path recorded."""
from __future__ import annotations

import socket
import threading
import time

from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.injector import RecordingInjector
from remotecontrol.relay import RelayServer

from .helpers import wait_until


def _host(relay_addr, room):
    host = Host(
        HostConfig(
            port=0, width=320, height=180, fps=30, bitrate=2_000_000,
            capture="synthetic", injector="recording", verbose=False,
            relay_addr=relay_addr, relay_room=room,
        )
    )
    host.injector = RecordingInjector()
    return host


def _blackhole():
    """A UDP socket that takes datagrams and never answers (a blocked NAT)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(0.05)
    stop = threading.Event()

    def drain():
        while not stop.is_set():
            try:
                sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break

    thread = threading.Thread(target=drain, daemon=True)
    thread.start()

    def close():
        stop.set()
        thread.join(timeout=1.0)
        sock.close()

    return sock.getsockname()[1], close


def test_direct_path_is_preferred_with_a_relay_room():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    relay_addr = ("127.0.0.1", relay.address[1])
    h = _host(relay_addr, "ROOM-DIRECT")
    try:
        h.start()
        assert wait_until(lambda: "ROOM-DIRECT" in relay.rooms, 2.0)
        c = PhoneClient(
            None, None, h.code, h.host_id.hex(),
            relay_addr=relay_addr, room="ROOM-DIRECT",
        )
        try:
            assert c.connect(3.0)
            assert c.path == "direct"
            # The direct target came from the relay room rendezvous.
            assert c.relay_host_addr == h.address
            assert c.host_addr == h.address
            assert h.stats_snapshot()["path"] == "direct"
            stats = c.run(duration_s=0.8, send_inputs=False)
            assert stats.frames_received >= 10
            # Session data went direct, not through the relay.
            assert relay.forwarded == 0
        finally:
            c.close()
    finally:
        h.stop()
        relay.stop()


def test_host_ignores_relay_peer_notice_without_valid_auth():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    relay_addr = ("127.0.0.1", relay.address[1])
    h = _host(relay_addr, "ROOM-FORGED")
    stranger = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    stranger.bind(("127.0.0.1", 0))
    try:
        h.start()
        assert wait_until(lambda: "ROOM-FORGED" in relay.rooms, 2.0)
        forged = b'{"t":"peer","client":["127.0.0.1",9],"auth":"deadbeef"}'
        stranger.sendto(forged, h.address)
        time.sleep(0.2)
        assert h._relay_client_addr is None
    finally:
        stranger.close()
        h.stop()
        relay.stop()


def test_relay_fallback_when_the_direct_path_is_blocked():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    relay_addr = ("127.0.0.1", relay.address[1])
    h = _host(relay_addr, "ROOM-RELAY")
    hole_port, close_hole = _blackhole()
    try:
        h.start()
        assert wait_until(lambda: "ROOM-RELAY" in relay.rooms, 2.0)
        # The direct target is blocked (HELLO gets no answer), so the client
        # falls back to sending the session through the relay.
        c = PhoneClient(
            "127.0.0.1", hole_port, h.code, h.host_id.hex(),
            relay_addr=relay_addr, room="ROOM-RELAY", direct_timeout_s=0.4,
        )
        try:
            assert c.connect(3.0)
            assert c.path == "relay"
            assert c.host_addr == relay_addr
            assert h.stats_snapshot()["path"] == "relay"
            stats = c.run(duration_s=0.8, send_inputs=False)
            assert stats.frames_received >= 10
            assert relay.forwarded > 0
        finally:
            c.close()
    finally:
        close_hole()
        h.stop()
        relay.stop()
