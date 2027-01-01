"""Wire protocol: packet header, secure channel, video fragmentation, reassembly.

Packet layout on the wire:

    header (20 bytes, plaintext, used as AEAD associated data)
    ciphertext (plaintext payload + 16 byte Poly1305 tag)

Header (little endian): <BBHIIIHH>
    version u8, type u8, flags u16, session u32, seq u32,
    frame_id u32, frag_index u16, frag_count u16

Every packet in one direction has a strictly increasing `seq`. It is the
nonce component, so it must never repeat or overflow.
"""
from __future__ import annotations

import struct
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .crypto import SessionCipher, WakeCipher

PROTO_VERSION = 1
HEADER_FMT = "<BBHIIIHH"
HEADER_SIZE = struct.calcsize(HEADER_FMT)

# Packet types
T_VIDEO = 0x01
T_INPUT = 0x02
T_CURSOR = 0x03
T_INPUT_ACK = 0x04
T_HELLO = 0x10
T_HELLO_ACK = 0x11
T_KEYFRAME_REQ = 0x12
T_PING = 0x13
T_PONG = 0x14
T_STATS = 0x15
T_QUALITY = 0x16  # client -> host: <HI (fps, bitrate bits/s)
T_VIDEO_FEC = 0x17  # host -> client: video parity fragment (only if CAP_FEC)
T_HELLO_REJECT = 0x17  # host -> phone: plaintext header only, HELLO did not open
T_ROTATE_CODE = 0x22  # phone -> host: request a new pairing code (empty payload)
T_ROTATE_CODE_RESULT = 0x23  # host -> phone: <utf8 new code>
T_POWER = 0x26  # phone -> host: <u8 action> lock/sign out/sleep/restart
T_POWER_RESULT = 0x27  # host -> phone: <u8 action, u8 status>
T_MONITORS = 0x24  # phone -> host: empty = ask list, <u8 index> = pick monitor
T_MONITORS_RESULT = 0x25  # host -> phone: <u8 current, u8 count, count x (u16 w, u16 h, u8 flags)>
T_AUDIO = 0x28  # host -> phone: <u32 seq, u64 host_ns, u8 flags, u16 frame_size, bytes opus>
T_AUDIO_STATE = 0x29  # phone <-> host: <u8 state, u8 reason>
T_AUDIO_CONFIG = 0x2A  # phone -> host: <u16 bitrate_kbps, u8 channels, u8 reserved>
T_CAPTURE_SIZE = 0x2B  # phone -> host: <u16 width, u16 height> (0, 0 = native)
T_CAPTURE_SIZE_RESULT = 0x2C  # host -> phone: <u16 width, u16 height, u8 status>
T_IDLE = 0x1B  # phone -> host: <u8 idle> (1 = no input, 0 = input is back)
T_PRIVATE = 0x1C  # phone <-> host: <u8 on> private mode state
T_CLIPBOARD_SET = 0x1D  # phone -> host: UTF-8 clipboard text (max 8192 bytes)
T_CLIPBOARD_GET = 0x1E  # phone -> host: empty; ask for the laptop clipboard
T_CLIPBOARD_DATA = 0x1F  # host -> phone: <u8 status> + UTF-8 clipboard text
T_CLIPBOARD_ACK = 0x2D  # host -> phone: <u8 status> ack for T_CLIPBOARD_SET (#127)
T_CODEC_REQ = 0x2E  # phone -> host: <u8 codec id> switch the session codec
T_CODEC_STATE = 0x2F  # host -> phone: <u8 codec id, u8 status>
T_WAKE = 0x20  # phone -> wake helper: <u64 unix_time_ns><16-byte nonce>
T_WAKE_ACK = 0x21  # wake helper -> phone: <16-byte nonce><u8 state><u8 reserved>

QUALITY_FMT = "<HI"
IDLE_FMT = "<B"
PRIVATE_FMT = "<B"


def pack_idle(idle: bool) -> bytes:
    """T_IDLE payload: 1 when the phone has had no input for N seconds."""
    return struct.pack(IDLE_FMT, 1 if idle else 0)


def unpack_idle(payload: bytes) -> bool:
    """Return True when a T_IDLE payload says the phone is idle."""
    if len(payload) != struct.calcsize(IDLE_FMT):
        raise ProtocolError("bad idle payload size")
    return struct.unpack(IDLE_FMT, payload)[0] != 0


def pack_private(on: bool) -> bytes:
    """T_PRIVATE payload: 1 = private mode on, 0 = off."""
    return struct.pack(PRIVATE_FMT, 1 if on else 0)


def unpack_private(payload: bytes) -> bool:
    """Return True when a T_PRIVATE payload says private mode is on."""
    if len(payload) != struct.calcsize(PRIVATE_FMT):
        raise ProtocolError("bad private payload size")
    return struct.unpack(PRIVATE_FMT, payload)[0] != 0

# Power actions (#50): T_POWER payload byte.
POWER_LOCK = 1
POWER_SIGNOUT = 2
POWER_SLEEP = 3
POWER_RESTART = 4
# T_POWER_RESULT status byte.
POWER_OK = 0
POWER_NOT_SUPPORTED = 1
POWER_FAILED = 2


def pack_power(action: int) -> bytes:
    """T_POWER payload: one action byte."""
    if action not in (POWER_LOCK, POWER_SIGNOUT, POWER_SLEEP, POWER_RESTART):
        raise ValueError(f"unknown power action {action}")
    return struct.pack("<B", action)


