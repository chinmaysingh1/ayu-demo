import AVFoundation
import Foundation
import Observation

struct Recording {
    let data: Data
    let mimeType: String
    let seconds: TimeInterval
}

/// Records one answer at a time as AAC (.m4a), 16 kHz mono, which keeps uploads small on
/// cellular data. The server converts it with ffmpeg. The file is deleted as soon as it is read.
@MainActor
@Observable
final class AudioRecorder {
    private(set) var isRecording = false
    private(set) var elapsed: TimeInterval = 0
    private(set) var level: Double = 0          // 0...1, for the pulsing mic button
    let maxSeconds: TimeInterval = 30           // the server rejects longer answers

    /// Called when the 30 second limit is reached.
    @ObservationIgnored var onLimitReached: (() -> Void)?

    @ObservationIgnored private var recorder: AVAudioRecorder?
    @ObservationIgnored private var fileURL: URL?
    @ObservationIgnored private var mimeType = "audio/mp4"
    @ObservationIgnored private var meterTask: Task<Void, Never>?

    static var permission: AVAudioApplication.recordPermission {
        AVAudioApplication.shared.recordPermission
    }

    nonisolated static func requestPermission() async -> Bool {
        await AVAudioApplication.requestRecordPermission()
    }

    func start() throws {
        cancel()
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker])
        try session.setActive(true)

        let dir = FileManager.default.temporaryDirectory
        let aacURL = dir.appendingPathComponent("answer-\(UUID().uuidString).m4a")
        let aac: [String: Any] = [
            AVFormatIDKey: Int(kAudioFormatMPEG4AAC),
            AVSampleRateKey: 16_000.0,
            AVNumberOfChannelsKey: 1,
            AVEncoderAudioQualityKey: AVAudioQuality.high.rawValue,
        ]
        if let rec = try? AVAudioRecorder(url: aacURL, settings: aac), rec.prepareToRecord(), rec.record() {
            use(rec, url: aacURL, mime: "audio/mp4")
            return
        }
        // Fallback: uncompressed 16-bit WAV (larger, but always supported).
        let wavURL = dir.appendingPathComponent("answer-\(UUID().uuidString).wav")
        let wav: [String: Any] = [
            AVFormatIDKey: Int(kAudioFormatLinearPCM),
            AVSampleRateKey: 16_000.0,
            AVNumberOfChannelsKey: 1,
            AVLinearPCMBitDepthKey: 16,
            AVLinearPCMIsFloatKey: false,
            AVLinearPCMIsBigEndianKey: false,
        ]
        let rec = try AVAudioRecorder(url: wavURL, settings: wav)
        guard rec.prepareToRecord(), rec.record() else {
            throw NSError(domain: "AyuIntake", code: 1,
                          userInfo: [NSLocalizedDescriptionKey: "The microphone could not start recording."])
        }
        use(rec, url: wavURL, mime: "audio/wav")
    }

    private func use(_ rec: AVAudioRecorder, url: URL, mime: String) {
        rec.isMeteringEnabled = true
        recorder = rec
        fileURL = url
        mimeType = mime
        elapsed = 0
        level = 0
        isRecording = true
        meterTask = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                guard let self, let r = self.recorder, r.isRecording else { return }
                r.updateMeters()
                let db = Double(r.averagePower(forChannel: 0))        // about -60 (quiet) to 0 (loud)
                self.level = max(0, min(1, (db + 50) / 45))
                self.elapsed = r.currentTime
                if r.currentTime >= self.maxSeconds {
                    self.onLimitReached?()
                    return
                }
                try? await Task.sleep(nanoseconds: 80_000_000)
            }
        }
    }

    /// Stops and returns the recording. The temporary file is deleted.
    func stop() -> Recording? {
        guard let rec = recorder, let url = fileURL else { return nil }
        let seconds = rec.currentTime
        rec.stop()
        finish()
        defer { try? FileManager.default.removeItem(at: url) }
        guard let data = try? Data(contentsOf: url), !data.isEmpty else { return nil }
        return Recording(data: data, mimeType: mimeType, seconds: seconds)
    }

    /// Stops and throws the recording away.
    func cancel() {
        guard let rec = recorder else { return }
        rec.stop()
        if let url = fileURL { try? FileManager.default.removeItem(at: url) }
        finish()
    }

    private func finish() {
        meterTask?.cancel()
        meterTask = nil
        recorder = nil
        fileURL = nil
        isRecording = false
        level = 0
    }
}

/// Reads a question aloud with the iPhone's built-in voices (runs on the phone, nothing is sent).
@MainActor
final class Speaker {
    private let synth = AVSpeechSynthesizer()

    func speak(_ text: String, language: String) {
        synth.stopSpeaking(at: .immediate)
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker])
        try? session.setActive(true)
        let u = AVSpeechUtterance(string: text)
        u.voice = Languages.speechCodes(language).lazy.compactMap { AVSpeechSynthesisVoice(language: $0) }.first
        u.rate = AVSpeechUtteranceDefaultSpeechRate * 0.95
        synth.speak(u)
    }

    func stop() {
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
    }
}
