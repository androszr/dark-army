import SwiftUI
import UIKit

/// The link's three standings (the top bar's label and the Search tab read
/// it), decided off the client's status and the last answer's age — no state
/// of its own.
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

/// The usage sheet the Dashboard's limits box and a `usage` link open — Claude's own
/// usage sheet: a close button, the title, a sentence on the pace, then the
/// windows as cards. Half height first, pulled up for the reports and the
/// spenders; its own stack, so the two report rows push inside the sheet.
/// Pull to refresh, never a refresh button (`test_no_manual_poll_button_appeared`).
struct UsageSheet: View {
    @ObservedObject var client: PhoneClient

    var body: some View {
        NavigationStack {
            UsageView(usage: client.usage,
                      attribution: client.attribution,
                      client: client,
                      refreshing: client.refreshing) {
                await client.refreshNow()
            }
            .toolbar(.hidden, for: .navigationBar)
        }
        .tint(Theme.phosphor)
        .lookSheet()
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

/// The banner's action word, one place.
enum ConnectivityWords {
    static let retryNow = "Retry now"
}

/// The phone's **one** connectivity banner (UI audit Q9): a held picture is
/// drawn in this shape. An icon (never the only sign:
/// the words carry it), the line at `meta` (13pt, scaled with Dynamic Type),
/// a fill tinted by the state, and at most one action, `Retry now`. The action is handed in;
/// the banner owns no client, no clock and no state.
struct ConnectivityBanner<Line: View>: View {
    /// `held` is amber — not an alarm and not a refusal, a state a person
    /// should know about; `alarm` is a state only a person can mend.
    enum Tone { case held, alarm }

    let icon: String
    var tone: Tone = .held
    /// The button's words. No action, no button.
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

/// The dashboard's speed-up cards (`docs/speed-up.md`), one for each project
/// on full speed: the Mac's `line` verbatim and, behind
/// `speed_up_stop_writable`, a **Stop**. Absent with no speed-up, and Stop is
/// absent (never inert) against an older Mac. The press goes through `post`,
/// which reads the refusal, never banked; stopping narrows only, so every
/// agent that was working keeps working.
struct PhoneSpeedUpStrip: View {
    @ObservedObject var client: PhoneClient
    @State private var busy: Set<String> = []
    @State private var refusals: [String: String] = [:]

    private var board: Board { client.snapshot.board }

    var body: some View {
        ForEach(board.speedUp) { sped in
            LookCard {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(sped.project) is on full speed")
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(sped.line)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .combine)
                    if board.speedUpStopWritable {
                        LookVerbButton(verb: LookVerb(
                            id: "stop:" + sped.root,
                            title: busy.contains(sped.root) ? "Stopping…" : "Stop",
                            role: .plain,
                            action: { stop(sped) }), wide: true)
                            .accessibilityLabel("Stop the speed-up on \(sped.project)")
                            .disabled(busy.contains(sped.root))
                    }
                    if let refusal = refusals[sped.root], !refusal.isEmpty {
                        Text(refusal)
                            .lookFont(.detail)
                            .foregroundStyle(Look.warning)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityLabel("Dark Army says: \(refusal)")
                    }
                }
            }
        }
    }

    private func stop(_ sped: SpeedUp) {
        guard !busy.contains(sped.root) else { return }
        busy.insert(sped.root)
        refusals[sped.root] = nil
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.boardSpeedUpStop,
                fields: ["root": sped.root])
            if !result.ok { refusals[sped.root] = result.detail }
            busy.remove(sped.root)
        }
    }
}

/// "// as of 5m ago · the Mac is out of reach": the age of a held picture,
/// on the phone's own clock, ticking inside its own `TimelineView` so nothing
/// else redraws once a second; the figure is `FleetAge`'s compact age, spoken
/// in full for VoiceOver.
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

/// The wait behind a failed first connect, under the client's own sentence.
///
/// It says the reconnection is scheduled, which attempt it is and how long
/// until it fires — every figure read from `LinkAttempt`, which the poll loop
/// stamps at the one site that decides the pause. Nothing here counts, times
/// or composes anything: a view that ran its own clock would drift from the
/// loop the moment iOS suspended the app.
///
/// The `TimelineView` is there because it measures a real elapsed time rather
/// than decorating anything.
struct ReconnectBar: View {
    let link: LinkAttempt
    /// What the attempt in flight is doing, in the client's words, or ""
    /// between attempts. Drawn verbatim in place of the countdown while an
    /// attempt is running; composed nowhere here.
    var phase: String = ""

    private var routeText: String {
        link.route == .relay ? "through the mailbox" : "on home Wi-Fi"
    }

