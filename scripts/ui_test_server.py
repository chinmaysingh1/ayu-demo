"""
A local copy of the demo API for the iOS UI tests and screenshots of live-mode states. The model is
a stand-in that answers like a perfect model (the synthetic patient's intended answer), and a fault
file makes chosen routes fail or slow down, so the app's error states can be seen and tested.
Never run this on the pod.

    python scripts/ui_test_server.py --port 8765 --key ui-test-key --fault-file /tmp/ayu_fault.txt

The fault file holds zero or more lines "<route word> <what>", checked on every request:
    answer 503          /answer returns HTTP 503
    confirm 422         /confirm returns HTTP 422
    config 401          /v1/config returns HTTP 401
    answer slow 8       /answer waits 8 seconds first
An empty or missing file means no faults. Lines starting with # are ignored.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import random
import sys

SERVER = pathlib.Path(__file__).resolve().parent.parent / "server"
sys.path.insert(0, str(SERVER))

import ayu_datagen as dg  # noqa: E402
import ayu_engine as ae  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402
from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.model import StubBackend  # noqa: E402

MESSAGES = {401: "Wrong or missing API key (X-API-Key header).", 422: "option numbers must be between 1 and 3",
            503: "Model not available: still loading", 524: "A timeout occurred"}


class Oracle(StubBackend):
    def __init__(self):
        super().__init__(reply=self._reply, version="ui-test oracle (no model)")
        self.rng = random.Random(7)

    def _reply(self, turn, lang, audio):
        ex = dg.make_example(turn, lang, self.rng, i=self.rng.randrange(1000)) or \
            dg.make_example(turn, "en", self.rng, i=self.rng.randrange(1000))
        if ex is None:
            return json.dumps({"transcript": "", "status": "unclear", "selected": [], "values": {},
                               "other_findings": []})
        utt, gold = ex
        return ae.target_json(utt, gold["status"], gold["selected"], gold["values"], gold["other_findings"])


def rules(path: pathlib.Path):
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return []
    return [ln.split() for ln in lines if ln.strip() and not ln.startswith("#")]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--key", default="ui-test-key")
    ap.add_argument("--fault-file", required=True)
    ap.add_argument("--protocols", default=str(SERVER / "protocols"))
    ap.add_argument("--log-dir", default="/tmp/ayu_ui_test_logs")
    args = ap.parse_args()
    fault_file = pathlib.Path(args.fault_file)
    settings = Settings(api_key=args.key, backend="stub", adapter_dir="", base_model="",
                        protocols_dir=args.protocols, log_dir=args.log_dir, hpi_max_tokens=100,
                        session_ttl_min=60, max_audio_bytes=4 * 1024 * 1024)
    app = create_app(settings, backend=Oracle())

    @app.middleware("http")
    async def faults(request, call_next):
        for rule in rules(fault_file):
            word, what = rule[0], rule[1:]
            if word not in request.url.path or not what:
                continue
            if what[0] == "slow":
                await asyncio.sleep(float(what[1]) if len(what) > 1 else 10)
            elif what[0].isdigit():
                code = int(what[0])
                return JSONResponse({"detail": MESSAGES.get(code, f"injected HTTP {code}")}, status_code=code)
        return await call_next(request)

    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
