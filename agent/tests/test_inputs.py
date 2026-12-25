"""Input encoding, decoding and dedupe tests."""
from __future__ import annotations

import pytest

from remotecontrol.inputs import (
    EV_CLOSE,
    EV_KEY,
    EV_MOUSE_BUTTON,
    EV_MOUSE_MOVE,
    EV_TEXT,
    EV_WHEEL,
    KEY_RETURN,
    MOD_CTRL,
    MOUSE_LEFT,
    InputDeduper,
    InputEvent,
    decode_input,
    encode_input,
)


@pytest.mark.parametrize(
    "event",
    [
        InputEvent.mouse_move(0, 65535),
        InputEvent.mouse_move(1234, 5678),
        InputEvent.mouse_button(MOUSE_LEFT, True, 100, 200),
        InputEvent.mouse_button(3, False, 100, 200),
        InputEvent.wheel(0, -3),
        InputEvent.wheel(-1, 5),
        InputEvent.key(KEY_RETURN, True, MOD_CTRL),
        InputEvent.key(0x61, False),
        InputEvent.text_event("hello world"),
        InputEvent.close(),
    ],
)
def test_input_roundtrip(event):
    payload = encode_input(42, event)
    seq, decoded = decode_input(payload)
    assert seq == 42
    assert decoded == event


def test_text_truncates_to_64_bytes():
    payload = encode_input(1, InputEvent.text_event("x" * 200))
    seq, decoded = decode_input(payload)
    assert seq == 1
    assert decoded.text == "x" * 64


def test_unknown_type_rejected():
    with pytest.raises(ValueError):
        encode_input(1, InputEvent(type=99))
    with pytest.raises(ValueError):
        decode_input(b"\x01\x00\x00\x00\x63")


def test_short_payload_rejected():
    with pytest.raises(ValueError):
        decode_input(b"\x01")


def test_deduper_in_order_and_duplicates():
    d = InputDeduper()
    assert d.accept(1) is True
    assert d.accept(2) is True
    assert d.accept(2) is False
    assert d.accept(1) is False
    assert d.accept(3) is True


def test_deduper_reorder_within_window():
    d = InputDeduper(window=16)
    assert d.accept(10) is True
    assert d.accept(8) is True   # reordered, still new
    assert d.accept(9) is True
    assert d.accept(8) is False  # duplicate
    assert d.accept(11) is True


def test_deduper_very_old_rejected():
    d = InputDeduper(window=8)
    assert d.accept(100) is True
    assert d.accept(100 - 20) is False
    assert d.accept(101) is True
