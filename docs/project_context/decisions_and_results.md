# Decisions and results so far (condensed from the course project's notes)

## The task
- **What the model does.** A community health worker (CHW) asks Intelehealth's Ayu protocol questions. The patient answers out loud, and a fine-tuned Gemma 4 E4B turns one spoken answer into JSON: `{"transcript", "status", "selected", "values", "other_findings"}`.
- **What the engine does.** A deterministic Python protocol engine (`ayu_engine.py`) decides every question. The model never chooses what to ask.
- **Who has the final say.** The health worker confirms or corrects every answer. The doctor gets a structured note, provisional red flags and a draft HPI.
- **Answer statuses.**
  - `answered`
  - `unknown`: the patient doesn't know
  - `declined`: the patient won't say
  - `unclear`: no usable answer; it's asked again once
  - `not_asked`: the visit ended first. Never filled in with "no" or "normal".
- **Hedges and corrections.** Hedges stay in values ("about 3 weeks", "2-3 weeks"). When the patient corrects themselves, the correction wins.

## Protocols
- **Source and version.** Ayu `protocols/v3.1` at commit `8172eab` (pinned). There are 96 complaint protocols plus 3 history modules and a Physical Examination module.
- **Missing protocols.** v3.1 JSON has no Fever, Diarrhoea, Headache or Chest pain protocol.
- **Engine repairs**, logged in the audit:
  - 10 corrupted or placeholder English labels
  - 36 bare "Describe" leaves treated as text inputs
  - "Other" treated as non-exclusive
  - 3 non-Devanagari Hindi/Marathi strings treated as missing
  - Half-English Hindi/Marathi option labels (two Constipation options) are never voiced in training data

## Evaluation pilot (separate package, never used for training)
- **What it is.** A frozen synthetic benchmark of 12 scenario families × 4 languages (en, es, hi, mr), text only. 4 families are for development and 8 are test candidates.
- **Training rule.** Its dialogue is never used for training, prompts or retrieval, and its test families must stay out of fine-tuning.
- **Overlap check.** Every training row is checked against all 2,456 pilot turns (any shared 8-word sequence, or an exact match of a patient turn of 4+ words). Result so far: 0 matches, including Spanish.

## Training data (notebook 1)
- **v2** (generator 2.0.0) covered 28 complaints (17 musculoskeletal plus 13 the pilot maps to) and 3 history modules, in en/hi/mr: 5,111 rows, train 4,068. Ear pain, Toothache and Red eye are held out (`test_unseen`).
- **v2.1** (generator 2.1.0) is the default now:
  - every complaint (`PROTOCOL_SET = "all"`)
  - Spanish, from a machine-translated question table that hasn't been reviewed
  - unprompted findings that name other Ayu complaints, sometimes two in one answer
  - 15,685 rows, train 12,594
  - `V2_LANGS` + `V2_CONFIG` + `msk+pilot` reproduce v2 byte for byte (pinned by `server/tests/test_v2_identity.py`)

## Preliminary evaluation (22 Nov 2026, adapter `lora_ayu_intake_v2`, Colab T4)
150 random rows per split, same rows for both models.

| Metric (%) | Unseen questions: base | Unseen questions: fine-tuned | Held-out protocols: base | Held-out protocols: fine-tuned |
|---|---|---|---|---|
| Valid JSON | 100 | 100 | 100 | 100 |
| Status | 97.3 | 98.0 | 97.3 | 100 |
| Options exact | 96.7 | 96.7 | 92.7 | 98.7 |
| Values exact | 92.7 | 96.0 | 90.7 | 93.3 |
| Full turn exact | 88.7 | 92.7 | 88.0 | 92.7 |

- **Overall.** The fine-tuned model got 139/150 full turns right on both splits (95% CI 87.3 to 95.9).
- **Significance.** McNemar against the baseline: p = 0.146 and p = 0.065, so neither is significant at this n.
- **Confident wrong-option errors.** Fine-tuned 1.3%, baseline 3.0%.
- **Error types.** Errors were ASR slips on short English answers, self-corrections, and paraphrased "Other" values.

## v3 evaluation (7 Dec 2026, adapter `lora_ayu_intake_v3`, Colab L4)
Trained on dataset v2.1 (93 complaints, 3 history modules, 4 languages; Ear pain, Toothache and Red eye held out). 150 random rows per split, the same rows for both models. Per-turn files and scripts: `evaluation/`.

| Metric (%) | Unseen questions: base | Unseen questions: fine-tuned | Held-out protocols: base | Held-out protocols: fine-tuned |
|---|---|---|---|---|
| Valid JSON | 100 | 100 | 100 | 100 |
| Status | 98.0 | 100 | 99.3 | 100 |
| Options exact | 96.0 | 100 | 94.0 | 99.3 |
| Values exact | 96.0 | 100 | 92.0 | 98.7 |
| Full turn exact | 92.7 | 100 | 88.7 | 98.7 |
| Other findings exact | 91.3 | 100 | 90.0 | 99.3 |

- **Significance.** Every discordant turn favored the fine-tuned model (11/11 and 15/15); exact McNemar P < .001 for each split.
- **Confident wrong-option errors.** Fine-tuned 0.3% (1/300), baseline 4.0% (12/300).
- **Errors.** The fine-tuned model's 3 errors were all held-out Ear pain turns: "Other" chosen instead of "Other (describe)", "Metformin for sugar" kept as a value, and Hindi "yes" heard as "cough" and listed as a finding.

## Decisions
- **Hosting and cost.** The fine-tuned model runs on a RunPod 24 GB GPU (RTX A5000 at about $0.27/hr is enough). The budget is about $25 of credit, plus Colab Pay As You Go for training.
- **App.** Native SwiftUI, not Expo, because the developer has Xcode, an M4 MacBook Air and an iPhone, and no Android device. Free Apple ID signing (7-day expiry).
- **Multi-complaint visits.** Mentioned complaints are suggested and added with one tap by the health worker, not automatically.
- **Adapter versions.** `lora_ayu_intake_v3`, trained on every complaint but the 3 held out and on Spanish, is the current adapter (7 Dec 2026); v2 is kept.
- **Next step.** On-device inference (LiteRT-LM) is a stretch goal.
- **Separate codebase, not in this repo.** Patches add a mic button to Intelehealth's own Android FHW app plus a backend microservice (`ayu-voice-demo-kit.zip`).

## Safety and data rules (non-negotiable)
- **Synthetic speech only.** Teammates may record only with written consent.
- **Real patient audio** needs IRB approval, consent and a data agreement with Intelehealth, and has to stay on servers in India.
- **Patients can decline AI** (ICMR guidance). The visit then continues with tapped answers.
- **No audio or transcripts are stored or logged.** Logs hold timing and status only.
- **Secrets** (API key, Hugging Face token) never go in code or notebooks.
- **The app carries a disclaimer on every screen:** research prototype, synthetic data, not for clinical use.
- **Red flags and the HPI are drafts.** Red flags are provisional rules for a doctor to review, and the HPI is a draft for a clinician to check.
