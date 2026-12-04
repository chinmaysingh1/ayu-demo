#!/usr/bin/env bash
# One-time setup of a RunPod GPU pod for the Ayu demo API. Safe to run again.
#
# Before running, upload with JupyterLab's file browser to /workspace:
#   ayu-demo.zip                     (this project)
#   lora_ayu_intake_v2*.zip          (the adapter folder downloaded from Google Drive; a Spanish-trained
#                                     lora_ayu_intake_v3*.zip is picked up the same way)
#   or set HF_ADAPTER_REPO and HF_TOKEN to download the adapter from a private Hugging Face repo.
# Then, in a JupyterLab terminal:
#   cd /workspace && unzip -o -q ayu-demo.zip && bash ayu-demo/runpod/setup_pod.sh
#
# Everything is installed under /workspace (the pod's volume), so it survives stopping the pod.
set -euo pipefail
ROOT=/workspace/ayu-demo
DATA=/workspace/ayu-data
mkdir -p "$DATA/logs" "$DATA/hf"

echo "== 1/5 System packages"
apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ffmpeg git tmux unzip curl > /dev/null
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || { echo "No GPU visible. Deploy the pod with a GPU."; exit 1; }

echo "== 2/5 Python environment in $DATA/venv (first run downloads several GB)"
# --system-site-packages reuses the template's PyTorch, the way Colab does
[ -x "$DATA/venv/bin/python" ] || python3 -m venv --system-site-packages "$DATA/venv"
# shellcheck disable=SC1091
source "$DATA/venv/bin/activate"
export HF_HOME="$DATA/hf"
pip install -q --upgrade pip
pip install -q -r "$ROOT/server/requirements.txt" qrcode
(cd "$ROOT/server" && sh install_gpu.sh)
python -c "import torch; assert torch.cuda.is_available(), 'PyTorch cannot see the GPU'; print('PyTorch', torch.__version__, 'on', torch.cuda.get_device_name(0))"

echo "== 3/5 Ayu protocols at the pinned commit"
bash "$ROOT/scripts/fetch_protocols.sh" "$DATA/protocols"

echo "== 4/5 Fine-tuned adapter"
# lora_ayu_intake_v2 (en/hi/mr) or lora_ayu_intake_v3 (also trained on Spanish): the newest one wins.
ADAPTER=""
if [ -n "${HF_ADAPTER_REPO:-}" ]; then
  ADAPTER="$DATA/$(basename "$HF_ADAPTER_REPO")"
  # the repo name and folder go through the environment, not pasted into the Python source
  ADAPTER="$ADAPTER" python - <<'PY'
import os
from huggingface_hub import snapshot_download
snapshot_download(repo_id=os.environ["HF_ADAPTER_REPO"], local_dir=os.environ["ADAPTER"],
                  token=os.environ.get("HF_TOKEN"))
PY
else
  # the newest adapter zip uploaded to /workspace
  ZIP=$(find /workspace -maxdepth 1 -name 'lora_ayu_intake_v*.zip' -printf '%T@ %p\n' 2>/dev/null \
        | sort -n | tail -1 | cut -d' ' -f2- || true)
  if [ -n "$ZIP" ]; then
    TMP=$(mktemp -d)
    unzip -o -q "$ZIP" -d "$TMP"
    CFG=$(find "$TMP" -name adapter_config.json | head -1)
    [ -n "$CFG" ] || { echo "No adapter_config.json inside $ZIP"; exit 1; }
    NAME=$(basename "$(dirname "$CFG")")
    case "$NAME" in
      lora_ayu_intake_v*) ;;
      *) NAME=$(basename "$ZIP" .zip | sed 's/-[0-9]\{8\}T.*$//') ;;   # zip of the files, not the folder
    esac
    ADAPTER="$DATA/$NAME"
    rm -rf "$ADAPTER" && mkdir -p "$ADAPTER" && cp -R "$(dirname "$CFG")"/. "$ADAPTER"/
    rm -rf "$TMP"
  else
    ADAPTER=$(find "$DATA" -maxdepth 1 -type d -name 'lora_ayu_intake_v*' | sort -V | tail -1 || true)   # installed earlier
  fi
fi
if [ -n "$ADAPTER" ] && [ -f "$ADAPTER/adapter_config.json" ]; then
  echo "Adapter ready in $ADAPTER"
else
  ADAPTER=""
  echo "WARNING: no adapter found. The server will run the base model zero-shot until you upload"
  echo "         lora_ayu_intake_v2.zip (or _v3) to /workspace and run this script again."
fi

echo "== 5/5 Settings ($DATA/env.sh)"
if [ ! -f "$DATA/env.sh" ]; then
  KEY=$(python -c "import secrets; print(secrets.token_urlsafe(18))")
  cat > "$DATA/env.sh" <<ENV
export AYU_API_KEY=$KEY
export AYU_BACKEND=unsloth
export AYU_ADAPTER_DIR=$ADAPTER
export AYU_PROTOCOLS_DIR=$DATA/protocols
export AYU_LOG_DIR=$DATA/logs
export HF_HOME=$DATA/hf
export UNSLOTH_COMPILE_DISABLE=1
ENV
fi
# point the server at the adapter found above (empty = base model zero-shot)
sed -i "s|^export AYU_ADAPTER_DIR=.*|export AYU_ADAPTER_DIR=$ADAPTER|" "$DATA/env.sh"
# shellcheck disable=SC1091
source "$DATA/env.sh"
echo
echo "Setup finished."
echo "API key (paste into the app's Settings): $AYU_API_KEY"
echo "Start the server:  bash $ROOT/runpod/start_server.sh"
