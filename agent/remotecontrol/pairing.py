"""Saved pairing: the host keeps one host id and one pairing code across runs.

The file lives in the user's private profile:

    Windows: %LOCALAPPDATA%\\RemoteControl\\pairing.json
    Linux/macOS: $XDG_CONFIG_HOME/remotecontrol/pairing.json (or ~/.config/...)

The host id is 8 random bytes (16 hex characters). The code is a 128-bit
random token (26 lowercase base32 characters). Keep the file private: anyone
who reads it can pair with the host.

Rotation: `python -m remotecontrol pairing --rotate` writes a new code and
keeps the host id. A running host reloads the file within about one second,
closes the current session, and accepts only the new code from then on.
"""
from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import Optional

from .crypto import generate_pairing_code, new_host_id

FILENAME = "pairing.json"


def default_pairing_path() -> Path:
    override = os.environ.get("RC_PAIRING_FILE", "").strip()
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "RemoteControl" / FILENAME
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "remotecontrol" / FILENAME


def _validate(host_id: str, code: str) -> dict:
    host_id = host_id.strip().lower()
    code = code.strip()
    try:
        raw = bytes.fromhex(host_id)
    except ValueError as exc:
        raise ValueError("host_id is not hex") from exc
    if len(raw) != 8:
        raise ValueError("host_id must be 8 bytes (16 hex characters)")
    if not 6 <= len(code) <= 64:
        raise ValueError("code must be 6 to 64 characters")
    return {"host_id": host_id, "code": code}


def read_pairing(path: Optional[Path] = None) -> Optional[dict]:
    """Return the saved pairing, or None if the file is missing or invalid."""
    p = Path(path) if path is not None else default_pairing_path()
    try:
        data = json.loads(p.read_text("utf-8"))
        return _validate(str(data.get("host_id", "")), str(data.get("code", "")))
    except (OSError, ValueError):
        return None


def save_pairing(host_id: str, code: str, path: Optional[Path] = None) -> dict:
    info = _validate(host_id, code)
    p = Path(path) if path is not None else default_pairing_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 1, **info}, indent=2) + "\n"
    tmp = p.with_name(p.name + ".tmp")
    # Create the temp file with owner-only permissions where the OS allows it.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, payload.encode("utf-8"))
    finally:
        os.close(fd)
    if os.name != "nt":
        try:
            os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass
    os.replace(tmp, p)
    return info


def load_or_create_pairing(path: Optional[Path] = None) -> dict:
    """Load the saved pairing; create and save a new one on first use."""
    p = Path(path) if path is not None else default_pairing_path()
    info = read_pairing(p)
    if info is not None:
        return info
    return save_pairing(new_host_id().hex(), generate_pairing_code(), p)


def rotate_code(path: Optional[Path] = None) -> dict:
    """Give the host a new pairing code. The host id stays the same."""
    p = Path(path) if path is not None else default_pairing_path()
    info = read_pairing(p)
    host_id = info["host_id"] if info else new_host_id().hex()
    return save_pairing(host_id, generate_pairing_code(), p)


def acquire_instance_lock(path: Optional[Path] = None):
    """Hold an exclusive lock so only one host runs on this pairing file.

    Returns an open file object on success (keep it alive), or None if
    another host already holds the lock. The OS releases the lock if the
    process dies, so a crash never leaves a stale lock.
    """
    p = Path(path) if path is not None else default_pairing_path().with_name("host.lock")
    p.parent.mkdir(parents=True, exist_ok=True)
    f = open(p, "a+")
    try:
        if sys.platform == "win32":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def sync_pairing(host, path: Optional[Path] = None) -> bool:
    """Apply a rotated code from the file to a running host. True if changed."""
    info = read_pairing(path)
    if info is None or info["host_id"] != host.host_id.hex():
        return False
    return host.apply_code(info["code"])
