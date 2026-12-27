import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// The new-card form, in a window of its own. A saved card's window is
/// `CardWindowView`; the two share the draft's shape and the form parts.
struct BoardCardSheet: View {
    /// Not observed: the sheet redrew on every 2–4 s frame while it watched
    /// the whole client. It reads the board through `boardFeed` and the few
    /// other client fields through `feed` (`CardSheetFeed`); every `client`
    /// read below is a call, never a drawn property.
    let client: DaemonClient

    @ObservedObject var boardFeed: BoardFeed

    @ObservedObject var feed: CardSheetFeed

    @ObservedObject var state: BoardState

    /// The draft, staged files and staging count (`CardEditorState`): a
    /// keystroke publishes this object, not `BoardState`.
    @ObservedObject var editor: CardEditorState

    init(client: DaemonClient, state: BoardState, feed: CardSheetFeed) {
        self.client = client
        _boardFeed = ObservedObject(wrappedValue: client.boardFeed)
        _feed = ObservedObject(wrappedValue: feed)
        _state = ObservedObject(wrappedValue: state)
        _editor = ObservedObject(wrappedValue: state.editor)
    }

    @State private var preparing = false

    @State private var prepareNote = ""

    /// The root Prepare last suggested, or `""` for "no question on screen".
    /// View state and nothing more: it is on no card, no store column, no
    /// snapshot and in no banked draft, so a resumed composer never carries a
    /// stale opinion. Cleared the moment the question is answered — by
    /// accepting it, by keeping the current folder, or by the person picking
    /// for themselves.
    @State private var suggestedRoot = ""

    /// The root the picker held before Prepare's suggestion was applied,
    /// so the line under it can offer one way back. View state only, like
    /// `suggestedRoot`: on no card and in no banked draft.
    @State private var revertRoot = ""

    @State private var attachNote = ""

    @State private var revealReason: ComposerPhase.Reveal = .resumed

    /// The press whose answer is awaited; Stop forgets it.
    @State private var preparePress = 0

    /// Whether the keys of Add and plan it rest, and which rest it is.
    @State private var planKeysOff = false
    @State private var planKeysRest = 0

    /// The window's width, which stands the choices beside the words or
    /// under them.
    @State private var room: CGFloat = CardWindowMetrics.defaultWidth

