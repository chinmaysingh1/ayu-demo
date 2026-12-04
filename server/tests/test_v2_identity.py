"""
The v2 adapter (lora_ayu_intake_v2) was trained on prompts built by the v2 engine. Every later change
(Spanish, every protocol, mentioned complaints) must leave English, Hindi and Marathi behaviour
byte-identical, or the v2 adapter would see prompts it never trained on. These hashes were taken from
the original v2 code on protocol commit 8172eab. If this test fails, the change broke that promise:
fix the change, do not update the hashes.
"""
import hashlib
import json
import random

import pytest

import ayu_datagen as dg
import ayu_engine as ae

EXPECTED = {
    "prompts": "5971bb978784f32c", "signatures": "1a6e630c349f9410", "labels": "ddf7b0b4fe839dd0",
    "n_turns": 1820, "system_prompt": "f71b748a75a99972", "visits": "8686de0e096f3905", "n_rows": 5111,
    "rows": "7c87475e09cd57d2", "partitions": "5d35d21e0101dc89", "checks": "4f40aac89144ff09",
    "normalise": "7a814a796ba70f6a", "n_vals": 2976,
}
V2_LANGS = ("en", "hi", "mr")
HOLDOUT = ("Ear pain", "Toothache", "Red eye")


def h(x):
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:16]


@pytest.fixture(scope="module")
def fingerprint(protocols):
    P = protocols
    out, prompts, sigs, labs = {}, [], [], []
    for name in sorted(P):
        for t in ae.iter_turns(name, P[name], None):
            sigs.append(t.signature())
            labs.append([t.prompt.get(lg) for lg in V2_LANGS] + [sorted(set(t.prompt_missing) & {"hi", "mr"})]
                        + [[o.label.get(lg) for lg in V2_LANGS] + [sorted(set(o.missing) & {"hi", "mr"})] for o in t.options])
            for lang in V2_LANGS:
                prompts.append(ae.build_user_text(t, lang))
    out.update(prompts=h(prompts), signatures=h(sigs), labels=h(labs), n_turns=len(sigs), system_prompt=h(ae.SYSTEM_PROMPT))
    notes = []
    for complaint, pat in [("Knee pain", {"age": 58, "gender": "F"}), ("Back pain", {"age": 40, "gender": "M"}),
                           ("Cough", {"age": 30, "gender": "F"}), ("Joint pain", {"age": 65, "gender": "M"})]:
        for lang in V2_LANGS:
            rng = random.Random(f"{complaint}{lang}")
            s = ae.IntakeSession(P, [complaint], pat, include_history=True)
            n = 0
            while not s.done and n < 120:
                n += 1
                ex = (dg.make_example(s.current, lang, rng, cfg=dg.V2_CONFIG)
                      or dg.make_example(s.current, "en", rng, cfg=dg.V2_CONFIG))
                if ex is None:
                    s.skip()
                    continue
                utt, g = ex
                if g["status"] == "answered":
                    s.submit(g["selected"], g["values"], utt, g["other_findings"])
                elif g["status"] == "unknown":
                    s.mark_unknown(g["selected"], utt)
                elif g["status"] == "declined":
                    s.mark_declined(utt)
                else:
                    s.skip()
            notes.append([s.structured_note(), s.red_flags()])
    out["visits"] = h(notes)
    sections = [x for x in dict.fromkeys(ae.MSK_COMPLAINTS + ae.PILOT_COMPLAINTS + ae.HISTORY_SECTIONS) if x not in HOLDOUT]
    rows, groups, parts = dg.generate(P, sections, HOLDOUT, langs=V2_LANGS, cfg=dg.V2_CONFIG)
    out.update(n_rows=len(rows), partitions=h(parts),
               rows=h([[r["uid"], r["partition"], r["lang"], r["utterance"], r["user_text"], r["target_json"]] for r in rows]),
               checks=h([[c["check"], c["checked"], c["failed"]]
                         for c in dg.validate_rows(rows, groups, parts, HOLDOUT, langs=V2_LANGS)]))
    vals = []
    for r in rows:
        for o in r["turn"]["options"]:
            if o["input_type"]:
                for v in list(r["target"]["values"].values()) + [r["utterance"]]:
                    vals.append([o["input_type"], v, ae.normalize_value(o["input_type"], v), ae.comparable(o["input_type"], v)])
    out.update(normalise=h(vals), n_vals=len(vals))
    return out


@pytest.mark.parametrize("key", sorted(EXPECTED))
def test_v2_behaviour_unchanged(fingerprint, key):
    assert fingerprint[key] == EXPECTED[key], f"{key} differs from v2"
