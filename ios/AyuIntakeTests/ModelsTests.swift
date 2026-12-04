import XCTest
@testable import AyuIntake

final class LocalizedTextTests: XCTestCase {
    func testFallsBackToEnglish() {
        let t = Fx.text("Knee pain", hi: "घुटने में दर्द")
        XCTAssertEqual(t.text("hi"), "घुटने में दर्द")
        XCTAssertEqual(t.text("mr"), "Knee pain")       // no Marathi: English
        XCTAssertEqual(t.text("es"), "Knee pain")
        XCTAssertEqual(t.text("en"), "Knee pain")
        XCTAssertEqual(t.text("xx"), "Knee pain")       // unknown language code
    }

    func testHasLocalOnlyForARealDifferentTranslation() {
        let t = Fx.text("Pain", hi: "दर्द", mr: "Pain", es: nil)
        XCTAssertTrue(t.hasLocal("hi"))
        XCTAssertFalse(t.hasLocal("mr"))                // same as English: nothing to show underneath
        XCTAssertFalse(t.hasLocal("es"))
        XCTAssertFalse(t.hasLocal("en"))
    }

    func testDecodesMissingLanguagesAsNil() throws {
        let t = try JSONDecoder().decode(LocalizedText.self, from: Data(#"{"en":"Cough","es":"Tos"}"#.utf8))
        XCTAssertEqual(t.text("es"), "Tos")
        XCTAssertNil(t.hi)
        XCTAssertEqual(t.text("hi"), "Cough")
    }
}

final class ComplaintTests: XCTestCase {
    private func complaint(sex: String? = nil, min: Double? = nil, max: Double? = nil) -> Complaint {
        Complaint(name: "X", label: Fx.text("X"), group: "other", sex: sex, minAge: min, maxAge: max, examplePatient: nil)
    }

    func testFitsChecksSexAndBothAgeLimitsInclusively() {
        let c = complaint(sex: "F", min: 10, max: 55)
        XCTAssertTrue(c.fits(age: 28, sex: "F"))
        XCTAssertTrue(c.fits(age: 10, sex: "F"))
        XCTAssertTrue(c.fits(age: 55, sex: "F"))
        XCTAssertFalse(c.fits(age: 9.9, sex: "F"))
        XCTAssertFalse(c.fits(age: 56, sex: "F"))
        XCTAssertFalse(c.fits(age: 28, sex: "M"))
        XCTAssertTrue(complaint().fits(age: 0.5, sex: "M"))
    }

    func testLimitText() {
        XCTAssertNil(complaint().limitText)
        XCTAssertEqual(complaint(sex: "F").limitText, "Women and girls")
        XCTAssertEqual(complaint(sex: "M").limitText, "Men and boys")
        XCTAssertEqual(complaint(max: 2).limitText, "Children up to 2 years")
        XCTAssertEqual(complaint(min: 0.003, max: 2).limitText, "Children up to 2 years")    // Excessive crying
        XCTAssertEqual(complaint(max: 60).limitText, "up to 60 years")
        XCTAssertEqual(complaint(sex: "M", max: 12).limitText, "Men and boys, up to 12 years")
        XCTAssertEqual(complaint(min: 12).limitText, "12 years and older")
        XCTAssertNil(complaint(min: 0.5).limitText)           // a minimum under a year adds nothing useful
        XCTAssertEqual(complaint(sex: "F", min: 10, max: 55).limitText, "Women and girls, 10 years to 55 years")
        XCTAssertEqual(complaint(min: 1, max: 1).limitText, "1 year to 1 year")
    }
}

final class AgeTextTests: XCTestCase {
    func testStepperAndYears() {
        XCTAssertEqual(AgeText.years(fromStepper: 0), 0.5)     // babies under 1 are sent as half a year
        XCTAssertEqual(AgeText.years(fromStepper: 7), 7)
        XCTAssertEqual(AgeText.stepper(fromYears: 0.3), 0)
        XCTAssertEqual(AgeText.stepper(fromYears: 0.99), 0)
        XCTAssertEqual(AgeText.stepper(fromYears: 1), 1)
        XCTAssertEqual(AgeText.stepper(fromYears: 28.6), 29)
    }

    func testText() {
        XCTAssertEqual(AgeText.short(0.5), "under 1 year")
        XCTAssertEqual(AgeText.short(1), "1 year")
        XCTAssertEqual(AgeText.short(2), "2 years")
        XCTAssertEqual(AgeText.patient(age: 0, sex: "M"), "under 1 year, male")
        XCTAssertEqual(AgeText.patient(age: 58, sex: "F"), "58, female")
    }
}

final class SetupLinkTests: XCTestCase {
    private func link(_ s: String) -> SetupLink? {
        guard let u = URL(string: s) else { return nil }
        return SetupLink(url: u)
    }

    func testParsesTheLinkPrintedByTheServerScripts() throws {
        // what scripts/print_setup_link.py prints
        let l = try XCTUnwrap(link("ayuintake://configure?url=https%3A%2F%2Fabc123-8000.proxy.runpod.net&key=Ab_c-12"))
        XCTAssertEqual(l.server, "https://abc123-8000.proxy.runpod.net")
        XCTAssertEqual(l.key, "Ab_c-12")
        XCTAssertNotNil(link("AYUINTAKE://configure?url=http%3A%2F%2F192.168.1.5%3A8000&key=k"))   // local Mac server
    }

    func testRefusesOtherSchemesHostsAndMissingParts() {
        XCTAssertNil(link("https://configure?url=https%3A%2F%2Fa.b&key=k"))
        XCTAssertNil(link("ayuintake://other?url=https%3A%2F%2Fa.b&key=k"))
        XCTAssertNil(link("ayuintake://configure?url=https%3A%2F%2Fa.b"))
        XCTAssertNil(link("ayuintake://configure?key=k"))
        XCTAssertNil(link("ayuintake://configure?url=&key=k"))
        XCTAssertNil(link("ayuintake://configure?url=https%3A%2F%2Fa.b&key="))
        XCTAssertNil(link("ayuintake://configure"))
    }

    func testRefusesMaliciousServerAddresses() {
        for bad in ["file%3A%2F%2F%2Fetc%2Fpasswd", "javascript%3Aalert(1)", "ftp%3A%2F%2Fa.b",
                    "https%3A%2F%2F", "https%3A%2F%2Fuser%3Apass%40evil.example", "not%20a%20url",
                    String(repeating: "a", count: 400)] {
            XCTAssertNil(link("ayuintake://configure?url=\(bad)&key=k"), bad)
        }
    }

    func testRefusesGarbledKeys() {
        XCTAssertNil(link("ayuintake://configure?url=https%3A%2F%2Fa.b&key=has%20space"))
        XCTAssertNil(link("ayuintake://configure?url=https%3A%2F%2Fa.b&key=line%0Abreak"))
        XCTAssertNil(link("ayuintake://configure?url=https%3A%2F%2Fa.b&key=%00"))
        XCTAssertNil(link("ayuintake://configure?url=https%3A%2F%2Fa.b&key=\(String(repeating: "k", count: 300))"))
        XCTAssertNil(link("ayuintake://configure?url=https%3A%2F%2Fa.b&key=%E0%A4%95"))   // non-ASCII
    }

    func testFindsTheLinkInPastedText() throws {
        let pasted = "Setup link: ayuintake://configure?url=https%3A%2F%2Fpod-8000.proxy.runpod.net&key=K1\nscan it"
        let l = try XCTUnwrap(SetupLink(text: pasted))
        XCTAssertEqual(l.server, "https://pod-8000.proxy.runpod.net")
        XCTAssertEqual(l.key, "K1")
        XCTAssertNotNil(SetupLink(text: "\"ayuintake://configure?url=https%3A%2F%2Fa.b&key=K\""))
        XCTAssertNil(SetupLink(text: "https://pod-8000.proxy.runpod.net"))
        XCTAssertNil(SetupLink(text: "ayuintake://"))
        XCTAssertNil(SetupLink(text: ""))
        XCTAssertNil(SetupLink(text: "ayuintake://configure?url=%%%&key=k"))     // garbled percent escapes
    }
}

final class APIErrorTests: XCTestCase {
    func testMessagesForCommonServerProblems() {
        XCTAssertEqual(APIError.server(401, "x").errorDescription, "The server refused the API key. Check it in Settings.")
        XCTAssertTrue(APIError.server(503, "").errorDescription!.contains("HTTP 503"))
        XCTAssertTrue(APIError.server(524, "").errorDescription!.contains("HTTP 524"))
        XCTAssertEqual(APIError.server(422, "option numbers must be between 1 and 3").errorDescription,
                       "option numbers must be between 1 and 3")
        XCTAssertEqual(APIError.server(500, "").errorDescription, "Server error (HTTP 500).")
        XCTAssertNotNil(APIError.notConfigured.errorDescription)
    }

    @MainActor
    func testServiceFactoryNeedsSettingsOutsideDemoMode() {
        XCTAssertThrowsError(try ServiceFactory.make(serverURL: " ", apiKey: "k", demoMode: false, language: "en"))
        XCTAssertThrowsError(try ServiceFactory.make(serverURL: "https://a.b", apiKey: "", demoMode: false, language: "en"))
        XCTAssertThrowsError(try ServiceFactory.make(serverURL: "ftp://x", apiKey: "k", demoMode: false, language: "en"))
        XCTAssertNoThrow(try ServiceFactory.make(serverURL: "https://a.b/", apiKey: "k", demoMode: false, language: "en"))
        XCTAssertNoThrow(try ServiceFactory.make(serverURL: "", apiKey: "", demoMode: true, language: "hi"))
    }
}
