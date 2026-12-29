"""Laptop agent: capture -> encode -> UDP video, receive input and inject it."""
from __future__ import annotations

import hmac
import queue
import secrets
import sys
from collections import deque
import socket
import struct
import threading
import time
import warnings
from dataclasses import dataclass, field
from typing import Optional

from .capture import CaptureSource, capture_fps_timer, create_capture, list_monitors
from .clipboard import ClipboardError, create_clipboard
from .crypto import (
    DIR_C2H,
    DIR_H2C,
    ReplayError,
    derive_master_key,
    derive_relay_key,
    generate_pairing_code,
    new_host_id,
    relay_room_auth,
)
from .beacon import BEACON_PORT, format_beacon, lan_mac
from .pairing import load_or_create_pairing, read_pairing, rotate_code
from .power import run_power
from .private_mode import PrivateMode
from .encoder import H264Encoder
from .injector import Injector, create_injector
from .inputs import (
    EV_CLOSE,
    EV_KEY,
    EV_MOUSE_BUTTON,
    EV_MOUSE_MOVE,
    EV_TEXT,
    EV_WHEEL,
    MOUSE_LEFT,
    MOUSE_RIGHT,
    InputDeduper,
    decode_input,
)
from .protocol import (
    CLIPBOARD_STATUS_ERROR,
    CLIPBOARD_STATUS_OK,
    DEFAULT_MTU,
    HEADER_SIZE,
    T_CLIPBOARD_DATA,
    T_CLIPBOARD_GET,
    T_CLIPBOARD_SET,
    T_CURSOR,
    T_HELLO,
    T_HELLO_ACK,
    T_INPUT,
    T_INPUT_ACK,
    T_HELLO_REJECT,
    T_KEYFRAME_REQ,
    T_IDLE,
    T_PING,
    T_PONG,
    T_PRIVATE,
    T_QUALITY,
    T_POWER,
    T_POWER_RESULT,
    T_MONITORS,
    T_MONITORS_RESULT,
    T_ROTATE_CODE,
    T_ROTATE_CODE_RESULT,
    WAKE_HELPER_PORT,
    Packet,
    ProtocolError,
    SecureChannel,
    fragment_frame,
    pack_clipboard_data,
    pack_header,
    pack_power_result,
    pack_monitors_result,
    pack_private,
    truncate_utf8,
    unpack_header,
    unpack_idle,
    unpack_power,
    unpack_private,
)
from .relay import encode_control, parse_control

# HELLO_ACK payload: width, height, fps, reserved
HELLO_ACK_FMT = "<HHHB"


@dataclass
class HostConfig:
    bind: str = "127.0.0.1"
    port: int = 47800
    width: int = 1280
    height: int = 720
    fps: int = 60
    bitrate: int = 4_000_000
    mtu: int = DEFAULT_MTU
    capture: str = "auto"
    # Shared monitor, 0 = main. The synthetic capture has none.
    monitor: int = 0
    injector: str = "auto"
    # "libx264" (software), "auto" (probe hardware first), or an encoder name.
    encoder: str = "libx264"
    host_id: Optional[bytes] = None
    code: Optional[str] = None
    # When set (and code is not set), load or create the host id and pairing
    # code in this file so they stay the same across restarts.
    pairing_path: Optional[str] = None
    # Old behaviour: a client close ends the host. Off for saved pairing so
    # the host stays ready for the next connection.
    stop_on_close: bool = True
    # Drop a session that sends nothing for this many seconds. The phone
    # pings every 0.5 s, so this only fires when the phone is gone and the
    # close message was lost. 0 disables it.
    idle_timeout: float = 0.0
    verbose: bool = True
    # Broadcast a small beacon on the local network so the Android app can
    # find this laptop without typing its IP address.
    lan_beacon: bool = True
    # LAN MAC address shown in the beacon and `pairing` output. None detects
    # the laptop MAC. It is LAN data only and never goes to the helper.
    mac: Optional[str] = None
    # Wake helper port in the beacon. 0 means the helper is off. None uses
    # the saved helper_port (default 47822) and follows changes without a
    # restart; an explicit value stays fixed for this run.
    helper_port: Optional[int] = None
    # Optional relay server address (host, port) and room code. With both set
    # the host registers the room every 2 s, so the phone can find it and
    # fall back to the relay when a direct path does not work.
    relay_addr: Optional[tuple] = None
    relay_room: Optional[str] = None
    # Ask GitHub for a newer release on start, then once a day. Failures stay
    # quiet. Off with --no-update-check.
    update_check: bool = True
    # Backends for private mode (#51). None uses the Windows tkinter blanker
    # and mute key; tests pass fakes.
    private_blanker: Optional[object] = None
    private_muter: Optional[object] = None
    # Clipboard backend: "auto", "win", "x11", "memory" or "none".
    clipboard: str = "auto"


