"""Private mode: blank the laptop screen and mute sound while the phone controls it.

Windows and Linux for the visible part. The screen shows a black always-on-top
window with a clear note and a stop button. On Windows the mute key toggles the
current audio state, so the same toggle on exit restores the first state. On
Linux the mute uses `pactl` (then `amixer` if `pactl` is missing) and unmutes
with the same tool. Other systems still track the on/off state so the phone
sees the toggle, but no window or mute is made.

No new package: tkinter and ctypes are in the Python standard library.
"""
from __future__ import annotations

import subprocess
import sys
import threading

PRIVATE_TITLE = "RemoteControl: private mode"
PRIVATE_NOTE = "You are being controlled"


class PrivateMode:
    """Tracks the private-mode on/off state and drives the screen and mute."""

    def __init__(self, blanker=None, muter=None, on_change=None):
        self._lock = threading.Lock()
        self._active = False
        self._blanker = blanker if blanker is not None else _default_blanker()
        self._muter = muter if muter is not None else _default_muter()
        self._on_change = on_change
        self._muted = False
        self._blanked = False

    @property
    def active(self) -> bool:
        return self._active

    def set(self, on: bool) -> bool:
        """Turn private mode on or off. Returns True when the state changed."""
        on = bool(on)
        with self._lock:
            if on == self._active:
                return False
            self._active = on
            if on:
                self._start_locked()
            else:
                self._stop_locked()
        if self._on_change is not None:
            self._on_change(on)
        return True

    def close(self) -> None:
        self.set(False)

    def _start_locked(self) -> None:
        try:
            self._blanker.start(self._user_stop)
            self._blanked = True
        except Exception:
            self._blanked = False
        try:
            self._muter(True)
            self._muted = True
        except Exception:
            self._muted = False

    def _stop_locked(self) -> None:
        if self._muted:
            try:
                self._muter(False)
            except Exception:
                pass
            self._muted = False
        if self._blanked:
            try:
                self._blanker.hide()
            except Exception:
                pass
            self._blanked = False

    def _user_stop(self) -> None:
        """Stop button in the private window: leave private mode."""
        self.set(False)


class _NoBlanker:
    """Used on systems without a screen blanking backend."""

    def start(self, stop_cb) -> None:
        pass

    def hide(self) -> None:
        pass


class _TkBlanker:
    """Full-screen black tkinter window with a note and a stop button.

    Every tkinter call runs on the Tk thread (rc-private). Other threads only
    set a stop flag; the Tk thread checks the flag and closes the window
    itself. A Tk call from another thread crashes the whole process.
    """

    POLL_MS = 50

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._ready = threading.Event()

    def start(self, stop_cb) -> None:
        old = self._thread
        if old is not None and old is not threading.current_thread():
            # A window that is still open: ask it to close and wait for it.
            self._stop.set()
            old.join(timeout=2.0)
        self._stop = threading.Event()
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run, args=(stop_cb, self._stop), daemon=True,
            name="rc-private",
        )
        self._thread.start()
        self._ready.wait(2.0)

    def _run(self, stop_cb, stop: threading.Event) -> None:
        import tkinter as tk

        root = tk.Tk()
        root.title(PRIVATE_TITLE)
        root.configure(bg="black")
        try:
            root.attributes("-fullscreen", True)
            root.attributes("-topmost", True)
        except Exception:
            pass
        # Closing the window with Alt+F4 or the X button also stops private mode.
        root.protocol("WM_DELETE_WINDOW", stop_cb)
        label = tk.Label(
            root,
            text=PRIVATE_NOTE,
            fg="white",
            bg="black",
            font=("Segoe UI", 28),
        )
        label.pack(expand=True)
        tk.Button(
            root,
            text="Stop private mode",
            command=stop_cb,
            font=("Segoe UI", 14),
        ).pack(pady=32)

        def close_when_asked(win) -> None:
            # Runs on the Tk thread only. The window is passed as an argument,
            # not captured: a closure that holds the root keeps it alive in a
            # reference cycle, and it is then freed by the garbage collector on
            # another thread, which again aborts the process (Tcl_AsyncDelete).
            if stop.is_set():
                try:
                    win.destroy()
                except Exception:
                    pass
                return
            try:
                win.after(self.POLL_MS, close_when_asked, win)
            except Exception:
                pass

        root.after(self.POLL_MS, close_when_asked, root)
        self._ready.set()
        try:
            root.mainloop()
        except Exception:
            pass
        # tkinter keeps a module-level reference to the default root. Drop it
        # here so the Tcl interpreter is freed on the Tk thread. Freed later on
        # another thread, it aborts the process (Tcl_AsyncDelete).
        if getattr(tk, "_default_root", None) is root:
            tk._default_root = None

    def hide(self) -> None:
        # No tkinter call here: only the Tk thread may touch Tk objects.
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
            self._thread = None


class _WinMute:
    """Toggles the Windows master mute key. Two toggles restore the state."""

    VK_VOLUME_MUTE = 0xAD
    KEYEVENTF_KEYUP = 0x0002

    def __call__(self, on: bool) -> None:
        if sys.platform != "win32":
            return
        import ctypes

        user32 = ctypes.windll.user32
        user32.keybd_event(self.VK_VOLUME_MUTE, 0, 0, 0)
        user32.keybd_event(self.VK_VOLUME_MUTE, 0, self.KEYEVENTF_KEYUP, 0)


class _LinuxMute:
    """Mutes the default PulseAudio/PipeWire sink, else the ALSA Master switch.

    `pactl` mutes the sink, which no ALSA switch covers, so exit must use the
    same tool to unmute. If no tool works the state still changes and host.log
gets one line, so a session over SSH keeps its state.
    """

    def __init__(self, run=None) -> None:
        self._run = run if run is not None else _run_command

    @staticmethod
    def _commands(on: bool) -> list[tuple[str, list[str]]]:
        if on:
            return [
                ("pactl", ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"]),
                ("amixer", ["amixer", "-q", "sset", "Master", "mute"]),
            ]
        return [
            ("pactl", ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"]),
            ("amixer", ["amixer", "-q", "sset", "Master", "unmute"]),
        ]

    def __call__(self, on: bool) -> None:
        last_error = ""
        for tool, args in self._commands(on):
            try:
                proc = self._run(args)
            except FileNotFoundError:
                last_error = f"{tool} not found"
                continue
            except Exception as exc:
                last_error = f"{tool} failed: {exc!r}"
                continue
            code = getattr(proc, "returncode", 0)
            if code in (0, None):
                return
            last_error = f"{tool} failed with code {code}"
        _log_problem(f"private mode mute: {last_error or 'no audio tool'}; sound is not muted")


def _run_command(args: list[str]):
    return subprocess.run(args, capture_output=True, check=False)


def _log_problem(message: str) -> None:
    """Print a private mode problem and also append it to host.log."""
    line = f"[host] {message}"
    print(line, flush=True)
    try:
        from .__main__ import host_log_path

        path = host_log_path()
        already = getattr(getattr(sys.stdout, "_log", None), "name", None)
        if already and str(already) == str(path):
            return  # the stdout log tee already writes host.log
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as log:
            log.write(line + "\n")
    except Exception:
        pass


def _default_blanker():
    if sys.platform in ("win32", "linux"):
        try:
            import tkinter  # noqa: F401
        except Exception:
            return _NoBlanker()
        return _TkBlanker()
    return _NoBlanker()


def _default_muter():
    if sys.platform == "win32":
        return _WinMute()
    if sys.platform.startswith("linux"):
        return _LinuxMute()
    return lambda on: None
