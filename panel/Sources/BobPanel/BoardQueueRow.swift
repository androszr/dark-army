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

/// The Queue's cards: each project's group with how full it is and how many
/// agents may work there, then its cards, the next one lowest. The order, the
/// places and the words are the daemon's, `BoardQueueLine`'s and
/// `BoardQueueRules`'; this view works out none of them.
///
/// Two faces: blocks in a column or a stage, one line each in the lines view.
struct BoardQueueRow: View {
    let board: Board
    /// The visible queued cards, top to bottom (`BoardVisible.queueOrder`).
    let cards: [BoardCard]
    /// One line each, or a block each.
    let lines: Bool
    /// The one project chosen: its figures and its counter stand in the line
    /// above the columns, so its group has no heading here.
    let singleProject: String?
    let revealed: String?
    let refusals: [String: String]
    /// The ids of the cards whose agent needs the person.
    let needsYou: Set<String>
    /// The order a drop left, by project (`BoardState.queueHeld`).
    var held: [String: BoardQueueRules.Held] = [:]
    /// The keyboard's card and the picked ones.
    var pick = BoardPick()
    /// Epic names by id, while the board is sorted by epic; else empty.
    var epicNames: [String: String] = [:]
    /// Marks where a card stands.
    var spot: (BoardCard) -> AnyView = { _ in AnyView(EmptyView()) }
    let open: (BoardCard) -> Void
    let actions: BoardCardActions
    /// The question a queued card is asking, drawn at its line.
    var asking: BoardCardAsk? = nil
    /// `(root, number)`; nil where the number cannot be set from here.
    var setLimit: ((String, Int) -> Void)? = nil
    let carry: (String) -> String
    let move: (BoardCard, BoardQueueMove, CardVia) -> Void
    let takeOut: (BoardCard, CardVia) -> Void
    let drop: ([String], BoardCard) -> Void
    let hover: (BoardCard, Bool) -> Void
    let probe: (BoardCard) -> AnyView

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

    /// The projects with a card here, top to bottom.
    static func groups(_ cards: [BoardCard]) -> [String] {
        var out: [String] = []
        for card in cards where !out.contains(card.project) { out.append(card.project) }
        return out
    }

    /// "3 of 20 queued", the limit being the daemon's own.
    static func queuedWords(_ figures: QueueLine) -> String {
        "\(figures.queued) of \(figures.queueLimit) queued"
    }

    /// "2 working \u{00B7} 4 places", then "\u{00B7} 5 waiting" where any do.
    static func placeWords(_ figures: QueueLine) -> String {
        "\(figures.taken) working \u{00B7} \(figures.places) "
            + (figures.places == 1 ? "place" : "places")
            + BoardQueueLine.waitingWords(figures.waiting)
    }

    /// One project's cards as drawn, top to bottom, each with the place it
    /// shows: the daemon's, or while a drop is held the place it stands on.
    static func drawn(_ cards: [BoardCard], held: BoardQueueRules.Held?)
    -> [(card: BoardCard, place: Int)] {
        let ids = cards.map(\.id)
        let order = BoardQueueRules.drawn(ids, held: held)
        guard order != ids else { return cards.map { ($0, $0.queuePlace ?? 0) } }
        let places = cards.map { $0.queuePlace ?? 0 }.sorted(by: >)
        return zip(BoardVisible.arranged(cards, order), places).map { ($0, $1) }
    }

    /// The lines one `QueueLinesNear` builds at once.
    static let trayLines = 5

    /// A project's drawn line in runs of `trayLines`, top to bottom, the last
    /// one shorter.
    static func trays(_ drawn: [(card: BoardCard, place: Int)])
    -> [[(card: BoardCard, place: Int)]] {
        stride(from: 0, to: drawn.count, by: trayLines).map {
            Array(drawn[$0..<min($0 + trayLines, drawn.count)])
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: lines ? 0 : 6) {
            ForEach(Self.groups(cards), id: \.self) {
                section($0)
            }
        }
    }

