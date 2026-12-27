import AppKit
import SwiftUI

/// Who was turned away at the doors a phone uses: the list as last read, and
/// the answers to its open alerts. Read when it is shown, on **Refresh**,
/// after an answer and when the alerts change; never on a timer.
@MainActor
final class SettingsAccessLog: ObservableObject {
    /// How many lines one read asks for.
    static let limit = 500

    enum List: Equatable {
        case loading, failed, unreported, nothing, rows
    }

    @Published private(set) var report: AccessLogReport?
    @Published private(set) var loading = false
    /// The last read brought nothing.
    @Published private(set) var failed = false
    /// Alerts answered, until the daemon's own list drops them.
    @Published private(set) var telling: Set<String> = []
    /// The daemon's refusal of an answer, by alert.
    @Published private(set) var refusals: [String: String] = [:]
    /// One device's tries alone (`Line.source`).
    @Published var only: String?

    /// The two calls, and what is open now. Set once; tests put their own in.
    var fetch: () async -> AccessLogReport? = { nil }
    var ack: (String) async -> ActionResult = { _ in ActionResult(ok: false, detail: "") }
    var refresh: () async -> Void = {}
    var live: () -> SecuritySection = { SecuritySection() }
    let presses: LookPresses

    init(presses: LookPresses? = nil) {
        self.presses = presses ?? LookPresses.shared
    }

    /// The live list where the daemon states one, else the last read's.
    var alerts: [AccessAlert] {
        let now = live()
        return now.available ? now.alerts : report?.openAlerts ?? []
    }

    var list: List {
        guard let report else { return failed && !loading ? .failed : .loading }
        if !report.available { return loading ? .loading : .unreported }
        return report.entries.isEmpty ? .nothing : .rows
    }

    func load() async {
        guard !loading else { return }
        loading = true
        let next = await fetch()
        loading = false
        failed = next == nil
        if let next { report = next }
    }

    static func pressId(_ alert: String) -> String { "alert:" + alert }

    func isHeld(_ alert: String) -> Bool { presses.current?.id == Self.pressId(alert) }

    /// **That was me**: held five seconds with Undo, then sent. Hiding the
    /// window and quitting send it at once.
    func thatWasMe(_ alert: String) {
        guard !telling.contains(alert) else { return }
        refusals[alert] = nil
        presses.press(id: Self.pressId(alert), words: "Marking it as yours", counts: .other) { [weak self] in
            LastSends.run { await self?.tell(alert) }
        }
    }

    private func tell(_ alert: String) async {
        // Gone meanwhile: answered on the phone, or lapsed.
        guard alerts.contains(where: { $0.id == alert }), !telling.contains(alert) else { return }
        telling.insert(alert)
        let result = await ack(alert)
        if !result.ok {
            telling.remove(alert)
            refusals[alert] = result.detail.isEmpty
                ? "Dark Army did not take that answer." : result.detail
            return
        }
        await refresh()
        settle()
        await load()
    }

    /// An answer stays on its card until the daemon's list has dropped it.
    func settle() {
        let open = Set(alerts.map(\.id))
        telling.formIntersection(open)
        refusals = refusals.filter { open.contains($0.key) }
    }

    func rest() { only = nil }

    // MARK: Words

    /// One try, as the table shows it.
    struct Line: Identifiable, Equatable {
        var id: String
        var at: Double
        var way: String
        var device: String
        var what: String
        var peer: String
        var deviceId: String
        var burst: Bool

        /// What *Show Only This Device* keeps: the phone, else the address it
        /// came from.
        var source: String { deviceId.isEmpty ? "address:" + peer : deviceId }

        /// What *Copy Row* copies, the address and the id with it.
        @MainActor var copy: String {
            [SettingsAccessLog.time(at), way, device, what, peer, deviceId]
                .filter { !$0.isEmpty }.joined(separator: "\t")
        }
    }

    static func lines(_ entries: [AccessLogEntry], devices: [PairedDevice]) -> [Line] {
        entries.enumerated().map { index, entry in
            Line(id: entry.id.isEmpty ? "row-\(index)" : entry.id, at: entry.ts,
                 way: way(entry.door), device: device(entry.deviceId, devices: devices),
                 what: entry.text, peer: entry.peer, deviceId: entry.deviceId,
                 burst: entry.kind == "burst")
        }
    }

