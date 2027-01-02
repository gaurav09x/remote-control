"""IPv6 support: dual-stack sockets, QR payload and address helpers (#126)."""
from __future__ import annotations

import socket
import time

import pytest

from remotecontrol.__main__ import _parse_hostport, _qr_address, _qr_bind, build_parser
from remotecontrol.client import PhoneClient
from remotecontrol.crypto import derive_master_key, derive_relay_key
from remotecontrol.host import Host, HostConfig, advertise_host
from remotecontrol.net import format_hostport, is_ipv6, normalize_addr, resolve_host
from remotecontrol.qr import pairing_payload
from remotecontrol.relay import RelayClient, RelayServer

CODE = "123456"
HOST_A = "0011223344556677"
FAKE_MAC = "aabbccddeeff"


def _has_ipv6_loopback() -> bool:
    if not socket.has_ipv6:
        return False
    try:
        s = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        try:
            s.bind(("::1", 0))
            return True
        finally:
            s.close()
    except OSError:
        return False


needs_ipv6 = pytest.mark.skipif(
    not _has_ipv6_loopback(), reason="no IPv6 loopback on this system"
)


def test_address_helpers_handle_ipv6():
    assert is_ipv6("2001:db8::1")
    assert is_ipv6("[2001:db8::1]")
    assert not is_ipv6("192.168.1.20")
    assert not is_ipv6("laptop.local")
    assert format_hostport("2001:db8::1", 47800) == "[2001:db8::1]:47800"
    assert format_hostport("192.168.1.20", 47800) == "192.168.1.20:47800"
    # IPv4-mapped senders become plain IPv4 text.
    assert normalize_addr(("::ffff:192.168.1.5", 47800, 0, 0)) == ("192.168.1.5", 47800)
    assert normalize_addr(("2001:db8::1", 47800, 0, 0)) == ("2001:db8::1", 47800)
    assert resolve_host("::1", 47800) == ("::1", 47800)
    assert resolve_host("127.0.0.1", 47800) == ("127.0.0.1", 47800)


def test_qr_payload_carries_ipv6_in_brackets():
    text = pairing_payload(CODE, HOST_A, "2001:db8::1", 47800, 47822, FAKE_MAC)
    assert text == f"rc1:{CODE}:{HOST_A}:[2001:db8::1]:47800:47822:{FAKE_MAC}"
    # Bracketed input gives the same text.
    assert pairing_payload(CODE, HOST_A, "[2001:db8::1]", 47800) == (
        f"rc1:{CODE}:{HOST_A}:[2001:db8::1]:47800:47822:"
    )
    assert pairing_payload(CODE, HOST_A, "::1", 47800).startswith(
        f"rc1:{CODE}:{HOST_A}:[::1]:"
    )
    # A bad IPv6 address or a bare host:port is rejected.
    for bad in ("[2001:db8:::1]", "[zz::1]", "host:port", "2001:db8::zz"):
        with pytest.raises(ValueError):
            pairing_payload(CODE, HOST_A, bad, 47800)


def test_parse_hostport_accepts_ipv6_brackets():
    assert _parse_hostport("127.0.0.1:47801") == ("127.0.0.1", 47801)
    assert _parse_hostport("relay.example:47801") == ("relay.example", 47801)
    assert _parse_hostport("[::1]:47801") == ("::1", 47801)
    assert _parse_hostport("[2001:db8::1]:47801") == ("2001:db8::1", 47801)
    for bad in ("", "no-port", "[::1]", "[]:47801", "[::1]:0", "host:99999"):
        with pytest.raises(ValueError):
            _parse_hostport(bad)


def test_advertise_host_hides_wildcard_bind(monkeypatch):
    monkeypatch.setattr("remotecontrol.host.lan_ipv4", lambda: "192.168.1.20")
    monkeypatch.setattr("remotecontrol.host.lan_ipv6", lambda: "2001:db8::20")
    # All interfaces: show the LAN address, never [::] or 0.0.0.0.
    assert advertise_host("::", "::") == "2001:db8::20"
    assert advertise_host("0.0.0.0", "::") == "192.168.1.20"
    assert advertise_host("", "0.0.0.0") == "192.168.1.20"
    # No LAN IPv6 address: fall back to IPv4.
    monkeypatch.setattr("remotecontrol.host.lan_ipv6", lambda: "")
    assert advertise_host("::", "::") == "192.168.1.20"
    # A specific bind address stays as it is.
    assert advertise_host("::1", "::1") == "::1"
    assert advertise_host("192.168.1.30", "192.168.1.30") == "192.168.1.30"


def test_qr_bind_and_address_accept_ipv6(monkeypatch):
    monkeypatch.setattr("remotecontrol.__main__.lan_ipv6", lambda: "2001:db8::20")
    assert _qr_bind("::1") == "::"
    assert _qr_bind("::") == "::"
    assert _qr_address("::") == "2001:db8::20"
    assert _qr_address("2001:db8::5") == "2001:db8::5"
    args = build_parser().parse_args(["client", "--host", "::1", "--port", "47800",
                                       "--code", CODE, "--host-id", HOST_A])
    assert args.host == "::1"


@needs_ipv6
def test_host_and_client_run_over_ipv6_loopback():
    h = Host(HostConfig(
        bind="::1", port=0, width=160, height=120, fps=15, capture="synthetic",
        injector="recording", verbose=False, lan_beacon=False, code="testcode",
    ))
    try:
        assert h.address[0] == "::1"
        assert h.pairing_info()["address"] == f"[::1]:{h.address[1]}"
        h.start()
        c = PhoneClient("::1", h.address[1], h.code, h.host_id.hex(), decode=False)
        try:
            assert c.connect(3.0) is True
            assert c.path == "direct"
            stats = c.run(duration_s=0.6, send_inputs=False)
            assert stats.frames_received >= 1
        finally:
            c.close()
    finally:
        h.stop()


@needs_ipv6
def test_relay_works_over_ipv6_loopback():
    key = derive_relay_key(derive_master_key("relay-test-code", b"host-id-1234"))
    relay = RelayServer(bind="::1", port=0)
    relay.start()
    addr = ("::1", relay.address[1])
    host = RelayClient(addr, bind="::1", relay_key=key)
    client = RelayClient(addr, bind="::1", relay_key=key)
    try:
        host.register("ROOM6")
        time.sleep(0.1)
        client.join("ROOM6")
        assert client.wait_peer(2.0) == host.sock.getsockname()
        assert host.wait_peer(2.0) == client.sock.getsockname()
    finally:
        host.close()
        client.close()
        relay.stop()
