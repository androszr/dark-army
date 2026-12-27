import SwiftUI
import UIKit
import UserNotifications

/// **Settings**: a short list with the connection on top, pushed from the
/// Menu. Every technical fact stands one or two presses in, on the pages of
/// `SettingsPages.swift` and the access log. **Forget this Mac…** is the last
/// row and the app's only way to un-pair; it asks once (`lookAsk`).
///
/// It shows the pairing's addresses and identity, and never its secret.
struct ProfileView: View {
    @ObservedObject var client: PhoneClient
    @ObservedObject var pairing: PairingStore
    @ObservedObject var away: AwayState = .shared
    /// Every press that has not been seen to have happened, for the count on
    /// the first card and the forget question.
    @ObservedObject var receipts: ReceiptLedger
    let onForget: () -> Void
    /// What a picture hands the page in place of the iPhone's own setting and
    /// the pairing.
    var seedNotices: SettingsRules.Notices?
    var seedFacts: ConnectionFacts?
    /// The forget question already up, for a picture.
    var seedAsk = false

    init(client: PhoneClient, pairing: PairingStore, away: AwayState = .shared,
         receipts: ReceiptLedger, onForget: @escaping () -> Void,
         seedNotices: SettingsRules.Notices? = nil,
         seedFacts: ConnectionFacts? = nil, seedAsk: Bool = false) {
        self.client = client
        self.pairing = pairing
        self.away = away
        self.receipts = receipts
        self.onForget = onForget
        self.seedNotices = seedNotices
        self.seedFacts = seedFacts
        self.seedAsk = seedAsk
    }

    @Environment(\.dismiss) private var dismiss
    @Environment(\.phoneOutbox) private var outbox
    @Environment(\.openURL) private var openURL
    @Environment(\.scenePhase) private var scenePhase
    /// Whether iOS has been asked about notifications yet.
    @ObservedObject private var registrar = PushRegistrar.shared
    @State private var notices = SettingsRules.Notices.unknown
    @State private var page: Page?
    @State private var ask: LookAsk?

    private enum Page: String, Identifiable {
        case connection, look, accessLog, bot, advanced, about
        var id: String { rawValue }
    }

    private var facts: ConnectionFacts? {
        seedFacts ?? ConnectionFacts(record: pairing.record)
    }

