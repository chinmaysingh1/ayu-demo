"""
Write printable patient scripts from the app's demo library: one Markdown file per complaint, so
whoever plays the patient in a live demo can follow any case.

    python scripts/make_patient_script.py ios/AyuIntake/DemoLibrary_es.json demo/patient_scripts/es
    python scripts/make_patient_script.py ios/AyuIntake/DemoLibrary_es.json demo/patient_scripts/es --complaint Cough

If the patient sticks to the script and the health worker saves the scripted answer (fixing the
model if it mishears), the questions arrive in this order.
"""
import argparse
import json
import pathlib
import re


def slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def patient_text(case):
    age, sex = case.get("age"), case.get("sex")
    who = "female" if sex == "F" else "male" if sex == "M" else ""
    if age is None:
        return who
    return f"{'under 1 year' if age < 1 else f'{age:g}'}, {who}".strip(", ")


def script_for(case, lang):
    extra = [c for c in case["handoff"].get("complaints", []) if c != case["complaint"]]
    title = case["complaint"] + (f" (then {', '.join(extra)})" if extra else "")
    lines = [f"# {title}: patient script ({patient_text(case)}, language {lang})",
             "",
             "Synthetic case for a class demo. Not a real patient.",
             "",
             "Speak each answer after the health worker taps the mic. Small wording changes are fine; "
             "the content is what matters.",
             ""]
    turn = case["start"]["turn"]
    for step in case["steps"]:
        if turn is None:
            break
        p = turn["prompt"]
        q = p.get(lang) or p["en"]
        lines.append(f"**Q{turn['number']}. {q}**" + (f"  \n*{p['en']}*" if q != p["en"] else "") + "  ")
        prop = step.get("proposal")
        lines.append(f"Say: {prop['transcript']}" if prop and prop.get("transcript")
                     else "Say: (the health worker skips this one)")
        added = (step.get("added") or {}).get("added")
        if added:
            lines.append(f"*The app offers to add {', '.join(added)}; the health worker taps Add.*")
        lines.append("")
        turn = step["confirm"]["turn"]
    flags = [f["flag"] for f in case["handoff"]["red_flags"]]
    if flags:
        lines.append("Expected red flag(s) in the handoff: " + "; ".join(flags))
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("library", help="ios/AyuIntake/DemoLibrary_<lang>.json")
    ap.add_argument("out", help="folder for the scripts")
    ap.add_argument("--complaint", help="only this complaint")
    args = ap.parse_args()
    with open(args.library, encoding="utf-8") as f:
        lib = json.load(f)
    lang = lib["language"]
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cases = {k: v for k, v in lib["cases"].items() if not args.complaint or k.lower() == args.complaint.lower()}
    if not cases:
        raise SystemExit(f"No case for {args.complaint!r} in {args.library}")
    index = [f"# Patient scripts ({lang})", "", "One synthetic case per complaint, matching the app's demo mode.", "",
             "| Complaint | Patient | Questions | Red flag | Source |", "|---|---|---|---|---|"]
    for name, case in cases.items():
        f = out / f"{slug(name)}.md"
        f.write_text(script_for(case, lang), encoding="utf-8")
        flag = "yes" if case["handoff"]["red_flags"] else ""
        index.append(f"| [{name}]({f.name}) | {patient_text(case)} | {len(case['steps'])} | {flag} | {case['kind']} |")
    if not args.complaint:
        (out / "README.md").write_text("\n".join(index) + "\n", encoding="utf-8")
    print(f"wrote {len(cases)} script(s) to {out}")


if __name__ == "__main__":
    main()
