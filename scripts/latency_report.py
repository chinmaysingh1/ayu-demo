"""
Latency per turn from the server's timing log, for the results slide.

    download /workspace/ayu-data/logs/turns.jsonl from the pod (JupyterLab), then:
    python scripts/latency_report.py turns.jsonl [--since 2026-12-08]
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import statistics


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--since", help="only events on or after this date (YYYY-MM-DD)")
    args = ap.parse_args()
    since = dt.datetime.fromisoformat(args.since).timestamp() if args.since else 0
    with open(args.log, encoding="utf-8") as f:
        events = [json.loads(x) for x in f if x.strip()]
    events = [e for e in events if e.get("ts", 0) >= since]
    answers = [e for e in events if e["event"] == "answer"]
    if not answers:
        raise SystemExit("No answer events in this log.")
    print(f"{len(answers)} voice answers in {len({e['session'] for e in answers})} intakes\n")
    print(f"{'':<16}{'median ms':>10}{'p95 ms':>10}")
    for k in ("decode_ms", "model_ms", "server_ms"):
        xs = [e[k] for e in answers]
        print(f"{k:<16}{statistics.median(xs):>10.0f}{pct(xs, .95):>10}")
    by_lang = collections.defaultdict(list)
    for e in answers:
        by_lang[e["lang"]].append(e["model_ms"])
    print("\nmodel ms by language: " + ", ".join(f"{k} {statistics.median(v):.0f} (n={len(v)})" for k, v in sorted(by_lang.items())))
    confirms = [e for e in events if e["event"] == "confirm" and e.get("had_proposal")]
    if confirms:
        kept = sum(e["source"] == "model" for e in confirms)
        print(f"\nHealth worker kept the model's answer {kept}/{len(confirms)} times ({kept / len(confirms):.0%})")
    first = {e["session"]: e.get("complaint", "?") for e in events if e["event"] == "start"}
    if len(set(first.values())) > 1:      # several complaints: kept rate per (main) complaint
        kept_by = collections.defaultdict(lambda: [0, 0])
        for e in confirms:
            k = kept_by[first.get(e["session"], "?")]
            k[0] += e["source"] == "model"
            k[1] += 1
        rows = sorted(kept_by.items(), key=lambda kv: kv[1][0] / kv[1][1])
        print(f"\nModel answer kept, by main complaint ({len(rows)} complaints, lowest first):")
        for name, (kept_n, total) in rows:
            print(f"  {name:<34} {kept_n:4d}/{total:<4d} {kept_n / total:5.0%}")
    added = [e for e in events if e["event"] == "add_complaints" and e.get("added")]
    if added:
        print(f"\nComplaints added during visits (mentioned by the patient): "
              f"{sum(len(e['added']) for e in added)} in {len({e['session'] for e in added})} intakes")
    hpis = [e["model_ms"] for e in events if e["event"] == "hpi"]
    if hpis:
        print(f"HPI drafts: {len(hpis)}, median {statistics.median(hpis) / 1000:.1f} s")
    gpu_s = sum(e["model_ms"] for e in answers) / 1000 + sum(hpis) / 1000
    n_intakes = len({e["session"] for e in answers})
    print(f"\nGPU seconds per intake (model time only): {gpu_s / max(1, n_intakes):.0f} s. "
          "Multiply by your pod's price per second for cost per intake.")


if __name__ == "__main__":
    main()