def unpack_power(payload: bytes) -> int:
    if len(payload) != 1:
        raise ProtocolError("bad power payload size")
    action = payload[0]
    if action not in (POWER_LOCK, POWER_SIGNOUT, POWER_SLEEP, POWER_RESTART):
        raise ProtocolError(f"unknown power action {action}")
    return action


def pack_power_result(action: int, status: int) -> bytes:
    """T_POWER_RESULT payload: <u8 action, u8 status>."""
    if status not in (POWER_OK, POWER_NOT_SUPPORTED, POWER_FAILED):
        raise ValueError(f"unknown power status {status}")
    return struct.pack("<BB", action, status)


def unpack_power_result(payload: bytes):
    """Return (action, status) from T_POWER_RESULT."""
    if len(payload) != 2:
        raise ProtocolError("bad power result payload size")
    return payload[0], payload[1]
# Monitors (#64). The result starts with the current choice and the count.
# Each monitor is <u16 width, u16 height, u8 flags>; flag bit 0 = main screen.
# The index is the place in the list, from 0.
MONITORS_HEAD_FMT = "<BB"
MONITOR_FMT = "<HHB"
MONITOR_FLAG_PRIMARY = 0x01


def pack_monitors_result(current: int, monitors) -> bytes:
    """T_MONITORS_RESULT payload. monitors: (width, height, primary) tuples."""
    out = bytearray(struct.pack(MONITORS_HEAD_FMT, current, len(monitors)))
    for width, height, primary in monitors:
        out += struct.pack(MONITOR_FMT, width, height, MONITOR_FLAG_PRIMARY if primary else 0)
    return bytes(out)


def unpack_monitors_result(payload: bytes):
    """Return (current, [(width, height, primary), ...]) from T_MONITORS_RESULT."""
    if len(payload) < 2:
        raise ProtocolError("bad monitors payload size")
    current, count = struct.unpack_from(MONITORS_HEAD_FMT, payload, 0)
    size = struct.calcsize(MONITOR_FMT)
    if len(payload) != 2 + count * size:
        raise ProtocolError("bad monitors payload size")
    monitors = []
    for i in range(count):
        width, height, flags = struct.unpack_from(MONITOR_FMT, payload, 2 + i * size)
        monitors.append((width, height, bool(flags & MONITOR_FLAG_PRIMARY)))
    return current, monitors


# Capture resolution (#259). 0, 0 asks for the native monitor size.
CAPTURE_SIZE_FMT = "<HH"
CAPTURE_SIZE_RESULT_FMT = "<HHB"
CAPTURE_SIZE_OK = 0
CAPTURE_SIZE_NOT_SUPPORTED = 1
CAPTURE_SIZE_BAD = 2


def pack_capture_size(width: int, height: int) -> bytes:
    """T_CAPTURE_SIZE payload: requested width and height in pixels."""
    return struct.pack(CAPTURE_SIZE_FMT, width, height)


def unpack_capture_size(payload: bytes):
    """Return (width, height) from T_CAPTURE_SIZE."""
    if len(payload) != 4:
        raise ProtocolError("bad capture size payload size")
    return struct.unpack(CAPTURE_SIZE_FMT, payload)


def pack_capture_size_result(width: int, height: int, status: int) -> bytes:
    """T_CAPTURE_SIZE_RESULT payload: current size and status."""
    return struct.pack(CAPTURE_SIZE_RESULT_FMT, width, height, status)


def unpack_capture_size_result(payload: bytes):
    """Return (width, height, status) from T_CAPTURE_SIZE_RESULT."""
    if len(payload) != 5:
        raise ProtocolError("bad capture size result payload size")
    return struct.unpack(CAPTURE_SIZE_RESULT_FMT, payload)


# File transfer (#138). Only used when both sides set CAP_FILE_TRANSFER.
# See docs/FILE_TRANSFER_DESIGN.md for the packet layout.
T_FILE_OFFER = 0x30
T_FILE_ACCEPT = 0x31
T_FILE_CHUNK = 0x32
T_FILE_CHUNK_ACK = 0x33
T_FILE_DONE = 0x34
T_FILE_RESULT = 0x35
T_FILE_CANCEL = 0x36

FILE_OFFER_FMT = "<IHQI"  # xid, name_len, size, crc32
FILE_OFFER_SIZE = struct.calcsize(FILE_OFFER_FMT)
FILE_ACCEPT_FMT = "<IB"  # xid, status
FILE_CHUNK_HEAD_FMT = "<IIH"  # xid, offset, len
FILE_CHUNK_HEAD_SIZE = struct.calcsize(FILE_CHUNK_HEAD_FMT)
FILE_CHUNK_ACK_FMT = "<II"  # xid, next_offset
FILE_ID_FMT = "<I"  # xid
FILE_RESULT_FMT = "<IB"  # xid, status

FILE_CHUNK_SIZE = 1024  # max file bytes per FILE_CHUNK
FILE_NAME_MAX = 255  # max name bytes
FILE_MAX_SIZE = 2 * 1024 * 1024 * 1024  # 2 GiB

FILE_ACCEPT_OK = 0
FILE_ACCEPT_REFUSED = 1
FILE_ACCEPT_NO_SPACE = 2
FILE_ACCEPT_BAD_PATH = 3

FILE_RESULT_OK = 0
FILE_RESULT_CHECKSUM = 1
FILE_RESULT_CANCELLED = 2
FILE_RESULT_FAILED = 3

