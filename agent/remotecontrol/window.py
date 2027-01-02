"""Desktop host window: pywebview (Edge WebView2) with the D1-D4 screens.

The page is one static HTML string with inline CSS and JS. No CDN, no
network. The page asks ``pywebview.api.state()`` every second for live
values, and calls small API methods for the real actions (rotate the code,
end the session, pause, restart, stop, copy the host id).

The state builder is pure Python and tested on any OS.
"""
from __future__ import annotations

import html
import json
import socket
import sys
import threading
import time
from typing import Optional

from . import __version__
from .webicons import ICONS


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def format_code(code: str) -> str:
    """Group a pairing code in blocks of three: '482917' -> '482 917'."""
    code = (code or "").strip()
    if len(code) == 6 and code.isalnum():
        return f"{code[:3]} {code[3:]}"
    return code


def format_host_id(host_id: str) -> str:
    """16 hex characters shown as four groups of four."""
    h = (host_id or "").strip().lower().replace("-", "")
    return " ".join(h[i:i + 4] for i in range(0, len(h), 4))


def quality_name(fps: int, bitrate: int) -> str:
    """Name for the live fps and bitrate, using the adaptive presets."""
    from .adaptive import QUALITY_STEPS

    best = min(QUALITY_STEPS, key=lambda s: abs(s[0] - fps) + abs(s[1] - bitrate) / 200_000)
    names = {0: "Low", 1: "Balanced", 2: "Sharp"}
    try:
        return names[QUALITY_STEPS.index(best)]
    except ValueError:
        return str(best[0]) + " fps"


def mbps(bitrate: int) -> float:
    return round((bitrate or 0) / 1_000_000, 1)


def qr_rows(info: dict) -> list[str]:
    """QR module rows ('1' dark, '0' light) for the pairing info, or []."""
    from .qr import make_qr_matrix, pairing_payload

    try:
        addr = str(info.get("address", ""))
        host, _, port = addr.rpartition(":")
        port_i = int(port) if port.isdigit() else 47800
        host = host.strip("[]") or "127.0.0.1"
        payload = pairing_payload(
            str(info.get("code", "")), str(info.get("host_id", "")), host,
            port_i, int(info.get("helper_port", 0) or 0), str(info.get("mac", "")),
        )
        matrix = make_qr_matrix(payload.encode("utf-8"))
    except Exception:
        return []
    return ["".join("1" if cell else "0" for cell in row) for row in matrix]


def split_address(address: str) -> tuple[str, str]:
    """'192.168.1.20:47800' -> ('192.168.1.20', '47800')."""
    host, sep, port = (address or "").rpartition(":")
    if not sep:
        return address or "", ""
    return host, port


def _host_name() -> str:
    try:
        name = socket.gethostname()
    except OSError:
        name = ""
    return name or "This laptop"


def _pending_approval(host) -> Optional[dict]:
    """The phone that waits for approval (#58), or None."""
    fn = getattr(host, "pending_approval", None)
    if fn is None:
        return None
    try:
        return fn()
    except Exception:
        return None


