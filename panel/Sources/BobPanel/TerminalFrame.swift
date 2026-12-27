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
    static var line: CGFloat { 26 }
    /// From the tab row's top to the first line of output.
    static var topInset: CGFloat { TerminalTabRow.rowHeight + TerminalMargin.least + line }

    let facts: TerminalFrameFacts
    /// Whose terminal it is: keys never go on from one to the next.
    var session = ""
    /// The terminal has the caret.
    let caret: Bool
    /// Steps on each mouse press and typed key in the terminal.
    var uses = 0
    var queue: MessageQueue?
    var ask: Ask?
    var parts: [AgentQuestion] = []
    /// Gives the terminal the caret.
    var onCaret: () -> Void = {}
    /// Takes the caret from the terminal: the question gets the keys.
    var onLetGo: () -> Void = {}
    /// The question that had the keys is gone: the terminal takes them back,
    /// where nobody else has them.
    var onBack: () -> Void = {}
    /// Whether the keyboard is nobody's in this window.
    var nowhere: () -> Bool = { false }
    /// The question let go of the keyboard and nobody has it yet, or somebody
    /// has it again.
    var onNobody: (Bool) -> Void = { _ in }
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
    /// Whose question has the keyboard, or lost it to nobody. A reference:
    /// it draws nothing.
    private final class Keys {
        var on = false
        var session: String?
    }
    @State private var keys = Keys()
    @Environment(\.displayScale) private var displayScale

    private var askKey: String { ask.map { "\($0.id)|\($0.proof)" } ?? "" }

    var body: some View {
        VStack(spacing: 0) {
            let cell = TerminalLook.cell(scale: displayScale)
            TerminalMarginLayout(cell: cell, line: Self.line) {
                VStack(spacing: 0) {
                    header
                    TerminalPadLayout(cell: cell) { screen() }
                        .background(TerminalLook.background)
                        .overlay(alignment: .top) {
                            if let queue, !queue.items.isEmpty {
                                MessageQueueBand(queue: queue).background(Look.card)
                            }
                        }
                        // Nothing lies over a terminal that has nothing to say.
                        .overlay { if ask != nil || !facts.said.isEmpty { over } }
                }
                .clipShape(RoundedRectangle(cornerRadius: Look.Radius.field,
                                            style: .continuous))
                // In the margin, so no letter lies under it.
                .overlay {
                    let width = caret ? TerminalMargin.least : 1
                    RoundedRectangle(cornerRadius: Look.Radius.field + width,
                                     style: .continuous)
                        .strokeBorder(caret ? Look.focus : Look.line, lineWidth: width)
                        .padding(-width)
                        .allowsHitTesting(false)
                }
            }
            if facts.link == .ended, onClose != nil || onReport != nil { ended }
        }
        .background(Look.canvas)
        .onChange(of: uses) { _, _ in
            wantsKeys = false
            forget()
            if ask != nil { folded = true }
        }
        .onChange(of: askKey) { _, _ in
            folded = false
            wantsKeys = false
            giveKeysBack()
        }
        .onChange(of: caret) { _, now in
            guard now else { return }
            wantsKeys = false
            forget()
        }
        .onChange(of: session) { _, _ in onNobody(false) }
        .onDisappear { onNobody(false) }
    }

    /// The keyboard is somebody's again: nothing is owed to the terminal.
    private func forget() {
        keys.session = nil
        onNobody(false)
    }

    private func held(_ on: Bool) {
        onHold(on)
        keys.on = on
        // An answer on its way draws no keyboard stop, so the keys are
        // nobody's; anywhere else is where the person took them.
        onNobody(!on && keys.session == session)
        if on {
            keys.session = session
            return
        }
        DispatchQueue.main.async { [keys] in
            if !keys.on, !nowhere() { forget() }
        }
    }

    /// The question that had the keyboard is over, so the terminal has it
    /// back, also when another question follows: that one gets the keyboard
    /// only by a press, or a key meant for the first would answer it. Left to
    /// nobody, a typed letter would be a key of the window's own.
    private func giveKeysBack() {
        let had = keys.session == session
        keys.session = nil
        onNobody(had)
        guard had else { return }
        // Once the old question has left the window.
        DispatchQueue.main.async { onBack() }
        // It may let go a moment later; taken already, or gone elsewhere,
        // this does nothing.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) {
            onBack()
            // Another question may have it by now, and lose it in its turn.
            if keys.session == nil { onNobody(false) }
        }
    }

    /// The keys go to the question, and only by a press on it: the terminal
    /// lets go first, so no key lands in both.
    private func takeKeys() {
        folded = false
        onLetGo()
        wantsKeys = true
    }

    private func leaveKeys() {
        wantsKeys = false
        onCaret()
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
                            role: .outlined, action: takeKeys), size: .small)
                            .padding(2)
                            .lookGlass(in: Capsule(style: .continuous))
                    } else {
                        // `caret` is read a moment late: a press on the bar
                        // counts at once.
                        TerminalAskBar(ask: ask, parts: parts, keyboard: !caret || wantsKeys,
                                       wantsKeys: wantsKeys, room: room.size,
                                       onHold: held, onField: onField, onKeys: takeKeys,
                                       onLeave: leaveKeys, presses: presses)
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

/// How far a terminal stands from the edges of its place. The margin is made
/// of the part of a letter that would not fit anyway: it is never less than
/// `least`, and it never costs the terminal a column or a row.
enum TerminalMargin {
    static let least: CGFloat = 2
    static let most: CGFloat = 6
    /// The widest gap between the frame's left edge and the letters.
    static let pad: CGFloat = 3
    /// What SwiftTerm keeps free for its scroller.
    static let scroller: CGFloat = MainActor.assumeIsolated {
        NSScroller.scrollerWidth(for: .regular, scrollerStyle: .overlay)
    }

    /// Points no letter uses, a whole one kept back for rounding.
    private static func spare(_ room: CGFloat, cell: CGFloat) -> CGFloat {
        guard room.isFinite, room > 0, cell > 0 else { return 0 }
        return max(0, room.truncatingRemainder(dividingBy: cell) - 1)
    }

    private static func half(_ value: CGFloat) -> CGFloat { (value * 2).rounded(.down) / 2 }

    /// Left and right margin; half of what is spare stays for the gap.
    static func side(width: CGFloat, cell: CGFloat) -> CGFloat {
        let spare = spare(width - 2 * least - scroller, cell: cell)
        return min(most, least + half((spare - min(pad, spare / 2)) / 2))
    }

    /// The same gap, asked for from inside the frame: what is left over there.
    static func padInside(width: CGFloat, cell: CGFloat) -> CGFloat {
        half(min(pad, spare(width - scroller, cell: cell)))
    }

    static func bottom(height: CGFloat, line: CGFloat, cell: CGFloat) -> CGFloat {
        min(most, least + half(spare(height - 2 * least - line, cell: cell)))
    }
}

/// The frame in its place, `TerminalMargin` from the edges.
private struct TerminalMarginLayout: Layout {
    let cell: CGSize
    let line: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions()
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        let side = TerminalMargin.side(width: bounds.width, cell: cell.width)
        let foot = TerminalMargin.bottom(height: bounds.height, line: line, cell: cell.height)
        let size = ProposedViewSize(width: max(0, bounds.width - 2 * side),
                                    height: max(0, bounds.height - TerminalMargin.least - foot))
        for view in subviews {
            view.place(at: CGPoint(x: bounds.minX + side, y: bounds.minY + TerminalMargin.least),
                       proposal: size)
        }
    }
}

