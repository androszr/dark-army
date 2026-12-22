import SwiftUI

/// The board's **Deploy** group on the phone, under Done (docs/deploy.md):
/// the Mac's `board.deploy`, drawn verbatim through `DeployRules`. Per
/// project, the cards merged to main but not yet on the remote, the other
/// changes, the newest deploy's line and **DEPLOY**; **DEPLOY ALL** above.
/// Both presses are armed, then confirmed — each ends in a push — and are
/// drawn only against a Mac whose board says `deploy_writable`.
struct PhoneDeployGroupView: View {
    @ObservedObject var client: PhoneClient
    /// The Board tab's project choice (`""` = all): the group shows that
    /// project only, as every column does, and DEPLOY ALL reaches only what
    /// is shown — the Mac's `DeployGroupView` rule.
    var activeProject: String = ""
    /// A card row's press: open that card, when the phone holds it.
    var onCard: (String) -> Void = { _ in }

    @State private var folded = false
    @State private var showAllReleases = false
    @State private var armed: String?
    @State private var sending = false
    @State private var report = ""
    @State private var refusals: [String: String] = [:]
    @State private var openOther: Set<String> = []

    private static let allKey = "\u{1}all"

    private var board: Board { client.snapshot.board }
    private var group: DeployGroup {
        var shown = board.deploy
        shown.projects = shown.projects.filter {
            BoardProjects.matches(project: $0.project, active: activeProject)
        }
        shown.releases = shown.releases.filter {
            BoardProjects.matches(project: $0.project, active: activeProject)
        }
        return shown
    }

