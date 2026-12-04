import Foundation
import Security

/// UserDefaults keys. The API key is kept in the Keychain, not in UserDefaults.
enum Prefs {
    static let serverURL = "serverURL"
    static let demoMode = "demoMode"
    static let readAloud = "readAloud"
    static let apiKeyAccount = "ayu-api-key"

    static var serverURLValue: String { UserDefaults.standard.string(forKey: serverURL) ?? "" }
    static var demoModeValue: Bool { UserDefaults.standard.bool(forKey: demoMode) }
    static var readAloudValue: Bool { UserDefaults.standard.bool(forKey: readAloud) }
    static var apiKeyValue: String { Keychain.read(apiKeyAccount) }
}

enum Keychain {
    private static let service = "AyuIntake"

    static func read(_ account: String) -> String {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var out: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &out) == errSecSuccess, let data = out as? Data else {
            return ""
        }
        return String(decoding: data, as: UTF8.self)
    }

    static func save(_ value: String, account: String) {
        let base: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(base as CFDictionary)
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        var add = base
        add[kSecValueData as String] = Data(trimmed.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        SecItemAdd(add as CFDictionary, nil)
    }
}

/// A setup link printed by runpod/start_server.sh, as text or a QR code:
///   ayuintake://configure?url=https%3A%2F%2Fabc123-8000.proxy.runpod.net&key=XXXX
struct SetupLink: Identifiable, Equatable {
    let id = UUID()
    let server: String
    let key: String

    /// Accepts only ayuintake://configure with an http(s) server address that has a host, and a key
    /// of printable characters. Anything else (another scheme, a file: or javascript: address,
    /// a key with spaces or control characters, very long values) is refused.
    init?(url: URL) {
        guard url.scheme?.lowercased() == "ayuintake",
              let comps = URLComponents(url: url, resolvingAgainstBaseURL: false),
              comps.host?.lowercased() == "configure" else { return nil }
        let items = comps.queryItems ?? []
        guard let s = items.first(where: { $0.name == "url" })?.value?.trimmingCharacters(in: .whitespaces),
              let k = items.first(where: { $0.name == "key" })?.value,
              Self.isServerURL(s), Self.isKey(k) else { return nil }
        server = s
        key = k
    }

    static func isServerURL(_ s: String) -> Bool {
        guard s.count <= 300, let u = URL(string: s), let scheme = u.scheme?.lowercased(),
              scheme == "https" || scheme == "http", let host = u.host, !host.isEmpty,
              u.user == nil, u.password == nil else { return false }
        return true
    }

    static func isKey(_ k: String) -> Bool {
        !k.isEmpty && k.count <= 200 && k.unicodeScalars.allSatisfy { $0.isASCII && $0.value > 0x20 && $0.value < 0x7F }
    }

    /// Finds a setup link anywhere in pasted text.
    init?(text: String) {
        guard let range = text.range(of: "ayuintake://") else { return nil }
        let tail = text[range.lowerBound...]
        let link = tail.prefix { !$0.isWhitespace && $0 != "\"" && $0 != "'" }
        guard let url = URL(string: String(link)) else { return nil }
        self.init(url: url)
    }

    func apply() {
        UserDefaults.standard.set(server, forKey: Prefs.serverURL)
        UserDefaults.standard.set(false, forKey: Prefs.demoMode)
        Keychain.save(key, account: Prefs.apiKeyAccount)
    }

    static func == (a: SetupLink, b: SetupLink) -> Bool { a.id == b.id }
}
