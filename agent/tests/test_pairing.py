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


def test_host_log_path_follows_pairing_file(tmp_path, monkeypatch):
    from remotecontrol.__main__ import host_log_path

    monkeypatch.setenv("RC_PAIRING_FILE", str(tmp_path / "pairing.json"))
    assert host_log_path() == tmp_path / "host.log"


def test_host_log_rotates_over_5_mb(tmp_path):
    from remotecontrol.__main__ import HOST_LOG_MAX_BYTES, rotate_host_log

    log = tmp_path / "host.log"
    log.write_bytes(b"x" * (HOST_LOG_MAX_BYTES + 1))
    rotate_host_log(log)
    assert not log.exists()
    assert (tmp_path / "host.log.1").stat().st_size == HOST_LOG_MAX_BYTES + 1
    log.write_bytes(b"y" * 10)
    rotate_host_log(log)
    assert log.exists() and not (tmp_path / "host.log.1").read_bytes().startswith(b"y")


def test_host_log_hides_pairing_code():
    from io import StringIO

    from remotecontrol.__main__ import _HostLogTee

    console, log = StringIO(), StringIO()
    tee = _HostLogTee(console, log)
    line = 'PAIRING {"host_id": "0011223344556677", "code": "secretcode123"}\n'
    tee.write(line)
    assert console.getvalue() == line
    assert "secretcode123" not in log.getvalue()
    assert '"code": "<redacted>"' in log.getvalue()
    assert "0011223344556677" in log.getvalue()


def test_host_cli_writes_host_log(tmp_path):
    import subprocess

    agent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pairing = tmp_path / "pairing.json"
    env = dict(os.environ, RC_PAIRING_FILE=str(pairing))
    proc = subprocess.run(
        [
            sys.executable, "-m", "remotecontrol", "host",
            "--bind", "127.0.0.1", "--port", "0",
            "--width", "160", "--height", "120", "--fps", "10",
            "--capture", "synthetic", "--injector", "recording",
            "--encoder", "libx264", "--no-keep-awake", "--no-tray",
            "--no-lan-beacon", "--no-helper", "--no-update-check",
            "--duration", "0.5",
        ],
        cwd=agent_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = tmp_path / "host.log"
    assert log.exists()
    text = log.read_text("utf-8")
    assert "PAIRING" in text
    code = read_pairing(pairing)["code"]
    assert code not in text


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


# --- Pairing approval (#58) -------------------------------------------------

from remotecontrol.protocol import (  # noqa: E402
    REJECT_BAD_CODE,
    pack_hello,
    parse_hello_phone,
)


def test_hello_phone_id_roundtrip_and_old_hello_has_none():
    pid = bytes.fromhex("0011223344556677")
    payload = pack_hello(1, (0x21,), pid)
    assert parse_hello_phone(payload) == pid
    assert parse_hello_phone(pack_hello(1, (0x21,))) is None
    with pytest.raises(ValueError):
        pack_hello(1, (0x21,), b"short")


def test_approve_phone_stores_id_and_survives_save(tmp_path):
    p = tmp_path / "pairing.json"
    info = save_pairing("0011223344556677", "a" * 26, p)
    assert pairing_mod.read_approved_phones(p) == []
    assert pairing_mod.approve_phone("0011223344556677", p) == ["0011223344556677"]
    # Approving twice keeps one entry.
    assert pairing_mod.approve_phone("0011223344556677", p) == ["0011223344556677"]
    with pytest.raises(ValueError):
        pairing_mod.approve_phone("xyz", p)
    # A later code rotation keeps the approved phones.
    rotate_code(p)
    assert pairing_mod.read_approved_phones(p) == ["0011223344556677"]
    assert read_pairing(p)["host_id"] == info["host_id"]


def test_unknown_phone_waits_then_connects_after_approval(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    h = _host(p)
    try:
        h.start()
        import threading

        pid = "00112233445566aa"
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(),
                        phone_id_hex=pid, approval_timeout_s=10.0)
        result = {}
        t = threading.Thread(target=lambda: result.setdefault("ok", c.connect(10.0)))
        t.start()
        assert wait_until(lambda: h.pending_approval() is not None, 3.0)
        assert h.pending_approval()["phone_id"] == pid
        # The phone was told to wait, not refused.
        assert wait_until(lambda: c.approval_pending, 3.0)
        assert not c.rejected
        assert h.client_addr is None
        assert h.approve_pending() == pid
        t.join(8.0)
        assert result.get("ok") is True
        assert pairing_mod.read_approved_phones(p) == [pid]
        c.close()
    finally:
        h.stop()


def test_approve_from_file_reaches_running_host(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    h = _host(p)
    try:
        h.start()
        import threading

        pid = "00112233445566dd"
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(),
                        phone_id_hex=pid, approval_timeout_s=10.0)
        result = {}
        t = threading.Thread(target=lambda: result.setdefault("ok", c.connect(10.0)))
        t.start()
        assert wait_until(lambda: h.pending_approval() is not None, 3.0)
        # Like the pairing --approve command while the host is running.
        pairing_mod.approve_phone(pid, p)
        t.join(8.0)
        assert result.get("ok") is True
        assert h.pending_approval() is None
        assert h.approve_pending() is None
        c.close()
    finally:
        h.stop()


def test_approved_phone_connects_without_prompt(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    pid = "00112233445566bb"
    pairing_mod.approve_phone(pid, p)
    h = _host(p)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(),
                        phone_id_hex=pid)
        assert c.connect(3.0)
        assert h.pending_approval() is None
        c.close()
    finally:
        h.stop()


def test_old_phone_without_id_keeps_the_code_flow(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    h = _host(p)
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.phone_id == b""
        assert c.connect(3.0)
        assert h.pending_approval() is None
        c.close()
    finally:
        h.stop()


def test_denied_phone_is_rejected(tmp_path):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    h = _host(p)
    try:
        h.start()
        pid = "00112233445566cc"
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(),
                        phone_id_hex=pid, approval_timeout_s=0.5)
        import threading

        result = {}
        t = threading.Thread(target=lambda: result.setdefault("ok", c.connect(6.0)))
        t.start()
        assert wait_until(lambda: h.pending_approval() is not None, 3.0)
        assert h.deny_pending() == pid
        t.join(8.0)
        assert result.get("ok") is False
        assert c.rejected
        assert c.reject_reason == REJECT_BAD_CODE
        assert pairing_mod.read_approved_phones(p) == []
        assert h.client_addr is None
    finally:
        h.stop()


def test_waiting_phone_is_refused_after_timeout(tmp_path, monkeypatch):
    p = tmp_path / "pairing.json"
    save_pairing("0011223344556677", "a" * 26, p)
    import remotecontrol.host as host_mod

    monkeypatch.setattr(host_mod, "APPROVAL_TIMEOUT_S", 0.3)
    h = _host(p)
    try:
        h.start()
        pid = "00112233445566dd"
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex(),
                        phone_id_hex=pid, approval_timeout_s=1.0)
        assert not c.connect(3.0)
        assert c.rejected
        assert c.reject_reason == REJECT_BAD_CODE
        assert h.pending_approval() is None
    finally:
        h.stop()
