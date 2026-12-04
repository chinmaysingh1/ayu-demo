#!/usr/bin/env bash
# Runs the API in the foreground. start_server.sh launches this inside tmux.
set -euo pipefail
DATA=/workspace/ayu-data
# shellcheck disable=SC1091
source "$DATA/venv/bin/activate"
# shellcheck disable=SC1091
source "$DATA/env.sh"
cd /workspace/ayu-demo/server
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 2>&1 | tee -a "$DATA/logs/server.log"