ACCEPT_STATUSES = (
    FILE_ACCEPT_OK,
    FILE_ACCEPT_REFUSED,
    FILE_ACCEPT_NO_SPACE,
    FILE_ACCEPT_BAD_PATH,
)
RESULT_STATUSES = (
    FILE_RESULT_OK,
    FILE_RESULT_CHECKSUM,
    FILE_RESULT_CANCELLED,
    FILE_RESULT_FAILED,
)


def pack_file_offer(xid: int, name: str, size: int, crc32: int) -> bytes:
    """T_FILE_OFFER payload: <u32 xid, u16 name_len, u64 size, u32 crc32, utf8 name>."""
    raw = name.encode("utf-8")
    if not raw or len(raw) > FILE_NAME_MAX:
        raise ValueError("file name length out of range")
    if "/" in name or "\\" in name or name in (".", "..") or "\x00" in name:
        raise ValueError("file name must be a base name")
    if size < 0 or size > FILE_MAX_SIZE:
        raise ValueError("file size out of range")
    return struct.pack(FILE_OFFER_FMT, xid, len(raw), size, crc32 & 0xFFFFFFFF) + raw


def unpack_file_offer(payload: bytes):
    """Return (xid, name, size, crc32) from T_FILE_OFFER."""
    if len(payload) < FILE_OFFER_SIZE:
        raise ProtocolError("bad file offer payload size")
    xid, name_len, size, crc32 = struct.unpack_from(FILE_OFFER_FMT, payload, 0)
    if name_len == 0 or name_len > FILE_NAME_MAX:
        raise ProtocolError("bad file name length")
    if len(payload) != FILE_OFFER_SIZE + name_len:
        raise ProtocolError("bad file offer payload size")
    if size > FILE_MAX_SIZE:
        raise ProtocolError("file size out of range")
    try:
        name = payload[FILE_OFFER_SIZE:].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError("file name is not utf-8") from exc
    if "/" in name or "\\" in name or name in (".", "..") or "\x00" in name:
        raise ProtocolError("bad file name")
    return xid, name, size, crc32


def pack_file_accept(xid: int, status: int) -> bytes:
    """T_FILE_ACCEPT payload: <u32 xid, u8 status>."""
    if status not in ACCEPT_STATUSES:
        raise ValueError(f"unknown file accept status {status}")
    return struct.pack(FILE_ACCEPT_FMT, xid, status)


def unpack_file_accept(payload: bytes):
    """Return (xid, status) from T_FILE_ACCEPT."""
    if len(payload) != struct.calcsize(FILE_ACCEPT_FMT):
        raise ProtocolError("bad file accept payload size")
    xid, status = struct.unpack(FILE_ACCEPT_FMT, payload)
    if status not in ACCEPT_STATUSES:
        raise ProtocolError(f"unknown file accept status {status}")
    return xid, status


def pack_file_chunk(xid: int, offset: int, data: bytes) -> bytes:
    """T_FILE_CHUNK payload: <u32 xid, u32 offset, u16 len, bytes data>."""
    if len(data) == 0 or len(data) > FILE_CHUNK_SIZE:
        raise ValueError("file chunk length out of range")
    return struct.pack(FILE_CHUNK_HEAD_FMT, xid, offset, len(data)) + data


def unpack_file_chunk(payload: bytes):
    """Return (xid, offset, data) from T_FILE_CHUNK."""
    if len(payload) < FILE_CHUNK_HEAD_SIZE:
        raise ProtocolError("bad file chunk payload size")
    xid, offset, length = struct.unpack_from(FILE_CHUNK_HEAD_FMT, payload, 0)
    if length == 0 or length > FILE_CHUNK_SIZE:
        raise ProtocolError("bad file chunk length")
    if len(payload) != FILE_CHUNK_HEAD_SIZE + length:
        raise ProtocolError("bad file chunk payload size")
    return xid, offset, payload[FILE_CHUNK_HEAD_SIZE:]


def pack_file_chunk_ack(xid: int, next_offset: int) -> bytes:
    """T_FILE_CHUNK_ACK payload: <u32 xid, u32 next_offset>."""
    return struct.pack(FILE_CHUNK_ACK_FMT, xid, next_offset)


def unpack_file_chunk_ack(payload: bytes):
    """Return (xid, next_offset) from T_FILE_CHUNK_ACK."""
    if len(payload) != struct.calcsize(FILE_CHUNK_ACK_FMT):
        raise ProtocolError("bad file chunk ack payload size")
    return struct.unpack(FILE_CHUNK_ACK_FMT, payload)


def pack_file_done(xid: int) -> bytes:
    """T_FILE_DONE payload: <u32 xid>."""
    return struct.pack(FILE_ID_FMT, xid)


def unpack_file_done(payload: bytes) -> int:
    """Return the xid from T_FILE_DONE or T_FILE_CANCEL."""
    if len(payload) != struct.calcsize(FILE_ID_FMT):
        raise ProtocolError("bad file id payload size")
    return struct.unpack(FILE_ID_FMT, payload)[0]


def unpack_file_cancel(payload: bytes) -> int:
    """Return the xid from T_FILE_CANCEL."""
    return unpack_file_done(payload)


def pack_file_result(xid: int, status: int) -> bytes:
    """T_FILE_RESULT payload: <u32 xid, u8 status>."""
    if status not in RESULT_STATUSES:
        raise ValueError(f"unknown file result status {status}")
    return struct.pack(FILE_RESULT_FMT, xid, status)


