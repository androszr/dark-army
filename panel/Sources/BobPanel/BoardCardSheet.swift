import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// The new-card form, in a window of its own. A saved card's window is
/// `CardWindowView`; the two share nothing but the draft's shape.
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

    @FocusState private var ideaFocused: Bool

    @FocusState private var titleFocused: Bool

    @FocusState private var summaryFocused: Bool

    @FocusState private var promptFocused: Bool

    private var board: Board { boardFeed.board }

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("New card")
                    .font(Theme.Text.title.prose(.semibold))
                    .foregroundStyle(Theme.text)
                Spacer(minLength: 8)
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 10)
            refusalBanner
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    fields
                }
                .padding(20)
                .frame(maxWidth: .infinity, alignment: .leading)
                .dropDestination(for: URL.self) { urls, _ in
                    guard !state.composerSaving else { return false }
                    attach(urls: urls)
                    return true
                }
            }
            GlassReader { on in if !on { Divider() } }
            footer
                .floatingGlassBar()
        }
        // The floor is the window's own `contentMinSize` (`CardWindow.swift`),
        // never a frame here: that floor is capped to the screen at a large
        // panel scale, and a view minimum inside a shorter window overflowed it.
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .preferredColorScheme(.dark)
        .onAppear {
            // New card opens with no first responder. Holding right Command
            // then hits MacWhisper's noActiveTextFieldFound and types nowhere.
            let s = feed.dictation
            DictationFocus.logGate(
                whisper: s.macwhisperInstalled,
                trusted: s.accessibilityTrusted,
                label: s.shortcutLabel)
            summaryFocused = true
            DispatchQueue.main.async {
                summaryFocused = true
                DictationFocus.promote(reason: "new-card")
            }
        }
    }

    /// The daemon's words for a refused create, outside the scroll so they
    /// are never scrolled away.
    @ViewBuilder
    private var refusalBanner: some View {
        if let note = state.refusals[BoardState.newCard], !note.isEmpty {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(Theme.attention)
                    .accessibilityHidden(true)
                Text(note)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 8)
            .background(Theme.attention.opacity(0.12))
        }
    }

    private var phaseTwoVisible: Bool { state.composerExpanded }

    private var fields: some View {
        VStack(alignment: .leading, spacing: 12) {
            // Composer-only, and first: the one box you can fill instead of
            // the four below it. Deliberately not on an existing card — this
            // is scratch for writing a card, not a field a card carries.
            field("Your idea",
                  "Type the whole thought here and press Prepare — Dark Army "
                  + "drafts the title, the plain words, the instructions "
                  + "and the specialists below, all still yours to "
                  + "correct. Or press fill in myself below.",
                  accessory: {
                if feed.dictation.available {
                    DictateButton(focus: { ideaFocused = true })
                }
            }) {
                TextEditor(text: $editor.draft.idea)
                    .focused($ideaFocused)
                    .font(.system(size: 12))
                    .frame(height: 72)
                    .scrollContentBackground(.hidden)
                    .padding(4)
                    .overlay(Rectangle()
                        .strokeBorder(Theme.control, lineWidth: 1))
            }
            // Directly under the box it reads, so the fields it writes sit
            // below the press. The phone's composer already does this; the
            // button used to live under Assistant / Project, which hid the
            // flow the idea field's own hint describes.
            VStack(alignment: .leading, spacing: 3) {
                prepareRow
                if !prepareNote.isEmpty {
                    Text(prepareNote)
                        .font(.system(size: 10))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !preparing,
                   let missing = PrepareGate.missing(
                        summaryEmpty: prepareInputEmpty,
                        toolEmpty: editor.draft.tool.isEmpty,
                        rootEmpty: editor.draft.root.isEmpty) {
                    Text(missing)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !phaseTwoVisible {
                    Button(ComposerPhase.fillMyselfLabel) {
                        revealReason = .manual
                        state.revealPhaseTwo()
                    }
                    .buttonStyle(.plain)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .clickable()
                }
            }
            composerAttachments
            // Composer only: a saved card draws this same block in its
            // lead (`identityLine`, search `field("Assistant"` there), so
            // the editor under MORE does not draw the row twice. Two call
            // sites on purpose, not one helper: two pins read them by
            // their opening line. Change both together.
            field("Assistant", "Who takes it when it starts.") {
                // The same mark row the card face draws, so the choice
                // looks identical in both places — plus the labelled route
                // back to unassigned, which lives here and only here: it
                // costs the model choice too, so it is a deliberate act
                // rather than something a stray click on a card can do.
                //
                // Never a menu: where the row cannot tell the truth — nothing
                // offered, or a card naming an assistant no longer offered —
                // an inert word chip says so and answers no press.
                if ProviderChoice.wordChipOnly(tools: composerOffered,
                                               selected: composerShown) {
                    Text(editor.draft.tool.isEmpty ? ProviderChoice.nobody
                                                  : editor.draft.tool)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .padding(.horizontal, 4)
                        .padding(.vertical, 2)
                        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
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
                                       if let write = ProviderChoice.write(
                                           picked: picked, tool: editor.draft.tool,
                                           model: editor.draft.model,
                                           localModels: board.localModels) {
                                           editor.draft.tool = write.tool
                                           editor.draft.model = write.model
                                           if ProviderChoice.isLocalModel(write.model) {
                                               PanelAnalytics.track("local_model_chosen",
                                                                    ["surface": "card",
                                                                     "backend": "ollama"])
                                           }
                                       }
                                   })
                }
            }
            if composerShown == ProviderChoice.local {
                localModelField(selection: Binding(
                    get: { editor.draft.model },
                    set: { picked in
                        if picked != editor.draft.model {
                            PanelAnalytics.track("local_model_chosen",
                                                 ["surface": "card",
                                                  "backend": "ollama"])
                        }
                        editor.draft.model = picked
                    }))
            }
            field("Kind", "Build writes code; Scout investigates and writes a report.") {
                kindControl
            }
            if phaseTwoVisible { composerPhaseTwo }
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
            if !editor.draft.effort.isEmpty,
               !Board.effortOptions(efforts: board.efforts,
                                    tool: editor.draft.tool,
                                    model: editor.draft.model)
                    .contains(editor.draft.effort) {
                editor.draft.effort = ""
            }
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
        }
    }

    /// The composer's second phase, in the order Prepare fills it: the
    /// project first (Prepare needs one), then what the card says, then
    /// the objective and the faces. Unchanged in substance from before the
    /// saved-card editor was regrouped; only lifted into a var of its own.
    @ViewBuilder
    private var composerPhaseTwo: some View {
        if let words = ComposerPhase.caption(for: revealReason) {
            Text(words)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
        projectField
        titleField
        summaryField
        modelField
        effortField
        areaPicker
        dependencyPicker
        priorityField
        instructionsField
        // The objective, typed before the card exists. Composer only:
        // a saved card edits these in `OutcomeEditor` under the
        // revision guard, and a second box here would be a second
        // writer. Prepare fills an *empty* box and never a typed one
        // — the one place a suggestion is not allowed to win.
        field("Who benefits",
              "Who this work is for. Dark Army suggests one on "
              + "Prepare; a box you have filled keeps your words.") {
            WrappingField("", text: $editor.draft.outcome.beneficiary, lines: 1...4)
                .font(Theme.Text.body.prose())
        }
        field("Intended benefit",
              "What good it should do for them, in a sentence or "
              + "three. Handed to the assistant under the instructions.") {
            WrappingField("", text: $editor.draft.outcome.intendedBenefit, lines: 2...8)
                .font(Theme.Text.body.prose())
        }
        field("Success criterion",
              "One observable sentence a person could check. The plan "
              + "answers it, the checker reports against it, and only "
              + "you accept the outcome.") {
            WrappingField("", text: $editor.draft.outcome.successCriterion, lines: 2...8)
                .font(Theme.Text.body.prose())
        }
        composerSpecialists
        specialistObservation
    }

    private var projectField: some View {
        field("Project", "Only folders Dark Army has an open window for.") {
            Picker("", selection: projectBinding) {
                // The dispatch guard refuses any other root, so offering
                // one here would be a card that cannot be started and
                // does not say why until it is dropped into In progress.
                Text("—").tag("")
                ForEach(board.projects) { project in
                    Text(project.name).tag(project.root)
                }
            }
            .clickable()
            .labelsHidden()
            .font(.system(size: 12))
            // Gated on the revert slot, not on `offer`: while the
            // line is up `suggestedRoot` *is* the picker's root, so
            // the offer guard would read the live state as nothing.
            if !revertRoot.isEmpty { suggestionRow() }
        }
    }

    private var titleField: some View {
        field("Title", "One line naming the work.", accessory: {
            if feed.dictation.available {
                DictateButton(focus: { titleFocused = true })
            }
        }) {
            TextField("", text: $editor.draft.title, axis: .vertical)
                .wrappingBox(lines: 1...3)
                .font(.system(size: 13))
                .focused($titleFocused)
        }
    }

    /// Deliberately above the instructions, and deliberately the wider
    /// box of the two on first read: this is the half of the card that
    /// gets shown in the column, on the board, to whoever walks past.
    private var summaryField: some View {
        field("In plain words",
              "What this is for, so somebody who will never read the "
              + "instructions can tell what the board is saying."
              + (feed.dictation.available
                 ? " Hold, speak, release — the words land in this box." : ""),
              accessory: {
            if feed.dictation.available {
                DictateButton(focus: { summaryFocused = true })
            }
        }) {
            TextEditor(text: $editor.draft.summary)
                // Not editable while this is a preview. The board's live
                // payload carries only the first part of a long description,
                // and typing into that and saving would replace the whole of
                // somebody's paragraph with its opening — no warning, no
                // undo. Disabled rather than hidden, so the text that *is*
                // here can still be read while the rest arrives.
                .disabled(editor.draft.summaryTruncated)
                .opacity(editor.draft.summaryTruncated ? 0.55 : 1)
                .focused($summaryFocused)
                .font(.system(size: 12))
                .frame(height: 56)
                .scrollContentBackground(.hidden)
                .padding(4)
                .overlay(Rectangle()
                    .strokeBorder(Theme.hair, lineWidth: 1))
        }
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

    /// Which local model runs a card on Local — the models Ollama listed on
    /// this Mac, with no Default (a local card always names one) — and the
    /// daemon's caveat under it.
    @ViewBuilder
    private func localModelField(selection: Binding<String>) -> some View {
        let listed = board.localModels
        let choices = listed.contains(selection.wrappedValue)
            || selection.wrappedValue.isEmpty
            ? listed : [selection.wrappedValue] + listed
        field("Local model", "Which model Ollama runs on this Mac.") {
            Picker("", selection: selection) {
                ForEach(choices, id: \.self) { model in
                    Text(Board.modelLabel(model)).tag(model)
                }
            }
            .clickable()
            .labelsHidden()
            .font(.system(size: 12))
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        if !board.localNote.isEmpty {
            Text(board.localNote)
                .font(Theme.Text.micro.prose())
                .foregroundStyle(Theme.subtle)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// A **full-width row of its own**, directly under the assistant it
    /// belongs to, rather than a third column beside it. A pinned model
    /// id is long (`claude-sonnet-5[1m]`), and a third of the sheet's
    /// width truncated exactly the part that distinguishes one entry
    /// from the next — which is the whole choice.
    ///
    /// Absent, not empty, when there is nothing to choose from: an
    /// older daemon sends no catalogue, no assistant is chosen yet, or
    /// the assistant has no models Dark Army ships. A picker whose only row
    /// is "Default" is a promise with nothing behind it.
    @ViewBuilder
    private var modelField: some View {
        // Under Local the model is chosen right under the assistant row
        // (`localModelField`); here the list holds every other model.
        if composerShown != ProviderChoice.local,
           !shownModelOptions.isEmpty {
            field("Model",
                  "Which model the assistant runs on. An alias like "
                  + "\"opus\" always means the newest of that family; a "
                  + "full name pins one exactly. Default lets the "
                  + "assistant decide.") {
                Picker("", selection: $editor.draft.model) {
                    Text("Default").tag("")
                    ForEach(shownModelOptions, id: \.self) { model in
                        Text(Board.modelLabel(model)).tag(model)
                    }
                }
                .clickable()
                .labelsHidden()
                .font(.system(size: 12))
                .frame(maxWidth: .infinity, alignment: .leading)
                // Counted anonymously when a person picks a local choice;
                // opening a card that already names one (the draft equals
                // what the window was opened with) counts nothing.
                .onChange(of: editor.draft.model) { _, picked in
                    if board.isLocal(picked) {
                        PanelAnalytics.track("local_model_chosen",
                                             ["surface": "card",
                                              "backend": "ollama"])
                    }
                    if board.isRouter(picked) {
                        PanelAnalytics.track("local_model_chosen",
                                             ["surface": "card",
                                              "backend": "router"])
                    }
                }
            }
            // The one honest warning, in the daemon's words, under a picker
            // holding a local choice: free and private, but much weaker and
            // slower. Amber-free on purpose — a caveat, not an error.
            if board.isLocal(editor.draft.model), !board.localNote.isEmpty {
                Text(board.localNote)
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if board.isRouter(editor.draft.model), !board.routerNote.isEmpty {
                Text(board.routerNote)
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// The reasoning effort, directly under the model it depends on. Absent,
    /// not empty, on the same terms as `modelField`: an older daemon sends no
    /// catalogue, no assistant is chosen, or the assistant has no levels. Only
    /// the levels the chosen assistant **and model** accept are offered, so
    /// the choice cannot name one the store would refuse.
    @ViewBuilder
    private var effortField: some View {
        let levels = Board.effortOptions(efforts: board.efforts,
                                         tool: editor.draft.tool,
                                         model: editor.draft.model)
        if !levels.isEmpty {
            field("Effort",
                  "How hard the model thinks on each answer: lower is "
                  + "quicker and cheaper, higher is slower and more "
                  + "thorough. Default lets the assistant decide.") {
                Picker("", selection: $editor.draft.effort) {
                    Text("Default").tag("")
                    ForEach(levels, id: \.self) { level in
                        Text(level).tag(level)
                    }
                }
                .clickable()
                .labelsHidden()
                .font(.system(size: 12))
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// The importance number. **Absent, never inert**, against a
    /// daemon that does not know the column: it would drop the field
    /// and then 400 an update whose only named field was dropped.
    ///
    /// A plain number box rather than a stepper or bands: the scale is
    /// the helper's, a person correcting a 60 to a 75 is typing two
    /// characters, bands would quantise the helper's own answers, and
    /// a stepper needs thirty presses. A number outside 0–100 is said
    /// beside the box the moment it is typed, in the store's own words,
    /// rather than found out at Save.
    /// Drawn on the composer too: there it rides `boardCreate`'s
    /// named `priority` argument (sent only when typed), on the
    /// editor it rides `board_update`'s field dict.
    private var priorityField: some View {
        field("Priority",
              "How important this work is, 0–100. Dark Army suggests one "
              + "when the card is written; empty means no opinion, "
              + "and sorts with the zeroes at the bottom of the "
              + "column. The number decides the order, so dragging "
              + "only rearranges cards that share one.") {
            HStack(spacing: 8) {
                TextField("0–100", text: $editor.draft.priority)
                    .textFieldStyle(.roundedBorder)
                    .font(Theme.mono(12))
                    .frame(width: 90, alignment: .leading)
                if let problem = PriorityInput.problem(editor.draft.priority) {
                    Text(problem)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.amber)
                        .accessibilityLabel("Priority problem: " + problem)
                }
            }
        }
    }

    private var instructionsField: some View {
        field("Instructions",
              editor.draft.promptTruncated
              ? "Loading the full text — Save is held until it arrives."
              : "Handed to the assistant verbatim, as one argument. No "
              + "shell sees it.",
              accessory: {
            if feed.dictation.available {
                DictateButton(focus: { promptFocused = true })
            }
        }) {
            TextEditor(text: $editor.draft.prompt)
                // Not editable while this is a preview. The board's live
                // payload carries only the first part of a long prompt, and
                // typing into that and saving would replace the whole of
                // somebody's instructions with its opening — no warning, no
                // undo. Disabled rather than hidden, so the text that *is*
                // here can still be read while the rest arrives.
                .disabled(editor.draft.promptTruncated)
                .opacity(editor.draft.promptTruncated ? 0.55 : 1)
                .focused($promptFocused)
                .font(.system(size: 12, design: .monospaced))
                .frame(minHeight: 150)
                .scrollContentBackground(.hidden)
                .padding(4)
                .overlay(Rectangle()
                    .strokeBorder(Theme.hair, lineWidth: 1))
        }
    }

    /// Area is card metadata and stays editable independently of the stages.
    @ViewBuilder private var areaPicker: some View {
        Text("Area").font(Theme.mono(11, weight: .semibold))
        AreaGrid(selected: $editor.draft.area)
    }

    /// The waits-on box, composer only and only once the draft names a
    /// project (the choices are that project's unfinished cards). The saved
    /// card's WAITS ON section draws the same `DependencyEditor`. Prepare
    /// fills it only while empty; Create sends it.
    @ViewBuilder private var dependencyPicker: some View {
        if !editor.draft.root.isEmpty {
            Text("Waits on").font(Theme.mono(11, weight: .semibold))
            DependencyEditor(selected: $editor.draft.blockedBy,
                             root: editor.draft.root, cards: board.cards)
        }
    }

    /// Composer only: on a real card the declared stages already have
    /// `specialistObservation` and `CrewBand` speaking for them, and a face
    /// there would read as a stage that ran. Nothing at all is drawn while no
    /// stage parses — the grid's own rule — so an unprepared composer never
    /// shows a lone caption over nothing.
    @ViewBuilder
    private var composerSpecialists: some View {
        if !Specialists.parse(editor.draft.workflow).isEmpty {
            VStack(alignment: .leading, spacing: 3) {
                Text("Expected specialists")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                SpecialistGrid(stages: Specialists.parse(editor.draft.workflow))
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var specialistObservation: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("Observed by Dark Army")
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            Text("Observed specialists appear only after the card starts.")
                .font(.system(size: 10))
                .foregroundStyle(Theme.subtle)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func field<Content: View>(_ label: String, _ hint: String,
                                      @ViewBuilder _ content: () -> Content)
        -> some View {
        field(label, hint, accessory: { EmptyView() }) {
            content()
        }
    }

    private func field<Content: View, Accessory: View>(
        _ label: String, _ hint: String,
        @ViewBuilder accessory: () -> Accessory,
        @ViewBuilder _ content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                Text(label).font(Theme.prose(13, weight: .semibold))
                    .foregroundStyle(Theme.text)
                Spacer(minLength: 0)
                accessory()
            }
            // The words beside the box are its name and its help for a
            // screen reader too: a bare `TextField("")` under a `Text`
            // label reads as "text field", which is every box on the
            // card sounding the same.
            content()
                .accessibilityLabel(label)
                .accessibilityHint(hint)
            Text(hint)
                .font(Theme.prose(11))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityHidden(true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var prepareRow: some View {
        HStack(spacing: 8) {
            Button("Prepare") { prepare() }
                .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
                .disabled(preparing || !canPrepare || state.composerSaving)
                // The exact negation of the line above: `.disabled` stops
                // SwiftUI hit-testing but not the cursor overlay's tracking
                // area, so the hand has to be gated by hand.
                .clickable(!preparing && canPrepare && !state.composerSaving)
            if preparing {
                Text("Dark Army is writing…")
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.muted)
            }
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

    @ViewBuilder
    private var composerAttachments: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Attachments")
                .font(Theme.mono(11, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            ForEach(editor.stagedAttachments, id: \.self) { rel in
                HStack(spacing: 8) {
                    Text(CardAttachments.display(rel))
                        .font(.system(size: 11, design: .monospaced))
                        .lineLimit(1)
                    Button {
                        state.unstageAttachment(rel)
                    } label: {
                        Text("×")
                            .font(.system(size: 12, weight: .semibold))
                    }
                    .buttonStyle(.plain)
                    .disabled(state.composerSaving)
                    .clickable(!state.composerSaving)
                    .accessibilityLabel("Remove \(CardAttachments.display(rel))")
                    Spacer()
                }
            }
            Button("Attach…") { pickAttachments() }
                .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
                .disabled(state.composerSaving)
                .clickable(!state.composerSaving)
            Text("Drop files here, or press Attach. Dark Army keeps its own copies.")
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
            if !attachNote.isEmpty {
                Text(attachNote)
                    .font(.system(size: 10))
                    .foregroundStyle(Theme.muted)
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
        Task { @MainActor in
            // A drop that has not finished writing must not be omitted
            // from the list Prepare sends — join, then snapshot.
            await state.waitForStaging()
            guard state.editing == BoardState.newCard,
                  state.prepareGeneration == generation else {
                preparing = false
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
            preparing = false
            // Still the composer *this* press opened: every composer shares
            // `newCard`, so a close/reopen (or a second New card) while this
            // was in flight must not drop generated text into the next draft.
            guard state.editing == BoardState.newCard,
                  state.prepareGeneration == generation else { return }
            revealReason = result.ok ? .prepared : .manual
            state.revealPhaseTwo()
            if result.ok {
                editor.draft.prompt = result.prompt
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

    // MARK: - Who said this was finished

    /// Two-state segmented text control: Build (`""`) / Scout (`"scout"`).
    @ViewBuilder
    private var kindControl: some View {
        HStack(spacing: 0) {
            kindChip("Build", selected: editor.draft.kind != "scout") {
                editor.draft.kind = ""
            }
            kindChip("Scout", selected: editor.draft.kind == "scout") {
                editor.draft.kind = "scout"
            }
        }
        .font(Theme.mono(10))
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Kind")
    }

    private func kindChip(_ title: String, selected: Bool,
                          _ action: @escaping () -> Void) -> some View {
        Button(title, action: action)
            .buttonStyle(.plain)
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .foregroundStyle(selected ? Theme.phosphorBright : Theme.faint)
            .overlay(Rectangle().strokeBorder(
                selected ? Theme.phosphor : Theme.hair, lineWidth: 1))
            .accessibilityAddTraits(selected ? .isSelected : [])
            .clickable()
    }

    private var footer: some View {
        HStack(spacing: 10) {
            // The refusal itself is the amber banner under the header
            // (`headerBanners`); the one press out of a refused Save stays here.
            Spacer()
            // Two pieces of news, both of which can be true at once, so they
            // take opposite ends rather than one branch. The orange text on
            // the leading edge is the daemon's report about the *last* press;
            // this is a local statement about *this* one — a refused create
            // leaves the composer open with the refusal drawn, and clearing
            // the title then holds the button again. `layoutPriority` makes
            // the two-line refusal give way first: this line is short and
            // names the control six points to its right.
            if let reason = saveHoldReason {
                Text(reason)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
                    .layoutPriority(1)
            }
            Button("Close") { state.closeEditor() }
                .keyboardShortcut(.cancelAction)
                .disabled(state.composerSaving)
            // The composer's second exit: the same create, with the
            // daemon's Refine on the end of it. Absent rather than inert
            // when Dark Army may not start sessions — `BoardCardView.canRefine`'s
            // first term. One click and no arm, `refineButton`'s argument
            // restated: the session it opens is an interview, not a
            // destruction. Held by exactly the conditions that hold Add to
            // Prep; Enter stays on that button.
            if board.dispatchEnabled {
                // A scout has no plan to refine, so neither the tick nor
                // Add & Refine — Start is its Prep verb.
                if editor.draft.kind != "scout" {
                    // A draft tick rather than an immediate write — the card does
                    // not exist yet, so it rides the create.
                    Toggle("Start when planned", isOn: $editor.draft.startWhenPlanned)
                        .toggleStyle(.checkbox)
                        .font(Theme.Text.meta.prose())
                        .clickable()
                    if let rules = feed.rules(for: editor.draft.root) {
                        HardRulesLine(rules: rules) {
                            requestHardRules(root: editor.draft.root, via: "composer")
                        }
                    }
                    Button("Add & Refine") { saveAndRefine() }
                        .buttonStyle(GlassOutlineButtonStyle(outline: AlarmOutline(color: Theme.phosphor)))
                        .disabled(saveHeld)
                        .clickable(!saveHeld)
                }
            }
            Button("Add to Prep") { saveComposer() }
                .buttonStyle(GlassOutlineButtonStyle(prominent: true,
                                                     outline: AlarmOutline(color: Theme.phosphor)))
                .keyboardShortcut(.defaultAction)
                .disabled(saveHeld)
                // One condition, two consumers: the gate and the hand cannot
                // drift apart. `.disabled` does not stop the cursor overlay's
                // tracking area, so the hand needs its own say.
                .clickable(!saveHeld)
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
            HStack(spacing: 8) {
                Text("Dark Army picked \(picked.name.isEmpty ? picked.root : picked.name)")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Use \(previous.name.isEmpty ? previous.root : previous.name) instead") {
                    // Through the binding, so `draft.project` and `draft.root`
                    // stay in step exactly as the picker keeps them — and its
                    // setter clears both slots, which takes the line down.
                    projectBinding.wrappedValue = previous.root
                }
                .font(Theme.mono(10))
                .clickable(true)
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
        state.composerSaving = true
        state.refusals[BoardState.newCard] = ""
        let draft = editor.draft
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
                title: draft.title, summary: draft.summary,
                prompt: draft.prompt, project: draft.project,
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
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.phosphor)
                    .fixedSize(horizontal: false, vertical: true)
                if let role {
                    Text(role)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.faint)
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