    static func device(_ id: String, devices: [PairedDevice]) -> String {
        if id.isEmpty { return "Unknown device" }
        guard let known = devices.first(where: { $0.id == id }) else {
            return "A phone that is no longer paired"
        }
        return known.name.isEmpty ? known.id : known.name
    }

    static func way(_ door: String) -> String {
        switch door {
        case "lan": return "Wi-Fi"
        case "pairing": return "Pairing"
        case "upload": return "Upload"
        case "relay": return "Away"
        case "ws": return "Away, live link"
        default: return door.isEmpty ? "—" : door
        }
    }

    private static let clock: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateStyle = .medium
        formatter.timeStyle = .short
        return formatter
    }()

    static func time(_ at: Double) -> String {
        at > 0 ? clock.string(from: Date(timeIntervalSince1970: at)) : "—"
    }

    static func more(_ hidden: Int) -> String? {
        hidden > 0 ? "and \(hidden) more" : nil
    }

    static func cut(_ count: Int) -> String? {
        count >= limit ? "Showing the newest \(limit)." : nil
    }

    /// Over an older list a failed read left standing.
    static func older(_ report: AccessLogReport) -> String {
        report.generatedAt > 0
            ? "This list is from \(time(report.generatedAt)). Dark Army did not answer."
            : "This is an older list. Dark Army did not answer."
    }
}

/// Security: what is open first, then every refused try.
struct SettingsSecurityPage: View {
    let page: SettingsPage
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    @ObservedObject var client: DaemonClient
    @ObservedObject var log: SettingsAccessLog
    @ObservedObject private var presses: LookPresses
    @State private var order = [KeyPathComparator(\SettingsAccessLog.Line.at, order: .reverse)]
    @State private var chosen: Set<String> = []

    init(page: SettingsPage, actions: SettingsActions, state: SettingsWindowState,
         client: DaemonClient) {
        self.page = page
        self.actions = actions
        self.state = state
        self.client = client
        log = actions.accessLog
        presses = actions.accessLog.presses
    }

