"""Input limits and privacy of error replies and logs."""
import json

from fastapi.testclient import TestClient

from app.main import create_app
from app.model import StubBackend
from app.sessions import SessionStore
from conftest import wav_bytes
from conftest import KEY, Oracle, settings
from test_api import start


def test_upload_limit_by_declared_length(tmp_path, protocols):
    s = settings(tmp_path)
    s = type(s)(**{**s.__dict__, "max_audio_bytes": 50_000})
    app = create_app(s, backend=Oracle(), protocols=protocols)
    with TestClient(app) as c:
        c.headers["X-API-Key"] = KEY
        sid = start(c)["session_id"]
        big = wav_bytes(seconds=3)                    # about 96 kB
        r = c.post(f"/v1/sessions/{sid}/answer", content=big, headers={"Content-Type": "audio/wav"})
        assert r.status_code == 413
        ok = c.post(f"/v1/sessions/{sid}/answer", content=wav_bytes(seconds=1), headers={"Content-Type": "audio/wav"})
        assert ok.status_code == 200, ok.text


def test_upload_limit_without_a_declared_length(tmp_path, protocols):
    """A streamed (chunked) body has no Content-Length; the cap still applies while reading."""
    s = settings(tmp_path)
    s = type(s)(**{**s.__dict__, "max_audio_bytes": 50_000})
    app = create_app(s, backend=Oracle(), protocols=protocols)
    with TestClient(app) as c:
        c.headers["X-API-Key"] = KEY
        sid = start(c)["session_id"]

        def chunks():
            for _ in range(20):
                yield b"\0" * 10_000

        r = c.post(f"/v1/sessions/{sid}/answer", content=chunks(), headers={"Content-Type": "audio/wav"})
        assert r.status_code == 413


def test_validation_errors_do_not_repeat_the_input(client):
    secret = "my private words about my illness"
    r = client.post("/v1/sessions", json={"complaint": "Knee pain", "age": secret, "sex": "F"})
    assert r.status_code == 422
    assert secret not in r.text
    detail = r.json()["detail"]
    assert detail and {"loc", "msg", "type"} == set(detail[0])
    sid = start(client)["session_id"]
    r = client.post(f"/v1/sessions/{sid}/confirm", json={"action": "answer", "selected": [1], "values": [secret]})
    assert r.status_code == 422 and secret not in r.text


def test_engine_errors_do_not_repeat_typed_values(client):
    sid = start(client, lang="en")["session_id"]      # Knee pain starts with a duration question
    secret = "zzz-not-a-duration"
    r = client.post(f"/v1/sessions/{sid}/confirm", json={"action": "answer", "selected": [1], "values": {"1": secret}})
    assert r.status_code == 422 and secret not in r.text


def test_add_complaints_logs_only_real_complaint_names(client, tmp_path):
    sid = start(client)["session_id"]
    free_text = "patient says her neighbour has the same thing"
    r = client.post(f"/v1/sessions/{sid}/complaints", json={"add": ["Back pain", free_text, "Knee pain"]})
    assert r.status_code == 200
    log = (tmp_path / "logs" / "turns.jsonl").read_text()
    assert free_text not in log
    event = [json.loads(x) for x in log.splitlines() if '"add_complaints"' in x][0]
    assert event["added"] == ["Back pain"] and event["skipped"] == ["Knee pain"] and event["skipped_unknown"] == 1


def test_request_size_limits(client):
    r = client.post("/v1/sessions", json={"complaints": ["Knee pain"] * 11, "age": 30, "sex": "F"})
    assert r.status_code == 422
    sid = start(client)["session_id"]
    assert client.post(f"/v1/sessions/{sid}/complaints", json={"add": []}).status_code == 422
    assert client.post(f"/v1/sessions/{sid}/confirm",
                       json={"action": "answer", "selected": list(range(61))}).status_code == 422


def test_session_store_expires_and_caps():
    store = SessionStore(ttl_min=0, max_sessions=3)
    a = store.add(object(), "Cough", "en")
    store.ttl = 3600
    ids = [store.add(object(), "Cough", "en").id for _ in range(4)]
    assert len(store) == 3 and store.get(ids[0]) is None and store.get(ids[-1]) is not None
    store.ttl = -1                                       # everything is now older than the TTL
    assert store.get(ids[-1]) is None and len(store) == 0
    assert store.get(a.id) is None


