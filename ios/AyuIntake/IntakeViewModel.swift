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

@MainActor
@Observable
final class IntakeViewModel {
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

    let recorder = AudioRecorder()
    private let speaker = Speaker()
    @ObservationIgnored private var service: IntakeService?
    private var retryWork: (() async -> Void)?

    var canRetry: Bool { retryWork != nil }

    init() {
        recorder.onLimitReached = { [weak self] in
            Task { await self?.stopAndSend() }
        }
    }

    // MARK: Setup

    private func makeService() throws -> IntakeService {
        try ServiceFactory.make(serverURL: Prefs.serverURLValue, apiKey: Prefs.apiKeyValue,
                                demoMode: Prefs.demoModeValue, language: language)
    }

    /// Loads complaints and languages (and checks the connection). Called when the setup screen
    /// appears, after Settings closes, and when the language changes in demo mode.
    func loadConfig() async {
        loadingConfig = true
        configError = nil
        defer { loadingConfig = false }
        do {
            let svc = try makeService()
            let cfg = try await svc.config()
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
            service = nil
            config = nil
            isDemo = Prefs.demoModeValue
            configError = error.localizedDescription
        }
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
        guard let svc = service, let sid = sessionId, !names.isEmpty else { return }
        await run(.adding) { [self] in
            let r = try await svc.addComplaints(sessionId: sid, names: names)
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

    private func run(_ state: BusyState, _ work: @escaping () async throws -> Void) async {
        busy = state
        error = nil
        retryWork = nil
        do {
            try await work()
            busy = nil
        } catch {
            busy = nil
            self.error = error.localizedDescription
            // A 422 means the answer itself needs fixing; retrying the same request will not help.
            if case APIError.server(let code, _) = error, code == 422 || code == 409 {
                retryWork = nil
            } else {
                retryWork = { [weak self] in await self?.run(state, work) }
            }
        }
    }

    func retry() async {
        guard let work = retryWork else { return }
        await work()
    }

    // MARK: Interview

    func start(withAI: Bool) async {
        aiConsent = withAI
        handoff = nil
        hpi = nil
        hpiError = nil
        roundTripsMs = []
        lastRoundTripMs = nil
        questionsSaved = 0
        var finished = false
        await run(.starting) { [self] in
            let svc = try makeService()
            let names = svc.isDemo ? [complaint] : selectedComplaints
            let req = StartRequest(complaints: names, age: ageYears, sex: sex,
                                   language: language, includeHistory: includeHistory)
            let r = try await svc.start(req)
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
        if finished { await loadHandoff() }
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
        return valueOptions.allSatisfy { !(values[$0.num] ?? "").trimmingCharacters(in: .whitespaces).isEmpty }
    }

    var isBusy: Bool { busy != nil }

    func micTapped() async {
        if recorder.isRecording {
            await stopAndSend()
            return
        }
        guard busy == nil, turn != nil else { return }
        speaker.stop()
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
        do {
            try recorder.start()
            notice = nil
            error = nil
            retryWork = nil
        } catch {
            self.error = "Could not start the microphone: \(error.localizedDescription)"
        }
    }

    func stopAndSend() async {
        guard recorder.isRecording, let rec = recorder.stop() else { return }
        if rec.seconds < 0.6 {
            notice = "That was too short. Tap the mic, let the patient answer, then tap again."
            return
        }
        if rec.seconds >= recorder.maxSeconds - 0.5 {
            notice = "Stopped at the 30 second limit."
        }
        await send(rec)
    }

    private func send(_ rec: Recording) async {
        guard let svc = service, let sid = sessionId, let t = turn else { return }
        await run(.listening) { [self] in
            let t0 = Date()
            let p = try await svc.answer(sessionId: sid, audio: rec.data, mimeType: rec.mimeType)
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

    /// action: "answer", "unknown", "declined", "skip" or "end"
    func confirm(_ action: String) async {
        guard let svc = service, let sid = sessionId, turn != nil else { return }
        speaker.stop()
        recorder.cancel()
        var act = action
        var sel: [Int] = []
        var vals: [String: String] = [:]
        if act == "answer" {
            sel = selected.sorted()
            if !sel.isEmpty, sel.allSatisfy({ option($0)?.dontKnow == true }) {
                act = "unknown"      // a protocol "Don't know" option is recorded as unknown
            } else {
                for n in sel where option(n)?.inputType != nil {
                    vals[String(n)] = (values[n] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
                }
            }
        }
        if act == "unknown" {
            sel = selected.filter { option($0)?.dontKnow == true }.sorted()
            vals = [:]
        }
        let req = ConfirmRequest(action: act, selected: sel, values: vals)
        var finished = false
        await run(act == "end" ? .finishing : .saving) { [self] in
            let r = try await svc.confirm(sessionId: sid, request: req)
            if act != "end" { questionsSaved += 1 }
            if let next = r.turn, !r.done {
                show(next)
            } else {
                finished = true
            }
        }
        if finished { await loadHandoff() }
    }

    private func loadHandoff() async {
        guard let svc = service, let sid = sessionId else { return }
        await run(.finishing) { [self] in
            handoff = try await svc.handoff(sessionId: sid)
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
        do {
            hpi = try await svc.hpi(sessionId: sid)
        } catch {
            hpiError = error.localizedDescription
        }
        busy = nil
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
        speaker.stop()
        recorder.cancel()
        sessionId = nil
        turn = nil
        proposal = nil
        handoff = nil
        hpi = nil
        hpiError = nil
        error = nil
        notice = nil
        retryWork = nil
        phase = .setup
    }

    func backToSetup() {
        phase = .setup
        error = nil
        retryWork = nil
    }
}
