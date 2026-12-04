import Foundation
import UIKit

/// Launch arguments for UI tests and screenshots. They only work in Debug builds; a Release build
/// ignores them.
///
///   -demo-mode           turn demo mode on (saved, like the Settings switch)
///   -reset-settings      first launch: no server URL, no API key, demo mode off, read-aloud off
///   -fake-microphone     record a short silent clip instead of using the microphone
///   -fast-demo           demo mode answers without its short pauses
///   -disable-animations  turn off UIKit animations
enum LaunchOptions {
    static let arguments = ProcessInfo.processInfo.arguments

    static func has(_ flag: String) -> Bool {
        #if DEBUG
        return arguments.contains(flag)
        #else
        return false
        #endif
    }

    static var fakeMicrophone: Bool { has("-fake-microphone") }
    static var fastDemo: Bool { has("-fast-demo") }

    /// Runs once at launch, before the first screen reads any setting.
    @MainActor
    static func apply() {
        if has("-reset-settings") {
            for key in [Prefs.serverURL, Prefs.demoMode, Prefs.readAloud] {
                UserDefaults.standard.removeObject(forKey: key)
            }
            Keychain.save("", account: Prefs.apiKeyAccount)
        }
        if has("-demo-mode") {
            UserDefaults.standard.set(true, forKey: Prefs.demoMode)
        }
        if has("-disable-animations") {
            UIView.setAnimationsEnabled(false)
        }
    }
}
