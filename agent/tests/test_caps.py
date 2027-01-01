"""Phase 1 protocol v2 foundation: capability block, reject reason, Hello helpers."""
from __future__ import annotations

import socket as _socket

from remotecontrol.client import PhoneClient
from remotecontrol.crypto import DIR_C2H, DIR_H2C, derive_master_key
from remotecontrol.host import Host, HostConfig
from remotecontrol.protocol import (
    CAP_AUDIO,
    CAP_CAPTURE_SIZE,
    CAP_CODEC_SWITCH,
    CAP_FEC,
    CAP_FEEDBACK,
    CAP_REJECT_REASON,
    CAPS_HEAD_SIZE,
    CODEC_H264,
    CODEC_HEVC,
    HEADER_SIZE,
    PROTO_VERSION,
    REJECT_BAD_CODE,
    REJECT_IN_USE,
    T_HELLO,
    T_HELLO_ACK,
    T_HELLO_REJECT,
    ProtocolError,
    SecureChannel,
    negotiate_caps,
    pack_caps,
    pack_hello,
    pack_hello_ack,
    pack_reject_reason,
    parse_hello,
    parse_reject_reason,
    unpack_caps,
    unpack_header,
    unpack_hello_ack,
)


def _host():
    return Host(HostConfig(
        port=0, width=640, height=360, fps=30, bitrate=1_000_000,
        capture="synthetic", injector="recording", verbose=False,
        encoder="libx264",
    ))


def test_caps_roundtrip():
    raw = pack_caps(CAP_FEEDBACK | CAP_AUDIO, (CODEC_HEVC, CODEC_H264))
    assert len(raw) == CAPS_HEAD_SIZE + 2
    assert unpack_caps(raw) == (CAP_FEEDBACK | CAP_AUDIO, (CODEC_HEVC, CODEC_H264))


def test_unpack_caps_rejects_bad_blocks():
    assert unpack_caps(b"") is None
    assert unpack_caps(b"\x01\x02") is None
    good = pack_caps(CAP_FEEDBACK, (CODEC_H264,))
    assert unpack_caps(good[:-1]) is None  # codec list cut short
    bad_version = bytes([good[0] + 1]) + good[1:]
    assert unpack_caps(bad_version) is None
    assert unpack_caps(pack_caps(CAP_FEEDBACK, ())) == (CAP_FEEDBACK, ())


def test_hello_old_and_new_payloads_parse():
    assert parse_hello(b"\x01") == (PROTO_VERSION, None)  # old phone
    version, caps = parse_hello(pack_hello())
    assert version == PROTO_VERSION
    assert caps[0] == CAP_FEEDBACK | CAP_REJECT_REASON
    assert caps[1] == (CODEC_H264,)
    assert parse_hello(b"") == (0, None)


def test_hello_ack_old_and_new_payloads_parse():
    old = pack_hello_ack(1280, 720, 60)
    assert len(old) == 7
    assert unpack_hello_ack(old) == (1280, 720, 60, None)
    new = pack_hello_ack(1280, 720, 60, (CAP_REJECT_REASON, (CODEC_H264,)))
    assert unpack_hello_ack(new) == (1280, 720, 60, (CAP_REJECT_REASON, (CODEC_H264,)))
    try:
        unpack_hello_ack(b"\x00" * 6)
        raise AssertionError("short hello ack must fail")
    except ProtocolError:
        pass


def test_negotiate_caps_intersection():
    assert negotiate_caps(None, CAP_REJECT_REASON, (CODEC_H264,)) is None
    chosen = negotiate_caps(
        (CAP_FEEDBACK | CAP_AUDIO, (CODEC_HEVC, CODEC_H264)),
        CAP_FEEDBACK | CAP_REJECT_REASON,
        (CODEC_H264,),
    )
    assert chosen == (CAP_FEEDBACK, (CODEC_H264,))


def test_reject_reason_pack_and_parse():
    header = bytes(HEADER_SIZE)
    assert parse_reject_reason(header) is None  # old host: header only
    assert parse_reject_reason(header + pack_reject_reason(REJECT_BAD_CODE)) == REJECT_BAD_CODE
    try:
        pack_reject_reason(99)
        raise AssertionError("unknown reject reason must fail")
    except ValueError:
        pass


