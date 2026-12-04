"""One full intake through the API for every complaint in every language, with a model that answers
like a perfect one. Slow (a few minutes): python -m pytest -q --slow"""
import pytest

import ayu_engine as ae
from conftest import wav_bytes

AUDIO = wav_bytes()


def confirm_body(p):
    if p["status"] == "answered":
        return {"action": "answer", "selected": p["selected"], "values": p["values"]}
    if p["status"] == "unknown":
        return {"action": "unknown", "selected": p["selected"]}
    if p["status"] == "declined":
        return {"action": "declined"}
    return {"action": "skip"}


@pytest.mark.slow
@pytest.mark.parametrize("lang", list(ae.PROTOCOL_LANGS))
def test_every_complaint_runs_to_the_handoff(client, lang):
    cfg = client.get("/v1/config").json()
    assert len(cfg["complaints"]) == 96
    failures = []
    for c in cfg["complaints"]:
        p = c["example_patient"]
        r = client.post("/v1/sessions", json={"complaint": c["name"], "age": p["age"], "sex": p["sex"], "language": lang})
        assert r.status_code == 200, (c["name"], r.text)
        sid, turn, n = r.json()["session_id"], r.json()["turn"], 0
        while turn is not None and n < 150:
            prop = client.post(f"/v1/sessions/{sid}/answer", content=AUDIO, headers={"Content-Type": "audio/wav"}).json()
            if not prop["valid"]:
                failures.append((c["name"], turn["key"], prop["errors"]))
            r = client.post(f"/v1/sessions/{sid}/confirm", json=confirm_body(prop))
            assert r.status_code == 200, (c["name"], lang, turn["key"], r.text)
            turn, n = r.json()["turn"], n + 1
        assert turn is None, f"{c['name']} ({lang}) did not finish in 150 questions"
        h = client.get(f"/v1/sessions/{sid}/handoff").json()
        assert h["done"] and h["complaints"][0] == c["name"] and f"► {c['name']}" in h["structured_note"]
        assert h["stats"]["answered_by_voice"] == n
        statuses = {x["status"] for x in h["records"]}
        assert statuses <= {"answered", "unknown", "declined", "skipped"}, statuses
    assert not failures, failures[:5]
