# Report: Ayu Intake, 4 Dec 2026

This covers the work in PLAN.md: a clean build, tests for the app and server, a UI pass against Apple's Human Interface Guidelines, robustness and security fixes, and updated docs. Everything below was run on this Mac (Xcode 27.2, iOS 27.2 simulators, Python 3.12) unless it says otherwise.

## Changes by area

### Build and dependencies (Phase A, e1676be)
- **Server dependency pin.** Pinned `opentelemetry-api==1.45.3` in `server/requirements.txt`. FastAPI 0.162.5 pulls it in unpinned, and 1.46.0 changed `get_logger()`, which made every request fail; 12 of 24 tests failed out of the box. A fresh `setup_pod.sh` would have hit the same crash. This pins a package FastAPI already installs, so it isn't a new dependency.
- **Swift compile error.** Fixed the only Swift 5 compile error (`DemoService` built a `Proposal` without `suggestedComplaints`). The Swift 5 build is clean of errors and warnings.

### Testability and robustness in the app (Phase B, 6da33f9 and 407e8b6)
- **Double taps.** Start, Save, the other answers, adding complaints and Try again now ignore a second tap while the first request runs. Before, two quick taps on Save could save the same answer against the next question.
- **Cancelling and stale replies.** Leaving a screen (New patient, Back) cancels the request in flight. A reply that arrives after it was superseded is ignored, and so is a settings reply older than the newest request.
- **Retry and errors.** Retry only appears where retrying makes sense: not after a 422 or 409. A failed handoff no longer leaves the old question on screen with Save enabled.
- **Interruptions.** Recording now reacts to:
  - interruptions such as a call or Siri
  - the input device going away
  - the app going to the background

  In each case it throws the partial answer away, says why, and deletes the temporary file. Bluetooth input stays off on purpose: with AirPods connected, the health worker's microphone would record the wrong person.
- **Test seam.** The view model takes its service through an initializer, so the unit tests use a fake service.
- **Launch arguments for tests.** Debug-only launch arguments in `LaunchOptions.swift` drive the UI tests:
  - `-demo-mode`, `-reset-settings`, `-fake-microphone`, `-fast-demo`, `-disable-animations`
  - `-server URL -key KEY`

  A Release build ignores them.
- **Setup links.** A setup link now needs the `ayuintake://configure` form, an http(s) URL with a host and no user name or password, and a printable key of sensible length.
- **Age limits text.** "Children up to 2 years" instead of a confusing range for infant complaints.

### Server hardening (407e8b6, plus the Phase C/D commit)
- **Upload size.** `/answer` refuses uploads over `AYU_MAX_AUDIO_BYTES` by `Content-Length`, and reads the body with a cap instead of reading it all first. The status codes are the same.
- **No echoed input.** 422 replies no longer repeat the request's input values, which could include typed answers.
- **Timing log.** `/complaints` logs only real complaint names; anything else is counted, never written.
- **Session store.** The store held one session over its limit; that's fixed, and `len()` now takes the lock.
- **ffmpeg.** `-enable_drefs 0` for MP4 input, so a crafted file can't make ffmpeg open other files.
- **Lint.** HTTP errors raised inside `except` blocks now use `from None`. This is a lint fix; the replies are unchanged.

### UI and UX (Phase C) and robustness (Phase D), commit 6bf0fa3
Before and after screenshots are in `docs/screenshots/`.

- **Banner on every screen.** The research-prototype banner and the demo badge were missing on the pushed complaint picker and inside sheets. They're now on every screen's content, including the Settings and Add-complaint sheets.
  - The first attempt put the banner on the navigation stack itself. On iOS 27 that hides the navigation bar, and the UI tests caught it.
