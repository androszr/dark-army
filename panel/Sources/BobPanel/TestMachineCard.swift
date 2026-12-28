import SwiftUI

// One Mac on the Testing Machines page: how it is, what it tests, how far it
// is trusted, and what it may do.

/// Load, warmth, room and power as short figures. What is not known is left
/// out rather than shown as nought.
struct TestMachineFacts: View {
    let reading: TestMachineReading
    /// This Mac's line: the processor, the chip and the memory alone.
    var short = false

    struct Fact: Identifiable, Equatable {
        let id: String
        let label: String
        let value: String
        var hot = false
        var symbol: String?
        var spoken: String?
    }

    static func facts(_ reading: TestMachineReading, short: Bool = false) -> [Fact] {
        var facts: [Fact] = []
        if let cpu = reading.cpu { facts.append(Fact(id: "cpu", label: "CPU", value: "\(cpu)%")) }
        let heat = [reading.chipC.map { "\($0)°" }, reading.isOld ? nil : reading.heat.map(TestMachineWords.heat)]
            .compactMap { $0 }.joined(separator: ", ")
        if !heat.isEmpty { facts.append(Fact(id: "chip", label: "Chip", value: heat, hot: true)) }
        if let memory = reading.memory {
            facts.append(Fact(id: "memory", label: "Memory", value: "\(memory)%"))
        }
        if short { return facts }
        if let battery = reading.battery {
            let plugged = reading.charging == true
            facts.append(Fact(id: "power", label: "Battery", value: "\(battery)%",
                              symbol: plugged ? "powerplug.fill" : nil,
                              spoken: plugged ? "on its charger" : nil))
        } else if let charging = reading.charging {
            facts.append(Fact(id: "power", label: charging ? "On charger" : "On battery", value: "yes"))
        }
        if let closed = reading.lidClosed {
            facts.append(Fact(id: "lid", label: "Lid", value: closed ? "closed" : "open"))
        }
        return facts
    }

    var body: some View {
        WrapLayout(spacing: 20, lineSpacing: 6) {
            ForEach(Self.facts(reading, short: short)) { fact in
                HStack(spacing: 5) {
                    Text(fact.label).foregroundStyle(Look.muted)
                    Text(fact.value).monospacedDigit()
                        .foregroundStyle(reading.isOld ? Look.muted
                                         : (fact.hot ? reading.heatInk : Look.text))
                    if let symbol = fact.symbol {
                        Image(systemName: symbol).foregroundStyle(Look.muted)
                            .accessibilityLabel(fact.spoken ?? "")
                    }
                }
                .lookFont(.body)
                .fixedSize()
                .accessibilityElement(children: .combine)
            }
        }
    }
}

