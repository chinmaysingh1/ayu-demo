import XCTest

/// Shared driving code. The app runs in demo mode with a stand-in microphone (Debug-only launch
/// arguments), so no server or real microphone is needed.
class AyuUITestCase: XCTestCase {
    var app: XCUIApplication!

    /// Debug-only switches the app reads at launch (LaunchOptions.swift).
    static let demoArgs = ["-reset-settings", "-demo-mode", "-fake-microphone", "-fast-demo", "-disable-animations"]

    override func setUp() {
        continueAfterFailure = false
    }

    func launch(_ args: [String] = AyuUITestCase.demoArgs) {
        app = XCUIApplication()
        app.launchArguments = args
        app.launch()
    }

    func el(_ id: String) -> XCUIElement {
        app.descendants(matching: .any).matching(identifier: id).firstMatch
    }

    @discardableResult
    func waitFor(_ e: XCUIElement, _ timeout: TimeInterval = 10, file: StaticString = #filePath, line: UInt = #line) -> XCUIElement {
        XCTAssertTrue(e.waitForExistence(timeout: timeout), "missing: \(e)", file: file, line: line)
        return e
    }

    func waitUntilGone(_ e: XCUIElement, _ timeout: TimeInterval = 10) -> Bool {
        let p = NSPredicate(format: "exists == false")
        return XCTWaiter().wait(for: [XCTNSPredicateExpectation(predicate: p, object: e)], timeout: timeout) == .completed
    }

    func waitEnabled(_ e: XCUIElement, _ timeout: TimeInterval = 5) -> Bool {
        let p = NSPredicate(format: "isEnabled == true")
        return XCTWaiter().wait(for: [XCTNSPredicateExpectation(predicate: p, object: e)], timeout: timeout) == .completed
    }

    /// The prototype banner (and the demo badge) must be on every screen.
    func assertBanner(demo: Bool = true, file: StaticString = #filePath, line: UInt = #line) {
        let banner = el("prototypeBanner")
        XCTAssertTrue(banner.waitForExistence(timeout: 5), "no prototype banner", file: file, line: line)
        XCTAssertTrue(banner.label.contains("not for clinical use"), banner.label, file: file, line: line)
        if demo {
            XCTAssertTrue(banner.label.contains("DEMO MODE"), "no demo badge: \(banner.label)", file: file, line: line)
        }
    }

    // MARK: Setup

    static let languageNames = ["en": "English", "hi": "हिन्दी", "mr": "मराठी", "es": "Español"]

    func chooseLanguage(_ code: String) {
        let name = Self.languageNames[code]!
        let b = app.buttons[name].firstMatch
        waitFor(b)
        b.tap()
    }

    func chooseComplaint(_ name: String, search: String? = nil) {
        waitFor(el("mainComplaint")).tap()
        let field = app.searchFields.firstMatch
        waitFor(field).tap()
        field.typeText(search ?? name)
        let row = app.buttons["complaint.\(name)"]
        waitFor(row).tap()
        waitFor(el("startIntake"))
    }

    func startIntake(withAI: Bool = true) {
        let start = waitFor(el("startIntake"))
        XCTAssertTrue(waitEnabled(start), "Start intake stays disabled")
        start.tap()
        assertBanner()
        waitFor(el(withAI ? "consentAgree" : "consentDecline")).tap()
        waitFor(el("question.1"), 15)
    }

    // MARK: Interview

    /// Records with the stand-in microphone and waits for the replayed proposal.
    func recordAnswer() {
        let mic = waitFor(el("micButton"))
        mic.tap()
        Thread.sleep(forTimeInterval: 0.9)          // the app ignores recordings under 0.6 s
        mic.tap()
        waitFor(el("proposalCard"))
    }

    /// Saves the question on screen the way a health worker would: the model's "doesn't know" or
    /// "declined" if it heard one, the suggested chips if they fill the answer, otherwise Skip.
    /// Returns true if a Skip was used.
    @discardableResult
    func saveCurrentQuestion() -> Bool {
        let saveAs = el("proposal.saveAs")
        if saveAs.exists {
            saveAs.tap()
            return false
        }
        let save = el("saveAnswer")
        if save.isEnabled {
            save.tap()
            return false
        }
        el("action.skip").tap()
        return true
    }

    struct IntakeResult {
        var questions = 0
        var skips = 0
        var added: [String] = []
    }

    /// Runs the interview to the handoff. `add` names suggestions to accept from the
    /// "Patient also mentioned" card when it appears.
    @discardableResult
    func runInterview(add: Set<String> = [], withAI: Bool = true, maxQuestions: Int = 80) -> IntakeResult {
        var result = IntakeResult()
        var n = 1
        while n <= maxQuestions {
            if el("newPatient").exists { break }
            let q = el("question.\(n)")
            if !q.waitForExistence(timeout: 10) {
                if el("newPatient").waitForExistence(timeout: 5) { break }
                XCTFail("question \(n) never appeared")
                return result
            }
            if n == 1 || n % 10 == 0 { assertBanner() }
            if withAI {
                recordAnswer()
                for name in add where el("suggestion.add.\(name)").exists {
                    el("suggestion.add.\(name)").tap()
                    XCTAssertTrue(waitUntilGone(el("suggestion.add.\(name)")), "the added suggestion stays on screen")
                    result.added.append(name)
                }
            } else {
                XCTAssertFalse(el("micButton").exists, "the mic must be hidden when the patient said no to AI")
            }
            if saveCurrentQuestion() { result.skips += 1 }
            result.questions += 1
            n += 1
            _ = el("question.\(n)").waitForExistence(timeout: 5) || el("newPatient").waitForExistence(timeout: 5)
        }
        waitFor(el("newPatient"), 15)
        return result
    }

    func handoffText(_ s: String) -> XCUIElement {
        app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", s)).firstMatch
    }
}
