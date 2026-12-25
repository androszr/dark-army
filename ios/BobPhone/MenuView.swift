import SwiftUI
import WebKit

/// The menu's sections, in the order the grid draws them. Raw values are the
/// words a deep link and an older draft use: `usage` was a tab of its own
/// until the menu gathered it, so `bobphone://usage` (the widget's meter)
/// still names it. Usage has since left the grid for the top bar's ring
/// (`UsageSheet`): the case stays only so the old word still parses, and a
/// link naming it opens the sheet. Comm has a tile again since the Chief
/// Agent took its place in the tab bar (20 Dec 2026).
/// Review and Worktrees have no section; a link still naming either lands
/// on the tab that holds what it named (`PhoneTab.retired`).
enum MenuSection: String, CaseIterable, Hashable, Identifiable {
    // `case rebuild` (raw value `rebuild`) is Rebuild & restart's tile, kept in
    // the one list below so the grid's order and every pin on it stay a single line.
    case usage, history, scouting, checks, plans, rebuild, designSystem, terminals, files, flags, autopilot, accounts
    // Appended after `accounts`, so the pinned order of the earlier
    // tiles holds.
    case maintenance
    // Appended after `maintenance`: Magpie on the phone.
    case magpie
    // Appended after `magpie`: Comm left the tab bar for the Chief Agent
    // (20 Dec 2026) and lives here.
    case comm
    // Appended after `comm`: the fleet activity map on the phone.
    case map
    // Appended after `map`: Fleet left the tab bar (21 Dec 2026) and lives here.
    case fleet
    // Appended after `fleet`: one page for the Mac. `accounts`, `rebuild`,
    // `maintenance` and `flags` stay as words and land on it
    // (`PhoneLanding.moved`).
    case yourMac

    var id: String { rawValue }

    /// The rows the Menu may draw: every section but Usage, which is the
    /// Dashboard's sheet, Design system, which lives behind Settings (a
    /// reference page, not a daily destination), and Fleet, which is the
    /// Agents tab. The Menu then hides any of these the Mac does not light
    /// (`MenuView.visible`) — a dim row that opens a "not yet" page is a
    /// promise the phone cannot keep, so it is simply absent.
    static var onGrid: [MenuSection] {
        allCases.filter { $0 != .usage && $0 != .designSystem && $0 != .fleet }
    }

    /// One plain line on what is inside. No live counts.
    var detail: String {
        switch self {
        case .usage: return "Limits and what spends them"
        case .history: return "What got done, week by week"
        case .scouting: return "Ideas from articles you shared"
        case .checks: return "Things only you can check"
        case .plans: return "Plans, reports and notes"
        case .rebuild: return "Build Dark Army again and reopen it"
        case .designSystem: return "Colours, type and controls"
        case .terminals: return "Open terminals on your Mac"
        case .files: return "Each project's changed files"
        case .flags: return "Feature switches by project"
        case .autopilot: return "Goals Dark Army is working through"
        case .accounts: return "Claude accounts and hand-off"
        case .maintenance: return "Chores Dark Army runs on a schedule"
        case .magpie: return "Send a link or ask a question"
        case .comm: return "Talk to Lead Agents"
        case .map: return "Who is working on what"
        case .fleet: return "Every agent"
        case .yourMac: return "Connection, accounts and Dark Army"
        }
    }

    /// The tile's name, and the pushed screen's title.
    var title: String {
        switch self {
        case .usage: return "Usage"
        case .history: return "History"
        case .scouting: return "Ideas to borrow"
        case .checks: return "Checks for you"
        case .plans: return "Library"
        case .rebuild: return "Rebuild & restart"
        case .designSystem: return "Design system"
        case .terminals: return "Terminals"
        case .files: return "Files"
        case .flags: return "Flags"
        case .autopilot: return "Goals"
        case .accounts: return "Accounts"
        case .maintenance: return "Maintenance"
        case .magpie: return "Magpie"
        case .comm: return "Comm"
        case .map: return "Map"
        case .fleet: return "Fleet"
        case .yourMac: return "Your Mac"
        }
    }

    var symbol: String {
        switch self {
        case .usage: return "chart.bar"
        case .history: return "calendar"
        case .scouting: return "binoculars"
        case .checks: return "checklist"
        case .plans: return "doc.text"
        case .rebuild: return "arrow.triangle.2.circlepath"
        case .designSystem: return "square.grid.2x2"
        case .terminals: return "terminal"
        case .files: return "doc.text.below.ecg"
        case .flags: return "flag"
        case .autopilot: return "airplane"
        case .accounts: return "person.2.circle"
        case .maintenance: return "moon.stars"
        case .magpie: return "bird"
        case .comm: return "text.bubble"
        case .map: return "map"
        case .fleet: return "list.bullet"
        case .yourMac: return "desktopcomputer"
        }
    }

