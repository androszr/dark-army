import SwiftUI

/// Read-only budget windows: the pace, Main's two windows big, then the
/// other limits, the spend, the reports and who used most.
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

    /// The two windows drawn big: Main's five hours and Main's week.
    private var big: [UsageBar] {
        let main = usage.filter { ComposerUsageRule.isMainAccount($0) }
        let claude = main.filter { $0.provider.isEmpty || $0.provider == "claude" }
        return [claude.first { $0.kind == "session" },
                claude.first { $0.kind == "weekly_all" }].compactMap { $0 }
    }

    /// Every other window, in the Mac's own order.
    private var others: [UsageBar] {
        let drawn = Set(big.map(\.id))
        return usage.filter { !drawn.contains($0.id) }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if usage.isEmpty {
                    notLoaded
                } else {
                    paceHead
                    if !big.isEmpty { figures }
                }
                rows
                spenders
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.top, 24)
            .padding(.bottom, Look.Size.edge)
            .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .onAppear { PhoneAnalytics.shared.pushOverlay("usage") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("usage") }
        .refreshable { PhoneAnalytics.shared.pulled(); await onRefresh() }
    }

    private var paceHead: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(UsageWords.paceTitle(usage))
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if let pace = UsageWords.pace(usage) {
                Text(pace)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if refreshing {
                Text("Checking with the Mac")
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
        }
    }

    private var notLoaded: some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text("Your limits did not load")
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                Text(reason)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                LookVerbButton(verb: LookVerb(
                    id: "try-again", title: refreshing ? "Trying…" : "Try again",
                    symbol: "arrow.clockwise", role: .main,
                    action: { Task { await onRefresh() } }), wide: true)
            }
        }
    }

    private var reason: String {
        let said = client?.lastError ?? ""
        return said.isEmpty ? "No reading has arrived from your Mac yet." : said
    }

    private var figures: some View {
        LookCard {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.edge) {
                ForEach(big) { bar in
                    UsageBigFigure(bar: bar)
                }
            }
        }
    }

    /// The other limits, what the live sessions have spent and the two
    /// looking-back reports.
    @ViewBuilder
    private var rows: some View {
        let spend = client.flatMap { DashboardRules.spendRow($0.snapshot.spend) }
        let reports = client?.snapshot.board
        if !others.isEmpty || spend != nil {
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(others) { bar in
                        UsageWindowRow(bar: bar)
                    }
                    if let spend, let client {
                        if reports?.costsSupported == true {
                            NavigationLink {
                                CostsView(client: client)
                            } label: {
                                reportLabel(symbol: "dollarsign") {
                                    Text(spend.title)
                                        .fixedSize(horizontal: false, vertical: true)
                                    Text(spend.detail)
                                        .lookFont(.detail)
                                        .foregroundStyle(Look.muted)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                                .accessibilityHint("Shows where the money went")
                            }
                            .buttonStyle(.plain)
                        } else {
                            LookRow(symbol: "dollarsign", title: spend.title,
                                    detail: spend.detail)
                        }
                    }
                    if let client, reports?.agentReportSupported == true {
                        NavigationLink {
                            PhoneAgentReport(client: client)
                        } label: {
                            reportLabel(symbol: "person.2") {
                                Text("Agents · last 30 days")
                                    .fixedSize(horizontal: false, vertical: true)
                                Self.openInHistory
                            }
                            .accessibilityHint("Shows what each kind of helper cost")
                        }
                        .buttonStyle(.plain)
                    }
                    if let client, reports?.lifecycleSupported == true {
                        NavigationLink {
                            PhoneLifecycleReport(client: client)
                        } label: {
                            reportLabel(symbol: "clock") {
                                Text("Where time went")
                                    .fixedSize(horizontal: false, vertical: true)
                                Self.openInHistory
                            }
                            .accessibilityHint("Shows queue, execution, review and rework time")
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    /// The second line of the two report rows: History holds the same pages.
    private static var openInHistory: some View {
        Text("Open in History")
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func reportLabel<Words: View>(symbol: String,
                                          @ViewBuilder words: () -> Words) -> some View {
        HStack(spacing: Look.Size.gap) {
            Image(systemName: symbol)
                .accessibilityHidden(true)
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.accent)
                .frame(width: LookRow.iconSide)
            VStack(alignment: .leading, spacing: 2) {
                words()
            }
            .lookFont(.strong)
            .foregroundStyle(Look.text)
            .frame(maxWidth: .infinity, alignment: .leading)
            Image(systemName: "chevron.right")
                .accessibilityHidden(true)
                .lookFont(.fine, .semibold)
                .foregroundStyle(Look.subtle)
        }
        .frame(minHeight: Look.Size.row)
        .contentShape(Rectangle())
    }

    /// Who used most, per provider, in the Mac's own words.
    @ViewBuilder
    private var spenders: some View {
        ForEach(attribution.spenderGroups) { group in
            LookCard {
                VStack(alignment: .leading, spacing: 6) {
                    Text(group.heading)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    VStack(alignment: .leading, spacing: 2) {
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
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    ForEach(Array(group.models.prefix(5).enumerated()),
                            id: \.offset) { _, row in
                        spenderRow(row)
                    }
                }
            }
        }
    }

    /// A spender and its share. Two cells on one line at ordinary sizes; at an
    /// accessibility size a model name and a percentage cannot share a phone's
    /// width without one of them ending in dots, so they stack.
    @ViewBuilder
    private func spenderRow(_ row: UsageAttribution.ModelShare) -> some View {
        let name = Text(row.model.isEmpty ? "model" : row.model)
            .font(.subheadline)
            .foregroundStyle(Look.text)
        let share = Text(row.pct.map { "\(Int($0))%" } ?? "–")
            .font(.subheadline)
            .foregroundStyle(Look.muted)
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

/// One window's name, its reset and age in words, and its meter's parts.
private struct UsageWindowFacts {
    let bar: UsageBar

    var name: String {
        let provider = PhoneProviderMark.label(for: bar.provider)
        let window: String
        switch bar.kind {
        case "session": window = "5 hours"
        case "weekly_all", "grok_weekly": window = "week"
        default:
            // "Codex week" names its provider already.
            let title = UsageWords.title(bar)
            window = title.hasPrefix(provider + " ")
                ? String(title.dropFirst(provider.count + 1)) : title
        }
        return "\(provider), \(window)" + UsageChipText.accountCaption(bar.accountLabel)
    }

    var figure: String {
        guard let percent = bar.percent, !bar.stale else { return "–" }
        return "\(Int(percent))%"
    }

    /// "Resets at 18:20 · read 16 h ago": an old figure says how old it is.
    var reset: String {
        var parts: [String] = []
        if let at = bar.resetsAt, !bar.stale {
            parts.append(UsageWords.resets(at: at))
        }
        if let note = UsageChipText.ageNote(asOf: bar.asOf, source: bar.source) {
            parts.append(note)
        }
        return parts.joined(separator: " · ")
    }

    /// The 75 / 90 steps the widget and the Mac's strip share.
    var tint: LookColor {
        guard let percent = bar.percent, !bar.stale else { return Look.muted }
        return percent >= 90 ? Look.needsYou : percent >= 75 ? Look.warning : Look.accent
    }

    var spoken: String {
        var parts = [name]
        if let percent = bar.percent, !bar.stale {
            parts.append("\(Int(percent)) percent used")
        } else {
            parts.append("no reading")
        }
        parts.append(reset)
        return parts.filter { !$0.isEmpty }.joined(separator: ", ")
    }
}

/// A drawn bar of the figure beside it. Decoration.
private struct UsageMeter: View {
    let bar: UsageBar

    var body: some View {
        let facts = UsageWindowFacts(bar: bar)
        ZStack(alignment: .leading) {
            Capsule().fill(Look.raised)
            if let percent = bar.percent, !bar.stale {
                Capsule().fill(facts.tint)
                    .scaleEffect(x: max(0.02, min(percent, 100) / 100), y: 1,
                                 anchor: .leading)
            }
        }
        .clipShape(Capsule())
        .frame(height: 8)
        .accessibilityHidden(true)
    }
}

/// One of the two big figures.
private struct UsageBigFigure: View {
    let bar: UsageBar

    private var spoken: String { UsageWindowFacts(bar: bar).spoken }

    var body: some View {
        let facts = UsageWindowFacts(bar: bar)
        VStack(alignment: .leading, spacing: 6) {
            Text(facts.figure)
                .lookFont(.headline)
                .monospacedDigit()
                .foregroundStyle(Look.text)
            Text(facts.name)
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
            UsageMeter(bar: bar)
            if !facts.reset.isEmpty {
                Text(facts.reset)
                    .lookFont(.fine)
                    .monospacedDigit()
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }
}

/// One other limit as a row.
struct UsageWindowRow: View {
    let bar: UsageBar

    private var spoken: String { UsageWindowFacts(bar: bar).spoken }

    var body: some View {
        let facts = UsageWindowFacts(bar: bar)
        VStack(alignment: .leading, spacing: 6) {
            Text(facts.name)
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
            Text([UsageWords.used(bar), facts.reset].filter { !$0.isEmpty }.joined(separator: " · "))
                .lookFont(.detail)
                .monospacedDigit()
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            UsageMeter(bar: bar)
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }
}

/// The words the usage page draws, and the one window its pace speaks for.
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

    /// The pace in a few words, the sentence `pace` draws being its whole.
    static func paceTitle(_ bars: [UsageBar],
                          now: Double = Date().timeIntervalSince1970) -> String {
        guard let sentence = pace(bars, now: now) else { return "Your limits" }
        if sentence.hasPrefix("Limit reached") { return "Limit reached" }
        if sentence.hasPrefix("Early") { return "Early in the window" }
        if sentence.hasPrefix("Tight") { return "Close to the limit" }
        if sentence.hasPrefix("Ahead") { return "Ahead of pace" }
        return sentence.contains("today's reset") ? "On pace for today" : "On pace"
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

    /// The five-hour window takes the headline from this share.
    static let fiveHourPressing = 50.0
    /// A seven-day window takes the headline from this share.
    static let sevenDayPressing = 80.0

    /// The window `pace` speaks for when Main has no live week. Only two
    /// kinds of window may be it: Claude's
    /// five-hour session and each provider's all-models seven-day window —
    /// never a per-model weekly (Fable). A window is pressing when the 5h is
    /// at 50% or more, or a 7d at 80% or more; the fullest pressing window
    /// wins. Nothing pressing, it is the five-hour session (or, without one,
    /// the fullest 7d). A stale or unread window never wins.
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