    var body: some View {
        SettingsScroll {
            connectionCard
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    LookRow(symbol: "bell.badge", title: SettingsRules.noticesTitle(notices),
                            detail: SettingsRules.noticesLine(notices),
                            opens: openNotices)
                    MacDivider()
                    LookRow(symbol: "circle.lefthalf.filled", title: "Look",
                            detail: SettingsRules.lookLine,
                            opens: { page = .look })
                }
            }
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    LookRow(symbol: "faceid", title: "Face ID",
                            detail: SettingsRules.faceLine)
                    if client.snapshot.board.accessLogSupported {
                        MacDivider()
                        accessRow
                    }
                    if let access = client.snapshot.devices.bot?.botAccess {
                        MacDivider()
                        botRow(access)
                    }
                }
            }
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    LookRow(symbol: "wrench.and.screwdriver", title: "Advanced",
                            detail: SettingsRules.advancedLine,
                            opens: { page = .advanced })
                    MacDivider()
                    LookRow(symbol: "info.circle", title: "About",
                            detail: SettingsRules.aboutLine,
                            opens: { page = .about })
                }
            }
            DecryptButton("Forget this Mac…") { askToForget() }
                .buttonStyle(.look(.destructive, wide: true))
                .accessibilityHint("Asks first; the phone then has to be paired again")
        }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "Settings")
        }, bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .onAppear { PhoneAnalytics.shared.pushOverlay("profile") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("profile") }
        .navigationDestination(item: $page) { destination($0) }
        .lookAsk($ask)
        .task {
            if seedAsk { askToForget() }
            await readNotices()
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { Task { await readNotices() } }
        }
        .onChange(of: registrar.undecided) { _, _ in Task { await readNotices() } }
    }

    @ViewBuilder
    private func destination(_ page: Page) -> some View {
        switch page {
        case .connection: ConnectionDetailsPage(client: client, facts: facts)
        case .look: LookPage()
        case .accessLog: AccessLogView(client: client)
        case .bot: BotAccessPage(client: client)
        case .advanced: SettingsAdvancedPage(client: client)
        case .about: AboutPage(client: client)
        }
    }

    // MARK: - the connection

    private var connectionCard: some View {
        ClockReader(clock: client.clock) {
            // Silence is time passing, which publishes nothing.
            TimelineView(.periodic(from: .now, by: 2)) { context in
                card(at: context.date)
            }
        }
    }

    private func card(at now: Date) -> some View {
        let isAway = client.via == .relay
        let silent = LinkStanding.at(now, status: client.status,
                                     lastHeard: client.lastHeard, away: isAway) != .fine
        let unsent = PillRule.unsentCount(
            PhoneTopBar.unsent(receipts: receipts.pillRows, entries: outbox?.entries ?? []),
            now: now.timeIntervalSince1970)
        let lease = away.leaseExpiresAt
        // The one formatter for the window is `AwaySpan`'s, as on the bar.
        let until = lease > now.timeIntervalSince1970
            && AwaySpan.line(leaseExpiresAt: lease, via: away.via,
                             now: now.timeIntervalSince1970) != nil
            ? AwaySpan.until(lease, now: now.timeIntervalSince1970) : ""
        let shown = SettingsRules.connectionCard(
            silent: silent, unpaired: client.status == .unpaired,
            oldKey: facts?.oldKey ?? false, unsent: unsent,
            leaseExpiresAt: lease, now: now.timeIntervalSince1970, until: until)
        return LookCard {
            LookRow(symbol: "desktopcomputer", title: shown.title, detail: shown.detail,
                    opens: { page = .connection },
                    tone: shown.warning ? .warning : .good)
        }
    }

    // MARK: - the rows

    private func openNotices() {
        if notices == .notAsked {
            registrar.turnOn()
        } else if let url = URL(string: UIApplication.openNotificationSettingsURLString) {
            openURL(url)
        }
    }

    private func readNotices() async {
        if let seedNotices {
            notices = seedNotices
            return
        }
        switch await UNUserNotificationCenter.current().notificationSettings()
            .authorizationStatus {
        case .notDetermined: notices = .notAsked
        case .denied: notices = .off
        default: notices = .on
        }
    }

    private var accessRow: some View {
        let security = client.snapshot.security
        let open = security.alerts.count
        return LookRow(symbol: "shield", title: "Access log",
                       detail: SettingsRules.accessLine(known: security.available, open: open),
                       opens: { page = .accessLog },
                       tone: open > 0 ? .needsYou : .good)
    }

    private func botRow(_ access: PhoneBotAccess) -> some View {
        TimelineView(.periodic(from: .now, by: 60)) { context in
            let now = context.date.timeIntervalSince1970
            LookRow(symbol: "key", title: "Access for a bot",
                    detail: SettingsRules.botLine(
                        read: .init(mode: access.read.mode, until: access.read.until),
                        write: .init(mode: access.write.mode, until: access.write.until),
                        now: now, until: { AwaySpan.until($0, now: now) }),
                    opens: { page = .bot })
        }
    }

    // MARK: - forgetting

    /// The presses on this phone's records are dropped with the pairing.
    private func askToForget() {
        let lost = PhoneTopBar.unsent(receipts: receipts.pillRows, entries: []).count
        ask = LookAsk(id: "forget", title: SettingsRules.forgetTitle,
                      detail: SettingsRules.forgetDetail(unsent: lost),
                      act: "Forget this Mac", keep: "Keep it", perform: onForget)
    }
}

/// **QUEUE** — every press in play or stuck, **oldest first** so the
/// order the presses will go in can be read, plus a refusal the person
/// read while it is fresh (`ReceiptLedger.queueRows`).
///
/// Absent at zero, `RecentlyView`'s rule: a section that is always there
/// saying nothing is noise. A `stuck` press **stays listed** — that is
/// the whole point of the state, and the thing this section exists to
/// stop being a control that quietly stopped looking busy.
///
/// Each row leads with its status word — QUEUED, SENDING…, SENT, LANDING,
/// REFUSED, STUCK; the word is the signal, the amber on a refusal never
/// the only one — then says the Mac's own words wherever it has spoken,
/// and offers exactly two presses: RETRY, which resets the backoff and
/// mints a fresh one-time mark (a no-op on a press still queued, which
/// will go in turn anyway), and DISCARD, which forgets the record and
/// sends nothing. Neither shows anything of the pairing itself.
struct PressQueueRows: View {
    let client: PhoneClient
    @ObservedObject var receipts: ReceiptLedger
    /// The ground a row stands on: the not-sent sheet's own.
    var rowGround: Color = .clear
    /// The receipt id whose RETRY is out. Keyed on the id *pressed* and
    /// cleared unconditionally, never compared against the ledger
    /// afterwards: `retryReceipt` mints a fresh id, so the row's identity
    /// changes on completion and a lookup would never match.
    @State private var retryingReceipt = ""
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// The Discard being asked about, by receipt id.
    @State private var ask: LookAsk?
    /// Why a Discard did nothing.
    @State private var kept = ""

