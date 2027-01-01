"""Injector tests. WinSendInput/X11 are environment-gated; data mapping is tested."""
from __future__ import annotations

import sys

import pytest

from remotecontrol.injector import (
    MODIFIER_KEYSYMS,
    MODIFIER_VKS,
    RecordingInjector,
    WinSendInput,
    X11Xdotool,
    build_vk_map,
    create_injector,
    key_sequence,
    modifier_values,
    unicode_key_inputs,
    wheel_inputs,
    x11_wheel_buttons,
)
from remotecontrol.inputs import (
    KEY_DOWN,
    KEY_LEFT,
    KEY_RETURN,
    KEY_TAB,
    MOD_ALT,
    MOD_CTRL,
    MOD_SHIFT,
    MOD_SUPER,
    InputEvent,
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


def test_vk_map_covers_f13_to_f24_and_media_keys():
    # #139: F13..F24 use VK_F13..VK_F24, media keys use the Windows media VKs.
    vk = build_vk_map()
    for i in range(12, 24):
        assert vk[0xFFBE + i] == 0x70 + i
    assert vk[0x1008FF14] == 0xB3  # play/pause
    assert vk[0x1008FF17] == 0xB0  # next
    assert vk[0x1008FF16] == 0xB1  # previous
    assert vk[0x1008FF15] == 0xB2  # stop
    assert vk[0x1008FF12] == 0xAD  # mute
    assert vk[0x1008FF11] == 0xAE  # volume down
    assert vk[0x1008FF13] == 0xAF  # volume up


@pytest.mark.skipif(sys.platform == "win32", reason="checks non-Windows failure path")
def test_win_injector_requires_windows():
    with pytest.raises(RuntimeError):
        WinSendInput(1920, 1080)


def test_modifier_values_in_fixed_order():
    assert modifier_values(0, MODIFIER_VKS) == []
    assert modifier_values(MOD_CTRL, MODIFIER_VKS) == [0x11]
    assert modifier_values(
        MOD_SHIFT | MOD_CTRL | MOD_ALT | MOD_SUPER, MODIFIER_VKS
    ) == [0x10, 0x11, 0x12, 0x5B]


def test_ctrl_c_holds_ctrl_around_c():
    # Ctrl+C: ctrl down, C down ... C up, ctrl up.
    press = key_sequence(0x43, True, MOD_CTRL, MODIFIER_VKS)
    release = key_sequence(0x43, False, MOD_CTRL, MODIFIER_VKS)
    assert press == [(0x11, False), (0x43, False)]
    assert release == [(0x43, True), (0x11, True)]


def test_alt_tab_holds_alt_around_tab():
    vk = build_vk_map()
    tab = vk[KEY_TAB]
    press = key_sequence(tab, True, MOD_ALT, MODIFIER_VKS)
    release = key_sequence(tab, False, MOD_ALT, MODIFIER_VKS)
    assert press == [(0x12, False), (0x09, False)]
    assert release == [(0x09, True), (0x12, True)]


def test_shift_ctrl_combo_presses_modifiers_in_order_and_releases_reverse():
    press = key_sequence(0x41, True, MOD_SHIFT | MOD_CTRL, MODIFIER_VKS)
    release = key_sequence(0x41, False, MOD_SHIFT | MOD_CTRL, MODIFIER_VKS)
    assert press == [(0x10, False), (0x11, False), (0x41, False)]
    assert release == [(0x41, True), (0x11, True), (0x10, True)]


def test_win_and_f_keys_map_to_keysyms_and_vks():
    vk = build_vk_map()
    assert vk[0xFFC2] == 0x74  # F5
    assert MODIFIER_VKS[MOD_SUPER] == 0x5B
    assert MODIFIER_KEYSYMS[MOD_SUPER] == 0xFFEB
    # No modifiers: one plain key event, no modifier strokes.
    assert key_sequence(0x7A, True, 0, MODIFIER_VKS) == [(0x7A, False)]
    assert key_sequence(0x7A, False, 0, MODIFIER_VKS) == [(0x7A, True)]


def test_windows_shortcut_combos():
    # #256: combos used by the shortcuts page map to the right modifier strokes.
    vk = build_vk_map()
    # Win+D: Super down, D down / D up, Super up.
    assert key_sequence(vk[ord("d")], True, MOD_SUPER, MODIFIER_VKS) == [(0x5B, False), (0x44, False)]
    assert key_sequence(vk[ord("d")], False, MOD_SUPER, MODIFIER_VKS) == [(0x44, True), (0x5B, True)]
    # Win+L: lock screen.
    assert key_sequence(vk[ord("l")], True, MOD_SUPER, MODIFIER_VKS) == [(0x5B, False), (0x4C, False)]
    # Win+Shift+S: screen snip.
    assert key_sequence(vk[ord("s")], True, MOD_SUPER | MOD_SHIFT, MODIFIER_VKS) == [
        (0x10, False), (0x5B, False), (0x53, False)
    ]
    # Alt+F4: close window.
    assert key_sequence(vk[0xFFC1], False, MOD_ALT, MODIFIER_VKS) == [(0x73, True), (0x12, True)]


def test_unicode_key_inputs_send_down_then_up_for_each_unit():
    # PR 2: EV_TEXT reaches symbols and non-Latin text on Windows.
    out = unicode_key_inputs("a@")
    assert out == [(ord("a"), 0x0004), (ord("a"), 0x0006), (ord("@"), 0x0004), (ord("@"), 0x0006)]


def test_unicode_key_inputs_cover_non_latin_text():
    out = unicode_key_inputs("é")
    assert out[0] == (0x00E9, 0x0004)
    assert out[1] == (0x00E9, 0x0006)
    # Text above the basic plane goes as two UTF-16 units (surrogate pair).
    emoji = unicode_key_inputs("\U0001F600")
    assert len(emoji) == 4


def test_unicode_key_inputs_skip_control_characters():
    assert unicode_key_inputs("\n\t\x7f") == []


def test_wheel_inputs_use_wheel_and_hwheel():
    # #262 D4: dy uses MOUSEEVENTF_WHEEL, dx uses MOUSEEVENTF_HWHEEL.
    assert wheel_inputs(0, 1) == [(0x0800, 1 << 16)]
    assert wheel_inputs(0, -1) == [(0x0800, 0xFFFF << 16)]
    assert wheel_inputs(1, 0) == [(0x1000, 1 << 16)]
    assert wheel_inputs(-1, 0) == [(0x1000, 0xFFFF << 16)]
    assert wheel_inputs(0, 0) == []
    assert wheel_inputs(2, 3) == [(0x0800, 3 << 16), (0x1000, 2 << 16)]


def test_x11_wheel_buttons_for_both_axes():
    # #262 D4: buttons 4/5 for dy, 6/7 for dx, at most 10 clicks each.
    assert x11_wheel_buttons(0, 2) == ["4", "4"]
    assert x11_wheel_buttons(0, -1) == ["5"]
    assert x11_wheel_buttons(3, 0) == ["7", "7", "7"]
    assert x11_wheel_buttons(-1, 0) == ["6"]
    assert x11_wheel_buttons(0, 0) == []
    assert len(x11_wheel_buttons(20, 0)) == 10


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
