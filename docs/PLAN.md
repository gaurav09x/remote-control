# Plan: a fast Android remote-control app

This is the original plan, kept intact. Later sections add build status notes.

Short answer: "no lag" is not possible. But you can reach **about 25–40 ms on a local network** and **about 60–90 ms over the internet**. Fast apps get there with the same set of choices. Below is the plan, with the measured numbers and their sources.

## 1. Set a target first

Latency is the time from your touch to the pixel on the phone. Slower than about 50 ms feels laggy during mouse use. Slower than about 100 ms feels laggy for typing.

| Path | Realistic target | Proof |
|---|---|---|
| Phone and laptop on same fast Wi-Fi or cable | 25–40 ms | One measured Moonlight setup: network 1 ms, host 4.8 ms, decode 0.05 ms, queue 0.02 ms, render 0.04 ms, total ≈ 6 ms over a direct cable ([source](https://note.com/cute_agapan9087/n/n5e400bb52235?hl=en)) |
| Same city, internet | 60–90 ms | Moonlight on 50 ms network round trip: 60–75 ms median ([benchmark](https://tenvoai.com/blog/moonlight-vs-parsec)) |
| Far away, mobile data | 100–150 ms | Parsec adds 7 ms on LAN; the rest is network distance ([Parsec](https://parsec.app/technology)) |

The network is the biggest part you cannot remove. Everything else you control.

## 2. Where the time goes

Use this as your budget. Each stage must be fast, and **no stage may queue frames**.

```
screen capture -> encode -> network -> decode -> draw on phone
    2-10 ms      2-5 ms    RTT/2    2-5 ms     1-8 ms
```

Two measured traps:

- **Encoder queue.** An NVIDIA encoder with 3 frames of buffer adds up to **50 ms** at 60 fps. Setting buffer depth to 0 cut it to 1–2 frames ([Sunshine PR](https://github.com/SunshineStream/Sunshine/pull/507)).
- **Jitter buffer.** WebRTC waits for late packets to keep the image smooth. Turning that wait off cut median latency by **about 90 ms** ([Multi](https://multi.app/blog/making-illegible-slow-webrtc-screenshare-legible-and-fast)).

## 3. The seven choices that make it fast

**1. Send video over UDP, not TCP.**
TCP resends lost packets and holds up newer frames. Video must drop old frames, not wait. Parsec built its own UDP protocol (BUD) with fast bitrate changes and says WebRTC and plain UDP were not good enough for it ([Parsec blog](https://parsec.app/blog/a-networking-protocol-built-for-the-lowest-latency-interactive-game-streaming-1fd5a03a6007)). Use UDP for video. Keep TCP or a relay only as fallback.

**2. Connect phone to laptop directly.**
A relay server adds a full extra hop. Use UDP hole punching so the two devices talk directly. Use a relay only when direct fails. Parsec reports a 97% direct connection success rate ([Parsec](https://parsec.app/technology)). Tailscale is a ready-made option that gives you the direct path.

**3. Capture and encode on the GPU. No copies.**
On Windows use **DXGI Desktop Duplication** or **Windows Graphics Capture**, then send the frame straight to the hardware encoder (NVENC, Quick Sync, or AMD VCE). Parsec keeps every raw frame in video memory and reports encode plus decode under **10 ms** ([Parsec](https://parsec.app/blog/description-of-parsec-technology-b2738dcc3842)). Slow software capture is a real cause of lag. A RustDesk user measured **up to 120 ms** on a wired LAN, and the issue points at software capture and software encoding ([issue 79](https://github.com/rustdesk/rustdesk/issues/79)).

**4. Use H.264 or H.265 with low-latency encoder settings.**
- H.264 or H.265. H.264 was the fastest encoder in a measured screen-share test on Windows ([Hopp](https://gethopp.app/blog/screensharing-encoders-compared)).
- **No B-frames.** B-frames must be reordered before display, and that needs waiting.
- **Ultra-low-latency preset** (`tune=ull`, preset `p1`) and **constant bitrate** ([tuning example](https://github.com/yuhboiililtesti/moonlight-tuning)).
- Use **intra-refresh** or a long keyframe interval. Avoid a full keyframe every second. It creates a large burst.
- Cap the bitrate. A RustDesk bug showed uncapped H.265 sending **13 Mbps bursts** and causing multi-second freezes; a cap fixed it ([issue 17271](https://github.com/rustdesk/rustdesk/issues/17271)).

**5. On the phone, use the hardware decoder and draw immediately.**
Use Android **MediaCodec** with the **low-latency** flag, and render to a `SurfaceView` with zero extra buffers. Moonlight sends every frame straight to the display and has a "Prefer lowest latency" mode that drops an old frame instead of waiting ([Moonlight docs](https://github.com/moonlight-stream/moonlight-docs/wiki/Frequently-Asked-Questions)).

Do not assume every phone is fast. One high-end phone had **30 ms decode delay**, while an Android TV with the same brand of chip had **3 ms** ([issue 1241](https://github.com/moonlight-stream/moonlight-android/issues/1241)). Use the **Surface** output path and test on real phones.

**6. Send input on its own fast channel.**
Mouse and key events are tiny. Send them on a separate UDP stream with priority over video. Do not wait for a video frame to carry them.

Proof: Microsoft sends the mouse cursor outside the video stream and reports mouse latency under **30 ms**, compared with **over 100 ms** when the cursor is part of the video ([Microsoft](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/wireless-projection-receiver-manufacturers)). SPICE also gives the cursor its own channel with priority over display ([SPICE](https://www.linkedin.com/pulse/real-cost-input-latency-cursor-keyboard-user-perception-simon-lapin-shdke)).

Better: draw the cursor on the phone at once, and send the real position to the laptop. That hides the round trip. Rainway and several patents describe this (see [Rainway](https://rainway.app/support/tech-answers/what-is-predictive-input-rendering/index.htm) and [US patent 12177280](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/12177280)).

**7. Use a wired link or 5 GHz Wi-Fi.**
At 60 fps a frame is due every 16.7 ms. Jitter and packet loss hurt more than a steady ping. Sunshine warns that frames come in bursts and network buffers can overflow ([Sunshine docs](https://docs.lizardbyte.dev/projects/sunshine/v2026.1107.185223/md_docs_2troubleshooting.html)). Ask users to use 5 GHz Wi-Fi or a USB-LAN adapter. Parsec found 2.4 GHz Wi-Fi adds latency ([Parsec](https://parsec.app/blog/how-your-wifi-band-impacts-low-latency-connections-9f1e538a63dd)). Turn off forward error correction when loss is low; it adds delay.

## 4. Architecture for your app

```
LAPTOP AGENT                         ANDROID APP
capture (GPU) --> encode (HW) --UDP--> decode (MediaCodec) --> SurfaceView
                                        |
touch/key --UDP input channel----------> inject on laptop (separate thread)
                                        |
cursor drawn on phone <--- cursor position (small packets)
```

- **Video channel:** UDP, direct path, H.264/H.265, no B-frames, low-latency preset.
- **Input channel:** separate UDP stream, resend small input packets, priority over video.
- **Control channel:** pairing, resize, stats.
- **Never queue old video.** If the network is slow, drop frames and lower the bitrate. Keep resolution first; text stays readable.
- **Measure every stage** and show it in a stats overlay, like Moonlight does.

## 5. How to prove it is fast

Do not trust the app's own "FPS" number. Test like this:

1. **Add timestamps at each stage** on both sides: capture, encode done, sent, received, decoded, shown. Report **median, p95 and p99**. The tail is what feels laggy.
2. **Camera test.** Film the phone and laptop screen together with a high-frame-rate camera. Trigger an action with an LED (Parsec's method) and count frames from trigger to visible result ([Parsec test](https://parsec.app/blog/testing-game-streaming-input-latency-on-parsec-with-diy-instructions-49ae838f45a7)).
3. **Test three networks:** same Wi-Fi 5 GHz, internet same city, internet far away. Also test a 2.4 GHz Wi-Fi and a busy network, to see spikes.
4. **Test at least three phones**, including a cheap one. Decode time differs a lot by device, as shown above.
5. **Watch the tail, not the average.** A 33 ms average with a 183 ms p99 still feels bad ([remote desktop benchmark](https://lewiso.com/writing/black-box-remote-desktop-benchmark)).

## 6. Build order

1. Local LAN prototype: DXGI capture, NVENC H.264, UDP, MediaCodec low-latency. Target under 40 ms.
2. Separate input channel and a cursor drawn on the phone.
3. Direct connection over the internet (UDP hole punch). Relay as fallback.
4. Adaptive bitrate and frame drop. Stats overlay.
5. Only then add polish: file transfer, audio, multi-monitor.

One honest limit: your phone screen, its touch sampling, and the laptop monitor also add delay. Even a 6 ms stream still feels like a stream, not a local machine. The plan above gets you to the same class as Moonlight and Parsec. It cannot remove distance.

---

## Build status against this plan (snapshot)

| Plan item | Prototype state | Where |
|---|---|---|
| UDP video transport, encrypted, no TCP | Done and tested | `agent/remotecontrol/protocol.py`, `android/.../Protocol.kt` |
| Fragment + reassembly, drop old frames | Done and tested | same |
| Separate input channel with ack + resend | Done and tested (same UDP socket, own packet type, its own thread) | `agent/remotecontrol/inputs.py`, `RemoteSession.kt` |
| Capture + encode on GPU | **Not done**. Synthetic + mss capture; libx264 software encode; DXGI adapter written, untested | `capture.py`, `encoder.py` |
| H.264 no B-frames, zero latency, long GOP, on-demand keyframe | Done with libx264; hardware equivalent not built | `encoder.py` |
| Android MediaCodec low-latency + SurfaceView | Runs on Android 11 emulator (software goldfish decoder, 640x360 at 15 fps, video visible, stats overlay live); not run on a phone | `H264Decoder.kt`, `SessionActivity.kt` |
| Input injection on laptop | Recording injector tested; X11 via xdotool tested against Xvfb; Windows SendInput written and unit-tested for key mapping only, not run | `injector.py` |
| Direct path over internet (hole punching) | Rendezvous + forwarding relay done and tested; hole punching not built | `relay.py` |
| Cursor drawn on phone locally | Host echoes cursor position; phone does not draw a local cursor yet | `host.py`, `RemoteSession.kt` |
| Adaptive bitrate | Not built (bitrate fixed at start; keyframe recovery done) | next step |
| Stats overlay / measurement | Python client full stats; Android overlay verified on emulator (fps, drops, ping, decode p50, e2e p50, cursor) | `stats.py`, `RemoteSession.kt` |
| Camera / real device test | Emulator + Xvfb test rigs run here (see `TEST_ENV.md`); real phone and camera test still needed | next step |

See `docs/TESTING.md` for test coverage.
