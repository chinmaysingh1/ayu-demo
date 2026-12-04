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
        app.buttons["Cancel"].firstMatch.tap()
        field.tap()
        field.typeText("swallow")
        waitFor(app.buttons["complaint.Difficulty swallowing"])
        XCTAssertTrue(app.buttons["complaint.Painful swallowing"].exists)
        app.buttons["complaint.Painful swallowing"].tap()
        waitFor(el("startIntake"))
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
        waitFor(el("settingsButton")).tap()
        let toggle = waitFor(app.switches["demoModeToggle"])
        assertBanner(demo: true)
        XCTAssertEqual(toggle.value as? String, "1")
        toggle.switches.firstMatch.tap()
        XCTAssertEqual(toggle.value as? String, "0")

        let url = el("serverURLField")
        url.tap()
        url.typeText("http://127.0.0.1:9")      // nothing listens on the discard port
        let key = el("apiKeyField")
        key.tap()
        key.typeText("test-key")
        el("testConnection").tap()
        let result = waitFor(el("testResult"), 20)
        XCTAssertTrue(result.label.contains("Can't reach the server"), result.label)

        el("settingsDone").tap()
        // demo off, server unreachable: the setup screen says so and offers a retry
        waitFor(handoffText("Can't reach the server"), 20)
        XCTAssertFalse(el("prototypeBanner").label.contains("DEMO MODE"))
        assertBanner(demo: false)

        el("settingsButton").tap()
        waitFor(app.switches["demoModeToggle"]).switches.firstMatch.tap()
        el("settingsDone").tap()
        waitFor(el("startIntake"))
        XCTAssertTrue(waitEnabled(el("startIntake"), 10))
        assertBanner(demo: true)
    }

    /// First launch: no server, no key, demo mode off.
    func testFirstLaunchWithNoSettings() {
        launch(["-reset-settings", "-disable-animations"])
        waitFor(handoffText("Add the server URL and API key in Settings"))
        XCTAssertFalse(el("startIntake").isEnabled)
        assertBanner(demo: false)
    }
}
