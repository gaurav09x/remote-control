# RemoteControl

Low-latency remote control of a Windows PC from an Android phone over your
local network or Tailscale.

[![CI](https://github.com/gaurav09x/remote-control/actions/workflows/ci.yml/badge.svg)](https://github.com/gaurav09x/remote-control/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version](https://img.shields.io/github/v/release/gaurav09x/remote-control)](https://github.com/gaurav09x/remote-control/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/gaurav09x/remote-control/total)](https://github.com/gaurav09x/remote-control/releases)
[![Stars](https://img.shields.io/github/stars/gaurav09x/remote-control?style=social)](https://github.com/gaurav09x/remote-control/stargazers)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![Discussions](https://img.shields.io/github/discussions/gaurav09x/remote-control)](https://github.com/gaurav09x/remote-control/discussions)

> **Try it now:** [download the APK](https://github.com/gaurav09x/remote-control/releases/latest), run `scripts/setup_windows.ps1` on your Windows laptop, then connect the phone app. Full steps are in [Quick start](#quick-start).

![Drag a text selection on the Windows desktop from an Android phone](docs/images/demo.gif)

*Drag on the phone selects text on the Windows desktop (demo, 7 s).*

![RemoteControl session on an Android phone](docs/images/screenshot.png)

*The phone shows the live Windows desktop in landscape. The controls and stats overlay hide after 4 seconds.*

![RemoteControl main screen on an Android phone with a saved laptop card](docs/images/saved-laptops.png)

*The main screen with a saved laptop card. The card shows the laptop name, address, port and status chip, with Connect and the saved laptop menu.*

## Features

- **Fast direct touch:** tap, drag, long press (right click), two-finger scroll
  (three-finger scroll while zoomed), zoom (80% to 400%), pan, and tablet
  touch mode that uses the black bars.
- **Encrypted transport:** UDP with ChaCha20-Poly1305, a 128-bit pairing token,
  PBKDF2-SHA256 (600,000 rounds) and separate keys per direction.
- **Easy pairing:** remembered pairing on both sides, plus a LAN beacon so the
  phone can find the laptop on the same Wi-Fi network.
- **Auto-reconnect:** the phone reconnects after a network change or a host
  restart. A rejected pairing code stops at once.
- **Quality presets:** Low (20 fps, 1.5 Mbps), Med (30 fps, 2.5 Mbps) and
  High (60 fps, 8 Mbps).
- **Wake laptop:** start the host from the phone with an encrypted wake request
  (LAN or Tailscale). An optional LAN wake-up packet can wake the laptop from
  sleep or hibernate.
- **Keyboard controls:** send Ctrl, Alt, Shift and Windows modifier keys, plus
  the F1–F24 function keys and media keys (play/pause, next, previous, stop,
  mute, volume), from the phone.
- **Clipboard text:** copy text in either direction between the phone and laptop.
- **Power menu:** lock, sign out, sleep or restart the laptop with a confirmation.
- **Monitor picker:** choose which connected laptop display to share.
- **Clean screen:** the controls and stats overlay hide after 4 seconds. Swipe
  up from the bottom edge, or double-tap the black strip beside the video, to
  show or hide them.
- **Desktop host window:** on Windows the host opens a window with the host
  status and live stats, the pairing QR code and code, the session page and
  read-only settings. The close button hides the window to the tray. Use
  `--no-window` to start the host without the window.
- **Small and dependency-free app:** plain Kotlin and the Android framework, no
  AndroidX and no third-party runtime libraries.

## How it works

```text
LAPTOP (Python agent)                         PHONE (Kotlin app)
capture -> H.264 encode --UDP video-----> H.264 decode -> SurfaceView
touch / key / text  <--UDP input--------- input thread
cursor echo         -->UDP cursor-------> stats
```

- Video, input and control share one UDP port and are each encrypted.
- Incomplete frames are dropped, not queued. The phone asks for a new keyframe
  when it sees a gap.

If something is not working, see [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and
  [docs/PROTOCOL.md](docs/PROTOCOL.md) for details.

## Requirements

**Laptop (host):**

- Windows 10 or 11
- Python 3.11 or newer
- On Windows, the Microsoft Edge WebView2 Runtime for the host window. Windows
  11 and recent Windows 10 installs already have it. The setup script installs
  `pywebview`, the package the window uses.
- A working H.264 encoder. FFmpeg's `libx264` is always available through the
  `av` package. Hardware encoders (NVENC, Quick Sync, AMF) are used when they
  are faster.

**Phone (Android client):**

- Android 9 (API 28) or newer
- Same Wi-Fi network as the laptop, or a Tailscale network that reaches it

## Quick start

On Windows, follow the steps below. For a Linux (X11) host, see [docs/LINUX.md](docs/LINUX.md).

### 1. Set up the laptop

Extract the repository, then run the setup script once:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
```

The script creates `.venv`, installs the Python packages, adds firewall rules
for UDP 47800 (host) and UDP 47822 (wake helper), and adds a Startup shortcut
that starts the host and the helper at login. The firewall rules allow only
the local network and Tailscale address ranges. Setup asks if you want the
wake helper; you can also pass `-NoHelper`. Run it as Administrator if you
want the firewall rules to be added.

The wake helper is a small normal-user process that listens on UDP 47822. It
accepts only encrypted wake requests paired with your code, and it starts the
host if it is not running. It is not a Windows service and needs no admin
rights. It can start the host only when you are logged in to Windows.
The helper uses the saved `helper_port` (default 47822). `pairing
--helper-port N` changes it, and a running helper moves to the new port
within a second, without a restart.

### 2. Install the phone app

Download `app-release.apk` from the
[latest release](https://github.com/gaurav09x/remote-control/releases/latest)
and install it on the phone. To build the APK yourself, see
[Building the Android app](#building-the-android-app).

### 3. Connect

1. Start the host on the laptop. The Startup shortcut does this at login, or
   run it by hand:

   ```powershell
   cd agent
   ..\.venv\Scripts\python.exe -m remotecontrol host --bind 0.0.0.0 --port 47800
   ```

   The host prints a line like this:

   ```text
   PAIRING {"code": "abcdefghijklmnopqrstuvwxyz", "host_id": "0123456789abcdef", "address": "192.168.1.20", "port": 47800, "mac": "aabbccddeeff", "helper_port": 47822, ...}
   ```

   The `mac` and `helper_port` fields are LAN data for the wake feature. They
   are not secrets. The `mac` is not stored in `pairing.json`. The saved
   `helper_port` is stored there, so a running host and helper can follow it.

   On Windows the host also opens the **Remote Control** desktop window. The
   close button hides it to the tray. Click the tray icon to open it again.
   `--no-window` starts the host without the window.

   > **Windows:** if Windows shows a firewall prompt when you start the host,
   > click **Allow access** and tick **Private networks**. If you clicked
   > **Cancel**, your phone won't be able to connect: open **Windows Security >
   > Firewall & network protection > Allow an app through firewall**, click
   > **Change settings**, and tick **Python** on **Private**. If Windows marks
   > your Wi-Fi as **Public**, set it to **Private** first (see
   > Troubleshooting). The setup script from step 1 adds port rules only when
   > run as Administrator, so it does not replace this Cancel fix.

2. Open the app on the phone.
3. Tap **Find laptop on this Wi-Fi** to fill in the address and port from the
   host's beacon. The beacon also carries the laptop MAC and wake helper port,
   which older apps ignore. When several laptops on the same network answer, the app
   shows a list with each laptop name and host id, and you pick your own. If
   you type or already saved a host id, the app uses only the matching laptop.
   If the beacon is not heard, type the laptop address and port by hand (use
   the laptop's LAN IP or its Tailscale IP).
4. Enter the pairing code and host ID from the host output, then tap
   **Connect**.

   Or scan the pairing QR code instead of typing. Add `--qr` to the `host`
   command, or run `python -m remotecontrol pairing --qr` on a running host.
   When the host would bind to loopback only (`127.0.0.1`, the default),
   `--qr` binds `0.0.0.0` instead so the phone can reach it.
   The host listens on IPv4 and IPv6. Use `--bind ::` to listen on IPv6
   only. The QR code puts an IPv6 host in brackets, for example
   `[2001:db8::1]`.
   The terminal prints the QR code with the laptop LAN address, port, code,
   host ID, MAC and helper port. In the app, tap **Scan QR code**, point the
   camera at the code, and the app fills the fields and connects. The QR code
   contains the pairing code, so show it only on your own screen.

The phone remembers the laptop after the first connection. The next launch
fills the fields and connects automatically.

## Using the host

Show the saved pairing details:

```powershell
cd agent
..\.venv\Scripts\python.exe -m remotecontrol pairing
```

Create a new pairing code (the host picks it up within a second, without a
restart):

```powershell
..\.venv\Scripts\python.exe -m remotecontrol pairing --rotate
```

Change the wake helper port (a running host beacon and a running helper pick
it up within a second, without a restart; `--no-helper` or `--helper-port 0`
turns the helper off in the beacon and keeps a running helper on its current
port):

```powershell
..\.venv\Scripts\python.exe -m remotecontrol pairing --helper-port 47900
```

Print a pairing QR code for the phone app (uses the laptop LAN address and
host port 47800; `--qr-port N` changes the host port in the code):

```powershell
..\.venv\Scripts\python.exe -m remotecontrol pairing --qr
```

Useful host options (see `python -m remotecontrol host --help` for all of
them):

| Option | Default | Meaning |
|---|---|---|
| `--bind` | `127.0.0.1` | Address to listen on. Use `0.0.0.0` so other devices can connect. |
| `--port` | `47800` | UDP port. |
| `--fps` | `60` | Capture rate. |
| `--capture` | `auto` | `dxgis` (Windows), `mss` (X11), `synthetic` (tests). |
| `--monitor` | `0` | Screen to share, `0` is the main one. The pointer from the phone lands on this screen. A number that does not exist stops the host with a message. |
| `--injector` | `auto` | `win` (Windows), `x11`, `recording` (tests). |
| `--encoder` | `auto` | `auto`, `libx264`, `libx265`, `hevc_nvenc`, `hevc_qsv`, `hevc_amf`, or an H.264 hardware name. `auto` uses HEVC when the phone supports it. |
| `--probe-encoders` | off | Time each encoder on a test pattern and exit (#91). |
| `--no-keep-awake` | off | Do not keep the laptop awake while the host runs. |
| `--no-tray` | off | Do not show the Windows tray icon. The tray icon shows the host state and has pause/resume, open host.log, restart and stop. This also turns off the desktop host window. |
| `--no-window` | off | Do not open the Windows desktop host window. The tray icon stays. Set `RC_NO_WINDOW=1` to turn off the window for one shell. |
| `--helper-port` | saved value (`47822`) | Wake helper port in the LAN beacon for this run. Overrides the saved `helper_port`; a fixed value does not follow later changes. |
| `--no-helper` | off | Wake helper is off for this run; the beacon shows helper port `0`. The saved value is not changed. |
| `--no-update-check` | off | Do not ask GitHub Releases for a newer version on start and once a day. |
| `--single-client` | off | Refuse a new phone while a session is active (#128). The active session keeps running and the second phone gets a clear message. Without the flag a new `HELLO` replaces the active session. |
| `--qr` | off | Print the pairing QR code at start and after each code rotation. A loopback bind (`127.0.0.1`, the default) becomes `0.0.0.0` so the phone can reach the host. |

The host binds to `127.0.0.1` by default. Always pass `--bind 0.0.0.0` when
the phone connects over the network. `0.0.0.0` listens on IPv4 and IPv6. Use
`--bind ::` for IPv6 on all interfaces. The included Startup shortcut uses
`--bind 0.0.0.0`.

The Startup shortcut starts the host and the helper at login, but it does not
restart them if they stop. To keep the host running, see
[Keep the laptop awake and add a watchdog](docs/TROUBLESHOOTING.md#host-or-helper-stops-often)
in the troubleshooting guide. Do not use the Startup shortcut and a logon task
together. Pick one.

Pairing data, the instance lock file and the host log live in
`%LOCALAPPDATA%\RemoteControl`.

### Running outside your home network

Install [Tailscale](https://tailscale.com/download) on the laptop and the
phone, sign both in to the same network, and use the laptop's `100.x.y.z`
address in the app.

### Running the relay (optional)

The relay is a small UDP rendezvous server for connections that cannot reach the laptop directly (see [docs/PROTOCOL.md](docs/PROTOCOL.md)). It only forwards encrypted datagrams between the phone and the host; rooms are bound to the pairing key, so the relay cannot read session traffic. It listens on UDP 47801 by default.

With Docker (the image installs only `cryptography` on top of the Python standard library):

```bash
docker build -t remotecontrol-relay .
docker run -d --name remotecontrol-relay -p 47801:47801/udp remotecontrol-relay
```

Without Docker, from a checkout with the agent dependencies installed:

```bash
cd agent
python -m remotecontrol relay --bind 0.0.0.0 --port 47801
```

`--bind` and `--port` are optional and default to `0.0.0.0` and `47801`. If the relay runs on a server, forward UDP 47801 to it and point the phone and host at that address.

### Wake the laptop from the phone

The main screen has a **Wake laptop** button. It works when the laptop is on
and logged in, but the host is closed, crashed or still starting:

1. Start the wake helper on the laptop (setup adds it to the Startup shortcut,
or run `python -m remotecontrol helper` by hand). Without `--port`, the
helper uses the saved `helper_port` and follows changes to it. `--port N`
fixes the port for that run.
2. Tap **Find laptop on this Wi-Fi** once. The beacon fills in the laptop
address, MAC address and wake helper port. For use outside home, type the
laptop's Tailscale address in the optional **Tailscale address** field.
3. Tap **Wake laptop**. The app sends an encrypted wake request and shows
**Waking the laptop...**, then **Laptop is starting...**, and connects when
the host is ready. If nothing answers within 20 s it says **Could not reach
the laptop**.

The wake request goes to the Tailscale address if set, else to the laptop
address, on the helper port (default 47822). The MAC address is only used for
the optional LAN wake-up packet and is never sent in wake packets.

**Sleep, hibernate and shutdown (limits):** the wake helper needs Windows
running, so it cannot start a sleeping laptop. Turn on the optional
**Also try a LAN wake-up packet** checkbox to send a Wake-on-LAN magic packet
when the helper does not answer. That works only from sleep or hibernate, only
when the phone is on the same Wi-Fi, and only if Wake-on-LAN is enabled on
the laptop (see the setup script output). It does not work over Tailscale,
from a full shutdown, from Fast Startup, or at the Windows login screen. A
short note on the screen says this when the packet is sent.

## Building the Android app

The release APK is **not** committed to the repository.

### With the Gradle wrapper (all platforms)

Needs JDK 17 and an Android SDK with platform 35 and build-tools 35.0.0.

```bash
cd android
ANDROID_HOME=/path/to/android-sdk ./gradlew assembleDebug     # debug APK
ANDROID_HOME=/path/to/android-sdk ./gradlew assembleRelease   # signed release APK
ANDROID_HOME=/path/to/android-sdk ./gradlew testDebugUnitTest # JVM unit tests
```

The APK is written to `app/build/outputs/apk/release/app-release.apk`.

### Signed release build

The build reads the signing details from environment variables. Nothing
secret is stored in the repository.

1. Create a keystore once (keep it private and keep a backup):

   ```bash
   keytool -genkeypair -v -keystore android/remotecontrol-release.jks \
     -alias remotecontrol -keyalg RSA -keysize 2048 -validity 10000
   ```

2. Set `RC_STORE_PASSWORD`, `RC_KEY_PASSWORD`, `JAVA_HOME` and `ANDROID_HOME`.
   `RC_KEYSTORE_PATH` and `RC_KEY_ALIAS` are optional and default to
   `android/remotecontrol-release.jks` and `remotecontrol`.
3. Run `scripts/build_android.ps1`, or `./gradlew assembleRelease` in
   `android/`. The release build is minified with R8 and has unused resources
   removed.

### Automated builds (GitHub Actions)

| Workflow | When | What it does |
|---|---|---|
| [CI](.github/workflows/ci.yml) | Every push to `main` and every pull request | Runs the Python tests, the Android unit tests and the debug build. |
| [Release](.github/workflows/android-release.yml) | A `v*` tag, or by hand | Builds the signed release APK and attaches it to the GitHub release. |

The release workflow needs three repository secrets:

| Secret | Value |
|---|---|
| `KEYSTORE_BASE64` | `base64 -w0 android/remotecontrol-release.jks` |
| `RC_STORE_PASSWORD` | Keystore password |
| `RC_KEY_PASSWORD` | Key password |

To publish a release, tag the commit and push the tag:

```bash
git tag v0.6.1
git push origin v0.6.1
```

## Repository layout

```text
agent/                 Python host, client, relay and tests
  remotecontrol/       protocol, crypto, capture, encoder, injector, pairing
  tests/               pytest suite
  bench/               latency and network emulator demos
  tools/               protocol vector generator, network emulator proxy
android/               Kotlin Android client
  app/src/main/        app source and layouts
  app/src/test/        JVM protocol parity tests
scripts/               Windows setup, auto-start and build scripts
docs/                  architecture, protocol and testing notes
```

## Testing

```bash
# Python (323 tests: unit, security and loopback end-to-end)
cd agent
..\.venv\Scripts\python.exe -m pytest        # Windows
../.venv/bin/python -m pytest                # Linux and macOS

# Android JVM unit tests (protocol parity with the Python agent)
cd android
./gradlew testDebugUnitTest
```

Each change to the wire protocol needs regenerated test vectors
(`docs/protocol_vectors.json`, `docs/qr_vectors.json` and the two files in
`android/app/src/test/resources/`):

```bash
cd agent
..\.venv\Scripts\python.exe tools/gen_vectors.py
```

Details and limits: [docs/TESTING.md](docs/TESTING.md).

## Security

- The host keeps one pairing token in `%LOCALAPPDATA%\RemoteControl\pairing.json`
  (owner-only on Linux and macOS; on Windows the code is protected with user
  DPAPI). Treat the token like a password. Rotate it with `pairing --rotate`
  if it leaks.
- A host started with `--bind 0.0.0.0` is reachable by every device that can
  route to it. Run it only on networks you trust, or over Tailscale.
- The Windows setup adds inbound UDP 47800 (host) and UDP 47822 (wake helper)
  firewall rules, limited to the local network and Tailscale address ranges.
  Remove them if you stop using the app.
- The wake helper accepts only sealed `T_WAKE` packets with a timestamp within
  10 minutes, drops bad, old or replayed packets without a reply, and blocks
  an IP for 60 s after 10 failures. A wake packet can only start the host.
  The LAN wake-up packet has no authentication and can only wake a laptop
  from sleep on the same LAN.
- Failed pairing attempts are rate-limited: 10 failures from one IP within 60
  seconds block that IP for 60 seconds.
- Release builds of the phone app block screenshots and screen recording
  (`FLAG_SECURE`). Debug builds skip this flag so testers can take screenshots.
  The app has Android backup and cleartext traffic turned off, and stores
  pairing details with a key held in the Android Keystore.
- Relay rooms are bound to the pairing key: every relay control message
  carries an HMAC proof made with a key derived from the pairing key. A
  stranger who knows the room code cannot claim the room or join it, and data
  from unpaired addresses is dropped.
- Relay rooms expire after 30 s with no `reg` or `join`, and each address
  may send 30 `reg`/`join` messages in 10 s; messages over the limit are
  dropped.
- Known limits: no forward secrecy and no PAKE (payloads stay end-to-end
  encrypted).

Report a security issue privately as described in [SECURITY.md](SECURITY.md).

## Troubleshooting

| Problem | Check |
|---|---|
| Phone cannot find the laptop | Both devices must be on the same Wi-Fi network and the access point must not block broadcast or multicast traffic. The beacon uses UDP 47821. |
| Phone cannot connect | Start the host with `--bind 0.0.0.0`, allow UDP 47800 inbound in Windows Firewall, and check the address shown in the PAIRING line. If Windows shows the Wi-Fi network as **Public**, set it to **Private**: an app or firewall rule that blocks Python on Public networks overrides the port rule. |
| "Pairing rejected" | The code does not match the host. Run `pairing` on the laptop, or `pairing --rotate` and enter the new code. |
| Wake helper does not answer after a helper port change | A running helper without `--port` moves to the saved `helper_port` within a second. If you started it with `helper --port N`, it stays on N; restart it without `--port`. `helper_port` `0` means helper off: run `pairing --helper-port 47822`. |
| Host exits at once | Another host is already running. The instance lock allows one host per user. |
| Host does not start after login | Check `%LOCALAPPDATA%\RemoteControl\host.log`. Run `scripts/setup_windows.ps1` again to rebuild the Startup shortcut and the Python environment. |
| Host window does not open | The window needs `pywebview` and the Microsoft Edge WebView2 Runtime. Run `python -m pip install -r agent/requirements.txt` from the repository root to install `pywebview`. Start the host from a terminal: if `pywebview` is missing, the line `[host] window not available: ...` shows there and in `%LOCALAPPDATA%\RemoteControl\host.log`. Check that you did not pass `--no-window` or `--no-tray`, and that `RC_NO_WINDOW` is not `1`. |
| Host or helper stops while the laptop is on | Windows may be sleeping, or the host or helper may have stopped. See [Host or helper stops often](docs/TROUBLESHOOTING.md#host-or-helper-stops-often) for AC power settings and the optional watchdog task. |
| No video, black screen | Use the High preset, check `%LOCALAPPDATA%\RemoteControl\host.log`, and make sure the phone is on 5 GHz Wi-Fi for best results. |

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Protocol](docs/PROTOCOL.md)
- [Testing](docs/TESTING.md)
- [Changelog](CHANGELOG.md)
- [What's new](https://github.com/gaurav09x/remote-control/releases/latest)
- [Wake-on-LAN plan](docs/WAKE_PLAN.md)
- [Frequently asked questions](docs/FAQ.md)
- [Roadmap](docs/ROADMAP.md)
- [Windows service design (issue #29)](docs/SERVICE_DESIGN.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). If you want to help, start with the
[good first issues](https://github.com/gaurav09x/remote-control/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).
Have a question or an idea? [Start a discussion](https://github.com/gaurav09x/remote-control/discussions).
The [FAQ](docs/FAQ.md) answers common setup questions.
All participants follow the [Code of Conduct](CODE_OF_CONDUCT.md).

If this project helps you, a star helps others find it.

## Contributors

[![Contributors](https://contrib.rocks/image?repo=gaurav09x/remote-control)](https://github.com/gaurav09x/remote-control/graphs/contributors)

[![Star history chart](https://api.star-history.com/svg?repos=gaurav09x/remote-control&type=Date)](https://star-history.com/#gaurav09x/remote-control&Date)

## License

MIT. See [LICENSE](LICENSE).
