# RemoteControl

Low-latency remote control of a Windows PC from an Android phone over your
local network or Tailscale.

[![CI](https://github.com/gaurav09x/remote-control/actions/workflows/ci.yml/badge.svg)](https://github.com/gaurav09x/remote-control/actions/workflows/ci.yml)

## Features

- **Fast direct touch:** tap, drag, long press (right click), two-finger scroll,
  zoom (80% to 400%) and pan on the live desktop.
- **Encrypted transport:** UDP with ChaCha20-Poly1305, a 128-bit pairing token,
  PBKDF2-SHA256 (600,000 rounds) and separate keys per direction.
- **Easy pairing:** remembered pairing on both sides, plus a LAN beacon so the
  phone can find the laptop on the same Wi-Fi network.
- **Auto-reconnect:** the phone reconnects after a network change or a host
  restart. A rejected pairing code stops at once.
- **Quality presets:** Low (20 fps, 1.5 Mbps), Med (30 fps, 2.5 Mbps) and
  High (60 fps, 4 Mbps).
- **Clean screen:** the controls and stats overlay hide after 4 seconds. Swipe
  up from the bottom edge, or double-tap the black strip beside the video, to
  show or hide them.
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
- See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and
  [docs/PROTOCOL.md](docs/PROTOCOL.md) for details.

## Requirements

**Laptop (host):**

- Windows 10 or 11
- Python 3.11 or newer
- A working H.264 encoder. FFmpeg's `libx264` is always available through the
  `av` package. Hardware encoders (NVENC, Quick Sync, AMF) are used when they
  are faster.

**Phone (Android client):**

- Android 9 (API 28) or newer
- Same Wi-Fi network as the laptop, or a Tailscale network that reaches it

## Quick start

### 1. Set up the laptop

Extract the repository, then run the setup script once:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup_windows.ps1
```

The script creates `.venv`, installs the Python packages, adds a firewall rule
for UDP 47800, and adds a Startup shortcut that starts the host at login. Run
it as Administrator if you want the firewall rule to be added.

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
   PAIRING {"code": "abcdefghijklmnopqrstuvwxyz", "host_id": "0123456789abcdef", "address": "0.0.0.0:47800", "screen": "1280x720@60", "encoder": "libx264", "mac": "aabbccddeeff", "helper_port": 47822}
   ```

   `address` is the bound address, so `0.0.0.0` with `--bind 0.0.0.0`. In
   the phone, type the laptop's LAN IP (or its Tailscale IP) and port
   `47800`. `mac` is the laptop adapter's MAC address (12 lowercase hex) and
   `helper_port` is the wake helper port (`0` = helper off). These two are LAN
   data for Wake-on-LAN: the phone uses the MAC only for a LAN magic packet,
   and neither value is sent in a wake request or needed over Tailscale. The
   same two fields are at the end of the LAN beacon:
   `RC1 <host_id> <port> <hostname> <mac> <helper_port>`. Older apps ignore
   them.

2. Open the app on the phone.
3. Tap **Find laptop on this Wi-Fi** to fill in the address and port from the
   host's beacon. When several laptops on the same network answer, the app
   shows a list with each laptop name and host id, and you pick your own. If
   you type or already saved a host id, the app uses only the matching laptop.
   If the beacon is not heard, type the laptop address and port by hand (use
   the laptop's LAN IP or its Tailscale IP).
4. Enter the pairing code and host ID from the host output, then tap
   **Connect**.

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

`pairing` also prints `mac` and `helper_port`, for typing into the phone by
hand when the beacon cannot be heard. Tell the host and the beacon that the
wake helper is off (the helper port is then `0`), or set another helper port:

```powershell
..\.venv\Scripts\python.exe -m remotecontrol pairing --helper-port 0
..\.venv\Scripts\python.exe -m remotecontrol pairing --helper-port 47822
```

Run the wake helper so a stopped host can be woken. It listens on the saved
`helper_port`:

```powershell
cd agent
..\.venv\Scripts\python.exe -m remotecontrol helper
```

A running helper follows the saved port. `pairing --helper-port N` moves it to
port `N` within a second, with no restart. With saved `0` (helper off) it keeps
the current socket. `helper --port N` fixes the port for that run and ignores
later saved changes. The helper starts only if the saved port is not `0`.

Useful host options (see `python -m remotecontrol host --help` for all of
them):

| Option | Default | Meaning |
|---|---|---|
| `--bind` | `127.0.0.1` | Address to listen on. Use `0.0.0.0` so other devices can connect. |
| `--port` | `47800` | UDP port. |
| `--fps` | `60` | Capture rate. |
| `--capture` | `auto` | `dxgis` (Windows), `mss` (X11), `synthetic` (tests). |
| `--injector` | `auto` | `win` (Windows), `x11`, `recording` (tests). |
| `--encoder` | `auto` | `auto`, `libx264`, or a hardware encoder name. |
| `--no-keep-awake` | off | Do not keep the laptop awake while the host runs. |
| `--helper-port` | saved value, `47822` | Wake helper port put in the LAN beacon; `0` = helper off. |
| `--no-lan-beacon` | off | Do not broadcast the LAN beacon (UDP 47821). |

The host binds to `127.0.0.1` by default. Always pass `--bind 0.0.0.0` when
the phone connects over the network. The included Startup shortcut does this.

Pairing data, the instance lock file and the host log live in
`%LOCALAPPDATA%\RemoteControl`.

### Running outside your home network

Install [Tailscale](https://tailscale.com/download) on the laptop and the
phone, sign both in to the same network, and use the laptop's `100.x.y.z`
address in the app.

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
# Python (65 tests: unit, security and loopback end-to-end)
cd agent
..\.venv\Scripts\python.exe -m pytest        # Windows
../.venv/bin/python -m pytest                # Linux and macOS

# Android JVM unit tests (protocol parity with the Python agent)
cd android
./gradlew testDebugUnitTest
```

Each change to the wire protocol needs regenerated test vectors:

```bash
cd agent
..\.venv\Scripts\python.exe tools/gen_vectors.py
```

Details and limits: [docs/TESTING.md](docs/TESTING.md).

## Security

- The host keeps one pairing token in `%LOCALAPPDATA%\RemoteControl\pairing.json`
  (owner-only on Linux and macOS). Treat the token like a password. Rotate it
  with `pairing --rotate` if it leaks.
- A host started with `--bind 0.0.0.0` is reachable by every device that can
  route to it. Run it only on networks you trust, or over Tailscale.
- The Windows setup adds an inbound UDP 47800 firewall rule. Remove it if you
  stop using the app.
- Failed pairing attempts are rate-limited: 10 failures from one IP within 60
  seconds block that IP for 60 seconds.
- The phone app blocks screenshots (`FLAG_SECURE`), has Android backup and
  cleartext traffic turned off, and stores pairing details with a key held in
  the Android Keystore.
- Known limits: no forward secrecy, no PAKE, and relay control messages are
  unauthenticated (payloads stay end-to-end encrypted).

Report a security issue privately as described in [SECURITY.md](SECURITY.md).

## Troubleshooting

| Problem | Check |
|---|---|
| Phone cannot find the laptop | Both devices must be on the same Wi-Fi network and the access point must not block broadcast or multicast traffic. The beacon uses UDP 47821. Older apps ignore the `mac` and `helper_port` fields at the end of the beacon. |
| `mac` is empty or `000000000000` | The host could not detect the adapter MAC. The beacon still works; only the Wake-on-LAN magic packet needs the MAC. Run `pairing` on the laptop to see it. |
| Wake cannot reach the helper | Check `helper_port` in the `pairing` output. `0` means the helper is off: run `pairing --helper-port 47822` to turn it back on. A running helper moves to the new port within a second; if it was started with `helper --port N`, restart it to use another port. |
| Phone cannot connect | Start the host with `--bind 0.0.0.0`, allow UDP 47800 inbound in Windows Firewall, and check the address shown in the PAIRING line. |
| "Pairing rejected" | The code does not match the host. Run `pairing` on the laptop, or `pairing --rotate` and enter the new code. |
| Host exits at once | Another host is already running. The instance lock allows one host per user. |
| Host does not start after login | Check `%LOCALAPPDATA%\RemoteControl\host.log`. Run `scripts/setup_windows.ps1` again to rebuild the Startup shortcut and the Python environment. |
| No video, black screen | Use the High preset, check `%LOCALAPPDATA%\RemoteControl\host.log`, and make sure the phone is on 5 GHz Wi-Fi for best results. |

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Protocol](docs/PROTOCOL.md)
- [Testing](docs/TESTING.md)
- [Changelog](CHANGELOG.md)
- [Wake-on-LAN plan](docs/WAKE_PLAN.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
