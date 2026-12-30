import SwiftUI

// A card's form: every field a saved card carries, sent by one guarded write.

extension CardWindowView {
    var editPage: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: 18) {
                editWords.frame(minWidth: 462)
                editChoices.frame(width: 340)
            }
            VStack(alignment: .leading, spacing: 18) {
                editWords
                editChoices
            }
        }
        // The view's half of the store's clear on another assistant: a model
        // of the wrong one is never left behind on the draft.
        .onChange(of: editor.draft.tool) {
            if !Board.modelOptions(models: board.models, tool: editor.draft.tool)
                .contains(editor.draft.model) {
                editor.draft.model = ""
            }
            editor.draft.effort = ""
        }
        .onChange(of: editor.draft.model) { _, picked in
            if !effortLevels.contains(editor.draft.effort) { editor.draft.effort = "" }
            countLocal(picked)
        }
    }

    private var dictates: Bool { feed.dictation.available }

    private var editWords: some View {
        VStack(alignment: .leading, spacing: 14) {
            LookField("Title", text: $editor.draft.title, dictates: dictates)
                .spokenHere("What it is", heading: true)
            LookField("In plain words", text: $editor.draft.summary,
                      hint: editor.draft.summaryTruncated ? "Fetching the whole text\u{2026}"
                        : "What a person who does not write code would want to know.",
                      many: true, dictates: dictates)
                .fixedSize(horizontal: false, vertical: true)
                .disabled(editor.draft.summaryTruncated)
            LookField("Instructions for the agent", text: $editor.draft.prompt,
                      hint: editor.draft.promptTruncated ? "Fetching the whole text\u{2026}" : "",
                      many: true, dictates: dictates)
                .disabled(editor.draft.promptTruncated)
                .spokenHere("What to do", heading: true)
            if let live {
                VStack(alignment: .leading, spacing: 5) {
                    LookFormLabel("Waits on")
                    DependencyEditor(
                        selected: $editor.draft.blockedBy, root: live.root,
                        cards: board.cards, selfId: live.id, resolved: live.dependencies,
                        emptyNote: "Waits on nothing.",
                        canAdd: live.column != BoardColumn.done.rawValue,
                        onOpen: { openWaited($0) }, drafted: true)
                }
                VStack(alignment: .leading, spacing: 5) {
                    LookFormLabel("Benefit and success")
                    OutcomeEditor(client: client, state: state, model: model, card: live,
                                  part: .objective)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var editChoices: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 12) {
                LookChoiceRow("Project", value: projectChoice, choices: projectChoices)
                    .spokenHere("Where it runs", heading: true)
                LookChoiceRow("Assistant", value: assistantChoice,
                              choices: assistantChoices)
                modelRow
                if !effortLevels.isEmpty {
                    VStack(alignment: .leading, spacing: 5) {
                        LookFormLabel("Effort")
                        ViewThatFits(in: .horizontal) {
                            LookSegments(items: effortChoices, choice: $editor.draft.effort)
                            LookChoiceRow("Level", value: $editor.draft.effort,
                                          choices: effortChoices)
                        }
                    }
                    .help("How hard the model thinks on each answer: lower is quicker and cheaper, "
                          + "higher is slower and more thorough. Default lets the assistant decide.")
                }
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    LookField("How soon, 0 to 100", text: $editor.draft.priority,
                              problem: PriorityInput.problem(editor.draft.priority) ?? "")
                        .frame(maxWidth: 170)
                    Text(HowSoonRule.words(editor.draft.priority))
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                }
                .spokenHere("How important", heading: true)
                .help("Empty means no opinion, and sorts with the zeroes at the bottom of the column. "
                      + "The number decides the order; dragging only rearranges cards that share one.")
                LookChoiceRow("Area", value: $editor.draft.area,
                              choices: [(id: "", title: "None")]
                                + Areas.all.map { (id: $0.slug, title: $0.name) })
                if live?.column == BoardColumn.prep.rawValue {
                    HStack {
                        LookFormLabel("Kind")
                        Spacer(minLength: 8)
                        LookSegments(items: [(id: "", title: "Build"),
                                             (id: "scout", title: "Scout")],
                                     choice: $editor.draft.kind)
                    }
                    .help("Build writes code; Scout investigates and writes a report.")
                }
                LookField("Expected specialists", text: $editor.draft.workflow,
                          hint: "One per line, in the order this card can still run them. "
                            + "This declares the plan; it does not claim anybody ran.",
                          many: true, mono: true, dictates: dictates)
                if let live, case let edited = model.editedFields(live), !edited.isEmpty {
                    Text("Not saved yet: " + edited.joined(separator: ", "))
                        .lookFont(.fine)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Text("Delete is in the \u{22EF} menu, and asks once.")
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
        }
    }

    // MARK: - The choices

    /// The picker chooses a root and the name rides along: a project typed by
    /// hand is what gets refused at the start.
    private var projectChoice: Binding<String> {
        Binding(get: { editor.draft.root }, set: { root in
            editor.draft.root = root
            editor.draft.project = board.projects
                .first(where: { $0.root == root })?.name ?? ""
        })
    }

    private var projectChoices: [(id: String, title: String)] {
        var out = board.projects.map { (id: $0.root, title: $0.name) }
        let root = editor.draft.root
        if !root.isEmpty, !out.contains(where: { $0.id == root }) {
            out.insert((id: root, title: editor.draft.project.isEmpty
                        ? root : editor.draft.project), at: 0)
        }
        return out
    }

    private var assistantShown: String {
        ProviderChoice.shown(tool: editor.draft.tool, model: editor.draft.model)
    }

    private var assistantChoices: [(id: String, title: String)] {
        ProviderChoice.offered(tools: board.tools, localModels: board.localModels,
                               model: editor.draft.model)
            .map { (id: $0, title: ProviderSwitch.name(for: $0)) }
            + [(id: "", title: ProviderChoice.nobody)]
    }

    private var assistantChoice: Binding<String> {
        Binding(get: { assistantShown }, set: { picked in
            guard picked != assistantShown,
                  let write = ProviderChoice.write(picked: picked, tool: editor.draft.tool,
                                                   model: editor.draft.model,
                                                   localModels: board.localModels)
            else { return }
            editor.draft.tool = write.tool
            editor.draft.model = write.model
        })
    }

    @ViewBuilder
    private var modelRow: some View {
        if assistantShown == ProviderChoice.local {
            let listed = board.localModels
            let model = editor.draft.model
            LookChoiceRow("Local model", value: $editor.draft.model,
                          choices: (listed.contains(model) || model.isEmpty
                                    ? listed : [model] + listed)
                            .map { (id: $0, title: Board.modelLabel($0)) })
            modelNote(board.localNote)
        } else {
            let options = ProviderChoice.models(
                shown: assistantShown,
                options: Board.modelOptions(models: board.models, tool: editor.draft.tool))
            if !options.isEmpty {
                LookChoiceRow("Model", value: $editor.draft.model,
                              choices: [(id: "", title: "Default")]
                                + options.map { (id: $0, title: Board.modelLabel($0)) })
                    .help("An alias like \"opus\" always means the newest of that family; a full "
                          + "name pins one exactly. Default lets the assistant decide.")
                if board.isRouter(editor.draft.model) { modelNote(board.routerNote) }
            }
        }
    }

    @ViewBuilder
    private func modelNote(_ words: String) -> some View {
        if !words.isEmpty {
            Text(words)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var effortLevels: [String] {
        Board.effortOptions(efforts: board.efforts, tool: editor.draft.tool,
                            model: editor.draft.model)
    }

    private var effortChoices: [(id: String, title: String)] {
        [(id: "", title: "Default")] + effortLevels.map { (id: $0, title: $0) }
    }

    /// Counted when a person picks a local or routed model here; opening a
    /// card that already names one counts nothing.
    private func countLocal(_ picked: String) {
        guard let live, picked != model.openedDraft(for: live).model else { return }
        if board.isLocal(picked) {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "card", "backend": "ollama"])
        } else if board.isRouter(picked) {
            PanelAnalytics.track("local_model_chosen",
                                 ["surface": "card", "backend": "router"])
        }
    }

    // MARK: - Save and Cancel

    var editSlot: some View {
        HStack(spacing: 8) {
            LookVerbButton(verb: LookVerb(id: "cancel", title: "Cancel", role: .plain,
                                          key: "esc") { cancelEdit() })
                .accessibilityHint("Puts back the card's own words in every box")
            LookVerbButton(verb: LookVerb(id: "save", title: "Save", role: .main,
                                          key: "\u{2318}S") { save() })
                .disabled(model.saveHoldReason != nil)
                .help(model.saveHoldReason ?? "")
                .accessibilityHint(model.saveHoldReason ?? "")
        }
        .fixedSize()
    }

    /// The card's own words back at once, with Undo when something had
    /// changed.
    func cancelEdit() {
        guard let live else { return }
        let model = self.model
        if !model.editedFields(live).isEmpty {
            let typed = editor.draft
            // The press goes first: it sends whatever another press held.
            presses.press(id: BoardCardActions.pressID(card.id, "edit"),
                          words: "Your changes are dropped", counts: .other,
                          onDrop: {
                              model.editor.draft = typed
                              model.page = .edit
                          }, send: {})
        }
        model.putBack(live)
        if editor.draft.promptTruncated || editor.draft.summaryTruncated {
            model.fetchFullCard(client)
        }
        model.page = model.before
    }

    /// The form as one guarded `board_update`. `expected_revision` is the
    /// change number of the copy this window loaded, so a card somebody
    /// changed underneath is refused in the daemon's words, never
    /// overwritten. `expecting` is **Save anyway**: the same fields at the
    /// revision the refusal reported.
    func save(expecting: Int? = nil) {
        guard model.saveHoldReason == nil else { return }
        let draft = editor.draft
        let model = self.model
        let state = self.state
        let client = self.client
        let id = card.id
        model.saving = true
        Task { @MainActor in
            defer { model.saving = false }
            var fields = CardWindowModel.seedFields(draft)
            // The objective rides only once it is loaded: sending the draft's
            // empty defaults would wipe it.
            fields.merge(draft.objectiveFields()) { _, new in new }
            if model.waitsChanged { fields["blocked_by"] = draft.blockedBy }
            fields["expected_revision"] = String(expecting ?? draft.revision)
            var result = await client.outcomeWrite(action: "board_update", cardId: id,
                                                   fields: fields)
            // Not on Save anyway: that press is the person's own answer to a
            // refusal already shown.
            var merged = false
            if expecting == nil,
               let second = await model.mergedResend(sent: fields, first: result,
                                                     client: client) {
                result = second
                merged = second.ok
            }
            if result.isCardChangedRefusal {
                state.refuse(id, result.detail)
                model.changedAt = result.currentRevision
                model.theirs = result.currentFields ?? [:]
            } else if result.ok, let revision = result.revision {
                model.editor.draft.outcomeRevision = revision
                model.editor.draft.outcomeAsLoaded = model.editor.draft.outcome
                if let card = result.cardRevision { model.editor.draft.revision = card }
                // What was sent is the new ground to compare with; a merged
                // save set its own.
                if !merged { model.editor.seeded = CardWindowModel.seedFields(draft) }
                model.editor.fetchedPrompt = model.editor.seeded["prompt"]
                model.editor.fetchedSummary = model.editor.seeded["summary"]
                model.editor.fetchedRevision = model.editor.draft.revision
                model.waitsAsOpened = draft.blockedBy
                model.changedAt = nil
                state.clearRefusal(id)
                await client.refresh()
                if model.page == .edit { model.page = model.before }
                return
            } else {
                state.refuse(id, result.detail)
            }
            await client.refresh()
        }
    }

    /// The way out of a refused Save, drawn only where the daemon raised it.
    /// Every typed word stands; both versions are shown on asking.
    @ViewBuilder
    func changedRow(_ at: Int) -> some View {
        let differs = CardWindowModel.differences(
            mine: CardWindowModel.seedFields(editor.draft), theirs: model.theirs)
        VStack(alignment: .leading, spacing: 8) {
            LookBanner(tone: .warning, title: "This card changed while you were editing",
                       detail: refusal,
                       verb: LookVerb(id: "saveAnyway", title: "Save anyway",
                                      role: .outlined) { save(expecting: at) },
                       second: differs.isEmpty
                        ? LookVerb(id: "leaveIt", title: "Leave it", role: .quiet) {
                            model.changedAt = nil
                            state.clearRefusal(card.id)
                        }
                        : LookVerb(id: "showChange",
                                   title: model.showsChange ? "Hide the change"
                                    : "Show the change", role: .quiet) {
                            model.showsChange.toggle()
                        })
            if model.showsChange {
                LookCard {
                    VStack(alignment: .leading, spacing: 12) {
                        ForEach(differs, id: \.id) { field in
                            VStack(alignment: .leading, spacing: 4) {
                                LookFormLabel(field.name)
                                version("Yours", field.mine)
                                version("The card", field.theirs)
                            }
                        }
                    }
                }
            }
        }
    }

    private func version(_ whose: String, _ words: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 10) {
            Text(whose)
                .lookFont(.fine, .semibold)
                .foregroundStyle(Look.muted)
                .frame(width: 62, alignment: .leading)
            Text(words.isEmpty ? "nothing" : words)
                .lookFont(.detail)
                .foregroundStyle(words.isEmpty ? Look.muted : Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    func openWaited(_ id: String) {
        guard let other = board.cards.first(where: { $0.id == id }) else { return }
        state.openEditor(other, client: client)
    }
}
