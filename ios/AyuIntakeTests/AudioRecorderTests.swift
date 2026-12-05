import XCTest
@testable import AyuIntake

@MainActor
final class AudioRecorderTests: XCTestCase {
    func testLeftoverRecordingsAreDeletedAndOtherFilesKept() throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("rec-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        for name in ["answer-1.m4a", "answer-2.wav", "answer-notes.txt", "other.m4a"] {
            FileManager.default.createFile(atPath: dir.appendingPathComponent(name).path, contents: Data([1]))
        }
        AudioRecorder.removeLeftoverRecordings(in: dir)
        let left = try FileManager.default.contentsOfDirectory(atPath: dir.path).sorted()
        XCTAssertEqual(left, ["answer-notes.txt", "other.m4a"])
    }

    func testTheStandInMicrophoneMakesAValidWAV() {
        let wav = AudioRecorder.silentWAV(seconds: 1)
        XCTAssertEqual(wav.count, 44 + 16_000 * 2)
        XCTAssertEqual(String(decoding: wav.prefix(4), as: UTF8.self), "RIFF")
        XCTAssertEqual(String(decoding: wav[8..<16], as: UTF8.self), "WAVEfmt ")
    }

    func testSimulatedRecordingReturnsAudioAndStops() async throws {
        let rec = AudioRecorder(simulated: true)
        try rec.start()
        XCTAssertTrue(rec.isRecording)
        try await Task.sleep(nanoseconds: 200_000_000)
        let r = try XCTUnwrap(rec.stop())
        XCTAssertFalse(rec.isRecording)
        XCTAssertEqual(r.mimeType, "audio/wav")
        XCTAssertNil(rec.stop(), "a second stop has nothing to return")
    }
}
