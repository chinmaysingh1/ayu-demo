#!/usr/bin/env bash
# Stop the demo API (the pod keeps running and billing: stop the pod in the RunPod console too).
tmux kill-session -t ayu 2>/dev/null && echo "Server stopped." || echo "Server was not running."
