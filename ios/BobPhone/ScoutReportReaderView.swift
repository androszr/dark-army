import SwiftUI

/// One scout report opened on the phone: the title (drawn in the body — a
/// bar title cannot wrap), the answer block as labelled lines, then the rest
/// through the same renderer the card screen uses. The text is fetched when
/// this screen appears and at no other time — never on the poll, the
/// background refresh or the widget. The header's labels come from
/// `ScoutReportHeader`, byte-pinned with the Mac; the layout takes pairs and
/// a body, so the manual-check reader can draw the same way.
struct ScoutReportReaderView: View {
    @ObservedObject var client: PhoneClient
    let row: ScoutReportRow

    @State private var report: ScoutReportBody?
    @State private var detail = ""
    /// The card screen, pushed by Open card (R1).
    @State private var showCard = false
    /// A pull is out: the chatter line says so (every pull talks).
    @State private var pulling = false
    /// What the last Promote / File as card press answered.
    @State private var actionNote = ""
    @State private var promoting = false
    @State private var promoted = false
    /// The follow-up armed for a second press, the ones filed, and each
    /// one's create token (a retried press is the same create).
    @State private var armedFollowUp: String?
    @State private var filedFollowUps: Set<String> = []
    @State private var followUpTokens: [String: String] = [:]
    @State private var filingFollowUp: String?

    /// The card this report is attached to, if the Mac's board still lists it.
    private var card: BoardCard? {
        guard !row.cardId.isEmpty else { return nil }
        return client.snapshot.board.cards.first { $0.id == row.cardId }
    }

    /// Promote, where the card screen offers it: a done scout with its
    /// report, against a Mac that takes `board_promote` from a phone.
    private var canPromote: Bool {
        guard let card else { return false }
        return client.snapshot.board.promoteSupported && card.isScout
            && !card.reportPath.isEmpty && card.column == "done"
    }

