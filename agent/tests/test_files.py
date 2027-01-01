"""File transfer host side (#138, C step 3): paths, limits and receiver."""
from __future__ import annotations

import os
import time
import zlib

import pytest

from remotecontrol.files import (
    PART_SUFFIX,
    ST_WAITING,
    FileReceiver,
    safe_join,
    validate_offer,
)
from remotecontrol.protocol import (
    FILE_ACCEPT_BAD_PATH,
    FILE_ACCEPT_NO_SPACE,
    FILE_ACCEPT_OK,
    FILE_ACCEPT_REFUSED,
    FILE_CHUNK_SIZE,
    FILE_MAX_SIZE,
    FILE_RESULT_CHECKSUM,
    FILE_RESULT_OK,
    T_FILE_ACCEPT,
    T_FILE_CANCEL,
    T_FILE_CHUNK_ACK,
    T_FILE_RESULT,
    ProtocolError,
    pack_file_chunk,
    pack_file_done,
    pack_file_offer,
    unpack_file_accept,
    unpack_file_chunk_ack,
    unpack_file_result,
)

DATA = bytes(range(256)) * 10  # 2560 bytes, three chunks
CRC = zlib.crc32(DATA) & 0xFFFFFFFF


def wait_packet(rx: FileReceiver, sent: list, ptype: int, wait: float = 2.0):
    """Wait for one packet of a type from the queue_packet callback or drain."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        for i, p in enumerate(sent):
            if p[0] == ptype:
                return sent.pop(i)[1]
        for p in rx.drain():
            sent.append(p)
        if not sent:
            time.sleep(0.005)
    raise AssertionError(f"no packet type {ptype:#x} within {wait}s")


def make_rx(tmp_path, sent: list, **kw) -> FileReceiver:
    rx = FileReceiver(
        save_dir=tmp_path,
        queue_packet=lambda ptype, payload: sent.append((ptype, payload)),
        **kw,
    )
    rx.start()
    return rx


def send_offer(rx: FileReceiver, sent: list, name: str, size: int, crc: int) -> int:
    xid = 7
    rx.on_offer(pack_file_offer(xid, name, size, crc))
    return xid


def send_all(rx: FileReceiver, sent: list, xid: int, data: bytes) -> None:
    for i in range(0, len(data), FILE_CHUNK_SIZE):
        rx.on_chunk(pack_file_chunk(xid, i, data[i:i + FILE_CHUNK_SIZE]))
        wait_packet(rx, sent, T_FILE_CHUNK_ACK)
    rx.on_done(pack_file_done(xid))


def test_safe_join_accepts_base_names(tmp_path):
    target = safe_join(tmp_path, "photo.jpg")
    assert target == (tmp_path / "photo.jpg").resolve()


@pytest.mark.parametrize(
    "name",
    ["../x.txt", "..", ".", "a/b.txt", "a\\b.txt", "C:evil.txt", "/etc/passwd",
     "C:\\Windows\\x", "bad\x00.txt", ""],
)
def test_safe_join_rejects_bad_names(tmp_path, name):
    with pytest.raises(ValueError):
        safe_join(tmp_path, name)


def test_safe_join_rejects_symlink(tmp_path):
    outside = tmp_path.parent / "outside-target.txt"
    root = tmp_path / "saves"
    root.mkdir()
    link = root / "link.txt"
    try:
        os.symlink(str(outside), str(link))
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not allowed here")
    with pytest.raises(ValueError):
        safe_join(root, "link.txt")


def test_offer_validation_limits():
    offer = validate_offer(pack_file_offer(3, "a.txt", FILE_MAX_SIZE, 1))
    assert (offer.xid, offer.name, offer.size) == (3, "a.txt", FILE_MAX_SIZE)
    with pytest.raises(ProtocolError):
        validate_offer(pack_file_offer(3, "a.txt", 0, 1)[:-1])


def test_offer_accepts_and_saves_file(tmp_path):
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        xid = send_offer(rx, sent, "clip.bin", len(DATA), CRC)
        assert unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT)) == (xid, FILE_ACCEPT_OK)
        send_all(rx, sent, xid, DATA)
        assert unpack_file_result(wait_packet(rx, sent, T_FILE_RESULT)) == (xid, FILE_RESULT_OK)
        assert (tmp_path / "clip.bin").read_bytes() == DATA
        assert not (tmp_path / ("clip.bin" + PART_SUFFIX)).exists()
    finally:
        rx.stop()


def test_bad_offer_is_refused(tmp_path):
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        # Name bytes are not UTF-8: refused, nothing accepted.
        bad = pack_file_offer(5, "x.txt", 10, 0)[:-5] + b"\xff\xff\xff\xff\xff"
        rx.on_offer(bad)
        _, status = unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT))
        assert status in (FILE_ACCEPT_REFUSED, FILE_ACCEPT_BAD_PATH)
        # Too short: no xid, refused with 0.
        rx.on_offer(b"\x01")
        assert unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT)) == (0, FILE_ACCEPT_REFUSED)
        assert rx.active is None
    finally:
        rx.stop()


def test_bad_path_and_no_space_answers(tmp_path, monkeypatch):
    sent: list = []
    rx = make_rx(tmp_path, sent, is_link=lambda p: p.name == "link.txt")
    try:
        rx.on_offer(pack_file_offer(9, "link.txt", 10, 0))
        assert unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT)) == (9, FILE_ACCEPT_BAD_PATH)
        import remotecontrol.files as files_mod
        monkeypatch.setattr(files_mod, "has_space", lambda folder, size: False)
        rx.on_offer(pack_file_offer(10, "ok.txt", 10, 0))
        assert unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT)) == (10, FILE_ACCEPT_NO_SPACE)
    finally:
        rx.stop()


def test_checksum_failure(tmp_path):
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        xid = send_offer(rx, sent, "bad.bin", len(DATA), CRC ^ 1)
        assert unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT)) == (xid, FILE_ACCEPT_OK)
        send_all(rx, sent, xid, DATA)
        assert unpack_file_result(wait_packet(rx, sent, T_FILE_RESULT)) == (xid, FILE_RESULT_CHECKSUM)
        assert not (tmp_path / "bad.bin").exists()
        assert not (tmp_path / ("bad.bin" + PART_SUFFIX)).exists()
    finally:
        rx.stop()


def test_cancel_removes_part_file(tmp_path):
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        xid = send_offer(rx, sent, "part.bin", len(DATA), CRC)
        assert unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT)) == (xid, FILE_ACCEPT_OK)
        rx.on_chunk(pack_file_chunk(xid, 0, DATA[:FILE_CHUNK_SIZE]))
        wait_packet(rx, sent, T_FILE_CHUNK_ACK)
        part = tmp_path / ("part.bin" + PART_SUFFIX)
        assert part.exists()
        rx.on_cancel(pack_file_done(xid))
        wait_packet(rx, sent, T_FILE_CANCEL)
        assert not part.exists()
        assert rx.active is None
    finally:
        rx.stop()


def test_resume_from_part_file(tmp_path):
    half = DATA[:FILE_CHUNK_SIZE]
    part = tmp_path / ("resume.bin" + PART_SUFFIX)
    part.write_bytes(half)
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        xid = send_offer(rx, sent, "resume.bin", len(DATA), CRC)
        assert unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT)) == (xid, FILE_ACCEPT_OK)
        # The sender starts at the offset the receiver already has.
        offset = len(half)
        while offset < len(DATA):
            end = min(offset + FILE_CHUNK_SIZE, len(DATA))
            rx.on_chunk(pack_file_chunk(xid, offset, DATA[offset:end]))
            ack = unpack_file_chunk_ack(wait_packet(rx, sent, T_FILE_CHUNK_ACK))
            offset = end
            assert ack == (xid, offset)
        assert offset == len(DATA)
        rx.on_done(pack_file_done(xid))
        assert unpack_file_result(wait_packet(rx, sent, T_FILE_RESULT)) == (xid, FILE_RESULT_OK)
        assert (tmp_path / "resume.bin").read_bytes() == DATA
    finally:
        rx.stop()


def test_duplicate_chunk_is_acked_not_written(tmp_path):
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        xid = send_offer(rx, sent, "dup.bin", len(DATA), CRC)
        wait_packet(rx, sent, T_FILE_ACCEPT)
        chunk = pack_file_chunk(xid, 0, DATA[:FILE_CHUNK_SIZE])
        rx.on_chunk(chunk)
        wait_packet(rx, sent, T_FILE_CHUNK_ACK)
        rx.on_chunk(chunk)
        assert unpack_file_chunk_ack(wait_packet(rx, sent, T_FILE_CHUNK_ACK)) == (xid, FILE_CHUNK_SIZE)
    finally:
        rx.stop()


def test_second_offer_waits_then_starts(tmp_path):
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        xid1 = send_offer(rx, sent, "one.bin", 4, zlib.crc32(b"abcd"))
        wait_packet(rx, sent, T_FILE_ACCEPT)
        rx.on_offer(pack_file_offer(xid1 + 1, "two.bin", 4, zlib.crc32(b"wxyz")))
        assert len(rx._waiting) == 1 and rx._waiting[0].state == ST_WAITING
        send_all(rx, sent, xid1, b"abcd")
        assert unpack_file_result(wait_packet(rx, sent, T_FILE_RESULT)) == (xid1, FILE_RESULT_OK)
        assert unpack_file_accept(wait_packet(rx, sent, T_FILE_ACCEPT)) == (xid1 + 1, FILE_ACCEPT_OK)
        send_all(rx, sent, xid1 + 1, b"wxyz")
        assert unpack_file_result(wait_packet(rx, sent, T_FILE_RESULT)) == (xid1 + 1, FILE_RESULT_OK)
        assert (tmp_path / "two.bin").read_bytes() == b"wxyz"
    finally:
        rx.stop()


def test_drop_active_keeps_part_file(tmp_path):
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        xid = send_offer(rx, sent, "keep.bin", len(DATA), CRC)
        wait_packet(rx, sent, T_FILE_ACCEPT)
        rx.on_chunk(pack_file_chunk(xid, 0, DATA[:FILE_CHUNK_SIZE]))
        wait_packet(rx, sent, T_FILE_CHUNK_ACK)
        rx.drop_active()
        assert rx.active is None
        assert (tmp_path / ("keep.bin" + PART_SUFFIX)).exists()
    finally:
        rx.stop()


def test_progress_reports_active_receive(tmp_path):
    sent: list = []
    rx = make_rx(tmp_path, sent)
    try:
        assert rx.progress() is None
        xid = send_offer(rx, sent, "show.bin", len(DATA), CRC)
        wait_packet(rx, sent, T_FILE_ACCEPT)
        rx.on_chunk(pack_file_chunk(xid, 0, DATA[:FILE_CHUNK_SIZE]))
        wait_packet(rx, sent, T_FILE_CHUNK_ACK)
        p = rx.progress()
        assert p["name"] == "show.bin"
        assert p["size"] == len(DATA)
        assert p["received"] == FILE_CHUNK_SIZE
        send_all(rx, sent, xid, DATA)
        wait_packet(rx, sent, T_FILE_RESULT)
        assert rx.progress() is None
    finally:
        rx.stop()


def test_host_file_transfer_off_by_default():
    from remotecontrol.host import HOST_CAPS_FLAGS, HOST_CAPS_FLAGS_FILES
    from remotecontrol.protocol import CAP_FILE_TRANSFER
    assert HOST_CAPS_FLAGS & CAP_FILE_TRANSFER == 0
    assert HOST_CAPS_FLAGS_FILES & CAP_FILE_TRANSFER
