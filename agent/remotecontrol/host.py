"""Laptop agent: capture -> encode -> UDP video, receive input and inject it."""
from __future__ import annotations

import hmac
import queue
import socket
import struct
import threading
import time
import warnings
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np

from .audio import AUDIO_ENCODERS, AudioCaptureError, OpusEncoder, create_audio_capture
from .beacon import BEACON_PORT, format_beacon, lan_mac
from .capture import (
    CaptureSource,
    capture_fps_timer,
    create_capture,
    list_monitors,
    scale_capture,
)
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
from .encoder import H264Encoder, contains_hevc_keyframe, contains_idr, is_hevc_name
from .files import FileReceiver
from .injector import Injector, create_injector
from .inputs import (
    EV_CLOSE,
    EV_KEY,
    EV_KEY_EXT,
    EV_MOUSE_BUTTON,
    EV_MOUSE_MOVE,
    EV_TEXT,
    EV_WHEEL,
    MOUSE_LEFT,
    MOUSE_RIGHT,
    InputDeduper,
    decode_input,
)
from .net import format_hostport, open_udp, resolve_host
from .pacer import pace_plan, send_paced
from .pairing import (
    approve_phone,
    load_or_create_pairing,
    read_approved_phones,
    read_pairing,
    rotate_code,
)
from .power import POWER_LOCK, run_power
from .private_mode import PrivateMode
from .protocol import (
    AUDIO_BITRATE_DEFAULT_KBPS,
    AUDIO_BITRATE_MAX_KBPS,
    AUDIO_BITRATE_MIN_KBPS,
    AUDIO_FLAG_SILENCE,
    AUDIO_FLAG_STEREO,
    AUDIO_REASON_NO_CAPTURE,
    AUDIO_REASON_NO_CODEC,
    AUDIO_REASON_NOT_SUPPORTED,
    AUDIO_REASON_OK,
    AUDIO_STATE_OFF,
    AUDIO_STATE_ON,
    AUDIO_STATE_UNAVAILABLE,
    CAP_AUDIO,
    CAP_CAPTURE_SIZE,
    CAP_CODEC_SWITCH,
    CAP_FEC,
    CAP_FEEDBACK,
    CAP_FILE_TRANSFER,
    CAP_REJECT_REASON,
    CAPTURE_SIZE_BAD,
    CAPTURE_SIZE_NOT_SUPPORTED,
    CAPTURE_SIZE_OK,
    CLIPBOARD_STATUS_ERROR,
    CLIPBOARD_STATUS_OK,
    CODEC_H264,
    CODEC_HEVC,
    CODEC_SWITCH_FAILED,
    CODEC_SWITCH_NOT_SUPPORTED,
    CODEC_SWITCH_OK,
    DEFAULT_MTU,
    HEADER_SIZE,
    REJECT_APPROVAL,
    REJECT_BAD_CODE,
    REJECT_BUSY,
    REJECT_IN_USE,
    STATS_BITRATE_MAX,
    STATS_BITRATE_MIN,
    T_AUDIO,
    T_AUDIO_CONFIG,
    T_AUDIO_STATE,
    T_CAPTURE_SIZE,
    T_CAPTURE_SIZE_RESULT,
    T_CLIPBOARD_ACK,
    T_CLIPBOARD_DATA,
    T_CLIPBOARD_GET,
    T_CLIPBOARD_SET,
    T_CODEC_REQ,
    T_CODEC_STATE,
    T_CURSOR,
    T_FILE_CANCEL,
    T_FILE_CHUNK,
    T_FILE_DONE,
    T_FILE_OFFER,
    T_HELLO,
    T_HELLO_ACK,
    T_HELLO_REJECT,
    T_IDLE,
    T_INPUT,
    T_INPUT_ACK,
    T_KEYFRAME_REQ,
    T_MONITORS,
    T_MONITORS_RESULT,
    T_PING,
    T_PONG,
    T_POWER,
    T_POWER_RESULT,
    T_PRIVATE,
    T_QUALITY,
    T_ROTATE_CODE,
    T_ROTATE_CODE_RESULT,
    T_STATS,
    WAKE_HELPER_PORT,
    Packet,
    ProtocolError,
    SecureChannel,
    fragment_frame,
    negotiate_caps,
    pack_audio,
    pack_audio_state,
    pack_capture_size_result,
    pack_clipboard_ack,
    pack_clipboard_data,
    pack_codec_state,
    pack_header,
    pack_hello_ack,
    pack_monitors_result,
    pack_power_result,
    pack_private,
    pack_reject_reason,
    parse_hello,
    parse_hello_phone,
    pick_codec,
    truncate_utf8,
    unpack_audio_config,
    unpack_audio_state,
    unpack_capture_size,
    unpack_codec_req,
    unpack_header,
    unpack_idle,
    unpack_power,
    unpack_private,
    unpack_stats,
)
from .qr import lan_ipv4, lan_ipv6
from .relay import encode_control, parse_control
from .stats import SampleSet

# Capabilities the host supports. HELLO_ACK carries the ones both sides
# share, so an old phone (no capability block) gets the short 7-byte ack.
HOST_CAPS_FLAGS = (
    CAP_FEEDBACK | CAP_REJECT_REASON | CAP_AUDIO | CAP_FEC | CAP_CAPTURE_SIZE
    | CAP_CODEC_SWITCH
)
# File transfer (#138) stays off until the Android side ships. The host
# answers these packets only when HostConfig.file_transfer is on and the
# phone also lists CAP_FILE_TRANSFER.
HOST_CAPS_FLAGS_FILES = HOST_CAPS_FLAGS | CAP_FILE_TRANSFER

# Pairing approval (#58): an unknown phone id waits this long for the user
# to approve it on the laptop. The phone repeats HELLO during the wait.
APPROVAL_TIMEOUT_S = 60.0

# Rate control (Phase 2): forced keyframes are at least this far apart, so a
# flood of keyframe requests cannot force a keyframe on every frame.
KEYFRAME_COOLDOWN_S = 0.25

# Rate control: follow the phone's bitrate request when it differs by this
# much (6 %). A bitrate change now edits the open encoder, so small steps
# are cheap.
BITRATE_STEP_MIN = 0.06
# Queue delay (jitter) above this, with no request from the phone, lowers the
# bitrate by one small step (25 % max). It clears after the delay is low.
BITRATE_STEP_MAX = 0.25
DELAY_HIGH_MS = 40.0
DELAY_LOW_MS = 20.0

