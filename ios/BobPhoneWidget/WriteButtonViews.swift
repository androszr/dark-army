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
///
/// The row is the full width it is given (UI audit Q3): each button an equal
/// share, at least `minHeight` tall and `spacing` apart, Deny leading and
/// Allow trailing as on the phone's own rows (Q2). Allow is the filled verb,
/// the others stand on a raised ground; tinted or clear, where colour is
/// gone, every one is an outline. One short word each, never clipped, and
/// VoiceOver says whose it is (`subject`).
struct NeedsYouButtonRow: View {
    let buttons: [NeedsYouButtons.Button]
    let sessionId: String
    let requestId: String
    var compact = false
    /// "Ledger wants to run a command", said after the verb.
    var subject = ""

    /// A thumb's target on the Lock Screen and the tile.
    static let minHeight: CGFloat = 44
    static let spacing: CGFloat = 12

    /// Deny before everything else, so Allow sits under the thumb.
    private var ordered: [NeedsYouButtons.Button] {
        buttons.filter { $0 == .deny } + buttons.filter { $0 != .deny }
    }

    var body: some View {
        HStack(spacing: Self.spacing) {
            ForEach(ordered, id: \.rawValue) { button in
                switch button {
                case .allow:
                    Button(intent: AllowAskIntent(requestId: requestId, sessionId: sessionId)) {
                        label(button)
                    }
                    .accessibilityLabel(spoken(button))
                case .deny:
                    Button(intent: DenyAskIntent(requestId: requestId, sessionId: sessionId)) {
                        label(button)
                    }
                    .accessibilityLabel(spoken(button))
                case .acknowledge:
                    Button(intent: AcknowledgeAgentIntent(sessionId: sessionId)) {
                        label(button)
                    }
                    .accessibilityLabel(spoken(button))
                }
            }
        }
        .buttonStyle(.plain)
    }

    @Environment(\.widgetRenderingMode) private var renderingMode

    /// The verb, and whose ask it answers.
    func spoken(_ button: NeedsYouButtons.Button) -> String {
        subject.isEmpty ? button.title : button.title + ", " + subject
    }

    private func label(_ button: NeedsYouButtons.Button) -> some View {
        let full = renderingMode == .fullColor
        let filled = button == .allow && full
        let shape = Capsule(style: .continuous)
        return Text(compact && button == .acknowledge ? "Dismiss" : button.title)
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(filled ? WidgetTheme.accentInk
                             : (button == .deny ? WidgetTheme.danger : WidgetTheme.text))
            .frame(maxWidth: .infinity, minHeight: Self.minHeight)
            .background(shape.fill(filled ? WidgetTheme.accent
                                   : (full ? WidgetTheme.raised : Color.clear)))
            .overlay(shape.strokeBorder(WidgetTheme.text, lineWidth: full ? 0 : 1))
            .widgetAccentable(button == .allow)
            .contentShape(shape)
    }
}

extension NeedsYouAttributes.ContentState {
    /// The row for this card while it is fresh; nil when it offers nothing.
    func buttonRow(stale: Bool, compact: Bool = false,
                   subject: String = "") -> NeedsYouButtonRow? {
        let offered = buttons
        guard !stale, !offered.isEmpty else { return nil }
        return NeedsYouButtonRow(buttons: offered, sessionId: sessionId,
                                 requestId: requestId, compact: compact,
                                 subject: subject)
    }
}

extension FleetSummary {
    /// The row for the tile's top item while the note is fresh.
    func buttonRow(stale: Bool) -> NeedsYouButtonRow? {
        guard !stale, let top, !top.buttons.isEmpty else { return nil }
        let wants = NeedsYouAttributes.ContentState.askLine(kind: top.kind,
                                                            toolClass: top.toolClass)
        return NeedsYouButtonRow(buttons: top.buttons, sessionId: top.sessionId,
                                 requestId: top.requestId, compact: true,
                                 subject: top.name.isEmpty ? "" : top.name + " " + wants)
    }
}
