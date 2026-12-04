#!/usr/bin/env bash
# Clone Intelehealth's Ayu protocols at the commit the model was trained on.
# Usage: scripts/fetch_protocols.sh [destination]   (default: server/protocols)
set -euo pipefail
COMMIT=8172eabe7381605ac401197a10a6ed99b012c42d
DEST="${1:-$(cd "$(dirname "$0")/.." && pwd)/server/protocols}"
if [ -d "$DEST/.git" ]; then
  git -C "$DEST" fetch -q origin
else
  git clone -q https://github.com/Intelehealth/intelehealth-ayu-protocols.git "$DEST"
fi
git -C "$DEST" checkout -q "$COMMIT"
echo "Protocols at $(git -C "$DEST" rev-parse --short HEAD) in $DEST"
