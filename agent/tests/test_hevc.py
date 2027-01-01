"""Phase 2b: HEVC encoder, H.264 fallback and codec choice per phone."""
from __future__ import annotations

import time

import numpy as np

from remotecontrol import client as client_mod
from remotecontrol.client import PhoneClient
from remotecontrol.encoder import H264Decoder, H264Encoder, contains_hevc_keyframe, contains_idr
from remotecontrol.host import Host, HostConfig, host_codecs_for
from remotecontrol.protocol import CODEC_H264, CODEC_HEVC, pick_codec


def _frame(w=320, h=200):
    fr = np.zeros((h, w, 3), dtype=np.uint8)
    fr[:, :, 1] = 60
    fr[10:60, 10:60, 2] = 200
    return fr


def test_hevc_encoder_roundtrip_and_keyframes():
    enc = H264Encoder(320, 200, 30, 1_000_000, encoder="libx265")
    dec = H264Decoder(codec="hevc")
    try:
        assert enc.name == "libx265" and enc.video_codec == "hevc"
        first = b"".join(enc.encode(_frame()))
        assert contains_hevc_keyframe(first) is True
        assert contains_idr(first) is False
        out = dec.decode(first)
        assert len(out) >= 1 and out[-1].shape == (200, 320, 3)
        second = b"".join(enc.encode(_frame()))
        assert second and contains_hevc_keyframe(second) is False
        assert len(dec.decode(second)) >= 1
    finally:
        enc.close()
        dec.close()


def test_hevc_fallback_to_h264():
    enc = H264Encoder(160, 90, 30, 500_000, encoder="hevc_missing", codec="hevc")
    try:
        assert enc.name == "libx264" and enc.video_codec == "h264"
        assert contains_idr(b"".join(enc.encode(_frame(160, 90)))) is True
    finally:
        enc.close()
    auto = H264Encoder(160, 90, 30, 500_000, encoder="auto", codec="hevc")
    try:
        assert auto.video_codec in ("hevc", "h264")
        assert auto.encode(_frame(160, 90))
    finally:
        auto.close()


def test_hevc_keyframe_detection_bytes():
    # NAL type 19 (IDR_W_RADL): first byte 19 << 1 = 0x26.
    assert contains_hevc_keyframe(b"\x00\x00\x00\x01\x26\x01junk") is True
    # NAL type 20 (IDR_N_LP): 20 << 1 = 0x28. NAL type 21 (CRA): 0x2A.
    assert contains_hevc_keyframe(b"\x00\x00\x01\x28\x01") is True
    assert contains_hevc_keyframe(b"\x00\x00\x01\x2a\x01") is True
    # NAL type 1 (TRAIL_R): 1 << 1 = 0x02, not a keyframe.
    assert contains_hevc_keyframe(b"\x00\x00\x00\x01\x02\x01junk") is False
    assert contains_hevc_keyframe(b"") is False


def test_hevc_qsv_option_forces_real_idr_on_every_keyframe():
    # Without forced_idr, hevc_qsv makes a TRAIL_R picture on a forced
    # keyframe after the first one, so the open self-test and a phone that
    # lost frames get no keyframe.
    from remotecontrol.encoder import ENCODER_OPTIONS
    assert ENCODER_OPTIONS["hevc_qsv"].get("forced_idr") == "1"


def test_pick_codec_and_host_codecs_for():
    assert pick_codec(None) == CODEC_H264
    assert pick_codec((0, (CODEC_H264,))) == CODEC_H264
    assert pick_codec((0, (CODEC_H264, CODEC_HEVC))) == CODEC_HEVC
    assert host_codecs_for("auto") == (CODEC_HEVC, CODEC_H264)
    assert host_codecs_for("hevc_qsv") == (CODEC_HEVC, CODEC_H264)
    assert host_codecs_for("libx264") == (CODEC_H264,)


def _host(verbose=False):
    return Host(HostConfig(
        port=0, width=640, height=360, fps=30, bitrate=1_000_000,
        capture="synthetic", injector="recording", verbose=verbose, encoder="auto",
    ))


def _run_seconds(c, seconds=0.6):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        c.poll(0.05)


def test_python_phone_gets_hevc(capsys):
    h = _host(verbose=True)
    c = None
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.connect(3.0)
        assert c.video_codec == CODEC_HEVC
        assert h.encoder.video_codec == "hevc"
        assert c.decoder is not None and c.decoder.codec_name == "hevc"
        _run_seconds(c)
        assert c.decode_errors == 0
        assert c.stats.frames_received > 0
        assert c.stats.keyframes_received >= 1
        out = capsys.readouterr().out
        assert "client HELLO caps: flags=0x77 codecs=h264,hevc" in out
        assert "session codec: hevc (libx265), FEC on" in out or (
            "session codec: hevc (" in out and "), FEC on" in out
        )
    finally:
        if c is not None:
            c.close()
        h.stop()


def test_h264_only_phone_keeps_h264(monkeypatch):
    monkeypatch.setattr(client_mod, "CLIENT_CODECS", (CODEC_H264,))
    h = _host()
    c = None
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.connect(3.0)
        assert c.video_codec == CODEC_H264
        assert h.encoder.video_codec == "h264"
        assert c.decoder is not None and c.decoder.codec_name == "h264"
        _run_seconds(c)
        assert c.decode_errors == 0
        assert c.stats.frames_received > 0
    finally:
        if c is not None:
            c.close()
        h.stop()
