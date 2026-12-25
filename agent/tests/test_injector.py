"""Injector tests. WinSendInput/X11 are environment-gated; data mapping is tested."""
from __future__ import annotations

import sys

import pytest

from remotecontrol.inputs import (
    KEY_DOWN,
    KEY_LEFT,
    KEY_RETURN,
    MOD_CTRL,
    MOUSE_LEFT,
    InputEvent,
)
from remotecontrol.injector import (
    RecordingInjector,
    WinSendInput,
    X11Xdotool,
    build_vk_map,
    create_injector,
)


def test_recording_injector_records_events():
    inj = RecordingInjector()
    e = InputEvent.mouse_move(1, 2)
    inj.apply(e)
    assert inj.events == [e]


def test_create_injector_recording():
    inj = create_injector("recording")
    assert isinstance(inj, RecordingInjector)


def test_vk_map_covers_letters_digits_and_special_keys():
    vk = build_vk_map()
    assert vk[ord("a")] == ord("A") == 0x41
    assert vk[ord("Z")] == 0x5A
    assert vk[ord("5")] == 0x35
    assert vk[KEY_RETURN] == 0x0D
    assert vk[KEY_LEFT] == 0x25
    assert vk[KEY_DOWN] == 0x28
    # F1..F12
    for i in range(12):
        assert vk[0xFFBE + i] == 0x70 + i


@pytest.mark.skipif(sys.platform == "win32", reason="checks non-Windows failure path")
def test_win_injector_requires_windows():
    with pytest.raises(RuntimeError):
        WinSendInput(1920, 1080)


def test_create_injector_unknown_backend():
    with pytest.raises(ValueError):
        create_injector("nope")


def test_x11_injector_requires_display_and_xdotool():
    # In this sandbox neither xdotool nor DISPLAY exists; creation must fail cleanly.
    try:
        X11Xdotool(1920, 1080)
    except RuntimeError:
        return
    pytest.skip("xdotool is available in this environment")
