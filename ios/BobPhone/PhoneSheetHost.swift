import SwiftUI

/// A route carries exactly one subject; equality means the same destination,
/// so another press refreshes its payload without adding a duplicate rung.
struct PhoneSheet: Identifiable, Equatable {
    enum Subject {
        case agent(Agent, Category)
        case card(BoardCard)
        case catchUp([DecisionItem]?)
        case decision(DecisionItem)
        case workFile(String, Int, WorkRecordFile)
        case notification(PendingReceipt)
    }
    let subject: Subject

    static func agent(_ agent: Agent, _ category: Category) -> Self { Self(subject: .agent(agent, category)) }
    static func card(_ card: BoardCard) -> Self { Self(subject: .card(card)) }
    static func catchUp(_ items: [DecisionItem]? = nil) -> Self { Self(subject: .catchUp(items)) }
    static func decision(_ item: DecisionItem) -> Self { Self(subject: .decision(item)) }
    static func workFile(_ cardId: String, _ index: Int, _ file: WorkRecordFile) -> Self {
        Self(subject: .workFile(cardId, index, file))
    }
    static func notification(_ receipt: PendingReceipt) -> Self { Self(subject: .notification(receipt)) }

    // Aliases keep the Foundation-only rule table authoritative.
    static let initialDetent = PhoneSheetKind.initialDetent
    static let detents = PhoneSheetKind.detents
    static let onKeyboard = PhoneSheetKind.onKeyboard
    static let presentsTerminalFullScreen = PhoneSheetKind.presentsTerminalFullScreen
    static let answers = PhoneSheetKind.answers

    var kind: PhoneSheetKind {
        switch subject {
        case .agent: return .agent
        case .card: return .card
        case .catchUp: return .catchUp
        case .decision: return .decision
        case .workFile: return .workFile
        case .notification: return .notification
        }
    }
    /// The one subject fact the rule table reads: a card's column decides
    /// whether it is answered from half height. Nil for every other kind.
    var cardColumn: String? {
        if case .card(let card) = subject { return card.column }
        return nil
    }
    /// The row the card was opened from, for the count: a queued card is
    /// drawn in Queue, whatever column it is stored in.
    var openedRow: String? {
        if case .card(let card) = subject, card.isQueued { return "queue" }
        return cardColumn
    }
    var id: String {
        let key: String
        switch subject {
        case .agent(let agent, _): key = agent.sessionId
        case .card(let card): key = card.id
        case .catchUp(let items): key = items?.map(\.id).joined(separator: "/") ?? "all"
        case .decision(let item): key = item.id
        case .workFile(let cardId, let index, _): key = "\(cardId)/\(index)"
        case .notification(let receipt): key = "\(receipt.generation)/\(receipt.receiptId)/\(receipt.sequence)"
        }
        return kind.rawValue + "/" + key
    }
    var title: String {
        switch subject {
        case .agent(let agent, _): return agent.nickname.isEmpty ? String(agent.sessionId.prefix(8)) : agent.nickname
        case .card(let card): return card.title.isEmpty ? "untitled" : card.title
        case .catchUp(let items): return items == nil ? "Catch up" : "Notification group"
        case .decision(let item): return item.title
        case .workFile(_, _, let file): return file.path
        case .notification: return "Notification"
        }
    }
    static func == (lhs: Self, rhs: Self) -> Bool { lhs.id == rhs.id }
}

/// The trail as data, for the saved place (`PhonePlace.swift`).
extension PhoneSheet {
    /// Kind and key for the three subjects the place restores — an agent,
    /// a card, the whole Catch up list — and nil for the rest.
    var placeEntry: PhonePlace.Entry? {
        switch subject {
        case .agent(let agent, _): return PhonePlace.Entry(kind: kind.rawValue, key: agent.sessionId)
        case .card(let card): return PhonePlace.Entry(kind: kind.rawValue, key: card.id)
        case .catchUp(.none): return PhonePlace.Entry(kind: kind.rawValue, key: "all")
        default: return nil
        }
    }

    /// The subject a saved rung names, against the picture the phone holds:
    /// an agent by its session, a card by its id. Nil where the picture no
    /// longer lists it — never a guess, never a fetch.
    static func fromPlace(_ entry: PhonePlace.Entry, snapshot: Snapshot) -> PhoneSheet? {
        switch entry.kind {
        case PhoneSheetKind.agent.rawValue:
            guard let (agent, category) = PhoneInbox.uniqueAgent(
                session: entry.key, agents: snapshot.agents) else { return nil }
            return .agent(agent, category)
        case PhoneSheetKind.card.rawValue:
            guard let card = snapshot.board.cards.first(where: { $0.id == entry.key }) else { return nil }
            return .card(card)
        case PhoneSheetKind.catchUp.rawValue:
            return entry.key == "all" ? .catchUp() : nil
        default:
            return nil
        }
    }
}

