import Foundation
@testable import AyuIntake

/// Builders for API shapes, so tests read as the case they check.
enum Fx {
    static func text(_ en: String, hi: String? = nil, mr: String? = nil, es: String? = nil) -> LocalizedText {
        LocalizedText(en: en, hi: hi, mr: mr, es: es)
    }

    static func option(_ num: Int, _ en: String, input: String? = nil, exclusive: Bool = false,
                       dontKnow: Bool = false) -> OptionDTO {
        OptionDTO(num: num, label: text(en), inputType: input, exclusive: exclusive, dontKnow: dontKnow, synthetic: false)
    }

    static func turn(_ number: Int = 1, mode: String = "single", options: [OptionDTO],
                     section: String = "Knee pain", key: String? = nil) -> TurnDTO {
        TurnDTO(number: number, section: section, key: key ?? "q\(number)", prompt: text("Question \(number)?"),
                mode: mode, required: true, depth: 1, options: options, remainingQueued: 3)
    }

    static let single = turn(options: [option(1, "Yes"), option(2, "No"), option(3, "Don't know", dontKnow: true)])
    static let multi = turn(mode: "multi", options: [
        option(1, "Swelling"), option(2, "Redness"), option(3, "None of these", exclusive: true),
        option(4, "Don't know", dontKnow: true), option(5, "Other", input: "text"),
    ])
    static let duration = turn(mode: "value", options: [option(1, "Duration", input: "duration")])

    static func proposal(_ status: String = "answered", selected: [Int] = [], values: [String: String] = [:],
                         suggested: [String]? = nil) -> Proposal {
        Proposal(status: status, transcript: "heard", selected: selected, values: values, otherFindings: [],
                 valid: true, errors: [], timing: nil, modelVersion: "fake", suggestedComplaints: suggested)
    }

    static let stats = HandoffStats(questionsRecorded: 1, answeredByVoice: 1, acceptedFromModel: 1,
                                    setByHealthWorker: 0, modelMsMedian: nil)

    static func handoff(done: Bool = true) -> Handoff {
        Handoff(done: done, patient: Patient(age: 58, gender: "F"), language: "en", complaints: ["Knee pain"],
                sections: ["Knee pain"], structuredNote: "► Knee pain", redFlags: [], records: [], stats: stats)
    }

    static let config = AppConfig(
        complaints: [
            Complaint(name: "Knee pain", label: text("Knee pain"), group: "msk", sex: nil, minAge: nil, maxAge: nil,
                      examplePatient: ExamplePatient(age: 58, sex: "F")),
            Complaint(name: "Missed period", label: text("Missed period"), group: "other", sex: "F", minAge: 10,
                      maxAge: 55, examplePatient: ExamplePatient(age: 28, sex: "F")),
        ],
        languages: Languages.all, backend: "fake", modelVersion: "fake")
}

/// An IntakeService that serves a fixed list of questions and records what the app sent.
@MainActor
final class FakeService: IntakeService {
    let isDemo = false
    var turns: [TurnDTO]
    var nextProposal = Fx.proposal()
    var addResponse: AddComplaintsResponse?

    /// Errors to throw, in order, from the next calls of each kind.
    var confirmErrors: [Error] = []
    var answerErrors: [Error] = []
    var handoffErrors: [Error] = []
    var startErrors: [Error] = []
    /// Errors thrown after a confirm was saved: the server kept the answer but the reply was lost.
    var confirmLostReplies: [Error] = []
    /// Seconds each call waits, so tests can overlap calls (double taps) or cancel them.
    var delay: Double = 0

    private(set) var confirms: [ConfirmRequest] = []
    private(set) var answers = 0
    private(set) var adds: [[String]] = []
    private(set) var hpiCalls = 0
    private(set) var starts = 0
    private var index = 0

    init(turns: [TurnDTO]) {
        self.turns = turns
    }

    private func wait() async throws {
        if delay > 0 { try await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000)) }
    }

    func health() async throws -> Health {
        Health(status: "ok", modelLoaded: true, backend: "fake", modelVersion: "fake", modelError: nil)
    }

    func config() async throws -> AppConfig { Fx.config }

    func start(_ request: StartRequest) async throws -> StartResponse {
        starts += 1
        try await wait()
        if !startErrors.isEmpty { throw startErrors.removeFirst() }
        index = 0
        return StartResponse(sessionId: "s1", turn: numbered(0), done: turns.isEmpty, complaints: request.complaints)
    }

    func answer(sessionId: String, audio: Data, mimeType: String) async throws -> Proposal {
        try await wait()
        answers += 1
        if !answerErrors.isEmpty { throw answerErrors.removeFirst() }
        return nextProposal
    }

    /// The question at `i`, numbered the way the server numbers them (1, 2, 3, ...).
    private func numbered(_ i: Int) -> TurnDTO? {
        guard i < turns.count else { return nil }
        let t = turns[i]
        return TurnDTO(number: i + 1, section: t.section, key: t.key, prompt: t.prompt, mode: t.mode,
                       required: t.required, depth: t.depth, options: t.options, remainingQueued: t.remainingQueued)
    }

    func confirm(sessionId: String, request: ConfirmRequest) async throws -> ConfirmResponse {
        try await wait()
        if !confirmErrors.isEmpty { throw confirmErrors.removeFirst() }
        // like the server: a confirm for a question already saved is not saved again
        if let n = request.turn, request.action != "end", n < index + 1 {
            let next = numbered(index)
            return ConfirmResponse(result: "already_saved", source: "chw", done: next == nil, turn: next)
        }
        confirms.append(request)
        index = request.action == "end" ? turns.count : index + 1
        if !confirmLostReplies.isEmpty { throw confirmLostReplies.removeFirst() }
        let next = numbered(index)
        return ConfirmResponse(result: request.action == "end" ? "ended" : "saved", source: "chw",
                               done: next == nil, turn: next)
    }

    func addComplaints(sessionId: String, names: [String]) async throws -> AddComplaintsResponse {
        try await wait()
        adds.append(names)
        return addResponse ?? AddComplaintsResponse(added: names, skipped: [], complaints: ["Knee pain"] + names,
                                                    done: false, turn: numbered(index))
    }

    func handoff(sessionId: String) async throws -> Handoff {
        try await wait()
        if !handoffErrors.isEmpty { throw handoffErrors.removeFirst() }
        // like the server: every saved question counts, whatever its status
        let recorded = confirms.filter { $0.action != "end" }.count
        let h = Fx.handoff(done: index >= turns.count)
        return Handoff(done: h.done, patient: h.patient, language: h.language, complaints: h.complaints,
                       sections: h.sections, structuredNote: h.structuredNote, redFlags: h.redFlags,
                       records: h.records,
                       stats: HandoffStats(questionsRecorded: recorded, answeredByVoice: 0, acceptedFromModel: 0,
                                           setByHealthWorker: recorded, modelMsMedian: nil))
    }

    func hpi(sessionId: String) async throws -> HPIResponse {
        hpiCalls += 1
        try await wait()
        return HPIResponse(hpi: "Draft", unsupportedNumbers: [], modelMs: 10, modelVersion: "fake")
    }
}