/// One run going on now: what for, how far, how long.
struct TestMachineRunLine: View {
    let run: TestMachineRun

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(TestMachineWords.title(run.title, kind: run.kind, trial: run.trial))
                    .lookFont(.body, .semibold).foregroundStyle(Look.text)
                    .lineLimit(1)
                if !run.title.isEmpty, !run.trial {
                    Text(TestMachineWords.kind(run.kind))
                        .lookFont(.body).foregroundStyle(Look.muted).fixedSize()
                }
                Spacer(minLength: 0)
            }
            HStack(spacing: 10) {
                if let percent = run.percent {
                    LookProgressBar(value: Double(percent) / 100, spoken: TestMachineWords.percent(percent))
                        .frame(maxWidth: 260)
                    Text("\(percent)%").lookFont(.detail).monospacedDigit()
                        .foregroundStyle(Look.text).fixedSize()
                }
                TestMachineElapsed(since: run.since).fixedSize()
                Spacer(minLength: 0)
                if !run.commit.isEmpty {
                    Text("code \(String(run.commit.prefix(8)))")
                        .font(Theme.mono(Look.TypeSize.fine)).foregroundStyle(Look.muted)
                        .fixedSize()
                }
            }
            if run.compare {
                Text("This Mac tests the same code too, and decides.")
                    .lookFont(.detail).foregroundStyle(Look.muted)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

/// The last hour of the processor as thin bars, a gap where nothing was read.
struct TestMachineHour: View {
    let hour: [(at: Double, cpu: Double?)]

    /// The right edge is now, so a Mac that went silent leaves a gap there.
    static func bars(_ hour: [(at: Double, cpu: Double?)],
                     now: Double) -> [(minutesAgo: Double, cpu: Double)] {
        hour.compactMap { row in
            let ago = max(0, now - row.at) / 60
            return ago < 60 ? row.cpu.map { (ago, $0) } : nil
        }
    }

    var body: some View {
        let bars = Self.bars(hour, now: Date().timeIntervalSince1970)
        let known = bars.map(\.cpu)
        if known.count > 1 {
            HStack(spacing: 8) {
                Text("Last hour").lookFont(.detail).foregroundStyle(Look.muted).fixedSize()
                Canvas { context, size in
                    let step = size.width / 60
                    for bar in bars {
                        let x = size.width - CGFloat(bar.minutesAgo + 1) * step
                        let height = max(1, size.height * CGFloat(min(max(bar.cpu, 0), 100) / 100))
                        context.fill(Path(CGRect(x: x, y: size.height - height,
                                                 width: max(1, step - 0.6), height: height)),
                                     with: .style(Look.accent))
                    }
                }
                .frame(width: 180, height: 20)
                .overlay(alignment: .bottom) { Rectangle().fill(Look.line).frame(height: 1) }
            }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Processor over the last hour")
            .accessibilityValue("between \(Int(known.min() ?? 0)) and \(Int(known.max() ?? 0)) percent")
        }
    }
}

/// Ten marks and the count in words.
private struct TestMachineTrust: View {
    let trust: TestMachine.Trust
    let wrong: TestMachineRow?

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 10) {
                Text("Trust for merges").lookFont(.body, .semibold).foregroundStyle(Look.text)
                if !trust.alone {
                    HStack(spacing: 4) {
                        ForEach(0..<min(trust.needed, 20), id: \.self) { mark in
                            Image(systemName: mark < trust.matching ? "circle.fill" : "circle")
                                .font(.system(size: 8))
                                .foregroundStyle(mark < trust.matching ? Look.accent : Look.muted)
                        }
                    }
                    .accessibilityHidden(true)
                    Text("\(min(trust.matching, trust.needed)) of \(trust.needed) matching results")
                        .lookFont(.body).monospacedDigit().foregroundStyle(Look.text)
                }
            }
            Text(TestMachineWords.trust(trust))
                .lookFont(.detail).foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            if let wrong {
                Text("\(TestMachineWords.time(wrong.at)): it said yes where this Mac said no, so the count began again.")
                    .lookFont(.detail).foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }
}

struct TestMachineCard: View {
    let machine: TestMachine
    @ObservedObject var state: TestMachinesState
    @State private var open: Bool
    @State private var ask: LookAsk?

    init(machine: TestMachine, state: TestMachinesState, open: Bool = false) {
        self.machine = machine
        self.state = state
        _open = State(initialValue: open)
    }

    private var detail: TestMachineDetail? { state.answer?.detail(machine.id) }
    private var settingUp: Bool { machine.state == .settingUp }

