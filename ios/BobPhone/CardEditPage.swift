import SwiftUI

// The Edit page: three text boxes and a few choices, saved together by the one
// check mark as one guarded `board_update`, then the stage move. Closing keeps
// the draft without asking. Where the card changed on the Mac too, only the
// fields that differ are shown, each in both versions.

extension PhoneCardDetailView {
    /// The choices picked on this page and not saved yet, else the card's.
    var chosenTool: String { retained.draftTool ?? card.tool }
    var chosenModel: String {
        retained.draftModel ?? (retained.draftTool == nil ? card.model : "")
    }
    var chosenEffort: String {
        retained.draftEffort ?? (retained.draftTool == nil ? card.effort : "")
    }
    var chosenColumn: String { retained.draftColumn ?? card.column }
    var chosenLinks: [String] { retained.draftLinks ?? card.linkedIds }

    static let columnNames = ["prep": "Prep", "backlog": "Backlog",
                              "in_progress": "In progress", "done": "Done"]

    /// Why Save is refused, or nil. **Held with a reason rather than absent**:
    /// `board_update` is honoured by every Mac, so this is a not-yet.
    var saveHoldReason: String? {
        if draftTitle.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return "Name it first"
        }
        if !haveFullText && card.promptTruncated {
            return "Waiting for the full instructions"
        }
        if !haveFullText && card.summaryTruncated {
            return "Waiting for the full description"
        }
        if !haveFullText && cached != nil {
            return "Waiting for the newer version"
        }
        return nil
    }

    @ViewBuilder
    var editPage: some View {
        if let conflict {
            conflictSection(conflict)
        } else {
            editFields
        }
    }

    /// While the card's assistant is working, only what the Mac allows: the
    /// stage and what it waits for.
    @ViewBuilder
    private var editFields: some View {
        if !isBusy {
            LookField("Title", text: typed($retained.draftTitle),
                      hint: "One line naming the work.")
            LookField("What it should do", text: typed($retained.draftSummary),
                      hint: "What this is for, in plain words.", many: true)
            LookField("Instructions", text: typed($retained.draftPrompt),
                      hint: "Handed to the assistant word for word when the card starts.",
                      many: true)
        } else {
            Text("The agent is working on this card, so its words cannot be edited now.")
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        if canRetool { builtBy }
        LookChoiceRow("Stage", value: Self.columnNames[chosenColumn] ?? "Backlog") {
            ForEach(["prep", "backlog", "in_progress", "done"], id: \.self) { column in
                DecryptButton(Self.columnNames[column] ?? column) {
                    retained.draftColumn = column == card.column ? nil : column
                }
            }
        }
        // Absent, never inert, against an older Mac.
        if board.areasSupported && !isBusy {
            LookChoiceRow("Part of the product",
                          value: Areas.all.first { $0.slug == draftArea }?.name ?? "None") {
                DecryptButton("None") { draftArea = ""; draftTouched = true }
                ForEach(Areas.all, id: \.slug) { area in
                    DecryptButton(area.name) { draftArea = area.slug; draftTouched = true }
                }
            }
        }
        if board.prioritySupported && !isBusy {
            LookHowSoon(priority: typed($retained.draftPriority))
        }
        waitsFor
        // The project is shown, not changed.
        if !card.project.isEmpty {
            Text("Project: \(card.project)")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        if let reason = saveHoldReason {
            Text(reason)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        } else if draftTouched || hasChoices {
            Text("Unsaved changes — press the check mark to keep them.")
                .lookFont(.detail)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
            DecryptButton("Undo my changes") { discardEdits() }
                .buttonStyle(.look(.plain, .small))
                .accessibilityHint("Puts the card's own words back in every box")
        }
        if pressed == .save {
            Text("SENDING…")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .accessibilityLabel(spokenMark)
        }
    }

    /// A binding that marks the draft as typed.
    private func typed(_ binding: Binding<String>) -> Binding<String> {
        Binding(get: { binding.wrappedValue }, set: { value in
            guard value != binding.wrappedValue else { return }
            draftTouched = true
            binding.wrappedValue = value
        })
    }

    var hasChoices: Bool {
        retained.draftTool != nil || retained.draftModel != nil
            || retained.draftEffort != nil || retained.draftColumn != nil
            || retained.draftLinks != nil
    }

    /// Built by: the assistant, then its model and effort where the Mac
    /// offers any.
    @ViewBuilder
    private var builtBy: some View {
        let shown = ProviderChoice.shown(tool: chosenTool, model: chosenModel)
        Text("Built by")
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.muted)
            .accessibilityHidden(true)
        PhoneProviderSwitch(tools: ProviderChoice.offered(
                                tools: board.tools, localModels: board.localModels,
                                model: chosenModel),
                            installed: board.installed,
                            selected: shown,
                            tileHeight: Look.Size.target,
                            pick: pickAssistant)
        let models = ProviderChoice.models(shown: shown,
                                           options: board.modelOptions(for: chosenTool))
        if !models.isEmpty {
            LookChoiceRow("Model",
                          value: chosenModel.isEmpty ? "Default"
                                                     : Board.modelLabel(chosenModel)) {
                // Under Local a card always names one of its models.
                if shown != ProviderChoice.local {
                    DecryptButton("Default") { pickModel("") }
                }
                ForEach(models, id: \.self) { name in
                    DecryptButton(Board.modelLabel(name)) { pickModel(name) }
                }
            }
            if board.isLocal(chosenModel), !board.localNote.isEmpty {
                Text(board.localNote)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        let levels = board.effortOptions(for: chosenTool, model: chosenModel)
        if !levels.isEmpty {
            LookChoiceRow("Effort", value: chosenEffort.isEmpty ? "Default" : chosenEffort) {
                DecryptButton("Default") { pickEffort("") }
                ForEach(levels, id: \.self) { level in
                    DecryptButton(level) { pickEffort(level) }
                }
            }
        }
    }

    /// Local is Claude on a local model, Claude from Local is Claude's
    /// Default — a model write; any other pick is the tool.
    private func pickAssistant(_ picked: String) {
        guard let write = ProviderChoice.write(
            picked: picked, tool: chosenTool, model: chosenModel,
            localModels: board.localModels) else { return }
        if write.tool != chosenTool {
            retained.draftTool = write.tool == card.tool ? nil : write.tool
            retained.draftModel = write.model.isEmpty ? nil : write.model
            retained.draftEffort = nil
        } else {
            pickModel(write.model)
        }
    }

    private func pickModel(_ name: String) {
        retained.draftModel = retained.draftTool == nil && name == card.model ? nil : name
    }

    private func pickEffort(_ level: String) {
        retained.draftEffort = retained.draftTool == nil && level == card.effort ? nil : level
    }

    /// The cards this one waits on, and **Add…**: this project's other cards,
    /// none in Done, none already listed. Only where this Mac takes the write.
    @ViewBuilder
    private var waitsFor: some View {
        if board.dependenciesSupported && card.column != "done" {
            let listed = board.cards.filter { chosenLinks.contains($0.id) }
            let choices = BoardCard.dependencyChoices(for: card, in: board.cards)
                .filter { !chosenLinks.contains($0.id) }
            LookChoiceRow("Waits for",
                          value: listed.isEmpty ? "Nothing"
                            : listed.map { $0.title.isEmpty ? "untitled" : $0.title }
                                .joined(separator: ", ")) {
                if chosenLinks.count < BoardCard.maxDependencies {
                    ForEach(choices) { other in
                        DecryptButton(other.title.isEmpty ? "untitled" : other.title) {
                            retained.draftLinks = chosenLinks + [other.id]
                        }
                    }
                }
                ForEach(listed) { other in
                    DecryptButton("Stop waiting on \(other.title.isEmpty ? "untitled" : other.title)") {
                        retained.draftLinks = chosenLinks.filter { $0 != other.id }
                    }
                }
            }
        }
    }

    /// The card's own values back into every box. Sends nothing.
    func discardEdits() {
        let row = cardFull?.card
        draftTitle = row?.title ?? card.title
        draftSummary = row?.summary ?? fullSummary
        draftPrompt = row?.prompt ?? fullPrompt
        draftPriority = row?.priority ?? card.priority
        draftArea = row?.area ?? card.area
        draftTouched = false
        retained.resetChoices()
    }

    /// Save, guarded. `expected_revision` is the revision of the copy on
    /// screen, so a card somebody changed underneath is **refused in the Mac's
    /// words** rather than overwritten — and the refusal carries what the Mac
    /// holds. Only the changed fields go; the stage moves after, through
    /// `move(to:)`.
    func saveCard(expecting: Int? = nil) async {
        guard saveHoldReason == nil else {
            note = saveHoldReason ?? ""
            return
        }
        var mine = ["title": draftTitle,
                    "summary": draftSummary,
                    "prompt": draftPrompt,
                    // Always a string: a JSON `0` would reach the Mac as `""`.
                    "priority": draftPriority]
        if board.areasSupported { mine["area"] = draftArea }
        let base = retained.editBase ?? seededStated
        var fields = expecting == nil ? mine.filter { base[$0.key] != $0.value } : mine
        if let tool = retained.draftTool { fields["tool"] = tool }
        if let model = retained.draftModel { fields["model"] = model }
        if let effort = retained.draftEffort { fields["effort"] = effort }
        if let links = retained.draftLinks {
            fields["blocked_by"] = links.joined(separator: "\n")
        }
        let column = retained.draftColumn
        if fields.isEmpty {
            // Typed and put back: nothing is unsaved, and the next edit is
            // judged against the card as it is then.
            draftTouched = false
            finishSave(column: column)
            return
        }
        fields["card_id"] = card.id
        fields["expected_revision"] = String(expecting ?? shownRevision)
        var result = await send(PhoneActions.boardUpdate, fields, as: .save)
        // The Mac refused as stale. When the other change touched different
        // fields (`CardSaveMerge`), resend only the person's own, once, at the
        // Mac's revision, as a **new** press, and count it.
        if expecting == nil, result.isCardChangedRefusal,
           let theirs = result.current, let base = retained.editBase,
           RefusalRecovery.move(verb: PhoneActions.boardUpdate, refusal: "stale",
                                attempt: 0) == .autoRetryOnce {
            let stated = ["title": theirs.title, "summary": theirs.summary,
                          "prompt": theirs.prompt, "priority": theirs.priority,
                          "area": theirs.area]
            if let resend = CardSaveMerge.resend(base: base, mine: mine,
                                                 theirs: stated) {
                var again = resend
                for key in ["tool", "model", "effort", "blocked_by"] {
                    if let value = fields[key] { again[key] = value }
                }
                again["card_id"] = card.id
                again["expected_revision"] = String(theirs.revision)
                let second = await send(PhoneActions.boardUpdate, again, as: Pressed.save)
                PhoneAnalytics.shared.saveMerged(second.ok ? "merged" : "refused_again")
                result = second
                if second.ok { retained.editBase = nil }
            } else {
                PhoneAnalytics.shared.saveMerged("collided")
            }
        }
        if result.isCardChangedRefusal {
            // Every typed field is kept exactly as it was written; the two
            // versions are drawn on this page.
            conflict = result.current
            // A part never changed here starts on the Mac's words.
            retained.macPicked = CardSaveDefaults.macPicked(base: base, mine: mine)
            note = result.detail
            return
        }
        apply(result)
        if result.ok {
            draftTouched = false
            conflict = nil
            finishSave(column: column)
            await loadFull(force: true)
        }
    }

    private func finishSave(column: String?) {
        retained.resetChoices()
        page = .card
        if let column { move(to: column) }
    }

    private func versions(_ current: CardStated) -> [(key: String, name: String,
                                                      mine: String, theirs: String)] {
        var list = [("title", "Title", draftTitle, current.title),
                    ("summary", "What it should do", draftSummary, current.summary),
                    ("prompt", "Instructions", draftPrompt, current.prompt),
                    ("priority", "How soon", draftPriority, current.priority)]
        if board.areasSupported {
            list.append(("area", "Part of the product", draftArea, current.area))
        }
        return list.filter { $0.2 != $0.3 }
            .map { (key: $0.0, name: $0.1, mine: $0.2, theirs: $0.3) }
    }

    private func take(_ key: String, _ value: String) {
        switch key {
        case "title": draftTitle = value
        case "summary": draftSummary = value
        case "prompt": draftPrompt = value
        case "priority": draftPriority = value
        case "area": draftArea = value
        default: break
        }
    }

    /// Saves the picked version of each part at the Mac's revision.
    func saveChosen(_ current: CardStated) {
        for field in versions(current) where retained.macPicked.contains(field.key) {
            take(field.key, field.theirs)
        }
        retained.editRevision = current.revision
        conflict = nil
        note = ""
        retained.macPicked = []
        Task { await saveCard(expecting: current.revision) }
    }

    /// Only the fields that differ, as two buttons each. The check mark saves
    /// the chosen words at the Mac's revision.
    @ViewBuilder
    func conflictSection(_ current: CardStated) -> some View {
        Text("This card changed on your Mac too. Choose a version of each part.")
            .lookFont(.body)
            .foregroundStyle(Look.warning)
            .fixedSize(horizontal: false, vertical: true)
        ForEach(versions(current), id: \.key) { field in
            let theirs = retained.macPicked.contains(field.key)
            VStack(alignment: .leading, spacing: 8) {
                Text(field.name)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                LookSegments(items: [(id: "phone", title: "On this phone"),
                                     (id: "mac", title: "On your Mac")],
                             choice: Binding(get: { theirs ? "mac" : "phone" }, set: { side in
                    if side == "mac" { retained.macPicked.insert(field.key) }
                    else { retained.macPicked.remove(field.key) }
                }))
                if retained.lookAtBoth {
                    version("On this phone", field.mine)
                    version("On your Mac", field.theirs)
                } else {
                    version("", theirs ? field.theirs : field.mine)
                }
            }
        }
        DecryptButton(retained.lookAtBoth ? "Show one" : "Look at both") {
            retained.lookAtBoth.toggle()
        }
        .buttonStyle(.look(.plain, .small))
        DecryptButton("Save these") { saveChosen(current) }
        .buttonStyle(.look(.main, wide: true))
        .disabled(sending)
    }

    @ViewBuilder
    private func version(_ label: String, _ value: String) -> some View {
        if !label.isEmpty {
            Text(label).lookFont(.fine).foregroundStyle(Look.muted)
        }
        Text(value.isEmpty ? "(empty)" : value)
            .lookFont(.body)
            .foregroundStyle(Look.text)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}
