"""Saved pairing: reuse across restarts, rotation, reconnect after close."""
from __future__ import annotations

import base64
import json
import os
import sys
import time

import pytest

from remotecontrol import pairing as pairing_mod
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


def test_rotate_code_from_phone_keeps_session(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    h = _host(p)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.connect(3.0)
        old_code = h.code
        c.request_rotate_code()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and c.rotated_code is None:
            c.poll(0.05)
        assert c.rotated_code is not None and c.rotated_code != old_code
        # The requesting session stays open.
        assert h.client_addr is not None
        assert h.code == c.rotated_code
        # The new code is saved to the pairing file.
        assert read_pairing(p)["code"] == c.rotated_code
        # Old code is rejected for new connections.
        c_old = PhoneClient("127.0.0.1", h.address[1], old_code, h.host_id.hex())
        assert not c_old.connect(0.3)
        # New code connects (and the old session is still alive).
        c_new = PhoneClient("127.0.0.1", h.address[1], c.rotated_code, h.host_id.hex())
        assert c_new.connect(3.0)
        c_new.close()
        c.close()
        assert wait_until(lambda: h.client_addr is None, 2.0)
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


def test_dpapi_format_hides_plain_code(tmp_path, monkeypatch):
    # Fake the protector so the file format is tested on every platform.
    monkeypatch.setattr(
        pairing_mod,
        "_protect_code",
        lambda code: base64.b64encode(code.encode("utf-8")).decode("ascii"),
    )
    monkeypatch.setattr(
        pairing_mod,
        "_unprotect_code",
        lambda blob: base64.b64decode(blob.encode("ascii")).decode("utf-8"),
    )
    p = tmp_path / "pairing.json"
    info = save_pairing("0011223344556677", "a" * 26, p)
    raw = json.loads(p.read_text("utf-8"))
    assert raw["version"] == 2
    assert "code" not in raw and "code_dpapi" in raw
    assert "a" * 26 not in p.read_text("utf-8")
    assert read_pairing(p) == info
    # A new save still reads the old protected code.
    rotated = rotate_code(p)
    assert rotated["code"] != info["code"] and read_pairing(p) == rotated


def test_old_plain_code_file_still_reads(tmp_path):
    p = tmp_path / "pairing.json"
    p.write_text(json.dumps({
        "version": 1,
        "host_id": "0011223344556677",
        "code": "b" * 26,
        "helper_port": 47822,
    }), encoding="utf-8")
    info = read_pairing(p)
    assert info is not None and info["code"] == "b" * 26


def test_bad_dpapi_blob_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(pairing_mod, "_protect_code", lambda code: "not-base64!")
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    assert read_pairing(p) is None


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI needs Windows")
def test_windows_dpapi_roundtrip(tmp_path):
    p = tmp_path / "pairing.json"
    info = save_pairing("0011223344556677", "c" * 26, p)
    text = p.read_text("utf-8")
    assert "code_dpapi" in text
    assert "c" * 26 not in text
    assert read_pairing(p) == info
    assert rotate_code(p)["host_id"] == info["host_id"]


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
