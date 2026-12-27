import SwiftUI

/// The machine box's rules ("this Mac · last hour"): the hour as sixty
/// minutes for each reading, every minute's level and its figure in words,
/// and the sentence above them. `HeatHourView` draws these and decides none.
/// Tabled in `DashboardRulesTests`.
enum HeatHourRules {
    static let minutes = 60
    /// The shades a block can have, quietest first.
    static let levels = 6
    /// A processor above this counts as busy in the sentence.
    static let busy = 80

    /// One minute of one reading: the highest reading taken in it.
    struct Cell: Equatable {
        /// 0 ..< `levels`; nil when nothing was measured (the Mac slept).
        var level: Int? = nil
        /// No answer from the internet in some part of the minute.
        var offline = false
        /// The exact figure: "72%", "offline"; "—" when unmeasured.
        var words = "—"
    }

    struct Row: Equatable {
        let label: String
        /// The newest reading in words.
        let now: String
        /// The hour's highest, spoken.
        let peak: String
        /// `minutes` of them, oldest first.
        let cells: [Cell]
        /// What VoiceOver calls it, where the label is not enough.
        var voice: String
    }

    enum Verdict: String {
        case room = "Plenty of room"
        case hard = "Working hard, room left"
        case full = "Running out of room"
    }

    struct Hour: Equatable {
        let verdict: Verdict
        let detail: String
        let rows: [Row]
        /// The battery in words for each minute; "" on a Mac without one.
        let battery: [String]
        let batteryNow: String
        /// The newest reading's time.
        let end: Double
    }

    /// Fewer than two samples: the box says it is collecting instead.
    static func collecting(_ history: VitalsHistory) -> Bool {
        history.samples.count < 2
    }

    /// The minute a reading belongs to, counted back from the newest one.
    static func minute(_ ts: Double, end: Double) -> Int? {
        let index = minutes - 1 - Int(((end - ts) / 60).rounded(.down))
        return (0..<minutes).contains(index) ? index : nil
    }

    /// The minute under a pointer at `x` of `width`.
    static func minute(at x: Double, width: Double) -> Int? {
        guard width > 0, x >= 0, x <= width else { return nil }
        return min(minutes - 1, Int(x / width * Double(minutes)))
    }

    static func time(_ minute: Int, end: Double) -> Date {
        Date(timeIntervalSince1970: end - Double(minutes - 1 - minute) * 60)
    }

    static func hour(_ history: VitalsHistory) -> Hour {
        let samples = history.samples
        let end = samples.last?.ts ?? 0
        var byMinute = [[VitalsHistory.Sample]](repeating: [], count: minutes)
        for sample in samples {
            if let index = minute(sample.ts, end: end) { byMinute[index].append(sample) }
        }

        func row(_ label: String, _ range: ClosedRange<Double>, voice: String? = nil,
                 online: Bool = false, _ words: @escaping (Int) -> String,
                 _ read: @escaping (VitalsHistory.Sample) -> Int?) -> Row {
            let cells = byMinute.map { taken -> Cell in
                if online, taken.contains(where: { !$0.online }) {
                    return Cell(level: nil, offline: true, words: "offline")
                }
                guard let top = taken.compactMap(read).max() else { return Cell() }
                let part = (Double(top) - range.lowerBound) / (range.upperBound - range.lowerBound)
                let level = min(levels - 1, max(0, Int(part * Double(levels))))
                return Cell(level: level, words: words(top))
            }
            let newest = samples.last
            let now = online && newest?.online == false ? "offline"
                : newest.flatMap(read).map(words) ?? "—"
            let peak = byMinute.joined().compactMap(read).max().map(words) ?? "—"
            return Row(label: label, now: now, peak: peak, cells: cells,
                       voice: voice ?? label)
        }
        let percent = { (value: Int) in "\(value)%" }
        let rows = [
            row("Processor", 0...100, percent) { $0.cpuPct },
            row("Memory", 0...100, percent) { $0.ramPct },
            row("Graphics", 0...100, percent) { $0.gpuPct },
            row("Chip heat", 40...110, voice: "Hottest chip sensor", { "\($0) °C" }) { $0.chipC },
            row("Fans", 0...6000, voice: "Fastest fan", { $0 == 0 ? "off" : "\($0) rpm" }) {
                $0.fanRpm.compactMap { $0 }.max()
            },
            row("Internet", 0...300, voice: "Internet round trip", online: true,
                { "\($0) ms" }) { $0.online ? $0.pingMs : nil },
        ].filter { $0.label != "Fans" || samples.contains { !$0.fanRpm.isEmpty } }

        return Hour(verdict: verdict(samples), detail: detail(samples, interval: history.intervalS),
                    rows: rows, battery: byMinute.map { battery($0.last) },
                    batteryNow: battery(samples.last), end: end)
    }