@MainActor
extension PhonePlace.CardDraft {
    /// What a card rung holds, or nil when nothing was typed or opened.
    /// The editors' text is kept only once the person touched them, with
    /// the revision it was typed against; an untouched editor is seeded from
    /// the card again. `note` is the Mac's words, not the person's: not kept.
    init?(held: PhoneCardDraftState) {
        let base = held.draftTouched ? held.editRevision : nil
        let touched = base != nil
        let change = held.keptChange
        guard touched || held.editing || held.messageOpen
                || !held.messageText.isEmpty || change != nil else { return nil }
        self.init(title: touched ? held.draftTitle : "",
                  summary: touched ? held.draftSummary : "",
                  prompt: touched ? held.draftPrompt : "",
                  priority: touched ? held.draftPriority : "",
                  area: touched ? held.draftArea : "",
                  draftFor: touched ? held.draftFor : "",
                  touched: touched, baseRevision: base, editing: held.editing,
                  messageOpen: held.messageOpen, messageText: held.messageText,
                  changeColumn: change == nil ? "" : held.changeColumn ?? "",
                  changeText: change?.text ?? "", changeOver: change?.over ?? "",
                  changeDoneAt: change == nil ? nil : held.changeDoneAt)
    }

    /// Hand the saved text back to a fresh rung's draft. `draftFor` and
    /// `draftTouched` stop the card screen reseeding the editors over it;
    /// `editRevision` makes its Save quote the revision the text was typed
    /// against, so a card changed since is refused with the Mac's copy.
    /// Touched text with no revision (an older file) is not restored.
    func fill(_ held: PhoneCardDraftState) {
        held.messageOpen = messageOpen
        held.messageText = messageText
        fillChange(held)
        guard touched, let baseRevision else { return }
        // The editor reopens only with its own text: an open editor seeded
        // afresh would mark itself touched and block the full read's refill.
        held.editing = editing
        held.editRevision = baseRevision
        held.draftTitle = title
        held.draftSummary = summary
        held.draftPrompt = prompt
        held.draftPriority = priority
        held.draftArea = area
        held.draftFor = draftFor
        held.draftTouched = true
    }

    /// The change box's part alone; nothing when none was kept.
    func fillChange(_ held: PhoneCardDraftState) {
        guard !changeColumn.isEmpty || !changeText.isEmpty || !changeOver.isEmpty
        else { return }
        held.changeColumn = changeColumn.isEmpty ? nil : changeColumn
        held.changeDraft = AnotherPass.Draft(text: changeText, over: changeOver)
        held.changeDoneAt = changeDoneAt
    }
}

/// Text and its revision context survive Back; live controls never live here.
@MainActor
final class PhoneCardDraftState: ObservableObject {
    @Published var note = ""
    @Published var cardFull: CardFull?
    @Published var draftTitle = ""
    @Published var draftSummary = ""
    @Published var draftPrompt = ""
    @Published var draftPriority = ""
    @Published var draftArea = ""
    @Published var draftFor = ""
    @Published var draftTouched = false
    /// The revision the touched editors were typed against; nil while
    /// untouched. What a guarded Save quotes, so a restored edit is still
    /// refused against a card changed since.
    @Published var editRevision: Int?
    /// The fields of the copy the editors were seeded from, pinned beside
    /// `editRevision` at the first keystroke: the base of the automatic merge
    /// (`CardSaveMerge`). nil while untouched and on a restored draft, which
    /// has no base and so never merges.
    @Published var editBase: [String: String]?
    @Published var editing = false
    @Published var conflict: CardStated?
    @Published var cachedPlanText: String?
    @Published var planDetailOpen = false
    @Published var messageOpen = false
    @Published var messageText = ""
    @Published var sendNote = ""
    /// The column a Reopen (or a move out of Done) is headed for while the
    /// box asks what should change; nil while the box is closed. On a card
    /// already out of Done it is that card's own column: Edit.
    @Published var changeColumn: String?
    /// What has been typed into that box, nil when nothing is kept.
    @Published var changeDraft: AnotherPass.Draft?
    /// The card's `done_at` when the box was asking about a finished card;
    /// nil for an edit of waiting words.
    var changeDoneAt: Double?
    /// The Edit page's choices not saved yet: nil is the card's own.
    @Published var draftTool: String?
    @Published var draftModel: String?
    @Published var draftEffort: String?
    @Published var draftColumn: String?
    @Published var draftLinks: [String]?
    /// Which parts of a two-version card take the Mac's words.
    @Published var macPicked: Set<String> = []
    @Published var lookAtBoth = false

    /// The change box's words worth keeping: an open box, or a cancelled one
    /// whose words differ from the card's.
    var keptChange: AnotherPass.Draft? {
        guard let draft = changeDraft,
              changeColumn != nil || draft.text != draft.over else { return nil }
        return draft
    }

    /// The card screen arrives over a box left open. A box that asked about a
    /// finished round is dropped once the card is seen to have left that
    /// round; else an edit that landed closes it and newer stored words
    /// replace it.
    func settleChange(column: String, stored: String, doneAt: Double) {
        if let asked = changeDoneAt, column != "done" || doneAt != asked {
            changeColumn = nil
            changeDraft = nil
            changeDoneAt = nil
            return
        }
        guard changeColumn != nil, let draft = changeDraft else { return }
        let done = column == "done"
        let landed = !done && AnotherPass.cleaned(draft.text) == stored
        guard landed || draft.over != stored else { return }
        changeDraft = AnotherPass.settled(draft: draft, stored: stored, done: done)
        if changeDraft == nil { changeColumn = nil }
    }

