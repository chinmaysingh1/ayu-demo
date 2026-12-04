import XCTest
@testable import AyuIntake

@MainActor
final class DemoServiceTests: XCTestCase {
    private func service(_ lang: String = "en") throws -> DemoService {
        try DemoService(language: lang, pauseScale: 0)
    }

    private func start(_ svc: DemoService, _ name: String) async throws -> StartResponse {
        try await svc.start(StartRequest(complaints: [name], age: 58, sex: "F", language: "en", includeHistory: false))
    }

    func testConfigListsEveryComplaintWithASavedCase() async throws {
        let svc = try service()
        let cfg = try await svc.config()
        XCTAssertEqual(cfg.complaints.count, 96)
        XCTAssertEqual(cfg.backend, "demo")
        XCTAssertTrue(svc.isDemo)
        let health = try await svc.health()
        XCTAssertTrue(health.modelLoaded)
    }

    /// Replays a whole saved case: every answer and confirm comes back as saved, in order.
    func testReplaysACaseFromStartToHandoff() async throws {
        for lang in ["en", "hi", "mr", "es"] {
            let svc = try service(lang)
            let saved = try XCTUnwrap(svc.demoCase("Cough"))
            let first = try await start(svc, "Cough")
            XCTAssertEqual(first.turn, saved.start.turn)
            var turn = first.turn
            var n = 0
            while turn != nil {
                let p = try await svc.answer(sessionId: "demo", audio: Data(), mimeType: "audio/mp4")
                if let expected = saved.steps[n].proposal { XCTAssertEqual(p, expected) }
                // the replay ignores what was tapped: the saved next question always comes back
                let r = try await svc.confirm(sessionId: "demo", request: ConfirmRequest(action: "skip", selected: [], values: [:]))
                XCTAssertEqual(r.turn, saved.steps[n].confirm.turn, "\(lang) step \(n)")
                turn = r.turn
                n += 1
            }
            XCTAssertEqual(n, saved.steps.count, lang)
            let h = try await svc.handoff(sessionId: "demo")
            XCTAssertEqual(h, saved.handoff)
        }
    }

    func testAddComplaintsReturnsTheSavedAdditionAtThatQuestionOnly() async throws {
        let svc = try service()
        let saved = try XCTUnwrap(svc.demoCase("Knee pain"))
        let at = try XCTUnwrap(saved.steps.firstIndex { $0.added != nil })
        _ = try await start(svc, "Knee pain")
        // before the saved question, adding is refused with a reason
        let early = try await svc.addComplaints(sessionId: "demo", names: ["Back pain"])
        if at > 0 {
            XCTAssertEqual(early.added, [])
            XCTAssertEqual(early.skipped.map(\.name), ["Back pain"])
            XCTAssertEqual(early.complaints, ["Knee pain"])
        }
        for _ in 0..<at {
            _ = try await svc.confirm(sessionId: "demo", request: ConfirmRequest(action: "answer", selected: [1], values: [:]))
        }
        let r = try await svc.addComplaints(sessionId: "demo", names: ["Back pain"])
        XCTAssertEqual(r.added, ["Back pain"])
        XCTAssertEqual(r.complaints, ["Knee pain", "Back pain"])
        XCTAssertNotNil(r.turn)
    }

    func testEndFinishesTheReplay() async throws {
        let svc = try service()
        _ = try await start(svc, "Cough")
        let r = try await svc.confirm(sessionId: "demo", request: ConfirmRequest(action: "end", selected: [], values: [:]))
        XCTAssertTrue(r.done)
        XCTAssertNil(r.turn)
        XCTAssertEqual(r.result, "ended")
        // answering after the end gives a clear "nothing saved" instead of crashing
        let p = try await svc.answer(sessionId: "demo", audio: Data(), mimeType: "audio/mp4")
        XCTAssertEqual(p.status, "unclear")
    }

    func testErrors() async throws {
        let svc = try service()
        do {
            _ = try await svc.answer(sessionId: "demo", audio: Data(), mimeType: "audio/mp4")
            XCTFail("answer before start should fail")
        } catch {}
        do {
            _ = try await start(svc, "Not a complaint")
            XCTFail("unknown complaint should fail")
        } catch {
            XCTAssertTrue(error.localizedDescription.contains("Not a complaint"))
        }
        _ = try await start(svc, "Cough")
        do {
            _ = try await svc.hpi(sessionId: "demo")       // scripted cases have no HPI
            XCTFail("scripted case has no HPI")
        } catch {}
    }

    func testAnUnknownLanguageFallsBackToEnglish() throws {
        let svc = try DemoService(language: "xx", pauseScale: 0)
        XCTAssertEqual(svc.library.language, "en")
    }

    func testCancellingAReplayCallThrows() async throws {
        let svc = try DemoService(language: "en", pauseScale: 1)
        let task = Task { try await self.start(svc, "Cough") }
        task.cancel()
        do {
            _ = try await task.value
            XCTFail("a cancelled call should throw, like a cancelled network request")
        } catch {
            XCTAssertTrue(error is CancellationError)
        }
    }
}
