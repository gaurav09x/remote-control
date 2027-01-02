"""Private mode (#51): on/off state, screen blanker and mute calls, host handler."""
from __future__ import annotations

import sys
import threading
import time
import types

import pytest

from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.injector import RecordingInjector
from remotecontrol.private_mode import (
    PrivateMode,
    _default_blanker,
    _default_muter,
    _LinuxMute,
    _TkBlanker,
)
from remotecontrol.protocol import (
    T_PRIVATE,
    ProtocolError,
    pack_private,
    unpack_private,
)

from .helpers import wait_until


class FakeBlanker:
    def __init__(self):
        self.starts = 0
        self.hides = 0
        self.stop_cb = None

    def start(self, stop_cb):
        self.starts += 1
        self.stop_cb = stop_cb

    def hide(self):
        self.hides += 1


class FakeMuter:
    def __init__(self):
        self.calls = []

    def __call__(self, on):
        self.calls.append(on)


class FakeTkRoot:
    """Records the thread of every tkinter call and ends mainloop on destroy."""

    def __init__(self):
        self.owner = threading.get_ident()
        self.calls = []
        self.destroyed = threading.Event()
        self._after = []
        self.protocol_cb = None

    def _call(self, name):
        self.calls.append((name, threading.get_ident()))

    def title(self, text):
        self._call("title")

    def configure(self, **kwargs):
        self._call("configure")

    def attributes(self, *args):
        self._call("attributes")

    def protocol(self, name, cb):
        self._call("protocol")
        self.protocol_cb = cb

    def after(self, ms, cb, *args):
        self._call("after")
        self._after.append(lambda: cb(*args))
        return "after"

    def mainloop(self):
        self._call("mainloop")
        while not self.destroyed.is_set():
            cbs, self._after = self._after, []
            for cb in cbs:
                cb()
            time.sleep(0.005)

    def destroy(self):
        self._call("destroy")
        self.destroyed.set()


class FakeWidget:
    def __init__(self, root):
        self.root = root
        root.calls.append(("widget", threading.get_ident()))

    def pack(self, **kwargs):
        self.root.calls.append(("pack", threading.get_ident()))


def install_fake_tkinter(monkeypatch):
    roots = []

    def make_root():
        root = FakeTkRoot()
        roots.append(root)
        return root

    module = types.SimpleNamespace(
        Tk=make_root,
        Label=lambda root, **kw: FakeWidget(root),
        Button=lambda root, **kw: FakeWidget(root),
    )
    monkeypatch.setitem(sys.modules, "tkinter", module)
    return roots


def test_tk_blanker_calls_tk_only_from_the_tk_thread(monkeypatch):
    roots = install_fake_tkinter(monkeypatch)
    blanker = _TkBlanker()
    try:
        blanker.start(lambda: None)
        root = roots[0]
        caller = threading.get_ident()
        # hide() runs on the host (network) thread, not on the Tk thread.
        blanker.hide()
        assert root.destroyed.wait(2.0)
        assert root.owner != caller
        # No tkinter call happened on the caller thread: only the Tk thread.
        assert {ident for _, ident in root.calls} == {root.owner}
    finally:
        blanker.hide()


def test_tk_blanker_opens_a_new_window_after_hide(monkeypatch):
    roots = install_fake_tkinter(monkeypatch)
    blanker = _TkBlanker()
    try:
        blanker.start(lambda: None)
        blanker.hide()
        assert roots[0].destroyed.wait(2.0)
        blanker.start(lambda: None)
        assert len(roots) == 2
        blanker.hide()
        assert roots[1].destroyed.wait(2.0)
        assert {ident for _, ident in roots[1].calls} == {roots[1].owner}
    finally:
        blanker.hide()


def test_tk_blanker_stop_callback_on_tk_thread_closes_window(monkeypatch):
    roots = install_fake_tkinter(monkeypatch)
    blanker = _TkBlanker()
    try:
        # The stop button calls hide() on the Tk thread while the window is up.
        blanker.start(blanker.hide)
        root = roots[0]
        root._after.append(root.protocol_cb)
        assert root.destroyed.wait(2.0)
        assert {ident for _, ident in root.calls} == {root.owner}
    finally:
        blanker.hide()


def test_private_payload_roundtrip():
    assert pack_private(True) == b"\x01"
    assert pack_private(False) == b"\x00"
    assert unpack_private(pack_private(True)) is True
    assert unpack_private(pack_private(False)) is False
    with pytest.raises(ProtocolError):
        unpack_private(b"\x01\x00")


