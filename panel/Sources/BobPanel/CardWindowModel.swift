import SwiftUI

/// One open card's page and every word typed for it that is not sent. A page
/// keeps no typed text of its own, so one card's words can never stand in
/// another card's window.
@MainActor
final class CardWindowModel: ObservableObject {
    typealias Page = CardToolbarRule.Page

    let id: String
    /// The card as the board last had it, for the window's title and for what
    /// is unsent. Set only when it differs.
    @Published private(set) var card: BoardCard
    /// The card left the board while its window stood.
    var gone = false
    /// Whether the messages stand beside the page, and over it where the
    /// window is too narrow for both.
    @Published var messagesShown = true
    @Published var messagesOver = false
    /// How many of them were on screen so far.
    @Published var messagesSeen = 0
    /// For `card_window_closed`: they stood on screen at some time.
    var messagesSeenShown = false
    /// The form's draft and what it was opened with.
    let editor = CardEditorState()
    @Published var page: Page = .tab(.summary) {
        didSet {
            if case .tab(let tab) = page { tabsSeen.insert(tab.rawValue) }
            if page == .edit, oldValue != .edit {
                before = oldValue
                messagesOver = false
            }
        }
    }
    @Published var message = ""
    @Published var answer = ""
    @Published var checkNote = ""
    @Published var lineNotes: [DiffNotes.Note] = []
    /// The note beside Yes and Not quite.
    @Published var outcomeNote = ""
    /// Which part of the Work page is shown.
    @Published var workPart = CardWorkPart.changes
    /// The line a note is being written on, and its words. The words are not
    /// published: a keystroke redraws the box alone.
    @Published var noteAt: NoteSpot?
    var noteWords = ""
    /// A page's own question: publish the report.
    @Published var ask: LookAsk?
    /// Steps to ask the question on Summary for the keyboard.
    @Published var focusQuestion = 0
    /// A save or a decision of this card is on the wire.
    @Published var saving = false
    /// The revision a refused save reported; arms Save anyway.
    @Published var changedAt: Int? {
        didSet { if changedAt == nil { theirs = [:]; showsChange = false } }
    }
    /// The card's stated fields as that refusal carried them.
    @Published var theirs: [String: String] = [:]
    /// Both versions of each field that differs are on screen.
    @Published var showsChange = false
    /// The cards it waited on when the form took them in.
    var waitsAsOpened = ""
    /// The page to go back to when the form closes.
    private(set) var before: Page = .tab(.summary)
    /// The tabs shown so far, for `card_window_closed`.
    private(set) var tabsSeen: Set<String> = [CardSections.Tab.summary.rawValue]
    /// What the window does with one of its keys; true where it was used.
    var onKey: ((CardToolbarRule.Key) -> Bool)?

    init(card: BoardCard) {
        id = card.id
        self.card = card
        messagesSeen = card.threadCount
        editor.draft = BoardDraft(card)
        waitsAsOpened = card.linkedIds.joined(separator: "\n")
        editor.draft.blockedBy = waitsAsOpened
        editor.seeded = Self.seedFields(editor.draft)
    }

    init(id: String) {
        self.id = id
        var card = BoardCard()
        card.id = id
        self.card = card
    }

    /// The card changed on the board. A form nobody typed in follows it, so
    /// an untouched one is never "unsaved" and never sends an old word back.
    func take(_ card: BoardCard) {
        guard card != self.card else { return }
        let follows = !saving && !card.promptTruncated && !card.summaryTruncated
            && editedFields(self.card).isEmpty
        self.card = card
        if follows { putBack(card) }
    }

    /// A closed card opened again with its kept words: a form nobody changed
    /// reads the card anew.
    func reopen(_ card: BoardCard) {
        let untouched = editedFields(self.card).isEmpty
        take(card)
        if page == .edit, untouched { page = before }
    }

    /// Any word typed for this card that was not sent or saved.
    var holdsUnsent: Bool {
        guard !gone else { return false }
        let typed = [message, answer, checkNote, outcomeNote, noteAt == nil ? "" : noteWords]
        return typed.contains {
            !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        } || !lineNotes.isEmpty || !editedFields(card).isEmpty
    }

