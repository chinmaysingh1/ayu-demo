import XCTest

/// Whole intakes in demo mode, from the setup screen to the handoff.
final class IntakeFlowUITests: AyuUITestCase {

    /// The showcase: Knee pain, where the patient mentions back pain and the health worker adds it
    /// from the suggestion card. Run in every language.
    func testKneePainAddsBackPainInEveryLanguage() {
        for lang in ["en", "hi", "mr", "es"] {
            launch()
            chooseLanguage(lang)
            chooseComplaint("Knee pain", search: "Knee")
            startIntake()
            let r = runInterview(add: ["Back pain"])
            XCTAssertEqual(r.added, ["Back pain"], lang)
            XCTAssertGreaterThan(r.questions, 20, lang)
            assertBanner()
            XCTAssertTrue(handoffText("Knee pain, Back pain").exists, "\(lang): handoff should list both complaints")
            app.terminate()
        }
    }

    func testExcessiveCryingForAnInfant() {
        launch()
        chooseComplaint("Excessive crying", search: "crying")
        XCTAssertTrue(app.staticTexts["Under 1 year"].exists || app.staticTexts["1"].exists)
        startIntake()
        runInterview()
        XCTAssertTrue(handoffText("Excessive crying").exists)
    }

    func testMissedPeriodForAWoman() {
        launch()
        chooseComplaint("Missed period", search: "period")
        startIntake()
        runInterview()
        XCTAssertTrue(handoffText("female").exists)
        XCTAssertTrue(handoffText("Missed period").exists)
    }

    func testCough() {
        launch()
        chooseComplaint("Cough")
        startIntake()
        let r = runInterview()
        XCTAssertGreaterThan(r.questions, 5)
        el("newPatient").tap()
        waitFor(el("startIntake"))                    // back on the setup screen
    }

    /// Painful urination's saved case has a question the patient answered unclearly: the health
    /// worker skips it, and the handoff shows it as skipped (not as "no").
    func testACaseWithASkippedQuestion() {
        launch()
        chooseComplaint("Painful urination", search: "urination")
        startIntake()
        let r = runInterview()
        XCTAssertGreaterThanOrEqual(r.skips, 1)
        let skipped = app.staticTexts["Skipped"].firstMatch
        for _ in 0..<12 where !skipped.exists { app.swipeUp() }
        XCTAssertTrue(skipped.exists, "the handoff should list a skipped question")
    }

    /// The patient says no to AI: no microphone, the health worker taps the answers.
    func testPatientDeclinesAI() {
        launch()
        chooseComplaint("Cough")
        startIntake(withAI: false)
        XCTAssertFalse(el("micButton").exists)
        XCTAssertTrue(handoffText("Patient said no to AI").exists)
        // Cough's first question asks for a duration
        let field = waitFor(el("valueField.1"))
        XCTAssertFalse(el("saveAnswer").isEnabled)
        field.tap()
        field.typeText("3 days")
        XCTAssertTrue(waitEnabled(el("saveAnswer")))
        el("saveAnswer").tap()
        waitFor(el("question.2"))
        XCTAssertFalse(el("micButton").exists)
        el("action.skip").tap()
        waitFor(el("question.3"))
        el("endVisit").tap()
        app.buttons["End visit"].firstMatch.tap()
        waitFor(el("newPatient"))
    }

    func testEndingAVisitEarly() {
        launch()
        chooseComplaint("Knee pain", search: "Knee")
        startIntake()
        recordAnswer()
        saveCurrentQuestion()
        waitFor(el("question.2"))
        el("endVisit").tap()
        let confirm = app.buttons["End visit"].firstMatch
        waitFor(confirm)
        // the dialog explains what happens to the rest
        XCTAssertTrue(handoffText("not asked").exists)
        confirm.tap()
        waitFor(el("newPatient"))
        assertBanner()
        XCTAssertTrue(handoffText("The visit ended early").exists)
    }
}