- **Demo badge contrast.** The badge text is now black on orange (it was white on orange, about 2:1). The banner's text size is capped at xxxLarge, so at accessibility sizes it no longer pushes the question off the screen.
- **Accent color.** The dark-mode accent went from #14A599 to #0C857A. White text on it was about 3:1 and is now about 4.5:1; as tinted text on black it is about 4.7:1. The suggestion card now uses the accent instead of a separate teal.
- **Interview screen.**
  - The question leads, marked as a heading for VoiceOver.
  - The mic and **Save answer** share one row at the bottom, within thumb reach.
  - The status line shows Listening m:ss while recording, then "Understanding the answer…".
  - **Doesn't know**, **Declined** and **Skip** stay three separate buttons. At accessibility sizes they move into one menu beside Save, with a full VoiceOver label.
  - The bottom bar went from about 290 pt to about 210 pt on an iPhone 17 (measured on the screenshots).
  - At the largest text size the question was completely hidden before (`before/22-interview-hindi--iphone-17-light-accessibility-extra-large.jpg`).
- **Keyboard.** While the keyboard is up, only Save stays in the bottom bar, so the field being typed in isn't covered.
- **Value questions.** A question with a single value to type no longer shows a lone chip that does nothing.
- **Scrolling to new content.** A new "Patient also mentioned" card or an error scrolls into view. Before, the card's Add button sat under the bottom bar.
- **Preparing the handoff.** Between the last answer and the handoff, the screen shows "Preparing the handoff…" instead of going blank.
- **Tap targets.** Read aloud, Try again, the suggestion buttons and Not now are at least 44 pt.
- **Setup.**
  - **Start intake** is pinned to the bottom. On an iPhone SE, and at accessibility sizes on any phone, it used to be below the fold.
  - At accessibility sizes, the four-language segmented control and the sex picker turn into menus. The segments were unreadable there (`before/20-setup-hindi--…-accessibility-extra-large.jpg`).
- **Handoff.** **New patient** is in the toolbar. The answers list can run to 100 rows, and at large text sizes 15 swipes didn't reach the old button at the bottom.
- **Demo early end (a real bug).** Ending a demo visit early showed the saved case's full handoff: every later answer, "Questions recorded 38" after six questions, and red flags from answers never given.
  - The handoff now keeps only the answers saved and marks the rest "not asked", as the server does. Every saved case's records line up one to one with its steps; I checked all 384.
  - Red flags show as "not checked", with the reason. The red-flag rules run on the server, so demo mode can't re-run them.
- **iOS offered to save the API key.** After the server URL and key were entered, iOS showed "Save Password?", which would copy the key into Passwords (and iCloud) and break the rule that it lives only in the app's Keychain. A UI test found it.
  - My first fix, in 6bf0fa3, marked the fields as a URL and a one-time code. It didn't work: the prompt still came, but when the Settings sheet closed, and the test only looked right after Test connection. A later full run caught it when the prompt covered Settings.
  - The fix that works (commit 37b402c): the key is typed in a plain text field, which iOS doesn't offer to save. Once saved it shows as "Saved" with a Change button, so no filled-in password field is ever on screen. The trade-off is that the key is visible while it's typed; scanning the setup QR code avoids typing it. An empty field after Change keeps the saved key.
  - The test now checks for the prompt, in the app and from the system, right after Settings closes. I confirmed it fails against the old secure field and passes with the fix (see Tests).
- **String Catalog.** `ios/AyuIntake/Localizable.xcstrings` holds the 105 English strings Xcode extracts from SwiftUI views. Strings built at runtime in the view model aren't extracted; they're plain English and would need `String(localized:)` before a translation.
- **Demo library memory.** Only the last language's demo library stays decoded; before, all four could stay in memory, and each file is 3 to 4 MB of JSON. The largest, Marathi, decodes in 116 ms on the simulator.
- **Temp audio files.** Recordings left behind by a killed app are deleted at launch. Every normal path already deleted its own file.
- **Scripts.** shellcheck findings fixed in `runpod/` and `scripts/`:
  - `find` instead of `ls`
  - `cp -R`
  - `if` instead of `a && b || c`
  - the Hugging Face repo name is passed through the environment instead of being pasted into Python source

