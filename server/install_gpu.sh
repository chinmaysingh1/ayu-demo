#!/usr/bin/env sh
# Model runtime for AYU_BACKEND=unsloth. Run inside the pod's Python environment.
# Mirrors the install cell of the course notebooks (Unsloth's Gemma 4 E4B audio notebook,
# non-Colab path), so the server runs the same library versions as training and evaluation.
set -eu
pip install --no-cache-dir unsloth
pip install --no-cache-dir --no-deps transformers==5.5.0 "tokenizers>=0.22.0,<=0.23.0"
pip install --no-cache-dir "huggingface_hub>=1.5.0,<2.0"
TORCH_MINOR=$(python -c "import torch; print('.'.join(torch.__version__.split('+')[0].split('.')[:2]))")
case "$TORCH_MINOR" in
  2.11) TORCHCODEC="torchcodec>=0.11.0" ;;
  2.10) TORCHCODEC="torchcodec==0.10.*" ;;
  2.9)  TORCHCODEC="torchcodec==0.9.*" ;;
  2.8)  TORCHCODEC="torchcodec==0.7.*" ;;
  2.7)  TORCHCODEC="torchcodec==0.5.*" ;;
  *)    TORCHCODEC="torchcodec>=0.12.0" ;;
esac
pip install --no-cache-dir "$TORCHCODEC"
pip install --no-cache-dir --no-deps --upgrade timm
