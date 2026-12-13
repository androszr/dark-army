import SwiftUI

/// Read-only budget windows. Stacked, one window per row — a phone is too
/// narrow for the Mac rail's four-column `UsageRow`.
struct UsageView: View {
    let usage: [UsageBar]
    let attribution: UsageAttribution
    /// Handed in for the looking-back reports, which are the one thing on
    /// this screen that has to ask the Mac a question of its own. Optional
    /// because everything else here is drawn from the two values above: with
    /// no client the report rows are simply **absent**, which is also what an
    /// older Mac produces.
    var client: PhoneClient?
    /// `PhoneClient.refreshing`, handed in: this view holds no client.
    /// Declared before `onRefresh` so the call site keeps its trailing
    /// closure.
    var refreshing = false
    let onRefresh: () async -> Void

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// One group per provider, in first-appearance order — never sorted, so
    /// the daemon's own order (Claude, then Codex, then Grok) survives.
    private var groups: [(provider: String, bars: [UsageBar])] {
        var out: [(provider: String, bars: [UsageBar])] = []
        var seen: [String: Int] = [:]
        for bar in usage {
            if let index = seen[bar.provider] {
                out[index].bars.append(bar)
            } else {
                seen[bar.provider] = out.count
                out.append((provider: bar.provider, bars: [bar]))
            }
        }
        return out
    }

