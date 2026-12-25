"""Loopback latency benchmark: host and reference client on one machine.

Usage:
    python bench/latency_bench.py --width 1280 --height 720 --fps 60 --duration 6
    python bench/latency_bench.py --out docs/results/bench.json

The numbers measure the whole pipeline (capture -> encode -> UDP -> reassemble
-> decode) on a single machine, so the network part is loopback only. Compare
runs against each other, not against real Wi-Fi numbers.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import warnings

warnings.filterwarnings("ignore")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from remotecontrol.client import PhoneClient  # noqa: E402
from remotecontrol.host import Host, HostConfig  # noqa: E402
from remotecontrol.injector import RecordingInjector  # noqa: E402
from remotecontrol.stats import SampleSet  # noqa: E402


def run_bench(width: int, height: int, fps: int, duration: float, bitrate: int) -> dict:
    cfg = HostConfig(
        port=0,
        width=width,
        height=height,
        fps=fps,
        bitrate=bitrate,
        capture="synthetic",
        injector="recording",
        verbose=False,
    )
    host = Host(cfg)
    host.injector = RecordingInjector()
    host.start()
    client = PhoneClient("127.0.0.1", host.address[1], host.code, host.host_id.hex())
    try:
        if not client.connect(3.0):
            raise RuntimeError("handshake failed")
        handshake_ms = client.info.handshake_ms
        t0 = time.monotonic()
        stats = client.run(duration_s=duration, send_inputs=True, input_every_s=0.05, ping_every_s=0.5)
        elapsed = time.monotonic() - t0
        host_snap = host.stats_snapshot()
        result = {
            "config": {
                "width": width,
                "height": height,
                "fps": fps,
                "bitrate": bitrate,
                "duration_s": duration,
                "encoder": "libx264 ultrafast/zerolatency (software, sandbox has no GPU)",
                "transport": "UDP loopback, ChaCha20-Poly1305, MTU 1200",
            },
            "handshake_ms": round(handshake_ms, 3),
            "elapsed_s": round(elapsed, 2),
            "client": {
                "frames_received": stats.frames_received,
                "frames_dropped": stats.frames_dropped,
                "keyframes_received": stats.keyframes_received,
                "fps": round(stats.fps, 2),
                "bytes_received": stats.bytes_received,
                "avg_mbps": round(stats.bytes_received * 8 / elapsed / 1e6, 2),
                "keyframe_requests": client.keyframe_requests,
                "decode_errors": client.decode_errors,
                "inputs_sent_lost": client.input_lost,
                "e2e_ms": stats.e2e_ms.summary(),
                "net_ms": stats.net_ms.summary(),
                "host_encode_ms": stats.host_encode_ms.summary(),
                "decode_ms": stats.decode_ms.summary(),
                "input_rtt_ms": stats.input_rtt_ms.summary(),
            },
            "host": host_snap,
        }
        return result
    finally:
        client.close(send_close=False)
        host.stop()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--duration", type=float, default=6.0)
    ap.add_argument("--bitrate", type=int, default=4_000_000)
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    res = run_bench(args.width, args.height, args.fps, args.duration, args.bitrate)
    print(
        f"BENCH {args.width}x{args.height}@{args.fps} fps={res['client']['fps']} "
        f"frames={res['client']['frames_received']} dropped={res['client']['frames_dropped']} "
        f"mbps={res['client']['avg_mbps']}"
    )
    print("  e2e capture->decode :", SampleSet.fmt(res["client"]["e2e_ms"]))
    print("  capture->received   :", SampleSet.fmt(res["client"]["net_ms"]))
    print("  host encode         :", SampleSet.fmt(res["client"]["host_encode_ms"]))
    print("  decode call         :", SampleSet.fmt(res["client"]["decode_ms"]))
    print("  input RTT / ping    :", SampleSet.fmt(res["client"]["input_rtt_ms"]))
    print(
        f"  host: avg_encode={res['host']['avg_encode_ms']}ms "
        f"avg_capture={res['host']['avg_capture_ms']}ms inputs_applied={res['host']['inputs_applied']} "
        f"keyframes_sent={res['host']['keyframes_sent']}"
    )
    if args.out:
        os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
        with open(args.out, "w") as f:
            json.dump(res, f, indent=2)
        print("wrote", args.out)
    print("JSON " + json.dumps(res, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