    func resetChoices() {
        draftTool = nil
        draftModel = nil
        draftEffort = nil
        draftColumn = nil
        draftLinks = nil
        macPicked = []
        lookAtBoth = false
    }
}

@MainActor
final class PhoneReplyDraft: ObservableObject {
    @Published var text = ""
}

/// One actual rung, even when the same subject occurs twice in a trail.
/// Memory only, discarded with that rung, never a second persisted cache.
@MainActor
final class PhoneSheetEntryState {
    /// A subject can occur twice in the trail; the mounted view belongs to
    /// this particular entry and must recover this entry's StateObjects.
    let id = UUID()
    /// The pairing this rung was made under.
    let pairing = PhonePlaceStore.shared.identity
    private var cards: [String: PhoneCardDraftState] = [:]
    private var replies: [String: PhoneReplyDraft] = [:]
    private var notification: (route: PendingReceipt, epoch: Int, page: CatchUpPage)?
    /// The agent page this rung shows, so Back and a restore return to it.
    /// A fresh rung says Main until its agent screen applies the agent's
    /// remembered page (`opensFromMemory`); a restored rung says its own.
    var agentScreen: AgentScreen = AgentScreen.defaultScreen
    /// Set only by `PhoneSheetRouter.freshState(for:)` on a new agent rung;
    /// consumed once by that agent's screen, which then opens on the page the
    /// agent was last left on.
    var opensFromMemory = false

    init() {}

    /// A rung rebuilt from the saved place (or a displaced draft): the page
    /// it was on — the raw terminal demoted to the chat — and the text typed into it.
    init(restoring saved: PhonePlace.Entry?) {
        guard let saved else { return }
        agentScreen = AgentScreen(rawValue: PhonePlaceRules.restoredScreen(saved.agentScreen))
            ?? AgentScreen.defaultScreen
        if !saved.replyText.isEmpty {
            replyDraft(for: saved.key).text = saved.replyText
        }
        if let draft = saved.cardDraft {
            draft.fill(cardDraft(for: saved.key))
        }
    }

    /// This rung as the saved place records it; nil for a subject the place
    /// never restores.
    func placeEntry(for sheet: PhoneSheet) -> PhonePlace.Entry? {
        guard var entry = sheet.placeEntry else { return nil }
        if sheet.kind == .agent { entry.agentScreen = agentScreen.rawValue }
        entry.replyText = replies[entry.key]?.text ?? ""
        entry.cardDraft = cards[entry.key].flatMap(PhonePlace.CardDraft.init(held:))
        // A sheet left open over an un-pair carries no change words on.
        if pairing != PhonePlaceStore.shared.identity {
            entry.cardDraft?.changeColumn = ""
            entry.cardDraft?.changeText = ""
            entry.cardDraft?.changeOver = ""
            entry.cardDraft?.changeDoneAt = nil
        }
        return entry
    }

    func cardDraft(for id: String) -> PhoneCardDraftState {
        if let held = cards[id] { return held }
        let draft = PhoneCardDraftState()
        PhonePlaceStore.shared.takeChangeWords(card: id)?.fillChange(draft)
        cards[id] = draft
        return draft
    }

    func replyDraft(for sessionId: String) -> PhoneReplyDraft {
        if let held = replies[sessionId] { return held }
        let draft = PhoneReplyDraft()
        replies[sessionId] = draft
        return draft
    }

    /// Every card held on this rung with change-box words worth keeping,
    /// whatever opened it (a card, a decision, Catch up, a notification).
    func keptChangeWords() -> [(card: String, draft: PhonePlace.CardDraft)] {
        cards.compactMap { id, held in
            guard let draft = held.keptChange else { return nil }
            return (id, PhonePlace.CardDraft(
                changeColumn: held.changeColumn ?? "",
                changeText: draft.text, changeOver: draft.over,
                changeDoneAt: held.changeDoneAt))
        }
    }

    /// Called only after the original receipt authorization has succeeded.
    func rememberNotification(_ page: CatchUpPage, route: PendingReceipt,
                              authorized: Bool, requestGeneration: Int) {
        guard authorized, page.available else { return }
        notification = (route, requestGeneration, page)
    }

    /// Consuming a receipt does not revoke the page already being read.
    /// A lock or pairing change does: neither may recover that old page.
    func resolvedNotification(for route: PendingReceipt, unlocked: Bool,
                              generation: String, requestGeneration: Int) -> CatchUpPage? {
        guard unlocked, route.generation == generation,
              let held = notification, held.route == route,
              held.epoch == requestGeneration else { return nil }
        return held.page
    }
}

/// What a card's or an agent's own top takes from the frame it stands in: Back where the
/// sheet has a trail, Close, and the sideways swipe with its spoken names. Nil
/// where a card is pushed without a frame; its bar then draws Back.
struct PhoneSheetChrome {
    var back: (() -> Void)?
    var close: () -> Void
    var labels: (next: String, previous: String)?
    var move: (AgentSheetSwipe.Direction) -> Void
    /// The waiting agent's place in the line, nil for one waiter or none.
    var position: AgentSheetSwipe.Position? = nil
    /// Full height (`true`) or half, for a page inside the sheet.
    var height: (Bool) -> Void = { _ in }
}

