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
/// Deny the danger outline, Acknowledge the plain outline. One short word
/// each, never clipped.
struct NeedsYouButtonRow: View {
    let buttons: [NeedsYouButtons.Button]
    let sessionId: String
    let requestId: String
    var compact = false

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

    @Environment(\.widgetRenderingMode) private var renderingMode
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    @ViewBuilder
    private func label(_ button: NeedsYouButtons.Button) -> some View {
        if #available(iOS 26, *), renderingMode == .fullColor, !reduceTransparency {
            glassLabel(button)
        } else {
            plainLabel(button)
        }
    }

    /// iOS 26: Allow is accent-tinted glass, the others plain glass; accent or
    /// plain text on the dark glass, never dark ink on a pale tint.
    @available(iOS 26, *)
    private func glassLabel(_ button: NeedsYouButtons.Button) -> some View {
        let allow = button == .allow
        let deny = button == .deny
        // Dark smoke under every glass button, so a bright Lock Screen
        // wallpaper never turns it milky; plain glass is deep Signal green.
        let smoke = WidgetTheme.bg.opacity(0.55)
        let deepGreen = Color(red: 10 / 255, green: 46 / 255, blue: 28 / 255).opacity(0.55)
        return Text(compact && button == .acknowledge ? "Dismiss" : button.title)
            .minimumScaleFactor(0.8)
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(allow ? WidgetTheme.accent : (deny ? WidgetTheme.danger : WidgetTheme.text))
            .frame(maxWidth: .infinity, minHeight: Self.minHeight)
            .background(Capsule(style: .continuous).fill(smoke))
            .glassEffect(.regular.tint(allow ? WidgetTheme.accent.opacity(0.22) : deepGreen),
                         in: Capsule(style: .continuous))
            .overlay(Capsule(style: .continuous)
                .strokeBorder(WidgetTheme.danger.opacity(deny ? 0.45 : 0), lineWidth: 1))
            .contentShape(Capsule())
            .accessibilityLabel(button.title)
    }

    /// Older systems, and a widget drawn accented or clear: the outline
    /// buttons it always was, Allow marked accentable.
    private func plainLabel(_ button: NeedsYouButtons.Button) -> some View {
        let edge = button == .deny ? WidgetTheme.danger : WidgetTheme.accent
        let filled = button == .allow && renderingMode == .fullColor
        return Text(compact && button == .acknowledge ? "Dismiss" : button.title)
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(filled ? WidgetTheme.accentInk : edge)
            .frame(maxWidth: .infinity, minHeight: Self.minHeight)
            .background(
                RoundedRectangle(cornerRadius: 8)
                    .fill(filled ? edge : Color.clear))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .strokeBorder(edge, lineWidth: 1))
            .widgetAccentable(button == .allow)
            .contentShape(Rectangle())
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
