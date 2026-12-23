import AppKit
import SwiftUI

// MARK: - the model: `GET /api/processes` (`process_census.py`)

/// What is using this Mac, process by process: Dark Army's own sessions and
/// its daemon, menu bar and panel, and every other app with its helpers
/// folded under it. A loopback-only read the dashboard polls while open.
/// Every key decodes tolerantly: one absent key never blanks the box.
struct ProcessCensus: Decodable, Equatable {
    struct Share: Decodable, Equatable {
        var cpu: Double? = nil
        /// Nil is unknown: the Mac did not say how much memory is used.
        var ramMb: Int? = nil
        var gpu: Double? = nil

        enum CodingKeys: String, CodingKey {
            case cpu, gpu
            case ramMb = "ram_mb"
        }

        init(cpu: Double? = nil, ramMb: Int? = nil, gpu: Double? = nil) {
            self.cpu = cpu
            self.ramMb = ramMb
            self.gpu = gpu
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            cpu = c.maybe(.cpu)
            ramMb = c.maybe(.ramMb)
            gpu = c.maybe(.gpu)
        }
    }

    struct Process: Decodable, Equatable, Identifiable {
        var pid = 0
        var name = ""
        var cpu: Double? = nil
        var ramMb = 0
        var gpu: Double? = nil
        var id: Int { pid }

        enum CodingKeys: String, CodingKey {
            case pid, name, cpu, gpu
            case ramMb = "ram_mb"
        }

        init(pid: Int, name: String, cpu: Double?, ramMb: Int, gpu: Double? = nil) {
            self.pid = pid
            self.name = name
            self.cpu = cpu
            self.ramMb = ramMb
            self.gpu = gpu
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            pid = c.value(.pid, 0)
            // A row with no pid names nothing a person could find.
            guard pid > 0 else {
                throw DecodingError.dataCorruptedError(
                    forKey: .pid, in: c, debugDescription: "no pid")
            }
            name = c.value(.name, "")
            cpu = c.maybe(.cpu)
            ramMb = c.value(.ramMb, 0)
            gpu = c.maybe(.gpu)
        }

        struct Lossy: Decodable {
            let value: Process?
            init(from decoder: Decoder) throws { value = try? Process(from: decoder) }
        }
    }

    struct Group: Decodable, Equatable, Identifiable {
        /// `session`, `dark_army` or `app`.
        var kind = "app"
        /// The session id, `""` for Dark Army itself, or the app's name.
        var key = ""
        var name = ""
        /// The `.app` bundle the processes sit in, for its icon; `""` for a
        /// bare executable.
        var bundle = ""
        var cpu: Double? = nil
        var ramMb = 0
        var gpu: Double? = nil
        var count = 0
        var processes: [Process] = []

        var id: String { kind + "|" + key }
        var isInside: Bool { kind != "app" }

        enum CodingKeys: String, CodingKey {
            case kind, key, name, bundle, cpu, gpu, count, processes
            case ramMb = "ram_mb"
        }

        init(kind: String, key: String, name: String = "", bundle: String = "",
             cpu: Double?, ramMb: Int, gpu: Double? = nil, count: Int = 1,
             processes: [Process] = []) {
            self.kind = kind
            self.key = key
            self.name = name
            self.bundle = bundle
            self.cpu = cpu
            self.ramMb = ramMb
            self.gpu = gpu
            self.count = count
            self.processes = processes
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            kind = c.value(.kind, "")
            // A kind this build does not know is dropped, never drawn as an app.
            guard ["session", "dark_army", "app"].contains(kind) else {
                throw DecodingError.dataCorruptedError(
                    forKey: .kind, in: c, debugDescription: "unknown kind")
            }
            key = c.value(.key, "")
            name = c.value(.name, "")
            bundle = c.value(.bundle, "")
            cpu = c.maybe(.cpu)
            ramMb = c.value(.ramMb, 0)
            gpu = c.maybe(.gpu)
            count = c.value(.count, 0)
            processes = (c.maybe(.processes) as [Process.Lossy]?)?.compactMap(\.value) ?? []
        }

        struct Lossy: Decodable {
            let value: Group?
            init(from decoder: Decoder) throws { value = try? Group(from: decoder) }
        }
    }

