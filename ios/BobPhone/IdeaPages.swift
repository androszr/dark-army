import SwiftUI

// The new idea's pages: the writing page, the written-up page, and behind it
// the assistant, the pictures and every box of the form. The state is
// `ComposerView`'s; nothing here keeps a second copy.

extension ComposerView {

    // MARK: - tops

    /// Close (or Back), the page's name and, on the root pages, the project.
    private func top(_ title: String, back: Bool = false, project: Bool = false,
                     flowing: Bool = false, more: [LookVerb] = []) -> some View {
        let lead = LookRoundButton(
            symbol: back ? "chevron.left" : "xmark",
            label: back ? "Back" : "Close") {
                if back { sub = nil } else { dictation.stop(); dismiss() }
            }
        let name = heading(title)
        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 10) {
                lead
                if !dynamicTypeSize.isAccessibilitySize { name }
                Spacer(minLength: 0)
                if project && !dynamicTypeSize.isAccessibilitySize { projectPill }
                if !more.isEmpty { LookMoreMenu(more: more, round: true) }
            }
            // At the largest sizes the words take the whole width.
            if dynamicTypeSize.isAccessibilitySize && !flowing {
                name
                if project { projectPill }
            }
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.top, 18)
        .padding(.bottom, 8)
    }

    private func heading(_ title: String) -> some View {
        Text(title)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    private var projectName: String {
        let name = selectedProject?.name ?? ""
        if !name.isEmpty { return name }
        return projectRoot.isEmpty ? "No project" : projectRoot
    }

    /// The project in the corner, chosen from the Mac's own list.
    @ViewBuilder private var projectPill: some View {
        if !board.projects.isEmpty {
            Menu {
                projectChoices
            } label: {
                HStack(spacing: 6) {
                    Text(projectName)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Image(systemName: "chevron.up.chevron.down")
                        .lookFont(.fine)
                        .foregroundStyle(Look.subtle)
                        .accessibilityHidden(true)
                }
                .padding(.horizontal, 14)
                .frame(minHeight: Look.Size.target)
                .background(Capsule().fill(Look.card))
                .lookContrastEdge(Capsule())
                .contentShape(Capsule())
            }
            .lookMenuPress()
            .disabled(landing.locksThePage)
            .accessibilityLabel("Project")
            .accessibilityValue(projectName)
        }
    }

    @ViewBuilder private var projectChoices: some View {
        ForEach(board.projects) { project in
            DecryptButton(project.name.isEmpty ? project.root : project.name) {
                projectRoot = project.root
                // Choosing for yourself answers the question too.
                suggestedRoot = ""
                revertRoot = ""
            }
        }
    }

    var projectPicker: some View {
        LookChoiceRow("Project", value: projectName) { projectChoices }
    }

    // MARK: - the writing page

    @ViewBuilder var ideaPage: some View {
        if dynamicTypeSize.isAccessibilitySize {
            // At the largest sizes nothing is pinned over the words: the line
            // and the bar follow them down the page.
            VStack(spacing: 0) {
                top("New idea", project: true, flowing: true)
                ScrollView {
                    VStack(spacing: Look.Size.gap) {
                        inset {
                            heading("New idea")
                            projectPill
                            ideaWords
                        }
                        statusLine
                        bar
                        inset { ideaExtras }
                    }
                    .padding(.vertical, 8)
                }
            }
        } else {
            VStack(spacing: 0) {
                top("New idea", project: true)
                ScrollView {
                    inset {
                        ideaWords
                        ideaExtras
                    }
                    .padding(.vertical, 8)
                }
            }
            .safeAreaInset(edge: .bottom, spacing: 0) {
                VStack(spacing: 8) {
                    statusLine
                    bar
                }
            }
        }
    }

    /// A column of the writing page at its margins.
    private func inset<V: View>(@ViewBuilder _ content: () -> V) -> some View {
        VStack(alignment: .leading, spacing: Look.Size.gap, content: content)
            .padding(.horizontal, Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(tapAway)
            .disabled(landing.locksThePage)
    }

    @ViewBuilder private var ideaWords: some View {
        ideaField
        dictationNote("composer.idea")
    }

    @ViewBuilder private var ideaExtras: some View {
        DecryptButton("Add details") {
            focusedField = nil
            openFromIdea(.details)
        }
        .buttonStyle(.look(.plain, .small))
        thumbnails
        if let previous = revertProject { suggestionRow(previous) }
    }

    /// A page opened off the idea goes back to it: nothing was written up.
    private func openFromIdea(_ next: IdeaPage) {
        if !showsWritten { backToIdea = true }
        expanded = true
        sub = next
    }

    // MARK: - the written-up page

    var writtenPage: some View {
        VStack(spacing: 0) {
            top(writtenFrom.isEmpty ? "Your idea" : "Your idea, written up",
                more: landing.locksThePage ? [] : writtenMore)
            ScrollView {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    Group {
                        writtenCard
                        if let previous = revertProject { suggestionRow(previous) }
                        rows
                    }
                    .disabled(landing.locksThePage)
                    Text("Saved on this phone as you go")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity)
                }
                .padding(.horizontal, Look.Size.edge)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(tapAway)
            }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 8) {
                statusLine
                writtenBar
            }
        }
    }

    private var writtenCard: some View {
        DecryptButton {
            sub = .details
        } label: {
            LookCard {
                VStack(alignment: .leading, spacing: 6) {
                    Text(cardWords.title.isEmpty ? "No title yet" : cardWords.title)
                        .lookFont(.lead)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(projectName)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.accent)
                        .fixedSize(horizontal: false, vertical: true)
                    if !summary.isEmpty {
                        Text(summary)
                            .lookFont(.body)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if let preparedVia, !preparing {
                        Text(preparedVia.sentence)
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .multilineTextAlignment(.leading)
            }
        }
        .lookPress()
        .accessibilityHint("Opens the details")
    }

    private var assistantTitle: String {
        let shown = ProviderChoice.shown(tool: tool, model: model)
        let name = shown.isEmpty ? "No assistant yet" : PhoneProviderMark.label(for: shown)
        return effort.isEmpty ? name : "\(name), \(effort) effort"
    }

    private var pictureNames: [String] {
        localPhotos + staged.map { $0.split(separator: "/").last.map(String.init) ?? $0 }
    }

    private var rows: some View {
        LookCard {
            VStack(spacing: 0) {
                LookRow(symbol: "person.crop.circle", title: assistantTitle,
                        detail: model.isEmpty ? "The usual model"
                                              : "Model \(Board.modelLabel(model))",
                        opens: { sub = .assistant })
                LookRow(symbol: "photo",
                        title: pictureNames.isEmpty ? "Add pictures"
                            : (pictureNames.count == 1 ? "1 picture"
                                                       : "\(pictureNames.count) pictures"),
                        detail: localPhotos.isEmpty ? ""
                            : "On this phone, sent from home Wi-Fi",
                        opens: { sub = .pictures })
                LookRow(symbol: "slider.horizontal.3", title: "Edit details",
                        detail: "", opens: { sub = .details })
            }
        }
    }

    // MARK: - the bars

    /// Photo, microphone, then the verbs; at the largest sizes the verbs go
    /// under.
    private var bar: some View {
        LookBarShell {
            if let press = CardPress.held(card: stagingId) {
                LookUndoBar(words: press.words, since: press.since) { undoPlan() }
            } else if case .waiting(let word) = landing {
                waitingLine(word)
            } else {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize) {
                    HStack(spacing: 8) {
                        photoButton
                        MicButton(id: "composer.idea", text: $idea)
                    }
                    verbButtons
                }
            }
        }
    }

    private var writtenBar: some View {
        LookBarShell {
            if let press = CardPress.held(card: stagingId) {
                LookUndoBar(words: press.words, since: press.since) { undoPlan() }
            } else if case .waiting(let word) = landing {
                waitingLine(word)
            } else {
                verbButtons
            }
        }
    }

    private func waitingLine(_ word: String) -> some View {
        Text(IdeaBarRule.waitingWord(client.queueMark(for: stagingId) ?? word))
            .lookFont(.strong)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, minHeight: Look.Size.main)
    }

    private var writtenMore: [LookVerb] {
        var more = [LookVerb(id: "idea", title: "Change the idea",
                             symbol: "pencil", role: .plain) { backToIdea = true }]
        if facts.writeUpOffered {
            more.append(LookVerb(id: "again", title: "Write it up again",
                                 symbol: "sparkles", role: .plain) { press(.writeUp) })
        }
        more.append(LookVerb(id: "delete", title: "Delete this draft",
                             symbol: "trash", role: .destructive) { askToDelete() })
        return more
    }

    @ViewBuilder private var verbButtons: some View {
        let face = IdeaBarRule.face(page, facts)
        if busy == .writing || busy == .saving {
            DecryptButton(busy == .writing ? IdeaBarRule.writingWord
                                           : IdeaBarRule.savingWord) {}
                .buttonStyle(.look(.main, wide: true))
                .disabled(true)
        } else {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize) {
                if let second = face.second { verbButton(second, .plain, face) }
                if let main = face.main { verbButton(main, .main, face) }
            }
            .frame(maxWidth: .infinity)
        }
    }

    private func verbButton(_ verb: IdeaVerb, _ role: LookButtonStyle.Role,
                            _ face: IdeaBarFace) -> some View {
        DecryptButton(IdeaBarRule.label(verb, page: page, face: face)) {
            press(verb)
        }
        .buttonStyle(.look(role, wide: true))
        .disabled(!face.enabled)
    }

    private var photoButton: some View {
        DecryptButton { showingPhotos = true } label: {
            Image(systemName: "photo")
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .frame(minWidth: Look.Size.target, minHeight: Look.Size.target)
                .contentShape(Rectangle())
                .accessibilityHidden(true)
        }
        .buttonStyle(.plain)
        .disabled(uploading || staging || remainingSlots == 0)
        .accessibilityLabel(uploading ? "Sending"
                            : (staging ? "Saving" : "Add photos"))
    }

    // MARK: - pictures

    private struct Picture: Identifiable {
        let id: String
        let name: String
        let local: Bool
    }

    private var pictures: [Picture] {
        localPhotos.map { Picture(id: $0, name: $0, local: true) }
            + staged.map {
                Picture(id: $0, name: $0.split(separator: "/").last.map(String.init) ?? $0,
                        local: false)
            }
    }

    /// From the cache alone (`fillThumbs`, the pick), else a symbol.
    private func thumbnail(_ picture: Picture, side: CGFloat) -> some View {
        let image = thumbs[picture.id]
        return Group {
            if let image {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                Image(systemName: "photo")
                    .lookFont(.strong)
                    .foregroundStyle(Look.muted)
            }
        }
        .frame(width: side, height: side)
        .background(Look.card)
        .clipShape(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous))
        .accessibilityHidden(true)
    }

    /// Under the text once there are any.
    @ViewBuilder private var thumbnails: some View {
        if !pictures.isEmpty {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 72), spacing: 8)],
                      alignment: .leading, spacing: 8) {
                ForEach(pictures) { picture in
                    DecryptButton { openFromIdea(.pictures) } label: {
                        thumbnail(picture, side: 72)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Picture \(picture.name)")
                }
            }
        }
    }

    private func remove(_ picture: Picture) {
        if picture.local {
            localPhotos.removeAll { $0 == picture.name }
            outbox.dropPhoto(stagingId: stagingId, name: picture.name)
        } else {
            // List-local. The Mac's copy is referenced by no card and ages
            // out of the orphan sweep; there is no LAN verb for deleting a
            // staged file.
            staged.removeAll { $0 == picture.id }
        }
        thumbs[picture.id] = nil
    }

    var picturesPage: some View {
        subPage("Pictures") {
            ForEach(pictures) { picture in
                LookCard {
                    AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                                  spacing: Look.Size.gap) {
                        thumbnail(picture, side: 64)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(picture.name)
                                .lookFont(.body)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            if picture.local {
                                Text("On this phone, sent from home Wi-Fi")
                                    .lookFont(.fine)
                                    .foregroundStyle(Look.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        DecryptButton("Remove") { remove(picture) }
                            .buttonStyle(.look(.plain, .small))
                            .accessibilityLabel("Remove \(picture.name)")
                    }
                }
            }
            if remainingSlots > 0 {
                DecryptButton(uploading ? "Sending…" : (staging ? "Saving…" : "Add")) {
                    showingPhotos = true
                }
                .buttonStyle(.look(.plain, wide: true))
                .disabled(uploading || staging)
                .accessibilityLabel(uploading ? "Sending"
                                    : (staging ? "Saving" : "Add photos"))
            }
            statusLine
        }
    }

    // MARK: - the assistant

    private func subPage<Content: View>(_ title: String,
                                        @ViewBuilder content: () -> Content)
        -> some View {
        VStack(spacing: 0) {
            top(title, back: true)
            ScrollView {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    content()
                }
                .padding(.horizontal, Look.Size.edge)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(tapAway)
                .disabled(landing.locksThePage)
            }
        }
    }

    var assistantPage: some View {
        subPage("Assistant") {
            // `fills`: the tiles share the width equally, so the usage
            // columns beneath sit under their own tile. Local beside Claude:
            // Claude on a `local:<tag>` model, drawn as its own tile.
            PhoneProviderSwitch(tools: ProviderChoice.offered(
                                    tools: board.tools,
                                    localModels: board.localModels,
                                    model: model),
                                installed: board.installed,
                                selected: ProviderChoice.shown(tool: tool, model: model),
                                fills: true,
                                pick: { picked in
                                    if let write = ProviderChoice.write(
                                        picked: picked, tool: tool, model: model,
                                        localModels: board.localModels) {
                                        tool = write.tool
                                        model = write.model
                                    }
                                })
            if ProviderChoice.shown(tool: tool, model: model) == ProviderChoice.local
                || !composerModels.isEmpty {
                modelPicker
            }
            if !board.effortOptions(for: tool, model: model).isEmpty {
                effortPicker
            }
            if !board.tools.isEmpty {
                ComposerUsageRow(tools: board.tools, selected: tool, bars: client.usage)
            }
        }
    }

    /// The models the chooser offers under the chosen tile.
    private var composerModels: [String] {
        ProviderChoice.models(shown: ProviderChoice.shown(tool: tool, model: model),
                              options: board.modelOptions(for: tool))
    }

    @ViewBuilder private var modelPicker: some View {
        LookChoiceRow("Model",
                      value: model.isEmpty ? "Default" : Board.modelLabel(model)) {
            // Under Local a card always names one of its models, and under
            // every other tile the local ones are Local's.
            if ProviderChoice.shown(tool: tool, model: model) != ProviderChoice.local {
                DecryptButton("Default") { model = "" }
            }
            ForEach(composerModels, id: \.self) { name in
                DecryptButton(Board.modelLabel(name)) { model = name }
            }
        }
        // The Mac's caveat under a local choice (`docs/local-model.md`).
        if board.isLocal(model), !board.localNote.isEmpty {
            Text(board.localNote)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var effortPicker: some View {
        LookChoiceRow("Effort", value: effort.isEmpty ? "Default" : effort) {
            DecryptButton("Default") { effort = "" }
            ForEach(board.effortOptions(for: tool, model: model), id: \.self) { level in
                DecryptButton(level) { effort = level }
            }
        }
    }

    // MARK: - every box

    var detailsPage: some View {
        subPage("Details") {
            // Absent, never inert: only where planning could start by itself.
            if board.dispatchEnabled && !offline && kind != "scout" {
                if board.startWhenPlannedSupported {
                    Toggle(isOn: $startWhenPlanned) {
                        Text("Start the work when the plan lands")
                            .lookFont(.body)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .tint(Look.accent.color(.dark, moreContrast: false))
                    .frame(minHeight: Look.Size.row)
                }
            }
            if board.scoutSupported {
                kindControl
            }
            LookField("Title", text: $title, hint: "One line naming the card",
                      mic: "composer.title")
            LookField("What it is", text: $summary,
                      hint: "A sentence or two on what this is",
                      many: true, mic: "composer.summary")
            LookField("Instructions", text: $prompt,
                      hint: "What the assistant should do",
                      many: true, mic: "composer.notes")
            projectPicker
            if let previous = revertProject { suggestionRow(previous) }
            // The objective stays independent of the chosen delivery area.
            if board.objectiveOnCreateSupported {
                LookField("Who benefits", text: $beneficiary,
                          hint: "Who this work is for", mic: "composer.beneficiary")
                LookField("What good it does", text: $intendedBenefit,
                          hint: "What good it should do for them",
                          many: true, mic: "composer.benefit")
                LookField("How you will know", text: $successCriterion,
                          hint: "One sentence you could check",
                          many: true, mic: "composer.criterion")
            }
            if board.areasSupported {
                label("Area")
                AreaGrid(selected: $area)
            }
            // The waits-on box, only against a Mac that takes the link and
            // only once a project is chosen: the choices are that project's
            // unfinished cards.
            if board.dependenciesSupported, !projectRoot.isEmpty {
                label("Waits on")
                ComposerDependencyPicker(selected: $blockedBy,
                                         root: projectRoot, cards: board.cards)
            }
            // **Absent, never inert** against an older Mac: a number set here
            // is stored from the start and the Mac's scorer leaves the card
            // alone.
            if board.prioritySupported {
                LookHowSoon(priority: $draftPriority)
            }
            helpers
            statusLine
        }
    }

    private func label(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private var helpers: some View {
        if !Specialists.parse(workflow).isEmpty {
            label("Expected helpers")
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 132), spacing: 8)],
                      alignment: .leading, spacing: 8) {
                ForEach(Specialists.parse(workflow), id: \.self) { stage in
                    HStack(alignment: .top, spacing: 6) {
                        if Specialists.face(for: stage).isEmpty {
                            StageMark(name: stage, active: false)
                        } else {
                            PixelMark(character: Specialists.face(for: stage),
                                      state: .sleep, size: 22)
                        }
                        Text(stage)
                            .lookFont(.fine)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                    }
                }
            }
        }
    }

    /// Build (`""`) or Scout (`"scout"`). Selection is never colour-alone.
    private var kindControl: some View {
        VStack(alignment: .leading, spacing: 4) {
            label("Kind")
                .accessibilityHidden(true)
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                kindChip("Build", selected: kind != "scout") { kind = "" }
                kindChip("Scout", selected: kind == "scout") { kind = "scout" }
            }
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Kind")
            .accessibilityValue(kind == "scout" ? "Scout" : "Build")
            Text(kind == "scout"
                 ? "Scout investigates and writes a report; nothing is built."
                 : "Build writes code; Scout investigates and writes a report.")
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func kindChip(_ title: String, selected: Bool,
                          _ action: @escaping () -> Void) -> some View {
        DecryptButton(action: action) {
            HStack(spacing: 6) {
                if selected {
                    Image(systemName: "checkmark").accessibilityHidden(true)
                }
                Text(title)
            }
        }
        .buttonStyle(.look(selected ? .main : .plain, .small))
        .accessibilityLabel(title)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    @ViewBuilder private func dictationNote(_ id: String) -> some View {
        if dictation.noteField == id, !dictation.note.isEmpty {
            Text(dictation.note)
                .lookFont(.detail)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}