    /// Out of room: the processor at 90% over the last five minutes, or
    /// memory at 90% now. Hard at work: the processor at half.
    static func verdict(_ samples: [VitalsHistory.Sample]) -> Verdict {
        let end = samples.last?.ts ?? 0
        let recent = samples.filter { end - $0.ts <= 300 }.compactMap(\.cpuPct)
        let cpu = recent.isEmpty ? 0 : Double(recent.reduce(0, +)) / Double(recent.count)
        if cpu >= 90 || (samples.last?.ramPct ?? 0) >= 90 { return .full }
        return cpu >= 50 ? .hard : .room
    }

    static func detail(_ samples: [VitalsHistory.Sample], interval: Double) -> String {
        guard let first = samples.first, let last = samples.last else { return "" }
        let covered = min(minutes, max(1, Int(((last.ts - first.ts) / 60).rounded(.up))))
        let hot = samples.filter { ($0.cpuPct ?? 0) > busy }.count
        guard hot > 0 else { return "processor never over \(busy)%" }
        let spent = min(covered, max(1, Int((Double(hot) * interval / 60).rounded())))
        return "processor over \(busy)% for \(spent) of the last \(covered) min"
    }

    static func battery(_ sample: VitalsHistory.Sample?) -> String {
        guard let sample, let percent = sample.percent else { return "" }
        let source = sample.source == "ac" ? " · on power"
            : sample.source == "battery" ? " · on battery" : ""
        return "battery \(percent)%" + source
    }
}

/// The last hour as sixty blocks a reading, one a minute, brighter for more.
/// With the pointer on a minute every figure is that minute's own and the
/// line above says its time; off it they are the newest.
struct HeatHourView: View {
    static let gap: CGFloat = 8
    static let sidePadding: CGFloat = 12
    static let labelWidth: CGFloat = 66
    /// The least a figure is given: "7826 rpm".
    static let figureWidth: CGFloat = 66
    static let rowHeight: CGFloat = 16
    static let rowGap: CGFloat = 4
    private static let shades: [Double] = [0.10, 0.24, 0.40, 0.58, 0.78, 1]

    let hour: HeatHourRules.Hour
    /// The first look at a past minute since the box was drawn.
    var onFirstHover: () -> Void = {}
    @State private var hovered: Int?
    @State private var counted = false

    init(hour: HeatHourRules.Hour, hovered: Int? = nil, onFirstHover: @escaping () -> Void = {}) {
        self.hour = hour
        self.onFirstHover = onFirstHover
        _hovered = State(initialValue: hovered)
    }

    static func labelText(_ text: String) -> some View {
        Text(text).font(Theme.prose(11)).foregroundStyle(Theme.dim).fixedSize()
    }

    static func valueText(_ text: String) -> some View {
        Text(text).font(Theme.prose(12, weight: .semibold)).foregroundStyle(Theme.phosphorBright)
            .monospacedDigit().fixedSize()
    }

    private static let clock: DateFormatter = {
        let format = DateFormatter()
        format.dateFormat = "HH:mm"
        return format
    }()