    @ViewBuilder
    private func section(_ project: String) -> some View {
        let whole = Self.line(project, in: board)
        if project != singleProject { groupHeading(project) }
        let mine = cards.filter { $0.project == project }
        let drawn = Self.drawn(mine, held: held[project])
        if lines {
            // By index, never by a first card's id: a card joining on top
            // would make every run new and blank for one layout.
            let runs = Self.trays(drawn)
            ForEach(runs.indices, id: \.self) { at in
                let run = runs[at].map(\.card)
                QueueLinesNear(height: trayHeight(run), wanted: wanted(run)) {
                    cells(runs[at], in: whole)
                }
            }
        } else {
            cells(drawn, in: whole)
        }
    }

    private func cells(_ run: [(card: BoardCard, place: Int)],
                       in whole: [BoardQueueLine.Member]) -> some View {
        ForEach(run, id: \.card.id) { one in
            let card = one.card
            BoardQueueCell(
                card: card, place: one.place,
                refusal: refusals[card.id] ?? "",
                needsYou: needsYou.contains(card.id),
                moves: moves(card, in: whole),
                revealed: revealed == card.id,
                // What `probe` reads, so the probe comes and goes with it.
                probed: revealed == card.id || actions.state.cardAsk?.cardId == card.id,
                chosen: pick.chosen == card.id,
                ticked: pick.ticked.contains(card.id),
                ticking: pick.column == BoardColumn.queue.rawValue,
                asking: asking?.cardId == card.id ? asking : nil,
                lines: lines,
                epicName: epicNames[card.epicId] ?? "",
                entries: actions.menu(card),
                spot: spot, open: open, actions: actions, carry: carry,
                move: move, takeOut: takeOut, drop: drop, hover: hover, probe: probe)
                .equatable()
        }
    }

    /// The room a run of lines takes, or nil where a refusal makes one
    /// taller than its line (`BoardRowDensity.trayHeight`).
    private func trayHeight(_ mine: [BoardCard]) -> CGFloat? {
        if mine.contains(where: { !(refusals[$0.id] ?? "").isEmpty }) { return nil }
        return CGFloat(mine.count) * BoardCardView.lineHeight
    }

    /// A card sent to, chosen or asking has a line to stand on, however far.
    private func wanted(_ mine: [BoardCard]) -> Bool {
        mine.contains {
            $0.id == revealed || $0.id == pick.chosen || $0.id == asking?.cardId
        }
    }

    /// Name and how full; working and places; agents at once. One row in the
    /// lines view, three in a column.
    @ViewBuilder
    private func groupHeading(_ project: String) -> some View {
        let figures = board.queueLines.first { $0.project == project }
        let name = HStack(spacing: 6) {
            Text(ProjectRailRules.monogram(project.isEmpty ? "?" : project))
                .lookFont(.fine, .bold)
                .foregroundStyle(Look.text)
                .frame(width: 22, height: 18)
                .background(RoundedRectangle(cornerRadius: 5, style: .continuous)
                    .fill(Look.track))
                .accessibilityHidden(true)
            Text(project.isEmpty ? "no project" : project)
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
                .lineLimit(1)
                .truncationMode(.middle)
        }
        let queued = Text(figures.map(Self.queuedWords) ?? "")
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .monospacedDigit()
        let working = Text(figures.map(Self.placeWords) ?? "")
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .monospacedDigit()
        if lines {
            HStack(spacing: 10) {
                name
                working.fixedSize()
                queued.fixedSize()
                Spacer(minLength: 8)
                counter(project, figures)
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 3)
        } else {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    name
                    Spacer(minLength: 6)
                    queued.fixedSize()
                }
                working
                counter(project, figures)
            }
            .padding(.horizontal, 4)
            .padding(.top, 6)
            .padding(.bottom, 2)
            .modifier(BoardFrameReport(key: "group:\(project)"))
        }
    }

    @ViewBuilder
    private func counter(_ project: String, _ figures: QueueLine?) -> some View {
        if let setLimit, let figures, !figures.root.isEmpty {
            BoardAgentsAtOnce(
                project: project,
                limit: BoardProjectControls.resolvedLimit(
                    cards: board.cards.filter { $0.project == project },
                    fallback: board.parallelLimit),
                choices: board.parallelChoices,
                fill: !lines,
                set: { setLimit(figures.root, $0) })
                .id(figures.root)
        }
    }

    private func moves(_ card: BoardCard, in whole: [BoardQueueLine.Member]) -> [BoardQueueMove] {
        BoardQueueMove.allCases.filter { $0 != .next && $0.beforeId(card.id, in: whole) != nil }
    }

    /// "Ready", what it waits on, or for the next card why it is held.
    static func under(_ card: BoardCard, place: Int) -> String {
        if card.queueReady == false { return card.queueWait }
        return place == 1 && !card.queueReason.isEmpty ? card.queueReason : "Ready"
    }

    /// What the person is wanted for on a queued card; "" for nothing.
    static func waiting(_ card: BoardCard, refused: Bool, needsYou: Bool) -> String {
        if card.decisionDue { return "Waiting for your answer" }
        if refused || !card.dispatchError.isEmpty { return "Refused" }
        if needsYou { return "Needs you" }
        if card.manualCheckDue { return "Your check" }
        return ""
    }
}

