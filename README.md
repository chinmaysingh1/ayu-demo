# Ayu voice intake: iPhone demo

A health worker asks the Ayu protocol questions, for any of the 96 complaints and in English, Hindi, Marathi or Spanish. The patient answers out loud, and a fine-tuned Gemma 4 E4B proposes how to fill in the form. When the patient mentions another problem, the app offers that complaint's protocol too. The health worker confirms or fixes every answer with a tap, and the doctor gets a structured note, red flags and a draft HPI.

Research prototype on synthetic data. Not for clinical use.

**Start with [STEPS.md](STEPS.md)**: building to your iPhone, the free local test, the RunPod GPU, recording a fallback demo, and the demo-day checklist.

To have Claude Code compile, test and polish the code and app, follow [CLAUDE_CODE_PROMPT.md](CLAUDE_CODE_PROMPT.md). [CLAUDE.md](CLAUDE.md) holds the project rules it works by.

## How it fits together

```
iPhone (SwiftUI)  ── HTTPS, X-API-Key ──▶  RunPod pod, port 8000 (FastAPI)
  records AAC 16 kHz                         ffmpeg → 16 kHz mono
  chips to confirm / fix                      ayu_engine: protocol turns, prompts, validation, red flags
  demo mode (no network)                      Gemma 4 E4B 4-bit + lora_ayu_intake_v3 (Unsloth)
  "patient also mentioned" card                matches mentioned symptoms to Ayu complaints
```

The model proposes, the protocol engine decides what is valid and what comes next, and the health worker confirms. That includes extra complaints:
- The model lists other symptoms the patient mentions.
- The engine matches them to Ayu complaints.
- Once the health worker adds them, the engine queues their protocols after the current one, in the order mentioned. The server keeps sessions in memory and logs timing only.

## API

| Route | What it does |
|---|---|
| `GET /health` | Model loaded? Model version. No key needed. |
| `GET /v1/config` | All 96 complaints with their wording in each language, who each protocol applies to (sex, age range), an example patient, and the languages. |
| `POST /v1/sessions` | `{complaints: [...] (or complaint), age, sex, language (en / hi / mr / es), include_history}` → session id and first question. Complaints are asked in the order given. |
| `POST /v1/sessions/{id}/answer` | Body is the recording (`audio/mp4` or `audio/wav`) → the model's proposal, timing, and `suggested_complaints` (Ayu complaints the patient mentioned that aren't in the visit). Nothing is saved yet. |
| `POST /v1/sessions/{id}/complaints` | `{add: [...]}` → adds complaints mid-visit, in that order, after the queued ones and before history. Returns what was added or skipped and why. |
| `POST /v1/sessions/{id}/confirm` | `{action: answer / unknown / declined / skip / end, selected, values, turn}` → next question. Records whether the model's answer was kept. `turn` (optional) is the question's `number`: if that question is already saved, as when a retry follows a lost reply, the server doesn't save it again and replies `result: "already_saved"` with the current question. Each typed value is at most 500 characters. |
| `GET /v1/sessions/{id}/handoff` | Structured note, red flags, every answer with its status and source, stats. |
| `POST /v1/sessions/{id}/hpi` | Draft HPI from the base model (adapter off), with a check for numbers not in the note. Its own request because RunPod's proxy cuts requests at 100 s. |

## Folder layout

| Path | Contents |
|---|---|
| `ios/` | Xcode project. `AyuIntake/` holds the Swift sources, assets and the demo library (`DemoLibrary_en/hi/mr/es.json`: a saved case for every complaint). |
| `server/` | FastAPI app (`app/`), the engine, inference and data-generation modules from the training project, the Spanish wording table (`ayu_protocol_es.json`), tests. |
| `runpod/` | `setup_pod.sh` (once per pod), `start_server.sh`, `serve.sh`, `stop_server.sh`. |
| `scripts/` | Command-line tools (table below). |
| `demo/` | `patient_scripts/<lang>/`: a printable patient script for every complaint, with an index. |
| `training/` | The three Colab notebooks and shared modules. Notebook 2 trained the current adapter, `lora_ayu_intake_v3`, on 93 of the 96 complaints in all four languages (3 held out for testing). |
| `lora_ayu_intake_v3/` | The v3 adapter's config and training record. The 147 MB weights are too big for GitHub; see its README. |
| `evaluation/` | The v3 evaluation: every scored turn for the base and fine-tuned models, the scripts that compute the results, and the figures. |

## Scripts

| Script | What it does |
|---|---|
| `run_scripted_intake.py` | Synthetic intakes against a server for one complaint, a list, `msk`, `pilot` or `all`, in one or more languages. Reports accuracy per complaint and language, with `--report` CSV, `--add-mentioned`, and `--save-demo` to record into the demo library. |
| `make_offline_demo.py` | Builds the demo library (a scripted case per complaint and language). Keeps recorded cases. |
| `make_patient_script.py` | Writes a patient script per complaint. |
| `latency_report.py` | Latency, model-kept rate by complaint, and complaints added during visits. |
| `run_local_server.sh` | Runs the server on the Mac with a stand-in model. |
| `print_setup_link.py` | Prints the app's setup link and QR code. |
| `fetch_protocols.sh` | Clones the Ayu protocols at the pinned commit. |
| `ui_test_server.py` | The API with a stand-in model and injectable faults, for iOS UI tests and screenshots. Never run it on the pod. |
| `ios_screenshots.sh` | Runs the screenshot tour on a simulator and saves every screen and state. |

