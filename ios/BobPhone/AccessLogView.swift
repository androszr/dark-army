import SwiftUI

/// The Mac's access log (`docs/phone-contract.md`, *Access log*): the open
/// alerts on top, each answered with **That was me**, then every refusal by
/// day, newest first. Read through `Client.accessLogReport`; the link timing
/// that once stood here is on Connection details.
///
/// An answer is held for five seconds with Undo, one hold per alert so two can
/// wait side by side, then leaves through `enqueueHeld`. The card stays until
/// the Mac drops the alert and says what the press's own record says.
struct AccessLogView: View {
    @ObservedObject var client: PhoneClient
    /// A page handed its state, for a picture: nothing is read.
    var seed: Fetched<AccessLogReport>? = nil
    @State private var fetched = Fetched<AccessLogReport>()
    /// The report's own alerts, for a Mac whose frame states no section.
    @State private var reportAlerts: [AccessAlert] = []

    init(client: PhoneClient, seed: Fetched<AccessLogReport>? = nil) {
        self.client = client
        self.seed = seed
    }

    static let fetchFailedLine = "Dark Army could not read the access log."
    static let unavailableLine = "Dark Army could not open its access log."

    private static let timeFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateStyle = .none
        formatter.timeStyle = .short
        return formatter
    }()

    static func timeText(_ ts: Double) -> String {
        guard ts > 0 else { return "—" }
        return timeFormatter.string(from: Date(timeIntervalSince1970: ts))
    }

    /// The door, in the words the Mac's own sentence uses.
    static func doorWord(_ door: String) -> String {
        switch door {
        case "lan": return "Wi-Fi"
        case "pairing": return "pairing"
        case "upload": return "upload"
        case "relay": return "relay"
        default: return door.isEmpty ? "—" : door
        }
    }

    /// Open alerts come from the live snapshot where the Mac states the
    /// section, so an answer takes the card away on the next check-in.
    private var openAlerts: [AccessAlert] {
        if client.snapshot.security.available {
            return client.snapshot.security.alerts
        }
        return reportAlerts
    }

    private static func refusals(_ report: AccessLogReport) -> [AccessLogEntry] {
        report.entries.filter { $0.kind != "timing" }
    }

    var body: some View {
        Group {
            if client.snapshot.board.accessLogSupported {
                page
                    .settingsPage("Access log")
            } else {
                FetchedNotYet(title: "Refused attempts", page: "Access log", client: client)
                    .background(SwipeBackKeeper())
                    .onAppear { PhoneAnalytics.shared.pushOverlay("profile") }
                    .onDisappear { PhoneAnalytics.shared.popOverlay("profile") }
            }
        }
    }

    private var page: some View {
        SettingsScroll(lazy: true) {
            ForEach(openAlerts) { alert in
                AlertCard(client: client, receipts: client.receipts, alert: alert)
            }
            FetchedPage(
                thing: "The access log", state: seed ?? fetched,
                empty: LookEmptyPage(symbol: "checkmark.shield",
                                     title: "Nobody was refused.",
                                     detail: "Refused attempts at your Mac are listed here."),
                retry: {
                    fetched.retrying()
                    Task { await load() }
                }) { report in
                    days(Self.refusals(report))
                }
        }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await client.refreshNow()
            await load()
        }
        .task { if seed == nil { await load() } }
    }

    @ViewBuilder
    private func days(_ entries: [AccessLogEntry]) -> some View {
        let groups = SettingsRules.days(entries, at: \.ts,
                                        now: Date().timeIntervalSince1970)
        LazyVStack(alignment: .leading, spacing: Look.Size.gap) {
            ForEach(groups, id: \.id) { day in
                MacHeading(words: day.title)
                LookCard {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        ForEach(Array(day.items.enumerated()), id: \.offset) { index, entry in
                            if index > 0 { MacDivider() }
                            row(entry)
                        }
                    }
                }
            }
        }
    }

    private func row(_ entry: AccessLogEntry) -> some View {
        let burst = entry.kind == "burst"
        let phone = entry.deviceId.isEmpty ? "" : "\nphone \(entry.deviceId)"
        return LookRow(symbol: burst ? "exclamationmark.triangle" : "shield",
                       title: SettingsRules.unbroken(
                           "\(Self.doorWord(entry.door)) · \(Self.timeText(entry.ts))"),
                       detail: SettingsRules.unbroken(entry.text) + phone,
                       tone: burst ? .warning : .plain)
    }

    private func load() async {
        guard let reply = await client.accessLogReport() else {
            fetched.take(nil, reason: Self.fetchFailedLine) { Self.refusals($0).isEmpty }
            return
        }
        guard reply.available else {
            fetched.take(nil, reason: Self.unavailableLine) { Self.refusals($0).isEmpty }
            return
        }
        reportAlerts = reply.openAlerts
        fetched.take(reply) { Self.refusals($0).isEmpty }
    }
}

/// One open alert and its answer.
private struct AlertCard: View {
    let client: PhoneClient
    @ObservedObject var receipts: ReceiptLedger
    let alert: AccessAlert
    /// The held answers: its own ids, flushed when the app leaves.
    @ObservedObject private var holds = VerdictHold.answers

    private var scope: String { SettingsRules.alertScope(alert.id) }

    /// The Mac's words about the last refused press, or why the phone stopped.
    private var words: String? {
        if let note = client.queueNote(for: scope) { return note.text }
        guard let last = receipts.receipts.last(where: { $0.scope == scope }),
              last.state == .stuck else { return nil }
        return last.line
    }

    private var stamp: String {
        let door = alert.doorWord.isEmpty ? AccessLogView.doorWord(alert.door) : alert.doorWord
        let day = SettingsRules.dayTitle(alert.ts, now: Date().timeIntervalSince1970)
        return "\(day) \(AccessLogView.timeText(alert.ts)) · \(door)"
    }

    var body: some View {
        let stand = SettingsRules.alertStand(held: holds.behavior(for: scope) != nil,
                                             mark: client.queueMark(for: scope),
                                             words: words)
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookRow(symbol: "shield.fill",
                        title: SettingsRules.unbroken(alert.text),
                        detail: SettingsRules.unbroken(stamp), tone: .needsYou)
                switch stand {
                case .idle:
                    answer
                case .held:
                    LookUndoBar(words: "Marking it as yours",
                                since: holds.since(for: scope) ?? Date(),
                                undo: undo)
                case .underWay(let line):
                    Text(line)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                case .refused(let line):
                    Text(line)
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                    answer
                }
            }
        }
        .onAppear { client.readQueueNote(for: scope) }
        .onChange(of: client.queueNote(for: scope)?.text) { _, _ in
            client.readQueueNote(for: scope)
        }
    }

    private var answer: some View {
        DecryptButton("That was me", action: thatWasMe)
            .buttonStyle(.look(.plain, wide: true))
            .accessibilityHint("Takes this alert off the list; the log keeps it")
    }

    /// Face ID at the tap when away, then five seconds with Undo.
    private func thatWasMe() {
        let client = client
        let id = alert.id
        let scope = scope
        let holds = holds
        Task { @MainActor in
            if CardPress.isAway(client) {
                guard await CardPress.authorise() else { return }
            }
            holds.hold(requestId: scope, behavior: "send") {
                client.enqueueHeld(action: PhoneActions.accessAlertAck,
                                   fields: ["id": id], scope: scope)
            }
        }
    }

    private func undo() {
        guard holds.behavior(for: scope) != nil else { return }
        PhoneAnalytics.shared.undoPressed("access_alert")
        holds.undo(requestId: scope)
    }
}
