"""LAN beacon with MAC and helper port: format, older beacons, pairing output.

Every MAC here is made up (aabbccddeeff and friends). No real MAC address.
"""
from __future__ import annotations

import json

import pytest

from remotecontrol import beacon as beacon_mod
from remotecontrol.__main__ import build_parser, cmd_pairing
from remotecontrol.beacon import (
    build_beacon,
    detect_mac,
    normalize_mac,
    parse_beacon,
    sanitize_hostname,
)
from remotecontrol.host import Host, HostConfig
from remotecontrol.pairing import load_or_create_pairing, save_pairing

HOST_ID = "0011223344556677"
FAKE_MAC = "aabbccddeeff"


def test_full_beacon_has_six_fields():
    raw = build_beacon(HOST_ID, 47800, "My Laptop", FAKE_MAC, 47822)
    assert raw == f"RC1 {HOST_ID} 47800 My_Laptop {FAKE_MAC} 47822".encode("ascii")
    b = parse_beacon(raw)
    assert b is not None
    assert (b.host_id, b.port, b.hostname, b.mac, b.helper_port) == (
        HOST_ID, 47800, "My_Laptop", FAKE_MAC, 47822,
    )


def test_helper_off_is_zero():
    raw = build_beacon(HOST_ID, 47800, "laptop", FAKE_MAC, 0)
    assert raw.split()[-1] == b"0"
    assert parse_beacon(raw).helper_port == 0


def test_mac_is_twelve_lowercase_hex():
    # Uppercase and separators are accepted on input and normalized.
    raw = build_beacon(HOST_ID, 47800, "laptop", "AA:BB:CC:DD:EE:FF", 47822)
    parts = raw.split()
    assert parts[4] == FAKE_MAC.encode()
    assert len(parts[4]) == 12
    assert parts[4] == parts[4].lower()
    assert parse_beacon(raw).mac == FAKE_MAC


def test_unknown_mac_is_all_zero_placeholder():
    raw = build_beacon(HOST_ID, 47800, "laptop", "", 47822)
    assert raw.split()[4] == b"000000000000"
    assert parse_beacon(raw).mac == ""


@pytest.mark.parametrize("bad", ["", "zzzz", "aabbccddee", "aabbccddeeff00", "000000000000", "ffffffffffff"])
def test_bad_macs_normalize_to_empty(bad):
    assert normalize_mac(bad) == ""


def test_older_three_field_beacon_still_parses():
    b = parse_beacon(f"RC1 {HOST_ID} 47800")
    assert b is not None
    assert (b.host_id, b.port) == (HOST_ID, 47800)
    assert b.hostname == ""
    assert b.mac == ""
    assert b.helper_port == 0


def test_older_four_field_beacon_still_parses():
    b = parse_beacon(f"RC1 {HOST_ID} 47800 gaurav-laptop".encode("ascii"))
    assert b is not None
    assert (b.host_id, b.port, b.hostname) == (HOST_ID, 47800, "gaurav-laptop")
    assert b.mac == ""
    assert b.helper_port == 0


def test_five_field_and_bad_helper_port_parse():
    b = parse_beacon(f"RC1 {HOST_ID} 47800 laptop {FAKE_MAC}")
    assert b.mac == FAKE_MAC and b.helper_port == 0
    b2 = parse_beacon(f"RC1 {HOST_ID} 47800 laptop {FAKE_MAC} notaport")
    assert b2.mac == FAKE_MAC and b2.helper_port == 0
    b3 = parse_beacon(f"RC1 {HOST_ID} 47800 laptop {FAKE_MAC} 70000")
    assert b3.helper_port == 0
    b4 = parse_beacon(f"RC1 {HOST_ID} 47800 laptop notamac 47822")
    assert b4.mac == "" and b4.helper_port == 47822


@pytest.mark.parametrize("line", [
    "", "RC1", "RC1 0011223344556677", "RC2 0011223344556677 47800",
    "RC1 nothex 47800", "RC1 0011223344556677 notaport", "RC1 0011223344556677 0",
    "hello world this is not a beacon",
])
def test_invalid_beacons_return_none(line):
    assert parse_beacon(line) is None


def test_hostname_is_sanitized_to_one_token():
    raw = build_beacon(HOST_ID, 47800, "my laptop\x01", FAKE_MAC, 47822)
    assert len(raw.split()) == 6
    assert parse_beacon(raw).hostname == "my_laptop_"
    assert sanitize_hostname("") == "windows"
    assert len(sanitize_hostname("x" * 100)) == 32