/// A run of one project's queued lines (`BoardQueueRow.trays`), built only
/// within a screen of the view (`BoardVisible.near`, the other columns' rule);
/// until then an empty space of exactly their height. A whole line at once was
/// the dearest step of a scroll (1,423 million instructions, 704 in fives).
/// Once near they stay, with all projects shown too: leaving again made ten
/// scroll steps dearer (2,845 against 2,283 million instructions) and a fold
/// too (1,457 against 545).
private struct QueueLinesNear<Content: View>: View {
    /// Nil where a refusal makes a line taller, so it is drawn and measured.
    let height: CGFloat?
    let wanted: Bool
    @ViewBuilder let content: () -> Content
    @State private var near = false

    var body: some View {
        Group {
            if near || wanted || height == nil {
                VStack(alignment: .leading, spacing: 0) { content() }
            } else {
                Color.clear
            }
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .frame(height: height, alignment: .topLeading)
        .onGeometryChange(for: Bool.self) { proxy in
            guard let seen = proxy.bounds(of: .scrollView) else { return true }
            return BoardVisible.near(top: 0, bottom: proxy.size.height,
                                     seenTop: seen.minY, seenBottom: seen.maxY)
        } action: { if $0 { near = true } }
    }
}

/// One queued card, redrawn only when what it draws differs: every value here
/// is compared, what it is handed only to call is not (`.equatable()` at the
/// call site). Each of those reads the board when it runs.
struct BoardQueueCell: View {
    let card: BoardCard
    let place: Int
    let refusal: String
    let needsYou: Bool
    /// The presses its place in the line allows.
    let moves: [BoardQueueMove]
    let revealed: Bool
    let probed: Bool
    let chosen: Bool
    let ticked: Bool
    /// The Queue's tick boxes are on show.
    let ticking: Bool
    /// The question this card is asking.
    let asking: BoardCardAsk?
    /// One line, or a block.
    let lines: Bool
    /// Its epic's name while sorted by epic; "" otherwise.
    let epicName: String
    /// The card's list as it stands. The menus work it out for themselves; a
    /// change in it is what redraws them.
    let entries: [BoardCardMenu.Entry]

    let spot: (BoardCard) -> AnyView
    let open: (BoardCard) -> Void
    let actions: BoardCardActions
    let carry: (String) -> String
    let move: (BoardCard, BoardQueueMove, CardVia) -> Void
    let takeOut: (BoardCard, CardVia) -> Void
    let drop: ([String], BoardCard) -> Void
    let hover: (BoardCard, Bool) -> Void
    let probe: (BoardCard) -> AnyView

    @Environment(\.keyboardClaimsSuppressed) private var keyboardSuppressed

    #if DEBUG
    /// How many times any queued card's `body` ran, and the cards it ran for
    /// with the place each showed (`BoardQueueRowTests`). Debug builds only.
    @MainActor static var bodyEvaluations = 0
    @MainActor static var drawnPlaces: [String: Int] = [:]
    #endif

