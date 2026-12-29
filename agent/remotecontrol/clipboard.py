"""Read and write the laptop clipboard for the clipboard text packets.

Clipboard text is copied as plain text only (no images or files). The phone
sends `T_CLIPBOARD_SET` (text to paste on the laptop) and `T_CLIPBOARD_GET`
(ask for the laptop clipboard). The host answers `T_CLIPBOARD_GET` with
`T_CLIPBOARD_DATA` (status byte + text). The limit is 8192 UTF-8 bytes; longer
text is cut on a character boundary (see docs/PROTOCOL.md).

Backends:
  WindowsClipboard  : user32 OpenClipboard / GetClipboardData / SetClipboardData
  X11Clipboard      : xclip -selection clipboard -o / -i (needs xclip)
  WaylandClipboard  : wl-paste / wl-copy (needs wl-copy and wl-paste)
  MemoryClipboard   : in-memory text (tests)
  UnavailableClipboard : always raises ClipboardError (unsupported platform)

On Linux the auto backend uses WaylandClipboard when WAYLAND_DISPLAY is set,
else X11Clipboard. When the needed tool is missing (xclip, wl-copy or
wl-paste), read and write raise ClipboardError with a message that names the
missing tool. The host answers a GET with status 1.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from typing import Optional

from .protocol import CLIPBOARD_MAX_BYTES, truncate_utf8


class ClipboardError(RuntimeError):
    """The laptop clipboard cannot be read or written."""


class ClipboardBackend(ABC):
    @abstractmethod
    def read(self) -> str:
        """Return the current clipboard text ('' when empty)."""

    @abstractmethod
    def write(self, text: str) -> None:
        """Replace the clipboard with text."""


class MemoryClipboard(ClipboardBackend):
    """In-memory clipboard for tests."""

    def __init__(self, text: str = "") -> None:
        self.text = text

    def read(self) -> str:
        return self.text

    def write(self, text: str) -> None:
        self.text = text


class UnavailableClipboard(ClipboardBackend):
    def __init__(self, reason: str = "clipboard is not supported on this system") -> None:
        self.reason = reason

    def read(self) -> str:
        raise ClipboardError(self.reason)

    def write(self, text: str) -> None:
        raise ClipboardError(self.reason)


class WindowsClipboard(ClipboardBackend):
    """Windows clipboard through user32 (stdlib ctypes, no extra packages)."""

    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise ClipboardError("WindowsClipboard requires Windows")
        import ctypes
        from ctypes import wintypes

        self._ct = ctypes
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32.OpenClipboard.argtypes = [wintypes.HWND]
        self._user32.OpenClipboard.restype = wintypes.BOOL
        self._user32.CloseClipboard.argtypes = []
        self._user32.CloseClipboard.restype = wintypes.BOOL
        self._user32.EmptyClipboard.argtypes = []
        self._user32.EmptyClipboard.restype = wintypes.BOOL
        self._user32.GetClipboardData.argtypes = [wintypes.UINT]
        self._user32.GetClipboardData.restype = wintypes.HANDLE
        self._user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        self._user32.SetClipboardData.restype = wintypes.HANDLE
        self._kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        self._kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        self._kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        self._kernel32.GlobalLock.restype = wintypes.LPVOID
        self._kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        self._kernel32.GlobalUnlock.restype = wintypes.BOOL
        self._kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        self._kernel32.GlobalFree.restype = wintypes.HGLOBAL

    def _open(self) -> None:
        import time

        # Another app can hold the clipboard for a few milliseconds.
        for _ in range(5):
            if self._user32.OpenClipboard(None):
                return
            time.sleep(0.02)
        raise ClipboardError("could not open the Windows clipboard")

    def read(self) -> str:
        self._open()
        try:
            handle = self._user32.GetClipboardData(self.CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = self._kernel32.GlobalLock(handle)
            if not ptr:
                raise ClipboardError("could not lock the clipboard data")
            try:
                return self._ct.wstring_at(ptr)
            finally:
                self._kernel32.GlobalUnlock(handle)
        finally:
            self._user32.CloseClipboard()

    def write(self, text: str) -> None:
        data = (text + "\0").encode("utf-16-le")
        handle = self._kernel32.GlobalAlloc(self.GMEM_MOVEABLE, len(data))
        if not handle:
            raise ClipboardError("could not allocate clipboard memory")
        ptr = self._kernel32.GlobalLock(handle)
        if not ptr:
            self._kernel32.GlobalFree(handle)
            raise ClipboardError("could not lock clipboard memory")
        try:
            self._ct.memmove(ptr, data, len(data))
        finally:
            self._kernel32.GlobalUnlock(handle)
        self._open()
        try:
            if not self._user32.EmptyClipboard():
                raise ClipboardError("could not clear the clipboard")
            # After SetClipboardData succeeds, the system owns the memory.
            if not self._user32.SetClipboardData(self.CF_UNICODETEXT, handle):
                raise ClipboardError("could not set the clipboard text")
            handle = None
        finally:
            self._user32.CloseClipboard()
            if handle:
                self._kernel32.GlobalFree(handle)


class X11Clipboard(ClipboardBackend):
    """X11 clipboard through xclip. Missing xclip is reported, not hidden."""

    def __init__(self, tool: Optional[str] = None) -> None:
        self.tool = tool if tool is not None else shutil.which("xclip")

    def _run(self, args: list[str]) -> bytes:
        if not self.tool:
            raise ClipboardError("xclip not found; install xclip to use the clipboard on X11")
        try:
            result = subprocess.run(
                [self.tool, *args],
                capture_output=True,
                timeout=2,
                check=False,
            )
        except FileNotFoundError as exc:
            raise ClipboardError(
                "xclip not found; install xclip to use the clipboard on X11"
            ) from exc
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ClipboardError(f"xclip failed: {exc}") from exc
        if result.returncode != 0:
            raise ClipboardError(f"xclip failed with exit code {result.returncode}")
        return result.stdout

    def _write(self, data: bytes) -> None:
        if not self.tool:
            raise ClipboardError("xclip not found; install xclip to use the clipboard on X11")
        # xclip -i forks a child that keeps the selection. The parent exits at
        # once, but with stdout/stderr pipes the child holds them open and a
        # capturing wait blocks until the timeout. Do not capture output here.
        try:
            proc = subprocess.run(
                [self.tool, "-selection", "clipboard", "-i"],
                input=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
        except FileNotFoundError as exc:
            raise ClipboardError(
                "xclip not found; install xclip to use the clipboard on X11"
            ) from exc
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ClipboardError(f"xclip failed: {exc}") from exc
        if proc.returncode != 0:
            raise ClipboardError(f"xclip failed with exit code {proc.returncode}")

    def read(self) -> str:
        if not self.tool:
            raise ClipboardError("xclip not found; install xclip to use the clipboard on X11")
        result_stdout = self._run(["-selection", "clipboard", "-o"])
        raw = result_stdout[: CLIPBOARD_MAX_BYTES * 4]
        return raw.decode("utf-8", "replace")

    def write(self, text: str) -> None:
        self._write(text.encode("utf-8"))


class WaylandClipboard(ClipboardBackend):
    """Wayland clipboard through wl-paste and wl-copy. Missing tools are reported."""

    PASTE_MISSING = "wl-paste not found; install wl-clipboard to use the clipboard on Wayland"
    COPY_MISSING = "wl-copy not found; install wl-clipboard to use the clipboard on Wayland"

    def __init__(self, copy_tool: Optional[str] = None, paste_tool: Optional[str] = None) -> None:
        self.copy_tool = copy_tool if copy_tool is not None else shutil.which("wl-copy")
        self.paste_tool = paste_tool if paste_tool is not None else shutil.which("wl-paste")

    def read(self) -> str:
        if not self.paste_tool:
            raise ClipboardError(self.PASTE_MISSING)
        try:
            result = subprocess.run(
                [self.paste_tool, "--no-newline"],
                capture_output=True,
                timeout=2,
                check=False,
            )
        except FileNotFoundError as exc:
            raise ClipboardError(self.PASTE_MISSING) from exc
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ClipboardError(f"wl-paste failed: {exc}") from exc
        if result.returncode != 0:
            err = result.stderr.decode("utf-8", "replace").strip()
            # wl-paste exits 1 with no output when the clipboard is empty.
            if result.returncode == 1 and not result.stdout and not err:
                return ""
            raise ClipboardError(f"wl-paste failed with exit code {result.returncode}")
        raw = result.stdout[: CLIPBOARD_MAX_BYTES * 4]
        return raw.decode("utf-8", "replace")

    def write(self, text: str) -> None:
        if not self.copy_tool:
            raise ClipboardError(self.COPY_MISSING)
        # wl-copy forks a child that keeps the selection, like xclip. Do not
        # capture output here, or the wait blocks until the timeout.
        try:
            proc = subprocess.run(
                [self.copy_tool],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
        except FileNotFoundError as exc:
            raise ClipboardError(self.COPY_MISSING) from exc
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ClipboardError(f"wl-copy failed: {exc}") from exc
        if proc.returncode != 0:
            raise ClipboardError(f"wl-copy failed with exit code {proc.returncode}")


def create_clipboard(backend: str = "auto") -> ClipboardBackend:
    """Build the clipboard backend for this machine."""
    backend = (backend or "auto").lower()
    if backend == "memory":
        return MemoryClipboard()
    if backend == "none":
        return UnavailableClipboard()
    if backend == "win":
        return WindowsClipboard()
    if backend == "x11":
        return X11Clipboard()
    if backend == "wayland":
        return WaylandClipboard()
    if backend == "auto":
        if sys.platform == "win32":
            try:
                return WindowsClipboard()
            except Exception as exc:
                return UnavailableClipboard(str(exc))
        if sys.platform.startswith("linux"):
            if os.environ.get("WAYLAND_DISPLAY"):
                return WaylandClipboard()
            return X11Clipboard()
        return UnavailableClipboard()
    raise ValueError(f"unknown clipboard backend {backend!r}")
