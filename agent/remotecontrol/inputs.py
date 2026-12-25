"""Input events and their wire encoding.

An input payload starts with a per-stream `seq` (u32) used for dedupe and
acknowledgement, then a type byte and fixed fields.

Key events use X11 keysym values. The mapping table below covers the keys a
remote desktop needs; the Android client sends the same numeric codes.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Optional, Tuple

EV_MOUSE_MOVE = 1
EV_MOUSE_BUTTON = 2
EV_WHEEL = 3
EV_KEY = 4
EV_TEXT = 5
EV_CLOSE = 6  # client asks host to end the session

# X11 keysyms (portable key codes)
KEY_BACKSPACE = 0xFF08
KEY_TAB = 0xFF09
KEY_RETURN = 0xFF0D
KEY_ESCAPE = 0xFF1B
KEY_HOME = 0xFF50
KEY_LEFT = 0xFF51
KEY_UP = 0xFF52
KEY_RIGHT = 0xFF53
KEY_DOWN = 0xFF54
KEY_PAGE_UP = 0xFF55
KEY_PAGE_DOWN = 0xFF56
KEY_END = 0xFF57
KEY_INSERT = 0xFF63
KEY_DELETE = 0xFFFF
KEY_SHIFT_L = 0xFFE1
KEY_SHIFT_R = 0xFFE2
KEY_CONTROL_L = 0xFFE3
KEY_CONTROL_R = 0xFFE4
KEY_ALT_L = 0xFFE9
KEY_ALT_R = 0xFFEA
KEY_SUPER_L = 0xFFEB
KEY_SUPER_R = 0xFFEC
KEY_F1 = 0xFFBE

MOD_SHIFT = 0x01
MOD_CTRL = 0x02
MOD_ALT = 0x04
MOD_SUPER = 0x08

MOUSE_LEFT = 1
MOUSE_MIDDLE = 2
MOUSE_RIGHT = 3

_HEADER = struct.Struct("<IB")  # seq, type
_TEXT_MAX = 64


@dataclass(frozen=True, slots=True)
class InputEvent:
    type: int
    x: int = 0          # normalized 0..65535
    y: int = 0          # normalized 0..65535
    button: int = 0
    pressed: bool = False
    dx: int = 0
    dy: int = 0
    keysym: int = 0
    modifiers: int = 0
    text: str = ""
    extra: int = 0

    @staticmethod
    def mouse_move(x: int, y: int) -> "InputEvent":
        return InputEvent(type=EV_MOUSE_MOVE, x=x, y=y)

    @staticmethod
    def mouse_button(button: int, pressed: bool, x: int, y: int) -> "InputEvent":
        return InputEvent(type=EV_MOUSE_BUTTON, button=button, pressed=pressed, x=x, y=y)

    @staticmethod
    def wheel(dx: int, dy: int) -> "InputEvent":
        return InputEvent(type=EV_WHEEL, dx=dx, dy=dy)

    @staticmethod
    def key(keysym: int, pressed: bool, modifiers: int = 0) -> "InputEvent":
        return InputEvent(type=EV_KEY, keysym=keysym, pressed=pressed, modifiers=modifiers)

    @staticmethod
    def text_event(text: str) -> "InputEvent":
        return InputEvent(type=EV_TEXT, text=text)

    @staticmethod
    def close() -> "InputEvent":
        return InputEvent(type=EV_CLOSE)


def encode_input(seq: int, event: InputEvent) -> bytes:
    """Encode a sequenced input event. Raises ValueError on bad values."""
    head = _HEADER.pack(seq & 0xFFFFFFFF, event.type)
    t = event.type
    if t == EV_MOUSE_MOVE:
        return head + struct.pack("<HH", event.x, event.y)
    if t == EV_MOUSE_BUTTON:
        return head + struct.pack("<BBHH", event.button, event.pressed & 1, event.x, event.y)
    if t == EV_WHEEL:
        return head + struct.pack("<hh", event.dx, event.dy)
    if t == EV_KEY:
        return head + struct.pack("<HBB", event.keysym, event.pressed & 1, event.modifiers)
    if t == EV_TEXT:
        raw = event.text.encode("utf-8")[:_TEXT_MAX]
        return head + struct.pack("<B", len(raw)) + raw
    if t == EV_CLOSE:
        return head
    raise ValueError(f"unknown input type {t}")


def decode_input(payload: bytes) -> Tuple[int, InputEvent]:
    if len(payload) < _HEADER.size:
        raise ValueError("short input payload")
    seq, t = _HEADER.unpack_from(payload, 0)
    body = payload[_HEADER.size :]
    if t == EV_MOUSE_MOVE:
        x, y = struct.unpack("<HH", body[:4])
        return seq, InputEvent(type=t, x=x, y=y)
    if t == EV_MOUSE_BUTTON:
        button, pressed, x, y = struct.unpack("<BBHH", body[:6])
        return seq, InputEvent(type=t, button=button, pressed=bool(pressed), x=x, y=y)
    if t == EV_WHEEL:
        dx, dy = struct.unpack("<hh", body[:4])
        return seq, InputEvent(type=t, dx=dx, dy=dy)
    if t == EV_KEY:
        keysym, pressed, mods = struct.unpack("<HBB", body[:4])
        return seq, InputEvent(type=t, keysym=keysym, pressed=bool(pressed), modifiers=mods)
    if t == EV_TEXT:
        n = body[0]
        return seq, InputEvent(type=t, text=body[1 : 1 + n].decode("utf-8", "replace"))
    if t == EV_CLOSE:
        return seq, InputEvent(type=t)
    raise ValueError(f"unknown input type {t}")


class InputDeduper:
    """Receiver-side duplicate filter with a small reorder window."""

    def __init__(self, window: int = 256):
        self.window = window
        self.highest = -1
        self.seen = 0

    def accept(self, seq: int) -> bool:
        delta = seq - self.highest
        if delta > 0:
            if delta >= self.window:
                self.seen = 1
            else:
                self.seen = ((self.seen << delta) | 1) & ((1 << self.window) - 1)
            self.highest = seq
            return True
        back = -delta
        if back >= self.window:
            return False
        if self.seen & (1 << back):
            return False
        self.seen |= 1 << back
        return True