    var available = false
    var at: Double = 0
    var cores = 1
    var gpuAvailable = false
    var memTotalMb: Int? = nil
    var memUsedMb: Int? = nil
    var processes = 0
    var machineCpuPct: Double? = nil
    var darkArmy = Share()
    var outside = Share()
    var groups: [Group] = []

    enum CodingKeys: String, CodingKey {
        case available, at, cores, processes, groups, outside
        case gpuAvailable = "gpu_available"
        case memTotalMb = "mem_total_mb"
        case memUsedMb = "mem_used_mb"
        case machineCpuPct = "machine_cpu_pct"
        case darkArmy = "dark_army"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        at = c.value(.at, 0)
        cores = max(1, c.value(.cores, 1))
        gpuAvailable = c.value(.gpuAvailable, false)
        memTotalMb = c.maybe(.memTotalMb)
        memUsedMb = c.maybe(.memUsedMb)
        processes = c.value(.processes, 0)
        machineCpuPct = c.maybe(.machineCpuPct)
        darkArmy = c.value(.darkArmy, Share())
        outside = c.value(.outside, Share())
        groups = (c.maybe(.groups) as [Group.Lossy]?)?.compactMap(\.value) ?? []
    }
}

// MARK: - the rules: pure, tested in `ProcessCensusRulesTests`

enum ProcessCensusRules {
    enum Metric: String, CaseIterable { case cpu, ram, gpu }
    enum Side: String, CaseIterable { case all, darkArmy, outside }

    /// How loud a figure is: quiet, worth a look, or the thing to act on.
    enum Heat: Int, Comparable {
        case calm, warm, hot
        static func < (a: Heat, b: Heat) -> Bool { a.rawValue < b.rawValue }
    }

    static func value(_ g: ProcessCensus.Group, _ m: Metric) -> Double {
        switch m {
        case .cpu: return g.cpu ?? 0
        case .ram: return Double(g.ramMb)
        case .gpu: return g.gpu ?? 0
        }
    }

    static func value(_ p: ProcessCensus.Process, _ m: Metric) -> Double {
        switch m {
        case .cpu: return p.cpu ?? 0
        case .ram: return Double(p.ramMb)
        case .gpu: return p.gpu ?? 0
        }
    }

    /// The rows the box lists: the chosen side, heaviest first by the
    /// chosen figure, ties broken by the other two and then the name, so a
    /// still Mac never reshuffles.
    static func rows(_ groups: [ProcessCensus.Group], metric: Metric,
                     side: Side) -> [ProcessCensus.Group] {
        let kept = groups.filter {
            switch side {
            case .all: return true
            case .darkArmy: return $0.isInside
            case .outside: return !$0.isInside
            }
        }
        let others = Metric.allCases.filter { $0 != metric }
        return kept.sorted { a, b in
            for m in [metric] + others {
                let x = value(a, m), y = value(b, m)
                if x != y { return x > y }
            }
            return a.id < b.id
        }
    }

    /// Processes under an open row, by the same figure.
    static func processes(_ g: ProcessCensus.Group, metric: Metric) -> [ProcessCensus.Process] {
        g.processes.sorted { a, b in
            let x = value(a, metric), y = value(b, metric)
            return x != y ? x > y : a.pid < b.pid
        }
    }

    /// CPU as percent of one core: a core's worth is warm, three is hot.
    static func heat(cpu: Double?) -> Heat {
        guard let cpu else { return .calm }
        return cpu >= 300 ? .hot : cpu >= 100 ? .warm : .calm
    }

    /// Memory: 2 GB is warm, 8 GB is hot.
    static func heat(ramMb: Int) -> Heat {
        ramMb >= 8192 ? .hot : ramMb >= 2048 ? .warm : .calm
    }

    static func heat(gpu: Double?) -> Heat {
        guard let gpu else { return .calm }
        return gpu >= 50 ? .hot : gpu >= 20 ? .warm : .calm
    }

    /// "340%" / "12%" / "0.4%" / "—".
    static func cpuText(_ pct: Double?) -> String {
        guard let pct else { return "—" }
        if pct >= 10 { return "\(Int(pct.rounded()))%" }
        if pct < 0.05 { return "0%" }
        return String(format: "%.1f%%", pct)
    }

    /// "18.0 GB" / "840 MB" / "<1 MB" / "—".
    static func ramText(_ mb: Int?) -> String {
        guard let mb else { return "—" }
        if mb >= 1024 { return String(format: "%.1f GB", Double(mb) / 1024) }
        return mb < 1 ? "<1 MB" : "\(mb) MB"
    }

