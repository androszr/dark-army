import PhotosUI
import SwiftUI

/// The new idea: one writing page, saved as it stands, and behind it the
/// written-up page with its rows. The pages are drawn in `IdeaPages.swift`;
/// this file holds the state, the draft, the Mac's verbs and the photo legs.
/// Lands in Prep. Closing keeps the draft.
struct ComposerView: View {
    @Environment(\.decryptFeedback) var decryptFeedback
    @Environment(\.dynamicTypeSize) var dynamicTypeSize
    @ObservedObject var client: PhoneClient
    @ObservedObject var outbox: OutboxStore
    /// The tab hosting this composer, stamped onto every stash so a resumed
    /// draft reopens where it was last written.
    let tab: PhoneTab
    /// What the profile screen needs, handed through from the tab root so
    /// the "Add a key" link can push it.
    let pairing: PairingStore?
    let onForget: (() -> Void)?
    @Environment(\.dismiss) var dismiss
    @State var title = ""
    @State var summary = ""
    @State var prompt = ""
    @State var tool = ""
    /// `""` means Default — let the assistant decide. Unsent draft state, so
    /// the `.onChange` reset below is the sheet's own precedent rather than a
    /// second copy of the store's clear-on-retool rule.
    @State var model = ""
    /// `""` means Default — no effort flag. Draft state like `model`: the
    /// `.onChange` resets below mirror the store's clears, they are not the rule.
    @State var effort = ""
    @State var projectRoot = ""
    /// The card's expected stages. Written by Prepare, drawn as faces under
    /// a caption rather than as a typed box, and restored from the draft.
    /// Sent only when non-empty, so a card saved without it carries no
    /// `workflow` field at all.
    @State var workflow = ""
    /// "Start the work by itself the moment the plan lands", ticked before
    /// the card exists. Rides `board_create` on the live path only —
    /// `refine`'s stated rule, for the same reason: a banked draft carries no
    /// intent about starting anything. View state: on no card, no store
    /// column, no snapshot and in no banked draft.
    @State var startWhenPlanned = false
    @State var area = ""
    /// The cards this draft waits on, newline-joined ids — the store's own
    /// shape. Drawn and sent only against a Mac that said it takes the link
    /// (`dependencies_supported`); Prepare fills it only while empty.
    @State var blockedBy = ""
    /// Build (`""`) or Scout (`"scout"`) — the Mac composer's Kind chips.
    /// A scout investigates and writes a report instead of code; it has no
    /// plan to refine, so Save & Refine and start-when-planned are absent
    /// for it. Sent on create only when scout, so an older Mac's door
    /// never meets the key; drawn only against a Mac that said it takes it.
    @State var kind = ""
    /// The whole thought in one box, which Prepare writes the other four
    /// fields from. Composer scratch: a card has no idea field, so this is
    /// never sent with `save()` and lives only in the draft slot.
    @State var idea = ""
    /// The objective, typed before the card exists: who benefits, the
    /// intended benefit, the success criterion. Drawn only against a Mac
    /// that takes them on create (`objectiveOnCreateSupported`), banked
    /// with the draft, and filled by Prepare only where a box is empty.
    @State var beneficiary = ""
    @State var intendedBenefit = ""
    @State var successCriterion = ""
    /// The importance number typed before the card exists, `""` for no
    /// opinion. A string all the way to the wire (the Mac's `_board_fields`
    /// turns a JSON `0` into `""`); drawn only against a Mac that knows the
    /// column (`prioritySupported`), banked with the draft.
    @State var draftPriority = ""
    @State var expanded = false
    @AppStorage("composer.lastRoot") var lastRoot = ""
    /// The root Prepare last suggested, or `""` for "no question on screen".
    /// `@State`, deliberately not a draft field: it is on no card, no store
    /// column, no snapshot and not in the banked draft, so a resumed draft
    /// never carries a stale opinion.
    @State var suggestedRoot = ""
    /// The root the picker held before the Mac's pick was applied, so the
    /// line under it can offer one way back. View state only, like
    /// `suggestedRoot`: on no card and in no banked draft.
    @State var revertRoot = ""
    @State var note = ""
    @State var saving = false
    @State var preparing = false
    /// Which side wrote the fields last, drawn on the card. Cleared on
    /// every press.
    @State var preparedVia: PrepareRoute?
    /// The staging folder this composer owns, minted once and lowercased —
    /// the desktop's contract, and inside `[a-z0-9-]{8,40}`. Nothing removes
    /// it: a composer abandoned mid-compose ages out of the Mac's 24 h
    /// orphan sweep, which is exactly what the desktop relies on too.
    @State var stagingId = UUID().uuidString.lowercased()
    /// Stored relative paths the Mac wrote back, `<folder>/<name>`. The
    /// *returned* path, never the name we asked for — the Mac dedupes.
    @State var staged: [String] = []
    @State var picked: [PhotosPickerItem] = []
    @State var showingPhotos = false
    @State var uploading = false
    /// Photo names copied into this card's folder on the phone, still to be
    /// uploaded. A different wait from `uploading`, and it says so.
    @State var localPhotos: [String] = []
    @State var staging = false
    /// The thought as the last write-up read it, `""` where none did.
    @State var writtenFrom = ""
    /// The person went back to the thought from the written-up page.
    @State var backToIdea = false
    /// The page on top of the written-up one, if any.
    @State var sub: IdeaPage?
    @State var ask: LookAsk?
    /// The small copy of each picture, made as it was picked.
    @State var thumbs: [String: UIImage] = [:]
    /// Saved, sent or deleted: nothing is stashed after that.
    @State private var finished = false
    @ObservedObject var presses = CardPress.presses
    @FocusState var focusedField: String?
    @ObservedObject var dictation = DictationEngine.shared