    private var board: Board { boardFeed.board }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Text("New card")
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                if phaseTwoVisible, revealReason == .prepared {
                    LookTag(words: "Prepared by Dark Army", symbol: "checkmark", tone: .good)
                }
                Spacer(minLength: 8)
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 10)
            refusalBanner
            Rectangle().fill(Look.line).frame(height: 1)
            ScrollView {
                fields
                    .padding(20)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .dropDestination(for: URL.self) { urls, _ in
                        guard !state.composerSaving else { return false }
                        attach(urls: urls)
                        return true
                    }
            }
            GlassReader { on in
                if !on { Rectangle().fill(Look.line).frame(height: 1) }
            }
            footer
                .floatingGlassBar()
        }
        // The floor is the window's own `contentMinSize` (`CardWindow.swift`),
        // never a frame here: that floor is capped to the screen at a large
        // panel scale, and a view minimum inside a shorter window overflowed it.
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { room = $0 }
        .background(Look.canvas)
        .preferredColorScheme(.dark)
        .onAppear {
            // Holding right Command with no box focused hits MacWhisper's
            // noActiveTextFieldFound and types nowhere; the idea box takes
            // the keys itself (`LookField`'s `starts`).
            let s = feed.dictation
            DictationFocus.logGate(
                whisper: s.macwhisperInstalled,
                trusted: s.accessibilityTrusted,
                label: s.shortcutLabel)
            DispatchQueue.main.async { DictationFocus.promote(reason: "new-card") }
        }
    }

    /// The daemon's words for a refused create, outside the scroll so they
    /// are never scrolled away.
    @ViewBuilder
    private var refusalBanner: some View {
        if let note = state.refusals[BoardState.newCard], !note.isEmpty {
            LookBanner(tone: .warning, title: "The card was not added", detail: note)
                .textSelection(.enabled)
                .padding(.horizontal, 20)
                .padding(.bottom, 10)
        }
    }

    private var phaseTwoVisible: Bool { state.composerExpanded }

    private var dictates: Bool { feed.dictation.available }

    /// The words on the left, the choices beside them, or under them in a
    /// narrow window. One layout, so a box keeps its caret while the window
    /// is resized.
    private var fields: some View {
        let across = room >= 860
            ? AnyLayout(HStackLayout(alignment: .top, spacing: 18))
            : AnyLayout(VStackLayout(alignment: .leading, spacing: 18))
        return across {
            VStack(alignment: .leading, spacing: 14) {
                // First: the one box you can fill instead of the ones below
                // it. Scratch for writing a card, not a field a card carries.
                LookField("Your idea", text: $editor.draft.idea,
                          hint: "Write what you want in your own words.",
                          dictates: dictates, tall: phaseTwoVisible ? 72 : 130, starts: true)
                // Directly under the box it reads, so the fields it writes
                // sit below the press.
                prepareRow
                composerAttachments
                if phaseTwoVisible { composerPhaseTwo }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            choices
                .frame(maxWidth: room >= 860 ? 340 : .infinity)
        }
        // The view-side half of the store's clear-on-retool: switching
        // assistant re-narrows the menu and puts the choice back to
        // Default, so a model from the wrong provider can never be left
        // behind on a draft. The store does the same on its own, which is
        // why this is a mirror rather than the rule.
        .onChange(of: editor.draft.tool) {
            // A Local pick names Claude and a local model together; a model
            // the new assistant does offer is the pick's own, never stale.
            if !Board.modelOptions(models: board.models, tool: editor.draft.tool)
                .contains(editor.draft.model) {
                editor.draft.model = ""
            }
            editor.draft.effort = ""
        }
        // And the effort's own mirror of the store's clear: a model whose
        // list no longer offers the chosen level puts it back to Default.
        // The store judges the (tool, model, effort) triple itself.
        .onChange(of: editor.draft.model) {
            if !effortLevels.contains(editor.draft.effort) { editor.draft.effort = "" }
        }
        // Every route that opens or replaces the composer bumps the
        // generation, and this view keeps its identity (and its `@State`)
        // across a + NEW CARD or a resumed draft while the card window is
        // already up. The slots are per press, so a new draft must never
        // inherit the last one's "Dark Army picked" line: the same seam the
        // in-flight guard keys on resets them.
        .onChange(of: state.prepareGeneration) {
            suggestedRoot = ""
            revertRoot = ""
            revealReason = .resumed
            prepareNote = ""
            attachNote = ""
            forgetPrepare()
        }
    }

    // MARK: - The choices

    private var choices: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 12) {
                projectRow
                assistantField
                if composerShown == ProviderChoice.local { localModelRow }
                HStack {
                    LookFormLabel("Kind")
                    Spacer(minLength: 8)
                    LookSegments(items: [(id: "", title: "Build"),
                                         (id: "scout", title: "Scout")],
                                 choice: $editor.draft.kind)
                }
                fine("Build writes code; Scout investigates and writes a report.")
                if phaseTwoVisible {
                    modelRow
                    effortRow
                    priorityRow
                    areaRow
                }
            }
        }
    }

    private func fine(_ words: String) -> some View {
        Text(words)
            .lookFont(.fine)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// The dispatch guard refuses any root but these, so offering one here
    /// would be a card that cannot be started and does not say why.
    @ViewBuilder
    private var projectRow: some View {
        LookChoiceRow("Project", value: projectBinding, choices: projectChoices)
        // Gated on the revert slot, not on `offer`: while the line is up
        // `suggestedRoot` *is* the picker's root.
        if !revertRoot.isEmpty { suggestionRow() }
        if editor.draft.root.isEmpty {
            fine("Only folders Dark Army has an open window for.")
        }
    }

    private var projectChoices: [(id: String, title: String)] {
        let listed = board.projects.map { (id: $0.root, title: $0.name) }
        let root = editor.draft.root
        guard !root.isEmpty, !listed.contains(where: { $0.id == root }) else {
            return [(id: "", title: "None")] + listed
        }
        return [(id: "", title: "None"),
                (id: root, title: editor.draft.project.isEmpty ? root : editor.draft.project)]
            + listed
    }

    /// The same mark row the card draws, so the choice looks identical in
    /// both places — plus the labelled route back to unassigned, which costs
    /// the model choice too. Never a menu: where the row cannot tell the
    /// truth — nothing offered, or a card naming an assistant no longer
    /// offered — an inert word says so and answers no press.
    private var assistantField: some View {
        HStack(spacing: 8) {
            LookFormLabel("Assistant")
            Spacer(minLength: 8)
            if ProviderChoice.wordChipOnly(tools: composerOffered,
                                           selected: composerShown) {
                LookTag(words: editor.draft.tool.isEmpty ? ProviderChoice.nobody
                                                         : editor.draft.tool)
                    .accessibilityLabel(ProviderChoice.groupLabel)
                    .accessibilityValue(ProviderChoice.value(
                        selected: editor.draft.tool,
                        name: ProviderMark.displayName))
            } else {
                ProviderSwitch(tools: composerOffered, installed: board.installed,
                               selected: composerShown,
                               interactive: true,
                               showsNobody: true,
                               pick: { picked in
                                   guard let write = ProviderChoice.write(
                                       picked: picked, tool: editor.draft.tool,
                                       model: editor.draft.model,
                                       localModels: board.localModels) else { return }
                                   editor.draft.tool = write.tool
                                   editor.draft.model = write.model
                                   if ProviderChoice.isLocalModel(write.model) {
                                       countLocal(write.model)
                                   }
                               })
            }
        }
        .frame(minHeight: Look.Size.row)
    }

    /// Counted anonymously when a person picks a local or routed model;
    /// opening a draft that already names one counts nothing.
    private func countLocal(_ picked: String) {
        if board.isRouter(picked) {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "card", "backend": "router"])
        } else if ProviderChoice.isLocalModel(picked) || board.isLocal(picked) {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "card", "backend": "ollama"])
        }
    }

    private var modelChoice: Binding<String> {
        Binding(get: { editor.draft.model }, set: { picked in
            if picked != editor.draft.model { countLocal(picked) }
            editor.draft.model = picked
        })
    }

    /// Which local model runs a card on Local — the models Ollama listed on
    /// this Mac, with no Default (a local card always names one) — and the
    /// daemon's caveat under it.
    @ViewBuilder
    private var localModelRow: some View {
        let listed = board.localModels
        let model = editor.draft.model
        LookChoiceRow("Local model", value: modelChoice,
                      choices: (listed.contains(model) || model.isEmpty
                                ? listed : [model] + listed)
                        .map { (id: $0, title: Board.modelLabel($0)) })
        if !board.localNote.isEmpty { fine(board.localNote) }
    }

    /// Absent, not empty, when there is nothing to choose from: an older
    /// daemon sends no catalogue, no assistant is chosen yet, or the
    /// assistant has no models Dark Army ships. Under Local the model is
    /// chosen right under the assistant (`localModelRow`).
    @ViewBuilder
    private var modelRow: some View {
        if composerShown != ProviderChoice.local, !shownModelOptions.isEmpty {
            LookChoiceRow("Model", value: modelChoice,
                          choices: [(id: "", title: "Default")]
                            + shownModelOptions.map { (id: $0, title: Board.modelLabel($0)) })
            fine("An alias like \"opus\" always means the newest of that family; a full "
                 + "name pins one exactly. Default lets the assistant decide.")
            // The one honest warning, in the daemon's words: free and
            // private, but much weaker and slower. A caveat, not an error.
            if board.isLocal(editor.draft.model), !board.localNote.isEmpty {
                fine(board.localNote)
            }
            if board.isRouter(editor.draft.model), !board.routerNote.isEmpty {
                fine(board.routerNote)
            }
        }
    }

    private var effortLevels: [String] {
        Board.effortOptions(efforts: board.efforts, tool: editor.draft.tool,
                            model: editor.draft.model)
    }

    /// Only the levels the chosen assistant **and model** accept are offered,
    /// so the choice cannot name one the store would refuse.
    @ViewBuilder
    private var effortRow: some View {
        if !effortLevels.isEmpty {
            LookChoiceRow("Effort", value: $editor.draft.effort,
                          choices: [(id: "", title: "Default")]
                            + effortLevels.map { (id: $0, title: $0) })
            fine("How hard the model thinks: lower is quicker and cheaper, higher is slower "
                 + "and more thorough. Default lets the assistant decide.")
        }
    }

    /// A number outside 0 to 100 is said under the box the moment it is
    /// typed, in the store's own words, rather than found out at Save.
    @ViewBuilder
    private var priorityRow: some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            LookField("How soon, 0 to 100", text: $editor.draft.priority,
                      problem: PriorityInput.problem(editor.draft.priority) ?? "")
                .frame(maxWidth: 170)
            Text(HowSoonRule.words(editor.draft.priority))
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
        }
        fine("Empty means no opinion, and sorts with the zeroes at the bottom of the column. "
             + "The number decides the order; dragging only rearranges cards that share one.")
    }

    private var areaRow: some View {
        LookChoiceRow("Area", value: Areas.all.first { $0.slug == editor.draft.area }?.name
                      ?? "None") {
            LookChoiceList(label: "Area", value: $editor.draft.area,
                           choices: [(id: "", title: "None")]
                            + Areas.all.map { (id: $0.slug, title: AreaGrid.label($0)) })
        }
    }

    // MARK: - The words

    /// The composer's second phase, in the order Prepare fills it: what the
    /// card says, what it waits on, then the objective and the faces.
    @ViewBuilder
    private var composerPhaseTwo: some View {
        if let words = ComposerPhase.caption(for: revealReason) {
            Text(words)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        LookField("Title", text: $editor.draft.title, hint: "One line naming the work.",
                  many: true, dictates: dictates)
        // Above the instructions: this is the half of the card that gets
        // shown on the board, to whoever walks past. Neither box takes keys
        // while it holds a preview: saving that would replace the whole of
        // somebody's words with their opening.
        LookField("In plain words", text: $editor.draft.summary,
                  hint: editor.draft.summaryTruncated ? "Fetching the whole text\u{2026}"
                    : "What this is for, so somebody who will never read the instructions "
                    + "can tell what the board is saying.",
                  dictates: dictates, tall: 72)
            .disabled(editor.draft.summaryTruncated)
        instructionsField
        dependencyPicker
        // The objective, typed before the card exists. A saved card edits
        // these in `OutcomeEditor` under the revision guard. Prepare fills
        // an *empty* box and never a typed one.
        LookField("Who benefits", text: $editor.draft.outcome.beneficiary,
                  hint: "Who this work is for. A box you have filled keeps your words.",
                  many: true)
        LookField("Intended benefit", text: $editor.draft.outcome.intendedBenefit,
                  hint: "What good it should do for them, in a sentence or three.",
                  many: true)
        LookField("Success criterion", text: $editor.draft.outcome.successCriterion,
                  hint: "One observable sentence a person could check. The plan answers it, "
                    + "the checker reports against it, and only you accept the outcome.",
                  many: true)
        composerSpecialists
        specialistObservation
    }

    private var instructionsField: some View {
        LookField("Instructions", text: $editor.draft.prompt,
                  hint: editor.draft.promptTruncated
                    ? "Loading the full text — Save is held until it arrives."
                    : "Handed to the assistant exactly as written here.",
                  mono: true, dictates: dictates, tall: 180)
            .disabled(editor.draft.promptTruncated)
    }

    /// The draft's row: the daemon's tools with Local beside Claude, and the
    /// tile the draft's (tool, model) pair shows as chosen.
    private var composerOffered: [String] {
        ProviderChoice.offered(tools: board.tools, localModels: board.localModels,
                               model: editor.draft.model)
    }

    private var composerShown: String {
        ProviderChoice.shown(tool: editor.draft.tool, model: editor.draft.model)
    }

    /// The draft's model choices with the local ones left to Local's own row.
    private var shownModelOptions: [String] {
        ProviderChoice.models(shown: composerShown,
                              options: Board.modelOptions(models: board.models,
                                                          tool: editor.draft.tool))
    }

    /// Only once the draft names a project (the choices are that project's
    /// unfinished cards). Prepare fills it only while empty; Create sends it.
    @ViewBuilder private var dependencyPicker: some View {
        if !editor.draft.root.isEmpty {
            VStack(alignment: .leading, spacing: 5) {
                LookFormLabel("Waits on")
                DependencyEditor(selected: $editor.draft.blockedBy,
                                 root: editor.draft.root, cards: board.cards,
                                 emptyNote: "Waits on nothing.")
            }
        }
    }

    /// Nothing at all is drawn while no stage parses — the grid's own rule —
    /// so an unprepared composer never shows a lone caption over nothing.
    @ViewBuilder
    private var composerSpecialists: some View {
        if !Specialists.parse(editor.draft.workflow).isEmpty {
            VStack(alignment: .leading, spacing: 5) {
                LookFormLabel("Expected specialists")
                SpecialistGrid(stages: Specialists.parse(editor.draft.workflow))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var specialistObservation: some View {
        fine("Observed specialists appear only after the card starts.")
    }

    /// Prepare under the idea it reads, why it waits, and the way past it.
    @ViewBuilder
    private var prepareRow: some View {
        if preparing {
            LookCard {
                HStack(spacing: 6) {
                    Text("Dark Army is writing the card")
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                    LookCaret()
                    Spacer(minLength: 8)
                    LookVerbButton(verb: LookVerb(id: "stop", title: "Stop", role: .plain,
                                                  key: "\u{21E7}\u{2318}\u{21A9}") {
                        forgetPrepare()
                    })
                    .keyboardShortcut(.return, modifiers: [.command, .shift])
                }
            }
        } else {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 8) {
                    LookVerbButton(verb: LookVerb(
                        id: "prepare", title: "Prepare the card", symbol: "sparkles",
                        role: .outlined,
                        key: phaseTwoVisible ? nil : "\u{21E7}\u{2318}\u{21A9}") { prepare() })
                        .disabled(!canPrepare || state.composerSaving)
                        .keyboardShortcut(phaseTwoVisible ? nil
                            : KeyboardShortcut(.return, modifiers: [.command, .shift]))
                    if !phaseTwoVisible {
                        LookVerbButton(verb: LookVerb(
                            id: "myself", title: "Fill it in myself", role: .quiet,
                            spoken: ComposerPhase.fillMyselfLabel) {
                            revealReason = .manual
                            state.revealPhaseTwo()
                        })
                    }
                }
                if let missing = PrepareGate.missing(
                    summaryEmpty: prepareInputEmpty,
                    toolEmpty: editor.draft.tool.isEmpty,
                    rootEmpty: editor.draft.root.isEmpty) {
                    fine(missing)
                }
                if !prepareNote.isEmpty {
                    Text(prepareNote)
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                }
            }
        }
    }

    /// Lets go of the answer still out: it is dropped when it comes, and the
    /// boxes stay as they are.
    private func forgetPrepare() {
        preparePress += 1
        endPreparing()
    }

    /// The same keys were Stop a moment ago, so for that moment they do not
    /// add the card; its button always does.
    private func endPreparing() {
        guard preparing else { return }
        preparing = false
        planKeysRest += 1
        let rest = planKeysRest
        planKeysOff = true
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(1))
            if planKeysRest == rest { planKeysOff = false }
        }
    }

    /// There has to be something to prepare *from* — either box will do —
    /// and somewhere to prepare it for.
    private var canPrepare: Bool {
        !prepareInputEmpty
            && !editor.draft.tool.isEmpty
            && !editor.draft.root.isEmpty
    }

    private var prepareInputEmpty: Bool {
        editor.draft.idea
            .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        && editor.draft.summary
            .trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    private var composerAttachments: some View {
        VStack(alignment: .leading, spacing: 5) {
            ForEach(editor.stagedAttachments, id: \.self) { rel in
                HStack(spacing: 8) {
                    Image(systemName: "paperclip")
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                    Text(CardAttachments.display(rel))
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    BoardLineClose(words: "Remove \(CardAttachments.display(rel))") {
                        state.unstageAttachment(rel)
                    }
                    .disabled(state.composerSaving)
                }
                .lookFont(.detail)
            }
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                LookVerbButton(verb: LookVerb(id: "attach", title: "Attach\u{2026}",
                                              symbol: "paperclip", role: .plain) {
                    pickAttachments()
                })
                .disabled(state.composerSaving)
                fine("Or drop files anywhere here. Dark Army keeps its own copies.")
            }
            if !attachNote.isEmpty {
                Text(attachNote)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func attach(urls: [URL]) {
        guard !state.composerSaving else { return }
        attachNote = ""
        let id = state.stagingId
        guard !id.isEmpty else { return }
        state.beginStaging(for: id)
        Task { @MainActor in
            defer { state.endStaging(for: id) }
            let (staged, refused) = await CardAttachments.stage(urls: urls,
                                                                into: id)
            // Still the composer *this* drop opened: every composer shares
            // `newCard`, so a close/reopen (or a second New card) while this
            // was in flight must not list the previous composer's paths.
            //
            // On mismatch do not discard the folder. A successful create
            // keeps it then clears stagingId, so a late discard would
            // delete copies already listed on the new card (drop-then-save,
            // or a second Attach still copying). Close-without-save already
            // discarded the folder; leftover files this call wrote after
            // that are what keepIfOwned removes, one path at a time.
            let owned = state.editing == BoardState.newCard
                && state.stagingId == id
            let accepted = CardAttachments.keepIfOwned(staged, owned: owned)
            for rel in accepted where !editor.stagedAttachments.contains(rel) {
                editor.stagedAttachments.append(rel)
            }
            if owned, !refused.isEmpty {
                attachNote = refused.joined(separator: "\n")
            }
        }
    }

    private func pickAttachments() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.allowedContentTypes = CardAttachments.contentTypes
        guard panel.runModal() == .OK else { return }
        attach(urls: panel.urls)
    }

    private func prepare() {
        guard !preparing, canPrepare, !state.composerSaving else { return }
        PanelUsage.shared.composerPrepared()
        preparing = true
        prepareNote = ""
        suggestedRoot = ""
        revertRoot = ""
        let draft = editor.draft
        let generation = state.prepareGeneration
        preparePress += 1
        let press = preparePress
        Task { @MainActor in
            // A drop that has not finished writing must not be omitted
            // from the list Prepare sends — join, then snapshot.
            await state.waitForStaging()
            // Stopped, or another press since: its answer is nobody's.
            guard preparePress == press else { return }
            guard state.editing == BoardState.newCard,
                  state.prepareGeneration == generation else {
                endPreparing()
                return
            }
            let attached = editor.stagedAttachments.joined(separator: "\n")
            let idea = draft.idea.trimmingCharacters(
                in: .whitespacesAndNewlines)
            let typedSummary = draft.summary.trimmingCharacters(
                in: .whitespacesAndNewlines)
            // The older-daemon degrade: a daemon that does not know `idea`
            // reads the description, so send the idea under that name too
            // when nothing was typed there. A newer daemon prefers `idea`
            // and ignores the duplicate.
            let result = await client.prepareCard(
                title: draft.title,
                summary: typedSummary.isEmpty ? idea : draft.summary,
                tool: draft.tool, project: draft.project, root: draft.root,
                attachments: attached,
                idea: idea)
            guard preparePress == press else { return }
            endPreparing()
            // Still the composer *this* press opened: every composer shares
            // `newCard`, so a close/reopen (or a second New card) while this
            // was in flight must not drop generated text into the next draft.
            guard state.editing == BoardState.newCard,
                  state.prepareGeneration == generation else { return }
            revealReason = result.ok ? .prepared : .manual
            state.revealPhaseTwo()
            if result.ok {
                editor.draft.prompt = result.prompt
                editor.draft.writtenFrom = idea
                editor.draft.workflow = result.workflow
                // Non-empty only. An older daemon answers without these two,
                // which arrives here as empty, and blanking a typed title on
                // the strength of a key that was never sent is the one way
                // this could lose somebody's words.
                if !result.title.isEmpty { editor.draft.title = result.title }
                if !result.summary.isEmpty {
                    editor.draft.summary = result.summary
                }
                // The objective is a suggestion, not a rewrite: each line
                // lands only in an *empty* box. Title and summary are
                // overwritten because in idea mode they are what the helper
                // was asked to write; these three are the person's own
                // whenever they were typed; a box holding only whitespace
                // counts as empty.
                if !result.beneficiary.isEmpty,
                   editor.draft.outcome.beneficiary.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    editor.draft.outcome.beneficiary = result.beneficiary
                }
                if !result.intendedBenefit.isEmpty,
                   editor.draft.outcome.intendedBenefit.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    editor.draft.outcome.intendedBenefit = result.intendedBenefit
                }
                if !result.successCriterion.isEmpty,
                   editor.draft.outcome.successCriterion.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    editor.draft.outcome.successCriterion = result.successCriterion
                }
                // Dark Army's pick wins unless the person says otherwise: apply
                // it through the picker's own path and remember the project
                // the picker held as the one way back. `selectProject`, not
                // the binding — its setter clears both slots. With `decide`
                // nil (same project, unlisted, no opinion) neither slot is
                // written and the picker keeps the person's choice.
                if let offered = AreaSuggestion.decide(offer: result.suggestedArea, current: editor.draft.area) {
                    editor.draft.area = offered
                }
                let boxBeforePrepare = editor.draft.blockedBy
                // The waits-on box, `AreaSuggestion`'s rule: only an empty
                // box, only ids this project still lists. Before the project
                // move below, which clears the box with the rest of the
                // old project's choices.
                if let offered = DependencySuggestion.decide(
                    offer: result.suggestedDependencies,
                    current: editor.draft.blockedBy,
                    listed: DependencyEditor.listedIds(
                        root: editor.draft.root, in: board.cards)) {
                    editor.draft.blockedBy = offered
                }
                if DependencySuggestion.allowsProjectMove(boxBeforePrepare: boxBeforePrepare),
                   let d = ProjectSuggestion.decide(
                    root: result.suggestedRoot, current: editor.draft.root,
                    projects: board.projects) {
                    selectProject(d.apply.root)
                    suggestedRoot = d.apply.root
                    revertRoot = d.revertTo?.root ?? ""
                }
            } else {
                prepareNote = result.detail
            }
        }
    }

    // MARK: - The way out

    private var footer: some View {
        VStack(alignment: .leading, spacing: 8) {
            // A scout has no plan to make, so neither the tick nor Add and
            // plan it — Start is its Prep verb. A draft tick rather than an
            // immediate write: the card does not exist yet, so it rides the
            // create.
            if board.dispatchEnabled, editor.draft.kind != "scout" {
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Toggle("Start when planned", isOn: $editor.draft.startWhenPlanned)
                        .toggleStyle(.checkbox)
                        .lookFont(.detail)
                        .foregroundStyle(Look.text)
                        .fixedSize()
                        .clickable()
                    if let rules = feed.rules(for: editor.draft.root) {
                        HardRulesLine(rules: rules) {
                            requestHardRules(root: editor.draft.root, via: "composer")
                        }
                    }
                }
            }
            HStack(spacing: 10) {
                // The refusal is the banner under the heading; this is a local
                // statement about *this* press.
                Text(saveHoldReason ?? (phaseTwoVisible
                    ? "Every field is yours to correct. Nothing is added until you press Add."
                    : "Save keeps the idea as it is. Prepare fills in the title, the summary and "
                        + "the instructions first; you correct them before anything is added."))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                HStack(spacing: 10) {
                    // What was typed is kept as a draft (`closeEditor`).
                    LookVerbButton(verb: LookVerb(id: "close", title: "Close", role: .plain,
                                                  key: "esc") { state.closeEditor() })
                        .keyboardShortcut(.cancelAction)
                        .disabled(state.composerSaving)
                    // The composer's second exit: the same create, with the
                    // daemon's planning on the end of it. Absent rather than inert
                    // when Dark Army may not start sessions. One click and no
                    // question: the session it opens is an interview.
                    if phaseTwoVisible, board.dispatchEnabled, editor.draft.kind != "scout" {
                        LookVerbButton(verb: LookVerb(id: "plan", title: "Add and plan it",
                                                      role: .outlined,
                                                      key: "\u{21E7}\u{2318}\u{21A9}") {
                            saveAndRefine()
                        })
                        .keyboardShortcut(planKeysOff ? nil
                            : KeyboardShortcut(.return, modifiers: [.command, .shift]))
                        .disabled(saveHeld)
                    }
                    LookVerbButton(verb: LookVerb(id: "add",
                                                  title: phaseTwoVisible ? "Add to Prep"
                                                    : "Save to Prep",
                                                  role: .main, key: "\u{2318}\u{21A9}") {
                        saveComposer()
                    })
                    .keyboardShortcut(.return, modifiers: .command)
                    .disabled(saveHeld)
                }
                // No button wraps; the words beside them do.
                .fixedSize()
            }
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 12)
    }

    /// Held while the prompt on screen is still only the preview, while
    /// Prepare is in flight, while a dropped file is still copying, or
    /// while a composer create is on the wire. `preparing` is its own
    /// term on `BoardState.saveHeld`, because a finished prepare must
    /// not unhold a truncated prompt.
    private var saveHeld: Bool {
        state.saveHeld(preparing: preparing)
    }

    /// The same computation, in words for the person looking at the held
    /// button. `nil` when nothing holds it.
    private var saveHoldReason: String? { state.saveHoldReason(preparing: preparing) }

    /// Prepare's pick, already applied, with one way back: plain faint text
    /// and a single button naming the project the picker held, not orange,
    /// because nothing has gone wrong. Both projects are re-resolved against
    /// the snapshot at draw time, so a window closed between the press and
    /// now draws no button rather than a bad one.
    @ViewBuilder
    private func suggestionRow() -> some View {
        if let picked = board.projects.first(where: { $0.root == suggestedRoot }),
           let previous = board.projects.first(where: { $0.root == revertRoot }) {
            VStack(alignment: .leading, spacing: 4) {
                fine("Dark Army picked \(picked.name.isEmpty ? picked.root : picked.name)")
                LookVerbButton(verb: LookVerb(
                    id: "revert",
                    title: "Use \(previous.name.isEmpty ? previous.root : previous.name) instead",
                    role: .quiet) {
                    // Through the binding, so `draft.project` and `draft.root`
                    // stay in step exactly as the picker keeps them — and its
                    // setter clears both slots, which takes the line down.
                    projectBinding.wrappedValue = previous.root
                }, size: .small)
            }
        }
    }

    /// The picker chooses a *root*, and the name rides along with it: the two
    /// have to agree, and a project typed by hand is exactly the thing that gets
    /// refused at dispatch.
    private var projectBinding: Binding<String> {
        Binding(
            get: { editor.draft.root },
            set: { root in
                selectProject(root)
                // Choosing for yourself answers the question too.
                suggestedRoot = ""
                revertRoot = ""
            })
    }

    /// The write half of `projectBinding`, on its own so Prepare can apply
    /// its pick without going through the setter that clears the slots:
    /// `draft.root` plus the `draft.project` lookup, nothing else.
    private func selectProject(_ root: String) {
        // The composer's faces were computed against the project the picker
        // held when Prepare ran, so a move makes them another project's staff
        // — the Mac drops them at the write anyway, and faces that will not
        // survive the save must not sit on screen looking like a promise.
        // Composer only: a saved card's box is typed by a person and the
        // daemon refuses it in words, which is a correction, not a loss.
        if !editor.draft.root.isEmpty, root != editor.draft.root {
            editor.draft.workflow = ""
            editor.draft.blockedBy = ""
        }
        editor.draft.root = root
        editor.draft.project = board.projects
            .first(where: { $0.root == root })?.name ?? ""
    }

    /// Composer create keeps the sheet open until the daemon answers.
    /// `keepStagedAttachments` used to run *before* `boardCreate`, so a
    /// refusal had already closed the form and skipped discard — copies
    /// sat unreferenced, and the sentence landed on `__new__` which no
    /// card draws. Join in-flight copies first so the list we send is
    /// the list on screen.
    /// `refine` rides the create as the envelope flag; the refusal, if any,
    /// arrives on the new card's `dispatch_error` in the next frame.
    private func saveAndRefine() {
        state.disarm()
        saveComposer(refine: true)
    }

    private func saveComposer(refine: Bool = false) {
        guard !state.composerSaving else { return }
        // Every word is on disk before the request leaves; the answer takes
        // the row away.
        state.autosaveDraftIfNeeded()
        state.composerSaving = true
        state.refusals[BoardState.newCard] = ""
        let draft = editor.draft
        let words = draft.sent
        let generation = state.prepareGeneration
        let id = state.stagingId
        Task { @MainActor in
            await state.waitForStaging()
            guard state.editing == BoardState.newCard,
                  state.prepareGeneration == generation,
                  state.stagingId == id else {
                state.composerSaving = false
                return
            }
            let attached = editor.stagedAttachments.joined(separator: "\n")
            // Always Prep — a newly written card is an idea, not a plan.
            // In progress is a dispatch, and a dispatch is a gesture
            // somebody makes on the board, not a dropdown in a form —
            // see `BoardView.drop(_:into:)`.
            let result = await client.boardCreate(
                title: words.title, summary: draft.summary,
                prompt: words.prompt, project: draft.project,
                root: draft.root, tool: draft.tool,
                column: BoardColumn.prep.rawValue,
                workflow: draft.workflow,
                attachments: attached,
                model: draft.model,
                effort: draft.effort,
                createToken: id,
                refine: refine,
                beneficiary: draft.outcome.beneficiary,
                intendedBenefit: draft.outcome.intendedBenefit,
                successCriterion: draft.outcome.successCriterion,
                priority: draft.priority,
                area: draft.area,
                kind: draft.kind,
                blockedBy: draft.blockedBy,
                startWhenPlanned: draft.startWhenPlanned)
            let stillComposer = state.editing == BoardState.newCard
                && state.prepareGeneration == generation
            // Success keeps the folder even if the sheet moved: the
            // card owns it. Leaving composerSaving true, or discarding
            // after a keep-skip, is the worse pair of failures.
            state.finishComposerCreate(ok: result.ok, detail: result.detail,
                                       stillComposer: stillComposer)
            await client.refresh()
        }
    }
}