    /// The CPU figure in cores, the unit a person can weigh on a many-core
    /// Mac: "3.6 cores", "0.4 cores".
    static func coresText(_ pct: Double?) -> String {
        guard let pct else { return "—" }
        let cores = pct / 100
        return String(format: cores >= 10 ? "%.0f cores" : "%.1f cores", cores)
    }

    /// A share of a whole, clamped into 0…1.
    static func fraction(_ part: Double, of whole: Double) -> Double {
        guard whole > 0 else { return 0 }
        return min(1, max(0, part / whole))
    }

    /// The memory meter's words and bar lengths, from the daemon's figures.
    struct MemoryMeter: Equatable {
        var figure = "—"
        var caption = ""
        var inside: Double = 0
        var outside: Double = 0
        var insideText = "—"
        var outsideText = "—"
    }

    static func memoryMeter(_ census: ProcessCensus) -> MemoryMeter {
        let total = census.memTotalMb ?? 0
        let used = census.memUsedMb
        let inside = census.darkArmy.ramMb
        let outside = census.outside.ramMb
        var m = MemoryMeter()
        if let used, total > 0 {
            m.figure = ramText(used)
            m.caption = "of \(ramText(total)) used"
        }
        m.inside = fraction(Double(inside ?? 0), of: Double(total))
        m.outside = fraction(Double(outside ?? 0), of: Double(total))
        m.insideText = ramText(inside)
        m.outsideText = ramText(outside)
        // Two figures rounded on their own can read a tenth away from the
        // total above them. Where the parts do add up, the second is printed
        // as the printed total less the printed first.
        if let used, let inside, let outside, inside + outside == used,
           outside >= 1024 {
            let rest = tenthsOfGB(used) - tenthsOfGB(inside)
            m.outsideText = String(format: "%.1f GB", Double(rest) / 10)
        }
        return m
    }

    /// The figure as `ramText` prints it in gigabytes, in tenths.
    private static func tenthsOfGB(_ mb: Int) -> Int {
        let printed = String(format: "%.1f", Double(mb) / 1024)
        return Int(((Double(printed) ?? 0) * 10).rounded())
    }

    /// The one sentence under the meters: what to look at first.
    static func verdict(_ census: ProcessCensus) -> String {
        let apps = census.groups
        guard let cpuTop = rows(apps, metric: .cpu, side: .all).first,
              let ramTop = rows(apps, metric: .ram, side: .all).first
        else { return "nothing measured yet" }
        func who(_ g: ProcessCensus.Group) -> String {
            g.kind == "app" ? g.name : g.kind == "dark_army" ? "Dark Army itself"
                : "a Dark Army session"
        }
        var parts: [String] = []
        if heat(cpu: cpuTop.cpu) >= .warm {
            parts.append("\(who(cpuTop)) is using \(coresText(cpuTop.cpu)) of the processor")
        }
        if heat(ramMb: ramTop.ramMb) >= .warm {
            parts.append("\(who(ramTop)) holds \(ramText(ramTop.ramMb)) of memory")
        }
        if census.gpuAvailable,
           let gpuTop = rows(apps, metric: .gpu, side: .all).first,
           heat(gpu: gpuTop.gpu) >= .warm {
            parts.append("\(who(gpuTop)) is using \(cpuText(gpuTop.gpu)) of the graphics chip")
        }
        return parts.isEmpty ? "nothing is straining this Mac right now"
            : parts.joined(separator: " · ")
    }
}

// MARK: - the view

/// How a Dark Army row is named: the dashboard's own words for a session
/// (agent, project, card), resolved by `DashboardView`.
struct ProcessOwnerLabel {
    var who: String
    var project: String
    var what: String
    var canOpen: Bool
}

/// The body of the dashboard's *processes* box: three meters, the sort and
/// side pickers, and one row per session or app with its processes behind
/// a disclosure. Draws what it is handed and decides nothing the rules
/// above do not.
struct ProcessesBoxBody: View {
    let census: ProcessCensus
    /// The Mac's GPU utilisation from `vitals`, the meter's own figure.
    let gpuPct: Int?
    let label: (String) -> ProcessOwnerLabel
    let onOpen: (String) -> Void

