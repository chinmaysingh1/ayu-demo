import SwiftUI
import UIKit

struct InterviewView: View {
    @Environment(IntakeViewModel.self) private var vm
    @State private var confirmEnd = false
    @State private var showAddComplaint = false
    @FocusState private var focusedOption: Int?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        @Bindable var vm = vm
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    if let t = vm.turn {
                        question(t)
                        if let p = vm.proposal {
                            ProposalCard(proposal: p, roundTripMs: vm.lastRoundTripMs, demo: vm.isDemo,
                                         saveAs: { action in Task { await vm.confirm(action) } })
                        }
                        if !vm.pendingSuggestions.isEmpty {
                            SuggestionCard(names: vm.pendingSuggestions, busy: vm.isBusy || vm.recorder.isRecording,
                                           add: { names in Task { await vm.addComplaints(names) } },
                                           dismiss: { vm.dismissSuggestions(vm.pendingSuggestions) })
                                .id("suggestions")
                        }
                        // A question with a single value to type needs no chip to pick it.
                        if !(t.mode == "value" && t.options.count == 1) {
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
                        }
                        valueFields
                    } else if vm.error == nil {
                        // between the last answer and the handoff
                        HStack(spacing: 10) {
                            ProgressView()
                            Text("Preparing the handoff…").foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, minHeight: 120)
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
                        .id("error")
                    }
                }
                .padding()
            }
            // New suggestions and errors can land below the fold: bring them into view.
            .onChange(of: vm.pendingSuggestions) { _, names in
                if !names.isEmpty { withAnimation { proxy.scrollTo("suggestions", anchor: .bottom) } }
            }
            .onChange(of: vm.error) { _, err in
                if err != nil { withAnimation { proxy.scrollTo("error", anchor: .bottom) } }
            }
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
                .disabled(vm.isBusy || vm.isDemo || vm.recorder.isRecording)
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
                .prototypeBanner(demo: vm.isDemo, recorded: vm.demoKind == "recorded")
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
                        .frame(minWidth: 44, minHeight: 44)
                }
                .accessibilityLabel("Read the question aloud")
            }
            Text(t.prompt.text(vm.language))
                .font(.title2.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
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
                    set: { vm.values[o.num] = String($0.prefix(IntakeViewModel.maxValueLength)) }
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

    /// Mic and Save sit side by side at the bottom, where a thumb reaches them. While the keyboard is
    /// up only Save stays, so the field being typed in is not covered.
    private var bottomBar: some View {
        VStack(spacing: 8) {
            if vm.aiConsent {
                if focusedOption == nil {
                    MicStatus(recording: vm.recorder.isRecording, thinking: vm.busy == .listening,
                              elapsed: vm.recorder.elapsed)
                        .dynamicTypeSize(...DynamicTypeSize.accessibility1)
                }
            } else {
                Label("Patient said no to AI. Tap the answers.", systemImage: "hand.tap")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            HStack(spacing: 12) {
                if vm.aiConsent && focusedOption == nil {
                    MicButton(recording: vm.recorder.isRecording,
                              thinking: vm.busy == .listening,
                              level: vm.recorder.level,
                              disabled: vm.isBusy,
                              size: dynamicTypeSize.isAccessibilitySize ? 60 : 68) {
                        Task { await vm.micTapped() }
                    }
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
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                    }
                    .font(.headline)
                    .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(.borderedProminent)
                .disabled(!vm.canSave)
                .accessibilityIdentifier("saveAnswer")
                if dynamicTypeSize.isAccessibilitySize && focusedOption == nil {
                    otherAnswersMenu
                }
            }
            if !dynamicTypeSize.isAccessibilitySize && focusedOption == nil {
                HStack(spacing: 8) {
                    ForEach(Self.otherActions, id: \.action) { a in
                        secondary(a.title, a.icon, a.action)
                    }
                }
            }
        }
        .padding(.horizontal)
        .padding(.top, 8)
        .padding(.bottom, 4)
        .background(.bar)
    }

    /// Doesn't know, Declined and Skip in one menu, for the largest text sizes, where three buttons
    /// in a row cannot fit their words. They stay three different statuses, never merged into "no".
    private var otherAnswersMenu: some View {
        Menu {
            ForEach(Self.otherActions, id: \.action) { a in
                Button { pick(a.action) } label: { Label(a.title, systemImage: a.icon) }
                    .accessibilityIdentifier("action.\(a.action.rawValue)")
            }
        } label: {
            Image(systemName: "ellipsis.circle")
                .font(.title2)
                .frame(minWidth: 44, minHeight: 44)
        }
        .disabled(vm.isBusy || vm.recorder.isRecording)
        .accessibilityLabel("Doesn't know, declined or skip")
        .accessibilityIdentifier("otherAnswers")
    }

    private static let otherActions: [(title: String, icon: String, action: ConfirmAction)] = [
        ("Doesn't know", "questionmark.circle", .unknown),
        ("Declined", "hand.raised", .declined),
        ("Skip", "forward", .skip),
    ]

    private func pick(_ action: ConfirmAction) {
        focusedOption = nil
        Task { await vm.confirm(action) }
    }

    private func secondary(_ title: String, _ icon: String, _ action: ConfirmAction) -> some View {
        Button {
            pick(action)
        } label: {
            // icon and title when they fit on one line, the title alone when they do not
            ViewThatFits(in: .horizontal) {
                Label(title, systemImage: icon).lineLimit(1)
                Text(title).lineLimit(1)
                Text(title).lineLimit(2).minimumScaleFactor(0.8)
            }
            .font(.subheadline)
            .frame(maxWidth: .infinity, minHeight: 36)
        }
        .buttonStyle(.bordered)
        .disabled(vm.isBusy || vm.recorder.isRecording)
        .accessibilityLabel(title)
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
