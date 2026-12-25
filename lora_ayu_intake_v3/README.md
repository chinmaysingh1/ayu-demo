# lora_ayu_intake_v3

LoRA adapter for Gemma 4 E4B that turns one spoken patient answer into the structured answer for one Ayu protocol question: status, options, typed values and any other complaints the patient mentioned. Research prototype trained on synthetic speech only. Not for clinical use.

**The weights are not in this repo.** `adapter_model.safetensors` is 147 MB, over GitHub's 100 MB file limit. It is in Google Drive at `My Drive/ayu_gemma4/lora_ayu_intake_v3`, where notebook 2 saves it, and is available from the authors on request. This folder holds the adapter's config and training record so the run can be checked and reproduced.

## Training

| Setting | Value |
|---|---|
| Base model | `unsloth/gemma-4-E4B-it`, loaded in 4-bit (`unsloth/gemma-4-E4B-it-unsloth-bnb-4bit`) |
| Adapter | LoRA rank 16, alpha 16, dropout 0, no bias |
| Adapted layers | q, k, v, o, gate, up and down projections of the language model; the audio and vision encoders are frozen |
| Data | Synthetic dataset version 2.1: 12,592 training clips from 93 complaint protocols and the 3 history modules, in English, Hindi, Marathi and Spanish |
| Held out | Ear pain, Toothache and Red eye (never trained on) |
| Protocols | Ayu `protocols/v3.1` at commit `8172eab` |
| Training | 1 epoch (about 1,575 steps), learning rate 1e-4 with 3% warmup and cosine decay, AdamW 8-bit, weight decay 0.001, effective batch 8, max length 2,048, seed 3407, loss on the JSON answer only |
| Hardware | 1 NVIDIA L4 (24 GB), Google Colab |

`ayu_training_info.json` records the training manifest's SHA-256, the protocol commit and the held-out complaints. `adapter_config.json` is the PEFT config saved with the weights.

## Results

On the same 150 turns per split, compared with the base model zero-shot:

| Split | Base model, full turn exact | v3, full turn exact |
|---|---|---|
| New questions, trained protocols | 139/150 (92.7%) | 150/150 (100%) |
| Held-out protocols | 133/150 (88.7%) | 148/150 (98.7%) |

Every discordant turn favored v3 (exact McNemar P < .001 for each split). Details, subgroups and the per-turn files are in [`../evaluation/`](../evaluation/README.md).

## Using it

English, Hindi and Marathi prompts are byte-identical to the ones the v2 adapter was trained on, so the server needs no code change. Upload the adapter zip to the pod and run `runpod/setup_pod.sh`, which picks the newest adapter, or set `AYU_ADAPTER_DIR=/workspace/ayu-data/lora_ayu_intake_v3`. Notebook 3 uses v3 when it exists.
