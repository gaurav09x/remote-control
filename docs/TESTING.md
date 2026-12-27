# Testing

## How to run

```bash
# Python: all tests (unit, security + loopback end-to-end), about 15-20 s
cd agent
../.venv/bin/python -m pytest        # Linux and macOS
..\.venv\Scripts\python.exe -m pytest   # Windows

# One loopback benchmark (writes JSON if --out is given)
../.venv/bin/python bench/latency_bench.py --width 1280 --height 720 --fps 60 --duration 6 \
    --out bench_1280x720_60.json

# Two separate OS processes over real UDP sockets
../.venv/bin/python bench/interprocess_demo.py --port 47810 --duration 4

# Two processes through the UDP network emulator (delay, jitter, loss)
../.venv/bin/python bench/netem_demo.py --port 47840 --duration 5 \
    --delay-ms 20 --jitter-ms 5 --loss 0.002 --seed 7

# Cross-language vectors (rerun after any protocol change)
../.venv/bin/python tools/gen_vectors.py

# Android: compile APK + JVM unit tests against the Python vectors
cd ../android
ANDROID_HOME=/path/to/android-sdk ./gradlew assembleDebug testDebugUnitTest
```

Test environment (Xvfb, Android emulator, UDP network emulator):

```bash
scripts/test_env.sh setup           # once per fresh Linux VM with KVM and ~6 GB free in /tmp
scripts/test_env.sh x11-start
scripts/test_env.sh emulator-start
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
```

## What the Python tests cover

| File | Tests | What is verified |
|---|---:|---|
| `test_protocol.py` | 12 | Header pack/unpack, AEAD roundtrip, tamper rejection (payload and header), wrong code rejected, direction keys differ, replay rejected, replay window, bad version, fragment/reassembly (in order, reversed), missing fragment not delivered and cleaned up when a newer frame completes, duplicate fragments, pending limit |
| `test_inputs.py` | 16 | Roundtrip for every event type, text truncation at 64 bytes, unknown type, short payload, dedupe in order/duplicates/reorder/old |
| `test_encoder_capture.py` | 5 | Synthetic frame shape and change, encoder/decoder roundtrip, first frame is IDR, later frames not IDR, decoded image quality (mean abs error < 30), forced keyframe, IDR detection |
| `test_injector.py` | 6 | Recorder, factory, X11 keysym -> Windows virtual-key map, non-Windows guard, bad backend, xdotool guard |
| `test_relay.py` | 2 | Register/join address exchange, forwarding both directions, unknown room error |
| `test_e2e.py` | 6 | Handshake + 2 s stream latency budget, input injection and cursor echo, wrong code rejected, loss recovery via dropping proxy, reconnect with a new session without closing the old one cleanly, clean close stops the host |
| `test_security.py` | 4 | 128-bit base32 pairing token, PBKDF2 >= 600k rounds and token sensitivity, host strong token by default, failed-pairing IP lockout |
| `test_pairing.py` | 7 | Saved pairing create/reuse/rotate, corrupt file, host survives client close and applies rotation, explicit code ignores the file, saved `helper_port` kept on rotate |
| `test_features_060.py` | 8 | Encoder auto selection and fallback, quality preset changes fps and bitrate, instance lock, keep-awake, LAN beacon |
| `test_beacon.py` | 12 | New 6-field beacon format, helper port 0, MAC validation (fake MAC), old 3-field and 4-field beacons still parse, bad beacons rejected, host pairing info, actual beacon broadcast on UDP 47821, `pairing` CLI prints MAC and helper port, `pairing --helper-port` saves it and rejects a bad value, host uses the saved `helper_port`, a running host follows a saved change without a restart and rebuilds the beacon with the new port |
| `test_wake_protocol.py` | 13 | Wake packet types and payloads (24 / 18 bytes, all three states), bad payload rejection, wake keys domain separated from video/input keys, `T_WAKE` and `T_WAKE_ACK` seal/open roundtrip, tamper rejection (body and header), wrong code / direction / session rejected, wake key does not open a live session packet, retry resends the same sealed bytes |
| `test_wake_helper.py` | 23 | Wake helper (`wake.py`): valid wake starts a stopped host and sends `T_WAKE_ACK` with state started, host already running sends state running without launching, a second wake while the host is still starting sends state starting and does not launch again (then launches after the grace time), each ACK in one session uses a new sequence number (no nonce reuse), wrong code / tampered tag / old or future timestamp dropped without reply, timestamp window edge, retry with the same sealed bytes returns the cached ACK and starts the host once, same nonce with a different plaintext rejected, nonce cache expires after 20 minutes and is bounded to 8192 entries, per-IP rate limit (10 failures in 60 s blocks the IP for 60 s, other IPs still work), rotated code works at once and the old code stops, non-wake and short packets dropped, real UDP loopback request/ACK/retry and silent drop for a bad code, host lock detection, `helper` CLI parser (default port is the saved one), a running helper follows a saved `helper_port` change over real loopback UDP without a restart and the old port stops, explicit-port helper ignores saved changes, helper CLI uses the saved port / explicit port wins / exits 2 when saved port is 0 / rejects a bad port |

