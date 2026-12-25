#!/usr/bin/env bash
# Build and run the RemoteControl test environment in a Linux VM without root.
#
#   scripts/test_env.sh setup            # download toolchain, emulator, X11 libs; create AVD
#   scripts/test_env.sh x11-start        # start Xvfb on :99 (virtual 1280x720 display)
#   scripts/test_env.sh emulator-start   # boot Android 11 emulator and join AndroidWifi
#   scripts/test_env.sh status
#   scripts/test_env.sh stop
#
# Everything is installed under $RC_TOOLS (default /tmp/rc-tools) and is not
# part of the repository. The workspace only keeps this script and the docs.
# Needs: Linux x86_64 with /dev/kvm, network access, ~6 GB free in $RC_TOOLS
# (tools + system image + AVD), and python3. No sudo.
set -euo pipefail

ROOT="${RC_TOOLS:-/tmp/rc-tools}"
SDK="$ROOT/sdk"
AVD_HOME="$ROOT/avd"
AVD_NAME="rc2"
XROOT="$ROOT/xroot"
EMU_PORT=5554
JAVA="$ROOT/jdk"
GRADLE="$ROOT/gradle-8.11.1"
ADB="$SDK/platform-tools/adb"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

log() { echo "[test_env] $*" >&2; }

tool_env() {
  export JAVA_HOME="$JAVA"
  export ANDROID_SDK_ROOT="$SDK" ANDROID_HOME="$SDK" ANDROID_AVD_HOME="$AVD_HOME"
  export PATH="$JAVA/bin:$SDK/platform-tools:$SDK/emulator:$PATH"
  export LD_LIBRARY_PATH="$XROOT/usr/lib/x86_64-linux-gnu:$XROOT/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  export PATH="$XROOT/usr/bin:$PATH"
}

install_java_gradle() {
  mkdir -p "$ROOT"
  if [ ! -x "$JAVA/bin/java" ]; then
    log "download JDK 17"
    curl -sSL -o "$ROOT/jdk17.tar.gz" "https://api.adoptium.net/v3/binary/latest/17/ga/linux/x64/jdk/hotspot/normal/eclipse"
    mkdir -p "$JAVA"
    tar -xzf "$ROOT/jdk17.tar.gz" -C "$JAVA" --strip-components=1
  fi
  if [ ! -x "$GRADLE/bin/gradle" ]; then
    log "download Gradle 8.11.1"
    curl -sSL -o "$ROOT/gradle.zip" "https://services.gradle.org/distributions/gradle-8.11.1-bin.zip"
    unzip -q -o "$ROOT/gradle.zip" -d "$ROOT"
  fi
}

install_android_sdk() {
  if [ ! -x "$SDK/cmdline-tools/latest/bin/sdkmanager" ]; then
    log "download Android command-line tools"
    curl -sSL -o "$ROOT/cmdline-tools.zip" "https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip"
    mkdir -p "$SDK/cmdline-tools"
    unzip -q -o "$ROOT/cmdline-tools.zip" -d "$SDK/cmdline-tools"
    rm -rf "$SDK/cmdline-tools/latest"
    mv "$SDK/cmdline-tools/cmdline-tools" "$SDK/cmdline-tools/latest"
  fi
  export JAVA_HOME="$JAVA"
  export PATH="$JAVA/bin:$PATH"
  local sdkmanager="$SDK/cmdline-tools/latest/bin/sdkmanager"
  if [ ! -d "$SDK/platforms/android-35" ]; then
    log "install Android platform 35, build-tools 35, platform-tools"
    yes | "$sdkmanager" --sdk_root="$SDK" --licenses >/dev/null 2>&1 || true
    "$sdkmanager" --sdk_root="$SDK" "platforms;android-35" "build-tools;35.0.0" "platform-tools" >/dev/null
  fi
  if [ ! -d "$SDK/emulator" ] || [ ! -d "$SDK/system-images/android-30/default/x86_64" ]; then
    log "install emulator and Android 11 (API 30) x86_64 system image (~4 GB unpacked)"
    yes | "$sdkmanager" --sdk_root="$SDK" "emulator" "system-images;android-30;default;x86_64" >/dev/null
  fi
}