    private func remaining(at now: Date) -> Int {
        guard let due = link.nextAttemptAt else { return 0 }
        return max(0, Int(ceil(due.timeIntervalSince(now))))
    }

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            let left = remaining(at: context.date)
            let waitText = left > 0 ? "retry in \(left)s" : "retrying now"
            VStack(spacing: 4) {
                if !phase.isEmpty {
                    // An attempt is in flight: say which rung it is on
                    // rather than a countdown that already reached zero.
                    Text("RECONNECTING… attempt \(link.failures) · " + phase)
                        .lineLimit(2, reservesSpace: true)
                } else {
                    Text("RECONNECTING… attempt \(link.failures) · "
                         + waitText + " · " + routeText)
                        .lineLimit(2, reservesSpace: true)
                    // One cell per real second of the real wait —
                    // determinate, so it can never be the decorative
                    // sweep the design bans, and monospaced so it
                    // cannot reflow.
                    Text(cells(remaining: left))
                        .font(Theme.mono(11))
                        .foregroundStyle(Look.subtle)
                        .accessibilityHidden(true)
                }
            }
            .lookFont(.fine)
            .foregroundStyle(Look.warning)
            .multilineTextAlignment(.center)
            .frame(maxWidth: .infinity)
        }
        .padding(.horizontal, 24)
    }

    private func cells(remaining left: Int) -> String {
        let total = max(0, link.waitSeconds)
        guard total > 0 else { return "" }
        let done = min(total, max(0, total - left))
        return String(repeating: "█", count: done)
            + String(repeating: "░", count: total - done)
    }
}

/// The words of the pages shown before the Mac has answered.
enum ConnectingWords {
    static let finding = "Finding your Mac"
    static let usual = "This usually takes a few seconds."
    static let failed = "Your Mac did not answer"
    static let keeps = "This phone keeps trying."
    static let tryAgain = "Try again"
    /// Things to look at, never ticked: the phone cannot know them.
    static let checks = [
        "Your Mac is awake",
        "Dark Army is running on it",
        "Phone and Mac are on the same Wi-Fi, or away access is on",
    ]
}

/// As wide as its child's own words, never wider than offered, so a child
/// that fills its row can sit in the middle and still wraps.
struct HugWidth: Layout {
    private func offer(_ given: ProposedViewSize, _ child: LayoutSubview) -> ProposedViewSize {
        let ideal = child.sizeThatFits(.unspecified).width
        return ProposedViewSize(width: min(ideal, given.width ?? ideal), height: nil)
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        guard let child = subviews.first else { return .zero }
        return child.sizeThatFits(offer(proposal, child))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize,
                       subviews: Subviews, cache: inout ()) {
        guard let child = subviews.first else { return }
        child.place(at: bounds.origin, proposal: offer(proposal, child))
    }
}

/// Shown while the first snapshot has not landed: what is being looked for,
/// the step under way, three things to check and **Try again**. The typed line
/// keeps a long wait from reading as frozen; once an attempt has actually
/// failed, the page says so with the client's own reason and the countdown.
struct ConnectingView: View {
    var link: LinkAttempt = LinkAttempt()
    var sentence: String = ""
    /// The client's own words for the step under way. Drawn under the
    /// typed line so a first connect that walks silent addresses and then
    /// the mailbox never reads as frozen.
    var phase: String = ""
    /// **Try again**: one check-in now.
    var onRetry: (() -> Void)? = nil
    /// Something at the home address refuses this phone without proof
    /// (`PhoneClient.doorRefuses`): the words and **Connect again**.
    var doorRefuses = false
    var onForget: (() -> Void)? = nil

    @State private var confirmingReconnect = false
    @Environment(\.self) private var environment

    var body: some View {
        LookScrollPage {
            VStack(spacing: Look.Size.edge) {
                standing
                checks
                if let onRetry {
                    LookVerbButton(verb: LookVerb(id: "try-again", title: ConnectingWords.tryAgain,
                                                  symbol: "arrow.clockwise", role: .main,
                                                  action: {
                        PhoneAnalytics.shared.retryPressed()
                        onRetry()
                    }))
                }
                if doorRefuses, onForget != nil { refusal }
            }
            .padding(.vertical, Look.Size.edge)
        }
        .doorRefusalConfirmation(isPresented: $confirmingReconnect,
                                 connectAgain: { onForget?() })
        // The Mac answered while the question was up: it goes away.
        .onChange(of: doorRefuses) {
            if !doorRefuses { confirmingReconnect = false }
        }
    }

