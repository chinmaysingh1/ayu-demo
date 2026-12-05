import XCTest
@testable import AyuIntake

@MainActor
final class IntakeViewModelTests: XCTestCase {
    private var fake: FakeService!
    private var vm: IntakeViewModel!

    override func setUp() async throws {
        UserDefaults.standard.set(false, forKey: Prefs.readAloud)
        fake = FakeService(turns: [Fx.single, Fx.multi, Fx.duration])
        let svc = fake!
        vm = IntakeViewModel(recorder: AudioRecorder(simulated: true), makeService: { _ in svc })
    }

    private func started(with turns: [TurnDTO]? = nil) async throws {
        if let turns { fake.turns = turns }
        await vm.loadConfig()
        await vm.start(withAI: true)
        XCTAssertEqual(vm.phase, .interview)
        XCTAssertNil(vm.error)
    }

    private func opt(_ num: Int) -> OptionDTO { vm.option(num)! }

    // MARK: Option toggling

    func testSingleChoiceReplacesAndCanBeCleared() async throws {
        try await started(with: [Fx.single])
        vm.toggle(opt(1))
        XCTAssertEqual(vm.selected, [1])
        vm.toggle(opt(2))
        XCTAssertEqual(vm.selected, [2])
        vm.toggle(opt(2))
        XCTAssertEqual(vm.selected, [])
    }

    func testMultiChoiceKeepsExclusiveAndDontKnowOnTheirOwn() async throws {
        try await started(with: [Fx.multi])
        vm.toggle(opt(1))
        vm.toggle(opt(2))
        XCTAssertEqual(vm.selected, [1, 2])
        vm.toggle(opt(3))                     // "None of these" clears the others
        XCTAssertEqual(vm.selected, [3])
        vm.toggle(opt(1))                     // and a symptom clears "None of these"
        XCTAssertEqual(vm.selected, [1])
        vm.toggle(opt(4))                     // "Don't know" stands alone too
        XCTAssertEqual(vm.selected, [4])
        vm.toggle(opt(2))
        vm.toggle(opt(5))
        XCTAssertEqual(vm.selected, [2, 5])
        vm.toggle(opt(2))
        XCTAssertEqual(vm.selected, [5])
    }

    func testAValueQuestionWithOneOptionStaysSelected() async throws {
        try await started(with: [Fx.duration])
        XCTAssertEqual(vm.selected, [1])
        vm.toggle(opt(1))
        XCTAssertEqual(vm.selected, [1])
        XCTAssertEqual(vm.valueOptions.map(\.num), [1])
    }

    // MARK: canSave

    func testCanSaveNeedsAnAnswerAndEveryValue() async throws {
        try await started(with: [Fx.duration, Fx.multi])
        XCTAssertFalse(vm.canSave)                    // duration still empty
        vm.values[1] = "   \n"
        XCTAssertFalse(vm.canSave)                    // whitespace is not a value
        vm.values[1] = "3 days"
        XCTAssertTrue(vm.canSave)
        await vm.confirm(.answer)
        XCTAssertEqual(vm.turn?.number, 2)                 // the multi-choice question
        XCTAssertFalse(vm.canSave)                    // nothing picked
        vm.toggle(opt(5))                             // "Other" needs its text
        XCTAssertFalse(vm.canSave)
        vm.values[5] = "stiffness"
        XCTAssertTrue(vm.canSave)
    }

    func testCannotSaveWhileRecording() async throws {
        try await started(with: [Fx.single])
        vm.toggle(opt(1))
        XCTAssertTrue(vm.canSave)
        await vm.micTapped()
        XCTAssertTrue(vm.recorder.isRecording)
        XCTAssertFalse(vm.canSave)
        vm.recorder.cancel()
        XCTAssertTrue(vm.canSave)
    }

    // MARK: Confirm action mapping

    func testConfirmRequestMapping() async throws {
        try await started(with: [Fx.multi])
        vm.toggle(opt(1))
        vm.toggle(opt(5))
        vm.values[5] = "  stiffness "
        vm.values[2] = "ignored: option 2 is not picked"
        var r = vm.confirmRequest(.answer)
        XCTAssertEqual(r.action, "answer")
        XCTAssertEqual(r.selected, [1, 5])
        XCTAssertEqual(r.values, ["5": "stiffness"])

        vm.toggle(opt(4))                             // the protocol's own "Don't know" option
        r = vm.confirmRequest(.answer)
        XCTAssertEqual(r.action, "unknown")           // is recorded as unknown, not as an answer
        XCTAssertEqual(r.selected, [4])
        XCTAssertEqual(r.values, [:])

        vm.toggle(opt(1))
        r = vm.confirmRequest(.unknown)               // "Doesn't know" button: no answer options sent
        XCTAssertEqual(r.action, "unknown")
        XCTAssertEqual(r.selected, [])

        for action in [ConfirmAction.declined, .skip, .end] {
            r = vm.confirmRequest(action)
            XCTAssertEqual(r.action, action.rawValue)
            XCTAssertEqual(r.selected, [])
            XCTAssertEqual(r.values, [:])
        }
    }

