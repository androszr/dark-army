import SwiftUI

/// What a project's Ship would send, and what is already live
/// (`docs/deploy.md`). Every press asks once, then goes at once: it opens a
/// terminal on the Mac, so it is never written into the phone's queue.
struct ShipView: View {
    @ObservedObject var client: PhoneClient
    let activeProject: String
    /// A project's root to open with its question, for a test or a picture.
    var asking = ""
    let onCard: (String) -> Void

    @State private var ask: LookAsk?
    /// The id of the press that is out; "" when none is.
    @State private var sending = ""
    @State private var report = ""
    @State private var refusals: [String: String] = [:]
    /// The projects whose other changes are unfolded.
    @State private var openOther: Set<String> = []
    /// The release whose notes are open on their own page.
    @State private var releaseId: String?
    /// Every release listed, past the newest few.
    @State private var allReleases = false

    private var board: Board { client.snapshot.board }

    static func group(_ board: Board, project: String) -> DeployGroup {
        var shown = board.deploy
        shown.projects = shown.projects.filter {
            BoardProjects.matches(project: $0.project, active: project)
        }
        shown.releases = shown.releases.filter {
            BoardProjects.matches(project: $0.project, active: project)
        }
        return shown
    }

    static func rowDetail(_ group: DeployGroup, live: Bool) -> String {
        ShipWords.rowDetail(
            merged: group.projects.reduce(0) { $0 + $1.cards.count },
            other: group.projects.contains { DeployRules.otherLine($0) != nil },
            live: live)
    }

    static func live(_ board: Board, project: String) -> [LiveCard] {
        guard board.live.available else { return [] }
        return board.live.cards.filter {
            BoardProjects.matches(project: $0.project, active: project)
        }
    }

    private var group: DeployGroup { Self.group(board, project: activeProject) }

    var body: some View {
        let group = group
        let live = Self.live(board, project: activeProject)
        BoardPageFrame(title: ShipWords.title,
                       detail: Self.rowDetail(group, live: !live.isEmpty),
                       screen: "ship") {
            if group.available {
                ForEach(group.projects) { project in block(project, in: group) }
                all(group)
            }
            if !report.isEmpty { fine(report, Look.muted) }
            releases(group)
            if !live.isEmpty {
                head(LiveRules.title)
                ForEach(live) { card in
                    LookRow(symbol: "globe", title: card.title,
                            detail: card.project + " \u{00B7} "
                                + LiveRules.age(card.deployedAt,
                                                now: Date().timeIntervalSince1970),
                            opens: { onCard(card.id) })
                }
            }
        } bottom: {
            EmptyView()
        }
        .lookAsk($ask)
        .navigationDestination(item: $releaseId) { id in notes(id) }
        .onAppear {
            if let one = group.projects.first(where: { $0.root == asking }) {
                confirm(one)
            }
        }
        .onChange(of: DeployRules.signature(group)) { _, _ in
            // What the question was asked about has changed.
            ask = nil
            refusals = [:]
        }
        // Where it goes is in the question too.
        .onChange(of: group.projects.map(DeployRules.remoteLine)) { _, _ in
            ask = nil
        }
    }

    private func head(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .padding(.top, 8)
            .accessibilityAddTraits(.isHeader)
    }

