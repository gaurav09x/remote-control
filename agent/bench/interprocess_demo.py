"""Two-process proof: run the real host CLI and client CLI over UDP.

    python bench/interprocess_demo.py --port 47810 --duration 4 --save-frame ../docs/results/decoded_frame_1280x720.png

The host process prints a PAIRING line with the code and host id. The client
process connects, streams, sends input, saves the last decoded frame, prints
stats. Both processes are separate Python interpreters.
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=47810)
    ap.add_argument("--duration", type=float, default=4.0)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--save-frame", default="")
    args = ap.parse_args(argv)

    py = sys.executable
    host_cmd = [
        py, "-m", "remotecontrol", "host",
        "--port", str(args.port), "--code", "424242",
        "--width", str(args.width), "--height", str(args.height),
        "--fps", str(args.fps), "--capture", "synthetic",
        "--injector", "recording", "--duration", str(args.duration + 4),
    ]
    host_log = open("/tmp/rc_ip_host.log", "w+")
    host = subprocess.Popen(host_cmd, cwd=AGENT, stdout=host_log, stderr=subprocess.STDOUT)

    pairing = None
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        host_log.flush()
        host_log.seek(0)
        text = host_log.read()
        m = re.search(r"PAIRING (\{.*\})", text)
        if m:
            pairing = json.loads(m.group(1))
            break
        time.sleep(0.1)
    if pairing is None:
        print("host did not print pairing info", file=sys.stderr)
        host.kill()
        return 2

    print("HOST PAIRING:", json.dumps(pairing))
    client_cmd = [
        py, "-m", "remotecontrol", "client",
        "--host", "127.0.0.1", "--port", str(args.port),
        "--code", pairing["code"], "--host-id", pairing["host_id"],
        "--duration", str(args.duration),
    ]
    if args.save_frame:
        client_cmd += ["--save-frame", args.save_frame]
    client = subprocess.run(client_cmd, cwd=AGENT, capture_output=True, text=True)
    print("--- client stdout ---")
    print(client.stdout.strip())
    if client.returncode != 0:
        print("--- client stderr ---", file=sys.stderr)
        print(client.stderr, file=sys.stderr)
    host.wait(timeout=30)
    host_log.seek(0)
    print("--- host stdout (last 2 lines) ---")
    print("\n".join(host_log.read().strip().splitlines()[-2:]))
    host_log.close()
    return client.returncode


if __name__ == "__main__":
    raise SystemExit(main())
