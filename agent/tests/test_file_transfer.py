"""File transfer protocol (#138, C step 2): payload codecs and vectors."""
from __future__ import annotations

import json
import os
import struct

import pytest

from remotecontrol.protocol import (
    CAP_FILE_TRANSFER,
    FILE_ACCEPT_BAD_PATH,
    FILE_ACCEPT_NO_SPACE,
    FILE_ACCEPT_OK,
    FILE_ACCEPT_REFUSED,
    FILE_CHUNK_SIZE,
    FILE_NAME_MAX,
    FILE_OFFER_SIZE,
    FILE_RESULT_CANCELLED,
    FILE_RESULT_CHECKSUM,
    FILE_RESULT_FAILED,
    FILE_RESULT_OK,
    T_FILE_ACCEPT,
    T_FILE_CANCEL,
    T_FILE_CHUNK,
    T_FILE_CHUNK_ACK,
    T_FILE_DONE,
    T_FILE_OFFER,
    T_FILE_RESULT,
    ProtocolError,
    pack_file_accept,
    pack_file_chunk,
    pack_file_chunk_ack,
    pack_file_done,
    pack_file_offer,
    pack_file_result,
    unpack_file_accept,
    unpack_file_cancel,
    unpack_file_chunk,
    unpack_file_chunk_ack,
    unpack_file_done,
    unpack_file_offer,
    unpack_file_result,
)

XID = 0x01020304


def test_file_packet_types_are_in_range():
    types = [
        T_FILE_OFFER,
        T_FILE_ACCEPT,
        T_FILE_CHUNK,
        T_FILE_CHUNK_ACK,
        T_FILE_DONE,
        T_FILE_RESULT,
        T_FILE_CANCEL,
    ]
    assert types == [0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36]
    assert len(set(types)) == 7


def test_file_transfer_cap_flag():
    assert CAP_FILE_TRANSFER == 0x08


def test_offer_layout_and_roundtrip():
    raw = pack_file_offer(XID, "report \u2713.txt", 123, 0xDEADBEEF)
    name = "report \u2713.txt".encode("utf-8")
    assert len(raw) == FILE_OFFER_SIZE + len(name)
    assert struct.unpack_from("<IHQI", raw, 0) == (XID, len(name), 123, 0xDEADBEEF)
    assert raw[FILE_OFFER_SIZE:] == name
    assert unpack_file_offer(raw) == (XID, "report \u2713.txt", 123, 0xDEADBEEF)


def test_offer_rejects_bad_names():
    for bad in ("", "a" * (FILE_NAME_MAX + 1)):
        with pytest.raises(ValueError):
            pack_file_offer(XID, bad, 1, 0)
    for bad in ("../evil.txt", "dir/file", "dir\\file", ".", "..", "a\x00b"):
        with pytest.raises(ValueError):
            pack_file_offer(XID, bad, 1, 0)


def test_offer_unpack_rejects_bad_payloads():
    with pytest.raises(ProtocolError):
        unpack_file_offer(b"")
    good = pack_file_offer(XID, "a.txt", 1, 0)
    with pytest.raises(ProtocolError):
        unpack_file_offer(good[:-1])  # name cut short
    with pytest.raises(ProtocolError):
        unpack_file_offer(good + b"x")  # extra bytes
    # A name that is a path is rejected even if the bytes are valid UTF-8.
    name = b"../x.txt"
    bad = struct.pack("<IHQI", XID, len(name), 1, 0) + name
    with pytest.raises(ProtocolError):
        unpack_file_offer(bad)
    # Zero-length name.
    with pytest.raises(ProtocolError):
        unpack_file_offer(struct.pack("<IHQI", XID, 0, 1, 0))
    # Name that is not UTF-8.
    raw = struct.pack("<IHQI", XID, 1, 1, 0) + b"\xff"
    with pytest.raises(ProtocolError):
        unpack_file_offer(raw)


def test_offer_size_limits():
    big = 2 * 1024 * 1024 * 1024
    raw = pack_file_offer(XID, "a", big, 0)
    assert unpack_file_offer(raw)[2] == big
    with pytest.raises(ValueError):
        pack_file_offer(XID, "a", big + 1, 0)
    with pytest.raises(ValueError):
        pack_file_offer(XID, "a", -1, 0)
    with pytest.raises(ProtocolError):
        unpack_file_offer(struct.pack("<IHQI", XID, 1, big + 1, 0) + b"a")


