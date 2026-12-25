# Research notes: why these design choices

Collected 2026-12-24. Each claim has its source. Numbers are "as reported by the source"; measured latency depends on setup, so treat vendor numbers as pipeline overhead, not a universal end-to-end figure.

## Latency numbers

| System / setup | Number | What it measures | Source |
|---|---:|---|---|
| Parsec on LAN | 7 ms added input latency | Client input latency 23 ms minus direct 16 ms | [Parsec test](https://parsec.app/blog/testing-game-streaming-input-latency-on-parsec-with-diy-instructions-49ae838f45a7) |
| Parsec at 240 fps | 4–8 ms pipeline | Two frames behind host at 240 fps | [Parsec blog](https://parsec.app/blog/parsec-game-streaming-total-latency-at-240-frames-per-second-c0818cc0daa5) |
| Parsec encode + decode | under 10 ms | Pipeline on vendor GPUs, zero-copy | [Parsec technology](https://parsec.app/blog/description-of-parsec-technology-b2738dcc3842) |
| Moonlight + Sunshine, direct cable, 1080p142 | ≈ 6 ms total; network 1 ms, host 4.8 ms avg, decode 0.05 ms, queue 0.02 ms, render 0.04 ms | One tuned setup, stats overlay | [measurement](https://note.com/cute_agapan9087/n/n5e400bb52235?hl=en) |
| Moonlight vs Parsec, LAN | Moonlight 8–12 ms median, Parsec 10–16 ms median | Third-party benchmark | [benchmark](https://tenvoai.com/blog/moonlight-vs-parsec) |
| Moonlight, 50 ms RTT | 60–75 ms median | Adds network | same |
| RustDesk user report | up to 120 ms screen-to-screen on wired LAN | User issue, slow software path | [issue 79](https://github.com/rustdesk/rustdesk/issues/79) |
| RDP (study, ideal network) | 51 ms | Academic test | [ACM](https://dl.acm.org/doi/fullHtml/10.1145/3437881) |
| WebRTC camera pipeline | ~130 ms local, ~170 ms remote (≈7–10 ms jitter buffer) | Includes camera/USB | [breakdown](https://transitiverobotics.com/blog/webrtc-latency-breakdown) |
| Miracast mouse, in-stream vs out-of-band | over 100 ms vs under 30 ms | Cursor decoupled from video | [Microsoft](https://learn.microsoft.com/en-us/windows-hardware/design/device-experiences/wireless-projection-receiver-manufacturers) |

## Encoder and decoder

- **NVENC async depth 3 added up to ~50 ms at 60 fps**; cutting it to 0 left 1–2 frames of latency. [Sunshine PR #507](https://github.com/SunshineStream/Sunshine/pull/507)
- **Turning off the WebRTC jitter/playout wait cut p50 by ~90 ms.** [Multi](https://multi.app/blog/making-illegible-slow-webrtc-screenshare-legible-and-fast)
- **No B-frames for WebRTC/low-latency H.264.** [CDNetworks](https://documents.cdnetworks.com/document/low-latency-streaming/how-to-use), [Cloudflare](https://developers.cloudflare.com/stream/platform/webrtc-beta)
- **H.264 was the fastest encoder on Windows screen share** in measured tests; VP8 was better on macOS. [Hopp](https://gethopp.app/blog/screensharing-encoders-compared)
- **Long GOP, keyframe only on demand, CBR, `tune=ull`, preset `p1`.** [tuning example](https://github.com/yuhboiililtesti/moonlight-tuning)
- **Uncapped H.265 encoder produced ~13.3 Mbps bursts and multi-second freezes**; capping removed the spikes. [RustDesk #17271](https://github.com/rustdesk/rustdesk/issues/17271)
- **Decode time is device-specific:** 30 ms on a MediaTek Dimensity 9000 phone vs 3 ms on an Android TV. [Moonlight #1241](https://github.com/moonlight-stream/moonlight-android/issues/1241)
- **Moonlight requests `KEY_LOW_LATENCY`** (Android 11+), plus vendor keys as fallbacks. [Moonlight #1120](https://github.com/moonlight-stream/moonlight-android/issues/1120), [MediaCodecHelper.java](https://github.com/moonlight-stream/moonlight-android/blob/master/app/src/main/java/com/limelight/binding/video/MediaCodecHelper.java)
- **Rendering:** "Prefer lowest latency" renders at once and drops an undisplayed frame; "Prefer smoothest" queues frames and can add very high latency. [Moonlight FAQ](https://github.com/moonlight-stream/moonlight-docs/wiki/Frequently-Asked-Questions)

## Network

- **Parsec BUD:** reliable UDP, dynamic bitrate, adaptation to loss/congestion, 97% direct connection success. [Parsec technology](https://parsec.app/technology)
- **Wi-Fi band matters:** 2.4 GHz adds latency vs 5 GHz / Ethernet. [Parsec](https://parsec.app/blog/how-your-wifi-band-impacts-low-latency-connections-9f1e538a63dd)
- **Frame bursts** (every 16.7 ms at 60 fps) can overflow network buffers; test the UDP path for stability and loss. [Sunshine troubleshooting](https://docs.lizardbyte.dev/projects/sunshine/v2026.1107.185223/md_docs_2troubleshooting.html)
- **Input must not wait for video:** SPICE gives the cursor its own channel with priority over display. [SPICE article](https://www.linkedin.com/pulse/real-cost-input-latency-cursor-keyboard-user-perception-simon-lapin-shdke)
- **Cursor prediction / out-of-band cursor** is used by Rainway, Microsoft and patents. [Rainway](https://rainway.app/support/tech-answers/what-is-predictive-input-rendering/index.htm), [US12177280](https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/12177280)
- **Android foreground service types:** a long remote session fits `connectedDevice`, which needs `FOREGROUND_SERVICE_CONNECTED_DEVICE` plus a qualifying prerequisite such as `CHANGE_WIFI_STATE`. `dataSync` is limited to 6 h per 24 h on Android 15 for targetSdk 35 apps. [FGS types](https://developer.android.com/develop/background-work/services/fgs/service-types), [timeouts](https://developer.android.com/develop/background-work/services/fgs/timeout)

## How these sources shaped the prototype

| Finding | Choice in code | Decision |
|---|---|---|
| TCP head-of-line blocking, Parsec/BUD | UDP only; drop incomplete frames; no queue | D-001 |
| Jitter buffer adds tens of ms | No jitter buffer; render on arrival; no app-side frame queue | D-002 |
| Encoder queue adds up to 50 ms | `tune=zerolatency`, one packet per encode call; reassembler drops old frames | D-002 |
| B-frames break in-order display | Disabled | D-003 |
| Keyframe bursts | Long GOP, keyframe on request, request on gap/decode error | D-003, D-006 |
| Uncapped bitrate bursts | CBR bitrate cap at session start; adaptive bitrate is a next step | D-005 |
| Decode speed varies by phone | MediaCodec low-latency + SurfaceView + immediate release | D-007 |
| Input should not wait for video | Separate input packet type and thread, ack + resend, cursor echo | D-008 |
| Miracast/Moonlight cursor evidence | Phone-side cursor drawing planned; host echoes position now | next step |
