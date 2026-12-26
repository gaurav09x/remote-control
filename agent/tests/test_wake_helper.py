"""Wake helper tests: auth, nonce cache, timestamp window, rate limit, host start."""
from __future__ import annotations

import os
import socket

import pytest

from remotecontrol.crypto import DIR_C2H, DIR_H2C, derive_master_key
from remotecontrol.pairing import save_pairing, rotate_code
from remotecontrol.protocol import (
    T_WAKE,
    T_WAKE_ACK,
    WAKE_STATE_RUNNING,
    WAKE_STATE_STARTED,
    WAKE_STATE_STARTING,
    WakeChannel,
    pack_wake,
    unpack_wake_ack,
)
from remotecontrol.wake import (
    WAKE_NONCE_MAX,
    WAKE_START_GRACE_S,
    WAKE_TIME_WINDOW_NS,
    WakeHelper,
)

HOST_ID = "0011223344556677"
CODE = "a" * 26
SESSION = 0x11223344
NOW_NS = 1_797_000_000_000_000_000
ADDR = ("127.0.0.1", 50000)


class FakeClock:
    def __init__(self):
        self.mono = 1000.0
        self.unix_ns = NOW_NS

    def monotonic(self) -> float:
        return self.mono

    def time_ns(self) -> int:
        return self.unix_ns


class Rig:
    """Helper with fake clocks, fake host lock and fake launcher."""

    def __init__(self, tmp_path, host_running=False, code=CODE):
        p = tmp_path / "pairing.json"
        save_pairing(HOST_ID, code, p)
        self.clock = FakeClock()
        self.running = host_running
        self.launched = 0
        self.helper = WakeHelper(
            bind="127.0.0.1",
            port=0,
            pairing_path=str(p),
            is_host_running=lambda: self.running,
            launcher=self._launch,
            clock=self.clock.time_ns,
            monotonic=self.clock.monotonic,
            verbose=False,
        )
        self.pairing_path = p
        self._channels = {}

    def _launch(self) -> int:
        self.launched += 1
        self.running = True
        return 4242

    def phone(self, code=CODE, session=SESSION) -> WakeChannel:
        key = (code, session)
        chan = self._channels.get(key)
        if chan is None:
            master = derive_master_key(code, bytes.fromhex(HOST_ID))
            chan = WakeChannel(master, session, DIR_C2H)
            self._channels[key] = chan
        return chan

    def request(self, nonce=None, unix_time_ns=None, code=CODE, session=SESSION):
        nonce = nonce or os.urandom(16)
        unix_time_ns = self.clock.unix_ns if unix_time_ns is None else unix_time_ns
        chan = self.phone(code, session)
        return chan, chan.seal(T_WAKE, pack_wake(unix_time_ns, nonce)), nonce

    def open_ack(self, data: bytes, code=CODE, session=SESSION):
        master = derive_master_key(code, bytes.fromhex(HOST_ID))
        pkt, payload = WakeChannel(master, session, DIR_H2C).open(data)
        assert pkt.type == T_WAKE_ACK
        return unpack_wake_ack(payload)


def test_valid_wake_starts_stopped_host_and_acks():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        _, dgram, nonce = rig.request()
        reply = rig.helper.handle_datagram(dgram, ADDR)
        assert reply is not None
        assert rig.open_ack(reply) == (nonce, WAKE_STATE_STARTED)
        assert rig.launched == 1
        assert rig.helper.acks_sent == 1
        assert rig.helper.dropped == 0


