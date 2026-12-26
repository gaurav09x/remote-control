# Architecture

## Parts

```
+---------------------------- LAPTOP (agent) ----------------------------+
| capture thread   : screen -> BGR frame                                  |
| encode (same thread): libx264 now, NVENC/QuickTime/AMF later            |
| video loop       : paced at fps, frame -> fragments -> UDP send         |
| net thread       : recv UDP -> handshake / input / ping / keyframe req  |
| input thread     : apply events to OS, echo cursor position             |
+----------------------------------+--------------------------------------+
                                   | UDP (video, input, control, all AEAD)
+----------------------------------+--------------------------------------+
|                       PHONE (reference client or app)                   |
| receive thread   : recv UDP -> reassemble -> MediaCodec/PyAV -> draw    |
| input thread     : touch/keys -> input packets, ack + resend            |
| stats            : fps, drops, e2e p50, decode p50, ping, input RTT     |
+-------------------------------------------------------------------------+
```

The host is one UDP socket; a single client session at a time. Video and input share the socket but not the code path: input packets are tiny and handled immediately on the net thread, while video frames are heavy and paced.

## Laptop agent (`agent/remotecontrol`)

| Module | Role |
|---|---|
| `crypto.py` | PBKDF2, HKDF, ChaCha20-Poly1305, replay window |
| `protocol.py` | header, secure channel, frame fragmentation and reassembly, wake packet helpers and `WakeChannel` |
| `beacon.py` | LAN beacon format and parser (`RC1 ...`), laptop MAC lookup |
| `wake.py` | wake helper on UDP 47822: auth, time window, nonce cache, rate limit, host start |
| `inputs.py` | input event model, wire encoding, dedupe window |
| `capture.py` | `synthetic`, `mss` (X11/Wayland), `dxgi` (dxcam, untested) |
| `encoder.py` | `H264Encoder` (libx264, zero latency, long GOP), `H264Decoder` (PyAV, for the reference client) |
| `injector.py` | `RecordingInjector`, `WinSendInput` (ctypes, untested at runtime), `X11Xdotool` (untested) |
| `host.py` | threads, handshake, video loop, input handling, cursor echo |
| `client.py` | reference phone: handshake, reassembly, decode, input acks/resends, stats |
| `relay.py` | rendezvous + fallback forwarding |
| `stats.py` | percentile summaries |
| `__main__.py` | CLI: `host`, `client`, `relay`, `helper`, `pairing` |
| `bench/` | `latency_bench.py` (loopback), `interprocess_demo.py` (two real processes) |

### Threads and queues

- **video loop**: fixed-rate deadlines (`capture_fps_timer`). For each tick: grab, encode (one call, one packet), fragment, send. No frame queue at all: if the loop falls behind, it re-syncs the clock instead of bursting. The only buffering is the network itself.
- **net thread**: receives datagrams. Unknown session + `HELLO` -> handshake. Known session -> decrypt, then dispatch:
  - `INPUT` -> dedupe, `INPUT_ACK`, push to the input queue (bounded 2048; drops when full)
  - `KEYFRAME_REQ` -> set flag, the video loop forces the next frame to IDR
  - `PING` -> `PONG` with host clock
- **input thread**: pops events and invokes the injector. Keeping OS injection off the net thread stops a slow injector from delaying handshakes or acks. Cursor echo goes back from here.

`Host._keyframe_wanted` is a bool guarded by a lock, so a keyframe request never blocks the video loop.

### Keyframe policy

- First frame of a session is an IDR.
- No periodic keyframes: `g = fps * 10`, `keyint_min` same, `sc_threshold=0` so scene changes do not inject big frames.
- IDR only on request: start, `KEYFRAME_REQ`, or new session.
- The encoder is CBR (`nal-hrd=cbr`), `preset=ultrafast`, `tune=zerolatency`, `max_b_frames=0`, lookahead 0.

## Phone client

### Reference client (`client.py`)

