import SwiftUI

/// The identity bar across the top of every tab — the panel's `BrandBar`.
///
/// The mark and the prompt line, whose words turn red **only** when somebody
/// needs you ("1 need you"), the way the panel's tally does, over a plain
/// hairline. The usage ring is the bar's one gauge. The mark is identity, not
/// a gauge — it never poses; the subtitle carries every bit of news about
/// the fleet.
///
/// The trailing end carries three buttons on every tab: a plus that opens the
/// card composer; a usage ring with its figure inside — the budget window
/// closest to its limit, Claude's own top-right habit — that opens the usage
/// sheet; and, rightmost, a person that opens the profile screen, which is
/// where un-pairing lives now. The bar itself navigates nothing:
/// each tab root owns the booleans and hands closures in, because a
/// navigation link inside bar chrome is exactly where SwiftUI link
/// resolution has a history of failing silently.
struct PhoneBrandBar<Details: View>: View {
    /// `~/needs`, `~/fleet`, `~/board`, or `~/usage`.
    let path: String
    let connected: Bool
    /// The link's standing for the chip: `PhoneClient.status` and the last
    /// answer's time on this phone's own clock. The chip, never a banner,
    /// says the link is in trouble, so the page under the bar never moves.
    var status: PhoneClient.Status = .live
    var lastHeard: Date? = nil
    /// What a press on the chip drops down **over** the page — the
    /// sentence, the countdown and `Retry now`. Handed whether this phone
    /// is away, which only the bar reads.
    @ViewBuilder var details: (Bool) -> Details
    /// Every decision subject — `Snapshot.needsYouCount` over the live
    /// projection.
    let needsYouCount: Int
    let onCompose: () -> Void
    let onProfile: () -> Void
    /// Opens the usage sheet.
    var onUsage: () -> Void = {}
    /// `PhoneClient.usage`, handed in for the ring. Empty draws a bare ring.
    var usage: [UsageBar] = []

    /// The away standing — `PhoneClient` publishes it, every tab's bar
    /// draws it. A default so no call site changes.
    @ObservedObject var away: AwayState = .shared

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    /// The link details, dropped down over the page by a press on the chip.
    @State private var showingLink = false

    private var needsYou: Bool { connected && needsYouCount > 0 }

    /// The one read of the route in the view layer.
    private var isAway: Bool { away.via == .relay }

    private var subtitle: String {
        if !connected { return "offline" }
        if needsYouCount > 0 { return "\(needsYouCount) need you" }
        // The idle state is a state word like the other two, never the
        // product's old name: the prompt reads `~/needs all quiet`.
        return "all quiet"
    }

    var body: some View {
        GlassReader { glass in barBody(glass: glass) }
    }

    /// The bar on Liquid Glass (iOS 26) floats with a margin and keeps no
    /// hairline; otherwise it is the flat bar it always was.
    @ViewBuilder
    private func barBody(glass: Bool) -> some View {
        let column = VStack(spacing: 0) {
            // Past an accessibility size the identity line and the two
            // buttons stop sharing a line: at those sizes the prompt alone
            // wraps to three, and 88pt of buttons beside it leaves nothing.
            topRow
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            // A hairline, never a coloured bar: a full-width green line read
            // as a second gauge beside the usage ring (12 Dec 2026). Who
            // needs you is the prompt line's words, in the alarm colour.
            if !glass {
                Rectangle()
                    .fill(Theme.hair)
                    .frame(height: 1)
            }
            // The link's own row: the chip and the away window in one strip,
            // so the chip never fights the prompt for the top row's width.
            linkRow
                .padding(.horizontal, 14)
                .background(glass ? Color.clear : Theme.bar)
        }
        // One header from the screen's top edge down: the bar's ground runs
        // up behind the status bar (Dec 2026), where a band of empty page
        // and a gap used to sit between the clock and the bar. Drawn past
        // the frame rather than ignoring the safe area, so it reaches the
        // edge both as the pinned inset and as the Dashboard scroll's first
        // row; the controls stay below the status bar.
        let shape = UnevenRoundedRectangle(
            cornerRadii: .init(bottomLeading: Glass.barRadius,
                               bottomTrailing: Glass.barRadius),
            style: .continuous)
        if glass {
            column
                .background {
                    shape.fill(Color.clear)
                        .padding(.top, -Self.reachAbove)
                        .signalGlass(in: shape, fallback: Theme.bar)
                        .accessibilityHidden(true)
                }
                .overlay(alignment: .bottom) { linkDetails }
        } else {
            column
                .background {
                    Theme.bar
                        .padding(.top, -Self.reachAbove)
                        .accessibilityHidden(true)
                }
                .overlay(alignment: .bottom) {
                    Rectangle().fill(Theme.hair).frame(height: 1)
                }
                .overlay(alignment: .bottom) { linkDetails }
        }
    }

