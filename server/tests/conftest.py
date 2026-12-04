import io
import os
import pathlib
import sys
import wave

import numpy as np
import pytest

SERVER = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

import ayu_engine as ae  # noqa: E402

CANDIDATES = [os.environ.get("AYU_PROTOCOLS_DIR", ""), str(SERVER / "protocols"),
              "/home/claude/ext/intelehealth-ayu-protocols"]


@pytest.fixture(scope="session")
def protocols():
    for c in CANDIDATES:
        if c and pathlib.Path(c, "protocols").exists():
            return ae.load_protocols(c)
    pytest.skip("protocols not found: run scripts/fetch_protocols.sh or set AYU_PROTOCOLS_DIR")


def wav_bytes(seconds=1.0, sr=16000):
    t = np.arange(int(seconds * sr)) / sr
    pcm = (0.2 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()