def transfer_row(files) -> Optional[dict]:
    """Host window progress row for an active file receive (#138), or None."""
    snap = getattr(files, "progress", None)
    if snap is None:
        return None
    data = snap()
    if not data:
        return None
    size = max(0, int(data.get("size") or 0))
    received = max(0, int(data.get("received") or 0))
    if size:
        received = min(received, size)
    percent = min(100, (received * 100) // size) if size else 0
    return {
        "name": str(data.get("name") or ""),
        "received": received,
        "size": size,
        "percent": percent,
    }


def state_payload(host, *, running: bool = True, keep_awake: Optional[bool] = None,
                  start_at_login: Optional[bool] = None, version: str = __version__,
                  now: Optional[float] = None) -> dict:
    """Build the JSON-safe state the window page shows (D1-D3, D5 values)."""
    info = host.pairing_info()
    snap = host.stats_snapshot()
    cfg = getattr(host, "cfg", None)
    clients = 1 if getattr(host, "client_addr", None) is not None else 0
    paused = bool(getattr(host, "paused", False))

    if not running:
        state = "stopped"
    elif paused:
        state = "paused"
    else:
        state = "connected" if clients else "running"

    detail = snap.get("inputs_detail") or {}
    keys = int(detail.get("keys", 0) or 0)
    texts = int(detail.get("texts", 0) or 0)
    code = format_code(str(info.get("code", "")))
    addr_host, addr_port = split_address(str(info.get("address", "")))
    bitrate = int(snap.get("target_bitrate") or 0)
    width = cfg.width if cfg is not None else 0
    height = cfg.height if cfg is not None else 0

    return {
        "version": version,
        "now": now if now is not None else time.time(),
        "hostName": _host_name(),
        "state": state,
        "running": bool(running),
        "paused": paused,
        "clients": clients,
        "path": snap.get("path") or "",
        "fps": float(snap.get("fps") or 0.0),
        "encodeMs": float(snap.get("avg_encode_ms") or 0.0),
        "captureMs": float(snap.get("avg_capture_ms") or 0.0),
        "mbps": mbps(bitrate),
        "sentMb": round(float(snap.get("bytes_sent") or 0) / 1_000_000, 1),
        "frames": int(snap.get("frames_sent") or 0),
        "inputs": {
            "taps": int(detail.get("left_down", 0) or 0) + int(detail.get("right_down", 0) or 0),
            "moves": int(detail.get("moves", 0) or 0),
            "keys": keys,
            "texts": texts,
            "wheel": int(detail.get("wheel", 0) or 0),
        },
        "pairing": {
            "code": code,
            "hostId": format_host_id(str(info.get("host_id", ""))),
            "hostIdRaw": str(info.get("host_id", "")),
            "address": addr_host,
            "port": addr_port,
            "helperPort": int(info.get("helper_port", 0) or 0),
            "qr": qr_rows(info),
        },
        "config": {
            "bind": cfg.bind if cfg is not None else "",
            # The bound port (a port 0 run picks a free port).
            "port": int(addr_port) if str(addr_port).isdigit() else (cfg.port if cfg is not None else 0),
            "capture": cfg.capture if cfg is not None else "",
            "encoder": str(snap.get("encoder") or (cfg.encoder if cfg is not None else "")),
            "width": width,
            "height": height,
            "fps": int(snap.get("quality_fps") or (cfg.fps if cfg is not None else 0)),
            "bitrate": bitrate,
            "lanBeacon": bool(cfg.lan_beacon) if cfg is not None else False,
            "keepAwake": keep_awake,
            "startAtLogin": start_at_login,
        },
        "quality": quality_name(int(snap.get("quality_fps") or 0), bitrate),
        "update": getattr(host, "update_message", None) or "",
        "screen": f"{width}×{height}" if width and height else "",
        # Pairing approval (#58): a new phone waits for the user, or None.
        "approval": _pending_approval(host),
        # File receive progress (#138): active transfer or None.
        "transfer": transfer_row(getattr(host, "files", None)),
        # Empty and error states (H3): what is missing and the next step.
        "problems": host_problems(
            info, snap, cfg, running=running, helper_port=int(info.get("helper_port", 0) or 0)
        ),
    }


def host_problems(info, snap, cfg, *, running: bool = True, helper_port: int = 0) -> list[dict]:
    """Empty states in common words (H3): one row per gap, with the next step.

    Each row has ``screen`` (the page to open), ``title`` (what is missing)
    and ``text`` (the next step). A healthy host returns an empty list.
    """
    rows: list[tuple[str, str, str]] = []
    if not running:
        rows.append(("status", "The host is stopped.", "Start the host again to let a phone connect."))
    if not str(info.get("address", "")).strip():
        rows.append(("pairing", "No LAN address found.", "Connect the laptop to a network, then open Pairing again."))
    encoder = str(snap.get("encoder") or (cfg.encoder if cfg is not None else "") or "")
    if not encoder:
        rows.append(("settings", "The encoder is not known yet.", "Wait for the first frame, or check the --encoder value."))
    if cfg is not None and not str(cfg.capture or ""):
        rows.append(("settings", "The capture source is not known.", "Start the host with --capture auto or a named source."))
    if cfg is not None and not (cfg.width and cfg.height):
        rows.append(("settings", "The screen size is not known.", "Start the host with --width and --height."))
    if not int(helper_port or 0):
        rows.append(("pairing", "The wake helper is off.", "Start the helper with --helper-port to wake the laptop from the phone."))
    return [{"screen": s, "title": title, "text": text} for s, title, text in rows]


# ---------------------------------------------------------------------------
# Inline SVG icons
# ---------------------------------------------------------------------------
def icon_svg(name: str, size: int = 16) -> str:
    shapes = ICONS.get(name, [])
    body = "".join(
        "<" + tag + " " + " ".join(
            f'{k}="{html.escape(str(v), quote=True)}"' for k, v in attrs.items()
        ) + "/>"
        for tag, attrs in shapes
    )
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" aria-hidden="true">{body}</svg>'
    )


