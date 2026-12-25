# Test environment (no root, Linux VM)

This sandbox has no phone, no Windows and no display. To test more than unit
tests, we built three local rigs:

| Rig | What it gives us | What it proves | What it does not prove |
|---|---|---|---|
| Virtual X11 desktop (`Xvfb :99`) | A real X server with capture and input | `MssCapture` and `X11Xdotool` work against a real display | A real desktop, real mouse feel |
| Android 11 emulator (API 30, x86_64, KVM) | A real Android system with MediaCodec and SurfaceView | The APK installs, connects, decodes H.264, renders, shows stats, sends touch/text/key input | Real phone hardware, vendor low-latency decoders, Android 14/15 foreground-service rules, real Wi-Fi |
| UDP network emulator (`tools/netem_proxy.py`) | Delay, jitter, loss, reordering on real UDP sockets | The protocol handles a slow, jittery, lossy link and recovers | Real Wi-Fi, NAT, internet paths |

Everything lives in `/tmp/rc-tools` (about 6 GB). The workspace holds the
recreation script [scripts/test_env.sh](../scripts/test_env.sh) and the results
in [docs/results/](results/). `setup` downloads the JDK, Android SDK, emulator,
API 30 image, and X11 packages. No sudo is needed.

```bash
scripts/test_env.sh setup           # once per fresh VM (10-15 min, ~6 GB in /tmp)
scripts/test_env.sh x11-start       # Xvfb :99 at 1280x720
scripts/test_env.sh emulator-start  # boot Android, join AndroidWifi
scripts/test_env.sh status
```

## 1. Virtual X11 desktop

We cannot install packages as root, so X11 tools are unpacked from Ubuntu
`.deb` files into `/tmp/rc-tools/xroot` and used through `LD_LIBRARY_PATH`.
Two details make it work:

- **xkbcomp path.** `Xvfb` runs `/usr/bin/xkbcomp` from a hardcoded path. We
  have no root, so `start_xvfb.sh` starts a user + mount namespace with
  `unshare -rm`, overlays `/usr/bin` with a symlink to the extracted `xkbcomp`,
  then runs `Xvfb :99 -screen 0 1280x720x24 -ac -nolisten tcp`.
- **mss libraries.** `mss` loads unversioned names (`libxcb.so`,
  `libxcb-randr.so`, ...) through `ctypes`. `setup` makes those symlinks in
  the extracted lib folder.

Run the agent against the virtual display:

```bash
export DISPLAY=:99
export LD_LIBRARY_PATH=/tmp/rc-tools/xroot/usr/lib/x86_64-linux-gnu
export PATH=/tmp/rc-tools/xroot/usr/bin:$PATH
cd agent
../.venv/bin/python -m remotecontrol host --port 47820 --width 1280 --height 720 \
    --fps 60 --capture mss --injector x11 --code 123456 --duration 20
# second terminal, same env:
../.venv/bin/python -m remotecontrol client --host 127.0.0.1 --port 47820 \
    --code 123456 --host-id <from PAIRING line> --duration 4
```

What was observed: the host captured the real Xvfb framebuffer through `mss`,
the client received 115 frames with 0 drops, 40 inputs were applied, the
pointer moved via `xdotool` (checked with `xdotool getmouselocation`), and
`xev` received injected key events. The decoded frame is
`docs/results/x11_frame.ppm`-equivalent (the client can save it with
`--save-frame`).

## 2. Android 11 emulator

Emulator setup: Android 11 (API 30, `default;x86_64`), 720x1280 at 320 dpi,
2 cores, 1536 MB RAM, SwiftShader GPU (`-gpu swiftshader_indirect`),
`-no-window -no-audio -no-boot-anim -no-snapshot`. KVM is available in this VM
(`/dev/kvm`, `emulator -accel-check` says usable).

Three problems and their fixes:

1. **Emulator 37 forces a 6 GiB userdata partition.** On the first boot of any
   API >= 24 image it raises `disk.dataPartition.size` to 6 GiB and refuses to
   start unless 7.37 GiB are free at the AVD folder. The 2 vCPU VM only has
   about 3 GiB free in `/tmp`. Fix: pre-create `userdata-qemu.img` as an
   800 MB ext4 image and keep `disk.dataPartition.size=800M` in `config.ini`.
   The emulator then treats it as an existing device and skips both the 6 GiB
   rule and the free-space check.
