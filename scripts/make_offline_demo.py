"""
Build the app's demo-mode library: one saved intake for EVERY complaint, in each language, with
no model and no server. Writes ios/AyuIntake/DemoLibrary_<lang>.json.

The answers are scripted (the synthetic patient's intended answers, as if the model got every
one right), so the app labels these cases "replaying saved answers, not live". To replace a case
with a run recorded from the real model, use run_scripted_intake.py --save-demo (it updates the
same library file).

    python scripts/make_offline_demo.py --protocols server/protocols --out ios/AyuIntake
    python scripts/make_offline_demo.py ... --langs es --complaints "Cough,Fever"   (only some)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import random
import sys

SERVER = pathlib.Path(__file__).resolve().parent.parent / "server"
sys.path.insert(0, str(SERVER))

import ayu_datagen as dg  # noqa: E402
import ayu_engine as ae  # noqa: E402
from app.catalog import catalog, complaints_of, example_patient, select, suggested_complaints  # noqa: E402
from ayu_client import library_path, load_library, save_library, strip_languages  # noqa: E402
from app.sessions import SessionState, handoff_dto, turn_dto  # noqa: E402


# The case the user asked about: knee pain, with back pain mentioned along the way.
SHOWCASE = {"Knee pain": "Back pain"}


def scripted_case(P, complaint, patient, lang, seed, max_added=1):
    """One complete intake where the 'model' proposes exactly the synthetic patient's intended answer.
    When the patient mentions another Ayu complaint, the scripted health worker adds it (at most
    `max_added` per case, so a demo stays a reasonable length)."""
    rng = random.Random(f"{complaint}|{lang}|{seed}")
    s = ae.IntakeSession(P, [complaint], {"age": patient["age"], "gender": patient["sex"]}, include_history=False)
    start = {"session_id": "demo", "turn": turn_dto(s), "done": s.done, "complaints": complaints_of(s)}
    steps = []
    while not s.done and len(steps) < 80:
        t = s.current
        ex = dg.make_example(t, lang, rng, i=rng.randrange(1000)) or dg.make_example(t, "en", rng, i=rng.randrange(1000))
        if ex is None:
            s.skip()
            steps.append({"proposal": None,
                          "confirm": {"result": "saved", "source": "chw", "done": s.done, "turn": turn_dto(s)}})
            continue
        utt, g = ex
        prop = {"status": g["status"], "transcript": utt, "selected": list(g["selected"]),
                "values": {str(k): v for k, v in g["values"].items()}, "other_findings": list(g["other_findings"]),
                "valid": True, "errors": [], "timing": None, "model_version": "scripted",
                "suggested_complaints": suggested_complaints(P, s, g["other_findings"])}
        added = None
        room = max_added - (len(complaints_of(s)) - 1)
        if prop["suggested_complaints"] and room > 0:      # the scripted health worker adds what was mentioned
            a, skipped = s.add_complaints(P, prop["suggested_complaints"][:room])
            added = {"added": a, "skipped": [{"name": n, "reason": r} for n, r in skipped],
                     "complaints": complaints_of(s), "done": s.done, "turn": turn_dto(s)}
        if g["status"] == "answered":
            s.submit(g["selected"], g["values"], utt, g["other_findings"], source="model")
        elif g["status"] == "unknown":
            s.mark_unknown(g["selected"], utt, g["other_findings"], source="model")
        elif g["status"] == "declined":
            s.mark_declined(utt, source="model")
        else:
            s.skip()
        steps.append({"proposal": prop, "added": added,
                      "confirm": {"result": "saved", "source": "model", "done": s.done, "turn": turn_dto(s)}})
    if not s.done:
        s.stop()
    st = SessionState("demo", s, complaint, lang)
    st.audio_turns = sum(1 for x in steps if x["proposal"])
    case = {"kind": "scripted",
            "note": "Scripted answers (the synthetic patient's intended answers), not model output.",
            "created": dt.date.today().isoformat(), "model_version": "scripted",
            "complaint": complaint, "language": lang, "age": patient["age"], "sex": patient["sex"],
            "start": start, "steps": steps, "handoff": handoff_dto(st), "hpi": None}
    return case, {"flags": bool(st.session.red_flags()), "statuses": {r.status for r in s.records}, "n": len(steps),
                  "added": complaints_of(s)[1:]}


def pick_case(P, complaint, patient, lang, tries=40):
    """A case that shows the engine off: a red flag if the protocol can raise one, more than one answer
    status, and a length that suits a live demo. Falls back to the best case found."""
    best = None
    want = SHOWCASE.get(complaint)
    for seed in range(tries * (3 if want else 1)):
        case, info = scripted_case(P, complaint, patient, lang, seed)
        # most cases stay on their own complaint; the showcase adds the complaint the patient mentions
        score = (info["flags"], len(info["statuses"]) >= 2, 6 <= info["n"] <= (40 if want else 30),
                 (want in info["added"]) if want else not info["added"])
        if all(score):
            return case
        if best is None or score > best[0]:
            best = (score, case)
    return best[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--protocols", required=True)
    ap.add_argument("--out", required=True, help="folder for DemoLibrary_<lang>.json (ios/AyuIntake)")
    ap.add_argument("--langs", default=",".join(ae.PROTOCOL_LANGS))
    ap.add_argument("--complaints", default="all", help='"all", "msk", "pilot" or a comma-separated list')
    args = ap.parse_args()
    P = ae.load_protocols(args.protocols)
    cat = catalog(P)
    names = select(P, args.complaints)
    for lang in args.langs.split(","):
        keep = {"en", lang}
        path = library_path(args.out, lang)
        lib = load_library(path)
        lib.update({"kind": "library", "language": lang, "protocol_commit": ae.PROTOCOL_COMMIT,
                    "config": strip_languages({"complaints": cat,
                                               "languages": [{"code": c, "name": ae.LANG_NAMES[c]}
                                                             for c in ae.PROTOCOL_LANGS],
                                               "backend": "demo", "model_version": "scripted",
                                               "protocol_commit": ae.PROTOCOL_COMMIT}, keep)})
        flags = 0
        for name in names:
            if lib["cases"].get(name, {}).get("kind") == "recorded":
                continue                      # never overwrite a run recorded from the real model
            case = pick_case(P, name, example_patient(P, name), lang)
            flags += bool(case["handoff"]["red_flags"])
            lib["cases"][name] = strip_languages(case, keep)
        save_library(path, lib)
        print(f"{path}: {len(lib['cases'])} complaints ({flags} of the new cases show a red flag), "
              f"{path.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
