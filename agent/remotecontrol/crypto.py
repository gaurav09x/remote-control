"""Session crypto for the prototype.

Pairing: a pairing token (by default a 128-bit random token, shown once by
the host) is stretched with PBKDF2-SHA256 (600k rounds) using the host id as
salt. Each session derives two keys (client->host, host->client) with HKDF so
the two directions never reuse a nonce.

A custom short code can still be given with `--code` for tests; it is then as
weak as the code's entropy.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PROTO_LABEL = b"rc-proto-v1|"
PBKDF2_ROUNDS = 600_000
RELAY_KEY_LABEL = b"rc-relay-v1"
RELAY_ROOM_LABEL = b"rc-relay-room-v1|"

DIR_C2H = 0
DIR_H2C = 1

# Replay window: reject duplicate or very old packet sequence numbers.
REPLAY_WINDOW = 4096


def new_host_id() -> bytes:
    return os.urandom(8)


def generate_pairing_code() -> str:
    """128-bit random pairing token: 26 lowercase base32 characters (a-z, 2-7)."""
    return base64.b32encode(os.urandom(16)).decode("ascii").rstrip("=").lower()


def derive_master_key(code: str, host_id: bytes) -> bytes:
    """Stretch the short pairing code into a 32-byte master key."""
    return hashlib.pbkdf2_hmac(
        "sha256", code.encode("utf-8"), PROTO_LABEL + host_id, PBKDF2_ROUNDS, 32
    )


def derive_relay_key(master: bytes) -> bytes:
    """Key for relay control messages, separate from the session keys."""
    return hmac.new(master, RELAY_KEY_LABEL, hashlib.sha256).digest()


def relay_room_auth(relay_key: bytes, room: str) -> str:
    """Hex proof that the sender knows the pairing key for this room."""
    mac = hmac.new(
        relay_key, RELAY_ROOM_LABEL + room.encode("utf-8"), hashlib.sha256
    )
    return mac.hexdigest()


def derive_session_key(master: bytes, session: int, direction: int) -> bytes:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=struct.pack("<I", session),
        info=b"rc-v1-dir-%d" % direction,
    )
    return hkdf.derive(master)


def derive_wake_key(master: bytes, session: int, direction: int) -> bytes:
    """Wake key for T_WAKE / T_WAKE_ACK, separate from the session keys."""
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=struct.pack("<I", session),
        info=b"rc-wake-v1-dir-%d" % direction,
    )
    return hkdf.derive(master)


class ReplayError(Exception):
    pass


class ReplayWindow:
    """Sliding window of accepted sequence numbers (RFC 6479 style)."""

    def __init__(self, size: int = REPLAY_WINDOW):
        self.size = size
        self.highest = -1
        self.bitmap = 0  # bit i set => highest - i was seen

    def check_and_mark(self, seq: int) -> None:
        delta = seq - self.highest
        if delta > 0:
            if delta >= self.size:
                self.bitmap = 1
            else:
                self.bitmap = ((self.bitmap << delta) | 1) & ((1 << self.size) - 1)
            self.highest = seq
            return
        back = -delta
        if back >= self.size:
            raise ReplayError(f"sequence {seq} too old")
        if self.bitmap & (1 << back):
            raise ReplayError(f"duplicate sequence {seq}")
        self.bitmap |= 1 << back


class SessionCipher:
    """Encrypts and decrypts datagrams for one direction of one session."""

    def __init__(
        self,
        master_key: bytes,
        session: int,
        direction: int,
        replay_protect: bool = True,
        wake: bool = False,
    ):
        self.session = session
        self.direction = direction
        derive = derive_wake_key if wake else derive_session_key
        self.key = derive(master_key, session, direction)
        self.aead = ChaCha20Poly1305(self.key)
        self.seq = 0
        self.replay: Optional[ReplayWindow] = ReplayWindow() if replay_protect else None

    def _nonce(self, seq: int) -> bytes:
        # 12 bytes: session (4) + seq (4) + zero pad (4). Unique per key.
        return struct.pack("<II", self.session, seq) + b"\x00\x00\x00\x00"

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def seal(self, header: bytes, plaintext: bytes, seq: int) -> bytes:
        return self.aead.encrypt(self._nonce(seq), plaintext, header)

    def open(self, header: bytes, ciphertext: bytes, seq: int) -> bytes:
        if self.replay is not None:
            self.replay.check_and_mark(seq)
        try:
            return self.aead.decrypt(self._nonce(seq), ciphertext, header)
        except InvalidTag as exc:
            raise InvalidTag("packet failed authentication") from exc


class WakeCipher(SessionCipher):
    """Cipher for wake packets: wake keys, no replay window.

    A retry resends the same sealed T_WAKE bytes and the cached T_WAKE_ACK
    is returned again, so duplicates are handled by the helper's nonce cache,
    not by dropping old sequences here.
    """

    def __init__(self, master_key: bytes, session: int, direction: int):
        super().__init__(master_key, session, direction, replay_protect=False, wake=True)