    var body: some View {
        if group.available && !(group.projects.isEmpty && group.releases.isEmpty) {
            VStack(alignment: .leading, spacing: 8) {
                heading
                if !folded {
                    allPress
                    ForEach(group.projects) { project in
                        projectBlock(project)
                    }
                    releasesBlock
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .onChange(of: DeployRules.signature(group)) { _, _ in
                armed = nil
                refusals = [:]
            }
        }
    }

    private var heading: some View {
        let count = DeployRules.count(group)
        return DecryptButton { folded.toggle() } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Image(systemName: "chevron.down")
                        .font(Theme.mono(11, weight: .semibold))
                        .rotationEffect(.degrees(folded ? -90 : 0))
                        .foregroundStyle(Theme.faint)
                        .accessibilityHidden(true)
                    Text("\(DeployRules.title)  \(count)")
                        .font(Theme.prose(17, weight: .semibold))
                        .foregroundStyle(Theme.text)
                    Spacer()
                }
                if !folded {
                    Text(DeployRules.caption)
                        .font(Theme.prose(14))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .padding(.top, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(DeployRules.title), \(count) items, \(folded ? "folded" : "open")")
        .accessibilityHint(folded ? "Shows the items" : "Hides the items")
        .accessibilityAddTraits(.isHeader)
    }

    @ViewBuilder
    private var allPress: some View {
        let offered = DeployRules.offeredRoots(group)
        if board.deployWritable && !offered.isEmpty {
            let isArmed = armed == Self.allKey
            DecryptButton {
                press(Self.allKey)
            } label: {
                Text(DeployRules.allLabel(count: offered.count, armed: isArmed))
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(isArmed ? Theme.alarm : Theme.phosphor)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(sending)
        }
        if !report.isEmpty {
            Text(report)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Every finished deploy, newest first — the Mac's `releasesBlock`:
    /// version, project, age and the notes the run wrote.
    @ViewBuilder
    private var releasesBlock: some View {
        if !group.releases.isEmpty {
            let shown = showAllReleases ? group.releases
                : Array(group.releases.prefix(DeployRules.releasesShown))
            VStack(alignment: .leading, spacing: 8) {
                Text(DeployRules.releasesTitle.uppercased())
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(Theme.dim)
                    .tracking(0.6)
                    .accessibilityAddTraits(.isHeader)
                ForEach(shown) { release in
                    VStack(alignment: .leading, spacing: 3) {
                        Text(DeployRules.releaseLine(release,
                                                     now: Date().timeIntervalSince1970))
                            .font(Theme.mono(13, weight: .semibold))
                            .foregroundStyle(Theme.phosphorBright)
                        ForEach(Array(release.notes.enumerated()), id: \.offset) { _, note in
                            Text("• " + note)
                                .font(Theme.prose(14))
                                .foregroundStyle(Theme.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }
                if group.releases.count > DeployRules.releasesShown {
                    DecryptButton { showAllReleases.toggle() } label: {
                        Text(showAllReleases ? "show fewer"
                             : "show all \(group.releases.count)")
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.phosphor)
                            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.top, 4)
        }
    }

    @ViewBuilder
    private func projectBlock(_ project: DeployProject) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(project.project.isEmpty ? project.root : project.project)
                .font(Theme.mono(14, weight: .semibold))
                .foregroundStyle(Theme.phosphor)
            Text(DeployRules.remoteLine(project))
                .font(Theme.mono(12))
                .foregroundStyle(project.visibility == "public" ? Theme.amber : Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
            let version = DeployRules.versionLine(project)
            if !version.isEmpty {
                Text(version)
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
            }
            ForEach(project.cards, id: \.sha) { card in
                DecryptButton { onCard(card.id) } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(card.title)
                            .font(Theme.prose(15, weight: .semibold))
                            .foregroundStyle(Theme.text)
                            .multilineTextAlignment(.leading)
                        Spacer(minLength: 4)
                        Text("MERGED")
                            .font(Theme.mono(11, weight: .semibold))
                            .foregroundStyle(Theme.phosphor)
                    }
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(card.title), merged, not yet pushed")
            }
            if let other = DeployRules.otherLine(project) {
                let open = openOther.contains(project.root)
                DecryptButton {
                    if open { openOther.remove(project.root) } else { openOther.insert(project.root) }
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "chevron.right")
                            .font(Theme.mono(11, weight: .semibold))
                            .rotationEffect(.degrees(open ? 90 : 0))
                            .foregroundStyle(Theme.faint)
                            .accessibilityHidden(true)
                        Text(other)
                            .font(Theme.prose(14))
                            .foregroundStyle(Theme.muted)
                        Spacer()
                    }
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                if open {
                    ForEach(DeployRules.otherDetail(project), id: \.self) { line in
                        Text(line)
                            .font(Theme.mono(12))
                            .foregroundStyle(Theme.faint)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            if let line = DeployRules.runLine(project.run) {
                Text(line)
                    .font(Theme.mono(12, weight: .medium))
                    .foregroundStyle(color(DeployRules.runTone(project.run)))
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let url = DeployRules.checkURL(project.run) {
                Link(destination: url) {
                    Text(DeployRules.checkLinkLabel)
                        .font(Theme.mono(13, weight: .semibold))
                        .foregroundStyle(Theme.phosphor)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .frame(minWidth: 44, minHeight: 44)
                        .contentShape(Rectangle())
                }
            }
            if !project.heldRun.isEmpty && !project.heldNote.isEmpty {
                Text(project.heldNote)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            } else if !project.offered && !project.reason.isEmpty
                && !DeployRules.running(project.run) {
                Text(project.reason)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // Deploy first where an idle terminal is held: the press
            // closes it, and the line above says so.
            if DeployRules.deployBesideEnd(project) {
                deployPress(project)
            }
            if board.deployWritable && !project.heldRun.isEmpty {
                let endKey = "end:" + project.root
                let isArmed = armed == endKey
                DecryptButton {
                    endHeld(project, key: endKey)
                } label: {
                    Text(DeployRules.endHeldLabel(armed: isArmed))
                        .font(Theme.mono(13, weight: .semibold))
                        .foregroundStyle(isArmed ? Theme.alarm : Theme.phosphor)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .frame(minWidth: 44, minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(sending)
            }
            if !DeployRules.deployBesideEnd(project) {
                deployPress(project)
            }
            if let refusal = refusals[project.root], !refusal.isEmpty {
                Text(refusal)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Theme.corner).fill(Theme.card))
    }

    @ViewBuilder
    private func deployPress(_ project: DeployProject) -> some View {
        if board.deployWritable && project.offered {
            let isArmed = armed == project.root
            DecryptButton {
                press(project.root)
            } label: {
                Text(DeployRules.label(armed: isArmed))
                    .font(Theme.mono(13, weight: .semibold))
                    .foregroundStyle(isArmed ? Theme.alarm : Theme.phosphor)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(sending)
        }
    }

    private func color(_ tone: DeployRules.Tone) -> Color {
        switch tone {
        case .working: return Theme.amber
        case .good: return Theme.phosphor
        case .bad: return Theme.alarm
        case .quiet: return Theme.faint
        }
    }

    /// End that run: armed, then sent as `review_end` (the Mac re-checks the
    /// terminal's name when it fires). Never banked.
    private func endHeld(_ project: DeployProject, key: String) {
        guard armed == key else {
            armed = key
            return
        }
        armed = nil
        sending = true
        refusals[project.root] = ""
        let runId = project.heldRun
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.reviewEnd,
                                           fields: ["run_id": runId],
                                           scope: "deploy-end:\(project.root)")
            if !result.ok { refusals[project.root] = result.detail }
            sending = false
        }
    }

    /// Armed on the first press, sent on the second. Sent synchronously and
    /// never banked: a deploy opens a terminal and ends in a push, so it
    /// happens at the person's press or not at all.
    private func press(_ key: String) {
        guard armed == key else {
            armed = key
            return
        }
        armed = nil
        sending = true
        Task { @MainActor in
            let result: PhoneActionResult
            if key == Self.allKey {
                report = ""
                // Under a chosen project only the shown roots go, one per
                // line (the daemon's `roots` route); an older Mac ignores
                // the key and deploys every offered project, as before.
                let fields: [String: String] = activeProject.isEmpty ? [:]
                    : ["roots": DeployRules.offeredRoots(group).joined(separator: "\n")]
                result = await client.post(action: PhoneActions.deployAll,
                                           fields: fields,
                                           scope: "deploy:all")
                report = result.detail
            } else {
                refusals[key] = ""
                result = await client.post(action: PhoneActions.deployStart,
                                           fields: ["root": key],
                                           scope: "deploy:\(key)")
                if !result.ok { refusals[key] = result.detail }
            }
            sending = false
        }
    }
}

/// The board's **Live** group on the phone, under Deploy (docs/deploy.md
/// *Live*): the Mac's `board.live`, drawn verbatim through `LiveRules`. The
/// cards whose merge reached the remote, each for `days` days. Read-only:
/// Clear (`live_clear`) is loopback-only and rides neither phone tuple.
struct PhoneLiveGroupView: View {
    @ObservedObject var client: PhoneClient
    /// The Board tab's project choice (`""` = all), as every row obeys.
    var activeProject: String = ""
    /// A card row's press: open that card, when the phone holds it.
    var onCard: (String) -> Void = { _ in }

    @State private var folded = false

    private var live: LiveGroup { client.snapshot.board.live }
    private var shown: [LiveCard] {
        live.cards.filter {
            BoardProjects.matches(project: $0.project, active: activeProject)
        }
    }

    var body: some View {
        if live.available && !shown.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                heading
                if !folded {
                    ForEach(shown) { card in row(card) }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var heading: some View {
        DecryptButton { folded.toggle() } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Image(systemName: "chevron.down")
                        .font(Theme.mono(11, weight: .semibold))
                        .rotationEffect(.degrees(folded ? -90 : 0))
                        .foregroundStyle(Theme.faint)
                        .accessibilityHidden(true)
                    Text("\(LiveRules.title)  \(shown.count)")
                        .font(Theme.prose(17, weight: .semibold))
                        .foregroundStyle(Theme.text)
                    Spacer()
                }
                if !folded {
                    Text(LiveRules.phoneCaption(days: live.days))
                        .font(Theme.prose(14))
                        .foregroundStyle(Theme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .padding(.top, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(LiveRules.title), \(shown.count) cards, \(folded ? "folded" : "open")")
        .accessibilityHint(folded ? "Shows the cards" : "Hides the cards")
        .accessibilityAddTraits(.isHeader)
    }

    private func row(_ card: LiveCard) -> some View {
        DecryptButton { onCard(card.id) } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(card.title)
                        .font(Theme.prose(15, weight: .semibold))
                        .foregroundStyle(Theme.text)
                        .multilineTextAlignment(.leading)
                    Spacer(minLength: 4)
                    Text("LIVE")
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(Theme.phosphor)
                }
                Text(card.project + " · "
                     + LiveRules.age(card.deployedAt, now: Date().timeIntervalSince1970))
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("\(card.title), live, \(card.project)")
    }
}
