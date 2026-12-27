import SwiftUI

/// What the Ship panel lists as waiting to go out (docs/deploy.md), one card
/// for each project: the cards merged to main but not yet on the remote, the
/// other changes beside them, and **Ship**, which asks once before it goes
/// because it ends in a push. **Ship all** names every project it reaches.
/// Every fact and every word is the daemon's, `DeployRules`' or `ShipWords`';
/// this view derives nothing.
struct DeployGroupView: View {
    let client: DaemonClient
    /// Observed here, not handed a value: the panel's scroll keeps a card it
    /// already built, and this group must follow every frame.
    @ObservedObject var feed: BoardFeed
    /// The project rail's choice: the group shows the chosen projects only,
    /// as every column does, and Ship all reaches only what is shown.
    @ObservedObject var state: BoardState
    private var group: DeployGroup {
        var shown = feed.board.deploy
        // An older Mac, or none heard yet, offers nothing.
        guard shown.available else { return DeployGroup() }
        shown.projects = shown.projects.filter { state.showsProject($0.project) }
        shown.releases = shown.releases.filter { state.showsProject($0.project) }
        return shown
    }
    /// A card row's press: reveal that card on the board, when it is there.
    var onCard: (String) -> Void = { _ in }

    @State private var showAllReleases = false
    /// The one question open, by the id of the button it stands under.
    @State private var asked: LookAsk?
    /// The branch Review & merge is armed on, `root\nbranch`.
    @State private var armedBranch: String?
    @State private var sending = false
    @State private var openOther: Set<String> = []

    var body: some View {
        let group = group
        let offered = DeployRules.offeredRoots(group)
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            if group.available && group.projects.isEmpty {
                LookEmptyPage(symbol: "shippingbox", title: BoardShip.nothing,
                              detail: BoardShip.nothingDetail(days: feed.board.live.days))
                    .padding(.vertical, Look.Size.edge)
            }
            ForEach(group.projects) { project in
                block(project, in: group, offered: offered)
            }
            if offered.count > 1 {
                press("ship-all", ShipWords.all(offered.count), role: .plain) {
                    let named = group.projects.filter { offered.contains($0.root) }
                    let words = ShipWords.allQuestion(named)
                    return LookAsk(id: "ship-all", title: words.title,
                                   detail: words.detail + "\n" + BoardShip.road,
                                   act: "Ship all", keep: "Not yet",
                                   perform: unchanged { shipAll(offered) })
                }
            }
            ShipNote(key: ShipNote.report, notes: $state.shipNotes)
            releases(group)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        // What the question was asked about has changed, or where it goes.
        .onChange(of: DeployRules.signature(group)) { _, _ in putAway() }
        .onChange(of: group.projects.map(DeployRules.remoteLine)) { _, _ in putAway() }
    }

    private func putAway() {
        asked = nil
        armedBranch = nil
    }

    /// The press answers the question that was read: a question still fading
    /// after its project moved sends nothing.
    private func unchanged(_ act: @escaping () -> Void) -> () -> Void {
        let read = facts
        return { if facts == read { act() } }
    }

    private var facts: [String] {
        DeployRules.signature(group) + group.projects.map(DeployRules.remoteLine)
    }

    /// A button with its question under it. Opening one puts every other away.
    private func press(_ id: String, _ title: String, role: LookButtonStyle.Role,
                       symbol: String? = nil,
                       _ question: @escaping () -> LookAsk) -> some View {
        LookVerbButton(verb: LookVerb(id: id, title: title, symbol: symbol, role: role) {
            armedBranch = nil
            asked = question()
        }, wide: true)
            .disabled(sending)
            .lookAsk($asked.only(id))
    }

    // MARK: - One project

