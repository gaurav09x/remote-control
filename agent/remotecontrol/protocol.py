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

from .crypto import DIR_C2H, DIR_H2C, ReplayError, SessionCipher, WakeCipher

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
T_HELLO_REJECT = 0x17  # host -> phone: plaintext header only, HELLO did not open
T_WAKE = 0x20  # phone -> wake helper: <u64 unix_time_ns><16-byte nonce>
T_WAKE_ACK = 0x21  # wake helper -> phone: <16-byte nonce><u8 state><u8 reserved>

QUALITY_FMT = "<HI"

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

# HELLO payload: host_id (8 bytes)
HELLO_FMT = "<8s"

PING_FMT = "<QQ"  # client send time ns, echo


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
) -> List[bytes]:
    """Split one encoded frame into encrypted datagrams."""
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

    def __post_init__(self) -> None:
        self.first_ns = time.monotonic_ns()


class FrameReassembler:
    """Rebuilds frames from fragments. Drops old and incomplete frames."""

    def __init__(self, max_pending: int = 32):
        self.max_pending = max_pending
        self.frames: Dict[int, _Pending] = {}
        self.latest_done = -1

    def add(self, pkt: Packet, payload: bytes) -> Optional[CompletedFrame]:
        if pkt.type != T_VIDEO:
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

        pending.chunks[pkt.frag_index] = payload[META_SIZE:]
        if len(pending.chunks) < pending.frag_count:
            return None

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