class Host:
    def __init__(self, cfg: Optional[HostConfig] = None):
        self.cfg = cfg or HostConfig()
        warnings.simplefilter("ignore")
        saved_info = None
        if self.cfg.code:
            # Explicit code (tests, benchmarks). Never touches the saved file.
            self.host_id = self.cfg.host_id or new_host_id()
            self.code = self.cfg.code
        elif self.cfg.pairing_path:
            saved_info = load_or_create_pairing(self.cfg.pairing_path)
            self.host_id = bytes.fromhex(saved_info["host_id"])
            self.code = saved_info["code"]
        else:
            # In-memory pairing only (unit tests).
            self.host_id = self.cfg.host_id or new_host_id()
            self.code = generate_pairing_code()
        self.master = derive_master_key(self.code, self.host_id)

        # helper_port None = use the saved helper_port and follow changes.
        self._helper_port_saved = self.cfg.helper_port is None
        if self.cfg.helper_port is None:
            self.helper_port = (
                saved_info["helper_port"] if saved_info else WAKE_HELPER_PORT
            )
        else:
            port = int(self.cfg.helper_port)
            if not 0 <= port <= 65535:
                raise ValueError("helper_port must be 0..65535")
            self.helper_port = port

        # Relay (rendezvous + fallback) and the path of the current session.
        self.relay_addr: Optional[tuple] = None
        self.relay_room: Optional[str] = None
        if self.cfg.relay_addr is not None or self.cfg.relay_room:
            if self.cfg.relay_addr is None or not self.cfg.relay_room:
                raise ValueError("relay_addr and relay_room must be set together")
            relay_host, relay_port = self.cfg.relay_addr
            self.relay_addr = (socket.gethostbyname(str(relay_host)), int(relay_port))
            self.relay_room = str(self.cfg.relay_room)
        self.path: Optional[str] = None
        self._relay_client_addr: Optional[tuple] = None
        self._relay_source: Optional[tuple] = None
        # True while the phone has no input (T_IDLE). The video loop then
        # stops capturing and encoding until input or T_IDLE(0) comes back.
        self._idle = False
        # Last auto-update message, shown in the tray menu when set.
        self.update_message: Optional[str] = None

        # Basic online guessing defence: after repeated failed HELLO opens from
        # one address, ignore it for a while. Offline guessing is stopped by
        # the 128-bit token, not by this.
        self._hello_failures: dict = {}
        self._hello_blocked_until: dict = {}

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Windows reports ICMP port-unreachable from a dead client as
        # WSAECONNRESET on the next recvfrom, which would kill the net loop.
        if sys.platform == "win32" and hasattr(socket, "SIO_UDP_CONNRESET"):
            try:
                self.sock.ioctl(socket.SIO_UDP_CONNRESET, False)
            except OSError:
                pass
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
        except OSError:
            pass
        self.sock.bind((self.cfg.bind, self.cfg.port))
        self.sock.settimeout(0.05)
        self.address = self.sock.getsockname()

        self.capture: CaptureSource = create_capture(
            self.cfg.capture, self.cfg.width, self.cfg.height, self.cfg.monitor
        )
        self.width = self.capture.width
        self.height = self.capture.height
        self.encoder = H264Encoder(
            self.width, self.height, self.cfg.fps, self.cfg.bitrate,
            encoder=self.cfg.encoder,
        )
        self._bitrate = self.cfg.bitrate
        self._quality_fps = self.cfg.fps
        self._pending_quality: Optional[tuple] = None
        # Shared monitor (#64): picked from the phone or by --monitor.
        self._monitor = self.cfg.monitor
        self._pending_monitor: Optional[int] = None
        self._last_frame_at = 0.0
        self.injector: Injector = create_injector(
            self.cfg.injector, self.width, self.height, self.capture.left, self.capture.top
        )
        self.clipboard = create_clipboard(self.cfg.clipboard)

        self._state_lock = threading.Lock()
        self._send_lock = threading.Lock()
        self.session: Optional[int] = None
        self.client_addr: Optional[tuple] = None
        self.c2h: Optional[SecureChannel] = None
        self.h2c: Optional[SecureChannel] = None
        self._keyframe_lock = threading.Lock()
        self._keyframe_wanted = True
        # Guards self.injector: the input thread must not use an injector
        # after a monitor switch closes it (#64).
        self._injector_lock = threading.Lock()
        # Guards capture, prepare and the encoder against a monitor switch.
        self._pipeline_lock = threading.Lock()
        self._cursor = (0, 0)
        # Tray "pause control": frames and input injection hold until resumed.
        self._paused = False

        self._input_q: "queue.Queue" = queue.Queue(maxsize=2048)
        self._clip_q: "queue.Queue" = queue.Queue(maxsize=64)
        # Power actions (#50) run off the network thread; they can take time.
        self._power_q: "queue.Queue" = queue.Queue(maxsize=8)
        # Newest grabbed frame from the capture thread: (frame, cap_t0, cap_t1).
        self._capture_q: "queue.Queue" = queue.Queue(maxsize=1)
        self._deduper = InputDeduper()
        self._stop = threading.Event()
        self._threads = []
        self._frame_id = 0
        self._connected_at: Optional[float] = None
        self._last_client_packet = 0.0
        self._disconnect_count = 0

        # Stats (host side)
        self.stats_lock = threading.Lock()
        self.frames_sent = 0
        self.fragments_sent = 0
        self.bytes_sent = 0
        self.encode_ms_total = 0.0
        self.capture_ms_total = 0.0
        self.last_fps = 0.0
        self.inputs_applied = 0
        self.inputs_duplicate = 0
        self.clipboard_sets = 0
        self.clipboard_gets = 0
        self.keyframes_sent = 0
        self.input_detail = {
            "moves": 0, "left_down": 0, "left_up": 0, "right_down": 0,
            "right_up": 0, "middle_down": 0, "middle_up": 0,
            "wheel": 0, "keys": 0, "texts": 0,
        }
        # Private mode (#51): black screen + mute while the phone controls.
        self.private_mode = PrivateMode(
            blanker=self.cfg.private_blanker,
            muter=self.cfg.private_muter,
            on_change=self._on_private_change,
        )

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        self._stop.clear()
        self._threads = [
            threading.Thread(target=self._net_loop, name="rc-net", daemon=True),
            threading.Thread(target=self._video_loop, name="rc-video", daemon=True),
            threading.Thread(target=self._capture_loop, name="rc-capture", daemon=True),
            threading.Thread(target=self._input_loop, name="rc-input", daemon=True),
            threading.Thread(target=self._clipboard_loop, name="rc-clip", daemon=True),
            threading.Thread(target=self._power_loop, name="rc-power", daemon=True),
        ]
        if self.relay_addr is not None:
            self._threads.append(
                threading.Thread(target=self._relay_loop, name="rc-relay", daemon=True)
            )
        if self.cfg.lan_beacon:
            self._threads.append(
                threading.Thread(target=self._advertise_loop, name="rc-beacon", daemon=True)
            )
        for t in self._threads:
            t.start()

    def beacon_message(self) -> bytes:
        """Build the current beacon line from the live config."""
        # Hostname helps the phone tell laptops apart on a shared network.
        name = "".join(
            ch if 33 <= ord(ch) <= 126 and ch != " " else "_"
            for ch in socket.gethostname()
        )[:32] or "windows"
        mac = (self.cfg.mac or lan_mac()).lower()
        return format_beacon(
            self.host_id.hex(), self.cfg.port, name, mac, self.helper_port
        )

    def _advertise_loop(self) -> None:
        import socket as _s
        beacon_sock = _s.socket(_s.AF_INET, _s.SOCK_DGRAM)
        try:
            beacon_sock.setsockopt(_s.SOL_SOCKET, _s.SO_BROADCAST, 1)
        except OSError:
            pass
        while not self._stop.is_set():
            # Rebuild each round so a changed saved helper_port goes out
            # within one beacon interval, without a restart.
            try:
                beacon_sock.sendto(self.beacon_message(), ("255.255.255.255", BEACON_PORT))
            except (OSError, ValueError):
                pass
            self._stop.wait(2.0)
        try:
            beacon_sock.close()
        except OSError:
            pass

    def _relay_loop(self) -> None:
        """Register the room with the relay and punch a hole toward the phone.

        The punch packets go from the host's session socket to the phone's
        public address that the relay reported, so the host's NAT opens a
        mapping for the direct path. Nothing is sent once a session is up.
        """
        assert self.relay_addr is not None and self.relay_room is not None
        punch = encode_control({"t": "punch"})
        while not self._stop.is_set():
            auth = self._relay_auth()
            if auth is None:
                return
            reg = encode_control(
                {"t": "reg", "room": self.relay_room, "auth": auth}
            )
            self._send_to(self.relay_addr, reg)
            with self._state_lock:
                has_client = self.client_addr is not None
                peer = self._relay_client_addr
            if not has_client and peer is not None:
                self._send_to(peer, punch)
            self._stop.wait(2.0)

    def stop(self) -> None:
        try:
            self.private_mode.close()
        except Exception:
            pass
        self._stop.set()
        for t in self._threads:
            t.join(timeout=2.0)
        self._threads = []
        try:
            self.sock.close()
        except OSError:
            pass
        self.encoder.close()
        if self.capture is not None:
            self.capture.close()
        self.injector.close()

    def pairing_info(self) -> dict:
        return {
            "code": self.code,
            "host_id": self.host_id.hex(),
            "address": f"{self.address[0]}:{self.address[1]}",
            "screen": f"{self.width}x{self.height}@{self.cfg.fps}",
            "encoder": self.encoder.name,
            "mac": (self.cfg.mac or lan_mac()).lower(),
            "helper_port": self.helper_port,
        }

    @property
    def stopped(self) -> bool:
        """True after stop() or after a client close with stop_on_close."""
        return self._stop.is_set()

    @property
    def paused(self) -> bool:
        return self._paused

    def set_paused(self, paused: bool) -> bool:
        """Pause or resume video and input injection. True if it changed."""
        paused = bool(paused)
        if self._paused == paused:
            return False
        self._paused = paused
        if not paused:
            with self._keyframe_lock:
                self._keyframe_wanted = True
        if self.cfg.verbose:
            print(f"[host] control {'paused' if paused else 'resumed'}", flush=True)
        return True

    def _close_session(self) -> None:
        with self._state_lock:
            self.session = None
            self.client_addr = None
            self.c2h = None
            self.h2c = None
            self._connected_at = None
            self.path = None
            self._idle = False
        with self._keyframe_lock:
            self._keyframe_wanted = True
        # A disconnect turns private mode off: the screen and sound come back.
        if self.private_mode.active:
            self.private_mode.set(False)

    # -- private mode ------------------------------------------------------
    @property
    def private(self) -> bool:
        return self.private_mode.active

    def set_private(self, on: bool) -> bool:
        """Turn private mode on or off. True when the state changed."""
        return self.private_mode.set(on)

    def _on_private_change(self, active: bool) -> None:
        if self.cfg.verbose:
            print(f"[host] private mode {'on' if active else 'off'}", flush=True)
        self._send_control(T_PRIVATE, pack_private(active))

    def apply_code(self, code: str, close_session: bool = True) -> bool:
        """Switch to a new pairing code.

        By default the current session is dropped (used when the file is
        rotated out of band). Pass ``close_session=False`` to keep the
        requesting session open, as the phone's rotate request does.
        """
        if code == self.code:
            return False
        self.master = derive_master_key(code, self.host_id)
        self.code = code
        if close_session:
            self._close_session()
        if self.cfg.verbose:
            print("[host] pairing code changed" + ("; old sessions closed" if close_session else ""), flush=True)
        return True

    def rotate_pairing_code(self) -> str:
        """Rotate the pairing code and keep the current session open.

        Returns the new code. Saves it to the pairing file when one is used,
        so new connections (and the wake helper) pick it up.
        """
        new_code = generate_pairing_code()
        if self.cfg.pairing_path:
            info = read_pairing(self.cfg.pairing_path)
            if info is not None and info.get("host_id") == self.host_id.hex():
                new_code = rotate_code(self.cfg.pairing_path)["code"]
        self.apply_code(new_code, close_session=False)
        return self.code

    def apply_helper_port(self, port: int) -> bool:
        """Follow a changed saved helper_port in the beacon. True if changed.

        Only for a host started without an explicit --helper-port: an
        explicit value stays fixed.
        """
        if not self._helper_port_saved:
            return False
        port = int(port)
        if not 0 <= port <= 65535 or port == self.helper_port:
            return False
        self.helper_port = port
        if self.cfg.verbose:
            print(f"[host] helper port in the beacon changed to {port}", flush=True)
        return True

    # -- networking --------------------------------------------------------
    def _send_to(self, addr: tuple, data: bytes) -> None:
        with self._send_lock:
            try:
                self.sock.sendto(data, addr)
            except OSError:
                pass

    def _send_control(self, ptype: int, payload: bytes) -> None:
        with self._state_lock:
            client, chan = self.client_addr, self.h2c
        if client is None or chan is None:
            return
        self._send_to(client, chan.seal(ptype, payload))

    def _handle_hello(self, data: bytes, addr: tuple, pkt: Packet) -> None:
        with self._state_lock:
            same = self.session == pkt.session and self.client_addr == addr
        if same:
            # Duplicate HELLO: the previous ACK may have been lost. Resend it.
            self._send_control(
                T_HELLO_ACK,
                struct.pack(HELLO_ACK_FMT, self.width, self.height, self.cfg.fps, 0),
            )
            return
        now = time.monotonic()
        ip = addr[0]
        if now < self._hello_blocked_until.get(ip, 0.0):
            return
        try:
            cand = SecureChannel(self.master, pkt.session, DIR_C2H)
            _, _ = cand.open(data)
        except Exception:
            self._note_hello_failure(ip, now)
            # Plaintext header so the phone can stop retrying a bad code
            # without the host revealing anything about the real code. It is
            # not encrypted because the phone's key is wrong.
            reject = Packet(type=T_HELLO_REJECT, session=pkt.session, seq=0)
            self._send_to(addr, pack_header(reject))
            return
        self._hello_failures.pop(ip, None)
        with self._state_lock:
            self.session = pkt.session
            self.c2h = cand
            self.h2c = SecureChannel(self.master, pkt.session, DIR_H2C)
            self.client_addr = addr
            self._connected_at = time.monotonic()
            self._last_client_packet = self._connected_at
            self._deduper = InputDeduper()
            self._idle = False
            self.path = "relay" if self._is_relay_addr(addr) else "direct"
        with self._keyframe_lock:
            self._keyframe_wanted = True
        # A new session starts with the screen and sound restored.
        if self.private_mode.active:
            self.private_mode.set(False)
        if self.cfg.verbose:
            print(f"[host] client connected from {addr[0]}:{addr[1]} session={pkt.session:#x}")
            print(f"[host] path: {self.path}", flush=True)
        self._send_control(
            T_HELLO_ACK,
            struct.pack(HELLO_ACK_FMT, self.width, self.height, self.cfg.fps, 0),
        )

    def _note_hello_failure(self, ip: str, now: float) -> None:
        q = self._hello_failures.setdefault(ip, deque())
        q.append(now)
        while q and now - q[0] > 60.0:
            q.popleft()
        if len(q) >= 10:
            self._hello_blocked_until[ip] = now + 60.0
            q.clear()
            if self.cfg.verbose:
                print(f"[host] too many failed pairing attempts from {ip}; blocked for 60 s. "
                      "Wait a minute, then check the pairing code on the phone.")

    def _net_loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue
            except OSError:
                break
            try:
                self._on_datagram(data, addr)
            except (ProtocolError, ReplayError, ValueError):
                continue
            except Exception as exc:  # keep the agent alive on bad packets
                if self.cfg.verbose:
                    print(f"[host] datagram error: {exc!r}")

    def _is_relay_addr(self, addr: tuple) -> bool:
        """True when session packets come through the relay, not directly."""
        if self.relay_addr is None:
            return False
        return addr == self.relay_addr or addr == self._relay_source

    def _relay_auth(self) -> Optional[str]:
        """Room proof for the current pairing key, or None without a room."""
        if self.relay_addr is None or not self.relay_room:
            return None
        return relay_room_auth(derive_relay_key(self.master), self.relay_room)

    def _on_relay_message(self, msg: dict, addr: tuple) -> None:
        t = msg.get("t")
        if t == "punch":
            return  # hole-punch probe from the phone; no reply needed
        if self.relay_addr is not None and addr == self.relay_addr:
            self._relay_source = addr
        if t == "peer" and "client" in msg:
            expected = self._relay_auth()
            if expected is None or not hmac.compare_digest(
                str(msg.get("auth", "")), expected
            ):
                return
            try:
                ip, port = str(msg["client"][0]), int(msg["client"][1])
            except (TypeError, ValueError, IndexError, KeyError):
                return
            with self._state_lock:
                self._relay_client_addr = (ip, port)

    def _set_client_idle(self, idle: bool) -> None:
        """Idle-aware streaming: stop encoding while the phone has no input."""
        with self._state_lock:
            if self._idle == idle:
                return
            self._idle = idle
        if not idle:
            # Resume at once with a keyframe so the phone has a picture again.
            with self._keyframe_lock:
                self._keyframe_wanted = True
        if self.cfg.verbose:
            print(
                f"[host] phone {'idle: frames paused' if idle else 'active: frames resumed'}",
                flush=True,
            )

    def _on_datagram(self, data: bytes, addr: tuple) -> None:
        if len(data) < HEADER_SIZE:
            return
        if self.relay_addr is not None and data[:1] == b"{":
            msg = parse_control(data)
            if msg is not None:
                self._on_relay_message(msg, addr)
                return
        pkt = unpack_header(data)
        with self._state_lock:
            known = (
                self.session is not None
                and pkt.session == self.session
                and addr == self.client_addr
                and self.c2h is not None
            )
            chan = self.c2h
        if not known:
            if pkt.type == T_HELLO:
                self._handle_hello(data, addr, pkt)
            return
        assert chan is not None
        pkt, payload = chan.open(data)
        self._last_client_packet = time.monotonic()
        t = pkt.type
        if t == T_IDLE:
            try:
                self._set_client_idle(unpack_idle(payload))
            except ProtocolError:
                pass
            return
        if t == T_PRIVATE:
            try:
                self.set_private(unpack_private(payload))
            except ProtocolError:
                pass
            return
        if t == T_INPUT:
            if self._idle:
                # Input is back: resume at once, even if T_IDLE(0) was lost.
                self._set_client_idle(False)
            seq, event = decode_input(payload)
            if self._deduper.accept(seq):
                self._send_control(T_INPUT_ACK, struct.pack("<I", seq))
                try:
                    self._input_q.put_nowait(event)
                except queue.Full:
                    pass
            else:
                self.inputs_duplicate += 1
                self._send_control(T_INPUT_ACK, struct.pack("<I", seq))
        elif t == T_KEYFRAME_REQ:
            with self._keyframe_lock:
                self._keyframe_wanted = True
        elif t == T_PING:
            # Echo the client's timestamp and add the host's monotonic clock so
            # the phone can estimate the clock offset (see docs/PROTOCOL.md).
            self._send_control(T_PONG, payload + struct.pack("<Q", time.monotonic_ns()))
        elif t == T_QUALITY:
            # Quality preset from the phone: fps and bitrate. Applied by the
            # video thread at the next frame.
            if len(payload) >= 6:
                qfps, qbitrate = struct.unpack_from("<HI", payload, 0)
                if 5 <= qfps <= 120 and 200_000 <= qbitrate <= 20_000_000:
                    self._pending_quality = (qfps, qbitrate)
        elif t == T_CLIPBOARD_SET:
            if payload:
                text = truncate_utf8(payload.decode("utf-8", "replace"))
                self._enqueue_clipboard("set", text)
        elif t == T_CLIPBOARD_GET:
            self._enqueue_clipboard("get", "")
        elif t == T_ROTATE_CODE:
            new_code = self.rotate_pairing_code()
            self._send_control(T_ROTATE_CODE_RESULT, new_code.encode("utf-8"))
        elif t == T_POWER:
            try:
                action = unpack_power(payload)
            except ProtocolError:
                action = None
            if action is not None:
                try:
                    self._power_q.put_nowait(action)
                except queue.Full:
                    self._send_control(T_POWER_RESULT, pack_power_result(action, 2))
        elif t == T_MONITORS:
            if len(payload) == 0:
                self._send_monitors_result()
            elif len(payload) == 1:
                # Picked by the phone: the video thread switches the capture
                # and answers with the new list.
                self._pending_monitor = payload[0]
        # Unknown types are ignored.

    # -- input injection ---------------------------------------------------
    def _input_loop(self) -> None:
        while not self._stop.is_set():
            try:
                event = self._input_q.get(timeout=0.05)
            except queue.Empty:
                continue
            if event.type != EV_CLOSE and self._paused:
                # Paused from the tray: drop input until resume.
                continue
            try:
                with self._injector_lock:
                    self.injector.apply(event)
                self.inputs_applied += 1
                self._count_input(event)
            except Exception as exc:
                if self.cfg.verbose:
                    print(f"[host] inject error: {exc!r}")
            if event.type in (EV_MOUSE_MOVE, EV_MOUSE_BUTTON):
                self._cursor = (event.x, event.y)
                self._send_control(T_CURSOR, struct.pack("<HHB", event.x, event.y, 1))
            elif event.type == EV_CLOSE:
                if self.cfg.verbose:
                    print("[host] client closed the session")
                self._close_session()
                if self.cfg.stop_on_close:
                    self._stop.set()

    def _count_input(self, event) -> None:
        d = self.input_detail
        if event.type == EV_MOUSE_MOVE:
            d["moves"] += 1
        elif event.type == EV_MOUSE_BUTTON:
            side = "left" if event.button == MOUSE_LEFT else (
                "right" if event.button == MOUSE_RIGHT else "middle"
            )
            d[side + ("_down" if event.pressed else "_up")] += 1
        elif event.type == EV_WHEEL:
            d["wheel"] += 1
        elif event.type == EV_KEY:
            d["keys"] += 1
        elif event.type == EV_TEXT:
            d["texts"] += 1

    # -- clipboard ---------------------------------------------------------
    def _enqueue_clipboard(self, kind: str, text: str) -> None:
        try:
            self._clip_q.put_nowait((kind, text))
        except queue.Full:
            pass

    def _clipboard_loop(self) -> None:
        """Run clipboard work off the network thread; xclip can block."""
        while not self._stop.is_set():
            try:
                kind, text = self._clip_q.get(timeout=0.05)
            except queue.Empty:
                continue
            if kind == "set":
                try:
                    self.clipboard.write(text)
                    self.clipboard_sets += 1
                except ClipboardError as exc:
                    if self.cfg.verbose:
                        print(f"[host] clipboard set failed: {exc}. "
                              "Check the clipboard works on the laptop, then try again.", flush=True)
            else:
                try:
                    data = truncate_utf8(self.clipboard.read())
                    payload = pack_clipboard_data(CLIPBOARD_STATUS_OK, data)
                    self.clipboard_gets += 1
                except ClipboardError as exc:
                    payload = pack_clipboard_data(CLIPBOARD_STATUS_ERROR, "")
                    if self.cfg.verbose:
                        print(f"[host] clipboard get failed: {exc}. "
                              "Check the clipboard works on the laptop, then try again.", flush=True)
                self._send_control(T_CLIPBOARD_DATA, payload)

    # -- power actions (#50) ------------------------------------------------
    def _power_loop(self) -> None:
        while not self._stop.is_set():
            try:
                action = self._power_q.get(timeout=0.05)
            except queue.Empty:
                continue
            status = run_power(action)
            if self.cfg.verbose:
                print(f"[host] power action {action}: status {status}", flush=True)
            try:
                self._send_control(T_POWER_RESULT, pack_power_result(action, status))
            except OSError:
                pass

    # -- video pipeline ----------------------------------------------------
    def _take_frame(self, frame_id: int, capture_ns: int, encode_ns: int, data: bytes, key: bool) -> None:
        with self._state_lock:
            client, chan = self.client_addr, self.h2c
        if client is None or chan is None:
            return
        datagrams = fragment_frame(
            chan,
            frame_id,
            data,
            capture_ns,
            encode_ns,
            self.width,
            self.height,
            key,
            self.cfg.mtu,
        )
        for d in datagrams:
            self._send_to(client, d)
        with self.stats_lock:
            self.frames_sent += 1
            self.fragments_sent += len(datagrams)
            self.bytes_sent += sum(len(d) for d in datagrams)
            if key:
                self.keyframes_sent += 1

    def _capture_loop(self) -> None:
        """Grab frames in their own thread, so capture and encode overlap."""
        timer = capture_fps_timer(self.cfg.fps)
        while not self._stop.is_set():
            next(timer)
            with self._state_lock:
                has_client = self.client_addr is not None
            if not has_client or self._idle or self._paused:
                time.sleep(0.005)
                continue
            cap_t0 = time.monotonic_ns()
            with self._pipeline_lock:
                try:
                    frame = self.capture.grab()
                    # Convert here, not in the video loop, so the video loop
                    # only encodes and sends. The conversion is part of
                    # capture time.
                    frame = self.encoder.prepare(frame)
                except Exception as exc:
                    if self._stop.is_set():
                        break
                    # A capture error (for example DXGI access lost) must not
                    # end the host. Rebuild the capture and keep serving.
                    self._restart_capture(exc)
                    continue
                cap_t1 = time.monotonic_ns()
                # Keep only the newest frame: if the encoder is behind, drop
                # the older frame instead of queueing latency.
                try:
                    self._capture_q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._capture_q.put_nowait((frame, cap_t0, cap_t1))
                except queue.Full:
                    pass

    def _restart_capture(self, exc: Exception) -> None:
        """Build a new capture source after an error, keeping the stream size."""
        if self.cfg.verbose:
            print(f"[host] capture error: {exc!r}; restarting capture", flush=True)
        old, self.capture = self.capture, None
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        candidates = [
            (self.cfg.capture, self.cfg.monitor),
            ("auto", 0),
            ("mss", self.cfg.monitor),
            ("mss", 0),
            ("synthetic", 0),
        ]
        while not self._stop.is_set():
            for backend, monitor in candidates:
                if monitor < 0:
                    continue
                try:
                    cap = create_capture(backend, self.width, self.height, monitor)
                except Exception:
                    continue
                if cap.width != self.width or cap.height != self.height:
                    try:
                        cap.close()
                    except Exception:
                        pass
                    continue
                self.capture = cap
                if self.cfg.verbose:
                    print(
                        f"[host] capture restarted with {backend} monitor {monitor}",
                        flush=True,
                    )
                return
            time.sleep(0.5)

    def _drain_capture_q(self) -> None:
        """Drop a stale grabbed frame (no client, idle or paused)."""
        while True:
            try:
                self._capture_q.get_nowait()
            except queue.Empty:
                return

    def _video_loop(self) -> None:
        timer = capture_fps_timer(self.cfg.fps)
        window_start = time.monotonic()
        window_frames = 0
        while not self._stop.is_set():
            next(timer)
            with self._state_lock:
                has_client = self.client_addr is not None
                last_rx = self._last_client_packet
            if (
                has_client
                and self.cfg.idle_timeout > 0
                and time.monotonic() - last_rx > self.cfg.idle_timeout
            ):
                if self.cfg.verbose:
                    print("[host] client silent; session closed", flush=True)
                self._close_session()
                has_client = False
            if not has_client:
                self._drain_capture_q()
                time.sleep(0.005)
                continue
            if self._idle or self._paused:
                # Idle streaming (no input from the phone) or pause control
                # from the tray: do not capture or encode. Input or resume
                # sends a keyframe.
                self._drain_capture_q()
                time.sleep(0.005)
                continue

            if self._pending_quality is not None:
                self._apply_quality(*self._pending_quality)
                self._pending_quality = None
            pending_monitor = self._pending_monitor
            if pending_monitor is not None:
                # Clear first so a pick made during the switch is not lost.
                self._pending_monitor = None
                self._apply_monitor(pending_monitor)
            if self._quality_fps < self.cfg.fps:
                now = time.monotonic()
                if now - self._last_frame_at < 1.0 / self._quality_fps - 0.003:
                    continue
                self._last_frame_at = now

            try:
                frame, cap_t0, cap_t1 = self._capture_q.get(timeout=0.5)
            except queue.Empty:
                continue

            with self._keyframe_lock:
                want_key = self._keyframe_wanted
                self._keyframe_wanted = False
            if want_key:
                self.encoder.force_keyframe()

            enc_t0 = time.monotonic_ns()
            packets = self.encoder.encode(frame)
            enc_t1 = time.monotonic_ns()
            if not packets:
                continue
            data = b"".join(packets)
            self._frame_id += 1
            # Determine keyframe from the encoded bitstream: an IDR NAL (type 5).
            key = _contains_idr(data)
            self._take_frame(self._frame_id, cap_t1, enc_t1, data, key)

            with self.stats_lock:
                self.encode_ms_total += (enc_t1 - enc_t0) / 1e6
                self.capture_ms_total += (cap_t1 - cap_t0) / 1e6
                window_frames += 1
                now = time.monotonic()
                if now - window_start >= 1.0:
                    self.last_fps = window_frames / (now - window_start)
                    window_frames = 0
                    window_start = now

    def _apply_quality(self, fps: int, bitrate: int) -> None:
        """Switch the video fps and bitrate (same resolution) at runtime."""
        self._quality_fps = fps
        if bitrate != self._bitrate:
            old = self.encoder
            try:
                self.encoder = H264Encoder(
                    self.width, self.height, self.cfg.fps, bitrate,
                    encoder=old.name,
                )
                self._bitrate = bitrate
                old.close()
            except Exception as exc:
                if self.cfg.verbose:
                    print(f"[host] quality change failed: {exc!r}. "
                          "The old quality stays; try the change again.", flush=True)
        with self._keyframe_lock:
            self._keyframe_wanted = True
        if self.cfg.verbose:
            print(f"[host] quality set: {fps} fps, {bitrate // 1000} kbps", flush=True)

    def _send_monitors_result(self) -> None:
        mons = list_monitors(self.cfg.capture, self.cfg.width, self.cfg.height)
        current = self._monitor if 0 <= self._monitor < len(mons) else 0
        payload = pack_monitors_result(
            current,
            [(m["width"], m["height"], m["primary"]) for m in mons],
        )
        self._send_control(T_MONITORS_RESULT, payload)

    def _apply_monitor(self, index: int) -> None:
        """Share another monitor: new capture, encoder, injector and a keyframe."""
        try:
            new_cap = create_capture(
                self.cfg.capture, self.cfg.width, self.cfg.height, index
            )
        except Exception as exc:
            if self.cfg.verbose:
                print(f"[host] monitor change failed: {exc!r}. "
                          "The current monitor stays shared; pick it again to retry.", flush=True)
            self._send_monitors_result()
            return
        old_cap, old_enc, old_inj = self.capture, self.encoder, self.injector
        try:
            new_enc = H264Encoder(
                new_cap.width, new_cap.height, self.cfg.fps, self._bitrate,
                encoder=old_enc.name,
            )
            new_inj = create_injector(
                self.cfg.injector, new_cap.width, new_cap.height,
                new_cap.left, new_cap.top,
            )
        except Exception as exc:
            new_cap.close()
            if self.cfg.verbose:
                print(f"[host] monitor change failed: {exc!r}. "
                          "The current monitor stays shared; pick it again to retry.", flush=True)
            self._send_monitors_result()
            return
        # The capture thread must not convert with the old encoder or leave a
        # frame of the old size in the queue.
        with self._pipeline_lock:
            self.capture, self.encoder = new_cap, new_enc
            self.width, self.height = new_cap.width, new_cap.height
            self._monitor = index
            self._drain_capture_q()
        # Swap and close the old injector under the lock, so the input
        # thread cannot call apply() on it after close().
        with self._injector_lock:
            self.injector = new_inj
            old_inj.close()
        old_enc.close()
        old_cap.close()
        with self._keyframe_lock:
            self._keyframe_wanted = True
        if self.cfg.verbose:
            print(
                f"[host] monitor set: {index} ({self.width}x{self.height})",
                flush=True,
            )
        self._send_monitors_result()

    def stats_snapshot(self) -> dict:
        with self.stats_lock:
            fs = self.frames_sent
            return {
                "frames_sent": fs,
                "fragments_sent": self.fragments_sent,
                "bytes_sent": self.bytes_sent,
                "fps": round(self.last_fps, 1),
                "avg_encode_ms": round(self.encode_ms_total / fs, 3) if fs else 0.0,
                "avg_capture_ms": round(self.capture_ms_total / fs, 3) if fs else 0.0,
                "keyframes_sent": self.keyframes_sent,
                "paused": self._paused,
                "inputs_applied": self.inputs_applied,
                "inputs_duplicate": self.inputs_duplicate,
                "inputs_detail": dict(self.input_detail),
                "clipboard_sets": self.clipboard_sets,
                "clipboard_gets": self.clipboard_gets,
                "encoder": self.encoder.name,
                "quality_fps": self._quality_fps,
                "target_bitrate": self._bitrate,
                "client_idle": self._idle,
                "private": self.private_mode.active,
                "path": self.path,
            }


def _contains_idr(annexb: bytes) -> bool:
    """True if an Annex-B access unit contains an IDR slice (NAL type 5)."""
    i = annexb.find(b"\x00\x00\x00\x01")
    while i != -1:
        if i + 4 < len(annexb):
            nal_type = annexb[i + 4] & 0x1F
            if nal_type == 5:
                return True
        i = annexb.find(b"\x00\x00\x00\x01", i + 4)
    i = annexb.find(b"\x00\x00\x01")
    while i != -1:
        if i + 3 < len(annexb) and annexb[i + 3] & 0x1F == 5 and (
            i == 0 or annexb[i - 1] != 0
        ):
            return True
        i = annexb.find(b"\x00\x00\x01", i + 3)
    return False
