"""Choice of the shared monitor (#64): capture, pointer mapping and the host option."""
from __future__ import annotations

import sys
import time
import types

import numpy as np
import pytest

from remotecontrol import __main__ as cli
from remotecontrol import capture
from remotecontrol.capture import MonitorError, create_capture, list_monitors
from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.injector import X11Xdotool, screen_point, virtual_desk
from remotecontrol.inputs import InputEvent

# The external screen stands left of the laptop screen and a little higher, so
# its place has negative coordinates, as Windows gives them.
LAPTOP = {"left": 0, "top": 0, "width": 1920, "height": 1080}
EXTERNAL = {"left": -2560, "top": -200, "width": 2560, "height": 1440}
DESK = {"left": -2560, "top": -200, "width": 4480, "height": 1440}


class FakeMss:
    monitors = [DESK, LAPTOP, EXTERNAL]

    def grab(self, region):
        return np.zeros((region["height"], region["width"], 4), dtype=np.uint8)

    def close(self) -> None:
        pass


@pytest.fixture
def two_monitors(monkeypatch):
    """`mss` with two monitors, on a system without DXGI."""
    monkeypatch.setitem(sys.modules, "mss", types.SimpleNamespace(mss=FakeMss))
    monkeypatch.setattr(capture.sys, "platform", "linux")


@pytest.mark.parametrize("backend", ["mss", "auto"])
def test_monitor_reaches_the_capture(two_monitors, backend):
    for number, screen in enumerate([LAPTOP, EXTERNAL]):
        cap = create_capture(backend, monitor=number)
        assert (cap.left, cap.top, cap.width, cap.height) == tuple(screen.values())
    assert create_capture(backend).width == LAPTOP["width"]


@pytest.mark.parametrize("backend", ["mss", "auto"])
@pytest.mark.parametrize("number", [2, -1])
def test_a_monitor_that_is_not_there_is_an_error(two_monitors, backend, number):
    with pytest.raises(MonitorError, match=str(number)):
        create_capture(backend, monitor=number)


def test_monitor_reaches_dxgi(monkeypatch):
    def create(output_idx, output_color):
        screen = [LAPTOP, EXTERNAL][output_idx]
        place = types.SimpleNamespace(left=screen["left"], top=screen["top"])
        output = types.SimpleNamespace(desc=types.SimpleNamespace(DesktopCoordinates=place))
        frame = np.zeros((screen["height"], screen["width"], 3), dtype=np.uint8)
        return types.SimpleNamespace(_output=output, grab=lambda: frame)

    monkeypatch.setitem(sys.modules, "dxcam", types.SimpleNamespace(create=create))
    cap = create_capture("dxgis", monitor=1)
    assert (cap.left, cap.top, cap.width, cap.height) == tuple(EXTERNAL.values())
    with pytest.raises(MonitorError, match="2"):
        create_capture("dxgis", monitor=2)


def test_pointer_lands_on_the_shared_monitor(two_monitors, monkeypatch):
    # X11 has no negative coordinates: here the external screen stands at the right.
    right = {**EXTERNAL, "left": 1920, "top": 0}
    monkeypatch.setattr(FakeMss, "monitors", [DESK, LAPTOP, right])
    monkeypatch.setattr("remotecontrol.injector.shutil.which", lambda name: name)
    host = Host(HostConfig(port=0, capture="mss", injector="x11", encoder="libx264", monitor=1))
    try:
        moves = []
        monkeypatch.setattr(X11Xdotool, "_run", lambda self, *args: moves.append(args))
        for x, y in [(0, 0), (65535, 65535)]:
            host.injector.apply(InputEvent.mouse_move(x, y))
        assert moves == [("mousemove", "1920", "0"), ("mousemove", "4479", "1439")]
    finally:
        host.stop()


def test_windows_desk_position_comes_back_to_the_same_pixel():
    # SendInput with VIRTUALDESK scales 0..65535 over all monitors.
    for screen in (LAPTOP, EXTERNAL):
        for x in (0, 1, 30000, 65534, 65535):
            px, _ = screen_point(InputEvent.mouse_move(x, 0), screen["width"], screen["height"], screen["left"], screen["top"])
            assert screen["left"] <= px < screen["left"] + screen["width"]
            sent = virtual_desk(px, DESK["left"], DESK["width"])
            assert 0 <= sent <= 65535
            assert DESK["left"] + sent * DESK["width"] // 65536 == px