def test_host_negotiates_caps_with_new_phone():
    h = _host()
    c = None
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c.connect(3.0)
        # Phase 2c: the Python phone also advertises CAP_FEC.
        expected_flags = (
            CAP_FEEDBACK | CAP_REJECT_REASON | CAP_AUDIO | CAP_FEC | CAP_CAPTURE_SIZE
            | CAP_CODEC_SWITCH
        )
        assert c.caps is not None and c.caps[0] == expected_flags
        assert h.session_caps == c.caps
        assert CODEC_H264 in c.caps[1]
    finally:
        if c is not None:
            c.close()
        h.stop()


def test_host_accepts_old_hello_and_sends_short_ack():
    h = _host()
    s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
    s.settimeout(2.0)
    try:
        h.start()
        sess = 0x0BADF00D
        c2h = SecureChannel(h.master, sess, DIR_C2H)
        h2c = SecureChannel(h.master, sess, DIR_H2C)
        s.sendto(c2h.seal(T_HELLO, b"\x01"), ("127.0.0.1", h.address[1]))
        data, _ = s.recvfrom(65535)
        pkt, payload = h2c.open(data)
        assert pkt.type == T_HELLO_ACK
        assert len(payload) == 7
        assert unpack_hello_ack(payload) == (640, 360, 30, None)
        assert h.session_caps is None
    finally:
        s.close()
        h.stop()


def test_bad_code_reject_has_reason_byte():
    h = _host()
    s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
    s.settimeout(2.0)
    try:
        h.start()
        wrong = "000000" if h.code != "000000" else "111111"
        sess = 0x12345679
        chan = SecureChannel(derive_master_key(wrong, h.host_id), sess, DIR_C2H)
        s.sendto(chan.seal(T_HELLO, pack_hello()), ("127.0.0.1", h.address[1]))
        data, _ = s.recvfrom(65535)
        pkt = unpack_header(data)
        assert pkt.type == T_HELLO_REJECT
        assert pkt.session == sess
        assert len(data) == HEADER_SIZE + 1
        assert parse_reject_reason(data) == REJECT_BAD_CODE
    finally:
        s.close()
        h.stop()


def test_python_client_stops_at_once_on_reject():
    h = _host()
    wrong = "000000" if h.code != "000000" else "111111"
    c = None
    try:
        h.start()
        c = PhoneClient("127.0.0.1", h.address[1], wrong, h.host_id.hex())
        assert c.connect(3.0) is False
        assert c.rejected is True
        assert c.reject_reason == REJECT_BAD_CODE
        assert c.connected is False
    finally:
        if c is not None:
            c.close()
        h.stop()


def test_single_client_refuses_second_phone_and_keeps_session():
    from remotecontrol.__main__ import build_parser

    args = build_parser().parse_args(["host", "--single-client"])
    assert args.single_client is True
    assert build_parser().parse_args(["host"]).single_client is False
    h = Host(HostConfig(
        port=0, width=640, height=360, fps=30, bitrate=1_000_000,
        capture="synthetic", injector="recording", verbose=False,
        encoder="libx264", single_client=True,
    ))
    c1 = c2 = None
    try:
        h.start()
        c1 = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c1.connect(3.0)
        c2 = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c2.connect(3.0) is False
        assert c2.rejected is True
        assert c2.reject_reason == REJECT_IN_USE
        assert c2.connected is False
        # The first session keeps running.
        assert h.session == c1.session
        assert h.client_addr is not None
    finally:
        if c2 is not None:
            c2.close()
        if c1 is not None:
            c1.close()
        h.stop()


def test_default_host_replaces_session_with_second_phone():
    h = _host()
    c1 = c2 = None
    try:
        h.start()
        c1 = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c1.connect(3.0)
        c2 = PhoneClient("127.0.0.1", h.address[1], h.code, h.host_id.hex())
        assert c2.connect(3.0)
        # Default behaviour stays: the new HELLO replaces the active session.
        assert h.session == c2.session
    finally:
        if c2 is not None:
            c2.close()
        if c1 is not None:
            c1.close()
        h.stop()
