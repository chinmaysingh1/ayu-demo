import sys, json, random, statistics as st
import pathlib as _pl; ROOT = str(_pl.Path(__file__).resolve().parents[1])  # repo root
sys.path[:0] = [ROOT + "/server"]
import ayu_engine as ae, ayu_datagen as dg
from app.catalog import example_patient
P = ae.load_protocols(ROOT + "/server/protocols")
comps = sorted(n for n in P if n not in ae.NOT_COMPLAINTS)
def run(c, lang, seed, hist):
    p = example_patient(P, c); pat = {"age": p["age"], "gender": p["sex"]}
    rng = random.Random(f"{c}|{lang}|{seed}")
    s = ae.IntakeSession(P, [c], pat, include_history=hist); n = 0; stat = {}
    while not s.done and n < 200:
        n += 1
        ex = dg.make_example(s.current, lang, rng) or dg.make_example(s.current, "en", rng)
        if ex is None: s.skip(); continue
        utt, g = ex; stat[g["status"]] = stat.get(g["status"], 0) + 1
        if g["status"] == "answered": s.submit(g["selected"], g["values"], utt, [])
        elif g["status"] == "unknown": s.mark_unknown(g["selected"], utt)
        elif g["status"] == "declined": s.mark_declined(utt)
        else: s.skip()
    return n, s.done
out = {}
for hist in (False, True):
    for lang in ("en", "hi", "mr", "es"):
        L = []
        for c in comps:
            for seed in range(5):
                n, done = run(c, lang, seed, hist); assert done, (c, lang); L.append(n)
        q = st.quantiles(L, n=4)
        out[f"{lang}_{'hist' if hist else 'complaint'}"] = dict(n=len(L), median=st.median(L), q1=q[0], q3=q[2], min=min(L), max=max(L), values=L)
        print(lang, hist, len(L), st.median(L), q, min(L), max(L))
json.dump(out, open(ROOT + "/evaluation/visits.json", "w"))