    var body: some View {
        List {
            if refreshing {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if usage.isEmpty {
                CommentLine(text: "no usage reading yet")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if let pace = UsageWords.pace(usage) {
                Text(pace)
                    .font(Theme.prose(15))
                    .foregroundStyle(Theme.phosphor)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(16)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Theme.card,
                                in: RoundedRectangle(cornerRadius: 22, style: .continuous))
                    .padding(.horizontal, 14)
                    .padding(.vertical, 6)
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            ForEach(groups, id: \.provider) { group in
                // A heading per provider only once there is more than one:
                // a sheet of Claude's windows alone reads as Claude's own.
                if groups.count > 1 {
                    PhoneSectionHeader(
                        title: PhoneProviderMark.displayName(group.provider),
                        provider: group.provider)
                        .listRowInsets(EdgeInsets())
                        .listRowSeparator(.hidden)
                        .listRowBackground(Theme.bg)
                }
                let split = UsageWords.split(group.bars)
                if !split.session.isEmpty {
                    UsageCard(bars: split.session)
                        .listRowInsets(EdgeInsets())
                        .listRowSeparator(.hidden)
                        .listRowBackground(Theme.bg)
                }
                if !split.weekly.isEmpty {
                    Text("Weekly limits")
                        .font(Theme.prose(15))
                        .foregroundStyle(Theme.dim)
                        .padding(.horizontal, 30)
                        .padding(.top, 14)
                        .padding(.bottom, 2)
                        .accessibilityAddTraits(.isHeader)
                        .listRowInsets(EdgeInsets())
                        .listRowSeparator(.hidden)
                        .listRowBackground(Theme.bg)
                    UsageCard(bars: split.weekly)
                        .listRowInsets(EdgeInsets())
                        .listRowSeparator(.hidden)
                        .listRowBackground(Theme.bg)
                }
            }
            if let client, client.snapshot.board.agentReportSupported {
                NavigationLink {
                    PhoneAgentReport(client: client)
                } label: {
                    Text("Agents · last 30 days")
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.phosphor)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityHint("Shows what each kind of helper cost")
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .listRowInsets(EdgeInsets())
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            }
            if let client, client.snapshot.board.lifecycleSupported {
                NavigationLink {
                    PhoneLifecycleReport(client: client)
                } label: {
                    Text("Where time went")
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.phosphor)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityHint("Shows queue, execution, review and rework time")
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .listRowInsets(EdgeInsets())
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            }
            ForEach(attribution.spenderGroups) { group in
                PhoneSectionHeader(title: group.heading, provider: group.provider)
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                VStack(alignment: .leading, spacing: 4) {
                    Text(group.caption)
                    if let period = group.period { Text(period) }
                    if group.partial { Text("Partial local history") }
                    if !group.reason.isEmpty {
                        Text(group.reason)
                    } else if !group.available {
                        Text("Local history is unavailable.")
                    } else if group.models.isEmpty {
                        Text("No locally recorded work in this period.")
                    }
                }
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                .listRowInsets(EdgeInsets())
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
                ForEach(Array(group.models.prefix(5).enumerated()),
                        id: \.offset) { _, row in
                    spenderRow(row)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 6)
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                }
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .tint(Theme.phosphor)
        .onAppear { PhoneAnalytics.shared.pushOverlay("usage") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("usage") }
        .refreshable { PhoneAnalytics.shared.pulled(); await onRefresh() }
    }

    /// A spender and its share. Two cells on one line at ordinary sizes; at an
    /// accessibility size a model name and a percentage cannot share a phone's
    /// width without one of them ending in dots, so they stack.
    @ViewBuilder
    private func spenderRow(_ row: UsageAttribution.ModelShare) -> some View {
        let name = Text(row.model.isEmpty ? "model" : row.model)
            .font(Theme.mono(12))
            .foregroundStyle(Theme.phosphor)
        let share = Text(row.pct.map { "\(Int($0))%" } ?? "–")
            .font(Theme.mono(12))
            .foregroundStyle(Theme.dim)
            .monospacedDigit()
        let spoken = (row.model.isEmpty ? "model" : row.model) + ", "
            + (row.pct.map { "\(Int($0)) percent" } ?? "no reading")
        Group {
            if dynamicTypeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: 2) {
                    name.fixedSize(horizontal: false, vertical: true)
                    share
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                HStack {
                    name.fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 8)
                    share
                }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }
}

/// One budget window the way Claude's own usage page draws it: the window
/// in words and when it resets on the left, "34% used" on the right, a
/// thick rounded meter underneath.
private struct UsageWindowRow: View {
    let bar: UsageBar

    private var tint: Color { UsageWords.tint(bar) }

    private var critical: Bool {
        guard let percent = bar.percent, !bar.stale else { return false }
        return percent >= 90
    }

    /// One line rather than four fragments: the window, its figure and when it
    /// resets are one fact about one budget.
    private var spoken: String {
        var parts = [UsageWords.title(bar)]
        if let percent = bar.percent, !bar.stale {
            parts.append("\(Int(percent)) percent used")
        } else {
            parts.append("no reading")
        }
        parts.append(resetLabel)
        return parts.filter { !$0.isEmpty }.joined(separator: ", ")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(UsageWords.title(bar))
                    .font(Theme.prose(17))
                    .foregroundStyle(Theme.phosphor)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Text(UsageWords.used(bar))
                    .font(Theme.prose(15, weight: critical ? .semibold : .regular))
                    .foregroundStyle(critical ? tint : Theme.dim)
                    .monospacedDigit()
            }
            meter
                .frame(height: 8)
            if !resetLabel.isEmpty {
                Text(resetLabel)
                    .font(Theme.prose(13))
                    .foregroundStyle(Theme.dim)
                    .monospacedDigit()
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    @ViewBuilder
    private var meter: some View {
        Group {
            if let percent = bar.percent, !bar.stale {
                ZStack(alignment: .leading) {
                    Capsule().fill(Theme.hair)
                    Capsule().fill(tint)
                        .frame(maxWidth: .infinity)
                        .scaleEffect(x: max(0.02, min(percent, 100) / 100), y: 1,
                                     anchor: .leading)
                }
                .clipShape(Capsule())
            } else {
                Capsule().fill(Theme.hair)
            }
        }
        // A drawn bar of the figure spoken above it. Decoration, twice over.
        .accessibilityHidden(true)
    }

    /// "Resets in 2 h 14 min · read 16 h ago". The age is appended rather
    /// than given a line of its own: it qualifies the figure, and a row that
    /// grows a line only sometimes is a row whose height jumps.
    private var resetLabel: String {
        var parts: [String] = []
        if let at = bar.resetsAt, !bar.stale {
            parts.append(UsageWords.resets(at: at))
        }
        if let note = UsageChipText.ageNote(asOf: bar.asOf, source: bar.source) {
            parts.append(note)
        }
        return parts.joined(separator: " · ")
    }
}

/// One rounded card of windows, hairlines between them — Claude's grouping.
private struct UsageCard: View {
    let bars: [UsageBar]

    var body: some View {
        VStack(spacing: 0) {
            ForEach(Array(bars.enumerated()), id: \.element.id) { index, bar in
                if index > 0 {
                    Rectangle().fill(Theme.hair).frame(height: 1)
                        .accessibilityHidden(true)
                }
                UsageWindowRow(bar: bar)
            }
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 4)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
    }
}

/// The words and the one figure the usage sheet and the top bar's ring draw.
/// Plain words for a window ("Current session", "All models", "Fable only"), never
/// the chip shorthand, which stays `UsageChipText`'s and the panel's.
enum UsageWords {
    static func title(_ bar: UsageBar) -> String {
        switch bar.kind {
        case "session": return "Current session"
        case "weekly_all": return "All models"
        case "weekly_scoped":
            return "\(UsageChipText.modelSuffix(title: bar.title)) only"
        case "grok_weekly": return "All models"
        default:
            if !bar.title.isEmpty { return bar.title }
            return bar.shortLabel.isEmpty ? "Window" : bar.shortLabel
        }
    }

    static func used(_ bar: UsageBar) -> String {
        guard let percent = bar.percent, !bar.stale else { return "–" }
        return "\(Int(percent))% used"
    }

    /// "Resets at 18:20" today, "Resets Sun 01:00" beyond it — Claude's words.
    static func resets(at: Double, now: Double = Date().timeIntervalSince1970) -> String {
        if at <= now { return "Resets now" }
        let date = Date(timeIntervalSince1970: at)
        if Calendar.current.isDate(date, inSameDayAs: Date(timeIntervalSince1970: now)) {
            return "Resets at " + FormatterMemo.string(date, pattern: "HH:mm")
        }
        return "Resets " + FormatterMemo.string(date, pattern: "EEE HH:mm")
    }

    /// The short windows first (the five-hour session), every other window
    /// under "Weekly limits". `group` where the Mac files one, else the kind.
    static func split(_ bars: [UsageBar]) -> (session: [UsageBar], weekly: [UsageBar]) {
        let isSession: (UsageBar) -> Bool = { $0.group == "session" || $0.kind == "session" }
        return (bars.filter(isSession), bars.filter { !isSession($0) })
    }

    /// How long a window runs, for the pace: five hours for a session, a
    /// week for everything else.
    static func length(_ bar: UsageBar) -> Double {
        split([bar]).session.isEmpty ? 7 * 86400 : 5 * 3600
    }

    /// One sentence on the pace, Claude's "On track…": the week's all-models
    /// window where there is one (else the window closest to its limit),
    /// its share used against the share of the window gone. Nil without a
    /// live figure and a reset time.
    static func pace(_ bars: [UsageBar], now: Double = Date().timeIntervalSince1970) -> String? {
        let live = bars.filter { $0.percent != nil && $0.resetsAt != nil && !$0.stale }
        // Main's week only: another Claude account's would read unlabelled.
        guard let bar = live.first(where: {
                  $0.kind == "weekly_all" && ComposerUsageRule.isMainAccount($0)
              }) ?? headline(live),
              let percent = bar.percent, let at = bar.resetsAt, at > now else { return nil }
        let reset = resetName(at: at, now: now)
        if percent >= 100 { return "Limit reached. It frees up at \(reset)." }
        let total = length(bar)
        let gone = total - (at - now)
        guard gone > total * 0.05 else {
            return "Early in the window: \(Int(percent))% used so far."
        }
        let projected = percent * total / gone
        if projected < 85 { return "On track. You should reach \(reset) with room to spare." }
        if projected < 100 { return "Tight. At this pace you reach \(reset) close to the limit." }
        return "Ahead of pace. At this pace you run out before \(reset)."
    }

    /// "today's reset", "tomorrow's reset", "Sunday's reset".
    static func resetName(at: Double, now: Double) -> String {
        let calendar = Calendar.current
        let date = Date(timeIntervalSince1970: at)
        let today = Date(timeIntervalSince1970: now)
        if calendar.isDate(date, inSameDayAs: today) { return "today's reset" }
        if let next = calendar.date(byAdding: .day, value: 1, to: today),
           calendar.isDate(date, inSameDayAs: next) { return "tomorrow's reset" }
        return FormatterMemo.string(date, pattern: "EEEE") + "'s reset"
    }

    /// The 75 / 90 steps the widget and the Mac's strip share.
    static func tint(_ bar: UsageBar) -> Color {
        guard let percent = bar.percent, !bar.stale else { return Theme.faint }
        return percent >= 90 ? Theme.danger : percent >= 75 ? Theme.attention : Theme.phosphor
    }

    /// The five-hour window takes the ring from this share.
    static let fiveHourPressing = 50.0
    /// A seven-day window takes the ring from this share.
    static let sevenDayPressing = 80.0

    /// What the top bar's ring shows. Only two kinds of window may: Claude's
    /// five-hour session and each provider's all-models seven-day window —
    /// never a per-model weekly (Fable). A window is pressing when the 5h is
    /// at 50% or more, or a 7d at 80% or more; the fullest pressing window
    /// wins. Nothing pressing, the ring shows the five-hour session (or,
    /// without one, the fullest 7d). A stale or unread window never wins.
    static func headline(_ bars: [UsageBar]) -> UsageBar? {
        let live = bars.filter { $0.percent != nil && !$0.stale }
        let fiveHour = ComposerUsageRule.fiveHour(for: "claude", in: live)
        let providers = live.reduce(into: [String]()) {
            if !$0.contains($1.provider) { $0.append($1.provider) }
        }
        let sevenDays = providers.compactMap { ComposerUsageRule.sevenDay(for: $0, in: live) }
            .filter { $0.kind != "weekly_scoped" }
        var pressing = sevenDays.filter { ($0.percent ?? 0) >= sevenDayPressing }
        if let fiveHour, (fiveHour.percent ?? 0) >= fiveHourPressing { pressing.append(fiveHour) }
        let fullest: ([UsageBar]) -> UsageBar? = {
            $0.max { ($0.percent ?? 0) < ($1.percent ?? 0) }
        }
        return fullest(pressing) ?? fiveHour ?? fullest(sevenDays)
    }

    /// The top bar's second ring: the **first** other Claude account with a
    /// live five-hour reading, in the daemon's order — the Mac strip's rule
    /// (`docs/menubar-strip-contract.md`, *Two Claude accounts, two rings*):
    /// single-lane, the session window only, and a third account is not
    /// drawn. Nil with one account, which leaves the bar as it always was.
    static func otherAccountRing(_ bars: [UsageBar]) -> UsageBar? {
        bars.first {
            $0.provider == "claude" && $0.kind == "session"
                && !ComposerUsageRule.isMainAccount($0)
                && $0.percent != nil && !$0.stale
        }
    }

    /// "Work current session, 61 percent used" — the second ring spoken with
    /// its account's name, since a bare figure would read as Main's.
    static func spokenAccountRing(_ bar: UsageBar) -> String {
        let name = bar.accountLabel.isEmpty ? "Other account" : bar.accountLabel
        return "\(name) current session, \(Int(bar.percent ?? 0)) percent used"
    }

    static func spokenHeadline(_ bar: UsageBar) -> String {
        "\(PhoneProviderMark.label(for: bar.provider)) \(title(bar).lowercased()), "
            + "\(Int(bar.percent ?? 0)) percent used"
    }
}

/// The top bar's ring: a hairline circle and, over it, the headline window's
/// share in that window's colour. Decoration — the button speaks the figure.
struct UsageRing: View {
    let percent: Double?

    var body: some View {
        ZStack {
            Circle().stroke(Theme.hair, lineWidth: 2.5)
            if let percent {
                Circle()
                    .trim(from: 0, to: max(0.02, min(percent, 100) / 100))
                    .stroke(percent >= 90 ? Theme.danger : percent >= 75 ? Theme.attention : Theme.phosphor,
                            style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
        }
        .accessibilityHidden(true)
    }
}

/// Short names for a rate-limit window. Copied from the panel's
/// `UsageChipText` — `test_phone_usage_tab.py` compares the three function
/// bodies so a silent rename of `7d·Fable` fails there.
enum UsageChipText {
    static func label(kind: String, shortLabel: String, title: String) -> String {
        switch kind {
        case "session": return "5h"
        case "weekly_all": return "7d"
        // `weekly_scoped` is the real kind — the per-model window, titled from
        // its own scope ("Current week (Fable)"). Guessing at `weekly_fable`
        // meant this chip fell through to the full title and was three times
        // the width of its neighbours.
        case "weekly_scoped": return "7d·\(modelSuffix(title: title))"
        case "grok_weekly": return "7d"
        case let kind where kind.hasPrefix("codex_"):
            return shortLabel.isEmpty ? "7d" : shortLabel
        default: return shortLabel.isEmpty ? title : shortLabel
        }
    }

    static func modelSuffix(title: String) -> String {
        guard let open = title.firstIndex(of: "("),
              let close = title.firstIndex(of: ")"),
              open < close else { return "model" }
        return String(title[title.index(after: open)..<close])
    }

    static func figure(percent: Double?, stale: Bool) -> String {
        guard let percent = percent, !stale else { return "–" }
        return "\(Int(percent))%"
    }

    /// " · Work" after a figure's name, naming the Claude account a bar
    /// belongs to; empty for a bar that names none.
    static func accountCaption(_ label: String) -> String {
        label.isEmpty ? "" : " · \(label)"
    }

    /// Above this age a reading stops being allowed to pass as current. Half an
    /// hour: comfortably clear of the live fetch's own five-minute cycle, so a
    /// working feature never draws the note, and short enough that a figure
    /// nobody could refresh admits it within one sitting.
    static let staleReadSeconds: Double = 1800

    /// The one source whose age is never a failure. Claude Code reports the two
    /// account-wide windows on every turn, so a figure hours old there means
    /// only that nobody took a turn — there is no refresh to have failed. The
    /// note went out on those bars too at first, which put a false alarm on
    /// both meters every time the Mac sat idle for half an hour: exactly how a
    /// warning stops being read before the one real case arrives.
    static let selfReportedSource = "statusline"

    /// "read 41 min ago", for a figure being **held** rather than refreshed.
    ///
    /// nil while the reading is current, because a note on every bar all the
    /// time is noise, and noise is the thing that stops being read. nil too for
    /// a bar carrying no `as_of` at all — an older daemon publishes none, and
    /// guessing an age for it would be the same untruth pointing the other way.
    /// nil, finally, for a self-reported figure: see `selfReportedSource`. An
    /// unnamed source keeps the note — the Codex and Grok bars carry none, and
    /// they genuinely have no local fallback to age gracefully.
    ///
    /// This is not `stale`. `stale` says the window itself has reset and the
    /// figure is now wrong; this says the figure may still be right and nobody
    /// has checked in a while. Both can be true, and they read differently.
    static func ageNote(asOf: Double?, source: String = "",
                        now: Double = Date().timeIntervalSince1970) -> String? {
        guard let asOf = asOf, source != selfReportedSource else { return nil }
        let age = now - asOf
        guard age >= staleReadSeconds else { return nil }
        if age < 3600 { return "read \(Int(age / 60)) min ago" }
        if age < 86400 { return "read \(Int(age / 3600)) h ago" }
        return "read \(Int(age / 86400)) d ago"
    }
}

/// Claude a radiating burst, Grok a slanted X, Codex a six-loop blossom —
/// the silhouettes `_draw_brand_mark` already uses on the strip. An empty
/// provider is the wire default Claude's own rows arrive with and draws
/// Claude's burst, as `label(for:)` already says; a provider with no
/// silhouette here draws nothing and keeps its slot, and the text beside it
/// still says its name.
struct PhoneProviderMark: View {
    let provider: String
    var size: CGFloat = 10

    /// The silhouette to draw: empty is Claude.
    private var brand: String { provider.isEmpty ? "claude" : provider }

    var body: some View {
        Group {
            switch brand {
            case "claude", "grok", "codex":
                Canvas { context, canvasSize in
                    draw(brand, in: &context, size: canvasSize)
                }
                // The drawing is a silhouette; the name beside it is the fact.
                .accessibilityHidden(true)
            default:
                Color.clear
            }
        }
        .frame(width: size, height: size)
        .accessibilityElement()
        .accessibilityLabel(Self.label(for: provider))
    }

    /// The provider's name in capitals, for a group heading. An empty string
    /// is the wire default Claude's own bars arrive with; an unknown provider
    /// keeps its own name rather than being drawn as nobody.
    static func displayName(_ provider: String) -> String {
        provider.isEmpty ? "CLAUDE" : provider.uppercased()
    }

    static func label(for provider: String) -> String {
        switch provider {
        case "grok": return "Grok"
        case "codex": return "Codex"
        case "claude": return "Claude"
        default: return provider.isEmpty ? "Claude" : provider.capitalized
        }
    }

    private func draw(_ brand: String, in context: inout GraphicsContext,
                      size: CGSize) {
        let s = min(size.width, size.height)
        let cx = s / 2
        let cy = s / 2
        let ink = GraphicsContext.Shading.color(Theme.phosphor)

        if brand == "grok" {
            var path = Path()
            let inset = s * 0.12
            let slant = s * 0.10
            path.move(to: CGPoint(x: inset, y: inset))
            path.addLine(to: CGPoint(x: s - inset + slant, y: s - inset))
            path.move(to: CGPoint(x: s - inset, y: inset))
            path.addLine(to: CGPoint(x: inset + slant, y: s - inset))
            context.stroke(
                path, with: ink,
                style: StrokeStyle(lineWidth: max(1, s * 0.20), lineCap: .butt))
            return
        }

        if brand == "codex" {
            var path = Path()
            let outer = s * 0.39
            let inner = s * 0.17
            for i in 0..<6 {
                let a0 = Double.pi * 2 * Double(i) / 6 - Double.pi / 6
                let a1 = a0 + Double.pi / 3
                path.move(to: CGPoint(x: cx + CGFloat(cos(a0)) * inner,
                                      y: cy + CGFloat(sin(a0)) * inner))
                path.addCurve(
                    to: CGPoint(x: cx + CGFloat(cos(a1)) * inner,
                                y: cy + CGFloat(sin(a1)) * inner),
                    control1: CGPoint(x: cx + CGFloat(cos(a0)) * outer,
                                      y: cy + CGFloat(sin(a0)) * outer),
                    control2: CGPoint(x: cx + CGFloat(cos(a1)) * outer,
                                      y: cy + CGFloat(sin(a1)) * outer))
            }
            context.stroke(
                path, with: ink,
                style: StrokeStyle(lineWidth: max(1, s * 0.16), lineCap: .round))
            return
        }

        var path = Path()
        let outer = s * 0.46
        let inner = s * 0.13
        for i in 0..<8 {
            let angle = Double.pi * 2 * Double(i) / 8 + Double.pi / 8
            let dx = CGFloat(cos(angle))
            let dy = CGFloat(sin(angle))
            path.move(to: CGPoint(x: cx + dx * inner, y: cy + dy * inner))
            path.addLine(to: CGPoint(x: cx + dx * outer, y: cy + dy * outer))
        }
        context.stroke(
            path, with: ink,
            style: StrokeStyle(lineWidth: max(1, s * 0.17), lineCap: .round))
    }
}
