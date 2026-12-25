# Evaluation of the v3 adapter

The fine-tuned model (Gemma 4 E4B, 4-bit, with `lora_ayu_intake_v3`) beat the base model on the same turns, on new questions and on protocols it never saw. Every number below is recomputed from the per-turn files in `v3_eval/` by the scripts in this folder. All speech is synthetic.

## Setup

- **Adapter:** `lora_ayu_intake_v3`, trained on 12,592 synthetic clips from 93 complaint protocols and the 3 history modules, in English, Hindi, Marathi and Spanish. Settings are in [`../lora_ayu_intake_v3/README.md`](../lora_ayu_intake_v3/README.md).
- **Comparison:** the same base model, zero-shot, with the same prompt and audio.
- **Turns:** 150 drawn at random (seed 0) from each of 2 splits, and both models scored on the same turns (7 Dec 2026, Colab L4).
  - `test`: new questions from the 93 trained protocols (1,224 clips).
  - `test_unseen`: the 3 held-out protocols, Ear pain, Toothache and Red eye (432 clips).
- **Scoring:** a turn is fully correct when the status, the selected options and the typed values all match the target. Other findings (complaints the patient volunteered) are scored separately. CIs are Wilson 95% intervals, and P values are two-sided exact McNemar tests on the discordant pairs.

## Results

| Metric | Test: base | Test: fine-tuned | Test_unseen: base | Test_unseen: fine-tuned |
|---|---|---|---|---|
| Valid JSON | 150/150 | 150/150 | 150/150 | 150/150 |
| Status correct | 147 (98.0%) | 150 (100%) | 149 (99.3%) | 150 (100%) |
| Options exact | 144 (96.0%) | 150 (100%) | 141 (94.0%) | 149 (99.3%) |
| Values exact | 144 (96.0%) | 150 (100%) | 138 (92.0%) | 148 (98.7%) |
| **Full turn exact** | **139 (92.7%; 87.3-95.9)** | **150 (100%; 97.5-100)** | **133 (88.7%; 82.6-92.8)** | **148 (98.7%; 95.3-99.6)** |
| Other findings exact | 137 (91.3%) | 150 (100%) | 135 (90.0%) | 149 (99.3%) |
| Confident wrong option | 4 | 0 | 8 | 1 |

- **Paired comparison:** every discordant turn favored the fine-tuned model, 11 of 11 on test and 15 of 15 on test_unseen (P < .001 for each split).
- **Confident wrong options:** a wrong option recorded as answered fell from 12 of 300 turns (4.0%; 2.3-6.9) to 1 of 300 (0.3%; 0.1-1.9).
- **Statuses:** the fine-tuned model gave the right status on all 300 turns, including the 35 "don't know", declined or unclear answers. The base model recorded 3 "don't know" answers as answered.

![Accuracy of the base and fine-tuned models](figures/accuracy_v3.png)

### By language and subgroup (pooled over 300 turns, descriptive only)

| Group | Turns | Base | Fine-tuned |
|---|---|---|---|
| English, full turn | 82 | 77 (93.9%) | 82 (100%) |
| Hindi, full turn | 71 | 62 (87.3%) | 70 (98.6%) |
| Marathi, full turn | 75 | 68 (90.7%) | 75 (100%) |
| Spanish, full turn | 72 | 65 (90.3%) | 71 (98.6%) |
| Single choice, full turn | 163 | 150 | 161 |
| Multiple choice, full turn | 128 | 114 | 128 |
| Typed value, full turn | 9 | 8 | 9 |
| Patient volunteered a complaint: findings match | 27 | 7 | 27 |
| No complaint volunteered: finding added anyway | 273 | 8 | 1 |
| Lenient value matching, full turn | 300 | 282 | 299 |

Lenient matching ignores hedges such as "about" and accepts any non-empty free-text value. It is a sensitivity check, applied the same way to both models.

### The fine-tuned model's 3 errors (all held-out Ear pain turns)

1. **Hindi:** it chose "Other" instead of "Other (describe)" and dropped the description. This is its only confident wrong option.
2. **Spanish:** it kept "for sugar" in a medicine value ("Metformin for sugar" instead of "Metformin").
3. **Hindi:** it heard हां ("yes") as खाँस ("cough") and listed Cough as an other finding. The answer was otherwise right, but the app would offer the Cough protocol, which the health worker has to tap to add.

## Pipeline checks (stand-in model)

- **Full visits:** all 384 complaint-and-language visits ran to a complete handoff, and all 56 server tests passed.
- **Visit length** (`visits.json`; 480 simulated visits per language and setting):
  - the complaint protocol alone took a median of 13 questions (IQR 12-15, range 6-19) in every language;
  - with the 3 history modules, a median of 33 (range 18-55).
- **Server time per request** (`bench.json`; MacBook Air, stand-in model, not including model or network time):

| Request | n | Median | 95th percentile | Max |
|---|---|---|---|---|
| Answer (decode, prompt, validate) | 246 | 30.3 ms | 34.4 ms | 88.7 ms |
| Confirm | 246 | 1.3 ms | 1.7 ms | 2.8 ms |
| Handoff | 16 | 1.0 ms | 1.2 ms | 1.5 ms |

![Questions per visit](figures/visit_lengths.png)

## Files

| File | What it is |
|---|---|
| `v3_eval/{base,ft}_{test,unseen}.csv` | Every scored turn for both models, as saved by notebook 2: scores, language, answer type, target and raw model output. |
| `v3_stats.py` → `v3_stats.json` | The main table: accuracy, Wilson CIs, McNemar tests, confident wrong options, results by language and pooled. |
| `v3_subgroups.py` → `v3_subgroups.json` | Answer type, volunteered complaints and lenient matching. |
| `visits.py` → `visits.json` | Engine simulation of visit length for every complaint and language. |
| `bench.py` → `bench.json` | Server time per request with a stand-in model (needs ffmpeg). |
| `stats.py` → `stats.json` | Protocol and dataset counts: questions per protocol, answer types, translation coverage, demo library. |
| `v21_stats.json` | Summary of the version 2.1 synthetic dataset the v3 adapter was trained on: rows by split and language, statuses and generator settings. |
| `figures.py` → `figures/` | Accuracy, visit lengths, questions per protocol, architecture and app screens. |

## Reproduce

From the repo root:

```bash
bash scripts/fetch_protocols.sh server/protocols
pip install -r server/requirements.txt matplotlib pillow
cd evaluation
python v3_stats.py && python v3_subgroups.py   # only need the CSVs
python visits.py && python stats.py             # need the protocols
python bench.py                                 # needs ffmpeg; timings vary by machine
python figures.py
```

To score a new adapter, run notebook 2 (`training/02_baseline_and_finetune.ipynb`), copy its four per-turn CSVs into `v3_eval/`, and run the scripts again.