    /// Seeded in `init`, never `.onAppear`: `State(initialValue:)` is applied
    /// once per view identity, while an `.onAppear` assignment refires on
    /// every re-appear and would clobber what has been typed since.
    ///
    /// One slot for the whole phone, so the + button on **any** tab resumes
    /// the banked draft rather than opening a blank form; the draft's own
    /// `tab` is simply rewritten by the next stash.
    init(client: PhoneClient, outbox: OutboxStore, tab: PhoneTab,
         pairing: PairingStore? = nil, onForget: (() -> Void)? = nil) {
        self.client = client
        self.outbox = outbox
        self.tab = tab
        self.pairing = pairing
        self.onForget = onForget
        let d = outbox.draft
        _title = State(initialValue: d?.title ?? "")
        _summary = State(initialValue: d?.summary ?? "")
        _prompt = State(initialValue: d?.prompt ?? "")
        _tool = State(initialValue: d?.tool ?? "")
        _model = State(initialValue: d?.model ?? "")
        _effort = State(initialValue: d?.effort ?? "")
        _projectRoot = State(initialValue: d?.projectRoot ?? "")
        _workflow = State(initialValue: d?.workflow ?? "")
        _idea = State(initialValue: d?.idea ?? "")
        _writtenFrom = State(initialValue: d?.writtenFrom ?? "")
        _beneficiary = State(initialValue: d?.beneficiary ?? "")
        _intendedBenefit = State(initialValue: d?.intendedBenefit ?? "")
        _successCriterion = State(initialValue: d?.successCriterion ?? "")
        _draftPriority = State(initialValue: d?.priority ?? "")
        _area = State(initialValue: d?.area ?? "")
        _blockedBy = State(initialValue: d?.blockedBy ?? "")
        _kind = State(initialValue: d?.kind ?? "")
        _expanded = State(initialValue: d?.expanded ?? false)
        // The staging id travels with the draft: a restored composer must
        // keep uploading into the folder the first attempt opened, and it
        // still owns the phone-side folder its offline photos went to.
        _stagingId = State(initialValue: d?.id ?? UUID().uuidString.lowercased())
        _staged = State(initialValue: d?.staged ?? [])
        _localPhotos = State(initialValue: d?.localPhotos ?? [])
    }

    /// The Mac's board when it is answering, the remembered lists when it is
    /// not — one property, so every picker below is offline-capable without
    /// knowing it. A phone that has never seen a board has no lists to
    /// remember and the pickers stay empty.
    var board: Board {
        let live = client.snapshot.board
        return live.available ? live : outbox.catalogueBoard()
    }

    /// The Mac is not in reach right now. Everything the Mac itself has to do
    /// — Prepare, and the upload leg of a photo — is held; everything the
    /// phone can do alone still works.
    var offline: Bool { client.status != .live }

    /// Prepare can run on this phone: the Mac is out of reach and a key is
    /// saved. Decided per press from the poll loop's own verdict; nothing
    /// new reads `via`.
    var phoneRoute: Bool { offline && AnthropicKeyStore.hasKey }

    /// Somebody can write the card's fields — the Mac, or this phone.
    var prepareRouteAvailable: Bool { !offline || phoneRoute }

    var selectedProject: BoardProject? {
        board.projects.first { $0.root == projectRoot }
    }

    var phaseTwoVisible: Bool {
        ComposerPhase.expanded(flag: expanded, fields: [
            title, summary, prompt, workflow, beneficiary,
            intendedBenefit, successCriterion, draftPriority, model, effort, area,
            blockedBy])
    }

    var showsWritten: Bool { phaseTwoVisible && !backToIdea && !onlyIdea }

    /// A thought and nothing else: a page opened off it wrote nothing, so it
    /// reopens on the thought.
    private var onlyIdea: Bool {
        !idea.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && [title, summary, prompt, writtenFrom, workflow, beneficiary,
                intendedBenefit, successCriterion, draftPriority, model, effort,
                area, blockedBy].allSatisfy(\.isEmpty)
    }

    var page: IdeaPage { showsWritten ? .written : .idea }

    /// Which page the person is on, for the usage note.
    var step: String {
        if sub == .details { return "details" }
        return showsWritten ? "written" : "idea"
    }

    /// The title and instructions as they would be sent now.
    var cardWords: (title: String, prompt: String) {
        IdeaCard.words(title: title, prompt: prompt, idea: idea,
                       writtenFrom: writtenFrom)
    }

    var busy: IdeaBusy? {
        if preparing { return .writing }
        if saving { return .saving }
        if uploading { return .sendingPictures }
        if staging { return .keepingPictures }
        return nil
    }

    var facts: IdeaFacts {
        var facts = IdeaFacts()
        facts.hasWords = !cardWords.title
            .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        facts.hasTool = !tool.isEmpty
        facts.hasProject = !projectRoot.isEmpty
        facts.offline = offline
        facts.away = client.via == .relay
        facts.phoneCanWrite = phoneRoute
        facts.writeUpOffered = board.prepareEnabled
        facts.launcherOn = board.dispatchEnabled
        facts.scout = kind == "scout"
        facts.pictureOnPhone = !localPhotos.isEmpty
        facts.busy = busy
        return facts
    }

    /// Where this draft's Plan it now stands.
    var landing: IdeaLanding {
        OutboxStore.landing(of: stagingId, receipts: client.receipts.receipts,
                            cards: client.snapshot.board.cards,
                            held: CardPress.held(card: stagingId) != nil)
    }

    var body: some View {
        decorated(Group {
            switch sub {
            case .assistant: assistantPage
            case .pictures: picturesPage
            case .details: detailsPage
            default:
                if showsWritten { writtenPage } else { ideaPage }
            }
        })
    }

