import AppKit
import SwiftUI

// Adding a Mac: six steps, one open at a time. The daemon says how far it is,
// so the sheet can be closed and gone on with later, on any step.

enum TestMachineAddStep: Int, CaseIterable, Comparable {
    case which = 1, other, same, ready, prepare, trial

    static func < (a: Self, b: Self) -> Bool { a.rawValue < b.rawValue }

    var title: String {
        switch self {
        case .which: return "Which Mac?"
        case .other: return "On the other Mac"
        case .same: return "Is it the right one?"
        case .ready: return "Is it ready?"
        case .prepare: return "Prepare it"
        case .trial: return "Trial run"
        }
    }

    /// The step the daemon waits on; the first where there is no Mac yet.
    static func current(_ detail: TestMachineDetail?) -> Self {
        guard let detail else { return .which }
        switch detail.step {
        case .address: return detail.pasteLine.isEmpty ? .which : .other
        case .trust: return detail.fingerprintSeen.isEmpty ? .other : .same
        // The daemon counts the step once every check is good.
        case .checks: return .ready
        case .prepare: return detail.blocked ? .ready : .prepare
        case .trial, .done: return .trial
        }
    }

    /// The one step standing open. A step asked for by hand wins while it has
    /// been reached; advice from the checks is read before Prepare.
    static func open(_ detail: TestMachineDetail?, asked: Self?, adviceRead: Bool) -> Self {
        let current = current(detail)
        if let asked, asked <= current { return asked }
        if current == .prepare, !adviceRead, detail?.job == nil, (detail?.warnings ?? 0) > 0 {
            return .ready
        }
        return current
    }
}

/// A line to paste elsewhere, with a button that says it was copied.
struct TestMachineCopyLine: View {
    let line: String
    var copy: (String) -> Void = CommClipboard.copy
    @State private var copied = false

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
        HStack(alignment: .center, spacing: 10) {
            Text(line)
                .font(Theme.mono(Look.TypeSize.fine))
                .foregroundStyle(Look.text)
                .lineLimit(2)
                .truncationMode(.middle)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
            LookVerbButton(verb: LookVerb(id: "copy", title: copied ? "Copied" : "Copy",
                                          symbol: copied ? "checkmark" : "doc.on.doc",
                                          role: .outlined,
                                          spoken: copied ? "Copied" : "Copy the line") {
                copy(line)
                copied = true
            }, size: .small)
                .fixedSize()
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .background(shape.fill(Look.well))
        .lookContrastEdge(shape)
        .onChange(of: line) { _, _ in copied = false }
        .task(id: copied) {
            guard copied else { return }
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            if !Task.isCancelled { copied = false }
        }
    }
}

struct TestMachineAddSheet: View {
    @ObservedObject var state: TestMachinesState
    let machine: (String) -> TestMachine?
    let close: () -> Void

    @State private var id: String
    @State private var asked: TestMachineAddStep?
    @State private var newName = ""
    @State private var address = ""
    @State private var adviceRead = false
    @State private var differs = false
    @State private var ask: LookAsk?
    @FocusState private var nameHolds: Bool

    init(state: TestMachinesState, id: String, asked: TestMachineAddStep? = nil,
         differs: Bool = false, machine: @escaping (String) -> TestMachine?,
         close: @escaping () -> Void) {
        self.state = state
        self.machine = machine
        self.close = close
        _id = State(initialValue: id)
        _asked = State(initialValue: asked)
        _differs = State(initialValue: differs)
        _newName = State(initialValue: machine(id)?.name ?? "")
        _address = State(initialValue: state.answer?.detail(id)?.address ?? "")
    }

    private var detail: TestMachineDetail? { state.answer?.detail(id) }
    private var finished: Bool { detail?.step == .done }
    private var called: String {
        let known = machine(id)?.name ?? newName
        return known.isEmpty ? "the other Mac" : known
    }

    private func slot(_ step: TestMachineAddStep) -> String { "\(id):step\(step.rawValue)" }
    private func busy(_ step: TestMachineAddStep) -> Bool { state.busy.contains(slot(step)) }
    /// A look again that failed goes back a step, and is said there.
    private func refusal(_ step: TestMachineAddStep) -> String? {
        state.refusals[slot(step)] ?? (step == .other ? state.refusals[slot(.same)] : nil)
    }

