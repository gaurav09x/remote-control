"""LAN beacon format and the laptop MAC address.

The host broadcasts one UDP datagram on port 47821 every 2 seconds:

    RC1 <host_id> <port> <hostname> <mac> <helper_port>

- host_id: 16 lowercase hex characters (8 bytes).
- port: host UDP port.
- hostname: up to 32 printable characters, no spaces.
- mac: 12 lowercase hex characters, no separators (LAN data only).
- helper_port: wake helper port, or 0 when the helper is off.

Older beacons had only the first three or four fields. The parser accepts
all of these so a new app can read an old host and an old app can read a new
host (it reads only the first fields it knows).
"""
from __future__ import annotations

import re
import uuid
from typing import Optional

from .protocol import WAKE_HELPER_PORT

BEACON_PREFIX = "RC1"
BEACON_PORT = 47821
_MAC_RE = re.compile(r"^[0-9a-f]{12}$")


def lan_mac() -> str:
    """Return the laptop MAC as 12 lowercase hex characters."""
    return f"{uuid.getnode():012x}"


def format_beacon(
    host_id_hex: str,
    port: int,
    hostname: str,
    mac: Optional[str] = None,
    helper_port: int = WAKE_HELPER_PORT,
) -> bytes:
    """Build the beacon payload. Raises ValueError for bad values."""
    host_id_hex = host_id_hex.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{16}", host_id_hex):
        raise ValueError("host_id must be 16 lowercase hex characters")
    if not 0 <= port <= 65535:
        raise ValueError("port out of range")
    if not 0 <= helper_port <= 65535:
        raise ValueError("helper_port out of range")
    mac = lan_mac() if mac is None else mac.strip().lower()
    if not _MAC_RE.match(mac):
        raise ValueError("mac must be 12 lowercase hex characters")
    name = hostname or "windows"
    return f"{BEACON_PREFIX} {host_id_hex} {port} {name} {mac} {helper_port}".encode("ascii")


def parse_beacon(msg: str | bytes) -> Optional[dict]:
    """Parse a beacon with 3, 4, 5 or 6 fields. None if it is not a beacon.

    Returns a dict with host_id, port, hostname, mac, helper_port. Missing
    fields from older beacons are "" and None.
    """
    if isinstance(msg, bytes):
        try:
            text = msg.decode("ascii")
        except UnicodeDecodeError:
            return None
    else:
        text = msg
    parts = text.strip().split()
    if len(parts) < 3 or len(parts) > 6 or parts[0] != BEACON_PREFIX:
        return None
    host_id = parts[1].lower()
    if not re.fullmatch(r"[0-9a-f]{16}", host_id):
        return None
    try:
        port = int(parts[2])
    except ValueError:
        return None
    if not 0 <= port <= 65535:
        return None
    hostname = parts[3] if len(parts) >= 4 else ""
    mac = ""
    helper_port: Optional[int] = None
    if len(parts) >= 5:
        mac = parts[4].lower()
        if not _MAC_RE.match(mac):
            return None
    if len(parts) == 6:
        try:
            helper_port = int(parts[5])
        except ValueError:
            return None
        if not 0 <= helper_port <= 65535:
            return None
    return {
        "host_id": host_id,
        "port": port,
        "hostname": hostname,
        "mac": mac,
        "helper_port": helper_port,
    }