def unpack_file_result(payload: bytes):
    """Return (xid, status) from T_FILE_RESULT."""
    if len(payload) != struct.calcsize(FILE_RESULT_FMT):
        raise ProtocolError("bad file result payload size")
    xid, status = struct.unpack(FILE_RESULT_FMT, payload)
    if status not in RESULT_STATUSES:
        raise ProtocolError(f"unknown file result status {status}")
    return xid, status


# Audio streaming (#137). All audio packets use the session key and header.
AUDIO_HEAD_FMT = "<IQBH"  # seq, host_ns, flags, frame_size
AUDIO_HEAD_SIZE = struct.calcsize(AUDIO_HEAD_FMT)
AUDIO_STATE_FMT = "<BB"  # state, reason
AUDIO_CONFIG_FMT = "<HBB"  # bitrate_kbps, channels, reserved
AUDIO_FLAG_STEREO = 0x01
AUDIO_FLAG_SILENCE = 0x02
AUDIO_STATE_OFF = 0
AUDIO_STATE_ON = 1
AUDIO_STATE_UNAVAILABLE = 2
AUDIO_REASON_OK = 0
AUDIO_REASON_NO_CAPTURE = 1
AUDIO_REASON_NO_CODEC = 2
AUDIO_REASON_NOT_SUPPORTED = 3
AUDIO_BITRATE_MIN_KBPS = 16
AUDIO_BITRATE_MAX_KBPS = 128
AUDIO_BITRATE_DEFAULT_KBPS = 64


def pack_audio(seq: int, host_ns: int, flags: int, frame_size: int,
               opus: bytes) -> bytes:
    """T_AUDIO payload: audio header followed by one Opus frame."""
    if len(opus) != frame_size:
        raise ValueError("audio frame size does not match the payload")
    return struct.pack(AUDIO_HEAD_FMT, seq, host_ns, flags, frame_size) + opus


def unpack_audio(payload: bytes):
    """Return (seq, host_ns, flags, opus) from T_AUDIO."""
    if len(payload) < AUDIO_HEAD_SIZE:
        raise ProtocolError("short audio payload")
    seq, host_ns, flags, frame_size = struct.unpack_from(AUDIO_HEAD_FMT, payload, 0)
    opus = payload[AUDIO_HEAD_SIZE:]
    if len(opus) != frame_size:
        raise ProtocolError("bad audio frame size")
    return seq, host_ns, flags, opus


def pack_audio_state(state: int, reason: int = AUDIO_REASON_OK) -> bytes:
    """T_AUDIO_STATE payload: <u8 state, u8 reason>."""
    if state not in (AUDIO_STATE_OFF, AUDIO_STATE_ON, AUDIO_STATE_UNAVAILABLE):
        raise ValueError(f"unknown audio state {state}")
    return struct.pack(AUDIO_STATE_FMT, state, reason)


def unpack_audio_state(payload: bytes):
    """Return (state, reason) from T_AUDIO_STATE."""
    if len(payload) != 2:
        raise ProtocolError("bad audio state payload size")
    return struct.unpack(AUDIO_STATE_FMT, payload)


def pack_audio_config(bitrate_kbps: int, channels: int = 2) -> bytes:
    """T_AUDIO_CONFIG payload. Bitrate is clamped to 16..128 kbps, stereo only."""
    bitrate = max(AUDIO_BITRATE_MIN_KBPS, min(AUDIO_BITRATE_MAX_KBPS, int(bitrate_kbps)))
    return struct.pack(AUDIO_CONFIG_FMT, bitrate, 2, 0)


def unpack_audio_config(payload: bytes):
    """Return (bitrate_kbps, channels, reserved) from T_AUDIO_CONFIG."""
    if len(payload) != 4:
        raise ProtocolError("bad audio config payload size")
    return struct.unpack(AUDIO_CONFIG_FMT, payload)


# Wake payloads
WAKE_FMT = "<Q16s"
WAKE_ACK_FMT = "<16sBB"
WAKE_NONCE_SIZE = 16
WAKE_STATE_RUNNING = 0  # host already running
WAKE_STATE_STARTED = 1  # host started
WAKE_STATE_STARTING = 2  # host starting, retry soon
WAKE_HELPER_PORT = 47822

# Video fragment payload: meta (24 bytes) + chunk bytes
META_FMT = "<QQHHBBxx"  # capture_ns, encode_ns, width, height, flags, reserved, pad
META_SIZE = struct.calcsize(META_FMT)
FRAME_FLAG_KEY = 0x01

# Default UDP payload budget. Below typical 1500 byte MTU to avoid IP fragments.
DEFAULT_MTU = 1200

# Capabilities (HELLO / HELLO_ACK). The v1 handshake payload is one version
# byte (b"\x01"). A sender may append a capability block after it. HELLO_ACK
# keeps its 7-byte screen block and may append the capabilities both sides
# share. An old peer sends or reads the short form and gets no capabilities.
CAPS_VERSION = 1
CAPS_HEAD_FMT = "<BIB"  # caps_version, flags u32, codec_count u8
CAPS_HEAD_SIZE = struct.calcsize(CAPS_HEAD_FMT)
CAPS_MAX_CODECS = 8

# Capability flags.
CAP_FEEDBACK = 0x01
CAP_REJECT_REASON = 0x02
CAP_AUDIO = 0x04
CAP_FILE_TRANSFER = 0x08
CAP_FEC = 0x10
CAP_CAPTURE_SIZE = 0x40

# Codec ids, in the order of the codec list in the capability block.
CODEC_H264 = 1
CODEC_HEVC = 2

