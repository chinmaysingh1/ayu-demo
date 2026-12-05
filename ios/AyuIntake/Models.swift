import Foundation

// JSON shapes returned by the demo API (server/app/main.py). Keys are listed explicitly so
// dictionary keys such as option numbers are never rewritten by a key-conversion strategy.

struct LocalizedText: Codable, Hashable {
    let en: String
    let hi: String?
    let mr: String?
    let es: String?

    private func local(_ lang: String) -> String? {
        switch lang {
        case "hi": return hi
        case "mr": return mr
        case "es": return es
        default: return nil
        }
    }

    /// Text in the chosen language, or English when there is no translation for it.
    func text(_ lang: String) -> String {
        local(lang) ?? en
    }

    /// True when a real translation exists and differs from English (so English is shown underneath).
    func hasLocal(_ lang: String) -> Bool {
        guard let l = local(lang) else { return false }
        return l != en
    }
}

struct OptionDTO: Codable, Hashable, Identifiable {
    let num: Int
    let label: LocalizedText
    let inputType: String?
    let exclusive: Bool
    let dontKnow: Bool
    let synthetic: Bool

    var id: Int { num }

    enum CodingKeys: String, CodingKey {
        case num, label, exclusive, synthetic
        case inputType = "input_type"
        case dontKnow = "dont_know"
    }
}

struct TurnDTO: Codable, Hashable {
    let number: Int
    let section: String
    let key: String
    let prompt: LocalizedText
    let mode: String            // "single" | "multi" | "value"
    let required: Bool
    let depth: Int
    let options: [OptionDTO]
    let remainingQueued: Int

    enum CodingKeys: String, CodingKey {
        case number, section, key, prompt, mode, required, depth, options
        case remainingQueued = "remaining_queued"
    }

    var modeHint: String {
        switch mode {
        case "multi": return "Choose all that apply"
        case "value": return "Enter the value the patient gives"
        default: return "Choose one"
        }
    }
}

struct StartRequest: Codable {
    let complaints: [String]        // asked in this order
    let age: Double
    let sex: String
    let language: String
    let includeHistory: Bool

    enum CodingKeys: String, CodingKey {
        case complaints, age, sex, language
        case includeHistory = "include_history"
    }
}

struct StartResponse: Codable {
    let sessionId: String
    let turn: TurnDTO?
    let done: Bool
    let complaints: [String]?

    enum CodingKeys: String, CodingKey {
        case turn, done, complaints
        case sessionId = "session_id"
    }
}

struct AddComplaintsRequest: Codable {
    let add: [String]
}

struct AddComplaintsResponse: Codable {
    struct Skipped: Codable, Hashable {
        let name: String
        let reason: String
    }

    let added: [String]
    let skipped: [Skipped]
    let complaints: [String]
    let done: Bool
    let turn: TurnDTO?
}

struct Timing: Codable, Hashable {
    let decodeMs: Int
    let modelMs: Int
    let serverMs: Int
    let audioSeconds: Double
    let uploadBytes: Int

    enum CodingKeys: String, CodingKey {
        case decodeMs = "decode_ms"
        case modelMs = "model_ms"
        case serverMs = "server_ms"
        case audioSeconds = "audio_seconds"
        case uploadBytes = "upload_bytes"
    }
}

struct Proposal: Codable, Hashable {
    let status: String          // "answered" | "unknown" | "declined" | "unclear"
    let transcript: String
    let selected: [Int]
    let values: [String: String]
    let otherFindings: [String]
    let valid: Bool
    let errors: [String]
    let timing: Timing?
    let modelVersion: String?
    /// Ayu complaints the patient mentioned that are not in the visit yet (the engine matched them).
    let suggestedComplaints: [String]?

    enum CodingKeys: String, CodingKey {
        case status, transcript, selected, values, valid, errors, timing
        case otherFindings = "other_findings"
        case modelVersion = "model_version"
        case suggestedComplaints = "suggested_complaints"
    }
}

struct ConfirmRequest: Codable {
    let action: String          // "answer" | "unknown" | "declined" | "skip" | "end"
    let selected: [Int]
    let values: [String: String]
    /// The number of the question this answers. With it the server saves a repeated confirm (a retry
    /// after a lost reply) only once and replies "already_saved". Left out of the JSON when nil.
    var turn: Int? = nil
}

struct ConfirmResponse: Codable {
    let result: String
    let source: String          // "model" when the health worker kept the model's answer
    let done: Bool
    let turn: TurnDTO?
}

struct RedFlag: Codable, Hashable {
    let flag: String
    let section: String?
    let kind: String
}

struct RecordDTO: Codable, Hashable {
    let section: String
    let key: String
    let promptEn: String
    let mode: String
    let depth: Int
    let status: String
    let selected: [String]
    let values: [String: String]
    let transcript: String?
    let otherFindings: [String]
    let source: String

    enum CodingKeys: String, CodingKey {
        case section, key, mode, depth, status, selected, values, transcript, source
        case promptEn = "prompt_en"
        case otherFindings = "other_findings"
    }
}

struct Patient: Codable, Hashable {
    let age: Double?
    let gender: String?
}

struct HandoffStats: Codable, Hashable {
    let questionsRecorded: Int
    let answeredByVoice: Int
    let acceptedFromModel: Int
    let setByHealthWorker: Int
    let modelMsMedian: Int?

    enum CodingKeys: String, CodingKey {
        case questionsRecorded = "questions_recorded"
        case answeredByVoice = "answered_by_voice"
        case acceptedFromModel = "accepted_from_model"
        case setByHealthWorker = "set_by_health_worker"
        case modelMsMedian = "model_ms_median"
    }
}

