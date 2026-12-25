# Decisions log

Format: ID, decision, status, reason, alternatives.

## D-001 UDP only for video
- **Status:** done
- **Decision:** Video, input and control all use UDP datagrams with our own header, encryption and reassembly. No TCP path in the prototype.
- **Reason:** TCP resends lost data and holds newer frames behind old ones. The plan cites Parsec building BUD on UDP for this reason.
- **Alternatives:** WebRTC (heavy SDK, overkill for one-to-one and adds its own jitter buffer), QUIC (still ordered streams if not configured per stream; larger dependency).
- **Cost:** we own fragmentation and loss recovery. Incomplete frames are dropped and a keyframe restores the picture.

## D-002 No queues: drop, do not wait
- **Status:** done
- **Decision:** No host-side frame queue, no client-side frame queue, no jitter buffer. The reassembler drops incomplete and old frames. Moonlight-style "render at once" behavior.
- **Reason:** Measured evidence in the plan: NVENC 3-frame async depth added up to ~50 ms at 60 fps; WebRTC's playout wait added ~90 ms median. Both are pure waiting, not work.
- **Cost:** on a jittery link the picture can step. The plan's answer is adaptive bitrate later, not buffering.

## D-003 Long GOP, keyframe only on request
- **Status:** done
- **Decision:** No periodic keyframes. `g = 10 * fps`, `keyint_min = g`, `sc_threshold = 0`. IDR on session start and on `KEYFRAME_REQ`.
- **Reason:** a full keyframe is a multi-frame-size burst that spikes the network queue. RustDesk issue 17271 shows how large bursts cause multi-second freezes.
- **Cost:** after a loss, a keyframe costs one round trip before the image is clean. The client requests it immediately on a gap.

## D-004 Pairing crypto (updated by D-015)
- **Status:** **hardened** — 128-bit token by default, PBKDF2 600k. Still no forward secrecy / PAKE.
- **Decision:** Pairing token + host id -> PBKDF2-SHA256 (600k) -> HKDF per direction -> ChaCha20-Poly1305. The host generates a 128-bit random token (26 base32 chars) per run; `--code` with a short custom code is for tests only.
- **Reason:** no extra dependency, works in both Python and Android JCE, gives real encryption and authentication on every datagram.
- **Weakness left:** the token is static for the run (no forward secrecy; a recorded session can be decrypted if the token leaks later). 6-digit `--code` is still guessable offline. The token is not paired once / does not expire while the host runs.
- **Next:** QR code carrying the token, SPAKE2/OPAQUE PAKE, ephemeral X25519 in the handshake for forward secrecy, token expiry, single pair.

## D-005 CBR bitrate cap at start; adaptive bitrate later
- **Status:** partial
- **Decision:** Encoder runs CBR at the configured bitrate (`--bitrate`, default 4 Mbps). No runtime adaptation yet.
- **Reason:** uncapped encoders cause bursts and freezes (RustDesk 17271). A fixed cap is the smallest safe step.
- **Next:** measure client-reported loss/queue delay and step bitrate down/up (Moonlight/Parsec style). Keep resolution for text readability before dropping frames.

## D-006 Recovery: keyframe request on gap or decoder failure
- **Status:** done and tested
- **Decision:** Phone tracks the last completed `frame_id`. On a gap it asks for a keyframe (one request per 100 ms). On missing input buffer or decoder exception it recreates the decoder and asks again.
- **Evidence:** `tests/test_e2e.py::test_loss_recovery_requests_keyframe` drops a fragment from one frame via a UDP proxy and asserts: proxy dropped > 0, gap detected, keyframe requested, host sent >= 2 keyframes, stream continued with >= 40 frames.

## D-007 Android decode path
- **Status:** runs on the Android 11 emulator (software `goldfish` decoder, 640x360@15 fps, video visible in SurfaceView); **not run on a real phone**
- **Decision:** `MediaCodec` AVC decoder fed complete Annex-B access units (AUD present thanks to x264), configured with `KEY_LOW_LATENCY=1` on API 30+ (fallback if configure throws), runtime low-latency parameter best effort, `releaseOutputBuffer(index, true)`, output `Surface` from a `SurfaceView` (not `TextureView`), `keepScreenOn`.
- **Reason:** Android docs and Moonlight code show SurfaceView avoids a copy, and immediate release avoids decoder back-pressure. Research notes in `docs/RESEARCH.md`.
- **Not done:** per-device vendor tuning (Qualcomm/MediaTek keys), playback rate/priority fallbacks, choosing a specific decoder that advertises `FEATURE_LowLatency`.

