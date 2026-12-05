import AVFoundation
import Foundation
import Observation

enum Phase {
    case setup, consent, interview, handoff
}

enum BusyState: Equatable {
    case starting, listening, saving, adding, finishing, writingHPI

    var label: String {
        switch self {
        case .starting: return "Starting the intake…"
        case .adding: return "Adding the complaint…"
        case .listening: return "Understanding the answer…"
        case .saving: return "Saving…"
        case .finishing: return "Preparing the handoff…"
        case .writingHPI: return "Drafting the HPI…"
        }
    }
}

/// What the health worker records for the question on screen. The raw values are the API's
/// confirm actions (README.md).
enum ConfirmAction: String {
    case answer, unknown, declined, skip, end
}

@MainActor
@Observable
final class IntakeViewModel {
    typealias ServiceMaker = @MainActor (_ language: String) throws -> IntakeService

    // MARK: Screen
    var phase: Phase = .setup

    // MARK: Patient setup
    var config: AppConfig?
    var configError: String?
    var loadingConfig = false
    var complaint = "Knee pain"         // the main complaint
    var extraComplaints: [String] = []   // more complaints to ask about, in order (live mode)
    var age = 58                         // whole years; 0 = under 1 year
    var sex = "F"
    var language = "en"
    var includeHistory = false
    private(set) var isDemo = false
    private(set) var demoKind: String?

    // MARK: Interview
    private(set) var aiConsent = true
    private(set) var sessionId: String?
    private(set) var turn: TurnDTO?
    private(set) var proposal: Proposal?
    var selected: Set<Int> = []
    var values: [Int: String] = [:]
    private(set) var busy: BusyState?
    var error: String?
    var notice: String?
    var micDenied = false
    private(set) var visitComplaints: [String] = []
    private var dismissedSuggestions: Set<String> = []
    private(set) var lastRoundTripMs: Int?
    private(set) var roundTripsMs: [Int] = []
    private(set) var questionsSaved = 0

    // MARK: Handoff
    private(set) var handoff: Handoff?
    private(set) var hpi: HPIResponse?
    var hpiError: String?

    let recorder: AudioRecorder
    private let speaker = Speaker()
    @ObservationIgnored private let makeService: ServiceMaker
    @ObservationIgnored private var service: IntakeService?
    @ObservationIgnored private var retryWork: (@MainActor () async -> Void)?
    /// The request running now (an id and how to cancel it), so leaving the visit can cancel it.
    @ObservationIgnored private var inFlight: (id: UUID, cancel: @MainActor () -> Void)?
    /// Bumped on every loadConfig call, so an older, slower reply can't overwrite a newer one.
    @ObservationIgnored private var configRequest = 0

    private(set) var canRetry = false

    /// The service for this intake: demo mode, or the GPU server from Settings.
    static let serviceFromSettings: ServiceMaker = { language in
        try ServiceFactory.make(serverURL: Prefs.serverURLValue, apiKey: Prefs.apiKeyValue,
                                demoMode: Prefs.demoModeValue, language: language)
    }

    /// Tests pass a fake service maker; the app uses Settings.
    init(recorder: AudioRecorder? = nil, makeService: ServiceMaker? = nil) {
        self.recorder = recorder ?? AudioRecorder(simulated: LaunchOptions.fakeMicrophone)
        self.makeService = makeService ?? Self.serviceFromSettings
        self.recorder.onLimitReached = { [weak self] in
            Task { await self?.stopAndSend() }
        }
        self.recorder.onInterrupted = { [weak self] message in
            self?.notice = message
        }
    }

    // MARK: Setup

