import SwiftUI

/// The Library's Plans part: the plans that wait for the person's approval
/// first, three of them and then *Show all*, then one group per project
/// (`LibraryRules`). The list is asked for when the part appears, on a pull
/// and while it shows — never on the poll or the background refresh — and a
/// pressed row pushes the reader, which fetches the text at that moment.
/// Drawing is on the main actor; the read suspends on the sealed door.
struct PlansView: View {
    @ObservedObject var client: PhoneClient
    /// Only this project's, or every one for "".
    var project = ""
    /// That project's folder: its list is asked for on its own.
    var root = ""
    @EnvironmentObject private var choice: PhoneProjectChoice
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @State private var fetch: Fetched<PlanIndex>
    /// The plan pushed onto this stack, as it was when pressed.
    @State private var opened: OpenedPlan?
    /// The groups a person asked to see whole ("" is the waiting one).
    @State private var whole: Set<String> = []

    /// Handed for a picture: drawn as given and never read again.
    private let handed: Bool

    init(client: PhoneClient, project: String = "", root: String = "",
         fetched: Fetched<PlanIndex>? = nil) {
        self.client = client
        self.project = project
        self.root = root
        handed = fetched != nil
        _fetch = State(initialValue: fetched ?? Fetched())
    }

    /// The Mac refuses a folder that is not enrolled.
    private var askedRoot: String {
        client.snapshot.enrollment.enrolled.contains { $0.root == root } ? root : ""
    }

    private static func isEmpty(_ index: PlanIndex) -> Bool { index.rows.isEmpty }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                FetchedPage(
                    thing: "The plans", state: fetch,
                    empty: LookEmptyPage(symbol: "doc.text", title: "No plans yet",
                                         detail: "Plans your agents write show here."),
                    retry: { fetch.retrying(); Task { await load() } }) { index in
                        list(index)
                    }
            }
            .padding(Look.Size.edge)
        }
        // On the scroll view, never inside a lazy row.
        .navigationDestination(item: $opened) { opened in
            PlanReaderView(client: client, row: opened.row)
        }
        .task { await load() }
        .rereadWhileShowing { await load() }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await load()
        }
    }

    @ViewBuilder
    private func list(_ index: PlanIndex) -> some View {
        let folder = askedRoot
        let mine = { (row: PlanRow) in
            project.isEmpty || row.project == project || (!folder.isEmpty && row.root == folder)
        }
        let rows = index.rows.filter(mine)
        let waiting = LibraryRules.waitingRows(
            rows, board: client.snapshot.board, truncated: index.truncated).filter(mine)
        let groups = LibraryRules.groups(rows, excluding: waiting,
                                         chosen: choice.active(board: client.snapshot.board))
        if !waiting.isEmpty {
            group("Waiting for your approval", key: "", rows: waiting,
                  limit: LibraryRules.waitingShown, waiting: true)
        }
        ForEach(groups, id: \.project) { item in
            group(item.project.isEmpty ? "Other plans" : item.project, key: item.project,
                  rows: item.rows, limit: LibraryRules.groupShown, waiting: false)
        }
        if rows.isEmpty && waiting.isEmpty {
            Text("No plans for this project.")
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        if index.truncated {
            Text(index.truncatedLine)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func group(_ title: String, key: String, rows: [PlanRow], limit: Int,
                       waiting: Bool) -> some View {
        let open = whole.contains(key)
        return VStack(alignment: .leading, spacing: 8) {
            Text(title)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
                .lookProbe(waiting ? "waiting" : "group")
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(open ? rows : Array(rows.prefix(limit))) { row in
                        planRow(row, waiting: waiting)
                    }
                }
            }
            if !open && rows.count > limit {
                DecryptButton("Show all \(rows.count)") { whole.insert(key) }
                    .buttonStyle(.look(.plain, .small))
            }
        }
    }

    private func planRow(_ row: PlanRow, waiting: Bool) -> some View {
        let detail = waiting ? metaLine(row) : stateLine(row)
        return DecryptButton {
            opened = OpenedPlan(row: row)
        } label: {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.gap) {
                Image(systemName: "doc.text")
                    .accessibilityHidden(true)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.accent)
                    .padding(4)
                    .frame(minWidth: LookRow.iconSide, minHeight: LookRow.iconSide)
                    .background(RoundedRectangle(cornerRadius: Look.Radius.icon,
                                                 style: .continuous).fill(Look.accentSoft))
                VStack(alignment: .leading, spacing: 4) {
                    Text(row.displayTitle)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !detail.isEmpty {
                        Text(detail)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                if waiting {
                    LookTag(words: "Approve", tone: .good)
                } else if !dynamicTypeSize.isAccessibilitySize {
                    Image(systemName: "chevron.right")
                        .accessibilityHidden(true)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.subtle)
                }
            }
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Opens the plan")
    }

    private func day(_ row: PlanRow) -> String {
        LibraryRules.dayWords(row.day, now: Date())
    }

    private func metaLine(_ row: PlanRow) -> String {
        [row.project, day(row)].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// The card's state while the card is on the board, else its column in
    /// words, else the day.
    private func stateLine(_ row: PlanRow) -> String {
        if !row.cardId.isEmpty,
           let card = client.snapshot.board.cards.first(where: { $0.id == row.cardId }) {
            return CardStateRule.read(card, facts: CardStateFacts(),
                                      now: client.snapshot.generatedAt).short
        }
        let column = LibraryRules.columnWords(row.cardColumn)
        return column.isEmpty ? day(row) : column
    }

    private func load() async {
        guard !handed else { return }
        // The last copy draws at once; the read below revalidates it.
        fetch.hold(client.heldPlansIndex(root: askedRoot), isEmpty: Self.isEmpty)
        let fetched = await client.plansIndex(root: askedRoot)
        guard !Task.isCancelled,
              let outcome = PlansLoad.apply(requested: "index", current: "index",
                                            fetched: fetched) else { return }
        let good = fetched?.available == true
        fetch.take(good ? outcome.value : nil, reason: good ? "" : outcome.detail,
                   isEmpty: Self.isEmpty)
    }
}