# Codec switch (PR 4). Only used when both sides set CAP_CODEC_SWITCH.
CAP_CODEC_SWITCH = 0x20
# Status byte of T_CODEC_STATE.
CODEC_SWITCH_OK = 0
CODEC_SWITCH_NOT_SUPPORTED = 1
CODEC_SWITCH_FAILED = 2

# HELLO_REJECT reason byte, sent in plaintext after the 20-byte header.
REJECT_BAD_CODE = 1
REJECT_BUSY = 2
REJECT_APPROVAL = 3
REJECT_OLD_VERSION = 4
# A session is active and the host was started with --single-client (#128).
REJECT_IN_USE = 5


def pack_codec_req(codec: int) -> bytes:
    """T_CODEC_REQ payload: one codec id byte."""
    if codec not in (CODEC_H264, CODEC_HEVC):
        raise ValueError(f"unknown codec id {codec}")
    return struct.pack("<B", codec)


def unpack_codec_req(payload: bytes) -> int:
    if len(payload) != 1:
        raise ProtocolError("bad codec request payload size")
    codec = payload[0]
    if codec not in (CODEC_H264, CODEC_HEVC):
        raise ProtocolError(f"unknown codec id {codec}")
    return codec


def pack_codec_state(codec: int, status: int) -> bytes:
    """T_CODEC_STATE payload: <u8 codec id, u8 status>."""
    return struct.pack("<BB", codec, status)


def unpack_codec_state(payload: bytes):
    """Return (codec id, status) from T_CODEC_STATE."""
    if len(payload) != 2:
        raise ProtocolError("bad codec state payload size")
    return payload[0], payload[1]


def pack_caps(flags: int, codecs=(CODEC_H264,)) -> bytes:
    """Capability block: <u8 version, u32 flags, u8 codec count, codecs>."""
    codecs = tuple(codecs)[:CAPS_MAX_CODECS]
    out = bytearray(
        struct.pack(CAPS_HEAD_FMT, CAPS_VERSION, flags & 0xFFFFFFFF, len(codecs))
    )
    out += bytes(codecs)
    return bytes(out)


def unpack_caps(data: bytes):
    """Return (flags, codecs) from a capability block, or None when malformed."""
    if len(data) < CAPS_HEAD_SIZE:
        return None
    version, flags, count = struct.unpack_from(CAPS_HEAD_FMT, data, 0)
    if version != CAPS_VERSION or count > CAPS_MAX_CODECS:
        return None
    if len(data) < CAPS_HEAD_SIZE + count:
        return None
    return flags, tuple(data[CAPS_HEAD_SIZE:CAPS_HEAD_SIZE + count])


PHONE_ID_SIZE = 8


def pack_hello(flags: int = CAP_FEEDBACK | CAP_REJECT_REASON,
               codecs=(CODEC_H264,), phone_id: bytes = b"") -> bytes:
    """HELLO payload: protocol version byte + capability block.

    A phone may append an 8-byte phone id after the capability block (#58).
    Old hosts ignore the extra bytes; old phones send none.
    """
    out = bytes([PROTO_VERSION]) + pack_caps(flags, codecs)
    if phone_id:
        if len(phone_id) != PHONE_ID_SIZE:
            raise ValueError("phone_id must be 8 bytes")
        out += phone_id
    return out


def parse_hello_phone(payload: bytes):
    """Phone id (8 bytes) from a HELLO payload, or None when absent."""
    caps = unpack_caps(payload[1:]) if payload else None
    if caps is None:
        return None
    start = 1 + CAPS_HEAD_SIZE + len(caps[1])
    if len(payload) < start + PHONE_ID_SIZE:
        return None
    return bytes(payload[start:start + PHONE_ID_SIZE])


def parse_hello(payload: bytes):
    """Return (version, caps) for a HELLO payload. caps is None for an old phone."""
    if not payload:
        return 0, None
    return payload[0], unpack_caps(payload[1:])


def negotiate_caps(client_caps, host_flags: int, host_codecs):
    """Capabilities both sides support, or None when the phone sent none."""
    if client_caps is None:
        return None
    flags, codecs = client_caps
    return flags & host_flags, tuple(c for c in codecs if c in host_codecs)


def pick_codec(caps) -> int:
    """Video codec for a session. HEVC when both sides list it, else H.264."""
    if caps is None:
        return CODEC_H264
    codecs = caps[1] if len(caps) > 1 else ()
    return CODEC_HEVC if CODEC_HEVC in codecs else CODEC_H264


def pack_hello_ack(width: int, height: int, fps: int, caps=None) -> bytes:
    """HELLO_ACK payload: screen block + optional chosen capabilities."""
    out = struct.pack("<HHHB", width, height, fps, 0)
    if caps is not None:
        out += pack_caps(caps[0], caps[1])
    return out


def unpack_hello_ack(payload: bytes):
    """Return (width, height, fps, caps). caps is None for an old host."""
    if len(payload) < 7:
        raise ProtocolError("short hello ack")
    width, height, fps, _reserved = struct.unpack_from("<HHHB", payload, 0)
    caps = unpack_caps(payload[7:]) if len(payload) > 7 else None
    return width, height, fps, caps


def pack_reject_reason(reason: int) -> bytes:
    """HELLO_REJECT payload: one reason byte, after the plaintext header."""
    if reason not in (
        REJECT_BAD_CODE, REJECT_BUSY, REJECT_APPROVAL, REJECT_OLD_VERSION, REJECT_IN_USE
    ):
        raise ValueError(f"unknown reject reason {reason}")
    return bytes([reason])