# ---------------------------------------------------------------------------
# Styles (design tokens from the D1-D5 preview)
# ---------------------------------------------------------------------------
CSS = """
:root {
  --bg: #0e1013; --surface: #191c21; --surface-hi: #242830; --line: #2e333c;
  --text: #f2f4f7; --dim: #9ba3af; --accent: #4c8dff; --accent-soft: #1f3358;
  --ok: #3fb950; --warn: #d29922; --danger: #f0555f;
  --r-card: 12px; --r-input: 10px;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { height: 100%; }
body {
  background: var(--bg); color: var(--text); overflow: hidden;
  font-family: Inter, "Segoe UI", system-ui, -apple-system, Roboto, sans-serif;
  font-size: 13.5px; -webkit-font-smoothing: antialiased;
  user-select: none; cursor: default;
}
button { font: inherit; color: inherit; border: none; background: none; cursor: pointer; }
button:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
svg { display: block; flex: 0 0 auto; }
.mono { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; }
.dim { color: var(--dim); }
.row { display: flex; align-items: center; }
.between { justify-content: space-between; }
.spacer { flex: 1; }
.grow { flex: 1; min-width: 0; }
.mt4 { margin-top: 4px; } .mt8 { margin-top: 8px; } .mt12 { margin-top: 12px; }
.hide { display: none !important; }
::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-thumb { background: #2e333c; border-radius: 8px; }
::-webkit-scrollbar-track { background: transparent; }

/* Window frame: the 36 px top bar stands in for the native title bar. */
.app { display: flex; flex-direction: column; height: 100%; }
.tbar { height: 36px; flex: 0 0 36px; background: #0b0d10; border-bottom: 1px solid var(--line); display: flex; align-items: center; gap: 4px; padding: 0 6px 0 14px; }
.tbar .name { font-size: 12px; font-weight: 600; color: var(--dim); display: flex; align-items: center; gap: 8px; }
.wbtn { width: 40px; height: 28px; border-radius: 6px; display: flex; align-items: center; justify-content: center; color: var(--dim); }
.wbtn:hover { background: var(--surface-hi); color: var(--text); }
.wbtn.x:hover { background: #b3262e; color: #fff; }
.wbody { flex: 1; display: flex; min-height: 0; }

/* Sidebar */
.side { width: 216px; flex: 0 0 216px; background: #0c0e11; border-right: 1px solid var(--line); padding: 18px 12px 14px; display: flex; flex-direction: column; }
.brand { display: flex; align-items: center; gap: 10px; padding: 0 6px 16px; }
.brand .nm { font-size: 14px; font-weight: 700; letter-spacing: -0.01em; }
.brand .sub { font-size: 11px; color: var(--dim); line-height: 14px; }
.lap-ic { width: 40px; height: 40px; border-radius: 10px; background: var(--surface-hi); display: flex; align-items: center; justify-content: center; flex: 0 0 40px; color: #cfe0ff; }
.nav { display: flex; flex-direction: column; gap: 2px; }
.navitem { height: 40px; border-radius: 10px; display: flex; align-items: center; gap: 10px; padding: 0 10px; font-size: 13.5px; font-weight: 600; color: var(--dim); width: 100%; text-align: left; }
.navitem:hover { background: rgba(255,255,255,0.04); color: var(--text); }
.navitem.on { background: var(--accent-soft); color: #cfe0ff; }
.side-foot { margin-top: auto; padding: 12px 8px 0; border-top: 1px solid var(--line); }
.hostrow { display: flex; align-items: center; gap: 8px; font-size: 13px; font-weight: 600; }
.dot { width: 8px; height: 8px; border-radius: 50%; flex: 0 0 8px; display: inline-block; }
.dot-ok { background: var(--ok); } .dot-warn { background: var(--warn); } .dot-danger { background: var(--danger); } .dot-mute { background: var(--dim); }

/* Main */
.main { flex: 1; min-width: 0; display: flex; flex-direction: column; overflow: hidden; }
.pagehead { padding: 22px 28px 0; display: flex; align-items: flex-start; gap: 12px; }
.title { font-size: 24px; line-height: 30px; font-weight: 700; letter-spacing: -0.01em; }
.cap { font-size: 12px; line-height: 16px; color: var(--dim); }
.body { font-size: 14px; line-height: 20px; }
.content { flex: 1; min-height: 0; overflow: auto; padding: 18px 28px 24px; display: flex; flex-direction: column; gap: 14px; }
.chip { display: inline-flex; align-items: center; gap: 6px; border-radius: 999px; padding: 5px 10px; font-size: 12px; font-weight: 600; line-height: 16px; background: var(--surface-hi); color: var(--dim); }
.chip-soft { background: var(--accent-soft); color: #cfe0ff; }
.chip-warn { background: rgba(210,153,34,0.16); color: #f0c568; }

/* Cards */
.dcard { background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-card); padding: 16px; }
.dcard.tight { padding: 14px 16px; }
.dhead { font-size: 12px; font-weight: 600; color: var(--dim); letter-spacing: 0.04em; text-transform: uppercase; }
.kv { display: flex; justify-content: space-between; gap: 12px; padding: 7px 0; border-top: 1px solid rgba(46,51,60,0.6); font-size: 13px; }
.kv:first-child { border-top: none; }
.kv .k { color: var(--dim); }
.kv .v { font-weight: 600; text-align: right; }
.statgrid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }
.stat { background: var(--surface); border: 1px solid var(--line); border-radius: var(--r-card); padding: 14px 16px; }
.stat .lab { font-size: 12px; color: var(--dim); display: flex; align-items: center; gap: 6px; }
.stat .num { font-size: 28px; line-height: 34px; font-weight: 700; letter-spacing: -0.02em; margin-top: 6px; font-variant-numeric: tabular-nums; }
.stat .unit { font-size: 13px; font-weight: 600; color: var(--dim); margin-left: 4px; }
.cols { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 14px; }
.col { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
/* H4: keep the two-column layout down to the 1000 px minimum width.
   The side column narrows before anything stacks. */
@media (max-width: 1120px) {
  .cols { grid-template-columns: minmax(0, 1fr) 272px; gap: 12px; }
  .statgrid { gap: 10px; }
  .stat { padding: 12px 14px; }
  .stat .num { font-size: 24px; line-height: 30px; }
}

/* Buttons */
.dbtnrow { display: flex; gap: 10px; align-items: center; }
.dbtn { height: 40px; padding: 0 14px; border-radius: var(--r-input); display: inline-flex; align-items: center; gap: 8px; font-size: 13.5px; font-weight: 600; background: var(--surface-hi); border: 1px solid var(--line); color: var(--text); }
.dbtn:hover { background: #2a2f38; }
.dbtn.pri { background: var(--accent); border-color: var(--accent); color: #fff; }
.dbtn.pri:hover { background: #5c99ff; }
.dbtn.dng { color: #ffb3b8; border-color: #5b2a30; background: rgba(42,21,24,0.6); }
.dbtn.dng:hover { background: rgba(64,28,32,0.8); }
.dbtn.icon { width: 40px; padding: 0; justify-content: center; }
.dbtn[disabled] { opacity: 0.45; cursor: not-allowed; }

/* Pairing (D2) */
.pairgrid { display: grid; grid-template-columns: 300px minmax(0, 1fr); gap: 18px; align-items: start; }
.qrbig { width: 240px; height: 240px; background: #fff; border-radius: 10px; padding: 10px; display: grid; gap: 0; }
/* H4: under 1120 px the QR code shrinks to 160 px and its column to 160 px. */
@media (max-width: 1120px) {
  .pairgrid { grid-template-columns: 160px minmax(0, 1fr); gap: 14px; }
  .qrbig { width: 160px; height: 160px; }
}
.qrbig i { display: block; background: transparent; }
.qrbig i.b { background: #0e1013; }
.qrwrap { display: flex; flex-direction: column; align-items: center; gap: 12px; }
.codebig { font-family: "JetBrains Mono", ui-monospace, Consolas, monospace; font-size: 34px; line-height: 42px; font-weight: 700; letter-spacing: 0.14em; overflow-wrap: anywhere; }
.codebig.long { font-size: 22px; line-height: 30px; letter-spacing: 0.08em; }
.pairside { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
.pairrows { display: flex; flex-direction: column; gap: 7px; }

/* Session (D3) */
.pbar { height: 6px; border-radius: 999px; background: rgba(255,255,255,0.10); overflow: hidden; margin-top: 8px; }
.pbarfill { height: 100%; width: 0%; background: var(--accent); border-radius: 999px; transition: width 240ms ease; }
.vprev { position: relative; height: 240px; background: #000; border-radius: var(--r-card); border: 1px solid var(--line); overflow: hidden; display: flex; align-items: center; justify-content: center; }
.vprev .live { position: absolute; left: 12px; top: 12px; display: inline-flex; align-items: center; gap: 6px; background: rgba(12,14,17,0.8); border: 1px solid var(--line); border-radius: 999px; padding: 5px 10px; font-size: 12px; font-weight: 600; }
.vprev .blank { color: var(--dim); font-size: 13px; text-align: center; padding: 0 24px; }
.vprev .frame { width: 100%; height: 100%; object-fit: contain; display: block; }

/* Settings rows */
.setrow { display: flex; align-items: center; justify-content: space-between; gap: 20px; padding: 14px 0; border-top: 1px solid rgba(46,51,60,0.7); }
.setrow:first-child { border-top: none; }
.setrow .cap { margin-top: 2px; }
.readonly { display: inline-flex; align-items: center; justify-content: center; min-width: 92px; height: 36px; padding: 0 12px; border-radius: var(--r-input); background: var(--surface-hi); border: 1px solid var(--line); font-weight: 600; font-size: 13px; }

/* Empty state rows (H3) */
.prob { padding: 8px 0; border-top: 1px solid rgba(46,51,60,0.7); }
.prob:first-child { border-top: none; padding-top: 0; }
.prob .cap { margin-top: 2px; }

/* Notice line */
.notice { border-radius: var(--r-input); padding: 10px 14px; border: 1px solid #244a33; background: rgba(18,36,26,0.6); color: #a9d9b8; font-size: 12.5px; }
.notice.warn { border-color: #5b4a1f; background: rgba(42,36,18,0.6); color: #f0c568; }

/* Light motion only: BlurText on page open, SpotlightCard on cards, GlareHover
   on primary buttons. No LineWaves. Motion is off on the Session screen and
   when Windows has "reduce motion" / reduced animation turned on. */
@media (prefers-reduced-motion: no-preference) {
  .dcard, .stat { position: relative; }
  .dcard::after, .stat::after {
    content: ""; position: absolute; inset: 0; border-radius: inherit; pointer-events: none;
    opacity: 0; transition: opacity 160ms ease;
    background: radial-gradient(240px circle at var(--mx, 50%) var(--my, 50%), rgba(76,141,255,0.16), transparent 62%);
  }
  .dcard:hover::after, .stat:hover::after { opacity: 1; }
  [data-screen="session"] .dcard::after, [data-screen="session"] .stat::after { display: none; }
  .dbtn { position: relative; overflow: hidden; transition: background 150ms ease, transform 120ms ease; }
  .dbtn:active { transform: scale(0.98); }
  .dbtn.pri::before {
    content: ""; position: absolute; top: -60%; bottom: -60%; width: 46%; left: -70%;
    transform: skewX(-20deg); pointer-events: none;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.32), transparent);
    transition: left 520ms ease;
  }
  .dbtn.pri:hover::before { left: 120%; }
  [data-screen].screen-in .title { animation: blurin 460ms cubic-bezier(0.2, 0.7, 0.2, 1) both; }
  [data-screen="session"].screen-in .title { animation: none; }
  @keyframes blurin {
    from { opacity: 0; filter: blur(8px); transform: translateY(6px); }
    to { opacity: 1; filter: blur(0); transform: none; }
  }
}
"""


