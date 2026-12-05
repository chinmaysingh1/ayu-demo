import Foundation

/// Everything the app asks of the server. LiveService talks to the GPU server; DemoService
/// replays a saved intake with no network (for rehearsals and if the venue network fails).
/// Main-actor isolated: the view model is, and DemoService keeps replay state that must not be
/// touched by two calls at once. Network calls still suspend instead of blocking the main thread.
@MainActor
protocol IntakeService: AnyObject {
    var isDemo: Bool { get }
    func health() async throws -> Health
    func config() async throws -> AppConfig
    func start(_ request: StartRequest) async throws -> StartResponse
    func answer(sessionId: String, audio: Data, mimeType: String) async throws -> Proposal
    func confirm(sessionId: String, request: ConfirmRequest) async throws -> ConfirmResponse
    func addComplaints(sessionId: String, names: [String]) async throws -> AddComplaintsResponse
    func handoff(sessionId: String) async throws -> Handoff
    func hpi(sessionId: String) async throws -> HPIResponse
}

enum APIError: LocalizedError {
    case notConfigured
    case badURL(String)
    case server(Int, String)
    case network(String)
    case decoding(String)
    case unavailable(String)
    /// The server already saved this answer, but its reply was lost. Retrying would save it again
    /// against the next question, so the app does not offer Try again.
    case alreadySaved

    var errorDescription: String? {
        switch self {
        case .notConfigured:
            return "Add the server URL and API key in Settings, or turn on demo mode."
        case .badURL(let s):
            return "The server URL \"\(s)\" is not valid. It should look like https://abc123-8000.proxy.runpod.net"
        case .server(let code, let detail):
            switch code {
            case 401: return "The server refused the API key. Check it in Settings."
            case 404: return detail.isEmpty ? "Not found on the server." : detail
            case 502, 503, 504, 524: return "The server is not ready (HTTP \(code)). Is the pod running and the model loaded? \(detail)"
            default: return detail.isEmpty ? "Server error (HTTP \(code))." : detail
            }
        case .network(let s):
            return "Can't reach the server: \(s)"
        case .decoding(let s):
            return "Unexpected reply from the server: \(s)"
        case .unavailable(let s):
            return s
        case .alreadySaved:
            return "The server saved this answer, but the next question didn't arrive. End the visit to see the handoff, or start a new patient."
        }
    }
}

@MainActor
enum ServiceFactory {
    static func make(serverURL: String, apiKey: String, demoMode: Bool, language: String) throws -> IntakeService {
        if demoMode {
            return try DemoService(language: language)
        }
        let url = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
        let key = apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        if url.isEmpty || key.isEmpty {
            throw APIError.notConfigured
        }
        return try LiveService(baseURL: url, apiKey: key)
    }
}

@MainActor
final class LiveService: IntakeService {
    let isDemo = false
    private let base: URL
    private let apiKey: String
    private let session: URLSession
    private let decoder = JSONDecoder()
    private let encoder = JSONEncoder()

    init(baseURL: String, apiKey: String) throws {
        var s = baseURL
        while s.hasSuffix("/") { s.removeLast() }
        guard let url = URL(string: s), let scheme = url.scheme?.lowercased(),
              scheme == "https" || scheme == "http", url.host != nil else {
            throw APIError.badURL(baseURL)
        }
        self.base = url
        self.apiKey = apiKey
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 95      // RunPod's proxy cuts requests at 100 s
        cfg.timeoutIntervalForResource = 120
        cfg.waitsForConnectivity = false
        self.session = URLSession(configuration: cfg)
    }

