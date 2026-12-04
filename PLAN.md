# Plan: getting Ayu Intake to a verified, polished state

Written 4 Dec 2026, after reading CLAUDE.md, README.md, STEPS.md, training/README.md, docs/project_context/ and every Swift, server, test and script file.

## What I found

**Toolchain on this Mac**
- Xcode 27.2 is installed, but `xcode-select` points at the Command Line Tools. I run Xcode tools with `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` and leave your system setting alone.
- Simulators: iOS 27.2 with iPhone 17, 17e, Air, 18 Pro and 18 Pro Max. An iPhone SE (3rd generation) device type exists, so I can create one for small-screen checks.
- Python 3.12 and ffmpeg are installed. shellcheck, ruff and mypy are not.

**Server**
- Out of the box, 12 of the 24 tests fail. FastAPI 0.162.5 needs `opentelemetry-api>=1.44`, and the newest release (1.46.0) changed `get_logger()`, so every request crashes. With `opentelemetry-api==1.45.3` all 24 pass in about 4 seconds, including `test_v2_identity.py`. A fresh `setup_pod.sh` on RunPod would hit the same crash, so this needs a pin in `requirements.txt`.
- The `server/` and `training/` copies of the four shared files are identical today. The notebooks' `%%writefile` cells haven't been checked yet.

**iOS**
- The first build fails. It stops at the first error: `DemoService.answer` builds a `Proposal` without `suggestedComplaints`. More errors will show up once that one is fixed.

**Risks I spotted while reading** (to confirm or rule out)
1. *Double taps save twice.*
   - `confirm()`, `addComplaints()` and `start()` don't check `busy` themselves. The button turns disabled only after the async task starts.
   - So two quick taps on Save could send two confirms, and the second would save the same answer against the *next* question. That is silent wrong data, the worst kind of bug here.
2. *Unbounded upload read.* `/answer` reads the whole request body before checking `AYU_MAX_AUDIO_BYTES`. I'll check `Content-Length` and stream with a cap instead.
3. *Echoed input.* FastAPI's default 422 body echoes the request's `input`, which could include typed answer values. It goes only to the client and is never logged, but stripping it is cheap.
4. *Arbitrary strings in the timing log.* `/complaints` logs the `skipped` names the client sent, which can be any string. Only known complaint names should be logged.
5. *No recording interruption handling.*
   - Nothing reacts to AVAudioSession interruptions (a call, Siri), route changes, or the app going to the background while recording.
   - The temporary file and the recording state could be left behind.
6. *Handoff failure.* If loading the handoff fails after the last confirm, the old question stays on screen with Save still enabled, so a tap would get a 409.
7. *No in-flight cancellation.* Nothing cancels work when the user leaves a screen (New patient during an HPI request, for example).
8. *Swift 6 strictness.*
   - `DemoService.cache` is a mutable static.
   - Several closures cross actors.
   - It's fine in Swift 5 mode, but it will need work for Swift 6.
9. *Accessibility and layout.*
   - The setup screen uses segmented pickers for four languages, which clip at large text sizes.
   - The interview bottom bar (mic, Save and three secondary buttons) is tall and will crowd small screens and accessibility sizes.
   - Several colors are hard-coded (teal, orange, purple, blue) next to the accent color.
10. *Testability.* There are no Swift tests. `IntakeViewModel` builds its service from `Prefs` directly, so tests need a way to inject a fake service.

## Order of work

1. **Phase A: clean build and green tests.**
   - Pin `opentelemetry-api`.
   - Fix every Swift compile error, then every warning.
   - Try Swift 6 plus strict concurrency on a scratch branch and report what's left.
   - Commit.
2. **Phase B: tests.**
   - Add the unit and UI test targets to the project file by hand.
   - Add a `-demo-mode` launch argument and accessibility identifiers.
   - Add a service-injection seam in the view model.
   - Write the unit tests and the UI flows.
   - On the server: an all-complaints, all-languages intake test, marked slow.
3. **Phase C: UI and UX.**
   - Take "before" screenshots of every screen and state, in light and dark mode, at default and accessibility XL text.
   - Fix the hierarchy, tap targets, states, Dynamic Type, VoiceOver, small and large screens, and interruptions.
   - Take "after" screenshots.
4. **Phase D: robustness and security.**
   - Swift: double taps, cancellation, audio file cleanup, String Catalog.
   - Server: input limits, upload streaming, ffmpeg arguments, the session store and locks.
   - shellcheck.
   - A sync test covering the shared modules and the notebooks.
   - Regenerate the demo library if the DTOs change.
5. **Phase E: docs.** Update STEPS.md, README.md and CLAUDE.md.
6. **Final report** in REPORT.md.

## Where I'll stop and ask
- Adding ruff and mypy to `requirements-dev.txt`. Until you agree, I run them from a scratch environment outside the repo.
- Switching to the Swift 6 language mode. I'll stay on Swift 5 and only report.
- Any change to the API contract, including tighter request limits. The upload-size check and the stripped 422 echo keep the same shapes and status codes.
- Adding `opentelemetry-api` to `requirements.txt` is a version pin on a package FastAPI already installs, not a new dependency. I'm treating it as a fix and flagging it here.