    // MARK: - The draft

    /// The fields a Save sends, as the editor was seeded with them — the base
    /// of `mergedResend`. The card's stated fields (`STATED_FIELDS`) plus the
    /// few a Save also sends; a changed field outside the Mac's `current`
    /// makes the merge return nothing, and show-both runs as before.
    nonisolated static func seedFields(_ d: BoardDraft) -> [String: String] {
        ["title": d.title, "summary": d.summary, "prompt": d.prompt,
         "project": d.project, "root": d.root, "tool": d.tool,
         "model": d.model, "effort": d.effort, "priority": d.priority,
         "workflow": d.workflow, "area": d.area, "kind": d.kind]
    }

    /// The draft's box for each stated field the Mac sends with a refusal.
    private static let boxes: [String: WritableKeyPath<BoardDraft, String>] = [
        "title": \.title, "summary": \.summary, "prompt": \.prompt,
        "tool": \.tool, "model": \.model, "effort": \.effort,
        "priority": \.priority, "workflow": \.workflow, "area": \.area]

    /// The cut texts of a long card, fetched whole. A failed fetch leaves the
    /// truncated flags set, which leaves Save held.
    func fetchFullCard(_ client: DaemonClient) {
        Task { @MainActor [weak self, id] in
            guard let full = await client.boardCard(id) else { return }
            self?.applyFetchedCard(full)
        }
    }

    /// Writes only a field whose truncated flag is still set: its box is
    /// disabled, but its sibling is live, and overwriting both would drop
    /// what was typed while the read was in flight.
    func applyFetchedCard(_ full: BoardCard) {
        editor.fetchedPrompt = full.prompt
        editor.fetchedSummary = full.summary
        editor.fetchedRevision = full.revision
        // A form nobody typed in follows the card, as `take` does.
        let later = full.revision >= editor.draft.revision
        if later, !saving, !waitsChanged, editor.draft.outcome == editor.draft.outcomeAsLoaded,
           Self.seedFields(editor.draft).allSatisfy({ editor.seeded[$0.key] == $0.value }) {
            return putBack(full)
        }
        if editor.draft.promptTruncated {
            editor.draft.prompt = full.prompt
            editor.draft.promptTruncated = false
            if editor.seeded["prompt"] != nil { editor.seeded["prompt"] = full.prompt }
        }
        if editor.draft.summaryTruncated {
            editor.draft.summary = full.summary
            editor.draft.summaryTruncated = false
            if editor.seeded["summary"] != nil { editor.seeded["summary"] = full.summary }
        }
        // The number the Save guards against moves only where this copy says
        // what the form was opened with. A card changed since is refused and
        // merged, never overwritten with the old words.
        if later, full.linkedIds.joined(separator: "\n") == waitsAsOpened,
           Self.seedFields(BoardDraft(full)).allSatisfy({ editor.seeded[$0.key] == $0.value }) {
            editor.draft.revision = full.revision
        }
    }

    /// The draft the card would open with now: a field the snapshot sends cut
    /// reads as the full text fetched for it. The one baseline for "what is
    /// unsaved" and for Cancel.
    func openedDraft(for live: BoardCard) -> BoardDraft {
        var opened = BoardDraft(live)
        if live.promptTruncated, let full = editor.fetchedPrompt {
            opened.prompt = full
            opened.promptTruncated = false
        }
        if live.summaryTruncated, let full = editor.fetchedSummary {
            opened.summary = full
            opened.summaryTruncated = false
        }
        return opened
    }