private struct PhoneSheetChromeKey: EnvironmentKey {
    static let defaultValue: PhoneSheetChrome? = nil
}

private struct PhoneSheetEntryKey: EnvironmentKey {
    static let defaultValue: PhoneSheetEntryState? = nil
}

/// The sheet's current height, for content that draws differently at full
/// height (the agent sheet's Close). A `SheetDetent`, never a
/// `PresentationDetent`, so a rule reading it stays Foundation-only. Nil
/// outside a sheet.
private struct PhoneSheetDetentKey: EnvironmentKey {
    static let defaultValue: SheetDetent? = nil
}

extension EnvironmentValues {
    var phoneSheetChrome: PhoneSheetChrome? {
        get { self[PhoneSheetChromeKey.self] }
        set { self[PhoneSheetChromeKey.self] = newValue }
    }
    var phoneSheetEntry: PhoneSheetEntryState? {
        get { self[PhoneSheetEntryKey.self] }
        set { self[PhoneSheetEntryKey.self] = newValue }
    }
    var phoneSheetDetent: SheetDetent? {
        get { self[PhoneSheetDetentKey.self] }
        set { self[PhoneSheetDetentKey.self] = newValue }
    }
}

@MainActor
final class PhoneSheetRouter: ObservableObject {
    static let MAX_DEPTH = 3
    @Published private(set) var stack: [PhoneSheet] = []
    var top: PhoneSheet? { stack.last }
    private var entryStates: [PhoneSheetEntryState] = []
    var topState: PhoneSheetEntryState? { entryStates.last }
    /// Whether the hosted-terminal cover is up. **Not published**: flipping it
    /// must not rebuild the detent sheet under a first-responder cover, which
    /// is the UIKit crash. The keyboard observer reads it; nothing draws it.
    var terminalPresented = false
    /// A session the Terminals screen asked to open on its Terminal tab.
    /// Read once by that agent's screen on arrival and cleared; not
    /// published, `terminalPresented`'s reason.
    var terminalRequest: String?

    /// UIKit presents one stable item for the whole trail. Changing the
    /// subject must not dismiss the presenter and write nil into its binding.
    struct Presentation: Identifiable { let id = UUID() }
    private let presentationIdentity = Presentation()
    var presentation: Presentation? { top == nil ? nil : presentationIdentity }

    /// Set on the router of a sheet with a page of its own (`AgentSideSheet`):
    /// what is opened there goes to the app's trail, not onto this one.
    var handOff: ((PhoneSheet) -> Void)?

    /// Show `entry` on the trail. The agent sheet's swipe does not come through
    /// here: it replaces the top rung with `replaceTop(_:)`.
    func show(_ entry: PhoneSheet) {
        if let handOff {
            handOff(entry)
            return
        }
        if top == entry {
            // Refresh the seed while preserving the text already being edited.
            stack[stack.count - 1] = entry
            return
        } else if stack.count == Self.MAX_DEPTH {
            keepChangeWords(from: (stack.count - 1)..<stack.count)
            swapTop(entry)
        } else {
            entryStates.append(freshState(for: entry))
            stack.append(entry)
        }
        noteUsage(opened: entry, how: .tap)
    }

    /// The phone's own usage notes (`PhoneAnalytics`): the top sheet, and a
    /// card's open. Kind and column only — never a title or an id.
    private func noteUsage(opened: PhoneSheet? = nil, how: PhoneArrival = .tap) {
        let notes = PhoneAnalytics.shared
        if let opened, opened.kind == .card {
            notes.cardOpened(column: opened.openedRow, how: how)
        }
        notes.sheetTop(top?.kind)
    }

    /// Words typed into *What should change?* outlive the rung: the next open
    /// of that card takes them back (`freshState`). Memory only.
    private func keepChangeWords(from rungs: Range<Int>) {
        for index in rungs {
            let state = entryStates[index]
            for kept in state.keptChangeWords() {
                PhonePlaceStore.shared.keepChangeWords(kept.draft, card: kept.card,
                                                       pairing: state.pairing)
            }
        }
    }

    /// Put `entry` in the top rung with a fresh state, so the content remounts.
    private func swapTop(_ entry: PhoneSheet) {
        entryStates[entryStates.count - 1] = freshState(for: entry)
        stack[stack.count - 1] = entry
    }

    /// The agent sheet's swipe: the top rung becomes `entry` without the
    /// sheet closing. Not `back()` then `show()`: the trail must not grow with
    /// agents swiped past, Back must return to the list, and at one rung
    /// `back()` would empty the stack and dismiss the sheet. The displaced
    /// rung's typed text is parked (memory only) for a swipe back; an equal
    /// subject is a refresh, never a remount.
    func replaceTop(_ entry: PhoneSheet) {
        guard let current = top, let state = topState else { return }
        guard current != entry else { show(entry); return }
        if let kept = state.placeEntry(for: current) {
            PhonePlaceStore.shared.keepDrafts(of: [kept])
        }
        swapTop(entry)
        noteUsage(opened: entry, how: .swipe)
    }