    func testEachActionIsSentAsItself() async throws {
        try await started(with: [Fx.single, Fx.single, Fx.single, Fx.single])
        await vm.confirm(.declined)
        await vm.confirm(.unknown)
        await vm.confirm(.skip)
        vm.toggle(opt(2))
        await vm.confirm(.answer)
        XCTAssertEqual(fake.confirms.map(\.action), ["declined", "unknown", "skip", "answer"])
        XCTAssertEqual(fake.confirms.last?.selected, [2])
        XCTAssertEqual(vm.phase, .handoff)
        XCTAssertEqual(vm.questionsSaved, 4)
    }

    func testSaveWithNothingPickedSendsNothing() async throws {
        try await started(with: [Fx.single])
        await vm.confirm(.answer)
        XCTAssertEqual(fake.confirms.count, 0)
    }

    func testEndingEarlyGoesToTheHandoff() async throws {
        try await started()
        await vm.confirm(.end)
        XCTAssertEqual(fake.confirms.map(\.action), ["end"])
        XCTAssertEqual(vm.phase, .handoff)
        XCTAssertEqual(vm.questionsSaved, 0)
        XCTAssertNotNil(vm.handoff)
    }

    // MARK: Double taps

    func testADoubleTapOnSaveSendsOneConfirm() async throws {
        try await started()
        fake.delay = 0.05
        vm.toggle(opt(1))
        let vm = vm!            // capture the (main-actor) view model, not the test case
        async let first: Void = vm.confirm(.answer)
        async let second: Void = vm.confirm(.answer)
        _ = await (first, second)
        XCTAssertEqual(fake.confirms.count, 1, "the second tap must not save the same answer against the next question")
        XCTAssertEqual(vm.turn?.number, 2)                 // the multi-choice question
    }

    func testADoubleTapOnAddSendsOneRequest() async throws {
        try await started()
        fake.delay = 0.05
        let vm = vm!
        async let first: Void = vm.addComplaints(["Back pain"])
        async let second: Void = vm.addComplaints(["Back pain"])
        _ = await (first, second)
        XCTAssertEqual(fake.adds.count, 1)
    }

    func testADoubleTapOnConsentStartsOneVisit() async throws {
        await vm.loadConfig()
        fake.delay = 0.05
        // the first tap is in flight when the second arrives
        let first = Task { await vm.start(withAI: true) }
        while vm.busy == nil { await Task.yield() }
        await vm.start(withAI: false)
        await first.value
        XCTAssertEqual(fake.starts, 1)
        XCTAssertEqual(vm.phase, .interview)
        XCTAssertTrue(vm.aiConsent, "the first tap wins")
    }

    // MARK: Proposals and suggestions

    func testAProposalPrefillsTheChipsAndSuggestionsAreFiltered() async throws {
        try await started()
        fake.nextProposal = Fx.proposal(selected: [2, 99], suggested: ["Back pain", "Knee pain", "Cough"])
        await recordAnswer()
        XCTAssertEqual(fake.answers, 1)
        XCTAssertEqual(vm.selected, [2])                 // option 99 does not exist on this question
        XCTAssertTrue(vm.isSuggested(2))
        XCTAssertEqual(vm.pendingSuggestions, ["Back pain", "Cough"])   // Knee pain is already in the visit
        vm.dismissSuggestions(["Cough"])
        XCTAssertEqual(vm.pendingSuggestions, ["Back pain"])
        await vm.addComplaints(["Back pain"])
        XCTAssertEqual(vm.visitComplaints, ["Knee pain", "Back pain"])
        XCTAssertEqual(vm.pendingSuggestions, [])
        XCTAssertTrue(vm.notice?.contains("Added Back pain") == true)
        XCTAssertEqual(vm.turn?.number, 1)               // the question on screen stays
    }

    func testAnUnknownProposalPicksOnlyTheDontKnowOption() async throws {
        try await started()
        fake.nextProposal = Fx.proposal("unknown", selected: [1, 3])
        await recordAnswer()
        XCTAssertEqual(vm.selected, [3])
        XCTAssertFalse(vm.isSuggested(3))                // only answered proposals are marked
    }

    func testTooShortARecordingIsNotSent() async throws {
        try await started()
        await vm.micTapped()
        await vm.micTapped()
        XCTAssertEqual(fake.answers, 0)
        XCTAssertTrue(vm.notice?.contains("too short") == true)
    }

