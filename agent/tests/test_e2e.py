"""End-to-end tests over real loopback UDP sockets."""
from __future__ import annotations

import time

import pytest

from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.inputs import (
    KEY_RETURN,
    MOUSE_LEFT,
    InputEvent,
)
from remotecontrol.stats import SampleSet

from .helpers import LossyProxy, make_host, wait_until


@pytest.fixture
def host():
    h = make_host(width=640, height=360, fps=30)
    h.start()
    yield h
    h.stop()


def _client(host, code=None, port=None):
    return PhoneClient(
        "127.0.0.1",
        port if port is not None else host.address[1],
        code if code is not None else host.code,
        host.host_id.hex(),
    )


def test_handshake_and_latency_budget(host):
    c = _client(host)
    try:
        assert c.connect(3.0) is True
        assert c.connected
        assert (c.info.width, c.info.height, c.info.fps) == (640, 360, 30)
        assert c.info.handshake_ms < 500

        stats = c.run(duration_s=2.0, send_inputs=False, ping_every_s=0.5)
        assert stats.frames_received >= 40, "stream should deliver about 30 fps"
        assert stats.frames_dropped == 0
        assert stats.keyframes_received >= 1
        assert stats.fps >= 20.0
        e2e = stats.e2e_ms.summary()
        assert e2e["p50"] < 40.0, f"p50 e2e too high on loopback: {e2e}"
        assert e2e["p99"] < 120.0, f"p99 e2e too high on loopback: {e2e}"
        assert stats.decode_ms.summary()["p50"] < 30.0
        assert c.pongs >= 3
        assert c.cursor_updates == 0
        # Decoded image is a valid frame.
        assert c.latest_frame is not None and c.latest_frame.shape == (360, 640, 3)
        print("E2E", SampleSet.fmt(e2e))
    finally:
        c.close()


def test_input_injection_and_cursor_echo(host):
    c = _client(host)
    try:
        assert c.connect(3.0)
        c.send_input(InputEvent.mouse_move(6553, 13107))
        c.send_input(InputEvent.mouse_button(MOUSE_LEFT, True, 6553, 13107))
        c.send_input(InputEvent.mouse_button(MOUSE_LEFT, False, 6553, 13107))
        c.send_input(InputEvent.wheel(0, 3))
        c.send_input(InputEvent.key(KEY_RETURN, True))
        c.send_input(InputEvent.key(KEY_RETURN, False))
        c.send_input(InputEvent.text_event("hi"))

        def injected():
            c.poll(0.01)
            return len(host.injector.events) >= 7

        assert wait_until(injected, 2.0), f"only got {len(host.injector.events)} events"
        types = [e.type for e in host.injector.events]
        assert types[:3] == [1, 2, 2]  # move, button down, button up
        assert host.injector.events[0].x == 6553
        assert host.injector.events[3].dy == 3
        assert host.injector.events[6].text == "hi"

        # Cursor packets come back and input RTT is measured.
        assert wait_until(lambda: c.cursor_updates >= 2 and len(c.stats.input_rtt_ms.values) >= 7, 2.0)
        rtt = c.stats.input_rtt_ms.summary()
        assert rtt["p50"] < 40.0
        assert c.input_lost == 0
        print("INPUT RTT", SampleSet.fmt(rtt))
    finally:
        c.close()


def test_wrong_code_is_rejected(host):
    c = _client(host, code="000000" if host.code != "000000" else "111111")
    try:
        assert c.connect(0.4) is False
        assert not c.connected
    finally:
        c.close()


def test_loss_recovery_requests_keyframe():
    host = make_host(width=640, height=360, fps=30)
    host.start()
    # Drop one fragment of one frame (frame 2). The following frames must
    # trigger a keyframe request, and the stream must recover.
    proxy = LossyProxy(
        host.address,
        drop_fragment_index=1,
        drop_every_nth_frame=2,
        max_drops=1,
    ).start()
    c = _client(host, port=proxy.port)
    try:
        assert c.connect(3.0)
        stats = c.run(duration_s=2.5, send_inputs=False, ping_every_s=1.0)
        assert proxy.dropped > 0, "proxy should have dropped video fragments"
        assert stats.frames_dropped >= 1, "client should detect missing frames"
        assert c.keyframe_requests >= 1, "client should ask for a keyframe after a gap"
        assert wait_until(lambda: host.stats_snapshot()["keyframes_sent"] >= 2, 2.0)
        assert stats.keyframes_received >= 2
        assert stats.frames_received >= 40, "stream should continue after recovery"
        print(
            "LOSS RECOVERY",
            f"dropped_by_proxy={proxy.dropped} frames_dropped={stats.frames_dropped} "
            f"keyframe_requests={c.keyframe_requests} "
            f"keyframes_sent={host.stats_snapshot()['keyframes_sent']} "
            f"received={stats.frames_received}",
        )
    finally:
        c.close()
        proxy.stop()
        host.stop()


def test_reconnect_with_new_session(host):
    c1 = _client(host)
    assert c1.connect(3.0)
    c1.run(duration_s=0.5, send_inputs=False)
    c1.close(send_close=False)  # phone lost the network; host keeps running

    c2 = _client(host)
    try:
        assert c2.connect(3.0)
        st = c2.run(duration_s=0.8, send_inputs=False)
        assert st.frames_received >= 10
    finally:
        c2.close()


def test_client_close_stops_host():
    host = make_host(width=320, height=180, fps=15)
    host.start()
    c = _client(host)
    assert c.connect(3.0)
    c.run(duration_s=0.4, send_inputs=False)
    c.close()
    assert wait_until(lambda: not host._threads or all(not t.is_alive() for t in host._threads), 2.0)