    /// A new rung, carrying the text a tap or a draft displaced from the
    /// saved place when this is that subject (`PhonePlaceStore.setAside`).
    private func freshState(for entry: PhoneSheet) -> PhoneSheetEntryState {
        let fresh: PhoneSheetEntryState
        if let displaced = PhonePlaceStore.shared.takeOrphanDraft(for: entry.id) {
            fresh = PhoneSheetEntryState(restoring: displaced)
        } else {
            fresh = PhoneSheetEntryState()
        }
        fresh.opensFromMemory = entry.kind == .agent
        return fresh
    }

    /// Replace the trail with rungs rebuilt from the saved place, in one
    /// assignment each (`route(_:)`'s shape) so the presenter flips nil to
    /// item once rather than animating a presentation per rung.
    func restore(_ trail: [(PhoneSheet, PhonePlace.Entry)]) {
        let rungs = Array(trail.prefix(Self.MAX_DEPTH))
        entryStates = rungs.map { PhoneSheetEntryState(restoring: $0.1) }
        stack = rungs.map(\.0)
        if let top { noteUsage(opened: top, how: .restore) }
    }

    /// The trail as the saved place records it, bottom first, stopping at
    /// the first rung it never restores.
    func placeTrail() -> [PhonePlace.Entry] {
        var trail: [PhonePlace.Entry] = []
        for (sheet, state) in zip(stack, entryStates) {
            guard let entry = state.placeEntry(for: sheet) else { break }
            trail.append(entry)
        }
        return trail
    }
    func back() {
        guard !stack.isEmpty else { return }
        keepChangeWords(from: (stack.count - 1)..<stack.count)
        entryStates.removeLast()
        stack.removeLast()
        noteUsage()
    }
    func close() {
        keepChangeWords(from: 0..<stack.count)
        entryStates.removeAll()
        stack.removeAll()
        noteUsage()
    }
    func route(_ receipt: PendingReceipt) {
        keepChangeWords(from: 0..<stack.count)
        entryStates = [PhoneSheetEntryState()]
        stack = [.notification(receipt)]
        noteUsage(opened: top, how: .notification)
    }
}

private extension SheetDetent {
    var presentation: PresentationDetent { self == .medium ? .medium : .large }
}

/// The router for a tab that only calls `show`: read as a plain value, so
/// opening a sheet does not redraw the screen behind it.
private struct PhoneSheetsKey: EnvironmentKey {
    static let defaultValue: PhoneSheetRouter? = nil
}

extension View {
    /// The router, both ways a screen reads it.
    func phoneSheets(_ router: PhoneSheetRouter) -> some View {
        environmentObject(router).environment(\.phoneSheets, router)
    }
}

extension EnvironmentValues {
    var phoneSheets: PhoneSheetRouter? {
        get { self[PhoneSheetsKey.self] }
        set { self[PhoneSheetsKey.self] = newValue }
    }
}