def test_private_mode_turns_on_and_off():
    blanker, muter = FakeBlanker(), FakeMuter()
    changes = []
    pm = PrivateMode(blanker=blanker, muter=muter, on_change=changes.append)

    assert pm.active is False
    assert pm.set(False) is False  # already off: no change
    assert changes == []

    assert pm.set(True) is True
    assert pm.active is True
    assert blanker.starts == 1
    assert muter.calls == [True]
    assert changes == [True]

    assert pm.set(True) is False  # already on: no second window
    assert blanker.starts == 1
    assert muter.calls == [True]

    assert pm.set(False) is True
    assert pm.active is False
    assert blanker.hides == 1
    assert muter.calls == [True, False]
    assert changes == [True, False]


def test_stop_button_leaves_private_mode():
    blanker, muter = FakeBlanker(), FakeMuter()
    pm = PrivateMode(blanker=blanker, muter=muter)
    pm.set(True)
    # The window stop button calls this callback.
    assert blanker.stop_cb is not None
    blanker.stop_cb()
    assert pm.active is False
    assert blanker.hides == 1
    assert muter.calls == [True, False]


def test_close_restores_screen_and_mute():
    blanker, muter = FakeBlanker(), FakeMuter()
    pm = PrivateMode(blanker=blanker, muter=muter)
    pm.set(True)
    pm.close()
    assert pm.active is False
    assert blanker.hides == 1
    assert muter.calls[-1] is False


def test_host_turns_private_mode_on_from_phone_and_off_on_disconnect():
    blanker, muter = FakeBlanker(), FakeMuter()
    cfg = HostConfig(
        port=0,
        width=320,
        height=180,
        fps=30,
        bitrate=1_000_000,
        capture="synthetic",
        injector="recording",
        verbose=False,
        private_blanker=blanker,
        private_muter=muter,
    )
    h = Host(cfg)
    h.injector = RecordingInjector()
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            assert h.stats_snapshot()["private"] is False
            c.sock.sendto(c.c2h.seal(T_PRIVATE, pack_private(True)), c.host_addr)
            assert wait_until(lambda: h.stats_snapshot()["private"] is True, 2.0)
            assert blanker.starts == 1
            assert muter.calls == [True]
            # The phone can also turn it off.
            c.sock.sendto(c.c2h.seal(T_PRIVATE, pack_private(False)), c.host_addr)
            assert wait_until(lambda: h.stats_snapshot()["private"] is False, 2.0)
            assert blanker.hides == 1
            assert muter.calls == [True, False]
            # On, then the phone goes away: private mode ends with the session.
            c.sock.sendto(c.c2h.seal(T_PRIVATE, pack_private(True)), c.host_addr)
            assert wait_until(lambda: h.stats_snapshot()["private"] is True, 2.0)
            c.close()
            assert wait_until(lambda: h.stats_snapshot()["private"] is False, 2.0)
            assert blanker.starts == 2
            assert blanker.hides == 2
            assert muter.calls == [True, False, True, False]
        finally:
            c.close()
    finally:
        h.stop()
        assert h.private is False


class FakeRun:
    """Records each tool command. A missing tool raises FileNotFoundError."""

    def __init__(self, missing=(), fail=()):
        self.missing = set(missing)
        self.fail = set(fail)
        self.commands = []

    def __call__(self, args):
        self.commands.append(list(args))
        if args[0] in self.missing:
            raise FileNotFoundError(args[0])
        code = 1 if args[0] in self.fail else 0
        return types.SimpleNamespace(returncode=code)


def test_linux_mute_uses_pactl_for_on_and_off():
    run = FakeRun()
    mute = _LinuxMute(run=run)
    mute(True)
    mute(False)
    assert run.commands == [
        ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"],
        ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"],
    ]


def test_linux_mute_falls_back_to_amixer_when_pactl_is_missing():
    run = FakeRun(missing=("pactl",))
    _LinuxMute(run=run)(True)
    assert run.commands == [
        ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"],
        ["amixer", "-q", "sset", "Master", "mute"],
    ]


def test_linux_mute_keeps_state_and_logs_when_no_tool_works(monkeypatch, tmp_path):
    run = FakeRun(missing=("pactl",), fail=("amixer",))
    log_path = tmp_path / "host.log"
    monkeypatch.setenv("RC_PAIRING_FILE", str(tmp_path / "pairing.json"))
    blanker = FakeBlanker()
    pm = PrivateMode(blanker=blanker, muter=_LinuxMute(run=run))
    assert pm.set(True) is True
    assert pm.active is True
    assert blanker.starts == 1
    assert log_path.exists()
    text = log_path.read_text(encoding="utf-8")
    assert "private mode mute" in text
    assert "amixer failed with code 1" in text
    assert pm.set(False) is True


def test_default_backends_on_linux(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert isinstance(_default_blanker(), _TkBlanker)
    assert isinstance(_default_muter(), _LinuxMute)


def test_default_backends_on_macos_stay_off(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert _default_muter()(True) is None
