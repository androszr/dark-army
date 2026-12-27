import SwiftUI

/// The board's **Deploy** group, under Done (docs/deploy.md): per project,
/// the cards merged to main but not yet on the remote, the other changes
/// beside them, and **DEPLOY** — armed, then confirmed, because it ends in
/// a push. **DEPLOY ALL** presses every offered project. Every fact and
/// every word is the daemon's or `DeployRules`'; this view derives nothing.
struct DeployGroupView: View {
    let client: DaemonClient
    /// Observed here, not handed a value: the board's lazy stack keeps a
    /// row it already built, and this group must follow every frame.
    @ObservedObject var feed: BoardFeed
    /// The project rail's choice: the group shows the chosen projects only,
    /// as every column does, and DEPLOY ALL reaches only what is shown.
    @ObservedObject var state: BoardState
    private var group: DeployGroup {
        var shown = feed.board.deploy
        shown.projects = shown.projects.filter { state.showsProject($0.project) }
        shown.releases = shown.releases.filter { state.showsProject($0.project) }
        return shown
    }
    /// A card row's press: reveal that card on the board, when it is there.
    var onCard: (String) -> Void = { _ in }

    @State private var folded = false
    @State private var showAllReleases = false
    @State private var armedRoot: String?
    /// The branch REVIEW & MERGE is armed on, `root\nbranch`.
    @State private var armedBranch: String?
    @State private var allArmed = false
    /// The root whose "End that run" is armed.
    @State private var armedEnd: String?
    @State private var sending = false
    @State private var openOther: Set<String> = []

