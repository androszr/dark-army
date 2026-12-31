import Foundation

/// What one board tile reads, as a value.
///
/// The tile used to observe the whole `BoardState` — thirty-odd published
/// slots — so a tick, a keystroke in the search, a drag passing over another
/// card or a card window opening redrew every tile on the board (28 Sep 2026:
/// "the app works slow on browsing, selecting"). `BoardView` now works this
/// out per card and hands it in; the tile holds the state for its presses
/// only, never observed, and redraws when *its* facts differ.
///
/// Every field is about this card alone, except `ticking` and
/// `showsProjectChip`, which are row- and board-wide but change only on a
/// deliberate press.
struct BoardTileFacts: Equatable {
    /// The card's state in words, the rule the iPhone reads too.
    var reading = CardStateRule.read(BoardCard(), facts: CardStateFacts(), now: 0)
    /// The cast slug of the session on the card; "" draws the kind's symbol.
    var faceSlug = ""
    /// When the session on the card started waiting, 0 when it is not or the
    /// moment is unknown: the tile counts the minutes from here itself.
    var waitingSince = 0.0
    var lookState = LookFace.State.quiet
    var epicName = ""
    /// The card's one button; nil while its next step cannot be pressed.
    var verb: CardActionWeight.Verb? = nil
    /// A press this card holds for five seconds.
    var held: LookPresses.Press? = nil
    /// The question this card is asking, when the tile is where it is drawn.
    var ask: BoardCardAsk? = nil
    var starting = false
    var deleting = false
    /// Refine pressed and not yet on a snapshot (`BoardState.refining`).
    var refiningPressed = false
    /// A verb sent and not yet picked up (`BoardState.verbPressed`).
    var verbPressed = false
    var revealed = false
    var dropTargeted = false
    /// The daemon's words for this card's last refusal; empty for none.
    var refusal = ""
    /// Whether that refusal offers Try again (`BoardState.retryOffers`).
    var offersRetry = false
    /// Whether a session's terminal can be jumped to.
    var canJump = false
    /// The keyboard is on this card (`BoardPick.chosen`).
    var chosen = false
    var ticked = false
    /// Its column draws tick boxes.
    var ticking = false
    /// Whether the face names its project — `singleProject == nil`.
    var showsProjectChip = false

    /// What `CardStateRule` needs to know about one card, composed as the
    /// phone does (`BoardTiles.swift`, `cardStateFacts`).
    /// `rowsAt` is when the rows were composed (`BoardFeed.rowsTime`).
    static func stateFacts(card: BoardCard, board: Board,
                           row: (String) -> FleetRow?, rowsAt: Double) -> CardStateFacts {
        var facts = CardStateFacts()
        let session = !card.sessionId.isEmpty ? card.sessionId
            : (card.isRefining ? card.refineSessionId : "")
        if !session.isEmpty, let found = row(session) {
            let agent = found.agent
            facts.bucket = found.bucket == "waiting" || found.bucket == "running"
                ? found.bucket : ""
            facts.agent = agent.nickname
            if rowsAt > 0 && !agent.idleIsAge {
                facts.waitingSince = rowsAt - agent.idleSeconds
            }
            let labels = Set(agent.subagentRows.map(\.label))
            facts.checking = labels.contains("bc-verifier")
                || labels.contains("bc-bug-auditor")
        }
        facts.place = card.queuePlace
        facts.isLive = CardStateRule.isLive(card, in: board.live)
        return facts
    }

    @MainActor
    init(card: BoardCard, state: BoardState, chrome: BoardChrome,
         board: Board = Board(), row: (String) -> FleetRow? = { _ in nil },
         now: Double = 0, rowsAt: Double = 0, press: LookPresses.Press? = nil,
         askAtEdge: Bool = false, epicTitles: [String: String]? = nil) {
        let id = card.id
        let stateFacts = Self.stateFacts(card: card, board: board, row: row, rowsAt: rowsAt)
        reading = CardStateRule.read(card, facts: stateFacts, now: now)
        if reading.kind == .needsAnswer { waitingSince = stateFacts.waitingSince }
        let session = !card.sessionId.isEmpty ? card.sessionId
            : (card.isRefining ? card.refineSessionId : "")
        if !session.isEmpty, let found = row(session) {
            faceSlug = Cast.character(for: found.agent)
            lookState = found.bucket == "waiting" ? .needsYou
                : (found.bucket == "running" ? .working : .quiet)
        }
        // Named where no box names it: In progress and Done draw none, and
        // sorted by epic neither does any column while epics are hidden.
        let flat = state.showsEpics && (card.column == BoardColumn.inProgress.rawValue
            || card.column == BoardColumn.done.rawValue)
        let boxed = state.showsEpics && BoardEpics.groups(card.column)
        if !card.epicId.isEmpty, flat || (state.sort == .epic && !boxed) {
            epicName = epicTitles.map { $0[card.epicId] ?? "" }
                ?? board.epics.first { $0.id == card.epicId }?.title ?? ""
        }
        starting = state.starting.contains(id)
        deleting = state.deleting.contains(id)
        refiningPressed = state.refining.contains(id)
        verbPressed = state.verbPressed[id] != nil
        if let press, press.id.hasPrefix(BoardCardActions.pressID(id, "")) { held = press }
        if !askAtEdge, let question = state.cardAsk, question.cardId == id { ask = question }
        verb = CardMainVerb.of(card, board: chrome)
        // A press on its way offers no second one.
        if held != nil || starting || deleting || verbPressed
            || (refiningPressed && verb == .refine) {
            verb = nil
        }
        revealed = state.revealedCard == id
        if case .card(let target) = state.drag.dropTarget { dropTargeted = target == id }
        refusal = state.refusals[id] ?? ""
        offersRetry = state.retryOffers[id] != nil
        // `BoardCardActions.jumpRow`'s own candidates: a mark that jumps nowhere
        // is worse than none.
        canJump = CardSessionDoors.candidates(card)
            .contains { row($0)?.agent.isJumpable == true }
        chosen = state.pick.chosen == id
        ticked = state.pick.ticked.contains(id)
        ticking = state.pick.column == card.column || ticked
        showsProjectChip = state.singleProject == nil
    }

    init() {}

    /// The state's detail at `now`: a wait is counted from `waitingSince`, in
    /// the rule's own words, because no frame arrives to say a minute passed.
    func detail(_ card: BoardCard, at now: Date) -> String {
        guard reading.kind == .needsAnswer, waitingSince > 0 else { return reading.detail }
        var facts = CardStateFacts()
        facts.bucket = "waiting"
        facts.waitingSince = waitingSince
        return CardStateRule.read(card, facts: facts, now: now.timeIntervalSince1970).detail
    }
}

/// One tile as the row's `ForEach` sees it: the card, its facts and the
/// board-wide chrome, so a change to any of them is a change to the data.
///
/// The lazy grid does not re-run its `ForEach` content when the data it was
/// handed compares equal — the content closure captures nothing it can see
/// moving, and the tile observes nothing. With the card alone as the data, a
/// press that changed only `BoardState` built fresh facts that no tile ever
/// received (2 Oct 2026).
struct BoardTileItem: Identifiable, Equatable {
    let card: BoardCard
    let facts: BoardTileFacts
    let chrome: BoardChrome
    /// Tile or line (`BoardRowDensity.Face`).
    var face: BoardRowDensity.Face = .tile
    var id: String { card.id }
}