## D-008 Input path separate from video
- **Status:** done (Python), runs on the Android 11 emulator (touch/text/key input reaches the host). Duplicate resends occur when the RTT is above the 30 ms timer (seen on the emulator and at 45 ms RTT); the host dedupes by seq.
- **Decision:** Input is its own packet type with its own input sequence and its own worker thread. Host acks every input seq; phone resends every 30 ms, max 6 attempts. Host dedupes with a 256-wide window. Host echoes cursor position as `CURSOR` packets.
- **Reason:** input must not wait behind a video frame; Microsoft and SPICE evidence in the plan.
- **Not done:** phone-side local cursor drawing/prediction, which hides one round trip. Currently the cursor appears only when the video shows it (plus a stats-only echo count on Android).

## D-009 Android UI without AndroidX
- **Status:** done (builds)
- **Decision:** Plain `Activity`, XML layouts, framework widgets, no AndroidX/Compose, no third-party dependencies. minSdk 28 (needed for `ChaCha20-Poly1305` in JCE and modern devices), target 35.
- **Reason:** keeps the build small and fast, fewer moving parts, and the sandbox toolchain can build it offline of Google's Maven BOMs. Compose would add a large compiler plugin and dependency set for a prototype screen with one surface and a few buttons.
- **Trade-off:** less modern UI tooling. Acceptable for a prototype; can move to Compose later.

## D-010 Foreground service type `connectedDevice`
- **Status:** starts and runs on the Android 11 emulator (`isForeground=true`); Android 14/15 rules not checked
- **Decision:** `SessionKeepAliveService` with `foregroundServiceType="connectedDevice"`, permissions `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_CONNECTED_DEVICE`, `CHANGE_WIFI_STATE`, `POST_NOTIFICATIONS`.
- **Reason:** Android docs: `dataSync` is time-limited on Android 15 (6 h / 24 h); `connectedDevice` fits a session with a device and needs a qualifying prerequisite like `CHANGE_WIFI_STATE`.
- **Not done:** the decoder still lives in the Activity. Moving the session fully into the service needs surface handoff and is a next step.

## D-011 Prototype language split: Python agent, Kotlin app
- **Status:** done
- **Decision:** The agent and reference client are Python (runs and is tested here). The phone app is Kotlin and must reimplement the protocol.
- **Reason:** the sandbox has Python and Node, no Go compiler, no Android SDK preinstalled. Python with PyAV gives real H.264 encode/decode with low latency without a GPU.
- **Risk:** two implementations of the same protocol can drift. Mitigation: `docs/PROTOCOL.md` has a compatibility checklist; a JVM crypto parity test is a required next step.

## D-013 Cross-device clock conversion: subtract the offset
- **Status:** fixed and tested (11 JVM tests) after the emulator test found it
- **Decision:** `clockOffsetNs = hostNowNs + rttNs/2 - recvNs` is the **host clock minus client clock**. To convert a host capture stamp into client time, subtract it: `hostNsToClientNs(hostNs, offset) = hostNs - offset`. The Android e2e stat is `t1 - hostNsToClientNs(frame.captureNs, clockOffsetNs)`.
- **Reason:** the first emulator run showed `e2e p50 = -5984882.11 ms` while video was fine. The old code added the offset (`t1 - (capture + offset)`), which is wrong by `2 * offset` (about 3000 s between host and guest boot times). The fix is a one-line formula plus a pure helper with a unit test.
- **Lesson:** the Python client never crossed clocks (same machine), so only the emulator run could expose this.

## D-014 Keyframe only after a persistent decode stall
- **Status:** done; verified on the emulator
- **Decision:** in `RemoteSession.onFrame`, an empty decoder drain (`rendered == false`) no longer asks for a keyframe at once. The client asks only after **500 ms with no rendered frame**, or immediately on a `frame_id` gap or a decoder error. The request is still throttled to one per 100 ms.
- **Reason:** hardware decoders commonly emit a frame one submit late, so an empty drain is normal. The old rule asked for an IDR whenever the drain was empty, which flooded the host with keyframes during a stall (observed on the emulator: `kf 96/99` during keyboard animation, 100 keyframes in 1037 frames) and made the stall worse. A gap or a real error still recovers at once. A frame-count threshold was tried first and still fired about twice a second on the emulator's decoder at 15 fps; a time threshold does not depend on the frame rate.
- **Trade-off:** a silent decoder stall shorter than 500 ms is not repaired until the next gap or error. A lost frame is still repaired at once by gap detection.

