import SwiftUI

struct SetupView: View {
    @Environment(IntakeViewModel.self) private var vm
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Binding var showSettings: Bool

    var body: some View {
        @Bindable var vm = vm
        Form {
            Section {
                connectionRow
            }

            Section("Patient's language") {
                if dynamicTypeSize.isAccessibilitySize {
                    // four segments do not fit at the largest text sizes
                    Picker("Language", selection: $vm.language) {
                        ForEach(Languages.all) { lang in
                            Text(lang.name).tag(lang.code)
                        }
                    }
                    .pickerStyle(.menu)
                    .accessibilityIdentifier("languagePicker")
                } else {
                    Picker("Language", selection: $vm.language) {
                        ForEach(Languages.all) { lang in
                            Text(lang.name).tag(lang.code)
                        }
                    }
                    .pickerStyle(.segmented)
                    .listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets())
                }
            }

            Section {
                NavigationLink {
                    ComplaintPickerView(title: "Main complaint", complaints: vm.config?.complaints ?? [],
                                        language: vm.language, ageYears: vm.ageYears, sex: vm.sex,
                                        exclude: [], refits: true) { c in
                        vm.chooseComplaint(c)
                    }
                    .prototypeBanner(demo: vm.isDemo, recorded: vm.demoKind == "recorded")
                } label: {
                    LabeledContent("Main complaint", value: complaintTitle(vm.complaint))
                }
                .disabled(vm.config == nil)
                .accessibilityIdentifier("mainComplaint")

                if !vm.isDemo {
                    ForEach(vm.extraComplaints, id: \.self) { name in
                        LabeledContent("Then ask about", value: complaintTitle(name))
                    }
                    .onDelete { offsets in
                        vm.extraComplaints.remove(atOffsets: offsets)
                    }
                    NavigationLink {
                        ComplaintPickerView(title: "Also ask about", complaints: vm.config?.complaints ?? [],
                                            language: vm.language, ageYears: vm.ageYears, sex: vm.sex,
                                            exclude: Set(vm.selectedComplaints), refits: false) { c in
                            vm.addExtraComplaint(c)
                        }
                        .prototypeBanner(demo: vm.isDemo, recorded: vm.demoKind == "recorded")
                    } label: {
                        Label("Also ask about another complaint", systemImage: "plus.circle")
                    }
                    .disabled(vm.config == nil)
                }

                Stepper(value: $vm.age, in: 0...110) {
                    LabeledContent("Age", value: vm.age == 0 ? "Under 1 year" : "\(vm.age)")
                }
                .disabled(vm.isDemo)

                Group {
                    if dynamicTypeSize.isAccessibilitySize {
                        Picker("Sex", selection: $vm.sex) {
                            Text("Female").tag("F")
                            Text("Male").tag("M")
                        }
                        .pickerStyle(.menu)
                    } else {
                        Picker("Sex", selection: $vm.sex) {
                            Text("Female").tag("F")
                            Text("Male").tag("M")
                        }
                        .pickerStyle(.segmented)
                    }
                }
                .disabled(vm.isDemo)

                Toggle("Also ask past and family history", isOn: $vm.includeHistory)
                    .disabled(vm.isDemo)
            } header: {
                Text("Patient")
            } footer: {
                patientFooter
            }
        }
        // Start stays in reach at the bottom, however long the form gets on a small phone or at large text.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            Button {
                vm.phase = .consent
            } label: {
                Text("Start intake")
                    .font(.headline)
                    .frame(maxWidth: .infinity, minHeight: 44)
            }
            .buttonStyle(.borderedProminent)
            .disabled(vm.config == nil || vm.loadingConfig || !vm.unfitComplaints.isEmpty)
            .accessibilityIdentifier("startIntake")
            .padding(.horizontal)
            .padding(.vertical, 8)
            .background(.bar)
        }
        .navigationTitle("New patient")
        // Inline like every other screen: a large title takes room the form needs on a small phone.
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button {
                    showSettings = true
                } label: {
                    Image(systemName: "gearshape")
                }
                .accessibilityLabel("Settings")
                .accessibilityIdentifier("settingsButton")
            }
        }
        .task {
            if vm.config == nil { await vm.loadConfig() }
        }
        .onChange(of: vm.language) {
            if vm.isDemo { Task { await vm.loadConfig() } }
        }
        .refreshable {
            await vm.loadConfig()
        }
    }

    private func complaintTitle(_ name: String) -> String {
        guard let c = vm.entry(name), c.label.hasLocal(vm.language) else { return name }
        return "\(name) · \(c.label.text(vm.language))"
    }

    @ViewBuilder
    private var patientFooter: some View {
        if vm.isDemo {
            Text("Demo mode has a saved case for every complaint and replays it, so the patient comes from that case. Turn demo mode off in Settings to set the patient yourself and add more complaints.")
        } else if let c = vm.unfitComplaints.first {
            VStack(alignment: .leading, spacing: 6) {
                Text("The \(c.name) protocol is for: \(c.limitText ?? "other patients").")
                    .foregroundStyle(.orange)
                if let p = c.examplePatient {
                    Button("Use a patient it fits: \(AgeText.patient(age: AgeText.stepper(fromYears: p.age), sex: p.sex))") {
                        vm.usePatient(p)
                    }
                }
            }
        } else if let n = vm.notice {
            Text(n)
        } else {
            Text("All \(vm.config?.complaints.count ?? 96) Ayu complaints are available. Patients often have more than one problem: add them here, or add them during the visit when the patient mentions them.")
        }
    }

    @ViewBuilder
    private var connectionRow: some View {
        if vm.loadingConfig {
            HStack {
                ProgressView()
                Text("Connecting…").foregroundStyle(.secondary)
            }
        } else if let err = vm.configError {
            VStack(alignment: .leading, spacing: 8) {
                Label(err, systemImage: "wifi.exclamationmark")
                    .foregroundStyle(.red)
                HStack {
                    Button("Try again") { Task { await vm.loadConfig() } }
                    Spacer()
                    Button("Settings") { showSettings = true }
                }
                .buttonStyle(.bordered)
            }
        } else if vm.isDemo {
            Label("Demo mode: no server needed", systemImage: "play.rectangle")
        } else if let cfg = vm.config {
            VStack(alignment: .leading, spacing: 2) {
                Label("Connected to the GPU server", systemImage: "checkmark.circle.fill")
                    .foregroundStyle(.green)
                Text("Model: \(cfg.modelVersion ?? cfg.backend ?? "unknown")")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }
}

struct ConsentView: View {
    @Environment(IntakeViewModel.self) private var vm

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Text(vm.language == "es" ? "Read this to the patient" : "Read or translate this for the patient")
                    .font(.headline)
                    .foregroundStyle(.secondary)

                if vm.language == "es" {
                    Text(Consent.spanish)
                        .font(.title3)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(Consent.english)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text(Consent.english)
                        .font(.title3)
                        .fixedSize(horizontal: false, vertical: true)
                }

                if let err = vm.error {
                    ErrorBanner(message: err, canRetry: vm.canRetry) {
                        Task { await vm.retry() }
                    }
                }

                VStack(spacing: 12) {
                    Button {
                        Task { await vm.start(withAI: true) }
                    } label: {
                        Label("Patient agrees: use voice", systemImage: "mic.fill")
                            .font(.headline)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 8)
                    }
                    .buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("consentAgree")

                    Button {
                        Task { await vm.start(withAI: false) }
                    } label: {
                        Label("Patient says no: I will tap the answers", systemImage: "hand.tap")
                            .font(.headline)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 8)
                    }
                    .buttonStyle(.bordered)
                    .accessibilityIdentifier("consentDecline")
                }
                .disabled(vm.isBusy)

                if vm.busy == .starting {
                    HStack {
                        ProgressView()
                        Text("Starting the intake…").foregroundStyle(.secondary)
                    }
                }
            }
            .padding()
        }
        .navigationTitle(vm.isDemo || vm.extraComplaints.isEmpty ? vm.complaint : "\(vm.complaint) +\(vm.extraComplaints.count)")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button("Back") { vm.backToSetup() }
                    .disabled(vm.isBusy)
            }
        }
    }
}

enum Consent {
    static let english = """
    I am trying out a research tool today. When you answer my questions, the phone sends your \
    voice to a computer program that suggests how to fill in the form. I check every answer \
    before it is saved. The recording is deleted right after it is used. You can say no, and \
    I will ask the same questions the usual way.
    """

    // Machine translation, like the Spanish question text: have a native speaker check it.
    static let spanish = """
    Hoy estoy probando una herramienta de investigación. Cuando usted conteste mis preguntas, el \
    teléfono envía su voz a un programa de computadora que sugiere cómo llenar el formulario. Yo \
    reviso cada respuesta antes de guardarla. La grabación se borra en cuanto se usa. Usted puede \
    decir que no, y le haré las mismas preguntas de la forma de siempre.
    """
}