    /// Which boxes of the form differ from the card, by the name the form
    /// gives each. The objective counts once it is loaded.
    func editedFields(_ live: BoardCard) -> [String] {
        let opened = openedDraft(for: live)
        let d = editor.draft
        var out: [String] = []
        if d.title != opened.title { out.append("Title") }
        if d.summary != opened.summary { out.append("Summary") }
        if d.prompt != opened.prompt { out.append("Instructions") }
        if d.root != opened.root { out.append("Project") }
        if d.tool != opened.tool { out.append("Assistant") }
        if d.model != opened.model { out.append("Model") }
        if d.effort != opened.effort { out.append("Effort") }
        if d.priority != opened.priority { out.append("How soon") }
        if d.area != opened.area { out.append("Area") }
        if d.kind != opened.kind { out.append("Kind") }
        if d.workflow != opened.workflow { out.append("Expected specialists") }
        if waitsChanged { out.append("Waits on") }
        if d.outcomeLoaded, d.outcome != d.outcomeAsLoaded { out.append("Benefit and success") }
        return out
    }

    /// Whether the form's list of cards it waits on is another than the one
    /// it was opened with.
    var waitsChanged: Bool { editor.draft.blockedBy != waitsAsOpened }

    /// The fields that differ after a save the card's change turned away:
    /// the name the form gives each, what was typed and what the card says.
    static func differences(mine: [String: String], theirs: [String: String])
        -> [(id: String, name: String, mine: String, theirs: String)] {
        let names = [("title", "Title"), ("summary", "In plain words"),
                     ("prompt", "Instructions for the agent"), ("project", "Project"),
                     ("tool", "Assistant"), ("model", "Model"), ("effort", "Effort"),
                     ("priority", "How soon"), ("area", "Area"), ("kind", "Kind"),
                     ("workflow", "Expected specialists")]
        return names.compactMap { key, name in
            guard let theirs = theirs[key], let mine = mine[key], mine != theirs else { return nil }
            return (key, name, mine, theirs)
        }
    }

    /// The card's own words back into every box. The objective goes back to
    /// what was last loaded; the revisions stay the guard's.
    func putBack(_ live: BoardCard) {
        let was = editor.draft
        // Full texts read at another change number are not this card's words.
        if editor.fetchedRevision != live.revision {
            editor.fetchedPrompt = nil
            editor.fetchedSummary = nil
        }
        var draft = openedDraft(for: live)
        waitsAsOpened = live.linkedIds.joined(separator: "\n")
        draft.blockedBy = waitsAsOpened
        draft.outcomeRevision = was.outcomeRevision
        draft.outcomeLoaded = was.outcomeLoaded
        draft.outcomeAsLoaded = was.outcomeAsLoaded
        draft.outcome = was.outcomeAsLoaded
        editor.draft = draft
        editor.seeded = Self.seedFields(draft)
        changedAt = nil
    }

    /// Why Save is held, in words; nil when nothing holds it.
    var saveHoldReason: String? {
        saving ? "Saving\u{2026}" : editor.draft.holdReason
    }

    /// A guarded Save the Mac refused as stale (`first`, with its `current`):
    /// when the person's changes and the other change touch different things
    /// (`CardSaveMerge`), resend **only the person's fields**, once, at the
    /// Mac's revision, as a new press, and count it (`card_save_merged`).
    /// Returns that second answer, or `nil` where nothing was resent (the
    /// caller shows both versions, as before). A second refusal is the
    /// caller's to draw as the stale refusal it is.
    func mergedResend(sent: [String: String], first: OutcomeActionReply,
                      client: DaemonClient) async -> OutcomeActionReply? {
        guard first.isCardChangedRefusal || first.refusalCode == "stale",
              let theirs = first.currentFields,
              let theirRevision = Int(theirs["revision"] ?? ""),
              !editor.seeded.isEmpty,
              RefusalRecovery.move(verb: "board_update", refusal: "stale",
                                   attempt: 0) == .autoRetryOnce else { return nil }
        var mine = sent
        mine["expected_revision"] = nil
        guard let fields = CardSaveMerge.resend(base: editor.seeded, mine: mine,
                                                theirs: theirs) else {
            PanelUsage.shared.saveMerged("collided")
            return nil
        }
        var body = fields
        body["expected_revision"] = String(theirRevision)
        let second = await client.outcomeWrite(
            action: "board_update", cardId: id, fields: body)
        if second.ok {
            PanelUsage.shared.saveMerged("merged")
            settle(theirs: theirs, sent: fields)
        } else {
            PanelUsage.shared.saveMerged("refused_again")
        }
        return second
    }