    /// Loads complaints and languages (and checks the connection). Called when the setup screen
    /// appears, after Settings closes, and when the language changes in demo mode.
    func loadConfig() async {
        configRequest += 1
        let mine = configRequest
        loadingConfig = true
        configError = nil
        do {
            let svc = try makeService(language)
            let cfg = try await svc.config()
            guard mine == configRequest else { return }
            service = svc
            config = cfg
            isDemo = svc.isDemo
            if !cfg.complaints.contains(where: { $0.name == complaint }) {
                complaint = cfg.complaints.first(where: { $0.name == "Knee pain" })?.name
                    ?? cfg.complaints.first?.name ?? complaint
            }
            extraComplaints = extraComplaints.filter { name in cfg.complaints.contains { $0.name == name } }
            if svc.isDemo {
                extraComplaints = []
                includeHistory = false
                useDemoCase()
            } else {
                demoKind = nil
            }
        } catch {
            guard mine == configRequest else { return }
            if Self.isCancellation(error) {
                // The screen went away mid-request (for example Settings opened). Keep what we had.
                loadingConfig = false
                return
            }
            service = nil
            config = nil
            isDemo = Prefs.demoModeValue
            configError = error.localizedDescription
        }
        loadingConfig = false
    }

    // MARK: Complaints

    var ageYears: Double { AgeText.years(fromStepper: age) }

    func entry(_ name: String) -> Complaint? {
        config?.complaints.first { $0.name == name }
    }

    var selectedComplaints: [String] { [complaint] + extraComplaints.filter { $0 != complaint } }

    /// Selected complaints whose protocol does not apply to this patient's age or sex.
    var unfitComplaints: [Complaint] {
        selectedComplaints.compactMap { entry($0) }.filter { !$0.fits(age: ageYears, sex: sex) }
    }

    /// In demo mode each complaint replays its own saved case, so the patient comes from that case.
    private func useDemoCase() {
        guard let demo = service as? DemoService, let c = demo.demoCase(complaint) else { return }
        demoKind = c.kind
        if let a = c.age { age = AgeText.stepper(fromYears: a) }
        if let s = c.sex { sex = s }
    }

    func chooseComplaint(_ c: Complaint) {
        complaint = c.name
        extraComplaints.removeAll { $0 == c.name }
        if isDemo {
            useDemoCase()
        } else if !c.fits(age: ageYears, sex: sex), let p = c.examplePatient {
            usePatient(p)
            notice = "Patient set to \(AgeText.patient(age: age, sex: sex)) to fit the \(c.name) protocol."
        }
    }

    func addExtraComplaint(_ c: Complaint) {
        guard c.name != complaint, !extraComplaints.contains(c.name) else { return }
        extraComplaints.append(c.name)
    }

    func usePatient(_ p: ExamplePatient) {
        age = AgeText.stepper(fromYears: p.age)
        sex = p.sex
    }

    /// Complaints the patient just mentioned that the health worker has not added or dismissed.
    var pendingSuggestions: [String] {
        (proposal?.suggestedComplaints ?? []).filter { !visitComplaints.contains($0) && !dismissedSuggestions.contains($0) }
    }

    func dismissSuggestions(_ names: [String]) {
        dismissedSuggestions.formUnion(names)
    }

    /// Adds complaints to the running visit. The engine asks their protocols after the current
    /// complaint's questions, in this order; the question on screen stays.
    func addComplaints(_ names: [String]) async {
        guard busy == nil, let svc = service, let sid = sessionId, !names.isEmpty else { return }
        await run(.adding) { [self] in
            let r = try await svc.addComplaints(sessionId: sid, names: names)
            try Task.checkCancellation()
            visitComplaints = r.complaints
            dismissedSuggestions.formUnion(names)
            var parts: [String] = []
            if !r.added.isEmpty {
                parts.append("Added \(r.added.joined(separator: ", ")). Those questions come after this complaint's.")
            }
            if !r.skipped.isEmpty {
                parts.append(r.skipped.map { "\($0.name): \($0.reason)" }.joined(separator: "; ") + ".")
            }
            notice = parts.joined(separator: " ")
            if turn == nil, let next = r.turn, !r.done {
                show(next)          // the visit had finished; carry on with the new complaint
            }
        }
    }

