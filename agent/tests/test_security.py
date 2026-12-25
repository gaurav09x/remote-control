"""Security hardening tests: pairing token, KDF rounds, host lockout."""
from __future__ import annotations

import base64

from remotecontrol.crypto import PBKDF2_ROUNDS, derive_master_key, generate_pairing_code
from remotecontrol.host import Host, HostConfig

HOST_ID = bytes.fromhex("0011223344556677")


def _host() -> Host:
    return Host(HostConfig(port=0, capture="synthetic", injector="recording", verbose=False))


def test_pairing_token_is_128_bit_base32():
    token = generate_pairing_code()
    assert len(token) == 26
    assert set(token) <= set("abcdefghijklmnopqrstuvwxyz234567")
    assert len(base64.b32decode(token.upper() + "======")) == 16
    assert len({generate_pairing_code() for _ in range(50)}) == 50


def test_pbkdf2_rounds_and_token_sensitivity():
    assert PBKDF2_ROUNDS >= 600_000
    assert derive_master_key("a" * 26, HOST_ID) != derive_master_key("b" * 26, HOST_ID)


def test_host_generates_strong_token_by_default():
    h = _host()
    try:
        assert len(h.code) == 26
        assert h.code != "123456"
    finally:
        h.stop()


def test_host_blocks_ip_after_repeated_failed_pairing():
    h = _host()
    try:
        t = 1000.0
        for i in range(9):
            h._note_hello_failure("10.0.0.9", t + i)
            assert "10.0.0.9" not in h._hello_blocked_until
        h._note_hello_failure("10.0.0.9", t + 9)
        assert h._hello_blocked_until["10.0.0.9"] > t + 9
        # Another address is not blocked.
        assert "10.0.0.10" not in h._hello_blocked_until
    finally:
        h.stop()

