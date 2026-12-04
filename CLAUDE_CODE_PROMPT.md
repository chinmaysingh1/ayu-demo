# Handing this project to Claude Code

## Before you paste the prompt (5 minutes, on your Mac)

1. Unzip `ayu-demo.zip` somewhere permanent, for example `~/Developer/ayu-demo`.
2. Install the tools, if you don't have them yet:

   ```bash
   brew install python@3.12 ffmpeg
   xcode-select -p        # should print an Xcode path; if not, open Xcode once
   ```

3. Turn the folder into a git repo, so every change Claude Code makes is reviewable and reversible:

   ```bash
   cd ~/Developer/ayu-demo
   git init && git add -A && git commit -m "Baseline from Claude chat, 2 Dec 2026"
   ```

4. Start Claude Code in that folder (`claude`). It reads `CLAUDE.md` automatically, which holds the project context, commands and rules.
5. Paste everything in the box below.

A note on "perfect": no one can prove code or UI perfect. The prompt therefore turns "perfect" into things Claude Code can check and show you: a clean build, passing tests, and screenshots of every screen in light and dark mode at large text sizes. It also gets a list of what it could not verify.

---

```text
You are taking over the Ayu voice intake project in this folder. Your job: make the code and the iPhone app as close to flawless as you can verify, and prove it with builds, tests and screenshots. Work autonomously through the phases below, committing as you go. Stop and ask me only where the rules below say to.

## 1. Load the context first
Read, in this order, before changing anything:
- CLAUDE.md
- README.md
- STEPS.md
- training/README.md
- docs/project_context/README.md, then the files it lists
- every file in ios/AyuIntake/*.swift, server/app/*.py, server/tests/*.py and scripts/*

Then write a short PLAN.md: what you found, the risks you see, and the order you will work in. Commit it.

## 2. Hard rules (these override everything else in this prompt)
- Keep every invariant in CLAUDE.md. In particular, server/tests/test_v2_identity.py must stay green. Never edit its hashes. If a change breaks it, the change is wrong.
- The model never chooses the next question; the protocol engine does. Mentioned complaints are suggestions that the health worker adds with a tap.
- Keep the safety features:
  - the research-prototype banner on every screen
  - the patient's choice to decline AI
  - visible demo-mode badges
  - no audio or transcript stored or logged
  - API key only in env vars on the pod and in the iPhone Keychain
- Don't rewrite working, tested code just to restyle it. Refactor when it fixes a bug, removes a real risk, or clearly simplifies, and keep each change reviewable.
- Ask me before you:
  - change the HTTP API contract
  - change engine prompts, labels or answer semantics
  - remove a feature
  - add any third-party dependency (Swift package or Python package)
  - change the bundle identifier, signing or deployment target
  - touch training notebooks beyond keeping their embedded modules in sync
- No em dashes in any user-facing text or documentation. Write plain, human-sounding English.
- Don't claim anything you have not run. Say what you could not verify (for example the RunPod GPU path, real-voice accuracy, and on-device behaviour that needs a physical iPhone).

## 3. Phase A: get to a clean build and green tests
1. Server:
   - Run `bash scripts/fetch_protocols.sh server/protocols`.
   - Create a venv with Python 3.12 and install `server/requirements.txt` and `server/requirements-dev.txt`.
   - Run `python -m pytest -q` in server/. Fix anything red.
2. iOS:
   - Build with `xcodebuild -project ios/AyuIntake.xcodeproj -scheme AyuIntake -destination 'generic/platform=iOS Simulator' build`.
   - This Swift has never been compiled, so expect errors. Fix every error. Then fix every warning, or explain in a comment why one must stay.
   - Then also build with the Swift 6 language mode and strict concurrency checking turned on in a scratch branch. Fix what is reasonable and report what remains. Keep the project on Swift 5 mode unless I agree to switch.
3. Commit with a message listing what you fixed.

## 4. Phase B: tests that prove the app works
Add an XCTest unit test target and an XCUITest target to the Xcode project. Edit the project file carefully; Xcode 16 synchronized groups.

Unit tests must cover:
- Decoding every DemoLibrary_*.json in the bundle into the Swift models, with no case missing a start turn or handoff.
- LocalizedText fallback, Complaint.fits and limitText, AgeText, and SetupLink parsing (including malicious or garbled links).
- DemoService replay, including addComplaints.
- IntakeViewModel logic: option toggling (single, multi with exclusive and "don't know" options, value), canSave, confirm action mapping, suggestion filtering, and retry and error states. Use a fake IntakeService; refactor for testability if needed.

UI tests (in demo mode, set through a launch argument you add, so no server is needed) must run:
- A full intake to the handoff for at least these complaints:
  - Knee pain in every language: this case includes adding Back pain from the suggestion card
  - Excessive crying: infant patient
  - Missed period: female-only complaint
  - Cough
  - one complaint whose saved case has a skipped question
- The "patient declines AI" path.
- Ending a visit early.
- Settings: demo toggle and test connection error message.
- The complaint picker search.

Server: add pytest coverage for anything you change, keep the full suite under about 30 seconds, and add a test that runs one full intake for every complaint in every language with the test Oracle backend. It may be marked slow.

Run everything and commit.

## 5. Phase C: UI and UX review and fixes
Review every screen against Apple's Human Interface Guidelines, then fix what falls short. The screens are setup, complaint picker, consent, interview (all states), suggestion card, handoff and settings.

What I want:
- One accent color.
- Clear hierarchy, with the question as the hero on the interview screen.
- Generous tap targets, at least 44 pt, with the mic button and Save easy to hit one-handed.
- Clear states: idle, recording (with level and time), understanding, error with retry, no connection, demo mode.
- Smooth, purposeful animation only.

Check and fix all of these:
- Dynamic Type up to the largest accessibility sizes, with no clipped or overlapping text.
- Dark Mode, and VoiceOver labels and traits on every control.
- Devanagari and Spanish text rendering and wrapping (long option labels, long questions).
- iPhone SE size and a Pro Max size, and the keyboard covering fields.
- Interruptions: a phone call or Siri during recording, AVAudioSession route changes (AirPods), the app going to the background mid-recording, and denied microphone permission.
- First launch with no settings, a slow network, and a server returning 401, 422, 503 or 524.
- The demo-mode badge and banner never hiding content.

Take simulator screenshots (xcrun simctl io booted screenshot) of every screen and state, before and after. Do this in light and dark mode and at default and accessibility-XL text. Save them under docs/screenshots/before and docs/screenshots/after with descriptive names.

The app is a clinical tool for health workers. Calm, legible and fast beats decorative. Don't add features I didn't ask for; polish what exists.

## 6. Phase D: code quality, security, robustness
- Swift:
  - Look for retain cycles, MainActor correctness, cancellation of in-flight requests when leaving a screen, and double taps sending duplicate requests.
  - Make sure the temporary audio file is always deleted, check memory use while replaying the large demo libraries, and keep a sensible split between the view model and views.
  - Make the UI strings localization-ready with a String Catalog. English only for now, unless I ask.
- Python:
  - Run ruff and mypy with configs you add as dev-only dependencies (ask first) or that already exist.
  - Check input validation, upload limits, ffmpeg arguments (no shell, no unexpected protocols), session store limits and TTL, lock usage, and error messages that never echo patient words.
- Shell scripts: run shellcheck (brew install shellcheck) on runpod/*.sh and scripts/*.sh and fix the findings.
- Keep server/ and training/ copies of ayu_engine.py, ayu_datagen.py, ayu_infer.py and ayu_protocol_es.json identical. Keep the notebooks' %%writefile cells identical to them too. Add a test that checks this.
- If DTOs or engine output changed, regenerate demo mode and the patient scripts with the commands in CLAUDE.md.

## 7. Phase E: documentation
Update STEPS.md, README.md and CLAUDE.md for anything that changed, including how to run the new tests. Keep the voice plain and practical, with no em dashes.

## 8. Final report
Finish with REPORT.md containing:
- What you changed and why, grouped by area, with commit hashes.
- Test results: counts, durations, and the exact commands.
- Build results, including Swift 6 mode findings.
- A screenshot index.
- Everything you could not verify, and what I should check on my own iPhone before the demo.
- Any decisions you deferred to me.

Then run the full test suite and the iOS build one last time and paste the summary lines at the end of REPORT.md.
```