/// The one sheet's chrome stays mounted while its keyed subject changes.
struct PhoneSheetFrame: View {
    @EnvironmentObject private var router: PhoneSheetRouter
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.decryptFeedback) private var decryptFeedback
    @ObservedObject var client: PhoneClient
    @ObservedObject var outbox: OutboxStore
    @State private var detent: SheetDetent = .large
    @State private var offeredDetents: Set<PresentationDetent> = [.medium, .large]
    @State private var didAimInitialDetent = false
    @State private var resolvedNotification: UUID?
    /// The surface inside this sheet names itself here on arrival, and the
    /// header plays its caption; the content reserves no strip of its own.
    @StateObject private var captionHost = DecryptCaptionHost()

    private var kind: PhoneSheetKind { router.top?.kind ?? .card }
    private var column: String? { router.top?.cardColumn }
    /// The session ids Needs you draws, in drawn order, keeping the ones that
    /// open an agent sheet. Read at the moment of use, never cached.
    private var waitingOrder: [String] {
        AgentSheetSwipe.order([client.decisionItems]) { item in
            guard case .session(let id) = item.target,
                  PhoneInbox.uniqueAgent(session: id, agents: client.snapshot.agents) != nil
            else { return nil }
            return id
        }
    }

    /// The sheet's agent in the Needs you order, read from `waitingOrder` at
    /// the moment of the draw so the mark moves as agents are answered; nil
    /// for one waiter, an agent no longer waiting and every other sheet kind.
    private var position: AgentSheetSwipe.Position? {
        guard case .agent(let agent, _) = router.top?.subject else { return nil }
        return AgentSheetSwipe.position(of: agent.sessionId, in: waitingOrder)
    }

    /// The mark is a run of the title, never a slot in the `HStack`, so Back,
    /// the caption and Close keep their room and the name wraps as before; at
    /// accessibility sizes the run is dropped, never the name.
    private func titleText(_ position: AgentSheetSwipe.Position?) -> Text {
        let title = router.top?.title ?? ""
        let name = Text(title)
        guard let position,
              AgentSheetSwipe.showsMark(position, accessibilitySize: dynamicTypeSize.isAccessibilitySize)
        else { return name }
        return name + Text("  " + AgentSheetSwipe.mark(position))
            .font(Theme.mono(12))
            .foregroundStyle(Theme.dim)
    }

    /// The title as VoiceOver reads it: the name, then the position, at every
    /// text size.
    private func spokenTitle(_ position: AgentSheetSwipe.Position?) -> String {
        let name = router.top?.title ?? ""
        guard let position else { return name }
        return name + ", " + AgentSheetSwipe.spokenMark(position)
    }

    /// The one shared project choice, read here so the sheet sees the row it
    /// was drawn under; the frame is presented with the same object.
    @EnvironmentObject private var choice: PhoneProjectChoice

    /// The choice resolved as `BoardView.activeProject` resolves it, on the
    /// same inputs: a name the board no longer lists is ALL, never an empty row.
    private var boardProject: String {
        choice.active(board: client.snapshot.board)
    }

    /// The card ids the Board tab draws in the answering row, in drawn order,
    /// under its project choice. Read at the
    /// moment of use, never cached.
    private var inProgressOrder: [String] {
        inProgressOrder(active: boardProject)
    }

    private func inProgressOrder(active: String) -> [String] {
        let cards = client.snapshot.board.shownCards(in: PhoneSheetKind.answeringColumn)
            .filter { BoardProjects.matches(project: $0.project, active: active) }
        let waiting = Set(cards.filter { client.boardReading($0).waitsOnPerson }.map(\.id))
        return CardSheetSwipe.order(cards, waiting: waiting, id: \.id)
    }

    /// The order an open card swipes through: the Board tab's own when the
    /// card is in it, every project's when it was opened from elsewhere (a
    /// Needs you row for a project the Board is not showing), and nil when
    /// the card has left the column — a swipe then goes nowhere, never to a
    /// stranger's first card.
    private func cardLane(_ id: String) -> [String]? {
        let drawn = inProgressOrder
        if drawn.contains(id) { return drawn }
        let all = inProgressOrder(active: "")
        return all.contains(id) ? all : nil
    }

    /// What the open sheet can swipe through: a waiting agent, or a card in
    /// the answering column (the seed's column, the fact the detent reads).
    /// Nil for everything else, so the gesture and the actions are inert there.
    private var swipeLane: (kind: PhoneSheetKind, current: String, order: [String])? {
        switch router.top?.subject {
        case .agent(let agent, _):
            return (.agent, agent.sessionId, waitingOrder)
        case .card(let card) where PhoneSheetKind.answers(.card, column: card.column):
            guard let order = cardLane(card.id) else { return nil }
            return (.card, card.id, order)
        default:
            return nil
        }
    }

    private var swipeLabels: (next: String, previous: String)? {
        switch swipeLane?.kind {
        case .agent: return ("Next waiting agent", "Previous waiting agent")
        case .card: return ("Next In progress card", "Previous In progress card")
        default: return nil
        }
    }

    private func neighbour(_ direction: AgentSheetSwipe.Direction) -> PhoneSheet? {
        guard let lane = swipeLane,
              let id = AgentSheetSwipe.neighbour(of: lane.current, in: lane.order, direction)
        else { return nil }
        switch lane.kind {
        case .agent:
            return PhoneInbox.uniqueAgent(session: id, agents: client.snapshot.agents)
                .map { PhoneSheet.agent($0.0, $0.1) }
        case .card:
            return client.snapshot.board.cards.first { $0.id == id }.map(PhoneSheet.card)
        default:
            return nil
        }
    }

    private func move(_ direction: AgentSheetSwipe.Direction) {
        guard !router.terminalPresented, let next = neighbour(direction) else { return }
        router.replaceTop(next)
    }

    private var presentationBinding: Binding<PresentationDetent> {
        Binding(get: { detent.presentation }, set: { detent = $0 == .medium ? .medium : .large })
    }

    var body: some View {
        Group {
            if let entry = router.top {
                content(entry)
                    .environment(\.phoneSheetChrome, ownBar ? chrome : nil)
                    .environment(\.phoneSheetEntry, router.topState)
                    .environment(\.phoneSheetDetent, detent)
                    .environment(\.decryptCaptionHost, captionHost)
            }
        }
        .id(router.topState?.id)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        // A page with its own top bar is drawn in the new look, which has a
        // light side; `Theme` does not.
        .background(ownBar ? Look.canvas.adaptive : Theme.bg)
        .safeAreaInset(edge: .top, spacing: 0) { frameHeader }
        .presentationDetents(offeredDetents, selection: presentationBinding)
        .presentationDragIndicator(.visible)
        .modifier(CardSheetLook(card: ownBar, full: detent == .large))
        .overlay(ScanlineOverlay())
        .environment(\.decryptActive, true)
        .interactiveDismissDisabled(kind == .notification && resolvedNotification != router.topState?.id)
        .onAppear {
            // The next main-loop turn: the sheet has been drawn by then.
            DispatchQueue.main.async { PhoneAnalytics.shared.sheetDrawn() }
            // Returning from a full-screen terminal can appear again. Only
            // the first arrival initializes height; Done preserves it.
            guard !didAimInitialDetent else { return }
            didAimInitialDetent = true
            aimDetent()
        }
        .onChange(of: router.topState?.id) { _, _ in aimDetent() }
        .onChange(of: dynamicTypeSize) { _, _ in aimDetent() }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in
            // A terminal keyboard belongs to the cover. Preserve the sheet's
            // height so Done returns to the same reading position.
            guard !router.terminalPresented else { return }
            detent = PhoneSheet.onKeyboard(detent)
        }
    }

    /// What a past question's rung draws: the live card or agent behind it,
    /// or the record itself.
    private var route: DecisionRoute? {
        guard case .decision(let item) = router.top?.subject else { return nil }
        return DecisionRoute.of(item, client: client)
    }

    /// A card, an agent and a past question draw their own top bar.
    private var ownBar: Bool {
        switch route {
        case .none: return kind == .card || kind == .agent
        case .card?, .agent?, .record?, .gone?: return true
        case .unpaired?: return false
        }
    }

    @ViewBuilder private var frameHeader: some View {
        if !ownBar { header }
    }

    private var chrome: PhoneSheetChrome {
        PhoneSheetChrome(
            back: router.stack.count > 1 ? { router.back() } : nil,
            close: { router.close() },
            labels: swipeLabels,
            move: { move($0) },
            position: position,
            height: { full in
                guard !router.terminalPresented else { return }
                let want: SheetDetent = full ? .large : .medium
                // At the largest text there is no half height to return to.
                guard offeredDetents.contains(want.presentation) else { return }
                detent = want
            })
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 4) {
            let position = self.position
            HStack(alignment: .top, spacing: 10) {
                if router.stack.count > 1 {
                    DecryptButton(action: { router.back() }) {
                        Image(systemName: "chevron.left")
                            .frame(minWidth: 44, minHeight: 44)
                    }
                    .accessibilityLabel("Back to \(router.stack[router.stack.count - 2].title)")
                }
                titleText(position)
                    .font(Theme.mono(14, weight: .medium))
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityLabel(spokenTitle(position))
                    .accessibilityActions {
                        if let labels = swipeLabels {
                            if neighbour(.next) != nil {
                                DecryptButton(labels.next, action: { move(.next) })
                            }
                            if neighbour(.previous) != nil {
                                DecryptButton(labels.previous, action: { move(.previous) })
                            }
                        }
                    }
                if let decryptFeedback {
                    SheetArrivalCaption(feedback: decryptFeedback, host: captionHost)
                        .frame(minHeight: 44)
                }
                DecryptButton(action: {
                    if case .notification(let receipt) = router.top?.subject {
                        PhoneRouter.shared.consume(receipt)
                    }
                    router.close()
                }) {
                    // One 44×44 close control, top-trailing on every sheet
                    // (UI audit B1): a glyph, spoken as Close.
                    Image(systemName: "xmark")
                        .font(Theme.Text.title.mono(.semibold))
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel("Close")
            }
            .buttonStyle(.plain)
            .foregroundStyle(Theme.phosphor)
            .contentShape(Rectangle())
            // Header only, by design: the body's drag resizes the sheet and the
            // conversation scrolls; a horizontal reading there would fight both.
            .simultaneousGesture(DragGesture(minimumDistance: 24, coordinateSpace: .local).onEnded { value in
                if let direction = AgentSheetSwipe.direction(dx: value.translation.width,
                                                             dy: value.translation.height) {
                    move(direction)
                }
            })
            if let decryptFeedback {
                SheetArrivalRule(feedback: decryptFeedback, host: captionHost)
            } else {
                Rectangle().fill(Theme.hair).frame(height: 1)
            }
        }
        .padding(.horizontal, 14)
        .padding(.top, 8)
        .background(Theme.bg)
    }

    @ViewBuilder private func content(_ entry: PhoneSheet) -> some View {
        let entryIdentity = router.topState?.id
        switch entry.subject {
        case .agent(let agent, let category):
            AgentDetailView(seed: agent, category: category, client: client)
        case .card(let card):
            PhoneCardDetailView(seed: card, client: client,
                                retained: router.topState?.cardDraft(for: card.id))
        case .catchUp(let items):
            CatchUpView(client: client, notificationItems: items)
        case .decision(let item):
            DecisionDetailView(item: item, client: client)
        case .workFile(let cardId, let index, let file):
            PhoneWorkRecordFileView(client: client, cardId: cardId, index: index, file: file)
        case .notification(let receipt):
            NotificationDestinationView(route: receipt, client: client, onAvailability: { available in
                guard router.topState?.id == entryIdentity else { return }
                resolvedNotification = available ? entryIdentity : nil
            })
        }
    }

    private func aimDetent() {
        // Restating detents while the terminal cover owns the keyboard is the
        // nested-presentation crash. The cover's own onAppear already flipped
        // `terminalPresented`; a poll or decrypt tick must not re-aim.
        guard !router.terminalPresented else { return }
        // A past question that opens a live card takes that card's height.
        var shown = kind
        var lane = column
        if case .card(let card)? = route {
            shown = .card
            lane = card.column
        }
        detent = PhoneSheet.initialDetent(shown, lane, dynamicTypeSize.isAccessibilitySize)
        offeredDetents = Set(PhoneSheet.detents(shown, lane, dynamicTypeSize.isAccessibilitySize).map(\.presentation))
    }
}

