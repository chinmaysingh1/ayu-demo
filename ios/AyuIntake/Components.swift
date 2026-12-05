import SwiftUI
import UIKit

/// Shown on every screen.
struct PrototypeBanner: View {
    let demo: Bool
    let recorded: Bool

    var body: some View {
        VStack(spacing: 0) {
            Text("Research prototype · synthetic data · not for clinical use")
                .font(.caption.weight(.medium))
                .multilineTextAlignment(.center)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 4)
                .padding(.horizontal, 8)
                .background(Color(uiColor: .secondarySystemBackground))
                .foregroundStyle(.secondary)
            if demo {
                Label(recorded ? "DEMO MODE · replaying a saved model run, not live"
                               : "DEMO MODE · replaying saved answers, not live",
                      systemImage: "play.rectangle.fill")
                    .font(.caption.weight(.bold))
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 4)
                    .padding(.horizontal, 8)
                    .background(Color.orange)
                    .foregroundStyle(.black)        // white on orange is too faint to read
            }
        }
        // The banner is chrome, not content: let it grow with the text size, but not so far that it
        // pushes the question off a small screen.
        .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("prototypeBanner")
    }
}

extension View {
    /// Pins the prototype banner (and the demo badge) above this view's content.
    func prototypeBanner(demo: Bool, recorded: Bool = false) -> some View {
        safeAreaInset(edge: .top, spacing: 0) {
            PrototypeBanner(demo: demo, recorded: recorded)
        }
    }
}

/// Wraps chips onto as many rows as needed.
struct FlowLayout: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let maxWidth = proposal.width ?? .infinity
        var x: CGFloat = 0
        var y: CGFloat = 0
        var rowHeight: CGFloat = 0
        var widest: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(ProposedViewSize(width: maxWidth, height: nil))
            if x > 0, x + s.width > maxWidth {
                y += rowHeight + spacing
                x = 0
                rowHeight = 0
            }
            x += s.width + spacing
            rowHeight = max(rowHeight, s.height)
            widest = max(widest, x - spacing)
        }
        return CGSize(width: proposal.width ?? widest, height: y + rowHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX
        var y = bounds.minY
        var rowHeight: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(ProposedViewSize(width: bounds.width, height: nil))
            if x > bounds.minX, x + s.width > bounds.maxX {
                y += rowHeight + spacing
                x = bounds.minX
                rowHeight = 0
            }
            v.place(at: CGPoint(x: x, y: y), anchor: .topLeading,
                    proposal: ProposedViewSize(width: min(s.width, bounds.width), height: s.height))
            x += s.width + spacing
            rowHeight = max(rowHeight, s.height)
        }
    }
}

struct OptionChip: View {
    let option: OptionDTO
    let language: String
    let isSelected: Bool
    let suggested: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if suggested {
                    Image(systemName: "sparkles")
                        .font(.caption)
                        .accessibilityLabel("Model suggestion")
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text(option.label.text(language))
                        .font(.body.weight(.semibold))
                        .multilineTextAlignment(.leading)
                    if option.label.hasLocal(language) {
                        Text(option.label.en)
                            .font(.caption)
                            .opacity(0.8)
                            .multilineTextAlignment(.leading)
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(minHeight: 48)
            .background(isSelected ? Color.accentColor : Color(uiColor: .secondarySystemBackground))
            .foregroundStyle(isSelected ? Color.white : Color.primary)
            .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .stroke(suggested && !isSelected ? Color.accentColor : Color.clear, lineWidth: 2)
            )
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityIdentifier("option.\(option.num)")
    }
}

