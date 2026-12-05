"""scripts/run_scripted_intake.py against the API in this process: a whole intake with the stand-in
model, sending each question's number with its confirm. Text-to-speech is replaced by a short tone
(the stand-in model doesn't listen), so this runs offline."""
import json
import pathlib
import sys

from conftest import KEY, wav_bytes

SCRIPTS = pathlib.Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import ayu_client  # noqa: E402
import run_scripted_intake as rsi  # noqa: E402


class InProcessApi:
    """ayu_client.Api's call(), over the test client instead of the network."""

    def __init__(self, client):
        self.client, self.confirms = client, []

    def call(self, method, path, body=None, content_type="application/json"):
        headers = {"X-API-Key": KEY}
        if isinstance(body, (bytes, bytearray)):
            r = self.client.request(method, path, content=body, headers={**headers, "Content-Type": content_type})
        else:
            r = self.client.request(method, path, json=body, headers=headers)
        if path.endswith("/confirm"):
            self.confirms.append(body)
        if r.status_code >= 400:
            raise ayu_client.ApiError(r.status_code, r.json().get("detail"))
        return r.json(), 1


def test_a_scripted_intake_sends_question_numbers(client, tmp_path, monkeypatch):
    def tone(text, lang, wav, rng):
        pathlib.Path(wav).write_bytes(wav_bytes(0.5))
        return True
    monkeypatch.setattr(rsi, "speak", tone)
    api = InProcessApi(client)
    entry = {"name": "Knee pain"}
    rows, case = rsi.run_intake(api, entry, "en", {"age": 58, "sex": "F"}, seed=1, history=False,
                                want_hpi=False, max_questions=80, tmp=tmp_path, verbose=False)
    assert case["handoff"]["done"] is True
    assert rows                                               # questions were answered by "voice"
    numbers = [b["turn"] for b in api.confirms]
    assert numbers == list(range(1, len(numbers) + 1))       # one confirm per question, in order
    assert case["handoff"]["stats"]["questions_recorded"] == len(numbers)
    json.dumps(case)                                          # the case is a valid demo-library entry
