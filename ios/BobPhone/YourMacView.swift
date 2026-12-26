import SwiftUI

/// Your Mac: the connection, the accounts, and Dark Army on that Mac
/// (rebuild, night maintenance, Advanced), on one page
/// (`docs/phone-contract.md`, *Your Mac*). Pushed from the Menu's row and from
/// the Dashboard's Mac row. It asks the Mac for nothing of its own: every
/// figure is off the check-in already held.
struct YourMacView: View {
    @ObservedObject var client: PhoneClient
    /// A page a link asked for: `maintenance`, `advanced`, `""` for this one,
    /// `nil` for no request. Taken once.
    @Binding var part: String?
    /// True from the Dashboard, where no Menu section names the screen.
    var reports = false
    @ObservedObject private var away: AwayState = .shared
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @State private var page: Page?

    private enum Page: String, Identifiable {
        case machine, maintenance, advanced
        var id: String { rawValue }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                connection
                if AccountsScreen.listed(client.snapshot.accounts) {
                    MacHeading(words: "Accounts")
                    AccountsCard(client: client)
                }
                MacHeading(words: "Dark Army on this Mac")
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        RebuildRow(client: client)
                        MacDivider()
                        maintenanceRow
                        MacDivider()
                        LookRow(symbol: "flag", title: "Advanced",
                                detail: "Switches, accounts and diagnostics",
                                opens: { page = .advanced })
                    }
                }
            }
            .padding(Look.Size.edge)
            .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "Your Mac")
        }, bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .navigationDestination(item: $page) { destination($0) }
        .onAppear {
            if reports { PhoneAnalytics.shared.pushOverlay("menu_your_mac") }
            takePart()
        }
        .onDisappear {
            if reports { PhoneAnalytics.shared.popOverlay("menu_your_mac") }
        }
        .onChange(of: part) { takePart() }
    }

    /// The page a link named, pushed once this one has appeared: never two
    /// pushes in one update.
    private func takePart() {
        guard let want = part else { return }
        part = nil
        Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(350))
            page = Page(rawValue: want)
        }
    }

    @ViewBuilder
    private func destination(_ page: Page) -> some View {
        switch page {
        case .machine:
            MacNowView(client: client)
        case .maintenance:
            if MaintenanceRules.lit(
                supported: client.snapshot.board.maintenanceSupported,
                section: client.snapshot.maintenance) {
                MaintenanceView(client: client)
            } else {
                FetchedNotYet(title: "Night chores", page: "Night maintenance",
                              client: client)
                    .background(SwipeBackKeeper())
            }
        case .advanced:
            AdvancedPage(client: client)
        }
    }

    // MARK: - the connection

    private var connection: some View {
        ClockReader(clock: client.clock) {
            // "Last heard" is time passing, which publishes nothing.
            TimelineView(.periodic(from: .now, by: 2)) { context in
                connectionCard(at: context.date)
            }
        }
    }

    private func connectionCard(at now: Date) -> some View {
        let isAway = client.via == .relay
        let silent = LinkStanding.at(now, status: client.status,
                                     lastHeard: client.lastHeard, away: isAway) != .fine
        let unpaired = client.status == .unpaired
        let title = YourMacRules.title(silent: silent, away: isAway, unpaired: unpaired)
        let detail = YourMacRules.detail(
            silent: silent, unpaired: unpaired,
            lastHeard: client.lastHeard?.timeIntervalSince1970,
            now: now.timeIntervalSince1970,
            facts: DashboardRules.macFacts(client.snapshot),
            leaseAhead: away.leaseExpiresAt > now.timeIntervalSince1970)
        return LookCard {
            LookRow(symbol: "desktopcomputer", title: title, detail: detail,
                    opens: { page = .machine },
                    tone: silent || unpaired ? .warning : .good)
        }
    }

    // MARK: - night maintenance

    private var maintenanceLit: Bool {
        MaintenanceRules.lit(supported: client.snapshot.board.maintenanceSupported,
                             section: client.snapshot.maintenance)
    }

    private var maintenanceOn: Bool {
        if let want = client.settlingPreferences[MaintenanceSection.masterKey] {
            return want == "on"
        }
        return client.snapshot.maintenance.enabled
    }

    private var maintenanceLine: String {
        guard maintenanceLit else { return "Not on this Mac yet" }
        if let mark = client.queueMark(for: MaintenanceSection.masterKey) { return mark }
        guard maintenanceOn else { return "Off" }
        let chores = client.snapshot.maintenance.chores
        let on = chores.filter(\.enabled).count
        return "On, \(on) of \(chores.count) chores"
    }

    /// Two controls: the row opens the page, the switch beside it flips the
    /// schedule. A tap on the row never flips it.
    private var maintenanceRow: some View {
        VStack(alignment: .leading, spacing: 4) {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                          spacing: Look.Size.gap) {
                DecryptButton { page = .maintenance } label: {
                    MacRowFace(symbol: "moon.stars", title: "Night maintenance",
                               detail: maintenanceLine)
                }
                .buttonStyle(.plain)
                .accessibilityHint("Opens")
                if maintenanceLit {
                    Toggle(MaintenanceRules.masterLabel, isOn: Binding(
                        get: { maintenanceOn }, set: { switchMaintenance($0) }))
                        .labelsHidden()
                        .accessibilityLabel(MaintenanceRules.masterLabel)
                        .tint(Look.accent)
                        .disabled(!client.snapshot.board.maintenanceWritable)
                }
            }
            MacPressNote(client: client, key: MaintenanceSection.masterKey)
        }
    }

    private func switchMaintenance(_ on: Bool) {
        let want = on ? "on" : "off"
        let key = MaintenanceSection.masterKey
        Task { @MainActor in
            let result = await client.enqueue(action: PhoneActions.setMaintenance,
                                              fields: ["enabled": want], scope: key)
            if result.ok {
                client.beginSettlingPreference(key, want: want)
            } else if !result.detail.isEmpty {
                client.notePipeline(key, result.detail)
            }
        }
    }
}