struct MicButton: View {
    let recording: Bool
    let thinking: Bool
    let level: Double
    let disabled: Bool
    var size: CGFloat = 76
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack {
                if recording {
                    // the ring follows the input level, so the health worker can see the mic hears the patient
                    Circle()
                        .fill(Color.red.opacity(0.22))
                        .frame(width: size + 10, height: size + 10)
                        .scaleEffect(1 + 0.3 * level)
                        .animation(.easeOut(duration: 0.1), value: level)
                }
                Circle()
                    .fill(recording ? Color.red : (disabled ? Color.gray.opacity(0.4) : Color.accentColor))
                    .frame(width: size, height: size)
                if thinking {
                    ProgressView()
                        .tint(.white)
                        .controlSize(.large)
                } else {
                    Image(systemName: recording ? "stop.fill" : "mic.fill")
                        .font(.system(size: size * 0.38, weight: .semibold))
                        .foregroundStyle(.white)
                }
            }
            .frame(width: size + 16, height: size + 16)
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .disabled(disabled && !recording)
        .accessibilityLabel(recording ? "Stop recording" : "Record the patient's answer")
        .accessibilityHint(recording ? "Sends the answer to the model" : "")
        .accessibilityIdentifier("micButton")
    }
}

/// The line under the question that says what the microphone is doing.
struct MicStatus: View {
    let recording: Bool
    let thinking: Bool
    let elapsed: TimeInterval

    var body: some View {
        Text(text)
            .font(.subheadline)
            .foregroundStyle(recording ? Color.red : Color.secondary)
            .monospacedDigit()
            .multilineTextAlignment(.center)
            .accessibilityIdentifier("micStatus")
    }

    private var text: String {
        if recording {
            let s = Int(elapsed)
            return String(format: "Listening %d:%02d · tap to stop", s / 60, s % 60)
        }
        if thinking { return "Understanding the answer…" }
        return "Tap the mic, then let the patient answer"
    }
}

struct ErrorBanner: View {
    let message: String
    let canRetry: Bool
    let onRetry: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(message, systemImage: "exclamationmark.triangle.fill")
                .foregroundStyle(.red)
                .font(.callout)
            if canRetry {
                Button("Try again", action: onRetry)
                    .buttonStyle(.bordered)
                    .controlSize(.large)
                    .tint(.red)
                    .accessibilityIdentifier("retryButton")
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(Color.red.opacity(0.08))
        .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
        .accessibilityIdentifier("errorBanner")
    }
}

struct StatusBadge: View {
    let status: String

    var body: some View {
        Text(text)
            .font(.caption.weight(.semibold))
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(color.opacity(0.15))
            .foregroundStyle(color)
            .clipShape(Capsule())
    }

    private var text: String {
        switch status {
        case "answered": return "Answered"
        case "unknown": return "Doesn't know"
        case "declined": return "Declined"
        case "unable": return "No clear answer"
        case "skipped": return "Skipped"
        case "not_asked": return "Not asked"
        default: return status.capitalized
        }
    }

    private var color: Color {
        switch status {
        case "answered": return .green
        case "unknown": return .blue
        case "declined": return .purple
        case "unable": return .orange
        default: return .gray
        }
    }
}

/// "Patient also mentioned: Back pain". The engine matched what the model heard to an Ayu complaint;
/// the health worker decides whether its protocol joins the visit.
struct SuggestionCard: View {
    let names: [String]
    let busy: Bool
    let add: ([String]) -> Void
    let dismiss: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Patient also mentioned", systemImage: "plus.bubble")
                .font(.headline)
            Text("Add to this visit? Each protocol's questions come after this complaint's, in this order.")
                .font(.callout)
                .foregroundStyle(.secondary)
            FlowLayout(spacing: 8) {
                ForEach(names, id: \.self) { name in
                    Button {
                        add([name])
                    } label: {
                        Label(name, systemImage: "plus")
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.large)
                    .accessibilityIdentifier("suggestion.add.\(name)")
                }
            }
            HStack {
                if names.count > 1 {
                    Button("Add all") { add(names) }
                        .buttonStyle(.borderedProminent)
                        .accessibilityIdentifier("suggestion.addAll")
                }
                Spacer()
                Button("Not now", action: dismiss)
                    .frame(minHeight: 44)
                    .accessibilityIdentifier("suggestion.dismiss")
            }
        }
        .disabled(busy)
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.accentColor.opacity(0.1))
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}
