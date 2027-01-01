"""File transfer on the host side (#138, C step 3).

Pure logic plus one receive worker. The worker runs on its own thread, so
disk writes never block video or input. The network thread only calls the
queue methods here and sends the packets they return.

This module holds:
- offer validation (name, size, count)
- safe path join inside the save folder
- the receive state machine (offer, chunk, done, cancel, resume)
- the `.part` writer and the crc32 check
- one active transfer and a small queue of waiting offers

The host does not advertise `CAP_FILE_TRANSFER` yet. An old phone never
sends these packets, and the host ignores them without the flag.
"""
from __future__ import annotations

import os
import queue
import shutil
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .protocol import (
    FILE_ACCEPT_BAD_PATH,
    FILE_ACCEPT_NO_SPACE,
    FILE_ACCEPT_OK,
    FILE_ACCEPT_REFUSED,
    FILE_RESULT_CHECKSUM,
    FILE_RESULT_FAILED,
    FILE_RESULT_OK,
    T_FILE_ACCEPT,
    T_FILE_CANCEL,
    T_FILE_CHUNK_ACK,
    T_FILE_RESULT,
    ProtocolError,
    pack_file_accept,
    pack_file_chunk_ack,
    pack_file_done,
    pack_file_result,
    unpack_file_cancel,
    unpack_file_chunk,
    unpack_file_done,
    unpack_file_offer,
)

# Limits (docs/FILE_TRANSFER_DESIGN.md).
FILE_MAX_COUNT = 200  # max files in one offer (phone sends one OFFER per file)
FILE_QUEUE_MAX = 8  # waiting offers while a transfer is active
PART_SUFFIX = ".part"


@dataclass
class FileOffer:
    """One validated FILE_OFFER from the phone."""

    xid: int
    name: str
    size: int
    crc32: int


def default_save_dir() -> Path:
    """Default folder for received files: <home>/Downloads/RemoteControl."""
    return Path.home() / "Downloads" / "RemoteControl"


def validate_offer(payload: bytes) -> FileOffer:
    """Check a FILE_OFFER payload. Raise ProtocolError on a bad one."""
    xid, name, size, crc32 = unpack_file_offer(payload)
    return FileOffer(xid=xid, name=name, size=size, crc32=crc32)


def safe_join(folder: Path, name: str, is_link: Optional[Callable[[Path], bool]] = None) -> Path:
    """Join a base name to the save folder and refuse escapes.

    Rejects absolute paths, drive letters, `..`, path separators, NUL bytes
    and any path that resolves outside the folder. A symlink inside the
    folder that points outside is also rejected (when it already exists).
    Raise ValueError with a short reason; the caller answers BAD_PATH.
    """
    if not name or "\x00" in name:
        raise ValueError("empty or NUL name")
    if name in (".", "..") or "/" in name or "\\" in name:
        raise ValueError("name is not a base name")
    if os.path.isabs(name) or (len(name) > 1 and name[1] == ":"):
        raise ValueError("absolute path")
    root = folder.resolve()
    target = root / name
    if is_link is not None and is_link(target):
        raise ValueError("symlink")
    try:
        resolved = target.resolve()
    except OSError as exc:
        raise ValueError("cannot resolve path") from exc
    if resolved != root and root not in resolved.parents:
        raise ValueError("path escapes the save folder")
    if resolved.parent != root:
        raise ValueError("path is not in the save folder")
    return resolved


# -- receiver state machine ----------------------------------------------

# Transfer states shown to the user.
ST_IDLE = "idle"
ST_WAITING = "waiting"   # offer queued behind the active one
ST_ACCEPTED = "accepted"
ST_RECEIVING = "receiving"
ST_VERIFYING = "verifying"
ST_DONE = "done"
ST_FAILED = "failed"
ST_CANCELLED = "cancelled"


@dataclass
class Transfer:
    """One receive in progress. Filled while the offer is accepted."""

    xid: int
    name: str
    size: int
    crc32: int
    path: Path
    part_path: Path
    offset: int = 0  # bytes written to the part file
    pending: int = 0  # bytes queued for the worker, not yet written
    crc: int = 0
    state: str = ST_ACCEPTED
    error: str = ""