def parse_reject_reason(datagram: bytes):
    """Reason byte from a plaintext HELLO_REJECT datagram, or None."""
    if len(datagram) <= HEADER_SIZE:
        return None
    return datagram[HEADER_SIZE]


# Feedback packet (T_STATS): phone -> host every 250 ms while connected.
# frames_received u32, frames_lost u32, jitter_us u32, decode_us u32,
# rtt_us u32, requested_bitrate u32. A requested_bitrate of 0 means no request.
STATS_FMT = "<IIIIII"
STATS_SIZE = struct.calcsize(STATS_FMT)
STATS_BITRATE_MIN = 200_000
STATS_BITRATE_MAX = 20_000_000


def pack_stats(frames_received: int, frames_lost: int, jitter_us: int,
               decode_us: int, rtt_us: int, requested_bitrate: int) -> bytes:
    """T_STATS payload: window counters and the bitrate the phone asks for."""
    return struct.pack(
        STATS_FMT,
        max(0, int(frames_received)),
        max(0, int(frames_lost)),
        max(0, int(jitter_us)),
        max(0, int(decode_us)),
        max(0, int(rtt_us)),
        max(0, int(requested_bitrate)),
    )


def unpack_stats(payload: bytes):
    """Return the six T_STATS fields. Raises ProtocolError if the payload is short."""
    if len(payload) < STATS_SIZE:
        raise ProtocolError("short stats packet")
    return struct.unpack_from(STATS_FMT, payload, 0)

PING_FMT = "<QQ"  # client send time ns, echo

# Clipboard text limit: 8192 UTF-8 bytes in one sealed datagram. Longer text
# is cut on a UTF-8 character boundary. Status byte 0 = ok, 1 = unavailable.
CLIPBOARD_MAX_BYTES = 8192
CLIPBOARD_STATUS_OK = 0
CLIPBOARD_STATUS_ERROR = 1


class ProtocolError(Exception):
    pass


@dataclass(slots=True)
class Packet:
    type: int
    session: int
    seq: int
    frame_id: int = 0
    frag_index: int = 0
    frag_count: int = 0
    flags: int = 0
    version: int = PROTO_VERSION


def pack_header(pkt: Packet) -> bytes:
    return struct.pack(
        HEADER_FMT,
        pkt.version,
        pkt.type,
        pkt.flags,
        pkt.session,
        pkt.seq,
        pkt.frame_id,
        pkt.frag_index,
        pkt.frag_count,
    )


def unpack_header(raw: bytes) -> Packet:
    if len(raw) < HEADER_SIZE:
        raise ProtocolError("short header")
    version, ptype, flags, session, seq, frame_id, frag_index, frag_count = (
        struct.unpack_from(HEADER_FMT, raw, 0)
    )
    if version != PROTO_VERSION:
        raise ProtocolError(f"unsupported version {version}")
    return Packet(
        type=ptype,
        session=session,
        seq=seq,
        frame_id=frame_id,
        frag_index=frag_index,
        frag_count=frag_count,
        flags=flags,
        version=version,
    )


class SecureChannel:
    """One endpoint's cipher + packet encoder/decoder."""

    def __init__(
        self,
        master_key: bytes,
        session: int,
        direction: int,
        replay_protect: bool = True,
    ):
        self.cipher = SessionCipher(master_key, session, direction, replay_protect)
        self.session = session
        self.direction = direction

    def seal(
        self,
        ptype: int,
        payload: bytes,
        frame_id: int = 0,
        frag_index: int = 0,
        frag_count: int = 0,
        flags: int = 0,
    ) -> bytes:
        seq = self.cipher.next_seq()
        pkt = Packet(
            type=ptype,
            session=self.session,
            seq=seq,
            frame_id=frame_id,
            frag_index=frag_index,
            frag_count=frag_count,
            flags=flags,
        )
        header = pack_header(pkt)
        return header + self.cipher.seal(header, payload, seq)

    def open(self, datagram: bytes) -> Tuple[Packet, bytes]:
        if len(datagram) < HEADER_SIZE + 16:
            raise ProtocolError("datagram too short")
        pkt = unpack_header(datagram)
        if pkt.session != self.session:
            raise ProtocolError("wrong session")
        header = datagram[:HEADER_SIZE]
        body = datagram[HEADER_SIZE:]
        plain = self.cipher.open(header, body, pkt.seq)
        return pkt, plain


# --------------------------------------------------------------------------
# Clipboard
# --------------------------------------------------------------------------


def truncate_utf8(text: str, max_bytes: int = CLIPBOARD_MAX_BYTES) -> str:
    """Cut text to max_bytes of UTF-8 without splitting a character."""
    if max_bytes <= 0:
        return ""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    end = max_bytes
    while end > 0 and (raw[end] & 0xC0) == 0x80:
        end -= 1  # step back over a UTF-8 continuation byte
    return raw[:end].decode("utf-8")


def encode_clipboard_text(text: str) -> bytes:
    """Payload for T_CLIPBOARD_SET: UTF-8 text, truncated to the limit."""
    return truncate_utf8(text).encode("utf-8")


def pack_clipboard_data(status: int, text: str) -> bytes:
    """Payload for T_CLIPBOARD_DATA: <u8 status> + UTF-8 text."""
    if status not in (CLIPBOARD_STATUS_OK, CLIPBOARD_STATUS_ERROR):
        raise ValueError("unknown clipboard status")
    return bytes([status]) + encode_clipboard_text(text)


