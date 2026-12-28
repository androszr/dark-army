import SwiftUI

// Testing Machines: the page under More, beside Autopilot and History.

/// What the page and the sheet hold between them: the daemon's answer, and
/// each press with its refusal, kept under the control that was pressed.
@MainActor
final class TestMachinesState: ObservableObject {
    /// The sheet's subject; "" adds a new Mac.
    struct Sheet: Identifiable, Equatable {
        let id: String
        var step: TestMachineAddStep?
    }

    @Published private(set) var answer: TestMachinesAnswer?
    @Published private(set) var failed = false
    @Published private(set) var tooOld = false
    @Published private(set) var busy: Set<String> = []
    @Published private(set) var refusals: [String: String] = [:]
    /// What a control was moved to while the daemon has not said it yet.
    @Published private(set) var wanted: [String: String] = [:]
    @Published var sheet: Sheet?
    @Published var hiddenLeftovers: [TestMachineLeftover] = []

    private let read: () async -> TestMachinesRead
    private let send: (TestMachineAction) async -> (result: ActionResult, id: String)
    private var asked = 0
    /// Which read the answer on screen came from.
    private var landed = 0
    /// When a first check was started. It goes on after the press, and the
    /// answer has nothing to show for it until it ends.
    private var checkedAt: [String: Date] = [:]

    init(answer: TestMachinesAnswer? = nil, read: @escaping () async -> TestMachinesRead,
         send: @escaping (TestMachineAction) async -> (result: ActionResult, id: String)) {
        self.answer = answer
        self.read = read
        self.send = send
    }

    convenience init(client: DaemonClient) {
        self.init(read: { [weak client] in await client?.testMachines() ?? .failed },
                  send: { [weak client] action in
                      await client?.testMachine(action)
                          ?? (ActionResult(ok: false, detail: "Dark Army did not answer."), "")
                  })
    }

    /// A check goes on over there. A forgotten one lets go by itself.
    func isChecking(_ id: String, now: Date = Date()) -> Bool {
        if let detail = answer?.detail(id) {
            if detail.checkGoes { return true }
            if !detail.checks.isEmpty { return detail.checking }
        }
        return checkedAt[id].map { now.timeIntervalSince($0) < 180 } ?? false
    }

    func load() async {
        asked += 1
        let mine = asked
        let result = await read()
        // A slower, older answer never covers a newer one.
        guard mine == asked, !Task.isCancelled else { return }
        switch result {
        case .answer(let fresh):
            landed = mine
            if answer != fresh { answer = fresh }
            failed = false
            tooOld = false
        case .tooOld:
            tooOld = true
            failed = false
        case .failed:
            failed = true
            tooOld = false
        }
    }

    /// The regular read also lets go of what a control was moved to.
    func reload() async {
        await load()
        wanted = wanted.filter { busy.contains($0.key) }
    }

    /// One press. `slot` names the control, so its refusal is said there.
    @discardableResult
    func press(_ slot: String, _ action: TestMachineAction,
               wanted value: String? = nil) async -> (ok: Bool, id: String) {
        guard !busy.contains(slot) else { return (false, "") }
        busy.insert(slot)
        refusals[slot] = nil
        wanted[slot] = value
        let (result, id) = await send(action)
        if !result.ok {
            refusals[slot] = result.detail.isEmpty ? "Dark Army refused it. Try again."
                : result.detail
            wanted[slot] = nil
        } else if case .check(let id) = action {
            checkedAt[id] = Date()
        }
        // Busy until an answer asked for after the press is on screen, or for
        // a quarter of a minute at most.
        let pressed = asked
        let limit = Date().addingTimeInterval(15)
        await load()
        while landed <= pressed, !failed, !tooOld, Date() < limit {
            try? await Task.sleep(nanoseconds: 200_000_000)
            if landed <= pressed { await load() }
        }
        busy.remove(slot)
        return (result.ok, id)
    }

    /// The sheet was opened or stands on another step: what was refused
    /// elsewhere in it is over.
    func leaveSteps(but kept: Set<String> = []) {
        let left = refusals.filter { !$0.key.contains(":step") || kept.contains($0.key) }
        if left != refusals { refusals = left }
    }
}

struct TestMachinesPage: View {
    @ObservedObject var client: DaemonClient
    @StateObject private var state: TestMachinesState

    init(client: DaemonClient, state: TestMachinesState? = nil) {
        self.client = client
        _state = StateObject(wrappedValue: state ?? TestMachinesState(client: client))
    }

    enum Standing { case page, loading, failed, tooOld }

    /// Only an answer from Dark Army can say that it is too old.
    static func standing(available: Bool, pictured: Bool, silent: Bool, failed: Bool,
                         tooOld: Bool) -> Standing {
        if available, !tooOld { return .page }
        if silent || failed { return .failed }
        return tooOld || pictured ? .tooOld : .loading
    }