/// The letters in the frame: the gap at the left is the margin's own rule,
/// read back from the frame's width.
private struct TerminalPadLayout: Layout {
    let cell: CGSize

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        proposal.replacingUnspecifiedDimensions()
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        let pad = TerminalMargin.padInside(width: bounds.width, cell: cell.width)
        for view in subviews {
            view.place(at: CGPoint(x: bounds.minX + pad, y: bounds.minY),
                       proposal: ProposedViewSize(width: max(0, bounds.width - pad),
                                                  height: bounds.height))
        }
    }
}

/// A waiting question over the foot of its terminal. It keeps no answer: every
/// press is `AskPresses`', so one given anywhere shows as held here. It takes
/// the keyboard only by a press on it, never by itself.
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
    /// A press beside the answers: the person means the question.
    let onKeys: () -> Void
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
        .contentShape(Rectangle())
        .onTapGesture(perform: onKeys)
        .opacity(measured > 0 ? 1 : 0)
    }
}

/// The caret of one terminal, for whoever stands over it.
@MainActor
final class TerminalHandle {
    weak var view: NSView?

    func take() {
        guard let view else { return }
        // The key that gave the caret back is the question's while it is down.
        TerminalFocus.handOver(NSApp.currentEvent)
        view.window?.makeFirstResponder(view)
    }

    /// Whether no view of the window has the keyboard: a card that had it has
    /// left, and nothing took it since.
    var nowhere: Bool {
        guard let view, let window = view.window else { return false }
        guard let holder = window.firstResponder, holder !== window else { return true }
        guard let holder = holder as? NSView else { return false }
        return holder.window !== window || holder !== view && view.isDescendant(of: holder)
    }

    /// The question went away with the keyboard. A key meant for it is not
    /// typed at the agent (`TerminalFocus.quiet`).
    func back() {
        guard nowhere, let view else { return }
        TerminalFocus.handOver(NSApp.currentEvent)
        TerminalFocus.quiet()
        view.window?.makeFirstResponder(view)
    }

    /// The keyboard is nobody's in this window for now.
    func nobody(_ on: Bool) { TerminalFocus.nobody(on, in: view?.window) }

    /// Only the terminal's own caret: a field that has it keeps it.
    func letGo() {
        guard let view, view.window?.firstResponder === view else { return }
        view.window?.makeFirstResponder(nil)
    }

    /// The question has the keyboard, so the pane may not claim the caret.
    func hold(_ on: Bool) {
        (view as? PaneTerminalView)?.askHolds = on
    }
}
