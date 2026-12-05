import SwiftUI

struct HandoffView: View {
    @Environment(IntakeViewModel.self) private var vm

    var body: some View {
        List {
            if let h = vm.handoff {
                summary(h)
                redFlags(h)
                Section("Structured note") {
                    Text(h.structuredNote)
                        .font(.callout.monospaced())
                        .textSelection(.enabled)
                }
                hpiSection
                Section("Answers") {
                    ForEach(Array(h.records.enumerated()), id: \.offset) { _, r in
                        RecordRow(record: r)
                    }
                }
                stats(h)
                Section {
                    ShareLink(item: vm.shareText) {
                        Label("Share the note", systemImage: "square.and.arrow.up")
                    }
                    .accessibilityIdentifier("shareNote")
                    Button {
                        vm.newPatient()
                    } label: {
                        Label("New patient", systemImage: "person.badge.plus")
                    }
                    .accessibilityIdentifier("newPatientBottom")
                }
            } else {
                ProgressView("Preparing the handoff…")
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("Handoff to the doctor")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            // the answers list can run to 100 rows: the next patient should not need a long scroll
            if vm.handoff != nil {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("New patient") { vm.newPatient() }
                        .accessibilityIdentifier("newPatient")
                }
            }
        }
    }

    private func summary(_ h: Handoff) -> some View {
        Section {
            LabeledContent("Complaints", value: (h.complaints ?? vm.visitComplaints).joined(separator: ", "))
            LabeledContent("Patient", value: AgeText.patient(age: vm.age, sex: vm.sex))
            LabeledContent("Language", value: Languages.all.first(where: { $0.code == h.language })?.name ?? h.language)
            LabeledContent("Questions recorded", value: "\(h.stats.questionsRecorded)")
            if !h.done {
                Text("The visit ended early. Unasked questions are listed as not asked.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder
    private func redFlags(_ h: Handoff) -> some View {
        Section {
            if h.redFlags.isEmpty && vm.isDemo && !h.done {
                Label("Not checked: demo mode cannot re-run the red-flag rules for a visit that ended early",
                      systemImage: "questionmark.diamond")
                    .foregroundStyle(.secondary)
            } else if h.redFlags.isEmpty {
                Label("No red flags from the prototype rules", systemImage: "checkmark.shield")
                    .foregroundStyle(.secondary)
            } else {
                ForEach(Array(h.redFlags.enumerated()), id: \.offset) { _, f in
                    Label {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(f.flag).font(.headline)
                            if let s = f.section {
                                Text(s).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    } icon: {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .foregroundStyle(.red)
                    }
                }
            }
        } header: {
            Text("Red flags")
        } footer: {
            Text("Rule-based flags for the doctor to review. They are not a diagnosis.")
        }
    }

    private var hpiSection: some View {
        Section {
            if let p = vm.hpi {
                Text(p.hpi)
                    .textSelection(.enabled)
                if !p.unsupportedNumbers.isEmpty {
                    Label("Check these numbers. They are not in the recorded answers: "
                          + p.unsupportedNumbers.joined(separator: ", "),
                          systemImage: "exclamationmark.triangle")
                        .font(.callout)
                        .foregroundStyle(.orange)
                }
                Text("Drafted by the base model in \(p.modelMs) ms. A clinician must check it.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else if vm.busy == .writingHPI {
                HStack {
                    ProgressView()
                    Text("Drafting… this can take 20 to 60 seconds").foregroundStyle(.secondary)
                }
            } else {
                Button {
                    Task { await vm.writeHPI() }
                } label: {
                    Label("Draft the HPI with the model", systemImage: "text.badge.star")
                }
            }
            if let e = vm.hpiError {
                Text(e).font(.callout).foregroundStyle(.red)
            }
        } header: {
            Text("History of present illness (draft)")
        }
    }

    private func stats(_ h: Handoff) -> some View {
        Section("How the model did") {
            LabeledContent("Answered by voice", value: "\(h.stats.answeredByVoice)")
            LabeledContent("Model's answer kept", value: "\(h.stats.acceptedFromModel)")
            LabeledContent("Set or fixed by health worker", value: "\(h.stats.setByHealthWorker)")
            if let ms = h.stats.modelMsMedian {
                LabeledContent("Median model time", value: "\(ms) ms")
            }
            if let rt = vm.medianRoundTripMs {
                LabeledContent("Median round trip (phone)", value: "\(rt) ms")
            }
        }
    }
}

struct RecordRow: View {
    let record: RecordDTO

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline) {
                Text(record.promptEn)
                    .font(.subheadline.weight(.semibold))
                Spacer(minLength: 8)
                StatusBadge(status: record.status)
            }
            if record.status == "answered" {
                Text(answerText)
            }
            if let t = record.transcript, !t.isEmpty {
                Text("Heard: “\(t)”")
                    .font(.caption)
                    .italic()
                    .foregroundStyle(.secondary)
            }
            if !record.otherFindings.isEmpty {
                Text("Also mentioned: " + record.otherFindings.joined(separator: "; "))
                    .font(.caption)
            }
            if ["answered", "unknown", "declined"].contains(record.status) {
                Label(record.source == "model" ? "Model's answer kept" : "Set by health worker",
                      systemImage: record.source == "model" ? "sparkles" : "hand.tap")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
        .padding(.leading, CGFloat(max(0, record.depth - 1)) * 14)
        .padding(.vertical, 2)
    }

    private var answerText: String {
        record.selected.map { label in
            if let v = record.values[label] { return "\(label): \(v)" }
            return label
        }.joined(separator: ", ")
    }
}
