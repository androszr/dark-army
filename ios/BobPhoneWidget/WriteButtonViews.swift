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
    /// The filled "Answer" or "Open" beside a quiet Dismiss: it opens that
    /// agent, where the question is answered. Never on an Allow / Deny row.
    var open: Open?

    struct Open {
        let title: String
        let url: URL
    }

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
            if let open {
                Link(destination: open.url) {
                    pill(open.title, filled: true, danger: false)
                }
                .accessibilityLabel(subject.isEmpty ? open.title : open.title + ", " + subject)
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
        pill(compact && button == .acknowledge ? "Dismiss" : button.title,
             filled: button == .allow, danger: button == .deny)
    }

    private func pill(_ title: String, filled wanted: Bool, danger: Bool) -> some View {
        let full = renderingMode == .fullColor
        let filled = wanted && full
        let shape = Capsule(style: .continuous)
        return Text(title)
            .font(.system(size: 15, weight: .semibold))
            .foregroundStyle(filled ? WidgetTheme.accentInk
                             : (danger ? WidgetTheme.danger : WidgetTheme.text))
            .frame(maxWidth: .infinity, minHeight: Self.minHeight)
            .background(shape.fill(filled ? WidgetTheme.accent
                                   : (full ? WidgetTheme.raised : Color.clear)))
            .overlay(shape.strokeBorder(WidgetTheme.text, lineWidth: full ? 0 : 1))
            .widgetAccentable(wanted)
            .contentShape(shape)
    }
}

extension NeedsYouAttributes.ContentState {
    /// The row for this card while it is fresh; nil when it offers nothing.
    /// A question's card pairs its Dismiss with a filled Answer.
    func buttonRow(stale: Bool, compact: Bool = false,
                   subject: String = "") -> NeedsYouButtonRow? {
        let offered = buttons
        guard !stale, !offered.isEmpty else { return nil }
        let answer = kind == "question"
            ? FleetLinks.agent(sessionId, from: .liveActivity) : nil
        return NeedsYouButtonRow(buttons: offered, sessionId: sessionId,
                                 requestId: requestId, compact: compact || answer != nil,
                                 subject: subject,
                                 open: answer.map { .init(title: "Answer", url: $0) })
    }
}

extension FleetSummary {
    /// The row for the tile's top item while the note is fresh: Deny and
    /// Allow for a permission ask; else a quiet Dismiss beside a filled
    /// Answer (a question) or Open (any other waiting agent).
    func buttonRow(stale: Bool) -> NeedsYouButtonRow? {
        guard !stale, let top else { return nil }
        let link = top.kind != "permission" && NeedsYouButtons.idOK(top.sessionId)
            ? FleetLinks.agent(top.sessionId) : nil
        guard !top.buttons.isEmpty || link != nil else { return nil }
        let wants = NeedsYouAttributes.ContentState.askLine(kind: top.kind,
                                                            toolClass: top.toolClass)
        return NeedsYouButtonRow(
            buttons: top.buttons, sessionId: top.sessionId,
            requestId: top.requestId, compact: true,
            subject: top.name.isEmpty ? "" : top.name + " " + wants,
            open: link.map { .init(title: top.kind == "question" ? "Answer" : "Open", url: $0) })
    }
}