    // MARK: Running requests with a retry

    /// Runs one request at a time. On failure the error shows with a "Try again" button that
    /// repeats the same request; leaving the visit cancels it.
    /// Runs one request with a busy state, an error message and a retry. `then` runs after the work
    /// succeeds, the first time or after Try again (loading the handoff after the last answer, say).
    private func run(_ state: BusyState, then followUp: (@MainActor () async -> Void)? = nil,
                     _ work: @escaping @MainActor () async throws -> Void) async {
        busy = state
        error = nil
        retryWork = nil
        canRetry = false
        let task = Task { @MainActor in try await work() }
        let id = UUID()
        inFlight = (id, { task.cancel() })
        do {
            try await task.value
            guard inFlight?.id == id else { return }      // cancelled: the visit was left
            inFlight = nil
            busy = nil
            if let followUp { await followUp() }
        } catch {
            guard inFlight?.id == id else { return }
            inFlight = nil
            busy = nil
            if Self.isCancellation(error) { return }
            self.error = error.localizedDescription
            // 409 and 422 mean the request itself needs changing; sending it again won't help.
            if case APIError.server(let code, _) = error, code == 422 || code == 409 {
                return
            }
            if case APIError.alreadySaved = error { return }
            retryWork = { [weak self] in await self?.run(state, then: followUp, work) }
            canRetry = true
        }
    }

    func retry() async {
        guard busy == nil, let work = retryWork else { return }
        await work()
    }

    private static func isCancellation(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        if let u = error as? URLError, u.code == .cancelled { return true }
        return false
    }

    /// Stops whatever is in flight and clears the error, for leaving a screen.
    private func cancelInFlight() {
        inFlight?.cancel()
        inFlight = nil
        busy = nil
        error = nil
        retryWork = nil
        canRetry = false
    }

    // MARK: Interview

    func start(withAI: Bool) async {
        guard busy == nil else { return }
        aiConsent = withAI
        handoff = nil
        hpi = nil
        hpiError = nil
        roundTripsMs = []
        lastRoundTripMs = nil
        questionsSaved = 0
        var finished = false
        await run(.starting, then: { [self] in if finished { await loadHandoff() } }) { [self] in
            let svc = try makeService(language)
            let names = svc.isDemo ? [complaint] : selectedComplaints
            let req = StartRequest(complaints: names, age: ageYears, sex: sex,
                                   language: language, includeHistory: includeHistory)
            let r = try await svc.start(req)
            try Task.checkCancellation()
            service = svc
            isDemo = svc.isDemo
            sessionId = r.sessionId
            visitComplaints = r.complaints ?? names
            dismissedSuggestions = []
            if let t = r.turn, !r.done {
                show(t)
                phase = .interview
            } else {
                finished = true
            }
        }
    }

    private func show(_ t: TurnDTO) {
        turn = t
        proposal = nil
        values = [:]
        notice = nil
        selected = []
        if t.mode == "value", t.options.count == 1 {
            selected = [t.options[0].num]
        }
        if Prefs.readAloudValue {
            speakQuestion()
        }
    }

    func speakQuestion() {
        guard let t = turn else { return }
        speaker.speak(t.prompt.text(language), language: language)
    }

    func option(_ num: Int) -> OptionDTO? {
        turn?.options.first { $0.num == num }
    }

    /// Single-answer and value questions take one option; multi questions follow the protocol's
    /// "None" style options, which cannot be combined with others.
    func toggle(_ o: OptionDTO) {
        guard let t = turn else { return }
        if selected.contains(o.num) {
            if !(t.mode == "value" && t.options.count == 1) {
                selected.remove(o.num)
            }
            return
        }
        if t.mode != "multi" || o.exclusive || o.dontKnow {
            selected = [o.num]
        } else {
            selected = selected.filter { n in
                guard let other = option(n) else { return false }
                return !other.exclusive && !other.dontKnow
            }
            selected.insert(o.num)
        }
    }