### Fixes from the cloud review (also in 6bf0fa3)
You ran a cloud review of the branch partway through. I checked each finding against the code:
- **Try again after the last answer, or after End visit, failed never loaded the handoff.** The retry re-ran only the request, not the step after it. My change that clears the finished question made it worse: the screen sat on "Preparing the handoff…" with no way out. `run()` now takes a follow-up step that also runs after a successful retry, and start, confirm and End visit use it. Three unit tests cover it.
- **Try again after a lost reply could save an answer against the wrong question.** This was already in the original code. If the server saved an answer but its reply was lost (a dropped connection, the RunPod proxy, a timeout), Try again sent the same request again. The request names no question, so the server saved it against the next one, which the patient was never asked.
  - First fix (6bf0fa3): before resending a save, the app read the handoff's count of recorded questions and, if the answer was already there, offered End visit instead of Try again.
  - Proper fix, after you approved the API change: each save now carries the question's number (see "Your decisions, done" below). The workaround is gone.
- **Cancelled live requests showed as network errors.** A cancelled live request came back as "Can't reach the server: cancelled", which could empty the complaint list. It's now treated as a cancellation, the same as in demo mode.
- **A recording stopped while busy was lost silently.** A recording stopped by the 30-second limit while another request was running was dropped with no message. The app now says it wasn't sent. Adding a complaint is also disabled while recording, so this is rare.
- **Duplicated test model.** The stand-in model was copied in `server/tests/conftest.py` and `scripts/ui_test_server.py`. Both now import `server/tests/oracle.py`.
- **REPORT.md link.** The review saw the README link to REPORT.md before this file was committed. Nothing to change.

### Docs (Phase E), commit d7a5ecf
README.md (tests, scripts, status), STEPS.md (running the tests, the new layout), CLAUDE.md (commands, layout, known gaps).

### Your decisions, done (5 Dec 2026), commit 37b402c
You asked me to fix everything I had left as a decision. Each one below is done and tested.
- **Saves are safe to repeat (an API change).** It doesn't cost anything: the save request gains one small optional field, and there are no extra requests and no extra GPU time.
  - `POST /confirm` takes an optional `turn`, the question's number. If that question is already saved, as when Try again follows a lost reply, the server doesn't save it again and replies `result: "already_saved"` with the current question. A number for a question not asked yet gets 409.
  - Without `turn` the server behaves exactly as before, so older scripts still work.
  - The app sends it with every save, so Try again after a lost reply now just moves on to the next question. The handoff-count workaround and its "already saved" error message are removed.
  - `scripts/run_scripted_intake.py` sends it too. A new server test runs a whole scripted intake in process and checks the numbers go 1, 2, 3 with one save each.
  - The demo library doesn't store requests. I regenerated all four languages to check: apart from timestamps they come out identical, so the committed files stand.
  - Tests: four server tests (a repeat saved once; a future number refused; a repeat of the last answer after the visit ended; no number works as before), two app unit tests (the retry and the request JSON), and the live screenshot tour against the real server code.
- **Limits per value.** Each typed value is at most 500 characters, and a save has at most 60 values. The longest value in the demo libraries is 37 characters. The app cuts typed text at 500 too, so a health worker never hits the server's limit. Over-long values get a 422 that doesn't echo them back.
- **Swift 6 language mode.** Every target (app, unit tests, UI tests) is now in Swift 6.
  - The app already built clean in strict mode; the test targets hadn't been tried.
  - The unit tests had 4 errors: `async let` in two double-tap tests captured the test case. They now capture the view model.
  - The UI tests had 261 warnings, because XCUITest's API is main-actor only. The shared base class is now `@MainActor`, and the tour's setup moved to the async `setUp`.
  - While doing that I found that the tour's `continueAfterFailure = true` never took effect, because XCTest calls the base class's `setUp()` after it. I kept the behaviour it has always had (stop at the first failure) and removed the misleading line.
  - A clean build of all three targets has no warnings and no errors.