    var body: some View {
        let rows = receipts.queueRows
            ForEach(rows) { receipt in
                let stopped = receipt.state == .refused || receipt.state == .stuck
                LookCard {
                    VStack(alignment: .leading, spacing: Look.Size.gap) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(receipt.subject.isEmpty
                                 ? receipt.wording
                                 : "\(receipt.wording) · \(receipt.subject)")
                                .lookFont(.strong)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            Text(receipt.statusWord)
                                .lookFont(.fine, .semibold)
                                .foregroundStyle(stopped ? Look.warning : Look.muted)
                            if !receipt.line.isEmpty {
                                Text(receipt.line)
                                    .lookFont(.detail)
                                    .foregroundStyle(stopped ? Look.warning : Look.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                        .accessibilityElement(children: .combine)
                        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                                      spacing: Look.Size.gap) {
                            if stopped {
                                DecryptButton(retryingReceipt == receipt.id
                                       ? "Sending…" : "Retry") {
                                    let id = receipt.id
                                    // A queued press needs no RETRY: it has not
                                    // gone yet, and a fresh one-time mark here
                                    // would be a second copy of it. A press still
                                    // going out keeps its mark too: re-minting it
                                    // mid-transmit would make the in-flight answer
                                    // a no-op and send the press twice.
                                    guard receipt.state != .queued,
                                  receipt.state != .sending else { return }
                                    Task {
                                        retryingReceipt = id
                                        defer { retryingReceipt = "" }
                                        PhoneAnalytics.shared.retryPressed(refusal: receipt.refusalCode)
                                        await client.retryReceipt(id)
                                    }
                                }
                                .buttonStyle(.look(.main, wide: true))
                                // Every RETRY, not just the pressed one:
                                // `flushReceipts` is a serialized sweep, so a
                                // second press cannot start a second send.
                                .disabled(!retryingReceipt.isEmpty)
                                .accessibilityLabel(
                                    retryingReceipt == receipt.id
                                    ? "Sending \(receipt.wording) again"
                                    : "Send \(receipt.wording) again")
                            }
                            DecryptButton("Discard") {
                                let id = receipt.id
                                let asked = receipt.state
                                ask = LookAsk(
                                    id: id, title: "Discard this press?",
                                    detail: "\(receipt.wording) will not be sent.",
                                    act: "Discard", keep: "Keep it",
                                    perform: {
                                        kept = client.discardUnlessGone(id, asked: asked) ?? ""
                                    })
                            }
                            .buttonStyle(.look(.plain, wide: true))
                            // Off while a RETRY is out, and while **this** press
                            // is going out: forgetting a record mid-transmit
                            // loses the answer to a press that may still land.
                            .disabled(!retryingReceipt.isEmpty
                                  || receipt.state == .sending)
                            // Names its receipt: a list of pending presses is a
                            // list of identical Discard buttons otherwise.
                            .accessibilityLabel("Throw away \(receipt.wording)")
                        }
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                .lookAsk(Binding(get: { ask?.id == receipt.id ? ask : nil },
                                 set: { ask = $0 }))
                .profileRow(rowGround)
            }
            if !kept.isEmpty {
                Text(kept)
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .profileRow(rowGround)
            }
    }
}

private extension View {
    /// A list row's dressing: no insets, no separator, the sheet's ground.
    func profileRow(_ ground: Color) -> some View {
        self
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(ground)
    }
}

/// The WIDGET rows' figures, on the phone's own clock. Reads the App Group
/// note and `UserDefaults`; no network.
@MainActor
enum WidgetDiagnostics {
    static func rows(client: PhoneClient, now: Date = Date()) -> [(String, String)] {
        let defaults = UserDefaults.standard
        let note: String
        if FleetSummary.fileURL() == nil {
            note = "no shared container"
        } else if let summary = FleetSummary.load() {
            note = "\(age(summary.generatedAt, now: now)) · \(summary.needsYou)/\(summary.working)/\(summary.todo)"
        } else {
            note = "none"
        }
        let write = client.widgetWriteReport.isEmpty
            ? "not yet this launch" : client.widgetWriteReport
        let askedAt = defaults.double(forKey: WidgetReloadBudget.lastReloadAtKey)
        let asked = askedAt > 0 ? age(askedAt, now: now) : "never"
        let stamps = defaults.array(forKey: WidgetReloadBudget.stampsKey)
            as? [Double] ?? []
        let spent = WidgetReloadBudget.recent(stamps, now: now).count
        return [
            ("note on disk", note),
            ("last write", write),
            ("last reload asked", asked),
            ("counted reloads (2h)", "\(spent) of \(WidgetReloadBudget.perWindow)"),
        ]
    }

    /// "42s ago", "7m ago", "3h ago", "1d 4h ago".
    static func age(_ epoch: Double, now: Date) -> String {
        let s = max(0, Int(now.timeIntervalSince1970 - epoch))
        if s < 60 { return "\(s)s ago" }
        if s < 3600 { return "\(s / 60)m ago" }
        if s < 86400 { return "\(s / 3600)h ago" }
        return "\(s / 86400)d \((s % 86400) / 3600)h ago"
    }
}
