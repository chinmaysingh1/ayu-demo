# Agent handoff: Ayu voice intake

This is for an AI coding agent or a new developer who picks up the project. Read it first, then `CLAUDE.md` (rules and commands), `README.md` (API contract and setup), `STEPS.md` (user guide) and `training/README.md` (notebooks). The v3 results are in `evaluation/README.md`. The class paper that describes this work (Group 12, AI/ML in Global Health) is not in this repo.

## What this is
A research prototype on synthetic data, not for clinical use. A community health worker runs Intelehealth's Ayu protocol intake on an iPhone. The patient answers each question aloud. A fine-tuned Gemma 4 E4B (4-bit base + LoRA adapter `lora_ayu_intake_v3`; the older `lora_ayu_intake_v2` also works) on a GPU server proposes a structured answer. The protocol engine validates it, the health worker confirms or fixes it with a tap, and the doctor gets a structured note, provisional red flags and a draft HPI. All 96 Ayu v3.1 complaints, in English, Hindi, Marathi and Spanish.

## Where things are
| Path | What |
|---|---|
| `server/ayu_engine.py` | Protocol engine: question flow, prompts, parsing, validation, statuses, note, red flags |
| `server/ayu_datagen.py` | Synthetic data generator (phrase banks, TTS, partitions, checks) |
| `server/ayu_infer.py` | Model loading and generation (Unsloth) |
| `server/app/` | FastAPI app: `main.py` routes, `sessions.py`, `catalog.py`, `model.py` (GPU or stub backend), `audio.py`, `config.py` |
| `server/tests/` | pytest suites (fast, `--slow` for all 96 complaints x 4 languages) |
| `training/` | Colab notebooks 1-3 and copies of the shared modules (must stay identical to `server/`) |
| `ios/` | SwiftUI app (iOS 17+, Swift 6), unit tests and UI tests |
| `runpod/` | Pod setup and start scripts |
| `scripts/` | Scripted intakes, demo library builder, latency report, local stub server, UI test server, screenshots |
| `lora_ayu_intake_v3/` | The current adapter's config and training record (the 147 MB weights are not in git) |
| `evaluation/` | v3 evaluation: per-turn CSVs for both models, stats scripts and their outputs, figures |

## Invariants (never break these)
1. The prompts the v2 and v3 adapters were trained on stay byte-identical. `server/tests/test_v2_identity.py` pins them. If it fails, your change is wrong; never edit the hashes.
2. The model never decides what to ask. The engine does. Mentioned complaints are suggestions the health worker adds with a tap.
3. The API contract in `README.md` is shared by the app, the scripts and the demo library. Change all three together and regenerate the demo library.
4. Statuses stay distinct: answered, unknown, declined, unclear, skipped, not asked. Never merge them or turn them into "no".
5. `server/` and `training/` shared modules and the notebook `%%writefile` cells stay identical.
6. Safety: synthetic speech only; no audio or transcript stored or logged; API key only in pod env vars and the iPhone Keychain; research banner on every screen; patients can decline AI; demo mode always badged.
7. User-facing text: plain English, no em dashes. Hindi, Marathi and Spanish strings are unreviewed; never present them as reviewed.

## How to check your work
```bash
bash scripts/fetch_protocols.sh server/protocols          # pinned commit 8172eab
cd server && pip install -r requirements-dev.txt && python -m pytest -q    # 52 tests, ~5 s
python -m pytest -q --slow                                 # 56 tests, ~3 min
cd .. && ruff check && mypy                                # both clean
xcodebuild test -project ios/AyuIntake.xcodeproj -scheme AyuIntake -destination 'platform=iOS Simulator,name=iPhone 17'
```
If the simulator times out or reports "AX loaded notification", the Mac is overloaded: `xcrun simctl shutdown all` and rerun.

## Verified state (commit 87fe2d3, 6 Dec 2026)
- Server: 56/56 tests including the 384-visit slow test; v2 identity 12/12; shared modules 13/13; ruff and mypy clean.
- iOS: clean Swift 6 build with 0 warnings; 65/65 unit tests; 11/12 UI tests in the final full run (the settings demo-toggle test failed 1 of its last 5 runs, cause unknown).
- Model, v3 adapter (all 93 non-held-out complaints, en/hi/mr/es, trained on a Colab L4, evaluated 7 Dec 2026, 150 turns per split): full-turn exact 100% on test and 98.7% on test_unseen vs 92.7% and 88.7% zero-shot (exact McNemar P<.001 both). Per-turn files: `evaluation/v3_eval/`; stats: `evaluation/v3_stats.py` and `evaluation/v3_subgroups.py`.
- Model, v2 adapter (28 complaints, en/hi/mr, Colab T4, 22 Nov 2026): 92.7% on both splits vs 88.7% and 88.0% zero-shot (P=.15, .07; discordant pairs reconstructed).

## Not verified
- Nothing has run on a physical iPhone (real mic, AirPods, calls, Siri untested).
- The Unsloth GPU path has not run on a real pod; model latency on the RTX A5000 is unmeasured.
- All model numbers are on synthetic TTS speech from the same generator as the training data; real voices will score lower. Ear pain, Toothache and Red eye are held out of both adapters on purpose.
- No real voices. Red-flag rules and translations are unreviewed.

## Next steps (from the paper's 2-year plan)
1. Run the server on a RunPod A5000 and measure latency (`scripts/latency_report.py`); run the scripted intakes (`scripts/run_scripted_intake.py`).
2. Score the full v3 test splits (1,224 and 432 rows) by language and protocol.
3. Native-speaker and clinician review of phrase banks, Spanish translations and red flags.
4. Consented real-voice test set under ethics approval, data kept in India, reported separately.
5. Android client / integration with Intelehealth's health worker app; then a shadow pilot measuring time per intake and correction rates.
6. On-device inference (LiteRT-LM) as a stretch goal.