    @State private var metric: ProcessCensusRules.Metric = .cpu
    @State private var side: ProcessCensusRules.Side = .all
    @State private var expanded: Set<String> = []
    @State private var showAll = false

    private static let shownRows = 10
    private static let cpuWidth: CGFloat = 78
    private static let ramWidth: CGFloat = 84
    private static let gpuWidth: CGFloat = 64

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            meters
                .padding(.horizontal, 14).padding(.top, 12).padding(.bottom, 8)
            Text(ProcessCensusRules.verdict(census))
                .font(Theme.mono(10))
                .foregroundStyle(Theme.phosphorBright)
                .padding(.horizontal, 14).padding(.bottom, 10)
            Divider()
            controls
                .padding(.horizontal, 12).padding(.vertical, 8)
            header
            let rows = ProcessCensusRules.rows(census.groups, metric: metric, side: side)
            let shown = showAll ? rows : Array(rows.prefix(Self.shownRows))
            let peaks = Peaks(rows)
            VStack(spacing: 0) {
                ForEach(shown) { group in
                    groupRow(group, peaks: peaks)
                    if expanded.contains(group.id) {
                        processRows(group)
                    }
                }
            }
            HStack {
                if rows.count > Self.shownRows {
                    Button(showAll ? "show fewer" : "show all \(rows.count)") {
                        showAll.toggle()
                    }
                    .buttonStyle(.plain)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.phosphor)
                    .clickable()
                }
                Spacer()
                Text("CPU: 100% = one core (this Mac has \(census.cores)) · memory rows are estimates; app rows can overlap")
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 12).padding(.vertical, 8)
        }
    }

    // MARK: meters

    private var meters: some View {
        let coresPct = Double(census.cores) * 100
        let memory = ProcessCensusRules.memoryMeter(census)
        let gpuDA = census.darkArmy.gpu ?? 0
        let gpuOut = census.outside.gpu ?? 0
        let gpuWhole = gpuPct.map(Double.init) ?? min(100, gpuDA + gpuOut)
        return HStack(alignment: .top, spacing: 22) {
            Meter(title: "CPU",
                  figure: ProcessCensusRules.cpuText(census.machineCpuPct),
                  caption: "of \(census.cores) cores",
                  inside: ProcessCensusRules.fraction(census.darkArmy.cpu ?? 0, of: coresPct),
                  outside: ProcessCensusRules.fraction(census.outside.cpu ?? 0, of: coresPct),
                  insideText: ProcessCensusRules.coresText(census.darkArmy.cpu),
                  outsideText: ProcessCensusRules.coresText(census.outside.cpu))
            Meter(title: "MEMORY",
                  figure: memory.figure,
                  caption: memory.caption,
                  inside: memory.inside,
                  outside: memory.outside,
                  insideText: memory.insideText,
                  outsideText: memory.outsideText,
                  outsideLabel: MeterLegend.memoryOutsideLabel)
            if census.gpuAvailable {
                Meter(title: "GPU",
                      figure: "\(Int(gpuWhole.rounded()))%",
                      caption: "busy",
                      inside: ProcessCensusRules.fraction(gpuDA, of: 100),
                      outside: ProcessCensusRules.fraction(gpuOut, of: 100),
                      insideText: ProcessCensusRules.cpuText(census.darkArmy.gpu),
                      outsideText: ProcessCensusRules.cpuText(census.outside.gpu))
            } else {
                VStack(alignment: .leading, spacing: 4) {
                    Text("GPU").font(Theme.mono(9, weight: .bold)).foregroundStyle(Theme.dim)
                    Text("not measured per app on this Mac")
                        .font(Theme.mono(10)).foregroundStyle(Theme.faint)
                }
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    // MARK: controls

    private var controls: some View {
        HStack(spacing: 10) {
            Text("sort").font(Theme.mono(10)).foregroundStyle(Theme.faint)
            Segments(choices: ProcessCensusRules.Metric.allCases
                        .filter { $0 != .gpu || census.gpuAvailable },
                     chosen: $metric) { m in
                switch m {
                case .cpu: return "CPU"
                case .ram: return "Memory"
                case .gpu: return "GPU"
                }
            }
            Text("show").font(Theme.mono(10)).foregroundStyle(Theme.faint)
                .padding(.leading, 6)
            Segments(choices: ProcessCensusRules.Side.allCases, chosen: $side) { s in
                switch s {
                case .all: return "Everything"
                case .darkArmy: return "Dark Army"
                case .outside: return "Other apps"
                }
            }
            Spacer()
            Text("\(census.processes) processes")
                .font(Theme.mono(10).monospacedDigit())
                .foregroundStyle(Theme.faint)
            Button {
                NSWorkspace.shared.open(URL(fileURLWithPath:
                    "/System/Applications/Utilities/Activity Monitor.app"))
            } label: {
                Text("Activity Monitor ↗").font(Theme.mono(10))
                    .foregroundStyle(Theme.phosphor)
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityHint("Open Activity Monitor to quit or inspect a process")
        }
    }

    private var header: some View {
        HStack(spacing: 8) {
            Text("").frame(width: 12)
            Text("WHO").frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            headerCell("CPU", .cpu, Self.cpuWidth)
            headerCell("MEMORY", .ram, Self.ramWidth)
            if census.gpuAvailable { headerCell("GPU", .gpu, Self.gpuWidth) }
        }
        .font(Theme.mono(9, weight: .bold))
        .foregroundStyle(Theme.faint)
        .padding(.horizontal, 12).padding(.vertical, 4)
    }

    private func headerCell(_ title: String, _ m: ProcessCensusRules.Metric,
                            _ width: CGFloat) -> some View {
        // A label, not a button: the sort chips above choose the order.
        Text(title + (metric == m ? " ▾" : ""))
            .foregroundStyle(metric == m ? Theme.phosphor : Theme.faint)
            .frame(width: width, alignment: .trailing)
    }

    // MARK: rows

    /// The heaviest figure among the listed rows, so each cell's bar reads
    /// against the biggest user on the list.
    private struct Peaks {
        var cpu = 1.0, ram = 1.0, gpu = 1.0
        init(_ rows: [ProcessCensus.Group]) {
            cpu = max(1, rows.map { $0.cpu ?? 0 }.max() ?? 1)
            ram = max(1, Double(rows.map(\.ramMb).max() ?? 1))
            gpu = max(1, rows.map { $0.gpu ?? 0 }.max() ?? 1)
        }
    }

    private func groupRow(_ g: ProcessCensus.Group, peaks: Peaks) -> some View {
        let open = expanded.contains(g.id)
        let words = describe(g)
        return HStack(spacing: 8) {
            Text(open ? "▾" : "▸")
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .frame(width: 12)
            GroupIcon(group: g)
            VStack(alignment: .leading, spacing: 1) {
                HStack(spacing: 6) {
                    Text(words.title)
                        .font(Theme.mono(11, weight: .bold))
                        .foregroundStyle(Theme.phosphorBright)
                        .lineLimit(1)
                    if g.isInside {
                        Text("DARK ARMY")
                            .font(Theme.mono(8, weight: .bold))
                            .foregroundStyle(Theme.phosphor)
                            .padding(.horizontal, 5).padding(.vertical, 1)
                            .overlay(Capsule().strokeBorder(Theme.phosphor, lineWidth: 1))
                    }
                    if words.canOpen {
                        Button { onOpen(g.key) } label: {
                            Text("open ↗").font(Theme.mono(9)).foregroundStyle(Theme.phosphor)
                        }
                        .buttonStyle(.plain)
                        .clickable()
                    }
                }
                Text(words.subtitle)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .lineLimit(1)
            }
            .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            Cell(text: ProcessCensusRules.cpuText(g.cpu),
                 fraction: (g.cpu ?? 0) / peaks.cpu,
                 heat: ProcessCensusRules.heat(cpu: g.cpu),
                 strong: metric == .cpu)
                .frame(width: Self.cpuWidth)
            Cell(text: ProcessCensusRules.ramText(g.ramMb),
                 fraction: Double(g.ramMb) / peaks.ram,
                 heat: ProcessCensusRules.heat(ramMb: g.ramMb),
                 strong: metric == .ram)
                .frame(width: Self.ramWidth)
            if census.gpuAvailable {
                Cell(text: ProcessCensusRules.cpuText(g.gpu),
                     fraction: (g.gpu ?? 0) / peaks.gpu,
                     heat: ProcessCensusRules.heat(gpu: g.gpu),
                     strong: metric == .gpu)
                    .frame(width: Self.gpuWidth)
            }
        }
        .padding(.horizontal, 12).padding(.vertical, 6)
        .background(open ? Theme.well.opacity(0.5) : Color.clear)
        .contentShape(Rectangle())
        .onTapGesture {
            if open {
                expanded.remove(g.id)
            } else {
                expanded.insert(g.id)
                PanelAnalytics.track("machine_processes_expanded",
                                     ["kind": g.kind, "sort": metric.rawValue])
            }
        }
        .clickable()
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(words.title), \(words.subtitle): "
                            + "\(ProcessCensusRules.cpuText(g.cpu)) of one core, "
                            + "\(ProcessCensusRules.ramText(g.ramMb)) of memory")
        .accessibilityAddTraits(.isButton)
    }

    private func processRows(_ g: ProcessCensus.Group) -> some View {
        let procs = ProcessCensusRules.processes(g, metric: metric)
        return VStack(spacing: 0) {
            ForEach(procs) { p in
                HStack(spacing: 8) {
                    Text("").frame(width: 12)
                    Text("└").font(Theme.mono(10)).foregroundStyle(Theme.faint)
                        .padding(.leading, 18)
                    Text(p.name)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.phosphorBright)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Text("pid \(p.pid)")
                        .font(Theme.mono(9).monospacedDigit())
                        .foregroundStyle(Theme.faint)
                        .textSelection(.enabled)
                    Spacer(minLength: 4)
                    Text(ProcessCensusRules.cpuText(p.cpu))
                        .foregroundStyle(tone(ProcessCensusRules.heat(cpu: p.cpu)))
                        .frame(width: Self.cpuWidth, alignment: .trailing)
                    Text(ProcessCensusRules.ramText(p.ramMb))
                        .foregroundStyle(tone(ProcessCensusRules.heat(ramMb: p.ramMb)))
                        .frame(width: Self.ramWidth, alignment: .trailing)
                    if census.gpuAvailable {
                        Text(ProcessCensusRules.cpuText(p.gpu))
                            .foregroundStyle(tone(ProcessCensusRules.heat(gpu: p.gpu)))
                            .frame(width: Self.gpuWidth, alignment: .trailing)
                    }
                }
                .font(Theme.mono(10).monospacedDigit())
                .padding(.horizontal, 12).padding(.vertical, 2)
            }
            if g.count > procs.count {
                Text("+ \(g.count - procs.count) smaller process\(g.count - procs.count == 1 ? "" : "es")")
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.faint)
                    .padding(.leading, 62)
                    .padding(.vertical, 2)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .padding(.bottom, 6)
        .background(Theme.well.opacity(0.5))
    }

    private func describe(_ g: ProcessCensus.Group) -> (title: String, subtitle: String, canOpen: Bool) {
        let count = "\(g.count) process\(g.count == 1 ? "" : "es")"
        switch g.kind {
        case "dark_army":
            return ("Dark Army", "daemon, menu bar, panel and terminals · " + count, false)
        case "session":
            let l = label(g.key)
            let line = [l.project, l.what, count].filter { !$0.isEmpty }
                .joined(separator: " · ")
            return (l.who, line, l.canOpen)
        default:
            return (g.name, count, false)
        }
    }
}

private func tone(_ heat: ProcessCensusRules.Heat) -> Color {
    switch heat {
    case .calm: return Theme.dim
    case .warm: return Theme.amber
    case .hot: return Theme.alarm
    }
}

/// One figure on a row: the number, and a thin bar against the list's
/// heaviest, coloured by how loud the figure is.
private struct Cell: View {
    let text: String
    let fraction: Double
    let heat: ProcessCensusRules.Heat
    let strong: Bool

    var body: some View {
        VStack(alignment: .trailing, spacing: 3) {
            Text(text)
                .font(Theme.mono(11, weight: strong ? .bold : .regular).monospacedDigit())
                .foregroundStyle(heat == .calm
                                 ? (strong ? Theme.phosphorBright : Theme.dim) : tone(heat))
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(Theme.rule)
                    Capsule()
                        .fill(heat == .calm ? Theme.phosphor : tone(heat))
                        .opacity(strong ? 1 : 0.55)
                        .frame(width: geo.size.width * CGFloat(min(1, max(0, fraction))))
                }
            }
            .frame(height: 4)
        }
    }
}

