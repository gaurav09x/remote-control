#!/usr/bin/env bash
# Start the laptop agent for a real-phone test and save the host log.
#
#   scripts/phone_test.sh [port]
#
# It binds 0.0.0.0 so the phone can reach it, prints the pairing line and
# where the log is. Run it on the laptop, then connect the app on the phone.
set -euo pipefail

PORT="${1:-47800}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="$ROOT/docs/results/phone_test_host.log"
PY="$ROOT/.venv/bin/python"

if [ ! -x "$PY" ]; then
  echo "No .venv in $ROOT. Run: python3 -m venv .venv && .venv/bin/pip install -r agent/requirements.txt" >&2
  exit 1
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
[ -n "$IP" ] || IP="<laptop ip>"

echo "Laptop address for the phone: $IP  (port $PORT)"
echo "Use the 5 GHz Wi-Fi network on both devices."
echo "Copy the pairing code (26-character token) and host id from the PAIRING line."
echo "Host log: $LOG"
echo "Stop the host with Ctrl+C. Then send the log and the phone overlay screenshot."
echo

cd "$ROOT/agent"
exec "$PY" -m remotecontrol host --bind 0.0.0.0 --port "$PORT" \
  --capture auto --injector auto 2>&1 | tee "$LOG"
