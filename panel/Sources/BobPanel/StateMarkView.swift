import SwiftUI

/// Draws an `AgentStateMark`: its glyph in the mark's colour, and nothing for
/// nil (a finished or abandoned row). Copied **byte-equal** into
/// `ios/BobPhone/StateMarkView.swift` (`test_agent_state_mark.py`), so it
/// names only what both clients' `Theme` already has.
struct StateMarkView: View {
    let mark: AgentStateMark?
    var size: CGFloat = 11

    var body: some View {
        if let mark {
            Text(mark.glyph)
                .font(Theme.mono(size, weight: .bold))
                .foregroundStyle(Self.colour(mark))
                .accessibilityHidden(true)
        }
    }

    /// The only place a state colour is chosen.
    static func colour(_ mark: AgentStateMark) -> Color {
        switch mark {
        case .waiting: return Theme.needsYou
        case .working: return Theme.phosphor
        case .idle: return Theme.faint
        case .failed: return Theme.needsYou
        }
    }
}
