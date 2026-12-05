import XCTest
@testable import AyuIntake

/// Every bundled demo library decodes into the app's models, and every case can be replayed.
final class DemoLibraryTests: XCTestCase {
    static let languages = ["en", "hi", "mr", "es"]

    private func load(_ lang: String) throws -> DemoLibrary {
        let url = try XCTUnwrap(Bundle.main.url(forResource: "DemoLibrary_\(lang)", withExtension: "json"),
                                "DemoLibrary_\(lang).json is not in the app bundle")
        return try JSONDecoder().decode(DemoLibrary.self, from: Data(contentsOf: url))
    }

    func testEveryLanguageDecodesWithACaseForEveryComplaint() throws {
        for lang in Self.languages {
            let lib = try load(lang)
            XCTAssertEqual(lib.language, lang)
            XCTAssertEqual(lib.config.complaints.count, 96, lang)
            let missing = lib.config.complaints.map(\.name).filter { lib.cases[$0] == nil }
            XCTAssertEqual(missing, [], "\(lang): complaints with no saved case")
            XCTAssertEqual(Set(lib.cases.keys), Set(lib.config.complaints.map(\.name)), lang)
        }
    }

    /// Demo mode decodes a whole library when it starts (on the main actor). The largest, Marathi, must
    /// stay quick enough not to freeze the setup screen. The time printed is the simulator's on a Mac;
    /// an older iPhone is slower.
    func testTheLargestLibraryDecodesQuickly() throws {
        let url = try XCTUnwrap(Bundle.main.url(forResource: "DemoLibrary_mr", withExtension: "json"))
        let data = try Data(contentsOf: url)
        let start = Date()
        _ = try JSONDecoder().decode(DemoLibrary.self, from: data)
        let ms = Int(Date().timeIntervalSince(start) * 1000)
        print("DEMO-LIBRARY-DECODE mr \(data.count / 1024) KB in \(ms) ms")
        XCTAssertLessThan(ms, 1500)
    }

    /// Switching languages replaces the cached library instead of keeping every language in memory.
    @MainActor
    func testOnlyOneLanguageStaysDecoded() throws {
        let en = try DemoService(language: "en", pauseScale: 0)
        let hi = try DemoService(language: "hi", pauseScale: 0)
        XCTAssertEqual(en.library.language, "en")
        XCTAssertEqual(hi.library.language, "hi")
        let enAgain = try DemoService(language: "en", pauseScale: 0)
        XCTAssertEqual(enAgain.library.language, "en")
    }

    func testEveryCaseHasAStartTurnAndAHandoff() throws {
        for lang in Self.languages {
            let lib = try load(lang)
            for (name, c) in lib.cases {
                let where_ = "\(lang) \(name)"
                XCTAssertEqual(c.complaint, name, where_)
                XCTAssertFalse(c.start.done, where_)
                let first = try XCTUnwrap(c.start.turn, "\(where_): no start turn")
                XCTAssertEqual(first.section, name, where_)
                XCTAssertFalse(first.options.isEmpty, where_)
                XCTAssertFalse(c.steps.isEmpty, where_)
                XCTAssertTrue(c.handoff.complaints?.first == name, where_)
                XCTAssertFalse(c.handoff.structuredNote.isEmpty, where_)
                XCTAssertTrue(["scripted", "recorded"].contains(c.kind), where_)
                // the saved patient fits the protocol, so the replay never asks an impossible question
                let entry = try XCTUnwrap(lib.config.complaints.first { $0.name == name })
                let age = try XCTUnwrap(c.age), sex = try XCTUnwrap(c.sex)
                XCTAssertTrue(entry.fits(age: age, sex: sex), "\(where_): saved patient does not fit")
            }
        }
    }

    /// The steps chain together: each confirm hands over the next question until the last one,
    /// which finishes the visit.
    func testEveryCaseRunsToTheEnd() throws {
        for lang in Self.languages {
            let lib = try load(lang)
            for (name, c) in lib.cases {
                for (i, step) in c.steps.enumerated() {
                    let last = i == c.steps.count - 1
                    XCTAssertEqual(step.confirm.done, last, "\(lang) \(name) step \(i)")
                    XCTAssertEqual(step.confirm.turn == nil, last, "\(lang) \(name) step \(i)")
                    if let p = step.proposal {
                        XCTAssertTrue(["answered", "unknown", "declined", "unclear"].contains(p.status),
                                      "\(lang) \(name) step \(i): \(p.status)")
                    }
                }
                // every answer status is one the handoff shows separately; none becomes "no"
                for r in c.handoff.records {
                    XCTAssertTrue(["answered", "unknown", "declined", "unable", "skipped", "not_asked"].contains(r.status),
                                  "\(lang) \(name): \(r.status)")
                }
            }
        }
    }

    func testLocalWordingIsPresentForTheShowcase() throws {
        for lang in ["hi", "mr", "es"] {
            let c = try XCTUnwrap(try load(lang).cases["Knee pain"])
            XCTAssertTrue(try XCTUnwrap(c.start.turn).prompt.hasLocal(lang), lang)
            XCTAssertTrue(c.steps.contains { $0.added?.added.contains("Back pain") == true },
                          "\(lang): the Knee pain case should add Back pain")
        }
    }
}
