import SwiftUI
import UIKit

struct InterviewView: View {
    @Environment(IntakeViewModel.self) private var vm
    @State private var confirmEnd = false
    @State private var showAddComplaint = false
    @FocusState private var focusedOption: Int?

    var body: some View {
        @Bindable var vm = vm
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                if let t = vm.turn {
                    question(t)
                    if let p = vm.proposal {
                        ProposalCard(proposal: p, roundTripMs: vm.lastRoundTripMs, demo: vm.isDemo,
                                     saveAs: { action in Task { await vm.confirm(action) } })
                    }
                    if !vm.pendingSuggestions.isEmpty {
                        SuggestionCard(names: vm.pendingSuggestions, busy: vm.isBusy,
                                       add: { names in Task { await vm.addComplaints(names) } },
                                       dismiss: { vm.dismissSuggestions(vm.pendingSuggestions) })
                    }
                    Text(t.modeHint)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(.secondary)
                    FlowLayout(spacing: 10) {
                        ForEach(t.options) { o in
                            OptionChip(option: o, language: vm.language,
                                       isSelected: vm.selected.contains(o.num),
                                       suggested: vm.isSuggested(o.num)) {
                                vm.toggle(o)
                            }
                        }
                    }
                    valueFields
                }
                if let n = vm.notice {
                    Label(n, systemImage: "info.circle")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                }
                if let err = vm.error {
                    ErrorBanner(message: err, canRetry: vm.canRetry) {
                        Task { await vm.retry() }
                    }
                }
            }
            .padding()
        }
        .scrollDismissesKeyboard(.interactively)
        .safeAreaInset(edge: .bottom) {
            bottomBar
        }
        .navigationTitle(vm.turn.map { "Q\($0.number) · \($0.section)" } ?? "Interview")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button {
                    showAddComplaint = true
                } label: {
                    Label("Add a complaint", systemImage: "plus.circle")
                }
                .disabled(vm.isBusy || vm.isDemo)
                .accessibilityIdentifier("addComplaint")
            }
            ToolbarItem(placement: .topBarTrailing) {
                Button("End visit") { confirmEnd = true }
                    .tint(.red)
                    .disabled(vm.isBusy)
                    .accessibilityIdentifier("endVisit")
            }
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Done") { focusedOption = nil }
            }
        }
        .confirmationDialog("End the visit now?", isPresented: $confirmEnd, titleVisibility: .visible) {
            Button("End visit", role: .destructive) {
                Task { await vm.confirm(.end) }
            }
        } message: {
            Text("Questions not reached yet are marked \"not asked\" in the handoff.")
        }
        .sheet(isPresented: $showAddComplaint) {
            NavigationStack {
                ComplaintPickerView(title: "Add a complaint", complaints: vm.config?.complaints ?? [],
                                    language: vm.language, ageYears: vm.ageYears, sex: vm.sex,
                                    exclude: Set(vm.visitComplaints), refits: false) { c in
                    Task { await vm.addComplaints([c.name]) }
                }
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Cancel") { showAddComplaint = false }
                    }
                }
            }
        }
        .alert("Microphone access is off", isPresented: $vm.micDenied) {
            Button("Open Settings") {
                if let url = URL(string: UIApplication.openSettingsURLString) {
                    UIApplication.shared.open(url)
                }
            }
            Button("OK", role: .cancel) {}
        } message: {
            Text("Allow the microphone for Ayu Intake in Settings, or tap the answers instead.")
        }
    }

    private func question(_ t: TurnDTO) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            if vm.visitComplaints.count > 1 {
                Text("This visit: " + vm.visitComplaints.joined(separator: " → "))
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(Color.accentColor)
            }
            HStack {
                Text("\(t.remainingQueued) more queued")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                if !t.required {
                    Text("· optional").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Button {
                    vm.speakQuestion()
                } label: {
                    Label("Read aloud", systemImage: "speaker.wave.2.fill")
                        .labelStyle(.iconOnly)
                        .font(.title3)
                }
                .accessibilityLabel("Read the question aloud")
            }
            Text(t.prompt.text(vm.language))
                .font(.title2.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("question.\(t.number)")
            if t.prompt.hasLocal(vm.language) {
                Text(t.prompt.en)
                    .font(.body)
                    .foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder
    private var valueFields: some View {
        ForEach(vm.valueOptions) { o in
            VStack(alignment: .leading, spacing: 6) {
                Text(o.label.text(vm.language) + (o.label.hasLocal(vm.language) ? " · \(o.label.en)" : ""))
                    .font(.subheadline.weight(.semibold))
                TextField(placeholder(o.inputType), text: Binding(
                    get: { vm.values[o.num] ?? "" },
                    set: { vm.values[o.num] = $0 }
                ))
                .font(.title3)
                .textFieldStyle(.roundedBorder)
                .keyboardType(o.inputType == "number" ? .numbersAndPunctuation : .default)
                .autocorrectionDisabled()
                .focused($focusedOption, equals: o.num)
                .submitLabel(.done)
                .accessibilityIdentifier("valueField.\(o.num)")
            }
        }
    }

    private func placeholder(_ type: String?) -> String {
        switch type {
        case "duration": return "e.g. 3 days, 2-3 weeks"
        case "number": return "a number"
        case "date": return "e.g. 12 Nov 2026"
        default: return "what the patient said"
        }
    }

    private var bottomBar: some View {
        VStack(spacing: 10) {
            if vm.aiConsent {
                MicButton(recording: vm.recorder.isRecording,
                          thinking: vm.busy == .listening,
                          level: vm.recorder.level,
                          elapsed: vm.recorder.elapsed,
                          disabled: vm.isBusy) {
                    Task { await vm.micTapped() }
                }
            } else {
                Label("Patient said no to AI. Tap the answers.", systemImage: "hand.tap")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }

            Button {
                focusedOption = nil
                Task { await vm.confirm(.answer) }
            } label: {
                HStack {
                    if vm.busy == .saving || vm.busy == .finishing {
                        ProgressView().tint(.white)
                    }
                    Text("Save answer")
                }
                .font(.headline)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 6)
            }
            .buttonStyle(.borderedProminent)
            .disabled(!vm.canSave)
            .accessibilityIdentifier("saveAnswer")

            HStack(spacing: 8) {
                secondary("Doesn't know", "questionmark.circle", .unknown)
                secondary("Declined", "hand.raised", .declined)
                secondary("Skip", "forward", .skip)
            }
        }
        .padding(.horizontal)
        .padding(.top, 8)
        .padding(.bottom, 4)
        .background(.bar)
    }

    private func secondary(_ title: String, _ icon: String, _ action: ConfirmAction) -> some View {
        Button {
            focusedOption = nil
            Task { await vm.confirm(action) }
        } label: {
            Label(title, systemImage: icon)
                .font(.subheadline)
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.bordered)
        .disabled(vm.isBusy || vm.recorder.isRecording)
        .accessibilityIdentifier("action.\(action.rawValue)")
    }
}

struct ProposalCard: View {
    let proposal: Proposal
    let roundTripMs: Int?
    let demo: Bool
    let saveAs: (ConfirmAction) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(title, systemImage: icon)
                .font(.headline)
                .foregroundStyle(tint)
            if !proposal.transcript.isEmpty {
                Text("Heard: “\(proposal.transcript)”")
                    .italic()
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(explanation)
                .font(.callout)
                .foregroundStyle(.secondary)
            if proposal.status == "unknown" || proposal.status == "declined" {
                Button(proposal.status == "unknown" ? "Save as doesn't know" : "Save as declined") {
                    saveAs(proposal.status == "unknown" ? .unknown : .declined)
                }
                .buttonStyle(.bordered)
                .accessibilityIdentifier("proposal.saveAs")
            }
            if !proposal.valid && !proposal.errors.isEmpty {
                Label("The model's answer didn't fit this question (\(proposal.errors.joined(separator: "; "))). Tap the right answer.",
                      systemImage: "exclamationmark.triangle")
                    .font(.callout)
                    .foregroundStyle(.orange)
            }
            if !proposal.otherFindings.isEmpty {
                Text("Also mentioned: " + proposal.otherFindings.joined(separator: "; "))
                    .font(.callout)
            }
            Text(footer)
                .font(.caption)
                .foregroundStyle(.secondary)
                .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(tint.opacity(0.08))
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("proposalCard")
    }

    private var title: String {
        switch proposal.status {
        case "answered": return "Suggested answer"
        case "unknown": return "Patient doesn't know"
        case "declined": return "Patient declined"
        default: return "No clear answer"
        }
    }

    private var icon: String {
        switch proposal.status {
        case "answered": return "sparkles"
        case "unknown": return "questionmark.circle"
        case "declined": return "hand.raised"
        default: return "ear.trianglebadge.exclamationmark"
        }
    }

    private var tint: Color {
        switch proposal.status {
        case "answered": return .accentColor
        case "unknown": return .blue
        case "declined": return .purple
        default: return .orange
        }
    }

    private var explanation: String {
        switch proposal.status {
        case "answered": return "Selected below. Check it, fix it if needed, then save."
        case "unknown", "declined": return "Save it as heard, or tap a different answer below."
        default: return "Ask again, or tap the answer yourself."
        }
    }

    private var footer: String {
        if demo { return "Demo: saved answer, not live" }
        var parts: [String] = []
        if let t = proposal.timing {
            parts.append("model \(t.modelMs) ms")
            parts.append(String(format: "%.1f s audio", t.audioSeconds))
            parts.append("\(t.uploadBytes / 1024) KB")
        }
        if let rt = roundTripMs { parts.append("round trip \(rt) ms") }
        return parts.joined(separator: " · ")
    }
}