// MARK: - The fold row

/// The card window's one section-title style (UI audit B1): prose, sentence
/// case, at the body role. The words are the shared rule's (`CardSections`,
/// whose labels stay caps for the phone's section headers); only the part
/// before a ` · ` is re-cased here, so a count, a word or a path after it is
/// drawn as the card wrote it.
struct CardSectionTitle: View {
    let text: String
    var tint: Color = Theme.phosphor

    init(_ text: String, tint: Color = Theme.phosphor) {
        self.text = text
        self.tint = tint
    }

    static func sentence(_ text: String) -> String {
        let parts = text.components(separatedBy: " · ")
        guard let head = parts.first, !head.isEmpty else { return text }
        let lowered = head.lowercased()
        let cased = lowered.prefix(1).uppercased() + lowered.dropFirst()
        return ([cased] + parts.dropFirst()).joined(separator: " · ")
    }

    var body: some View {
        Text(Self.sentence(text))
            .font(Theme.Text.body.prose(.semibold))
            .foregroundStyle(tint)
    }
}

// MARK: - Finding the documents a card points at

/// Pulling file paths out of prose, and reading them back safely.
///
/// Separate from the view because the interesting part is not the drawing: it is
/// **which strings count as a path and which files may be read**. A card's
/// instructions can have been written by an agent through the channel, so the
/// text here is untrusted, and a naive "open whatever looks like a path" would
/// be a window that reads any file on the machine on somebody else's say-so.
///
/// Two rules do the work. A candidate must contain a separator and end in a
/// short extension — that is what a document reference looks like and it turns
/// away ordinary prose. And the resolved file must lie **inside the card's own
/// project root**, standardized first, so neither an absolute path nor a walk of
/// `../` escapes it. A card with no root offers no documents at all, which is
/// the right answer: there is nothing to be inside of.
enum BoardDocuments {
    /// The cap exists because this is drawn in a fixed-height reader inside a
    /// sheet. A plan is a few dozen kilobytes; anything past this is not a
    /// document somebody meant to point at.
    static let maxBytes = 512 * 1024

