"""Beacon fields: MAC and helper port, with old beacon formats still parsed."""
from __future__ import annotations

import json

from remotecontrol.beacon import format_beacon, parse_beacon
from remotecontrol.__main__ import build_parser, cmd_pairing
from remotecontrol.host import Host, HostConfig

HOST_A = "0011223344556677"
FAKE_MAC = "aabbccddeeff"


def test_new_beacon_format_has_six_fields():
    msg = format_beacon(HOST_A, 47800, "laptop", FAKE_MAC, 47822)
    assert msg == b"RC1 0011223344556677 47800 laptop aabbccddeeff 47822"
    parsed = parse_beacon(msg)
    assert parsed == {
        "host_id": HOST_A,
        "port": 47800,
        "hostname": "laptop",
        "mac": FAKE_MAC,
        "helper_port": 47822,
    }


def test_helper_off_is_encoded_as_zero():
    msg = format_beacon(HOST_A, 47800, "laptop", FAKE_MAC, 0)
    assert msg.endswith(b" aabbccddeeff 0")
    assert parse_beacon(msg)["helper_port"] == 0


def test_mac_must_be_12_lowercase_hex():
    import pytest

    for bad in ("aa:bb:cc:dd:ee:ff", "aabbccddee", "AABBCCDDEEFF".lower() + "0z"):
        with pytest.raises(ValueError):
            format_beacon(HOST_A, 47800, "laptop", bad, 47822)
    # Uppercase input is normalized to lowercase hex.
    assert parse_beacon(format_beacon(HOST_A, 47800, "laptop", "AABBCCDDEEFF", 47822))[
        "mac"
    ] == FAKE_MAC


def test_old_three_and_four_field_beacons_still_parse():
    old3 = b"RC1 0011223344556677 47800"
    p3 = parse_beacon(old3)
    assert p3 == {
        "host_id": HOST_A,
        "port": 47800,
        "hostname": "",
        "mac": "",
        "helper_port": None,
    }
    old4 = b"RC1 0011223344556677 47800 old-laptop"
    p4 = parse_beacon(old4)
    assert p4["hostname"] == "old-laptop"
    assert p4["mac"] == ""
    assert p4["helper_port"] is None
    # New beacons: old readers read parts[0..3] only and keep working.
    new_parts = format_beacon(HOST_A, 47800, "laptop", FAKE_MAC, 47822).decode().split()
    assert new_parts[:4] == ["RC1", HOST_A, "47800", "laptop"]


def test_bad_beacon_is_rejected():
    for bad in (
        b"",
        b"RC1",
        b"XX1 0011223344556677 47800 laptop",
        b"RC1 0011223344556677 notaport laptop",
        b"RC1 0011223344556677 47800 laptop notamac 47822",
        b"RC1 0011223344556677 47800 laptop aabbccddeeff 99999",
        b"RC1 0011223344556677 47800 laptop aabbccddeeff 47822 extra",
    ):
        assert parse_beacon(bad) is None, bad


def test_host_beacon_includes_mac_and_helper_port():
    h = Host(HostConfig(
        port=0, width=160, height=120, fps=15, capture="synthetic",
        injector="recording", verbose=False, lan_beacon=False,
        code="testcode", mac=FAKE_MAC, helper_port=47822,
    ))
    try:
        info = h.pairing_info()
        assert info["mac"] == FAKE_MAC
        assert info["helper_port"] == 47822
    finally:
        h.stop()
    h2 = Host(HostConfig(
        port=0, width=160, height=120, fps=15, capture="synthetic",
        injector="recording", verbose=False, lan_beacon=False,
        code="testcode", mac=FAKE_MAC, helper_port=0,
    ))
    try:
        assert h2.pairing_info()["helper_port"] == 0
    finally:
        h2.stop()


