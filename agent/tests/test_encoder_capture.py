"""Capture, encoder and decoder tests."""
from __future__ import annotations

import numpy as np

from remotecontrol.capture import SyntheticCapture, create_capture
from remotecontrol.encoder import H264Decoder, H264Encoder
from remotecontrol.host import _contains_idr


def test_synthetic_capture_frames_change_and_match_shape():
    cap = SyntheticCapture(320, 180)
    a = cap.grab()
    b = cap.grab()
    assert a.shape == (180, 320, 3) and a.dtype == np.uint8
    assert not np.array_equal(a, b)


def test_create_capture_synthetic():
    cap = create_capture("synthetic", 160, 90)
    assert (cap.width, cap.height) == (160, 90)
    assert cap.grab().shape == (90, 160, 3)


def test_encoder_decoder_roundtrip_and_low_latency_shape():
    cap = SyntheticCapture(640, 360)
    enc = H264Encoder(640, 360, fps=60, bitrate=2_000_000)
    dec = H264Decoder()

    first_packets = enc.encode(cap.grab())
    assert len(first_packets) == 1
    assert _contains_idr(first_packets[0]) is True

    images = dec.decode(first_packets[0])
    assert len(images) == 1 and images[0].shape == (360, 640, 3)

    # Next frames are P-frames, not keyframes.
    for _ in range(5):
        packets = enc.encode(cap.grab())
        assert len(packets) == 1
        assert _contains_idr(packets[0]) is False
        images = dec.decode(packets[0])
        assert len(images) == 1

    # Quality check on a later frame: mean absolute error must be small.
    ref = cap.grab()
    packets = enc.encode(ref)
    out = dec.decode(packets[0])[-1]
    mae = float(np.mean(np.abs(out.astype(np.int16) - ref.astype(np.int16))))
    assert mae < 30.0, f"decoded frame differs too much (MAE {mae:.1f})"
    enc.close()
    dec.close()


def test_force_keyframe():
    cap = SyntheticCapture(320, 180)
    enc = H264Encoder(320, 180, fps=30, bitrate=1_000_000)
    assert _contains_idr(enc.encode(cap.grab())[0]) is True
    assert _contains_idr(enc.encode(cap.grab())[0]) is False
    enc.force_keyframe()
    assert _contains_idr(enc.encode(cap.grab())[0]) is True
    enc.close()


def test_idr_detection_small_start_code():
    # 3-byte start code followed by NAL type 5 (IDR slice).
    assert _contains_idr(b"\x00\x00\x01\x65" + b"junk") is True
    assert _contains_idr(b"\x00\x00\x00\x01\x41" + b"junk") is False
    assert _contains_idr(b"") is False
