import AppKit
import SwiftUI

/// Which way a press moves a queued card, for the verb it is counted as.
enum BoardQueueMove: String, CaseIterable {
    case later, sooner, next

    var verb: CardVerbEvent {
        switch self {
        case .later: return .queueLater
        case .sooner: return .queueSooner
        case .next: return .queueNext
        }
    }

    var label: String {
        switch self {
        case .later: return "Later"
        case .sooner: return "Sooner"
        case .next: return "Start next"
        }
    }

    /// The `before_id` this move sends, or nil where it cannot act
    /// (`BoardQueueLine`, the one place the direction lives).
    func beforeId(_ id: String, in line: [BoardQueueLine.Member]) -> String? {
        switch self {
        case .later: return BoardQueueLine.later(id, in: line)
        case .sooner: return BoardQueueLine.sooner(id, in: line)
        case .next: return BoardQueueLine.next(id, in: line)
        }
    }
}

/// Reports a frame to whoever asks for it; nothing does outside a test. No
/// `GeometryReader` and no preference: the board keeps the one it has.
private struct BoardFrameReportKey: EnvironmentKey {
    static let defaultValue: ((String, CGRect) -> Void)? = nil
}

extension EnvironmentValues {
    var boardFrameReport: ((String, CGRect) -> Void)? {
        get { self[BoardFrameReportKey.self] }
        set { self[BoardFrameReportKey.self] = newValue }
    }
}

struct BoardFrameReport: ViewModifier {
    let key: String
    @Environment(\.boardFrameReport) private var report

    func body(content: Content) -> some View {
        if let report {
            content.onGeometryChange(for: CGRect.self) { geo in
                geo.frame(in: .named(BoardView.scrollSpace))
            } action: { frame in
                report(key, frame)
            }
        } else {
            content
        }
    }
}

/// The Queue row's cards: each project's line, one card per line whatever
/// *Compact cards* says, the next card at the bottom. The order, the places
/// and the words are the daemon's and `BoardQueueLine`'s; this view works
/// out neither.
struct BoardQueueRow: View {
    let board: Board
    /// The visible queued cards, top to bottom (`BoardVisible.queueOrder`).
    let cards: [BoardCard]
    /// A search, which holds nothing back.
    let searching: Bool
    let openedProjects: Set<String>
    /// One project is chosen, so its name is not repeated.
    let singleProject: Bool
    let revealed: String?
    let refusals: [String: String]
    /// The ids of the cards whose agent needs the person.
    let needsYou: Set<String>
    let showAll: (String) -> Void
    let open: (BoardCard) -> Void
    let actions: BoardCardActions
    /// The question a queued card is asking, drawn at its line.
    var asking: BoardCardAsk? = nil
    let move: (BoardCard, BoardQueueMove, CardVia) -> Void
    let takeOut: (BoardCard, CardVia) -> Void
    let drop: ([String], BoardCard) -> Void
    let hover: (BoardCard, Bool) -> Void
    let probe: (BoardCard) -> AnyView

    @Environment(\.keyboardClaimsSuppressed) private var keyboardSuppressed

    /// A project's whole line as the rule reads it, never the filtered one.
    static func line(_ project: String, in board: Board) -> [BoardQueueLine.Member] {
        board.cards.compactMap { card in
            guard card.isQueued, card.project == project,
                  let place = card.queuePlace else { return nil }
            return BoardQueueLine.Member(id: card.id, place: place,
                                         ready: card.queueReady != false,
                                         scout: card.isScout)
        }
    }

