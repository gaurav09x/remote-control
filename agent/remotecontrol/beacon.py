"""LAN beacon: the small UDP broadcast the host sends so the phone can find it.

Format (UDP 47821, broadcast every 2 s, ASCII, space separated):

    RC1 <host_id> <port> <hostname> <mac> <helper_port>

Older hosts sent only the first 3 or 4 fields. `parse_beacon` accepts all of
them: missing fields get default values. The MAC is link-layer data for the
LAN only. It is never sent in wake packets (see docs/PROTOCOL.md).
"""
from __future__ import annotations

import re
import socket
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .protocol import WAKE_HELPER_PORT

BEACON_PORT = 47821
BEACON_MAGIC = "RC1"
DEFAULT_HELPER_PORT = WAKE_HELPER_PORT

_MAC_RE = re.compile(r"^[0-9a-f]{12}$")
_HOST_ID_RE = re.compile(r"^[0-9a-f]{16}$")


@dataclass(frozen=True)
class Beacon:
    host_id: str
    port: int
    hostname: str = ""
    mac: str = ""
    helper_port: int = 0


def normalize_mac(value: str) -> str:
    """Return 12 lowercase hex characters, or "" if the value is not a MAC."""
    text = "".join(ch for ch in str(value or "").lower() if ch in "0123456789abcdef")
    if len(text) != 12 or not _MAC_RE.match(text):
        return ""
    if text in ("000000000000", "ffffffffffff"):
        return ""
    return text


def sanitize_hostname(name: Optional[str] = None) -> str:
    """One beacon token: printable ASCII, no spaces, at most 32 characters."""
    raw = name if name is not None else _default_hostname()
    text = "".join(ch if 33 <= ord(ch) <= 126 else "_" for ch in str(raw))
    return text[:32] or "windows"


def build_beacon(
    host_id: str,
    port: int,
    hostname: Optional[str] = None,
    mac: str = "",
    helper_port: int = DEFAULT_HELPER_PORT,
) -> bytes:
    """Build the 6-field beacon line as ASCII bytes."""
    host = str(host_id).strip().lower()
    if not _HOST_ID_RE.match(host):
        raise ValueError("host_id must be 16 hex characters")
    name = sanitize_hostname(hostname)
    # Unknown MAC (or one that cannot be a real adapter): keep 6 fields with
    # the all-zero placeholder, which parse_beacon and the app treat as none.
    mac_hex = normalize_mac(mac) or "0" * 12
    helper = int(helper_port or 0)
    if not 0 <= helper <= 65535:
        raise ValueError("helper_port must be 0..65535")
    text = f"{BEACON_MAGIC} {host} {int(port)} {name} {mac_hex} {helper}"
    return text.encode("ascii")


def parse_beacon(data) -> Optional[Beacon]:
    """Parse a beacon line (bytes or str). None if it is not a valid beacon."""
    if isinstance(data, (bytes, bytearray)):
        try:
            text = bytes(data).decode("ascii")
        except UnicodeDecodeError:
            return None
    else:
        text = str(data)
    parts = text.strip().split()
    if len(parts) < 3 or parts[0] != BEACON_MAGIC:
        return None
    host_id = parts[1].lower()
    if not _HOST_ID_RE.match(host_id):
        return None
    try:
        port = int(parts[2])
    except ValueError:
        return None
    if not 1 <= port <= 65535:
        return None
    hostname = parts[3] if len(parts) >= 4 else ""
    mac = normalize_mac(parts[4]) if len(parts) >= 5 else ""
    helper_port = 0
    if len(parts) >= 6:
        try:
            helper_port = int(parts[5])
        except ValueError:
            helper_port = 0
        if not 0 <= helper_port <= 65535:
            helper_port = 0
    return Beacon(
        host_id=host_id,
        port=port,
        hostname=hostname,
        mac=mac,
        helper_port=helper_port,
    )


# -- MAC address detection -------------------------------------------------
# The MAC is LAN link-layer data. It is only for the LAN WOL magic packet;
# it is never put in a wake packet and is not needed over Tailscale.

def _default_hostname() -> str:
    try:
        return socket.gethostname() or "windows"
    except OSError:
        return "windows"


