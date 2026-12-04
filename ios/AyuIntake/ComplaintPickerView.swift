import SwiftUI

/// Every Ayu complaint, searchable, with the ones that do not fit the patient marked.
struct ComplaintPickerView: View {
    let title: String
    let complaints: [Complaint]
    let language: String
    let ageYears: Double
    let sex: String
    let exclude: Set<String>
    /// true: picking a complaint that does not fit changes the patient to one it fits (setup screen).
    /// false: such complaints cannot be picked (adding to a visit, where the patient is fixed).
    let refits: Bool
    let onPick: (Complaint) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var query = ""

    private var filtered: [Complaint] {
        let q = query.trimmingCharacters(in: .whitespaces).lowercased()
        return complaints.filter { c in
            !exclude.contains(c.name)
                && (q.isEmpty || c.name.lowercased().contains(q) || c.label.text(language).lowercased().contains(q))
        }
    }

    var body: some View {
        List {
            let msk = filtered.filter { $0.group == "msk" }
            let other = filtered.filter { $0.group != "msk" }
            if !msk.isEmpty {
                Section("Joints and muscles") {
                    ForEach(msk) { c in row(c) }
                }
            }
            if !other.isEmpty {
                Section("All other complaints") {
                    ForEach(other) { c in row(c) }
                }
            }
            if filtered.isEmpty {
                Text("No complaint matches \"\(query)\".")
                    .foregroundStyle(.secondary)
            }
        }
        .searchable(text: $query, prompt: "Search \(complaints.count) complaints")
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
    }

    private func row(_ c: Complaint) -> some View {
        let fits = c.fits(age: ageYears, sex: sex)
        return Button {
            onPick(c)
            dismiss()
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                Text(c.name)
                    .foregroundStyle(fits ? Color.primary : Color.secondary)
                if c.label.hasLocal(language) {
                    Text(c.label.text(language))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                if !fits, let limit = c.limitText {
                    let note = refits ? "\(limit) (the patient will be changed to fit)" : "\(limit): does not fit this patient"
                    Text(note)
                        .font(.caption2)
                        .foregroundStyle(.orange)
                }
            }
        }
        .disabled(!fits && !refits)
        .accessibilityIdentifier("complaint.\(c.name)")
    }
}