create_avd() {
  export JAVA_HOME="$JAVA"
  export PATH="$JAVA/bin:$PATH"
  export ANDROID_SDK_ROOT="$SDK" ANDROID_HOME="$SDK" ANDROID_AVD_HOME="$AVD_HOME"
  mkdir -p "$AVD_HOME"
  local cfg="$AVD_HOME/$AVD_NAME.avd/config.ini"
  if [ ! -f "$cfg" ]; then
    log "create AVD $AVD_NAME"
    "$SDK/cmdline-tools/latest/bin/avdmanager" create avd -n "$AVD_NAME" \
      -k "system-images;android-30;default;x86_64" --device "pixel_2" --force </dev/null >/dev/null
  fi
  python3 - "$cfg" <<'PY'
import re, sys
p = sys.argv[1]
s = open(p).read()
vals = {
    "avd.id": "rc2", "avd.name": "rc2",
    "disk.dataPartition.size": "800M",
    "hw.ramSize": "1536M", "hw.cpu.ncore": "2",
    "hw.lcd.width": "720", "hw.lcd.height": "1280", "hw.lcd.density": "320",
    "hw.gpu.enabled": "yes", "hw.gpu.mode": "swiftshader_indirect",
    "hw.camera.back": "none", "hw.camera.front": "none",
    "hw.audioInput": "no", "hw.audioOutput": "no",
}
for k, v in vals.items():
    pat = r"^" + re.escape(k) + r"\s*=.*$"
    if re.search(pat, s, re.M):
        s = re.sub(pat, f"{k}={v}", s, flags=re.M)
    else:
        s += f"\n{k}={v}\n"
open(p, "w").write(s)
PY
  # Emulator 37 forces a 6 GiB userdata partition (and asks for 7.2 GiB free)
  # only when userdata-qemu.img does not exist yet. Pre-create a small ext4
  # image so first boot skips that rule. See docs/TEST_ENV.md.
  local ud="$AVD_HOME/$AVD_NAME.avd/userdata-qemu.img"
  if [ ! -f "$ud" ]; then
    log "create 800 MB ext4 userdata image"
    rm -f "$ud" "$ud".qcow2 "$AVD_HOME/$AVD_NAME.avd/cache.img"*
    truncate -s 800M "$ud"
    (mke2fs -t ext4 -L data -F -q "$ud" >/dev/null 2>&1 || mkfs.ext4 -L data -F -q "$ud" >/dev/null)
  fi
}