def test_accept_statuses():
    for status in (
        FILE_ACCEPT_OK,
        FILE_ACCEPT_REFUSED,
        FILE_ACCEPT_NO_SPACE,
        FILE_ACCEPT_BAD_PATH,
    ):
        raw = pack_file_accept(XID, status)
        assert len(raw) == 5
        assert unpack_file_accept(raw) == (XID, status)
    with pytest.raises(ValueError):
        pack_file_accept(XID, 9)
    with pytest.raises(ProtocolError):
        unpack_file_accept(b"\x01\x02")
    with pytest.raises(ProtocolError):
        unpack_file_accept(pack_file_accept(XID, 0)[:-1] + b"\x09")


def test_chunk_layout_and_roundtrip():
    data = bytes([0x41, 0x42, 0x00, 0xFF])
    raw = pack_file_chunk(XID, 0x400, data)
    assert len(raw) == 10 + len(data)
    assert struct.unpack_from("<IIH", raw, 0) == (XID, 0x400, len(data))
    assert unpack_file_chunk(raw) == (XID, 0x400, data)
    # A full chunk fits one 1200-byte MTU datagram with header and tag.
    full = pack_file_chunk(XID, 0, b"x" * FILE_CHUNK_SIZE)
    assert 20 + len(full) + 16 <= 1200


def test_chunk_limits():
    with pytest.raises(ValueError):
        pack_file_chunk(XID, 0, b"")
    with pytest.raises(ValueError):
        pack_file_chunk(XID, 0, b"x" * (FILE_CHUNK_SIZE + 1))
    good = pack_file_chunk(XID, 0, b"abc")
    with pytest.raises(ProtocolError):
        unpack_file_chunk(b"")
    with pytest.raises(ProtocolError):
        unpack_file_chunk(good[:-1])
    with pytest.raises(ProtocolError):
        unpack_file_chunk(good + b"x")
    with pytest.raises(ProtocolError):
        unpack_file_chunk(struct.pack("<IIH", XID, 0, 0))
    with pytest.raises(ProtocolError):
        unpack_file_chunk(struct.pack("<IIH", XID, 0, FILE_CHUNK_SIZE + 1)
                          + b"x" * (FILE_CHUNK_SIZE + 1))


def test_chunk_ack_roundtrip():
    raw = pack_file_chunk_ack(XID, 0x800)
    assert len(raw) == 8
    assert unpack_file_chunk_ack(raw) == (XID, 0x800)
    with pytest.raises(ProtocolError):
        unpack_file_chunk_ack(raw[:-1])


def test_done_and_cancel_roundtrip():
    raw = pack_file_done(XID)
    assert len(raw) == 4
    assert unpack_file_done(raw) == XID
    assert unpack_file_cancel(raw) == XID
    with pytest.raises(ProtocolError):
        unpack_file_done(raw + b"x")


def test_result_statuses():
    for status in (
        FILE_RESULT_OK,
        FILE_RESULT_CHECKSUM,
        FILE_RESULT_CANCELLED,
        FILE_RESULT_FAILED,
    ):
        raw = pack_file_result(XID, status)
        assert len(raw) == 5
        assert unpack_file_result(raw) == (XID, status)
    with pytest.raises(ValueError):
        pack_file_result(XID, 7)
    with pytest.raises(ProtocolError):
        unpack_file_result(b"\x01")
    with pytest.raises(ProtocolError):
        unpack_file_result(pack_file_result(XID, 0)[:-1] + b"\x07")


def test_vectors_match_json():
    """Committed vectors in docs/protocol_vectors.json match the codecs."""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    with open(os.path.join(root, "docs", "protocol_vectors.json"), encoding="utf-8") as f:
        vectors = json.load(f)
    assert vectors["file_offer"] == pack_file_offer(
        XID, "report \u2713.txt", 0x11223344, 0xDEADBEEF
    ).hex()
    assert vectors["file_accept_ok"] == pack_file_accept(XID, 0).hex()
    assert vectors["file_accept_bad_path"] == pack_file_accept(XID, 3).hex()
    assert vectors["file_chunk"] == pack_file_chunk(
        XID, 0x400, bytes([0x41, 0x42, 0x00, 0xFF])
    ).hex()
    assert vectors["file_chunk_ack"] == pack_file_chunk_ack(XID, 0x800).hex()
    assert vectors["file_done"] == pack_file_done(XID).hex()
    assert vectors["file_result_ok"] == pack_file_result(XID, 0).hex()
    assert vectors["file_result_checksum"] == pack_file_result(XID, 1).hex()
    assert vectors["file_cancel"] == pack_file_done(XID).hex()