    /// How far the header's ground reaches above the bar: past the tallest
    /// status bar (a Dynamic Island phone's 59pt) with room for a pull.
    private static var reachAbove: CGFloat { 140 }

    private var linkDetails: some View {
        Group {
        // Hung from the bar's foot, over the page and never in the inset,
        // so opening it moves nothing underneath. A tap anywhere on it
        // folds it again; its own `Retry now` still answers first.
            if showingLink {
                details(isAway)
                    .contentShape(Rectangle())
                    .onTapGesture { showingLink = false }
                    .alignmentGuide(.bottom) { $0[.top] }
                    .accessibilityAddTraits(.isModal)
            }
        }
    }

    /// The bar's second row, the link's whole standing in one strip: the
    /// chip — AWAY in amber while the mailbox answers, dim with a clock once
    /// the Mac has gone quiet, red with a struck aerial while it cannot be
    /// reached — then the away window or the trouble in words, and a chevron.
    /// The whole strip is the press that drops the details down. At home with
    /// the link fine there is no chip, only the window's renewal line, or
    /// nothing. Its own clock, two-second ticks, so the rest of the bar does
    /// not redraw on time passing. Drawn whether or not the last check-in
    /// landed: a line that came and went with the link moved the whole page.
    private var linkRow: some View {
        TimelineView(.periodic(from: .now, by: 2)) { context in
            let standing = LinkStanding.at(context.date, status: status,
                                           lastHeard: lastHeard, away: isAway)
            if isAway || standing != .fine {
                let words = linkWords(standing)
                DecryptButton(action: { showingLink.toggle() }) {
                    HStack(spacing: 8) {
                        chipFace(standing)
                        Text(words.text)
                            .font(Theme.Text.micro.mono())
                            .foregroundStyle(words.urgent ? Theme.alarm : Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        Image(systemName: "chevron.down")
                            .font(Theme.Text.micro.prose(.semibold))
                            .foregroundStyle(Theme.faint)
                            .rotationEffect(.degrees(showingLink ? 180 : 0))
                            .accessibilityHidden(true)
                    }
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityLabel(LinkStanding.spoken(standing, away: isAway))
                .accessibilityValue(words.text)
                .accessibilityHint(showingLink ? "Hides the link's details"
                                               : "Shows the link's details")
            } else if let line = awayLine {
                Text(line.text)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(line.urgent ? Theme.alarm : Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.vertical, 4)
            }
        }
    }

    /// The words beside the chip: the away window without its own `// AWAY —`
    /// lead (the chip already says AWAY), else the standing in words.
    private func linkWords(_ standing: LinkStanding) -> (text: String, urgent: Bool) {
        if let line = awayLine {
            var text = line.text
            for lead in ["// AWAY — ", "// "] where text.hasPrefix(lead) {
                text.removeFirst(lead.count)
                break
            }
            return (text, line.urgent || standing == .lost)
        }
        switch standing {
        case .fine: return ("the Mac is answering", false)
        case .quiet: return ("the Mac has gone quiet", false)
        case .lost: return ("cannot reach the Mac", true)
        }
    }

    private func chipFace(_ standing: LinkStanding) -> some View {
        let ink = LinkStanding.colour(standing)
        return HStack(spacing: 3) {
            if let icon = LinkStanding.icon(standing, away: isAway) {
                Image(systemName: icon)
                    .font(Theme.Text.micro.prose(.semibold))
                    .accessibilityHidden(true)
            }
            Text(LinkStanding.word(standing, away: isAway))
                .font(Theme.Text.micro.mono(.semibold))
        }
        .foregroundStyle(ink)
        .padding(.horizontal, 4)
        .padding(.vertical, 2)
        .overlay(Rectangle().strokeBorder(ink, lineWidth: 1))
        .layoutPriority(1)
    }

    @ViewBuilder
    private var topRow: some View {
        if dynamicTypeSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 6) {
                identity
                HStack(spacing: 10) {
                    actions
                    Spacer(minLength: 0)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            HStack(spacing: 10) {
                identity
                Spacer(minLength: 8)
                actions
            }
        }
    }

    @ViewBuilder
    private var identity: some View {
        BrandMark(size: 24)
        // Two lines: the tab's prompt, small, and under it the state word at
        // reading size — the news, which a one-line prompt cut to `1 n…`
        // beside the buttons. The prompt is the part that may give.
        VStack(alignment: .leading, spacing: 1) {
            PromptLine(path: path, size: 10)
            HStack(spacing: 5) {
                if needsYou {
                    Circle()
                        .fill(Theme.needsYou)
                        .frame(width: 7, height: 7)
                }
                Text(subtitle)
                    .font(Theme.Text.meta.mono(.semibold))
                    .foregroundStyle(needsYou ? Theme.needsYou
                                     : (connected ? Theme.phosphor : Theme.dim))
            }
        }
        .layoutPriority(1)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("root@darkarmy:\(path)$ \(subtitle)")
    }

    @ViewBuilder
    private var actions: some View {
        // An acting button goes away when the away window has
        // lapsed — the line under the bar says why in words.
        if away.canAct {
            DecryptButton(action: onCompose) {
                Image(systemName: "plus")
                    .font(Theme.Text.body.mono(.medium))
                    .foregroundStyle(Theme.phosphor)
                    .frame(width: 44, height: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("New card")
        }
        let headline = UsageWords.headline(usage)
        // A second Claude account's five-hour ring beside Main's — the Mac
        // strip's two rings; nil with one account, and the bar is unchanged.
        let other = UsageWords.otherAccountRing(usage)
        DecryptButton(action: onUsage) {
            HStack(spacing: 4) {
                ringFace(headline?.percent)
                if let other {
                    ringFace(other.percent)
                }
            }
            .frame(minWidth: 44, minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Usage")
        .accessibilityValue(usageSpoken(headline: headline, other: other))
        DecryptButton(action: onProfile) {
            Image(systemName: "person")
                .font(Theme.Text.body.mono(.medium))
                .foregroundStyle(Theme.phosphor)
                .frame(width: 44, height: 44, alignment: .trailing)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Profile")
    }

    /// One ring with its figure inside.
    private func ringFace(_ percent: Double?) -> some View {
        ZStack {
            UsageRing(percent: percent)
            Text(percent.map { "\(Int($0))" } ?? "–")
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(Theme.phosphor)
                .monospacedDigit()
                .minimumScaleFactor(0.7)
        }
        .frame(width: 28, height: 28)
    }

    private func usageSpoken(headline: UsageBar?, other: UsageBar?) -> String {
        let main = headline.map(UsageWords.spokenHeadline) ?? "no usage reading"
        guard let other else { return main }
        return main + "; " + UsageWords.spokenAccountRing(other)
    }

    /// The away window, in one quiet line. At home it shows the window
    /// renewing; away it counts down; lapsed it says plainly what to do.
    /// Nil when this pairing has no away channel at all.
    private var awayLine: (text: String, urgent: Bool)? {
        AwaySpan.line(leaseExpiresAt: away.leaseExpiresAt, via: away.via,
                      now: Date().timeIntervalSince1970)
    }
}

/// The link chip's three standings, decided off the client's status and the
/// last answer's age — no state of its own.
enum LinkStanding: Equatable {
    /// Answers are landing.
    case fine
    /// Paired and not failing, but nothing has landed for a while — or a
    /// held picture is on screen while the first check-in runs.
    case quiet
    /// The last check-in failed, or the pairing is gone.
    case lost

    /// How long without an answer before the chip says quiet. At home a
    /// check-in lands every ~4 s, so 12 s is three missed. Away it is an 8 s
    /// pause **plus** a check-in of several mailbox trips one after another
    /// (state, usage, log, terminal, chat), each waiting for the Mac's
    /// mailbox pickup (5–30 s idle) — 12 s there flagged an ordinary cycle
    /// as a lost Mac, which is why the warning came and went so often away.
    static func quietAfter(away: Bool) -> TimeInterval { away ? 60 : 12 }

    static func at(_ now: Date, status: PhoneClient.Status, lastHeard: Date?,
                   away: Bool) -> LinkStanding {
        switch status {
        case .unreachable, .unpaired: return .lost
        case .connecting, .idle: return .quiet
        case .live:
            guard let lastHeard else { return .fine }
            return now.timeIntervalSince(lastHeard) > quietAfter(away: away) ? .quiet : .fine
        }
    }

    static func word(_ standing: LinkStanding, away: Bool) -> String {
        if away { return "AWAY" }
        return standing == .lost ? "OFFLINE" : "QUIET"
    }

    static func icon(_ standing: LinkStanding, away: Bool) -> String? {
        switch standing {
        case .fine: return nil
        case .quiet: return "clock"
        case .lost: return away ? "antenna.radiowaves.left.and.right.slash"
                                : "wifi.exclamationmark"
        }
    }

    static func colour(_ standing: LinkStanding) -> Color {
        switch standing {
        case .fine: return Theme.amber
        case .quiet: return Theme.dim
        case .lost: return Theme.alarm
        }
    }

    static func spoken(_ standing: LinkStanding, away: Bool) -> String {
        let route = away ? "Away" : "Home"
        switch standing {
        case .fine: return "\(route), the Mac is answering"
        case .quiet: return "\(route), the Mac has gone quiet"
        case .lost: return "\(route), cannot reach the Mac"
        }
    }
}

/// The usage sheet the top bar's ring opens, on every tab — Claude's own
/// usage sheet: a close button, the title, a sentence on the pace, then the
/// windows as cards. Half height first, pulled up for the reports and the
/// spenders; its own stack, so the two report rows push inside the sheet.
/// Pull to refresh, never a refresh button (`test_no_manual_poll_button_appeared`).
struct UsageSheet: View {
    @ObservedObject var client: PhoneClient
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            UsageView(usage: client.usage,
                      attribution: client.attribution,
                      client: client,
                      refreshing: client.refreshing) {
                await client.refreshNow()
            }
            .background(Theme.bg)
            .navigationTitle("usage")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(Theme.bg, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    DecryptButton(action: { dismiss() }) {
                        Image(systemName: "xmark")
                            .font(Theme.Text.body.mono(.medium))
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .accessibilityLabel("Close")
                }
                ToolbarItem(placement: .principal) {
                    Text("Usage")
                        .font(Theme.Text.title.prose(.semibold))
                        .foregroundStyle(Theme.phosphor)
                        .accessibilityAddTraits(.isHeader)
                }
            }
        }
        .tint(Theme.phosphor)
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .signalSheetBackground()
        .presentationCornerRadius(28)
    }
}

/// The away window as words — the phone's **one** formatter for it, shared
/// by the top bar and the profile screen so the two can never disagree.
///
/// It derives no window of its own: the Mac publishes `lease_expires_at` and
/// this is arithmetic over that number and the clock. The length a check-in
/// at home buys is a grant made on the Mac and is deliberately not on the
/// wire — the phone has no business knowing, let alone naming, a number it
/// could never change.
enum AwaySpan {
    /// Inside this much remaining, the line goes to the alarm colour. A
    /// multi-day grant means a person can be a long way from home when it
    /// runs down, and the last day is when that is worth saying.
    static let finalDay: Double = 24 * 60 * 60

    /// The line and whether it is urgent, or nil where there is nothing to
    /// say — no away window at all, or one that is simply not in use at home.
    static func line(leaseExpiresAt: Double,
                     via: PhoneClient.Via,
                     now: Double) -> (text: String, urgent: Bool)? {
        if via == .relay {
            guard leaseExpiresAt > now else {
                // Byte-identical to the Mac's own `LEASE_REFUSAL`, which is
                // what the daemon will say if the phone tries to act.
                return ("// away access lapsed — check in on home Wi-Fi to renew it",
                        true)
            }
            let left = leaseExpiresAt - now
            return ("// AWAY — write access ends in \(span(left))",
                    left < finalDay)
        }
        guard leaseExpiresAt > now else { return nil }
        return ("// away window renewed — good until "
                + until(leaseExpiresAt, now: now), false)
    }

    /// A remaining span, coarse on purpose: days and hours over a day out,
    /// hours and minutes under it. `52h 12m` is a number nobody reads.
    static func span(_ seconds: Double) -> String {
        let left = Int(max(0, seconds))
        if left >= Int(finalDay) {
            return "\(left / 86400)d \((left % 86400) / 3600)h"
        }
        let hours = left / 3600
        let minutes = (left % 3600) / 60
        return hours > 0 ? "\(hours)h \(minutes)m" : "\(minutes)m"
    }

    /// The moment the window closes: time alone while it is today, date and
    /// time once it is not — the same rule the Mac's menu follows.
    static func until(_ leaseExpiresAt: Double, now: Double) -> String {
        let expiry = Date(timeIntervalSince1970: leaseExpiresAt)
        let formatter = DateFormatter()
        formatter.timeStyle = .short
        formatter.dateStyle = Calendar.current.isDate(
            expiry, inSameDayAs: Date(timeIntervalSince1970: now))
            ? .none : .short
        return formatter.string(from: expiry)
    }
}

/// The banner's two action words, one place.
enum ConnectivityWords {
    static let retryNow = "Retry now"
    static let pairAgain = "Pair again"
}

/// The phone's **one** connectivity banner (UI audit Q9): every link state —
/// a quiet Mac, a held picture, a reconnection, a lost pairing — is drawn in
/// this one shape, so a person learns it once. An icon (never the only sign:
/// the words carry it), the line at `meta` (13pt, scaled with Dynamic Type),
/// a fill tinted by the state, and at most one action — `Retry now` for the
/// link states, `Pair again` for the lost pairing. The action is handed in;
/// the banner owns no client, no clock and no state.
struct ConnectivityBanner<Line: View>: View {
    /// `held` is amber — not an alarm and not a refusal, a state a person
    /// should know about; `alarm` is the lost pairing, which only a person
    /// can mend.
    enum Tone { case held, alarm }

    let icon: String
    var tone: Tone = .held
    /// The button's words — `Retry now` or `Pair again`. No action, no button.
    var actionTitle: String = ConnectivityWords.retryNow
    var action: (() -> Void)? = nil
    @ViewBuilder let line: () -> Line

    private var tint: Color { tone == .alarm ? Theme.alarm : Theme.amber }

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            Image(systemName: icon)
                .font(Theme.Text.meta.prose(.semibold))
                .foregroundStyle(tint)
                .accessibilityHidden(true)
            line()
                .font(Theme.Text.meta.mono())
                .foregroundStyle(tint)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
            if let action {
                DecryptButton(actionTitle, action: {
                    if actionTitle == ConnectivityWords.retryNow { PhoneAnalytics.shared.retryPressed() }
                    action()
                })
                    .buttonStyle(AlarmOutline(color: tint,
                                              size: Theme.Text.meta.size))
                    // The line wraps first; the button keeps its words whole.
                    .layoutPriority(1)
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 6)
        // The tint over the bar's own ground, so it reads the same on
        // every tab whatever sits under the safe-area inset.
        .background(tint.opacity(0.12))
        .background(Theme.bar)
        .overlay(alignment: .bottom) {
            Rectangle().fill(tint.opacity(0.45)).frame(height: 1)
        }
    }
}

/// `// last heard 14s ago`, amber, under the bar, in the one banner.
///
/// Amber by the panel's own semantics: not an alarm and not a refusal, a held
/// state a person should know about. It ticks inside its own `TimelineView`
/// so nothing else on the screen re-renders once a second — the one clock the
/// design system allows, because it measures a real elapsed time rather than
/// decorating anything.
struct StaleBanner: View {
    let lastHeard: Date
    /// `Retry now`: one check-in at once, handed in by the tab root.
    var onRetry: (() -> Void)? = nil

    var body: some View {
        ConnectivityBanner(icon: "clock.badge.exclamationmark", action: onRetry) {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                Text("// last heard \(Int(context.date.timeIntervalSince(lastHeard)))s ago")
            }
        }
    }
}

/// The dashboard's speed-up strip (`docs/speed-up.md`): the Mac's `line`
/// verbatim and, behind `speed_up_stop_writable`, a **Stop**. Absent with no
/// speed-up, and Stop is absent (never inert) against an older Mac. The press
/// goes through `post`, which reads the refusal, never banked; stopping
/// narrows only, so every agent that was working keeps working.
struct PhoneSpeedUpStrip: View {
    @ObservedObject var client: PhoneClient
    @State private var busy = false
    @State private var refusal = ""

    private var board: Board { client.snapshot.board }

    var body: some View {
        if let sped = board.speedUp.first {
            VStack(alignment: .leading, spacing: 6) {
                Text(sped.line)
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                if board.speedUpStopWritable {
                    DecryptButton(action: { stop(sped) }) {
                        Text(busy ? "Stopping…" : "Stop")
                            .font(Theme.mono(13, weight: .semibold))
                            .foregroundStyle(Theme.phosphor)
                            .frame(minHeight: 44)
                    }
                    .disabled(busy)
                    .accessibilityLabel("Stop the speed-up on \(sped.project)")
                }
                if !refusal.isEmpty {
                    Text(refusal)
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.attention)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityLabel("Dark Army says: \(refusal)")
                }
            }
            .accessibilityElement(children: .contain)
        }
    }

    private func stop(_ sped: SpeedUp) {
        guard !busy else { return }
        busy = true
        refusal = ""
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.boardSpeedUpStop,
                fields: ["root": sped.root])
            if !result.ok { refusal = result.detail }
            busy = false
        }
    }
}

