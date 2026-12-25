"""H.264 encode/decode with low-latency settings.

Software path: libx264 with zero-latency tune, no B-frames, no lookahead.
Hardware path (used when available): NVENC, Intel Quick Sync, AMD AMF, or
Media Foundation, with the same low-latency goals (no B-frames, no lookahead,
fast preset). "auto" probes hardware encoders in order, then falls back to
libx264. Every candidate is test-opened and test-encoded before it is used,
because a registered encoder does not mean the hardware works.

All encoders output Annex B (start codes), which the protocol and the phone
decoder expect.
"""
from __future__ import annotations

import time
from fractions import Fraction
from typing import List, Optional

import av
import numpy as np

# Encoder names -> low-latency options. Only the options listed for each
# encoder are set, because unsupported options can make open() fail.
ENCODER_OPTIONS = {
    "libx264": {
        "preset": "ultrafast",
        "tune": "zerolatency",
        "keyint_min": "600",
        "sc_threshold": "0",
        "x264-params": "aud=1:rc-lookahead=0:sync-lookahead=0",
        "nal-hrd": "cbr",
    },
    "h264_nvenc": {
        "preset": "p1",
        "tune": "ull",
        "rc": "cbr",
        "bf": "0",
        "rc-lookahead": "0",
        "profile": "high",
    },
    "h264_qsv": {
        "preset": "veryfast",
        "async_depth": "1",
        "bf": "0",
        "look_ahead": "0",
        "profile": "high",
    },
    "h264_amf": {
        "usage": "ultralowlatency",
        "quality": "speed",
        "bf": "0",
    },
    "h264_mf": {
        "rate_control": "cbr",
        "scenario": "display_remoting",
        "low_latency": "1",
    },
}

# Order for "auto". Hardware first, then the software fallback (libx264).
# h264_mf is left out on purpose: its keyframes did not decode alone in the
# test on this laptop (it needs extradata/delay). It stays available by name.
AUTO_ORDER = ("h264_nvenc", "h264_qsv", "h264_amf")


class H264Encoder:
    def __init__(
        self,
        width: int,
        height: int,
        fps: int = 60,
        bitrate: int = 4_000_000,
        gop: Optional[int] = None,
        encoder: str = "libx264",
    ):
        self.width = width
        self.height = height
        self.fps = fps
        self.bitrate = bitrate
        self.gop = gop or fps * 10
        self.name = "libx264"
        self.fallback_reason: Optional[str] = None
        self.bench_ms: Optional[float] = None
        self.codec = None

        wanted = (encoder or "auto").strip().lower()
        if wanted in ("auto", ""):
            # Measure each usable encoder on a desktop-like pattern and take
            # the fastest. Hardware is not always faster: Intel QSV on a
            # software NV12 upload measured slower than libx264 on the test
            # laptop (21 ms vs 17 ms per 1080p frame).
            best_name = "libx264"
            best_ms = float("inf")
            for name in AUTO_ORDER + ("libx264",):
                try:
                    ms = self._bench(name)
                except Exception as exc:  # missing hardware or rejected options
                    self.fallback_reason = f"{name}: {exc}"
                    self._close_quietly()
                    continue
                if ms < best_ms:
                    best_name, best_ms = name, ms
            self._open(best_name)
            self.name = best_name
            self.bench_ms = round(best_ms, 2)
            return

        candidates = [] if wanted == "libx264" else [wanted]
        for name in candidates:
            try:
                self._open(name)
                self.name = name
                return
            except Exception as exc:  # hardware missing or options rejected
                self.fallback_reason = f"{name}: {exc}"
                self._close_quietly()
        self._open("libx264")
        self.name = "libx264"

    def _pattern(self) -> np.ndarray:
        """A desktop-like frame: smooth gradient, colour patch, text-like noise."""
        cache = getattr(self, "_pattern_cache", None)
        if cache is None:
            h, w = self.height, self.width
            grad = np.empty((h, w, 3), dtype=np.uint8)
            grad[:, :, 0] = np.linspace(0, 255, w, dtype=np.uint8)[None, :]
            grad[:, :, 1] = np.linspace(0, 255, h, dtype=np.uint8)[:, None]
            grad[:, :, 2] = 40
            # A few sharp-edged "window" blocks and fine stripes.
            grad[h // 8: h // 2, w // 10: w // 2, 2] = 190
            stripe = ((np.arange(w) // 4) % 2).astype(bool)
            grad[h // 2: (h * 5) // 8] = grad[h // 2: (h * 5) // 8] * 0.6 + 100 * stripe[None, :, None]
            cache = grad.astype(np.uint8)
            self._pattern_cache = cache
        return cache

    def _bench(self, name: str, frames: int = 6) -> float:
        self._open(name)
        frame = self._pattern()
        for _ in range(2):
            self.encode(frame)
        t0 = time.perf_counter()
        for _ in range(frames):
            self.encode(frame)
        ms = (time.perf_counter() - t0) * 1000.0 / frames
        self._close_quietly()
        return ms

    def _open(self, name: str) -> None:
        options = dict(ENCODER_OPTIONS.get(name, {}))
        if name == "libx264":
            options["g"] = str(self.gop)
            options["keyint_min"] = str(self.gop)
        else:
            options["g"] = str(self.gop)
        codec = av.CodecContext.create(name, "w")
        codec.width = self.width
        codec.height = self.height
        codec.time_base = Fraction(1, self.fps)
        codec.framerate = Fraction(self.fps, 1)
        codec.pix_fmt = "yuv420p" if name == "libx264" else "nv12"
        codec.bit_rate = self.bitrate
        codec.gop_size = self.gop
        codec.max_b_frames = 0
        codec.options = options
        codec.open()
        self.codec = codec
        self._pts = 0
        self._force_key = True
        # One-frame test: a registered encoder can still fail to encode.
        test = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        try:
            self.encode(test)
        except Exception as exc:
            raise RuntimeError(f"test encode failed: {exc}") from exc
        self._pts = 0
        self._force_key = True

    def force_keyframe(self) -> None:
        self._force_key = True

    def encode(self, frame_bgr: np.ndarray) -> List[bytes]:
        vf = av.VideoFrame.from_ndarray(frame_bgr, format="bgr24")
        if self.name != "libx264":
            # Hardware encoders take NV12; swscale converts and uploads.
            vf = vf.reformat(format="nv12")
        vf.pts = self._pts
        vf.time_base = Fraction(1, self.fps)
        self._pts += 1
        if self._force_key:
            vf.pict_type = av.video.frame.PictureType.I
            self._force_key = False
        packets = self.codec.encode(vf)
        return [bytes(p) for p in packets]

    def flush(self) -> List[bytes]:
        return [bytes(p) for p in self.codec.encode(None)]

    def _close_quietly(self) -> None:
        codec = getattr(self, "codec", None)
        if codec is not None:
            try:
                codec.close()
            except Exception:
                pass
        self.codec = None

    def close(self) -> None:
        self._close_quietly()


class H264Decoder:
    """Software H.264 decoder. Android uses MediaCodec low-latency instead."""

    def __init__(self):
        self.codec = av.CodecContext.create("h264", "r")
        self.codec.options = {"flags": "low_delay", "threads": "1"}
        self.codec.open()
        self.last_frame: Optional[np.ndarray] = None

    def decode(self, data: bytes) -> List[np.ndarray]:
        out: List[np.ndarray] = []
        for frame in self.codec.decode(av.Packet(data)):
            out.append(frame.to_ndarray(format="bgr24"))
        return out

    def close(self) -> None:
        try:
            self.codec.close()
        except Exception:
            pass