    private func block(_ project: DeployProject, in group: DeployGroup,
                       offered: [String]) -> some View {
        let last = group.releases.first { $0.root == project.root }?.version ?? ""
        return LookCard {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    ShipProjectTile(project: ShipWords.name(project))
                    Text(ShipWords.name(project))
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    Spacer(minLength: 4)
                    let version = DeployRules.versionLine(project)
                    if !version.isEmpty { LookTag(words: version) }
                }
                VStack(alignment: .leading, spacing: 2) {
                    fine(ShipWords.changes(project, since: last), Look.muted)
                    fine(DeployRules.remoteLine(project),
                         project.visibility == "public" ? Look.warning : Look.muted)
                }
                if !project.cards.isEmpty {
                    VStack(alignment: .leading, spacing: 0) {
                        // By card: cards that landed together share one commit.
                        ForEach(project.cards) { card in merged(card) }
                    }
                }
                other(project)
                run(project)
                verbs(project, offered: offered)
                if !project.branches.isEmpty {
                    DeployBranches(client: client, project: project, stacked: true,
                                   armed: $armedBranch, sending: $sending,
                                   notes: $state.shipNotes, onArm: { asked = nil })
                }
                ShipNote(key: project.root, notes: $state.shipNotes)
            }
        }
    }

    private func fine(_ words: String, _ ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func merged(_ card: DeployCard) -> some View {
        Button { onCard(card.id) } label: {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "checkmark")
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.accent)
                    .accessibilityHidden(true)
                Text(card.title)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(String(card.sha.prefix(7)))
                    .lookFont(.fine).monospaced()
                    .foregroundStyle(Look.muted)
            }
            .padding(.vertical, 5)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(card.title), merged, not yet out")
    }

    @ViewBuilder
    private func other(_ project: DeployProject) -> some View {
        if let words = DeployRules.otherLine(project) {
            let open = openOther.contains(project.root)
            ShipFold(words: words, open: open) {
                if open { openOther.remove(project.root) } else { openOther.insert(project.root) }
            }
            if open {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(DeployRules.otherDetail(project), id: \.self) { line in
                        Text(line)
                            .lookFont(.fine).monospaced()
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(.leading, 16)
            }
        }
    }

    /// The newest run in words, the check it links to, and why Ship waits.
    @ViewBuilder
    private func run(_ project: DeployProject) -> some View {
        if let words = DeployRules.runLine(project.run) {
            let tone = DeployRules.runTone(project.run)
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                if let symbol = Self.symbol(tone) {
                    Image(systemName: symbol).accessibilityHidden(true)
                }
                Text(words).fixedSize(horizontal: false, vertical: true)
                if tone == .working { LookCaret() }
            }
            .lookFont(.detail, .medium)
            .foregroundStyle(DeployBranches.color(tone))
        }
        if let url = DeployRules.checkURL(project.run) {
            Link(DeployRules.checkLinkLabel(project.run), destination: url)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.accent)
                .clickable()
        }
        if !project.heldRun.isEmpty && !project.heldNote.isEmpty {
            // The held run's own line (an older Mac sends none, and the
            // reason below says it): why, then End under it.
            fine(project.heldNote, Look.warning)
        } else if !project.offered && !project.reason.isEmpty
            && !DeployRules.running(project.run) {
            fine(project.reason, Look.muted)
        }
    }

    static func symbol(_ tone: DeployRules.Tone) -> String? {
        switch tone {
        case .good: return "checkmark"
        case .bad: return "exclamationmark.triangle.fill"
        case .working, .quiet: return nil
        }
    }

    @ViewBuilder
    private func verbs(_ project: DeployProject, offered: [String]) -> some View {
        if DeployRules.deployBesideEnd(project) { ship(project, offered: offered) }
        if !project.heldRun.isEmpty {
            let id = "end-" + project.root
            press(id, DeployRules.endHeldLabel(armed: false), role: .plain) {
                LookAsk(id: id, title: DeployRules.endHeldLabel(armed: true),
                        detail: project.heldNote, act: "End it", keep: "Keep it",
                        perform: unchanged { endHeld(project) })
            }
        }
        if !DeployRules.deployBesideEnd(project) { ship(project, offered: offered) }
    }

    @ViewBuilder
    private func ship(_ project: DeployProject, offered: [String]) -> some View {
        if project.offered {
            let id = "ship-" + project.root
            press(id, ShipWords.button(project),
                  role: ShipWords.filled(project.root, offered: offered) ? .main : .outlined,
                  symbol: "paperplane.fill") {
                let words = ShipWords.question(project)
                return LookAsk(id: id, title: words.title,
                               detail: words.detail + "\n" + BoardShip.road,
                               act: "Ship it", keep: "Not yet",
                               perform: unchanged { start(project.root) })
            }
        }
    }

    // MARK: - What went out

    /// Every finished release, newest first: its version, project, age and
    /// the notes the run wrote. Five shown, the rest behind "Show all".
    @ViewBuilder
    private func releases(_ group: DeployGroup) -> some View {
        if !group.releases.isEmpty {
            ShipHeading(words: DeployRules.releasesTitle)
            LookCard {
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(showAllReleases ? group.releases
                            : Array(group.releases.prefix(DeployRules.releasesShown))) { release in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(DeployRules.releaseLine(release,
                                                         now: Date().timeIntervalSince1970))
                                .lookFont(.detail, .semibold)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            ForEach(Array(release.notes.enumerated()), id: \.offset) { _, note in
                                fine("\u{2022} " + note, Look.muted)
                            }
                        }
                        .accessibilityElement(children: .combine)
                    }
                    if group.releases.count > DeployRules.releasesShown {
                        LookVerbButton(verb: LookVerb(
                            id: "releases",
                            title: showAllReleases ? "Show fewer"
                                : ShipWords.allReleases(group.releases.count),
                            role: .quiet) { showAllReleases.toggle() }, size: .small)
                    }
                }
            }
        }
    }

    // MARK: - The presses

    /// Ends the finished run whose open terminal holds the project's
    /// presses off; the next reading offers them again.
    private func endHeld(_ project: DeployProject) {
        sending = true
        state.shipNotes[project.root] = ""
        let runId = project.heldRun
        Task { @MainActor in
            let result = await client.reviewEnd(runId: runId)
            sending = false
            if !result.ok { state.shipNotes[project.root] = result.detail }
            await client.refresh()
        }
    }

    private func start(_ root: String) {
        sending = true
        state.shipNotes[root] = ""
        Task { @MainActor in
            let result = await client.deployStart(root: root)
            sending = false
            if !result.ok { state.shipNotes[root] = result.detail }
            await client.refresh()
        }
    }

    /// Always names the projects its question listed, so nothing the person
    /// was not told of can go.
    private func shipAll(_ offered: [String]) {
        sending = true
        state.shipNotes[ShipNote.report] = ""
        Task { @MainActor in
            let result = await client.deployAll(roots: offered)
            sending = false
            state.shipNotes[ShipNote.report] = result.detail.isEmpty ? nil : result.detail
            await client.refresh()
        }
    }
}

