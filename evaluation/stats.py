import sys, json, collections, statistics as st
import pathlib as _pl; ROOT = str(_pl.Path(__file__).resolve().parents[1])  # repo root
sys.path.insert(0, ROOT + "/server")
import ayu_engine as ae, ayu_datagen as dg
P = ae.load_protocols(ROOT + "/server/protocols")
out = {}
names = sorted(P)
complaints = [n for n in names if n not in ae.NOT_COMPLAINTS]
out["n_sections"] = len(names); out["n_complaints"] = len(complaints)
qpc = {n: sum(1 for _ in ae.iter_turns(n, P[n])) for n in names}
cq = [qpc[n] for n in complaints]
out["questions_per_complaint"] = dict(median=st.median(cq), min=min(cq), max=max(cq), total=sum(cq))
out["history_questions"] = {n: qpc[n] for n in ae.HISTORY_SECTIONS}
out["total_turns_all_sections"] = sum(qpc.values())
# label translation coverage
cov = collections.Counter(); tot = 0; modes = collections.Counter(); itypes = collections.Counter()
for n in names:
    for t in ae.iter_turns(n, P[n]):
        modes[t.mode] += 1
        labs = [t.prompt] + [o.label for o in t.options]
        for o in t.options:
            if o.input_type: itypes[o.input_type] += 1
        for L in labs:
            tot += 1
            for lg in ("hi", "mr", "es"):
                if (L or {}).get(lg): cov[lg] += 1
out["turn_modes"] = dict(modes); out["input_types"] = dict(itypes)
out["label_coverage"] = {k: round(100 * v / tot, 1) for k, v in cov.items()}; out["n_labels"] = tot
# v2 dataset
HOLD = ("Ear pain", "Toothache", "Red eye")
secs = [x for x in dict.fromkeys(ae.MSK_COMPLAINTS + ae.PILOT_COMPLAINTS + ae.HISTORY_SECTIONS) if x not in HOLD]
out["v2_sections"] = secs
rows, groups, parts = dg.generate(P, secs, HOLD, langs=dg.V2_LANGS, cfg=dg.V2_CONFIG)
out["v2_rows"] = len(rows)
out["v2_signatures"] = dict(collections.Counter(parts.values()))
pl = collections.defaultdict(collections.Counter)
for r in rows: pl[r["partition"]][r["lang"]] += 1
out["v2_partition_lang"] = {k: dict(v) for k, v in pl.items()}
out["v2_status"] = dict(collections.Counter(r["target"]["status"] for r in rows))
out["v2_mode"] = dict(collections.Counter(r["mode"] for r in rows))
out["v2_findings_rows"] = sum(1 for r in rows if r["target"]["other_findings"])
out["v2_status_by_partition"] = {p: dict(collections.Counter(r["target"]["status"] for r in rows if r["partition"] == p)) for p in pl}
checks = dg.validate_rows(rows, groups, parts, HOLD, langs=dg.V2_LANGS)
out["v2_checks"] = [[c["check"], c["checked"], c["failed"]] for c in checks]
# v2.1 all, 4 langs
rows2, g2, p2 = dg.generate(P, [n for n in names if n != "Physical Examination" and n not in HOLD], HOLD)
out["v21_rows"] = len(rows2); out["v21_train"] = sum(r["partition"] == "train" for r in rows2)
out["v21_partition"] = dict(collections.Counter(r["partition"] for r in rows2))
# demo library visit lengths
vis = {}
for lg in ("en", "hi", "mr", "es"):
    d = json.load(open(f"{ROOT}/ios/AyuIntake/DemoLibrary_{lg}.json"))
    L = [len(c["steps"]) for c in d["cases"].values()]
    vis[lg] = dict(n=len(L), median=st.median(L), min=min(L), max=max(L), q1=st.quantiles(L, n=4)[0], q3=st.quantiles(L, n=4)[2])
    vis[lg + "_lengths"] = L
out["demo_visits"] = vis
json.dump(out, open(ROOT + "/evaluation/stats.json", "w"), ensure_ascii=False, indent=1, default=str)
print(json.dumps({k: v for k, v in out.items() if k not in ("demo_visits",)}, ensure_ascii=False, default=str)[:4000])
print({k: v for k, v in vis.items() if not k.endswith("_lengths")})
