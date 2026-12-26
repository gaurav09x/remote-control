"""Wake protocol tests: T_WAKE / T_WAKE_ACK payloads, wake keys, seal/open."""
from __future__ import annotations

import os
import struct

import pytest
from cryptography.exceptions import InvalidTag

from remotecontrol.crypto import (
    DIR_C2H,
    DIR_H2C,
    derive_master_key,
    derive_session_key,
    derive_wake_key,
    new_host_id,
)
from remotecontrol.protocol import (
    HEADER_SIZE,
    T_HELLO,
    T_WAKE,
    T_WAKE_ACK,
    WAKE_STATE_RUNNING,
    WAKE_STATE_STARTED,
    WAKE_STATE_STARTING,
    ProtocolError,
    SecureChannel,
    WakeChannel,
    pack_wake,
    pack_wake_ack,
    unpack_header,
    unpack_wake,
    unpack_wake_ack,
)

NOW_NS = 1_797_000_000_000_000_000


def make_wake_pair(code="123456", host_id=None, session=0x55667788):
    """Return (phone sender, helper receiver, phone receiver, helper sender)."""
    host_id = host_id or new_host_id()
    master = derive_master_key(code, host_id)
    return (
        WakeChannel(master, session, DIR_C2H),
        WakeChannel(master, session, DIR_C2H),
        WakeChannel(master, session, DIR_H2C),
        WakeChannel(master, session, DIR_H2C),
    )


def test_packet_type_values():
    assert T_WAKE == 0x20
    assert T_WAKE_ACK == 0x21


def test_wake_payload_roundtrip():
    nonce = os.urandom(16)
    payload = pack_wake(NOW_NS, nonce)
    assert len(payload) == 24
    assert unpack_wake(payload) == (NOW_NS, nonce)


def test_wake_ack_payload_roundtrip_for_each_state():
    for state in (WAKE_STATE_RUNNING, WAKE_STATE_STARTED, WAKE_STATE_STARTING):
        nonce = os.urandom(16)
        payload = pack_wake_ack(nonce, state)
        assert len(payload) == 18
        assert payload[16] == state
        assert payload[17] == 0  # reserved
        assert unpack_wake_ack(payload) == (nonce, state)


def test_bad_payloads_rejected():
    with pytest.raises(ValueError):
        pack_wake(NOW_NS, b"short")
    with pytest.raises(ValueError):
        pack_wake(-1, os.urandom(16))
    with pytest.raises(ValueError):
        pack_wake_ack(os.urandom(16), 3)
    with pytest.raises(ProtocolError):
        unpack_wake(b"x" * 23)
    with pytest.raises(ProtocolError):
        unpack_wake_ack(b"\x00" * 17)
    bad = struct.pack("<16sBB", os.urandom(16), 9, 0)
    with pytest.raises(ProtocolError):
        unpack_wake_ack(bad)


def test_wake_keys_are_domain_separated():
    host_id = new_host_id()
    master = derive_master_key("123456", host_id)
    session = 0x55667788
    c2h = derive_wake_key(master, session, DIR_C2H)
    h2c = derive_wake_key(master, session, DIR_H2C)
    assert len(c2h) == 32 and len(h2c) == 32
    assert c2h != h2c
    assert c2h != derive_session_key(master, session, DIR_C2H)
    assert h2c != derive_session_key(master, session, DIR_H2C)
    assert c2h != derive_wake_key(master, session + 1, DIR_C2H)
    assert c2h != derive_wake_key(derive_master_key("654321", host_id), session, DIR_C2H)


def test_wake_seal_open_roundtrip():
    phone_tx, helper_rx, _, _ = make_wake_pair()
    nonce = os.urandom(16)
    payload = pack_wake(NOW_NS, nonce)
    datagram = phone_tx.seal(T_WAKE, payload)
    assert len(datagram) == HEADER_SIZE + 24 + 16
    pkt, plain = helper_rx.open(datagram)
    assert pkt.type == T_WAKE
    assert pkt.session == 0x55667788
    assert unpack_wake(plain) == (NOW_NS, nonce)