struct Handoff: Codable, Hashable {
    let done: Bool
    let patient: Patient?
    let language: String
    let complaints: [String]?
    let sections: [String]
    let structuredNote: String
    let redFlags: [RedFlag]
    let records: [RecordDTO]
    let stats: HandoffStats

    enum CodingKeys: String, CodingKey {
        case done, patient, language, complaints, sections, records, stats
        case structuredNote = "structured_note"
        case redFlags = "red_flags"
    }
}

struct HPIResponse: Codable, Hashable {
    let hpi: String
    let unsupportedNumbers: [String]
    let modelMs: Int
    let modelVersion: String?

    enum CodingKeys: String, CodingKey {
        case hpi
        case unsupportedNumbers = "unsupported_numbers"
        case modelMs = "model_ms"
        case modelVersion = "model_version"
    }
}

struct ExamplePatient: Codable, Hashable {
    let age: Double
    let sex: String
}

/// One Ayu complaint, with the protocol's own limits on who it applies to.
struct Complaint: Codable, Hashable, Identifiable {
    let name: String
    let label: LocalizedText
    let group: String
    let sex: String?            // "F" or "M" when the protocol is for one sex only
    let minAge: Double?         // years
    let maxAge: Double?
    let examplePatient: ExamplePatient?

    var id: String { name }

    enum CodingKeys: String, CodingKey {
        case name, label, group, sex
        case minAge = "min_age"
        case maxAge = "max_age"
        case examplePatient = "example_patient"
    }

    func fits(age: Double, sex patientSex: String) -> Bool {
        if let s = sex, s != patientSex { return false }
        if let lo = minAge, age < lo { return false }
        if let hi = maxAge, age > hi { return false }
        return true
    }

    /// "Women and girls, 8 years and older", "Children up to 2 years"... A minimum under one year
    /// is left out: the app's youngest patient is "under 1 year" anyway.
    var limitText: String? {
        var parts: [String] = []
        if let s = sex { parts.append(s == "F" ? "Women and girls" : "Men and boys") }
        let lo = (minAge ?? 0) >= 1 ? minAge : nil
        switch (lo, maxAge) {
        case let (lo?, hi?): parts.append("\(AgeText.short(lo)) to \(AgeText.short(hi))")
        case let (lo?, nil): parts.append("\(AgeText.short(lo)) and older")
        case let (nil, hi?): parts.append(parts.isEmpty && hi < 18 ? "Children up to \(AgeText.short(hi))"
                                                                   : "up to \(AgeText.short(hi))")
        default: break
        }
        return parts.isEmpty ? nil : parts.joined(separator: ", ")
    }
}

enum AgeText {
    /// Ages are whole years in the app; 0 means a baby under 1 year (sent to the server as 0.5).
    static func years(fromStepper age: Int) -> Double { age == 0 ? 0.5 : Double(age) }
    static func stepper(fromYears years: Double) -> Int { years < 1 ? 0 : Int(years.rounded()) }
    static func short(_ years: Double) -> String {
        if years < 1 { return "under 1 year" }
        let y = Int(years.rounded())
        return y == 1 ? "1 year" : "\(y) years"
    }
    static func patient(age: Int, sex: String) -> String {
        let who = sex == "F" ? "female" : "male"
        return age == 0 ? "under 1 year, \(who)" : "\(age), \(who)"
    }
}

struct LanguageOption: Codable, Hashable, Identifiable {
    let code: String
    let name: String

    var id: String { code }
}

struct AppConfig: Codable {
    let complaints: [Complaint]
    let languages: [LanguageOption]
    let backend: String?
    let modelVersion: String?

    enum CodingKeys: String, CodingKey {
        case complaints, languages, backend
        case modelVersion = "model_version"
    }
}

struct Health: Codable {
    let status: String
    let modelLoaded: Bool
    let backend: String?
    let modelVersion: String?
    let modelError: String?

    enum CodingKeys: String, CodingKey {
        case status, backend
        case modelLoaded = "model_loaded"
        case modelVersion = "model_version"
        case modelError = "model_error"
    }
}

/// One saved intake that demo mode replays.
struct DemoCase: Codable {
    struct Step: Codable {
        let proposal: Proposal?     // null when the question was skipped
        let added: AddComplaintsResponse?   // complaints the health worker added at this question
        let confirm: ConfirmResponse
    }

    let kind: String            // "scripted" (no model) or "recorded" (saved from the live model)
    let note: String
    let modelVersion: String?
    let complaint: String
    let age: Double?
    let sex: String?
    let start: StartResponse
    let steps: [Step]
    let handoff: Handoff
    let hpi: HPIResponse?

    enum CodingKeys: String, CodingKey {
        case kind, note, complaint, age, sex, start, steps, handoff, hpi
        case modelVersion = "model_version"
    }
}

/// Demo mode's saved intakes for one language, one per complaint
/// (Resources: DemoLibrary_en.json, _hi, _mr, _es; built by scripts/make_offline_demo.py).
struct DemoLibrary: Codable {
    let language: String
    let config: AppConfig
    let cases: [String: DemoCase]
}

enum Languages {
    static let all: [LanguageOption] = [
        LanguageOption(code: "en", name: "English"),
        LanguageOption(code: "hi", name: "हिन्दी"),
        LanguageOption(code: "mr", name: "मराठी"),
        LanguageOption(code: "es", name: "Español"),
    ]
    /// Voices for reading questions aloud, best first. iOS may not have a Marathi voice; Hindi reads
    /// Devanagari well enough. Spanish uses a Mexican voice, then any Spanish voice the phone has.
    static func speechCodes(_ lang: String) -> [String] {
        switch lang {
        case "hi": return ["hi-IN"]
        case "mr": return ["mr-IN", "hi-IN"]
        case "es": return ["es-MX", "es-US", "es-ES"]
        default: return ["en-IN", "en-US"]
        }
    }
}
