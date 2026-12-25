"""Run host + client through the UDP network emulator and print the result.

    python bench/netem_demo.py --port 47840 --delay-ms 20 --jitter-ms 5 --loss 0.001

Host and client are separate Python processes. The client sends its UDP
traffic through NetemProxy, so these numbers include the configured delay,
jitter and loss (one machine, same monotonic clock, so e2e is still exact).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(AGENT, "tools"))

from netem_proxy import NetemProxy  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=47840, help="host UDP port")
    ap.add_argument("--duration", type=float, default=6.0)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--delay-ms", type=float, default=20.0)
    ap.add_argument("--jitter-ms", type=float, default=5.0)
    ap.add_argument("--loss", type=float, default=0.001)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args(argv)

    py = sys.executable
    host_cmd = [
        py, "-m", "remotecontrol", "host",
        "--port", str(args.port), "--code", "424242",
        "--width", str(args.width), "--height", str(args.height),
        "--fps", str(args.fps), "--capture", "synthetic",
        "--injector", "recording", "--duration", str(args.duration + 4),
    ]
    host_log = open("/tmp/rc_netem_host.log", "w+")
    host = subprocess.Popen(host_cmd, cwd=AGENT, stdout=host_log, stderr=subprocess.STDOUT)

    pairing = None
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        host_log.flush()
        host_log.seek(0)
        m = re.search(r"PAIRING (\{.*\})", host_log.read())
        if m:
            pairing = json.loads(m.group(1))
            break
        time.sleep(0.1)
    if pairing is None:
        print("host did not print pairing info", file=sys.stderr)
        host.kill()
        return 2

    proxy = NetemProxy(
        ("127.0.0.1", args.port),
        listen=("127.0.0.1", 0),
        delay_ms=args.delay_ms,
        jitter_ms=args.jitter_ms,
        loss=args.loss,
        seed=args.seed,
    ).start()
    print(
        "NETEM proxy on 127.0.0.1:%d -> 127.0.0.1:%d delay=%.1fms jitter=+-%.1fms loss=%.4f"
        % (proxy.listen_addr[1], args.port, args.delay_ms, args.jitter_ms, args.loss)
    )

    client_cmd = [
        py, "-m", "remotecontrol", "client",
        "--host", "127.0.0.1", "--port", str(proxy.listen_addr[1]),
        "--code", pairing["code"], "--host-id", pairing["host_id"],
        "--duration", str(args.duration),
    ]
    client = subprocess.run(client_cmd, cwd=AGENT, capture_output=True, text=True)
    stats = proxy.stop()
    print("--- client stdout ---")
    print(client.stdout.strip())
    if client.returncode != 0:
        print("--- client stderr ---", file=sys.stderr)
        print(client.stderr, file=sys.stderr)
    host.wait(timeout=30)
    host_log.seek(0)
    print("--- host stdout (last line) ---")
    lines = host_log.read().strip().splitlines()
    print(lines[-1] if lines else "")
    host_log.close()
    print("--- proxy ---")
    print("NETEM_STATS", json.dumps(stats))
    return client.returncode


if __name__ == "__main__":
    raise SystemExit(main())
