import AppKit
import SwiftUI

// The Library's readers: the plan's, and the parts both readers share.

enum LibraryRowShape {
    static let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
}

/// The presses that leave the page, and the two clipboard ones.
enum LibraryFiles {
    static func copy(_ path: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(path, forType: .string)
    }

    static func exists(_ path: String) -> Bool {
        !path.isEmpty && FileManager.default.fileExists(atPath: path)
    }

    /// A web address only, and only from a press.
    static func openInBrowser(_ link: URL) { NSWorkspace.shared.open(link) }

    /// A written file in the person's own editor; anything else is shown in
    /// Finder and never opened.
    static func openFile(_ path: String) {
        let url = URL(fileURLWithPath: path)
        guard ["md", "txt", "json", "toml", "yml", "yaml"].contains(url.pathExtension.lowercased())
        else { return showInFinder(path) }
        NSWorkspace.shared.open(url)
    }

    static func showInFinder(_ path: String) {
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
    }
}

/// One entry of a right-click or a ⋯.
struct LibraryMenuItem: View {
    let title: String
    let press: () -> Void

    init(_ title: String, _ press: @escaping () -> Void) {
        self.title = title
        self.press = press
    }

    var body: some View { Button(title, action: press) }
}

/// The entries of a row's right-click and of the reader's ⋯. An entry that
/// cannot act is absent.
struct LibraryRowMenu: View {
    let path: String
    var fileAll: (() -> Void)? = nil
    var showOnBoard: (() -> Void)? = nil
    var openWindow: (() -> Void)? = nil

    var body: some View {
        if let openWindow {
            LibraryMenuItem("Open in New Window", openWindow)
                .keyboardShortcut("o", modifiers: [.command, .option])
        }
        if let fileAll {
            Button("File Follow-ups as Cards", action: fileAll)
        }
        if let showOnBoard {
            Button("Show on Board", action: showOnBoard)
        }
        Button("Copy Path") { LibraryFiles.copy(path) }
            .keyboardShortcut("c", modifiers: [.command, .option])
        if LibraryFiles.exists(path) {
            Button("Show in Finder") { LibraryFiles.showInFinder(path) }
        }
    }
}

struct LibraryPathLine: View {
    let path: String

