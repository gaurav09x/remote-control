"""0.6.0 host features: encoder choice, quality presets, instance lock, keep awake."""
from __future__ import annotations

import sys

import numpy as np
import pytest

from remotecontrol.client import PhoneClient
from remotecontrol.encoder import H264Decoder, H264Encoder
from remotecontrol.host import Host, HostConfig
from remotecontrol.pairing import acquire_instance_lock

from .helpers import wait_until


def _frame(w=320, h=200):
    fr = np.zeros((h, w, 3), dtype=np.uint8)
    fr[:, :, 1] = 60
    fr[10:60, 10:60, 2] = 200
    return fr


def test_encoder_auto_encodes_and_decodes():
    enc = H264Encoder(320, 200, 30, 1_000_000, encoder="auto")
    dec = H264Decoder()
    try:
        assert enc.name in {"libx264", "h264_nvenc", "h264_qsv", "h264_amf"}
        pkts = enc.encode(_frame())
        assert pkts and b"".join(pkts)
        frames = dec.decode(b"".join(pkts))
        assert len(frames) >= 1 and frames[-1].shape == (200, 320, 3)
        # Forcing a keyframe produces an IDR (NAL type 5) in the bitstream.
        enc.force_keyframe()
        key = b"".join(enc.encode(_frame()))
        assert b"\x00\x00\x00\x01" in key
    finally:
        enc.close()
        dec.close()


def test_encoder_known_name_and_fallback():
    enc = H264Encoder(160, 120, 30, 500_000, encoder="libx264")
    try:
        assert enc.name == "libx264"
    finally:
        enc.close()
    # A name that cannot work on this machine falls back to libx264.
    enc2 = H264Encoder(160, 120, 30, 500_000, encoder="no_such_encoder")
    try:
        assert enc2.name == "libx264"
    finally:
        enc2.close()


def _host(encoder="libx264", **kw):
    return Host(HostConfig(
        port=0, width=640, height=360, fps=60, bitrate=2_000_000,
        capture="synthetic", injector="recording", verbose=False,
        encoder=encoder, **kw,
    ))


def test_quality_preset_changes_fps_and_bitrate():
    h = _host()
    try:
        assert h.stats_snapshot()["encoder"] == "libx264"
        assert h.stats_snapshot()["quality_fps"] == 60
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            c.set_quality(15, 1_000_000)
            assert wait_until(
                lambda: h.stats_snapshot()["quality_fps"] == 15
                and h.stats_snapshot()["target_bitrate"] == 1_000_000,
                3.0,
            ), h.stats_snapshot()
            stats = c.run(duration_s=2.4, send_inputs=False, ping_every_s=0.5)
            # 15 fps target: about 36 frames in 2.4 s (60 fps would be ~140).
            assert 15 <= stats.frames_received <= 55, stats.frames_received
            assert c.decode_errors == 0
        finally:
            c.close()
    finally:
        h.stop()


@pytest.mark.parametrize("fps,lo,hi", [(20, 28, 65), (30, 48, 95)])
def test_phone_preset_fps_is_really_delivered(fps, lo, hi):
    """Presets 20/30/60 must hit the 60 Hz timer ticks: ~fps frames per second."""
    h = _host()
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        try:
            assert c.connect(3.0)
            c.set_quality(fps, 2_500_000)
            assert wait_until(
                lambda: h.stats_snapshot()["quality_fps"] == fps, 3.0
            ), h.stats_snapshot()
            stats = c.run(duration_s=2.4, send_inputs=False, ping_every_s=0.5)
            assert lo <= stats.frames_received <= hi, (fps, stats.frames_received)
        finally:
            c.close()
    finally:
        h.stop()


def test_wrong_code_gets_hello_reject():
    """Bad HELLO gets a plaintext HELLO_REJECT header so the phone stops retrying."""
    import socket as _socket

    from remotecontrol.crypto import DIR_C2H, derive_master_key
    from remotecontrol.protocol import (
        T_HELLO,
        T_HELLO_REJECT,
        SecureChannel,
        unpack_header,
    )

    h = _host()
    try:
        h.start()
        wrong = "000000" if h.code != "000000" else "111111"
        sess = 0x12345678
        chan = SecureChannel(derive_master_key(wrong, h.host_id), sess, DIR_C2H)
        s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
        s.settimeout(1.0)
        try:
            s.sendto(chan.seal(T_HELLO, b"\x01"), ("127.0.0.1", h.address[1]))
            data, _ = s.recvfrom(65535)
            pkt = unpack_header(data)
            assert pkt.type == T_HELLO_REJECT
            assert pkt.session == sess
        finally:
            s.close()
    finally:
        h.stop()


def test_single_instance_lock(tmp_path):
    p = tmp_path / "host.lock"
    first = acquire_instance_lock(p)
    assert first is not None
    try:
        assert acquire_instance_lock(p) is None
    finally:
        first.close()
    again = acquire_instance_lock(p)
    assert again is not None
    again.close()


def test_keep_awake_toggle():
    from remotecontrol.__main__ import _set_keep_awake

    ok = _set_keep_awake(True)
    _set_keep_awake(False)
    if sys.platform == "win32":
        assert ok is True
    else:
        assert ok is False