extension Binding where Value == LookAsk? {
    /// The question while it is this button's own, so it stands under it.
    @MainActor
    func only(_ id: String) -> Binding<LookAsk?> {
        Binding(get: { wrappedValue?.id == id ? wrappedValue : nil },
                set: { next in
                    if next != nil || wrappedValue?.id == id { wrappedValue = next }
                })
    }
}

/// The two letters that name a project in the panel's cards.
struct ShipProjectTile: View {
    let project: String

    var body: some View {
        Text(ProjectRailRules.monogram(project))
            .lookFont(.fine, .bold)
            .foregroundStyle(Look.text)
            .frame(width: 24, height: 20)
            .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(Look.raised))
            .accessibilityHidden(true)
    }
}

/// A heading between the panel's cards.
struct ShipHeading: View {
    let words: String

    var body: some View {
        Text(words)
            .lookFont(.strong)
            .foregroundStyle(Look.text)
            .padding(.top, 6)
            .accessibilityAddTraits(.isHeader)
    }
}

/// Words that open and close what stands under them.
struct ShipFold: View {
    let words: String
    let open: Bool
    var strong = false
    let press: () -> Void

    var body: some View {
        Button(action: press) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: "chevron.right")
                    .font(.system(size: 9, weight: .semibold))
                    .rotationEffect(.degrees(open ? 90 : 0))
                    .foregroundStyle(Look.muted)
                    .accessibilityHidden(true)
                Text(words)
                    .lookFont(strong ? .strong : .detail)
                    .foregroundStyle(strong ? Look.text : Look.muted)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityValue(open ? "open" : "folded")
    }
}