    private static let pattern = try? NSRegularExpression(
        pattern: #"[A-Za-z0-9._~-]*(?:/[A-Za-z0-9._-]+)+\.[A-Za-z]{1,6}"#)

    /// Every distinct file the text names that really exists inside `root`, in
    /// the order they first appear — which is the order somebody wrote them, and
    /// therefore the order they meant them to be read.
    static func references(in text: String, root: String) -> [String] {
        guard !root.isEmpty, let pattern, !text.isEmpty else { return [] }
        let ns = text as NSString
        var out: [String] = []
        var seen = Set<String>()
        for match in pattern.matches(in: text, range: NSRange(location: 0,
                                                              length: ns.length)) {
            let raw = ns.substring(with: match.range)
            guard let resolved = resolve(raw, root: root), !seen.contains(resolved)
            else { continue }
            seen.insert(resolved)
            out.append(resolved)
            if out.count >= 8 { break }
        }
        return out
    }

    /// A candidate as an absolute path, or nil if it is not a readable file
    /// inside `root`. The containment test is on the standardized strings with a
    /// trailing separator, so `/tmp/bob-evil` is not inside `/tmp/bob`.
    static func resolve(_ candidate: String, root: String) -> String? {
        // Symlinks are resolved on **both** sides, and both halves matter.
        // `standardizedFileURL` is purely lexical — it removes `..` and `.` and
        // knows nothing about the file system — so a symlink written inside the
        // project root walks straight out of it while still passing a prefix
        // test. Resolving only the candidate would then break the honest case
        // instead: `/tmp` is itself a symlink to `/private/tmp` on macOS, so a
        // project under it would have every one of its own files judged
        // outside. Resolve both, compare the results.
        let base = URL(fileURLWithPath: root)
            .standardizedFileURL.resolvingSymlinksInPath()
        let raw = candidate.hasPrefix("/")
            ? URL(fileURLWithPath: candidate)
            : base.appendingPathComponent(candidate)
        let url = raw.standardizedFileURL.resolvingSymlinksInPath()
        let prefix = base.path.hasSuffix("/") ? base.path : base.path + "/"
        guard url.path.hasPrefix(prefix) else { return nil }
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: url.path,
                                             isDirectory: &isDirectory),
              !isDirectory.boolValue else { return nil }
        return url.path
    }