    func testNoMicrophoneWhenThePatientDeclinedAI() async throws {
        await vm.loadConfig()
        await vm.start(withAI: false)
        await vm.micTapped()
        XCTAssertFalse(vm.recorder.isRecording)
    }

    private func recordAnswer() async {
        await vm.micTapped()
        XCTAssertTrue(vm.recorder.isRecording)
        try? await Task.sleep(nanoseconds: 700_000_000)
        await vm.micTapped()
        XCTAssertFalse(vm.recorder.isRecording)
    }

    // MARK: Errors and retry

    func testANetworkErrorCanBeRetried() async throws {
        try await started()
        vm.toggle(opt(1))
        fake.confirmErrors = [APIError.network("the request timed out.")]
        await vm.confirm(.answer)
        XCTAssertEqual(vm.error, "Can't reach the server: the request timed out.")
        XCTAssertTrue(vm.canRetry)
        XCTAssertEqual(vm.turn?.number, 1)               // still on the same question
        XCTAssertNil(vm.busy)
        await vm.retry()
        XCTAssertNil(vm.error)
        XCTAssertFalse(vm.canRetry)
        XCTAssertEqual(fake.confirms.count, 1)
        XCTAssertEqual(vm.turn?.number, 2)                 // the multi-choice question
    }

    func testA422CannotBeRetried() async throws {
        try await started()
        vm.toggle(opt(1))
        fake.confirmErrors = [APIError.server(422, "option numbers must be between 1 and 3")]
        await vm.confirm(.answer)
        XCTAssertEqual(vm.error, "option numbers must be between 1 and 3")
        XCTAssertFalse(vm.canRetry)
    }

    func testServerErrorsShowAPlainMessage() async throws {
        try await started()
        for code in [401, 503, 524] {
            fake.answerErrors = [APIError.server(code, "")]
            await recordAnswer()
            XCTAssertEqual(vm.error, APIError.server(code, "").errorDescription)
            XCTAssertTrue(vm.canRetry, "HTTP \(code) can be retried")
        }
    }

    func testAFailedStartStaysOnConsentWithRetry() async throws {
        await vm.loadConfig()
        vm.phase = .consent
        fake.startErrors = [APIError.network("no internet connection.")]
        await vm.start(withAI: true)
        XCTAssertEqual(vm.phase, .consent)
        XCTAssertTrue(vm.canRetry)
        await vm.retry()
        XCTAssertEqual(vm.phase, .interview)
    }

    func testAFailedHandoffClearsTheFinishedQuestion() async throws {
        try await started(with: [Fx.single])
        vm.toggle(opt(1))
        fake.handoffErrors = [APIError.network("no internet connection.")]
        await vm.confirm(.answer)
        XCTAssertNil(vm.turn, "the last question was saved; it must not be savable again")
        XCTAssertFalse(vm.canSave)
        XCTAssertEqual(vm.phase, .interview)
        XCTAssertTrue(vm.canRetry)
        await vm.retry()
        XCTAssertEqual(vm.phase, .handoff)
        XCTAssertEqual(fake.confirms.count, 1)
    }

    /// Try again after the last answer (or End visit) failed must still load the handoff.
    func testRetryingTheLastAnswerLoadsTheHandoff() async throws {
        try await started(with: [Fx.single])
        vm.toggle(opt(1))
        fake.confirmErrors = [APIError.server(503, "")]
        await vm.confirm(.answer)
        XCTAssertTrue(vm.canRetry)
        XCTAssertEqual(vm.phase, .interview)
        await vm.retry()
        XCTAssertEqual(fake.confirms.count, 1)
        XCTAssertEqual(vm.phase, .handoff, "the handoff must load after a successful retry")
        XCTAssertNotNil(vm.handoff)
    }

    func testRetryingEndVisitLoadsTheHandoff() async throws {
        try await started(with: [Fx.single, Fx.multi])
        fake.confirmErrors = [APIError.network("the request timed out.")]
        await vm.confirm(.end)
        await vm.retry()
        XCTAssertEqual(vm.phase, .handoff)
    }

    func testRetryingAFailedStartThatEndsAtOnceLoadsTheHandoff() async throws {
        fake.turns = []
        await vm.loadConfig()
        fake.startErrors = [APIError.server(503, "")]
        await vm.start(withAI: true)
        XCTAssertTrue(vm.canRetry)
        await vm.retry()
        XCTAssertEqual(vm.phase, .handoff)
    }

