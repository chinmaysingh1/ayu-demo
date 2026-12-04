"""End-to-end API tests with a stand-in model (no GPU). Run: python -m pytest -q"""
import json
import random

import pytest
from fastapi.testclient import TestClient

import ayu_datagen as dg
import ayu_engine as ae
from app.config import Settings
from app.main import create_app
from app.model import StubBackend
from conftest import wav_bytes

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
    app = create_app(settings(tmp_path), backend=Oracle(), protocols=protocols)
    with TestClient(app) as c:
        c.headers["X-API-Key"] = KEY
        yield c


def start(c, complaint="Knee pain", lang="hi", sex="F", age=58):
    r = c.post("/v1/sessions", json={"complaint": complaint, "age": age, "sex": sex, "language": lang})
    assert r.status_code == 200, r.text
    return r.json()


def answer(c, sid):
    r = c.post(f"/v1/sessions/{sid}/answer", content=wav_bytes(), headers={"Content-Type": "audio/wav"})
    assert r.status_code == 200, r.text
    return r.json()


def test_health_and_key(tmp_path, protocols):
    app = create_app(settings(tmp_path), backend=StubBackend(), protocols=protocols)
    with TestClient(app) as c:
        assert c.get("/health").json()["model_loaded"] is True
        assert c.get("/v1/config").status_code == 401
        assert c.get("/v1/config", headers={"X-API-Key": "wrong"}).status_code == 401
        cfg = c.get("/v1/config", headers={"X-API-Key": KEY}).json()
        names = [x["name"] for x in cfg["complaints"]]
        assert "Knee pain" in names and "Past Medical History" not in names
        knee = next(x for x in cfg["complaints"] if x["name"] == "Knee pain")
        assert knee["group"] == "msk"


def test_turn_shape(client):
    s = start(client)
    t = s["turn"]
    assert t["number"] == 1 and t["section"] == "Knee pain"
    assert t["mode"] in ("single", "multi", "value") and t["options"]
    o = t["options"][0]
    assert set(o) == {"num", "label", "input_type", "exclusive", "dont_know", "synthetic"}
    assert set(o["label"]) == {"en", "hi", "mr", "es"} and set(t["prompt"]) == {"en", "hi", "mr", "es"}


def test_full_intake_with_a_perfect_model(client):
    s = start(client)
    sid, turns = s["session_id"], 0
    turn = s["turn"]
    while turn is not None and turns < 120:
        p = answer(client, sid)
        assert p["valid"], p
        if p["status"] == "answered":
            body = {"action": "answer", "selected": p["selected"], "values": p["values"]}
        elif p["status"] == "unknown":
            body = {"action": "unknown", "selected": p["selected"]}
        elif p["status"] == "declined":
            body = {"action": "declined"}
        else:
            body = {"action": "skip"}
        r = client.post(f"/v1/sessions/{sid}/confirm", json=body)
        assert r.status_code == 200, r.text
        j = r.json()
        if body["action"] != "skip":
            assert j["source"] == "model"
        turn = j["turn"]
        turns += 1
    assert turn is None and turns > 3
    h = client.get(f"/v1/sessions/{sid}/handoff").json()
    assert h["done"] and "► Knee pain" in h["structured_note"]
    assert h["stats"]["answered_by_voice"] == turns
    assert h["stats"]["accepted_from_model"] >= turns - 2
    hp = client.post(f"/v1/sessions/{sid}/hpi").json()
    assert "hpi" in hp and isinstance(hp["unsupported_numbers"], list)
    # finished intakes refuse more answers
    assert client.post(f"/v1/sessions/{sid}/answer", content=wav_bytes(),
                       headers={"Content-Type": "audio/wav"}).status_code == 409


def test_corrections_are_marked_as_health_worker(client):
    s = start(client, lang="en")
    sid, t = s["session_id"], s["turn"]
    assert t["mode"] == "value" and t["options"][0]["input_type"] == "duration"   # Knee pain: onset
    p = answer(client, sid)
    r = client.post(f"/v1/sessions/{sid}/confirm",
                    json={"action": "answer", "selected": [1], "values": {"1": "17 days"}})
    assert r.status_code == 200, r.text
    rec = client.get(f"/v1/sessions/{sid}/handoff").json()["records"][0]
    assert rec["values"] == {"Duration": "17 days"}
    assert rec["source"] == ("model" if p["values"].get("1") == "17 days" else "chw")
    assert rec["transcript"] == p["transcript"]       # what was heard stays attached to the record


