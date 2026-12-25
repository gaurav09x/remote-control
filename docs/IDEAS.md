# Ideas and backlog

Brainstorm after build 0.5.0 (saved pairing, Tailscale remote access, zoom, centred video).
Nothing here is started. Tick an item and move it to `docs/STATUS.md` when it is built.

- **Part A** — suggestions from the 0.5.0 review. Small to medium work.
- **Part B** — next wave, written as if every Part A item is already done.
- **Part C** — long-term and "if this becomes a product" ideas.

Sizes are rough: S = a day or less, M = a few days, L = a week or more, XL = a project.

**Status (0.6.0):** A2, A3, A4, A5, A6, A18 are built (A1 is not possible on this laptop: no 5 GHz and no Ethernet). A12 is partial: the stats overlay now shows the received bitrate, and the quality button is added; a disconnect button and a hide-bar toggle are still open. Entries below keep the original text; details are in `CHANGELOG.md`.

## Part A — from the 0.5.0 review

### A. Fix the basics (do first)

| ID | Idea | Why it helps | Size |
|---|---|---|---|
| A1 | Wire the laptop to the router (Ethernet) or use a 5 GHz adapter; check the home upload speed | Laptop Wi-Fi is 2.4 GHz only; this is the biggest real lag source at home and on the internet | S |
| A2 | Keep the laptop awake while the host runs (power setting or host blocks sleep); optional Wake-on-LAN | A sleeping laptop cannot be reached | S |
| A3 | Quality presets for the phone (Low 720p 30, Medium 900p 60, High 1080p 60) | Fixed 1080p 60 is too heavy for mobile data and relays | M |
| A4 | Auto-reconnect when the phone switches Wi-Fi <-> mobile data, or the laptop restarts | Saved pairing and the Tailscale address stay the same, so reconnect is safe | M |
| A5 | Auto-connect on app open when a laptop is saved | One tap less when away | S |

### B. Speed

| ID | Idea | Why it helps | Size |
|---|---|---|---|
| A6 | Use the laptop GPU to encode H.264 (NVENC, Quick Sync, or AMF) | CPU encode takes about 15 ms per frame; this cuts lag and CPU load | M |
| A7 | Adaptive bitrate and fps: drop briefly on loss or high RTT, then climb back | Smooth video on weak mobile networks | M |
| A8 | Tune MTU, frame pacing, and packet sending on 5 GHz and mobile data; keep the lowest stable lag | Less fragmentation and queue delay | S |

### C. Phone app features

| ID | Idea | Why it helps | Size |
|---|---|---|---|
| A9 | QR pairing: show a QR code on the laptop, scan once on the phone | No typing of a 26-character code | M |
| A10 | Clipboard and text send: phone -> laptop text, and paste from laptop | Faster typing and copying | M |
| A11 | Mouse extras: touchpad mode for precise work, scroll speed, middle click, drag lock | Comfortable for long sessions | M |
| A12 | Session controls: show ping, fps and bitrate; add a disconnect button; hide the bar for a clean view | Feedback and control | S |

### D. Remote access

| ID | Idea | Why it helps | Size |
|---|---|---|---|
| A13 | Save more than one laptop and pick from a list | Work and home PCs | S |
| A14 | Tailscale setup guide inside the app | First-time remote setup without the chat | S |
| A15 | Wake-on-LAN from the phone through Tailscale (see B4 for the hard part) | Reach a sleeping laptop | M |
| A16 | Show "direct" or "relay" in the app so you know the path | Slow relay explains lag | S |

### E. Laptop side reliability

| ID | Idea | Why it helps | Size |
|---|---|---|---|
| A17 | Tray app: running state, show pairing, rotate code, restart, stop | No terminal window needed | M |
| A18 | Single-instance lock and log rotation | No two hosts on one port; `host.log` does not grow forever | S |
| A19 | One-step installer: venv, Tailscale check, firewall rule, Startup launcher, first pairing | Easy setup on a new PC | M |

### F. Security

| ID | Idea | Why it helps | Size |
|---|---|---|---|
| A20 | Approve a new phone on the laptop screen ("Allow this phone?") | Stronger than a code alone | M |
| A21 | Rotate the code from the phone (prove the current code) | No laptop terminal when away | S |

### G. Checks to finish the current build

| ID | Idea | Why it helps | Size |
|---|---|---|---|
| A22 | Hand checks: saved fields on cold start, pinch and pan on the real phone, 30-minute session over mobile data, battery and heat | Closes the planned gaps. | S |

## Part B — next wave (assume Part A is done)

