#!/usr/bin/env bash
# Run the demo API on your Mac with no GPU and no model, to try the iPhone app end to end for free
# before renting a pod. Every answer comes back as "no clear answer" and you tap it in; everything
# else (recording, upload, ffmpeg decoding, the protocol engine, the handoff) is the real thing.
#
#   brew install python@3.12 ffmpeg      (once)
#   bash scripts/run_local_server.sh
#
# The iPhone must be on the same Wi-Fi as the Mac. Stop with Ctrl-C.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v ffmpeg >/dev/null || { echo "Install ffmpeg first: brew install ffmpeg"; exit 1; }
PY=$(command -v python3.12 || command -v python3.11 || command -v python3.10 || command -v python3)
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || \
  { echo "Python 3.10 or newer is needed: brew install python@3.12"; exit 1; }
[ -x .venv/bin/python ] || "$PY" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install -q -r server/requirements.txt qrcode
[ -d server/protocols/.git ] || bash scripts/fetch_protocols.sh server/protocols
export AYU_BACKEND=stub
export AYU_PROTOCOLS_DIR="$PWD/server/protocols"
export AYU_LOG_DIR="$PWD/server/logs"
export AYU_API_KEY="${AYU_API_KEY:-$(python -c 'import secrets; print(secrets.token_urlsafe(12))')}"
IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo 127.0.0.1)
echo
python scripts/print_setup_link.py "http://$IP:8000" "$AYU_API_KEY"
echo
echo "The first request from the iPhone asks to allow Local Network access: tap Allow."
echo
cd server && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