# Adaptive FEC: the parity datagram and the repeated last fragment go out
# only while the phone reports loss, and for this many seconds after.
FEC_HOLD_S = 10.0


def fec_wanted(caps: Optional[int], loss_age_s: Optional[float],
               hold_s: float = FEC_HOLD_S) -> bool:
    """True when the phone set CAP_FEC and reported loss recently."""
    if caps is None or not (caps & CAP_FEC):
        return False
    return loss_age_s is not None and loss_age_s <= hold_s


def should_skip_frame(encode_ns: int, fps: int) -> bool:
    """True when the last encode took longer than one frame period."""
    if fps <= 0 or encode_ns <= 0:
        return False
    return encode_ns > 1_000_000_000 / fps


def keyframe_allowed(now: float, last_key_at: float, cooldown: float = KEYFRAME_COOLDOWN_S) -> bool:
    """True when a forced keyframe may go out now (cooldown has passed)."""
    if last_key_at <= 0:
        return True
    return now - last_key_at >= cooldown


# Stride for the fast sample in frames_differ: a moving screen is caught
# on a small sample, so the full byte compare only runs for a near-still screen.
_DIFF_SAMPLE = 8


def frames_differ(prev, cur) -> bool:
    """True when cur is a different picture from prev (None counts as different)."""
    if prev is None:
        return True
    if prev.shape != cur.shape or prev.dtype != cur.dtype:
        return True
    # Cheap path: compare every 8th row and column first. Most changed frames
    # differ here, so the full frame is not read.
    if not np.array_equal(prev[::_DIFF_SAMPLE, ::_DIFF_SAMPLE], cur[::_DIFF_SAMPLE, ::_DIFF_SAMPLE]):
        return True
    # Small changes (a cursor, one pixel) are only in the full compare.
    return not np.array_equal(prev, cur)
HOST_CODECS = (CODEC_H264, CODEC_HEVC)


def host_codecs_for(encoder: str):
    """Codecs the host offers for this --encoder value (HEVC first)."""
    wanted = (encoder or "auto").strip().lower()
    if wanted in ("auto", "") or is_hevc_name(wanted):
        return (CODEC_HEVC, CODEC_H264)
    return (CODEC_H264,)


CODEC_NAMES = {CODEC_H264: "h264", CODEC_HEVC: "hevc"}


def codec_names(codecs) -> str:
    """Codec list for logs, for example "h264,hevc"."""
    return ",".join(CODEC_NAMES.get(c, str(c)) for c in codecs) or "none"


def _stage_summary(values: deque[float]) -> dict:
    """p50/p90/p99 of one stage over its rolling window (ms, 3 decimals)."""
    if not values:
        return {"n": 0}
    s = SampleSet(list(values)).summary()
    return {
        "n": s["n"],
        "p50": round(s["p50"], 3),
        "p90": round(s["p90"], 3),
        "p99": round(s["p99"], 3),
    }


def _jank_cause(capture: dict, encode: dict, fps: int) -> str:
    """Name the stage whose p99 is over one frame period, or "none"."""
    budget = 1000.0 / fps if fps else 33.3
    worst, cause = budget, "none"
    if capture.get("n") and capture["p99"] > worst:
        worst, cause = capture["p99"], "capture"
    if encode.get("n") and encode["p99"] > worst:
        worst, cause = encode["p99"], "encode"
    return cause


def advertise_host(bind: str, bound: str) -> str:
    """Host text for pairing: the bound address, or the laptop LAN address
    when the host listens on all interfaces.

    A wildcard bind (0.0.0.0 or ::) gives [::] or 0.0.0.0 as the socket name.
    A phone cannot connect to that, so show the LAN address instead, the same
    one the QR code uses. A specific bind address stays as it is.
    """
    b = (bind or "").strip().strip("[]")
    h = str(bound or "").strip().strip("[]")
    if h not in ("", "0.0.0.0", "::"):
        return h
    if b == "::":
        return lan_ipv6() or lan_ipv4()
    return lan_ipv4()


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
    # Lock the laptop screen when the phone closes the session (#258).
    lock_on_disconnect: bool = False
    # Refuse a new phone while a session is active (#128). Off by default:
    # a new HELLO replaces the active session, as before.
    single_client: bool = False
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
    # Audio streaming (#137): "auto" opens WASAPI loopback on the host,
    # "none" always answers unavailable. Tests pass a fake object in
    # audio_capture (read() -> s16le PCM frame, close()).
    audio: str = "auto"
    audio_capture: Optional[object] = None
    # Opus encoder from the allowlist (libopus only).
    audio_encoder: str = "libopus"
    # File transfer (#138): on only when the user sets --file-transfer.
    # Off by default until the Android side ships (C step 4).
    file_transfer: bool = False
    # Save folder for received files. None means Downloads/RemoteControl.
    files_dir: Optional[str] = None


