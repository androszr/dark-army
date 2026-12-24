import SwiftUI

/// The Library's Reports part: every scout report the Mac lists, newest
/// first, each drawn by its answer with the question under it — "No clear
/// answer yet" where it has none. The one search reads their text too. The
/// list is asked for when the part appears, on a pull and while it shows —
/// never on the poll or the background refresh — and a pressed row pushes the
/// reader, which fetches the text at that moment. Drawing is on the main
/// actor; the read suspends on the sealed door, `knowledgeReport`'s route.
struct ScoutReportsView: View {
    @ObservedObject var client: PhoneClient
    /// Only this project's, or every one for "".
    var project = ""
    @State private var fetch: Fetched<ScoutReportIndex>
    /// The path of the report pushed onto this stack.
    @State private var openedPath: String?

    /// Handed for a picture: drawn as given and never read again.
    private let handed: Bool

    init(client: PhoneClient, project: String = "", fetched: Fetched<ScoutReportIndex>? = nil) {
        self.client = client
        self.project = project
        handed = fetched != nil
        _fetch = State(initialValue: fetched ?? Fetched())
    }

    private static func isEmpty(_ index: ScoutReportIndex) -> Bool { index.rows.isEmpty }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                FetchedPage(
                    thing: "The reports", state: fetch,
                    empty: LookEmptyPage(symbol: "binoculars", title: "No reports yet",
                                         detail: "What a scout finds shows here."),
                    retry: { Task { await load() } }) { index in
                        list(index)
                    }
            }
            .padding(Look.Size.edge)
        }
        // On the scroll view, never inside a lazy row.
        .navigationDestination(item: $openedPath) { path in
            ScoutReportReaderView(client: client, row: row(for: path))
        }
        .task { await load() }
        .rereadWhileShowing { await load() }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await load()
        }
    }

    @ViewBuilder
    private func list(_ index: ScoutReportIndex) -> some View {
        let rows = index.rows.filter { project.isEmpty || $0.project == project }
        ForEach(rows) { row in
            ScoutReportCard(row: row) { openedPath = row.path }
        }
        if rows.isEmpty {
            Text("No reports for this project.")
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

    private func row(for path: String) -> ScoutReportRow {
        if let row = fetch.value?.rows.first(where: { $0.path == path }) { return row }
        var row = ScoutReportRow()
        row.path = path
        return row
    }

    private func load() async {
        guard !handed else { return }
        // The last copy draws at once; the read below revalidates it.
        fetch.hold(client.heldScoutReportsIndex(), isEmpty: Self.isEmpty)
        let fetched = await client.scoutReportsIndex()
        guard !Task.isCancelled,
              let outcome = ReportsLoad.apply(requested: "index", current: "index",
                                              fetched: fetched) else { return }
        let good = fetched?.available == true
        fetch.take(good ? outcome.value : nil, reason: good ? "" : outcome.detail,
                   isEmpty: Self.isEmpty)
    }
}

/// One report in the list: its answer, the question, the project and day.
/// One element for a screen reader.
struct ScoutReportCard: View {
    let row: ScoutReportRow
    let onOpen: () -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var amber: Bool {
        LibraryRules.amber(verdict: row.verdict, recommendation: row.recommendation)
    }

    private var question: String {
        row.question.isEmpty ? row.displayTitle : row.question
    }

    private var meta: String {
        let day = LibraryRules.dayWords(row.day, now: Date())
        return [row.project, day.isEmpty ? ScoutDateLines.line(row) : day]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    var body: some View {
        DecryptButton(action: onOpen) {
            LookCard {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                              spacing: Look.Size.gap) {
                    Image(systemName: amber ? "questionmark.circle.fill"
                                            : "checkmark.circle.fill")
                        .lookFont(.lead)
                        .foregroundStyle(amber ? Look.warning : Look.accent)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(LibraryRules.reportTitle(verdict: row.verdict))
                            .lookFont(.strong)
                            .foregroundStyle(amber && row.verdict.isEmpty
                                             ? Look.warning : Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        let word = LibraryRules.answerWord(recommendation: row.recommendation)
                        if !word.isEmpty {
                            LookTag(words: word, tone: .warning)
                        }
                        Text(question)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                        if !meta.isEmpty {
                            Text(meta)
                                .lookFont(.fine)
                                .foregroundStyle(Look.subtle)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .multilineTextAlignment(.leading)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Opens the report")
    }
}

/// `ScoutReportRow.dateLine`, remembered. The shared row builds two
/// `DateFormatter`s per call; that file is byte-pinned to the Mac's, so the
/// memo sits here. The key names everything the line reads - the day, the
/// file's time, the locale and the time zone - so a changed zone or locale is
/// a different entry.
@MainActor
enum ScoutDateLines {
    private struct Key: Hashable {
        let day: String
        let writtenAt: Double
        let locale: String
        let zone: String
    }
    private static var held: [Key: String] = [:]
    private static let capacity = 512
    private(set) static var computed = 0

    static func line(_ row: ScoutReportRow) -> String {
        let key = Key(day: row.day, writtenAt: row.writtenAt,
                      locale: Locale.current.identifier,
                      zone: TimeZone.current.identifier)
        if let hit = held[key] { return hit }
        let made = row.dateLine
        computed += 1
        if held.count >= capacity { held.removeAll() }
        held[key] = made
        return made
    }
}
