import AppKit
import Combine
import SwiftUI

/// What the Checks window asks the daemon. A test stands in for it.
struct ChecksCalls {
    var list: @MainActor (_ root: String, _ query: String) async -> ManualChecksReport?
    var text: @MainActor (_ path: String) async -> ManualCheckDocument?
    var record: @MainActor (_ path: String, _ status: String, _ note: String) async -> ActionResult
    /// After an answer: the board is read again.
    var settled: @MainActor () async -> Void

    @MainActor
    static func live(_ client: DaemonClient) -> ChecksCalls {
        ChecksCalls(
            list: { [weak client] root, query in
                await client?.manualChecks(root: root, query: query)
            },
            text: { [weak client] path in await client?.manualCheckText(path: path) },
            record: { [weak client] path, status, note in
                guard let client else { return ActionResult(ok: false, detail: "") }
                return await client.boardManualOutcome(path: path, status: status, note: note)
            },
            settled: { [weak client] in await client?.refresh() })
    }
}

/// What the Checks window is showing, the words typed for each check, and
/// the answers on their way. Notes and ticks live as long as Dark Army runs
/// and leave when their check is recorded.
@MainActor
final class ManualChecksWindowState: ObservableObject {
    @Published var query = ""
    @Published var filter = ChecksRules.Filter.open
    /// One enrolled project's checks, or `""` for every project's.
    @Published var root = ""
    @Published private(set) var report: ManualChecksReport?
    /// Why there is no report; "" while there is one or one is coming.
    @Published private(set) var problem = ""
    @Published private(set) var selected: String?
    @Published private(set) var document: ManualCheckDocument?
    @Published private var notes: [String: String] = [:]
    @Published private var ticks: [String: Set<Int>] = [:]
    /// The words under a check: recorded, refused, answered elsewhere.
    @Published private(set) var said: [String: Said] = [:]
    @Published private(set) var recording: Set<String> = []
    /// Steps to put the caret in the search box.
    @Published var searchRequest = 0
    @Published var searching = false

    struct Said: Equatable {
        var words = ""
        var refused = false
    }

    private let calls: ChecksCalls
    let presses: LookPresses
    /// The chosen check as last read, kept while a search hides its row.
    private var held: ManualCheckEntry?
    /// Whether the chosen check was asked for by its path and may be missing.
    private var asked = false
    private var turn = 0
    private var watching: AnyCancellable?

    init(calls: ChecksCalls, presses: LookPresses? = nil) {
        self.calls = calls
        self.presses = presses ?? .shared
        // A held answer is said on its check, and an Undo takes it away.
        watching = self.presses.objectWillChange.sink { [weak self] _ in
            self?.objectWillChange.send()
        }
    }

    // MARK: - Opening and choosing

    /// A fresh opening, un-narrowed. Aimed at a file, the search, the filter
    /// and the project go, so the check is always on the list.
    func open(root: String, path: String) {
        query = ""
        searching = false
        filter = path.isEmpty ? .open : .all
        self.root = path.isEmpty ? root : ""
        report = nil
        problem = ""
        document = nil
        held = nil
        said = said.filter { recording.contains($0.key) }
        selected = path.isEmpty ? nil : path
        asked = !path.isEmpty
    }

    func choose(_ path: String) {
        guard path != selected else { return }
        selected = path
        asked = false
        document = nil
        held = report?.checks.first { $0.path == path }
    }

    func choose(project root: String) {
        guard root != self.root else { return }
        self.root = root
        report = nil
        selected = nil
        held = nil
        document = nil
    }

    var entries: [ManualCheckEntry] { report?.checks ?? [] }

    var entry: ManualCheckEntry? {
        guard let selected else { return nil }
        return entries.first { $0.path == selected } ?? (held?.path == selected ? held : nil)
    }

    /// The asked check is not among all of them.
    var isGone: Bool {
        guard selected != nil, entry == nil, let report else { return false }
        return !report.truncated && query.isEmpty
    }

    func note(_ path: String) -> String { notes[path] ?? "" }

    func setNote(_ path: String, _ words: String) {
        notes[path] = String(words.prefix(ManualCheckRules.noteLimit))
    }

    func ticked(_ path: String) -> Set<Int> { ticks[path] ?? [] }

    func setTicked(_ path: String, _ steps: Set<Int>) { ticks[path] = steps }

    // MARK: - Reading

    /// The whole list of the project under the search; the filter is drawn
    /// here, so the number of open ones is always known. A stale answer, the
    /// person having typed on, is dropped.
    func load() async {
        turn += 1
        let mine = turn
        let fetched = await calls.list(root, query.trimmingCharacters(in: .whitespacesAndNewlines))
        guard mine == turn else { return }
        guard let fetched, fetched.available else {
            report = nil
            problem = fetched.map { $0.reason.isEmpty ? ManualCheckRules.unavailableLine : $0.reason }
                ?? ManualCheckRules.fetchFailedLine
            return
        }
        problem = ""
        report = fetched
        if let found = fetched.checks.first(where: { $0.path == selected }) {
            held = found
        } else if query.isEmpty, !fetched.truncated {
            held = nil
            if !asked { selected = nil }
        }
        if selected == nil, query.isEmpty,
           let first = ChecksRules.groups(fetched.checks, filter: filter).first?.entries.first {
            choose(first.path)
        }
    }