def test_second_wake_during_host_start_reports_starting_and_does_not_launch_again():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "pairing.json"
        save_pairing(HOST_ID, CODE, p)
        clock = FakeClock()
        calls = []
        helper = WakeHelper(
            bind="127.0.0.1",
            port=0,
            pairing_path=str(p),
            is_host_running=lambda: False,  # host has not taken host.lock yet
            launcher=lambda: calls.append(1) or 4242,
            clock=clock.time_ns,
            monotonic=clock.monotonic,
            verbose=False,
        )
        master = derive_master_key(CODE, bytes.fromhex(HOST_ID))

        def ask(session):
            nonce = os.urandom(16)
            chan = WakeChannel(master, session, DIR_C2H)
            dgram = chan.seal(T_WAKE, pack_wake(clock.unix_ns, nonce))
            reply = helper.handle_datagram(dgram, ADDR)
            pkt, payload = WakeChannel(master, session, DIR_H2C).open(reply)
            assert pkt.type == T_WAKE_ACK
            ack_nonce, state = unpack_wake_ack(payload)
            assert ack_nonce == nonce
            return state

        assert ask(1) == WAKE_STATE_STARTED
        assert ask(2) == WAKE_STATE_STARTING
        assert len(calls) == 1
        assert helper.hosts_started == 1
        # After the grace time, a new wake launches the host again.
        clock.mono += WAKE_START_GRACE_S + 0.1
        assert ask(3) == WAKE_STATE_STARTED
        assert len(calls) == 2
        helper.stop()


def test_host_already_running_acks_running_and_does_not_launch():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d), host_running=True)
        _, dgram, nonce = rig.request()
        reply = rig.helper.handle_datagram(dgram, ADDR)
        assert rig.open_ack(reply) == (nonce, WAKE_STATE_RUNNING)
        assert rig.launched == 0


def test_wrong_code_is_dropped_without_reply():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        _, dgram, _ = rig.request(code="b" * 26)
        assert rig.helper.handle_datagram(dgram, ADDR) is None
        assert rig.launched == 0
        assert rig.helper.acks_sent == 0
        assert rig.helper.dropped == 1


def test_tampered_tag_is_dropped_without_reply():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        _, dgram, _ = rig.request()
        bad = bytearray(dgram)
        bad[-1] ^= 0x01
        assert rig.helper.handle_datagram(bytes(bad), ADDR) is None
        assert rig.launched == 0


def test_old_and_future_timestamps_are_dropped():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        _, old, _ = rig.request(unix_time_ns=NOW_NS - WAKE_TIME_WINDOW_NS - 1)
        _, future, _ = rig.request(unix_time_ns=NOW_NS + WAKE_TIME_WINDOW_NS + 1)
        _, edge, _ = rig.request(unix_time_ns=NOW_NS - WAKE_TIME_WINDOW_NS)
        assert rig.helper.handle_datagram(old, ADDR) is None
        assert rig.helper.handle_datagram(future, ADDR) is None
        assert rig.helper.handle_datagram(edge, ADDR) is not None
        assert rig.launched == 1


def test_retry_resends_cached_ack_without_starting_twice():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        _, dgram, nonce = rig.request()
        first = rig.helper.handle_datagram(dgram, ADDR)
        rig.clock.mono += 5.0  # phone retry 5 s later, same sealed bytes
        second = rig.helper.handle_datagram(dgram, ADDR)
        assert first is not None and second is not None
        assert rig.open_ack(first) == (nonce, WAKE_STATE_STARTED)
        assert rig.open_ack(second) == (nonce, WAKE_STATE_STARTED)
        assert rig.launched == 1
        assert rig.helper.acks_sent == 2


def test_replay_with_different_plaintext_under_same_nonce_is_rejected():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        nonce = os.urandom(16)
        _, first, _ = rig.request(nonce=nonce)
        assert rig.helper.handle_datagram(first, ADDR) is not None
        # Same nonce, new timestamp, new session -> new key -> valid tag but
        # a different plaintext. Must be dropped.
        _, second, _ = rig.request(nonce=nonce, unix_time_ns=NOW_NS + 1, session=SESSION + 1)
        assert rig.helper.handle_datagram(second, ADDR) is None
        assert rig.launched == 1


def test_acks_in_one_session_use_new_sequence_numbers():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d), host_running=True)
        nonce = os.urandom(16)
        _, first, _ = rig.request(nonce=nonce)
        r1 = rig.helper.handle_datagram(first, ADDR)
        # New wake attempt in the same session: new nonce, same wake key.
        _, second, _ = rig.request()
        r2 = rig.helper.handle_datagram(second, ADDR)
        assert r1 is not None and r2 is not None
        # Same ciphertext body would mean the keystream and tag key were reused.
        assert r1[20:] != r2[20:]
        from remotecontrol.protocol import unpack_header
        assert unpack_header(r1).seq != unpack_header(r2).seq
        # A retry of the first request still returns the cached ACK bytes.
        rig.clock.mono += 1.0
        r1_again = rig.helper.handle_datagram(first, ADDR)
        assert unpack_header(r1_again).seq not in (unpack_header(r1).seq, unpack_header(r2).seq)
        assert rig.open_ack(r1_again) == (nonce, WAKE_STATE_RUNNING)


