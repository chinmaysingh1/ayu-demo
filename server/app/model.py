"""
Model backends.

UnslothBackend loads the fine-tuned Gemma 4 E4B exactly as notebook 3 does (4-bit base plus the
LoRA adapter, max_seq_length 2048, every weight on the GPU) and decodes greedily with
ayu_infer.generate, so the server sees the same model, prompt and decoding as the evaluation.
The HPI draft uses ayu_infer.write_hpi, which switches the adapter off for that call.

StubBackend needs no GPU. It answers every question with "unclear", so the whole app can be
tested end to end (the health worker taps the answers) before a GPU is rented.
"""
from __future__ import annotations

import json
import os
import pathlib
import threading
import time
from typing import Callable, Optional


class StubBackend:
    name = "stub"

    def __init__(self, reply: Optional[Callable] = None, version: str = "stub (no model)"):
        self.version = version
        self._reply = reply

    def listen(self, turn, lang, audio) -> str:
        if self._reply:
            return self._reply(turn, lang, audio)
        return json.dumps({"transcript": "(stub server: no model loaded, tap the answer)",
                           "status": "unclear", "selected": [], "values": {}, "other_findings": []})

    def hpi(self, session, max_new_tokens: int):
        return ("[Stub server: no model is loaded, so no HPI draft was written. Run the server with "
                "AYU_BACKEND=unsloth on a GPU to get a real draft.]", [])


class UnslothBackend:
    name = "unsloth"

    def __init__(self, adapter_dir: str, base_model: str = "unsloth/gemma-4-E4B-it"):
        os.environ.setdefault("UNSLOTH_COMPILE_DISABLE", "1")   # inference only, as in notebook 3
        from unsloth import FastModel                            # must be imported before transformers
        from transformers import AutoProcessor
        import ayu_infer as ai

        self._ai = ai
        use_adapter = bool(adapter_dir) and pathlib.Path(adapter_dir).exists()
        if adapter_dir and not use_adapter:
            raise FileNotFoundError(f"AYU_ADAPTER_DIR does not exist: {adapter_dir}")
        started = time.time()
        self.model, self.processor = FastModel.from_pretrained(
            model_name=adapter_dir if use_adapter else base_model,
            max_seq_length=2048,          # longest prompt + 30 s of audio + answer, as in notebook 3
            load_in_4bit=True,
            offload_embedding=False,      # keep Gemma 4's per-layer embeddings on the GPU
        )
        if not hasattr(self.processor, "feature_extractor"):
            self.processor = AutoProcessor.from_pretrained(base_model)
        self.load_seconds = round(time.time() - started, 1)
        self._lock = threading.Lock()   # one GPU, one generation at a time
        if use_adapter:
            info = pathlib.Path(adapter_dir, "ayu_training_info.json")
            meta = json.loads(info.read_text()) if info.exists() else {}
            sha = meta.get("training_manifest_sha256", "")
            self.version = pathlib.Path(adapter_dir).name + (f" (data {sha[:8]})" if sha else "")
        else:
            self.version = f"{base_model} (base model, zero-shot)"

    def listen(self, turn, lang, audio) -> str:
        import ayu_engine as ae
        msgs = ae.build_messages(turn, lang, audio)
        with self._lock:
            return self._ai.generate(self.model, self.processor, msgs, max_new_tokens=256)

    def hpi(self, session, max_new_tokens: int):
        with self._lock:
            return self._ai.write_hpi(self.model, self.processor, session, max_new_tokens=max_new_tokens)


def load_backend(settings):
    if settings.backend == "stub":
        return StubBackend()
    if settings.backend == "unsloth":
        return UnslothBackend(settings.adapter_dir, settings.base_model)
    raise ValueError(f"Unknown AYU_BACKEND {settings.backend!r}: use 'unsloth' or 'stub'")