    var body: some View {
        let current = TestMachineAddStep.current(detail)
        let open = TestMachineAddStep.open(detail, asked: asked, adviceRead: adviceRead)
        VStack(spacing: 0) {
            HStack {
                Text(finished ? called : (id.isEmpty ? "Add a machine" : "Set up \(called)"))
                    .lookFont(.lead).foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 20).padding(.top, 18).padding(.bottom, 10)
            // Where a Mac stands is known only from the answer.
            if !id.isEmpty, detail == nil {
                Group {
                    if state.failed {
                        LookFailed(title: "Its set-up did not load",
                                   detail: "Dark Army did not answer.",
                                   retry: { Task { await state.load() } })
                    } else {
                        LookLoading("Reading how far it is")
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(TestMachineAddStep.allCases, id: \.self) { step in
                            row(step, open: step == open, done: finished || step < current,
                                reached: step <= current)
                        }
                    }
                    .padding(.horizontal, 12)
                }
            }
            HStack {
                Text(finished ? "" : (id.isEmpty ? "No password is ever typed into Dark Army."
                                      : "You can close this and go on later."))
                    .lookFont(.detail).foregroundStyle(Look.muted)
                Spacer(minLength: 0)
                LookVerbButton(verb: LookVerb(id: "close", title: "Close", role: .plain,
                                              action: close))
                    .keyboardShortcut(.cancelAction)
            }
            .padding(.horizontal, 20).padding(.vertical, 14)
        }
        .frame(width: 580, height: 560)
        .background(Look.canvas)
        .onAppear {
            state.leaveSteps()
            if id.isEmpty { nameHolds = true }
            if asked == .ready { press(.ready, .check(id)) }
        }
        // Another step is the daemon's news: what was opened by hand closes.
        // The first answer is no such news: the step the menu asked for stays.
        .onChange(of: detail == nil ? nil : current) { before, _ in
            if before != nil { asked = nil }
        }
        .onChange(of: open) { _, open in
            state.leaveSteps(but: open == .other ? [slot(.other), slot(.same)] : [slot(open)])
        }
        // The sheet can be open before the answer is in.
        .onChange(of: detail?.address) { _, known in
            if address.isEmpty, let known { address = known }
        }
    }

    // MARK: - one step

    private func row(_ step: TestMachineAddStep, open: Bool, done: Bool,
                     reached: Bool) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return VStack(alignment: .leading, spacing: 12) {
            DecryptButton { if reached, !open { asked = step } } label: {
                HStack(spacing: 10) {
                    Image(systemName: done ? "checkmark.circle.fill" : "\(step.rawValue).circle")
                        .font(.system(size: 17))
                        .foregroundStyle(done || open ? Look.accent : Look.muted)
                        .accessibilityHidden(true)
                    Text(step.title)
                        .lookFont(.body, open ? .semibold : .regular)
                        .foregroundStyle(reached ? Look.text : Look.muted)
                    Spacer(minLength: 8)
                    if !open, done {
                        Text(outcome(step)).lookFont(.detail).foregroundStyle(Look.muted)
                            .lineLimit(1)
                    }
                }
                .frame(minHeight: Look.Size.row)
            }
            .buttonStyle(LookBareStyle(shape: RoundedRectangle(cornerRadius: 6, style: .continuous)))
            .disabled(!reached)
            .accessibilityLabel("Step \(step.rawValue), \(step.title)")
            .accessibilityValue(open ? "open" : (done ? "done, \(outcome(step))" : "not yet"))
            if open {
                VStack(alignment: .leading, spacing: 12) {
                    content(step)
                    if let refusal = refusal(step) { LookRefused(words: refusal) }
                }
                .padding(.leading, 28)
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, open ? 10 : 2)
        .background { if open { shape.fill(Look.card) } }
        .accessibilityElement(children: .contain)
    }

    /// What a finished step came to, on its folded line.
    private func outcome(_ step: TestMachineAddStep) -> String {
        switch step {
        case .which: return called
        case .other: return "Login and key are there"
        case .same: return "You said it is"
        case .ready:
            let warnings = detail?.warnings ?? 0
            return warnings == 0 ? "All good" : "\(warnings) to know about"
        case .prepare: return "The project is there"
        case .trial: return trialWords ?? "Passed"
        }
    }

    @ViewBuilder
    private func content(_ step: TestMachineAddStep) -> some View {
        switch step {
        case .which: which
        case .other: other
        case .same: same
        case .ready: ready
        case .prepare: prepare
        case .trial: trial
        }
    }

