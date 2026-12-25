import sys, time, json, statistics as st, subprocess, tempfile, pathlib
import pathlib as _pl; ROOT = str(_pl.Path(__file__).resolve().parents[1])  # repo root
sys.path[:0] = [ROOT + "/server", ROOT + "/server/tests"]
from fastapi.testclient import TestClient
import ayu_engine as ae
from app.main import create_app
from app.model import StubBackend
from conftest import KEY, settings, wav_bytes
P = ae.load_protocols(ROOT + "/server/protocols")
tmp = pathlib.Path(tempfile.mkdtemp())
wav = tmp / "a.wav"; wav.write_bytes(wav_bytes(5.0, sr=44100))
m4a = tmp / "a.m4a"
subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-c:a", "aac", "-b:a", "64k", str(m4a)], check=True)
audio = m4a.read_bytes()
app = create_app(settings(tmp), backend=StubBackend(), protocols=P)
t_ans, t_conf, t_hand, nq = [], [], [], []
with TestClient(app) as c:
    c.headers.update({"X-API-Key": KEY})
    for comp in ["Knee pain", "Cough", "Abdominal pain", "Back pain", "Skin rash", "Vertigo", "Wound", "Palpitations"]:
        for lang in ("en", "hi"):
            r = c.post("/v1/sessions", json={"complaint": comp, "age": 45, "sex": "F", "language": lang}).json()
            sid = r["session_id"]; turn = r["turn"]; n = 0
            while turn:
                t0 = time.perf_counter(); a = c.post(f"/v1/sessions/{sid}/answer", content=audio, headers={"Content-Type": "audio/mp4"}); t_ans.append(time.perf_counter() - t0)
                assert a.status_code == 200, a.text
                t0 = time.perf_counter(); r = c.post(f"/v1/sessions/{sid}/confirm", json={"action": "skip", "turn": turn["number"]}); t_conf.append(time.perf_counter() - t0)
                assert r.status_code == 200, r.text
                r = r.json(); n += 1
                turn = None if r["done"] else r["turn"]
            t0 = time.perf_counter(); h = c.get(f"/v1/sessions/{sid}/handoff"); t_hand.append(time.perf_counter() - t0); assert h.status_code == 200
            nq.append(n)
def s(x): x = sorted(v * 1000 for v in x); return dict(n=len(x), median=round(st.median(x), 1), p95=round(x[int(0.95 * len(x)) - 1], 1), max=round(x[-1], 1))
out = dict(answer_ms=s(t_ans), confirm_ms=s(t_conf), handoff_ms=s(t_hand), visits=len(nq), audio_bytes=len(audio))
print(json.dumps(out)); json.dump(out, open(ROOT + "/evaluation/bench.json", "w"))