Total: 114 tests. One test skips on Windows (the non-Windows injector guard).

### End-to-end tests over real loopback UDP

- `test_handshake_and_latency_budget`: 640x360@30, 2 s. Asserts: at least 40 frames, zero dropped, at least 1 keyframe, at least 20 fps, e2e p50 < 40 ms, e2e p99 < 120 ms, decode p50 < 30 ms, at least 3 pongs, decoded frame shape.
- `test_input_injection_and_cursor_echo`: sends move, button down/up, wheel, key down/up, text. Asserts all 7 events arrive at the host injector in order with exact values, cursor packets come back, input RTT p50 < 40 ms, no input lost.
- `test_loss_recovery_requests_keyframe`: a `LossyProxy` drops one fragment of one video frame. Asserts: proxy dropped 1, client detected the gap, client sent a keyframe request, host sent at least 2 keyframes, client received at least 2 keyframes, stream continued (>= 40 frames in 2.5 s). Observed: `dropped_by_proxy=1 frames_dropped=1 keyframe_requests=1 keyframes_sent=2 received=74`.
- `test_reconnect_with_new_session`: a new session replaces the old one even when the old client disappeared without a `CLOSE`.

## What the Android JVM tests cover

`android/app/src/test/java/.../ProtocolVectorsTest.kt` (17 tests) against vectors produced by the Python code, plus `WakeUnitTest.kt` (6 tests) for the beacon parser, MAC check and Wake-on-LAN magic packet (102 bytes: 6 x 0xFF + MAC repeated 16 times). Total 23 JVM tests.

- PBKDF2 master key, HKDF direction keys (exact hex match)
- Sealed `HELLO` is **byte-identical** to Python (same key, nonce, tag) -> ChaCha20-Poly1305 construction matches
- Opens a Python-sealed `HELLO_ACK` and parses width/height/fps (1280x720@60)
- Wrong key fails; duplicate packet rejected by the replay window
- Reassembles 3 Python-generated video fragments fed in reverse order; data, timestamps, size, keyframe flag match
- All six input encoders match Python byte for byte
- Header roundtrip; reassembler ignores old frames and delivers incomplete frames only when complete
- Host-to-client clock conversion (`hostNsToClientNs`), including negative offsets
- Wake keys, sealed `T_WAKE` and `T_WAKE_ACK` byte-identical to Python, opening Python wake packets, wake state parsing, wrong-key rejection
- Beacon parser: new 6-field beacon, old 3-field and 4-field beacons, helper port 0, bad beacons
- Wake-on-LAN magic packet: 102 bytes, 6 x 0xFF then the MAC 16 times

This proves the two implementations speak the same wire protocol and that the
e2e clock math is right. Android framework behavior is covered by the emulator
rig below.

## Test environment rigs (what actually ran)

| Test | What was run | Result |
|---|---|---|
| Virtual X11 capture + injection | Host with `--capture mss --injector x11` on Xvfb 1280x720; Python client for 4 s; `xev` and `xdotool getmouselocation` as observers | 115 frames, 0 dropped, 40 inputs applied, pointer moved via injected events, `xev` saw key events |
| Android app on API 30 emulator | APK installed, UI form filled via `adb input`, host on `0.0.0.0:47800`, app connected to `10.0.2.2`, software `goldfish` H.264 decoder at 640x360@15 | Live video in SurfaceView, stats overlay with sane fps/ping/decode/e2e, touch/text/key input reached the host, cursor echoes received, foreground service `isForeground=true` |
| Network emulator | `netem_demo.py`: 720p60 5 s through 20 ms delay +-5 ms jitter, 0.2% loss | 277 frames (55.4 fps), 7 dropped, 8 keyframes, e2e p50 38.6 ms, p99 65.8 ms, input RTT p50 45.3 ms, 0 inputs lost |