install_x11() {
  local aptroot="$ROOT/apt"
  mkdir -p "$aptroot/lists/partial" "$aptroot/cache/archives/partial" "$aptroot/state"
  local opt=(-o "Dir::State=$aptroot/state" -o "Dir::State::lists=$aptroot/lists"
             -o "Dir::Cache=$aptroot/cache" -o "APT::Sandbox::User=$(id -un)")
  if [ ! -f "$XROOT/usr/bin/Xvfb" ]; then
    log "download Xvfb, xdotool, xev and X libraries into $XROOT (extracted, no root)"
    apt-get "${opt[@]}" update >/dev/null
    apt-get "${opt[@]}" -o Debug::NoLocking=true install --download-only -y --no-install-recommends \
      xvfb xdotool x11-xkb-utils xkb-data x11-utils \
      libxcb-render0 libxcb-shape0 libxcb-xinerama0 libxcb-icccm4 libxcb-image0 \
      libxcb-keysyms1 libxcb-xkb1 libxcb-util1 >/dev/null
    mkdir -p "$XROOT"
    for f in "$aptroot"/cache/archives/*.deb; do dpkg-deb -x "$f" "$XROOT"; done
    # mss loads unversioned names through ctypes (libxcb.so, libxcb-randr.so, ...).
    (cd "$XROOT/usr/lib/x86_64-linux-gnu" && for f in lib*.so.*; do
      base="${f%%.so.*}"; [ -e "$base.so" ] || ln -s "$f" "$base.so"; done)
  fi
  mkdir -p /tmp/.X11-unix
  # Xvfb runs xkbcomp from the hardcoded path /usr/bin/xkbcomp. We have no root,
  # so inside a user+mount namespace we overlay /usr/bin and add a symlink.
  cat > "$ROOT/start_xvfb.sh" <<EOF
#!/bin/bash
set -e
R=$XROOT
export LD_LIBRARY_PATH=\$R/usr/lib/x86_64-linux-gnu:\$R/lib/x86_64-linux-gnu
export PATH=\$R/usr/bin:\$PATH
mkdir -p /tmp/rc-tools/nm
mount -t tmpfs tmpfs /tmp/rc-tools/nm 2>/dev/null || true
mkdir -p /tmp/rc-tools/nm/upper /tmp/rc-tools/nm/work /tmp/rc-tools/nm/merged
mount -t overlay overlay -o lowerdir=/usr/bin,upperdir=/tmp/rc-tools/nm/upper,workdir=/tmp/rc-tools/nm/work /tmp/rc-tools/nm/merged
ln -sf \$R/usr/bin/xkbcomp /tmp/rc-tools/nm/merged/xkbcomp
mount --bind /tmp/rc-tools/nm/merged /usr/bin
exec Xvfb :99 -screen 0 1280x720x24 -ac -nolisten tcp -xkbdir \$R/usr/share/X11/xkb
EOF
  chmod +x "$ROOT/start_xvfb.sh"
}

setup() {
  install_java_gradle
  install_android_sdk
  create_avd
  install_x11
  log "install Python deps (including mss for X11 capture)"
  (cd "$REPO" && python3 -m venv .venv >/dev/null 2>&1 || true)
  "$REPO/.venv/bin/pip" install -q -r "$REPO/agent/requirements.txt" mss
  log "setup done: $ROOT"
}

x11_start() {
  if pgrep -x Xvfb >/dev/null; then log "Xvfb already running"; return; fi
  nohup unshare -rm "$ROOT/start_xvfb.sh" > "$ROOT/xvfb.log" 2>&1 &
  for _ in $(seq 1 20); do
    if DISPLAY=:99 LD_LIBRARY_PATH="$XROOT/usr/lib/x86_64-linux-gnu" "$XROOT/usr/bin/xdotool" getdisplaygeometry >/dev/null 2>&1; then
      log "Xvfb :99 ready"; return
    fi
    sleep 0.5
  done
  log "Xvfb did not start; see $ROOT/xvfb.log"; exit 1
}

emulator_start() {
  tool_env
  if "$ADB" devices | grep -q "emulator-$EMU_PORT[[:space:]]*device"; then
    log "emulator already running"; return
  fi
  nohup "$SDK/emulator/emulator" -avd "$AVD_NAME" -no-window -no-audio -no-boot-anim \
    -no-snapshot -gpu swiftshader_indirect -cores 2 -port "$EMU_PORT" \
    > "$ROOT/emu.log" 2>&1 &
  echo $! > "$ROOT/emu.pid"
  local adb="$ADB -s emulator-$EMU_PORT"
  log "booting emulator (2-5 minutes on 2 vCPU)"
  for _ in $(seq 1 90); do
    if [ "$("$adb" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = "1" ]; then break; fi
    sleep 5
  done
  if [ "$("$adb" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" != "1" ]; then
    log "emulator boot timeout; see $ROOT/emu.log"; exit 1
  fi
  # The default image boots with mobile data down. Join the emulator's virtual
  # Wi-Fi instead; the app then reaches the host at 10.0.2.2.
  "$adb" shell cmd wifi connect-network AndroidWifi open >/dev/null 2>&1 || true
  for _ in $(seq 1 20); do
    if "$adb" shell ping -c 1 -W 2 10.0.2.2 >/dev/null 2>&1; then break; fi
    sleep 2
  done
  "$adb" shell ping -c 1 -W 2 10.0.2.2 >/dev/null 2>&1 || { log "no guest network"; exit 1; }
  log "emulator ready (Android $( "$adb" shell getprop ro.build.version.release | tr -d '\r'))"
  log "start the host with --bind 0.0.0.0 and connect the app to 10.0.2.2"
}

status() {
  tool_env
  echo "Xvfb:      $(pgrep -x Xvfb >/dev/null && echo running || echo stopped)"
  [ -x "$ADB" ] && "$ADB" devices | tail -n +2 | sed 's/^/adb:       /'
  ls -l "$SDK/platform-tools/adb" 2>/dev/null >/dev/null || true
  echo "toolchain: $ROOT"
}

stop() {
  tool_env
  [ -x "$ADB" ] && "$ADB" -s emulator-$EMU_PORT emu kill >/dev/null 2>&1 || true
  [ -f "$ROOT/emu.pid" ] && kill "$(cat "$ROOT/emu.pid")" 2>/dev/null || true
  pkill -x Xvfb 2>/dev/null || true
  log "stopped emulator and Xvfb (host/client processes: stop those yourself)"
}

cmd="${1:-}"
case "$cmd" in
  setup) setup ;;
  x11-start) x11_start ;;
  emulator-start) emulator_start ;;
  status) status ;;
  stop) stop ;;
  *) echo "usage: $0 {setup|x11-start|emulator-start|status|stop}" >&2; exit 2 ;;
esac