    /// `built` is what a tile is against a Mac that says nothing. History,
    /// Scouting, Manual checks and Plans have their screens, but each needs
    /// a Mac that serves its read; against an older one the tile opens a
    /// page that says so, never an empty screen that looks like "none". They
    /// light through `lit(scoutReports:manualChecks:plans:historyWeek:)`.
    var built: Bool {
        switch self {
        case .usage, .designSystem, .terminals, .comm, .fleet, .yourMac: return true
        case .scouting, .checks, .plans, .history, .rebuild: return false
        case .files: return false
        case .flags: return false
        case .autopilot: return false
        case .accounts: return false
        case .maintenance: return false
        case .magpie: return false
        case .map: return false
        }
    }

    /// Whether the tile is lit and opens its screen against this Mac:
    /// Scouting once the Mac lists its scout reports
    /// (`Board.scoutReportsSupported`), Manual checks once it serves the
    /// Checks section (`Board.manualChecksSupported`), Plans once it lists
    /// its projects' plans (`Board.plansSupported`), History once it serves
    /// the week (`Board.historyWeekSupported`), Rebuild & restart once the
    /// Mac says it can rebuild and the phone is home or the Mac offers it
    /// away (`RebuildRules.offered`), Flags once the Mac publishes its flags
    /// section (`FlagsScreen.published`), every other section as `built`.
    func lit(scoutReports: Bool, manualChecks: Bool = false,
             plans: Bool = false, historyWeek: Bool = false,
             rebuild: Bool = false, files: Bool = false,
             flags: Bool = false, autopilot: Bool = false,
             accounts: Bool = false, maintenance: Bool = false,
             magpie: Bool = false, fleetMap: Bool = false) -> Bool {
        switch self {
        case .map: return fleetMap
        case .magpie: return magpie
        case .maintenance: return maintenance
        case .accounts: return accounts
        case .autopilot: return autopilot
        case .files: return files
        case .flags: return flags
        case .scouting: return scoutReports
        case .checks: return manualChecks
        case .plans: return plans
        case .history: return historyWeek
        case .rebuild: return rebuild
        default: return built
        }
    }
}

/// The Menu: the page behind the mask, pushed on the tab in front. A plain
/// headline over a short list of places in three groups, each row with a line
/// about its state; Your Mac, Settings and the Classic look switch last
/// (`MenuRules`). A row this Mac does not light is absent, never dimmed. A row
/// pushes its section onto the same stack; the mask closes the Menu.
struct MenuView: View {
    @ObservedObject var client: PhoneClient
    @ObservedObject var pairing: PairingStore
    @ObservedObject var outbox: OutboxStore
    let onForget: () -> Void
    /// Held by `ContentView`, so a link can open a section.
    @Binding var open: MenuSection?
    /// Settings, pushed from here.
    @Binding var settings: Bool
    /// The tab in front, and the one the Menu stands on.
    @Binding var front: PhoneTab
    let host: PhoneTab
    let close: () -> Void
    /// The page under Your Mac a link asked for.
    var part: Binding<String?> = .constant(nil)

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @AppStorage("look.classic") private var classicLook = false

    private func lit(_ section: MenuSection) -> Bool {
        section.lit(
            scoutReports: client.snapshot.board.scoutReportsSupported,
            manualChecks: client.snapshot.board.manualChecksSupported,
            plans: client.snapshot.board.plansSupported
                || client.snapshot.board.scoutReportsSupported
                || client.snapshot.board.knowledgeSupported,
            historyWeek: client.snapshot.board.historyWeekSupported,
            autopilot: client.snapshot.board.autopilotSupported,
            magpie: client.snapshot.magpie.supported,
            fleetMap: client.snapshot.fleetActivity.available)
    }