    private var pictured: Bool { client.snapshot.generatedAt > 0 }

    private var section: TestMachinesSection { client.snapshot.testMachines }

    private var add: LookVerb {
        LookVerb(id: "add", title: "Add a machine", symbol: "plus", role: .main) {
            state.sheet = .init(id: "")
        }
    }

    var body: some View {
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Look.canvas)
            // On opening, on every change the daemon counts, and every half
            // minute while the page can be seen.
            .task(id: "\(client.visible)|\(pictured)|\(section.available)|\(section.serial)") {
                guard client.visible else { return }
                while !Task.isCancelled {
                    await state.reload()
                    try? await Task.sleep(nanoseconds: 30_000_000_000)
                }
            }
            .sheet(item: $state.sheet) { sheet in
                TestMachineAddSheet(state: state, id: sheet.id, asked: sheet.step,
                                    machine: { id in section.machines.first { $0.id == id } }) {
                    state.sheet = nil
                }
                .environment(\.agentChatterRunning, client.visible)
            }
    }

    @ViewBuilder
    private var content: some View {
        switch Self.standing(available: section.available, pictured: pictured,
                             silent: client.link.isSilent, failed: state.failed,
                             tooOld: state.tooOld) {
        case .loading: LookLoading("Reading the testing machines")
        case .failed:
            LookFailed(title: "Testing Machines did not load",
                       detail: "Dark Army does not answer. This page fills in once it does.",
                       retry: { Task { await state.load() } })
        case .tooOld:
            LookEmptyPage(symbol: WindowPlace.testMachines.symbol,
                          title: "Restart Dark Army to use this page",
                          detail: "The part that runs in the background is older than this window.")
        case .page: listed
        }
    }

    @ViewBuilder
    private var listed: some View {
        if section.machines.isEmpty {
            VStack(spacing: 0) {
                leftovers.padding(Look.Size.edge)
                if section.usable {
                    LookEmptyPage(symbol: WindowPlace.testMachines.symbol,
                                  title: "No other Macs yet",
                                  detail: "Have a spare Mac? Dark Army can send test runs there when it is free, so this one stays quick. Only the result comes back. This is for people who work on Dark Army itself.",
                                  verb: add)
                } else {
                    LookEmptyPage(symbol: WindowPlace.testMachines.symbol,
                                  title: "There is nothing to send from this Mac",
                                  detail: "Only Dark Army's own tests can run on another Mac, and its code is not here.")
                }
            }
        } else {
            ScrollView {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    HStack(spacing: Look.Size.gap) {
                        Text("Other Macs that run tests for you.")
                            .lookFont(.body).foregroundStyle(Look.muted)
                        Spacer(minLength: 0)
                        if section.usable { LookVerbButton(verb: add) }
                    }
                    if !section.usable {
                        LookBanner(tone: .warning, title: "Nothing is sent from this Mac",
                                   detail: "Only Dark Army's own tests can run on another Mac, and its code is not here.")
                    }
                    leftovers
                    ForEach(section.machines) { machine in
                        TestMachineCard(machine: machine, state: state)
                    }
                    here
                    past
                }
                .frame(maxWidth: 940, alignment: .leading)
                .frame(maxWidth: .infinity)
                .padding(Look.Size.edge)
            }
        }
    }

    // MARK: - what a removal left behind

    @ViewBuilder
    private var leftovers: some View {
        let rows = (state.answer?.leftovers ?? []).filter { !state.hiddenLeftovers.contains($0) }
        ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
            LookCard {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(row.words).lookFont(.body).foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 8)
                        LookVerbButton(verb: LookVerb(id: "hide", title: "Hide", role: .quiet) {
                            state.hiddenLeftovers.append(row)
                        }, size: .small)
                    }
                    if !row.copy.isEmpty { TestMachineCopyLine(line: row.copy) }
                }
            }
        }
    }

    // MARK: - this Mac

    private var here: some View {
        let here = section.here
        let reading = section.hereReading(vitals: client.snapshot.vitals,
                                          power: client.snapshot.power)
        return LookCard {
            VStack(alignment: .leading, spacing: 10) {
                HStack(spacing: 8) {
                    Text("This Mac").lookFont(.strong).foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    LookTag(words: here.runs.isEmpty ? "Free" : "Testing",
                            tone: here.runs.isEmpty ? .plain : .good)
                    Spacer(minLength: 8)
                    Text(TestMachineWords.line(runs: here.runs.count, waiting: here.waiting))
                        .lookFont(.body).foregroundStyle(Look.muted)
                }
                if !reading.isEmpty { TestMachineFacts(reading: reading, short: true) }
                ForEach(Array(here.runs.enumerated()), id: \.offset) { _, run in
                    TestMachineRunLine(run: run)
                }
                if !here.line.isEmpty {
                    Text(TestMachineWords.waiting(here.line))
                        .lookFont(.body).foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !here.stays.isEmpty { stays(here.stays) }
            }
        }
    }

    /// Why runs are here while another Mac is free.
    private func stays(_ rows: [TestMachinesHere.Stay]) -> some View {
        let name = { (id: String) in section.machines.first { $0.id == id }?.name ?? "the other Mac" }
        return VStack(alignment: .leading, spacing: 4) {
            Text("Why not on \(name(rows[0].machine)), which is free")
                .lookFont(.detail, .semibold).foregroundStyle(Look.muted)
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                Text("\(TestMachineWords.capital(TestMachineWords.kind(row.kind))): "
                     + TestMachineWords.stays(row.why, name(row.machine), until: row.until))
                    .lookFont(.body).foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }

    // MARK: - recent runs

    @ViewBuilder
    private var past: some View {
        if let answer = state.answer {
            LookCard {
                VStack(alignment: .leading, spacing: 10) {
                    Text("Recent runs").lookFont(.strong).foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    if answer.runs.isEmpty {
                        Text("Runs are listed here once the first one has ended.")
                            .lookFont(.body).foregroundStyle(Look.muted)
                    }
                    // Every row folds together, so the columns stay columns.
                    ViewThatFits(in: .horizontal) {
                        rows(answer.runs, folded: false)
                            .frame(minWidth: 0, idealWidth: 720, maxWidth: .infinity)
                        rows(answer.runs, folded: true)
                    }
                }
            }
        } else if state.failed {
            LookCard {
                LookFailed(title: "The settings and past runs did not load",
                           detail: "Dark Army did not answer.",
                           retry: { Task { await state.load() } })
                    .padding(.vertical, Look.Size.gap)
            }
        } else {
            LookLoading("Reading the settings and past runs")
                .padding(.vertical, Look.Size.edge)
        }
    }

    private func rows(_ runs: [TestMachineRow], folded: Bool) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(runs.enumerated()), id: \.offset) { _, row in
                TestMachinePastRow(row: row, machine: place(row), folded: folded)
            }
        }
    }

    private func place(_ row: TestMachineRow) -> String {
        if !row.compared.isEmpty { return "Both Macs" }
        if row.machine.isEmpty { return "This Mac" }
        return section.machines.first { $0.id == row.machine }?.name ?? "A removed Mac"
    }
}

