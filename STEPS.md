# Ayu voice intake demo: build, deploy and demo-day steps

You end up with three things:

1. **Ayu Intake**, a native SwiftUI app on your iPhone (four screens: patient setup, interview, handoff, settings, plus a consent step).
2. **A FastAPI server on a RunPod GPU** running your fine-tuned Gemma 4 E4B (Unsloth 4-bit base plus `lora_ayu_intake_v3`) with the same `ayu_engine.py` / `ayu_infer.py` code as notebook 3.
3. **Python scripts** for setting up the pod, running a full scripted intake against it, recording a fallback demo and reporting latency.

Every one of the **96 Ayu complaints** works: live, in demo mode and in the scripts. A visit can cover several complaints, chosen at the start or added when the patient mentions them. Intakes run in **English, Hindi, Marathi or Spanish**. The Spanish question text is a machine translation added by this project (`ayu_protocol_es.json`). It hasn't been reviewed yet: see `training/README.md` for what that means. The v3 adapter was trained on all four languages; its results are in `evaluation/README.md`.

Do the sections in order. Sections 1 and 2 cost nothing and need no GPU, so you can finish the app before renting anything.

---

## 1. Build the app to your iPhone (about 20 minutes)

You need Xcode 16 or newer (the project uses Xcode 16's folder format). A free Apple ID is enough.

1. Unzip `ayu-demo.zip` on your Mac and open `ayu-demo/ios/AyuIntake.xcodeproj`.
2. **Xcode > Settings > Accounts**, click **+**, and sign in with your Apple ID. This creates a free "Personal Team".
3. In the left sidebar click the blue **AyuIntake** project, then the **AyuIntake** target, then **Signing & Capabilities**.
   - Keep **Automatically manage signing** checked.
   - **Team**: pick "Chinmay Singh (Personal Team)".
   - If Xcode says the bundle identifier is taken, change `com.chinmayksingh.ayuintake` to anything unique, for example `com.chinmayksingh.ayuintake2`.
4. Plug the iPhone into the Mac with a cable, unlock it, and tap **Trust** when asked.
5. Turn on Developer Mode on the iPhone: **Settings > Privacy & Security > Developer Mode** (scroll to the bottom), switch it on, and let the phone restart. The switch only appears after Xcode has seen the phone once, so do step 4 first.
6. In Xcode's toolbar, pick your iPhone as the run destination and press **Run** (⌘R). The first build takes a minute or two.
7. The first launch is blocked with "Untrusted Developer". On the iPhone go to **Settings > General > VPN & Device Management**, tap your Apple ID under Developer App, and tap **Trust**. Then open Ayu Intake from the home screen.
8. In the app, tap the gear, switch on **Demo mode**, tap **Done**, and run through a whole intake. Demo mode has a saved case for every one of the 96 complaints in each language, each with a patient it fits (for example a woman of 28 for menstrual complaints, a 1-year-old for excessive crying), and an orange "DEMO MODE" badge on every screen. Knee pain is the showcase: the patient mentions back pain partway through, and the Back pain protocol joins the visit.

Free provisioning limits to know about:

- The app stops opening **7 days** after you build it. Rebuild the day before the presentation (plug in, press Run). Your settings survive a rebuild.
- A free account can have 3 of your own apps on a phone at once.

If Xcode refuses to open the project (very old Xcode), make a new iOS App project in Xcode called AyuIntake (SwiftUI, Swift), delete its `ContentView.swift` and `AyuIntakeApp.swift`, drag everything inside `ios/AyuIntake/` into it, and add the keys from `ios/AyuIntake-Info.plist` and a microphone usage description in the target's **Info** tab.

### Optional: run the app's tests

In Xcode pick an iPhone simulator and press **⌘U**. That runs the unit tests and the UI tests, which click through whole intakes in demo mode with a stand-in microphone (about 35 to 40 minutes; the four-language test alone takes about 25). The README's Tests section has the command-line version, the server tests, and a script that takes screenshots of every screen.

---

## 2. Test the live path on your Mac for free (optional, about 10 minutes)

This runs the real server on your Mac with a stub instead of the model. Recording, upload, audio decoding, the protocol engine and the handoff are all the real thing; every answer just comes back as "no clear answer", so you tap it in.

```bash
brew install python@3.12 ffmpeg        # once (install Homebrew first from brew.sh if you don't have it)
cd ayu-demo
bash scripts/run_local_server.sh
```

The script prints a QR code. Point the iPhone camera at it, tap the **Ayu Intake** banner, then **Connect**. The phone has to be on the same Wi-Fi as the Mac; tap **Allow** when iOS asks about local network access. Stop the server with Ctrl-C.

---

## 3. Put the model on a RunPod GPU (about 45 minutes the first time)

### 3a. Get the adapter from Google Drive

In Google Drive, open `My Drive/ayu_gemma4/`, right-click the `lora_ayu_intake_v3` folder and choose **Download**. Drive gives you a zip such as `lora_ayu_intake_v3-20261207T....zip`. Keep it as a zip. (The older `lora_ayu_intake_v2` works the same way, but v3 is more accurate and was trained on Spanish.)

(If you pushed the adapter to a private Hugging Face repo instead, skip the zip and see the note in 3d.)

### 3b. Create the pod

1. Sign in at runpod.io and add credit (the plan budgets about $25).
2. **Pods > Deploy**. Choose **Secure Cloud** and a 24 GB GPU: **RTX A5000** (cheapest), **L4**, **A40** or **RTX 4090** all work. The 4-bit model needs well under 16 GB.
3. Template: **RunPod PyTorch** (the current 2.x version).
4. Click **Edit Template**:
   - **Container Disk**: 30 GB.
   - **Volume Disk**: 40 GB, mounted at `/workspace`. Everything the scripts install goes here, so it survives stopping the pod.
   - **Expose HTTP Ports**: keep `8888` (JupyterLab) and add `8000` (the API), so the field reads `8888,8000`.
5. Deploy. When the pod is running, click **Connect > Jupyter Lab**.

### 3c. Upload the project and the adapter

In JupyterLab, make sure the file browser on the left shows `/workspace` (the top folder). Use the upload button (the arrow pointing up) to upload:

- `ayu-demo.zip` (this project)
- the adapter zip from 3a

### 3d. Run the one-time setup

Open **File > New > Terminal** in JupyterLab and run:

```bash
cd /workspace && unzip -o -q ayu-demo.zip && bash ayu-demo/runpod/setup_pod.sh
```

It installs ffmpeg, a Python environment with the same Unsloth / transformers pins as the notebooks, the Ayu protocols at the pinned commit (8172eab), unpacks the adapter, and creates `/workspace/ayu-data/env.sh` with a random API key. Expect 10 to 15 minutes. It prints the API key at the end.

Adapter on Hugging Face instead of a zip: run `export HF_ADAPTER_REPO=yourname/lora_ayu_intake_v3 HF_TOKEN=hf_...` in the terminal first, then the setup command. The token is only used for that download and is not saved in any file.

### 3e. Start the server

```bash
bash /workspace/ayu-demo/runpod/start_server.sh
```

The first start downloads the base model (5 to 10 minutes). When the model is loaded it prints the server URL, the API key, a setup link and a QR code.

### 3f. Connect the phone

Point the iPhone camera at the QR code in the JupyterLab terminal, tap the banner, and tap **Connect**. (Or copy the `ayuintake://` link on your Mac and use **Paste** in the app's Settings; Universal Clipboard carries it over.) Then in Settings tap **Test connection**: it should say "Connected" and show `lora_ayu_intake_v3 (data ...)` as the model. Turn demo mode off if it is on.

### 3g. Smoke test from your Mac

This runs whole intakes with a synthetic voice speaking each answer, scores the model against the intended answer, and prints accuracy and latency per complaint (plus the HPI and doctor note when you run one complaint):

```bash
cd ayu-demo
python3.12 -m venv .venv          # skip this line if you ran section 2
source .venv/bin/activate
pip install edge-tts librosa soundfile numpy
python scripts/run_scripted_intake.py --url https://POD_ID-8000.proxy.runpod.net --key YOUR_KEY --complaint Cough --lang hi
```

`--complaint` takes:
- one name: `Cough`
- a list: `"Cough,Vomiting,Back pain"`
- `msk`: the 17 joint and muscle complaints
- `pilot`: the 13 the evaluation pilot maps to
- `all`: every complaint

`--lang` takes `en`, `hi`, `mr`, `es`, a list, or `all`. Each complaint gets a patient its protocol fits, unless your `--age` / `--sex` fit it. Add `--add-mentioned` to accept the complaints the patient mentions, as a health worker tapping **Add** would.

For the results slides, run the whole protocol set:

```bash
python scripts/run_scripted_intake.py --url ... --key ... --complaint all --lang all --quiet --no-hpi --report results.csv
```

That is 384 intakes, roughly 8 to 12 hours with the pod running, so start with `--lang en` (about 2 to 3 hours). It prints accuracy by language, joint and muscle versus all other complaints, and the lowest-scoring complaints. It also writes every question to `results.csv`.

The v3 adapter was trained on Spanish, but only on synthetic voices. Run `--lang es` a few times before you demo in Spanish, so you know how it does. (With the older v2 adapter, Spanish is zero-shot.)

### 3h. Stop the pod when you are done

In the RunPod console click **Stop** (not Terminate). A stopped pod only bills for its disk. Next time: **Start**, open the JupyterLab terminal, and run `bash /workspace/ayu-demo/runpod/start_server.sh` again. A restarted pod keeps the same URL and key, so the phone needs nothing new.

If RunPod says the GPU is no longer available when you restart, deploy a new pod as in 3b and repeat 3c to 3f (about 20 minutes). The new pod has a new URL, so scan the new QR code.

### 3i. Retraining the adapter (v3 is already trained)

`lora_ayu_intake_v3` was trained on 93 of the 96 complaints in all four languages, with Ear pain, Toothache and Red eye held out for testing. The older v2 adapter covered 28 complaints and no Spanish. On 150 synthetic test turns per split, v3 was fully correct on 150/150 new questions and 148/150 held-out-protocol turns, against 139 and 133 for the base model. Details are in `evaluation/README.md`.

To retrain, use the notebooks in `training/`:
- **Notebook 1** generates answers for every complaint in all four languages, about 15,700 of them. It includes answers where the patient mentions another complaint, so the model learns to report those.
- **Notebook 2** trains and saves `lora_ayu_intake_v3` next to any v2 adapter without touching it (about 1,575 steps; an L4 runtime helps), then scores the base and fine-tuned models on the same turns.

Upload a new adapter zip to `/workspace` and run `setup_pod.sh` again, which picks the newest adapter. Then run `start_server.sh`. Test connection shows which adapter is loaded. Details are in `training/README.md`.

---

## 4. Record a real-model fallback for demo mode (recommended)

The demo mode shipped in the app replays the synthetic patient's intended answers. Once the pod works, record runs of the real model for the complaints you plan to show, so the fallback shows real model output and an HPI:

```bash
python scripts/run_scripted_intake.py --url https://POD_ID-8000.proxy.runpod.net --key YOUR_KEY \
    --complaint "Knee pain,Cough" --lang hi --add-mentioned --save-demo ios/AyuIntake
python scripts/make_patient_script.py ios/AyuIntake/DemoLibrary_hi.json demo/patient_scripts/hi
```

`--save-demo ios/AyuIntake` replaces just those complaints' cases in `DemoLibrary_<lang>.json`; the other complaints keep their scripted cases. Rebuild the app in Xcode. The badge on those cases now reads "replaying a saved model run".

`python scripts/make_offline_demo.py --protocols server/protocols --out ios/AyuIntake` rebuilds the scripted cases for every complaint, keeping recorded ones.

---

## 5. Running an intake in the app

1. **New patient**: pick the patient's language (English, हिन्दी, मराठी, Español), then the main complaint from the searchable list of all 96.
   - Complaints that don't fit the patient's age or sex are marked. Picking one sets a patient it fits.
   - **Also ask about another complaint** adds more, asked in that order.
   - Set age (0 means under 1 year) and sex, then tap **Start intake** (it stays at the bottom of the screen).
2. **Consent**: read or translate the short script (in Spanish it is shown in Spanish, with the English under it). "Patient agrees" turns on the mic. "Patient says no" runs the same questions with the mic hidden, so the health worker taps every answer.
3. **Interview**: the question shows in the patient's language with the English underneath (the speaker button reads it aloud).
   - Tap the mic, let the patient answer, tap again to stop (30 seconds at most).
   - The model's answer comes back as highlighted chips with a sparkle, plus what it heard. Fix anything by tapping, fill or correct the value field, then **Save answer**.
   - **Doesn't know**, **Declined** and **Skip** are recorded as different things. At the largest text sizes they share one menu (⋯) next to **Save answer**. **End visit** marks the rest as "not asked".
   - When the patient mentions another problem ("my back hurts too"), a **Patient also mentioned** card offers the matching Ayu complaint: Back pain here. Tap it (or **Add all**) and the engine asks that protocol after the current complaint's questions, in the order mentioned, before the history sections.
     - The model only reports what it heard. The engine matches it to a protocol and decides the questions; you decide whether to add it.
     - The **+** button at the top left adds any complaint by hand.
     - Ayu v3.1 has no Fever or Headache protocol, so those stay "also mentioned" findings.
   - The title shows which complaint the current question belongs to, and the header lists the visit's complaints in order.
   - Under the proposal you see model time and round-trip time for that answer.
4. **Handoff**: red flags at the top, the structured note, **Draft the HPI with the model** (a separate request, takes up to about a minute), every answer with its status and whether the model's answer was kept, and the session stats. **Share the note** sends the text to your Mac by AirDrop for the slides. **New patient** (top right) starts over.

Server-side timing for every turn goes to `/workspace/ayu-data/logs/turns.jsonl` (never the words). For the results slides:

```bash
/workspace/ayu-data/venv/bin/python /workspace/ayu-demo/scripts/latency_report.py /workspace/ayu-data/logs/turns.jsonl
```

---

## 6. Demo-day checklist

**The day before**

- [ ] Rebuild the app to the phone (resets the 7-day limit).
- [ ] Record the real-model fallback (section 4) and rebuild.
- [ ] Print the patient script for the case and language you will demo (`demo/patient_scripts/<lang>/<complaint>.md`; the folder's README lists every case) for whoever plays the patient. Knee pain shows a second complaint being added.
- [ ] Record a backup screen video of one full intake (Control Center > Screen Recording). Keep it on the phone and the laptop.

**One hour before**

- [ ] Start the pod and run `start_server.sh`.
- [ ] On the phone, on the venue network: **Settings > Test connection**. If the venue Wi-Fi is slow or blocks it, switch the phone to cellular or a hotspot; the app only needs the HTTPS URL.
- [ ] Run one complete intake end to end.
- [ ] Phone charged, Do Not Disturb on, microphone permission already granted. The app keeps the screen awake by itself.
- [ ] Mirror the phone to the projector (USB-C to HDMI adapter, or AirPlay) and test it in the room.
- [ ] Know where the demo mode switch is (gear > Demo mode) in case the network fails mid-demo.

**After class**

- [ ] Stop the pod.

If the model mishears something on stage, that is the point of the design: the health worker taps the right chip and saves, and the handoff shows that answer as "Set by health worker".

---

## 7. Costs

From the plan's prices (Secure Cloud, checked 18 Nov 2026): RTX A5000 $0.27/hr, A40 $0.59/hr, L4 $0.69/hr, RTX 4090 $0.89/hr, plus the volume disk at about $0.10 per GB-month while running and $0.20 while stopped. About 30 pod-hours across building, rehearsing and demo day is roughly $8 on an A5000. Check the console for today's rates. `latency_report.py` prints GPU seconds per intake for a cost-per-intake slide.

---

## 8. Troubleshooting

| What you see | Fix |
|---|---|
| Xcode: "Failed to register bundle identifier" | Change the bundle identifier (section 1, step 3). |
| Xcode: no team, or "Signing requires a development team" | Add your Apple ID in Xcode > Settings > Accounts and pick the Personal Team. |
| Developer Mode switch is missing on the iPhone | Plug the phone in and open Xcode once, then look again. |
| App opened before but now won't launch | The 7-day free provisioning ran out. Plug in and press Run. |
| "Can't reach the server" or HTTP 502 / 404 | Pod stopped, server not started (`start_server.sh`), or port 8000 isn't exposed (Pod > Edit > Expose HTTP Ports: `8888,8000`). |
| "The server refused the API key" | Scan the newest QR code again. The key is in `/workspace/ayu-data/env.sh`. |
| "The server is up but the model is not loaded" | In the pod terminal: `tail -50 /workspace/ayu-data/logs/server.log`. Most often the adapter folder is missing; re-run `setup_pod.sh` after uploading the zip. |
| Every answer is "No clear answer" | You're on the Mac stub server, or the recording is silent (check the mic permission in iPhone Settings > Ayu Intake). |
| HPI fails with 524 | The proxy cuts requests at 100 s. Add `export AYU_HPI_MAX_TOKENS=250` to `/workspace/ayu-data/env.sh` and run `start_server.sh` again. |
| Watch the server live | `tmux attach -t ayu` in the pod terminal; leave with Ctrl-b then d. |

---

## 9. Ground rules

- Synthetic voices, or teammates who have agreed in writing, only. No real patient audio without IRB approval, consent and a data agreement with Intelehealth, and real patient audio should stay on servers in India.
- The app deletes each recording as soon as it has been sent. The server decodes it in memory, deletes its temporary file, and logs only timing and status, never words. Sessions live in memory and disappear when the server restarts.
- The API key lives in `/workspace/ayu-data/env.sh` on the pod and in the iPhone Keychain, never in the code. The setup link and QR code contain the key, so don't post them anywhere public.
- In the app's Settings a saved key shows only as **Saved**. To type a new one, tap **Change**; the key is visible while you type, so the QR code is the better way in front of others.
- Patients can decline the AI; the visit continues with tapped answers.
- The Spanish question text and consent script are machine translations nobody has reviewed yet. Have a native speaker and a clinician check them before Spanish is used with anyone but your team.
- Red flags are prototype rules for the doctor to review, and the HPI is a draft for a clinician to check. The banner on every screen says research prototype, synthetic data, not for clinical use.
