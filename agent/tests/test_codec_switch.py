"""PR 4: HEVC auto fallback. The host switches codec on T_CODEC_REQ."""
from __future__ import annotations

import struct
import time

from remotecontrol.client import PhoneClient
from remotecontrol.host import Host, HostConfig
from remotecontrol.protocol import (
    CAP_CODEC_SWITCH,
    CODEC_H264,
    CODEC_HEVC,
    CODEC_SWITCH_FAILED,
    CODEC_SWITCH_NOT_SUPPORTED,
    CODEC_SWITCH_OK,
    T_CODEC_REQ,
    pack_codec_req,
    pack_codec_state,
    unpack_codec_req,
    unpack_codec_state,
)


def _host():
    return Host(HostConfig(
        port=0, width=640, height=360, fps=30, bitrate=1_000_000,
        capture="synthetic", injector="recording", verbose=False, encoder="auto",
        lan_beacon=False,
    ))


def test_codec_payload_roundtrip():
    assert pack_codec_req(CODEC_H264) == b"\x01"
    assert pack_codec_req(CODEC_HEVC) == b"\x02"
    assert unpack_codec_req(b"\x02") == CODEC_HEVC
    assert pack_codec_state(CODEC_H264, CODEC_SWITCH_OK) == b"\x01\x00"
    assert unpack_codec_state(b"\x02\x02") == (CODEC_HEVC, CODEC_SWITCH_FAILED)


def _poll_until(c, cond, seconds=3.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        c.poll(0.05)
        if cond():
            return True
    return False


def test_host_switches_hevc_to_h264_and_replies():
    host = _host()
    c = None
    try:
        host.start()
        c = PhoneClient("127.0.0.1", host.address[1], host.code, host.host_id.hex())
        assert c.connect(3.0)
        assert c.video_codec == CODEC_HEVC
        assert c.caps is not None and (c.caps[0] & CAP_CODEC_SWITCH)
        c.request_codec(CODEC_H264)
        assert _poll_until(c, lambda: c.codec_state is not None)
        assert c.codec_state == (CODEC_H264, CODEC_SWITCH_OK)
        assert host.session_caps[1] == (CODEC_H264,)
        # The host keeps streaming with the new codec.
        assert _poll_until(c, lambda: c.stats.frames_received > 0)
    finally:
        if c is not None:
            c.close()
        host.stop()


def test_bad_codec_request_is_rejected():
    host = _host()
    c = None
    try:
        host.start()
        c = PhoneClient("127.0.0.1", host.address[1], host.code, host.host_id.hex(), decode=False)
        assert c.connect(3.0)
        # An unknown codec id (9) is not in the protocol.
        c.sock.sendto(c.c2h.seal(T_CODEC_REQ, b"\x09"), c.host_addr)
        assert _poll_until(c, lambda: c.codec_state is not None)
        assert c.codec_state == (CODEC_HEVC, CODEC_SWITCH_FAILED)
        assert host.encoder.video_codec == "hevc"
        # A repeated request for the current codec succeeds and keeps it.
        c.codec_state = None
        c.request_codec(CODEC_HEVC)
        assert _poll_until(c, lambda: c.codec_state is not None)
        assert c.codec_state == (CODEC_HEVC, CODEC_SWITCH_OK)
        assert host.encoder.video_codec == "hevc"
    finally:
        if c is not None:
            c.close()
        host.stop()


def test_request_without_capability_is_not_supported():
    host = _host()
    c = None
    try:
        host.start()
        c = PhoneClient("127.0.0.1", host.address[1], host.code, host.host_id.hex(), decode=False)
        assert c.connect(3.0)
        # Simulate an old phone: the host did not negotiate the flag.
        host.session_caps = (host.session_caps[0] & ~CAP_CODEC_SWITCH, host.session_caps[1])
        c.request_codec(CODEC_H264)
        assert _poll_until(c, lambda: c.codec_state is not None)
        assert c.codec_state == (CODEC_HEVC, CODEC_SWITCH_NOT_SUPPORTED)
        assert host.encoder.video_codec == "hevc"
    finally:
        if c is not None:
            c.close()
        host.stop()


def test_reply_uses_codec_state_layout():
    # Guard the wire layout the Android side reads.
    codec, status = unpack_codec_state(pack_codec_state(CODEC_H264, CODEC_SWITCH_OK))
    assert (codec, status) == (CODEC_H264, CODEC_SWITCH_OK)
    assert struct.calcsize("<BB") == 2