/// "// as of 5m ago · the Mac is out of reach": the age of a held picture,
/// on the phone's own clock, ticking. `StaleBanner`'s one-clock
/// `TimelineView` pattern; the figure is `FleetAge`'s compact age, spoken in
/// full for VoiceOver.
struct HeldPictureBanner: View {
    let asOf: Date
    /// The tail of the line: the Mac has not answered yet on this launch,
    /// or it has stopped answering. Both are true statements about the
    /// picture's age; only the second says the Mac is out of reach.
    var reaching: Bool = false
    /// One check-in now; nil where the caller has nothing to retry.
    var onRetry: (() -> Void)? = nil

    private var tail: String {
        reaching ? "checking with the Mac" : "the Mac is out of reach"
    }

    var body: some View {
        ConnectivityBanner(icon: "photo.badge.exclamationmark", action: onRetry) {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                let started = asOf.timeIntervalSince1970
                Text("// as of \(FleetAge.text(startedAt: started, now: context.date.timeIntervalSince1970)) ago · \(tail)")
                    .accessibilityLabel("Picture as of \(FleetAge.spoken(startedAt: started, now: context.date.timeIntervalSince1970)) ago; \(tail)")
            }
        }
    }
}

/// The lost pairing, in the one banner: the client's own sentence and a
/// `Pair again` that forgets the dead record so the pairing screen comes
/// back. Alarm-toned — the one link state a retry cannot mend.
struct UnpairedBanner: View {
    /// The client's own words for the lost pairing, drawn verbatim.
    let message: String
    let onPairAgain: () -> Void