## Settings (server environment)

Set in `/workspace/ayu-data/env.sh` on the pod (written by `setup_pod.sh`):

| Variable | Default | Meaning |
|---|---|---|
| `AYU_API_KEY` | random | Required in the `X-API-Key` header. |
| `AYU_BACKEND` | `unsloth` | `stub` runs without a model (for testing). |
| `AYU_ADAPTER_DIR` | The newest adapter `setup_pod.sh` finds, such as `/workspace/ayu-data/lora_ayu_intake_v3` | Empty means the base model zero-shot. |
| `AYU_PROTOCOLS_DIR` | `/workspace/ayu-data/protocols` | Ayu protocols at commit 8172eab. |
| `AYU_HPI_MAX_TOKENS` | 400 | Lower it if the HPI request hits the 100 s proxy limit. |
| `AYU_SESSION_TTL_MIN` | 180 | Idle sessions are dropped after this. |
| `AYU_MAX_AUDIO_BYTES` | 4 MB | Upload limit per answer. |

## Tests

**Server** (Python 3.10+, about 10 seconds; no GPU, the tests use a stand-in model that answers like a perfect model):

```bash
cd server
pip install -r requirements.txt -r requirements-dev.txt
bash ../scripts/fetch_protocols.sh protocols
python -m pytest -q            # the default suite
python -m pytest -q --slow     # adds every complaint in every language to the handoff (3 to 9 minutes)
cd .. && ruff check && mypy    # lint (bug rules only) and type checks, from the repo root
```

`requirements.txt` applies `constraints.txt`, which pins the API layer's indirect dependencies. The GPU stack that `install_gpu.sh` adds on the pod isn't pinned there.

`test_v2_identity.py` pins the prompts the deployed adapter was trained on; never edit its hashes. `test_shared_modules.py` checks that `server/`, `training/` and the notebooks' `%%writefile` cells hold identical copies of the shared modules.

**iOS** (Xcode 16 or newer; if `xcode-select -p` points at the Command Line Tools, put `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` in front of each command):

```bash
# unit tests and UI tests (all in demo mode, with a stand-in microphone; about 35 to 40 minutes, about 25 of them the four-language test)
xcodebuild test -project ios/AyuIntake.xcodeproj -scheme AyuIntake -destination 'platform=iOS Simulator,name=iPhone 17'

# unit tests only (under a minute)
xcodebuild test -project ios/AyuIntake.xcodeproj -scheme AyuIntake -destination 'platform=iOS Simulator,name=iPhone 17' -only-testing:AyuIntakeTests

# screenshots of every screen and state (light or dark, any text size), into docs/screenshots/
bash scripts/ios_screenshots.sh docs/screenshots/after "iPhone 17" dark accessibility-extra-large
```

The UI tests drive the app with Debug-only launch arguments (`ios/AyuIntake/LaunchOptions.swift`): `-demo-mode`, `-reset-settings`, `-fake-microphone`, `-fast-demo`, `-disable-animations`, and `-server URL -key KEY`. A Release build ignores them. The screenshot script also starts `scripts/ui_test_server.py`, a local copy of the API with a stand-in model and a fault file, to show the slow-network and error states (401, 422, 503, 524, 500, no connection).

## Languages

The Ayu protocols ship English, Hindi and Marathi. Spanish wording comes from `server/ayu_protocol_es.json`, keyed by the English label. It is a machine translation that still needs native-speaker and clinical review.

English, Hindi and Marathi prompts are byte-identical to the ones both adapters were trained on. `lora_ayu_intake_v3` was also trained on Spanish, and `lora_ayu_intake_v2` never saw it.

## Results (v3 adapter)

The fine-tuned model was scored against the base model, zero-shot, on the same 150 synthetic turns per split (7 Dec 2026):

| Split | Base model, full turn exact | v3, full turn exact |
|---|---|---|
| New questions, trained protocols | 139/150 (92.7%) | 150/150 (100%) |
| Held-out protocols (Ear pain, Toothache, Red eye) | 133/150 (88.7%) | 148/150 (98.7%) |

- **Paired comparison:** every discordant turn favored v3 (exact McNemar P < .001 for each split).
- **Statuses:** v3 gave the right status on all 300 turns.
- **Confident wrong options:** these fell from 4.0% to 0.3% of turns.
- **By language:** v3 was fully correct on 82/82 English, 70/71 Hindi, 75/75 Marathi and 71/72 Spanish turns.

All speech was synthetic, so these numbers say nothing yet about real voices or clinic noise. The per-turn files, subgroups, error list and scripts are in [`evaluation/`](evaluation/README.md).

## Status

Checked on a Mac with Xcode (December 2026):

- The server suite passes, including a full intake for all 96 complaints in all four languages (`--slow`).
- The app and its tests build with no errors or warnings in Swift 6 language mode (complete concurrency checking).
- ruff and mypy find nothing in `server/` and `scripts/`.
- The unit tests and the UI tests pass on the iOS simulator.

Not checked: the GPU model path on a real pod (it uses the same loading code as notebook 3), accuracy with real voices, and behaviour on a physical iPhone (microphone, AirPods, calls). See `REPORT.md` for details and what to try on a phone.