# ---------------------------------------------------------------------------
# Page builder
# ---------------------------------------------------------------------------
def page_html(title: str = "Remote Control") -> str:
    """Complete static HTML page for the host window."""
    import re

    from .webui import BODY, SCRIPT

    body = re.sub(
        r"\{i:([A-Za-z0-9]+):(\d+)\}",
        lambda m: icon_svg(m.group(1), int(m.group(2))),
        BODY,
    )
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
        f"<body>{body}<script>{SCRIPT}</script></body></html>"
    )

# ---------------------------------------------------------------------------
# pywebview glue
# ---------------------------------------------------------------------------
class HostBridge:
    """The object pywebview exposes to the page as ``window.pywebview.api``."""

    def __init__(self, host=None, window=None, *, keep_awake=None, start_at_login=None,
                 on_pause=None, on_rotate=None, on_end_session=None,
                 on_restart=None, on_stop=None, on_log=None):
        self._host = host
        self._window = window
        # Public bools only: pywebview exposes public non-callable attributes,
        # and the host object below would make it walk numpy internals.
        self.keep_awake = keep_awake
        self.start_at_login = start_at_login
        self._on_pause = on_pause
        self._on_rotate = on_rotate
        self._on_end_session = on_end_session
        self._on_restart = on_restart
        self._on_stop = on_stop
        self._on_log = on_log

    def state(self) -> dict:
        """Live values for the page; called once per second."""
        if self._host is None:
            return {}
        try:
            return state_payload(
                self._host,
                keep_awake=self.keep_awake,
                start_at_login=self.start_at_login,
            )
        except Exception as exc:  # keep the page alive on a bad read
            return {"error": repr(exc)}

    def show_page(self, name: str) -> dict:
        """Open a screen by name after the tray asks for it."""
        win = self._window
        if win is not None:
            try:
                win.evaluate_js("window.rcGo && window.rcGo(%s)" % json.dumps(name))
            except Exception:
                pass
        return {}

    def rotate_code(self) -> dict:
        if self._on_rotate is not None:
            self._on_rotate()
        elif self._host is not None:
            self._host.rotate_pairing_code()
        return {"message": "New pairing code. A new phone needs this code."}

    def copy_host_id(self) -> dict:
        if self._host is None:
            return {"message": "The host is not ready."}
        host_id = format_host_id(self._host.pairing_info().get("host_id", ""))
        try:
            import tkinter

            root = tkinter.Tk()
            root.withdraw()
            root.clipboard_clear()
            root.clipboard_append(host_id)
            root.update()
            root.destroy()
            return {"message": "Host id copied."}
        except Exception:
            return {"message": "Copy failed. The host id is " + host_id}

    def approve_phone(self) -> dict:
        """Approve the phone that waits (#58)."""
        if self._host is None:
            return {"message": "The host is not ready."}
        pid = self._host.approve_pending()
        if pid is None:
            return {"message": "No phone is waiting for approval."}
        return {"message": "Phone approved. It can connect now."}

    def deny_phone(self) -> dict:
        """Refuse the phone that waits (#58)."""
        if self._host is None:
            return {"message": "The host is not ready."}
        pid = self._host.deny_pending()
        if pid is None:
            return {"message": "No phone is waiting for approval."}
        return {"message": "Phone denied. It cannot connect."}

    def cancel_transfer(self) -> dict:
        """Cancel the file receive that is active (#138)."""
        if self._host is None:
            return {"message": "The host is not ready."}
        files = getattr(self._host, "files", None)
        if files is None:
            return {"message": "No file is arriving."}
        files.cancel()
        return {"message": "File transfer cancelled."}

    def end_session(self) -> dict:
        if self._on_end_session is not None:
            return self._on_end_session()
        if self._host is None:
            return {"message": "The host is not ready."}
        if getattr(self._host, "client_addr", None) is None:
            return {"message": "No phone is connected."}
        self._host._close_session()
        return {"message": "Session ended. The phone must pair again."}

    def toggle_pause(self) -> dict:
        if self._on_pause is not None:
            paused = self._on_pause()
        elif self._host is not None:
            self._host.set_paused(not self._host.paused)
            paused = bool(self._host.paused)
        else:
            paused = False
        return {"message": "Control resumed." if not paused else "Control paused."}

    def window_minimize(self) -> dict:
        if self._window is not None:
            self._window.minimize()
        return {}

    def window_maximize(self) -> dict:
        if self._window is not None:
            try:
                self._window.maximize()
            except Exception:
                pass
        return {}

    def window_hide(self) -> dict:
        """Hide the window to the tray (the host keeps running)."""
        if self._window is not None:
            try:
                self._window.hide()
            except Exception:
                pass
        return {}

    def restart_host(self) -> dict:
        if self._on_restart is not None:
            self._on_restart()
            return {"message": "Host restarts now."}
        return {}

    def stop_host(self) -> dict:
        if self._on_stop is not None:
            self._on_stop()
            return {"message": "Host stops now."}
        return {}


