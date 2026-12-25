"""Relay server tests: room rendezvous and datagram forwarding."""
from __future__ import annotations

import socket
import time

from remotecontrol.relay import RelayClient, RelayServer


def _udp_socket():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(1.0)
    return s


def test_register_join_exchange_addresses_and_forward():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    host = RelayClient(addr, bind="127.0.0.1")
    client = RelayClient(addr, bind="127.0.0.1")
    try:
        host.register("ROOM42")
        time.sleep(0.1)
        client.join("ROOM42")
        client_peer = client.wait_peer(2.0)
        host_peer = host.wait_peer(2.0)
        assert client_peer == host.sock.getsockname()
        assert host_peer == client.sock.getsockname()

        # Forwarding: raw datagrams sent to the relay reach the paired peer.
        host.sock.sendto(b"video-frame-bytes", addr)
        data, src = client.sock.recvfrom(65535)
        assert data == b"video-frame-bytes" and src == addr

        client.sock.sendto(b"input-event", addr)
        data, src = host.sock.recvfrom(65535)
        assert data == b"input-event" and src == addr
        assert relay.forwarded >= 2
    finally:
        host.close()
        client.close()
        relay.stop()


def test_join_unknown_room_reports_error():
    relay = RelayServer(bind="127.0.0.1", port=0)
    relay.start()
    addr = ("127.0.0.1", relay.address[1])
    s = _udp_socket()
    try:
        s.sendto(b'{"t":"join","room":"MISSING"}', addr)
        data, _ = s.recvfrom(65535)
        assert b'"error"' in data
        assert relay.forwarded == 0
    finally:
        s.close()
        relay.stop()