/// What a press in Ship, or on a branch in Done, came to. It is kept with the
/// board, so closing Ship or a new board never takes it away unread: its ×
/// or the next press for the same thing does.
struct ShipNote: View {
    static let report = "report"
    static let live = "live"
    let key: String
    @Binding var notes: [String: String]

    var body: some View {
        if let words = notes[key], !words.isEmpty {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(words)
                    .lookFont(.detail)
                    .foregroundStyle(key == Self.report || key == Self.live
                                     ? Look.text : Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                BoardLineClose(words: "Put this away") { notes[key] = nil }
            }
            .padding(.top, 4)
        }
    }
}

/// A project's branches no card owns, with the presses that merge them. Drawn
/// in Ship and at the end of Done; the questions are its holder's, so arming
/// one there puts the holder's other questions away.
struct DeployBranches: View {
    let client: DaemonClient
    let project: DeployProject
    /// A narrow place gives the words a row above the button.
    let stacked: Bool
    /// The branch the question is about, `root\nbranch`, or `root\n*`.
    @Binding var armed: String?
    @Binding var sending: Bool
    /// What a press came to (`BoardState.shipNotes`).
    @Binding var notes: [String: String]
    var onArm: () -> Void = {}

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            let across = stacked ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
                : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 8))
            across {
                Text(DeployRules.branchesHeading(project))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if DeployRules.mergeAllOffered(project) {
                    let allKey = project.root + "\n*"
                    let asked = armed == allKey
                    ArmedPress(title: DeployRules.mergeAllLabel(project, armed: asked),
                               armed: asked, disabled: sending,
                               onPress: {
                                   if asked { mergeAll(project.root) }
                                   else { armed = allKey; onArm() }
                               },
                               onCancel: { armed = nil })
                } else if !project.mergeQueue.isEmpty {
                    Button("Stop after this one") { mergeAllStop(project.root) }
                        .buttonStyle(.look(.quiet, .small))
                        .clickable()
                        .disabled(sending)
                }
            }
            .padding(.top, 6)
            if let line = DeployRules.mergeQueueLine(project) {
                Text(line)
                    .lookFont(.detail)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
            } else if !project.mergeAllNote.isEmpty {
                Text(project.mergeAllNote)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ShipNote(key: project.root + "\n*", notes: $notes)
            VStack(alignment: .leading, spacing: 0) {
                ForEach(project.branches) { branch in
                    let key = project.root + "\n" + branch.name
                    DeployBranchLine(
                        branch: branch, offered: project.mergeOffered, stacked: stacked,
                        armed: armed == key, sending: sending,
                        run: DeployRules.mergeRunLine(project.mergeRun, branch: branch.name),
                        runInk: Self.color(DeployRules.mergeRunTone(project.mergeRun)),
                        notes: $notes, noteKey: key,
                        arm: { armed = key; onArm() },
                        merge: { merge(project.root, branch.name) },
                        cancel: { armed = nil })
                }
            }
            if project.branchesMore > 0 {
                Text("and \(project.branchesMore) more")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
            }
            // A merged branch's run line stays while its row is gone.
            if !project.mergeRun.id.isEmpty,
               !project.branches.contains(where: { $0.name == project.mergeRun.branch }),
               let line = DeployRules.mergeRunLine(project.mergeRun, branch: project.mergeRun.branch) {
                Text("\(project.mergeRun.branch): \(line)")
                    .lookFont(.detail)
                    .foregroundStyle(Self.color(DeployRules.mergeRunTone(project.mergeRun)))
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !project.mergeOffered && !project.mergeReason.isEmpty
                && !DeployRules.running(project.mergeRun) {
                Text(project.mergeReason)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    static func color(_ tone: DeployRules.Tone) -> LookColor {
        switch tone {
        case .working: return Look.text
        case .good: return Look.accent
        case .bad: return Look.warning
        case .quiet: return Look.muted
        }
    }

    private func merge(_ root: String, _ branch: String) {
        let key = root + "\n" + branch
        armed = nil
        sending = true
        notes[key] = ""
        Task { @MainActor in
            let result = await client.branchMergeStart(root: root, branch: branch)
            sending = false
            if !result.ok { notes[key] = result.detail }
            await client.refresh()
        }
    }

    private func mergeAll(_ root: String) {
        let key = root + "\n*"
        armed = nil
        sending = true
        notes[key] = ""
        Task { @MainActor in
            let result = await client.branchMergeAll(root: root)
            sending = false
            if !result.ok { notes[key] = result.detail }
            await client.refresh()
        }
    }

    private func mergeAllStop(_ root: String) {
        sending = true
        Task { @MainActor in
            _ = await client.branchMergeAllStop(root: root)
            sending = false
            await client.refresh()
        }
    }
}

/// The branches no card owns at the end of the board's Done, one line each:
/// they wait for the same Review & merge the cards above them do. Ship shows
/// them too, beside what is already merged.
struct BoardBranches: View {
    let client: DaemonClient
    @ObservedObject var feed: BoardFeed
    @ObservedObject var state: BoardState
    let stacked: Bool

    @State private var armed: String?
    @State private var sending = false

    var body: some View {
        let count = BoardShip.branches(feed.board.deploy, shows: state.showsProject)
        if count > 0 {
            let projects = feed.board.deploy.projects.filter {
                state.showsProject($0.project) && !$0.branches.isEmpty
            }
            VStack(alignment: .leading, spacing: 2) {
                BoardTailHeading(words: "Branches with no card \u{00B7} \(count)",
                                 open: state.branchesOpen) { state.branchesOpen.toggle() }
                if state.branchesOpen {
                    ForEach(projects) { project in
                        VStack(alignment: .leading, spacing: 0) {
                            if state.singleProject == nil {
                                Text(project.project.isEmpty ? project.root : project.project)
                                    .lookFont(.detail, .semibold)
                                    .foregroundStyle(Look.muted)
                                    .padding(.top, 4)
                            }
                            DeployBranches(client: client, project: project, stacked: stacked,
                                           armed: $armed, sending: $sending, notes: $state.shipNotes)
                        }
                        .padding(.horizontal, 6)
                    }
                }
            }
            .padding(.bottom, 4)
            // What a question was asked about has moved: it goes.
            .onChange(of: projects.map { DeployRules.signature(DeployGroup(available: true, projects: [$0])) }) { _, _ in
                armed = nil
            }
        }
    }
}

/// One branch no card owns, on one line made of a card line's own parts
/// (`BoardLineRoom`, `BoardLineGround`): its last commit's words, then its
/// name and commits, and Review & merge. The question, the run and a refusal
/// stand under it, in the words' column.
struct DeployBranchLine: View {
    let branch: DeployBranch
    let offered: Bool
    /// The branch's name and the button on a row under its words.
    var stacked = false
    let armed: Bool
    let sending: Bool
    let run: String?
    let runInk: LookColor
    @Binding var notes: [String: String]
    let noteKey: String
    let arm: () -> Void
    let merge: () -> Void
    let cancel: () -> Void

    @State private var pointer = CardPointer()

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Group {
                if stacked { tall } else { wide }
            }
            .modifier(BoardLineGround(tall: stacked) { CardHoverFill(pointer: pointer, always: armed) })
            .onHover { pointer.note($0) }
            Group {
                if offered && armed {
                    HStack(spacing: 8) {
                        Spacer(minLength: 0)
                        button("Cancel", role: .plain, cancel)
                        button(DeployRules.mergeLabel(armed: true), merge)
                    }
                    .padding(.trailing, 6)
                }
                if let run { note(run, ink: runInk) }
                ShipNote(key: noteKey, notes: $notes)
                    .padding(.leading, 38)
                    .padding(.trailing, 6)
            }
            .padding(.vertical, 3)
        }
    }

    private var symbol: some View {
        Image(systemName: "arrow.triangle.branch")
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .frame(width: 24)
            .accessibilityHidden(true)
    }

    private var title: some View {
        Text(DeployRules.branchTitle(branch))
            .lookFont(.body, .semibold)
            .foregroundStyle(Look.text)
            .lineLimit(1)
            .truncationMode(.tail)
    }

    /// Cut in the middle, so the number of commits stays.
    private var quiet: some View {
        Text(DeployRules.branchQuiet(branch))
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .lineLimit(1)
            .truncationMode(.middle)
    }

    private func told<Words: View>(_ words: Words) -> some View {
        words
            .contentShape(Rectangle())
            .help(DeployRules.branchWhole(branch))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Not merged, " + DeployRules.branchWhole(branch)
                .replacingOccurrences(of: "\n", with: ", "))
    }

    private var tall: some View {
        HStack(alignment: .top, spacing: 6) {
            symbol.padding(.top, 3)
            VStack(alignment: .leading, spacing: 3) {
                told(VStack(alignment: .leading, spacing: 1) { title; quiet }
                    .frame(maxWidth: .infinity, alignment: .leading))
                if offered, !armed { button(DeployRules.mergeLabel(armed: false), arm) }
            }
        }
        .padding(.vertical, 3)
    }

    private var wide: some View {
        HStack(spacing: 8) {
            symbol
            told(BoardLineRoom(stateAlignment: .trailing) { title } middle: {} state: { quiet })
            if offered {
                HStack(spacing: 0) {
                    Spacer(minLength: 0)
                    if !armed { button(DeployRules.mergeLabel(armed: false), arm) }
                }
                .frame(minWidth: 0, idealWidth: BoardCardView.verbColumn,
                       maxWidth: BoardCardView.verbColumn, alignment: .trailing)
            }
        }
    }

    private func button(_ title: String, role: LookButtonStyle.Role = .outlined,
                        _ press: @escaping () -> Void) -> some View {
        LookVerbButton(verb: LookVerb(
            id: "branch:\(branch.name):\(title)", title: title, role: role,
            spoken: title + ", " + DeployRules.branchTitle(branch), action: press),
            size: .small)
            .fixedSize()
            .disabled(sending)
    }

    private func note<Ink: ShapeStyle>(_ words: String, ink: Ink) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.leading, 38)
            .padding(.trailing, 6)
    }
}

/// An armed-then-confirmed press and its Cancel: the first press arms (the
/// title turns into the confirming question), the second fires.
private struct ArmedPress: View {
    let title: String
    let armed: Bool
    let disabled: Bool
    let onPress: () -> Void
    let onCancel: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            Button(title, action: onPress)
                .buttonStyle(.look(.outlined, .small))
                .clickable()
                .disabled(disabled)
            if armed {
                Button("Cancel", action: onCancel)
                    .buttonStyle(.look(.quiet, .small))
                    .clickable()
            }
        }
    }
}