Receive loop with a 20 ms socket timeout. Reassembles, decodes, records:
- `capture -> received` (network + fragmentation only)
- `capture -> decode done` (true e2e on the same clock)
- host encode time (from meta)
- decode call time
- input RTT (send -> `INPUT_ACK`), ping RTT

Resends pending inputs every 30 ms up to 6 tries.

### Android app (`android/`)

| File | Role |
|---|---|
| `Crypto.kt` | PBKDF2, HKDF, ChaCha20-Poly1305 (JCE), replay window |
| `Protocol.kt` | header, secure channel, reassembler, input encoders, wake packet helpers and `WakeChannel` |
| `Beacon.kt` | LAN beacon parser (host id, port, hostname, MAC, helper port) |
| `WakeClient.kt` | sealed wake requests every 1 s for up to 20 s, ACK handling, WOL magic packet |
| `H264Decoder.kt` | MediaCodec AVC decoder into a `Surface`, low-latency keys, `releaseOutputBuffer(index, true)` |
| `RemoteSession.kt` | UDP handshake, receive loop, ping/clock offset, decode, input queue/resends, stats |
| `SessionActivity.kt` | `SurfaceView`, touch trackpad, key buttons, text field, stats overlay |
| `SessionKeepAliveService.kt` | foreground service (`connectedDevice`) while a session is open |
| `MainActivity.kt` | connection form, saved pairing, beacon discovery, Wake laptop button, Tailscale field, LAN fallback option |

No AndroidX, no third-party libraries: plain framework + Kotlin stdlib. One less thing to break and a small APK.

### Wake path

```text
PHONE (MainActivity + WakeClient)               LAPTOP
Wake laptop button
  derive master (PBKDF2), pick session + 16-byte nonce
  seal T_WAKE with wake key c2h ----UDP 47822----> WakeHelper
  repeat same bytes every 1 s (up to 20 s)         check time window, open, nonce cache
                                                    host not running -> start host
  <----UDP 47822---- T_WAKE_ACK (state, nonce)      host running -> RUNNING
  state RUNNING: connect (RemoteSession)
  state STARTED/STARTING: ask again every 1 s until RUNNING
  no ACK after 20 s -> optional LAN magic packet (255.255.255.255:9)
```

Wake keys are domain separated from session keys (`rc-wake-v1-dir-{0,1}`).
The helper is a separate normal-user process so a closed or crashed host can
still be started. The beacon on UDP 47821 carries the MAC and helper port as
plain LAN data.

## Latency path (measured in the sandbox)

At 1280x720@60 loopback with software encode/decode (two processes, (not included)):

| Stage | Median | p99 |
|---|---:|---:|
| Capture | ~0.9 ms avg | — |
| Capture -> encode done | 5.89 ms | 17.20 ms |
| Capture -> complete frame received | 6.45 ms | 17.62 ms |
| Capture -> decoded | 8.61 ms | 22.20 ms |

Decode call alone: 1.96 ms median. Input RTT: 0.55 ms median. So on loopback the pipeline overhead is under 10 ms at 720p60 with a software encoder, which meets the latency target. Real Wi-Fi and internet add more distance and jitter.

## Failure handling

| Failure | Behavior |
|---|---|
| One video fragment lost | Frame incomplete, not delivered; next complete frame triggers gap detection -> `KEYFRAME_REQ` -> recovery on next IDR |
| Duplicate/reordered UDP packets | Crypto replay window rejects duplicates; reassembler accepts fragments in any order |
| Tampered packet / wrong code | Poly1305 tag fails, packet dropped silently |
| Input packet lost | Phone resends (new packet seq, same input seq); host dedupes; ack finally arrives |
| Decoder error | Decoder recreated, keyframe requested, counted in stats |
| Phone reconnects | New session `HELLO` replaces the old session; old packets rejected |
| Client sends `CLOSE` | Host stops its threads (used by tests and clean shutdown) |
| Relay room missing | Relay sends error; direct connection not attempted yet |

## Not in this prototype

Hardware capture/encode, adaptive bitrate, FEC/NACK for video, local cursor drawing and prediction, NAT hole punching, audio, multi-monitor, file transfer. Each is a planned next step.