    private var refusal: some View {
        VStack(spacing: Look.Size.gap) {
            // Not twice where it already is the reason above.
            if !(link.failures > 0 && sentence == DoorRefusal.words) {
                Text(DoorRefusal.words)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 24)
            }
            LookVerbButton(verb: LookVerb(id: "connect-again",
                                          title: UnpairedWords.connectAgain,
                                          symbol: "qrcode.viewfinder", role: .plain,
                                          action: { confirmingReconnect = true }))
        }
    }

    @ViewBuilder private var standing: some View {
        if link.failures > 0 {
            VStack(spacing: Look.Size.gap) {
                LookEmptyPage(symbol: "desktopcomputer", title: ConnectingWords.failed,
                              detail: sentence.isEmpty ? ConnectingWords.keeps : sentence)
                    .fixedSize(horizontal: false, vertical: true)
                ReconnectBar(link: link, phase: phase)
            }
        } else {
            VStack(spacing: Look.Size.gap) {
                LookEmptyPage(symbol: "desktopcomputer", title: ConnectingWords.finding,
                              detail: ConnectingWords.usual)
                    .fixedSize(horizontal: false, vertical: true)
                // Centred under the words where the line fits; the
                // chatter's own inks are the dark look's, so light darkens
                // them.
                HugWidth { typedLine }
                .colorMultiply(environment.colorScheme == .light
                               ? Look.muted.color(in: environment) : .white)
                .padding(.horizontal, 24)
                if !phase.isEmpty {
                    Text(phase)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 24)
                }
            }
        }
    }

    private var typedLine: some View {
        AgentChatterView(.line, wait: .connecting, seed: "connecting",
                         spoken: "Connecting to your Mac")
            .id("connecting")
    }

    private var checks: some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                ForEach(ConnectingWords.checks, id: \.self) { check in
                    HStack(spacing: Look.Size.gap) {
                        Image(systemName: "circle")
                            .lookFont(.lead, .regular)
                            .foregroundStyle(Look.muted)
                            .accessibilityHidden(true)
                        Text(check)
                            .lookFont(.detail)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
        .padding(.horizontal, Look.Size.edge)
    }
}

extension View {
    /// Asked before an unproven refusal's **Connect again**: the pairing may
    /// be perfectly good, and away from the Mac it cannot be made again.
    func doorRefusalConfirmation(isPresented: Binding<Bool>,
                                 connectAgain: @escaping () -> Void) -> some View {
        alert(DoorRefusal.confirmTitle, isPresented: isPresented) {
            DecryptButton(UnpairedWords.connectAgain, role: .destructive, action: connectAgain)
            DecryptButton(DoorRefusal.keepTrying, role: .cancel) {}
        } message: {
            Text(DoorRefusal.confirmMessage)
        }
    }
}

/// The words of the lost pairing.
enum UnpairedWords {
    static let title = "Your Mac no longer knows this phone"
    static let detail = "New cards you wrote are kept. Presses that were not sent are gone."
    static let connectAgain = "Connect again"
}

/// The lost pairing: the one link state a retry cannot mend, said once on a
/// half-height sheet over whatever is in front. **Connect again** forgets the
/// dead record, which brings the pairing screen back.
struct UnpairedSheet: View {
    let connectAgain: () -> Void

    var body: some View {
        ScrollView {
            LookEmptyPage(symbol: "link", title: UnpairedWords.title,
                          detail: UnpairedWords.detail,
                          verb: LookVerb(id: "connect-again", title: UnpairedWords.connectAgain,
                                         symbol: "qrcode.viewfinder", role: .main,
                                         action: connectAgain))
                .padding(.vertical, Look.Size.edge * 2)
        }
        .lookSheet()
    }
}

/// Puts `UnpairedSheet` over whatever is in front. A SwiftUI `.sheet` waits
/// behind one already up, so this presents from the front-most controller.
/// Once per lost pairing: swiped away it stays away, and the link panel and
/// Profile keep a way back.
@MainActor
final class UnpairedPresenter: ObservableObject {
    private weak var shown: UIViewController?
    private var said = false

    func update(unpaired: Bool, connectAgain: @escaping () -> Void) {
        guard unpaired else {
            said = false
            hide()
            return
        }
        guard !said, var front = UIApplication.shared.connectedScenes
            .compactMap({ $0 as? UIWindowScene })
            .flatMap(\.windows)
            .first(where: \.isKeyWindow)?.rootViewController
        else { return }
        while let next = front.presentedViewController, !next.isBeingDismissed { front = next }
        let sheet = UIHostingController(rootView: UnpairedSheet { [weak self] in
            self?.hide()
            connectAgain()
        })
        sheet.overrideUserInterfaceStyle = front.traitCollection.userInterfaceStyle
        sheet.sheetPresentationController?.detents = [.medium(), .large()]
        sheet.sheetPresentationController?.prefersGrabberVisible = true
        front.present(sheet, animated: true)
        shown = sheet
        said = true
    }

    /// Takes the sheet down; the screen under it is going (a lock).
    func hide() {
        shown?.presentingViewController?.dismiss(animated: false)
        shown = nil
    }

    /// The screen that asked for it is gone: down, and due again next time.
    func forget() {
        hide()
        said = false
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
