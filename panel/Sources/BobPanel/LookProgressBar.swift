import SwiftUI

// The thin bar of a card that is building, and the colour and symbol its
// state wears. The words are `CardStateRule`'s; nothing here decides what is
// happening (`docs/panel-window-contract.md`, *A card says one state*).

/// The thin bar, spoken as words.
struct LookProgressBar: View {
    private let value: Double
    private let spoken: String
    private let fill: LookColor

    init(value: Double, spoken: String, fill: LookColor = Look.accent) {
        self.value = value
        self.spoken = spoken
        self.fill = fill
    }

    var body: some View {
        GeometryReader { room in
            ZStack(alignment: .leading) {
                Capsule().fill(Look.line)
                Capsule().fill(fill)
                    .frame(width: room.size.width * min(max(value, 0), 1))
            }
        }
        .frame(height: 5)
        .accessibilityElement()
        .accessibilityLabel("Progress")
        .accessibilityValue(spoken)
    }
}

extension CardStateTone {
    var ink: LookColor {
        switch self {
        case .plain: return Look.muted
        case .good: return Look.accent
        case .needsYou: return Look.needsYou
        case .warning: return Look.warning
        }
    }
}

extension CardStateKind {
    /// Stands where a face would, on a card nobody is on.
    var symbol: String {
        switch self {
        case .idea: return "lightbulb"
        case .planning: return "sparkles"
        case .planned: return "doc.text"
        case .nothingToDo: return "exclamationmark.triangle"
        case .waitsForCard: return "link"
        case .inLine: return "clock"
        case .starting: return "hourglass"
        case .building: return "hammer"
        case .checking: return "checklist"
        case .unattended: return "person.slash"
        case .needsAnswer: return "questionmark.bubble"
        case .check: return "eye"
        case .stopped: return "pause.circle"
        case .ready: return "arrow.triangle.merge"
        case .reviewing: return "doc.text.magnifyingglass"
        case .merging: return "arrow.triangle.merge"
        case .mergeStopped: return "exclamationmark.triangle"
        case .fixing: return "wrench.and.screwdriver"
        case .merged: return "checkmark.circle"
        case .live: return "checkmark.seal"
        case .reportReady: return "doc.plaintext"
        case .notStarted: return "xmark.octagon"
        case .done: return "checkmark"
        }
    }
}