    /// Whether to draw this as a document or as its own bytes. Extension only,
    /// and only the two Markdown ones: source drawn as Markdown is mangled
    /// (`# comment` becomes a headline), so the test has to be one that never
    /// says yes by accident — sniffing the content for `#` would.
    static func isMarkdown(_ path: String) -> Bool {
        let ext = (path as NSString).pathExtension.lowercased()
        return ext == "md" || ext == "markdown"
    }

    /// The file's text, or nil. Never throws into a view: an unreadable file is
    /// a line saying so, not a blank pane.
    static func read(_ path: String) -> String? {
        guard let size = try? FileManager.default
            .attributesOfItem(atPath: path)[.size] as? Int else { return nil }
        // The cap is applied **before** the read, not after. This ran
        // `String(contentsOfFile:)` on the whole file first and trimmed the
        // result, so `maxBytes` bounded what was displayed and nothing at all
        // about what was loaded — and this is called straight from a button on
        // the main actor, so a card naming a large text file (a log, a long
        // plan) froze the window for as long as it took to read and decode it.
        // The size is already in hand a line above; using it costs nothing.
        if size > maxBytes {
            guard let handle = FileHandle(forReadingAtPath: path) else { return nil }
            defer { try? handle.close() }
            guard let head = try? handle.read(upToCount: maxBytes),
                  // A prefix can cut a multi-byte character in half, which
                  // fails strict UTF-8 decoding — so drop trailing bytes until
                  // it decodes rather than reporting an unreadable file.
                  let text = Self.decode(head)
            else { return nil }
            return text + "\n\n… (truncated — open it in an editor for the rest)"
        }
        return try? String(contentsOfFile: path, encoding: .utf8)
    }