    var body: some View {
        Text(path)
            .font(.system(size: Look.TypeSize.fine, design: .monospaced))
            .foregroundStyle(Look.subtle)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// Space scrolls the reader: an empty view inside the scroll that pages its
/// enclosing `NSScrollView` each time `request` steps.
struct LibraryPager: NSViewRepresentable {
    let request: Int

    final class Holder {
        var seen: Int?
    }

    func makeCoordinator() -> Holder { Holder() }

    func makeNSView(context: Context) -> NSView {
        context.coordinator.seen = request
        return NSView()
    }

    func updateNSView(_ view: NSView, context: Context) {
        guard context.coordinator.seen != request else { return }
        context.coordinator.seen = request
        guard let scroll = view.enclosingScrollView,
              let document = scroll.documentView else { return }
        let clip = scroll.contentView
        let end = max(0, document.frame.height - clip.bounds.height)
        let step = clip.bounds.height * 0.85
        let y = document.isFlipped ? min(end, clip.bounds.origin.y + step)
            : max(0, clip.bounds.origin.y - step)
        clip.scroll(to: NSPoint(x: 0, y: y))
        scroll.reflectScrolledClipView(clip)
    }
}

/// The line over a reader: the tag, where and when, Open card and ⋯. It
/// stacks where one line has no room.
struct LibraryReaderHead<Menu_: View>: View {
    let tag: String
    var tone: LookTag.Tone = .good
    let place: String
    let openCard: (() -> Void)?
    /// The report failed its shape check.
    var unchecked = false
    @ViewBuilder let menu: () -> Menu_

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) {
                words
                Spacer(minLength: 8)
                buttons
            }
            VStack(alignment: .leading, spacing: 6) {
                words
                buttons
            }
        }
    }

    private var words: some View {
        HStack(spacing: 8) {
            LookTag(words: tag, tone: tone)
            if unchecked { LookTag(words: "unchecked", tone: .warning) }
            Text(place)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var buttons: some View {
        HStack(spacing: 6) {
            if let openCard {
                LookVerbButton(verb: LookVerb(id: "open_card", title: "Open card",
                                              role: .plain, action: openCard))
                    .fixedSize()
            }
            Menu {
                menu()
            } label: {
                Image(systemName: "ellipsis")
                    .accessibilityHidden(true)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel("More")
        }
    }
}

/// One plan opened: its text as read once, the technical part folded, and
/// Approve the plan above it while the plan waits.
struct LibraryPlanReader: View {
    @ObservedObject var state: LibraryState
    let row: PlanRow
    let document: PlanDocument
    let card: BoardCard?
    /// The filled button while the plan waits and nothing is held.
    let approve: LookVerb?
    let now: Date
    let openCard: (() -> Void)?
    let showOnBoard: (() -> Void)?

    @State private var detailOpen = false

    private var waiting: Bool {
        card.map { LibraryRules.waits($0) && !state.isApproved($0, digest: document.digest) }
            ?? false
    }

    private var tag: String {
        if waiting { return "Waiting for your approval" }
        let column = card.map { LibraryRules.columnWords($0.column) } ?? ""
        return column.isEmpty ? "Plan" : column
    }

    private var place: String {
        [row.project, LibraryRules.dayWords(row.day, now: now)]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    var body: some View {
        let split = PlanSplit.split(document.body)
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            LibraryReaderHead(tag: tag, tone: waiting ? .warning : .good, place: place,
                              openCard: openCard) {
                LibraryRowMenu(path: document.path, showOnBoard: showOnBoard,
                               openWindow: state.openWindow.map { open in
                                   { open(.plan(row)) }
                               })
            }
            Text(document.title.isEmpty ? row.displayTitle : document.title)
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            approval
            text(split.summary)
            if let detail = split.detail {
                Button { detailOpen.toggle() } label: {
                    HStack(spacing: 6) {
                        Image(systemName: detailOpen ? "chevron.down" : "chevron.right")
                            .accessibilityHidden(true)
                        Text("Technical detail")
                    }
                    .lookFont(.strong)
                    .foregroundStyle(Look.accent)
                    .frame(minHeight: Look.Size.control)
                }
                .buttonStyle(LookBareStyle(shape: LibraryRowShape.shape))
                .accessibilityValue(detailOpen ? "shown" : "hidden")
                if detailOpen { text(detail) }
            }
            LibraryPathLine(path: document.path)
        }
    }

    private func text(_ source: String) -> some View {
        DocumentProseView(source: source, base: Look.TypeSize.body, reader: .plan)
            .equatable()
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private var approval: some View {
        if let card {
            let id = LibraryState.approveID(card.id)
            if let approve {
                LookVerbButton(verb: approve, size: .large).fixedSize()
            } else if state.isApproved(card, digest: document.digest) {
                LookTag(words: "Approved", symbol: "checkmark", tone: .good)
            }
            if let words = state.refusals[id] { LookRefused(words: words) }
        }
    }
}

/// The Library's reader: the chosen plan, report, note, rules or link. The
/// page draws it beside its lists and the Library's own window draws it alone.
struct LibraryReader: View {
    @ObservedObject var state: LibraryState
    @ObservedObject var client: DaemonClient
    @ObservedObject private var presses: LookPresses
    /// False draws what the state holds and reads nothing (a picture).
    let reads: Bool
    let now: Date
    let onOpenCard: (BoardCard) -> Void
    let onShowOnBoard: (BoardCard) -> Void
    let onEditing: (Bool) -> Void
    /// *Hard rules* of the note's project, by root.
    let onRules: (String) -> Void

    init(state: LibraryState, client: DaemonClient, reads: Bool, now: Date,
         onOpenCard: @escaping (BoardCard) -> Void,
         onShowOnBoard: @escaping (BoardCard) -> Void,
         onEditing: @escaping (Bool) -> Void,
         onRules: @escaping (String) -> Void) {
        self.state = state
        self.client = client
        self.presses = state.presses
        self.reads = reads
        self.now = now
        self.onOpenCard = onOpenCard
        self.onShowOnBoard = onShowOnBoard
        self.onEditing = onEditing
        self.onRules = onRules
    }

    private var actions: LibraryActions { LibraryActions(state: state, client: client) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                switch state.source {
                case .approve, .plans: planReader
                case .reports: reportReader
                case .knowledge: noteReader
                case .rules: rulesReader
                case .magpie: linkReader
                }
            }
            .padding(Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(LibraryPager(request: state.scrollRequest))
        }
        // Another item starts at its top.
        .id(actions.chosenID)
        .task(id: "\(state.chosenReport)\u{1}\(state.reload)") { await loadReport() }
        .task(id: "\(state.chosenPlan?.path ?? "")\u{1}\(state.reload)") { await loadPlan() }
    }

    private func loadReport() async {
        guard reads else { return }
        await state.loadReport { await client.scoutReportBody(path: $0) }
    }

    private func loadPlan() async {
        guard reads else { return }
        await state.loadPlanDocument()
    }

    private func nothingChosen(_ words: String) -> some View {
        Text(words)
            .lookFont(.body)
            .foregroundStyle(Look.muted)
            .frame(maxWidth: .infinity)
            .padding(.vertical, Look.Size.edge)
    }

    private func showOnBoard(_ cardId: String) -> (() -> Void)? {
        guard let card = actions.card(cardId) else { return nil }
        return { onShowOnBoard(card) }
    }

    @ViewBuilder
    private var planReader: some View {
        if let row = state.chosenPlan {
            let card = actions.card(row.cardId)
            FetchedPage(thing: "The plan", reading: "Reading the plan",
                        state: state.planDocument, link: client.link,
                        empty: LookEmptyPage(symbol: "doc.text", title: "No plan here",
                                             detail: "Agents write one before they build."),
                        retry: {
                            state.planDocument.retrying()
                            Task { await loadPlan() }
                        }) { document in
                LibraryPlanReader(
                    state: state, row: row, document: document, card: card,
                    approve: actions.approveVerb, now: now,
                    openCard: card.map { card in { onOpenCard(card) } },
                    showOnBoard: showOnBoard(row.cardId))
            }
        } else {
            nothingChosen("Choose a plan to read it here.")
        }
    }

    @ViewBuilder
    private var reportReader: some View {
        if !state.chosenReport.isEmpty {
            FetchedPage(thing: "The report", reading: "Reading the report",
                        state: state.report, link: client.link,
                        empty: LookEmptyPage(symbol: "books.vertical", title: "No report here",
                                             detail: "Scout reports land here as agents write them."),
                        retry: {
                            state.report.retrying()
                            Task { await loadReport() }
                        }) { body in
                let row = actions.reportRows.first { $0.path == body.path }
                let card = actions.card(row?.cardId ?? "")
                let actions = actions
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    LibraryReaderHead(
                        tag: "Scout report",
                        place: [body.project,
                                row.map { LibraryRules.dayWords($0.day, now: now) } ?? ""]
                            .filter { !$0.isEmpty }.joined(separator: " · "),
                        openCard: card.map { card in { onOpenCard(card) } },
                        unchecked: (body.checked ?? row?.checked) == false) {
                        LibraryRowMenu(
                            path: body.path,
                            fileAll: actions.state.unfiled(body).isEmpty ? nil
                                : { actions.file(actions.state.unfiled(body)) },
                            showOnBoard: showOnBoard(row?.cardId ?? ""),
                            openWindow: state.openWindow.map { open in
                                { open(.report(body.path)) }
                            })
                    }
                    ScoutReportAnswerReader(
                        state: state, report: body, row: row,
                        follow: { actions.followVerb($0, outlined: $1) })
                }
            }
        } else {
            nothingChosen("Choose a report to read it here.")
        }
    }

    @ViewBuilder
    private var noteReader: some View {
        if let note = state.chosenNote, let entry = state.entry(note) {
            let rules = client.snapshot.enrollment.readiness?.summary(for: note.root)?.rules
            LibraryNoteReader(
                state: state, note: note, entry: entry,
                project: .named(note.root, in: client.snapshot), actions: actions,
                rulesLine: rules?.line ?? "", now: now,
                onRules: { onRules(note.root) }, onEditing: onEditing)
        } else {
            nothingChosen("Choose a note to read it here.")
        }
    }

    @ViewBuilder
    private var rulesReader: some View {
        let root = state.chosenRules
        if !root.isEmpty {
            let project = LibraryProject.named(root, in: client.snapshot)
            FetchedPage(thing: "The hard rules", reading: "Reading the hard rules",
                        state: state.rules[root] ?? Fetched(), link: client.link,
                        empty: noRules(project),
                        retry: { state.refresh() }) { report in
                LibraryRulesReader(state: state, project: project, report: report,
                                   actions: actions)
            }
        } else {
            nothingChosen("Choose a project to read its hard rules here.")
        }
    }

    private func noRules(_ project: LibraryProject) -> LookEmptyPage {
        let file = ["AGENTS.md", "CLAUDE.md"].lazy
            .compactMap { BoardDocuments.resolve($0, root: project.root) }.first
        return LookEmptyPage(
            symbol: "shield", title: "No hard rules for \(project.name)",
            detail: "Write what agents must never or always do in the project's rules file.",
            verb: file.map { file in
                LookVerb(id: "rules_file", title: "Open the rules file", role: .outlined) {
                    LibraryFiles.openFile(file)
                }
            })
    }

    @ViewBuilder
    private var linkReader: some View {
        if client.snapshot.magpie.enabled,
           let send = client.snapshot.magpie.sends.first(where: { $0.id == state.chosenLink }) {
            MagpieLinkReader(send: send, now: now, openWindow: state.openWindow.map { open in
                { open(.link(send.id)) }
            })
        } else {
            nothingChosen("Choose a link to read about it here.")
        }
    }
}