/// The rarely used switches: the projects' flags, the account switch points
/// and the access log.
struct AdvancedPage: View {
    @ObservedObject var client: PhoneClient
    @Environment(\.dismiss) private var dismiss
    @State private var showingLog = false
    @State private var showingConnection = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                MacHeading(words: "Switches of your projects")
                FlagRows(client: client)
                if AccountsScreen.published(client.snapshot.accounts) {
                    MacHeading(words: "Accounts")
                    AccountDials(client: client)
                }
                MacHeading(words: "Diagnostics")
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        LookRow(symbol: "antenna.radiowaves.left.and.right",
                                title: "Connection details",
                                detail: "Address, route and link timing",
                                opens: { showingConnection = true })
                        if client.snapshot.board.accessLogSupported {
                            MacDivider()
                            LookRow(symbol: "checkmark.shield", title: "Access log",
                                    detail: "Attempts your Mac refused",
                                    opens: { showingLog = true })
                        }
                    }
                }
            }
            .padding(Look.Size.edge)
            .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "Advanced", detail: "Your Mac")
        }, bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .navigationDestination(isPresented: $showingLog) {
            AccessLogView(client: client)
        }
        .navigationDestination(isPresented: $showingConnection) {
            ConnectionDetailsPage(client: client,
                                  facts: client.connectionFacts)
        }
    }
}

extension DashboardRules {
    /// The Mac's own facts in one line, the Dashboard row's words.
    static func macFacts(_ snapshot: Snapshot) -> String {
        let vitals = snapshot.vitals
        let power = snapshot.power
        return mac(online: vitals.available ? vitals.online : nil,
                   cpu: vitals.available ? vitals.cpuPct : nil,
                   ram: vitals.available ? vitals.ramPct : nil,
                   battery: power.available && power.present ? power.percent : nil,
                   source: power.available && power.present ? power.source : "")?.detail ?? ""
    }
}

// MARK: - the pieces these pages share

struct MacHeading: View {
    let words: String

    var body: some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
            .padding(.horizontal, 6)
    }
}

struct MacDivider: View {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        Rectangle().fill(Look.line).frame(height: 1)
            .padding(.leading, dynamicTypeSize.isAccessibilitySize
                     ? 0 : LookRow.iconSide + Look.Size.gap)
            .accessibilityHidden(true)
    }
}

/// `LookRow`'s face without its chevron or its press, for a row that stands
/// beside a switch or a button. At the largest text the icon takes its own
/// line.
struct MacRowFace: View {
    let symbol: String
    let title: String
    let detail: String
    var tone: LookColor = Look.accent
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
            MacIcon(symbol: symbol, tone: tone)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !detail.isEmpty {
                    Text(detail)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

struct MacIcon: View {
    let symbol: String
    var tone: LookColor = Look.accent

    var body: some View {
        Image(systemName: symbol)
            .accessibilityHidden(true)
            .lookFont(.body, .semibold)
            .foregroundStyle(tone)
            .padding(4)
            .frame(minWidth: LookRow.iconSide, minHeight: LookRow.iconSide)
            .background(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                .fill(Look.accentSoft))
    }
}

/// The Mac's words about one control's last press, under the row pressed,
/// until that control is pressed again.
struct MacPressNote: View {
    @ObservedObject var client: PhoneClient
    let key: String

    var body: some View {
        if let text = AccountsScreen.notice(queue: client.queueNote(for: key)?.text,
                                            local: client.pipelineNotices[key]) {
            Text(text)
                .lookFont(.detail)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
                .onAppear { client.readQueueNote(for: key) }
                .onChange(of: text) { _, _ in client.readQueueNote(for: key) }
        }
    }
}
