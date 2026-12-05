import AVFoundation
import Foundation
import Observation

struct Recording {
    let data: Data
    let mimeType: String
    let seconds: TimeInterval
}

/// Records one answer at a time as AAC (.m4a), 16 kHz mono, which keeps uploads small on
/// cellular data. The server converts it with ffmpeg. The file is deleted as soon as it is read,
/// and also when recording is cancelled or interrupted.
@MainActor
@Observable
final class AudioRecorder {
    private(set) var isRecording = false
    private(set) var elapsed: TimeInterval = 0
    private(set) var level: Double = 0          // 0...1, for the pulsing mic button
    let maxSeconds: TimeInterval = 30           // the server rejects longer answers

    /// Called when the 30 second limit is reached.
    @ObservationIgnored var onLimitReached: (() -> Void)?
    /// Called when iOS takes the microphone away (a call, Siri, the app going to the background,
    /// the headset being unplugged). The partial recording has already been thrown away.
    @ObservationIgnored var onInterrupted: ((String) -> Void)?

    /// UI tests only: no microphone, a short silent clip instead (see LaunchOptions).
    @ObservationIgnored let simulated: Bool

    @ObservationIgnored private var recorder: AVAudioRecorder?
    @ObservationIgnored private var fileURL: URL?
    @ObservationIgnored private var mimeType = "audio/mp4"
    @ObservationIgnored private var meterTask: Task<Void, Never>?
    @ObservationIgnored private var simulatedStart: Date?
    /// Notification tokens. The recorder lives as long as the app, and the blocks hold it weakly.
    @ObservationIgnored private var observers: [NSObjectProtocol] = []

    init(simulated: Bool = false) {
        self.simulated = simulated
        Self.removeLeftoverRecordings()
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil,
                                            queue: .main) { [weak self] note in
            let began = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt)
                .flatMap(AVAudioSession.InterruptionType.init(rawValue:)) == .began
            guard began else { return }
            MainActor.assumeIsolated {
                self?.interrupt("Recording stopped because another app or a call took the microphone. Tap the mic to record again.")
            }
        })
        observers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil,
                                            queue: .main) { [weak self] note in
            let reason = (note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt)
                .flatMap(AVAudioSession.RouteChangeReason.init(rawValue:))
            guard reason == .oldDeviceUnavailable else { return }
            MainActor.assumeIsolated {
                self?.interrupt("Recording stopped because the headset or microphone was disconnected. Tap the mic to record again.")
            }
        })
    }

    static var permission: AVAudioApplication.recordPermission {
        AVAudioApplication.shared.recordPermission
    }

    nonisolated static func requestPermission() async -> Bool {
        await AVAudioApplication.requestRecordPermission()
    }

    func start() throws {
        cancel()
        if simulated {
            startSimulated()
            return
        }
        let session = AVAudioSession.sharedInstance()
        // No Bluetooth options on purpose: the patient answers into the iPhone. If the health worker
        // wears AirPods, recording through their microphone would capture the wrong person.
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
        try? FileManager.default.removeItem(at: aacURL)      // prepareToRecord may have created it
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
            try? FileManager.default.removeItem(at: wavURL)
            deactivateSession()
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

    private func startSimulated() {
        simulatedStart = Date()
        elapsed = 0
        level = 0
        isRecording = true
        meterTask = Task { @MainActor [weak self] in
            var phase = 0.0
            while !Task.isCancelled {
                guard let self, let t0 = self.simulatedStart else { return }
                phase += 0.7
                self.level = 0.35 + 0.3 * sin(phase)
                self.elapsed = Date().timeIntervalSince(t0)
                if self.elapsed >= self.maxSeconds {
                    self.onLimitReached?()
                    return
                }
                try? await Task.sleep(nanoseconds: 80_000_000)
            }
        }
    }

    /// Stops and returns the recording. The temporary file is deleted.
    func stop() -> Recording? {
        if simulated, let t0 = simulatedStart {
            let seconds = Date().timeIntervalSince(t0)
            finish()
            return Recording(data: Self.silentWAV(seconds: max(1, seconds)), mimeType: "audio/wav", seconds: seconds)
        }
        guard let rec = recorder, let url = fileURL else { return nil }
        let seconds = rec.currentTime
        rec.stop()
        finish()
        defer { try? FileManager.default.removeItem(at: url) }
        guard let data = try? Data(contentsOf: url), !data.isEmpty else { return nil }
        return Recording(data: data, mimeType: mimeType, seconds: seconds)
    }

    /// Deletes answer files left behind if the app was killed while recording. Every normal path
    /// (stop, cancel, interruption) deletes its own file.
    static func removeLeftoverRecordings(in dir: URL = FileManager.default.temporaryDirectory) {
        let fm = FileManager.default
        guard let names = try? fm.contentsOfDirectory(atPath: dir.path) else { return }
        for name in names where name.hasPrefix("answer-") && (name.hasSuffix(".m4a") || name.hasSuffix(".wav")) {
            try? fm.removeItem(at: dir.appendingPathComponent(name))
        }
    }

    /// A valid 16 kHz mono 16-bit WAV of silence, so the stand-in microphone also works against a
    /// real server (which decodes every upload with ffmpeg).
    static func silentWAV(seconds: Double) -> Data {
        let samples = Int(16_000 * seconds)
        var d = Data()
        func u32(_ v: UInt32) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        func u16(_ v: UInt16) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        d.append(contentsOf: Array("RIFF".utf8)); u32(UInt32(36 + samples * 2))
        d.append(contentsOf: Array("WAVEfmt ".utf8)); u32(16); u16(1); u16(1); u32(16_000); u32(32_000); u16(2); u16(16)
        d.append(contentsOf: Array("data".utf8)); u32(UInt32(samples * 2))
        d.append(Data(count: samples * 2))
        return d
    }

    /// Stops and throws the recording away.
    func cancel() {
        guard isRecording else { return }
        recorder?.stop()
        if let url = fileURL { try? FileManager.default.removeItem(at: url) }
        finish()
    }

    /// The app is going to the background: iOS would cut the recording off anyway.
    func appDidLeaveForeground() {
        interrupt("Recording stopped because the app left the screen. Tap the mic to record again.")
    }

    private func interrupt(_ message: String) {
        guard isRecording else { return }
        cancel()
        onInterrupted?(message)
    }

    private func finish() {
        meterTask?.cancel()
        meterTask = nil
        recorder = nil
        fileURL = nil
        simulatedStart = nil
        isRecording = false
        level = 0
        deactivateSession()
    }

    /// Hands the audio route back (for example to music the phone was playing).
    private func deactivateSession() {
        guard !simulated else { return }
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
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