## D-012 Relay scope: rendezvous + forwarding only
- **Status:** done and tested
- **Decision:** Relay stores rooms by code, exchanges each side's public address, and forwards non-JSON datagrams between paired peers. No hole punching.
- **Reason:** gives a working fallback and the pair addresses needed for a future direct path, without NAT-dependent code that cannot be tested here.
- **Next:** host and client send punches to each other's public addresses; if the path works, stop using the relay.

## D-015 Security hardening for the real-phone build (0.3.0)
- **Status:** done and tested on the real phone
- **Decision:** (1) Host creates a 128-bit pairing token per run (26 lowercase base32 chars); `--code` is dev/test only. (2) PBKDF2-SHA256 600,000 rounds in Python and Kotlin; vectors regenerated. (3) Host rate-limits failed HELLO opens: 10 failures from one IP in 60 s block that IP for 60 s. (4) Android: `FLAG_SECURE` on MainActivity and SessionActivity, backup off, cleartext traffic off, autofill off for secrets, code/host id excluded from saved instance state. (5) Host stats expose `inputs_detail` counters for verification.
- **Reason:** the 6-digit code was the main weakness: an attacker seeing one HELLO could brute force 1M codes offline. A 128-bit token makes offline guessing infeasible. Screen protection keeps the pairing token and the remote desktop out of screenshots and the recents preview. The IP block slows online guessing only; it is not the main defence.
- **Limits:** no forward secrecy (key is derived from the static token + host id), no PAKE/QR, token does not expire while the host runs (restart to rotate), relay control messages stay unauthenticated (payloads are still end-to-end encrypted).

## D-016 Landscape direct-touch input
- **Status:** done and tested on the real phone
- **Decision:** Session is `sensorLandscape`, immersive full screen. The SurfaceView is sized to the video aspect ratio inside a container above a one-row control bar, so touch coordinates map linearly to the laptop screen. Touch model: ACTION_DOWN moves the pointer; move past the system touch slop = left-button drag (`left_down` at the down point, moves, `left_up` at the up point); tap on release = left click at the down point; hold >= 500 ms = right click; two fingers = wheel steps per 24 px. The stats overlay is a `PassThroughTextView` (dispatch/onTouch return false) so it never swallows touches.
- **Reason:** user asked for direct interaction: click anywhere on the phone and the laptop reacts at that point. Tested mapping: phone (600,350) -> desktop (268,404), (600,140) over overlay -> (268,162), long press -> right click at (960,540), drag -> left down at (480,324) and left up at (1440,756).
- **Trade-off:** a tap starts with a mouse move and clicks on release (so a scroll or drag does not leave a stray click). Two-finger scroll cannot be injected with adb on this phone; it was exercised by real fingers (host wheel count 4).

## D-017 Centred video with overlay controls; zoom and pan (0.4.0)
- **Status:** done and tested on the real phone (buttons and mapping); pinch/pan need a finger check
- **Decision:** The video container fills the whole screen and the control bar is a thin overlay at the bottom, so the 16:9 video is centred on the display (240 px black bar each side at 100%). Zoom 100%..400%: `−`/`+` buttons step by 1.25x around the screen centre, the percentage label resets to 100%, and a two-finger pinch zooms around the pinch point. The SurfaceView is resized and offset in the container; MediaCodec keeps its 1920x1080 buffers and the compositor scales the layer. Touch mapping uses the view's own size, so taps stay exact at any zoom/pan. Two fingers scroll the wheel at 100% and pan the zoomed view once zoom > 1.01. A two-finger move only counts as pinch after a 15% change in finger distance, so a normal two-finger scroll does not zoom by accident.
- **Reason:** user asked for the screen in the centre and zoom in/out. Overlay controls keep the video centred and use the full display height.
- **Trade-off:** the bottom bar covers the lowest ~144 px of the video until the user pans or zooms; while zoomed, two-finger drag pans instead of scrolling the laptop page (zoom back to 100% to scroll).