    private func words(_ text: String, muted: Bool = false) -> some View {
        Text(text).lookFont(.body).foregroundStyle(muted ? Look.muted : Look.text)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func press(_ step: TestMachineAddStep, _ action: TestMachineAction,
                       then: @escaping (String) -> Void = { _ in }) {
        Task { @MainActor in
            let answer = await state.press(slot(step), action)
            if answer.ok { then(answer.id) }
        }
    }

    // MARK: - 1

    private var typedName: String { newName.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var typedAddress: String { address.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var which: some View {
        VStack(alignment: .leading, spacing: 12) {
            field("Name", "MacBook Air", $newName, "What you want to call it here.")
                .focused($nameHolds)
            field("Address", "dark-army-tests@macbook-air.local", $address,
                  "A login for tests, then @, then that Mac's network name. You make the login in the next step. The network name is on that Mac in System Settings, General, Sharing, at the bottom. A Tailscale name or a number works too.")
            LookVerbButton(verb: LookVerb(id: "save", title: busy(.which) ? "Saving…"
                                          : (id.isEmpty ? "Continue" : "Save"),
                                          role: .main, action: save))
                .keyboardShortcut(.defaultAction)
                .disabled(typedName.isEmpty || typedAddress.isEmpty || busy(.which))
            if !id.isEmpty {
                words("A new address means it has to be checked and trusted again.", muted: true)
            }
        }
    }

    private func field(_ label: String, _ hint: String, _ text: Binding<String>,
                       _ note: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).lookFont(.detail, .semibold).foregroundStyle(Look.muted)
                .accessibilityHidden(true)
            TextField(hint, text: text)
                .textFieldStyle(.roundedBorder)
                .lookFont(.body)
                .disableAutocorrection(true)
                .accessibilityLabel(label)
                .accessibilityHint(note)
            Text(note).lookFont(.detail).foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityHidden(true)
        }
    }

    private func save() {
        guard !id.isEmpty else {
            let slot = slot(.which)
            Task { @MainActor in
                let answer = await state.press(slot, .add(name: typedName, address: typedAddress))
                guard answer.ok else { return }
                // An older answer names no id: the address finds it.
                id = answer.id.isEmpty
                    ? state.answer?.machines.first { $0.address == typedAddress }?.id ?? ""
                    : answer.id
                asked = nil
            }
            return
        }
        var changes: [TestMachineChange] = []
        if typedName != machine(id)?.name { changes.append(.name(typedName)) }
        let moved = typedAddress != detail?.address
        if moved { changes.append(.address(typedAddress)) }
        guard let first = changes.first else { return finishRename(moved: false) }
        press(.which, .set(id, changes.dropFirst().reduce(first) { $0.and($1) })) { _ in
            finishRename(moved: moved)
        }
    }

    /// A finished Mac that only got a new name needs nothing more.
    private func finishRename(moved: Bool) {
        if finished, !moved { close() } else { asked = nil }
    }

    // MARK: - 2

    private var other: some View {
        VStack(alignment: .leading, spacing: 12) {
            direction("a", "In System Settings, Users & Groups, add a standard user for tests: \(login). Sign in as that user and stay signed in.")
            direction("b", "In System Settings, General, Sharing, turn on Remote Login for that user only.")
            direction("c", "Open Terminal there, still as that user, paste this line and press Return. It holds no secret, so send it over any way you like.")
            if let line = detail?.pasteLine, !line.isEmpty {
                TestMachineCopyLine(line: line)
            }
            LookVerbButton(verb: LookVerb(id: "look", title: busy(.other) ? "Looking for it…"
                                          : "That's done, find it", role: .main) {
                differs = false
                // Also on a Mac trusted before: the new code is to be seen.
                press(.other, .look(id)) { _ in asked = .same }
            })
                .keyboardShortcut(.defaultAction)
                .disabled(busy(.other))
        }
    }

    private var login: String {
        let login = (detail?.address ?? address).split(separator: "@").first.map(String.init) ?? ""
        return login.isEmpty ? "any name you like" : login
    }

    private func direction(_ mark: String, _ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text(mark).lookFont(.body, .semibold).foregroundStyle(Look.muted)
                .frame(width: 12)
            words(text)
        }
    }

    // MARK: - 3

