#!/usr/bin/env python3
"""Fill the Android app's connect form through adb and open the session.

    python3 scripts/android_ui_connect.py --host 10.0.2.2 --port 47800 \
        --code 123456 --host-id 0123456789abcdef

Uses only `adb shell input` and `uiautomator dump`. SessionActivity is not
exported, so the test goes through MainActivity like a user. The script clears
app data first, then for each field: reads the current bounds from the UI dump,
taps, checks focus, types, and checks the text. This makes it robust when the
emulator is slow or the keyboard scrolls the form.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

PKG = "com.example.remotecontrol"
PREFIX = PKG + ":id/"


class Adb:
    def __init__(self, serial: str) -> None:
        self.base = ["adb", "-s", serial]

    def run(self, *args: str, timeout: float = 40.0, check: bool = True) -> str:
        r = subprocess.run([*self.base, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        if check and r.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args)} failed: {r.stderr.strip()}")
        return r.stdout

    def shell(self, *args: str, timeout: float = 40.0, check: bool = True) -> str:
        return self.run("shell", *args, timeout=timeout, check=check)

    def dump(self) -> dict:
        for _ in range(2):
            for _ in range(5):
                out = self.shell("uiautomator", "dump", "/sdcard/ui.xml", check=False)
                if "dumped" in out:
                    break
                time.sleep(1.0)
            xml = self.shell("cat", "/sdcard/ui.xml")
            root = ET.fromstring(xml)
            nodes = {}
            wait_xy = None
            for n in root.iter("node"):
                rid = n.get("resource-id", "")
                # A slow emulator shows "System UI isn't responding". Tap Wait.
                if rid == "android:id/aerr_wait":
                    wait_xy = bounds_center(n.get("bounds", ""))
                if rid.startswith(PREFIX):
                    nodes[rid[len(PREFIX):]] = {
                        "text": n.get("text", ""),
                        "bounds": n.get("bounds", ""),
                        "focused": n.get("focused") == "true",
                    }
            if wait_xy is None:
                return nodes
            print("  dismissing ANR dialog (Wait)", file=sys.stderr)
            self.tap(*wait_xy)
            time.sleep(2.0)
        raise RuntimeError("UI kept showing an ANR dialog")

    def tap(self, x: int, y: int) -> None:
        self.shell("input", "tap", str(x), str(y))

    def keyevent(self, code: int) -> None:
        self.shell("input", "keyevent", str(code))

    def text(self, value: str) -> None:
        # adb input text uses %s for spaces; our values have none.
        self.shell("input", "text", value.replace(" ", "%s"))

    def resumed(self) -> str:
        out = self.shell("dumpsys", "activity", "activities", check=False)
        m = re.search(r"(?:mResumedActivity|topResumedActivity|ResumedActivity):.*? ([\w.]+/[\w.$]+)", out)
        return m.group(1) if m else ""


def bounds_center(bounds: str) -> tuple[int, int]:
    m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
    if not m:
        raise ValueError(f"bad bounds {bounds!r}")
    x1, y1, x2, y2 = map(int, m.groups())
    return (x1 + x2) // 2, (y1 + y2) // 2


def hide_keyboard(adb: Adb) -> None:
    # The soft keyboard shrinks the window and can cover the next field, so a
    # tap at its old bounds misses. Hide the keyboard first when it is shown.
    if "mInputShown=true" in adb.shell("dumpsys", "input_method", check=False):
        adb.keyevent(4)
        time.sleep(1.0)


def fill(adb: Adb, field: str, value: str, verify_visible: bool = True) -> None:
    for attempt in range(1, 6):
        hide_keyboard(adb)
        nodes = adb.dump()
        if field not in nodes:
            raise RuntimeError(f"{field} not on screen")
        x, y = bounds_center(nodes[field]["bounds"])
        adb.tap(x, y)
        time.sleep(1.5)
        nodes = adb.dump()
        if nodes.get(field, {}).get("focused"):
            adb.text(value)
            time.sleep(1.5)
            nodes = adb.dump()
            if nodes.get(field, {}).get("text") == value:
                print(f"  {field} = {value}")
                return
            print(f"  {field}: retry (text is {nodes.get(field, {}).get('text')!r})", file=sys.stderr)
            # Clear the field for the next attempt.
            for _ in range(len(nodes.get(field, {}).get("text", "")) + 2):
                adb.keyevent(67)
        else:
            time.sleep(1.0)
        print(f"  {field}: retry {attempt}", file=sys.stderr)
    raise RuntimeError(f"could not fill {field}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", default="emulator-5554")
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, default=47800)
    ap.add_argument("--code", required=True)
    ap.add_argument("--host-id", required=True, dest="host_id")
    ap.add_argument("--no-clear", action="store_true")
    args = ap.parse_args(argv)

    adb = Adb(args.serial)
    if not args.no_clear:
        adb.shell("pm", "clear", PKG, check=False)
        time.sleep(1.5)
    adb.shell("am", "start", "-n", f"{PKG}/.MainActivity")
    time.sleep(4.0)
    if "MainActivity" not in adb.resumed():
        raise RuntimeError(f"MainActivity is not in front: {adb.resumed()!r}")

    fill(adb, "hostInput", args.host)
    nodes = adb.dump()
    if nodes.get("portInput", {}).get("text") != str(args.port):
        fill(adb, "portInput", str(args.port))
    fill(adb, "codeInput", args.code)
    # The advanced fields (host id, MAC, helper port) start folded. Open them first.
    hide_keyboard(adb)
    nodes = adb.dump()
    tx, ty = bounds_center(nodes["advancedToggle"]["bounds"])
    adb.tap(tx, ty)
    time.sleep(1.5)
    fill(adb, "hostIdInput", args.host_id)

    # Hide the keyboard. If it is already hidden, BACK would leave the app, so
    # check first.
    shown = "mInputShown=true" in adb.shell("dumpsys", "input_method", check=False)
    if shown:
        adb.keyevent(4)
        time.sleep(1.5)
    if "MainActivity" not in adb.resumed():
        raise RuntimeError(f"left MainActivity after hiding keyboard: {adb.resumed()!r}")
    # The advanced section pushes Connect below the fold on a small screen.
    # Scroll the form down until the button is inside the screen.
    screen_h = 0
    m = re.search(r"Physical size: (\d+)x(\d+)", adb.shell("wm", "size", check=False))
    if m:
        screen_h = int(m.group(2))
    nodes = adb.dump()
    for _ in range(8):
        if "connectButton" in nodes:
            _, y = bounds_center(nodes["connectButton"]["bounds"])
            if screen_h == 0 or y < screen_h - 40:
                break
        adb.shell("input", "swipe", "360", "1000", "360", "500", "300")
        time.sleep(1.0)
        nodes = adb.dump()
    x, y = bounds_center(nodes["connectButton"]["bounds"])
    adb.tap(x, y)
    for _ in range(12):
        time.sleep(1.0)
        if "SessionActivity" in adb.resumed():
            print("SessionActivity is in front")
            return 0
    raise RuntimeError(f"SessionActivity did not open: {adb.resumed()!r}")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"android_ui_connect: {exc}", file=sys.stderr)
        raise SystemExit(1)