| ID | Idea | Why it helps | Size |
|---|---|---|---|
| B1 | Laptop sound to the phone (low-latency audio, mute button) | Watch a video or hear alerts while away | M |
| B2 | Phone as a microphone for the laptop (push-to-talk) | Meetings and voice chat | M |
| B3 | File transfer both ways: send a file from the phone share sheet to the laptop, pull a file from the laptop to the phone | No cloud in the middle; works over Tailscale | M |
| B4 | Wake a sleeping laptop from anywhere: a small always-on helper (router script, smart plug, or Raspberry Pi) gets the wake request over Tailscale and sends the magic packet on the home LAN | Wake-on-LAN only works on the same LAN, so it needs a helper | L |
| B5 | Host as a Windows service: control the login screen, UAC prompts, Ctrl+Alt+Del, lock screen | SendInput cannot touch Windows secure screens; this is today's biggest blind spot | L |
| B6 | Remote power menu: lock, sign out, sleep, restart, shutdown, with a confirm step | Finish the session without walking to the laptop | S |
| B7 | Headless / closed-lid mode with a virtual display (custom resolution, portrait) | Use the laptop lid closed or without a monitor | L |
| B8 | Multi-monitor: pick which display to view, or switch displays mid-session | Most desktops have two screens | M |
| B9 | Private mode: blank and mute the laptop screen while you control it | Privacy in a shared room | M |
| B10 | Gamepad mode: phone as a controller with sticks and buttons for laptop games | A new use case for the low-latency link | M |
| B11 | Idle-aware streaming: when the screen does not change, send nothing until it changes | Saves phone battery, mobile data and laptop CPU | M |
| B12 | Screen text capture (OCR): select text from a frozen laptop screenshot and copy it to the phone | Copy error messages, codes and articles without typing | M |
| B13 | Remote launcher: start laptop apps, switch windows (Alt-Tab list), run saved commands/snippets | Do common tasks in one tap | M |
| B14 | Rich keyboard: modifier row, function keys, macro keys, per-app layouts | Phone keyboards lack Ctrl/Alt/Win/F-keys | M |
| B15 | Gesture studio: user-made gestures (three-finger tap = middle click, edge swipe = back, pinch = Ctrl+wheel, drag = pen) | Fit different apps and hands | M |
| B16 | Clipboard history and pinned snippets shared between phone and laptop | Reuse addresses, links, code lines | S |
| B17 | Support mode: one-time code, view-only option, time-limited guest access, "X is controlling" banner and stop button on the laptop | Help family or fix a PC for a friend safely | L |
| B18 | Forward secrecy (X25519 key exchange) and a PAKE so a recorded session or the saved token cannot be attacked offline; fingerprint lock on app open | Long-lived pairing token makes this worth doing | M |
| B19 | Web client: control the laptop from a browser on a tablet or another PC | No app install on other devices | L |
| B20 | Better internet transport: send less on loss (congestion control), forward error correction instead of retransmits, and test a nearby relay (for example Mumbai) against Tailscale's relay | Mobile networks lose packets; relay adds ping | L |
| B21 | High refresh and stylus: 90/120 fps on 120 Hz phones, pen pressure for drawing apps | Smoother feel and creative work | M |
| B22 | Phone as a second screen: extend the laptop desktop onto the phone | Extra screen for chat or docs while working | L |
| B23 | Smart focus: OCR finds the active text field or dialog and the phone zooms to it; "find the Cancel button" highlight | Small phone screen, many taps | L |
| B24 | Session log and optional encrypted recording on the laptop; connect alerts on the phone | Know who connected and when | M |
| B25 | Signed auto-update for host and app, crash auto-restart, watchdog | Stay safe and running without manual reinstalls | M |
| B26 | Bluetooth mouse/keyboard and Android desktop mode support (pointer capture, hover, right-click) | Tablet-like use with real accessories | M |
| B27 | Creative-app shortcuts: map pinch to orbit or zoom, radial tool menu, pressure curve | Blender, CAD, Photoshop style work | M |
| B28 | Connection report: one button that measures ping, jitter, loss and path and shows a simple score | Know why a connection is slow | S |

## Part C — long-term / product ideas

- **C1** Laptop client too: control the phone from the PC (reverse direction) with the same pairing.
- **C2** Web dashboard for device list, trusted phones, audit log, and rotating the code from any browser.
- **C3** Team/shared sessions: two people control the same laptop (co-browsing) with a request/grant step.
- **C4** AI actions: "bookmark this page", "send this file to my phone", "show my laptop's battery", voice commands mapped to actions.
- **C5** Zero-config transport: bundle hole punching and a relay fallback so Tailscale is optional.
- **C6** Offline pairing kit: exported encrypted pairing file to set up a new phone without typing.
- **C7** Hardware bundle: a small always-on box (mini PC or Pi) that holds the host, goes to sleep on demand, and sends wake packets.
- **C8** Compliance mode for work: session time limits, watermark on video, forced re-auth every N days, admin policy file.
- **C9** Measure and publish a latency budget per path: LAN, 5 GHz, internet direct, internet relay, with p50 and p99.
- **C10** Publish the app on Play Store and a signed Windows installer on GitHub Releases.

## Suggested order

1. A1, A2, A3, A4 (fix the basics)
2. A22 (close test gaps) and A19 (one-step installer)
3. A6 (GPU encode), A7 (adaptive quality)
4. A20, A18 (security and reliability)
5. B5, B1, B3, B11 (the next big wins: login/UAC control, sound, files, idle streaming)