    var body: some View {
        #if DEBUG
        Self.bodyEvaluations += 1
        Self.drawnPlaces[card.id] = place
        #endif
        return face
    }

    @ViewBuilder
    private var face: some View {
        let mark = BoardQueueRow.waiting(card, refused: !refusal.isEmpty, needsYou: needsYou)
        let ready = card.queueReady != false
        let shown = Group {
            if lines {
                line(mark: mark)
            } else {
                BoardQueueBlock(
                    card: card, place: place, mark: mark,
                    under: under, refusal: refusal,
                    spoken: spoken(mark: mark),
                    moves: moves, actions: actions,
                    asking: asking,
                    glows: revealed,
                    open: { open(card) },
                    move: { move(card, $0, .row) }, takeOut: { takeOut(card, .row) })
            }
        }
        .background { probe(card) }
        .background { spot(card) }
        .overlay { ring }
        .overlay(alignment: .topLeading) {
            if ticking || ticked {
                BoardTickBox(ticked: ticked) { open(card) }
                    .padding(3)
                    .background(RoundedRectangle(cornerRadius: 3).fill(Look.card))
                    .offset(x: -6, y: -6)
            }
        }
        .modifier(BoardFrameReport(key: card.id))
        .contentShape(Rectangle())
        .dropDestination(for: String.self) { ids, _ in
            drop(ids, card)
            return true
        } isTargeted: { hovering in
            hover(card, hovering)
        }
        .contextMenu {
            BoardCardMenuItems(card: card, actions: actions, via: .contextMenu)
        }
        // A card that waits for another has no place to trade.
        if ready {
            shown.draggable(carry(card.id))
        } else {
            shown
        }
    }

    @ViewBuilder
    private var ring: some View {
        if chosen || ticked {
            RoundedRectangle(cornerRadius: lines ? 0 : Look.Radius.card, style: .continuous)
                .strokeBorder(Look.accent, lineWidth: 2)
                .allowsHitTesting(false)
        }
    }

    /// What it waits on, then its epic where the board is sorted by epic.
    private var under: String {
        let words = BoardQueueRow.under(card, place: place)
        return epicName.isEmpty ? words : words + " \u{00B7} " + epicName
    }

    private func spoken(mark: String) -> String {
        let ready = card.queueReady != false
        var spoken = BoardQueueLine.spoken(place: place, ready: ready,
                                           title: card.title, wait: card.queueWait)
        if !card.scoreSpoken.isEmpty { spoken += ", " + card.scoreSpoken }
        if !mark.isEmpty { spoken += ", " + mark.lowercased() }
        if ready && place == 1 && !card.queueReason.isEmpty { spoken += ", " + card.queueReason }
        if !epicName.isEmpty { spoken += ", " + epicName }
        if !refusal.isEmpty { spoken += ", " + refusal }
        return spoken
    }

    private func line(mark: String) -> some View {
        let ready = card.queueReady != false
        let isNext = ready && place == 1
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
                .accessibilityLabel(spoken(mark: mark))
                .accessibilityActions {
                    BoardCardMenuItems(card: card, actions: actions, via: .menu, keys: false)
                }
                // A button that cannot act is absent.
                ForEach(moves, id: \.self) { one in
                    button(one.label,
                           symbol: one == .later ? "arrow.up" : "arrow.down") { move(card, one, .row) }
                }
                button("Take out", symbol: "xmark") {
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
                .modifier(CardAskPopover(question: asking, actions: actions))
            }
            .frame(minHeight: BoardCardView.lineHeight)
            if !refusal.isEmpty {
                BoardQueueRefusal(words: refusal) { actions.putAway(card.id) }
                .padding(.leading, 42)
                .padding(.bottom, 3)
            }
        }
        .background { if revealed { Rectangle().fill(Look.accentSoft) } }
        .overlay(alignment: .bottom) { Rectangle().fill(Look.line).frame(height: 1) }
    }