/// A card's sheet is the new look's (`lookSheet`'s backdrop and corner);
/// every other sheet keeps the Signal one. The heights stay the frame's.
private struct CardSheetLook: ViewModifier {
    let card: Bool
    let full: Bool

    func body(content: Content) -> some View {
        if card {
            LookSurfaceReader { solid, _ in
                content
                    .environment(\.signalOnGlass, !full && !solid)
                    .presentationCornerRadius(Look.Radius.sheet)
                    .presentationBackground(Look.canvas)
            }
        } else {
            content.signalSheetBackground()
        }
    }
}

/// The arrival caption of the surface inside a sheet, drawn in the sheet's
/// header row beside the title rather than in a band reserved under it.
/// `DecryptCaption` holds its own geometry with hidden text, so the row
/// never jumps when the scramble starts or ends.
private struct SheetArrivalCaption: View {
    @ObservedObject var feedback: DecryptFeedback
    @ObservedObject var host: DecryptCaptionHost

    var body: some View {
        DecryptCaption(caption: "OPEN", frame: SheetArrival.glyphs(feedback, host))
    }
}

/// The rule under the sheet's header: lit while the caption plays, the
/// ordinary hairline otherwise.
private struct SheetArrivalRule: View {
    @ObservedObject var feedback: DecryptFeedback
    @ObservedObject var host: DecryptCaptionHost

