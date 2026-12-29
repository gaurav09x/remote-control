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
| `test_encoder_capture.py` | 7 | Synthetic frame shape and change, encoder/decoder roundtrip, first frame is IDR, later frames not IDR, decoded image quality (mean abs error < 30), forced keyframe, IDR detection |
| `test_injector.py` | 11 | Recorder, factory, X11 keysym -> Windows virtual-key map, non-Windows guard, bad backend, xdotool guard, modifier order and combos (Ctrl+C, Alt+Tab, Shift+Ctrl, Win/F keys) (#59) |
| `test_monitor.py` | 12 | `--monitor` (#64) with a fake `mss` and a fake `dxcam` of two monitors: the number reaches the capture, a number that does not exist is an error, the pointer lands on the shared monitor, the SendInput position comes back to the same pixel, the host option |
| `test_relay.py` | 7 | Register/join address exchange, forwarding both directions, unknown room error |
| `test_e2e.py` | 6 | Handshake + 2 s stream latency budget, input injection and cursor echo, wrong code rejected, loss recovery via dropping proxy, reconnect with a new session without closing the old one cleanly, clean close stops the host |
| `test_security.py` | 4 | 128-bit base32 pairing token, PBKDF2 >= 600k rounds and token sensitivity, host strong token by default, failed-pairing IP lockout |
| `test_pairing.py` | 12 | Saved pairing create/reuse/rotate, corrupt file, host survives client close and applies rotation, explicit code ignores the file, saved `helper_port` kept on rotate, DPAPI format with a fake protector, old plain file still reads, bad blob rejected, real Windows DPAPI roundtrip (#125) |
| `test_features_060.py` | 8 | Encoder auto selection and fallback, quality preset changes fps and bitrate, instance lock, keep-awake, LAN beacon |
| `test_beacon.py` | 12 | New 6-field beacon format, helper port 0, MAC validation (fake MAC), old 3-field and 4-field beacons still parse, bad beacons rejected, host pairing info, actual beacon broadcast on UDP 47821, `pairing` CLI prints MAC and helper port, `pairing --helper-port` saves it and rejects a bad value, host uses the saved `helper_port`, a running host follows a saved change without a restart and rebuilds the beacon with the new port |
| `test_wake_protocol.py` | 13 | Wake packet types and payloads (24 / 18 bytes, all three states), bad payload rejection, wake keys domain separated from video/input keys, `T_WAKE` and `T_WAKE_ACK` seal/open roundtrip, tamper rejection (body and header), wrong code / direction / session rejected, wake key does not open a live session packet, retry resends the same sealed bytes |
| `test_path.py` | 3 | Direct path is preferred with a relay room (relay rendezvous, session data does not go through the relay), relay fallback when the direct path is blocked (path recorded on client and host, relay forwards the datagrams) |
| `test_idle.py` | 4 | `T_IDLE` payload roundtrip, idle stops host frames and input resumes with a keyframe, the client sends idle after `idle_after_s` and resumes on input, an input packet alone resumes frames when `T_IDLE(0)` is lost |
| `test_adaptive.py` | 7 | Quality steps match the presets, one step down on high loss, cooldown blocks a quick second step, high RTT steps down, good link steps up after cooldown, average link holds the step, manual step, a lossy loopback link steps the host fps and bitrate down |
| `test_wake_helper.py` | 24 | Wake helper (`wake.py`): valid wake starts a stopped host and sends `T_WAKE_ACK` with state started, host already running sends state running without launching, a second wake while the host is still starting sends state starting and does not launch again (then launches after the grace time), each ACK in one session uses a new sequence number (no nonce reuse), wrong code / tampered tag / old or future timestamp dropped without reply, timestamp window edge, retry with the same sealed bytes returns the cached ACK and starts the host once, same nonce with a different plaintext rejected, nonce cache expires after 20 minutes and is bounded to 8192 entries, per-IP rate limit (10 failures in 60 s blocks the IP for 60 s, other IPs still work), rotated code works at once and the old code stops, non-wake and short packets dropped, real UDP loopback request/ACK/retry and silent drop for a bad code, host lock detection, `helper` CLI parser (default port is the saved one), a running helper follows a saved `helper_port` change over real loopback UDP without a restart and the old port stops, explicit-port helper ignores saved changes, helper CLI uses the saved port / explicit port wins / exits 2 when saved port is 0 / rejects a bad port |

| `test_qr.py` | 9 | Pairing payload text and normalization, bad values rejected, QR matrix size per version, finder and timing patterns, terminal render shape and quiet zone, `pairing --qr` and `--qr-port` output, host `--qr` flag, host `--qr` loopback bind becomes `0.0.0.0` |
| `test_update_check.py` | 9 | Auto-update check (#54): version parse with `v` prefix, numeric compare (`0.10.0` > `0.9.0`), equal/older, pre-release and bad text ignored, one-line message, checker reports a newer release, quiet on network error or same version, fetch failure returns None |
| `test_tray.py` | 4 | Host tray state mapping (#57): state names (stopped / running / connected / paused), state to icon mapping, tooltips, and pause/resume on the host object with the `paused` stat |
| `test_private_mode.py` | 8 | Private mode (#51): `T_PRIVATE` payload roundtrip, on/off state with fake screen blanker and muter, stop button leaves private mode, close restores screen and mute, host turns private mode on from the phone and off on disconnect |
| `test_clipboard.py` | 12 | Clipboard text limits, UTF-8-safe truncation, data round-trip and bad payloads, unavailable-clipboard reporting, host set/get and truncation, Wayland backend (`wl-copy` / `wl-paste`) selection, missing tools and calls (#132) |
| `test_power.py` | 5 | Power action payload round-trip, unsupported-system handling, Windows action failure reporting, phone command reaching the host and host failure status |
| `test_smoke.py` | 1 | Host CLI streams frames to a loopback client (smoke test) |

Total: 206 tests. One test skips on Windows (the non-Windows injector guard).

### End-to-end tests over real loopback UDP

- `test_handshake_and_latency_budget`: 640x360@30, 2 s. Asserts: at least 40 frames, zero dropped, at least 1 keyframe, at least 20 fps, e2e p50 < 40 ms, e2e p99 < 120 ms, decode p50 < 30 ms, at least 3 pongs, decoded frame shape.
- `test_input_injection_and_cursor_echo`: sends move, button down/up, wheel, key down/up, text. Asserts all 7 events arrive at the host injector in order with exact values, cursor packets come back, input RTT p50 < 40 ms, no input lost.
- `test_loss_recovery_requests_keyframe`: a `LossyProxy` drops one fragment of one video frame. Asserts: proxy dropped 1, client detected the gap, client sent a keyframe request, host sent at least 2 keyframes, client received at least 2 keyframes, stream continued (>= 40 frames in 2.5 s). Observed: `dropped_by_proxy=1 frames_dropped=1 keyframe_requests=1 keyframes_sent=2 received=74`.
- `test_reconnect_with_new_session`: a new session replaces the old one even when the old client disappeared without a `CLOSE`.

## What the Android JVM tests cover

`android/app/src/test/java/.../ProtocolVectorsTest.kt` (23 tests) against vectors produced by the Python code, `AdaptiveBitrateTest.kt` (5 tests) for the adaptive bitrate step logic, plus `WakeUnitTest.kt` (6 tests) for the beacon parser, MAC check and Wake-on-LAN magic packet (102 bytes: 6 x 0xFF + MAC repeated 16 times), plus `QrUnitTest.kt` (4 tests) for the QR pairing text parser and the pure-Kotlin QR decoder against Python-generated matrices, plus `InputResendTest.kt` (2 tests) for the input resend delay (#48), plus `LinkStatsTest.kt` (9 tests) for the connection report jitter and score (#49), the text of the diagnostics block (#56) and the last ping and path line on the main screen (#140), plus `LaptopListTest.kt` (5 tests) for the saved laptop list (#24): add/replace by host id, select, rename, delete, JSON roundtrip and old single-laptop migration, and the saved last ping and path (#140). Total 54 JVM tests.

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
| Network emulator | `netem_demo.py`: 720p60 5 s through 20 ms delay +-5 ms jitter, 0.2% loss | 277 frames (55.4 fps), 7 dropped, 8 keyframes, e2e p50 38.6 ms, p99 65.8 ms, input RTT p50 45.3 ms, 0 inputs lost || QR scan on a real phone | Debug APK on a Xiaomi phone (Android 12, MIUI 14) on mobile data, laptop on a different network, both on Tailscale. QR image shown on a second screen, phone camera scanned it in the app. | **Pass, 2026-12-28.** Camera preview stayed upright in portrait and landscape. The scan filled the fields (code, host id, address, port, MAC) with the laptop Tailscale address. The app connected: host log showed `client connected` and frames and inputs flowed. |
| QR scan on the same Wi-Fi LAN | Debug APK on the same Xiaomi phone (Android 12, MIUI 14) and the laptop on the same Wi-Fi network, no Tailscale. Host showed the `--qr` image on the laptop screen; the phone camera scanned it in the app. | **Pass, 2026-12-28.** The scan filled the fields with the laptop LAN address. The app connected: host log showed `client connected` from the phone Wi-Fi address and frames flowed (68370 to 68727). A later QR scan session on the same LAN applied touch input: phone taps sent left clicks (left down/up 288 to 292, moves 3117 to 3123, inputs 3733 to 3747; keys stayed 30). Frames flowed (72047 to 86424). |
| Find laptop on this Wi-Fi clears old optional fields on a real phone | Debug APK on the POCO M2 Pro (Android 12, MIUI 14) on the same Wi-Fi as the laptop; a Python script on the laptop sent the LAN beacon on UDP 47821 with a new host id. Tailscale, relay, room and the checked LAN fallback box were typed on the phone; the host id and address fields were empty. | **Pass, 2026-12-29.** The app found the laptop at the laptop address and filled the host id, port and MAC. Tailscale, relay and room were empty and the LAN fallback box was not checked. |
| Clipboard text on a real phone | Debug APK on the Xiaomi phone (Android 12, MIUI 14) on the same Wi-Fi LAN. Test host on UDP 47850 with an explicit code. Phone sent 1 Paste and 3 Get clip. | **Pass, 2026-12-28.** Host log showed `clipboard_sets` 1 and `clipboard_gets` 3, with no clipboard errors. The phone got the laptop clipboard text, and the laptop got the phone clipboard text. |
| QR scan clears old optional fields on a real phone | Debug APK from commit `ca28967` on the POCO M2 Pro (Android 12, MIUI 14). Case 1: Tailscale, relay, room and the checked LAN fallback box were typed on the phone, then a QR with a new host id was shown on the laptop screen and scanned in the app. Case 2: values were saved for that laptop, the form was then changed to other unsaved values, and the same QR was scanned again. The test only scanned the QR and did not connect. | **Pass, 2026-12-29.** Case 1: after the scan Tailscale, relay and room were empty, the LAN fallback box was not checked, the host id changed to the new one, and the name field was cleared. Case 2: after the scan the saved Tailscale, relay, room and checked LAN fallback came back in place of the unsaved form values. |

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

1. **Real Android phone**: covered on test devices (Android 14 and Android 12 / MIUI 14, Wi-Fi). Still open: two-finger scroll, the sleep magic packet check (see the wake checklist above), and other vendors' decoders are unknown. The QR scan screen and the clipboard Paste / Get clip buttons ran on a real phone (see the rigs table above).
2. **Windows agent**: DXGI capture (`DxgiCapture` via dxcam) ran on Windows
   10 with the reference client: 1366x768 desktop, 599 frames in 10 s
   (59.9 fps), 0 dropped, 0 inputs lost. `dxcam` needs OpenCV, so the
   requirement is `dxcam[cv2]` (0.7.0). `WinSendInput` ran too (see the
   0.7.0 CHANGELOG entry).
3. **X11 on a real desktop**: `MssCapture` and `X11Xdotool` ran against Xvfb
   (virtual 1280x720 display), not a physical monitor/desktop.
4. **Real network**: loopback and an in-process UDP emulator only. No Wi-Fi
   radio, internet, NAT, or packet loss from a real link.
5. **Relay over a real network**: tested on loopback only. Relay control
   messages carry a key-bound proof and unpaired addresses are rejected, but
   this was not tested over the internet or a NAT.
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
| LAN wake, host stopped | Laptop unlocked, host stopped, helper running. Tap **Wake laptop** on Wi-Fi. Expect: "Waking the laptop...", "Laptop is starting...", host starts, app connects and shows video. | **Pass, 2026-12-26.** Host stopped (UDP 47800 closed, helper still listening on 47822). Phone: Back to the main screen, tap **Wake laptop**, wait about 15 s. Phone showed waking / laptop is starting, then the remote screen opened and worked. Helper log: `[helper] host started (pid 10980)`, counters `acks=7 dropped=0 hosts_started=1`. New host process listening on UDP 47800; `host.log` shows `PAIRING` with `mac` and `helper_port`, `client connected from 192.168.1.18:41592 session=0x18f7fb1f`, 1452 frames sent and 3 touches applied in the first check. **Re-checked, 2026-12-29.** App 0.8.0 on the same phone, host and helper from `main`, same Wi-Fi. Host stopped (UDP 47800 closed, helper on 47822). Tapped **Wake laptop**: phone showed "Waking the laptop..." and "Laptop is starting. This can take a moment...". Helper log: `hosts_started=1`, new host process on UDP 47800, host log `client connected from` the phone Wi-Fi address, the remote screen opened and worked. |
| LAN wake, host already running | Host and helper running. Tap **Wake laptop**. Expect: "Laptop is awake and ready. Connecting..." and the session opens. | **Pass, 2026-12-26.** Host running (same process). Phone: Back to the main screen, tap **Wake laptop**. Phone showed "Laptop is awake and ready. Connecting..." and the remote screen opened again. Helper log: `acks=1 dropped=0 hosts_started=0` (no second host started). Host log: new `client connected from 192.168.1.18:47968 session=0x9e22a197`, frames kept flowing and 35 touches were applied. **Re-checked, 2026-12-29.** App 0.8.0 on the same phone, host and helper from `main`. Tapped **Wake laptop**: the remote screen opened, helper `acks` went from 9 to 10 and `hosts_started` stayed 1 (no second host started). |
| Tailscale wake | Phone and laptop on the same tailnet, host stopped, Tailscale address filled. Tap **Wake laptop**. Expect the request reaches the helper over the tailnet and the host starts. | **Pass, 2026-12-26.** Phone and laptop on the same tailnet; phone on mobile data (LTE), `tailscale ping` to the phone answered in 223 ms. Host stopped (UDP 47800 closed, helper still listening on 47822). Entered the laptop's Tailscale address in the **Tailscale address** field and tapped **Wake laptop**. Phone opened the remote screen. Helper log: `[helper] host started (pid 12240)`, counters `acks=11 dropped=0 hosts_started=2` (includes the earlier LAN tests). New host process listening on UDP 47800; `host.log` shows `client connected from` the phone's Tailscale address (`100.x`, not its LAN address), `session=0xad8ec419`, 497 frames sent and 19 touches applied (17 moves, 1 left down/up). |
| Sleep: LAN magic packet | Laptop in sleep (S3), phone on the same Wi-Fi, LAN fallback checkbox on. Tap **Wake laptop**. Expect: helper times out after 20 s, the app notes that a LAN packet was sent, and the laptop wakes. Note: this does not work over Tailscale or from a full shutdown. | pending |
| Firewall scope | From outside the allowed ranges, UDP 47822 gets no reply. On the laptop `Get-NetFirewallRule -DisplayName "RemoteControl wake helper"` shows `LocalSubnet`, `100.64.0.0/10`, `fd7a:115c:a1e0::/48`. | **Rules checked, 2026-12-26.** `netsh advfirewall firewall show rule` on Windows 10 shows both rules enabled, inbound, UDP 47800 / 47822, remote IP `LocalSubnet,100.64.0.0/10,fd7a:115c:a1e0::/48`, action Allow. Traffic from outside those ranges was not tested. |
| Bad code and replayed packet | Wrong code: no ACK, app stops after 20 s. Same sealed packet sent again after 20 minutes (or with a new plaintext under the same nonce): dropped without a reply. Helper counters `dropped` go up, `hosts_started` stays the same. | Covered by `test_wake_helper.py` (13 drop/rate-limit cases). **Phone-side 20 s timeout passed, 2026-12-29.** Xiaomi phone (Android 12, MIUI 14) on Wi-Fi, app 0.8.0, host and helper from `main`, host running. Put a wrong code in the form and tapped **Wake laptop**. Phone showed "Waking the laptop...", then after about 20 s "Could not reach the laptop. Check that the laptop is on, the wake helper is running, and try again." and did not connect. Helper log: `acks=12 dropped=20 hosts_started=1` before, `acks=12 dropped=40 hosts_started=1` after (the helper dropped each bad packet and blocked the phone for 60 s). Replayed packet: covered by the Python tests only. |
| Setup script on a fresh PC | Run `scripts/setup_windows.ps1`; check the rules, helper on/off question, WOL check output and Startup shortcut. | **Script run on the test laptop, 2026-12-29; not a fresh PC.** Ran from an Administrator PowerShell with answers helper ON and watchdog OFF. Output: Python and requirements check (pip and packages installed or updated), `Wake helper: ON (starts at login on UDP 47822).`, both firewall rules updated (`local network and Tailscale only`), Startup shortcut `RemoteControl host.lnk` recreated, watchdog and AC sleep skipped (default off). Wake-on-LAN check: `powercfg /a` shows Standby (S3), Hibernate and Fast Startup; `powercfg /devicequery wake_armed` shows `NONE`. Pairing details printed (MAC and helper port 47822; the code is not copied here), then the local IP list. After the run, `netsh advfirewall firewall show rule` still shows both rules enabled, inbound, UDP 47800 / 47822, remote IP `LocalSubnet,100.64.0.0/10,fd7a:115c:a1e0::/48`, action Allow. On this laptop the rules and shortcut already existed, so the "added" path and a clean Windows install were not tested. |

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