    /// The whole thought, in one growing box on the plain canvas. The drag
    /// lowers the keyboard: a hide button beside the words would narrow them.
    var ideaField: some View {
        TextField("", text: $idea,
                  prompt: Text("What is the idea?").foregroundStyle(Look.subtle),
                  axis: .vertical)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            // Prose, so it types like prose.
            .textInputAutocapitalization(.sentences)
            .focused($focusedField, equals: "composer.idea")
            .lineLimit(5...)
            .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .topLeading)
            .accessibilityLabel("Your idea")
    }

    /// Behind the page, never over it: a press on a gap lowers the keyboard
    /// and every control keeps its first tap.
    var tapAway: some View {
        Color.clear
            .contentShape(Rectangle())
            .onTapGesture { focusedField = nil }
            .accessibilityHidden(true)
    }

    private var shownNote: String {
        if note.isEmpty, case .refused(let words) = landing { return words }
        return note
    }

    /// The one status line, with the way to a key where planning needs one.
    @ViewBuilder var statusLine: some View {
        // The Mac's own words for a press it did not take stand here until
        // the next one.
        if let status = IdeaBarRule.status(page, facts, note: shownNote) {
            VStack(spacing: 4) {
                Text(status.text)
                    .lookFont(.detail)
                    .foregroundStyle(status.warning ? Look.warning : Look.muted)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                if status.addKey, let pairing, let onForget {
                    NavigationLink {
                        ProfileView(client: client, pairing: pairing,
                                    receipts: client.receipts, onForget: onForget)
                    } label: {
                        Text("Add a key")
                            .lookFont(.detail, .semibold)
                            .foregroundStyle(Look.accent)
                            .frame(minHeight: Look.Size.target)
                    }
                    .accessibilityLabel("Add an Anthropic key under Profile")
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, 4)
            // Its own ground: words scrolled under it are never read through it.
            .background(Look.canvas)
        }
    }

    /// The sheet's modifiers, applied outside `body`: the pages and this
    /// chain as one expression are past the type checker's time budget.
    private func decorated<V: View>(_ base: V) -> some View {
        base
        // A drag lowers it straight away; `.interactively` would tie the
        // keyboard to the finger and read as sluggish on a flick.
        .scrollDismissesKeyboard(.immediately)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Look.canvas)
        .decryptSurface("ComposerView")
        .toolbar(.hidden, for: .navigationBar)
        .lookAsk($ask)
        .onChange(of: tool) {
            // A Local pick names Claude and a local model together: a model
            // the new assistant does offer is the pick's own, never stale.
            if !board.modelOptions(for: tool).contains(model) {
                model = ""
            }
            effort = ""
        }
        .onChange(of: model) {
            if !effort.isEmpty,
               !board.effortOptions(for: tool, model: model).contains(effort) {
                effort = ""
            }
        }
        // The faces Prepare drew were computed against the project the picker
        // held when it ran. A move makes them another project's staff, and
        // the Mac drops them at the write, so they must not sit here looking
        // like a promise. Only a *change away from a chosen* project clears.
        .onChange(of: projectRoot) { previous, current in
            if !previous.isEmpty && previous != current {
                workflow = ""
                // The waits-on choices were the old project's cards.
                blockedBy = ""
            }
            if !current.isEmpty { lastRoot = current }
        }
        // Every persisted field, quietly banked as it is typed.
        .onChange(of: draftKey) { stash() }
        .onChange(of: step) { _, now in outbox.composerFacts.step = now }
        .onChange(of: preparedVia) { _, now in
            outbox.composerFacts.prepared = now != nil
        }
        .onChange(of: landing) { old, now in
            if now == .landed {
                outbox.settleDraft(receipts: client.receipts.receipts,
                                   cards: client.snapshot.board.cards)
            } else if old == .held, now == .none {
                // Taken back from somewhere else: the draft is open again.
                stash()
            }
        }
        .onChange(of: outbox.landedId) { _, id in
            if id == stagingId { finish(.saved) }
        }
        // Deliberately **not** `.onDisappear` for `open`: the lock's teardown
        // fires it after the flush, so lowering it there would overwrite the
        // saved `open: true` and kill the auto-reopen. The sheet's owner
        // lowers it (`OutboxStore.closeDraft`).
        //
        // The hold says "a form is on screen filling this staging folder";
        // `open` is about the draft, this is about the folder.
        .onAppear {
            outbox.composerOpened(stagingId)
            outbox.holdComposer(stagingId)
            outbox.composerFacts = (preparedVia != nil, step)
            // A kept draft opened again is open before a word is changed, so
            // a lock brings it back.
            stash()
        }
        .onDisappear {
            dictation.stop()
            outbox.releaseComposer(stagingId)
        }
        // The writing page has the keyboard as soon as it is up.
        .task {
            if !showsWritten && sub == nil && !landing.locksThePage {
                focusedField = "composer.idea"
            }
        }
        .onChange(of: focusedField) { _, field in
            // Thumbs and voice never share a sentence: taking the keyboard
            // commits what has been said so far and stops listening.
            if field != nil { dictation.stop() }
        }
        .onAppear { adoptDefaults() }
        // The lists arrive whenever the Mac does — the first poll of a fresh
        // install, or a relay round trip seconds after the form opened — so
        // the defaults are re-applied when they land, not only on appear.
        .onChange(of: board.projects.map(\.root)) { _, _ in adoptDefaults() }
        .onChange(of: board.tools) { _, _ in adoptDefaults() }
        .task(id: localPhotos) { await fillThumbs() }
        .photosPicker(isPresented: $showingPhotos, selection: $picked,
                      maxSelectionCount: remainingSlots, matching: .images)
        .onChange(of: showingPhotos) { _, presented in
            if !presented { decryptFeedback?.returnedFromPresentation() }
        }
        .onChange(of: picked) { _, items in
            guard !items.isEmpty else { return }
            Task { await sendPicked(items) }
        }
    }

    /// The small copies of the pictures kept on this phone, decoded once and
    /// off the main thread; the pages draw from `thumbs` alone.
    private func fillThumbs() async {
        guard let folder = outbox.folder(for: stagingId) else { return }
        for name in localPhotos where thumbs[name] == nil {
            let path = folder.appendingPathComponent(name).path
            let small = await Task.detached {
                UIImage(contentsOfFile: path)?
                    .preparingThumbnail(of: CGSize(width: 160, height: 160))
            }.value
            thumbs[name] = small
        }
    }

    /// Fill the assistant and the project where nothing has been chosen
    /// yet. Never overwrites a choice: `ComposerDefaults` answers `nil`
    /// for a field that already holds one.
    func adoptDefaults() {
        if let pick = ComposerDefaults.tool(current: tool, tools: board.tools) {
            tool = pick
        }
        if let pick = ComposerDefaults.projectRoot(
            current: projectRoot, roots: board.projects.map(\.root),
            lastRoot: lastRoot) {
            projectRoot = pick
        }
    }

    // --- the draft slot -------------------------------------------------

    /// This composer's state as a draft. `open` says the sheet was on screen,
    /// and is lowered only by the deliberate exits — closing the sheet,
    /// Delete, Plan it now, a successful `save()`, and `bank()`.
    private func currentDraft(open: Bool) -> ComposerDraft {
        ComposerDraft(id: stagingId, tab: tab.rawValue, title: title,
                      summary: summary, prompt: prompt, tool: tool,
                      model: model, projectRoot: projectRoot,
                      workflow: workflow, idea: idea, staged: staged,
                      localPhotos: localPhotos, open: open,
                      beneficiary: beneficiary,
                      intendedBenefit: intendedBenefit,
                      successCriterion: successCriterion,
                      priority: draftPriority, area: area, kind: kind,
                      expanded: expanded, blockedBy: blockedBy,
                      effort: effort, writtenFrom: writtenFrom)
    }

    /// Everything persisted, as one comparable value. `updatedAt` moves on
    /// every stash, so `ComposerDraft` itself cannot be the change key.
    /// `stagingId` is absent: it is minted once and never changes.
    private var draftKey: [String] {
        [title, summary, prompt, tool, model, projectRoot, workflow, idea,
         draftPriority, area, kind, blockedBy, effort,
         writtenFrom, beneficiary, intendedBenefit, successCriterion, expanded ? "1" : "", "\u{0}"]
            + staged + ["\u{0}"] + localPhotos
    }

    func stash() {
        guard !finished else { return }
        outbox.stashDraft(currentDraft(open: !landing.locksThePage))
    }

    /// Saved or sent: the sheet closes, and says so on the page behind it.
    private func finish(_ note: IdeaNote?) {
        guard !finished else { return }
        finished = true
        dictation.stop()
        outbox.composerFinished(note)
        dismiss()
    }

    /// Delete this draft, asked once.
    func askToDelete() {
        ask = LookAsk(id: stagingId, title: "Delete this draft?",
                      detail: "The words and pictures on this phone are thrown away.",
                      act: "Delete", keep: "Keep it") {
            PhoneAnalytics.shared.composerClosed("discarded",
                                                 prepared: preparedVia != nil,
                                                 step: step)
            outbox.clearDraft(deletingPhotos: true)
            finish(nil)
        }
    }

    /// The project to offer going back to, once the Mac's pick has been
    /// applied: only while both the pick and the previous root still name a
    /// project this phone can select, re-resolved at draw time so a window
    /// closed on the Mac since the press draws no button rather than a bad one.
    var revertProject: BoardProject? {
        guard !revertRoot.isEmpty, !suggestedRoot.isEmpty,
              board.projects.contains(where: { $0.root == suggestedRoot })
        else { return nil }
        return board.projects.first { $0.root == revertRoot }
    }

    /// The Mac's pick, already applied, with one way back: plain faint text
    /// and a single button naming the project the picker held. Pressing it
    /// puts that project back and the line goes away.
    func suggestionRow(_ previous: BoardProject) -> some View {
        let picked = board.projects.first { $0.root == suggestedRoot }
        let pickedName = picked.map { $0.name.isEmpty ? $0.root : $0.name }
            ?? suggestedRoot
        return HStack(spacing: 10) {
            Text("Dark Army picked \(pickedName)")
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            DecryptButton("Use \(previous.name.isEmpty ? previous.root : previous.name) instead") {
                projectRoot = previous.root
                suggestedRoot = ""
                revertRoot = ""
            }
            .buttonStyle(.look(.plain, .small))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// How many more photos this card may take. Eight is the Mac's own
    /// ceiling; the picker is capped at what is left rather than refusing
    /// after the fact.
    var remainingSlots: Int {
        max(0, 8 - staged.count - localPhotos.count)
    }

    /// The desktop composer's `canPrepare`: there has to be something to
    /// prepare *from*, and somewhere to prepare it for.
    var canPrepare: Bool {
        !prepareInputEmpty && !tool.isEmpty && !projectRoot.isEmpty
    }

    /// Either box will do — the idea, or the description typed the old way.
    var prepareInputEmpty: Bool {
        idea.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && summary.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// Each photo travels the moment it is picked, into the same staging
    /// folder the Mac's own composer would use. A failure names itself and
    /// the rest of the batch still goes.
    private func sendPicked(_ items: [PhotosPickerItem]) async {
        guard !uploading, !staging else { return }
        // Out of reach the photo is copied onto the phone instead, under the
        // same two bounds — the card must arrive whole or not at all, and
        // that is decided here rather than at sync time.
        // Away is the same: the upload leg is home-only
        // (`docs/transport-contract.md`), so a photo picked through the
        // relay is kept on the phone and the card is banked with it —
        // sent when the phone is next home — rather than refused.
        let local = offline || client.knowsItIsAway
        if local { staging = true } else { uploading = true }
        defer {
            uploading = false
            staging = false
            picked = []
        }
        // Cleared once, for the whole batch: a refusal on the first photo
        // must survive a success on the second, or the card saves with one
        // file and nothing on screen ever said so.
        note = ""
        var index = staged.count + localPhotos.count
        for item in items {
            if staged.count + localPhotos.count >= 8 {
                note = "a card can have at most 8 attachments"
                break
            }
            guard let data = try? await item.loadTransferable(type: Data.self),
                  !data.isEmpty else {
                note = "that photo could not be read"
                continue
            }
            if data.count > 20 * 1024 * 1024 {
                note = "that file is larger than 20 MB"
                continue
            }
            index += 1
            let ext = item.supportedContentTypes.first?.preferredFilenameExtension ?? "jpg"
            let name = "photo-\(index).\(ext)"
            let small = await Task.detached {
                UIImage(data: data)?
                    .preparingThumbnail(of: CGSize(width: 160, height: 160))
            }.value
            if local {
                if await outbox.stagePhoto(stagingId: stagingId, name: name,
                                           data: data) {
                    localPhotos.append(name)
                    thumbs[name] = small
                } else {
                    note = "that photo could not be saved on this phone"
                }
                continue
            }
            let result = await client.upload(stagingId: stagingId,
                                             name: name,
                                             data: data)
            if result.ok, !result.detail.isEmpty {
                staged.append(result.detail)
                thumbs[result.detail] = small
            } else if !result.detail.isEmpty {
                note = result.detail
            } else {
                // A refusal with no sentence — a dropped connection, a
                // cancelled task — still has to say something: the list
                // below is the only other evidence, and an absent row is
                // exactly what the person is not looking at.
                note = "that photo did not reach the Mac"
            }
        }
    }

    /// Ask the Mac to write the instructions. Single-flight — a second press
    /// while one is in the air is refused by the daemon in its own words, and
    /// the button is disabled for the same reason.
    func prepare() async {
        dictation.stop()
        guard canPrepare, !preparing, !saving, !uploading, !staging,
              prepareRouteAvailable else { return }
        preparing = true
        defer { preparing = false }
        preparedVia = nil
        note = ""
        suggestedRoot = ""
        revertRoot = ""
        let thought = idea.trimmingCharacters(in: .whitespacesAndNewlines)
        let typedSummary = summary.trimmingCharacters(
            in: .whitespacesAndNewlines)
        let result: PhonePrepareResult
        if phoneRoute {
            // The Mac's own prompt and readers, run from here against
            // Anthropic with the person's own key. The roster is the helpers
            // Dark Army ships; the FOLDER menu is the last-known project list.
            result = await PhonePreparer.prepare(
                idea: thought.isEmpty ? typedSummary : thought,
                tool: tool,
                projectName: selectedProject?.name ?? "",
                roots: board.projects.map(\.root),
                roster: PhonePreparer.roster(from: Array(Specialists.table.keys)),
                areas: Areas.all.map { (slug: $0.slug, name: $0.name, concept: $0.concept) },
                candidates: board.dependenciesSupported
                    ? CardPrepareRules.candidates(from: board.cards.map {
                        (id: $0.id, title: $0.title, root: $0.root, column: $0.column)
                    }, root: projectRoot)
                    : [],
                hasPhotos: !staged.isEmpty || !localPhotos.isEmpty)
        } else {
            // The older-Mac degrade: a Mac that does not know `idea` reads
            // the description, so the idea rides under that name too when
            // nothing was typed there. A newer Mac prefers `idea` and
            // ignores the copy.
            result = await client.prepareCard(
                title: title,
                summary: typedSummary.isEmpty ? thought : summary,
                tool: tool,
                project: selectedProject?.name ?? "",
                root: projectRoot,
                attachments: staged.joined(separator: "\n"),
                idea: thought)
        }
        if result.ok {
            // Written up: the card and its rows take the page's place.
            expanded = true
            backToIdea = false
            focusedField = nil
            preparedVia = result.preparedVia
            prompt = result.prompt
            writtenFrom = thought
            workflow = result.workflow
            // Non-empty only: an older Mac answers without these two, and
            // blanking a typed title on a key that was never sent is the one
            // way this could lose somebody's words.
            if !result.title.isEmpty { title = result.title }
            if !result.summary.isEmpty { summary = result.summary }
            // The objective is a suggestion, never a rewrite: a line lands
            // only in an empty box, because these are the person's own
            // words whenever they were typed; a box holding only whitespace
            // counts as empty.
            if !result.beneficiary.isEmpty && beneficiary.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                beneficiary = result.beneficiary
            }
            if !result.intendedBenefit.isEmpty && intendedBenefit.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                intendedBenefit = result.intendedBenefit
            }
            if !result.successCriterion.isEmpty && successCriterion.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                successCriterion = result.successCriterion
            }
            // The Mac's pick wins unless the person says otherwise: a listed
            // project other than the one chosen moves the picker, and the
            // project it held is kept only where the picker can still name
            // it. Same project, unlisted or no opinion: nothing is written.
            if board.areasSupported, let offered = AreaSuggestion.decide(offer: result.suggestedArea, current: area) { area = offered }
            // The waits-on box, the area's rule: only an empty box, only ids
            // this project still lists, only against a Mac that takes the
            // link. Before the project move below, which clears the box.
            let boxBeforePrepare = blockedBy
            if board.dependenciesSupported,
               let offered = DependencySuggestion.decide(
                offer: result.suggestedDependencies, current: blockedBy,
                listed: Set(board.cards.filter {
                    $0.root == projectRoot && $0.column != "done"
                }.map(\.id))) {
                blockedBy = offered
            }
            let wanted = result.suggestedRoot.trimmingCharacters(
                in: .whitespacesAndNewlines)
            if DependencySuggestion.allowsProjectMove(boxBeforePrepare: boxBeforePrepare),
               let pick = board.projects.first(where: { $0.root == wanted }),
               pick.root != projectRoot {
                revertRoot = board.projects.contains { $0.root == projectRoot }
                    ? projectRoot : ""
                projectRoot = pick.root
                suggestedRoot = pick.root
            }
            note = ""
        } else if !result.detail.isEmpty {
            note = result.detail
        }
    }

    /// Every check a create passes before it leaves the page: a number the
    /// store would refuse, then the store's own sentences. Refused here, on
    /// the page, before either `bank()` can carry it into the outbox, whose
    /// row can retry or discard an entry but never correct it.
    private var refusal: String? {
        if !priorityAcceptable(draftPriority) {
            return "priority must be a whole number from 0 to 100, or empty"
        }
        let words = cardWords
        return IdeaCard.refusal(title: words.title, prompt: words.prompt,
                                summary: summary)
    }

    /// The one reader of the form: what a create sends. `refine` asks the Mac
    /// to open a planning session on the card it has just written — the
    /// envelope flag on `board_create`, sent only by Plan it now.
    func createFields(refine: Bool) -> [String: String] {
        let words = cardWords
        var fields = [
            "title": words.title,
            "summary": summary,
            "prompt": words.prompt,
            "tool": tool,
            "model": model,
            "column_name": "prep",
        ]
        // Only when chosen: a Default card's create stays byte-identical.
        if !effort.isEmpty {
            fields["effort"] = effort
        }
        if !staged.isEmpty {
            fields["attachments"] = staged.joined(separator: "\n")
        }
        if !workflow.isEmpty {
            fields["workflow"] = workflow
        }
        // Only when typed, so an unfilled composer's payload is byte-
        // identical and an older Mac never sees a key its door refuses.
        if !beneficiary.isEmpty {
            fields["beneficiary"] = beneficiary
        }
        if !intendedBenefit.isEmpty {
            fields["intended_benefit"] = intendedBenefit
        }
        if !successCriterion.isEmpty {
            fields["success_criterion"] = successCriterion
        }
        if !draftPriority.isEmpty {
            fields["priority"] = draftPriority
        }
        if let project = selectedProject {
            fields["project"] = project.name
            fields["root"] = project.root
        }
        if !stagingId.isEmpty {
            fields["create_token"] = stagingId
        }
        if refine {
            fields["refine"] = "true"
        }
        // Live path only, `refine`'s own rule and the same reason.
        if board.areasSupported && !area.isEmpty { fields["area"] = area }
        // Same live-path rule, and only against a Mac that takes the link.
        if board.dependenciesSupported && !blockedBy.isEmpty {
            fields["blocked_by"] = blockedBy
        }
        // A scout only, and only against a Mac that takes the key: a build
        // card's kind is the store's default.
        if board.scoutSupported && kind == "scout" { fields["kind"] = kind }
        if startWhenPlanned && kind != "scout" {
            fields["start_when_planned"] = "1"
        }
        return fields
    }

    /// Save: the card as it stands, into Prep. It starts nothing, so it goes
    /// at once, and the draft is cleared only after the Mac's yes —
    /// `create_token` stops a copy.
    private func save() async {
        // The microphone is never left running behind a sent card.
        dictation.stop()
        // `uploading` is load-bearing, not belt-and-braces: a card created
        // while a photo is still climbing the wire is written with an empty
        // `attachments` field, and the copy that lands a second later is
        // referenced by nothing and ages out of the Mac's orphan sweep. The
        // photo is not lost late — it was never on the card.
        guard !tool.isEmpty, !saving, !uploading, !staging else { return }
        saving = true
        defer { saving = false }
        note = ""
        if let refusal {
            note = refusal
            return
        }
        // Offline the card is banked. A card holding a photo on this phone is
        // banked too, whatever the route: the live create carries
        // `attachments` the Mac already has, and a local photo would
        // otherwise be left behind.
        if offline || !localPhotos.isEmpty {
            bank()
            return
        }
        let fields = createFields(refine: false)
        let result = await client.post(action: PhoneActions.boardCreate, fields: fields)
        if result.ok {
            // The Mac owns the card now. The phone-side folder, if any,
            // becomes an orphan and the next `load()` sweep takes it.
            PhoneAnalytics.shared.composerClosed("saved", prepared: preparedVia != nil,
                                                 step: step)
            outbox.clearDraft(deletingPhotos: false)
            finish(.saved)
        } else if result.detail == "Could not reach the Mac." {
            // The Mac vanished between the last poll and this press. That is
            // the offline case one frame late, and the answer is the same
            // one: keep the card, send it silently later.
            bank()
        } else if !result.detail.isEmpty {
            note = result.detail
        }
    }

    /// Plan it now: held five seconds with Undo, then queued as one press.
    /// The held closure carries only the fields and the client, so it
    /// outlives the page, and the draft file stays until the Mac has the card.
    private func planNow() async {
        dictation.stop()
        guard !tool.isEmpty, !saving, !uploading, !staging, facts.canPlanNow,
              !landing.locksThePage else { return }
        saving = true
        defer { saving = false }
        note = ""
        if let refusal {
            note = refusal
            return
        }
        let words = cardWords
        let fields = createFields(refine: true)
        let draftID = stagingId
        let client = client
        focusedField = nil
        outbox.stashDraft(currentDraft(open: false))
        outbox.flushDraftNow()
        let held = await CardPress.hold(.refine, card: draftID, title: words.title,
                                        client: client) {
            _ = client.enqueueHeld(action: PhoneActions.boardCreate, fields: fields,
                                   scope: draftID)
        }
        if held {
            outbox.planPressed(id: draftID, prepared: preparedVia != nil, step: step)
        } else {
            stash()
            note = ReceiptLedger.faceNeededLine
        }
    }

    /// Undo on the held press: nothing is sent and the page is as it was.
    func undoPlan() {
        PhoneAnalytics.shared.undoPressed(.refine)
        outbox.planTakenBack()
        CardPress.undo(card: stagingId)
        stash()
    }

    /// The bar's press.
    func press(_ verb: IdeaVerb) {
        switch verb {
        case .save: Task { await save() }
        case .planNow: Task { await planNow() }
        case .writeUp:
            guard facts.canWriteUp else {
                note = facts.hasProject ? IdeaBarRule.needsMac
                                        : IdeaBarRule.waitingForProjects
                return
            }
            // A title or instructions alone light the button; the write-up
            // reads the thought or the description.
            guard !prepareInputEmpty else {
                note = IdeaBarRule.needsThought
                return
            }
            Task { await prepare() }
        }
    }

    /// The store's `normalise_priority` rule, mirrored so the offline path
    /// refuses what the Mac would: empty is fine, else ASCII digits only,
    /// at most 100. Mirrored, not authoritative — the Mac still judges.
    private func priorityAcceptable(_ text: String) -> Bool {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return true }
        guard trimmed.allSatisfy({ $0.isASCII && $0.isNumber }),
              let number = Int(trimmed) else { return false }
        return number <= 100
    }

    /// Keep the card on the phone and let the sweep take it. The staging id
    /// travels with it, so a photo already stored on the Mac and one still on
    /// the phone end up in the same folder.
    private func bank() {
        let words = cardWords
        outbox.enqueue(id: stagingId, title: words.title, summary: summary,
                       prompt: words.prompt, tool: tool, model: model,
                       project: selectedProject?.name ?? "",
                       root: projectRoot, workflow: workflow,
                       remotePaths: staged, localPhotos: localPhotos,
                       beneficiary: beneficiary,
                       intendedBenefit: intendedBenefit,
                       successCriterion: successCriterion,
                       effort: effort,
                       priority: draftPriority, area: area, kind: kind)
        // `enqueue` first: the entry now owns the folder and the id, and
        // `load()`'s entry-wins rule covers a crash between the two.
        PhoneAnalytics.shared.composerClosed("saved", prepared: preparedVia != nil,
                                             step: step)
        outbox.clearDraft(deletingPhotos: false)
        finish(.savedHere)
        // A race where reach returned mid-compose resolves itself.
        Task { await outbox.sync(using: client) }
    }
}

