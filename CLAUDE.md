# CLAUDE.md: Ayu voice intake demo

## What this is
This is a class project for AI/ML in Global Health (JHU CBID). It is a research prototype on synthetic data and not for clinical use.

A community health worker in rural India runs Intelehealth's Ayu protocol intake on an iPhone:
1. The patient answers each question out loud.
2. A fine-tuned Gemma 4 E4B on a GPU server turns the answer into a structured proposal.
3. The health worker confirms or fixes it with a tap.
4. The doctor gets a structured note, provisional red flags and a draft HPI.

It works for all 96 Ayu complaints, in English, Hindi, Marathi and Spanish. A visit can cover several complaints: chosen at the start, or added when the patient mentions them.

Background: `docs/project_context/`. User guide: `STEPS.md`. Training: `training/README.md`. Handoff for a new agent or developer: `AGENT_HANDOFF.md`. v3 results: `evaluation/README.md`.

## Layout
| Path | What |
|---|---|
| `ios/AyuIntake.xcodeproj`, `ios/AyuIntake/` | SwiftUI app, iOS 17+, Swift 6 language mode, Xcode 16 synchronized folder (new files in `ios/AyuIntake/` join the target automatically). `AyuIntake-Info.plist` sits outside that folder on purpose. |
| `ios/AyuIntake/DemoLibrary_{en,hi,mr,es}.json` | Demo mode: a saved intake for every complaint per language (built by `scripts/make_offline_demo.py`) |
| `server/app/` | FastAPI: `main.py` (routes), `sessions.py` (state, DTOs), `catalog.py` (complaint list, fit, suggestions), `model.py` (Unsloth or stub backend), `audio.py` (ffmpeg decode), `config.py` |
| `server/ayu_engine.py`, `ayu_datagen.py`, `ayu_infer.py`, `ayu_protocol_es.json` | Shared with the Colab training notebooks (`training/`); keep both copies identical |
| `runpod/` | Pod setup and start/stop scripts |
| `ios/AyuIntakeTests/`, `ios/AyuIntakeUITests/` | Unit tests (fake service, demo libraries, models) and UI tests (driven by Debug-only launch arguments in `LaunchOptions.swift`) |
| `scripts/` | Scripted intakes against a server, demo library builder, patient scripts, latency report, Mac stub server, UI-test server (`ui_test_server.py`) and screenshot tour (`ios_screenshots.sh`) |
| `training/` | Colab notebooks 1 to 3 (they embed the shared modules in `%%writefile` cells) |
| `lora_ayu_intake_v3/` | The current adapter's config and training record (weights are 147 MB, not in git) |
| `evaluation/` | v3 evaluation: per-turn CSVs for base and fine-tuned models, stats and figure scripts (`README.md` has the results) |

## Commands
```bash
# server tests (need the protocols at the pinned commit)
bash scripts/fetch_protocols.sh server/protocols
cd server && pip install -r requirements.txt -r requirements-dev.txt && python -m pytest -q
# lint and types, from the repo root (ruff.toml, mypy.ini); both should report nothing
ruff check && mypy

# server with a stand-in model on this Mac (needs brew ffmpeg, Python 3.10+)
bash scripts/run_local_server.sh

# slow server test: every complaint in every language to the handoff (3 to 9 minutes)
cd server && python -m pytest -q --slow

# iOS: if xcode-select points at the Command Line Tools, prefix with DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
# build for the simulator (no signing needed)
xcodebuild -project ios/AyuIntake.xcodeproj -scheme AyuIntake -destination 'generic/platform=iOS Simulator' build
# unit tests (AyuIntakeTests) and UI tests (AyuIntakeUITests, demo mode, stand-in mic)
xcodebuild test -project ios/AyuIntake.xcodeproj -scheme AyuIntake -destination 'platform=iOS Simulator,name=iPhone 17'
# add -only-testing:AyuIntakeTests for the unit tests alone
# screenshots of every screen and state
bash scripts/ios_screenshots.sh docs/screenshots/after "iPhone 17" light large

# rebuild demo mode and patient scripts after engine or DTO changes
python scripts/make_offline_demo.py --protocols server/protocols --out ios/AyuIntake
for l in en hi mr es; do python scripts/make_patient_script.py ios/AyuIntake/DemoLibrary_$l.json demo/patient_scripts/$l; done
```

## Invariants: do not break these
1. **v2 prompts stay byte-identical.** Both adapters, `lora_ayu_intake_v2` and the current `lora_ayu_intake_v3`, were trained on English, Hindi and Marathi prompts from the v2 engine. `server/tests/test_v2_identity.py` pins English, Hindi and Marathi prompts, labels, question signatures, visits, training rows, splits and value normalisation to v2 hashes. If it fails, fix your change; never edit the hashes.
2. **The model never decides what to ask.** `ayu_engine.IntakeSession` does. The model proposes; the engine validates and decides; the health worker confirms. Mentioned complaints become suggestions that the health worker adds with a tap (`/v1/sessions/{id}/complaints`), never automatically.
3. **The API contract** in `README.md` is shared by the app, the scripts and the demo library. If you change it, update all three and regenerate the demo library.
4. **Statuses stay distinct.** `answered`, `unknown`, `declined`, `unclear`/`unable`, `skipped` and `not_asked` are never merged or turned into "no"/"normal".
5. **Shared modules stay in sync.** `server/` and `training/` must stay identical, and so must the notebook `%%writefile` cells.
6. **Safety rules:**
   - Synthetic speech only.
   - No audio or transcript is stored or logged.
   - The API key lives only in env vars on the pod and in the iPhone Keychain.
   - The research-prototype banner stays on every screen.
   - Patients can decline AI.
   - Demo mode is always visibly badged.

## Style
- **User-facing text and docs:** plain, peer-to-peer English with no em dashes. They should read as written by a person.
- **Hindi, Marathi and Spanish strings** are unreviewed machine or generator output. Don't present them as reviewed.

## Known gaps (as of 25 Dec 2026)
- **Compiled and tested on the simulator only.** The app builds clean and its unit and UI tests pass on the iOS simulator. Nothing has run on a physical iPhone yet: the real microphone, AirPods, calls and Siri interruptions are untested.
- **GPU path not run.** The Unsloth GPU path hasn't been run on a real pod. It uses the same loading code as notebook 3.
- **Synthetic evaluation only.** The v3 adapter (93 complaints, 4 languages) was scored on 300 synthetic turns: 100% and 98.7% full-turn accuracy against 92.7% and 88.7% for the base model (`evaluation/README.md`). Accuracy with real voices, accents and clinic noise, and the model's latency on the pod GPU, are unmeasured.
- **Held-out protocols.** v3 never trained on Ear pain, Toothache or Red eye. Retrain with `HOLDOUT = ()` for an adapter that covers all 96.
- **Fever and Headache.** Ayu v3.1 has no protocol for either, so those stay "also mentioned" findings.
- **Notebook visits.** The notebook 3 Gradio and mic visits don't offer the "add mentioned complaint" flow; the app and server do.
