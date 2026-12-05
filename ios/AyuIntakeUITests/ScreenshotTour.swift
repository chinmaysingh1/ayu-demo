import XCTest

/// Walks every screen and state for screenshots. Skipped unless scripts/ios_screenshots.sh runs it.
///
/// For each state the test writes "<name>.req" into the request folder and waits; the script
/// takes the picture with `xcrun simctl io booted screenshot` and deletes the request.
/// Live-mode states need scripts/ui_test_server.py running (the script starts it).
final class ScreenshotTour: AyuUITestCase {
    private var dir: String!
    private var env: [String: String] { ProcessInfo.processInfo.environment }

    // The async setUp runs on the main actor, like the tests. (The base class's setUp then sets
    // continueAfterFailure = false, so a tour stops at its first failure.)
    override func setUp() async throws {
        try await super.setUp()
        guard let d = env["AYU_SHOT_DIR"] else { throw XCTSkip("screenshots only: run scripts/ios_screenshots.sh") }
        dir = d
    }

    private func shot(_ name: String) {
        Thread.sleep(forTimeInterval: 0.6)           // let the screen settle
        let req = URL(fileURLWithPath: dir).appendingPathComponent("\(name).req")
        FileManager.default.createFile(atPath: req.path, contents: Data())
        let deadline = Date().addingTimeInterval(20)
        while FileManager.default.fileExists(atPath: req.path), Date() < deadline {
            Thread.sleep(forTimeInterval: 0.2)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: req.path), "screenshot \(name) was not taken")
    }

    private var tourArgs: [String] { ["-reset-settings", "-demo-mode", "-fake-microphone", "-disable-animations"] }

    private func record(_ name: String? = nil) {
        let mic = waitFor(el("micButton"))
        mic.tap()
        Thread.sleep(forTimeInterval: 1.0)
        mic.tap()
        waitFor(el("proposalCard"))
        if let name { shot(name) }
    }

    private func next(_ n: Int) {
        saveCurrentQuestion()
        _ = el("question.\(n + 1)").waitForExistence(timeout: 10)
    }

    func test1_DemoWalkthrough() {
        launch(tourArgs)
        waitFor(el("mainComplaint"))
        shot("01-setup-demo")
        reveal(el("mainComplaint")).tap()
        let field = waitFor(app.searchFields.firstMatch)
        shot("02-picker")
        field.tap()
        field.typeText("pain")
        shot("03-picker-search")
        // narrow the list so the row is not under the floating search bar
        field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 4) + "Knee\n")
        waitFor(app.buttons["complaint.Knee pain"]).tap()
        reveal(el("startIntake")).tap()
        waitFor(el("consentAgree"))
        shot("04-consent")
        el("consentAgree").tap()
        waitFor(el("question.1"))
        shot("05-interview-idle")
        if el("valueField.1").exists {
            el("valueField.1").tap()
            shot("06-interview-keyboard")
            // the keyboard's Done button; at the largest text sizes the bar can hide it, so swipe instead
            let done = app.buttons["Done"].firstMatch
            if done.waitForExistence(timeout: 2) && done.isHittable { done.tap() } else { app.swipeDown() }
        }
        let mic = el("micButton")
        mic.tap()
        Thread.sleep(forTimeInterval: 1.5)
        shot("07-interview-recording")
        mic.tap()
        shot("08-interview-understanding")
        waitFor(el("proposalCard"))
        shot("09-interview-proposal")
        // the English Knee pain case mentions back pain at question 4
        for n in 1...3 {
            if n > 1 { record() }
            next(n)
        }
        record("10-interview-suggestion")
        app.swipeUp()
        shot("11-interview-suggestion-scrolled")
        if el("suggestion.add.Back pain").exists { el("suggestion.add.Back pain").tap() }
        shot("12-interview-after-adding")
        if el("addComplaint").isEnabled {
            el("addComplaint").tap()
            shot("12b-add-complaint-sheet")
            app.buttons["Cancel"].firstMatch.tap()
        }
        next(4)
        record()
        next(5)
        record("13-interview-question-6")
        el("endVisit").tap()
        shot("14-end-visit-dialog")
        confirmEndVisit()
        waitForHandoff()
        shot("15-handoff-top")
        app.swipeUp()
        shot("16-handoff-middle")
        reveal(el("shareNote"))
        shot("17-handoff-bottom")
        el("newPatient").tap()
        waitFor(el("settingsButton")).tap()
        waitFor(app.switches["demoModeToggle"])
        shot("18-settings")
    }

    func test2_Languages() {
        for (lang, name) in [("hi", "hindi"), ("mr", "marathi"), ("es", "spanish")] {
            launch(tourArgs)
            chooseLanguage(lang)
            waitFor(el("mainComplaint"))
            Thread.sleep(forTimeInterval: 0.5)
            shot("20-setup-\(name)")
            reveal(el("startIntake")).tap()
            waitFor(el("consentAgree"))
            shot("21-consent-\(name)")
            el("consentAgree").tap()
            waitFor(el("question.1"))
            shot("22-interview-\(name)")
            record("23-interview-\(name)-proposal")
            app.swipeUp()
            shot("24-interview-\(name)-scrolled")
            app.terminate()
        }
    }

    func test3_DeclinedAIAndFirstLaunch() {
        launch(tourArgs)
        chooseComplaint("Excessive crying", search: "crying")
        shot("30-setup-infant")
        reveal(el("startIntake")).tap()
        waitFor(el("consentDecline")).tap()
        waitFor(el("question.1"))
        shot("31-interview-no-ai")
        app.terminate()

        launch(["-reset-settings", "-disable-animations"])
        waitFor(handoffText("Add the server URL"))
        shot("32-setup-first-launch")
        el("settingsButton").tap()
        let url = waitFor(el("serverURLField"))
        url.tap()
        url.typeText("http://127.0.0.1:9")
        el("apiKeyField").tap()
        el("apiKeyField").typeText("wrong-key")
        el("testConnection").tap()
        waitFor(el("testResult"), 20)
        shot("33-settings-connection-error")
    }

    /// Run by the script after revoking the microphone permission.
    func test4_MicrophoneDenied() throws {
        try XCTSkipUnless(env["AYU_MIC_DENIED"] == "1")
        launch(["-reset-settings", "-demo-mode", "-disable-animations"])
        chooseComplaint("Cough")
        reveal(el("startIntake")).tap()
        waitFor(el("consentAgree")).tap()
        waitFor(el("question.1"))
        el("micButton").tap()
        waitFor(app.alerts.firstMatch)
        shot("34-mic-denied")
    }

    /// Live-mode states against scripts/ui_test_server.py, with faults written to its fault file.
    func test5_LiveErrors() throws {
        guard let url = env["AYU_LIVE_URL"], let key = env["AYU_LIVE_KEY"], let faults = env["AYU_FAULT_FILE"] else {
            throw XCTSkip("needs scripts/ui_test_server.py (scripts/ios_screenshots.sh starts it)")
        }
        func fault(_ s: String) { try? s.write(toFile: faults, atomically: true, encoding: .utf8) }
        fault("")
        launch(["-reset-settings", "-server", url, "-key", key, "-fake-microphone", "-disable-animations"])
        waitFor(handoffText("Connected"), 20)
        shot("40-setup-live-connected")
        chooseComplaint("Knee pain", search: "Knee")
        reveal(el("startIntake")).tap()
        waitFor(el("consentAgree")).tap()
        waitFor(el("question.1"), 20)
        record("41-interview-live-proposal")

        fault("answer slow 8")
        let mic = el("micButton")
        mic.tap()
        Thread.sleep(forTimeInterval: 1.0)
        mic.tap()
        Thread.sleep(forTimeInterval: 2.5)
        shot("42-interview-slow-network")
        waitFor(el("proposalCard"), 20)
        XCTAssertTrue(waitEnabled(mic, 20))       // the slow answer has arrived

        for (code, name) in [("503", "43-interview-error-503"), ("401", "44-interview-error-401"),
                             ("524", "45-interview-error-524")] {
            fault("answer \(code)")
            XCTAssertTrue(waitEnabled(mic, 20))
            mic.tap()
            Thread.sleep(forTimeInterval: 1.0)
            mic.tap()
            waitFor(el("errorBanner"), 20)
            shot(name)
        }
        fault("answer 500")
        XCTAssertTrue(waitEnabled(mic, 20))
        mic.tap()
        Thread.sleep(forTimeInterval: 1.0)
        mic.tap()
        waitFor(el("errorBanner"), 30)
        shot("46-interview-error-500")
        fault("")
        if el("retryButton").exists {
            el("retryButton").tap()
            waitFor(el("proposalCard"), 20)
            shot("47-interview-after-retry")
        }
        fault("confirm 422")
        if !el("saveAnswer").isEnabled, let f = Optional(el("valueField.1")), f.exists {
            f.tap()
            f.typeText("3 days")
        }
        if el("saveAnswer").isEnabled {
            el("saveAnswer").tap()
            waitFor(el("errorBanner"), 20)
            shot("48-interview-error-422")
        }
        fault("")
        app.terminate()

        launch(["-reset-settings", "-server", "http://127.0.0.1:9", "-key", key, "-disable-animations"])
        waitFor(handoffText("Can't reach the server"), 30)
        shot("49-setup-no-connection")
    }
}