    var body: some View {
        ConnectivityBanner(icon: "link.badge.plus", tone: .alarm,
                           actionTitle: ConnectivityWords.pairAgain,
                           action: onPairAgain) {
            Text(message)
        }
    }
}

/// The offline line, and the wait behind it.
///
/// Row one is the failure in the Mac's or the relay's own words, exactly as
/// today. Row two says the reconnection is scheduled, which attempt it is and
/// how long until it fires — every figure read from `LinkAttempt`, which the
/// poll loop stamps at the one site that decides the pause. Nothing here
/// counts, times or composes anything: a view that ran its own clock would
/// drift from the loop the moment iOS suspended the app.
///
/// The `TimelineView` is the same justification `StaleBanner` has — it
/// measures a real elapsed time rather than decorating anything — and the two
/// are mutually exclusive on screen, since that one needs `.live` and this one
/// only ever appears while the link is down.
struct ReconnectBar: View {
    /// The failure in the Mac's or the relay's own words — passed in from
    /// `lastError` and rendered verbatim. Nothing here composes, shortens
    /// or paraphrases it.
    let sentence: String
    let link: LinkAttempt
    /// What the attempt in flight is doing, in the client's words, or ""
    /// between attempts. Drawn verbatim in place of the countdown while an
    /// attempt is running; composed nowhere here.
    var phase: String = ""
    /// `Retry now`: one check-in at once rather than at the countdown's end.
    /// Handed in; the bar still counts and times nothing of its own.
    var onRetry: (() -> Void)? = nil