def test_nonce_cache_expires_after_20_minutes():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        nonce = os.urandom(16)
        _, first, _ = rig.request(nonce=nonce)
        assert rig.helper.handle_datagram(first, ADDR) is not None
        # 21 minutes later the entry is gone. The request is still inside the
        # 10-minute time window if the phone clock is set to match.
        rig.clock.mono += 21 * 60.0
        rig.clock.unix_ns += 21 * 60 * 1_000_000_000
        _, same_nonce_new_time, _ = rig.request(nonce=nonce)
        assert rig.helper.handle_datagram(same_nonce_new_time, ADDR) is not None
        assert rig.helper.dropped == 0


def test_nonce_cache_is_bounded_to_max_entries(monkeypatch):
    import tempfile
    from pathlib import Path

    import remotecontrol.wake as wake_mod

    monkeypatch.setattr(wake_mod, "WAKE_NONCE_MAX", 4)
    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d), host_running=True)
        for i in range(9):
            rig.clock.mono += 0.001
            _, dgram, _ = rig.request()
            assert rig.helper.handle_datagram(dgram, ADDR) is not None
        assert len(rig.helper._acks) == 4
        assert WAKE_NONCE_MAX == 8192


def test_rate_limit_blocks_ip_after_10_failures_for_60s():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        _, bad, _ = rig.request(code="b" * 26)
        for _ in range(9):
            assert rig.helper.handle_datagram(bad, ADDR) is None
        assert ADDR[0] not in rig.helper._blocked_until
        rig.helper.handle_datagram(bad, ADDR)  # 10th failure blocks the IP
        assert rig.helper._blocked_until[ADDR[0]] == pytest.approx(rig.clock.mono + 60.0)
        # Even a valid request is ignored while the IP is blocked.
        _, good, _ = rig.request()
        assert rig.helper.handle_datagram(good, ADDR) is None
        assert rig.launched == 0
        # Another address is not blocked.
        assert rig.helper.handle_datagram(good, ("127.0.0.2", 50000)) is not None
        assert rig.launched == 1
        # After 60 s the blocked IP works again.
        rig.clock.mono += 60.01
        _, good2, _ = rig.request()
        assert rig.helper.handle_datagram(good2, ADDR) is not None


def test_rotated_code_works_at_once_and_old_code_stops():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d), host_running=True)
        new = rotate_code(rig.pairing_path)
        assert rig.helper.reload_pairing() is True
        assert rig.helper.code == new["code"]
        _, old, _ = rig.request(code=CODE)
        assert rig.helper.handle_datagram(old, ("127.0.0.1", 1)) is None
        _, fresh, _ = rig.request(code=new["code"])
        assert rig.helper.handle_datagram(fresh, ("127.0.0.1", 2)) is not None


def test_non_wake_and_short_packets_are_dropped():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        assert rig.helper.handle_datagram(b"", ADDR) is None
        assert rig.helper.handle_datagram(b"x" * 20, ADDR) is None
        # A valid packet type in a wake channel that is not T_WAKE.
        chan = rig.phone()
        from remotecontrol.protocol import T_WAKE_ACK as ACK_TYPE
        ack_dgram = chan.seal(ACK_TYPE, b"\x00" * 18)
        assert rig.helper.handle_datagram(ack_dgram, ADDR) is None
        assert rig.launched == 0