2. **Mobile data starts down.** The guest gets `radio0` with `10.0.2.15` but no
   route, and `Sending to 10.0.2.2` fails with `ENETUNREACH`. Fix:
   `adb shell cmd wifi connect-network AndroidWifi open` and wait for
   `wlan0` to get `10.0.2.16`. Then `ping 10.0.2.2` works and the app can reach
   the host at `10.0.2.2`.
3. **Non-exported SessionActivity.** `adb shell am start .../.SessionActivity`
   is rejected (good: it is not exported). The test drives the real UI through
   `MainActivity` with `adb shell input tap/text`, and reads the stats overlay
   from `adb exec-out screencap -p`. `scripts/android_ui_connect.py` does the
   form filling reliably: it reads bounds from `uiautomator dump`, taps, checks
   focus, types, checks the text, hides the keyboard, taps CONNECT and waits
   for `SessionActivity`. It also taps "Wait" on a "System UI isn't responding"
   dialog when the slow emulator shows one.
4. **Memory.** Gradle and the emulator together can exhaust the 3.8 GiB RAM.
   Stop the emulator before a Gradle build (`adb emu kill`), then boot it again.

Run flow:

```bash
scripts/test_env.sh emulator-start
adb install -r artifacts/remotecontrol-debug.apk
# host: synthetic capture, recording injector, 15 fps is what the software
# decoder in the emulator can hold without frame loss
cd agent && ../.venv/bin/python -m remotecontrol host --bind 0.0.0.0 --port 47800 \
    --width 640 --height 360 --fps 15 --capture synthetic --injector recording
# second terminal: fill the form and open the session (host id from PAIRING line)
python3 scripts/android_ui_connect.py --host 10.0.2.2 --port 47800 \
    --code 123456 --host-id <host id>
```

What was observed (screenshots: `docs/results/android_session.png` stable,
`docs/results/android_input.png` after input):

- APK installs, form validates and opens the session, handshake succeeds over
  the emulator NAT (`10.0.2.2`), H.264 is decoded by
  `OMX.android.goldfish.h264.decoder` and drawn in the `SurfaceView`.
- The stats overlay shows live fps, drops, keyframes, ping, input RTT,
  decode p50, e2e p50 and cursor echoes. Stable run: 14.6-16.6 fps, 0 dropped,
  decode p50 2.85-3.29 ms, e2e p50 9.96-12.09 ms, 1 keyframe request in 31 s.
- Touch swipe, tap, text send and Esc all arrive at the host
  (`inputs_applied` 8, duplicates deduplicated); cursor echoes reach the app.
- The foreground service starts with the session (`isForeground=true`).

Limits: the emulator uses the software `goldfish` H.264 decoder on 2 vCPUs.
It holds 640x360 at 15 fps (decode p50 about 3 ms) but cannot hold 30 fps at
720p in this VM, so throughput numbers here are not phone numbers. The
emulator is API 30; Android 14/15 `connectedDevice` foreground-service rules
are still untested. Input RTT measured on the emulator (about 120 ms) reflects
emulator CPU stalls, not the network.

## 3. UDP network emulator

`agent/tools/netem_proxy.py` is a small UDP proxy with one-way delay, uniform
jitter, loss and (by jitter) reordering. `agent/bench/netem_demo.py` starts a
host process, the proxy and a client process, then prints all three reports.

```bash
cd agent
../.venv/bin/python bench/netem_demo.py --port 47840 --duration 5 \
    --delay-ms 20 --jitter-ms 5 --loss 0.002 --seed 7
```

A 20 ms one-way delay approximates a decent Wi-Fi hop (about 40 ms RTT);
0.2% datagram loss is a poor link. Results are in the project's test logs (not included).

## What is still untested

- A real Android phone: MediaCodec low-latency support per vendor, glass-to-glass
  latency, touch feel, screen lock and Android 14/15 foreground-service limits.
- Windows capture (DXGI) and input (SendInput).
- Hardware H.264 (NVENC, Quick Sync, AMF, VideoToolbox).
- Real Wi-Fi, internet, NAT traversal and hole punching.
- Camera-based glass-to-glass measurement.