// Copied byte-equal from
// panel/Sources/BobPanel/ComposerPhase.swift — test_composer_phase.py pins
// the pair.
/// What the composer fills in on its own before a person has chosen — the
/// assistant and the project — and the sentence PREPARE shows while it is
/// held for want of one. Pure, so `ComposerDefaultsTests` can pin the three
/// rules: a choice is never overwritten, the last-used project wins where it
/// is still offered, and an empty list is "waiting", not "nothing".
enum ComposerDefaults {
    /// The assistant to pre-select, or `nil` to leave `current` alone.
    static func tool(current: String, tools: [String]) -> String? {
        guard current.isEmpty, let first = tools.first, !first.isEmpty else { return nil }
        return first
    }

    /// The project to pre-select, or `nil` to leave `current` alone: the
    /// one used last where the Mac still offers it, else the first offered.
    static func projectRoot(current: String, roots: [String],
                            lastRoot: String) -> String? {
        guard current.isEmpty else { return nil }
        if !lastRoot.isEmpty, roots.contains(lastRoot) { return lastRoot }
        guard let first = roots.first, !first.isEmpty else { return nil }
        return first
    }

    static let waitingForProjects =
        "Waiting for the Mac's list of projects — PREPARE opens once one is chosen."
    static let noAssistant = "Pick an assistant above to PREPARE."

