import AppIntents
import SwiftUI
import WidgetKit

/// The buttons that act without opening the app, drawn on the Live Activity
/// (Lock Screen and expanded island) and on the medium Needs-you tile.
///
/// Each button is `Button(intent:)` on one of `Shared/WriteIntents.swift`'s
/// intents; iOS runs the intent in the app's process after the device
/// unlock. The row is chosen by `NeedsYouButtons.offered` — the widget
/// decides nothing — and is drawn only while the picture is fresh: a stale
/// card or a dimmed tile may be showing an ask that is already answered.
/// Plain Dark Army ink, one short word each, never clipped.
struct NeedsYouButtonRow: View {
    let buttons: [NeedsYouButtons.Button]
    let sessionId: String
    let requestId: String
    var compact = false

    var body: some View {
        HStack(spacing: 8) {
            ForEach(buttons, id: \.rawValue) { button in
                switch button {
                case .allow:
                    Button(intent: AllowAskIntent(requestId: requestId, sessionId: sessionId)) {
                        label(button)
                    }
                case .deny:
                    Button(intent: DenyAskIntent(requestId: requestId, sessionId: sessionId)) {
                        label(button)
                    }
                case .acknowledge:
                    Button(intent: AcknowledgeAgentIntent(sessionId: sessionId)) {
                        label(button)
                    }
                }
            }
        }
        .buttonStyle(.plain)
    }

    private func label(_ button: NeedsYouButtons.Button) -> some View {
        Text(compact && button == .acknowledge ? "Dismiss" : button.title)
            .font(.system(size: compact ? 11 : 12, weight: .semibold, design: .monospaced))
            .foregroundStyle(button == .deny ? WidgetTheme.danger : WidgetTheme.accent)
            .padding(.horizontal, compact ? 8 : 12)
            .padding(.vertical, compact ? 4 : 5)
            .background(
                RoundedRectangle(cornerRadius: 6)
                    .strokeBorder(button == .deny ? WidgetTheme.danger : WidgetTheme.accent,
                                  lineWidth: 1))
            .accessibilityLabel(button.title)
    }
}

extension NeedsYouAttributes.ContentState {
    /// The row for this card while it is fresh; nil when it offers nothing.
    func buttonRow(stale: Bool, compact: Bool = false) -> NeedsYouButtonRow? {
        let offered = buttons
        guard !stale, !offered.isEmpty else { return nil }
        return NeedsYouButtonRow(buttons: offered, sessionId: sessionId,
                                 requestId: requestId, compact: compact)
    }
}

extension FleetSummary {
    /// The row for the tile's top item while the note is fresh.
    func buttonRow(stale: Bool) -> NeedsYouButtonRow? {
        guard !stale, let top, !top.buttons.isEmpty else { return nil }
        return NeedsYouButtonRow(buttons: top.buttons, sessionId: top.sessionId,
                                 requestId: top.requestId, compact: true)
    }
}