- **The httpx warning.** The test client now uses `httpx2` 2.18.0, which Starlette recommends (maintained under pydantic by httpx's author). The suite runs with warnings treated as errors.
- **Unpinned packages.** New `server/constraints.txt`, applied by `requirements.txt`, pins the API layer's 16 indirect dependencies, the kind of drift behind the opentelemetry break.
  - Three of them need Python 3.11+, so they're pinned only there; on 3.10 pip picks versions for them.
  - Checked: a fresh 3.12 venv installs it and passes every test. pip's resolver finds a Linux install for Python 3.10, 3.11 and 3.12.
  - numpy and the GPU stack (unsloth, torch, transformers) stay unpinned. torch shares numpy, and pinning the GPU stack needs `pip freeze` from a working pod, which I can't run.
- **ruff and mypy.** Added as dev dependencies (ruff 0.17.6, mypy 2.4.1), with `ruff.toml` and `mypy.ini` at the repo root. Both report nothing over `server/` and `scripts/`: ruff checks 25 files and mypy 25.
  - mypy found three errors, not two: two in `ayu_engine.py` and one in `ayu_datagen.py`. All three were type annotations that didn't match the defaults (`Optional[dict]`; the phrase banks are tuples of any length). Only annotations changed, so no code behaves differently.
  - The v2 identity test passes, so prompts and training rows are unchanged. `training/` and the notebooks' `%%writefile` cells are updated to match (8 lines in each notebook, nothing else).
  - ruff is scoped to `server/` and `scripts/`. The training notebooks have 9 findings, and I left them alone, since the rules say not to touch the notebooks beyond syncing. I checked the two that could be bugs, and neither is. `model` and `demo` are only used behind `if "model" in globals()`, a deliberate re-run guard. The lambda flagged for capturing a loop variable runs in the same loop pass. The other seven are unused imports and style.
- **Demo cases (not changed).** The synthetic infant "says" adult-sounding lines like "I also get headaches". The complaints it leads to (difficulty breathing, abdominal pain, neck pain) all fit an infant, and the server already drops suggestions that don't fit the patient. The lines come from the training-data generator, which `test_v2_identity.py` pins, so changing them would break invariant 1.

## Tests

| Suite | Count | Time | Command |
|---|---|---|---|
| Server, default | 52 passed, 4 skipped (the slow ones) | about 15 s | `cd server && python -m pytest -q` |
| Server, slow (every complaint × every language to the handoff) | 4 | 3 to 9 min (3 min 10 s and 8 min 38 s) | `cd server && python -m pytest -q --slow tests/test_all_complaints.py` |
| iOS unit (`AyuIntakeTests`) | 65 | about 10 s, plus the build | `xcodebuild test -project ios/AyuIntake.xcodeproj -scheme AyuIntake -destination 'platform=iOS Simulator,name=iPhone 17' -only-testing:AyuIntakeTests` |
| iOS UI (`AyuIntakeUITests`) | 12, plus 5 screenshot-tour tests that skip unless the script runs them | about 35 to 40 min on a quiet Mac | same, with `-only-testing:AyuIntakeUITests` |

**UI test runs on this Mac.** All 12 UI tests pass on the final code, but not all in one run. In the last full run, 10 passed and 2 failed with "Timed out while synthesizing event": the simulator couldn't deliver a tap in time. During that run the load average went above 400. Simulator background services (wallpaper, widgets, Apple Intelligence) and the Mac's own photo analysis were busy, and the run took 70 minutes. The same two tests passed when rerun with the load back to about 7 (the four-language test in 26 min, the largest-text test in 91 s). An earlier full run under similar load took 4.7 hours. If the UI tests fail with timeouts, shut down other simulators (`xcrun simctl shutdown all`) and check the load before deciding it's the app.

**UI test runs after your decisions (Swift 6, the question number, the Settings key change).**
- **Full suite in Swift 6:** 11 of 12 passed with the Mac quiet. The one failure was the Settings test, and it was the real Passwords bug described above (the prompt covered Settings). After the fix:
  - The Settings test, run against the old secure field, fails with "iOS offered to save the API key to Passwords", so the check works.
  - Against the fix it passed 4 of 5 real runs. The other run failed because the demo switch stayed off after three taps on the second open of Settings. The screen recording of that run was pruned before I could look at it, so the cause isn't known. Two later runs passed. I'd treat it as a flaky test, not an app bug, but I haven't proven that.
  - The other three setup and settings tests passed.
- **Live tour against the real server code:** both tests passed in Swift 6 with the question number in every save. That covers the microphone-denied screen and the slow-network and error states (401, 422, 503, 524, 500, no connection).
- **Simulator failures that ran no test:** "Timed out waiting for AX loaded notification" three times, and one test-runner crash before any test ran. I reran each one.

**Fixes to the tests themselves.** The UI tests found real app bugs (the hidden navigation bar, the Passwords prompt), and some test bugs too:
- **The scroll helper.** `reveal()` in `UITestSupport.swift` used to swipe until a row was inside the window. At the largest text sizes, one swipe flung the setup form past the complaint row, from under the Start intake bar to above the banner, so later swipes never found it. It now uses short, slow drags, counts a row behind the banner or the Start bar as hidden, and scrolls back if it overshoots.
- **The Settings switch.** A tap on the demo switch while the sheet was still sliding in could be lost, so the test now taps until the switch shows the new value.
- **A unit test with no fixed order.** One unit test (the double-tap on Start) depended on the order of `async let`, which isn't guaranteed. It now starts one call and waits until the app is busy before the second.

Prefix the `xcodebuild` commands with `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` on this Mac, because `xcode-select` points at the Command Line Tools.

**What the tests cover:**
- **Server.**
  - The v2 prompt hashes (unchanged).
  - The full API with a stand-in model, Spanish, and complaints added mid-visit.
  - Upload limits, replies and logs that don't repeat patient words, session expiry and the session cap.
  - The shared modules identical in `server/`, `training/` and the notebooks' `%%writefile` cells. I checked that this test fails on drift.
  - The slow test runs all 96 complaints in all four languages to the handoff.
- **iOS unit.**
  - The demo libraries decode with a start turn and handoff for every case, and every case replays to the end.
  - LocalizedText fallback, Complaint fit and limit text, AgeText.
  - SetupLink, including malicious and garbled links.
  - DemoService replay, adding complaints, cancellation and the early-end handoff.
  - The view model with a fake service: toggling, canSave, how actions map to statuses, double taps, suggestion filtering, retry, 401/422/503/524, a failed handoff, cancelling an HPI.
  - Recorder file cleanup and the stand-in WAV.
- **iOS UI.**
  - Knee pain in English, Hindi, Marathi and Spanish, adding Back pain from the suggestion card.
  - Excessive crying (infant), Missed period, Cough, and Painful urination (a skipped question shown as skipped).
  - The patient declining AI, ending a visit early, and the largest accessibility text size.
  - The picker search (English and Hindi names), the Settings demo toggle and the connection error, and first launch.
  - The banner is checked on each screen along the way.

## Builds
- Swift 6 (the project's mode since commit 37b402c), clean build of the app and both test targets: `** TEST BUILD SUCCEEDED **`, no warnings and no errors.
- **Swift 6 check.** I built with `SWIFT_VERSION=6 SWIFT_STRICT_CONCURRENCY=complete`, without changing the project. The first try found:
  - a mutable static cache in `DemoService`
  - seven "sending a non-Sendable `IntakeService`" errors
  - one main-actor default argument

  These are fixed on main: a lock-guarded cache, a `@MainActor` service protocol, and an optional initializer parameter. After that the app built clean, and you chose to switch the project to Swift 6.
- The only remaining build line is Xcode's own "Metadata extraction skipped" note for AppIntents, which isn't from this app's code.

## Screenshots
`docs/screenshots/before/` and `docs/screenshots/after/`, as JPEGs named `NAME--DEVICE-APPEARANCE-TEXTSIZE.jpg`. Take them again with `scripts/ios_screenshots.sh`.

Each folder has 190 shots:
- **iPhone 17, light and dark, default text size.** The full tour: setup, picker, consent, every interview state, suggestions, End visit, handoff, Settings, the other three languages, the infant case, no-AI, first launch and the Settings connection error.
- **iPhone 17, light, default text size only.** Mic denied, live mode against `ui_test_server.py`, the slow network and each error (401, 422, 503, 524, 500, no connection).
- **iPhone 17 at accessibility extra large, light and dark.** The same tour, except the last two shots: the bottom of the handoff (17) and Settings (18). At this size the handoff list is long enough that the tour's scroll helper still can't reach Share at the very bottom. That's a test limit; New patient is in the toolbar now. The "before" set is missing the same two shots.
- **iPhone SE (3rd generation) and iPhone 18 Pro Max, light, default text size.** The main walkthrough.

Good pairs to compare, all `iphone-17` unless named:
- `22-interview-hindi--…-light-accessibility-extra-large.jpg`: before, the banner and the bottom buttons filled the screen and no question was visible; after, the question, the suggestion and Save show.
- `05-interview-idle--…-light-accessibility-extra-large.jpg`: before, Doesn't know, Declined and Skip wrapped one letter per line; after, they're in one menu.
- `09-interview-proposal--iphone-se-3rd-generation-light-large.jpg`: before, the value field sat under the bottom bar; after, it shows above it.
- `15-handoff-top--…-dark-accessibility-extra-large.jpg`: New patient in the toolbar, and a visit ended early counts only the questions saved before End visit (4 in this tour).
- `01-setup-demo--iphone-se-3rd-generation-light-large.jpg`: Start intake at the bottom.
- `11-interview-suggestion-scrolled--…-dark-large.jpg`: the darker accent.

## What I couldn't verify, and what to try on a real iPhone
- **The GPU path.** The Unsloth GPU model has not run on a RunPod pod. It uses the same loading code as notebook 3.
- **Real voices.** Accuracy with real voices: every test here uses synthetic answers and a stand-in model or saved cases.
- **On a physical iPhone,** please check:
  1. Record an answer with the built-in microphone, then with AirPods connected. The app should still record from the iPhone.
  2. Start recording, then take a phone call or say "Hey Siri". The recording should stop with a message, and the mic should work again afterwards.
  3. Start recording and press the side button or go to the home screen. Same as 2.
  4. Unplug wired headphones or disconnect AirPods mid-recording. Same.
  5. Deny the microphone, tap the mic, and use **Open Settings**.
  6. Set **Settings > Accessibility > Display & Text Size > Larger Text** to the largest size and run a short intake.
  7. Turn on VoiceOver and run one question: the question should be announced as a heading, and the mic, Save and the other answers announced with their names.
  8. Use a slow connection (Settings > Developer > Network Link Conditioner, "3G") against the pod and check the "Understanding the answer…" state and the Try again path.
- **Translations.** The Hindi, Marathi and Spanish text is unreviewed machine or generator output, the same as before.

## Decisions
All seven decisions from the first version of this report are settled; see "Your decisions, done" above. Six are done. The seventh, the demo infant wording, is left as is because changing it would break the v2 prompt hashes.

## Final run
Run on 5 Dec 2026 against commit 37b402c (the code in this report; REPORT.md is the only later change), with a clean derived-data folder for the iOS build:

```
== server            (cd server && python -m pytest -q -W error)
52 passed, 4 skipped in 4.02s
== v2 identity       (python -m pytest -q tests/test_v2_identity.py)
12 passed in 0.74s
== shared modules    (python -m pytest -q tests/test_shared_modules.py)
13 passed in 0.02s
== ruff              (ruff check, repo root)
All checks passed!
== mypy              (mypy, repo root)
Success: no issues found in 25 source files
== iOS clean build-for-testing, Swift 6 (app, unit tests, UI tests)
diagnostics: 0
** TEST BUILD SUCCEEDED **
== iOS unit          (xcodebuild test-without-building ... -only-testing:AyuIntakeTests)
Executed 65 tests, with 0 failures (0 unexpected) in 34.475 (35.619) seconds
** TEST EXECUTE SUCCEEDED **
```

The 4 skipped server tests are the slow ones. Their last run passed, with warnings as errors, on this code's shared modules: 55 passed in 3 min 10 s. "diagnostics: 0" counts every compiler warning and error in the app and both test targets. The UI tests aren't in this final run because they take 35 to 40 minutes; their results on this code are under Tests above.
