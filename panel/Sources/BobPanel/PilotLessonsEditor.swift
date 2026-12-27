import Combine
import SwiftUI

/// *Lessons for every pilot*: the daemon's report, the words being typed and
/// the presses (`docs/pilot-lessons.md`). It outlives the page, so words not
/// saved yet are there again.
@MainActor
final class PilotLessonsState: ObservableObject {
    static let saveID = "lessons:save"
    static let edited = "You have an edit that is not saved. Nothing was restored."

    @Published var read = Fetched<PilotLessonsReport>()
    @Published var draft = ""
    @Published var reading = false
    @Published var sending = ""
    /// Words under a press, by press id: a refusal, or what was done.
    @Published var refusals: [String: String] = [:]
    @Published var said = ""
    /// The version opened to read.
    @Published var shown: Int?
    @Published var reload = 0
    let presses: LookPresses

    init(presses: LookPresses? = nil) {
        self.presses = presses ?? LookPresses.shared
    }

    static func restoreID(_ version: Int) -> String { "lessons:restore:\(version)" }

    var report: PilotLessonsReport? { read.value }
    var dirty: Bool { report.map { draft != $0.text } ?? false }

    /// The words stay when the reply lands on an edit: with the newer version
    /// as its base, the next Save would pass the daemon's check over a text
    /// the person never saw. `after`: the text a landed press sent.
    func take(_ reply: PilotLessonsReport?, after sent: String? = nil, pressed: Bool = false) {
        reading = false
        guard let reply, reply.available else {
            read.take(nil, reason: reply?.problem ?? "", isEmpty: { _ in false })
            return
        }
        let edited = dirty
        if edited, !pressed { return }
        read.take(reply, isEmpty: { _ in false })
        if !edited || draft == sent { draft = reply.text }
    }

    func load(_ fetch: @escaping @MainActor () async -> PilotLessonsReport?) async {
        guard PilotLessonsRules.rereadOnAppear(loaded: report, draft: draft) else { return }
        reading = true
        let reply = await fetch()
        if Task.isCancelled { reading = false } else { take(reply) }
    }

    func retry() {
        read.retrying()
        reload += 1
    }

    var canSave: Bool {
        guard let report else { return false }
        return PilotLessonsRules.canSave(draft: draft, loaded: report.text,
                                         busy: !sending.isEmpty, limit: report.limit)
    }

    /// Sent at once. A refusal keeps every word.
    func save(_ send: @escaping @MainActor (String, Int) async -> PilotLessonsResult,
              fetch: @escaping @MainActor () async -> PilotLessonsReport?) {
        guard canSave, let report else { return }
        let text = draft
        deliver(Self.saveID, done: "Saved", sent: text, fetch: fetch) {
            await send(text, report.version)
        }
    }

    /// Held with Undo, and sent with the version it was based on.
    func restore(_ version: PilotLessonsVersion,
                 send: @escaping @MainActor (Int, Int) async -> PilotLessonsResult,
                 fetch: @escaping @MainActor () async -> PilotLessonsReport?) {
        guard let report, PilotLessonsRules.canRestore(
            dirty: dirty, busy: !sending.isEmpty, current: version.current) else { return }
        let id = Self.restoreID(version.version)
        refusals[id] = nil
        said = ""
        presses.press(id: id, words: "Restoring version \(version.version)",
                      counts: .other) { [weak self] in
            guard let self else { return }
            guard !self.dirty else {
                self.refusals[id] = Self.edited
                return
            }
            self.deliver(id, done: "Restored version \(version.version) as a new version",
                         sent: self.draft, fetch: fetch) {
                await send(version.version, report.version)
            }
        }
    }

    private func deliver(_ id: String, done: String, sent: String,
                         fetch: @escaping @MainActor () async -> PilotLessonsReport?,
                         send: @escaping @MainActor () async -> PilotLessonsResult) {
        refusals = [:]
        said = ""
        sending = id
        LastSends.run {
            let result = await send()
            if result.ok {
                self.said = done
            } else {
                self.refusals[id] = FetchedRule.reason(result.detail)
            }
            // Read again after every press: a landed one shows its new
            // version, a refused one the version somebody else wrote.
            self.take(await fetch(), after: result.ok ? sent : nil, pressed: true)
            self.sending = ""
        }
    }
}

/// The lessons' page: the text, its count against the limit, Save, and the
/// earlier versions with Show and Restore.
struct PilotLessonsEditor: View {
    @ObservedObject var state: PilotLessonsState
    let client: DaemonClient
    let link: WindowLink
    var reads = true
    var onEditing: (Bool) -> Void = { _ in }

