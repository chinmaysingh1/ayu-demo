import XCTest

final class SetupAndSettingsUITests: AyuUITestCase {

    func testComplaintPickerSearch() {
        launch()
        waitFor(el("mainComplaint")).tap()
        let field = waitFor(app.searchFields.firstMatch)
        assertBanner()
        field.tap()
        field.typeText("pain")
        waitFor(app.buttons["complaint.Knee pain"])
        XCTAssertTrue(app.buttons["complaint.Back pain"].exists)
        XCTAssertFalse(app.buttons["complaint.Cough"].exists)
        field.typeText("zzz")
        waitFor(handoffText("No complaint matches"))
        // clear and search in another way: by word inside the name
        // the field's clear button (iOS 27 calls the search bar's other button "close", not "Cancel")
        field.buttons["Clear text"].firstMatch.tap()
        field.tap()
        field.typeText("swallow")
        waitFor(app.buttons["complaint.Difficulty swallowing"])
        XCTAssertTrue(app.buttons["complaint.Painful swallowing"].exists)
        app.buttons["complaint.Painful swallowing"].tap()
        reveal(el("startIntake"))
        XCTAssertTrue(handoffText("Painful swallowing").exists)
    }

    func testPickerSearchesTheLocalNameToo() {
        launch()
        chooseLanguage("hi")
        waitFor(el("mainComplaint")).tap()
        let field = waitFor(app.searchFields.firstMatch)
        field.tap()
        field.typeText("खांसी")          // Cough in Hindi
        waitFor(app.buttons["complaint.Cough"])
    }

    /// Demo mode toggled in Settings, and a clear message when the server can't be reached.
    func testSettingsDemoToggleAndConnectionError() {
        launch()
        assertBanner(demo: true)
        openSettings()
        let toggle = waitFor(app.switches["demoModeToggle"])
        assertBanner(demo: true)
        XCTAssertEqual(toggle.value as? String, "1")
        setDemoMode(false)

        let url = el("serverURLField")
        url.tap()
        url.typeText("http://127.0.0.1:9")      // nothing listens on the discard port
        let key = el("apiKeyField")
        key.tap()
        key.typeText("test-key")
        el("testConnection").tap()
        let result = waitFor(el("testResult"), 20)
        XCTAssertTrue(result.label.contains("Can't reach the server"), result.label)

        closeSettings()
        // The API key must stay in the app's Keychain. iOS offers to save a filled-in password field
        // to Passwords when its screen closes, so this is the moment to check.
        assertNoSavePasswordPrompt()
        // demo off, server unreachable: the setup screen says so and offers a retry
        waitFor(handoffText("Can't reach the server"), 20)
        XCTAssertFalse(el("prototypeBanner").label.contains("DEMO MODE"))
        assertBanner(demo: false)

        openSettings()
        // a saved key shows as Saved, with no key field on screen
        waitFor(el("apiKeySaved"))
        XCTAssertFalse(el("apiKeyField").exists)
        setDemoMode(true)
        closeSettings()
        reveal(el("startIntake"))
        XCTAssertTrue(waitEnabled(el("startIntake"), 10))
        assertBanner(demo: true)
    }

    /// The prompt can come from the app or from the system, so both are checked.
    private func assertNoSavePasswordPrompt(file: StaticString = #filePath, line: UInt = #line) {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let deadline = Date().addingTimeInterval(4)
        while Date() < deadline {
            for root in [app!, springboard] where root.staticTexts["Save Password?"].exists {
                XCTFail("iOS offered to save the API key to Passwords", file: file, line: line)
                return
            }
            Thread.sleep(forTimeInterval: 0.25)
        }
    }

    /// Flips the demo switch and waits until it reads the new value. A tap while the sheet is still
    /// sliding in can be lost, so it tries a few times.
    private func setDemoMode(_ on: Bool) {
        let toggle = waitFor(app.switches["demoModeToggle"])
        let want = on ? "1" : "0"
        let p = NSPredicate(format: "value == %@", want)
        for _ in 0..<3 where toggle.value as? String != want {
            toggle.switches.firstMatch.tap()
            _ = XCTWaiter().wait(for: [XCTNSPredicateExpectation(predicate: p, object: toggle)], timeout: 2)
        }
        XCTAssertEqual(toggle.value as? String, want)
    }

    /// A tap while the previous sheet is still animating away can be lost, so it tries once more.
    private func openSettings() {
        for _ in 0..<2 {
            waitFor(el("settingsButton")).tap()
            if el("settingsDone").waitForExistence(timeout: 3) { return }
        }
    }

    /// Taps Done and waits for the sheet to go. The first tap can be lost (to the keyboard, or while
    /// the switch is animating), so it tries once more.
    private func closeSettings() {
        // checks the Done button, not the switch: the form drops rows scrolled out of view
        for _ in 0..<2 where el("settingsDone").exists {
            el("settingsDone").tap()
            if waitUntilGone(el("settingsDone"), 3) { return }
        }
        XCTAssertFalse(el("settingsDone").exists, "the Settings sheet did not close")
    }

    /// First launch: no server, no key, demo mode off.
    func testFirstLaunchWithNoSettings() {
        launch(["-reset-settings", "-disable-animations"])
        waitFor(handoffText("Add the server URL and API key in Settings"))
        XCTAssertFalse(el("startIntake").isEnabled)
        assertBanner(demo: false)
    }
}
