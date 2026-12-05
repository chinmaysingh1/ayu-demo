import XCTest

/// Shared driving code. The app runs in demo mode with a stand-in microphone (Debug-only launch
/// arguments), so no server or real microphone is needed.
@MainActor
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

    /// Scrolls up until the element is on screen (long forms at large text sizes and on small phones).
    @discardableResult
    func reveal(_ e: XCUIElement, file: StaticString = #filePath, line: UInt = #line) -> XCUIElement {
        _ = e.waitForExistence(timeout: 3)
        // On screen means inside the window, below the prototype banner and above the pinned Start intake
        // bar (at accessibility text sizes a row can sit right behind either). isHittable is false for a
        // disabled button, so it is not used.
        let window = app.windows.firstMatch
        let banner = el("prototypeBanner")
        let bar = app.buttons["startIntake"]
        func top() -> CGFloat { banner.exists ? banner.frame.maxY : window.frame.minY }
        func bottom() -> CGFloat {
            e.identifier != "startIntake" && bar.exists && bar.frame.minY > 0 ? bar.frame.minY - 16 : window.frame.maxY
        }
        func onScreen() -> Bool {
            e.exists && window.frame.contains(e.frame) && e.frame.minY >= top() && e.frame.maxY <= bottom()
        }
        // Short, slow drags rather than swipes: a swipe flings the list, and at the largest text sizes one
        // fling can carry a row from below the bar to above the banner.
        func drag(up: Bool) {
            let from = window.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: up ? 0.6 : 0.4))
            let to = window.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: up ? 0.4 : 0.6))
            from.press(forDuration: 0.05, thenDragTo: to, withVelocity: .slow, thenHoldForDuration: 0.1)
        }
        for _ in 0..<40 where !onScreen() {
            // went past it: the row is above the banner (or dropped by the lazy list after scrolling by)
            drag(up: !(e.exists && e.frame.minY < top()))
        }
        XCTAssertTrue(onScreen(), "not on screen: \(e)", file: file, line: line)
        return e
    }

    var handoffScreen: XCUIElement { app.navigationBars["Handoff to the doctor"] }

    @discardableResult
    func waitForHandoff(_ timeout: TimeInterval = 20, file: StaticString = #filePath, line: UInt = #line) -> XCUIElement {
        waitFor(handoffScreen, timeout, file: file, line: line)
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
        _ = el("mainComplaint").waitForExistence(timeout: 10)
        let segment = app.buttons[name].firstMatch
        if segment.exists {
            segment.tap()
        } else {
            // at accessibility text sizes the language is a menu
            reveal(el("languagePicker")).tap()
            waitFor(app.buttons[name].firstMatch).tap()
        }
    }

    func chooseComplaint(_ name: String, search: String? = nil) {
        reveal(el("mainComplaint")).tap()
        let field = app.searchFields.firstMatch
        waitFor(field).tap()
        // submitting hides the keyboard, so the row is not under it or the floating search bar
        field.typeText((search ?? name) + "\n")
        let row = app.buttons["complaint.\(name)"]
        waitFor(row).tap()
        waitFor(el("mainComplaint"))
    }

    func startIntake(withAI: Bool = true) {
        let start = reveal(el("startIntake"))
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
            if handoffScreen.exists { break }
            let q = el("question.\(n)")
            if !q.waitForExistence(timeout: 10) {
                if handoffScreen.waitForExistence(timeout: 5) { break }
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
            _ = el("question.\(n)").waitForExistence(timeout: 5) || handoffScreen.waitForExistence(timeout: 5)
        }
        waitForHandoff()
        return result
    }

    /// The "End visit" button inside the confirmation dialog (not the toolbar button that opens it).
    func confirmEndVisit() {
        // Both buttons are labelled "End visit"; the dialog's sits below the toolbar's.
        let toolbar = el("endVisit").frame
        let deadline = Date().addingTimeInterval(10)
        while Date() < deadline {
            let match = app.buttons.matching(NSPredicate(format: "label == 'End visit'")).allElementsBoundByIndex
                .filter { $0.exists && $0.frame.midY > toolbar.maxY + 1 }
                .max { $0.frame.midY < $1.frame.midY }
            if let match {
                match.tap()
                return
            }
            Thread.sleep(forTimeInterval: 0.3)
        }
        XCTFail("the End visit confirmation did not appear")
    }

    func handoffText(_ s: String) -> XCUIElement {
        app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", s)).firstMatch
    }
}