def test_beacon_is_broadcast_with_new_fields(monkeypatch):
    """Host sends the new beacon on UDP 47821."""
    sent = []
    h = Host(HostConfig(
        port=0, width=160, height=120, fps=15, capture="synthetic",
        injector="recording", verbose=False, lan_beacon=True,
        code="testcode", mac=FAKE_MAC, helper_port=47821,
    ))
    try:
        class FakeSock:
            def setsockopt(self, *a):
                pass

            def sendto(self, data, addr):
                sent.append((data, addr))
                h._stop.set()

            def close(self):
                pass

        import remotecontrol.host as host_mod

        monkeypatch.setattr(host_mod.socket, "socket", lambda *a, **kw: FakeSock())
        h._advertise_loop()
        assert sent, "beacon was not sent"
        data, addr = sent[0]
        assert addr == ("255.255.255.255", 47821)
        p = parse_beacon(data)
        assert p["mac"] == FAKE_MAC
        assert p["helper_port"] == 47821
        assert p["port"] == h.cfg.port
    finally:
        h._stop.set()
        h.stop()


def test_pairing_cli_prints_mac_and_helper_port(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RC_PAIRING_FILE", str(tmp_path / "pairing.json"))
    monkeypatch.setattr("remotecontrol.__main__.lan_mac", lambda: FAKE_MAC)
    args = build_parser().parse_args(["pairing"])
    assert cmd_pairing(args) == 0
    out = capsys.readouterr().out
    line = [l for l in out.splitlines() if l.startswith("PAIRING ")][0]
    info = json.loads(line.split(" ", 1)[1])
    assert info["mac"] == FAKE_MAC
    assert info["helper_port"] == 47822
    assert "aabbccddeeff" in out
    # --no-helper shows port 0.
    args = build_parser().parse_args(["pairing", "--no-helper"])
    assert cmd_pairing(args) == 0
    out = capsys.readouterr().out
    line = [l for l in out.splitlines() if l.startswith("PAIRING ")][0]
    assert json.loads(line.split(" ", 1)[1])["helper_port"] == 0
    # host flags parse too.
    hargs = build_parser().parse_args(["host", "--no-helper"])
    assert hargs.no_helper is True


def test_host_uses_saved_helper_port_from_pairing_file(tmp_path):
    from remotecontrol.pairing import save_pairing

    p = tmp_path / "pairing.json"
    save_pairing(HOST_A, "a" * 26, p, helper_port=0)
    h = Host(HostConfig(
        port=0, width=160, height=120, fps=15, capture="synthetic",
        injector="recording", verbose=False, lan_beacon=False,
        pairing_path=str(p), stop_on_close=False, mac=FAKE_MAC,
    ))
    try:
        assert h.helper_port == 0
        assert parse_beacon(h.beacon_message())["helper_port"] == 0
    finally:
        h.stop()
    # An explicit value wins over the saved value.
    h2 = Host(HostConfig(
        port=0, width=160, height=120, fps=15, capture="synthetic",
        injector="recording", verbose=False, lan_beacon=False,
        pairing_path=str(p), stop_on_close=False, mac=FAKE_MAC, helper_port=47900,
    ))
    try:
        assert h2.helper_port == 47900
        assert parse_beacon(h2.beacon_message())["helper_port"] == 47900
    finally:
        h2.stop()


def test_running_host_follows_saved_helper_port_without_restart(tmp_path):
    from remotecontrol.pairing import save_pairing, set_helper_port, sync_pairing

    p = tmp_path / "pairing.json"
    save_pairing(HOST_A, "a" * 26, p)
    h = Host(HostConfig(
        port=0, width=160, height=120, fps=15, capture="synthetic",
        injector="recording", verbose=False, lan_beacon=False,
        pairing_path=str(p), stop_on_close=False, mac=FAKE_MAC,
    ))
    try:
        assert h.helper_port == 47822
        assert sync_pairing(h, p) is False  # unchanged file is a no-op
        set_helper_port(0, p)
        assert sync_pairing(h, p) is True
        assert h.helper_port == 0
        assert parse_beacon(h.beacon_message())["helper_port"] == 0
        set_helper_port(47900, p)
        assert sync_pairing(h, p) is True
        assert h.helper_port == 47900
        assert parse_beacon(h.beacon_message())["helper_port"] == 47900
        # A host started with an explicit --helper-port keeps it.
        h2 = Host(HostConfig(
            port=0, width=160, height=120, fps=15, capture="synthetic",
            injector="recording", verbose=False, lan_beacon=False,
            pairing_path=str(p), stop_on_close=False, mac=FAKE_MAC,
            helper_port=47822,
        ))
        try:
            assert sync_pairing(h2, p) is False
            assert h2.helper_port == 47822
        finally:
            h2.stop()
    finally:
        h.stop()


def test_beacon_is_rebuilt_with_new_helper_port(monkeypatch, tmp_path):
    """The advertise loop sends the new saved helper_port on the next round."""
    from remotecontrol.pairing import save_pairing, set_helper_port, sync_pairing

    p = tmp_path / "pairing.json"
    save_pairing(HOST_A, "a" * 26, p, helper_port=47822)
    h = Host(HostConfig(
        port=47800, width=160, height=120, fps=15, capture="synthetic",
        injector="recording", verbose=False, lan_beacon=True,
        pairing_path=str(p), stop_on_close=False, mac=FAKE_MAC,
    ))
    sent = []

    class FakeSock:
        def setsockopt(self, *a):
            pass

        def sendto(self, data, addr):
            sent.append(data)
            if len(sent) == 1:
                set_helper_port(47900, p)
                assert sync_pairing(h, p) is True
            else:
                h._stop.set()

        def close(self):
            pass

    try:
        import remotecontrol.host as host_mod

        monkeypatch.setattr(host_mod.socket, "socket", lambda *a, **kw: FakeSock())
        h._stop.wait = lambda _t: None
        h._advertise_loop()
        assert len(sent) == 2
        assert parse_beacon(sent[0])["helper_port"] == 47822
        assert parse_beacon(sent[1])["helper_port"] == 47900
    finally:
        h._stop.set()
        h.stop()


def test_pairing_cli_saves_helper_port(tmp_path, monkeypatch, capsys):
    from remotecontrol.pairing import read_pairing

    p = tmp_path / "pairing.json"
    monkeypatch.setenv("RC_PAIRING_FILE", str(p))
    monkeypatch.setattr("remotecontrol.__main__.lan_mac", lambda: FAKE_MAC)

    def shown():
        line = [l for l in capsys.readouterr().out.splitlines() if l.startswith("PAIRING ")][0]
        return json.loads(line.split(" ", 1)[1])

    # --helper-port N saves N.
    args = build_parser().parse_args(["pairing", "--helper-port", "47900"])
    assert cmd_pairing(args) == 0
    assert shown()["helper_port"] == 47900
    assert read_pairing(p)["helper_port"] == 47900
    # Plain pairing shows the saved value.
    assert cmd_pairing(build_parser().parse_args(["pairing"])) == 0
    assert shown()["helper_port"] == 47900
    # --no-helper saves 0 (helper off).
    assert cmd_pairing(build_parser().parse_args(["pairing", "--no-helper"])) == 0
    assert shown()["helper_port"] == 0
    assert read_pairing(p)["helper_port"] == 0
    # --rotate keeps the saved helper port.
    assert cmd_pairing(build_parser().parse_args(["pairing", "--rotate"])) == 0
    info = shown()
    assert info["helper_port"] == 0 and info["mac"] == FAKE_MAC
    # Bad values are rejected and nothing is saved.
    out = capsys.readouterr().out
    assert cmd_pairing(build_parser().parse_args(["pairing", "--helper-port", "70000"])) == 2
    assert "--helper-port must be 0..65535" in capsys.readouterr().out
    assert (
        cmd_pairing(
            build_parser().parse_args(["pairing", "--no-helper", "--helper-port", "47900"])
        )
        == 2
    )
    assert read_pairing(p)["helper_port"] == 0
    # host --helper-port defaults to None (use the saved value and follow it).
    assert build_parser().parse_args(["host"]).helper_port is None