    private func button(_ name: String, symbol: String,
                        press: @escaping () -> Void) -> some View {
        Button(action: press) {
            Image(systemName: symbol)
                .lookFont(.fine, .semibold)
                .frame(width: 22, height: 22)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(Look.accent)
        .quietHover()
        .clickable()
        .focusable(!keyboardSuppressed, interactions: .activate)
        .help("\(name): \(card.title)")
        .accessibilityLabel("\(name): \(card.title)")
    }
}

extension BoardQueueCell: Equatable {
    static func == (a: BoardQueueCell, b: BoardQueueCell) -> Bool {
        a.card == b.card && a.place == b.place && a.refusal == b.refusal
            && a.needsYou == b.needsYou && a.moves == b.moves && a.revealed == b.revealed
            && a.probed == b.probed && a.chosen == b.chosen && a.ticked == b.ticked
            && a.ticking == b.ticking && a.asking == b.asking && a.lines == b.lines
            && a.epicName == b.epicName && a.entries == b.entries
    }
}

/// Why a queued card's press was turned down, with the way to put it away.
private struct BoardQueueRefusal: View {
    let words: String
    let putAway: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(words)
                .lookFont(.detail)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button(action: putAway) {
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
    }
}

/// One queued card in the Queue column: its number or Next, its title, and
/// what it waits for with its score. The presses stand over the score under
/// the pointer or the keyboard, so they take no room from the words.
private struct BoardQueueBlock: View {
    let card: BoardCard
    let place: Int
    let mark: String
    let under: String
    let refusal: String
    let spoken: String
    let moves: [BoardQueueMove]
    let actions: BoardCardActions
    let asking: BoardCardAsk?
    let glows: Bool
    let open: () -> Void
    let move: (BoardQueueMove) -> Void
    let takeOut: () -> Void

    @State private var pointed = false
    @FocusState private var focused: Bool
    @Environment(\.keyboardClaimsSuppressed) private var keyboardSuppressed

    var body: some View {
        let ready = card.queueReady != false
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        VStack(alignment: .leading, spacing: 5) {
            Button(action: open) {
                VStack(alignment: .leading, spacing: 5) {
                    if !mark.isEmpty {
                        Label(mark, systemImage: "hand.raised.fill")
                            .lookFont(.detail, .semibold)
                            .foregroundStyle(Look.needsYou)
                            .lineLimit(1)
                    }
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(BoardQueueLine.placeWord(place, ready: ready))
                            .lookFont(.fine, .semibold)
                            .monospacedDigit()
                            .foregroundStyle(ready ? Look.accent : Look.muted)
                            .padding(.horizontal, 6)
                            .frame(minWidth: 20, minHeight: 20)
                            .background(Capsule().fill(ready ? Look.accentSoft : Look.track))
                            .fixedSize()
                        Text(card.title.isEmpty ? "untitled" : card.title)
                            .lookFont(.body, .semibold)
                            .foregroundStyle(ready ? Look.text : Look.muted)
                            .lineLimit(3)
                            .multilineTextAlignment(.leading)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .modifier(BoardFrameReport(key: "title:\(card.id)"))
                    }
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: ready ? "clock" : "hourglass")
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                        Text(under)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .lineLimit(3)
                            .multilineTextAlignment(.leading)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        if !card.scoreWords.isEmpty {
                            Text(card.scoreWords)
                                .lookFont(.fine)
                                .monospacedDigit()
                                .foregroundStyle(Look.muted)
                                .fixedSize()
                        }
                    }
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .focusable(!keyboardSuppressed, interactions: .activate)
            .accessibilityLabel(spoken)
            .accessibilityActions {
                BoardCardMenuItems(card: card, actions: actions, via: .menu, keys: false)
            }
            if !refusal.isEmpty {
                BoardQueueRefusal(words: refusal) { actions.putAway(card.id) }
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 8)
        .background { shape.fill(Look.card) }
        .overlay(alignment: .topTrailing) {
            presses
                .padding(4)
                .opacity(pointed || focused ? 1 : 0)
                .allowsHitTesting(pointed || focused)
        }
        .overlay {
            if glows {
                shape.strokeBorder(Look.accent, lineWidth: 2).allowsHitTesting(false)
            }
        }
        .lookContrastEdge(shape)
        .onHover { pointed = $0 }
        .modifier(CardAskPopover(question: asking, actions: actions))
    }