    private var security: SecuritySection { client.snapshot.security }
    /// Past this many the alerts scroll, so the table keeps its room.
    private static let alertsWhole = 2

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            alerts
            tries
        }
        .padding(.horizontal, SettingsWindowMetrics.pagePadding)
        .padding(.top, 4)
        .padding(.bottom, SettingsWindowMetrics.pagePadding)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .task { await log.load() }
        .onChange(of: security) { old, now in
            log.settle()
            if old.alerts != now.alerts { Task { await log.load() } }
        }
    }

    // MARK: Alerts

    @ViewBuilder
    private var alerts: some View {
        let open = log.alerts
        let state = page.groups.flatMap(\.entries).first { $0.id == "info:security" }
        VStack(alignment: .leading, spacing: 8) {
            SettingsGroupHeading(title: open.isEmpty ? state?.row.title ?? "No open alerts"
                                     : "Open alerts · \(open.count + security.hidden)")
                .settingsMarked(["info:security"], state: self.state)
            if open.count > Self.alertsWhole {
                ScrollView { cards(open) }.frame(height: 210)
            } else {
                cards(open)
            }
            if let more = SettingsAccessLog.more(security.hidden) {
                Text(more)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .padding(.horizontal, 6)
            }
        }
    }

    private func cards(_ open: [AccessAlert]) -> some View {
        VStack(spacing: 8) {
            ForEach(open) { card($0) }
        }
    }

    private func card(_ alert: AccessAlert) -> some View {
        let telling = log.telling.contains(alert.id)
        let resting = telling || log.isHeld(alert.id)
        return SettingsCard {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 14) {
                    Image(systemName: "exclamationmark.triangle.fill")
                        .foregroundStyle(Look.warning)
                        .frame(width: 36, height: 36)
                        .background(RoundedRectangle(cornerRadius: Look.Radius.icon,
                                                     style: .continuous).fill(Look.warningSoft))
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(alert.text)
                            .lookFont(.body, .semibold)
                            .foregroundStyle(Look.text)
                        Text(telling ? "Telling your Mac…"
                             : SettingsAccessLog.time(alert.ts) + " · "
                                 + SettingsAccessLog.way(alert.door))
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                    }
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    if security.available {
                        LookVerbButton(verb: LookVerb(
                            id: "mine", title: "That was me", role: .outlined,
                            spoken: "That was me: \(alert.text)") { log.thatWasMe(alert.id) })
                            .fixedSize()
                            .disabled(resting)
                    }
                }
                .opacity(resting ? 0.55 : 1)
                if let words = log.refusals[alert.id] { LookRefused(words: words) }
            }
            .padding(14)
        }
    }

    // MARK: Every refused try

    private var rows: [SettingsAccessLog.Line] {
        let all = SettingsAccessLog.lines(log.report?.entries ?? [],
                                          devices: client.snapshot.devices.devices)
        guard let only = log.only else { return all }
        return all.filter { $0.source == only }
    }

    @ViewBuilder
    private var tries: some View {
        let shown = rows
        let total = log.report?.entries.count ?? 0
        HStack(spacing: 10) {
            SettingsGroupHeading(title: "Every refused try, newest first"
                                     + (total > 0 ? " · \(shown.count)" : ""))
                .settingsMarked(["custom:accessLog"], state: state)
            if log.only != nil {
                SettingsBorderedButton(title: "\(shown.first?.device ?? "One device") only  ×") {
                    log.only = nil
                }
                .fixedSize()
                .accessibilityLabel("Show every device again")
            }
            Spacer(minLength: 0)
            SettingsBorderedButton(title: log.loading ? "Reading…" : "Refresh",
                                   disabled: log.loading) {
                Task { await log.load() }
            }
            .fixedSize()
        }
        switch log.list {
        case .loading:
            LookLoading("Reading the refused tries").frame(maxHeight: .infinity)
        case .failed:
            failure("Dark Army did not answer, so the refused tries could not be read.")
        case .unreported:
            failure("Dark Army has not reported the refused tries yet: it could not open its "
                + "own list.")
        case .nothing:
            older
            LookEmptyPage(symbol: "checkmark.shield", title: "Nothing has been refused.",
                          detail: "Whoever is turned away will be listed here.")
        case .rows:
            older
            if let cut = SettingsAccessLog.cut(total) {
                Text(cut).lookFont(.detail).foregroundStyle(Look.muted)
                    .padding(.horizontal, 6)
            }
            table(shown)
        }
    }

    private func failure(_ words: String) -> some View {
        LookFailed(title: "No list to show", detail: words,
                   retry: { Task { await log.load() } })
            .frame(maxHeight: .infinity)
    }

    @ViewBuilder
    private var older: some View {
        if log.failed, let report = log.report {
            LookRefused(words: SettingsAccessLog.older(report),
                        retry: { Task { await log.load() } })
                .padding(.horizontal, 6)
        }
    }

    private func table(_ shown: [SettingsAccessLog.Line]) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return Table(shown.sorted(using: order), selection: $chosen, sortOrder: $order) {
            TableColumn("Time", value: \.at) { line in
                Text(SettingsAccessLog.time(line.at)).foregroundStyle(Look.muted)
            }
            .width(min: 110, ideal: 150)
            TableColumn("Way in", value: \.way) { line in
                Text(line.way)
            }
            .width(min: 60, ideal: 80)
            TableColumn("Device", value: \.device) { line in
                Text(line.device).fixedSize(horizontal: false, vertical: true)
            }
            .width(min: 90, ideal: 140)
            TableColumn("What happened", value: \.what) { line in
                Text(line.what)
                    .foregroundStyle(line.burst ? Look.danger : Look.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .lookFont(.detail)
        .scrollContentBackground(.hidden)
        .background(shape.fill(Look.card))
        .clipShape(shape)
        .lookContrastEdge(shape)
        .frame(minHeight: 160, maxHeight: .infinity)
        // The table holds the keyboard, and Escape is still the window's.
        .onExitCommand { state.escape() }
        .contextMenu(forSelectionType: String.self) { ids in
            let picked = shown.filter { ids.contains($0.id) }
            if !picked.isEmpty {
                Button("Copy Row") { copy(picked) }
                if let one = picked.first, picked.count == 1 {
                    Button("Show Only This Device") { log.only = one.source }
                }
            }
        }
        .onCopyCommand {
            let picked = shown.filter { chosen.contains($0.id) }
            guard !picked.isEmpty else { return [] }
            return [NSItemProvider(object: Self.text(picked) as NSString)]
        }
    }

    static func text(_ lines: [SettingsAccessLog.Line]) -> String {
        lines.map { $0.copy }.joined(separator: "\n")
    }

    private func copy(_ lines: [SettingsAccessLog.Line]) {
        actions.clipboard.clearContents()
        actions.clipboard.setString(Self.text(lines), forType: .string)
    }
}