def test_host_beacon_message_has_mac_and_helper_port():
    h = Host(HostConfig(
        port=47800, capture="synthetic", injector="recording", verbose=False,
        code="123456", mac=FAKE_MAC, helper_port=47822, lan_beacon=False,
    ))
    try:
        b = parse_beacon(h.beacon_message())
        assert b.host_id == h.host_id.hex()
        assert b.port == h.address[1]  # the real bound port, not the requested 0
        assert b.mac == FAKE_MAC
        assert b.helper_port == 47822
        # Older clients read the first fields only, same as before.
        parts = h.beacon_message().decode("ascii").split(" ")
        assert parts[0] == "RC1" and parts[1] == h.host_id.hex()
        assert parts[2] == str(h.address[1])
    finally:
        h.stop()


def test_host_beacon_reports_helper_off():
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        code="123456", mac=FAKE_MAC, helper_port=0, lan_beacon=False,
    ))
    try:
        assert h.beacon_message().decode().split()[-1] == "0"
        assert h.pairing_info()["helper_port"] == 0
    finally:
        h.stop()


def test_host_uses_helper_port_saved_in_pairing_file(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing(HOST_ID, "a" * 26, p, helper_port=0)
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        pairing_path=str(p), stop_on_close=False, mac=FAKE_MAC,
    ))
    try:
        assert h.helper_port == 0
        assert parse_beacon(h.beacon_message()).helper_port == 0
    finally:
        h.stop()
    # An explicit HostConfig value wins over the file.
    h2 = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        pairing_path=str(p), stop_on_close=False, mac=FAKE_MAC, helper_port=47900,
    ))
    try:
        assert parse_beacon(h2.beacon_message()).helper_port == 47900
    finally:
        h2.stop()


def test_pairing_info_includes_mac_and_helper_port():
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        code="123456", mac=FAKE_MAC,
    ))
    try:
        info = h.pairing_info()
        assert info["mac"] == FAKE_MAC
        assert info["helper_port"] == 47822
    finally:
        h.stop()


def test_pairing_command_prints_mac_and_helper_port(tmp_path, monkeypatch, capsys):
    p = tmp_path / "pairing.json"
    monkeypatch.setenv("RC_PAIRING_FILE", str(p))
    monkeypatch.setattr(beacon_mod, "detect_mac", lambda: FAKE_MAC)
    args = build_parser().parse_args(["pairing"])
    assert cmd_pairing(args) == 0
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("PAIRING "))
    info = json.loads(line[len("PAIRING "):])
    assert info["mac"] == FAKE_MAC
    assert info["helper_port"] == 47822
    assert info["host_id"] == load_or_create_pairing(p)["host_id"]

    # Turn the helper off: the saved value is reported as 0.
    assert cmd_pairing(build_parser().parse_args(["pairing", "--helper-port", "0"])) == 0
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith("PAIRING "))
    assert json.loads(line[len("PAIRING "):])["helper_port"] == 0
    # Rotating the code keeps the helper setting (0) and the host id.
    assert cmd_pairing(build_parser().parse_args(["pairing", "--rotate"])) == 0
    out = capsys.readouterr().out
    info = json.loads(next(l for l in out.splitlines() if l.startswith("PAIRING "))[8:])
    assert info["helper_port"] == 0 and info["mac"] == FAKE_MAC


def test_pairing_command_rejects_bad_helper_port(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("RC_PAIRING_FILE", str(tmp_path / "pairing.json"))
    assert cmd_pairing(build_parser().parse_args(["pairing", "--helper-port", "70000"])) == 2
    assert "--helper-port must be 0..65535" in capsys.readouterr().out


def test_host_cli_has_helper_port_option():
    args = build_parser().parse_args(["host"])
    assert args.helper_port is None  # None = use the saved value or 47822
    assert build_parser().parse_args(["host", "--helper-port", "0"]).helper_port == 0


def test_detect_mac_returns_none_or_12_hex():
    mac = detect_mac()
    assert mac == "" or (len(mac) == 12 and mac == mac.lower())
    assert normalize_mac(mac) == mac


def test_running_host_picks_up_saved_helper_port_without_restart(tmp_path):
    from remotecontrol.pairing import set_helper_port, sync_pairing

    p = tmp_path / "pairing.json"
    save_pairing(HOST_ID, "a" * 26, p)
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        pairing_path=str(p), stop_on_close=False, mac=FAKE_MAC,
    ))
    try:
        assert h.helper_port == 47822
        assert sync_pairing(h, p) is False  # unchanged file is a no-op
        set_helper_port(0, p)
        assert sync_pairing(h, p) is True
        assert h.helper_port == 0
        assert parse_beacon(h.beacon_message()).helper_port == 0
        set_helper_port(47900, p)
        assert sync_pairing(h, p) is True
        assert h.helper_port == 47900
        # A host started with an explicit --helper-port keeps it.
        h2 = Host(HostConfig(
            port=0, capture="synthetic", injector="recording", verbose=False,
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
