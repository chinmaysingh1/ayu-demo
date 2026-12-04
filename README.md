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
  demo mode (no network)                      Gemma 4 E4B 4-bit + lora_ayu_intake_v2 (Unsloth)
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
| `POST /v1/sessions/{id}/confirm` | `{action: answer / unknown / declined / skip / end, selected, values}` → next question. Records whether the model's answer was kept. |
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
| `training/` | The three Colab notebooks and shared modules, updated for Spanish, with a README on what changed and how to train a Spanish-aware adapter (v3). |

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

## Settings (server environment)

Set in `/workspace/ayu-data/env.sh` on the pod (written by `setup_pod.sh`):

| Variable | Default | Meaning |
|---|---|---|
| `AYU_API_KEY` | random | Required in the `X-API-Key` header. |
| `AYU_BACKEND` | `unsloth` | `stub` runs without a model (for testing). |
| `AYU_ADAPTER_DIR` | `/workspace/ayu-data/lora_ayu_intake_v2` (or `_v3`) | Empty means the base model zero-shot. |
| `AYU_PROTOCOLS_DIR` | `/workspace/ayu-data/protocols` | Ayu protocols at commit 8172eab. |
| `AYU_HPI_MAX_TOKENS` | 400 | Lower it if the HPI request hits the 100 s proxy limit. |
| `AYU_SESSION_TTL_MIN` | 180 | Idle sessions are dropped after this. |
| `AYU_MAX_AUDIO_BYTES` | 4 MB | Upload limit per answer. |

## Tests

```bash
cd server
pip install -r requirements.txt -r requirements-dev.txt
bash ../scripts/fetch_protocols.sh protocols
python -m pytest -q
```

The tests run the whole API with a stand-in model that answers like a perfect model, so they need no GPU.

## Languages

The Ayu protocols ship English, Hindi and Marathi. Spanish wording comes from `server/ayu_protocol_es.json`, keyed by the English label. It is a machine translation that still needs native-speaker and clinical review.

English, Hindi and Marathi prompts are byte-identical to the ones `lora_ayu_intake_v2` was trained on. A Spanish-trained adapter is optional; see `training/README.md`.

## Status

Checked in the build environment: the server test suite (including a full Spanish intake, every complaint starting in every language, and complaints added mid-visit), a full intake through the API for all 96 complaints in all four languages, byte-identical English / Hindi / Marathi behaviour after adding Spanish, a real uvicorn server decoding an AAC `.m4a` like the iPhone sends, a full scripted intake against it, every server response and the bundled demo files against the app's data models, the pod start and stop scripts (with the stub model), and the Xcode project file structure. Not checked there: compiling the Swift code (no Xcode on Linux) and the GPU model path on a real pod, which uses the same loading code as notebook 3.