def unpack_clipboard_data(payload: bytes) -> Tuple[int, str]:
    """Return (status, text) from a T_CLIPBOARD_DATA payload."""
    if not payload:
        raise ProtocolError("short clipboard payload")
    status = payload[0]
    if status not in (CLIPBOARD_STATUS_OK, CLIPBOARD_STATUS_ERROR):
        raise ProtocolError(f"unknown clipboard status {status}")
    return status, payload[1:].decode("utf-8", "replace")


def pack_clipboard_ack(status: int) -> bytes:
    """Payload for T_CLIPBOARD_ACK: <u8 status> for T_CLIPBOARD_SET (#127)."""
    if status not in (CLIPBOARD_STATUS_OK, CLIPBOARD_STATUS_ERROR):
        raise ValueError("unknown clipboard status")
    return bytes([status])


def unpack_clipboard_ack(payload: bytes) -> int:
    """Return the status from a T_CLIPBOARD_ACK payload."""
    if len(payload) != 1:
        raise ProtocolError("bad clipboard ack payload size")
    status = payload[0]
    if status not in (CLIPBOARD_STATUS_OK, CLIPBOARD_STATUS_ERROR):
        raise ProtocolError(f"unknown clipboard status {status}")
    return status


# --------------------------------------------------------------------------
# Video fragmentation
# --------------------------------------------------------------------------


def max_chunk_size(mtu: int = DEFAULT_MTU) -> int:
    """Largest frame chunk that fits one datagram."""
    overhead = HEADER_SIZE + 16 + META_SIZE
    size = mtu - overhead
    if size <= 0:
        raise ValueError("mtu too small")
    return size


def fragment_frame(
    channel: SecureChannel,
    frame_id: int,
    data: bytes,
    capture_ns: int,
    encode_ns: int,
    width: int,
    height: int,
    keyframe: bool,
    mtu: int = DEFAULT_MTU,
    fec: bool = False,
) -> List[bytes]:
    """Split one encoded frame into encrypted datagrams.

    With fec=True (the phone sent CAP_FEC) and more than one fragment, two
    extra datagrams go out: the last fragment again (new seq, so it is not a
    replay), and one parity datagram T_VIDEO_FEC with the XOR of all chunks.
    Any single lost fragment can then be rebuilt by the phone (#135).
    """
    chunk_max = max_chunk_size(mtu)
    chunks = [data[i : i + chunk_max] for i in range(0, len(data), chunk_max)] or [b""]
    count = len(chunks)
    flags = FRAME_FLAG_KEY if keyframe else 0
    meta = struct.pack(META_FMT, capture_ns, encode_ns, width, height, flags, 0)
    out: List[bytes] = []
    for index, chunk in enumerate(chunks):
        payload = meta + chunk
        out.append(
            channel.seal(
                T_VIDEO,
                payload,
                frame_id=frame_id,
                frag_index=index,
                frag_count=count,
                flags=flags,
            )
        )
    if fec and count > 1:
        out.append(
            channel.seal(
                T_VIDEO,
                meta + chunks[-1],
                frame_id=frame_id,
                frag_index=count - 1,
                frag_count=count,
                flags=flags,
            )
        )
        size = max(len(c) for c in chunks)
        acc = 0
        for c in chunks:
            acc ^= int.from_bytes(c.ljust(size, b"\0"), "big")
        parity_payload = meta + struct.pack("<I", len(data)) + acc.to_bytes(size, "big")
        out.append(
            channel.seal(
                T_VIDEO_FEC,
                parity_payload,
                frame_id=frame_id,
                frag_index=0,
                frag_count=count,
                flags=flags,
            )
        )
    return out


# --------------------------------------------------------------------------
# Wake
# --------------------------------------------------------------------------


def pack_wake(unix_time_ns: int, nonce: bytes) -> bytes:
    """T_WAKE payload. Raises ValueError for a nonce that is not 16 bytes."""
    if len(nonce) != WAKE_NONCE_SIZE:
        raise ValueError("wake nonce must be 16 bytes")
    if not 0 <= unix_time_ns < 1 << 64:
        raise ValueError("wake time out of range")
    return struct.pack(WAKE_FMT, unix_time_ns, nonce)


def unpack_wake(payload: bytes) -> Tuple[int, bytes]:
    """Return (unix_time_ns, nonce) from a T_WAKE payload."""
    if len(payload) != struct.calcsize(WAKE_FMT):
        raise ProtocolError("bad wake payload size")
    return struct.unpack(WAKE_FMT, payload)


def pack_wake_ack(nonce: bytes, state: int) -> bytes:
    """T_WAKE_ACK payload. Raises ValueError for a bad nonce or state."""
    if len(nonce) != WAKE_NONCE_SIZE:
        raise ValueError("wake nonce must be 16 bytes")
    if state not in (WAKE_STATE_RUNNING, WAKE_STATE_STARTED, WAKE_STATE_STARTING):
        raise ValueError("unknown wake state")
    return struct.pack(WAKE_ACK_FMT, nonce, state, 0)


def unpack_wake_ack(payload: bytes) -> Tuple[bytes, int]:
    """Return (nonce, state) from a T_WAKE_ACK payload."""
    if len(payload) != struct.calcsize(WAKE_ACK_FMT):
        raise ProtocolError("bad wake ack payload size")
    nonce, state, _reserved = struct.unpack(WAKE_ACK_FMT, payload)
    if state not in (WAKE_STATE_RUNNING, WAKE_STATE_STARTED, WAKE_STATE_STARTING):
        raise ProtocolError(f"unknown wake state {state}")
    return nonce, state