def test_helper_over_loopback_udp():
    """Real UDP sockets on loopback: request, ACK, retry with same bytes."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as d:
        rig = Rig(Path(d))
        rig.helper.start()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(2.0)
        try:
            chan, dgram, nonce = rig.request()
            addr = ("127.0.0.1", rig.helper.address[1])
            sock.sendto(dgram, addr)
            reply, _ = sock.recvfrom(65535)
            master = derive_master_key(CODE, bytes.fromhex(HOST_ID))
            pkt, payload = WakeChannel(master, SESSION, DIR_H2C).open(reply)
            assert pkt.type == T_WAKE_ACK
            assert unpack_wake_ack(payload) == (nonce, WAKE_STATE_STARTED)
            sock.sendto(dgram, addr)
            reply2, _ = sock.recvfrom(65535)
            _, payload2 = WakeChannel(master, SESSION, DIR_H2C).open(reply2)
            assert unpack_wake_ack(payload2) == (nonce, WAKE_STATE_STARTED)
            assert rig.launched == 1
            # Bad code: no reply at all.
            _, bad, _ = rig.request(code="b" * 26)
            sock.sendto(bad, addr)
            with pytest.raises(socket.timeout):
                sock.settimeout(0.3)
                sock.recvfrom(65535)
        finally:
            sock.close()
            rig.helper.stop()


def _free_udp_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def test_running_helper_follows_saved_helper_port_change(tmp_path):
    """pairing --helper-port N moves a running helper to N, no restart."""
    import time as _time

    from remotecontrol.pairing import set_helper_port

    p = tmp_path / "pairing.json"
    start_port = _free_udp_port()
    new_port = _free_udp_port()
    assert start_port != new_port
    save_pairing(HOST_ID, CODE, p, helper_port=start_port)
    running = []
    helper = WakeHelper(
        bind="127.0.0.1",
        port=None,  # the saved helper_port, followed on change
        pairing_path=str(p),
        is_host_running=lambda: bool(running),
        launcher=lambda: running.append(1) or 4242,
        verbose=False,
    )
    assert helper.address[1] == start_port
    helper.start()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        master = derive_master_key(CODE, bytes.fromhex(HOST_ID))

        def wake(port):
            nonce = os.urandom(16)
            chan = WakeChannel(master, SESSION, DIR_C2H)
            sock.settimeout(2.0)
            sock.sendto(
                chan.seal(T_WAKE, pack_wake(_time.time_ns(), nonce)),
                ("127.0.0.1", port),
            )
            reply, _ = sock.recvfrom(65535)
            pkt, payload = WakeChannel(master, SESSION, DIR_H2C).open(reply)
            assert pkt.type == T_WAKE_ACK
            return unpack_wake_ack(payload)

        # Still on the old port before the change.
        assert wake(start_port)[1] == WAKE_STATE_STARTED

        # pairing --helper-port N while the helper is running.
        set_helper_port(new_port, p)
        deadline = _time.monotonic() + 2.0
        while helper.address[1] != new_port and _time.monotonic() < deadline:
            _time.sleep(0.02)
        assert helper.address[1] == new_port

        # The new port answers.
        ack_nonce, state = wake(new_port)
        assert state in (WAKE_STATE_STARTED, WAKE_STATE_RUNNING)
        # The old port is closed: nothing answers there. Windows reports
        # the closed port as ConnectionResetError (ICMP port unreachable).
        chan = WakeChannel(master, SESSION, DIR_C2H)
        sock.settimeout(0.3)
        sock.sendto(
            chan.seal(T_WAKE, pack_wake(_time.time_ns(), os.urandom(16))),
            ("127.0.0.1", start_port),
        )
        with pytest.raises((socket.timeout, ConnectionResetError)):
            sock.recvfrom(65535)

        # Saved 0 (helper off) and same saved port keep the current socket.
        set_helper_port(0, p)
        helper.reload_pairing()
        assert helper.follow_helper_port(0) is False
        assert helper.address[1] == new_port
    finally:
        sock.close()
        helper.stop()


def test_explicit_port_helper_ignores_saved_helper_port_change(tmp_path):
    from remotecontrol.pairing import set_helper_port

    p = tmp_path / "pairing.json"
    port = _free_udp_port()
    save_pairing(HOST_ID, CODE, p, helper_port=port)
    helper = WakeHelper(bind="127.0.0.1", port=port, pairing_path=str(p), verbose=False)
    try:
        assert helper.address[1] == port
        assert helper.follow_helper_port(_free_udp_port()) is False
        assert helper.address[1] == port
        set_helper_port(0, p)
        assert helper.reload_pairing() is False
        assert helper.address[1] == port
    finally:
        helper.stop()


def test_host_lock_detects_running_host(tmp_path):
    from remotecontrol.pairing import acquire_instance_lock
    from remotecontrol.wake import HostLock

    p = tmp_path / "pairing.json"
    lock = HostLock(p)
    assert lock.is_running() is False
    held = acquire_instance_lock(p.with_name("host.lock"))
    try:
        assert lock.is_running() is True
    finally:
        held.close()
    assert lock.is_running() is False


def test_helper_cli_parser_has_helper_command():
    from remotecontrol.__main__ import build_parser

    args = build_parser().parse_args(["helper", "--keep-awake", "--port", "47900"])
    assert args.cmd == "helper"
    assert args.keep_awake is True
    assert args.port == 47900
    assert args.func.__name__ == "cmd_helper"
    assert build_parser().parse_args(["helper"]).port is None  # saved helper_port


def _run_helper_cli(monkeypatch):
    """Patch WakeHelper and the run loop so cmd_helper returns at once."""
    import types

    from remotecontrol import __main__ as cli

    seen = {}

    class FakeHelper:
        def __init__(self, bind, port, pairing_path):
            seen.update(bind=bind, port=port)
            # port=None means "saved helper_port, follow changes".
            self.address = ("0.0.0.0", port or 47900)
            self.host_id = bytes.fromhex(HOST_ID)
            self.acks_sent = self.dropped = self.hosts_started = 0

        def start(self):
            seen["started"] = True

        def stop(self):
            seen["stopped"] = True

    def stop_loop(_):
        raise KeyboardInterrupt

    monkeypatch.setattr("remotecontrol.wake.WakeHelper", FakeHelper)
    monkeypatch.setattr(cli, "time", types.SimpleNamespace(sleep=stop_loop))
    return cli, seen


def test_helper_cli_uses_saved_helper_port(tmp_path, monkeypatch, capsys):
    from remotecontrol.pairing import set_helper_port

    p = tmp_path / "pairing.json"
    monkeypatch.setenv("RC_PAIRING_FILE", str(p))
    cli, seen = _run_helper_cli(monkeypatch)
    save_pairing(HOST_ID, CODE, p)
    set_helper_port(47900, p)
    args = cli.build_parser().parse_args(["helper"])
    assert cli.cmd_helper(args) == 0
    assert seen["port"] is None  # follow the saved port
    assert seen["started"] and seen["stopped"]
    assert "listening on 0.0.0.0:47900" in capsys.readouterr().out


def test_helper_cli_explicit_port_wins_over_saved(tmp_path, monkeypatch):
    p = tmp_path / "pairing.json"
    monkeypatch.setenv("RC_PAIRING_FILE", str(p))
    cli, seen = _run_helper_cli(monkeypatch)
    save_pairing(HOST_ID, CODE, p, helper_port=47900)
    args = cli.build_parser().parse_args(["helper", "--port", "47901"])
    assert cli.cmd_helper(args) == 0
    assert seen["port"] == 47901


def test_helper_cli_does_not_start_when_helper_port_is_zero(tmp_path, monkeypatch, capsys):
    p = tmp_path / "pairing.json"
    monkeypatch.setenv("RC_PAIRING_FILE", str(p))
    cli, seen = _run_helper_cli(monkeypatch)
    save_pairing(HOST_ID, CODE, p, helper_port=0)
    args = cli.build_parser().parse_args(["helper"])
    assert cli.cmd_helper(args) == 2
    assert "started" not in seen and "listening" not in capsys.readouterr().out


def test_helper_cli_rejects_bad_port(tmp_path, monkeypatch, capsys):
    p = tmp_path / "pairing.json"
    monkeypatch.setenv("RC_PAIRING_FILE", str(p))
    cli, seen = _run_helper_cli(monkeypatch)
    save_pairing(HOST_ID, CODE, p)
    for bad in ("0", "70000"):
        args = cli.build_parser().parse_args(["helper", "--port", bad])
        assert cli.cmd_helper(args) == 2
    assert "--port must be 1..65535" in capsys.readouterr().out
    assert "started" not in seen
