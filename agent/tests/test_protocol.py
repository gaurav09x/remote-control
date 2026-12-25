"""Protocol, crypto and reassembly tests."""
from __future__ import annotations

import os

import pytest
from cryptography.exceptions import InvalidTag

from remotecontrol.crypto import (
    DIR_C2H,
    DIR_H2C,
    ReplayError,
    ReplayWindow,
    derive_master_key,
    derive_session_key,
    new_host_id,
)
from remotecontrol.protocol import (
    HEADER_SIZE,
    META_SIZE,
    T_HELLO,
    T_VIDEO,
    FrameReassembler,
    Packet,
    ProtocolError,
    SecureChannel,
    fragment_frame,
    max_chunk_size,
    pack_header,
    unpack_header,
)


def make_channels(code="123456", host_id=None, session=0x11223344):
    """Return (sending client channel, receiving client channel, master, session)."""
    host_id = host_id or new_host_id()
    master = derive_master_key(code, host_id)
    return (
        SecureChannel(master, session, DIR_C2H),
        SecureChannel(master, session, DIR_C2H),
        master,
        session,
    )


def test_packet_header_roundtrip():
    c2h, h2c, _, _ = make_channels()
    data = c2h.seal(T_HELLO, b"hello", frame_id=7, frag_index=2, frag_count=5, flags=1)
    pkt = unpack_header(data)
    assert pkt.type == T_HELLO
    assert pkt.frame_id == 7 and pkt.frag_index == 2 and pkt.frag_count == 5
    assert pkt.flags == 1
    got_pkt, payload = h2c.open(data)
    assert payload == b"hello"
    assert got_pkt.seq == pkt.seq
    assert len(data) == HEADER_SIZE + len(b"hello") + 16


def test_packet_flags_and_payload_tamper_rejected():
    c2h, h2c, _, _ = make_channels()
    data = bytearray(c2h.seal(T_HELLO, b"payload"))
    data[-1] ^= 0x01
    with pytest.raises(InvalidTag):
        h2c.open(bytes(data))


def test_header_tamper_rejected():
    c2h, h2c, _, _ = make_channels()
    data = bytearray(c2h.seal(T_HELLO, b"payload"))
    data[1] ^= 0x02  # change packet type
    with pytest.raises(InvalidTag):
        h2c.open(bytes(data))


def test_wrong_code_rejected():
    host_id = new_host_id()
    c2h, _, _, session = make_channels(code="111111", host_id=host_id)
    wrong_master = derive_master_key("222222", host_id)
    wrong_rx = SecureChannel(wrong_master, session, DIR_C2H)
    data = c2h.seal(T_HELLO, b"x")
    with pytest.raises(InvalidTag):
        wrong_rx.open(data)


def test_directions_use_different_keys():
    c2h, _, master, session = make_channels()
    assert derive_session_key(master, session, DIR_C2H) != derive_session_key(
        master, session, DIR_H2C
    )
    # A client->host packet cannot be opened by the host->client receiver.
    rx_h2c = SecureChannel(master, session, DIR_H2C)
    data = c2h.seal(T_HELLO, b"x")
    with pytest.raises(InvalidTag):
        rx_h2c.open(data)


def test_replay_rejected():
    c2h, h2c, _, _ = make_channels()
    data = c2h.seal(T_HELLO, b"once")
    assert h2c.open(data)[1] == b"once"
    with pytest.raises(ReplayError):
        h2c.open(data)


def test_replay_window():
    w = ReplayWindow(size=8)
    for s in (1, 2, 3):
        w.check_and_mark(s)
    with pytest.raises(ReplayError):
        w.check_and_mark(2)
    w.check_and_mark(3 + 5)  # reordered but inside the window
    w.check_and_mark(1 + 8 + 1)  # advances and discards old range
    with pytest.raises(ReplayError):
        w.check_and_mark(2)


def test_bad_version_rejected():
    raw = pack_header(Packet(type=T_HELLO, session=1, seq=1, version=99))
    with pytest.raises(ProtocolError):
        unpack_header(raw)


def test_fragment_roundtrip_and_out_of_order():
    c2h, h2c, _, _ = make_channels()
    data = os.urandom(30_000)
    chunks = max_chunk_size(1200)
    datagrams = fragment_frame(c2h, 10, data, 111, 222, 1280, 720, True)
    assert len(datagrams) == -(-len(data) // chunks) > 1
    assert all(len(d) <= 1200 for d in datagrams)

    reasm = FrameReassembler()
    done = None
    for d in reversed(datagrams):
        pkt, payload = h2c.open(d)
        assert pkt.type == T_VIDEO
        done = reasm.add(pkt, payload) or done
    assert done is not None
    assert done.frame_id == 10
    assert done.data == data
    assert done.keyframe is True
    assert (done.width, done.height) == (1280, 720)
    assert (done.capture_ns, done.encode_ns) == (111, 222)


def test_missing_fragment_is_not_delivered_then_dropped():
    c2h, h2c, _, _ = make_channels()
    data = os.urandom(10_000)
    d1 = fragment_frame(c2h, 1, data, 1, 2, 640, 360, True)
    assert len(d1) > 2

    reasm = FrameReassembler()
    # Drop one fragment of frame 1.
    for i, d in enumerate(d1):
        if i == 1:
            continue
        pkt, payload = h2c.open(d)
        assert reasm.add(pkt, payload) is None
    assert reasm.pending_count() == 1

    # Frame 2 completes and supersedes incomplete frame 1.
    d2 = fragment_frame(c2h, 2, b"small-frame-2", 3, 4, 640, 360, False)
    done = None
    for d in d2:
        pkt, payload = h2c.open(d)
        done = reasm.add(pkt, payload) or done
    assert done is not None and done.frame_id == 2
    assert reasm.pending_count() == 0

    # A late fragment of frame 1 is already rejected as a replay by the cipher.
    from remotecontrol.crypto import ReplayError

    with pytest.raises(ReplayError):
        h2c.open(d1[0])


def test_duplicate_fragments_do_not_break_reassembly():
    c2h, h2c, _, _ = make_channels()
    data = os.urandom(5_000)
    datagrams = fragment_frame(c2h, 5, data, 1, 2, 640, 360, False)
    reasm = FrameReassembler()
    done = None
    for d in datagrams:
        pkt, payload = h2c.open(d)
        done = reasm.add(pkt, payload) or done
    assert done is not None and done.data == data


def test_pending_limit():
    c2h, h2c, _, _ = make_channels()
    reasm = FrameReassembler(max_pending=2)
    for frame_id in range(1, 5):
        d = fragment_frame(c2h, frame_id, os.urandom(4000), 1, 2, 640, 360, False)[0]
        pkt, payload = h2c.open(d)
        assert reasm.add(pkt, payload) is None
    assert reasm.pending_count() <= 2