    func retry() async {
        problem = ""
        await load()
    }

    func loadDocument() async {
        guard let path = selected else { return }
        let fetched = await calls.text(path)
        guard selected == path else { return }
        document = fetched ?? {
            var failed = ManualCheckDocument()
            failed.reason = ManualCheckRules.fetchFailedLine
            return failed
        }()
    }

    // MARK: - Answering

    /// Whether an answer to this check waits with Undo.
    func isHeld(_ path: String) -> Bool { ChecksRules.isAnswer(presses.current?.id, to: path) }

    /// Holds the answer for the Undo, then sends it. The other answer to the
    /// same check drops the held one, which would otherwise be sent first.
    func answer(_ entry: ManualCheckEntry, status: String) {
        let path = entry.path
        guard ManualCheckRules.mayRecord(entry), !recording.contains(path) else { return }
        let words = ManualCheckRules.clampedNote(note(path))
        let root = self.root
        said[path] = nil
        if isHeld(path) { presses.discard() }
        presses.press(id: ChecksRules.pressId(path, status),
                      words: status == "passed" ? "The check passed" : "The check failed",
                      counts: .other) { [self] in
            recording.insert(path)
            LastSends.run { await self.send(path, status: status, note: words, root: root) }
        }
    }

    /// Read again by its path first: answered elsewhere, nothing is sent. A
    /// read that fails holds nothing back, for the daemon checks the file
    /// itself before it writes.
    private func send(_ path: String, status: String, note: String, root: String) async {
        defer { recording.remove(path) }
        if let now = await calls.list(root, ""), now.available {
            if let entry = now.checks.first(where: { $0.path == path }) {
                guard ManualCheckRules.mayRecord(entry) else {
                    said[path] = Said(words: entry.malformed
                                      ? ChecksRules.under(entry, allProjects: false)
                                      : ChecksRules.answeredElsewhere(entry), refused: true)
                    await reload(path)
                    return
                }
            } else if !now.truncated {
                said[path] = Said(words: ChecksRules.gone, refused: true)
                await reload(path)
                return
            }
        }
        let result = await calls.record(path, status, note)
        if result.ok {
            notes[path] = nil
            ticks[path] = nil
            said[path] = Said(words: ManualCheckRules.recordedLine)
        } else {
            said[path] = Said(words: result.detail.isEmpty ? ManualCheckRules.fetchFailedLine
                              : result.detail, refused: true)
        }
        await reload(path)
        await calls.settled()
    }

    private func reload(_ path: String) async {
        await load()
        if selected == path { await loadDocument() }
    }

    // MARK: - Keys

    /// Escape: the search, then the window.
    func escape(close: () -> Void) {
        if searching || !query.isEmpty {
            query = ""
            searching = false
        } else {
            close()
        }
    }
}

struct ManualChecksWindowRoot: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: ManualChecksWindowState
    var onReveal: (String) -> Void = { _ in }
    var onClose: () -> Void = {}
    /// False draws what the state holds and asks for nothing (a picture).
    var reads = true

    var body: some View {
        ManualChecksView(client: client, state: state, onReveal: onReveal, reads: reads)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .overlay(alignment: .bottom) {
                LookHostToast(host: ManualChecksWindowController.look.name, presses: state.presses)
            }
            .background { LookEscapeKey { state.escape(close: onClose) } }
            .background(Look.canvas)
            .ignoresSafeArea()
    }
}

/// The one window of the checks by hand.
@MainActor
final class ManualChecksWindowController: LookScaledWindowController {
    static let look = LookWindowStyle(name: "checks", title: "Manual checks",
                                      open: NSSize(width: 1_000, height: 680),
                                      least: NSSize(width: 760, height: 620), scaled: true)

    let state: ManualChecksWindowState
    /// Reveal a card on the board — `BoardState.requestReveal` behind it.
    var onReveal: ((String) -> Void)?

    init(client: DaemonClient, calls: ChecksCalls? = nil) {
        self.state = ManualChecksWindowState(calls: calls ?? .live(client))
        super.init(client: client, style: Self.look)
    }

    override func content() -> AnyView {
        AnyView(ManualChecksWindowRoot(
            client: client, state: state,
            onReveal: { [weak self] id in self?.onReveal?(id) },
            onClose: { [weak self] in self?.close() }))
    }

    /// Open on one enrolled project's checks (`root`), on every project's, or
    /// aimed at one file (a card's **Open in Checks**), whatever was narrowed.
    func present(root: String = "", path: String = "", front: Bool = true) {
        state.open(root: root, path: path)
        let project = state.root.isEmpty ? ""
            : LibraryProject.named(state.root, in: client.snapshot).name
        show(title: project.isEmpty ? "Manual checks" : "Manual checks — \(project)",
             front: front)
        // The file too: on the check that was already on show the view's own
        // read would not start, for its key is the same.
        Task {
            await state.load()
            await state.loadDocument()
        }
    }
}
