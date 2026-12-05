import SwiftUI

struct SettingsView: View {
    @Environment(\.dismiss) private var dismiss
    @AppStorage(Prefs.serverURL) private var serverURL = ""
    @AppStorage(Prefs.demoMode) private var demoMode = false
    @AppStorage(Prefs.readAloud) private var readAloud = false
    @State private var apiKey = Prefs.apiKeyValue
    @State private var testing = false
    @State private var testResult: String?
    @State private var testOK = false
    @State private var pasteNote: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Toggle("Demo mode", isOn: $demoMode)
                        .accessibilityIdentifier("demoModeToggle")
                } footer: {
                    Text("Replays a saved intake for any of the 96 complaints, stored inside the app. No server or network is needed. An orange DEMO MODE badge shows on every screen while it is on.")
                }

                Section {
                    // Typed as a URL and a one-time code, not a user name and password, so iOS does
                    // not offer to save the API key to Passwords (and iCloud). It lives only in this
                    // app's Keychain.
                    TextField("https://abc123-8000.proxy.runpod.net", text: $serverURL)
                        .textContentType(.URL)
                        .accessibilityIdentifier("serverURLField")
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    SecureField("API key", text: $apiKey)
                        .textContentType(.oneTimeCode)
                        .accessibilityIdentifier("apiKeyField")
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    PasteButton(payloadType: String.self) { strings in
                        let text = strings.first ?? ""
                        Task { @MainActor in applyPasted(text) }
                    }
                    if let n = pasteNote {
                        Text(n).font(.caption).foregroundStyle(.secondary)
                    }
                    Button {
                        Task { await test() }
                    } label: {
                        HStack {
                            Text("Test connection")
                            if testing {
                                Spacer()
                                ProgressView()
                            }
                        }
                    }
                    .disabled(testing || serverURL.isEmpty || apiKey.isEmpty)
                    .accessibilityIdentifier("testConnection")
                    if let r = testResult {
                        Label(r, systemImage: testOK ? "checkmark.circle.fill" : "xmark.octagon.fill")
                            .foregroundStyle(testOK ? Color.green : Color.red)
                            .font(.callout)
                            .accessibilityIdentifier("testResult")
                    }
                } header: {
                    Text("GPU server")
                } footer: {
                    Text("runpod/start_server.sh prints the URL, the key and a setup link with a QR code. Scan the QR code with the iPhone camera, or copy the link on your Mac and use Paste here.")
                }

                Section("Interview") {
                    Toggle("Read each question aloud", isOn: $readAloud)
                }

                Section("About") {
                    Text("Ayu voice intake is a research prototype built on synthetic data. It is not for clinical use. Recordings are sent to the server for one answer and are not stored by the app or the server.")
                        .font(.callout)
                    LabeledContent("Version", value: appVersion)
                }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        Keychain.save(apiKey, account: Prefs.apiKeyAccount)
                        dismiss()
                    }
                    .accessibilityIdentifier("settingsDone")
                }
            }
            .onChange(of: apiKey) {
                Keychain.save(apiKey, account: Prefs.apiKeyAccount)
            }
            .prototypeBanner(demo: demoMode)
        }
    }

    private var appVersion: String {
        let v = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "?"
        let b = Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? "?"
        return "\(v) (\(b))"
    }

    private func applyPasted(_ text: String) {
        if let link = SetupLink(text: text) {
            serverURL = link.server
            apiKey = link.key
            demoMode = false
            Keychain.save(link.key, account: Prefs.apiKeyAccount)
            pasteNote = "Filled in from the setup link."
        } else if text.lowercased().hasPrefix("http") {
            serverURL = text.trimmingCharacters(in: .whitespacesAndNewlines)
            pasteNote = "Pasted the server URL. Add the API key."
        } else {
            pasteNote = "That isn't a setup link. It starts with ayuintake://"
        }
    }

    private func test() async {
        testing = true
        testResult = nil
        defer { testing = false }
        do {
            let svc = try LiveService(baseURL: serverURL, apiKey: apiKey)
            let t0 = Date()
            let h = try await svc.health()
            let ms = Int(Date().timeIntervalSince(t0) * 1000)
            _ = try await svc.config()          // this one checks the API key
            if h.modelLoaded {
                testOK = true
                testResult = "Connected in \(ms) ms. Model: \(h.modelVersion ?? h.backend ?? "loaded")"
            } else {
                testOK = false
                testResult = "The server is up but the model is not loaded. \(h.modelError ?? "It may still be loading.")"
            }
        } catch {
            testOK = false
            testResult = error.localizedDescription
        }
    }
}