### Bugs the emulator test found (both fixed)

1. **E2E clock sign.** The first emulator run showed `e2e p50 = -5984882.11 ms`.
   The host offset is `host - client`, so converting a host capture stamp needs
   `capture - offset`, not `capture + offset`. Fixed (`Protocol.kt`
   `hostNsToClientNs`, used in `RemoteSession.kt`) and covered by a JVM test.
2. **Keyframe storm.** When `dequeueOutputBuffer(info, 0)` returned no frame
   (normal for a pipelined hardware decoder), the client asked for a keyframe.
   During keyboard animation the emulator showed `kf 96/99` and 100 keyframes in
   1037 frames. Fixed: ask only after **500 ms with no rendered frame**; a
   frame-id gap or decoder error still asks at once.

## What is NOT tested

1. **Real Android phone**: covered on test devices (Android 14 and Android 12 / MIUI 14, Wi-Fi). Still open: two-finger scroll, the sleep magic packet check (see the wake checklist above), and other vendors' decoders are unknown.
2. **Windows agent**: DXGI capture (`DxgiCapture` via dxcam) and
   `WinSendInput`. The code exists and the key map is unit-tested; the Win32
   calls were never executed.
3. **X11 on a real desktop**: `MssCapture` and `X11Xdotool` ran against Xvfb
   (virtual 1280x720 display), not a physical monitor/desktop.
4. **Real network**: loopback and an in-process UDP emulator only. No Wi-Fi
   radio, internet, NAT, or packet loss from a real link.
5. **Relay over a real network**: tested on loopback only. Relay messages are
   not authenticated (session crypto still protects payloads).
6. **Camera / glass-to-glass latency**: needs two real devices and a
   high-frame-rate camera.
7. **Hardware encoding**: no NVENC / Quick Sync / VideoToolbox here; all numbers
   are software libx264 on 2 vCPU.

## Wake manual checklist (issue #9)

Run on real hardware. Record the date, phone, laptop, network and what you
saw. Do not commit real MAC addresses, IP addresses or pairing codes.