    /// Why PREPARE is held, in words, or `nil` when it is not held for one
    /// of these two reasons. The other holds (a photo in flight, a save)
    /// already read as words on their own buttons.
    static func holdReason(projectRoot: String, tool: String) -> String? {
        if projectRoot.isEmpty { return waitingForProjects }
        if tool.isEmpty { return noAssistant }
        return nil
    }
}

enum ComposerPhase {
    /// Why the second half of the form was opened; picks the caption.
    enum Reveal { case prepared, manual, resumed }
    /// Phase two is drawn when the flag was set — by Prepare or the link —
    /// or when any phase-two field already holds text (an older draft has
    /// no flag). Whitespace-only text counts as empty.
    static func expanded(flag: Bool, fields: [String]) -> Bool {
        flag || fields.contains {
            !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
    }
    /// The caption above the opened form, `nil` where none is drawn.
    static func caption(for reveal: Reveal) -> String? {
        switch reveal {
        case .prepared:
            return "Dark Army drafted these from your idea — every box is yours to correct"
        case .manual:
            return "Every box is yours to fill — Prepare can still draft them from your idea"
        case .resumed:
            return nil
        }
    }
    static let fillMyselfLabel = "fill in myself"
    /// The words beside a held Save while the form is short.
    static let holdReason = "Prepare first, or fill it in yourself"
}

/// Who takes the card, as a row of brand marks you tap — the panel's
/// `ProviderSwitch` on the phone, drawn with the phone's own `PhoneProviderMark`
/// silhouettes and the same words. It replaced the last two assistant menus
/// the phone had (the card screen and the composer): one tap chooses, no menu
/// to open first, and a screen reader hears one group named Assistant whose
/// value is the chosen name (or "Sending" while a pick is on its way), then
/// one button per tile by name, the chosen one selected. The tiles reflow
/// into a column at the accessibility text sizes (`AdaptiveStack`), and an
/// assistant with no silhouette draws its name alone — the mark is already
/// `Color.clear` for it. The rule deciding the tiles and the value is
/// `ProviderChoice`, byte-equal with the panel's.
struct PhoneProviderSwitch: View {
    let tools: [String]
    var installed: [String: Bool] = [:]
    let selected: String
    var sending = false
    /// Equal-width tiles across the row (the composer, whose usage columns
    /// line up under them); the card screen keeps content-sized tiles.
    var fills = false
    /// The card's Edit page asks for a full-size touch target.
    var tileHeight: CGFloat? = nil
    let pick: (String) -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
            ForEach(ProviderChoice.tiles(tools: tools, installed: installed,
                                         selected: selected,
                                         showsNobody: false),
                    id: \.provider) { tile in
                let name = PhoneProviderMark.label(for: tile.provider)
                let shape = RoundedRectangle(cornerRadius: Look.Radius.option,
                                             style: .continuous)
                DecryptButton {
                    if tile.installed { pick(tile.provider) }
                } label: {
                    VStack(spacing: 2) {
                        HStack(spacing: 6) {
                            PhoneProviderMark(provider: tile.provider, size: 12)
                                // The silhouette is decoration; the name is
                                // the fact and the tile speaks it once.
                                .accessibilityHidden(true)
                            Text(name)
                                .lookFont(.detail, .semibold)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if !tile.installed {
                            Text(ProviderChoice.missingNote)
                                .lookFont(.fine)
                                .foregroundStyle(Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        // Reserved under every tile, so choosing another one
                        // moves nothing. Selection is never colour-alone.
                        Rectangle()
                            .fill(tile.selected ? AnyShapeStyle(Look.accent)
                                                : AnyShapeStyle(Color.clear))
                            .frame(height: 3)
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 6)
                    .frame(maxWidth: fills ? .infinity : nil)
                    .frame(minHeight: tileHeight ?? Look.Size.target)
                    .background(shape.fill(tile.selected ? Look.accentSoft : Look.card))
                    .lookContrastEdge(shape)
                    .contentShape(shape)
                }
                .buttonStyle(.plain)
                .opacity(tile.installed ? 1 : 0.45)
                // Inert, like the panel's: no press animation or haptic for
                // a tile that cannot be chosen.
                .disabled(!tile.installed)
                .accessibilityLabel(tile.installed ? name
                                    : "\(name), \(ProviderChoice.missingNote)")
                .accessibilityAddTraits(tile.selected ? .isSelected : [])
            }
        }
        .disabled(sending)
        // `.disabled` alone changes nothing a plain-styled tile draws, so
        // a row waiting on its pick looked exactly like one open to a tap
        // — and was tapped again. Dimmed, and never colour-alone: the
        // group's spoken value says "Sending" for the same stretch.
        .opacity(sending ? 0.45 : 1)
        .accessibilityElement(children: .contain)
        .accessibilityLabel(ProviderChoice.groupLabel)
        .accessibilityValue(sending ? "Sending"
                            : ProviderChoice.value(selected: selected,
                                                   name: PhoneProviderMark.label(for:)))
    }
}

/// The figures under the assistant tiles: each offered assistant's
/// seven-day usage and Claude's five-hour window, off the bars the
/// phone already holds. Read-only; no poll of its own. **One column per
/// assistant, under its own tile** — the tiles are drawn `fills` so both
/// rows share the width equally — and each window on its own line, never
/// the figures run together on one line.
struct ComposerUsageRow: View {
    let tools: [String]
    let selected: String
    let bars: [UsageBar]
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var lines: [ComposerUsageRule.Row] {
        ComposerUsageRule.rows(tools: tools, bars: bars)
    }

