import SwiftUI

/// What the slim line over a terminal says.
struct TerminalFrameFacts: Equatable {
    enum Link: Equatable {
        case connecting, live, reconnecting, ended

        var word: String {
            switch self {
            case .connecting: return "Connecting"
            case .live: return "Live"
            case .reconnecting: return "Reconnecting"
            case .ended: return "Ended"
            }
        }
    }

    var name = ""
    var project = ""
    var card = ""
    var branch = ""
    var link: Link = .connecting
    /// The terminal's own title and size: hover help, never drawn.
    var help = ""
    /// The stream's held words (`TerminalNoteHold`).
    var note = ""

    static let reconnecting = "Reconnecting. The screen repaints when it is back."

    /// Everything after the name, joined. A card named like its agent is not
    /// said twice.
    var place: String {
        [project, card == name ? "" : card, branch].filter { !$0.isEmpty }
            .joined(separator: " \u{00B7} ")
    }

    /// The one line at the foot, `""` for none.
    var said: String {
        if !note.isEmpty { return note }
        return link == .reconnecting ? Self.reconnecting : ""
    }

    static func size(cols: Int, rows: Int, title: String) -> String {
        [title, "\(cols) \u{00D7} \(rows)", "click to type"].filter { !$0.isEmpty }
            .joined(separator: " \u{00B7} ")
    }
}

/// One slim line, the terminal right under it, and what lies over it: queued
/// messages, the stream's note, a waiting question. Nothing that comes and
/// goes over a running terminal changes its size, so the agent's screen never
/// repaints for it. Generic over the terminal: tests and pictures feed it
/// text (`docs/panel-window-contract.md`, *The Terminals view*).
struct TerminalFrameView<Screen: View>: View {
    static var line: CGFloat { 28 }
    /// From the tab row's top to the first line of output.
    static var topInset: CGFloat { TerminalTabRow.rowHeight + line }

    let facts: TerminalFrameFacts
    /// The terminal has the caret.
    let caret: Bool
    /// Steps on each mouse press and typed key in the terminal.
    var uses = 0
    var queue: MessageQueue?
    var ask: Ask?
    var parts: [AgentQuestion] = []
    /// Gives the terminal the caret.
    var onCaret: () -> Void = {}
    var onHold: (Bool) -> Void = { _ in }
    var onField: (Bool) -> Void = { _ in }
    /// The ended row's two ways on, each drawn only where the host has one.
    var onClose: (() -> Void)?
    var onReport: (() -> Void)?
    var presses: AskPresses?
    @ViewBuilder let screen: () -> Screen

    /// Someone uses the terminal, so the question steps aside.
    @State private var folded = false
    @State private var wantsKeys = false

    private var askKey: String { ask.map { "\($0.id)|\($0.proof)" } ?? "" }

    var body: some View {
        VStack(spacing: 0) {
            header
            screen()
                .padding([.horizontal, .bottom], 2)
                .background(TerminalLook.background)
                .overlay {
                    Rectangle().strokeBorder(Look.focus, lineWidth: 2)
                        .opacity(caret ? 1 : 0)
                        .allowsHitTesting(false)
                }
                .overlay(alignment: .top) {
                    if let queue, !queue.items.isEmpty {
                        MessageQueueBand(queue: queue).background(Look.card)
                    }
                }
                .overlay { over }
            if facts.link == .ended, onClose != nil || onReport != nil { ended }
        }
        .background(Look.canvas)
        .onChange(of: uses) { _, _ in
            wantsKeys = false
            if ask != nil { folded = true }
        }
        .onChange(of: askKey) { _, _ in
            folded = false
            wantsKeys = false
        }
    }