## D-018 Saved pairing, rotation, and Windows auto-start (0.5.0)
- **Status:** done; host side tested, Android side built (phone check pending)
- **Decision:** The host keeps one 8-byte host id and one 128-bit pairing code in `%LOCALAPPDATA%\RemoteControl\pairing.json` (private to the user; `RC_PAIRING_FILE` overrides the path; POSIX mode 0600) and reuses them on every start. `host --code ...` still bypasses the file for tests and benchmarks. `pairing --rotate` writes a new code and keeps the host id; the running host polls the file once per second, applies a changed code (new PBKDF2 master key, current session dropped), so no restart is needed. In saved-pairing mode the host does not stop when the phone closes the session; `stop_on_close` stays true only for `--code` runs. Because the close datagram can be lost, saved-pairing runs also drop a session that sends nothing for 8 s (the phone pings every 0.5 s, so a watching phone never trips it); `idle_timeout` is 0 for `--code` runs. Windows login start: Startup folder VBS calls `scripts/host_hidden.vbs`, which runs `scripts/start_host.cmd` hidden and appends to `%LOCALAPPDATA%\RemoteControl\host.log`. The Android app saves address, port, code and host id after Connect, encrypted with a non-exportable Android Keystore AES-256-GCM key (pairing prefs blob; `allowBackup=false`).
- **Reason:** the code and host id were printed only in the laptop terminal and replaced on every restart. Off-LAN use (Tailscale) is useless if the phone cannot learn a new code while away.
- **Trade-off:** the pairing code is now a long-lived secret, not a one-time value (this replaces the "shown once" part of D-015).

## D-019 Always-ready host and quality presets (0.6.0)
- **Status:** host and Android done; phone checks passed on a test device (auto-connect, quality button, auto-reconnect, rejected code)
- **Decision:**
  - Keep awake: `cmd_host` calls `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` on Windows until exit (`--no-keep-awake` opts out).
  - Single instance: `acquire_instance_lock()` holds an OS file lock on `host.lock`; a second saved-pairing host exits with code 3. The launcher rotates `host.log` past 5 MB.
  - Encoder: `--encoder auto` (CLI default) opens each candidate (NVENC, QSV, AMF) and times 6 frames of a desktop-like pattern, then picks the fastest; libx264 is the fallback. The test laptop (Intel UHD 620) measured libx264 faster than QSV through software NV12 upload (17 vs 21 ms), so auto chooses libx264 there. `h264_mf` is excluded from auto because its keyframes did not decode alone in the test. Library default stays `libx264` so tests are deterministic.
  - Quality presets: T_QUALITY (0x16) `<HI` = fps, bits/s. The video thread applies it: fps by skipping capture ticks at the 60 Hz timer, bitrate by rebuilding the encoder at the same size/encoder and forcing a keyframe. Resolution is not changed (the decoder and touch mapping keep the handshake size). Phone presets: Low 20 fps/1.5 Mbps, Med 30/2.5, High 60/4.0 (default High). The fps values divide 60 so the 60 Hz host timer delivers them; 45 fps came out as 30, so it was dropped. The phone queues the T_QUALITY packet for the input thread because Android blocks socket sends on the main thread (`NetworkOnMainThreadException`).
  - Android reconnect: one retry loop owned by `SessionActivity` (no service changes); backoff 1, 2, 4, 8, then 10 s; `ConnectivityManager.registerDefaultNetworkCallback` triggers an immediate retry on a network change; `RemoteSession` raises an error after 3 s without any video packet so a dead path is noticed. Auto-connect runs only on a fresh Activity create with saved details.
  - Rejected pairing: the host answers a HELLO it cannot open with `T_HELLO_REJECT` (0x17), a plaintext header carrying the same session (it cannot be encrypted: the phone's key is wrong). The phone's listener has `onError(message, retryable)`: a reject is not retryable, so `SessionActivity` stops the retry loop, shows the message, and finishes back to the details screen after 1.8 s; no answer (timeout: host down, wrong address, no network) is retryable and uses the reconnect backoff. This keeps a wrong code to one HELLO failure per try (well under the host's 10-failure / 60 s IP lockout) and still lets auto-reconnect survive a host restart. HELLO is re-sent every 1 s during an attempt.
- **Trade-off:** 3 s watchdog means a reconnect can take up to ~6 s (3 s detect + backoff) after a host restart. Resolution cannot be lowered at runtime; Low quality saves bandwidth by fps and bitrate only. `ACCESS_NETWORK_STATE` is a normal permission (no user prompt). Anyone who reads the laptop file or the phone's Keystore-protected prefs can connect until the code is rotated. Rotating the code does not change the host id, so the phone keeps its saved entry and only the code field needs editing; after rotation the old code fails once: the host sends HELLO_REJECT and the phone returns to the details screen (no retry storm, no 60 s IP block); the user edits the code and connects again. HELLO_REJECT is unauthenticated, so a spoofed reject can make the phone show the rejected message; it cannot leak the code or grant access.