def _local_ip() -> str:
    """Best guess of the local IP address used for the default route."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return ""


def _detect_mac_windows() -> str:
    """Pick the MAC of the adapter that holds the default-route local IP."""
    try:
        adapters = _windows_adapters()
    except Exception:
        return ""
    ip = _local_ip()
    # Prefer ethernet (6) and Wi-Fi (71) adapters whose IP matches.
    for want_ip in (True, False):
        for mac, typ, ips, desc in adapters:
            if want_ip and (not ip or ip not in ips):
                continue
            if typ in (6, 71):
                return mac
    # Last resort: any adapter with a usable MAC (skip tunnels/loopback).
    for mac, typ, ips, desc in adapters:
        if typ not in (24, 131):  # loopback, tunnel
            return mac
    return ""


def _windows_adapters():
    """Return [(mac_hex, type, [ips], description)] from GetAdaptersInfo."""
    import ctypes

    class IP_ADDR_STRING(ctypes.Structure):
        pass

    IP_ADDR_STRING._fields_ = [
        ("Next", ctypes.POINTER(IP_ADDR_STRING)),
        ("IpAddress", ctypes.c_char * 16),
        ("IpMask", ctypes.c_char * 16),
        ("Context", ctypes.c_ulong),
    ]

    class IP_ADAPTER_INFO(ctypes.Structure):
        pass

    IP_ADAPTER_INFO._fields_ = [
        ("Next", ctypes.POINTER(IP_ADAPTER_INFO)),
        ("ComboIndex", ctypes.c_ulong),
        ("AdapterName", ctypes.c_char * 260),
        ("Description", ctypes.c_char * 132),
        ("AddressLength", ctypes.c_uint),
        ("Address", ctypes.c_ubyte * 8),
        ("Index", ctypes.c_ulong),
        ("Type", ctypes.c_uint),
        ("DhcpEnabled", ctypes.c_uint),
        ("CurrentIpAddress", ctypes.POINTER(IP_ADDR_STRING)),
        ("IpAddressList", IP_ADDR_STRING),
        ("GatewayList", IP_ADDR_STRING),
        ("DhcpServer", IP_ADDR_STRING),
        ("HaveWins", ctypes.c_int),
        ("PrimaryWinsServer", IP_ADDR_STRING),
        ("SecondaryWinsServer", IP_ADDR_STRING),
        ("LeaseObtained", ctypes.c_long),
        ("LeaseExpires", ctypes.c_long),
    ]

    fn = ctypes.windll.iphlpapi.GetAdaptersInfo
    size = ctypes.c_ulong(15000)
    buf = ctypes.create_string_buffer(size.value)
    ret = fn(ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_INFO)), ctypes.byref(size))
    if ret == 111:  # ERROR_BUFFER_OVERFLOW: size now holds the needed value
        if size.value <= 0 or size.value > 4 * 1024 * 1024:
            return []
        buf = ctypes.create_string_buffer(size.value)
        ret = fn(ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_INFO)), ctypes.byref(size))
    if ret != 0:
        return []

    out = []
    p = ctypes.cast(buf, ctypes.POINTER(IP_ADAPTER_INFO))
    while p:
        info = p.contents
        mac = ""
        if info.AddressLength == 6:
            mac = normalize_mac(bytes(info.Address[:6]).hex())
        ips = []
        cur = ctypes.cast(
            ctypes.addressof(info.IpAddressList), ctypes.POINTER(IP_ADDR_STRING)
        )
        while cur:
            s = cur.contents
            addr = s.IpAddress.decode("ascii", "ignore").strip("\x00 ")
            if addr:
                ips.append(addr)
            if not s.Next:
                break
            cur = s.Next
        if mac:
            desc = info.Description.decode("ascii", "ignore")
            out.append((mac, int(info.Type), ips, desc))
        nxt = info.Next
        p = nxt if bool(nxt) else None
    return out


def _detect_mac_posix() -> str:
    net = Path("/sys/class/net")
    if net.is_dir():
        best = ""
        try:
            entries = sorted(net.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            name = entry.name
            if name == "lo" or name.startswith(
                ("docker", "veth", "br-", "virbr", "tun", "tap", "zt")
            ):
                continue
            try:
                mac = normalize_mac((entry / "address").read_text().strip())
            except OSError:
                continue
            if not mac:
                continue
            try:
                if (entry / "operstate").read_text().strip() != "up":
                    continue
            except OSError:
                pass
            if (entry / "wireless").exists() or name.startswith(("wl", "wlan")):
                return mac
            if not best:
                best = mac
        if best:
            return best
    return ""


def _detect_mac_uuid() -> str:
    """Fallback from uuid.getnode(); reject the random value it may invent."""
    try:
        node = uuid.getnode()
    except Exception:
        return ""
    if (node >> 40) & 1:  # multicast bit set: uuid.getnode made up a random MAC
        return ""
    return normalize_mac(f"{node:012x}")


def detect_mac() -> str:
    """MAC of the main LAN adapter as 12 lowercase hex, or "" if unknown."""
    if sys.platform == "win32":
        return _detect_mac_windows() or _detect_mac_uuid()
    return _detect_mac_posix() or _detect_mac_uuid()
