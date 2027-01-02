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

| `test_inputs.py` | 29 | Roundtrip for every event type, F13..F24 on KEY, media keys on KEY_EXT, text truncation at 64 bytes, unknown type, short body for each event type raises ValueError, text length check, dedupe in order/duplicates/reorder/old (#139) |

| `test_encoder_capture.py` | 11 | Synthetic frame shape and change, encoder/decoder roundtrip, first frame is IDR, later frames not IDR, decoded image quality (mean abs error < 30), forced keyframe, IDR detection, decoder skips P-frames after a loss until the next keyframe, encoder measure and probe order/errors (#91), `--probe-encoders` flag |

| `test_injector.py` | 18 | Recorder, factory, X11 keysym -> Windows virtual-key map (F1..F12, F13..F24, media keys #139), non-Windows guard, bad backend, xdotool guard, modifier order and combos (Ctrl+C, Alt+Tab, Shift+Ctrl, Win/F keys #59, shortcuts #256), wheel and hwheel flags and xdotool buttons 6/7 (#262 D4), Unicode text key input for symbols, non-Latin text and surrogate pairs, and control characters skipped (PR 2) |

| `test_monitor.py` | 20 | `--monitor` (#64) with a fake `mss` and a fake `dxcam` of two monitors: the number reaches the capture, a number that does not exist is an error, the pointer lands on the shared monitor, the SendInput position comes back to the same pixel, the host option, capture size switch to 720p, back to native and bad size rejected (#259), DXGI probe reason (last error line, crash code with no text, timeout), `auto` prints why it uses mss and prints nothing when DXGI works, and a capture size switch keeps the open capture source (no new capture, base never closed) |

| `test_relay.py` | 10 | Register/join address exchange, forwarding both directions, unknown room error, room expiry after the TTL (#130), joins keeping a room alive, per-address reg/join rate limit and recovery after the window (#130) |
| `test_relay_e2e.py` | 3 | Relay path end to end (#198): host and client stream frames and input through the relay, wrong room and wrong pairing code are rejected, host `--relay` / `--room` flags parse |

| `test_e2e.py` | 8 | Handshake + 2 s stream latency budget, input injection and cursor echo, unknown and short input ignored (#139), wrong code rejected, loss recovery via dropping proxy, reconnect with a new session without closing the old one cleanly, old-session packets ignored after a second phone connects (#121), clean close stops the host |

| `test_security.py` | 4 | 128-bit base32 pairing token, PBKDF2 >= 600k rounds and token sensitivity, host strong token by default, failed-pairing IP lockout |

| `test_pairing.py` | 24 | Saved pairing create/reuse/rotate, corrupt file, host survives client close and applies rotation, explicit code ignores the file, saved `helper_port` kept on rotate, DPAPI format with a fake protector, old plain file still reads, bad blob rejected, real Windows DPAPI roundtrip (#125), host.log path next to pairing.json, 5 MB rotation with one old file, pairing code hidden in the log, and a host CLI run that writes the log (#190), plus pairing approval (#58): the phone id in HELLO, stored approved ids that survive a code rotation, an unknown phone that waits and connects after approval, an approved phone with no prompt, an id approved from the file reaching a running host, an old phone without an id, a denied phone, and a phone refused after the timeout |

| `test_features_060.py` | 8 | Encoder auto selection and fallback, quality preset changes fps and bitrate, instance lock, keep-awake, LAN beacon |

| `test_beacon.py` | 12 | New 6-field beacon format, helper port 0, MAC validation (fake MAC), old 3-field and 4-field beacons still parse, bad beacons rejected, host pairing info, actual beacon broadcast on UDP 47821, `pairing` CLI prints MAC and helper port, `pairing --helper-port` saves it and rejects a bad value, host uses the saved `helper_port`, a running host follows a saved change without a restart and rebuilds the beacon with the new port |

| `test_wake_protocol.py` | 13 | Wake packet types and payloads (24 / 18 bytes, all three states), bad payload rejection, wake keys domain separated from video/input keys, `T_WAKE` and `T_WAKE_ACK` seal/open roundtrip, tamper rejection (body and header), wrong code / direction / session rejected, wake key does not open a live session packet, retry resends the same sealed bytes |

| `test_path.py` | 3 | Direct path is preferred with a relay room (relay rendezvous, session data does not go through the relay), relay fallback when the direct path is blocked (path recorded on client and host, relay forwards the datagrams) |
| `test_stats.py` | 4 | Per-stage stats: summary has p50/p90/p99, stage summary empty and values, jank cause names capture or encode (worse stage wins), `stats_snapshot()` has `capture_stats`, `encode_stats` and `jank_cause` |
| `test_idle.py` | 5 | `T_IDLE` payload roundtrip, idle keeps streaming a changing screen, idle still screen sends nothing until it changes, the client sends idle after `idle_after_s` and resumes on input, an input packet alone clears idle when `T_IDLE(0)` is lost |
| `test_adaptive.py` | 7 | Quality steps match the presets, one step down on high loss, cooldown blocks a quick second step, high RTT steps down, good link steps up after cooldown, average link holds the step, manual step, a lossy loopback link steps the host fps and bitrate down (video decode off) |
| `test_wake_helper.py` | 24 | Wake helper (`wake.py`): valid wake starts a stopped host and sends `T_WAKE_ACK` with state started, host already running sends state running without launching, a second wake while the host is still starting sends state starting and does not launch again (then launches after the grace time), each ACK in one session uses a new sequence number (no nonce reuse), wrong code / tampered tag / old or future timestamp dropped without reply, timestamp window edge, retry with the same sealed bytes returns the cached ACK and starts the host once, same nonce with a different plaintext rejected, nonce cache expires after 20 minutes and is bounded to 8192 entries, per-IP rate limit (10 failures in 60 s blocks the IP for 60 s, other IPs still work), rotated code works at once and the old code stops, non-wake and short packets dropped, real UDP loopback request/ACK/retry and silent drop for a bad code, host lock detection, `helper` CLI parser (default port is the saved one), a running helper follows a saved `helper_port` change over real loopback UDP without a restart and the old port stops, explicit-port helper ignores saved changes, helper CLI uses the saved port / explicit port wins / exits 2 when saved port is 0 / rejects a bad port |



| `test_qr.py` | 9 | Pairing payload text and normalization, bad values rejected, QR matrix size per version, finder and timing patterns, terminal render shape and quiet zone, `pairing --qr` and `--qr-port` output, host `--qr` flag, host `--qr` loopback bind becomes `0.0.0.0` |
| `test_update_check.py` | 9 | Auto-update check (#54): version parse with `v` prefix, numeric compare (`0.10.0` > `0.9.0`), equal/older, pre-release and bad text ignored, one-line message, checker reports a newer release, quiet on network error or same version, fetch failure returns None |
| `test_tray.py` | 4 | Host tray state mapping (#57): state names (stopped / running / connected / paused), state to icon mapping, tooltips, and pause/resume on the host object with the `paused` stat |
| `test_private_mode.py` | 13 | Private mode (#51, #95): `T_PRIVATE` payload roundtrip, on/off state with fake screen blanker and muter, stop button leaves private mode, close restores screen and mute, host turns private mode on from the phone and off on disconnect, Linux mute with `pactl` and `amixer` fallback (fake commands), missing tool keeps the state and writes to `host.log`, Linux and macOS default backends |
| `test_clipboard.py` | 17 | Clipboard text limits, UTF-8-safe truncation, data round-trip and bad payloads, unavailable-clipboard reporting, host set/get and truncation, Wayland backend (`wl-copy` / `wl-paste`) selection, missing tools and calls (#132), `CLIPBOARD_ACK` payload and bad sizes, host ack ok/error, one retry for a lost SET ack, one retry for a lost GET reply, retry stops after one resend (#127) |
| `test_power.py` | 6 | Power action payload round-trip, unsupported-system handling, Windows action failure reporting, phone command reaching the host, host failure status and lock on disconnect (#258) |
| `test_smoke.py` | 1 | Host CLI streams frames to a loopback client (smoke test) |
| `test_audio.py` | 11 | Audio streaming (#137): `AUDIO` payload round-trip and bad payloads, `AUDIO_STATE` round-trip and bad state, `AUDIO_CONFIG` bitrate clamp 16..128 kbps and stereo only, `CAP_AUDIO` capability gating, host audio off by default, start sends Opus frames that decode at 48 kHz stereo and stop turns audio off, capture unavailable keeps video running, both sides must list `CAP_AUDIO`, idle pauses audio and input resumes it, raw bitrate is clamped and stereo only |
| `test_codec_switch.py` | 5 | HEVC auto fallback (PR 4): `CODEC_REQ` / `CODEC_STATE` payload roundtrip, host switches HEVC to H.264 on request and keeps streaming, bad codec id is rejected with status 2, request without the `0x20` flag gets status 1 and the codec stays, reply layout |
| `test_caps.py` | 12 | Capability block in HELLO / HELLO_ACK (new and old forms), negotiation, reject reason byte, host and phone handshake, `--single-client` refuses a second phone with reason 5 while the default replaces the session (#128) |
| `test_file_transfer.py` | 13 | File transfer payload codecs (#138): packet type range and capability flag, offer layout and roundtrip, name rules (empty, too long, path, dot names, NUL), bad payloads, size limits (2 GiB), accept statuses, chunk layout and MTU fit, chunk limits, chunk ack, done and cancel, result statuses, and the committed vectors in `docs/protocol_vectors.json` |
| `test_files.py` | 24 | Host file receiver (#138, C step 3): safe join takes base names only and rejects `..`, slashes, drive letters, NUL and symlinks; offer validation limits; accept and save a file with crc32 ok; bad offer, bad path and no space refused; checksum mismatch sends `FILE_RESULT` checksum and keeps no file; cancel removes the `.part` file; resume from `.part` and restart the crc; duplicate chunk is acked, not written; a second offer waits, then starts; `drop_active` keeps the `.part` file; host caps keep `CAP_FILE_TRANSFER` off by default; `progress()` reports the active receive name, size and received bytes, and None when idle |
| `test_feedback.py` | 9 | STATS feedback packet: payload round-trip, short payload, host counters and bitrate request, 6 % change band, clamping and zero request, high queue delay lowers the bitrate once until it is low again, phone sends feedback to a new host and the host applies the bitrate, phone skips feedback when the host has no feedback flag |
| `test_change_detection.py` | 6 | Change detection: frame compare helper (sample grid, then full compare for a small change), a static screen sends one frame then stops encoding (the screen is still grabbed), a moving screen keeps streaming, a keyframe request sends the same picture again, the prepared frame is reused when the capture returns the same object |
| `test_rate_control.py` | 6 | Rate control: skip frame when the encode takes longer than a frame period, keyframe cooldown helper, stats report `frames_skipped`, many keyframe requests in 0.5 s give only a few forced keyframes, bitrate change keeps the same encoder object and rejects a bad value, host quality change does not rebuild the encoder |
| `test_hevc.py` | 7 | HEVC: libx265 encode/decode roundtrip and keyframe detection, H.264 fallback for a bad HEVC encoder name, HEVC keyframe NAL types 19-21, hevc_qsv forced IDR option, codec pick and host codec list, Python phone gets HEVC from an auto host, H.264-only phone keeps H.264 |
| `test_fec.py` | 7 | Video loss repair: no FEC keeps the old packet count, FEC adds a repeated last fragment and one parity datagram, parity rebuilds a lost first, middle or last fragment, a lost fragment without parity is still lost, two lost fragments are not recovered, FEC only goes out while the phone reports loss (with a 10 s hold), host turns FEC on after a loss report |
| `test_ipv6.py` | 7 | IPv6 support (#126): dual-stack socket helpers and address format, QR payload with a bracketed IPv6 host, `[IPv6]:port` parsing, `--qr` with an IPv6 bind, `advertise_host` shows the LAN address for a wildcard bind (not `[::]`), host and client session over IPv6 loopback, relay over IPv6 loopback |
| `test_pacer.py` | 3 | Video pacer: bad inputs and one datagram send at once, a frame is spread within 25 % of the frame period and small gaps use batches with a 1 ms wait, datagrams go out in order with a wait only between batches |
| `test_window.py` | 18 | Desktop host window: code and host id format, long pairing token fits the minimum width, quality names, QR rows, state payload with the real port, D1 to D5 page HTML, bridge actions (rotate, copy, end session, pause, restart, stop), close-to-tray semantics, tray menu items with and without a window, start-at-login shortcut check, window failure line in host.log, file receive progress row (percent and clamp) and the cancel transfer bridge action (#138), the empty and error states for a stopped host, no LAN address, wake helper off and a missing capture source or screen size (H3), and the narrow layout: QR 160 px under 1120 px with two columns kept down to 1000 px (H4) |

Total: 402 tests. One test skips on Windows (the non-Windows injector guard).


### End-to-end tests over real loopback UDP



- `test_handshake_and_latency_budget`: 640x360@30, 2 s. Asserts: at least 40 frames, zero dropped, at least 1 keyframe, at least 20 fps, e2e p50 < 40 ms, e2e p99 < 120 ms, decode p50 < 30 ms, at least 3 pongs, decoded frame shape.

- `test_input_injection_and_cursor_echo`: sends move, button down/up, wheel, key down/up, text. Asserts all 7 events arrive at the host injector in order with exact values, cursor packets come back, input RTT p50 < 40 ms, no input lost.

- `test_loss_recovery_requests_keyframe`: a `LossyProxy` drops one fragment of one video frame. Asserts: proxy dropped 1, client detected the gap, client sent a keyframe request, host sent at least 2 keyframes, client received at least 2 keyframes, stream continued (>= 40 frames in 2.5 s). Observed: `dropped_by_proxy=1 frames_dropped=1 keyframe_requests=1 keyframes_sent=2 received=74`.

- `test_reconnect_with_new_session`: a new session replaces the old one even when the old client disappeared without a `CLOSE`.



## What the Android JVM tests cover




`android/app/src/test/java/.../ProtocolVectorsTest.kt` (27 tests, including the media key `EV_KEY_EXT` vector #139) against vectors produced by the Python code, `AudioSyncTest.kt` (5 tests) for the audio playback helpers (#137): `CAP_AUDIO` in HELLO only with a phone Opus decoder, jitter buffer prefill, old and duplicate seq drop, buffer bound to 5 frames, and the clock map for late sound, `AdaptiveBitrateTest.kt` (5 tests) for the adaptive bitrate step logic, plus `WakeUnitTest.kt` (6 tests) for the beacon parser, MAC check and Wake-on-LAN magic packet (102 bytes: 6 x 0xFF + MAC repeated 16 times), plus `QrUnitTest.kt` (5 tests) for the QR pairing text parser (IPv4, host name and bracketed IPv6 hosts #126) and the pure-Kotlin QR decoder against Python-generated matrices, plus `InputResendTest.kt` (2 tests) for the input resend delay (#48), plus `ClipboardRetryTest.kt` (3 tests) for the clipboard retry timer and single retry (#127), plus `LinkStatsTest.kt` (11 tests) for the connection report jitter and score (#49), the text of the diagnostics block (#56), the last ping and path line on the main screen (#140), the score at the exact boundary values and the indicator word and shape (#200), plus `LaptopListTest.kt` (8 tests) for the saved laptop list (#24): add/replace by host id, select, rename, delete, JSON roundtrip and old single-laptop migration, and the saved last ping and path (#140) and chosen monitor per laptop (#136) and the card status word (#265), plus `QualityIndexTest.kt` (2 tests) for the remembered quality preset bounds (#118), plus `MainFormTest.kt` (16 tests): the main-screen form rules (#208) for port, pairing code length, host id, relay and room, MAC, helper port, wake address, saved laptop defaults and cleanup, and filling the form from an old saved entry, plus the local main screen checks (pairing code length, host id hex, UDP port range, first bad field for Connect, saved laptop place line), and `SessionUiTest.kt` (41 tests) for the session screen checks (top bar pill for each session event, sticky modifier toggle, rail combos for Show desktop and Windows, shortcuts combos, lock on leave rule, frame rate to quality preset map, frame gate skips P-frames after a gap until a keyframe, capture size pack and result roundtrip #259, view-only input drop and idle timer rule #129, touchpad relative move scale and clamp #262 D1, wheel step at one notch, cursor echo unpack from the host #262 D3 (simple touch draws no cursor arrow; Virtual mouse draws its own), horizontal scroll wheel steps from a two-finger drag #262 D4, pad tip position, pad drag edge pan and zone rules (D8), two-finger drag pans only when zoomed and a three-finger drag sends vertical wheel steps only #262 D5, tablet touch mode and screen-to-laptop map with bar clamp #262 D6, Input device rows from connected devices and keyboard / gamepad keysym maps #263, a desktop touch closes the phone keyboard #184, and tablet direct touch maps to the video rect, not the letterboxed window #174), and `QrUiTest.kt` (4 tests) for the QR scan screen checks (problem messages use the danger color, the scanner keeps looking on the hint and on a wrong code), and the pure-Kotlin `CapsTest.kt` (7 tests) for the capability block, HELLO / HELLO_ACK parsing, negotiation, the reject reason byte and the 8-byte phone id after the capability block (#58), and `FeedbackTest.kt` (3 tests) for the STATS feedback packet payload, clamping and short payload, and `HevcFecTest.kt` (8 tests) for HEVC codec choice (`pickCodec`), the client codec list by decoder support, the H.264 / HEVC MIME types, HELLO flags with FEC, the Kotlin reassembler rebuilding one lost fragment from the parity XOR (first, middle, last, parity first, repeat fragment, no parity, two lost fragments), and `IdleWatchdogTest.kt` (2 tests) for the link watchdog: it fires after 3 s without any valid host packet and PONG replies keep a still screen alive, and `DecoderTuningTest.kt` (3 tests) for the decoder operating rate bounds and realtime priority, and `HevcFallbackTest.kt` (8 tests) for the HEVC fallback rules (PR 4): hardware HEVC decoder on API 29+, software HEVC refused on API 29+, old API accepts any HEVC decoder, blocked model list, MIME match ignores case, fallback request needs the `0x20` flag and a failure and goes once, stall 3 s after the first keyframe with no decoded frame, and `FileTransferTest.kt` (8 tests) for the Files sheet helpers and sender window (#138): percent and bar clamp, size, speed and time-left text, state labels and buttons, refusal and result text, resume offset, window pacing and timeout resend, empty file, and `WindowUiTest.kt` (4 tests) for the edge-to-edge layout rules (#175): inset padding on the chosen edges, base padding kept with zero insets, no insets in the small window, and the form width cap on large screens (#174), plus 2 tests in `SessionUiTest.kt` (now 41) for the disabled action rules (#193): zoom out off at 80% and zoom in off at 400%, and the zoom reset label off at 100% with no pan. Total 178 JVM tests.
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

| Second host with DXGI busy | Windows laptop, two hosts at once. The user host (UDP 47800) held the DXGI screen capture. A test host started with `--capture auto` on UDP 47831 (code `test1234`, log in a temp folder). | **Found, then fixed, 2027-01-01.** A second DXGI capture opened, but DXGI gave no frame: `AcquireNextFrame` with timeout 0 or 1000 ms answered `0x887A0027` (`DXGI_ERROR_WAIT_TIMEOUT`) on every try for 4 s, while `mss` showed the screen changing (5270 pixels over 1 s). The probe threw the child error away and only returned False, so `create_capture("auto")` used `mss` with no message. The probe now keeps the child error text, and `auto` prints `[host] DXGI capture is not used on monitor 0: RuntimeError: DXGI gave no frame: another app may hold the screen capture, or the screen is locked. Using mss capture instead.` This line was seen on the real second host run. A clean run with DXGI free was not redone after the change. |

| Video pacer and 8 Mbps High preset on a real phone (#292, #290) | Debug APK built from `main` (`74fe70b`, `assembleDebug` with the 8 Mbps preset) on the Xiaomi Mi A1 (Android 13) on the same Wi-Fi as the laptop. Test host on UDP 47801 (`--fps 60 --no-window`) with `--capture auto` (DXGI was held by the user's host, so it used `mss`), then with `--capture synthetic` (1280x720). | **Pass with notes, 2027-01-01.** The first APK installed on the phone was stale: it still had the 4 Mbps top preset (`QualityStep(60, 4_000_000)` in the dex). A rebuild fixed it. Session log: `client HELLO caps: flags=0x57 codecs=h264,hevc`, `path: direct`, `quality set: 60 fps, 8000 kbps`; stats `quality_fps: 60`, `target_bitrate: 8000000`, `client_requested_bitrate: 8000000`, `client_feedback.requested_bitrate: 8000000`. With `mss` capture the rate was about 10.7 fps (`jank_cause: capture`, capture p50 94 ms) and encoder `libx265` (encode p50 31 ms). With `synthetic` capture the rate was 38 to 59 fps, 14.7 fragments per frame at 8 Mbps, `jank_cause: none`, 0 to 4 skipped frames. Found and fixed: `hevc_qsv` failed the encoder self-test, so HEVC `auto` used software `libx265`; without `forced_idr=1` a forced keyframe after the first frame was a TRAIL_R picture, not an IDR. After the fix the host log shows `session codec: hevc (hevc_qsv), FEC on` and encode p50 15 ms. Phone: the session screen showed the laptop desktop from both the `mss` (screen) and `synthetic` (test pattern) runs. Phone feedback: `frames_lost: 0`, jitter 1.4 to 29 ms, decode 2.2 to 5 ms, rtt 6 to 15 ms (86 ms on the first packet). Not checked: the pacer has no log output, so the per-datagram spacing was not measured on the wire; the pacer effect was only seen as no loss and low jitter at 60 fps. The phone pairing prefs were restored from the backup taken before the test. |

| QR scan on a real phone | Debug APK on a Xiaomi phone (Android 12, MIUI 14) on mobile data, laptop on a different network, both on Tailscale. QR image shown on a second screen, phone camera scanned it in the app. | **Pass, 2026-12-28.** Camera preview stayed upright in portrait and landscape. The scan filled the fields (code, host id, address, port, MAC) with the laptop Tailscale address. The app connected: host log showed `client connected` and frames and inputs flowed. |

| QR scan on the same Wi-Fi LAN | Debug APK on the same Xiaomi phone (Android 12, MIUI 14) and the laptop on the same Wi-Fi network, no Tailscale. Host showed the `--qr` image on the laptop screen; the phone camera scanned it in the app. | **Pass, 2026-12-28.** The scan filled the fields with the laptop LAN address. The app connected: host log showed `client connected` from the phone Wi-Fi address and frames flowed (68370 to 68727). A later QR scan session on the same LAN applied touch input: phone taps sent left clicks (left down/up 288 to 292, moves 3117 to 3123, inputs 3733 to 3747; keys stayed 30). Frames flowed (72047 to 86424). |
| Find laptop on this Wi-Fi clears old optional fields on a real phone | Debug APK on the POCO M2 Pro (Android 12, MIUI 14) on the same Wi-Fi as the laptop; a Python script on the laptop sent the LAN beacon on UDP 47821 with a new host id. Tailscale, relay, room and the checked LAN fallback box were typed on the phone; the host id and address fields were empty. | **Pass, 2026-12-29.** The app found the laptop at the laptop address and filled the host id, port and MAC. Tailscale, relay and room were empty and the LAN fallback box was not checked. |
| Clipboard text on a real phone | Debug APK on the Xiaomi phone (Android 12, MIUI 14) on the same Wi-Fi LAN. Test host on UDP 47850 with an explicit code. Phone sent 1 Paste and 3 Get clip. | **Pass, 2026-12-28.** Host log showed `clipboard_sets` 1 and `clipboard_gets` 3, with no clipboard errors. The phone got the laptop clipboard text, and the laptop got the phone clipboard text. |
| QR scan clears old optional fields on a real phone | Debug APK from commit `ca28967` on the POCO M2 Pro (Android 12, MIUI 14). Case 1: Tailscale, relay, room and the checked LAN fallback box were typed on the phone, then a QR with a new host id was shown on the laptop screen and scanned in the app. Case 2: values were saved for that laptop, the form was then changed to other unsaved values, and the same QR was scanned again. The test only scanned the QR and did not connect. | **Pass, 2026-12-29.** Case 1: after the scan Tailscale, relay and room were empty, the LAN fallback box was not checked, the host id changed to the new one, and the name field was cleared. Case 2: after the scan the saved Tailscale, relay, room and checked LAN fallback came back in place of the unsaved form values. |

| HEVC video and FEC recovery on a real phone | Debug APK (0.8.0, `assembleDebug` with the new host/phone run logs) on the OnePlus CPH2401 (Android 14) on the same Wi-Fi as the Windows 11 laptop. The host ran on a test port behind a small UDP proxy that dropped one video fragment. | **Pass, 2026-12-30.** Host log: `client HELLO caps: flags=0x13 codecs=h264,hevc`, then `session codec: hevc (libx265), FEC on` and `client connected`. Phone log: `codec=hevc capsFlags=0x13` (0x13 = feedback, reject reason and FEC) and `first frame rendered decoder=video/hevc size=1920x1080 key=true`. The phone screenshot showed the laptop screen in the session, with the stats overlay (1920x1080@60, direct path). In a live session the proxy dropped one fragment (`frame=4108 frag=1/37`); the phone log said `FEC rebuilt a lost fragment for frame 4108 (total 1)` and video kept playing. |
| Idle reconnect fix on a real phone (PR #227) | Debug APK built from merged `main` (`dd004d6`) on the OnePlus CPH2401 (Android 14) on the same Wi-Fi as the Windows 11 laptop. Tailscale on the phone was offline, so the saved Tailscale address did not reach the host. For the test the laptop address field on the phone was set to the laptop LAN address and put back after. The session was then left idle with no touches. | **Pass, 2026-12-30.** Host log: `client connected` from the phone Wi-Fi address, `path: direct`, `quality set: 60 fps, 4000 kbps`, then about 20 s later `phone idle: frames paused`. Phone log: `codec=h264` and `first frame rendered decoder=video/avc size=1920x1080 key=true`. After about 3 min of idle time the app was still in `SessionActivity` and showed the last laptop frame. The frame counter stayed at 9086 and the host log had no new `client connected` line. Before the fix the app ended the session and reconnected after about 3 s of idle. |
| Merged session screen changes on real phones (#183, #182, #177, #194, #188) | Debug APK built from merged `main` (`db104a4`) on two phones on the same Wi-Fi as the Windows 11 laptop, each with a test host on the laptop: OnePlus CPH2401 (Android 14) and Xiaomi Mi A1 (Android 13, 1080x1920). The Mi A1 tests also used a test relay on the laptop. The real laptop host on UDP 47800 was not touched, except one wrong-code attempt from the Mi A1 that it rejected. | **Pass, 2026-12-31.** OnePlus CPH2401: the connecting overlay showed its phase messages and the `Connecting...` pill; the top bar showed the `Direct` chip and the stats line. The key row showed the labelled groups Modifiers, F1-F12, F13-F24, Media (Play, Prev, Next, Stop, Mute, Vol-, Vol+) and Info (Copy info). Send, Esc, Enter and the zoom buttons had larger bounds than the other buttons. Tapping Ctrl turned it on; the host log then received Esc with modifier 2 (Ctrl), Enter, F1 (keysym 65470), the text `hello-phonel`, and the Media Play event (type 7, keysym 269025044). Zoom went 100% to 125% and back to 100%. Xiaomi Mi A1: a wrong code sent to the laptop host showed the `Not connected` pill, the `Pairing code or host id was rejected. Check them and try again.` message and a `Retry` button; tapping `Retry` restarted the overlay (`Connecting...`, `Finding the laptop...`, spinner shown, Retry hidden) and the code was rejected again. A direct session showed `Finding the laptop...` then `Handshaking with the laptop...`, then the overlay closed and the screen showed the `Direct` chip, the `Connected` pill and the stats line (42.4 fps, 1801 kbps, ping 5.42 ms, input rtt 154.32 ms). A relay session through the test relay showed the same two phases, then the overlay closed, the `Relay` chip and the `Connected` pill appeared, and the stats line showed 0.6 fps, 57 kbps and ping 43.95 ms; the host log showed `path: relay`. In the direct session the Mi A1 screen showed the `Modifiers` group (Ctrl, Alt, Shift, Win) and the `F1-F12` group (F1 to F12) in the key row, the `Type text` field with the `Send` button, and the bottom button row. |

| Phone session controls and QR scan on a real phone (POCO M2 Pro) | Debug APK built from `main` (`17c36c3`), version 0.8.0, on the POCO M2 Pro (Android 12, MIUI 14) on the same Wi-Fi as the laptop, with the live host on UDP 47800. A pairing QR at the normal size (not fullscreen) was shown on the laptop screen. Checks: two-finger scroll on a long test page, QR scan from the **Scan QR code** screen, torch on and off, pinch zoom in the session, and the key buttons. | **Pass, 2026-12-31.** Two-finger drag scrolled the test page on the laptop (host log: `wheel` 276). The QR scan read the normal-size QR on the laptop screen and the scanner closed in about 1 s; the app then connected to the host (`client connected` from the phone Wi-Fi address). Torch on lit the phone flash, and torch off turned it off. Pinch zoom zoomed the session view. The key buttons (Esc, Tab, Enter, F1) sent keys that reached the host (`keys` 8). |
| Android audio playback on a real phone (#137) | Debug APK built from this branch on the Xiaomi Mi A1 (Android 13) on the same Wi-Fi as the Windows 11 laptop. Test host on UDP 47862 (`--no-window`), audio capture of the laptop loopback with a 440 Hz tone playing, and a small window that kept changing so the screen was not still. In the session Security panel the sound switch was set to `Sound: On`. | **Pass with notes, 2026-12-31.** Host log: `audio on (64 kbps)`, stats `audio_active: true` and `audio_frames_sent` growing. Phone logcat: `AudioPlayer: audio player started`, then `AudioTrack: stop(71): called with 75528 frames delivered` (one run; 56328 frames in another run, 225312 PCM bytes), with no ACodec or Opus errors. `dumpsys media.audio_flinger` showed the app AudioTrack at 48000 Hz, 2 ch, `STREAM_MUSIC`, on the speaker (`AUDIO_DEVICE_OUT_SPEAKER`), low-latency playback, no underruns. The mute key (`input keyevent 164`) changed `STREAM_MUSIC` mute false/true/false and stream volume 12/0/12 while the host kept sending. Each session ended after a few seconds because the test host video rate fell to about 1 fps and the phone video watchdog closed the session; the player then stopped as expected (`AudioPlayer` stopped, `AudioTrack` stopped). Two bugs found and fixed: `OMX.google.opus.decoder` failed to configure (`ACodec ERROR(0x80001001)`) without codec config, and with only `csd-0` it took input frames but sent no PCM output; fixed by `csd-0` OpusHead plus `csd-1` codec delay and `csd-2` seek pre-roll. Not checked: sound heard by ear (checked by logs and AudioTrack frame counters only), audio/video sync within 100 ms (not measured), Bluetooth route (no headset and Bluetooth off on the test phone). On the test laptop `soundcard` 0.4.6 crashed (upstream issue #202, heap corruption in WASAPI loopback); a workaround in the temporary test launcher only was used, not in repo code. |
| Live typing through the phone keyboard on a real phone (PR 2) | Debug APK built from `fix/full-app-test` (with the PR #341 fixes) on the OnePlus CPH2401 (Android 14), on the same Wi-Fi as the laptop. Test host on UDP 47831 with `--capture synthetic --injector recording`, and a test wrapper that logged each input event. In a live session the `Keys` strip was tapped, then keys were tapped on the phone keyboard. | **Pass, 2027-01-02.** The `Keys` strip opened the phone keyboard (no crash; `mInputShown=true`). Tapping `h e l l o` sent five `EV_TEXT` inputs with text `h`, `e`, `l`, `l`, `o`, and space sent `EV_TEXT` ` `. Backspace sent `EV_KEY` keysym 65288 (BackSpace) down and up. Enter sent `EV_KEY` keysym 65293 (Return) down and up. The Back key closed the keyboard and the session stayed open. No app errors in logcat. Not checked: symbols, a non-Latin layout, composing text, PiP. |
| Display Resolution and Scale on a real phone (#259) | Same phone, host and session as the live typing row. Panel `Display` page scrolled to `Resolution` and `Scale`. | **Pass, 2027-01-02.** At the start `720p` was lit (host capture 1280x720). Tapping `1080p` gave host log `capture size set: 1920x1080` and the phone lit `1080p`. Tapping `720p` gave `capture size set: 1280x720` and lit `720p`. Tapping `Native` gave `capture size set: 1280x720`; the synthetic capture native size is 1280x720, so `720p` stayed lit. Scale: 100% (label dim, `−` and `+` bright), `+` gave 125% then 156%, `−` gave 125% then 100%, `−` gave 80% with `−` dim; another `−` tap did nothing. Tapping the 80% label reset to 100% and dimmed the label. Found and fixed: after the label reset the `−` and label states stayed from the old zoom (`−` stayed dim at 100% and the label stayed bright). `updateActionStates()` now runs after the reset; checked on the phone after a new build: at 100% after reset `−` is bright and the label is dim, and `+` then gives 125%. |
| Capture size switch on the real host screen (#259) | Test laptop (Windows 11), host with the real screen capture (DXGI, 1920x1080) and a repo phone client (`PhoneClient`, no video decode) on the same machine. Size buttons on the phone were not used for this row; the client sent the same capture size requests. | **Pass, 2027-01-02.** Before the fix: request `1280x720` gave host log `capture size set: 1280x720` then `capture error: CaptureLost("DXGI grab failed: RuntimeError('DXCamera has been released and cannot be reused...')")`, and the host process exited with code 127 while it tried to restart the capture. Cause: a size switch opened a second DXGI camera on the same output and closed the shared one. After the fix (`_base_capture` is kept open and only wrapped): `1280x720`, `1920x1080`, `1280x720`, `1920x1080`, `Native` (0, 0) and `1920x1080` each gave `capture size set` with the matching size and the host stayed up (`EXIT=0`). `pytest tests/test_monitor.py`: 20 passed. Not checked: the size buttons on the phone against the real host (the phone dropped off adb before the new APK install). |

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



1. **Real Android phone**: covered on test devices (OnePlus CPH2401 Android 14, Xiaomi Mi A1 Android 13, and Android 12 / MIUI 14, Wi-Fi). HEVC playback and one lost fragment rebuilt by FEC ran on the OnePlus phone (see the rigs table above). Still open: the sleep magic packet check (see the wake checklist above), and other vendors' decoders are unknown. The QR scan screen and the clipboard Paste / Get clip buttons ran on a real phone (see the rigs table above).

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



## QR scan torch and square window manual checklist (issue #119)

Run on a real Android phone with the debug APK. Record the date, phone and what you saw.

| Check | How | Result |
|---|---|---|
| Square window shown | Open the QR scan screen. Expect a dimmed preview with a centered square window and a white border. | **Pass, 2026-12-30.** POCO M2 Pro (Android 12, MIUI), debug APK. Screenshot shows the dimmed preview, the centered square window and the white border. |
| QR inside the square scans | Show a host pairing QR on the laptop screen. Put the QR inside the square. Expect the scan to fill the fields and connect. | **Pass, 2026-12-30.** POCO M2 Pro (Android 12, MIUI), debug APK. Torch off, 1080 px pairing QR on the laptop screen, about 20 cm away. Camera log: 1280x720 frame, the first frame decoded the 87-character pairing text. The fields were filled and the session opened (the phone showed the laptop desktop). A smaller 720 px QR did not scan; the bigger QR did. |
| QR outside the square | Put the QR near the screen edge, outside the square. Expect the scan to still work (the square is a guide, not a crop). | **Pass, 2026-12-31.** POCO M2 Pro (Android 12, MIUI), debug APK. A QR placed near the screen edge, outside the centered square, still scanned and filled the fields. |
| Torch on and off | Tap **Torch on** in a dark room. Expect the flash to light up and the button to read **Torch off**. Tap **Torch off**. Expect the flash to go off. | **Pass, 2026-12-30.** POCO M2 Pro (Android 12, MIUI), debug APK. Torch turns on and off and the button label changes. The torch is set with `FLASH_MODE_TORCH` in the preview request; `setTorchMode` failed with `CAMERA_IN_USE` while the app camera was open, so it is only a fallback. |
| Torch off on pause | Turn the torch on, then press Home or switch apps. Expect the flashlight to go off. | **Pass, 2026-12-31.** POCO M2 Pro (Android 12, MIUI), debug APK. The flashlight went off when pressing Home or switching apps. |
| Torch off on scan success | Turn the torch on, then scan a valid QR. Expect the flash to go off before the screen closes. | **Pass, 2026-12-31.** POCO M2 Pro (Android 12, MIUI), debug APK. The flash went off before the scan screen closed. |
| Phone without flash | Open the screen on a phone or emulator with no back flash. Expect the torch button to be disabled and to read **No flash**. | **Pass, 2026-12-31.** Tested on an emulator with no back flash. The torch button was disabled and read **No flash**. |

Note: with the torch on, the scan does not read a QR on a bright laptop screen. The torch light reflects off the screen back into the lens and washes out the QR. Tilt the phone about 15-20 degrees, or turn the torch off for a bright screen. The torch is mainly for a printed QR in a dark room. Tested with the torch on and the QR on the laptop screen: scan failed. With the torch off, the scan passed.

## Lock on leave manual check (issue #258)

| Check | How | Result |
|---|---|---|
| Lock on leave from the app | POCO M2 Pro (Android 12, MIUI 14) on the same Wi-Fi as the test laptop. Debug APK from this branch, `Lock on leave` on. Test host on UDP 47899 with synthetic capture and `lock_on_disconnect=True`. Open `MainActivity`, connect from the saved laptop card, wait for live video, then press Back to leave the session. | **Pass, 2026-12-31.** The app opened a live session and showed the test pattern. Pressing Back left the session and the host received `T_POWER` (`rx type=0x26`). Host log: `client connected ...`, `quality set: 60 fps, 4000 kbps`, `[host] power action 1: status 0`. In this test the call to `LockWorkStation` was replaced by a log line, so the laptop did not lock; status 0 is the same value a real lock returns. The same run found and fixed two blockers: the lock packet was sent on the main thread (`NetworkOnMainThreadException`), and a stale reconnect retry cancelled the live session right after connect. |

## File transfer manual check (issue #138)

Run on a real Android phone with the debug APK. Record the date, phone and what you saw.

Setup: start the host with `--file-transfer` and a live window (or `--no-window` for the phone side only). The laptop saves files in `Downloads/RemoteControl` by default; use `--files-dir <path>` to pick another folder. Put a 10 MB file on the phone.

| Check | How | Result |
|---|---|---|
| Sheet opens | Connect the phone and open a live session. Open the session panel, go to the Tools page and tap **Files**. Expect a bottom sheet titled **Files** with one **Send file** row. | |
| Send starts | Tap **Send file** and pick the 10 MB file in the system picker. Expect a transfer row with the file name, a progress bar, size, percent, speed and time left. Expect **Cancel** on the row while it runs. | |
| Laptop progress row | Watch the laptop window Session page during the send. Expect a **File from phone** card with the name, a percent chip, a progress bar, a size line (`x of y`) and a **Cancel** button. | |
| Percent moves | Let the send run. Expect the percent to go up on the phone row and on the laptop card. | |
| Video stays usable | During the send, tap and drag on the laptop desktop from the phone. Expect the cursor to move and the video to keep playing. | |
| File saved | After the send ends, check the save folder. Expect the file with the same size and the same SHA-256 as the file on the phone. Expect the laptop card to hide and the phone row to show done. | |
| Cancel on the laptop | Start a new 10 MB send. Tap **Cancel** on the laptop **File from phone** card while it runs. Expect the send to stop. Expect the phone row to show cancelled, no file in the save folder and no `.part` file left. | |
| Cancel on the phone | Start a new send. Tap **Cancel** on the phone row. Expect the send to stop. Expect the laptop card to hide and no `.part` file left in the save folder. | |
| Retry | After a cancel or a failed send, tap **Retry** on the phone row. Expect the same file to send again. | |
| Host without the flag | Start the host without `--file-transfer`. Connect again and open **Files**, then tap **Send file**. Expect a note: **The laptop does not accept files**. | |

## External devices manual check (issue #263)

Run on a real Android phone with the debug APK. Use a USB keyboard, a mouse and a gamepad (USB or Bluetooth; pair Bluetooth devices before the session). Open a text editor on the laptop to see what arrives. Record the date, phone, devices and what you saw.

| Check | How | Result |
|---|---|---|
| Device rows show | Connect the keyboard, mouse and gamepad to the phone. Start a live session and open the panel Input page. Expect a device card with a **Gamepad**, **Keyboard** and **Mouse** row, each with the device name, and a **Microphone** row that shows `None`. | |
| Missing devices stay out | Disconnect the keyboard. Expect the **Keyboard** row to go while the session stays live. Connect it again. Expect the row to come back. | |
| Keyboard keys | Put the cursor in the laptop text editor. Type letters, digits and punctuation on the external keyboard. Expect the same text on the laptop. | |
| Keyboard special keys | Press Enter, Esc, Tab, Bksp, the arrows and F1 on the external keyboard. Expect the laptop to act on each key. | |
| Shift key | Type one capital letter with Shift. Expect the capital letter on the laptop. | |
| Text field stays local | Tap the session text field on the phone and type on the external keyboard. Expect the text to go in the phone field only, not on the laptop. | |
| Mouse move and buttons | Move the external mouse. Expect the laptop cursor to move. Click left, right and middle. Expect the matching click on the laptop. | |
| Mouse wheel | Turn the mouse wheel in a long page on the laptop. Expect the page to scroll up and down. | |
| Gamepad keys | Press each gamepad button. Expect: A = Enter, B = Esc, C = Bksp, X = Space, Y = Tab, L1 = Left arrow, R1 = Right arrow, Start = Enter, and the DPAD sends the four arrows. | |

## Arrow cursor manual check (#262, D3)

Run on a real Android phone with the debug APK. Record the date, phone and what you saw.

| Check | How | Result |
|---|---|---|
| Arrow shows | Connect the phone and open a live session. Open the panel Input page and turn **Virtual mouse** on. Expect a white arrow with a dark edge on the video. Expect the line above the switch to read `Touch mode: Virtual mouse`. | |
| Arrow size | Look at the arrow on the video. Expect it to be about 24 dp, about 4 mm on a 160 dpi screen, at the pad's left corner with an 8 dp gap. It must be easy to see and must not cover the laptop cursor target. | |
| Tip position | Put the arrow on a laptop button. Expect the arrow tip (near the top-left corner of the arrow) to sit on the button, not the arrow middle. | |
| Local echo | In Virtual mouse mode, move one finger on the video. Expect the arrow to move at once, before the laptop cursor echo arrives. | |
| Direct touch | Turn **Virtual mouse** off. Move one finger on the video. Expect the arrow to follow the laptop cursor echo. Expect the arrow to hide when the laptop cursor is not visible. | |
| Edges | Move the pointer to each corner of the video. Expect the arrow to stay inside the video rect. | |
| Zoom and pan | Zoom in on the video and move the pointer. Expect the arrow to stay on the same laptop pixel. | |
| Edge pan (D8) | Turn **Virtual mouse** on and drag the pad body to the right edge, then to the far bottom, at 100% and again above 100%. Expect the view to slide until the laptop right edge and the bottom sit at the pad tip area, with black beyond the laptop edge. Expect the laptop edge to stop at the same place at every zoom. | |

## Right strip manual check (PR 1)

Run on a real Android phone with the debug APK. Record the date, phone and what you saw.

| Check | How | Result |
|---|---|---|
| Strip shows | Connect the phone and open a live session. Expect one dark strip on the right edge with five controls: `Panel`, `Keys`, mouse circle, `Desktop`, `Windows`. Expect the strip to stay on screen when the top bar hides. | |
| Small landscape | Turn the phone to landscape on the smallest screen you have. Expect all five strip controls on screen, and the video still full width behind the strip. | |
| Panel | Tap `Panel`. Expect the panel sheet with four tabs: Display, Input, Tools, Shortcuts. Expect no Security tab and no Keyboard tab. | |
| Keys | Tap `Keys` on the strip. Expect the panel on the Shortcuts page with modifiers, F1-F24, media keys, Esc, Tab, Bksp, Enter, Space and Copy info. Tap Ctrl, then a letter key. Expect Ctrl+letter on the laptop. | |
| Desktop | Tap `Desktop`. Expect the laptop desktop to show (Win+D). | |
| Windows | Tap `Windows`. Expect Task View on the laptop (Win+Tab). | |
| Moved controls | On the Tools page tap `Get clip`, `Files`, `Power`, `Rotate code` and the `Priv:on`, `Mute host`, `Lock on leave` buttons. Expect each to work as before. On Display tap zoom -, zoom +, percent, full screen and a quality preset. Expect each to work as before. | |
| No bottom bar | Expect no bottom bar, no key row and no text field on the session screen. Expect a double tap on the black strip to do nothing. | |
| Swipe reveal | Tap the video to hide the top bar. Swipe up from the bottom edge. Expect the top bar and the stats line to come back. | |
| PiP | Go to the home screen (small window). Expect the strip to hide. Come back. Expect the strip to show again. | |

## Floating mouse manual check (PR 3)

Run on a real Android phone with the debug APK and a Windows laptop connected.
Record the date, phone and what you saw.

| Check | How | Result |
|---|---|---|
| Circle toggle | Tap the mouse circle on the right strip. Expect the pad to appear with the arrow at its left corner and the Input switch `Virtual mouse` to turn on. Tap the circle again. Expect the pad and the arrow to go. | |
| Switch sync | Turn `Virtual mouse` on from the Input page. Expect the same pad and a bright circle. Turn it off. Expect both to go. | |
| Look | Expect a 24 dp white arrow with a dark edge at the pad's left corner with an 8 dp gap, and the white pad (96 x 120 dp) with the left, wheel and right keys in the top half and the body below. | |
| Left click | Tap the left key. Expect a left click at the pointer and the left key blue while pressed. | |
| Right click | Tap the right key. Expect a right click menu on the laptop and the right key blue while pressed. | |
| Middle click | Tap the wheel strip in the top centre of the pad. Expect a middle click at the pointer and the wheel strip blue while pressed. | |
| Drag | Press and hold the left key, slide the finger, then release. Expect a selection or a window drag on the laptop. Expect the pad and the laptop pointer to move by the same distance as the finger (gain 1). A drag must not send extra clicks. | |
| Body drag | Drag the lower half of the pad. Expect the pointer to move with the finger and the pad to stay under it. | |
| Smooth scroll | Drag up and down on the wheel strip. Expect the page to scroll in small, smooth steps and no middle click. | |
| Edge pan | Drag the body to the right edge of the laptop screen and keep pushing, then to the far bottom. Expect the view to slide until the laptop edge sits at the pad tip area, with black beyond it. Drag back: expect the view to slide back first. | |
| Small screen | Try on a small screen. Expect the pad (96 x 120 dp) to be large enough to drag the body without hitting a key. | |

## Live typing manual check (PR 2)

Run on a real Android phone with the debug APK and Notepad open on the laptop.
Record the date, phone and what you saw.

| Check | How | Result |
|---|---|---|
| Keyboard opens | Tap `Keyboard` on the right strip. Expect the phone keyboard at once and no panel page. Tap it again. Expect the keyboard to close. | |
| Live typing | Type `Hello world` in Notepad. Expect each word to arrive when you tap space or a suggestion, not before. | |
| Backspace | Tap Backspace once. Expect one letter to go on the laptop. Hold it. Expect the laptop text to go back. | |
| Enter | Tap Enter. Expect a new line in Notepad. | |
| Symbols | Type `@ # $ % ^ & * ( ) _ + { } [ ] \\ \| : ; " ' < > ? / ~` and `é ü ñ`. Expect every symbol and letter on the laptop. | |
| Non-Latin | If your keyboard has a non-Latin layout, type a word in it. Expect the same text on the laptop. | |
| Composing text | Start a word in a composing keyboard (pinyin or a suggestion strip). Expect nothing on the laptop until you pick or commit the word. | |
| Panel and PiP | Open the panel while typing. Expect the keyboard to close. Type again, then go to PiP. Expect the keyboard to close. | |
| Back key | While typing, press Back once. Expect the keyboard to close and the session to stay. | |
| Touch closes keyboard (#184) | While typing, tap the desktop video area. Expect the keyboard to close at once and the tap to click at the point you touched. | |
| Reopen after touch (#184) | After the keyboard closes, tap `Keyboard` on the right strip. Expect the keyboard again. | |

## Link quality indicator manual check (#200)

Run on a real Android phone with the debug APK and a laptop connected.

| Check | How | Result |
|---|---|---|
| Good link | On a normal Wi-Fi link, look at the top bar. Expect a chip with a filled circle and the word `Good` in the ok color. | |
| Fair or Poor link | Add delay or loss to the network (netem, or a busy Wi-Fi). Expect the chip to change to `Fair` or `Poor` with its own shape and color. | |
| Not color alone | Read the chip with the color turned off (or a color filter). Expect the word and the shape to still show the level. | |
| Hidden with controls | Wait for the controls to hide. Expect the chip to hide with the top bar. Tap the video. Expect it back. | |
| Not while connecting | Open a session and watch the connecting overlay. Expect no chip until the session is connected. | |

## Disabled actions manual check (#193)

Run on a real Android phone with the debug APK. Record the date, phone and what
you saw.

| Check | How | Result |
|---|---|---|
| Before connect | Open the panel and the Tools page while the session is still connecting. Expect Paste, Get clip, Rotate code, Power, Report, Files and Mute host to be dim and to take no tap. | |
| Quality before connect | On the Display page before connect. Expect the Quality, FPS and resolution buttons dim and to take no tap. | |
| After connect | When the session is connected. Expect all those buttons bright and working again. | |
| After disconnect | Stop the host agent while connected. Expect the buttons to dim again. | |
| Zoom out limit | Tap Zoom out until the label shows `80%`. Expect Zoom out to dim and take no tap; Zoom in still works. | |
| Zoom in limit | Tap Zoom in until the label shows `400%`. Expect Zoom in to dim and take no tap; Zoom out still works. | |
| Zoom reset | At 100% with no pan, expect the zoom label dim and take no tap. Zoom or pan, then expect it bright and a tap back to 100%. | |
| Rotation | Turn the phone while zoomed past 100%. Expect the same enabled and dimmed states after rotation. | |
| TalkBack | Turn TalkBack on and focus Paste before connect. Expect the reason `(connect first)` to be read. | |

## HEVC fallback manual check (PR 4)

Run on a real Android phone with the debug APK and a Windows laptop connected.
Record the date, phone and what you saw.

| Check | How | Result |
|---|---|---|
| HEVC start | Connect to a laptop that uses HEVC. Expect the session to start and video to move. | |
| Fallback | Use a phone with weak HEVC support, or force HEVC on the laptop, and connect. Expect video to come back as H.264 within about 3 s after the first keyframe. Check the host log for `codec switch to h264 for this phone`. | |
| Old host | Connect to an old host without the `0x20` flag. Expect the phone to keep H.264 or HEVC as before and no error. | |
| Next connection | Reconnect to the same laptop. Expect H.264 from the start, with no HEVC attempt. | |

## Android 15 real phone checklist (#90)

Run on a real Android 15 phone with the debug APK and a Windows laptop. Record
the date, phone, Android build and what you saw. No Android 15 phone has run
this yet; the table is empty on purpose.

| Check | How | Result |
|---|---|---|
| Install and start | Install the debug APK on Android 15. Start the app. Expect no crash and the main screen. | |
| Direct session | Connect to the laptop from the main screen. Expect video, touch and keys to work. Expect no foreground-service error in `logcat` (look for `ForegroundServiceStartNotAllowedException` or `RemoteService`). | |
| Session after a wake | Put the app in the background, wake the laptop from the phone, then open the session. Expect the session to start and the service to stay up. | |
| Long session (over 10 min) | Keep a session open for more than 10 minutes with the screen changing. Expect video to keep moving and no service stop or ANR. Android 15 `dataSync` time limits must not end the session. | |
| Edge-to-edge (#175) | Look at the main screen, QR scan screen and session screen. Expect no content under the status bar, navigation bar or camera cutout. Expect the video full screen and the top bar, right strip, sheets and stats line clear of the bars. | |
| Keyboard closes on touch (#184) | While typing, tap the desktop video area. Expect the keyboard to close at once and the tap to click at the point touched. Tap `Keyboard` on the right strip. Expect the keyboard again. | |
| Link quality chip (#200) | Look at the top bar on a normal link. Expect a `Good` chip with a filled circle. On a bad link expect `Fair` or `Poor` with its own shape. Expect the chip to hide with the top bar. | |
| Disabled actions (#193) | Open the panel and the Tools page before the session connects. Expect Paste, Get clip, Rotate code, Power, Report, Files and Mute host dim and to take no tap. After connect expect them bright and working. | |
| HEVC fallback | Connect to a laptop that uses HEVC. Expect video to start, or to fall back to H.264 within about 3 s with `codec switch to h264 for this phone` in the host log. | |

## Release APK version check (v0.9.0)

Run on a real phone with the release `app-release.apk` from the v0.9.0 release.
Record the date, phone, Android build and what you saw.

| Check | How | Result |
|---|---|---|
| Install release APK | Install `app-release.apk` from the v0.9.0 release. Expect the install to finish and the app to start. | **Pass with notes, 2027-01-02.** Xiaomi Mi A1 (Android 13, SDK 33). The phone had a debug build of 0.8.0 (signed with the Android Debug key), so `adb install -r` failed with `INSTALL_FAILED_UPDATE_INCOMPATIBLE`. After uninstalling the debug build, the release `app-release.apk` (307,437 bytes) installed with no error: `versionName=0.9.0`, `versionCode=10`. The app started and showed the main screen. |
| About version | On the main screen, scroll down and tap **About**. Expect the title **About RemoteControl** and the line **Version 0.9.0**. | **Pass, 2027-01-02.** The About dialog title was **About RemoteControl** and the version line was **Version 0.9.0** (UI dump: `About RemoteControl`, `Version 0.9.0`). |

## Host window empty states and narrow layout manual check (H3, H4)

Run on Windows with `python -m remotecontrol host` (the desktop window). Record
the date, the window size and a screenshot. The layout has not been viewed by
the agent; no screenshot exists yet.

| Check | How | Result |
|---|---|---|
| Healthy host | Start the host with a working capture. Open Status. Expect no Needs attention card. | |
| Host stopped | Stop the host from the window and look at Status before it closes. Expect a row that says the host is stopped and what to do next. | |
| No LAN address | Start the host with `--bind 127.0.0.1 --no-lan-beacon`. Expect a pairing row that says there is no LAN address or the wake helper is off. | |
| Wake helper off | Start the host with `--no-helper`. Expect a pairing row about the wake helper. | |
| Missing capture or encoder | Start the host where capture or encoder setup fails. Expect a settings row that names the missing item. | |
| Host does not answer | Block or kill the host state call. Expect the notice `The host did not answer. The window tries again every second.` | |
| 1280 px wide | Set the window to 1280 px wide. Expect two columns and the full QR size. Take a screenshot. | |
| 1000 px wide | Set the window to the 1000 px minimum width. Expect Session and Settings to keep two columns, the QR at 160 px, and no horizontal scroll or overlap. Take a screenshot. | |

---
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



- Python: installs `agent/requirements.txt`, runs `pytest`, checks the `docs/TESTING.md` test counts and checks docs links (`scripts/check_doc_links.py`).
- Python (Windows): runs the same `pytest` on `windows-latest`, so the Windows-only code paths (SendInput, clipboard, DXGI) get exercise (#120).

- Android: installs platform 35 and build-tools 35.0.0, then runs

  `./gradlew assembleDebug testDebugUnitTest`.



`.github/workflows/android-release.yml` runs on `v*` tags and by hand. It builds

the signed, minified release APK and attaches it to the GitHub release. It

needs the repository secrets `KEYSTORE_BASE64`, `RC_STORE_PASSWORD` and

`RC_KEY_PASSWORD`.



`.github/workflows/emulator-smoke.yml` runs the Android emulator smoke test on

a schedule (03:17 UTC daily) and by hand, not on every push (#30). It builds

the debug APK, boots an API 30 x86_64 emulator, starts a host on the runner

(`--bind 0.0.0.0 --capture synthetic --injector recording --code smokecode --duration 240`),

fills the connect form through `scripts/android_ui_connect.py`, and passes when

`SessionActivity` opens, the host log shows `client connected`, and the app

logs `first frame rendered`. It uses only the SDK tools and `scripts/android_ui_connect.py`,

no third-party emulator action. The job gives about 45 minutes in total.



Limits: it checks that the app connects and shows a frame, not touch, text or

key input, not a hardware decoder, not audio, and not a real phone. The host

capture is the synthetic pattern, so the frame content is not checked. The job

was first seen green on GitHub Actions on 2027-01-02 (run 53238226915, commit

b00c690): `SessionActivity is in front`, the host logged `client connected`,

and the app logged `RemoteSession: first frame rendered decoder=video/avc

size=640x360`.



The Android emulator rig (`scripts/test_env.sh`) still needs KVM and about 6 GB

of free space, so the full manual rig stays a local job.