    private var presses: some View {
        HStack(spacing: 0) {
            ForEach(moves, id: \.self) { one in
                press(one.label, one == .later ? "arrow.up" : "arrow.down") { move(one) }
            }
            press("Take out", "xmark", takeOut)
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
            .focused($focused)
            .accessibilityLabel("More card actions")
        }
        .padding(.horizontal, 2)
        .background(Capsule().fill(Look.raised))
        .overlay(Capsule().strokeBorder(Look.line, lineWidth: 1))
    }

    private func press(_ name: String, _ symbol: String,
                       _ act: @escaping () -> Void) -> some View {
        Button(action: act) {
            Image(systemName: symbol)
                .lookFont(.fine, .semibold)
                .frame(width: 22, height: 22)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .foregroundStyle(Look.accent)
        .clickable()
        .focused($focused)
        .focusable(!keyboardSuppressed, interactions: .activate)
        .accessibilityLabel("\(name): \(card.title)")
    }
}

/// How many agents may work at once in one project: minus, the number, plus,
/// along the Mac's own list (`BoardQueueRules.step`). Presses within a second
/// go as one.
struct BoardAgentsAtOnce: View {
    let project: String
    let limit: Int
    let choices: [Int]
    /// The words take the free width, the counter the right edge.
    let fill: Bool
    let set: (Int) -> Void

    @State private var burst: BoardQueueRules.Burst?
    /// The number sent and not yet reported.
    @State private var settling: String?
    @State private var refused = false

    private var shown: Int {
        BoardQueueRules.shown(burst, settling: settling, limit: limit, shared: limit)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 8) {
                Text("Agents at once")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                if fill { Spacer(minLength: 4) }
                HStack(spacing: 0) {
                    step("minus", by: -1)
                    Text("\(shown)")
                        .lookFont(.detail, .semibold)
                        .monospacedDigit()
                        .foregroundStyle(Look.text)
                        .frame(minWidth: 24)
                    step("plus", by: 1)
                }
                .background(Capsule().fill(Look.track))
                .fixedSize()
            }
            if refused {
                Text("The number was not taken. Try again.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Agents at once in \(project)")
        .accessibilityValue("\(shown)")
        .accessibilityAdjustableAction { direction in
            press(direction == .increment ? 1 : -1)
        }
        .task(id: burst) {
            guard let now = burst else { return }
            try? await Task.sleep(for: .seconds(BoardQueueRules.settleSeconds))
            guard !Task.isCancelled else { return }
            burst = nil
            guard now.value != limit else { return }
            settling = String(now.value)
            set(now.value)
        }
        .task(id: settling) {
            guard settling != nil else { return }
            // The number goes through the menu bar, which answers with the
            // board's own number or not at all.
            try? await Task.sleep(for: .seconds(BoardQueueRules.holdSeconds))
            guard !Task.isCancelled else { return }
            settling = nil
            refused = true
        }
        .onChange(of: limit) { _, _ in
            settling = nil
            refused = false
        }
        .onDisappear {
            // A column that folds within the second still means the press.
            if let burst, burst.value != limit { set(burst.value) }
        }
    }

    private func press(_ by: Int) {
        guard let next = BoardQueueRules.step(shown, by: by, choices: choices) else { return }
        refused = false
        burst = BoardQueueRules.Burst(value: next, at: Date())
    }

    private func step(_ symbol: String, by: Int) -> some View {
        let can = BoardQueueRules.step(shown, by: by, choices: choices) != nil
        return Button { press(by) } label: {
            Image(systemName: symbol)
                .lookFont(.fine, .bold)
                .foregroundStyle(Look.text)
                .frame(width: 26, height: Look.Size.small)
                .contentShape(Rectangle())
        }
        .buttonStyle(LookBareStyle(shape: Capsule()))
        .disabled(!can)
    }
}
