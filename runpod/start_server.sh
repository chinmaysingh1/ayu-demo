#!/usr/bin/env bash
# Start (or restart) the demo API in the background and wait until the model is loaded.
# Run after setup_pod.sh, and again every time the pod is started.
set -euo pipefail
ROOT=/workspace/ayu-demo
DATA=/workspace/ayu-data
[ -f "$DATA/env.sh" ] || { echo "Run setup_pod.sh first."; exit 1; }
# the container disk is reset when a pod stops, so system packages may be gone
if ! command -v ffmpeg >/dev/null || ! command -v tmux >/dev/null; then
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg tmux curl > /dev/null
fi
# shellcheck disable=SC1091
source "$DATA/env.sh"
tmux kill-session -t ayu 2>/dev/null || true
tmux new-session -d -s ayu "bash $ROOT/runpod/serve.sh"
echo "Loading the model (the first start also downloads the base model, about 5 to 10 minutes)..."
rm -f /tmp/ayu_health.json
for _ in $(seq 1 240); do
  if curl -fsS http://127.0.0.1:8000/health > /tmp/ayu_health.json 2>/dev/null; then break; fi
  if ! tmux has-session -t ayu 2>/dev/null; then echo "The server stopped. Last log lines:"; tail -40 "$DATA/logs/server.log"; exit 1; fi
  sleep 5
done
cat /tmp/ayu_health.json 2>/dev/null || echo "No answer from the server after 20 minutes."; echo
if ! grep -qs '"model_loaded":true' /tmp/ayu_health.json; then
  echo "The server is up but the model did not load. Last log lines:"; tail -40 "$DATA/logs/server.log"; exit 1
fi
echo
URL="https://${RUNPOD_POD_ID:-YOUR_POD_ID}-8000.proxy.runpod.net"
"$DATA/venv/bin/python" "$ROOT/scripts/print_setup_link.py" "$URL" "$AYU_API_KEY"
echo
echo "Scan the QR code with the iPhone camera (or paste the link in the app's Settings)."
echo "Live log: tmux attach -t ayu   (leave with Ctrl-b then d)"