class Host:
    def __init__(self, cfg: Optional[HostConfig] = None):
        self.cfg = cfg or HostConfig()
        if self.cfg.audio_encoder not in AUDIO_ENCODERS:
            raise ValueError(f"unknown audio encoder {self.cfg.audio_encoder!r}")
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
            self.relay_addr = resolve_host(str(relay_host), int(relay_port))
            self.relay_room = str(self.cfg.relay_room)
        self.path: Optional[str] = None
        self._relay_client_addr: Optional[tuple] = None
        self._relay_source: Optional[tuple] = None
        # True while the phone has no input (T_IDLE). Info only: change
        # detection already stops frames on a still screen, and a changing
        # screen (a video, a download) must keep streaming while the phone
        # has no input.
        self._idle = False
        # Last auto-update message, shown in the tray menu when set.
        self.update_message: Optional[str] = None

        # Basic online guessing defence: after repeated failed HELLO opens from
        # one address, ignore it for a while. Offline guessing is stopped by
        # the 128-bit token, not by this.
        self._hello_failures: dict = {}
        self._hello_blocked_until: dict = {}
        # Pairing approval (#58): known phone ids (hex) and the one request
        # that waits for the user. Empty when no pairing file is used.
        self._approved_phones: set = (
            set(read_approved_phones(self.cfg.pairing_path))
            if self.cfg.pairing_path else set()
        )
        self._pending_approval: Optional[dict] = None
        # Last phone id that was refused on the laptop; it gets REJECT_BAD_CODE.
        self._denied_phone: Optional[str] = None
        self._approval_lock = threading.Lock()
        # Negotiated capabilities of the current session, None for an old phone.
        self.session_caps = None

        # Dual-stack UDP socket: IPv4 and IPv6. net.py turns off the Windows
        # WSAECONNRESET report for ICMP port-unreachable from a dead client.
        self.sock = open_udp(self.cfg.bind, self.cfg.port, buffers=True)
        self.sock.settimeout(0.05)
        self.address = self.sock.getsockname()

        self.capture: CaptureSource = create_capture(
            self.cfg.capture, self.cfg.width, self.cfg.height, self.cfg.monitor
        )
        # The screen source itself, before any size wrapper. A capture size
        # change keeps this source open: a second DXGI camera on the same
        # output crashes the host (#259).
        self._base_capture: CaptureSource = self.capture
        self.width = self.capture.width
        self.height = self.capture.height
        self.encoder = H264Encoder(
            self.width, self.height, self.cfg.fps, self.cfg.bitrate,
            encoder=self.cfg.encoder,
        )
        self._bitrate = self.cfg.bitrate
        self._quality_fps = self.cfg.fps
        self._pending_quality: Optional[tuple] = None
        # Phone rate request from T_STATS, applied by the video thread.
        self._pending_bitrate: Optional[int] = None
        self._delay_lowered = False
        # Rate control (Phase 2): last encode time, last forced keyframe time
        # and the count of frames dropped because the encoder was too slow.
        self._last_encode_ns = 0
        self._last_key_at = 0.0
        self.frames_skipped = 0
        # Change detection: the last frame that was encoded, kept to compare
        # the next grabbed frame against it. None means the next frame is new.
        self._last_frame = None
        self.frames_unchanged = 0
        # Shared monitor (#64): picked from the phone or by --monitor.
        self._monitor = self.cfg.monitor
        self._pending_monitor: Optional[int] = None
        # Capture resolution (#259): None until the phone asks for a size.
        self._pending_capture_size: Optional[tuple] = None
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
        # Number of threads waiting to change the pipeline (monitor, capture
        # size, codec). The capture loop yields while it is not zero, so it
        # cannot starve the change on _pipeline_lock on a slow machine.
        self._pipeline_waiters = 0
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
        # Rolling per-stage samples (last 300 sent frames) for p50/p90/p99.
        self.encode_samples: deque[float] = deque(maxlen=300)
        self.capture_samples: deque[float] = deque(maxlen=300)
        self.last_fps = 0.0
        self.inputs_applied = 0
        self.inputs_duplicate = 0
        self.clipboard_sets = 0
        self.clipboard_gets = 0
        self.keyframes_sent = 0
        self.feedback_packets = 0
        self.audio_frames_sent = 0
        self.audio_bytes_sent = 0
        self.client_feedback: Optional[dict] = None
        self._loss_seen_at: Optional[float] = None
        self._prep_raw = None
        self._prep_frame = None
        self._prep_encoder = None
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
        # Audio streaming (#137): off by default; the phone asks first.
        self._audio_requested = threading.Event()
        self._audio_running = False
        self._audio_bitrate_kbps = AUDIO_BITRATE_DEFAULT_KBPS
        self._audio_lock = threading.Lock()
        self._audio_capture_obj = None
        self._audio_encoder_obj = None
        # File transfer (#138, C step 3): host-side receiver. Off by default.
        self.files = FileReceiver(
            save_dir=Path(self.cfg.files_dir) if self.cfg.files_dir else None,
            queue_packet=self._send_control,
            on_change=lambda: None,
        )

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        self._stop.clear()
        self.files.start()
        self._threads = [
            threading.Thread(target=self._net_loop, name="rc-net", daemon=True),
            threading.Thread(target=self._video_loop, name="rc-video", daemon=True),
            threading.Thread(target=self._capture_loop, name="rc-capture", daemon=True),
            threading.Thread(target=self._input_loop, name="rc-input", daemon=True),
            threading.Thread(target=self._clipboard_loop, name="rc-clip", daemon=True),
            threading.Thread(target=self._power_loop, name="rc-power", daemon=True),
            threading.Thread(target=self._audio_loop, name="rc-audio", daemon=True),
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
        self._audio_requested.clear()
        self._stop.set()
        self.files.stop()
        for t in self._threads:
            t.join(timeout=2.0)
        self._threads = []
        try:
            self.sock.close()
        except OSError:
            pass
        self.encoder.close()
        if self.capture is not None and self.capture is not self._base_capture:
            self.capture.close()
        if self._base_capture is not None:
            self._base_capture.close()
        self.injector.close()

    def pairing_info(self) -> dict:
        return {
            "code": self.code,
            "host_id": self.host_id.hex(),
            "address": format_hostport(
                advertise_host(self.cfg.bind, self.address[0]), self.address[1]
            ),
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
        self._audio_requested.clear()
        self._audio_running = False
        self._audio_bitrate_kbps = AUDIO_BITRATE_DEFAULT_KBPS
        self.files.drop_active()
        self._last_frame = None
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

    def _send_hello_reject(self, addr: tuple, session: int, reason: int) -> None:
        """Plaintext HELLO_REJECT with one reason byte (the phone's key may be wrong)."""
        reject = Packet(type=T_HELLO_REJECT, session=session, seq=0)
        self._send_to(addr, pack_header(reject) + pack_reject_reason(reason))

    def _handle_hello(self, data: bytes, addr: tuple, pkt: Packet) -> None:
        with self._state_lock:
            same = self.session == pkt.session and self.client_addr == addr
        if same:
            # Duplicate HELLO: the previous ACK may have been lost. Resend it.
            self._send_control(
                T_HELLO_ACK,
                pack_hello_ack(self.width, self.height, self.cfg.fps, self.session_caps),
            )
            return
        now = time.monotonic()
        ip = addr[0]
        if now < self._hello_blocked_until.get(ip, 0.0):
            return
        try:
            cand = SecureChannel(self.master, pkt.session, DIR_C2H)
            _, hello_plain = cand.open(data)
        except Exception:
            self._note_hello_failure(ip, now)
            # Plaintext header + reason byte so the phone can stop retrying a
            # bad code without the host revealing anything about the real code.
            # It is not encrypted because the phone's key is wrong.
            self._send_hello_reject(addr, pkt.session, REJECT_BAD_CODE)
            return
        self._hello_failures.pop(ip, None)
        if self.cfg.single_client:
            with self._state_lock:
                active = self.session is not None
            if active:
                # A second phone is refused with a clear reason; the active
                # session keeps running (#128).
                if self.cfg.verbose:
                    print(
                        "[host] refused a second phone: a session is active "
                        "(--single-client)",
                        flush=True,
                    )
                self._send_hello_reject(addr, pkt.session, REJECT_IN_USE)
                return
        if not self._check_phone_approval(hello_plain, pkt.session, addr):
            return
        client_caps = parse_hello(hello_plain)[1]
        if self.cfg.verbose:
            c_flags, c_codecs = client_caps if client_caps is not None else (0, ())
            print(
                f"[host] client HELLO caps: flags={c_flags:#x} "
                f"codecs={codec_names(c_codecs)}",
                flush=True,
            )
        host_flags = HOST_CAPS_FLAGS_FILES if self.cfg.file_transfer else HOST_CAPS_FLAGS
        session_caps = negotiate_caps(
            client_caps, host_flags, host_codecs_for(self.cfg.encoder)
        )
        if pick_codec(session_caps) == CODEC_HEVC:
            if not self._switch_codec("hevc"):
                # HEVC encoder did not open: fall back to H.264 for this phone.
                flags, codecs = session_caps
                kept = tuple(c for c in codecs if c != CODEC_HEVC) or (CODEC_H264,)
                session_caps = (flags, kept)
        elif getattr(self.encoder, "video_codec", "h264") == "hevc":
            self._switch_codec("h264")
        if self.cfg.verbose:
            picked = pick_codec(session_caps)
            fec_on = bool(session_caps is not None and session_caps[0] & CAP_FEC)
            print(
                f"[host] session codec: {CODEC_NAMES.get(picked, str(picked))} "
                f"({self.encoder.name}), FEC {'on' if fec_on else 'off'}",
                flush=True,
            )
        with self._state_lock:
            self.session = pkt.session
            self.c2h = cand
            self.h2c = SecureChannel(self.master, pkt.session, DIR_H2C)
            self.client_addr = addr
            self._connected_at = time.monotonic()
            self._last_client_packet = self._connected_at
            self._deduper = InputDeduper()
            self._idle = False
            self.session_caps = session_caps
            # A new session starts with audio off.
            self._audio_requested.clear()
            self._audio_running = False
            self._audio_bitrate_kbps = AUDIO_BITRATE_DEFAULT_KBPS
            self._pending_bitrate = None
            # Received .part files stay for resume, but the active transfer
            # belongs to the closed session and stops here.
            self.files.drop_active()
            self.path = "relay" if self._is_relay_addr(addr) else "direct"
        with self.stats_lock:
            self.feedback_packets = 0
            self.client_feedback = None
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
            pack_hello_ack(self.width, self.height, self.cfg.fps, session_caps),
        )

    def _check_phone_approval(self, hello_plain: bytes, session: int, addr: tuple) -> bool:
        """True when this HELLO may go on. Unknown phone ids wait (#58)."""
        if not self.cfg.pairing_path:
            return True
        raw = parse_hello_phone(hello_plain)
        if raw is None:
            # Old phone: no phone id, keep the current single-code flow.
            return True
        pid = raw.hex()
        now = time.monotonic()
        with self._approval_lock:
            if pid not in self._approved_phones and self.cfg.pairing_path:
                # `pairing --approve` writes the file while the host runs.
                # Reload it so the waiting phone can connect on its next HELLO.
                self._approved_phones |= set(
                    read_approved_phones(self.cfg.pairing_path)
                )
            if pid in self._approved_phones:
                p = self._pending_approval
                if p is not None and p["phone_id"] == pid:
                    self._pending_approval = None
                return True
            if pid == self._denied_phone:
                reason = REJECT_BAD_CODE
            else:
                p = self._pending_approval
                if p is not None and p["phone_id"] == pid:
                    if now >= p["deadline"]:
                        # Nobody approved this phone in time: refuse it.
                        self._pending_approval = None
                        self._denied_phone = pid
                        reason = REJECT_BAD_CODE
                    else:
                        reason = REJECT_APPROVAL
                elif p is None or now >= p["deadline"]:
                    self._pending_approval = {
                        "phone_id": pid,
                        "addr": addr,
                        "deadline": now + APPROVAL_TIMEOUT_S,
                    }
                    if self.cfg.verbose:
                        print(
                            f"[host] new phone wants to connect: {pid}. "
                            "Approve it in the host window or with: "
                            f"pairing --approve {pid}",
                            flush=True,
                        )
                    reason = REJECT_APPROVAL
                else:
                    # Another phone is already waiting for approval.
                    reason = REJECT_BUSY
        self._send_hello_reject(addr, session, reason)
        return False

    def pending_approval(self) -> Optional[dict]:
        """The phone waiting for approval, or None. Drops it after the timeout."""
        with self._approval_lock:
            p = self._pending_approval
            if p is None:
                return None
            left = p["deadline"] - time.monotonic()
            if left <= 0:
                self._pending_approval = None
                return None
            return {"phone_id": p["phone_id"], "seconds_left": round(left, 1)}

    def approve_pending(self) -> Optional[str]:
        """Approve the phone that is waiting. Returns its id, or None."""
        with self._approval_lock:
            p = self._pending_approval
            if p is None:
                return None
            pid = p["phone_id"]
            self._pending_approval = None
            self._approved_phones.add(pid)
            self._denied_phone = None
        if self.cfg.pairing_path:
            approve_phone(pid, self.cfg.pairing_path)
        if self.cfg.verbose:
            print(f"[host] phone approved: {pid}", flush=True)
        return pid

    def deny_pending(self) -> Optional[str]:
        """Refuse the phone that is waiting. Returns its id, or None."""
        with self._approval_lock:
            p = self._pending_approval
            if p is None:
                return None
            pid = p["phone_id"]
            self._pending_approval = None
            self._denied_phone = pid
        if self.cfg.verbose:
            print(f"[host] phone denied: {pid}", flush=True)
        return pid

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
            # Packets the file worker raised (acks, results, cancel).
            for ptype, payload in self.files.drain():
                self._send_control(ptype, payload)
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
        """Note that the phone has no input. Video keeps going on change."""
        with self._state_lock:
            if self._idle == idle:
                return
            self._idle = idle
        if self.cfg.verbose:
            print(
                f"[host] phone {'idle' if idle else 'active'}",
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
                # Input is back, even if T_IDLE(0) was lost.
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
        elif t == T_STATS:
            self._on_feedback(payload)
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
        elif t == T_CAPTURE_SIZE:
            # Phone picked a capture size (#259). The video thread applies it.
            if self.session_caps is None or not (self.session_caps[0] & CAP_CAPTURE_SIZE):
                self._send_control(
                    T_CAPTURE_SIZE_RESULT,
                    pack_capture_size_result(self.width, self.height, CAPTURE_SIZE_NOT_SUPPORTED),
                )
            else:
                try:
                    width, height = unpack_capture_size(payload)
                except ProtocolError:
                    self._send_control(
                        T_CAPTURE_SIZE_RESULT,
                        pack_capture_size_result(self.width, self.height, CAPTURE_SIZE_BAD),
                    )
                else:
                    self._pending_capture_size = (width, height)
        elif t == T_CODEC_REQ:
            # Phone could not decode the session codec (PR 4): switch it.
            self._on_codec_req(payload)
        elif t == T_AUDIO_STATE:
            self._on_audio_state(payload)
        elif t == T_AUDIO_CONFIG:
            self._on_audio_config(payload)
        elif t in (
            T_FILE_OFFER, T_FILE_CHUNK, T_FILE_DONE, T_FILE_CANCEL
        ):
            # File transfer (#138): only when the session negotiated the flag.
            if self.session_caps is not None and self.session_caps[0] & CAP_FILE_TRANSFER:
                if t == T_FILE_OFFER:
                    self.files.on_offer(payload)
                elif t == T_FILE_CHUNK:
                    self.files.on_chunk(payload)
                elif t == T_FILE_DONE:
                    self.files.on_done(payload)
                else:
                    self.files.on_cancel(payload)
        # Unknown types are ignored.

    def _on_codec_req(self, payload: bytes) -> None:
        """T_CODEC_REQ from the phone: switch the encoder codec and reply.

        Needs CAP_CODEC_SWITCH on both sides. An old phone never sends it and
        an old host ignores it, so the phone then keeps its own fallback.
        """
        current_id = CODEC_H264 if getattr(
            self.encoder, "video_codec", "h264"
        ) != "hevc" else CODEC_HEVC
        if self.session_caps is None or not (self.session_caps[0] & CAP_CODEC_SWITCH):
            self._send_control(
                T_CODEC_STATE, pack_codec_state(current_id, CODEC_SWITCH_NOT_SUPPORTED)
            )
            return
        try:
            codec = unpack_codec_req(payload)
        except ProtocolError:
            self._send_control(
                T_CODEC_STATE, pack_codec_state(current_id, CODEC_SWITCH_FAILED)
            )
            return
        name = CODEC_NAMES.get(codec)
        if name is None or not self._switch_codec(name):
            self._send_control(
                T_CODEC_STATE, pack_codec_state(current_id, CODEC_SWITCH_FAILED)
            )
            return
        with self._state_lock:
            if self.session_caps is not None:
                flags, _ = self.session_caps
                self.session_caps = (flags, (codec,))
        if self.cfg.verbose:
            print(f"[host] codec switch to {name} for this phone", flush=True)
        self._send_control(T_CODEC_STATE, pack_codec_state(codec, CODEC_SWITCH_OK))

    def _on_feedback(self, payload: bytes) -> None:
        """T_STATS from the phone: keep the counters and queue its bitrate request."""
        try:
            fr, lost, jitter_us, decode_us, rtt_us, want = unpack_stats(payload)
        except ProtocolError:
            return
        if want > 0:
            want = max(STATS_BITRATE_MIN, min(STATS_BITRATE_MAX, want))
        with self.stats_lock:
            self.feedback_packets += 1
            self.client_feedback = {
                "frames_received": fr,
                "frames_lost": lost,
                "jitter_ms": jitter_us / 1000.0,
                "decode_ms": decode_us / 1000.0,
                "rtt_ms": rtt_us / 1000.0,
                "requested_bitrate": want,
            }
        if lost > 0:
            self._loss_seen_at = time.monotonic()
        jitter_ms = jitter_us / 1000.0
        delay_high = jitter_ms >= DELAY_HIGH_MS
        if want > 0:
            if abs(want - self._bitrate) >= self._bitrate * BITRATE_STEP_MIN:
                # Small steps are cheap now, so follow 6 % changes.
                self._pending_bitrate = want
        elif delay_high and not self._delay_lowered:
            # No request from the phone, but the queue delay is high: lower
            # the bitrate by one small step (25 % max) until the delay drops.
            step = max(1, int(self._bitrate * BITRATE_STEP_MAX))
            self._pending_bitrate = max(STATS_BITRATE_MIN, self._bitrate - step)
        if jitter_ms <= DELAY_LOW_MS:
            self._delay_lowered = False
        elif delay_high:
            self._delay_lowered = True

    # -- audio streaming (#137) --------------------------------------------
    def _audio_capable(self) -> bool:
        caps = self.session_caps
        return caps is not None and bool(caps[0] & CAP_AUDIO)

    def _on_audio_state(self, payload: bytes) -> None:
        """T_AUDIO_STATE from the phone: turn audio on or off."""
        try:
            state, _reason = unpack_audio_state(payload)
        except ProtocolError:
            return
        if not self._audio_capable():
            if state == AUDIO_STATE_ON:
                self._send_control(
                    T_AUDIO_STATE,
                    pack_audio_state(AUDIO_STATE_UNAVAILABLE, AUDIO_REASON_NOT_SUPPORTED),
                )
            return
        if state == AUDIO_STATE_ON:
            if self._audio_requested.is_set():
                # A resent ON: answer again so the phone is not left waiting.
                if self._audio_running:
                    self._send_control(T_AUDIO_STATE, pack_audio_state(AUDIO_STATE_ON, AUDIO_REASON_OK))
                return
            self._audio_requested.set()
        elif state == AUDIO_STATE_OFF:
            if not self._audio_requested.is_set():
                return
            self._audio_requested.clear()
            self._audio_running = False
            self._send_control(T_AUDIO_STATE, pack_audio_state(AUDIO_STATE_OFF, AUDIO_REASON_OK))

    def _on_audio_config(self, payload: bytes) -> None:
        """T_AUDIO_CONFIG from the phone: set the Opus bitrate (stereo only)."""
        if not self._audio_capable():
            return
        try:
            kbps, channels, _reserved = unpack_audio_config(payload)
        except ProtocolError:
            return
        if channels != 2:
            return
        kbps = max(AUDIO_BITRATE_MIN_KBPS, min(AUDIO_BITRATE_MAX_KBPS, kbps))
        self._audio_bitrate_kbps = kbps

    def _open_audio_capture(self):
        if self.cfg.audio == "none":
            raise AudioCaptureError("audio capture is off")
        if self.cfg.audio_capture is not None:
            return self.cfg.audio_capture
        return create_audio_capture()

    def _audio_send_state(self, session: Optional[int], state: int, reason: int) -> None:
        if session is None:
            return
        with self._state_lock:
            if self.session != session:
                return
        self._send_control(T_AUDIO_STATE, pack_audio_state(state, reason))

    def _audio_fail(self, session: Optional[int], reason: int) -> None:
        """Audio could not start or stopped; video keeps running."""
        self._audio_requested.clear()
        self._audio_running = False
        self._audio_send_state(session, AUDIO_STATE_UNAVAILABLE, reason)
        if self.cfg.verbose:
            print(f"[host] audio unavailable (reason {reason})", flush=True)

    def _audio_loop(self) -> None:
        """Capture loopback audio and send Opus frames off the network thread."""
        while not self._stop.is_set():
            if not self._audio_requested.wait(0.05):
                continue
            if self._stop.is_set():
                break
            with self._state_lock:
                session = self.session
                caps = self.session_caps
            if session is None or caps is None or not (caps[0] & CAP_AUDIO):
                self._audio_fail(session, AUDIO_REASON_NOT_SUPPORTED)
                continue
            capture = None
            encoder = None
            try:
                capture = self._open_audio_capture()
                encoder = OpusEncoder(self._audio_bitrate_kbps, codec=self.cfg.audio_encoder)
            except AudioCaptureError as exc:
                if self.cfg.verbose:
                    print(f"[host] audio capture unavailable: {exc}", flush=True)
                if encoder is not None:
                    encoder.close()
                if capture is not None:
                    capture.close()
                self._audio_fail(session, AUDIO_REASON_NO_CAPTURE)
                continue
            except Exception as exc:
                if self.cfg.verbose:
                    print(f"[host] audio encoder unavailable: {exc}", flush=True)
                if capture is not None:
                    capture.close()
                self._audio_fail(session, AUDIO_REASON_NO_CODEC)
                continue
            with self._audio_lock:
                self._audio_capture_obj = capture
                self._audio_encoder_obj = encoder
            self._audio_running = True
            self._audio_send_state(session, AUDIO_STATE_ON, AUDIO_REASON_OK)
            if self.cfg.verbose:
                print(f"[host] audio on ({encoder.bitrate_kbps} kbps)", flush=True)
            seq = 0
            try:
                while not self._stop.is_set() and self._audio_requested.is_set():
                    with self._state_lock:
                        if self.session != session:
                            break
                    # Follow a bitrate change from AUDIO_CONFIG (rebuild encoder).
                    want = self._audio_bitrate_kbps
                    if want != encoder.bitrate_kbps:
                        new_encoder = OpusEncoder(want, codec=self.cfg.audio_encoder)
                        with self._audio_lock:
                            old, self._audio_encoder_obj = self._audio_encoder_obj, new_encoder
                        encoder = new_encoder
                        if old is not None:
                            old.close()
                        if self.cfg.verbose:
                            print(f"[host] audio bitrate {want} kbps", flush=True)
                    cap_ns = time.monotonic_ns()
                    pcm = capture.read()
                    if self._idle or self._paused:
                        # No audio while the phone has no input or host paused.
                        continue
                    with self._audio_lock:
                        opus = encoder.encode(pcm)
                    if not opus:
                        continue
                    seq = (seq + 1) & 0xFFFFFFFF
                    flags = AUDIO_FLAG_STEREO
                    if pcm.count(0) == len(pcm):
                        flags |= AUDIO_FLAG_SILENCE
                    payload = pack_audio(seq, cap_ns, flags, len(opus), opus)
                    with self._state_lock:
                        if self.session != session:
                            break
                        client, chan = self.client_addr, self.h2c
                    if client is None or chan is None:
                        break
                    self._send_to(client, chan.seal(T_AUDIO, payload))
                    with self.stats_lock:
                        self.audio_frames_sent += 1
                        self.audio_bytes_sent += len(opus)
            except AudioCaptureError as exc:
                if self.cfg.verbose and not self._stop.is_set():
                    print(f"[host] audio capture stopped: {exc}", flush=True)
                if self._audio_requested.is_set() and not self._stop.is_set():
                    self._audio_fail(session, AUDIO_REASON_NO_CAPTURE)
            except Exception as exc:
                if self.cfg.verbose and not self._stop.is_set():
                    print(f"[host] audio stopped: {exc!r}", flush=True)
                if self._audio_requested.is_set() and not self._stop.is_set():
                    self._audio_fail(session, AUDIO_REASON_NO_CODEC)
            finally:
                self._audio_running = False
                with self._audio_lock:
                    self._audio_capture_obj = None
                    self._audio_encoder_obj = None
                if encoder is not None:
                    encoder.close()
                if capture is not None:
                    capture.close()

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
                if self.cfg.lock_on_disconnect:
                    status = run_power(POWER_LOCK)
                    if self.cfg.verbose:
                        print(f"[host] lock on disconnect: status {status}", flush=True)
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
        elif event.type in (EV_KEY, EV_KEY_EXT):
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
                status = CLIPBOARD_STATUS_OK
                try:
                    self.clipboard.write(text)
                    self.clipboard_sets += 1
                except ClipboardError as exc:
                    status = CLIPBOARD_STATUS_ERROR
                    if self.cfg.verbose:
                        print(f"[host] clipboard set failed: {exc}. "
                              "Check the clipboard works on the laptop, then try again.", flush=True)
                # Ack the SET so the phone knows it arrived and can retry once
                # if this ack is lost (#127).
                self._send_control(T_CLIPBOARD_ACK, pack_clipboard_ack(status))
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
            caps = self.session_caps
        if client is None or chan is None:
            return
        # Loss repair (#135): extra repeat + parity fragments go to a phone
        # that advertised CAP_FEC, and only while it reports loss (plus a
        # short hold), so a clean link carries no extra datagrams.
        age = None
        if self._loss_seen_at is not None:
            age = time.monotonic() - self._loss_seen_at
        fec = fec_wanted(caps[0] if caps is not None else None, age)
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
            fec=fec,
        )
        # Pacer: spread a multi-datagram frame over a short window so the
        # burst does not fill the router queue on a slow link.
        batch, wait_s = pace_plan(len(datagrams), self._quality_fps)
        send_paced(lambda d: self._send_to(client, d), datagrams, batch, wait_s)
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
            if not has_client or self._paused:
                time.sleep(0.005)
                continue
            if self._pipeline_waiters:
                # Let a waiting change take the lock before the next grab.
                time.sleep(0.002)
                continue
            cap_t0 = time.monotonic_ns()
            with self._pipeline_lock:
                try:
                    frame = self._prepare_frame(self.capture.grab())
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

    def _prepare_frame(self, raw):
        """Convert and scale one grabbed frame, reusing the last result.

        DXGI returns the same object while the screen is still. Reuse the
        prepared frame then, to skip the convert and scale cost. A changed
        screen gives a new object. The cache is dropped when the encoder or
        the capture size changes.
        """
        if (raw is self._prep_raw and self._prep_frame is not None
                and self.encoder is self._prep_encoder):
            return self._prep_frame
        frame = self.encoder.prepare(raw)
        self._prep_raw = raw
        self._prep_frame = frame
        self._prep_encoder = self.encoder
        return frame

    def _restart_capture(self, exc: Exception) -> None:
        """Build a new capture source after an error, keeping the stream size."""
        if self.cfg.verbose:
            print(f"[host] capture error: {exc!r}; restarting capture", flush=True)
        self._prep_raw = None
        self._prep_frame = None
        old, self.capture = self.capture, None
        old_base, self._base_capture = self._base_capture, None
        if old is not None and old is not old_base:
            try:
                old.close()
            except Exception:
                pass
        if old_base is not None:
            try:
                old_base.close()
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
                self._base_capture = cap
                self.capture = scale_capture(cap, self.width, self.height)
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
            if self._paused:
                # Pause control from the tray: do not capture or encode.
                # Resume sends a keyframe. A phone with no input (T_IDLE)
                # does not pause video; change detection skips still frames.
                self._drain_capture_q()
                time.sleep(0.005)
                continue

            if self._pending_quality is not None:
                self._apply_quality(*self._pending_quality)
                self._pending_quality = None
            if self._pending_bitrate is not None:
                target = self._pending_bitrate
                self._pending_bitrate = None
                if target != self._bitrate:
                    self._apply_quality(self._quality_fps, target)
            if should_skip_frame(self._last_encode_ns, self._quality_fps):
                # Rate control: the last encode took longer than one frame
                # period. Drop the queued frame and count it, so the backlog
                # does not grow.
                self._drain_capture_q()
                with self.stats_lock:
                    self.frames_skipped += 1
                self._last_encode_ns = 0
                continue
            pending_monitor = self._pending_monitor
            if pending_monitor is not None:
                # Clear first so a pick made during the switch is not lost.
                self._pending_monitor = None
                self._apply_monitor(pending_monitor)
            pending_size = self._pending_capture_size
            if pending_size is not None:
                self._pending_capture_size = None
                self._apply_capture_size(*pending_size)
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
            force_key = want_key and keyframe_allowed(time.monotonic(), self._last_key_at)
            if not force_key and not frames_differ(self._last_frame, frame):
                # Change detection: the screen did not change. Do not encode
                # or send. The phone keeps the last decoded frame on screen.
                with self.stats_lock:
                    self.frames_unchanged += 1
                continue
            if force_key:
                with self._keyframe_lock:
                    self._keyframe_wanted = False
                self._last_key_at = time.monotonic()
                self.encoder.force_keyframe()
            self._last_frame = frame.copy()

            enc_t0 = time.monotonic_ns()
            packets = self.encoder.encode(frame)
            enc_t1 = time.monotonic_ns()
            self._last_encode_ns = enc_t1 - enc_t0
            if not packets:
                continue
            data = b"".join(packets)
            self._frame_id += 1
            # Determine keyframe from the encoded bitstream: an IDR NAL (type 5)
            # for H.264, or an IDR/CRA NAL (types 19-21) for HEVC.
            if getattr(self.encoder, "video_codec", "h264") == "hevc":
                key = contains_hevc_keyframe(data)
            else:
                key = contains_idr(data)
            self._take_frame(self._frame_id, cap_t1, enc_t1, data, key)

            with self.stats_lock:
                enc_ms = (enc_t1 - enc_t0) / 1e6
                cap_ms = (cap_t1 - cap_t0) / 1e6
                self.encode_ms_total += enc_ms
                self.capture_ms_total += cap_ms
                self.encode_samples.append(enc_ms)
                self.capture_samples.append(cap_ms)
                window_frames += 1
                now = time.monotonic()
                if now - window_start >= 1.0:
                    self.last_fps = window_frames / (now - window_start)
                    window_frames = 0
                    window_start = now

    def _switch_codec(self, codec: str) -> bool:
        """Rebuild the encoder for another codec (same size, fps and bitrate).

        Returns False when no encoder for that codec opens; the old encoder
        stays in place then.
        """
        if getattr(self.encoder, "video_codec", "h264") == codec:
            return True
        wanted = self.cfg.encoder
        if codec == "h264" and is_hevc_name(wanted or ""):
            wanted = "auto"
        self._pipeline_waiters += 1
        try:
            with self._pipeline_lock:
                old = self.encoder
                try:
                    new = H264Encoder(
                        self.width, self.height, self.cfg.fps, self._bitrate,
                        encoder=wanted, codec=codec,
                    )
                except Exception:
                    return False
                if getattr(new, "video_codec", "h264") != codec:
                    new.close()
                    return False
                self.encoder = new
                old.close()
        finally:
            self._pipeline_waiters -= 1
        self._last_frame = None
        with self._keyframe_lock:
            self._keyframe_wanted = True
        return True

    def _apply_quality(self, fps: int, bitrate: int) -> None:
        """Switch the video fps and bitrate (same resolution) at runtime."""
        self._quality_fps = fps
        if bitrate != self._bitrate:
            # Change the bitrate on the open encoder first (no rebuild, no
            # decoder reset). Rebuild only when the codec rejects the value.
            if self.encoder.set_bitrate(bitrate):
                self._bitrate = bitrate
            else:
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
        self._last_frame = None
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
        old_base = self._base_capture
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
        self._pipeline_waiters += 1
        try:
            with self._pipeline_lock:
                self.capture, self.encoder = new_cap, new_enc
                self._base_capture = new_cap
                self.width, self.height = new_cap.width, new_cap.height
                self._monitor = index
                self._last_frame = None
                self._drain_capture_q()
        finally:
            self._pipeline_waiters -= 1
        # Swap and close the old injector under the lock, so the input
        # thread cannot call apply() on it after close().
        with self._injector_lock:
            self.injector = new_inj
            old_inj.close()
        old_enc.close()
        if old_base is not new_cap:
            old_base.close()
        if old_cap is not old_base:
            old_cap.close()
        with self._keyframe_lock:
            self._keyframe_wanted = True
        if self.cfg.verbose:
            print(
                f"[host] monitor set: {index} ({self.width}x{self.height})",
                flush=True,
            )
        self._send_monitors_result()

    def _apply_capture_size(self, width: int, height: int) -> None:
        """Change the shared capture size. 0, 0 means the native size."""
        if (width == 0 and height == 0):
            want_w, want_h = None, None
        elif (width % 2 or height % 2 or not (320 <= width <= 3840)
              or not (180 <= height <= 2160)):
            self._send_control(
                T_CAPTURE_SIZE_RESULT,
                pack_capture_size_result(self.width, self.height, CAPTURE_SIZE_BAD),
            )
            return
        else:
            want_w, want_h = width, height
        try:
            # Reuse the open screen source and only wrap it in a new size.
            # Opening a second DXGI camera on the same output crashes the
            # host, and the old wrapper must not close the shared source.
            base_cap = self._base_capture
            if want_w is None:
                want_w, want_h = base_cap.width, base_cap.height
            new_cap = scale_capture(base_cap, want_w, want_h)
        except Exception as exc:
            if self.cfg.verbose:
                print(f"[host] capture size change failed: {exc!r}", flush=True)
            self._send_control(
                T_CAPTURE_SIZE_RESULT,
                pack_capture_size_result(self.width, self.height, CAPTURE_SIZE_BAD),
            )
            return
        old_enc, old_inj = self.encoder, self.injector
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
            if self.cfg.verbose:
                print(f"[host] capture size change failed: {exc!r}", flush=True)
            self._send_control(
                T_CAPTURE_SIZE_RESULT,
                pack_capture_size_result(self.width, self.height, CAPTURE_SIZE_BAD),
            )
            return
        self._pipeline_waiters += 1
        try:
            with self._pipeline_lock:
                self.capture, self.encoder = new_cap, new_enc
                self.width, self.height = new_cap.width, new_cap.height
                self._last_frame = None
                self._drain_capture_q()
        finally:
            self._pipeline_waiters -= 1
        with self._injector_lock:
            self.injector = new_inj
            old_inj.close()
        old_enc.close()
        with self._keyframe_lock:
            self._keyframe_wanted = True
        if self.cfg.verbose:
            print(f"[host] capture size set: {self.width}x{self.height}", flush=True)
        self._send_control(
            T_CAPTURE_SIZE_RESULT,
            pack_capture_size_result(self.width, self.height, CAPTURE_SIZE_OK),
        )

    def stats_snapshot(self) -> dict:
        with self.stats_lock:
            fs = self.frames_sent
            stage_capture = _stage_summary(self.capture_samples)
            stage_encode = _stage_summary(self.encode_samples)
            return {
                "frames_sent": fs,
                "fragments_sent": self.fragments_sent,
                "bytes_sent": self.bytes_sent,
                "fps": round(self.last_fps, 1),
                "avg_encode_ms": round(self.encode_ms_total / fs, 3) if fs else 0.0,
                "avg_capture_ms": round(self.capture_ms_total / fs, 3) if fs else 0.0,
                "capture_stats": stage_capture,
                "encode_stats": stage_encode,
                "jank_cause": _jank_cause(stage_capture, stage_encode, self._quality_fps),
                "keyframes_sent": self.keyframes_sent,
                "frames_skipped": self.frames_skipped,
                "frames_unchanged": self.frames_unchanged,
                "paused": self._paused,
                "inputs_applied": self.inputs_applied,
                "inputs_duplicate": self.inputs_duplicate,
                "inputs_detail": dict(self.input_detail),
                "clipboard_sets": self.clipboard_sets,
                "clipboard_gets": self.clipboard_gets,
                "encoder": self.encoder.name,
                "quality_fps": self._quality_fps,
                "target_bitrate": self._bitrate,
                "feedback_packets": self.feedback_packets,
                "client_requested_bitrate": (
                    self.client_feedback["requested_bitrate"]
                    if self.client_feedback else 0
                ),
                "client_feedback": (
                    dict(self.client_feedback) if self.client_feedback else None
                ),
                "client_idle": self._idle,
                "audio_active": self._audio_running,
                "audio_bitrate_kbps": self._audio_bitrate_kbps,
                "audio_frames_sent": self.audio_frames_sent,
                "audio_bytes_sent": self.audio_bytes_sent,
                "private": self.private_mode.active,
                "path": self.path,
            }