| Check | How | Result |
|---|---|---|
| Connect over LAN (0.7.0 app) | App 0.7.0 on the phone, host 0.7.0 on the laptop, same Wi-Fi. Tap **Find laptop on this Wi-Fi**, enter token and host id, tap **Connect**. | **Pass, 2026-12-26.** Xiaomi phone (Android 12, MIUI 14) on Wi-Fi to Windows 10 laptop. The new 6-field beacon filled address, port, MAC (12 hex) and helper port 47822; an old 4-field beacon from the running 0.6.1 host filled only address and port (old beacon compatibility). Host log: `client connected from 192.168.1.18:42779`, 266 frames sent, 0 duplicates. The user confirmed the phone could control the PC. |
| Wake helper on the laptop | `python -m remotecontrol helper` on the laptop. | **Pass, 2026-12-26.** Helper started: `listening on 0.0.0.0:47822`; both phone wake tests below reached it. |
| LAN wake, host stopped | Laptop unlocked, host stopped, helper running. Tap **Wake laptop** on Wi-Fi. Expect: "Waking the laptop...", "Laptop is starting...", host starts, app connects and shows video. | **Pass, 2026-12-26.** Host stopped (UDP 47800 closed, helper still listening on 47822). Phone: Back to the main screen, tap **Wake laptop**, wait about 15 s. Phone showed waking / laptop is starting, then the remote screen opened and worked. Helper log: `[helper] host started (pid 10980)`, counters `acks=7 dropped=0 hosts_started=1`. New host process listening on UDP 47800; `host.log` shows `PAIRING` with `mac` and `helper_port`, `client connected from 192.168.1.18:41592 session=0x18f7fb1f`, 1452 frames sent and 3 touches applied in the first check. |
| LAN wake, host already running | Host and helper running. Tap **Wake laptop**. Expect: "Laptop is awake and ready. Connecting..." and the session opens. | **Pass, 2026-12-26.** Host running (same process). Phone: Back to the main screen, tap **Wake laptop**. Phone showed "Laptop is awake and ready. Connecting..." and the remote screen opened again. Helper log: `acks=1 dropped=0 hosts_started=0` (no second host started). Host log: new `client connected from 192.168.1.18:47968 session=0x9e22a197`, frames kept flowing and 35 touches were applied. |
| Tailscale wake | Phone and laptop on the same tailnet, host stopped, Tailscale address filled. Tap **Wake laptop**. Expect the request reaches the helper over the tailnet and the host starts. | **Pass, 2026-12-26.** Phone and laptop on the same tailnet; phone on mobile data (LTE), `tailscale ping` to the phone answered in 223 ms. Host stopped (UDP 47800 closed, helper still listening on 47822). Entered the laptop's Tailscale address in the **Tailscale address** field and tapped **Wake laptop**. Phone opened the remote screen. Helper log: `[helper] host started (pid 12240)`, counters `acks=11 dropped=0 hosts_started=2` (includes the earlier LAN tests). New host process listening on UDP 47800; `host.log` shows `client connected from` the phone's Tailscale address (`100.x`, not its LAN address), `session=0xad8ec419`, 497 frames sent and 19 touches applied (17 moves, 1 left down/up). |
| Sleep: LAN magic packet | Laptop in sleep (S3), phone on the same Wi-Fi, LAN fallback checkbox on. Tap **Wake laptop**. Expect: helper times out after 20 s, the app notes that a LAN packet was sent, and the laptop wakes. Note: this does not work over Tailscale or from a full shutdown. | pending |
| Firewall scope | From outside the allowed ranges, UDP 47822 gets no reply. On the laptop `Get-NetFirewallRule -DisplayName "RemoteControl wake helper"` shows `LocalSubnet`, `100.64.0.0/10`, `fd7a:115c:a1e0::/48`. | **Rules checked, 2026-12-26.** `netsh advfirewall firewall show rule` on Windows 10 shows both rules enabled, inbound, UDP 47800 / 47822, remote IP `LocalSubnet,100.64.0.0/10,fd7a:115c:a1e0::/48`, action Allow. Traffic from outside those ranges was not tested. |
| Bad code and replayed packet | Wrong code: no ACK, app stops after 20 s. Same sealed packet sent again after 20 minutes (or with a new plaintext under the same nonce): dropped without a reply. Helper counters `dropped` go up, `hosts_started` stays the same. | Covered by `test_wake_helper.py` (13 drop/rate-limit cases). Phone-side 20 s timeout was not run by hand. |
| Setup script on a fresh PC | Run `scripts/setup_windows.ps1`; check the rules, helper on/off question, WOL check output and Startup shortcut. | Not run as a whole (it changes the Startup shortcut and needs a fresh PC). Script parsed without errors; the two firewall rules it creates were added by hand and checked on Windows 10. |

### Firewall note found on Windows 10

On the test laptop the Wi-Fi network was set to **Public**. An existing firewall
rule blocked `python.exe` inbound on Public networks, and a Block rule wins over
the port Allow rules, so the phone got "No answer from the host". Setting the
Wi-Fi network type to **Private** fixed it at once. On a normal network with
no such block rule the two scoped UDP rules are enough.

## How the numbers are measured

Host and client put `time.monotonic_ns()` stamps in the video metadata at
capture and encode, and the client stamps receive and decode-finish with the
same clock (loopback / emulator host on one machine: one clock). Android uses
ping-based clock offset to estimate the same numbers across two devices; this
path was verified on the emulator. Percentiles use linear
interpolation over all frames in the run. Input RTT is send time -> `INPUT_ACK`
receive time.

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and every pull request:

- Python: installs `agent/requirements.txt` and runs `pytest`.
- Android: installs platform 35 and build-tools 35.0.0, then runs
  `./gradlew assembleDebug testDebugUnitTest`.

`.github/workflows/android-release.yml` runs on `v*` tags and by hand. It builds
the signed, minified release APK and attaches it to the GitHub release. It
needs the repository secrets `KEYSTORE_BASE64`, `RC_STORE_PASSWORD` and
`RC_KEY_PASSWORD`.

The Android emulator rig needs KVM and about 6 GB of free space, so it stays a
manual job.