    /// UTF-8 from a byte range that may end mid-character. Backs off at most
    /// three bytes, which is the most a truncated scalar can leave dangling.
    private static func decode(_ data: Data) -> String? {
        for drop in 0...3 where data.count >= drop {
            if let text = String(data: data.dropLast(drop), encoding: .utf8) {
                return text
            }
        }
        return nil
    }

    /// What to call it on screen: relative to the project, since that is how the
    /// card wrote it and how anybody working in the repo says it.
    static func display(_ path: String, root: String) -> String {
        let prefix = root.hasSuffix("/") ? root : root + "/"
        return path.hasPrefix(prefix) ? String(path.dropFirst(prefix.count)) : path
    }
}

/// File-local copy of the grid `composerSpecialists` draws. Concurrent work
/// removed the shared type from `Specialists.swift`; this file still needs it.
private struct SpecialistGrid: View {
    let stages: [String]

    private var unique: [String] {
        var seen = Set<String>()
        return stages.filter { seen.insert($0.lowercased()).inserted }
    }

    var body: some View {
        if !unique.isEmpty {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 132), spacing: 8)],
                      alignment: .leading, spacing: 8) {
                ForEach(unique, id: \.self) { stage in
                    tile(stage)
                }
            }
        }
    }

    @ViewBuilder
    private func tile(_ stage: String) -> some View {
        let role = Specialists.role(for: stage)
        let face = Specialists.face(for: stage)
        HStack(alignment: .top, spacing: 6) {
            if face.isEmpty {
                StageMark(name: stage, active: false)
            } else {
                PixelMark(character: face, state: .sleep, size: 22)
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(stage)
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if let role {
                    Text(role)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(stage + (role.map { ", \($0)" } ?? ""))
    }
}