    var body: some View {
        if !lines.isEmpty {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8,
                          alignment: .leading, rowAlignment: .top) {
                ForEach(lines, id: \.provider) { row in
                    ComposerUsageLine(row: row, selected: selected)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    /// One assistant's name and figures. Selection tints the name only.
    // Column-0 so test_phone_accessibility's owner walk (re.match, no
    // leading whitespace) names this line, not the enclosing row.
private struct ComposerUsageLine: View {
        let row: ComposerUsageRule.Row
        let selected: String

        private var spoken: String {
            ComposerUsageRule.spoken(row: row,
                                     name: PhoneProviderMark.label(for: row.provider))
        }

        /// One window per line: "7d 42%" over "5h 18%".
        private func figure(_ item: ComposerUsageRule.Figure) -> Text {
            let drawn = UsageChipText.figure(percent: item.percent, stale: item.stale)
            let fresh = item.percent != nil && !item.stale
            return Text(item.window + " ")
                .foregroundStyle(Theme.faint)
                + Text(drawn)
                .foregroundStyle(fresh ? Theme.phosphor : Theme.faint)
        }

        var body: some View {
            VStack(alignment: .leading, spacing: 1) {
                Text(PhoneProviderMark.label(for: row.provider))
                    .font(Theme.mono(11))
                    .foregroundStyle(row.provider == selected ? Theme.phosphorBright : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(row.figures, id: \.window) { item in
                    figure(item)
                        .font(Theme.mono(11))
                        .monospacedDigit()
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(spoken)
        }
    }
}

enum ProviderChoice {
    /// What a screen reader calls the group.
    static let groupLabel = "Assistant"
    /// The group's value while no assistant is chosen.
    static let unchosen = "not chosen"
    /// The one tile that is a route back to unassigned, drawn by the card
    /// window alone.
    static let nobody = "Nobody yet"
    static let missingNote = "not installed on this Mac"
    /// The three the artwork actually has. A fourth entry in
    /// `dispatch._EXECUTABLES` draws as its name on a tile rather than
    /// borrowing somebody else's logo for it.
    static let knownMarks: Set<String> = ["claude", "codex", "grok"]

    /// One entry of the row. `provider` is `""` for the "Nobody yet" tile.
    struct Tile: Equatable {
        let provider: String
        let hasMark: Bool
        let selected: Bool
        let installed: Bool
    }

    /// One tile per offered tool, in the daemon's order, then the "Nobody
    /// yet" tile where the caller offers the route back to unassigned.
    static func tiles(tools: [String], installed: [String: Bool] = [:],
                      selected: String, showsNobody: Bool) -> [Tile] {
        var out = tools.map {
            Tile(provider: $0,
                 hasMark: knownMarks.contains($0),
                 selected: !selected.isEmpty && $0 == selected,
                 installed: installed[$0] ?? true)
        }
        if showsNobody {
            out.append(Tile(provider: "", hasMark: false, selected: selected.isEmpty,
                            installed: true))
        }
        return out
    }

    /// True only where the row cannot tell the truth and the caller draws an
    /// inert word chip instead: nothing offered (an older daemon, or dispatch
    /// switched off), or a chosen assistant that is not among the offered ones
    /// — a selection the row could only render by leaving every tile dim,
    /// which reads as *unassigned* and is a lie about a card that names
    /// somebody. An assistant with no artwork is **not** a reason: it draws
    /// as its name.
    static func wordChipOnly(tools: [String], selected: String) -> Bool {
        if tools.isEmpty { return true }
        if !selected.isEmpty && !tools.contains(selected) { return true }
        return false
    }

    /// The group's spoken value: the chosen assistant's name, or `unchosen`.
    static func value(selected: String, name: (String) -> String) -> String {
        selected.isEmpty ? unchosen : name(selected)
    }

    /// The cursor after one arrow press. Clamped, never wrapped: a macOS
    /// radio group stops at its ends.
    static func moved(cursor: Int, count: Int, step: Int) -> Int {
        guard count > 0 else { return 0 }
        return min(max(cursor + step, 0), count - 1)
    }

    /// Where the cursor starts: on the chosen tile, else the first.
    static func startCursor(tiles: [Tile]) -> Int {
        tiles.firstIndex(where: \.selected) ?? 0
    }

    /// The Local tile. **Not a fourth tool**: a card on a model Ollama serves
    /// on this Mac keeps `tool` "claude" and holds `local:<tag>` as its model
    /// (`docs/local-model.md`). The row draws it as a choice of its own, right
    /// after Claude, and a press on it writes the pair.
    static let local = "local"
    static let localName = "Local"
    static let localPrefix = "local:"

    /// Whether a model id is a local choice (`local:<tag>`).
    static func isLocalModel(_ model: String) -> Bool {
        model.hasPrefix(localPrefix) && model.count > localPrefix.count
    }

    /// The tiles' tools: the daemon's list, with Local right after Claude
    /// wherever the Mac lists a local model or the card already names one.
    static func offered(tools: [String], localModels: [String],
                        model: String) -> [String] {
        guard let at = tools.firstIndex(of: "claude"), !tools.contains(local),
              !localModels.isEmpty || isLocalModel(model) else { return tools }
        var out = tools
        out.insert(local, at: at + 1)
        return out
    }

    /// The tile drawn as chosen: Local for Claude on a local model.
    static func shown(tool: String, model: String) -> String {
        tool == "claude" && isLocalModel(model) ? local : tool
    }

    /// What one press writes to the card.
    struct Write: Equatable {
        let tool: String
        let model: String
    }

    /// The write a press on `picked` makes, or `nil` for none (the tile
    /// already chosen, or Local with nothing listed): Local is Claude on the
    /// first local model the Mac lists;
    /// Claude from Local goes back to Claude's Default; any other assistant
    /// writes the tool alone and the store clears the model.
    static func write(picked: String, tool: String, model: String,
                      localModels: [String]) -> Write? {
        if picked == shown(tool: tool, model: model) { return nil }
        if picked == local {
            guard let first = localModels.first else { return nil }
            return Write(tool: "claude", model: first)
        }
        return Write(tool: picked, model: "")
    }

    /// The models a chooser offers under the chosen tile: the local ones
    /// alone under Local, every other one under any other tile.
    static func models(shown: String, options: [String]) -> [String] {
        options.filter { isLocalModel($0) == (shown == local) }
    }
}

/// The composer's waits-on box: one row per chosen card with ✕, and **Add…**
/// over this project's other unfinished cards not already chosen, capped at
/// the store's eight (`BoardCard.dependencyChoices`' rule, the saved card's
/// picker in `CardDetailView`). Bound to newline-joined ids; the Mac still
/// refuses a loop or another project in words at create.
struct ComposerDependencyPicker: View {
    @Binding var selected: String
    let root: String
    let cards: [BoardCard]

    private var chosen: [BoardCard] {
        let wanted = selected.split(separator: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
        return wanted.compactMap { id in cards.first { $0.id == id } }
    }

    private var choices: [BoardCard] {
        let listed = Set(chosen.map(\.id))
        guard listed.count < 8 else { return [] }
        return cards.filter {
            $0.root == root && !listed.contains($0.id) && $0.column != "done"
        }
    }

    private func write(_ ids: [String]) {
        selected = ids.joined(separator: "\n")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(chosen) { card in
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(card.title.isEmpty ? "untitled" : card.title)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 8)
                    DecryptButton {
                        write(chosen.map(\.id).filter { $0 != card.id })
                    } label: {
                        Text("\u{2715}")
                            .lookFont(.strong)
                            .frame(width: 44, height: 44)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(Look.muted)
                    .accessibilityLabel("Stop waiting on \(card.title.isEmpty ? "untitled" : card.title)")
                }
            }
            if !choices.isEmpty {
                Menu {
                    ForEach(choices) { other in
                        DecryptButton(other.title.isEmpty ? "untitled" : other.title) {
                            write(chosen.map(\.id) + [other.id])
                        }
                    }
                } label: {
                    Text("Waits on \u{00b7} Add\u{2026}")
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.accent)
                        .frame(minHeight: 44, alignment: .leading)
                }
                .accessibilityLabel("Add a card this one waits on")
            }
        }
    }
}