    private var header: some View {
        HStack(spacing: 8) {
            Image(systemName: "terminal")
                .accessibilityHidden(true)
                .foregroundStyle(Look.muted)
            Text(facts.name)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.text)
                .lineLimit(1)
                .layoutPriority(1)
            if !facts.place.isEmpty {
                Text(facts.place)
                    .foregroundStyle(Look.muted)
                    .lineLimit(1)
                    .truncationMode(.tail)
            }
            Spacer(minLength: 8)
            Text(facts.link.word)
                .foregroundStyle(facts.link == .reconnecting ? Look.warning : Look.muted)
                .fixedSize()
        }
        .lookFont(.detail)
        .padding(.horizontal, 12)
        .frame(height: Self.line)
        .background(Look.raised)
        .contentShape(Rectangle())
        .help(facts.help)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    private var over: some View {
        GeometryReader { room in
            VStack(alignment: .trailing, spacing: 8) {
                Spacer(minLength: 0)
                if !facts.said.isEmpty { note }
                if let ask {
                    if folded {
                        LookVerbButton(verb: LookVerb(
                            id: "answer_here", title: "Answer here", symbol: "hand.raised.fill",
                            role: .outlined, action: {
                                folded = false
                                wantsKeys = true
                            }), size: .small)
                            .padding(2)
                            .lookGlass(in: Capsule(style: .continuous))
                    } else {
                        TerminalAskBar(ask: ask, parts: parts, keyboard: !caret,
                                       wantsKeys: wantsKeys, room: room.size,
                                       onHold: onHold, onField: onField, onLeave: onCaret,
                                       presses: presses)
                            .id(askKey)
                            .frame(maxWidth: .infinity)
                    }
                }
            }
            .padding(.horizontal, TerminalAskBar.side)
            .padding(.bottom, TerminalAskBar.foot)
            .frame(width: room.size.width, height: room.size.height, alignment: .bottomTrailing)
        }
    }

    private var note: some View {
        Label(facts.said, systemImage: "exclamationmark.triangle.fill")
            .lookFont(.detail)
            .foregroundStyle(Look.warning)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(Look.warningSoft))
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(Look.canvas))
            .allowsHitTesting(false)
    }

    private var ended: some View {
        HStack(spacing: 8) {
            if let onClose {
                LookVerbButton(verb: LookVerb(id: "close_terminal", title: "Close terminal",
                                              symbol: "xmark", role: .plain, action: onClose))
            }
            if let onReport {
                LookVerbButton(verb: LookVerb(id: "open_report", title: "Open the report",
                                              role: .quiet, action: onReport))
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
    }
}

/// A waiting question over the foot of its terminal. It keeps no answer: every
/// press is `AskPresses`', so one given anywhere shows as held here.
struct TerminalAskBar: View {
    static let side: CGFloat = 18
    static let foot: CGFloat = 12
    static let widest: CGFloat = 720
    /// The most of the terminal's height it takes; then it scrolls inside.
    static let share: CGFloat = 0.6
    private static let inset: CGFloat = 12

    let ask: Ask
    let parts: [AgentQuestion]
    let keyboard: Bool
    let wantsKeys: Bool
    let room: CGSize
    let onHold: (Bool) -> Void
    let onField: (Bool) -> Void
    /// Escape, where the question has no use of its own for it.
    let onLeave: () -> Void
    var presses: AskPresses?

    @State private var measured: CGFloat = 0

    /// The question's own height, at most its share of the room.
    static func height(measured: CGFloat, room: CGFloat) -> CGFloat {
        min(max(measured, 1), max(room * share - 2 * inset - 18, 60))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ScrollView(.vertical) {
                AgentAskView(ask: ask, from: .agent, parts: parts, keyboard: keyboard,
                             wantsKeys: wantsKeys, onHold: onHold, onField: onField,
                             presses: presses)
                    .equatable()
                    // The keyboard's ring stands just outside the question.
                    .padding(4)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: {
                        measured = $0
                    }
            }
            .scrollBounceBehavior(.basedOnSize)
            .frame(height: Self.height(measured: measured, room: room.height))
            Text("Click the terminal to answer there instead")
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .lineLimit(1)
                .frame(maxWidth: .infinity, alignment: .trailing)
        }
        .padding(Self.inset)
        .frame(maxWidth: Self.widest)
        .lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous))
        .environment(\.lookKeysLeft, onLeave)
        .opacity(measured > 0 ? 1 : 0)
    }
}

/// The caret of one terminal, for whoever stands over it.
@MainActor
final class TerminalHandle {
    weak var view: NSView?

    func take() {
        guard let view else { return }
        view.window?.makeFirstResponder(view)
    }
}