    private var title: String {
        if let report, !report.title.isEmpty { return report.title }
        return row.displayTitle
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if pulling {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                Text(title)
                    .font(Theme.mono(15, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !meta.isEmpty {
                    Text(meta)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
                content
                actions
                Text(report.map { $0.path.isEmpty ? row.path : $0.path } ?? row.path)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Theme.bg)
        .navigationTitle("report")
        .decryptSurface("ScoutReportReaderView")
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(Theme.bar, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .navigationDestination(isPresented: $showCard) {
            if let card { PhoneCardDetailView(seed: card, client: client) }
        }
        .task { await load() }
        // Pull to refresh (R5): the body is read again; a failed read keeps
        // the one on screen.
        .refreshable {
            PhoneAnalytics.shared.pulled()
            pulling = true
            await load(force: true)
            pulling = false
        }
        .tint(Theme.phosphor)
    }

    /// Open card, Promote and a note for what a press answered.
    @ViewBuilder
    private var actions: some View {
        VStack(alignment: .leading, spacing: 10) {
            if card != nil {
                DecryptButton("Open card") { showCard = true }
                    .buttonStyle(AlarmOutline())
                    .accessibilityLabel("Open this report's card")
            }
            if canPromote {
                DecryptButton(promoted ? "Promoted" : (promoting ? "Promoting…" : "Promote to a build card")) {
                    pressPromote()
                }
                .buttonStyle(AlarmOutline())
                .disabled(promoting || promoted)
                .accessibilityLabel("Promote this report to a build card")
            }
            if !actionNote.isEmpty {
                Text(actionNote)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// `board_promote` on the live card, the card screen's own press.
    private func pressPromote() {
        guard let card else { return }
        promoting = true
        Task {
            let result = await client.post(action: PhoneActions.boardPromote,
                                           fields: ["card_id": card.id])
            promoting = false
            if result.ok { promoted = true; actionNote = "" } else { actionNote = result.detail }
        }
    }

    /// File as card (R6): the first press arms and the inline pair under the
    /// line (`followUpConfirm`, UI audit B2) is the second, which creates a
    /// Prep card in the report's project through `board_create`.
    private func pressFollowUp(_ line: String) {
        let step = ScoutFollowUp.press(armed: armedFollowUp, line: line)
        armedFollowUp = step.armed
        guard step.confirmed, filingFollowUp == nil, let report else { return }
        let token = followUpTokens[line]
            ?? UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        followUpTokens[line] = token
        let notes = ScoutFollowUp.notes(line: line, path: report.path.isEmpty ? row.path : report.path)
        var fields = [
            "title": ScoutFollowUp.title(line),
            "summary": notes,
            "prompt": notes,
            "tool": "",
            "column_name": "prep",
            "create_token": token,
        ]
        let project = report.project.isEmpty ? row.project : report.project
        let root = report.root.isEmpty ? row.root : report.root
        if !project.isEmpty { fields["project"] = project }
        if !root.isEmpty { fields["root"] = root }
        filingFollowUp = line
        Task {
            let result = await client.post(action: PhoneActions.boardCreate, fields: fields)
            filingFollowUp = nil
            if result.ok { filedFollowUps.insert(line); actionNote = "" } else { actionNote = result.detail }
        }
    }

    private func followUpLabel(_ line: String) -> String {
        if filedFollowUps.contains(line) { return "FILED IN PREP" }
        if filingFollowUp == line { return "Filing…" }
        return "File as card"
    }

    /// The armed follow-up's inline pair (UI audit B2): the question, then
    /// Cancel and File side by side under the line, while the arming button
    /// goes inert — never a second press on the same spot.
    private func followUpConfirm(_ line: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("File this as a card in Prep?")
                .font(Theme.Text.meta.prose(.medium))
                .foregroundStyle(Theme.attention)
            HStack(spacing: 12) {
                DecryptButton("Cancel") { armedFollowUp = nil }
                    .buttonStyle(AlarmOutline(variant: .quiet))
                    .frame(maxWidth: .infinity)
                DecryptButton("File") { pressFollowUp(line) }
                    .buttonStyle(AlarmOutline(variant: .primary))
                    .frame(maxWidth: .infinity)
                    .accessibilityLabel("File this follow-up as a card in Prep")
            }
        }
    }

    private var meta: String {
        [row.project, row.dateLine].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    @ViewBuilder
    private var content: some View {
        if let report {
            if report.available {
                let lines = ScoutReportHeader.rows(report.header)
                if !lines.isEmpty {
                    VStack(alignment: .leading, spacing: 6) {
                        ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                            VStack(alignment: .leading, spacing: 1) {
                                Text(line.label)
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.faint)
                                Text(line.value)
                                    .font(Theme.mono(12, weight: line.label == "Verdict"
                                                     ? .semibold : .regular))
                                    .foregroundStyle(line.label == "Verdict"
                                                     ? Theme.phosphorBright : Theme.phosphor)
                                    .fixedSize(horizontal: false, vertical: true)
                                if line.label == "Follow-up" {
                                    DecryptButton(followUpLabel(line.value)) { pressFollowUp(line.value) }
                                        .buttonStyle(AlarmOutline())
                                        .disabled(filedFollowUps.contains(line.value) || filingFollowUp != nil
                                                  || armedFollowUp == line.value)
                                        .accessibilityLabel(followUpLabel(line.value).capitalized
                                                            + " for this follow-up")
                                    if armedFollowUp == line.value {
                                        followUpConfirm(line.value)
                                    }
                                }
                            }
                            .accessibilityElement(children: .contain)
                        }
                    }
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .overlay(Rectangle().stroke(Theme.hair, lineWidth: 1))
                }
                if !report.body.isEmpty {
                    MarkdownText(source: report.body, base: 12, mono: true)
                        .equatable()
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } else {
                Text(detail.isEmpty ? ScoutReportBody.fetchFailedLine : detail)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } else {
            CommentLine(text: "fetching…")
        }
    }

    private func load(force: Bool = false) async {
        guard force || report == nil else { return }
        let requested = row.path
        let fetched = await client.scoutReportBody(path: requested)
        guard let outcome = ReportsLoad.apply(requested: requested,
                                              current: row.path,
                                              fetched: fetched)
        else { return }
        // A failed pull keeps the report already on screen.
        if fetched != nil || report == nil { report = outcome.value }
        detail = outcome.detail
    }
}