def _window_problem(message: str) -> None:
    """Print a window problem and also append it to host.log."""
    line = f"[host] {message}"
    print(line, flush=True)
    try:
        from .__main__ import host_log_path

        path = host_log_path()
        already = getattr(getattr(sys.stdout, "_log", None), "name", None)
        if already and str(already) == str(path):
            return  # the stdout log tee already writes host.log
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as log:
            log.write(line + "\n")
    except Exception:
        pass


class HostWindow:
    """The pywebview window. WebView2 is the only required runtime.

    The window must be created before ``webview.start()`` and ``start()``
    must run on the main thread (pywebview requirement).
    """

    def __init__(self, host, *, on_pause=None, on_rotate=None, on_end_session=None,
                 on_restart=None, on_stop=None, title: str = "Remote Control",
                 keep_awake: Optional[bool] = None, start_at_login: Optional[bool] = None):
        self.host = host
        self.title = title
        self.keep_awake = keep_awake
        self.start_at_login = start_at_login
        self.bridge = HostBridge(
            host,
            keep_awake=keep_awake, start_at_login=start_at_login,
            on_pause=on_pause, on_rotate=on_rotate, on_end_session=on_end_session,
            on_restart=on_restart, on_stop=on_stop,
        )
        self.window = None
        self._webview = None
        self.close_to_tray = True

    def build(self) -> bool:
        """Create the window object (before webview.start)."""
        try:
            import webview
        except Exception as exc:
            _window_problem(f"window not available: {exc!r}")
            return False
        self._webview = webview
        try:
            win = webview.create_window(
                self.title,
                url=None,
                html=page_html(self.title),
                js_api=self.bridge,
                width=1280,
                height=760,
                min_size=(1000, 620),
                resizable=True,
                background_color="#0E1013",
                confirm_close=False,
                text_select=False,
                zoomable=False,
            )
        except Exception as exc:
            _window_problem(f"window not created: {exc!r}")
            return False
        self.window = win
        self.bridge._window = win
        webview.settings["ALLOW_DOWNLOADS"] = False
        try:
            win.events.closing += self._on_closing
        except Exception:
            pass
        return True

    def _on_closing(self) -> bool:
        """The X button hides the window to the tray; the host keeps running.

        pywebview: `.closing.set()` returns True when a handler returned
        False, and the winforms backend then sets ``args.Cancel = True``.
        So return False to cancel the close (hide to tray) and True to let
        the window close for real. The hide() call waits for the shown
        event, so it runs on a short-lived thread to keep the UI loop free.
        """
        if not self.close_to_tray:
            return True
        win = self.window
        if win is None:
            return True
        threading.Thread(target=self._hide_safe, args=(win,), daemon=True).start()
        return False

    @staticmethod
    def _hide_safe(win) -> None:
        try:
            win.hide()
        except Exception:
            pass

    def start(self, func=None) -> None:
        """Run the GUI loop on the main thread until the window is destroyed.

        ``func`` (if any) runs on a worker thread, as pywebview does.
        """
        if self.window is None or self._webview is None:
            if func is not None:
                func()
            return
        try:
            self._webview.start(func=func, gui="edgechromium")
        except Exception as exc:
            _window_problem(f"window failed: {exc!r}")
            self.window = None
            if func is not None:
                func()
        else:
            self.window = None

    def show(self) -> None:
        """Bring the window back from the tray (safe from other threads)."""
        win = self.window
        if win is None:
            return
        try:
            win.show()
        except Exception:
            pass
        try:
            win.restore()
        except Exception:
            pass

    def close(self) -> None:
        """Destroy the window so webview.start() can return."""
        self.close_to_tray = False
        win = self.window
        if win is None:
            return
        try:
            win.destroy()
        except Exception:
            pass
