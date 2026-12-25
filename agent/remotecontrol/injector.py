"""Input injection backends.

RecordingInjector : stores events (tests, bench)
WinSendInput      : Windows SendInput through ctypes (real code, UNTESTED here)
X11Xdotool        : X11 through the xdotool command (tested against Xvfb)

Normalized coordinates are 0..65535 across the primary screen.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from typing import List

from .inputs import (
    EV_KEY,
    EV_MOUSE_BUTTON,
    EV_MOUSE_MOVE,
    EV_TEXT,
    EV_WHEEL,
    MOUSE_LEFT,
    MOUSE_MIDDLE,
    MOUSE_RIGHT,
    InputEvent,
)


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

    def __init__(self, width: int, height: int) -> None:
        if shutil.which("xdotool") is None:
            raise RuntimeError("xdotool not found")
        self.width = width
        self.height = height

    def _run(self, *args: str) -> None:
        subprocess.run(["xdotool", *args], check=False, timeout=2)

    def _px(self, event: InputEvent) -> tuple[int, int]:
        return (
            int(event.x * (self.width - 1) / 65535),
            int(event.y * (self.height - 1) / 65535),
        )

    def apply(self, event: InputEvent) -> None:
        if event.type == EV_MOUSE_MOVE:
            x, y = self._px(event)
            self._run("mousemove", str(x), str(y))
        elif event.type == EV_MOUSE_BUTTON:
            x, y = self._px(event)
            self._run("mousemove", str(x), str(y))
            btn = {MOUSE_LEFT: "1", MOUSE_MIDDLE: "2", MOUSE_RIGHT: "3"}.get(event.button, "1")
            self._run("mousedown" if event.pressed else "mouseup", btn)
        elif event.type == EV_WHEEL:
            btn = "4" if event.dy > 0 else "5"
            for _ in range(min(abs(event.dy), 10)):
                self._run("click", btn)
        elif event.type == EV_KEY:
            keysym = f"0x{event.keysym:x}"
            self._run("keydown" if event.pressed else "keyup", keysym)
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
    for i in range(12):
        vk[0xFFBE + i] = 0x70 + i
    return vk


class WinSendInput(Injector):
    """Windows SendInput injector. UNTESTED in the Linux build sandbox."""

    def __init__(self, width: int, height: int) -> None:
        if sys.platform != "win32":
            raise RuntimeError("WinSendInput requires Windows")
        import ctypes

        self._ct = ctypes
        self.width = width
        self.height = height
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

    def _send_key(self, vk: int, up: bool) -> None:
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
        flags = 0x0002 if up else 0
        inp.u.ki = KEYBDINPUT(vk, 0, flags, 0, None)
        self._user32.SendInput(1, self._ct.byref(inp), self._ct.sizeof(INPUT))

    def _abs_xy(self, event: InputEvent) -> tuple[int, int]:
        return int(event.x * 65535 / 65535), int(event.y * 65535 / 65535)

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
            self._send_mouse(0x0800, data=(event.dy & 0xFFFF) << 16)
        elif event.type == EV_KEY:
            vk = self._vk.get(event.keysym)
            if vk:
                self._send_key(vk, up=not event.pressed)
        elif event.type == EV_TEXT:
            for ch in event.text:
                vk = self._vk.get(ord(ch))
                if vk:
                    self._send_key(vk, up=False)
                    self._send_key(vk, up=True)


def create_injector(
    backend: str = "auto", width: int = 1920, height: int = 1080
) -> Injector:
    backend = (backend or "auto").lower()
    if backend == "recording":
        return RecordingInjector()
    if backend == "auto":
        if sys.platform == "win32":
            try:
                return WinSendInput(width, height)
            except Exception:
                return RecordingInjector()
        if sys.platform.startswith("linux"):
            try:
                return X11Xdotool(width, height)
            except Exception:
                return RecordingInjector()
        return RecordingInjector()
    if backend == "win":
        return WinSendInput(width, height)
    if backend == "x11":
        return X11Xdotool(width, height)
    raise ValueError(f"unknown injector backend {backend!r}")
