"""Saved pairing: reuse across restarts, rotation, reconnect after close."""
from __future__ import annotations

import os

from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.pairing import (
    load_or_create_pairing,
    read_pairing,
    rotate_code,
    save_pairing,
    sync_pairing,
)

from .helpers import wait_until


def test_pairing_created_once_and_reused(tmp_path):
    p = tmp_path / "pairing.json"
    first = load_or_create_pairing(p)
    assert len(first["code"]) == 26
    assert len(first["host_id"]) == 16
    assert read_pairing(p) == first
    assert load_or_create_pairing(p) == first
    if os.name != "nt":
        assert (p.stat().st_mode & 0o777) == 0o600


def test_rotate_changes_code_only(tmp_path):
    p = tmp_path / "pairing.json"
    first = load_or_create_pairing(p)
    second = rotate_code(p)
    assert second["host_id"] == first["host_id"]
    assert second["code"] != first["code"]
    assert read_pairing(p) == second


def test_corrupt_file_is_replaced(tmp_path):
    p = tmp_path / "pairing.json"
    p.write_text("not json", encoding="utf-8")
    info = load_or_create_pairing(p)
    assert read_pairing(p) == info
    p.write_text('{"host_id": "zz", "code": "x"}', encoding="utf-8")
    info2 = load_or_create_pairing(p)
    assert read_pairing(p) == info2


def _host(path):
    return Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        pairing_path=str(path), stop_on_close=False,
    ))


def test_host_uses_saved_pairing_and_survives_client_close(tmp_path):
    p = tmp_path / "pairing.json"
    info = save_pairing("0011223344556677", "a" * 26, p)
    h = _host(p)
    try:
        assert h.host_id.hex() == info["host_id"]
        assert h.code == info["code"]
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.connect(3.0)
        c.close()  # sends EV_CLOSE
        assert wait_until(lambda: h.client_addr is None, 2.0)
        assert not h._stop.is_set(), "host stopped when the client closed"
        assert sync_pairing(h, p) is False  # unchanged code is a no-op

        # A second host start reads the same values from the file.
        h2 = _host(p)
        try:
            assert h2.host_id == h.host_id and h2.code == h.code
        finally:
            h2.stop()

        # Rotate the code: the running host switches and drops the session.
        new = rotate_code(p)
        assert new["host_id"] == info["host_id"] and new["code"] != info["code"]
        assert sync_pairing(h, p) is True
        assert h.code == new["code"]

        c2 = PhoneClient("127.0.0.1", h.address[1], new["code"], new["host_id"])
        assert c2.connect(3.0)
        c2.close()
        assert wait_until(lambda: h.client_addr is None, 2.0)
    finally:
        h.stop()


def test_silent_client_is_dropped_after_idle_timeout(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        pairing_path=str(p), stop_on_close=False, idle_timeout=0.4,
    ))
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.connect(3.0)
        # Simulate a lost close message: the client just goes silent.
        c.sock.close()
        assert wait_until(lambda: h.client_addr is None, 2.0)
        assert not h._stop.is_set()
    finally:
        h.stop()


def test_explicit_code_ignores_pairing_file(tmp_path):
    p = tmp_path / "pairing.json"
    h = Host(HostConfig(
        port=0, capture="synthetic", injector="recording", verbose=False,
        code="424242", pairing_path=str(p),
    ))
    try:
        assert h.code == "424242"
        assert not p.exists()
    finally:
        h.stop()


def test_helper_port_is_saved_and_kept_on_rotate(tmp_path):
    import pytest

    from remotecontrol.pairing import set_helper_port

    p = tmp_path / "pairing.json"
    first = load_or_create_pairing(p)
    assert first["helper_port"] == 47822
    second = set_helper_port(47900, p)
    assert second["helper_port"] == 47900
    assert read_pairing(p)["helper_port"] == 47900
    third = rotate_code(p)
    assert third["helper_port"] == 47900 and third["code"] != second["code"]
    with pytest.raises(ValueError):
        set_helper_port(70000, p)
    assert read_pairing(p)["helper_port"] == 47900