    /// The rows' facts, from what the phone already holds: the Menu asks the
    /// Mac for nothing.
    private func facts(at now: Date) -> MenuRules.Facts {
        let board = client.snapshot.board
        let isAway = client.via == .relay
        let silent = LinkStanding.at(now, status: client.status,
                                     lastHeard: client.lastHeard, away: isAway) != .fine
        var f = MenuRules.Facts(macLine: YourMacRules.row(
            silent: silent, unpaired: client.status == .unpaired, away: isAway,
            asOf: (client.lastHeard ?? client.pictureAsOf)?.timeIntervalSince1970 ?? 0,
            now: now.timeIntervalSince1970,
            rebuilding: client.snapshot.rebuild.rebuilding
                || client.snapshot.rebuild.restarting))
        f.library = lit(.plans)
        f.waitingPlans = LibraryRules.waiting(in: board).count
        f.goals = lit(.autopilot)
        f.runningGoals = LibraryRules.runningGoals(in: board).count
        f.checks = lit(.checks)
        f.openChecks = client.decisionItems.filter { $0.wire == .manualCheck }.count
        f.magpie = lit(.magpie)
        f.lastLinkAt = f.magpie ? client.magpieRecent.map(\.time).max() : nil
        f.history = lit(.history)
        f.weekCards = client.heldHistoryWeek()?.cards.count
        f.ideas = lit(.scouting)
        f.ideasLine = MenuSection.scouting.detail
        f.terminals = lit(.terminals)
        f.terminalsLine = MenuSection.terminals.detail
        f.map = lit(.map)
        f.mapLine = MenuSection.map.detail
        f.comm = lit(.comm)
        f.commLine = MenuSection.comm.detail
        return f
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text("Menu")
                    .lookFont(.headline)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                    .padding(.horizontal, 6)
                ClockReader(clock: client.clock) {
                    // The Mac row's age is time passing, which publishes nothing.
                    TimelineView(.periodic(from: .now, by: 5)) { context in
                        rows(at: context.date)
                    }
                }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.bottom, Look.Size.gap)
            .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .background(Look.canvas)
        .decryptSurface("MenuView")
        .modifier(PhoneTopBar(tab: host, pushes: .menu, client: client, outbox: outbox,
                              pairing: pairing, onForget: onForget, onMask: close))
        .toolbar(.hidden, for: .navigationBar)
        .safeAreaInset(edge: .bottom) {
            if client.status == .unpaired {
                UnpairedBanner(message: client.lastError.isEmpty
                               ? "no longer paired" : client.lastError,
                               onPairAgain: onForget)
            }
        }
        .navigationDestination(item: $open) { section in
            MenuSectionScreen(section: section, client: client,
                              selected: front == host && open == section, part: part)
        }
        .navigationDestination(isPresented: $settings) {
            ProfileView(client: client, pairing: pairing,
                        receipts: client.receipts, onForget: onForget)
        }
    }

    private func rows(at now: Date) -> some View {
        let groups = MenuRules.groups(
            facts(at: now), sections: Set(MenuSection.allCases.map(\.rawValue)),
            now: now.timeIntervalSince1970)
        return VStack(alignment: .leading, spacing: Look.Size.gap) {
            ForEach(groups, id: \.first?.id) { items in
                LookCard {
                    VStack(spacing: 0) {
                        ForEach(items) { item in
                            if item.id != items.first?.id { MacDivider() }
                            row(item)
                        }
                        if items.contains(where: { $0.id == "settings" }) {
                            MacDivider()
                            classicLookRow
                        }
                    }
                }
            }
        }
    }

    private func row(_ item: MenuRules.Item) -> some View {
        let section = MenuSection(rawValue: item.id)
        return LookRow(symbol: section?.symbol ?? "gearshape", title: item.title,
                       detail: item.line) {
            if let section { open = section } else { settings = true }
        }
    }

    /// The phone's own look switch (`look.classic`, off by default): on, every
    /// glass call draws the opaque look from before Liquid Glass.
    private var classicLookRow: some View {
        Toggle(isOn: $classicLook) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Classic look")
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text("The opaque look from before Liquid Glass. Older iOS always uses it.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .tint(Look.accent)
        .padding(.vertical, 8)
        .accessibilityHint("Switches off Liquid Glass")
    }
}

/// One section, pushed from the menu, with the system bar and its back
/// button unless the page draws its own. Each title is a literal
/// (`test_phone_text_in_full`).
struct MenuSectionScreen: View {
    let section: MenuSection
    @ObservedObject var client: PhoneClient
    let selected: Bool
    /// The page under Your Mac a link asked for.
    var part: Binding<String?> = .constant(nil)

    /// A section whose page draws its own bar (the Library, Ideas to borrow,
    /// Goals, Changes, Your Mac), its "not here yet" page included.
    private var ownBar: Bool {
        switch section {
        case .plans, .scouting, .autopilot, .files: return true
        case .yourMac, .accounts, .rebuild, .maintenance, .flags: return true
        case .history: return !client.snapshot.board.historyWeekSupported
        case .checks: return !client.snapshot.board.manualChecksSupported
        case .map: return !client.snapshot.fleetActivity.available
        default: return false
        }
    }

    var body: some View {
        if ownBar {
            content
                .tint(Look.accent)
        } else {
            content
                .background(Theme.bg)
                .overlay(ScanlineOverlay())
                .navigationBarTitleDisplayMode(.inline)
                .toolbar(.visible, for: .navigationBar)
                .toolbarBackground(Theme.bar, for: .navigationBar)
                .toolbarBackground(.visible, for: .navigationBar)
                .tint(Theme.phosphor)
        }
    }