    private func send(_ path: String, method: String = "GET", body: Data? = nil,
                      contentType: String = "application/json", timeout: TimeInterval = 30) async throws -> Data {
        var req = URLRequest(url: base.appending(path: path))
        req.httpMethod = method
        req.timeoutInterval = timeout
        req.setValue(apiKey, forHTTPHeaderField: "X-API-Key")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let body {
            req.setValue(contentType, forHTTPHeaderField: "Content-Type")
            req.httpBody = body
        }
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: req)
        } catch let e as URLError {
            switch e.code {
            case .cancelled: throw CancellationError()   // the caller left; not a network problem
            case .timedOut: throw APIError.network("the request timed out.")
            case .notConnectedToInternet: throw APIError.network("no internet connection.")
            case .cannotFindHost, .cannotConnectToHost: throw APIError.network("no server at this address. Is the pod running?")
            default: throw APIError.network(e.localizedDescription)
            }
        }
        guard let http = response as? HTTPURLResponse else {
            throw APIError.network("no HTTP response.")
        }
        guard (200..<300).contains(http.statusCode) else {
            throw APIError.server(http.statusCode, Self.detail(from: data))
        }
        return data
    }

    /// FastAPI errors look like {"detail": "..."} or {"detail": [{"msg": "..."}]}.
    private static func detail(from data: Data) -> String {
        guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return String(data: data.prefix(200), encoding: .utf8) ?? ""
        }
        if let s = obj["detail"] as? String { return s }
        if let list = obj["detail"] as? [[String: Any]], let msg = list.first?["msg"] as? String { return msg }
        return ""
    }

    private func decode<T: Decodable>(_ type: T.Type, _ data: Data) throws -> T {
        do {
            return try decoder.decode(T.self, from: data)
        } catch {
            throw APIError.decoding(String(describing: error))
        }
    }

    func health() async throws -> Health {
        try decode(Health.self, try await send("health", timeout: 15))
    }

    func config() async throws -> AppConfig {
        try decode(AppConfig.self, try await send("v1/config", timeout: 15))
    }

    func start(_ request: StartRequest) async throws -> StartResponse {
        let body = try encoder.encode(request)
        return try decode(StartResponse.self, try await send("v1/sessions", method: "POST", body: body))
    }

    func answer(sessionId: String, audio: Data, mimeType: String) async throws -> Proposal {
        let data = try await send("v1/sessions/\(sessionId)/answer", method: "POST", body: audio,
                                  contentType: mimeType, timeout: 90)
        return try decode(Proposal.self, data)
    }

    func confirm(sessionId: String, request: ConfirmRequest) async throws -> ConfirmResponse {
        let body = try encoder.encode(request)
        return try decode(ConfirmResponse.self,
                          try await send("v1/sessions/\(sessionId)/confirm", method: "POST", body: body))
    }

    func addComplaints(sessionId: String, names: [String]) async throws -> AddComplaintsResponse {
        let body = try encoder.encode(AddComplaintsRequest(add: names))
        return try decode(AddComplaintsResponse.self,
                          try await send("v1/sessions/\(sessionId)/complaints", method: "POST", body: body))
    }

    func handoff(sessionId: String) async throws -> Handoff {
        try decode(Handoff.self, try await send("v1/sessions/\(sessionId)/handoff"))
    }

    func hpi(sessionId: String) async throws -> HPIResponse {
        try decode(HPIResponse.self,
                   try await send("v1/sessions/\(sessionId)/hpi", method: "POST", body: Data("{}".utf8), timeout: 95))
    }
}

/// The last decoded demo library, behind a lock so it can be read from any task. Only one language is
/// kept: each decoded library holds several MB, and a visit only ever uses one.
private final class LibraryCache: @unchecked Sendable {
    private let lock = NSLock()
    private var item: (language: String, library: DemoLibrary)?

    func get(_ key: String) -> DemoLibrary? {
        lock.lock()
        defer { lock.unlock() }
        return item?.language == key ? item?.library : nil
    }

    func set(_ key: String, _ value: DemoLibrary) {
        lock.lock()
        defer { lock.unlock() }
        item = (key, value)
    }
}

/// Replays saved intakes from the app bundle: one per complaint, in the chosen language. Whatever
/// the health worker taps, the next saved question comes back, so each complaint always plays the
/// same case. The app shows a badge.
@MainActor
final class DemoService: IntakeService {
    let isDemo = true
    let library: DemoLibrary
    private(set) var script: DemoCase?
    private var step = 0
    /// How many questions were saved when the health worker ended the visit early, if they did.
    private var endedAfter: Int?
    /// Short pauses make the replay feel like a live server; UI tests turn them off.
    private let pauseScale: Double

    /// The decoded library of the last language used, so replaying again does not decode it again.
    private static let cache = LibraryCache()

    init(language: String, pauseScale: Double = LaunchOptions.fastDemo ? 0 : 1) throws {
        self.pauseScale = pauseScale
        if let cached = Self.cache.get(language) {
            library = cached
            return
        }
        let name = Bundle.main.url(forResource: "DemoLibrary_\(language)", withExtension: "json")
            ?? Bundle.main.url(forResource: "DemoLibrary_en", withExtension: "json")
        guard let url = name, let data = try? Data(contentsOf: url) else {
            throw APIError.unavailable("The demo library file is missing from the app.")
        }
        do {
            library = try JSONDecoder().decode(DemoLibrary.self, from: data)
        } catch {
            throw APIError.decoding("demo library: \(error)")
        }
        Self.cache.set(language, library)
    }

    func demoCase(_ complaint: String) -> DemoCase? {
        library.cases[complaint]
    }

    /// Throws if the request is cancelled, like a real network call would.
    private func pause(_ seconds: Double) async throws {
        let ns = UInt64(seconds * pauseScale * 1_000_000_000)
        if ns > 0 { try await Task.sleep(nanoseconds: ns) }
        try Task.checkCancellation()
    }

    func health() async throws -> Health {
        Health(status: "ok", modelLoaded: true, backend: "demo", modelVersion: "saved cases", modelError: nil)
    }

