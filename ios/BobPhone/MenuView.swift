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

    var id: String { rawValue }

    /// The tiles the grid may draw: every section but Usage, which the top
    /// bar's ring opens as a sheet on every tab, and Design system, which
    /// lives behind Profile (a reference page, not a daily destination).
    /// The grid then hides any of these the Mac does not light
    /// (`MenuView.visible`) — a dim tile that opens a "not yet" page is a
    /// promise the phone cannot keep, so it is simply absent.
    static var onGrid: [MenuSection] { allCases.filter { $0 != .usage && $0 != .designSystem } }

    /// The tile's name, and the pushed screen's title.
    var title: String {
        switch self {
        case .usage: return "Usage"
        case .history: return "History"
        case .scouting: return "Scouting"
        case .checks: return "Manual checks"
        case .plans: return "Plans"
        case .rebuild: return "Rebuild & restart"
        case .designSystem: return "Design system"
        case .terminals: return "Terminals"
        case .files: return "Files"
        case .flags: return "Flags"
        case .autopilot: return "Autopilot"
        case .accounts: return "Accounts"
        case .maintenance: return "Maintenance"
        case .magpie: return "Magpie"
        case .comm: return "Comm"
        case .map: return "Map"
        case .fleet: return "Fleet"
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
        }
    }

    /// `built` is what a tile is against a Mac that says nothing. History,
    /// Scouting, Manual checks and Plans have their screens, but each needs
    /// a Mac that serves its read; against an older one the tile opens a
    /// page that says so, never an empty screen that looks like "none". They
    /// light through `lit(scoutReports:manualChecks:plans:historyWeek:)`.
    var built: Bool {
        switch self {
        case .usage, .designSystem, .terminals, .comm, .fleet: return true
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

/// The Menu tab: a grid of sections, two across, each an icon over its
/// name. Only the sections this Mac lights are drawn; an unavailable one is
/// hidden, never dimmed. A tile pushes its section onto this tab's own
/// stack, so the system back button returns to the grid.
///
/// The destination is registered on the scroll view, never inside the lazy
/// grid — a `navigationDestination` inside a lazy container is the
/// documented failure mode of this API.
struct MenuView: View {
    @ObservedObject var client: PhoneClient
    /// Held by `ContentView`, so a deep link (`bobphone://usage`) can open a
    /// section and so Comm knows when it is the screen in front.
    @Binding var open: MenuSection?
    /// Whether the Menu tab is the one showing.
    let selected: Bool

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @AppStorage("look.classic") private var classicLook = false
    @AppStorage("voice.speakReplies") private var speakReplies = false

    /// Two across at every text size: a half-width tile holds "Rebuild &
    /// restart" on one line at the default size and wraps cleanly at an
    /// accessibility size, where four across never could.
    private var columns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: 10, alignment: .top),
              count: 2)
    }

    /// The grid's tiles: `onGrid` less every section this Mac does not
    /// light. Hidden, not dimmed — a link naming one still lands on its
    /// page, which says what the Mac lacks.
    private var visible: [MenuSection] {
        MenuSection.onGrid.filter(lit)
    }

    private func lit(_ section: MenuSection) -> Bool {
        section.lit(
            scoutReports: client.snapshot.board.scoutReportsSupported,
            manualChecks: client.snapshot.board.manualChecksSupported,
            plans: client.snapshot.board.plansSupported,
            historyWeek: client.snapshot.board.historyWeekSupported,
            rebuild: RebuildRules.offered(
                section: client.snapshot.rebuild,
                away: client.via == .relay,
                awayAllowed: client.snapshot.board.rebuildAwaySupported),
            files: client.snapshot.board.projectGitSupported,
            flags: FlagsScreen.published(client.snapshot.flags),
            autopilot: client.snapshot.board.autopilotSupported,
            accounts: AccountsScreen.published(client.snapshot.accounts),
            maintenance: MaintenanceRules.lit(
                supported: client.snapshot.board.maintenanceSupported,
                section: client.snapshot.maintenance),
            magpie: client.snapshot.magpie.supported,
            fleetMap: client.snapshot.fleetActivity.available)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                PromptLine(path: "~/menu")
                LazyVGrid(columns: columns, spacing: 10) {
                    ForEach(visible) { section in
                        tile(section)
                    }
                }
                classicLookRow
                speakRepliesRow
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Theme.bg)
        .decryptSurface("MenuView")
        .navigationDestination(item: $open) { section in
            MenuSectionScreen(section: section, client: client,
                              selected: selected && open == section)
        }
    }

    /// The phone's own look switch (`look.classic`, off by default): on, every
    /// glass call draws the opaque Signal look from before Liquid Glass.
    private var classicLookRow: some View {
        Toggle(isOn: $classicLook) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Classic look")
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(Theme.text)
                Text("The opaque look from before Liquid Glass. Older iOS always uses it.")
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .tint(Theme.phosphor)
        .padding(.vertical, 10)
        .padding(.horizontal, 12)
        .background(Theme.card)
        .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .stroke(Theme.control, lineWidth: 1))
        .accessibilityHint("Switches off Liquid Glass")
    }

    /// The phone's own switch for hearing the Chief Agent's replies
    /// (`voice.speakReplies`, off by default, this device only).
    private var speakRepliesRow: some View {
        Toggle(isOn: $speakReplies) {
            VStack(alignment: .leading, spacing: 2) {
                Text(CommChat.speakTitle)
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(Theme.text)
                Text(CommChat.speakHint)
                    .font(Theme.Text.meta.prose())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .tint(Theme.phosphor)
        .padding(.vertical, 10)
        .padding(.horizontal, 12)
        .background(Theme.card)
        .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .stroke(Theme.control, lineWidth: 1))
        .onChange(of: speakReplies) { _, on in
            if !on { ReplySpeaker.shared.stop(.stopped) }
        }
    }

    private func tile(_ section: MenuSection) -> some View {
        DecryptButton(action: { open = section }) {
            VStack(spacing: 8) {
                Image(systemName: section.symbol)
                    .font(Theme.mono(22))
                    .frame(height: 28)
                    .accessibilityHidden(true)
                Text(section.title)
                    .font(Theme.Text.body.prose(.medium))
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .foregroundStyle(Theme.phosphor)
            .padding(.vertical, 12)
            .padding(.horizontal, 4)
            .frame(maxWidth: .infinity, minHeight: 88)
            .background(Theme.card)
            .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
                .stroke(Theme.control, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(section.title)
        .accessibilityHint("Opens \(section.title)")
        .accessibilityAddTraits(.isButton)
    }
}

/// One section, pushed from the menu, with the system bar and its back
/// button. Each title is a literal (`test_phone_text_in_full`).
struct MenuSectionScreen: View {
    let section: MenuSection
    @ObservedObject var client: PhoneClient
    let selected: Bool

    var body: some View {
        content
            .background(Theme.bg)
            .overlay(ScanlineOverlay())
            .navigationBarTitleDisplayMode(.inline)
            .toolbar(.visible, for: .navigationBar)
            .toolbarBackground(Theme.bar, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .tint(Theme.phosphor)
    }

    @ViewBuilder
    private var content: some View {
        switch section {
        case .usage:
            // Unreachable from the grid and from a link; kept only because
            // the case still parses the old word. It points at the ring.
            MenuNotYet(path: "~/usage",
                       sentence: "Usage lives behind the ring at the top right of every tab.")
                .navigationTitle("usage")
        case .history:
            // The week only against a Mac that serves it; an older Mac keeps
            // the page that says so rather than an empty screen.
            if client.snapshot.board.historyWeekSupported {
                HistoryWeekView(client: client)
                    .navigationTitle("history")
            } else {
                MenuNotYet(path: "~/history",
                           sentence: "History opens here once the Mac's Dark Army serves the week.")
                    .navigationTitle("history")
            }
        case .scouting:
            // The list only against a Mac that serves it; an older Mac keeps
            // the page that says so rather than an empty list.
            if client.snapshot.board.scoutReportsSupported {
                // The ideas first where the Mac serves them, the reports
                // alone otherwise (`ScoutingScreen`).
                ScoutingScreen(client: client)
            } else {
                MenuNotYet(path: "~/scouting",
                           sentence: "Scout reports open here once the Mac's Dark Army lists them.")
                    .navigationTitle("scouting")
            }
        case .autopilot:
            // The goals only against a Mac that serves them, Scouting's rule.
            if client.snapshot.board.autopilotSupported {
                AutopilotView(client: client)
            } else {
                MenuNotYet(path: "~/autopilot",
                           sentence: "Autopilot opens here once the Mac's Dark Army lists its goals.")
                    .navigationTitle("autopilot")
            }
        case .checks:
            // The list only against a Mac that serves it, Scouting's rule.
            if client.snapshot.board.manualChecksSupported {
                ManualChecksView(client: client)
                    .navigationTitle("manual checks")
            } else {
                MenuNotYet(path: "~/checks",
                           sentence: "Manual checks open here once the Mac's Dark Army lists them.")
                    .navigationTitle("manual checks")
            }
        case .plans:
            // The list only against a Mac that serves it, Scouting's rule.
            if client.snapshot.board.plansSupported {
                PlansView(client: client)
            } else {
                MenuNotYet(path: "~/plans",
                           sentence: "Plans open here once the Mac's Dark Army lists them.")
                    .navigationTitle("plans")
            }
        case .rebuild:
            // Only against a Mac that publishes the section; an older Mac
            // keeps the page that says so.
            if client.snapshot.rebuild.available {
                RebuildView(client: client)
                    .navigationTitle("rebuild")
            } else {
                MenuNotYet(path: "~/rebuild",
                           sentence: "Rebuild & restart opens here once the Mac's Dark Army can rebuild from a source checkout.")
                    .navigationTitle("rebuild")
            }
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
                ProjectGitView(client: client)
                    .navigationTitle("files")
            } else {
                MenuNotYet(path: "~/files",
                           sentence: "Files open here once the Mac's Dark Army serves a project's git.")
                    .navigationTitle("files")
            }
        case .accounts:
            // The page only against a Mac that publishes the section with
            // more than Main on; an older Mac keeps the page that says so.
            if AccountsScreen.published(client.snapshot.accounts) {
                AccountsView(client: client)
                    .navigationTitle("accounts")
            } else {
                MenuNotYet(path: "~/accounts",
                           sentence: "Accounts open here once the Mac's Dark Army has more than one Claude account switched on.")
                    .navigationTitle("accounts")
            }
        case .flags:
            if FlagsScreen.published(client.snapshot.flags) {
                FlagsView(client: client)
                    .navigationTitle("flags")
            } else {
                MenuNotYet(path: "~/flags",
                           sentence: "Flags open here once the Mac's Dark Army publishes its feature flags.")
                    .navigationTitle("flags")
            }
        case .maintenance:
            // Only against a Mac that publishes the section; an older Mac
            // keeps the page that says so.
            if MaintenanceRules.lit(
                supported: client.snapshot.board.maintenanceSupported,
                section: client.snapshot.maintenance) {
                MaintenanceView(client: client)
            } else {
                MenuNotYet(path: "~/maintenance",
                           sentence: MaintenanceRules.unsupportedLine)
                    .navigationTitle("maintenance")
            }
        case .map:
            // The org chart of the factory, read-only; an older Mac that
            // publishes no section keeps the page that says so.
            if client.snapshot.fleetActivity.available {
                FleetMapScreen(client: client, selected: selected)
                    .navigationTitle("map")
            } else {
                MenuNotYet(path: "~/map",
                           sentence: "The map opens here once the Mac's Dark Army publishes its fleet activity.")
                    .navigationTitle("map")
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

/// The page behind a tile whose screen is not built yet: it says so, rather
/// than drawing an empty list that reads as "nothing here".
private struct MenuNotYet: View {
    let path: String
    let sentence: String

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                PromptLine(path: path)
                CommentLine(text: sentence)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