    private var projects: [String] {
        var out: [String] = []
        for card in cards where !out.contains(card.project) { out.append(card.project) }
        return out
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(projects, id: \.self) { project in
                section(project)
            }
        }
    }

    @ViewBuilder
    private func section(_ project: String) -> some View {
        let mine = cards.filter { $0.project == project }
        let byId = Dictionary(mine.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let whole = Self.line(project, in: board)
        // The visible ones, by the daemon's places; a filter renumbers nothing.
        let visible = whole.filter { byId[$0.id] != nil }
        let drawn = BoardQueueLine.drawn(
            visible, shown: searching || openedProjects.contains(project))
        HStack(spacing: 8) {
            if !singleProject {
                Text(project.isEmpty ? "no project" : project)
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(Theme.text)
            }
            if let figures = board.queueLines.first(where: { $0.project == project }) {
                Text(BoardQueueLine.headline(
                    queued: figures.queued, limit: figures.queueLimit,
                    taken: figures.taken, places: figures.places))
                    .font(Theme.Text.meta.mono(.medium))
                    .foregroundStyle(Theme.muted)
            }
        }
        .padding(.top, 8)
        .padding(.bottom, 2)
        .accessibilityElement(children: .combine)
        if drawn.held > 0 {
            Button { showAll(project) } label: {
                Text(BoardQueueLine.moreLine(drawn.held))
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                    .padding(.vertical, 5)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
        }
        ForEach(drawn.ids, id: \.self) { id in
            if let card = byId[id] { line(card, in: whole) }
        }
    }

    /// What the person is wanted for on a queued card; "" for nothing.
    static func waiting(_ card: BoardCard, refused: Bool, needsYou: Bool) -> String {
        if card.decisionDue { return "Waiting for your answer" }
        if refused || !card.dispatchError.isEmpty { return "Refused" }
        if needsYou { return "Needs you" }
        if card.manualCheckDue { return "Your check" }
        return ""
    }

    private func line(_ card: BoardCard, in whole: [BoardQueueLine.Member]) -> some View {
        let ready = card.queueReady != false
        let place = card.queuePlace ?? 0
        let isNext = ready && place == 1
        let refusal = refusals[card.id] ?? ""
        let mark = Self.waiting(card, refused: !refusal.isEmpty,
                                needsYou: needsYou.contains(card.id))
        let moves = BoardQueueMove.allCases.filter {
            $0.beforeId(card.id, in: whole) != nil
        }
        // "Ready", what it waits on, or why it is held.
        let under = !ready ? card.queueWait
            : (isNext && !card.queueReason.isEmpty ? card.queueReason : "Ready")
        var spoken = BoardQueueLine.spoken(place: place, ready: ready,
                                           title: card.title, wait: card.queueWait)
        if !card.scoreSpoken.isEmpty { spoken += ", " + card.scoreSpoken }
        if !mark.isEmpty { spoken += ", " + mark.lowercased() }
        if isNext && !card.queueReason.isEmpty { spoken += ", " + card.queueReason }
        if !refusal.isEmpty { spoken += ", " + refusal }
        return VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 8) {
                Button { open(card) } label: {
                    HStack(spacing: 8) {
                        if isNext {
                            Text("Next")
                                .lookFont(.fine, .semibold)
                                .foregroundStyle(Look.accent)
                                .frame(width: 34, alignment: .trailing)
                        } else {
                            Text("\(place)")
                                .lookFont(.detail, .semibold)
                                .foregroundStyle(ready ? Look.accent : Look.muted)
                                .monospacedDigit()
                                .frame(width: 34, alignment: .trailing)
                        }
                        // "Ready" is the one short state here, so its
                        // column is narrower than a card's.
                        BoardLineRoom(stateColumn: 48) {
                            Text(card.title)
                                .lookFont(.body, ready ? .semibold : .regular)
                                .foregroundStyle(ready ? Look.text : Look.muted)
                                .lineLimit(1)
                                .truncationMode(.tail)
                                .help(card.title)
                                .modifier(BoardFrameReport(key: "title:\(card.id)"))
                        } middle: {
                            if !card.scoreWords.isEmpty {
                                Text(card.scoreWords)
                                    .lookFont(.fine)
                                    .monospacedDigit()
                                    .foregroundStyle(Look.muted)
                                    .fixedSize()
                                    .modifier(BoardFrameReport(key: "score:\(card.id)"))
                                    .padding(.trailing, 8)
                            }
                            if !mark.isEmpty {
                                Label(mark, systemImage: "hand.raised.fill")
                                    .lookFont(.detail, .semibold)
                                    .foregroundStyle(Look.needsYou)
                                    .lineLimit(1)
                                    .fixedSize()
                                    .padding(.trailing, 8)
                            }
                        } state: {
                            Text(under)
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .lineLimit(1)
                                .truncationMode(.tail)
                                .modifier(BoardFrameReport(key: "state:\(card.id)"))
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .focusable(!keyboardSuppressed, interactions: .activate)
                .accessibilityLabel(spoken)
                .accessibilityActions {
                    BoardCardMenuItems(card: card, actions: actions, via: .menu)
                }
                // A button that cannot act is absent.
                ForEach(moves.filter { $0 != .next }, id: \.self) { one in
                    button(one.label,
                           symbol: one == .later ? "arrow.up" : "arrow.down",
                           card: card) { move(card, one, .row) }
                }
                button("Take out", symbol: "xmark", card: card) {
                    takeOut(card, .row)
                }
                Menu {
                    BoardCardMenuItems(card: card, actions: actions, via: .menu)
                } label: {
                    Image(systemName: "ellipsis")
                        .lookFont(.detail, .semibold)
                        .frame(width: 22, height: 22)
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .fixedSize()
                .clickable()
                .accessibilityLabel("More card actions")
                .modifier(CardAskPopover(
                    question: asking?.cardId == card.id ? asking : nil, actions: actions))
            }
            .frame(minHeight: BoardCardView.lineHeight)
            if !refusal.isEmpty {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(refusal)
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Button { actions.putAway(card.id) } label: {
                        Image(systemName: "xmark")
                            .lookFont(.fine, .bold)
                            .frame(width: 18, height: 18)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(Look.muted)
                    .clickable()
                    .accessibilityLabel("Put the reason away")
                }
                .padding(.leading, 42)
                .padding(.bottom, 3)
            }
        }
        .background(revealed == card.id ? Theme.phosphor.opacity(0.14) : Color.clear)
        .background { probe(card) }
        .modifier(BoardFrameReport(key: card.id))
        .contentShape(Rectangle())
        .draggable(card.id)
        .dropDestination(for: String.self) { ids, _ in
            drop(ids, card)
            return true
        } isTargeted: { hovering in
            hover(card, hovering)
        }
        .contextMenu {
            BoardCardMenuItems(card: card, actions: actions, via: .contextMenu)
        }
    }

    private func button(_ name: String, symbol: String, card: BoardCard,
                        press: @escaping () -> Void) -> some View {
        Button(action: press) {
            Image(systemName: symbol)
                .font(.system(size: 10, weight: .semibold))
                .frame(width: 22, height: 22)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(Theme.phosphor)
        .quietHover()
        .clickable()
        .focusable(!keyboardSuppressed, interactions: .activate)
        .help("\(name): \(card.title)")
        .accessibilityLabel("\(name): \(card.title)")
    }
}
