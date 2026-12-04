import SwiftUI
import UIKit

@main
struct AyuIntakeApp: App {
    @State private var model = IntakeViewModel()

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
            .safeAreaInset(edge: .top, spacing: 0) {
                PrototypeBanner(demo: vm.isDemo, recorded: vm.demoKind == "recorded")
            }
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
    }
}
