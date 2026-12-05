"""
Run full intakes against the demo API, for one complaint, a list, or every complaint in the Ayu
protocol set, with a synthetic patient speaking every answer.

For each question the server asks, this script writes what a patient might say (same generator
as the training data), speaks it with a text-to-speech voice for the language, sends the clip to
/answer, scores the model's proposal against the intended answer, and confirms it the way a
health worker would: the model's answer if it was right, the intended answer if not. It prints
accuracy and latency per complaint and per language, and can write every question to a CSV.

    pip install edge-tts librosa soundfile numpy
    python scripts/run_scripted_intake.py --url https://POD_ID-8000.proxy.runpod.net --key KEY --complaint Cough

--complaint   one name ("Cough"), a comma-separated list ("Cough,Fever,Back pain"), "msk"
              (the 17 joint and muscle complaints), "pilot" (the 13 the evaluation pilot maps to)
              or "all" (every complaint: 96 intakes per language, about 2 to 3 hours of GPU time)
--lang        en, hi, mr, es, a list ("hi,es") or "all"
--age/--sex   used where the protocol allows that patient; otherwise each complaint's example
              patient from the server (e.g. a woman of 28 for menstrual complaints)
--add-mentioned  when the model hears another complaint ("my back hurts too"), add its protocol to
              the visit, as a health worker tapping "Add" would
--report      write one CSV row per question (for the results slides)
--save-demo   ios/AyuIntake: put each run into the app's demo library (DemoLibrary_<lang>.json),
              replacing that complaint's scripted case with real model output

Synthetic speech only. Never point this at real patient audio.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import pathlib
import random
import statistics
import tempfile
import time

from ayu_client import (Api, ApiError, ae, confirm_body_for, fits, library_path, load_library, save_library,
                        select_complaints, strip_languages, turn_from_dto)

import ayu_datagen as dg  # noqa: E402  (server/ is on sys.path via ayu_client)


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else None


def speak(text, lang, wav, rng):
    for _ in range(3):
        if asyncio.run(dg.speak(text, lang, wav, rng, add_noise=False)) is not None:
            return True
        time.sleep(2)
    return False


def run_intake(api, entry, lang, patient, seed, history, want_hpi, max_questions, tmp, verbose, add_mentioned=False):
    """One complete intake. Returns (rows, case) where case is a demo-library case of this run."""
    start, _ = api.call("POST", "/v1/sessions", {"complaint": entry["name"], "age": patient["age"],
                                                 "sex": patient["sex"], "language": lang,
                                                 "include_history": history})
    sid, turn = start["session_id"], start["turn"]
    rng = random.Random(f"{seed}|{entry['name']}|{lang}")
    steps, rows = [], []
    while turn is not None:
        if len(steps) >= max_questions:
            body = {"action": "end", "selected": [], "values": {}}
            resp, _ = api.call("POST", f"/v1/sessions/{sid}/confirm", body)
            steps.append({"proposal": None, "confirm": resp})
            break
        t = turn_from_dto(turn)
        spoken = lang
        ex = dg.make_example(t, lang, rng, i=rng.randrange(1000))
        if ex is None:                      # no translated labels for this question
            ex, spoken = dg.make_example(t, "en", rng, i=rng.randrange(1000)), "en"
        wav = tmp / f"q{len(steps):03d}.wav"
        if ex is None or not speak(ex[0], spoken, wav, rng):
            body = confirm_body_for("skip", [], {}, turn["number"])
            resp, _ = api.call("POST", f"/v1/sessions/{sid}/confirm", body)
            steps.append({"proposal": None, "confirm": resp})
            turn = resp["turn"]
            continue
        utt, gold = ex
        prop, rtt = api.call("POST", f"/v1/sessions/{sid}/answer", wav.read_bytes(), "audio/wav")
        added = None
        if add_mentioned and prop.get("suggested_complaints"):
            added, _ = api.call("POST", f"/v1/sessions/{sid}/complaints", {"add": prop["suggested_complaints"]})
            if verbose and added["added"]:
                print(f"    + added {', '.join(added['added'])} (mentioned by the patient)")
        pred = {"status": prop["status"], "selected": prop["selected"],
                "values": {int(k): v for k, v in prop["values"].items()}, "other_findings": prop["other_findings"]}
        m = ae.score(pred, gold, t, prop["errors"] or None)
        correct = bool(m["status_ok"] and m["selection_exact"] and m["values_ok"])
        body = (confirm_body_for(prop["status"], prop["selected"], prop["values"], turn["number"]) if correct
                else confirm_body_for(gold["status"], gold["selected"], gold["values"], turn["number"]))   # health worker fixes it
        try:
            resp, _ = api.call("POST", f"/v1/sessions/{sid}/confirm", body)
        except ApiError as e:
            if verbose:
                print(f"    confirm refused ({e.detail}); skipping this question")
            body = confirm_body_for("skip", [], {}, turn["number"])
            resp, _ = api.call("POST", f"/v1/sessions/{sid}/confirm", body)
        steps.append({"proposal": prop, "added": added, "confirm": resp})
        rows.append({"complaint": entry["name"], "lang": lang, "age": patient["age"], "sex": patient["sex"],
                     "section": t.section, "key": t.key, "mode": t.mode, "gold_status": gold["status"],
                     "model_status": prop["status"], "status_ok": m["status_ok"],
                     "selection_exact": m["selection_exact"], "values_ok": m["values_ok"],
                     "correct": int(correct), "rtt_ms": rtt, "model_ms": prop["timing"]["model_ms"],
                     "said": utt, "heard": prop["transcript"]})
        if verbose:
            mark = "✓" if correct else "✗"
            print(f"  {mark} {t.key[:38]:<38} said: {utt[:46]:<46} model: {prop['status']} {prop['selected']} "
                  f"{prop['values'] or ''} ({rtt} ms)")
        turn = resp["turn"]

    handoff, _ = api.call("GET", f"/v1/sessions/{sid}/handoff")
    hpi = None
    if want_hpi:
        try:
            hpi, _ = api.call("POST", f"/v1/sessions/{sid}/hpi")
        except ApiError as e:
            print(f"  HPI failed: {e}")
    case = {"kind": "recorded", "note": "Recorded from the live model with synthetic text-to-speech answers.",
            "created": dt.datetime.now().isoformat(timespec="seconds"), "model_version": prop_version(steps),
            "complaint": entry["name"], "language": lang, "age": patient["age"], "sex": patient["sex"],
            "start": start, "steps": steps, "handoff": handoff, "hpi": hpi}
    return rows, case


def prop_version(steps):
    return next((s["proposal"].get("model_version") for s in steps if s["proposal"]), None)


def summarize(label, rows):
    if not rows:
        return f"{label:<34} no questions answered by voice"
    acc = sum(r["correct"] for r in rows) / len(rows)
    rtt = statistics.median(r["rtt_ms"] for r in rows)
    mms = statistics.median(r["model_ms"] for r in rows)
    return f"{label:<34} {len(rows):4d} q  {acc:6.0%} fully right  round trip {rtt:6.0f} ms  model {mms:6.0f} ms"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True)
    ap.add_argument("--key", required=True)
    ap.add_argument("--complaint", required=True, help='a name, a comma-separated list, "msk", "pilot" or "all"')
    ap.add_argument("--lang", default="en", help='en, hi, mr, es, a comma-separated list or "all"')
    ap.add_argument("--age", type=float)
    ap.add_argument("--sex", choices=["F", "M"])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--history", action="store_true", help="also ask the past medical / family history sections")
    ap.add_argument("--no-hpi", action="store_true")
    ap.add_argument("--max-questions", type=int, default=60, help="end an intake after this many questions")
    ap.add_argument("--add-mentioned", action="store_true", help="add complaints the patient mentions to the visit")
    ap.add_argument("--report", help="CSV file, one row per question")
    ap.add_argument("--save-demo", help="ios/AyuIntake (or a DemoLibrary_<lang>.json file) to store these runs in")
    ap.add_argument("--quiet", action="store_true", help="one line per intake instead of one per question")
    args = ap.parse_args()

    langs = list(ae.PROTOCOL_LANGS) if args.lang.strip().lower() == "all" else [x.strip() for x in args.lang.split(",")]
    bad = [x for x in langs if x not in ae.PROTOCOL_LANGS]
    if bad:
        raise SystemExit(f"Unknown language {bad}; use en, hi, mr or es")
    api = Api(args.url, args.key)
    health, _ = api.call("GET", "/health")
    print(f"Server: {health['backend']} | {health['model_version']} | model loaded: {health['model_loaded']}")
    config, _ = api.call("GET", "/v1/config")
    entries = select_complaints(config, args.complaint)
    print(f"{len(entries)} complaint(s) x {len(langs)} language(s) = {len(entries) * len(langs)} intakes\n")

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ayu_tts_"))
    all_rows, failures, last_case = [], [], None
    for lang in langs:
        lib_path = library_path(args.save_demo, lang) if args.save_demo else None
        lib = load_library(lib_path) if lib_path else None
        for entry in entries:
            if args.age is not None and args.sex and fits(entry, args.age, args.sex):
                patient = {"age": args.age, "sex": args.sex}
            else:
                patient = entry["example_patient"]
            label = f"{entry['name']} [{lang}, {patient['age']:g} {patient['sex']}]"
            if not args.quiet:
                print(f"=== {label}")
            try:
                rows, case = run_intake(api, entry, lang, patient, args.seed, args.history, not args.no_hpi,
                                        args.max_questions, tmp, not args.quiet, args.add_mentioned)
            except ApiError as e:
                failures.append((label, str(e)))
                print(f"{label}: FAILED {e}")
                continue
            all_rows += rows
            last_case = case
            flags = "; ".join(f["flag"] for f in case["handoff"]["red_flags"])
            print(summarize(label, rows) + (f"  flags: {flags[:60]}" if flags else ""))
            if lib is not None:
                lib.update({"kind": "library", "language": lang, "protocol_commit": ae.PROTOCOL_COMMIT,
                            "config": strip_languages(config, {"en", lang})})
                lib["cases"][entry["name"]] = strip_languages(case, {"en", lang})
                save_library(lib_path, lib)          # after every intake, so a long run can be stopped

    print("\n" + "=" * 100)
    print(summarize("ALL", all_rows))
    for lang in langs:
        print(summarize(f"  language {lang}", [r for r in all_rows if r["lang"] == lang]))
    if len(entries) > 1:
        msk = [r for r in all_rows if r["complaint"] in ae.MSK_COMPLAINTS]
        print(summarize("  joint and muscle complaints", msk))
        print(summarize("  all other complaints", [r for r in all_rows if r["complaint"] not in ae.MSK_COMPLAINTS]))
        by_c = {}
        for r in all_rows:
            by_c.setdefault(r["complaint"], []).append(r["correct"])
        worst = sorted(by_c.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))[:8]
        print("  lowest accuracy: " + ", ".join(f"{c} {sum(v) / len(v):.0%}" for c, v in worst))
    if all_rows:
        rtts = [r["rtt_ms"] for r in all_rows]
        print(f"  round trip p95 {pct(rtts, .95)} ms")
    if failures:
        print(f"\n{len(failures)} intake(s) failed to start or finish:")
        for label, err in failures:
            print(f"  {label}: {err}")
    if args.report and all_rows:
        with open(args.report, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(all_rows[0]))
            w.writeheader()
            w.writerows(all_rows)
        print(f"\nWrote {len(all_rows)} questions to {args.report}")
    if args.save_demo:
        print(f"Saved the runs into the app's demo library at {args.save_demo}. Rebuild the app in Xcode.")
    if len(entries) == 1 and len(langs) == 1 and last_case:
        if last_case["hpi"]:
            print(f"\nHPI draft:\n{last_case['hpi']['hpi']}")
            if last_case["hpi"]["unsupported_numbers"]:
                print(f"  check: numbers {last_case['hpi']['unsupported_numbers']} are not in the intake")
        print("\n" + last_case["handoff"]["structured_note"])


if __name__ == "__main__":
    main()
