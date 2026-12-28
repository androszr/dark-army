import SwiftUI

// Testing machines on the dashboard, and the small parts the tile and the
// page draw alike.

extension TestMachine.State {
    /// Shape as well as colour; the word always stands beside it.
    var symbol: String {
        switch self {
        case .testing: return "circle.fill"
        case .free: return "circle"
        case .paused: return "pause.circle"
        case .settingUp: return "circle.dotted"
        case .offline: return "wifi.slash"
        case .notReady: return "exclamationmark.triangle.fill"
        case .unknown: return "questionmark.circle"
        }
    }

    var ink: LookColor {
        switch self {
        case .testing: return Look.accent
        case .notReady: return Look.warning
        default: return Look.muted
        }
    }

    var tone: LookTag.Tone {
        switch self {
        case .testing: return .good
        case .notReady: return .warning
        default: return .plain
        }
    }
}

extension TestMachineReading {
    /// From the system's own state alone. An old reading claims nothing.
    var heatInk: LookColor {
        guard !isOld else { return Look.muted }
        switch heat {
        case .warm: return Look.warning
        case .hot, .critical: return Look.danger
        default: return Look.text
        }
    }

    /// "91°", or "94° hot" where the colour has something to say; nil where
    /// nothing is known.
    var heatShort: String? {
        let word = isOld ? nil : heat.flatMap { $0 == .normal ? nil : TestMachineWords.heat($0) }
        let parts = [chipC.map { "\($0)°" }, word].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " ")
    }
}

/// "9 min so far", turned once a minute and only while it can be seen.
struct TestMachineElapsed: View {
    let since: Double
    @Environment(\.agentChatterRunning) private var running

    var body: some View {
        if since > 0 {
            if running {
                TimelineView(.periodic(from: .now, by: 60)) { words(at: $0.date) }
            } else {
                words(at: Date())
            }
        }
    }

    private func words(at now: Date) -> some View {
        Text(TestMachineWords.soFar(since: since, now: now.timeIntervalSince1970))
            .lookFont(.detail)
            .monospacedDigit()
            .foregroundStyle(Look.muted)
    }
}

/// The dashboard's tile: each Mac's load, warmth and run, one press from the
/// page. Drawn from the snapshot the dashboard already holds.
struct TestMachinesTile: View {
    let snapshot: Snapshot
    let open: () -> Void

    private var section: TestMachinesSection { snapshot.testMachines }

    /// One line of the tile. "" in `figure` places is *not known*.
    struct Line: Identifiable {
        let id: String
        let name: String
        let state: TestMachine.State
        let reading: TestMachineReading
        let run: TestMachineRun?
        let words: String
        /// "15 GB free", only where that is little.
        var room = ""
    }

    /// Nothing on an older daemon, nor where this Mac holds no code to send
    /// and no machine is listed: the offer would lead nowhere.
    static func shown(_ section: TestMachinesSection) -> Bool {
        section.available && (section.usable || !section.machines.isEmpty)
    }

    static func lines(_ section: TestMachinesSection, vitals: VitalsSection,
                      power: PowerSection) -> [Line] {
        var lines = section.machines.map { machine -> Line in
            var words = TestMachineWords.last(machine.last)
            let why = TestMachineWords.whyNow(machine.why)
            if machine.state != .testing, machine.state != .free, !why.isEmpty { words = why }
            if machine.state == .settingUp { words = "Go on where you left off" }
            if let old = machine.reading.oldSince, machine.runs.isEmpty {
                words = "Last heard from at \(TestMachineWords.time(old))"
            }
            return Line(id: machine.id, name: machine.name, state: machine.state,
                        reading: machine.reading, run: machine.runs.first, words: words,
                        room: machine.reading.diskIsLow
                            ? "\(machine.reading.diskGb ?? 0) GB free" : "")
        }
        let here = section.here
        lines.append(Line(id: "", name: "This Mac",
                          state: here.runs.isEmpty ? .free : .testing,
                          reading: section.hereReading(vitals: vitals, power: power),
                          run: here.runs.first,
                          words: TestMachineWords.line(runs: here.runs.count,
                                                       waiting: here.waiting)))
        return lines
    }

    static func spoken(_ line: Line) -> String {
        var parts = ["\(line.name), \(TestMachineWords.state(line.state))"]
        if line.reading.isOld, line.reading.cpu != nil || line.reading.chipC != nil {
            parts.append("last known")
        }
        if let cpu = line.reading.cpu { parts.append("processor \(cpu) percent") }
        if let chip = line.reading.chipC { parts.append("chip \(chip) degrees") }
        if let heat = line.reading.heat, !line.reading.isOld { parts.append(TestMachineWords.heat(heat)) }
        if let run = line.run {
            parts.append(TestMachineWords.title(run.title, kind: run.kind, trial: run.trial))
            if let percent = run.percent { parts.append("\(percent) percent done") }
        } else {
            parts.append(line.words)
        }
        if !line.room.isEmpty { parts.append(line.room) }
        return parts.joined(separator: ", ")
    }