    private func slot(_ name: String) -> String { "\(machine.id):\(name)" }

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: 12) {
                head
                refused("on")
                refused("remove")
                if settingUp { setUp } else { working }
            }
            .padding(.vertical, 2)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(machine.name)
    }

    // MARK: - the head

    private var head: some View {
        HStack(spacing: 10) {
            Text(machine.name).lookFont(.lead).foregroundStyle(Look.text)
                .lineLimit(1)
                .accessibilityAddTraits(.isHeader)
            LookTag(words: TestMachineWords.state(machine.state), symbol: machine.state.symbol,
                    tone: machine.state.tone)
                .fixedSize()
            Spacer(minLength: 8)
            if !settingUp {
                Toggle(isOn: switched) { Text("Send tests to \(machine.name)") }
                    .labelsHidden()
                    .toggleStyle(.switch)
                    .tint(Look.accent)
                    .clickable()
            }
            Menu {
                Button("Name and Address…") { state.sheet = .init(id: machine.id, step: .which) }
                Button(settingUp ? "Go On Setting Up…" : "Check It Again…") {
                    state.sheet = .init(id: machine.id, step: settingUp ? nil : .ready)
                }
                Divider()
                Button("Remove…", role: .destructive) { askRemove() }
            } label: {
                Image(systemName: "ellipsis").accessibilityHidden(true)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel("More about \(machine.name)")
            .lookAsk($ask)
        }
    }

    private var switched: Binding<Bool> {
        Binding(get: { state.wanted[slot("on")].map { $0 == "on" } ?? machine.on },
                set: { on in
                    Task {
                        await state.press(slot("on"), .set(machine.id, .on(on)),
                                          wanted: on ? "on" : "off")
                    }
                })
    }

    private func askRemove() {
        ask = Self.removal(machine.id, machine.name) {
            Task { await state.press(slot("remove"), .remove(machine.id)) }
        }
    }

    /// The one question before a Mac is taken off the list, here and in the sheet.
    static func removal(_ id: String, _ name: String, perform: @escaping () -> Void) -> LookAsk {
        LookAsk(
            id: id, title: "Remove \(name)?",
            detail: "It gets no more tests. Three things stay on that Mac: the test login, its folder of tests, and one line in its list of keys. You then get a line to paste there that clears the last two.",
            act: "Remove", keep: "Keep it", perform: perform)
    }

    @ViewBuilder
    private func refused(_ name: String) -> some View {
        if let words = state.refusals[slot(name)] { LookRefused(words: words) }
    }

    // MARK: - not finished yet

    private var setUp: some View {
        let step = detail.map { TestMachineAddStep.current($0) }
        return HStack(spacing: Look.Size.gap) {
            VStack(alignment: .leading, spacing: 2) {
                Text(step.map { "Step \($0.rawValue) of \(TestMachineAddStep.allCases.count): \($0.title)" }
                     ?? (state.failed ? "How far it is did not load" : "Reading how far it is…"))
                    .lookFont(.body).foregroundStyle(Look.text)
                if let job = detail?.job {
                    HStack(spacing: 8) {
                        if !job.words.isEmpty {
                            Text(job.words).lookFont(.detail).foregroundStyle(Look.muted)
                        }
                        TestMachineElapsed(since: job.since)
                    }
                } else {
                    Text("It gets no tests until this is finished.")
                        .lookFont(.detail).foregroundStyle(Look.muted)
                }
            }
            Spacer(minLength: 0)
            LookVerbButton(verb: LookVerb(id: "go_on", title: "Go on", role: .outlined,
                                          spoken: TestMachineWords.goOn(machine.name)) {
                state.sheet = .init(id: machine.id)
            })
        }
    }

    // MARK: - at work

    @ViewBuilder
    private var working: some View {
        let why = TestMachineWords.whyNow(machine.why)
        if machine.state != .testing, !why.isEmpty {
            Text(why).lookFont(.body)
                .foregroundStyle(machine.state == .notReady ? Look.warning : Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        ForEach(Array(machine.rests.enumerated()), id: \.offset) { _, rest in
            Text(TestMachineWords.rest(rest)).lookFont(.body).foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        VStack(alignment: .leading, spacing: 8) {
            if machine.reading.isEmpty {
                Text(machine.reading.oldSince.map {
                    "Last heard from at \(TestMachineWords.time($0))."
                } ?? "No reading yet.").lookFont(.body).foregroundStyle(Look.muted)
            } else {
                TestMachineFacts(reading: machine.reading)
                room
                if let old = machine.reading.oldSince {
                    Text("These figures are from \(TestMachineWords.time(old)), the last time it answered.")
                        .lookFont(.detail).foregroundStyle(Look.muted)
                } else if machine.reading.isOld {
                    Text("These figures are from the last time it answered.")
                        .lookFont(.detail).foregroundStyle(Look.muted)
                }
            }
            if let detail { TestMachineHour(hour: detail.hourCPU) }
        }
        rule
        if machine.runs.isEmpty {
            Text(TestMachineWords.last(machine.last)
                 + (machine.last?.seconds.map { ", took \(TestMachineWords.minutes($0))" } ?? ""))
                .lookFont(.body).foregroundStyle(Look.muted)
        } else {
            ForEach(Array(machine.runs.enumerated()), id: \.offset) { _, run in
                TestMachineRunLine(run: run)
            }
        }
        if detail?.kinds["merges"]?.on ?? true {
            rule
            TestMachineTrust(trust: machine.trust, wrong: machine.trust.alone ? nil
                             : state.answer?.wrongYes(machine.id))
        }
        if let detail {
            rule
            VStack(alignment: .leading, spacing: 14) {
                Text("Tests it runs").lookFont(.body, .semibold).foregroundStyle(Look.text)
                    .accessibilityAddTraits(.isHeader)
                ForEach(TestMachineWords.kinds, id: \.self) { kind in
                    // One kind and what belongs to it stand close together.
                    VStack(alignment: .leading, spacing: 6) { kindRow(kind, detail) }
                }
            }
            rule
            settings(detail)
        }
    }

    /// What is free on its disk, and what the tests take of it.
    @ViewBuilder
    private var room: some View {
        let words = TestMachineWords.room(machine.reading)
        if !(words.free + words.tests).isEmpty {
            VStack(alignment: .leading, spacing: 1) {
                if !words.free.isEmpty {
                    Text(words.free).lookFont(.body).monospacedDigit()
                        .foregroundStyle(machine.reading.isOld ? Look.muted
                                         : (machine.reading.diskIsLow ? Look.warning : Look.text))
                }
                if !words.tests.isEmpty {
                    Text(words.tests).lookFont(.detail).monospacedDigit()
                        .foregroundStyle(Look.muted)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityElement(children: .combine)
        }
    }

    private var rule: some View { Rectangle().fill(Look.line).frame(height: 1) }

    // MARK: - what it may do

    private func settings(_ detail: TestMachineDetail) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            DecryptButton { open.toggle() } label: {
                HStack(spacing: 8) {
                    Image(systemName: open ? "chevron.down" : "chevron.right")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(Look.muted).frame(width: 12)
                    Text("What it may do").lookFont(.body, .semibold).foregroundStyle(Look.text)
                    if !open {
                        Text(summary(detail)).lookFont(.body).foregroundStyle(Look.muted)
                            .lineLimit(1)
                    }
                    Spacer(minLength: 0)
                }
                .frame(minHeight: Look.Size.small)
            }
            .buttonStyle(LookBareStyle(shape: RoundedRectangle(cornerRadius: 6, style: .continuous)))
            .accessibilityLabel("What it may do")
            .accessibilityValue(open ? "open" : summary(detail))
            if open {
                VStack(alignment: .leading, spacing: 6) { choices(detail) }
                    .padding(.leading, 20)
            }
        }
    }

    private func summary(_ detail: TestMachineDetail) -> String {
        "\(TestMachineWords.when(detail.when)), "
            + (detail.runsAtOnce == 1 ? "one run at a time" : "\(detail.runsAtOnce) runs at once")
    }

    @ViewBuilder
    private func choices(_ detail: TestMachineDetail) -> some View {
        pick("Send tests", "when", TestMachineWords.whens, now: detail.when,
             words: TestMachineWords.when) { .when($0) }
        pick("Whole test runs at once", "runs",
             (1...max(1, detail.runsMost)).map(String.init), now: "\(detail.runsAtOnce)",
             words: { $0 }) { .runsAtOnce(Int($0) ?? 1) }
        pick("Tests side by side in one run", "side",
             ["0"] + (detail.sideMost >= 2 ? (2...detail.sideMost).map(String.init) : []),
             now: "\(detail.sideBySide)",
             words: { value in
                 guard value == "0" else { return value }
                 return detail.automaticSide.map { "Automatic, \($0)" } ?? "Automatic"
             }) { .sideBySide(Int($0) ?? 0) }
    }

    private func row<Control: View>(_ words: String, note: String = "", warnings: [String] = [],
                                    _ name: String,
                                    @ViewBuilder control: () -> Control) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: Look.Size.gap) {
                VStack(alignment: .leading, spacing: 1) {
                    Text(words).lookFont(.body).foregroundStyle(Look.text)
                    if !note.isEmpty {
                        Text(note).lookFont(.detail).foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    ForEach(warnings, id: \.self) {
                        Text($0).lookFont(.detail).foregroundStyle(Look.warning)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: 8)
                control()
            }
            .frame(minHeight: Look.Size.row)
            // Never lower than its own words, however little room there is.
            .fixedSize(horizontal: false, vertical: true)
            refused(name)
        }
    }

    private func pick(_ words: String, _ name: String, _ values: [String], now: String,
                      words spell: @escaping (String) -> String,
                      change: @escaping (String) -> TestMachineChange) -> some View {
        // What the daemon holds is always on the list, whatever its bounds.
        let values = values.contains(now) ? values : values + [now]
        let chosen = Binding(get: { state.wanted[slot(name)] ?? now }, set: { (value: String) in
            guard value != now else { return }
            Task {
                await state.press(slot(name), .set(machine.id, change(value)), wanted: value)
            }
        })
        return row(words, name) {
            Picker(words, selection: chosen) {
                ForEach(values, id: \.self) { Text(spell($0)).tag($0) }
            }
            .labelsHidden()
            .pickerStyle(.menu)
            .fixedSize()
            .clickable()
            .disabled(values.count < 2)
        }
    }

    /// One kind of tests: its switch once it is proved there, a Try before that,
    /// and the trial's own progress while it goes.
    @ViewBuilder
    private func kindRow(_ kind: String, _ detail: TestMachineDetail) -> some View {
        let setting = detail.kinds[kind] ?? TestMachineDetail.Kind()
        let words = TestMachineWords.kindSetting(kind)
        let trial = TestMachineWords.trialOf(kind)
        let going = trial != nil && detail.trying?.test == trial ? detail.trying : nil
        row(words, note: going == nil && trial != nil
                ? TestMachineWords.trials(setting, machine.name) : "",
            warnings: going == nil ? [setting.said, setting.missing].filter { !$0.isEmpty } : [],
            kind) {
            if going == nil, let trial {
                // A trial would fail for what is missing; the next look finds it.
                if setting.missing.isEmpty { tryIt(kind, trial, setting, detail) }
                else { checkAgain(words) }
            }
            if setting.tried { kindSwitch(kind, words, setting) }
        }
        if let going { trying(going, kind) }
        // What both lack is put right once: the Mac app's row says how.
        if going == nil, !setting.missing.isEmpty,
           kind == "panel" || setting.copy.isEmpty || detail.kinds["panel"]?.copy != setting.copy {
            if !setting.fix.isEmpty {
                Text(setting.fix).lookFont(.detail).foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !setting.copy.isEmpty { TestMachineCopyLine(line: setting.copy) }
        }
        refused("try:\(kind)")
        if !setting.missing.isEmpty { refused("check:\(words)") }
    }

    private func kindSwitch(_ kind: String, _ words: String,
                            _ setting: TestMachineDetail.Kind) -> some View {
        let on = Binding(get: {
            state.wanted[slot(kind)].map { $0 == "on" } ?? setting.on
        }, set: { (on: Bool) in
            Task {
                await state.press(slot(kind), .set(machine.id, .kinds([kind: on])),
                                  wanted: on ? "on" : "off")
            }
        })
        return Toggle(isOn: on) { Text(words) }
            .labelsHidden()
            .toggleStyle(.switch)
            .controlSize(.small)
            .tint(Look.accent)
            .clickable()
    }

    private func tryIt(_ kind: String, _ trial: String, _ setting: TestMachineDetail.Kind,
                       _ detail: TestMachineDetail) -> some View {
        let name = "try:\(kind)", busy = state.busy.contains(slot(name))
        let again = setting.last != nil || setting.tried
        return LookVerbButton(verb: LookVerb(
            id: name, title: busy ? "Starting…" : (again ? "Try again" : "Try"),
            role: setting.tried ? .quiet : .outlined,
            spoken: TestMachineWords.tryKind(kind, machine.name)) {
                Task { await state.press(slot(name), .trial(machine.id, kind: trial)) }
            }, size: .small)
            // One thing at a time goes there.
            .disabled(busy || detail.trying != nil || detail.job != nil || detail.checkGoes)
    }

    private func checkAgain(_ words: String) -> some View {
        let name = "check:\(words)"
        let asking = state.busy.contains(slot(name)) || state.isChecking(machine.id)
        return LookVerbButton(verb: LookVerb(
            id: name, title: asking ? "Checking…" : "Check again", role: .plain,
            spoken: TestMachineWords.checkAgain(machine.name, words)) {
                Task { await state.press(slot(name), .check(machine.id)) }
            }, size: .small)
            .disabled(asking)
    }

    private func trying(_ job: TestMachineDetail.Job, _ kind: String) -> some View {
        let name = "try:\(kind)", busy = state.busy.contains(slot(name))
        return HStack(spacing: 10) {
            Text(job.words.isEmpty ? "Trying them" : job.words)
                .lookFont(.detail).foregroundStyle(Look.muted).lineLimit(1)
            if let percent = job.percent {
                LookProgressBar(value: Double(percent) / 100,
                                spoken: TestMachineWords.percent(percent))
                    .frame(maxWidth: 200)
                Text("\(percent)%").lookFont(.detail).monospacedDigit()
                    .foregroundStyle(Look.text).fixedSize()
            }
            TestMachineElapsed(since: job.since).fixedSize()
            Spacer(minLength: 0)
            LookVerbButton(verb: LookVerb(
                id: "stop:\(kind)", title: busy ? "Stopping…" : "Stop", role: .plain,
                spoken: TestMachineWords.stopTrial(kind)) {
                    Task { await state.press(slot(name), .stop(machine.id)) }
                }, size: .small)
                .disabled(busy)
        }
    }
}
