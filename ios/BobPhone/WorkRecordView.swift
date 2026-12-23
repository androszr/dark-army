import SwiftUI

/// What Dark Army observed a card's last run do, on the phone.
///
/// This is the surface the whole feature exists for: a day later, from away,
/// a person has to be able to open a card and answer *was the thing this card
/// asked for delivered*. So every sentence here is the daemon's own, drawn
/// verbatim — the caption, the verdict line, and the reason a file list is
/// missing. The view composes **no wording of its own** about what happened,
/// which is what keeps the Mac and the phone saying the same thing.
///
/// Fetched only when the card is opened, over the same sealed route the
/// phone already reads Dark Army's other reports on. Never on the poll, never from
/// the background check-in, never from the widget.
struct PhoneWorkRecordSection: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    let card: BoardCard
    /// False where the branch's own list of files is drawn instead.
    var showsFiles = true

    @State private var record: WorkRecord?
    @State private var caption = ""
    @State private var unsupported = false
    @State private var unreachable = false

    /// The record's own stamp, so this re-fetches exactly once per finished
    /// run rather than on every snapshot.
    private var fetchKey: String {
        "\(card.id)-\(card.workRecord?.at ?? 0)"
    }

    var body: some View {
        if card.workRecord != nil || unsupported {
            // The card screen's tab body titles this section ("WHAT CHANGED
            // · 35 files"); a heading here as well said it twice.
            VStack(alignment: .leading, spacing: 8) {
                if unsupported {
                    // A 404 from the sealed reply is a Mac that has never
                    // heard of work records. Said in words — never drawn as
                    // an empty record, which would read as a run that
                    // changed nothing.
                    Text("This Mac's Dark Army is too old to keep a record of what a run changed.")
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text(caption.isEmpty ? Self.caption : caption)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                    body(for: record)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .task(id: fetchKey) { await load() }
        }
    }

    /// The Mac's own caption, kept here as the fallback for a reply that
    /// carried none. Byte-identical to `work_record.CAPTION`, and pinned as
    /// such — the wording is a decision about honesty and it is made once,
    /// in the daemon, rather than three times in three languages.
    static let caption = "Dark Army watched this run and wrote this down; nothing here is the assistant's own claim. The files are what changed in this project since the work started, which can include another agent working in the same folder."

    @ViewBuilder
    private func body(for record: WorkRecord?) -> some View {
        if let record {
            let words = WorkRecordFormat.verdictWords(record.verdict)
            if !words.isEmpty {
                Text(words)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !record.report.isEmpty {
                // Somebody else's words: rendered through the phone's own
                // byte-pinned markdown copy, never parsed, never used to
                // decide anything on this screen.
                MarkdownText(source: PhoneCardText.separated(record.report), base: 12, mono: true)
                    .equatable()
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(WorkRecordFormat.summary(record))
                .font(Theme.mono(12))
                .foregroundStyle(record.filesAvailable ? Theme.dim : Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
            // What the shunt helper did — the Mac's own sentence
            // (`shuntWords`), drawn verbatim and only where something
            // was delegated; the phone counts nothing.
            if record.shuntDelegations > 0 && !record.shuntWords.isEmpty {
                Text(record.shuntWords)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // What the partner did, the Mac's sentence verbatim and only
            // where a hand-off ran.
            if record.partnerHandoffs > 0 && !record.partnerWords.isEmpty {
                Text(record.partnerWords)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            // The Mac's procedure sentence verbatim; absent when not checked.
            if !record.procedureWords.isEmpty {
                Text(record.procedureWords)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            let largest = record.files.map { ($0.added ?? 0) + ($0.removed ?? 0) }.max() ?? 0
            ForEach(Array((showsFiles ? record.files : []).enumerated()), id: \.offset) { pair in
                DecryptButton(action: { sheets.show(.workFile(card.id, pair.offset, pair.element)) }) {
                    CardFileRow(path: pair.element.path,
                                counts: WorkRecordFormat.counts(pair.element),
                                share: largest > 0
                                    ? Double((pair.element.added ?? 0) + (pair.element.removed ?? 0))
                                        / Double(largest) : 0)
                }
                .buttonStyle(.plain)
            }
        } else if unreachable {
            Text("Dark Army could not be reached for this record.")
                .font(Theme.mono(12))
                .foregroundStyle(Theme.dim)
        } else {
            Text("Reading Dark Army's record…")
                .font(Theme.mono(12))
                .foregroundStyle(Theme.dim)
        }
    }

    private func load() async {
        record = nil
        unsupported = false
        unreachable = false
        guard card.workRecord != nil else { return }
        let wanted = card.id
        switch await client.workRecord(cardId: wanted) {
        case .ok(let report):
            guard wanted == card.id else { return }
            caption = report.caption
            record = report.record
        case .unsupported:
            unsupported = true
        case .unreachable:
            unreachable = true
        }
    }
}

/// One file's changes, fetched one file at a time and only for a file that is
/// already on Dark Army's own list for this run.
///
/// A diff is not markdown, so it is drawn as plain monospaced text inside its
/// own horizontal scroll — a long line must never make the screen scroll
/// sideways.
struct PhoneWorkRecordFileView: View {
    @ObservedObject var client: PhoneClient
    let cardId: String
    let index: Int
    let file: WorkRecordFile

    @State private var files: [WorkRecordFile] = []
    @State private var shown: Int?
    @State private var diff: WorkRecordDiff?
    @State private var failed = false

    private var at: Int { shown ?? index }
    private var current: WorkRecordFile {
        files.indices.contains(at) ? files[at] : file
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                Text(current.path)
                    .font(Theme.mono(14, weight: .medium))
                    .foregroundStyle(Look.text)
                    .textSelection(.enabled)
                Text(WorkRecordFormat.counts(current))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                if let diff {
                    if diff.available {
                        CardDiffText(text: diff.text)
                        if diff.truncated {
                            Text("· cut short")
                                .lookFont(.fine)
                                .foregroundStyle(Look.muted)
                        }
                    } else {
                        Text(diff.reason)
                            .lookFont(.body)
                            .foregroundStyle(Look.warning)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                } else if failed {
                    Text("Dark Army could not be reached for that file.")
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                } else {
                    Text("Reading that file…")
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        // The bar cannot wrap a long path; the whole path is the first
        // line of the body, selectable.
        .safeAreaInset(edge: .bottom, spacing: 0) { stepBar }
        .decryptSurface("WorkRecordView")
        .task(id: "\(cardId)-\(at)") {
            diff = nil
            failed = false
            let wanted = at
            let fetched = await client.workRecordDiff(cardId: cardId, file: wanted)
            guard wanted == at else { return }
            if fetched == nil { failed = true }
            diff = fetched
        }
        .task(id: cardId) {
            if case .ok(let report) = await client.workRecord(cardId: cardId) {
                files = report.record?.files ?? []
            }
        }
    }

    @ViewBuilder
    private var stepBar: some View {
        if files.count > 1 {
            LookActionBar(state: .verbs(
                main: at > 0 ? LookVerb(id: "previous", title: "Previous",
                                        symbol: "chevron.left", role: .plain) {
                    shown = at - 1
                } : nil,
                second: at < files.count - 1 ? LookVerb(id: "next", title: "Next",
                                                        symbol: "chevron.right",
                                                        role: .plain) {
                    shown = at + 1
                } : nil))
        }
    }
}

/// One changed file: its name, its folder, its count and a bar scaled to the
/// largest file. One spoken element.
struct CardFileRow: View {
    let path: String
    let counts: String
    let share: Double
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private var name: String { (path as NSString).lastPathComponent }
    private var folder: String { (path as NSString).deletingLastPathComponent }

    private var names: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(name)
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
            if !folder.isEmpty {
                Text(folder)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var tally: some View {
        Text(counts)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            // At the largest sizes the counts would squeeze the name into
            // broken pieces, so they stand under it.
            if dynamicTypeSize.isAccessibilitySize {
                names
                tally
            } else {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    names
                    tally.layoutPriority(1)
                }
            }
            GeometryReader { room in
                Capsule().fill(Look.accent)
                    .frame(width: max(4, room.size.width * min(max(share, 0), 1)))
            }
            .frame(height: 3)
        }
        .padding(.vertical, 8)
        .frame(minHeight: Look.Size.target)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(path), \(counts)")
    }
}

/// A diff's lines, wrapping, added and removed in different colours. The plus
/// and minus stay, so colour is never the only sign.
struct CardDiffText: View {
    let text: String

    var body: some View {
        let lines = text.split(separator: "\n", omittingEmptySubsequences: false)
        LazyVStack(alignment: .leading, spacing: 1) {
            ForEach(Array(lines.enumerated()), id: \.offset) { pair in
                Text(pair.element.isEmpty ? " " : String(pair.element))
                    .font(Theme.mono(12))
                    .foregroundStyle(ink(ProjectGitRules.kind(of: pair.element)))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private func ink(_ kind: ProjectGitRules.LineKind) -> LookColor {
        switch kind {
        case .added: return Look.accent
        case .removed: return Look.danger
        case .hunk, .meta: return Look.subtle
        case .plain: return Look.muted
        }
    }
}

/// The Mac's `CardText.separated` (`panel/Sources/BobPanel/CardText.swift`),
/// the part the phone needs: a `Label:` or `**Label:**` line starts its own
/// block, and a list under one starts after a blank line, so a work report's
/// Asked / Changed / Verified lines are not joined into one paragraph.
/// Both copies move together.
enum PhoneCardText {
    static func labelled(_ line: String) -> Bool {
        var rest = Substring(line)
        let bold = rest.hasPrefix("**")
        if bold { rest = rest.dropFirst(2) }
        guard let colon = rest.firstIndex(of: ":") else { return false }
        var label = String(rest[rest.startIndex..<colon])
        var after = rest[rest.index(after: colon)...]
        if bold {
            if label.hasSuffix("**") { label.removeLast(2) }
            if after.hasPrefix("**") { after = after.dropFirst(2) }
        }
        guard let first = label.unicodeScalars.first,
              CharacterSet.uppercaseLetters.contains(first),
              label.count <= 24,
              label.split(separator: " ").count <= 3,
              label.unicodeScalars.allSatisfy({
                  CharacterSet.alphanumerics.contains($0) || $0 == " " || $0 == "-"
              })
        else { return false }
        return after.isEmpty || after.hasPrefix(" ") || after.hasPrefix("\t")
    }

    private static func isListItem(_ line: String) -> Bool {
        let t = line.drop(while: { $0 == " " })
        if t.hasPrefix("- ") || t.hasPrefix("* ") || t.hasPrefix("• ") { return true }
        let digits = t.prefix(while: { $0.isNumber })
        return !digits.isEmpty && t.dropFirst(digits.count).hasPrefix(". ")
    }

    static func separated(_ text: String) -> String {
        var out: [String] = []
        var fenced = false
        for (i, line) in text.components(separatedBy: "\n").enumerated() {
            if line.trimmingCharacters(in: .whitespaces).hasPrefix("```") { fenced.toggle() }
            if !fenced, labelled(line), let prev = out.last,
               !prev.trimmingCharacters(in: .whitespaces).isEmpty {
                out.append("")
            }
            if !fenced, i > 0, isListItem(line), let prev = out.last, labelled(prev) {
                out.append("")
            }
            out.append(line)
        }
        return out.joined(separator: "\n")
    }
}
