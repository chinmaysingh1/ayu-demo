# Training notebooks and shared code

These are the Colab notebooks and modules from the training project, updated in three ways:
- **Every complaint.** Training now covers all 96 Ayu complaints by default; v2 used 28.
- **Spanish.** It is a fourth language next to English, Hindi and Marathi.
- **Mentioned complaints.** Answers sometimes name other complaints, so a retrained model reports them and the app can offer to add those protocols to the visit.

The `.py` files and `ayu_protocol_es.json` are the same files the server uses (`server/`).

## The trained adapter: lora_ayu_intake_v3 (7 Dec 2026)

Notebook 2 trained `lora_ayu_intake_v3` with these notebooks' defaults on a Colab L4: dataset version 2.1, 12,592 training clips, 93 complaints and the 3 history modules, all four languages, with Ear pain, Toothache and Red eye held out. Its config and training record are in [`../lora_ayu_intake_v3/`](../lora_ayu_intake_v3/README.md). The dataset manifest for this build records that the pilot overlap check did not run.

On the same 150 synthetic turns per split, the base model zero-shot and v3 scored:

| Split | Base, full turn exact | v3, full turn exact |
|---|---|---|
| New questions, trained protocols | 139/150 (92.7%) | 150/150 (100%) |
| Held-out protocols | 133/150 (88.7%) | 148/150 (98.7%) |

Every discordant turn favored v3 (exact McNemar P < .001 for each split). The per-turn files and the scripts that compute these numbers are in [`../evaluation/`](../evaluation/README.md). Because this adapter kept the holdout, it has never seen the 3 held-out protocols; for an adapter you ship, set `HOLDOUT = ()` and retrain.

| File | Version | What changed for Spanish |
|---|---|---|
| `01_protocols_and_synthetic_data.ipynb` | v2.1 | `PROTOCOL_SET = "all"` by default (every complaint). Writes `ayu_protocol_es.json` to Drive next to the modules and generates Spanish answers with two Mexican Spanish voices. Step 7 has a `LANGS` setting. The manifest records the translation file and its hash. |
| `02_baseline_and_finetune.ipynb` | v2.3 | If the data includes Spanish, saves the adapter as `lora_ayu_intake_v3` with its own checkpoint folder. The v2 adapter and its checkpoints are never touched. |
| `03_intake_demo.ipynb` | v2.4 | Uses v3 if it exists, else v2. The Gradio and microphone visits show Spanish questions. (Adding mentioned complaints is in the app and server, not in these notebook visits.) |
| `ayu_engine.py` | v2.1 | Spanish question and option text, Spanish prompts in the Hindi / Marathi format, and Spanish values ("unos 3 días") normalised to the English canonical values. `IntakeSession.add_complaints()` adds complaints mid-visit, in order, before the history sections. `match_complaints()` maps mentioned symptoms to Ayu complaints. |
| `ayu_datagen.py` | 2.1.0 | Spanish phrase banks and voices. Ten more unprompted findings that name Ayu complaints ("my knee hurts too", "I also have a cough"), sometimes two in one answer, in the order spoken. Half-English Hindi / Marathi labels are never voiced; two Constipation options would otherwise fail the checks when every protocol is used. |
| `ayu_protocol_es.json` | 1.0.0 | Spanish wording for all 2,996 question and option labels the engine can show, keyed by English label. |

## How big the data gets

| Setting | Rows | Training rows | Steps (batch 8) |
|---|---|---|---|
| v2: `msk+pilot`, 3 languages | 5,111 | ~4,070 | ~510 |
| `msk+pilot`, 4 languages | ~6,800 | ~5,400 | ~680 |
| **`all`, 4 languages (default)** | **15,685** | **12,594** | **~1,575** |

With every protocol, all blocking row checks pass, and the pilot overlap check flags nothing. Ear pain, Toothache and Red eye stay held out (36 question signatures, 432 rows) to measure how the model does on protocols it never trained on. Set `HOLDOUT = ()` for the adapter you ship.

## What stayed exactly the same

English, Hindi and Marathi behaviour is byte-identical to v2. I checked this by fingerprinting the old and new code on the pinned protocols (commit 8172eab). The following all match:

- every prompt for all 1,820 questions in all three languages
- the question signatures
- every label
- four full simulated visits per language
- all 5,111 training rows and their splits
- the row checks
- the pilot overlap result
- the normalised value for every gold answer

So `lora_ayu_intake_v2` still sees exactly the prompts it was trained on. To rebuild the v2 dataset exactly, set these in notebook 1, Step 7:

```python
PROTOCOL_SET = "msk+pilot"
LANGS = dg.V2_LANGS
CONFIG = dict(dg.V2_CONFIG)
```

## Spanish data

Spanish has the same number of rows as each other language. The pilot overlap check ran against the pilot's 614 Spanish dialogue turns as well as the other languages, and it flagged nothing.

The pilot evaluates Spanish too. Once you train on Spanish, report pilot Spanish results as trained rather than zero-shot. The pilot's dialogue is still never used for training.

## Two ways to use Spanish

1. **Use v3 (trained; recommended).** It was trained on Spanish along with the other three languages and was fully correct on 71 of 72 Spanish test turns. To retrain it (every complaint, four languages, mentioned complaints), upload these three notebooks to Colab in place of the old ones.
   1. Run notebook 1 on a CPU runtime: about 2 to 3 hours, most of it text-to-speech.
   2. Run notebook 2 on a GPU (L4 recommended): about 1,575 training steps, roughly three times the v2 run. It saves `My Drive/ayu_gemma4/lora_ayu_intake_v3`.
   3. Download that folder as a zip, upload it to the pod and rerun `runpod/setup_pod.sh`. The setup picks the newest adapter. Then run `start_server.sh`.
2. **Keep the v2 adapter.** The server and app ask Spanish questions in Spanish either way. The v2 adapter has seen the same prompt layout in Hindi and Marathi but never Spanish wording, so Spanish is zero-shot. Try it with `scripts/run_scripted_intake.py --lang es` before relying on it.

## Before anyone relies on the Spanish

`ayu_protocol_es.json` is a machine translation (Claude, December 2026). It has not been reviewed by a native speaker or a clinician; the app's Spanish consent text hasn't either.

To fix a string, edit its value under `"strings"` and keep the English key unchanged. Then copy the file to `server/`, and to the notebook cell that writes it if you use the notebooks.

A key that is missing or empty makes the engine treat that label as untranslated, just like a missing Hindi string:

- the app shows English
- the prompt shows only English
- the data generator skips that option for Spanish

Spanish speech comes from two Mexican voices. That's the same weak spot the plan notes for the other languages: real recordings from Spanish speakers, with consent, are what would make the Spanish numbers mean something.
