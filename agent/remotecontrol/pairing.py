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

The file also stores the wake helper port (`helper_port`): 47822 by default,
0 when the helper is off. `pairing --helper-port N` changes it; a running
host and helper pick up the change within about one second.

On Windows the code is stored as `code_dpapi`: a base64 DPAPI blob made with
`CryptProtectData` for the current user, so the file alone does not show the
code. Only the same Windows user can read it again. Old files with a plain
`code` are still read. Other systems keep the plain `code` in the owner-only
file.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import stat
import sys
from pathlib import Path
from typing import Optional

from .crypto import generate_pairing_code, new_host_id
from .protocol import WAKE_HELPER_PORT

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


def _valid_helper_port(value) -> Optional[int]:
    """A saved helper port: 0 (helper off) or 1..65535. None if invalid."""
    if value is None or isinstance(value, bool):
        return None
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    if 0 <= port <= 65535:
        return port
    return None


def _validate(host_id: str, code: str, helper_port=None) -> dict:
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
    port = _valid_helper_port(helper_port)
    if port is None:
        port = WAKE_HELPER_PORT
    return {"host_id": host_id, "code": code, "helper_port": port}


def _dpapi_call(protect: bool, data: bytes) -> bytes:
    """Call Windows DPAPI for this user. Raises OSError on failure."""
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [
        ctypes.POINTER(DATA_BLOB),
        wintypes.LPCWSTR,
        ctypes.POINTER(DATA_BLOB),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB),
    ]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(data, len(data))
    in_blob = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = DATA_BLOB()
    description = "RemoteControl pairing code" if protect else None
    ok = fn(
        ctypes.byref(in_blob),
        description,
        None,
        None,
        None,
        0x01,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI call failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _protect_code(code: str) -> Optional[str]:
    """Return the base64 DPAPI blob for the code, or None if not protected."""
    if sys.platform != "win32":
        return None
    try:
        blob = _dpapi_call(True, code.encode("utf-8"))
    except OSError:
        # Keep pairing working even if DPAPI fails.
        return None
    return base64.b64encode(blob).decode("ascii")


def _unprotect_code(blob: str) -> str:
    """Decrypt a base64 DPAPI blob back to the code. Raises ValueError."""
    if sys.platform != "win32":
        raise ValueError("code_dpapi needs Windows")
    try:
        raw = base64.b64decode(blob.encode("ascii"), validate=True)
        return _dpapi_call(False, raw).decode("utf-8")
    except (binascii.Error, OSError, UnicodeDecodeError) as exc:
        raise ValueError("cannot decrypt code_dpapi") from exc


def read_pairing(path: Optional[Path] = None) -> Optional[dict]:
    """Return the saved pairing, or None if the file is missing or invalid."""
    p = Path(path) if path is not None else default_pairing_path()
    try:
        data = json.loads(p.read_text("utf-8"))
        code = data.get("code")
        if code is None and data.get("code_dpapi") is not None:
            code = _unprotect_code(str(data["code_dpapi"]))
        return _validate(
            str(data.get("host_id", "")),
            str(code or ""),
            data.get("helper_port"),
        )
    except (OSError, ValueError):
        return None


def read_approved_phones(path: Optional[Path] = None) -> list:
    """Phone ids (16 hex chars each) the user approved on this laptop."""
    p = Path(path) if path is not None else default_pairing_path()
    try:
        data = json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return []
    phones = data.get("phones")
    if not isinstance(phones, list):
        return []
    return [str(x).lower() for x in phones if isinstance(x, str)]


def approve_phone(phone_id: str, path: Optional[Path] = None) -> list:
    """Add a phone id to the approved list in pairing.json. Returns the list."""
    p = Path(path) if path is not None else default_pairing_path()
    raw = bytes.fromhex(phone_id)
    if len(raw) != 8:
        raise ValueError("phone_id must be 8 bytes (16 hex characters)")
    phones = read_approved_phones(p)
    pid = raw.hex()
    if pid not in phones:
        phones.append(pid)
        data = json.loads(p.read_text("utf-8"))
        data["phones"] = phones
        tmp = p.with_name(p.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, indent=2) + chr(10))
        os.replace(tmp, p)
    return phones


def save_pairing(
    host_id: str,
    code: str,
    path: Optional[Path] = None,
    helper_port: Optional[int] = None,
) -> dict:
    p = Path(path) if path is not None else default_pairing_path()
    port = _valid_helper_port(helper_port)
    if port is None:
        # Keep the saved helper setting (0 = helper off) when not given.
        old = read_pairing(p)
        port = old["helper_port"] if old else WAKE_HELPER_PORT
    info = _validate(host_id, code, port)
    p.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "version": 2,
        "host_id": info["host_id"],
        "helper_port": info["helper_port"],
    }
    try:
        old_data = json.loads(p.read_text("utf-8"))
        if isinstance(old_data.get("phones"), list):
            record["phones"] = old_data["phones"]
    except (OSError, ValueError):
        pass
    protected = _protect_code(info["code"])
    if protected is not None:
        record["code_dpapi"] = protected
    else:
        record["code"] = info["code"]
    payload = json.dumps(record, indent=2) + "\n"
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


def set_helper_port(port: int, path: Optional[Path] = None) -> dict:
    """Save the wake helper port announced to the phone; 0 = helper off."""
    p = Path(path) if path is not None else default_pairing_path()
    if _valid_helper_port(port) is None:
        raise ValueError("helper_port must be 0..65535")
    info = load_or_create_pairing(p)
    return save_pairing(info["host_id"], info["code"], p, helper_port=int(port))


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
    """Apply a rotated code or a changed helper port from the file to a
    running host. True if anything changed."""
    info = read_pairing(path)
    if info is None or info["host_id"] != host.host_id.hex():
        return False
    changed = host.apply_code(info["code"])
    changed = host.apply_helper_port(info["helper_port"]) or changed
    return changed