    private func clock(_ minute: Int) -> String {
        Self.clock.string(from: HeatHourRules.time(minute, end: hour.end))
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: Self.gap) {
                Text(hour.verdict.rawValue)
                    .font(Theme.prose(15, weight: .bold))
                    .foregroundStyle(hour.verdict == .full ? Theme.amber
                        : hour.verdict == .room ? Theme.phosphor : Theme.phosphorBright)
                    .fixedSize()
                Text(hovered.map { "at \(clock($0)), the highest in that minute" } ?? hour.detail)
                    .font(Theme.prose(11)).monospacedDigit()
                    .foregroundStyle(hovered == nil ? Theme.dim : Theme.phosphorBright)
                    .lineLimit(1)
            }
            VStack(spacing: 3) {
                HStack(spacing: Self.gap) {
                    VStack(alignment: .leading, spacing: Self.rowGap) {
                        ForEach(hour.rows, id: \.label) {
                            Self.labelText($0.label).frame(height: Self.rowHeight)
                        }
                    }
                    .frame(width: Self.labelWidth, alignment: .leading)
                    .accessibilityHidden(true)
                    blocks
                    VStack(alignment: .trailing, spacing: Self.rowGap) {
                        ForEach(hour.rows, id: \.label) { row in
                            Self.valueText(hovered.map { row.cells[$0].words } ?? row.now)
                                .frame(height: Self.rowHeight)
                                .accessibilityLabel(
                                    "\(row.voice) over the last hour, now \(row.now), peak \(row.peak)")
                        }
                    }
                    .frame(width: Self.figureWidth, alignment: .trailing)
                }
                ViewThatFits(in: .horizontal) {
                    ticks([0, 15, 30, 45], least: 48)
                    ticks([0, 30], least: 32)
                }
                .overlay(alignment: .trailing) { Text("now") }
                .font(Theme.prose(10)).monospacedDigit().foregroundStyle(Theme.dim)
                .lineLimit(1)
                .padding(.leading, Self.labelWidth + Self.gap)
                .padding(.trailing, Self.figureWidth + Self.gap)
                .accessibilityHidden(true)
            }
            HStack(spacing: 6) {
                HStack(spacing: 2) {
                    Text("low").padding(.trailing, 3)
                    ForEach(Self.shades, id: \.self) { shade in
                        RoundedRectangle(cornerRadius: 1.5).fill(Theme.phosphor.opacity(shade))
                            .frame(width: 10, height: 8)
                    }
                    Text("high").padding(.leading, 3)
                }
                .accessibilityHidden(true)
                Spacer(minLength: 0)
                Text(hovered.map { hour.battery[$0] } ?? hour.batteryNow).monospacedDigit()
            }
            .font(Theme.prose(10)).foregroundStyle(Theme.dim).lineLimit(1)
        }
        .padding(.horizontal, Self.sidePadding).padding(.vertical, 8)
    }

    private func ticks(_ minutes: [Int], least: CGFloat) -> some View {
        HStack(spacing: 0) {
            ForEach(minutes, id: \.self) { minute in
                Text(clock(minute))
                    .frame(minWidth: least, idealWidth: least, maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    private var blocks: some View {
        let height = CGFloat(hour.rows.count) * (Self.rowHeight + Self.rowGap) - Self.rowGap
        return Canvas { context, size in draw(in: &context, size: size) }
            .frame(minWidth: 0, maxWidth: .infinity)
            .frame(height: height)
            .overlay {
                GeometryReader { geo in
                    let step = geo.size.width / CGFloat(HeatHourRules.minutes)
                    ZStack(alignment: .topLeading) {
                        Color.clear.contentShape(Rectangle())
                            .onContinuousHover { phase in
                                switch phase {
                                case .active(let at):
                                    let minute = HeatHourRules.minute(at: at.x, width: geo.size.width)
                                    if minute != hovered { hovered = minute }
                                    if minute != nil, !counted {
                                        counted = true
                                        onFirstHover()
                                    }
                                case .ended:
                                    hovered = nil
                                }
                            }
                        if let hovered {
                            RoundedRectangle(cornerRadius: 2)
                                .stroke(Theme.phosphorBright, lineWidth: 1)
                                .frame(width: step + 2, height: geo.size.height + 4)
                                .offset(x: CGFloat(hovered) * step - 1.5, y: -2)
                                .allowsHitTesting(false)
                        }
                    }
                }
            }
            .accessibilityHidden(true)
    }

    private func draw(in context: inout GraphicsContext, size: CGSize) {
        let step = size.width / CGFloat(HeatHourRules.minutes)
        let space = min(1.5, step * 0.25)
        for (line, row) in hour.rows.enumerated() {
            let y = CGFloat(line) * (Self.rowHeight + Self.rowGap)
            for (minute, cell) in row.cells.enumerated() {
                let box = Path(roundedRect: CGRect(x: CGFloat(minute) * step, y: y,
                                                   width: step - space, height: Self.rowHeight),
                               cornerRadius: min(1.5, step / 4))
                if cell.offline {
                    context.fill(box, with: .color(Theme.amber))
                } else if let level = cell.level {
                    context.fill(box, with: .color(Theme.phosphor.opacity(Self.shades[level])))
                }
            }
        }
    }
}