def test_host_option(two_monitors, monkeypatch, capsys):
    seen = []

    class StopHere(Exception):
        pass

    def host(cfg):
        seen.append(cfg.monitor)
        raise StopHere

    args = ["host", "--code", "123456", "--capture", "mss", "--injector", "recording", "--port", "0"]
    with monkeypatch.context() as patched:
        patched.setattr(cli, "Host", host)
        for more in ([], ["--monitor", "1"]):
            with pytest.raises(StopHere):
                cli.main(args + more)
    assert seen == [0, 1]

    assert cli.main(args + ["--monitor", "2"]) == 2
    assert "--monitor" in capsys.readouterr().out


def test_list_monitors(two_monitors):
    mons = list_monitors("mss")
    assert mons == [
        {"width": 1920, "height": 1080, "primary": True},
        {"width": 2560, "height": 1440, "primary": False},
    ]
    # The synthetic capture has no screens: report its own size.
    assert list_monitors("synthetic", 800, 600) == [
        {"width": 800, "height": 600, "primary": True}
    ]


def test_phone_lists_and_picks_a_monitor(two_monitors):
    host = Host(HostConfig(
        port=0, capture="mss", injector="recording", encoder="libx264",
        verbose=False, lan_beacon=False,
    ))
    def poll_until(cond):
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            c.poll(0.05)
            if cond():
                return True
        return False

    try:
        host.start()
        c = PhoneClient("127.0.0.1", host.address[1], host.code, host.host_id.hex(), decode=False)
        assert c.connect(3.0)
        assert (host.width, host.height) == (1920, 1080)
        c.request_monitors()
        assert poll_until(lambda: c.monitors is not None)
        current, mons = c.monitors
        assert current == 0
        assert mons == [(1920, 1080, True), (2560, 1440, False)]

        c.select_monitor(1)
        assert poll_until(lambda: c.monitors is not None and c.monitors[0] == 1)
        assert (host.width, host.height) == (2560, 1440)
        assert c.monitors[1] == [(1920, 1080, True), (2560, 1440, False)]
        assert host._monitor == 1
        # A bad index leaves the current monitor in place.
        c.monitors = None
        c.select_monitor(5)
        assert poll_until(lambda: c.monitors is not None)
        assert c.monitors[0] == 1
        assert (host.width, host.height) == (2560, 1440)
        c.close()
    finally:
        host.stop()


def test_capture_size_switch_and_native():
    host = Host(HostConfig(
        port=0, width=640, height=360, fps=30, bitrate=1_000_000,
        capture="synthetic", injector="recording", encoder="libx264",
        verbose=False, lan_beacon=False,
    ))
    def poll_until(cond):
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            c.poll(0.05)
            if cond():
                return True
        return False

    try:
        host.start()
        c = PhoneClient("127.0.0.1", host.address[1], host.code, host.host_id.hex(), decode=False)
        assert c.connect(3.0)
        assert c.caps is not None and (c.caps[0] & 0x40)
        c.request_capture_size(1280, 720)
        assert poll_until(lambda: c.capture_size is not None)
        assert c.capture_size == (1280, 720, 0)
        assert (host.width, host.height) == (1280, 720)
        c.capture_size = None
        c.request_capture_size(0, 0)
        assert poll_until(lambda: c.capture_size is not None)
        assert c.capture_size == (640, 360, 0)
        assert (host.width, host.height) == (640, 360)
        c.capture_size = None
        c.request_capture_size(300, 300)
        assert poll_until(lambda: c.capture_size is not None)
        assert c.capture_size == (640, 360, 2)
        assert (host.width, host.height) == (640, 360)
        c.close()
    finally:
        host.stop()