    @ViewBuilder
    private var content: some View {
        switch section {
        case .usage:
            // Unreachable from the grid and from a link; kept only because
            // the case still parses the old word. It points at the ring.
            LookEmptyPage(symbol: "gauge.with.needle", title: "Usage",
                          detail: "Usage is on the Dashboard, in the limits box.")
                .background(Look.canvas)
                .navigationTitle("usage")
        case .history:
            // The week only against a Mac that serves it; an older Mac keeps
            // the page that says so rather than an empty screen.
            if client.snapshot.board.historyWeekSupported {
                HistoryWeekView(client: client)
                    .navigationTitle("history")
            } else {
                FetchedNotYet(title: "History's figures", page: "History",
                              client: client)
                    .background(SwipeBackKeeper())
            }
        case .scouting:
            // The ideas where the Mac serves them, else the reports in the
            // Library; an older Mac keeps the page that says so.
            if client.snapshot.board.scoutingSupported {
                ScoutingScreen(client: client)
            } else if client.snapshot.board.scoutReportsSupported {
                LibraryView(client: client, part: .reports)
            } else {
                FetchedNotYet(title: "Ideas", page: "Ideas to borrow",
                              client: client)
                    .navigationTitle("ideas")
            }
        case .autopilot:
            // The goals only against a Mac that serves them.
            if client.snapshot.board.autopilotSupported {
                AutopilotView(client: client)
            } else {
                FetchedNotYet(title: "Goals", page: "Goals",
                              client: client)
                    .navigationTitle("goals")
            }
        case .checks:
            // The list only against a Mac that serves it, Scouting's rule.
            if client.snapshot.board.manualChecksSupported {
                ManualChecksView(client: client)
                    .navigationTitle("manual checks")
            } else {
                FetchedNotYet(title: "Manual checks", page: "Checks for you",
                              client: client)
                    .background(SwipeBackKeeper())
            }
        case .plans:
            // The Library, against a Mac that serves any of its three parts.
            if client.snapshot.board.plansSupported
                || client.snapshot.board.scoutReportsSupported
                || client.snapshot.board.knowledgeSupported {
                LibraryView(client: client)
            } else {
                FetchedNotYet(title: "Plans", page: "Library",
                              client: client)
                    .navigationTitle("library")
            }
        case .yourMac, .accounts, .rebuild, .maintenance, .flags:
            // The four old pages' words all open Your Mac.
            YourMacView(client: client, part: part)
        case .designSystem:
            SignalWorkshopPhone()
                .navigationTitle("Design system")
        case .terminals:
            TerminalsView(client: client)
                .navigationTitle("terminals")
        case .comm:
            // Lead Agents' conversation, as the Comm tab drew it.
            CommView(client: client, selected: selected)
                .navigationTitle("comm")
        case .files:
            if client.snapshot.board.projectGitSupported {
                ProjectChangesEntry(client: client)
            } else {
                FetchedNotYet(title: "Changes", page: "Changes",
                              client: client)
                    .navigationTitle("changes")
            }
        case .map:
            // The org chart of the factory, read-only; an older Mac that
            // publishes no section keeps the page that says so.
            if client.snapshot.fleetActivity.available {
                FleetMapScreen(client: client, selected: selected)
                    .navigationTitle("map")
            } else {
                FetchedNotYet(title: "The Map's figures", page: "Map",
                              client: client)
                    .background(SwipeBackKeeper())
            }
        case .fleet:
            FleetView(client: client)
                .navigationTitle("fleet")
        case .magpie:
            // The screen itself says why an unsupported, missing or
            // switched-off Magpie is not usable.
            MagpieScreen(client: client)
        }
    }
}

/// Bundled local HTML only. The workshop has no native bridge or daemon client.
private struct SignalWorkshopPhone: UIViewRepresentable {
    func makeCoordinator() -> Guard { Guard() }

    func makeUIView(context: Context) -> WKWebView {
        let web = WKWebView(frame: .zero)
        web.navigationDelegate = context.coordinator
        if let folder = Bundle.main.url(forResource: "workshop", withExtension: nil) {
            let root = folder.standardizedFileURL
            context.coordinator.root = root
            web.loadFileURL(root.appendingPathComponent("index.html"),
                            allowingReadAccessTo: root)
        }
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {}

    final class Guard: NSObject, WKNavigationDelegate {
        var root: URL?
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let root, let url = action.request.url,
                  action.targetFrame != nil, url.isFileURL,
                  url.standardizedFileURL.path.hasPrefix(root.path + "/") else {
                decisionHandler(.cancel)
                return
            }
            decisionHandler(.allow)
        }
    }
}