/// A machine-wide meter: the figure, and one bar split into Dark Army's
/// share, everything else's and what is free.
private struct Meter: View {
    let title: String
    let figure: String
    let caption: String
    let inside: Double
    let outside: Double
    let insideText: String
    let outsideText: String
    var outsideLabel = "other apps"

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(title).font(Theme.mono(9, weight: .bold)).foregroundStyle(Theme.dim)
                Text(figure).font(Theme.mono(16, weight: .bold).monospacedDigit())
                    .foregroundStyle(Theme.phosphorBright)
                Text(caption).font(Theme.mono(9)).foregroundStyle(Theme.faint)
            }
            GeometryReader { geo in
                let w = geo.size.width
                ZStack(alignment: .leading) {
                    RoundedRectangle(cornerRadius: 3).fill(Theme.rule)
                    HStack(spacing: 0) {
                        Rectangle().fill(Theme.phosphor)
                            .frame(width: w * CGFloat(inside))
                        Rectangle().fill(Theme.amber.opacity(0.85))
                            .frame(width: w * CGFloat(min(outside, max(0, 1 - inside))))
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 3))
                }
            }
            .frame(height: 9)
            MeterLegend(outsideLabel: outsideLabel,
                        insideText: insideText, outsideText: outsideText)
        }
        .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
    }
}

