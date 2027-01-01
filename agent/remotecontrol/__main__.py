"""Command line entry points.

    python -m remotecontrol host   --port 47800 --fps 60 --width 1280 --height 720
    python -m remotecontrol pairing [--rotate] [--helper-port N]
    python -m remotecontrol client --host 127.0.0.1 --port 47800 --code 123456 --host-id <hex>
    python -m remotecontrol relay  --port 47801
    python -m remotecontrol helper [--keep-awake]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .beacon import lan_mac
from .capture import MonitorError
from .client import PhoneClient
from .encoder import format_probe, probe_encoders
from .host import Host, HostConfig
from .net import format_hostport
from .pairing import (
    acquire_instance_lock,
    approve_phone,
    default_pairing_path,
    load_or_create_pairing,
    rotate_code,
    set_helper_port,
    sync_pairing,
)
from .qr import lan_ipv4, lan_ipv6, pairing_payload, render_qr
from .relay import RelayServer
from .stats import SampleSet


def _startup_shortcut_exists() -> bool:
    """True if the setup script put the host shortcut in the Startup folder."""
    if sys.platform != "win32":
        return False
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return False
    return os.path.isfile(
        os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs",
                     "Startup", "RemoteControl host.lnk")
    )


def _print_stats(stats) -> None:
    print("\n=== client stats ===")
    print("frames received :", stats.frames_received)
    print("frames dropped  :", stats.frames_dropped)
    print("keyframes recv  :", stats.keyframes_received)
    print("fps             : %.2f" % stats.fps)
    print("bytes received  :", stats.bytes_received)
    print("e2e capture->decode :", SampleSet.fmt(stats.e2e_ms.summary()))
    print("capture->received   :", SampleSet.fmt(stats.net_ms.summary()))
    print("host encode (cap->enc):", SampleSet.fmt(stats.host_encode_ms.summary()))
    print("decode call         :", SampleSet.fmt(stats.decode_ms.summary()))
    print("input RTT / ping    :", SampleSet.fmt(stats.input_rtt_ms.summary()))


def _set_keep_awake(enable: bool) -> bool:
    """Keep Windows (and its display sleep policy) from sleeping while the host
    runs. No-op on other systems. Returns True if the call succeeded."""
    if sys.platform != "win32":
        return False
    import ctypes

    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    # Also keep the display on, so the screen does not blank and break capture.
    ES_DISPLAY_REQUIRED = 0x00000002
    flags = (
        (ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
        if enable
        else ES_CONTINUOUS
    )
    return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))


def _parse_hostport(value: str):
    """Parse 'host:port' or '[IPv6]:port' into (host, port). Raises ValueError."""
    text = value.strip()
    if text.startswith("["):
        host, sep, rest = text[1:].partition("]")
        if not sep or not host or not rest.startswith(":"):
            raise ValueError("expected [IPv6]:PORT")
        port_text = rest[1:]
    else:
        host, sep, port_text = text.rpartition(":")
        if not sep or not host:
            raise ValueError("expected HOST:PORT")
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise ValueError("port must be 1..65535")
    return host, port


def _show_pairing_qr(info: dict, address: str, port: int) -> None:
    """Print the pairing QR code. A bad value prints a short note, not a crash."""
    try:
        text = pairing_payload(
            code=str(info.get("code", "")),
            host_id=str(info.get("host_id", "")),
            address=address,
            port=port,
            helper_port=int(info.get("helper_port", 47822) or 0),
            mac=str(info.get("mac", "")),
        )
    except ValueError as exc:
        print(f"[qr] cannot make the QR code: {exc}", flush=True)
        return
    print(f"[qr] scan with the phone app: {format_hostport(address, port)}", flush=True)
    print(render_qr(text), flush=True)


def _qr_bind(bind: str) -> str:
    """Bind address for a host that prints a QR code. A loopback bind is not
    reachable from the phone, so listen on all interfaces instead."""
    if bind in ("", "0.0.0.0") or bind.startswith("127."):
        return "0.0.0.0"
    if bind in ("::", "::1"):
        return "::"
    return bind


def _qr_address(bind: str) -> str:
    """Address to put in the QR code: the laptop LAN IP when the host listens
    on all interfaces, else the specific bind address."""
    if bind in ("", "0.0.0.0"):
        return lan_ipv4()
    if bind == "::":
        return lan_ipv6() or lan_ipv4()
    return bind


def cmd_host(args) -> int:
    if getattr(args, "probe_encoders", False):
        print(f"[probe] {args.width}x{args.height} @ {args.fps} fps, "
              f"{args.bitrate // 1000} kbps", flush=True)
        print(format_probe(probe_encoders(
            args.width, args.height, args.fps, args.bitrate,
        )), flush=True)
        return 0
    if bool(args.relay) != bool(args.room):
        print("[host] use --relay HOST:PORT and --room CODE together", flush=True)
        return 2
    relay_addr = None
    if args.relay:
        try:
            relay_addr = _parse_hostport(args.relay)
        except ValueError as exc:
            print(f"[host] bad --relay: {exc}", flush=True)
            return 2
    # Without --code the host uses the saved pairing file: the host id and
    # code stay the same across restarts, and the host stays ready after a
    # client disconnects.
    pairing_path = None if args.code else default_pairing_path()
    lock = None
    if pairing_path is not None:
        lock = acquire_instance_lock()
        if lock is None:
            print("[host] another host is already running; exiting", flush=True)
            return 3
    bind = _qr_bind(args.bind) if getattr(args, "qr", False) else args.bind
    cfg = HostConfig(
        bind=bind,
        port=args.port,
        width=args.width,
        height=args.height,
        fps=args.fps,
        bitrate=args.bitrate,
        capture=args.capture,
        monitor=args.monitor,
        injector=args.injector,
        code=args.code or None,
        encoder=args.encoder,
        pairing_path=str(pairing_path) if pairing_path else None,
        stop_on_close=bool(args.code),
        lock_on_disconnect=bool(getattr(args, "lock_on_disconnect", False)),
        single_client=bool(getattr(args, "single_client", False)),
        idle_timeout=0.0 if args.code else 8.0,
        lan_beacon=bool(getattr(args, "lan_beacon", True)),
        helper_port=0 if args.no_helper else args.helper_port,
        relay_addr=relay_addr,
        relay_room=args.room or None,
        update_check=not getattr(args, "no_update_check", False),
        file_transfer=bool(getattr(args, "file_transfer", False)),
        files_dir=(getattr(args, "files_dir", "") or None),
    )
    try:
        host = Host(cfg)
    except MonitorError as exc:
        # With automatic capture, a missing second monitor must not stop
        # the host: share the main monitor instead.
        if args.monitor != 0 and cfg.capture == "auto":
            print(
                f"[host] monitor {args.monitor} is not there ({exc}); using monitor 0",
                flush=True,
            )
            cfg.monitor = 0
            try:
                host = Host(cfg)
            except MonitorError as exc2:
                print(f"[host] bad --monitor: {exc2}", flush=True)
                return 2
        else:
            print(f"[host] bad --monitor: {exc}", flush=True)
            return 2
    info = host.pairing_info()
    print("PAIRING", json.dumps(info), flush=True)
    # Windows tray icon (#57) and desktop host window (D1-D5).
    # The window runs its webview loop on the main thread; the host
    # monitor loop runs in webview's worker function. Closing the window
    # hides it to the tray; the tray menu can show it again.
    stop_event = threading.Event()
    restart_event = threading.Event()
    tray = None
    window = None
    log_path = str(host_log_path())

    def _open_log() -> None:
        if os.path.exists(log_path):
            os.startfile(log_path)  # type: ignore[attr-defined]

    def _show_page(name: str) -> None:
        if window is not None:
            window.show()
            window.bridge.show_page(name)

    _want_tray = sys.platform == "win32" and not getattr(args, "no_tray", False)
    # `--no-tray` is the headless mode: no tray icon and no window. The
    # automated tests run with `--no-tray`, so they never open a window.
    _want_window = (
        _want_tray
        and not getattr(args, "no_window", False)
        and os.environ.get("RC_NO_WINDOW", "") != "1"
    )
    if _want_tray or _want_window:
        try:
            if _want_window:
                from .window import HostWindow

                window = HostWindow(
                    host,
                    on_restart=restart_event.set,
                    on_stop=stop_event.set,
                    keep_awake=(not args.no_keep_awake) if sys.platform == "win32" else None,
                    start_at_login=_startup_shortcut_exists(),
                )
                if not window.build():
                    window = None
            if _want_tray:
                from .tray import WinTray

                tray = WinTray(
                    host=host,
                    on_pause=lambda: host.set_paused(not host.paused),
                    on_log=_open_log,
                    on_restart=restart_event.set,
                    on_stop=stop_event.set,
                    on_show=window.show if window is not None else None,
                    on_pairing=(lambda: _show_page("pairing")) if window is not None else None,
                    on_rotate=host.rotate_pairing_code,
                    on_settings=(lambda: _show_page("settings")) if window is not None else None,
                    host_name=socket.gethostname(),
                )
                if not tray.start():
                    tray = None
        except Exception as exc:
            print(f"[host] tray or window not started: {exc!r}", flush=True)
            tray = None
            window = None
    if getattr(args, "qr", False):
        if bind != args.bind:
            print("[host] --qr binds all interfaces so the phone can reach this laptop", flush=True)
        _show_pairing_qr(info, _qr_address(bind), host.address[1])
    if pairing_path is not None:
        print(f"[host] saved pairing: {pairing_path}", flush=True)
    if args.no_keep_awake:
        keep_awake = False
    else:
        keep_awake = _set_keep_awake(True)
        if keep_awake:
            print("[host] keeping the laptop awake while running", flush=True)
    if window is not None:
        window.keep_awake = keep_awake
        window.bridge.keep_awake = keep_awake
    host.start()

    # Auto-update check (#54): one quiet log line when a newer release exists.
    updater = None
    if cfg.update_check:
        from .updates import UpdateChecker

        def _on_update(message: str) -> None:
            host.update_message = message
            print(f"[host] {message}", flush=True)

        updater = UpdateChecker(on_update=_on_update)
        updater.start()

    try:
        end = time.monotonic() + args.duration if args.duration > 0 else None

        def _monitor() -> None:
            while True:
                time.sleep(1.0)
                if stop_event.is_set() or restart_event.is_set() or host.stopped:
                    break
                if pairing_path is not None and sync_pairing(host, pairing_path):
                    info = host.pairing_info()
                    print("PAIRING", json.dumps(info), flush=True)
                    if getattr(args, "qr", False):
                        _show_pairing_qr(info, _qr_address(bind), host.address[1])
                snap = host.stats_snapshot()
                print("[host]", json.dumps(snap), flush=True)
                if end is not None and time.monotonic() >= end:
                    break

        def _host_loop() -> None:
            """Monitor loop on the webview worker thread. Ends the window too."""
            try:
                _monitor()
            except KeyboardInterrupt:
                pass
            finally:
                stop_event.set()
                window.close()

        if window is not None:
            # pywebview needs the main thread for the GUI loop. The host loop
            # runs in its worker function and destroys the window at the end.
            window.start(func=_host_loop)
        else:
            try:
                _monitor()
            except KeyboardInterrupt:
                pass
    except KeyboardInterrupt:
        pass
    finally:
        if updater is not None:
            updater.stop()
        if keep_awake:
            _set_keep_awake(False)
        host.stop()
        if window is not None:
            window.close()
        if tray is not None:
            tray.stop()
        if lock is not None:
            try:
                lock.close()
            except OSError:
                pass
    if restart_event.is_set():
        # Start a fresh host process with the same command line, then exit.
        flags = 0
        if sys.platform == "win32":
            flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
        subprocess.Popen(
            [sys.executable, "-m", "remotecontrol", *sys.argv[1:]],
            cwd=os.getcwd(),
            creationflags=flags,
        )
    return 0


def cmd_client(args) -> int:
    if bool(args.relay) != bool(args.room):
        print("[client] use --relay HOST:PORT and --room CODE together", flush=True)
        return 2
    relay_addr = None
    if args.relay:
        try:
            relay_addr = _parse_hostport(args.relay)
        except ValueError as exc:
            print(f"[client] bad --relay: {exc}", flush=True)
            return 2
    client = PhoneClient(
        host=args.host,
        port=args.port,
        code=args.code,
        host_id_hex=args.host_id.replace("-", ""),
        relay_addr=relay_addr,
        room=args.room or None,
        idle_after_s=args.idle_after,
        adaptive=args.adaptive,
        phone_id_hex=args.phone_id.replace("-", ""),
        approval_timeout_s=args.approve_wait,
    )
    if not client.connect(timeout_s=3.0):
        if client.approval_pending:
            print("the laptop did not approve this phone", file=sys.stderr)
        print("handshake failed", file=sys.stderr)
        return 2
    print(
        f"connected: screen={client.info.width}x{client.info.height}@{client.info.fps} "
        f"handshake={client.info.handshake_ms:.1f}ms session={client.session:#x} "
        f"path={client.path}"
    )
    stats = client.run(duration_s=args.duration, send_inputs=not args.no_input)
    _print_stats(stats)
    print("keyframe requests:", client.keyframe_requests, "decode errors:", client.decode_errors)
    print("inputs lost:", client.input_lost, "pongs:", client.pongs, "cursor updates:", client.cursor_updates)
    if args.save_frame and client.latest_frame is not None:
        frame = client.latest_frame
        h, w = frame.shape[:2]
        with open(args.save_frame, "wb") as f:
            f.write(b"P6\n%d %d\n255\n" % (w, h))
            f.write(frame[:, :, ::-1].tobytes())  # BGR -> RGB
        print("saved decoded frame to", args.save_frame)
    client.close()
    return 0


def cmd_pairing(args) -> int:
    wanted_port = 0 if args.no_helper else args.helper_port
    if args.no_helper and args.helper_port is not None:
        print("[pairing] use --helper-port N or --no-helper, not both", flush=True)
        return 2
    if wanted_port is not None and not 0 <= wanted_port <= 65535:
        print("[pairing] --helper-port must be 0..65535 (0 = helper off)", flush=True)
        return 2
    if args.qr_port is not None and not 1 <= args.qr_port <= 65535:
        print("[pairing] --qr-port must be 1..65535", flush=True)
        return 2
    if args.approve_phone:
        try:
            phones = approve_phone(args.approve_phone)
        except (ValueError, OSError) as exc:
            print(f"[pairing] cannot approve: {exc}", flush=True)
            return 2
        print(f"[pairing] approved phone {args.approve_phone.lower()}; approved count {len(phones)}", flush=True)
    if args.rotate:
        info = rotate_code()
        print("[pairing] new code saved; a running host switches to it within a second")
    else:
        info = load_or_create_pairing()
    if wanted_port is not None:
        info = set_helper_port(wanted_port)
        note = "helper off" if wanted_port == 0 else f"helper port {wanted_port}"
        print(
            f"[pairing] saved: {note}; a running host and helper switch to it "
            "within a second, without a restart",
            flush=True,
        )
    # The MAC is LAN data for the wake feature, shown for manual entry in the
    # phone. It is not a secret and is not stored in pairing.json. The saved
    # helper_port is stored there, so the host and helper can follow it.
    shown = {**info, "mac": lan_mac()}
    print("PAIRING", json.dumps(shown), flush=True)
    print(f"[pairing] file: {default_pairing_path()}", flush=True)
    print(
        f"[pairing] MAC {shown['mac']}  helper port {shown['helper_port']}",
        flush=True,
    )
    if getattr(args, "qr", False):
        port = args.qr_port or 47800
        _show_pairing_qr(shown, lan_ipv4(), port)
    return 0


def cmd_helper(args) -> int:
    from .wake import WakeHelper

    pairing_path = default_pairing_path()
    port = args.port
    if port is not None and not 1 <= port <= 65535:
        print("[helper] --port must be 1..65535", flush=True)
        return 2
    if port is None:
        # Follow the helper_port saved in pairing.json, like the host beacon.
        # port=None lets the running helper follow later changes too.
        saved_port = load_or_create_pairing(pairing_path)["helper_port"]
        if saved_port == 0:
            print(
                "[helper] helper is off (helper_port 0 in pairing.json); not starting",
                flush=True,
            )
            print(
                "[helper] turn it on with: python -m remotecontrol pairing --helper-port 47822",
                flush=True,
            )
            return 2
    lock = acquire_instance_lock(pairing_path.with_name("helper.lock"))
    if lock is None:
        print("[helper] another helper is already running; exiting", flush=True)
        return 3
    helper = WakeHelper(bind=args.bind, port=port, pairing_path=str(pairing_path))
    keep_awake = False
    if args.keep_awake:
        keep_awake = _set_keep_awake(True)
        if keep_awake:
            print("[helper] keeping the laptop awake", flush=True)
    helper.start()
    print(
        f"[helper] listening on {helper.address[0]}:{helper.address[1]} "
        f"host_id={helper.host_id.hex()}",
        flush=True,
    )
    try:
        while True:
            time.sleep(1.0)
            print(
                f"[helper] acks={helper.acks_sent} dropped={helper.dropped} "
                f"hosts_started={helper.hosts_started}",
                flush=True,
            )
    except KeyboardInterrupt:
        pass
    finally:
        if keep_awake:
            _set_keep_awake(False)
        helper.stop()
        try:
            lock.close()
        except OSError:
            pass
    return 0


def cmd_relay(args) -> int:
    relay = RelayServer(bind=args.bind, port=args.port)
    relay.start()
    print(f"relay listening on {relay.address[0]}:{relay.address[1]}", flush=True)
    try:
        while True:
            time.sleep(1.0)
            print(f"[relay] rooms={len(relay.rooms)} forwarded={relay.forwarded}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        relay.stop()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="remotecontrol")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    h = sub.add_parser("host", help="run the laptop agent")
    h.add_argument("--bind", default="127.0.0.1")
    h.add_argument("--port", type=int, default=47800)
    h.add_argument("--width", type=int, default=1280)
    h.add_argument("--height", type=int, default=720)
    h.add_argument("--fps", type=int, default=60)
    h.add_argument("--bitrate", type=int, default=4_000_000)
    h.add_argument("--capture", default="auto")
    h.add_argument("--monitor", type=int, default=0, help="monitor to share, 0 = main (default)")
    h.add_argument("--injector", default="auto")
    h.add_argument("--code", default="")
    h.add_argument("--encoder", default="auto", help="auto, libx264, libx265, h264_qsv, h264_nvenc, h264_amf, h264_mf, hevc_qsv, hevc_nvenc, hevc_amf")
    h.add_argument("--probe-encoders", action="store_true", help="time each encoder on a test pattern and exit (#91)")
    h.add_argument("--no-keep-awake", action="store_true", help="do not block laptop sleep")
    h.add_argument("--no-tray", action="store_true", help="do not show the Windows tray icon")
    h.add_argument("--no-window", action="store_true", help="do not show the desktop host window")
    h.add_argument("--lan-beacon", dest="lan_beacon", action="store_true", default=True, help="broadcast a LAN beacon so the phone can find this laptop")
    h.add_argument("--no-lan-beacon", dest="lan_beacon", action="store_false", help="disable the LAN beacon")
    h.add_argument("--helper-port", type=int, default=None, help="wake helper port in the LAN beacon; 0 = helper off (default: the saved value, 47822)")
    h.add_argument("--no-helper", action="store_true", help="wake helper is off for this run; the beacon shows helper port 0")
    h.add_argument("--relay", default="", help="relay server HOST:PORT (with --room); lets the phone find this host and fall back to the relay")
    h.add_argument("--room", default="", help="relay room code (with --relay), for example a short random string")
    h.add_argument("--qr", action="store_true", help="print a QR code with the pairing details for the phone app (loopback bind becomes 0.0.0.0)")
    h.add_argument("--duration", type=float, default=0.0, help="seconds; 0 = run until stopped")
    h.add_argument("--no-update-check", action="store_true", help="do not ask GitHub for a newer release")
    h.add_argument("--lock-on-disconnect", action="store_true", help="lock the laptop screen when the phone closes the session (#258)")
    h.add_argument("--single-client", action="store_true", help="refuse a second phone while a session is active (#128)")
    h.add_argument("--file-transfer", action="store_true", help="accept files from the phone into the save folder (#138, off by default)")
    h.add_argument("--files-dir", default="", help="folder for received files (with --file-transfer; default: Downloads/RemoteControl)")
    h.set_defaults(func=cmd_host)

    pr = sub.add_parser("pairing", help="show the saved host id and code; --rotate makes a new code")
    pr.add_argument("--rotate", action="store_true", help="replace the pairing code and keep the host id")
    pr.add_argument("--helper-port", type=int, default=None, help="save the wake helper port shown to the phone; 0 = helper off (default 47822)")
    pr.add_argument("--no-helper", action="store_true", help="save helper port 0 (wake helper off)")
    pr.add_argument("--qr", action="store_true", help="print a QR code with the pairing details for the phone app")
    pr.add_argument("--qr-port", type=int, default=None, help="host UDP port in the QR code (default 47800)")
    pr.add_argument("--approve", dest="approve_phone", default="", metavar="PHONE_ID", help="allow this 16-hex phone id to connect without a prompt (#58)")
    pr.set_defaults(func=cmd_pairing)

    c = sub.add_parser("client", help="run the phone-side reference client")
    c.add_argument("--host", default="127.0.0.1")
    c.add_argument("--port", type=int, default=47800)
    c.add_argument("--code", required=True)
    c.add_argument("--host-id", required=True, dest="host_id")
    c.add_argument("--duration", type=float, default=6.0)
    c.add_argument("--no-input", action="store_true")
    c.add_argument("--relay", default="", help="relay server HOST:PORT (with --room); try a direct path first, then fall back to the relay")
    c.add_argument("--room", default="", help="relay room code (with --relay)")
    c.add_argument("--adaptive", action="store_true", help="lower fps and bitrate on loss or high RTT, raise them on recovery")
    c.add_argument("--idle-after", type=float, default=0.0, help="seconds without input before the host pauses frames; 0 = off")
    c.add_argument("--save-frame", default="")
    c.add_argument("--phone-id", default="", help="16 hex chars: this phone's id, kept across connects; first connect waits for approval on the laptop (#58)")
    c.add_argument("--approve-wait", type=float, default=65.0, help="seconds to wait while the laptop asks its user to approve this phone (#58)")
    c.set_defaults(func=cmd_client)

    w = sub.add_parser("helper", help="run the wake helper on the saved helper port (UDP 47822 by default)")
    w.add_argument("--bind", default="0.0.0.0")
    w.add_argument("--port", type=int, default=None, help="UDP port to listen on, fixed for this run (default: the helper_port saved in pairing.json; 0 there = helper off)")
    w.add_argument("--keep-awake", action="store_true", help="keep the laptop awake while the helper runs")
    w.set_defaults(func=cmd_helper)

    r = sub.add_parser("relay", help="run the UDP rendezvous/relay server")
    r.add_argument("--bind", default="0.0.0.0")
    r.add_argument("--port", type=int, default=47801)
    r.set_defaults(func=cmd_relay)
    return p


HOST_LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_CODE_FIELD = re.compile(r'("code":\s*")[^"]*(")')


def host_log_path() -> Path:
    """host.log next to pairing.json (RC_PAIRING_FILE dir, else app data)."""
    return default_pairing_path().with_name("host.log")


def rotate_host_log(path: Path) -> None:
    """Keep one old log file when host.log is over 5 MB."""
    try:
        if path.exists() and path.stat().st_size > HOST_LOG_MAX_BYTES:
            os.replace(path, path.with_name(path.name + ".1"))
    except OSError:
        pass


class _HostLogTee:
    """Write output to the terminal and host.log, with the pairing code hidden."""

    def __init__(self, stream, log_file):
        self._stream = stream
        self._log = log_file

    def write(self, text: str) -> int:
        self._stream.write(text)
        safe = LOG_CODE_FIELD.sub(r"\1<redacted>\2", text)
        self._log.write(safe)
        self._log.flush()
        return len(text)

    def flush(self) -> None:
        self._stream.flush()
        self._log.flush()

    def isatty(self) -> bool:
        return False


def _run_host_with_log(args) -> int:
    log_path = host_log_path()
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        rotate_host_log(log_path)
        log = open(log_path, "a", encoding="utf-8")
    except OSError:
        return cmd_host(args)
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = _HostLogTee(old_out, log)
    sys.stderr = _HostLogTee(old_err, log)
    try:
        return cmd_host(args)
    finally:
        sys.stdout, sys.stderr = old_out, old_err
        log.close()


class _TimestampedStream:
    """Write each output line with a date and time prefix, for the log files."""

    def __init__(self, stream):
        self._stream = stream
        self._at_line_start = True

    def write(self, text: str) -> int:
        if not text:
            return 0
        parts = text.split("\n")
        out = []
        for i, part in enumerate(parts):
            if i > 0:
                out.append("\n")
                self._at_line_start = True
            if part and self._at_line_start:
                out.append(time.strftime("[%Y-%m-%d %H:%M:%S] "))
                self._at_line_start = False
            out.append(part)
        self._stream.write("".join(out))
        return len(text)

    def flush(self) -> None:
        self._stream.flush()

    def isatty(self) -> bool:
        return False


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd in ("host", "helper", "relay") and not isinstance(
        sys.stdout, _TimestampedStream
    ):
        sys.stdout = _TimestampedStream(sys.stdout)
    if args.cmd == "host" and not getattr(args, "code", ""):
        # The host writes host.log itself when it uses the saved pairing file.
        return _run_host_with_log(args)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