    /// Only the complaints that have a saved case.
    func config() async throws -> AppConfig {
        let c = library.config
        return AppConfig(complaints: c.complaints.filter { library.cases[$0.name] != nil },
                         languages: c.languages, backend: "demo", modelVersion: c.modelVersion)
    }

    private func current() throws -> DemoCase {
        guard let s = script else { throw APIError.unavailable("Start an intake first.") }
        return s
    }

    func start(_ request: StartRequest) async throws -> StartResponse {
        let name = request.complaints.first ?? ""
        guard let c = library.cases[name] else {
            throw APIError.unavailable("Demo mode has no saved case for \(name).")
        }
        script = c
        step = 0
        endedAfter = nil
        try await pause(0.4)
        return c.start
    }

    func answer(sessionId: String, audio: Data, mimeType: String) async throws -> Proposal {
        let s = try current()
        try await pause(1.4)
        guard step < s.steps.count, let p = s.steps[step].proposal else {
            return Proposal(status: "unclear", transcript: "(no saved answer for this question)", selected: [],
                            values: [:], otherFindings: [], valid: false, errors: [], timing: nil,
                            modelVersion: s.modelVersion, suggestedComplaints: nil)
        }
        return p
    }

    func confirm(sessionId: String, request: ConfirmRequest) async throws -> ConfirmResponse {
        let s = try current()
        try await pause(0.3)
        if request.action == "end" || step >= s.steps.count {
            if request.action == "end" && step < s.steps.count { endedAfter = step }
            step = s.steps.count
            return ConfirmResponse(result: "ended", source: "chw", done: true, turn: nil)
        }
        let r = s.steps[step].confirm
        step += 1
        return r
    }

    /// The saved case already contains what the scripted health worker added; anything else is live-only.
    func addComplaints(sessionId: String, names: [String]) async throws -> AddComplaintsResponse {
        let s = try current()
        try await pause(0.3)
        if step < s.steps.count, let saved = s.steps[step].added {
            return saved
        }
        let now = s.start.complaints ?? [s.complaint]
        return AddComplaintsResponse(
            added: [],
            skipped: names.map { AddComplaintsResponse.Skipped(name: $0, reason: "demo mode replays a saved case") },
            complaints: now, done: false, turn: nil)
    }

    func handoff(sessionId: String) async throws -> Handoff {
        let s = try current()
        try await pause(0.3)
        if let n = endedAfter { return Self.endedEarly(s.handoff, after: n) }
        return s.handoff
    }

    /// The saved handoff covers the whole case. When the visit ended early, keep only the answers
    /// actually saved (record i is step i in every saved case) and mark the rest "not asked", as the
    /// server does. The red-flag rules run on the server, so demo mode cannot re-run them: it shows
    /// none and says why, rather than flags from answers that were never given.
    static func endedEarly(_ h: Handoff, after n: Int) -> Handoff {
        var asked = 0
        let records = h.records.map { r -> RecordDTO in
            guard r.status != "not_asked" else { return r }
            asked += 1
            if asked <= n { return r }
            return RecordDTO(section: r.section, key: r.key, promptEn: r.promptEn, mode: r.mode, depth: r.depth,
                             status: "not_asked", selected: [], values: [:], transcript: nil,
                             otherFindings: [], source: "")
        }
        let kept = records.filter { $0.status != "not_asked" }
        var note = [h.structuredNote.split(separator: "\n").first.map(String.init) ?? "", ""]
        note.append("Demo mode: the visit ended after \(kept.count) question\(kept.count == 1 ? "" : "s"). "
                    + "This note lists only those answers.")
        for r in kept {
            let answer = r.status == "answered"
                ? r.selected.map { l in r.values[l].map { "\(l): \($0)" } ?? l }.joined(separator: ", ")
                : r.status
            note.append("  • \(r.promptEn): \(answer)")
        }
        note.append("Not asked: \(records.count - kept.count) questions.")
        // counted the way the server counts them (server/app/sessions.py, handoff_dto)
        let fromModel = kept.filter { $0.source == "model" }.count
        let stats = HandoffStats(
            questionsRecorded: kept.count,
            answeredByVoice: min(h.stats.answeredByVoice, kept.count),
            acceptedFromModel: fromModel,
            setByHealthWorker: kept.count - fromModel,
            modelMsMedian: h.stats.modelMsMedian)
        return Handoff(done: false, patient: h.patient, language: h.language, complaints: h.complaints,
                       sections: h.sections, structuredNote: note.joined(separator: "\n"), redFlags: [],
                       records: records, stats: stats)
    }

    func hpi(sessionId: String) async throws -> HPIResponse {
        let s = try current()
        try await pause(1.5)
        guard let h = s.hpi else {
            throw APIError.unavailable("This saved demo has no HPI draft. The model writes it live; "
                                       + "record a demo from the live server to include one.")
        }
        return h
    }
}
