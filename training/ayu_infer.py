"""
ayu_infer.py

Model-side helpers shared by the evaluation/fine-tuning notebook and the demo notebook:
audio loading, one generation call, "listen to one answer", and the doctor handoff note.
"""
from __future__ import annotations

import contextlib
import pathlib

import numpy as np

import ayu_engine as ae

SR = 16000
MAX_SECONDS = 30


def to_16k_mono(audio):
    """Accept a file path, a Gradio (sample_rate, array) tuple, or a float array already at 16 kHz."""
    import librosa
    if isinstance(audio, (str, pathlib.Path)):
        y, _ = librosa.load(str(audio), sr=SR, mono=True)
        return y[: SR * MAX_SECONDS]
    sr = SR
    if isinstance(audio, tuple):
        sr, audio = audio
    y = np.asarray(audio)
    if y.dtype.kind in "iu":
        y = y.astype(np.float32) / float(np.iinfo(y.dtype).max)
    y = y.astype(np.float32)
    if y.ndim == 2:  # (samples, channels) or (channels, samples)
        y = y.mean(axis=1) if y.shape[1] <= 8 else y.mean(axis=0)
    if sr != SR:
        y = librosa.resample(y, orig_sr=sr, target_sr=SR)
    return y[: SR * MAX_SECONDS]


def generate(model, processor, messages, max_new_tokens=256):
    """Greedy decoding (extraction should be deterministic). Returns only the new text."""
    import torch
    inputs = processor.apply_chat_template(
        messages, add_generation_prompt=True, tokenize=True, return_dict=True, return_tensors="pt",
    ).to("cuda")
    with torch.inference_mode():
        out = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
    new_tokens = out[0][inputs["input_ids"].shape[1]:]
    return processor.tokenizer.decode(new_tokens, skip_special_tokens=True).strip()


def listen(model, processor, turn, lang, audio):
    """One patient answer -> (proposal or None, validation errors, raw model text)."""
    msgs = ae.build_messages(turn, lang, to_16k_mono(audio))
    raw = generate(model, processor, msgs, max_new_tokens=256)
    proposal, errors = ae.parse_model_output(raw, turn)
    return proposal, errors, raw


HPI_SYSTEM = (
    "You write clinical documentation for a remote physician. Use only the facts in the intake. "
    "Do not add facts, do not diagnose, and do not suggest medicines or doses."
)
# Rules mirror the evaluation pilot's note-fidelity criteria: no unsupported additions, no lost
# uncertainty, and unknown / declined / not asked kept distinct (never turned into a negative).
HPI_USER = (
    "Write a History of Present Illness for the remote doctor from this structured intake.\n"
    "- 4 to 6 sentences, chronological, plain clinical English.\n"
    "- Include pertinent negatives (answers of No / None).\n"
    "- Keep uncertainty exactly as recorded: 'about 3 weeks' stays approximate, '2-3 weeks' stays a range.\n"
    "- Items marked 'patient does not know', 'patient declined' or 'not asked' must be reported as such, "
    "never as normal or absent.\n"
    "- Name a medicine only if the intake names it; otherwise say the name is not known.\n"
    "- Then one line starting 'Current medications:' listing medicines the patient mentioned, "
    "or 'None reported'.\n\nINTAKE:\n{note}"
)


def write_hpi(model, processor, session, max_new_tokens=400):
    """Narrative HPI from the deterministic note. LoRA adapters are switched off for this call,
    because they were trained only for JSON extraction."""
    note = session.structured_note()
    msgs = [
        {"role": "system", "content": [{"type": "text", "text": HPI_SYSTEM}]},
        {"role": "user", "content": [{"type": "text", "text": HPI_USER.format(note=note)}]},
    ]
    ctx = contextlib.nullcontext()
    try:
        from peft import PeftModel
        if isinstance(model, PeftModel):
            ctx = model.disable_adapter()
    except ImportError:
        pass
    with ctx:
        hpi = generate(model, processor, msgs, max_new_tokens=max_new_tokens)
    return hpi, ae.unsupported_numbers(hpi, note)


def doctor_handoff(session, hpi=None, unsupported=()):
    """Markdown packet for the remote doctor. The structured note is the source of truth."""
    flags = session.red_flags()
    parts = ["## Intake summary for remote physician"]
    if flags:
        parts.append("### ⚠ Flags for physician review (rule-based, not a diagnosis)")
        parts.append("\n".join(f"- {f['flag']}" + (f" ({f['section']})" if f["section"] else "")
                               for f in flags))
    if hpi:
        parts.append("### History of present illness (AI draft, verify against intake below)")
        parts.append(hpi)
        if unsupported:
            parts.append(f"> Check: numbers {', '.join(unsupported)} in the draft are not in the intake.")
    parts.append("### Structured intake (confirmed by health worker)")
    parts.append("```\n" + session.structured_note() + "\n```")
    return "\n\n".join(parts)
