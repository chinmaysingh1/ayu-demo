import io
import json
import os
import pathlib
import random
import sys
import wave

import numpy as np
import pytest

SERVER = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVER))

import ayu_datagen as dg  # noqa: E402
import ayu_engine as ae  # noqa: E402
from app.config import Settings  # noqa: E402
from app.model import StubBackend  # noqa: E402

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


def pytest_addoption(parser):
    parser.addoption("--slow", action="store_true", default=False,
                     help="also run slow tests (every complaint in every language, a few minutes)")


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: takes minutes; run with --slow")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--slow"):
        return
    skip = pytest.mark.skip(reason="slow: run with --slow")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip)


KEY = "test-key"


def settings(tmp_path):
    return Settings(api_key=KEY, backend="stub", adapter_dir="", base_model="", protocols_dir="",
                    log_dir=str(tmp_path / "logs"), hpi_max_tokens=100, session_ttl_min=60,
                    max_audio_bytes=4 * 1024 * 1024)


class Oracle(StubBackend):
    """Answers like a perfect model: the synthetic patient's own target JSON for this question."""

    def __init__(self):
        super().__init__(reply=self._reply, version="oracle")
        self.rng = random.Random(7)

    def _reply(self, turn, lang, audio):
        ex = dg.make_example(turn, lang, self.rng, i=self.rng.randrange(1000)) or \
            dg.make_example(turn, "en", self.rng, i=self.rng.randrange(1000))
        if ex is None:
            return json.dumps({"transcript": "", "status": "unclear", "selected": [], "values": {}, "other_findings": []})
        utt, gold = ex
        return ae.target_json(utt, gold["status"], gold["selected"], gold["values"], gold["other_findings"])


@pytest.fixture
def client(tmp_path, protocols):
    from app.main import create_app
    from fastapi.testclient import TestClient
    app = create_app(settings(tmp_path), backend=Oracle(), protocols=protocols)
    with TestClient(app) as c:
        c.headers["X-API-Key"] = KEY
        yield c