/// A meter's two names and figures: on one line where they fit, on two where
/// they do not, so nothing is cut.
struct MeterLegend: View {
    /// Memory's other part is the rest of the used figure, the system's own
    /// memory included.
    static let memoryOutsideLabel = "other apps and macOS"

    var outsideLabel = "other apps"
    let insideText: String
    let outsideText: String

    var body: some View {
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 10) { entries }
            VStack(alignment: .leading, spacing: 3) { entries }
        }
    }

    @ViewBuilder private var entries: some View {
        legend(Theme.phosphor, "Dark Army", insideText)
        legend(Theme.amber, outsideLabel, outsideText)
    }

    private func legend(_ color: Color, _ who: String, _ value: String) -> some View {
        HStack(spacing: 4) {
            RoundedRectangle(cornerRadius: 1).fill(color).frame(width: 7, height: 7)
            Text(who).font(Theme.mono(9)).foregroundStyle(Theme.dim)
                .lineLimit(1)
            Text(value).font(Theme.mono(9, weight: .bold).monospacedDigit())
                .foregroundStyle(Theme.phosphorBright)
                .lineLimit(1)
        }
    }
}

/// A row of capsule choices.
private struct Segments<Choice: Hashable>: View {
    let choices: [Choice]
    @Binding var chosen: Choice
    let title: (Choice) -> String