def test_validation_errors_and_bad_input(client, protocols):
    # find a protocol whose first question is a duration value, to test the missing-value error
    s = start(client, lang="en")
    sid, t = s["session_id"], s["turn"]
    needs_value = next((o for o in t["options"] if o["input_type"] == "duration"), None)
    if needs_value:
        r = client.post(f"/v1/sessions/{sid}/confirm", json={"action": "answer", "selected": [needs_value["num"]]})
        assert r.status_code == 422 and "duration" in r.json()["detail"]
    r = client.post(f"/v1/sessions/{sid}/confirm", json={"action": "answer", "selected": [999]})
    assert r.status_code == 422
    r = client.post(f"/v1/sessions/{sid}/confirm", json={"action": "unknown", "selected": [99]})
    assert r.status_code == 422
    assert client.post(f"/v1/sessions/{sid}/answer", content=b"abc", headers={"Content-Type": "text/plain"}).status_code == 415
    assert client.post(f"/v1/sessions/{sid}/answer", content=b"RIFFjunk", headers={"Content-Type": "audio/wav"}).status_code == 400
    assert client.post("/v1/sessions/nope/confirm", json={"action": "skip"}).status_code == 404
    r = client.post("/v1/sessions", json={"complaint": "Not a complaint", "age": 30, "sex": "F"})
    assert r.status_code == 422


def test_sex_specific_protocol_rejected(client, protocols):
    female_only = [n for n, root in protocols.items()
                   if n not in ae.NOT_COMPLAINTS and str(root.get("gender", "")).strip() == "0"]
    if not female_only:
        pytest.skip("no female-only protocol at this commit")
    r = client.post("/v1/sessions", json={"complaint": female_only[0], "age": 30, "sex": "M"})
    assert r.status_code == 422


def test_end_marks_the_rest_not_asked(client):
    s = start(client, lang="mr")
    sid = s["session_id"]
    r = client.post(f"/v1/sessions/{sid}/confirm", json={"action": "skip"})
    assert r.status_code == 200
    r = client.post(f"/v1/sessions/{sid}/confirm", json={"action": "end"}).json()
    assert r["done"] and r["turn"] is None and r["result"] == "ended"
    h = client.get(f"/v1/sessions/{sid}/handoff").json()
    statuses = [x["status"] for x in h["records"]]
    assert statuses[0] == "skipped" and "not_asked" in statuses
    assert "not asked" in h["structured_note"]


def test_timing_log_has_no_patient_words(client, tmp_path):
    s = start(client)
    answer(client, s["session_id"])
    lines = (tmp_path / "logs" / "turns.jsonl").read_text().splitlines()
    events = [json.loads(x) for x in lines]
    ans = [e for e in events if e["event"] == "answer"][0]
    assert {"decode_ms", "model_ms", "server_ms", "audio_seconds"} <= set(ans)
    assert "transcript" not in json.dumps(events)


def test_spanish_intake(client):
    cfg = client.get("/v1/config").json()
    assert {"code": "es", "name": "Spanish"} in cfg["languages"]
    knee = next(c for c in cfg["complaints"] if c["name"] == "Knee pain")
    assert knee["label"]["es"] == "Dolor de rodilla"
    s = start(client, lang="es")
    t = s["turn"]
    assert t["prompt"]["es"].startswith("¿") and t["prompt"]["en"] != t["prompt"]["es"]
    sid, turns = s["session_id"], 0
    while t is not None and turns < 120:
        assert all(o["label"]["es"] for o in t["options"]), t     # every Knee pain option is translated
        p = answer(client, sid)
        assert p["valid"], p
        if p["status"] == "answered":
            body = {"action": "answer", "selected": p["selected"], "values": p["values"]}
        elif p["status"] == "unknown":
            body = {"action": "unknown", "selected": p["selected"]}
        elif p["status"] == "declined":
            body = {"action": "declined"}
        else:
            body = {"action": "skip"}
        j = client.post(f"/v1/sessions/{sid}/confirm", json=body).json()
        t, turns = j["turn"], turns + 1
    h = client.get(f"/v1/sessions/{sid}/handoff").json()
    assert h["done"] and h["language"] == "es" and "► Knee pain" in h["structured_note"]
    # Spanish values typed by a health worker normalise to the canonical English value
    s2 = start(client, lang="es")
    r = client.post(f"/v1/sessions/{s2['session_id']}/confirm",
                    json={"action": "answer", "selected": [1], "values": {"1": "unos 3 días"}})
    assert r.status_code == 200, r.text
    rec = client.get(f"/v1/sessions/{s2['session_id']}/handoff").json()["records"][0]
    assert rec["values"] == {"Duration": "about 3 days"}