    @FocusState private var typing: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text("Lessons for every pilot")
                    .lookFont(.headline)
                    .foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                Text("Every goal's pilot reads this before it plans a route.")
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                FetchedPage(thing: "The lessons", reading: "Reading the lessons",
                            state: state.read, link: link,
                            empty: LookEmptyPage(symbol: "book", title: "No lessons yet",
                                                 detail: "Write the first one here."),
                            retry: { state.retry() }) { report in
                    VStack(alignment: .leading, spacing: Look.Size.gap) {
                        editor(report)
                        versions(report)
                    }
                }
            }
            .padding(Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .topLeading)
        }
        .task(id: state.reload) {
            guard reads else { return }
            await state.load { await client.pilotLessons() }
        }
        .onChange(of: typing) { _, now in onEditing(now) }
        .onDisappear { if typing { onEditing(false) } }
    }

    private func save() {
        let client = client
        state.save({ await client.savePilotLessons(text: $0, basedOn: $1) },
                   fetch: { await client.pilotLessons() })
    }

    @ViewBuilder
    private func editor(_ report: PilotLessonsReport) -> some View {
        let over = PilotLessonsRules.overCap(state.draft, limit: report.limit)
        let saving = state.sending == PilotLessonsState.saveID
        TextEditor(text: $state.draft)
            .lookFont(.body)
            .foregroundStyle(Look.text)
            .scrollContentBackground(.hidden)
            .focused($typing)
            .frame(minHeight: 260)
            .padding(8)
            .background(LibraryRowShape.shape.fill(Look.well))
            .lookFocusRing(LibraryRowShape.shape, on: typing)
            .accessibilityLabel("Lessons for every pilot")
        HStack(spacing: 12) {
            Text(PilotLessonsRules.counter(state.draft, limit: report.limit) + " characters")
                .lookFont(.detail)
                .monospacedDigit()
                .foregroundStyle(over ? Look.warning : Look.muted)
            Spacer(minLength: 8)
            LookVerbButton(verb: LookVerb(id: "save", title: saving ? "Saving" : "Save",
                                          role: .main, key: "⌘S") { save() })
                .disabled(!state.canSave)
                .fixedSize()
        }
        .background {
            LookChord(character: "s") { _ in
                save()
                return true
            }
        }
        if over {
            LookRefused(words: PilotLessonsRules.overCapLine(state.draft, limit: report.limit))
        } else if let words = state.refusals[PilotLessonsState.saveID] {
            LookRefused(words: words)
        } else if !state.said.isEmpty {
            LookTag(words: state.said, symbol: "checkmark", tone: .good)
        }
    }

    @ViewBuilder
    private func versions(_ report: PilotLessonsReport) -> some View {
        LibraryGroupHead(words: "Earlier versions")
        if report.versions.isEmpty {
            Text("No versions yet. The first Save makes one.")
                .lookFont(.body)
                .foregroundStyle(Look.muted)
        }
        if state.dirty, report.versions.contains(where: { !$0.current }) {
            Text(PilotLessonsRules.dirtyRestoreNote + ", then you can restore one.")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        ForEach(report.versions) { version in
            row(version)
            Rectangle().fill(Look.line).frame(height: 1)
        }
    }

    @ViewBuilder
    private func row(_ version: PilotLessonsVersion) -> some View {
        let open = state.shown == version.version
        let id = PilotLessonsState.restoreID(version.version)
        WrapRow(spacing: 8) {
            Text("\(version.label) · \(version.chars) characters")
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
            if version.current { LookTag(words: "Current") }
            LookVerbButton(verb: LookVerb(
                id: "show", title: open ? "Hide" : "Show", role: .quiet,
                spoken: "\(open ? "Hide" : "Show") version \(version.version)") {
                    state.shown = open ? nil : version.version
                }, size: .small).fixedSize()
            if !version.current, state.presses.current?.id != id {
                LookVerbButton(verb: LookVerb(
                    id: "restore", title: state.sending == id ? "Restoring" : "Restore",
                    role: .plain, spoken: "Restore version \(version.version)") {
                        let client = client
                        state.restore(version, send: {
                            await client.restorePilotLessons(version: $0, basedOn: $1)
                        }, fetch: { await client.pilotLessons() })
                    }, size: .small)
                    .disabled(!PilotLessonsRules.canRestore(
                        dirty: state.dirty, busy: !state.sending.isEmpty, current: false))
                    .fixedSize()
            }
        }
        if let words = state.refusals[id] { LookRefused(words: words) }
        if open {
            Text(version.text.isEmpty ? "(empty)" : version.text)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(10)
                .background(LibraryRowShape.shape.fill(Look.well))
        }
    }
}