    var body: some View {
        if group.available && !(group.projects.isEmpty && group.releases.isEmpty) {
            VStack(alignment: .leading, spacing: 0) {
                heading
                if !folded {
                    ForEach(group.projects) { project in
                        projectBlock(project)
                    }
                    releasesBlock
                }
                Rectangle().fill(Theme.hair).frame(height: 1)
            }
            .padding(.bottom, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .onChange(of: DeployRules.signature(group)) { _, _ in
                armedRoot = nil
                armedBranch = nil
                allArmed = false
                armedEnd = nil
            }
        }
    }

    private var heading: some View {
        let count = DeployRules.count(group)
        let offered = DeployRules.offeredRoots(group)
        return VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 6) {
                Image(systemName: "chevron.down")
                    .font(.system(size: 8, weight: .semibold))
                    .rotationEffect(.degrees(folded ? -90 : 0))
                    .foregroundStyle(Theme.subtle)
                    .accessibilityHidden(true)
                Text("\(DeployRules.title)  \(count)")
                    .font(Theme.prose(11, weight: .semibold))
                    .foregroundStyle(Theme.text)
                Spacer()
            }
            .contentShape(Rectangle())
            .onTapGesture { folded.toggle() }
            .clickable()
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(DeployRules.title), \(count) items, "
                                + (folded ? "folded" : "open"))
            .accessibilityAddTraits([.isHeader, .isButton])
            .accessibilityAction { folded.toggle() }
            Text(DeployRules.caption)
                .font(Theme.prose(10))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            if !folded && !offered.isEmpty {
                ArmedPress(title: DeployRules.allLabel(count: offered.count, armed: allArmed),
                           armed: allArmed, disabled: sending,
                           onPress: {
                               if allArmed { deployAll() } else { allArmed = true; armedRoot = nil; armedBranch = nil; armedEnd = nil }
                           },
                           onCancel: { allArmed = false })
                .padding(.top, 10)
            }
            ShipNote(key: ShipNote.report, notes: $state.shipNotes)
        }
        .padding(.horizontal, 12)
        .padding(.top, 8)
        .padding(.bottom, 6)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(Theme.bar)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    /// Every finished deploy, newest first: its version, project, age and
    /// the notes the run wrote. Five shown, the rest behind "show all".
    @ViewBuilder
    private var releasesBlock: some View {
        if !group.releases.isEmpty {
            let shown = showAllReleases ? group.releases
                : Array(group.releases.prefix(DeployRules.releasesShown))
            VStack(alignment: .leading, spacing: 6) {
                Text(DeployRules.releasesTitle.uppercased())
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(Theme.dim)
                    .tracking(0.6)
                    .accessibilityAddTraits(.isHeader)
                ForEach(shown) { release in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(DeployRules.releaseLine(release,
                                                     now: Date().timeIntervalSince1970))
                            .font(Theme.mono(10, weight: .semibold))
                            .foregroundStyle(Theme.phosphorBright)
                        ForEach(Array(release.notes.enumerated()), id: \.offset) { _, note in
                            Text("• " + note)
                                .font(Theme.prose(10))
                                .foregroundStyle(Theme.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }
                if group.releases.count > DeployRules.releasesShown {
                    Button(showAllReleases ? "show fewer"
                           : "show all \(group.releases.count)") {
                        showAllReleases.toggle()
                    }
                    .buttonStyle(.plain)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.phosphor)
                    .clickable()
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private func projectBlock(_ project: DeployProject) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(project.project.isEmpty ? project.root : project.project)
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                Text(DeployRules.remoteLine(project))
                    .font(Theme.mono(10))
                    .foregroundStyle(project.visibility == "public"
                                     ? Theme.amber : Theme.faint)
                    .lineLimit(1)
                    .truncationMode(.middle)
                let version = DeployRules.versionLine(project)
                if !version.isEmpty {
                    Text(version)
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(Theme.phosphor)
                        .padding(.horizontal, 4)
                        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
                        .lineLimit(1)
                }
                Spacer()
                if !DeployRules.deployBesideEnd(project) {
                    deployButton(project)
                }
            }
            // By card: cards that landed together share one commit.
            ForEach(project.cards) { card in
                Button { onCard(card.id) } label: {
                    HStack(spacing: 8) {
                        Text(String(card.sha.prefix(7)))
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                        Text(card.title)
                            .font(Theme.prose(12, weight: .semibold))
                            .foregroundStyle(Theme.text)
                            .lineLimit(1)
                        Spacer()
                        Text("MERGED")
                            .font(Theme.mono(9, weight: .semibold))
                            .foregroundStyle(Theme.phosphor)
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("\(card.title), merged, not yet pushed")
            }
            if let other = DeployRules.otherLine(project) {
                let open = openOther.contains(project.root)
                Button {
                    if open { openOther.remove(project.root) } else { openOther.insert(project.root) }
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "chevron.right")
                            .font(.system(size: 8, weight: .semibold))
                            .rotationEffect(.degrees(open ? 90 : 0))
                            .foregroundStyle(Theme.subtle)
                        Text(other)
                            .font(Theme.prose(12))
                            .foregroundStyle(Theme.muted)
                        Spacer()
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                if open {
                    ForEach(DeployRules.otherDetail(project), id: \.self) { line in
                        Text(line)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .lineLimit(1)
                            .padding(.leading, 14)
                    }
                }
            }
            if let line = DeployRules.runLine(project.run) {
                Text(line)
                    .font(Theme.mono(10, weight: .medium))
                    .foregroundStyle(DeployBranches.color(DeployRules.runTone(project.run)))
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let url = DeployRules.checkURL(project.run) {
                Link(DeployRules.checkLinkLabel(project.run), destination: url)
                    .font(Theme.mono(10, weight: .medium))
                    .foregroundStyle(Theme.phosphor)
                    .clickable()
            }
            if !project.heldRun.isEmpty && !project.heldNote.isEmpty {
                // The held run's own line (an older Mac sends none, and the
                // reason below says it): why, then End beside it.
                Text(project.heldNote)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            } else if !project.offered && !project.reason.isEmpty
                && !DeployRules.running(project.run) {
                Text(project.reason)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if DeployRules.deployBesideEnd(project) {
                HStack(spacing: 12) {
                    deployButton(project)
                    endHeldButton(project)
                }
            } else if !project.heldRun.isEmpty {
                endHeldButton(project)
            }
            if !project.branches.isEmpty {
                DeployBranches(client: client, project: project, stacked: true,
                               armed: $armedBranch, sending: $sending, notes: $state.shipNotes,
                               onArm: { armedRoot = nil; allArmed = false; armedEnd = nil })
            }
            ShipNote(key: project.root, notes: $state.shipNotes)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair.opacity(0.5)).frame(height: 1)
        }
    }

    /// Ends the finished run whose open terminal holds the project's
    /// presses off; the next reading offers them again.
    private func endHeldButton(_ project: DeployProject) -> some View {
        let armed = armedEnd == project.root
        return ArmedPress(title: DeployRules.endHeldLabel(armed: armed),
                          armed: armed, disabled: sending,
                          onPress: {
                              if armed { endHeld(project) }
                              else { armedEnd = project.root; armedRoot = nil; armedBranch = nil; allArmed = false }
                          },
                          onCancel: { armedEnd = nil })
    }

    private func endHeld(_ project: DeployProject) {
        armedEnd = nil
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

    @ViewBuilder
    private func deployButton(_ project: DeployProject) -> some View {
        if project.offered {
            let armed = armedRoot == project.root
            ArmedPress(title: DeployRules.label(armed: armed), armed: armed,
                       disabled: sending,
                       onPress: {
                           if armed { deploy(project.root) } else { armedRoot = project.root; allArmed = false; armedBranch = nil; armedEnd = nil }
                       },
                       onCancel: { armedRoot = nil })
        }
    }

    private func deploy(_ root: String) {
        armedRoot = nil
        sending = true
        state.shipNotes[root] = ""
        Task { @MainActor in
            let result = await client.deployStart(root: root)
            sending = false
            if !result.ok { state.shipNotes[root] = result.detail }
            await client.refresh()
        }
    }

    private func deployAll() {
        allArmed = false
        sending = true
        state.shipNotes[ShipNote.report] = ""
        Task { @MainActor in
            let result = await client.deployAll(
                roots: state.projectFilter.isEmpty ? nil : DeployRules.offeredRoots(group))
            sending = false
            state.shipNotes[ShipNote.report] = result.detail
            await client.refresh()
        }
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