def free_bytes(folder: Path) -> int:
    """Free space on the save folder, in bytes. 0 when unknown."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        return int(shutil.disk_usage(str(folder)).free)
    except OSError:
        return 0


def has_space(folder: Path, size: int) -> bool:
    """True when the folder can take a file of this size."""
    return free_bytes(folder) >= size


class FileReceiver:
    """Receive incoming files on the host.

    `save_dir` is the folder from the host config (default
    `Downloads/RemoteControl`). One transfer is active at a time; a new offer
    waits in a small queue and is answered when the active one ends.

    `now` is the clock; tests pass a fake one. `is_link` checks a symlink at
    a path (tests pass a fake). `queue_packet(ptype, payload)` sends one
    control packet from the network thread. `on_change` is called when the
    state changes, for the host window.
    """

    def __init__(
        self,
        save_dir: Optional[Path] = None,
        now: Callable[[], float] = time.monotonic,
        is_link: Optional[Callable[[Path], bool]] = None,
        queue_packet: Optional[Callable[[int, bytes], None]] = None,
        on_change: Optional[Callable[[], None]] = None,
    ) -> None:
        self.save_dir = Path(save_dir) if save_dir else default_save_dir()
        self._now = now
        self._is_link = is_link or os.path.islink
        self._send = queue_packet or (lambda ptype, payload: None)
        self._on_change = on_change or (lambda: None)
        self._lock = threading.Lock()
        self._work: "queue.Queue[Transfer]" = queue.Queue()
        self._waiting: list[Transfer] = []
        self.active: Optional[Transfer] = None
        self._part = None  # open file object for the active transfer
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._started = False
        self._out: list = []  # packets raised by the worker for the network thread
        self._done_queued: Optional[int] = None
        self._last_error = ""

    def start(self) -> None:
        """Start the worker thread. Safe to call twice."""
        if self._started:
            return
        self._started = True
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="rc-files", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop the worker, close the part file and drop waiting offers."""
        self._stop.set()
        with self._lock:
            for t in self._waiting:
                t.state = ST_CANCELLED
            self._waiting = []
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        with self._lock:
            self._close_part()
            self.active = None
        self._started = False

    # -- network thread side ----------------------------------------------
    def on_offer(self, payload: bytes) -> None:
        """Accept or refuse one FILE_OFFER. Answers on this thread."""
        xid = 0
        try:
            xid = unpack_file_offer(payload)[0]
        except ProtocolError:
            pass
        try:
            offer = validate_offer(payload)
        except ProtocolError as exc:
            self._refuse(xid, FILE_ACCEPT_REFUSED, str(exc))
            return
        with self._lock:
            if len(self._waiting) >= FILE_MAX_COUNT:
                self._refuse(offer.xid, FILE_ACCEPT_REFUSED, "too many offers")
                return
            busy = self.active is not None or self._work.qsize() > 0
            if busy:
                if len(self._waiting) >= FILE_QUEUE_MAX:
                    self._refuse(offer.xid, FILE_ACCEPT_REFUSED, "queue full")
                    return
            try:
                path = safe_join(self.save_dir, offer.name, self._is_link)
            except ValueError as exc:
                self._refuse(offer.xid, FILE_ACCEPT_BAD_PATH, str(exc))
                return
            if not path.exists() and not has_space(self.save_dir, offer.size):
                self._refuse(offer.xid, FILE_ACCEPT_NO_SPACE, "no space")
                return
            part = path.with_name(path.name + PART_SUFFIX)
            t = Transfer(
                xid=offer.xid,
                name=offer.name,
                size=offer.size,
                crc32=offer.crc32,
                path=path,
                part_path=part,
            )
            if busy:
                t.state = ST_WAITING
                self._waiting.append(t)
                self._notify()
                return
            self._waiting.append(t)
        self._accept_next()

    def _refuse(self, xid: int, status: int, reason: str) -> None:
        self._send(T_FILE_ACCEPT, pack_file_accept(xid, status))
        self._last_error = reason

    def _accept_next(self) -> None:
        """Accept the first waiting offer, if the receiver is idle."""
        with self._lock:
            if self.active is not None or not self._waiting:
                return
            t = self._waiting.pop(0)
            try:
                size = t.part_path.stat().st_size
            except OSError:
                size = 0
            if size > t.size:
                # A part file larger than the offer is not usable.
                try:
                    t.part_path.unlink()
                except OSError:
                    pass
                size = 0
            t.offset = size
            t.state = ST_ACCEPTED
            self.active = t
        self._send(T_FILE_ACCEPT, pack_file_accept(t.xid, FILE_ACCEPT_OK))
        self._work.put(("start", t, None))
        self._notify()

    def on_chunk(self, payload: bytes) -> None:
        """Write one FILE_CHUNK from the phone and ack it."""
        try:
            xid, offset, data = unpack_file_chunk(payload)
        except ProtocolError:
            return
        with self._lock:
            t = self.active
            if t is None or t.xid != xid or t.state not in (ST_ACCEPTED, ST_RECEIVING):
                return
            want = t.offset + t.pending
            if offset != want:
                # Duplicate or out of order: ack what we need next.
                self._send(T_FILE_CHUNK_ACK, pack_file_chunk_ack(xid, want))
                return
            if want + len(data) > t.size:
                self._fail(t, FILE_RESULT_FAILED, "chunk past the file size")
                return
            t.pending += len(data)
        self._work.put(("chunk", t, (offset, data)))

    def on_done(self, payload: bytes) -> None:
        """The sender says all bytes were sent. Verify and finish."""
        try:
            xid = unpack_file_done(payload)
        except ProtocolError:
            return
        with self._lock:
            t = self.active
            if t is None or t.xid != xid:
                return
            if self._done_queued == xid:
                return
            self._done_queued = xid
        self._work.put(("done", t, None))

    def on_cancel(self, payload: bytes) -> None:
        """Cancel from the phone: remove the part file and stop."""
        try:
            xid = unpack_file_cancel(payload)
        except ProtocolError:
            return
        self._work.put(("cancel", xid, None))

    def cancel(self) -> None:
        """Cancel from the host window."""
        with self._lock:
            t = self.active
        if t is not None:
            self._work.put(("cancel", t.xid, None))

    def progress(self) -> Optional[dict]:
        """Snapshot for the host window progress row (#138), or None."""
        with self._lock:
            t = self.active
            if t is None:
                return None
            received = min(t.size, t.offset + t.pending)
            return {"name": t.name, "size": t.size, "received": received}

    def drain(self) -> list:
        """Packets from the worker for the network thread to send."""
        with self._lock:
            out, self._out = self._out, []
        return out

    def drop_active(self) -> None:
        """Stop the active transfer and waiting offers on session end.

        The `.part` file stays on disk so a later offer with the same name
        and size can resume it.
        """
        with self._lock:
            self._waiting = []
            t = self.active
            if t is not None:
                t.state = ST_CANCELLED
                self.active = None
            self._part = None
        self._close_part()
        self._notify()

    # -- worker thread -----------------------------------------------------
    def _loop(self) -> None:
        """Write queued chunks, finish or cancel the active transfer."""
        while not self._stop.is_set():
            try:
                item = self._work.get(timeout=0.05)
            except queue.Empty:
                continue
            kind = item[0]
            if kind == "chunk":
                _, t, (offset, data) = item
                self._write_chunk(t, offset, data)
            elif kind == "done":
                _, t, _ = item
                self._finish(t)
            elif kind == "cancel":
                _, xid, _ = item
                self._cancel_active(xid)
            else:
                self._open_part(item[1])

    def _notify(self) -> None:
        try:
            self._on_change()
        except Exception:
            pass

    def _open_part(self, t: Transfer) -> None:
        """Open the part file at the resume offset and start the crc."""
        try:
            self.save_dir.mkdir(parents=True, exist_ok=True)
            if not self._part or getattr(self._part, "name", None) != str(t.part_path):
                self._close_part()
                mode = "r+b" if t.part_path.exists() else "w+b"
                self._part = open(t.part_path, mode)
                self._part.seek(t.offset)
                self._part.truncate(t.offset)
            # A resumed file restarts the crc from byte 0.
            crc = 0
            if t.offset:
                self._part.seek(0)
                left = t.offset
                while left > 0:
                    block = self._part.read(min(left, 1 << 16))
                    if not block:
                        break
                    crc = zlib.crc32(block, crc)
                    left -= len(block)
                self._part.seek(t.offset)
            with self._lock:
                t.crc = crc & 0xFFFFFFFF
                t.state = ST_RECEIVING
        except OSError as exc:
            self._fail(t, FILE_RESULT_FAILED, str(exc))
            return
        with self._lock:
            t.state = ST_RECEIVING
        self._notify()

    def _write_chunk(self, t: Transfer, offset: int, data: bytes) -> None:
        with self._lock:
            if self.active is not t:
                return
            t.pending = max(0, t.pending - len(data))
        if self._part is None:
            self._open_part(t)
        try:
            self._part.seek(offset)
            self._part.write(data)
            self._part.flush()
        except OSError as exc:
            self._fail(t, FILE_RESULT_FAILED, str(exc))
            return
        with self._lock:
            t.offset = offset + len(data)
            t.crc = zlib.crc32(data, t.crc) & 0xFFFFFFFF
            next_offset = t.offset
        self._emit(T_FILE_CHUNK_ACK, pack_file_chunk_ack(t.xid, next_offset))

    def _finish(self, t: Transfer) -> None:
        """All bytes in. Check the crc, rename the part file or fail."""
        with self._lock:
            if self.active is not t:
                return
            if t.state == ST_DONE or t.state == ST_FAILED or t.state == ST_CANCELLED:
                return
            t.state = ST_VERIFYING
            offset, crc = t.offset, t.crc
        self._notify()
        if offset != t.size or crc != (t.crc32 & 0xFFFFFFFF):
            self._fail(t, FILE_RESULT_CHECKSUM, "size or checksum mismatch")
            return
        self._close_part()
        try:
            t.path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(t.part_path, t.path)
        except OSError as exc:
            self._fail(t, FILE_RESULT_FAILED, str(exc))
            return
        with self._lock:
            t.state = ST_DONE
            self.active = None
            self._part = None
        self._emit(T_FILE_RESULT, pack_file_result(t.xid, FILE_RESULT_OK))
        self._notify()
        self._accept_next()

    def _fail(self, t: Transfer, status: int, reason: str) -> None:
        """Mark the active transfer failed and tell the sender."""
        self._close_part()
        try:
            if t.part_path.exists():
                t.part_path.unlink()
        except OSError:
            pass
        with self._lock:
            if t.state in (ST_DONE, ST_FAILED, ST_CANCELLED):
                return
            t.state = ST_FAILED
            t.error = reason
            self._last_error = reason
            self.active = None
        self._emit(T_FILE_RESULT, pack_file_result(t.xid, status))
        self._notify()
        self._accept_next()

    def _cancel_active(self, xid: int) -> None:
        """Cancel the active transfer (from the phone or the window)."""
        with self._lock:
            t = self.active
            if t is None or t.xid != xid:
                return
            done = t.state in (ST_DONE, ST_FAILED, ST_CANCELLED)
            if not done:
                t.state = ST_CANCELLED
                self.active = None
                self._part = None
        if done:
            return
        self._close_part()
        try:
            if t.part_path.exists():
                t.part_path.unlink()
        except OSError:
            pass
        self._emit(T_FILE_CANCEL, pack_file_done(xid))
        self._notify()
        self._accept_next()

    def _close_part(self) -> None:
        if self._part is not None:
            try:
                self._part.close()
            except OSError:
                pass
            self._part = None

    def _emit(self, ptype: int, payload: bytes) -> None:
        with self._lock:
            self._out.append((ptype, payload))
    