    var body: some View {
        let glyphs = SheetArrival.glyphs(feedback, host)
        Rectangle().fill(glyphs != nil ? Theme.phosphor : Theme.hair).frame(height: 1)
    }
}

@MainActor
private enum SheetArrival {
    /// The frame to draw, only while the playing episode is this sheet's
    /// own surface.
    static func glyphs(_ feedback: DecryptFeedback, _ host: DecryptCaptionHost) -> String? {
        guard let surface = host.surface, feedback.state.surface == surface else { return nil }
        return feedback.state.screen?.frame(at: feedback.instant, reduced: feedback.reduced)
    }
}


/// A sheet's backdrop: on Liquid Glass (iOS 26) the system's own glass sheet
/// shows at its edges; everywhere else (older iOS, Reduce Transparency,
/// Classic look) it is the opaque Signal `bg`. The sheet's content keeps its
/// own opaque background either way.
private struct SignalSheetBackground: ViewModifier {
    @Environment(\.signalGlassAllowed) private var allowed
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    func body(content: Content) -> some View {
        if Glass.isOn(allowed: allowed, reduceTransparency: reduceTransparency) {
            content
        } else {
            content.presentationBackground(Theme.bg)
        }
    }
}

extension View {
    func signalSheetBackground() -> some View { modifier(SignalSheetBackground()) }
}

private enum SignalTabBar {
    /// The one question both of the tab bar's modifiers ask.
    static func solid(allowed: Bool, reduceTransparency: Bool,
                      contrast: ColorSchemeContrast) -> Bool {
        LookRules.solid(systemHasGlass: Glass.systemHasGlass,
                        reduceTransparency: reduceTransparency,
                        moreContrast: contrast == .increased, classic: !allowed)
    }
}

/// The tab bar: on iOS 26 with glass on, the system's floating glass tab bar
/// shows through; otherwise the opaque `bar`, by the new look's one rule
/// (`LookRules.solid`).
private struct SignalTabBarBackground: ViewModifier {
    @Environment(\.signalGlassAllowed) private var allowed
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.colorSchemeContrast) private var contrast

    func body(content: Content) -> some View {
        if !SignalTabBar.solid(allowed: allowed, reduceTransparency: reduceTransparency,
                               contrast: contrast) {
            content
        } else {
            content
                .toolbarBackground(Look.bar, for: .tabBar)
                .toolbarBackground(.visible, for: .tabBar)
        }
    }
}

/// The floating bar of iOS 26 and later does not draw its toolbar background,
/// so a solid bar also needs `Look.bar` laid over the strip of the page under
/// it: the page's bottom safe area, below the system's bar. Goes on each tab's
/// page, not on the `TabView`. The keyboard's inset is ignored, so the strip
/// never climbs the page; the page itself is left as it was.
private struct SignalTabBarGround: ViewModifier {
    @Environment(\.signalGlassAllowed) private var allowed
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.colorSchemeContrast) private var contrast

    func body(content: Content) -> some View {
        content.overlay {
            if SignalTabBar.solid(allowed: allowed, reduceTransparency: reduceTransparency,
                                  contrast: contrast) {
                GeometryReader { page in
                    Rectangle()
                        .fill(Look.bar)
                        .frame(height: page.safeAreaInsets.bottom)
                        .offset(y: page.size.height)
                }
                .ignoresSafeArea(.keyboard)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
            }
        }
    }
}

extension View {
    func signalTabBarBackground() -> some View { modifier(SignalTabBarBackground()) }
    func signalTabBarGround() -> some View { modifier(SignalTabBarGround()) }
}

/// A filter chip's edge: a glass capsule on Liquid Glass, the hairline box it
/// always was otherwise.
private struct ChipChrome: ViewModifier {
    let stroke: Color

    func body(content: Content) -> some View {
        GlassReader { glass in
            if glass {
                content.glassCapsule(interactive: false, fallback: Theme.raised, fallbackStroke: nil)
            } else {
                content.overlay(Rectangle().strokeBorder(stroke, lineWidth: 1))
            }
        }
    }
}

extension View {
    func chipChrome(stroke: Color) -> some View { modifier(ChipChrome(stroke: stroke)) }
}