    var body: some View {
        if Self.shown(section) {
            let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
            let empty = section.machines.isEmpty
            let lines = empty ? [] : Self.lines(section, vitals: snapshot.vitals,
                                                power: snapshot.power)
            let testing = lines.filter { $0.state == .testing }.count
            Button(action: open) {
                LookCard {
                    if empty { quiet } else { full(lines, testing: testing) }
                }
            }
            .buttonStyle(LookBareStyle(shape: shape))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(empty ? "Add a Mac to run tests elsewhere"
                                : "Testing machines, \(testing) testing")
            .accessibilityValue(lines.map(Self.spoken).joined(separator: ". "))
            .accessibilityHint("Opens Testing Machines")
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { open() }
        }
    }

    private var quiet: some View {
        HStack(spacing: 8) {
            Image(systemName: WindowPlace.testMachines.symbol).foregroundStyle(Look.muted)
            Text("Add a Mac to run tests elsewhere").foregroundStyle(Look.muted)
            Spacer(minLength: 0)
            Image(systemName: "chevron.right").foregroundStyle(Look.muted)
        }
        .lookFont(.body)
    }

    private func full(_ lines: [Line], testing: Int) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Image(systemName: WindowPlace.testMachines.symbol).foregroundStyle(Look.accent)
                Text("Testing machines").lookFont(.strong).foregroundStyle(Look.text)
                Spacer(minLength: 8)
                Text(testing == 0 ? "None testing" : "\(testing) testing")
                    .lookFont(.detail).foregroundStyle(Look.muted)
                Image(systemName: "chevron.right").lookFont(.detail).foregroundStyle(Look.muted)
            }
            ViewThatFits(in: .horizontal) {
                VStack(alignment: .leading, spacing: 9) {
                    ForEach(lines) { TestMachineTileLine(line: $0, folded: false) }
                }
                VStack(alignment: .leading, spacing: 12) {
                    ForEach(lines) { TestMachineTileLine(line: $0, folded: true) }
                }
            }
        }
    }
}

private struct TestMachineTileLine: View {
    let line: TestMachinesTile.Line
    let folded: Bool

    var body: some View {
        if folded {
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 10) {
                    name
                    Spacer(minLength: 4)
                    cpu
                    heat
                }
                HStack(spacing: 10) { doing }
                    .padding(.leading, 26)
            }
        } else {
            HStack(alignment: .firstTextBaseline, spacing: 14) {
                name.frame(width: 250, alignment: .leading)
                cpu.frame(width: 70, alignment: .leading)
                heat.frame(width: 108, alignment: .leading)
                doing
            }
        }
    }

    private var name: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: line.state.symbol)
                .lookFont(.detail)
                .foregroundStyle(line.state.ink)
                .frame(width: 18)
            Text(line.name).lookFont(.body, .semibold).foregroundStyle(Look.text)
                .lineLimit(1)
            Text(TestMachineWords.state(line.state)).lookFont(.body)
                .foregroundStyle(line.state == .testing || line.state == .notReady
                                 ? line.state.ink : Look.muted)
                .fixedSize()
        }
    }

    private var cpu: some View {
        Text(line.reading.cpu.map { "CPU \($0)%" } ?? "")
            .lookFont(.body).monospacedDigit()
            .foregroundStyle(!line.reading.isOld ? Look.text : Look.muted)
            .fixedSize()
    }

    private var heat: some View {
        Text(line.reading.heatShort ?? "")
            .lookFont(.body).monospacedDigit()
            .foregroundStyle(line.reading.heatInk)
            .fixedSize()
    }

    @ViewBuilder
    private var doing: some View {
        if let run = line.run {
            Text(TestMachineWords.title(run.title, kind: run.kind, trial: run.trial))
                .lookFont(.body).foregroundStyle(Look.text)
                .lineLimit(1)
                .frame(minWidth: 0, idealWidth: 150, maxWidth: .infinity, alignment: .leading)
            TestMachineElapsed(since: run.since).fixedSize()
            if let percent = run.percent {
                LookProgressBar(value: Double(percent) / 100, spoken: TestMachineWords.percent(percent))
                    .frame(width: 84)
                Text("\(percent)%").lookFont(.detail).monospacedDigit()
                    .foregroundStyle(Look.muted)
                    .frame(width: 34, alignment: .trailing)
            }
        } else {
            Text(line.words)
                .lookFont(.body).foregroundStyle(Look.muted)
                .lineLimit(folded ? 2 : 1)
                .frame(minWidth: 0, idealWidth: 330, maxWidth: .infinity, alignment: .leading)
        }
        if !line.room.isEmpty {
            Text(line.room).lookFont(.body).monospacedDigit()
                .foregroundStyle(Look.warning).fixedSize()
        }
    }
}