    @ViewBuilder
    private var same: some View {
        if differs {
            words("Then this may be another Mac answering at that address. Nothing was sent to it.")
            words("Look again first: the line may have been pasted on a different Mac. If the codes still differ, remove this one and start again.", muted: true)
            HStack(spacing: Look.Size.gap) {
                LookVerbButton(verb: LookVerb(id: "again", title: busy(.same) ? "Looking…"
                                              : "Look again", role: .main) {
                    press(.same, .look(id)) { _ in
                        differs = false
                        asked = .same
                    }
                })
                LookVerbButton(verb: LookVerb(id: "remove", title: "Remove it",
                                              role: .destructive) {
                    ask = TestMachineCard.removal(id, called) {
                        press(.same, .remove(id)) { _ in close() }
                    }
                })
                    .lookAsk($ask)
            }
            .disabled(busy(.same))
        } else if detail?.fingerprintSeen.isEmpty != false {
            words("Dark Army asks that Mac for its code, and you compare it with the one Terminal showed there.")
            LookVerbButton(verb: LookVerb(id: "look", title: busy(.same) ? "Looking…" : "Look",
                                          role: .main) {
                press(.same, .look(id)) { _ in asked = .same }
            })
                .keyboardShortcut(.defaultAction)
                .disabled(busy(.same))
        } else {
            words("After you pasted the line, Terminal there showed a code. Is it the same as this one?")
            Text(detail?.fingerprintSeen ?? "")
                .font(Theme.mono(Look.TypeSize.body))
                .foregroundStyle(Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 10).padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
                    .fill(Look.well))
                .accessibilityLabel("Code of the Mac at that address")
                .accessibilityValue(detail?.fingerprintSeen ?? "")
            words("It proves that this Mac talks to yours and to no other.", muted: true)
            HStack(spacing: Look.Size.gap) {
                LookVerbButton(verb: LookVerb(id: "match", title: busy(.same) ? "One moment…"
                                              : "They match", role: .main) {
                    let seen = detail?.fingerprintSeen ?? ""
                    press(.same, .trust(id, fingerprint: seen)) { _ in
                        asked = .ready
                        press(.ready, .check(id))
                    }
                })
                LookVerbButton(verb: LookVerb(id: "differ", title: "They differ", role: .plain) {
                    differs = true
                })
            }
            .disabled(busy(.same))
        }
    }

    // MARK: - 4

    @ViewBuilder
    private var ready: some View {
        let checks = detail?.checks ?? []
        let asking = busy(.ready) || state.isChecking(id)
        if checks.isEmpty {
            if asking {
                LookLoading("Checking \(called)")
            } else {
                words("Dark Army looks at that Mac and says what is missing.")
            }
        } else {
            let fine = checks.filter { $0.state == .ok || $0.state == .waiting }
            LazyVGrid(columns: [GridItem(.flexible(), alignment: .leading),
                                GridItem(.flexible(), alignment: .leading)],
                      alignment: .leading, spacing: 8) {
                ForEach(Array(fine.enumerated()), id: \.offset) { _, check in mark(check) }
            }
            let rest = checks.filter { $0.state == .bad } + checks.filter { $0.state == .warn }
            ForEach(Array(rest.enumerated()), id: \.offset) { _, check in
                VStack(alignment: .leading, spacing: 5) {
                    mark(check)
                    VStack(alignment: .leading, spacing: 6) {
                        if !check.fix.isEmpty { words(check.fix, muted: true) }
                        if !check.copy.isEmpty { TestMachineCopyLine(line: check.copy) }
                    }
                    .padding(.leading, 24)
                }
            }
        }
        if detail?.blocked == true {
            words("Put right what is marked in red, then check again.")
        }
        HStack(spacing: Look.Size.gap) {
            let onward = !checks.isEmpty && detail?.blocked == false
                && detail?.checking == false && detail?.step != .checks
            if onward {
                LookVerbButton(verb: LookVerb(id: "on", title: finished ? "Done" : "Continue",
                                              role: .main) {
                    if finished { return close() }
                    adviceRead = true
                    asked = nil
                })
                    .keyboardShortcut(.defaultAction)
                    .disabled(asking)
            }
            LookVerbButton(verb: LookVerb(id: "check", title: asking ? "Checking…"
                                          : (checks.isEmpty ? "Check it" : "Check again"),
                                          role: onward ? .plain : .main) {
                press(.ready, .check(id))
            })
                .disabled(asking)
        }
    }

    private func mark(_ check: TestMachineDetail.Check) -> some View {
        let look: (symbol: String, ink: LookColor, spoken: String)
        switch check.state {
        case .ok: look = ("checkmark.circle.fill", Look.accent, "good")
        case .warn: look = ("exclamationmark.triangle.fill", Look.warning, "to know about")
        case .bad: look = ("xmark.circle.fill", Look.danger, "missing")
        case .waiting: look = ("circle.dotted", Look.muted, "not checked yet")
        }
        return HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: look.symbol).foregroundStyle(look.ink)
                .frame(width: 16)
                .accessibilityLabel(look.spoken)
            Text(check.words.isEmpty ? check.id.capitalized : check.words)
                .foregroundStyle(check.state == .waiting ? Look.muted : Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        .lookFont(.body)
        .accessibilityElement(children: .combine)
    }

    // MARK: - 5 and 6

    private var prepare: some View {
        job("prepare", .prepare,
            before: "Dark Army copies the project and its test tools to that Mac. It takes a few minutes the first time.",
            verb: finished ? "Prepare again" : "Prepare", action: .prepare(id))
    }

    /// "Passed, 15 min", or how the last trial went wrong.
    private var trialWords: String? {
        if let trouble = detail?.trouble("trial") { return trouble }
        guard let row = state.answer?.trial(id) else { return nil }
        let took = row.seconds.map { ", \(TestMachineWords.minutes($0))" } ?? ""
        switch row.result {
        case "passed": return "Passed\(took)"
        case "failed": return "Some tests failed there\(took)"
        default: return "It gave no result\(took)"
        }
    }

    @ViewBuilder
    private var trial: some View {
        if finished, detail?.job == nil {
            let good = detail?.trouble("trial") == nil
                && (state.answer?.trial(id).map { $0.result == "passed" } ?? true)
            HStack(spacing: 8) {
                Image(systemName: good ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                    .foregroundStyle(good ? Look.accent : Look.warning)
                    .accessibilityHidden(true)
                Text(trialWords ?? "Passed").lookFont(.strong).foregroundStyle(Look.text)
            }
            words(TestMachineWords.ready(called, good: good, on: machine(id)?.on ?? true,
                                         when: detail?.when ?? "free"))
            HStack(spacing: Look.Size.gap) {
                LookVerbButton(verb: LookVerb(id: "done", title: "Done", role: .main,
                                              action: close))
                    .keyboardShortcut(.defaultAction)
                LookVerbButton(verb: LookVerb(id: "trial", title: "Run it again", role: .plain) {
                    press(.trial, .trial(id))
                })
                    .disabled(busy(.trial))
            }
        } else {
            job("trial", .trial,
                before: "One whole test run there, to see that everything works. It takes about 15 minutes, and this Mac stays free meanwhile.",
                verb: "Start the trial", action: .trial(id))
        }
    }

    /// Prepare and the trial are one shape: a sentence and a button, then a
    /// bar with Stop while it goes.
    @ViewBuilder
    private func job(_ kind: String, _ step: TestMachineAddStep, before: String,
                     verb: String, action: TestMachineAction) -> some View {
        if let job = detail?.job, job.kind == kind {
            words(job.words.isEmpty ? "Working on \(called)" : job.words)
            HStack(spacing: 10) {
                if let percent = job.percent {
                    LookProgressBar(value: Double(percent) / 100, spoken: TestMachineWords.percent(percent))
                        .frame(maxWidth: 240)
                    Text("\(percent)%").lookFont(.detail).monospacedDigit()
                        .foregroundStyle(Look.text)
                }
                TestMachineElapsed(since: job.since)
            }
            LookVerbButton(verb: LookVerb(id: "stop", title: busy(step) ? "Stopping…" : "Stop",
                                          role: .plain) { press(step, .stop(id)) })
                .disabled(busy(step))
        } else {
            if let trouble = kind == "trial" && state.answer?.trial(id)?.result != "passed"
                ? trialWords : detail?.trouble(kind) {
                Text(trouble).lookFont(.body, .semibold).foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
            words(before)
            LookVerbButton(verb: LookVerb(id: "go", title: busy(step) ? "Starting…" : verb,
                                          role: .main) { press(step, action) })
                .keyboardShortcut(.defaultAction)
                .disabled(busy(step))
        }
    }
}
