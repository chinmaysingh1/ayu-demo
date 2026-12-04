"""Settings, read once from environment variables (set them in runpod/env.sh or your shell)."""
from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass

SERVER_DIR = pathlib.Path(__file__).resolve().parent.parent


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    api_key: str                 # every /v1 request must send it as X-API-Key
    backend: str                 # "unsloth" (fine-tuned model on a CUDA GPU) or "stub" (no model)
    adapter_dir: str             # LoRA adapters saved by notebook 2; empty = base model, zero-shot
    base_model: str
    protocols_dir: str           # clone of intelehealth-ayu-protocols at the pinned commit
    log_dir: str                 # per-turn timing log (no audio, no transcripts)
    hpi_max_tokens: int
    session_ttl_min: int
    max_audio_bytes: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            api_key=os.environ.get("AYU_API_KEY", ""),
            backend=os.environ.get("AYU_BACKEND", "unsloth").strip().lower(),
            adapter_dir=os.environ.get("AYU_ADAPTER_DIR", ""),
            base_model=os.environ.get("AYU_BASE_MODEL", "unsloth/gemma-4-E4B-it"),
            protocols_dir=os.environ.get("AYU_PROTOCOLS_DIR", str(SERVER_DIR / "protocols")),
            log_dir=os.environ.get("AYU_LOG_DIR", str(SERVER_DIR / "logs")),
            hpi_max_tokens=_int("AYU_HPI_MAX_TOKENS", 400),
            session_ttl_min=_int("AYU_SESSION_TTL_MIN", 180),
            max_audio_bytes=_int("AYU_MAX_AUDIO_BYTES", 4 * 1024 * 1024),
        )