    var valueOptions: [OptionDTO] {
        guard let t = turn else { return [] }
        return t.options.filter { selected.contains($0.num) && $0.inputType != nil }
    }

    var canSave: Bool {
        guard turn != nil, !selected.isEmpty, busy == nil, !recorder.isRecording else { return false }
        return valueOptions.allSatisfy { !(values[$0.num] ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }

    var isBusy: Bool { busy != nil }

    func micTapped() async {
        if recorder.isRecording {
            await stopAndSend()
            return
        }
        guard busy == nil, turn != nil, aiConsent else { return }
        speaker.stop()
        if !recorder.simulated {
            switch AudioRecorder.permission {
            case .undetermined:
                if !(await AudioRecorder.requestPermission()) {
                    micDenied = true
                    return
                }
            case .denied:
                micDenied = true
                return
            default:
                break
            }
        }
        // The permission prompt can sit on screen for a while; check the visit hasn't moved on.
        guard busy == nil, turn != nil, !recorder.isRecording else { return }
        do {
            try recorder.start()
            notice = nil
            error = nil
            retryWork = nil
            canRetry = false
        } catch {
            self.error = "Could not start the microphone: \(error.localizedDescription)"
        }
    }

    func stopAndSend() async {
        guard recorder.isRecording else { return }
        guard let rec = recorder.stop() else {
            notice = "Nothing was recorded. Tap the mic and try again."
            return
        }
        if rec.seconds < 0.6 {
            notice = "That was too short. Tap the mic, let the patient answer, then tap again."
            return
        }
        if busy != nil {
            // the 30 second limit can stop a recording while another request is running
            notice = "This recording wasn't sent because the app was busy. Record the answer again."
            return
        }
        if rec.seconds >= recorder.maxSeconds - 0.5 {
            notice = "Stopped at the 30 second limit."
        }
        await send(rec)
    }

    private func send(_ rec: Recording) async {
        guard busy == nil, let svc = service, let sid = sessionId, let t = turn else { return }
        await run(.listening) { [self] in
            let t0 = Date()
            let p = try await svc.answer(sessionId: sid, audio: rec.data, mimeType: rec.mimeType)
            try Task.checkCancellation()
            let ms = Int(Date().timeIntervalSince(t0) * 1000)
            guard turn == t else { return }
            lastRoundTripMs = ms
            if !svc.isDemo { roundTripsMs.append(ms) }
            apply(p, to: t)
        }
    }

    /// Pre-fills the chips with the model's proposal. Nothing is saved until the health worker taps.
    private func apply(_ p: Proposal, to t: TurnDTO) {
        proposal = p
        let nums = Set(p.selected.filter { n in t.options.contains { $0.num == n } })
        switch p.status {
        case "answered":
            if !nums.isEmpty { selected = nums }
            var v: [Int: String] = [:]
            for (k, value) in p.values {
                if let n = Int(k), nums.contains(n) { v[n] = value }
            }
            values = v
        case "unknown":
            let dk = nums.filter { option($0)?.dontKnow == true }
            if !dk.isEmpty { selected = dk }
        default:
            break
        }
    }

    func isSuggested(_ num: Int) -> Bool {
        guard let p = proposal, p.status == "answered" else { return false }
        return p.selected.contains(num)
    }

    /// The confirm request for an action on the question on screen. A protocol "Don't know" option
    /// is recorded as unknown, and only value options send their typed value.
    func confirmRequest(_ action: ConfirmAction) -> ConfirmRequest {
        var act = action
        var sel: [Int] = []
        var vals: [String: String] = [:]
        if act == .answer {
            sel = selected.sorted()
            if !sel.isEmpty, sel.allSatisfy({ option($0)?.dontKnow == true }) {
                act = .unknown
            } else {
                for n in sel where option(n)?.inputType != nil {
                    vals[String(n)] = (values[n] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                }
            }
        }
        if act == .unknown {
            sel = selected.filter { option($0)?.dontKnow == true }.sorted()
            vals = [:]
        }
        return ConfirmRequest(action: act.rawValue, selected: sel, values: vals)
    }

    func confirm(_ action: ConfirmAction) async {
        guard busy == nil, let svc = service, let sid = sessionId, turn != nil else { return }
        if action == .answer, !canSave { return }
        speaker.stop()
        recorder.cancel()
        let req = confirmRequest(action)
        let savedBefore = questionsSaved
        var finished = false
        var attempts = 0
        await run(action == .end ? .finishing : .saving,
                  then: { [self] in if finished { await loadHandoff() } }) { [self] in
            attempts += 1
            // Try again after a lost reply: the server may have saved the answer already, and the
            // request names no question, so sending it again would save it against the next one.
            // The handoff's count of recorded questions tells which happened.
            if attempts > 1, action != .end, !svc.isDemo {
                let h = try await svc.handoff(sessionId: sid)
                if h.stats.questionsRecorded > savedBefore { throw APIError.alreadySaved }
            }
            let r = try await svc.confirm(sessionId: sid, request: req)
            try Task.checkCancellation()
            if action != .end { questionsSaved += 1 }
            if let next = r.turn, !r.done {
                show(next)
            } else {
                // Nothing left to ask. Clear the question so it can't be saved again while the
                // handoff loads (or if loading it fails and needs a retry).
                turn = nil
                proposal = nil
                selected = []
                values = [:]
                finished = true
            }
        }
    }

    private func loadHandoff() async {
        guard let svc = service, let sid = sessionId else { return }
        await run(.finishing) { [self] in
            let h = try await svc.handoff(sessionId: sid)
            try Task.checkCancellation()
            handoff = h
            turn = nil
            proposal = nil
            phase = .handoff
        }
    }

    // MARK: Handoff

    func writeHPI() async {
        guard let svc = service, let sid = sessionId, busy == nil else { return }
        hpiError = nil
        busy = .writingHPI
        let task = Task { @MainActor in try await svc.hpi(sessionId: sid) }
        let id = UUID()
        inFlight = (id, { task.cancel() })
        do {
            let r = try await task.value
            guard inFlight?.id == id else { return }      // New patient was tapped meanwhile
            hpi = r
        } catch {
            guard inFlight?.id == id else { return }
            if !Self.isCancellation(error) { hpiError = error.localizedDescription }
        }
        busy = nil
        inFlight = nil
    }

    var medianRoundTripMs: Int? {
        guard !roundTripsMs.isEmpty else { return nil }
        let s = roundTripsMs.sorted()
        return s[s.count / 2]
    }

    var shareText: String {
        guard let h = handoff else { return "" }
        var parts = ["Ayu voice intake (research prototype, synthetic data, not for clinical use)",
                     "Complaints: \((h.complaints ?? visitComplaints).joined(separator: ", ")). "
                        + "Patient: \(AgeText.patient(age: age, sex: sex)). Language: \(language).", ""]
        if !h.redFlags.isEmpty {
            parts.append("RED FLAGS: " + h.redFlags.map(\.flag).joined(separator: "; "))
            parts.append("")
        }
        parts.append(h.structuredNote)
        if let p = hpi {
            parts.append("")
            parts.append("HPI draft (model, check before use):")
            parts.append(p.hpi)
        }
        return parts.joined(separator: "\n")
    }

    func newPatient() {
        cancelInFlight()
        speaker.stop()
        recorder.cancel()
        sessionId = nil
        turn = nil
        proposal = nil
        selected = []
        values = [:]
        handoff = nil
        hpi = nil
        hpiError = nil
        notice = nil
        visitComplaints = []
        phase = .setup
    }

    func backToSetup() {
        guard busy == nil else { return }
        cancelInFlight()
        phase = .setup
    }
}