class WakeChannel:
    """Seals and opens T_WAKE / T_WAKE_ACK with the wake keys.

    Uses the same 20-byte header and ChaCha20-Poly1305 as the live session.
    `direction` is the sender's direction: DIR_C2H for the phone, DIR_H2C for
    the helper. A phone and helper pair with opposite directions open each
    other's packets. No replay window: the helper dedupes by nonce.
    """

    def __init__(self, master_key: bytes, session: int, direction: int):
        self.cipher = WakeCipher(master_key, session, direction)
        self.session = session
        self.direction = direction

    def seal(self, ptype: int, payload: bytes) -> bytes:
        if ptype not in (T_WAKE, T_WAKE_ACK):
            raise ProtocolError(f"not a wake packet type: {ptype:#x}")
        seq = self.cipher.next_seq()
        pkt = Packet(type=ptype, session=self.session, seq=seq)
        header = pack_header(pkt)
        return header + self.cipher.seal(header, payload, seq)

    def open(self, datagram: bytes) -> Tuple[Packet, bytes]:
        if len(datagram) < HEADER_SIZE + 16:
            raise ProtocolError("datagram too short")
        pkt = unpack_header(datagram)
        if pkt.session != self.session:
            raise ProtocolError("wrong session")
        if pkt.type not in (T_WAKE, T_WAKE_ACK):
            raise ProtocolError(f"not a wake packet type: {pkt.type:#x}")
        header = datagram[:HEADER_SIZE]
        body = datagram[HEADER_SIZE:]
        plain = self.cipher.open(header, body, pkt.seq)
        return pkt, plain


@dataclass(slots=True)
class CompletedFrame:
    frame_id: int
    capture_ns: int
    encode_ns: int
    width: int
    height: int
    keyframe: bool
    data: bytes


@dataclass
class _Pending:
    frag_count: int
    meta: Tuple[int, int, int, int, bool]
    chunks: Dict[int, bytes] = field(default_factory=dict)
    first_ns: int = 0
    parity: Optional[bytes] = None
    total_len: Optional[int] = None

    def __post_init__(self) -> None:
        self.first_ns = time.monotonic_ns()


class FrameReassembler:
    """Rebuilds frames from fragments. Drops old and incomplete frames."""

    def __init__(self, max_pending: int = 32):
        self.max_pending = max_pending
        self.frames: Dict[int, _Pending] = {}
        self.latest_done = -1
        self.recovered = 0

    def add(self, pkt: Packet, payload: bytes) -> Optional[CompletedFrame]:
        if pkt.type not in (T_VIDEO, T_VIDEO_FEC):
            return None
        if len(payload) < META_SIZE:
            raise ProtocolError("short video payload")
        if pkt.frag_count == 0 or pkt.frag_index >= pkt.frag_count:
            raise ProtocolError("bad fragment index")
        if pkt.frame_id <= self.latest_done:
            return None  # old frame, already have a newer one

        pending = self.frames.get(pkt.frame_id)
        if pending is None:
            if len(self.frames) >= self.max_pending:
                # Drop the oldest pending frame.
                oldest = min(self.frames)
                del self.frames[oldest]
            capture_ns, encode_ns, width, height, flags, _ = struct.unpack_from(
                META_FMT, payload, 0
            )
            pending = _Pending(
                frag_count=pkt.frag_count,
                meta=(capture_ns, encode_ns, width, height, bool(flags & FRAME_FLAG_KEY)),
            )
            self.frames[pkt.frame_id] = pending
        elif pending.frag_count != pkt.frag_count:
            raise ProtocolError("fragment count mismatch")

        if pkt.type == T_VIDEO_FEC:
            body = payload[META_SIZE:]
            if len(body) < 4:
                raise ProtocolError("short parity payload")
            pending.total_len = struct.unpack_from("<I", body, 0)[0]
            pending.parity = body[4:]
        else:
            pending.chunks[pkt.frag_index] = payload[META_SIZE:]
        if len(pending.chunks) < pending.frag_count:
            missing = [i for i in range(pending.frag_count) if i not in pending.chunks]
            if not (
                len(missing) == 1
                and pending.parity is not None
                and pending.total_len is not None
            ):
                return None
            # One fragment is missing and the parity datagram arrived: rebuild
            # it from the parity XOR and the fragments we have.
            size = len(pending.parity)
            acc = int.from_bytes(pending.parity, "big")
            for c in pending.chunks.values():
                acc ^= int.from_bytes(c.ljust(size, b"\0"), "big")
            rebuilt = acc.to_bytes(size, "big")
            known = sum(len(c) for c in pending.chunks.values())
            want = pending.total_len - known
            if want < 0 or want > size:
                return None
            pending.chunks[missing[0]] = rebuilt[:want]
            self.recovered += 1

        ordered = [pending.chunks[i] for i in range(pending.frag_count)]
        data = b"".join(ordered)
        capture_ns, encode_ns, width, height, keyframe = pending.meta
        del self.frames[pkt.frame_id]
        # Drop everything older than this frame.
        for fid in [f for f in self.frames if f < pkt.frame_id]:
            del self.frames[fid]
        self.latest_done = pkt.frame_id
        return CompletedFrame(
            frame_id=pkt.frame_id,
            capture_ns=capture_ns,
            encode_ns=encode_ns,
            width=width,
            height=height,
            keyframe=keyframe,
            data=data,
        )

    def pending_count(self) -> int:
        return len(self.frames)