def test_capture_size_switch_keeps_the_capture_source(two_monitors, monkeypatch):
    """A size switch wraps the open source and must not open or close it again.

    A second DXGI camera on the same output crashes the host."""
    from remotecontrol import host as host_mod

    real = host_mod.create_capture
    calls = []

    def counting(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(host_mod, "create_capture", counting)
    host = Host(HostConfig(
        port=0, width=1920, height=1080, fps=30, bitrate=1_000_000,
        capture="mss", injector="recording", encoder="libx264",
        verbose=False, lan_beacon=False,
    ))
    closed = []
    base = host._base_capture
    original_close = base.close

    def close():
        closed.append(True)
        original_close()

    monkeypatch.setattr(base, "close", close)

    def poll_until(cond):
        # The capture thread holds the pipeline lock for each grab. On a slow
        # CI runner this can delay one size switch for several seconds, so
        # wait longer; the result is still checked below.
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            c.poll(0.05)
            if cond():
                return True
        return False

    try:
        host.start()
        c = PhoneClient("127.0.0.1", host.address[1], host.code, host.host_id.hex(), decode=False)
        assert c.connect(3.0)
        for want in [(1280, 720), (1920, 1080), (1280, 720), (0, 0), (1920, 1080)]:
            c.capture_size = None
            c.request_capture_size(*want)
            assert poll_until(lambda: c.capture_size is not None)
            size = want if want != (0, 0) else (1920, 1080)
            assert c.capture_size == (size[0], size[1], 0)
            assert (host.width, host.height) == size
        # The source was created once and was never closed by a switch.
        assert len(calls) == 1
        assert closed == []
        c.close()
    finally:
        host.stop()


def test_probe_reason_uses_the_last_error_line():
    nl = chr(10)
    text = "line one" + nl + "RuntimeError: no frame" + nl
    assert capture._probe_reason(1, text) == "RuntimeError: no frame"


def test_probe_reason_reports_a_crash_code_without_text():
    assert "0xC0000409" in capture._probe_reason(0xC0000409, "")


def test_dxgi_probe_keeps_the_child_reason(monkeypatch):
    def run(*args, **kwargs):
        return types.SimpleNamespace(returncode=1, stderr="RuntimeError: DXGI gave no frame")

    monkeypatch.setattr(capture.subprocess, "run", run)
    monkeypatch.setattr(capture, "_DXGI_PROBE", {})
    ok, reason = capture.dxgi_probe(0)
    assert not ok and reason == "RuntimeError: DXGI gave no frame"
    assert capture.dxgi_available(0) is False


def test_dxgi_probe_reports_a_timeout(monkeypatch):
    def run(*args, **kwargs):
        raise capture.subprocess.TimeoutExpired(args[0], 15)

    monkeypatch.setattr(capture.subprocess, "run", run)
    monkeypatch.setattr(capture, "_DXGI_PROBE", {})
    ok, reason = capture.dxgi_probe(2)
    assert not ok and "15 s" in reason


def test_auto_capture_says_why_it_uses_mss(monkeypatch, capsys):
    class FakeMss:
        def __init__(self, monitor):
            self.width = self.height = 16

    monkeypatch.setattr(capture.sys, "platform", "win32")
    monkeypatch.setattr(capture, "dxgi_probe", lambda monitor: (False, "RuntimeError: DXGI gave no frame"))
    monkeypatch.setattr(capture, "MssCapture", FakeMss)
    cap = create_capture("auto", 16, 16, 0)
    assert isinstance(cap, FakeMss)
    out = capsys.readouterr().out
    assert "DXGI gave no frame" in out and "mss" in out and "monitor 0" in out


def test_auto_capture_says_nothing_when_dxgi_works(monkeypatch, capsys):
    class FakeDxgi:
        def __init__(self, monitor):
            self.width = self.height = 16

    monkeypatch.setattr(capture.sys, "platform", "win32")
    monkeypatch.setattr(capture, "dxgi_probe", lambda monitor: (True, ""))
    monkeypatch.setattr(capture, "DxgiCapture", FakeDxgi)
    cap = create_capture("auto", 16, 16, 0)
    assert isinstance(cap, FakeDxgi)
    assert capsys.readouterr().out == ""