    private var routeText: String {
        link.route == .relay ? "through the mailbox" : "on home Wi-Fi"
    }

    private func remaining(at now: Date) -> Int {
        guard let due = link.nextAttemptAt else { return 0 }
        return max(0, Int(ceil(due.timeIntervalSince(now))))
    }

    var body: some View {
        ConnectivityBanner(icon: link.route == .relay
                           ? "antenna.radiowaves.left.and.right.slash"
                           : "wifi.exclamationmark",
                           action: onRetry) {
            VStack(alignment: .leading, spacing: 3) {
                Text(sentence)
                    .foregroundStyle(Theme.dim)
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    let left = remaining(at: context.date)
                    let waitText = left > 0 ? "retry in \(left)s" : "retrying now"
                    HStack(spacing: 8) {
                        if !phase.isEmpty {
                            // An attempt is in flight: say which rung it is on
                            // rather than a countdown that already reached zero.
                            Text("RECONNECTING… attempt \(link.failures) · " + phase)
                                .foregroundStyle(Theme.amber)
                                .lineLimit(2, reservesSpace: true)
                        } else {
                            Text("RECONNECTING… attempt \(link.failures) · "
                                 + waitText + " · " + routeText)
                                .foregroundStyle(Theme.amber)
                                .lineLimit(2, reservesSpace: true)
                            // One cell per real second of the real wait —
                            // determinate, so it can never be the decorative
                            // sweep the design bans, and monospaced so it
                            // cannot reflow.
                            Text(cells(remaining: left))
                                .foregroundStyle(Theme.faint)
                                .accessibilityHidden(true)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    private func cells(remaining left: Int) -> String {
        let total = max(0, link.waitSeconds)
        guard total > 0 else { return "" }
        let done = min(total, max(0, total - left))
        return String(repeating: "█", count: done)
            + String(repeating: "░", count: total - done)
    }
}

/// Shown while the first snapshot has not landed. A spinner during a genuine
/// wait is information, not the decorative blink the design bans — but once
/// an attempt has actually failed, a spinner alone reads as a frozen app, so
/// the reconnection line replaces it.
struct ConnectingView: View {
    var link: LinkAttempt = LinkAttempt()
    var sentence: String = ""
    /// The client's own words for the step under way. Drawn under the
    /// typed line so a first connect that walks silent addresses and then
    /// the mailbox never reads as frozen.
    var phase: String = ""
    /// `Retry now` on the reconnection banner, once an attempt has failed.
    var onRetry: (() -> Void)? = nil

    var body: some View {
        VStack(spacing: 14) {
            BrandMark(size: 40)
            PromptLine(path: "~", command: "connecting…")
            if link.failures > 0 {
                ReconnectBar(sentence: sentence, link: link, phase: phase,
                             onRetry: onRetry)
            } else {
                AgentChatterView(.line, wait: .connecting, seed: "connecting",
                                 spoken: "Connecting to your Mac")
                    .id("connecting")
                    .padding(.horizontal, 24)
                if !phase.isEmpty {
                    Text(phase)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.faint)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 24)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }
}

/// `// nothing here` and friends — one quiet line, never a blank screen.
struct CommentLine: View {
    let text: String
    var size: CGFloat = 11

    var body: some View {
        Text("// \(text)")
            .font(Theme.mono(size))
            .foregroundStyle(Theme.faint)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
    }
}