    private func fine(_ words: String, _ ink: LookColor) -> some View {
        Text(words)
            .lookFont(.fine)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func button(_ id: String, _ title: String, main: Bool,
                        action: @escaping () -> Void) -> some View {
        LookVerbButton(verb: LookVerb(id: id, title: sending == id ? "Sending…" : title,
                                      symbol: main ? "paperplane.fill" : nil,
                                      role: main ? .main : .plain, action: action),
                       wide: true)
            .disabled(!sending.isEmpty)
    }

    @ViewBuilder
    private func all(_ group: DeployGroup) -> some View {
        let offered = DeployRules.offeredRoots(group)
        if board.deployWritable && offered.count > 1 {
            button("ship-all", ShipWords.all(offered.count), main: false) {
                let projects = group.projects.filter { offered.contains($0.root) }
                let words = ShipWords.allQuestion(projects)
                ask = LookAsk(id: "ship-all", title: words.title, detail: words.detail,
                              act: "Ship all", keep: "Not yet") { shipAll(offered) }
            }
        }
    }

    private func block(_ project: DeployProject, in group: DeployGroup) -> some View {
        let version = group.releases.first { $0.root == project.root }?.version ?? ""
        return LookCard {
            VStack(alignment: .leading, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(ShipWords.name(project))
                        .lookFont(.lead)
                        .foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    fine(ShipWords.changes(project, since: version), Look.muted)
                    fine(DeployRules.remoteLine(project),
                         project.visibility == "public" ? Look.warning : Look.muted)
                }
                ForEach(project.cards, id: \.sha) { card in
                    DecryptButton { onCard(card.id) } label: {
                        HStack(spacing: 8) {
                            Image(systemName: "checkmark")
                                .foregroundStyle(Look.accent)
                                .accessibilityHidden(true)
                            Text(card.title)
                                .foregroundStyle(Look.text)
                                .multilineTextAlignment(.leading)
                        }
                        .lookFont(.body)
                        .frame(maxWidth: .infinity, minHeight: Look.Size.target,
                               alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("\(card.title), merged, not yet out")
                }
                if let other = DeployRules.otherLine(project) {
                    let open = openOther.contains(project.root)
                    DecryptButton {
                        if open { openOther.remove(project.root) }
                        else { openOther.insert(project.root) }
                    } label: {
                        HStack(spacing: 8) {
                            fine(other, Look.muted)
                            Spacer(minLength: 0)
                            Image(systemName: open ? "chevron.up" : "chevron.down")
                                .foregroundStyle(Look.muted)
                                .accessibilityHidden(true)
                        }
                        .frame(maxWidth: .infinity, minHeight: Look.Size.target,
                               alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityValue(open ? "unfolded" : "folded")
                    if open {
                        ForEach(DeployRules.otherDetail(project), id: \.self) { line in
                            fine(line, Look.muted)
                        }
                    }
                }
                state(project)
                presses(project)
                if let refusal = refusals[project.root], !refusal.isEmpty {
                    fine(refusal, Look.warning)
                }
            }
        }
    }

    @ViewBuilder
    private func state(_ project: DeployProject) -> some View {
        if let line = DeployRules.runLine(project.run) {
            fine(line, ink(DeployRules.runTone(project.run)))
        }
        if let url = DeployRules.checkURL(project.run) {
            Link(destination: url) {
                Text(DeployRules.checkLinkLabel(project.run))
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.accent)
                    .frame(maxWidth: .infinity, minHeight: Look.Size.target,
                           alignment: .leading)
                    .contentShape(Rectangle())
            }
        }
        if !project.heldRun.isEmpty && !project.heldNote.isEmpty {
            fine(project.heldNote, Look.warning)
        } else if !project.offered && !project.reason.isEmpty
            && !DeployRules.running(project.run) {
            fine(project.reason, Look.muted)
        }
    }

    @ViewBuilder
    private func presses(_ project: DeployProject) -> some View {
        if DeployRules.deployBesideEnd(project) { ship(project) }
        if board.deployWritable && !project.heldRun.isEmpty {
            button("ship-end-\(project.root)",
                   DeployRules.endHeldLabel(armed: false), main: false) {
                ask = LookAsk(id: "end-\(project.root)",
                              title: "End the held run?",
                              detail: project.heldNote,
                              act: "End it", keep: "Keep it") { end(project) }
            }
        }
        if !DeployRules.deployBesideEnd(project) { ship(project) }
    }

    @ViewBuilder
    private func ship(_ project: DeployProject) -> some View {
        if board.deployWritable && project.offered {
            button("ship-\(project.root)", ShipWords.button(project),
                   main: ShipWords.filled(project.root,
                                          offered: DeployRules.offeredRoots(group))) {
                confirm(project)
            }
        }
    }

    private func confirm(_ project: DeployProject) {
        let words = ShipWords.question(project)
        ask = LookAsk(id: "ship-\(project.root)", title: words.title,
                      detail: words.detail, act: "Ship it",
                      keep: "Not yet") { start(project.root) }
    }

    private func notes(_ id: String) -> some View {
        let release = group.releases.first { $0.id == id }
        return BoardPageFrame(title: release.map(ShipWords.release) ?? "",
                              screen: "ship") {
            ForEach(Array((release?.notes ?? []).enumerated()), id: \.offset) { _, note in
                fine("\u{2022} " + note, Look.muted)
            }
        } bottom: {
            EmptyView()
        }
    }

    @ViewBuilder
    private func releases(_ group: DeployGroup) -> some View {
        if !group.releases.isEmpty {
            head(DeployRules.releasesTitle)
            ForEach(allReleases ? group.releases
                    : Array(group.releases.prefix(DeployRules.releasesShown))) { release in
                LookRow(symbol: "globe", title: ShipWords.release(release),
                        detail: LiveRules.age(release.at,
                                              now: Date().timeIntervalSince1970)
                            + " \u{00B7} " + ShipWords.notes(release.notes.count),
                        opens: { releaseId = release.id })
            }
            if !allReleases && group.releases.count > DeployRules.releasesShown {
                LookRow(symbol: "ellipsis",
                        title: ShipWords.allReleases(group.releases.count),
                        detail: "", opens: { allReleases = true })
            }
        }
    }

    private func ink(_ tone: DeployRules.Tone) -> LookColor {
        switch tone {
        case .working: return Look.warning
        case .good: return Look.accent
        case .bad: return Look.needsYou
        case .quiet: return Look.muted
        }
    }

    private func start(_ root: String) {
        sending = "ship-\(root)"
        refusals[root] = ""
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.deployStart,
                                           fields: ["root": root], scope: "deploy:\(root)")
            if !result.ok { refusals[root] = result.detail }
            sending = ""
        }
    }

    /// Always names the roots the question was asked about, so nothing the
    /// person was not told of can go.
    private func shipAll(_ offered: [String]) {
        sending = "ship-all"
        report = ""
        let fields = ["roots": offered.joined(separator: "\n")]
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.deployAll,
                                           fields: fields, scope: "deploy:all")
            report = result.detail
            sending = ""
        }
    }

    private func end(_ project: DeployProject) {
        sending = "ship-end-\(project.root)"
        refusals[project.root] = ""
        let run = project.heldRun
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.reviewEnd,
                                           fields: ["run_id": run],
                                           scope: "deploy-end:\(project.root)")
            if !result.ok { refusals[project.root] = result.detail }
            sending = ""
        }
    }
}