def test_every_complaint_is_offered_and_starts(client, protocols):
    cfg = client.get("/v1/config").json()
    names = [c["name"] for c in cfg["complaints"]]
    assert len(names) == len([k for k in protocols if k not in ae.NOT_COMPLAINTS]) >= 90
    by = {c["name"]: c for c in cfg["complaints"]}
    assert by["Missed period"]["sex"] == "F" and by["Excessive crying"]["max_age"] == 2.0
    for c in cfg["complaints"]:          # every complaint starts for its example patient, in every language
        p = c["example_patient"]
        for lang in ("en", "hi", "mr", "es"):
            r = client.post("/v1/sessions", json={"complaint": c["name"], "age": p["age"], "sex": p["sex"],
                                                  "language": lang})
            assert r.status_code == 200, (c["name"], lang, r.text)
            assert r.json()["turn"]["prompt"]["en"]
    r = client.post("/v1/sessions", json={"complaint": "Missed period", "age": 40, "sex": "M", "language": "en"})
    assert r.status_code == 422


def test_several_complaints_and_adding_mentioned_ones(client):
    r = client.post("/v1/sessions", json={"complaints": ["Knee pain", "Cough"], "age": 58, "sex": "F",
                                          "language": "en", "include_history": True})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["complaints"] == ["Knee pain", "Cough"]
    sid, first = s["session_id"], s["turn"]["key"]
    # a mention of back pain and fever: Back pain has a protocol, fever does not (Ayu v3.1)
    r = client.post(f"/v1/sessions/{sid}/complaints", json={"add": ["Back pain", "Fever", "Cough", "Missed period"]})
    j = r.json()
    assert j["added"] == ["Back pain", "Missed period"] and j["turn"]["key"] == first
    assert {x["name"] for x in j["skipped"]} == {"Fever", "Cough"}
    assert j["complaints"] == ["Knee pain", "Cough", "Back pain", "Missed period"]
    order = []
    t = j["turn"]
    while t is not None:                     # complaints in order, then the history modules
        if not order or order[-1] != t["section"]:
            order.append(t["section"])
        t = client.post(f"/v1/sessions/{sid}/confirm", json={"action": "skip"}).json()["turn"]
    assert order[:4] == ["Knee pain", "Cough", "Back pain", "Missed period"] and order[4] == "Past Medical History"
    h = client.get(f"/v1/sessions/{sid}/handoff").json()
    assert h["complaints"] == ["Knee pain", "Cough", "Back pain", "Missed period"]
    assert client.post("/v1/sessions", json={"complaints": ["Knee pain", "Missed period"], "age": 40, "sex": "M",
                                             "language": "en"}).status_code == 422


def test_answer_suggests_mentioned_complaints(tmp_path, protocols):
    def reply(turn, lang, audio):
        return ae.target_json("Since 3 days. My back hurts too, and I have fever and a cough.", "answered", [1],
                              {1: "3 days"}, ["Back pain", "Fever", "Cough", "Knee pain"])
    app = create_app(settings(tmp_path), backend=StubBackend(reply=reply), protocols=protocols)
    with TestClient(app) as c:
        c.headers["X-API-Key"] = KEY
        sid = start(c, lang="en")["session_id"]
        p = answer(c, sid)
        assert p["suggested_complaints"] == ["Back pain", "Cough"]    # in the order mentioned; not Knee pain, not fever
