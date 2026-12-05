import SwiftUI
import UIKit

@main
struct AyuIntakeApp: App {
    @State private var model: IntakeViewModel

    init() {
        LaunchOptions.apply()       // Debug-only test switches, before any setting is read
        _model = State(initialValue: IntakeViewModel())
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
        }
    }
}

struct RootView: View {
    @Environment(IntakeViewModel.self) private var vm
    @State private var showSettings = false
    @State private var pendingLink: SetupLink?
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        NavigationStack {
            Group {
                switch vm.phase {
                case .setup:
                    SetupView(showSettings: $showSettings)
                case .consent:
                    ConsentView()
                case .interview:
                    InterviewView()
                case .handoff:
                    HandoffView()
                }
            }
            // On each screen's content, not on the NavigationStack: an inset there hides the navigation
            // bar. Pushed screens (the complaint pickers) and sheets add the banner themselves.
            .prototypeBanner(demo: vm.isDemo, recorded: vm.demoKind == "recorded")
        }
        .sheet(isPresented: $showSettings, onDismiss: {
            Task { await vm.loadConfig() }
        }) {
            SettingsView()
        }
        .onOpenURL { url in
            pendingLink = SetupLink(url: url)
        }
        .alert("Connect to this server?",
               isPresented: Binding(get: { pendingLink != nil }, set: { if !$0 { pendingLink = nil } }),
               presenting: pendingLink) { link in
            Button("Connect") {
                link.apply()
                pendingLink = nil
                Task { await vm.loadConfig() }
            }
            Button("Cancel", role: .cancel) { pendingLink = nil }
        } message: { link in
            Text("\(link.server)\n\nThis turns demo mode off and saves the server's API key.")
        }
        .onAppear {
            // keep the screen awake during a live demo
            UIApplication.shared.isIdleTimerDisabled = true
        }
        .onChange(of: scenePhase) { _, phase in
            // iOS stops recording in the background, so throw the partial answer away and say so.
            if phase == .background { vm.recorder.appDidLeaveForeground() }
        }
    }
}