private struct TestMachinePastRow: View {
    let row: TestMachineRow
    let machine: String
    let folded: Bool

    private var tag: (words: String, tone: LookTag.Tone, symbol: String?) {
        let outcome = TestMachineWords.outcome(row)
        switch outcome.good {
        case true?: return (outcome.words, .plain, "checkmark")
        case false?: return (outcome.words, .failed, "xmark")
        case nil: return (outcome.words, .plain, nil)
        }
    }

    private var took: String { row.seconds.map(TestMachineWords.minutes) ?? "" }

    private var what: some View {
        let why = TestMachineWords.whyHere(row.whyHere)
        return VStack(alignment: .leading, spacing: 1) {
            Text(TestMachineWords.title(row.title, kind: row.kind, trial: row.trial))
                .lookFont(.body).foregroundStyle(Look.text).lineLimit(1)
            if folded {
                Text([TestMachineWords.time(row.at), machine, took]
                    .filter { !$0.isEmpty }.joined(separator: "  \u{00B7}  "))
                    .lookFont(.detail).monospacedDigit().foregroundStyle(Look.muted)
                    .lineLimit(1)
            }
            let here = row.machine.isEmpty && !why.isEmpty ? "here, because \(why)" : ""
            // The title says the kind where a run has no card, or is a trial.
            let kind = row.title.isEmpty || row.trial ? "" : TestMachineWords.kind(row.kind)
            let detail = [kind, here].filter { !$0.isEmpty }.joined(separator: ", ")
            if !detail.isEmpty {
                Text(TestMachineWords.capital(detail))
                    .lookFont(.detail).foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var mark: some View {
        LookTag(words: tag.words, symbol: tag.symbol, tone: tag.tone)
    }

    var body: some View {
        Group { if folded { narrow } else { wide } }
            .accessibilityElement(children: .combine)
    }

    private var narrow: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            what
            mark.fixedSize()
        }
    }

    private var wide: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            Text(TestMachineWords.time(row.at))
                .lookFont(.detail).monospacedDigit().foregroundStyle(Look.muted)
                .frame(width: 92, alignment: .leading)
            what
            Text(machine).lookFont(.body).foregroundStyle(Look.muted)
                .lineLimit(1).frame(width: 120, alignment: .leading)
            mark.frame(width: 128, alignment: .leading)
            Text(took)
                .lookFont(.detail).monospacedDigit().foregroundStyle(Look.muted)
                .frame(width: 88, alignment: .trailing)
        }
    }
}