    var body: some View {
        HStack(spacing: 4) {
            ForEach(choices, id: \.self) { choice in
                let on = choice == chosen
                Button { chosen = choice } label: {
                    Text(title(choice))
                        .font(Theme.mono(10, weight: on ? .bold : .regular))
                        .foregroundStyle(on ? Theme.accentInk : Theme.dim)
                        .padding(.horizontal, 8).padding(.vertical, 3)
                        .background(Capsule().fill(on ? Theme.phosphor : Color.clear))
                        .overlay(Capsule().strokeBorder(on ? Theme.phosphor : Theme.line,
                                                        lineWidth: 1))
                }
                .buttonStyle(.plain)
                .clickable()
            }
        }
    }
}

/// The app's own icon for an app row; a symbol for Dark Army's rows and a
/// bare executable.
private struct GroupIcon: View {
    let group: ProcessCensus.Group

    @MainActor private static var cache: [String: NSImage] = [:]

    var body: some View {
        Group {
            if !group.bundle.isEmpty, let image = Self.icon(group.bundle) {
                Image(nsImage: image).resizable().interpolation(.high)
            } else {
                Image(systemName: group.kind == "dark_army" ? "shield.lefthalf.filled"
                      : group.kind == "session" ? "person.crop.square" : "terminal")
                    .font(.system(size: 12))
                    .foregroundStyle(group.isInside ? Theme.phosphor : Theme.dim)
            }
        }
        .frame(width: 18, height: 18)
    }

    @MainActor private static func icon(_ path: String) -> NSImage? {
        if let hit = cache[path] { return hit }
        guard FileManager.default.fileExists(atPath: path) else { return nil }
        let image = NSWorkspace.shared.icon(forFile: path)
        cache[path] = image
        return image
    }
}
