"""Input injection backends.

RecordingInjector : stores events (tests, bench)
WinSendInput      : Windows SendInput through ctypes (real code, UNTESTED here)
X11Xdotool        : X11 through the xdotool command (tested against Xvfb)

Normalized coordinates are 0..65535 across the shared monitor.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from typing import List

from .inputs import (
    EV_KEY,
    EV_KEY_EXT,
    EV_MOUSE_BUTTON,
    EV_MOUSE_MOVE,
    EV_TEXT,
    EV_WHEEL,
    KEY_ALT_L,
    KEY_CONTROL_L,
    KEY_SHIFT_L,
    KEY_SUPER_L,
    MOD_ALT,
    MOD_CTRL,
    MOD_SHIFT,
    MOD_SUPER,
    MOUSE_LEFT,
    MOUSE_MIDDLE,
    MOUSE_RIGHT,
    InputEvent,
)

# Modifier bit -> Windows virtual-key / X11 keysym. Order: Shift, Ctrl, Alt, Super.
MODIFIER_VKS = {
    MOD_SHIFT: 0x10,
    MOD_CTRL: 0x11,
    MOD_ALT: 0x12,
    MOD_SUPER: 0x5B,
}
MODIFIER_KEYSYMS = {
    MOD_SHIFT: KEY_SHIFT_L,
    MOD_CTRL: KEY_CONTROL_L,
    MOD_ALT: KEY_ALT_L,
    MOD_SUPER: KEY_SUPER_L,
}
_MOD_ORDER = (MOD_SHIFT, MOD_CTRL, MOD_ALT, MOD_SUPER)

MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


def unicode_key_inputs(text: str) -> list[tuple[int, int]]:
    """Windows (wScan, flags) pairs for one EV_TEXT through KEYEVENTF_UNICODE (PR 2).

    SendInput takes one UTF-16 code unit per key event. Each unit goes down
    then up. This reaches symbols and non-Latin text that build_vk_map()
    does not cover. Control characters are skipped: Backspace and Enter
    arrive as EV_KEY.
    """
    out: list[tuple[int, int]] = []
    units = text.encode("utf-16-le")
    for i in range(0, len(units), 2):
        unit = units[i] | (units[i + 1] << 8)
        if unit < 0x20 or unit == 0x7F:
            continue
        out.append((unit, KEYEVENTF_UNICODE))
        out.append((unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    return out


def wheel_inputs(dx: int, dy: int) -> list[tuple[int, int]]:
    """Windows (flags, mouseData) pairs for one WHEEL event (#262 D4)."""
    out: list[tuple[int, int]] = []
    if dy:
        out.append((MOUSEEVENTF_WHEEL, (dy & 0xFFFF) << 16))
    if dx:
        out.append((MOUSEEVENTF_HWHEEL, (dx & 0xFFFF) << 16))
    return out


def x11_wheel_buttons(dx: int, dy: int) -> list[str]:
    """xdotool buttons for one WHEEL event: 4/5 up/down, 6/7 left/right (#262 D4)."""
    out: list[str] = []
    if dy:
        out += ["4" if dy > 0 else "5"] * min(abs(dy), 10)
    if dx:
        out += ["7" if dx > 0 else "6"] * min(abs(dx), 10)
    return out


def modifier_values(modifiers: int, table: dict[int, int]) -> list[int]:
    """Return the key codes for the modifier bits, in a fixed order."""
    return [table[m] for m in _MOD_ORDER if modifiers & m and m in table]


def key_sequence(key: int, pressed: bool, modifiers: int, table: dict[int, int]) -> list[tuple[int, bool]]:
    """Key strokes to hold modifiers around one key event.

    Returns (code, up) pairs. On press the modifiers go down first, then the
    key. On release the key goes up first, then the modifiers. An empty
    modifier byte returns just the key event.
    """
    mods = modifier_values(modifiers, table)
    if pressed:
        return [(m, False) for m in mods] + [(key, False)]
    return [(key, True)] + [(m, True) for m in reversed(mods)]


def screen_point(event: InputEvent, width: int, height: int, left: int, top: int) -> tuple[int, int]:
    """Desktop pixel of an event on the monitor with this size and place."""
    return (
        left + int(event.x * (width - 1) / 65535),
        top + int(event.y * (height - 1) / 65535),
    )


def virtual_desk(pixel: int, start: int, length: int) -> int:
    """SendInput position (0..65535 over all monitors) of the middle of a pixel."""
    return ((pixel - start) * 2 + 1) * 32768 // length


class Injector(ABC):
    @abstractmethod
    def apply(self, event: InputEvent) -> None:
        """Apply one decoded input event to the local desktop."""

    def close(self) -> None:
        pass


class RecordingInjector(Injector):
    def __init__(self) -> None:
        self.events: List[InputEvent] = []

    def apply(self, event: InputEvent) -> None:
        self.events.append(event)


class X11Xdotool(Injector):
    """Uses xdotool. Requires DISPLAY and the xdotool binary."""

    def __init__(self, width: int, height: int, left: int = 0, top: int = 0) -> None:
        if shutil.which("xdotool") is None:
            raise RuntimeError("xdotool not found")
        self.screen = (width, height, left, top)

    def _run(self, *args: str) -> None:
        subprocess.run(["xdotool", *args], check=False, timeout=2)

    def apply(self, event: InputEvent) -> None:
        if event.type == EV_MOUSE_MOVE:
            x, y = screen_point(event, *self.screen)
            self._run("mousemove", str(x), str(y))
        elif event.type == EV_MOUSE_BUTTON:
            x, y = screen_point(event, *self.screen)
            self._run("mousemove", str(x), str(y))
            btn = {MOUSE_LEFT: "1", MOUSE_MIDDLE: "2", MOUSE_RIGHT: "3"}.get(event.button, "1")
            self._run("mousedown" if event.pressed else "mouseup", btn)
        elif event.type == EV_WHEEL:
            for btn in x11_wheel_buttons(event.dx, event.dy):
                self._run("click", btn)
        elif event.type in (EV_KEY, EV_KEY_EXT):
            for code, up in key_sequence(event.keysym, event.pressed, event.modifiers, MODIFIER_KEYSYMS):
                self._run("keyup" if up else "keydown", f"0x{code:x}")
        elif event.type == EV_TEXT:
            self._run("type", "--delay", "0", event.text)


def build_vk_map() -> dict[int, int]:
    """X11 keysym -> Windows virtual-key code. Pure data, unit tested."""
    vk: dict[int, int] = {}
    for ch in "abcdefghijklmnopqrstuvwxyz":
        vk[ord(ch)] = ord(ch.upper())
        vk[ord(ch.upper())] = ord(ch.upper())
    for ch in "0123456789":
        vk[ord(ch)] = ord(ch)
    vk.update(
        {
            0xFF08: 0x08,  # BackSpace
            0xFF09: 0x09,  # Tab
            0xFF0D: 0x0D,  # Return
            0xFF1B: 0x1B,  # Escape
            0xFF50: 0x24,  # Home
            0xFF51: 0x25,  # Left
            0xFF52: 0x26,  # Up
            0xFF53: 0x27,  # Right
            0xFF54: 0x28,  # Down
            0xFF55: 0x21,  # PageUp
            0xFF56: 0x22,  # PageDown
            0xFF57: 0x23,  # End
            0xFF63: 0x2D,  # Insert
            0xFFFF: 0x2E,  # Delete
            0xFFE1: 0x10,  # ShiftL
            0xFFE2: 0x10,  # ShiftR
            0xFFE3: 0x11,  # CtrlL
            0xFFE4: 0x11,  # CtrlR
            0xFFE9: 0x12,  # AltL
            0xFFEA: 0x12,  # AltR
            0xFFEB: 0x5B,  # SuperL
            0xFFEC: 0x5C,  # SuperR
            0xFFBE: 0x70,  # F1
        }
    )
    # F1..F24 -> VK_F1..VK_F24 (#139)
    for i in range(24):
        vk[0xFFBE + i] = 0x70 + i
    # Media keys -> Windows media virtual keys (#139)
    vk.update(
        {
            0x1008FF14: 0xB3,  # XF86AudioPlay -> VK_MEDIA_PLAY_PAUSE
            0x1008FF15: 0xB2,  # XF86AudioStop -> VK_MEDIA_STOP
            0x1008FF16: 0xB1,  # XF86AudioPrev -> VK_MEDIA_PREV_TRACK
            0x1008FF17: 0xB0,  # XF86AudioNext -> VK_MEDIA_NEXT_TRACK
            0x1008FF12: 0xAD,  # XF86AudioMute -> VK_VOLUME_MUTE
            0x1008FF11: 0xAE,  # XF86AudioLowerVolume -> VK_VOLUME_DOWN
            0x1008FF13: 0xAF,  # XF86AudioRaiseVolume -> VK_VOLUME_UP
        }
    )
    return vk


class WinSendInput(Injector):
    """Windows SendInput injector. UNTESTED in the Linux build sandbox."""

    def __init__(self, width: int, height: int, left: int = 0, top: int = 0) -> None:
        if sys.platform != "win32":
            raise RuntimeError("WinSendInput requires Windows")
        import ctypes

        self._ct = ctypes
        self.screen = (width, height, left, top)
        self._user32 = ctypes.windll.user32
        self._vk = build_vk_map()

    def _send_mouse(self, flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> None:
        from ctypes import wintypes

        class MOUSEINPUT(self._ct.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", self._ct.c_void_p),
            ]

        class INPUT(self._ct.Structure):
            class _U(self._ct.Union):
                _fields_ = [("mi", MOUSEINPUT), ("pad", self._ct.c_byte * 32)]

            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        inp = INPUT()
        inp.type = 0
        inp.u.mi = MOUSEINPUT(dx, dy, data, flags, 0, None)
        self._user32.SendInput(1, self._ct.byref(inp), self._ct.sizeof(INPUT))

    def _send_key(self, vk: int, up: bool, scan: int = 0, flags: int | None = None) -> None:
        from ctypes import wintypes

        class KEYBDINPUT(self._ct.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", self._ct.c_void_p),
            ]

        class INPUT(self._ct.Structure):
            class _U(self._ct.Union):
                _fields_ = [("ki", KEYBDINPUT), ("pad", self._ct.c_byte * 32)]

            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        inp = INPUT()
        inp.type = 1
        if flags is None:
            flags = KEYEVENTF_KEYUP if up else 0
        inp.u.ki = KEYBDINPUT(vk, scan, flags, 0, None)
        self._user32.SendInput(1, self._ct.byref(inp), self._ct.sizeof(INPUT))

    def _abs_xy(self, event: InputEvent) -> tuple[int, int]:
        x, y = screen_point(event, *self.screen)
        # SM_X/Y/CX/CYVIRTUALSCREEN, read each time: monitors come and go.
        left, top, width, height = map(self._user32.GetSystemMetrics, (76, 77, 78, 79))
        return virtual_desk(x, left, width), virtual_desk(y, top, height)

    def apply(self, event: InputEvent) -> None:
        if event.type in (EV_MOUSE_MOVE, EV_MOUSE_BUTTON):
            x, y = self._abs_xy(event)
            self._send_mouse(0x0001 | 0x8000 | 0x4000, x, y)  # MOVE|ABSOLUTE|VIRTUALDESK
            if event.type == EV_MOUSE_BUTTON:
                flag = {MOUSE_LEFT: 0x0002, MOUSE_RIGHT: 0x0008, MOUSE_MIDDLE: 0x0020}.get(
                    event.button, 0x0002
                )
                self._send_mouse(flag if event.pressed else flag << 1)
        elif event.type == EV_WHEEL:
            for flags, data in wheel_inputs(event.dx, event.dy):
                self._send_mouse(flags, data=data)
        elif event.type in (EV_KEY, EV_KEY_EXT):
            vk = self._vk.get(event.keysym)
            if vk:
                for code, up in key_sequence(vk, event.pressed, event.modifiers, MODIFIER_VKS):
                    self._send_key(code, up=up)
        elif event.type == EV_TEXT:
            # PR 2: KEYEVENTF_UNICODE reaches symbols and non-Latin text.
            for scan, flags in unicode_key_inputs(event.text):
                self._send_key(0, up=bool(flags & KEYEVENTF_KEYUP), scan=scan, flags=flags)


def create_injector(
    backend: str = "auto", width: int = 1920, height: int = 1080, left: int = 0, top: int = 0
) -> Injector:
    backend = (backend or "auto").lower()
    if backend == "recording":
        return RecordingInjector()
    if backend == "auto":
        if sys.platform == "win32":
            try:
                return WinSendInput(width, height, left, top)
            except Exception:
                return RecordingInjector()
        if sys.platform.startswith("linux"):
            try:
                return X11Xdotool(width, height, left, top)
            except Exception:
                return RecordingInjector()
        return RecordingInjector()
    if backend == "win":
        return WinSendInput(width, height, left, top)
    if backend == "x11":
        return X11Xdotool(width, height, left, top)
    raise ValueError(f"unknown injector backend {backend!r}")