    /// The server saved the answer but the reply was lost. Try again sends the same question number,
    /// so the server doesn't save it again against the next question; the app just moves on.
    func testRetryAfterALostReplyDoesNotSaveTwice() async throws {
        try await started(with: [Fx.single, Fx.multi])
        XCTAssertEqual(vm.turn?.number, 1)
        vm.toggle(opt(1))
        fake.confirmLostReplies = [APIError.network("the request timed out.")]
        await vm.confirm(.answer)
        XCTAssertEqual(fake.confirms.count, 1)
        XCTAssertEqual(fake.confirms.first?.turn, 1, "the request names the question it answers")
        XCTAssertTrue(vm.canRetry)
        await vm.retry()
        XCTAssertEqual(fake.confirms.count, 1, "the answer must not be saved a second time")
        XCTAssertNil(vm.error)
        XCTAssertEqual(vm.turn?.number, 2, "on to the next question")
        XCTAssertEqual(vm.turn?.mode, "multi")
    }

    /// The JSON the server gets: the question number when there is one, nothing when there isn't
    /// (so an older server, which doesn't know the field, sees the same request as before).
    func testConfirmRequestJSON() throws {
        func json(_ r: ConfirmRequest) throws -> [String: Any] {
            try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(r)) as? [String: Any])
        }
        let with = try json(ConfirmRequest(action: "answer", selected: [2], values: ["2": "3 days"], turn: 7))
        XCTAssertEqual(with["turn"] as? Int, 7)
        XCTAssertEqual(with["action"] as? String, "answer")
        let without = try json(ConfirmRequest(action: "skip", selected: [], values: [:]))
        XCTAssertNil(without["turn"])
        XCTAssertEqual(Set(without.keys), ["action", "selected", "values"])
    }

    func testTypedValuesAreCutToTheServersLimit() async throws {
        try await started(with: [Fx.duration])
        vm.toggle(opt(1))
        vm.values[1] = String(repeating: "7", count: IntakeViewModel.maxValueLength + 20)
        let req = vm.confirmRequest(.answer)
        XCTAssertEqual(req.values["1"]?.count, IntakeViewModel.maxValueLength)
    }

    /// The request never reached the server: Try again sends it.
    func testRetryAfterAFailedSaveSendsItAgain() async throws {
        try await started(with: [Fx.single, Fx.multi])
        vm.toggle(opt(1))
        fake.confirmErrors = [APIError.network("the request timed out.")]
        await vm.confirm(.answer)
        await vm.retry()
        XCTAssertEqual(fake.confirms.count, 1)
        XCTAssertNil(vm.error)
        XCTAssertEqual(vm.turn?.number, 2, "on to the next question")
    }

    func testConfigErrorWithoutSettings() async throws {
        let vm = IntakeViewModel(recorder: AudioRecorder(simulated: true), makeService: { _ in throw APIError.notConfigured })
        await vm.loadConfig()
        XCTAssertNil(vm.config)
        XCTAssertEqual(vm.configError, APIError.notConfigured.errorDescription)
        XCTAssertFalse(vm.loadingConfig)
    }

    // MARK: Leaving a visit

    func testNewPatientCancelsAnHPIInFlight() async throws {
        try await started(with: [Fx.single])
        await vm.confirm(.end)
        fake.delay = 0.3
        let hpi = Task { await vm.writeHPI() }
        try await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertEqual(vm.busy, .writingHPI)
        vm.newPatient()
        await hpi.value
        XCTAssertNil(vm.hpi, "a late HPI must not show up on the next patient")
        XCTAssertNil(vm.busy)
        XCTAssertEqual(vm.phase, .setup)
        XCTAssertNil(vm.sessionId)
    }

    func testHPIIsDrafted() async throws {
        try await started(with: [Fx.single])
        await vm.confirm(.end)
        await vm.writeHPI()
        XCTAssertEqual(vm.hpi?.hpi, "Draft")
        XCTAssertTrue(vm.shareText.contains("HPI draft"))
        XCTAssertTrue(vm.shareText.contains("not for clinical use"))
    }

    // MARK: Setup

    func testChoosingAComplaintThatDoesNotFitChangesThePatient() async throws {
        await vm.loadConfig()
        vm.age = 58
        vm.sex = "M"
        let missed = try XCTUnwrap(vm.entry("Missed period"))
        vm.chooseComplaint(missed)
        XCTAssertEqual(vm.complaint, "Missed period")
        XCTAssertEqual(vm.sex, "F")
        XCTAssertEqual(vm.age, 28)
        XCTAssertTrue(vm.unfitComplaints.isEmpty)
        vm.sex = "M"
        XCTAssertEqual(vm.unfitComplaints.map(\.name), ["Missed period"])
    }

    func testExtraComplaintsAreAskedInOrderWithoutRepeats() async throws {
        await vm.loadConfig()
        let knee = try XCTUnwrap(vm.entry("Knee pain"))
        let missed = try XCTUnwrap(vm.entry("Missed period"))
        vm.addExtraComplaint(knee)                       // already the main complaint
        vm.addExtraComplaint(missed)
        vm.addExtraComplaint(missed)
        XCTAssertEqual(vm.selectedComplaints, ["Knee pain", "Missed period"])
    }
}
