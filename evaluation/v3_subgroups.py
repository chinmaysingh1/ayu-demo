"""Subgroup and sensitivity analyses for the v3 adapter, pooled over test and test_unseen (300 turns).

Reads the per-turn files in v3_eval/ (written by notebook 2) and writes v3_subgroups.json:
- full-turn accuracy by answer type (single choice, multiple choice, typed value)
- other findings when the patient volunteered a complaint, and spurious findings when they did not
- full-turn accuracy with lenient value matching (hedges ignored, any non-empty free text accepted)

These are descriptive. The planned comparison is per split, in v3_stats.py.
"""
import csv
import json
import pathlib
import re

HERE = pathlib.Path(__file__).parent
D = HERE / "v3_eval"
HEDGES = re.compile(
    r"\b(about|around|approximately|approx\.?|roughly|maybe|nearly|almost|like|some|"
    r"unos|unas|aproximadamente|como|casi|más o menos)\b|लगभग|करीब|क़रीब|सुमारे|जवळपास|अंदाजे|~",
    re.IGNORECASE,
)


def load(name):
    with open(D / f"{name}.csv", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def parse(raw):
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def full(r):
    return all(int(r[k]) for k in ("json_ok", "status_ok", "selection_exact", "values_ok"))


def norm(v):
    s = HEDGES.sub(" ", str(v)).lower()
    return re.sub(r"[\s,.;:!?¿¡]+", " ", s).strip()


def values_lenient(r):
    if int(r["values_ok"]):
        return True
    gold, pred = parse(r["gold"]), parse(r["raw"])
    if gold is None or pred is None:
        return False
    gv, pv = gold.get("values") or {}, pred.get("values") or {}
    if set(gv) != set(pv):
        return False
    for k, g in gv.items():
        p = pv[k]
        if re.search(r"\d", str(g)):  # durations, dates and numbers: compare without the hedge
            if norm(g) != norm(p):
                return False
        elif not str(p).strip():  # free text: any non-empty value
            return False
    return True


def findings(row):
    g = parse(row["gold"])
    return bool(g and g.get("other_findings"))


rows = {m: load(f"{m}_test") + load(f"{m}_unseen") for m in ("base", "ft")}
assert [(r["section"], r["utterance"], r["lang"]) for r in rows["base"]] == [
    (r["section"], r["utterance"], r["lang"]) for r in rows["ft"]
], "rows not paired"

out = {}
for m, rr in rows.items():
    res = {"n": len(rr), "by_mode": {}}
    for mode in sorted({r["mode"] for r in rr}):
        sub = [r for r in rr if r["mode"] == mode]
        res["by_mode"][mode] = {"n": len(sub), "full": sum(full(r) for r in sub)}
    with_f = [r for r in rr if findings(r)]
    without = [r for r in rr if not findings(r)]
    res["mention"] = {"n": len(with_f), "findings_exact": sum(int(r["findings_exact"]) for r in with_f)}
    res["no_mention"] = {"n": len(without), "spurious_finding": sum(1 - int(r["findings_exact"]) for r in without)}
    res["full_strict"] = sum(full(r) for r in rr)
    res["full_lenient"] = sum(
        all(int(r[k]) for k in ("json_ok", "status_ok", "selection_exact")) and values_lenient(r) for r in rr
    )
    out[m] = res

with open(HERE / "v3_subgroups.json", "w", encoding="utf-8") as fh:
    json.dump(out, fh, indent=1)
print(json.dumps(out, indent=1))