def test_stub_backend_reply_is_unclear(tmp_path, protocols):
    app = create_app(settings(tmp_path), backend=StubBackend(), protocols=protocols)
    with TestClient(app) as c:
        c.headers["X-API-Key"] = KEY
        sid = start(c)["session_id"]
        p = c.post(f"/v1/sessions/{sid}/answer", content=wav_bytes(), headers={"Content-Type": "audio/wav"}).json()
        assert p["status"] == "unclear" and p["selected"] == [] and p["valid"]


def test_handoff_counts_saved_questions_mid_visit(client):
    """The app checks this count before Try again on a failed save: if the server already saved the
    answer (its reply was lost), resending would save it against the next question."""
    sid = start(client, complaint="Knee pain", lang="en")["session_id"]
    h = lambda: client.get(f"/v1/sessions/{sid}/handoff", headers={"X-API-Key": KEY}).json()  # noqa: E731
    assert h()["stats"]["questions_recorded"] == 0
    for action in ["skip", "unknown", "declined"]:
        r = client.post(f"/v1/sessions/{sid}/confirm", headers={"X-API-Key": KEY},
                        json={"action": action, "selected": [], "values": {}})
        assert r.status_code == 200, r.text
    assert h()["stats"]["questions_recorded"] == 3
    assert h()["done"] is False


def _confirm(client, sid, **body):
    body = {"action": "skip", "selected": [], "values": {}, **body}
    return client.post(f"/v1/sessions/{sid}/confirm", headers={"X-API-Key": KEY}, json=body)


def test_a_repeated_confirm_is_saved_once(client):
    """A retry after a lost reply sends the same confirm again; with its question number it is not
    saved a second time against the next question."""
    start_body = start(client, complaint="Knee pain", lang="en")
    sid, first = start_body["session_id"], start_body["turn"]
    r1 = _confirm(client, sid, turn=first["number"])
    assert r1.status_code == 200 and r1.json()["result"] == "saved"
    second = r1.json()["turn"]
    assert second["number"] == first["number"] + 1
    r2 = _confirm(client, sid, turn=first["number"])          # the retry
    assert r2.status_code == 200, r2.text
    assert r2.json()["result"] == "already_saved"
    assert r2.json()["turn"] == second                        # still on the next question
    h = client.get(f"/v1/sessions/{sid}/handoff", headers={"X-API-Key": KEY}).json()
    assert h["stats"]["questions_recorded"] == 1


def test_a_confirm_for_a_later_question_is_refused(client):
    sid = start(client, complaint="Knee pain", lang="en")["session_id"]
    r = _confirm(client, sid, turn=5)
    assert r.status_code == 409
    assert _confirm(client, sid, turn=0).status_code == 422


def test_a_repeated_last_answer_after_the_visit_finished(client):
    sid = start(client, complaint="Knee pain", lang="en")["session_id"]
    numbers = []
    while True:
        h = client.get(f"/v1/sessions/{sid}/handoff", headers={"X-API-Key": KEY}).json()
        if h["done"]:
            break
        n = h["stats"]["questions_recorded"] + 1
        numbers.append(n)
        assert _confirm(client, sid, turn=n).status_code == 200
    again = _confirm(client, sid, turn=numbers[-1])
    assert again.status_code == 200 and again.json()["result"] == "already_saved"
    assert again.json()["done"] is True and again.json()["turn"] is None
    assert _confirm(client, sid).status_code == 409           # without a number: finished, as before


def test_confirm_without_a_number_works_as_before(client):
    sid = start(client, complaint="Knee pain", lang="en")["session_id"]
    for _ in range(2):
        assert _confirm(client, sid).json()["result"] == "saved"
    h = client.get(f"/v1/sessions/{sid}/handoff", headers={"X-API-Key": KEY}).json()
    assert h["stats"]["questions_recorded"] == 2


def test_typed_values_are_limited(client):
    from app.main import MAX_VALUE_CHARS
    sid = start(client, complaint="Knee pain", lang="en")["session_id"]
    long = _confirm(client, sid, action="answer", selected=[1], values={"1": "x" * (MAX_VALUE_CHARS + 1)})
    assert long.status_code == 422
    assert "x" * 50 not in long.text                          # the reply doesn't echo what was typed
    many = _confirm(client, sid, action="answer", selected=[1], values={str(i): "1" for i in range(61)})
    assert many.status_code == 422
    assert _confirm(client, sid, action="answer", selected=[1], values={"12345": "1"}).status_code == 422