    /// A merged Save landed: their words go into every box the person left
    /// alone, or the next Save would send the old ones back.
    func settle(theirs: [String: String], sent: [String: String]) {
        for (key, value) in theirs where key != "revision" {
            if sent[key] == nil, let box = Self.boxes[key],
               editor.draft[keyPath: box] == editor.seeded[key] {
                editor.draft[keyPath: box] = value
            }
            editor.seeded[key] = value
        }
        for (key, value) in sent { editor.seeded[key] = value }
    }

    // MARK: - The objective

    /// A read of the objective. A late one gets no authority over a newer.
    @discardableResult
    func applyOutcomeReport(_ report: OutcomeReport, expectedRevision: Int) -> Bool {
        guard expectedRevision >= editor.draft.outcomeRevision,
              !report.available || report.matches(cardId: id, revision: expectedRevision)
        else { return false }
        guard report.available else { return true }
        if let current = report.card {
            // First load fills the boxes. A later, newer report refills
            // them only while the boxes still hold exactly what was loaded
            // — a plan attaching mid-edit seeds the objective on the
            // daemon, and untouched boxes should show that rather than
            // hold the old empties until a Save is refused; a typed word
            // is never replaced.
            let untouched = editor.draft.outcomeLoaded
                && editor.draft.outcome == editor.draft.outcomeAsLoaded
                && current.revision > editor.draft.outcomeRevision
            if !editor.draft.outcomeLoaded || untouched {
                editor.draft.outcome = current.objective
                editor.draft.outcomeAsLoaded = current.objective
                editor.draft.outcomeRevision = current.revision
                editor.draft.outcomeLoaded = true
            }
        }
        return true
    }

    /// The answer to Accept or Request revision; false for one that is late.
    @discardableResult
    func applyOutcomeDecision(_ reply: OutcomeActionReply, state: BoardState,
                              expectedRevision: Int) -> Bool {
        guard editor.draft.outcomeRevision == expectedRevision else { return false }
        if reply.ok, let revision = reply.revision {
            editor.draft.outcomeRevision = revision
        } else {
            state.refuse(id, reply.detail)
        }
        return true
    }
}

/// The card window's own keys, heard before any field: `BoardCardActions`'
/// verbs, the form and the way out. Only a press in this very window counts,
/// so a pop-up over it keeps its Return and Escape.
struct CardWindowKeys: NSViewRepresentable {
    let model: CardWindowModel

    final class KeyView: NSView {
        weak var model: CardWindowModel?
        private var monitor: Any?

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            stop()
            guard window != nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                guard let self else { return event }
                return MainActor.assumeIsolated { self.take(event) } ? nil : event
            }
        }

        /// Whether the press was one of the window's and was used.
        func take(_ event: NSEvent) -> Bool {
            guard let window, event.window === window, window.attachedSheet == nil,
                  !event.isARepeat, let model else { return false }
            let field = window.firstResponder as? NSTextView
            // A word being composed keeps Return and Escape.
            if field?.hasMarkedText() == true { return false }
            let flags = event.modifierFlags
            guard let key = CardToolbarRule.key(
                code: event.keyCode, characters: event.charactersIgnoringModifiers,
                command: flags.contains(.command), option: flags.contains(.option),
                control: flags.contains(.control), shift: flags.contains(.shift),
                typing: field?.isEditable == true) else { return false }
            return model.onKey?(key) ?? false
        }

        private func stop() {
            if let monitor { NSEvent.removeMonitor(monitor) }
            monitor = nil
        }

        deinit { if let monitor { NSEvent.removeMonitor(monitor) } }
    }

    func makeNSView(context: Context) -> KeyView {
        let view = KeyView()
        view.model = model
        return view
    }

    func updateNSView(_ view: KeyView, context: Context) { view.model = model }
}