def test_wake_ack_seal_open_roundtrip_for_each_state():
    _, _, phone_rx, helper_tx = make_wake_pair()
    nonce = os.urandom(16)
    for state in (WAKE_STATE_RUNNING, WAKE_STATE_STARTED, WAKE_STATE_STARTING):
        datagram = helper_tx.seal(T_WAKE_ACK, pack_wake_ack(nonce, state))
        assert len(datagram) == HEADER_SIZE + 18 + 16
        pkt, plain = phone_rx.open(datagram)
        assert pkt.type == T_WAKE_ACK
        assert unpack_wake_ack(plain) == (nonce, state)


def test_wake_tamper_rejected():
    phone_tx, helper_rx, _, _ = make_wake_pair()
    datagram = phone_tx.seal(T_WAKE, pack_wake(NOW_NS, os.urandom(16)))

    body = bytearray(datagram)
    body[-1] ^= 0x01
    with pytest.raises(InvalidTag):
        helper_rx.open(bytes(body))

    for offset in (1, 8, 12):  # type, seq, frame_id in the header
        header = bytearray(datagram)
        header[offset] ^= 0x01
        with pytest.raises(InvalidTag):
            helper_rx.open(bytes(header))


def test_wake_wrong_key_rejected():
    host_id = new_host_id()
    session = 0x55667788
    right = derive_master_key("123456", host_id)
    wrong = derive_master_key("654321", host_id)
    datagram = WakeChannel(right, session, DIR_C2H).seal(T_WAKE, pack_wake(NOW_NS, os.urandom(16)))

    # Wrong code.
    with pytest.raises(InvalidTag):
        WakeChannel(wrong, session, DIR_C2H).open(datagram)
    # Wrong direction: the host->client wake key is not the client->host key.
    with pytest.raises(InvalidTag):
        WakeChannel(right, session, DIR_H2C).open(datagram)
    # Wrong session.
    with pytest.raises(ProtocolError):
        WakeChannel(right, session + 1, DIR_C2H).open(datagram)


def test_wake_and_session_keys_do_not_cross():
    host_id = new_host_id()
    session = 0x55667788
    master = derive_master_key("123456", host_id)
    datagram = WakeChannel(master, session, DIR_C2H).seal(T_WAKE, pack_wake(NOW_NS, os.urandom(16)))
    live_rx = SecureChannel(master, session, DIR_C2H)
    with pytest.raises(InvalidTag):
        live_rx.open(datagram)

    # A T_WAKE sealed with the live session key does not open with the wake key.
    live_tx = SecureChannel(master, session, DIR_C2H)
    forged = live_tx.seal(T_WAKE, pack_wake(NOW_NS, os.urandom(16)))
    with pytest.raises(InvalidTag):
        WakeChannel(master, session, DIR_C2H).open(forged)


def test_wake_channel_only_accepts_wake_types():
    phone_tx, _, _, _ = make_wake_pair()
    with pytest.raises(ProtocolError):
        phone_tx.seal(T_HELLO, b"x")

    helper_tx = WakeChannel(derive_master_key("123456", new_host_id()), 1, DIR_H2C)
    with pytest.raises(ProtocolError):
        helper_tx.seal(T_HELLO, b"x")


def test_wake_retry_resends_same_bytes():
    """The phone resends the same sealed datagram; the helper can open it twice.

    Duplicate handling is the helper nonce cache (T_WAKE_ACK is returned from
    the cache), not a replay window in the cipher.
    """
    phone_tx, helper_rx, _, _ = make_wake_pair()
    datagram = phone_tx.seal(T_WAKE, pack_wake(NOW_NS, os.urandom(16)))
    first = helper_rx.open(datagram)
    second = helper_rx.open(datagram)
    assert first == second


def test_wake_ack_retry_resends_same_bytes():
    _, _, phone_rx, helper_tx = make_wake_pair()
    datagram = helper_tx.seal(T_WAKE_ACK, pack_wake_ack(os.urandom(16), WAKE_STATE_STARTED))
    assert phone_rx.open(datagram) == phone_rx.open(datagram)
