# RemoteControl

An Android app that controls a laptop over UDP with low latency. This repository holds the working prototype: a Python laptop agent, a native Android client (landscape, direct touch: tap anywhere on the video clicks that point on the laptop), a UDP relay, tests and measured results.

The full design and the evidence behind it are in [docs/PLAN.md](docs/PLAN.md) and [docs/RESEARCH.md](docs/RESEARCH.md). Future ideas and the backlog are in [docs/IDEAS.md](docs/IDEAS.md).

## What is in the box

| Path | What it is | State |
|---|---|---|
| `agent/remotecontrol/` | Laptop agent + reference phone client in Python | Runs and tested in the sandbox |
| `agent/tests/` | 47 automated tests (unit + loopback end-to-end) | All pass |
| `agent/bench/` | Latency benchmark, two-process demo, network emulator demo | Ran; results in `docs/RESULTS.md` |
| `agent/tools/netem_proxy.py` | UDP delay/jitter/loss emulator | Ran |
| `android/` | Native Android app (Kotlin, no third-party libraries) | **Runs on the API 30 emulator**; not yet on a real phone |
| `scripts/test_env.sh` | Builds Xvfb, Android emulator and X11 rigs in `/tmp` without root | Ran here; see `docs/TEST_ENV.md` |
| `docs/` | Plan, research, protocol, decisions, tests, status, results, test environment | Current |
| `docs/results/` | Raw benchmark JSON, demo output, decoded frame, Android emulator screenshot, netem report, test summary | Proof artifacts |
| `artifacts/remotecontrol-debug.apk` | Built Android debug APK (2.5 MB) | Installed and run on the emulator |

## Quick start (laptop agent + reference client)

```bash
cd agent
python3 -m venv ../.venv && ../.venv/bin/pip install -r requirements.txt

# Terminal 1: start the laptop agent. It prints a PAIRING line.
../.venv/bin/python -m remotecontrol host --port 47800 --width 1280 --height 720 --fps 60

# Terminal 2: connect the reference client with the code and host id from that line.
../.venv/bin/python -m remotecontrol client --host 127.0.0.1 --port 47800 \
    --code 123456 --host-id 0123456789abcdef --duration 6
```

Do not use the same 6-digit code in a real deployment; the agent generates a random one when `--code` is empty.

## Quick start (Android)

Build: see [android/README.md](android/README.md). Install the APK, start the agent on the laptop, type the laptop address, port, code and host id, then connect. The app saves these details (encrypted with an Android Keystore key) and fills them in next time.

## Saved pairing and auto-start (Windows)

The host keeps its host id and pairing code in `%LOCALAPPDATA%\RemoteControl\pairing.json` and reuses them on every start. The pairing code is a long-lived secret now; see `docs/DECISIONS.md` D-018.

```bash
cd agent
../.venv/Scripts/python.exe -m remotecontrol pairing           # show host id + code
../.venv/Scripts/python.exe -m remotecontrol pairing --rotate  # new code; a running host picks it up in ~1 s
```

To start the host at Windows login without a window, put a shortcut to `scripts\host_hidden.vbs` in the Startup folder (`Win+R` -> `shell:startup`). The launcher runs `scripts\start_host.cmd`, which binds `0.0.0.0:47800` and appends output to `%LOCALAPPDATA%\RemoteControl\host.log`. Do not start a second host on the same port.

## Checks

```bash
cd agent
../.venv/bin/python -m pytest            # 47 tests
../.venv/bin/python bench/latency_bench.py --width 1280 --height 720 --fps 60 --duration 6
../.venv/bin/python bench/interprocess_demo.py --port 47810 --duration 4
../.venv/bin/python bench/netem_demo.py --port 47840 --delay-ms 20 --jitter-ms 5 --loss 0.002

# Android: 11 JVM tests + debug APK (needs JDK 17 and Android SDK 35)
cd ../android && gradle assembleDebug testDebugUnitTest
```

The local test rigs (virtual X11 desktop, Android 11 emulator, UDP network emulator) are described in [docs/TEST_ENV.md](docs/TEST_ENV.md). `scripts/test_env.sh setup` recreates them in `/tmp`.

## Troubleshooting

**The phone cannot connect to the laptop.**
Check that both devices are on the same network, or that both are signed in to the same Tailscale network. A phone on mobile data cannot reach a laptop on home Wi-Fi without a relay or Tailscale. Confirm the IP address the app uses is the laptop's current address (`ipconfig` on Windows).

**The screen stays black and no video arrives.**
The Windows firewall may be blocking the UDP port. Allow inbound UDP on port `47800` for the Python process, or run the host once as Administrator to accept the firewall prompt. Check `%LOCALAPPDATA%\RemoteControl\host.log` for the bind line.

**Pairing fails with a wrong code or host id.**
Run `python -m remotecontrol pairing` on the laptop to print the current host id and code. If the code was rotated, reconnect with the new code; a running host picks up a rotated code in about one second.

**The host exits with `address already in use`.**
Another host is already running on port `47800`. Stop it first (`Get-Process python | Stop-Process` on Windows), then start one host only.

**Video is slow or stutters.**
Reduce the frame size or rate (`--width`, `--height`, `--fps`), and check for a weak Wi-Fi link. On a busy network, the UDP relay adds latency; see `docs/RESULTS.md` for measured numbers on a clean link.

## Known limits (read this before trusting it)

- The Python agent uses **software** H.264 (libx264) because the build sandbox has no GPU and no Windows. The Windows DXGI capture and SendInput code is written but **not run**. Hardware encoding (NVENC/Quick Sync/AMF) is the next step for the real product.
- The Android APK runs on an **Android 11 emulator with a software decoder** (640x360 at 15 fps). It was **not run on a real phone**. Vendor low-latency decode, touch feel and Android 14/15 foreground-service rules are unverified.
- The pairing code is a 128-bit random token by default (PBKDF2-SHA256, 600k rounds). Still missing before release: forward secrecy, a PAKE or QR pairing, token rotation while the host runs, and authentication for relay control messages. See `docs/DECISIONS.md` D-004 and D-015.
- The relay does rendezvous and forwarding; NAT hole punching is designed but not implemented yet.
