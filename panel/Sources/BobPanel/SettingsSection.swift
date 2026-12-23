import AppKit
import SwiftUI

/// The rail's top band: the usage chips (`UsageRow`), the brand bar
/// with the ⋯ settings control, and the chip text rules the tests pin.
///
/// The popover-era footer that used to open this file (`SettingsSection`, a
/// digit-width chip row beside the ⋯ menu) went on 20 Sep 2026: nothing had
/// constructed it since the panel became a window, and with it went
/// `UsageRow`'s footer mode — the band is the one caller and always full
/// width. The chips keep the **menu-bar strip's own vocabulary**: bare digits
/// over an under-meter, unframed, colour as an exception signal only — the
/// argument written down for `_usage_image` in CLAUDE.md. The reset time
/// stays on the chip in short form (84% reads very differently ten minutes
/// before rollover than four hours before); the full title and the long
/// "Resets …" sentence are on hover.

/// The rate-limit windows as one row of equal flexible columns.
struct UsageRow: View {
    @ObservedObject var client: DaemonClient

    private var bars: [UsageBar] { Self.collect(client) }

    /// Every window the band draws, in the band's order. Shared with the
    /// right column's dials (`UsageDialRow`), so the two never disagree on
    /// which windows exist.
    @MainActor static func collect(_ client: DaemonClient) -> [UsageBar] {
        var all = client.usage
        // Grok now rides `/api/usage` with the others. The stdin copy is the
        // older-daemon fallback, and must not draw a second weekly chip when
        // the poll already brought one.
        let hasGrok = all.contains { $0.kind == "grok_weekly" || $0.provider == "grok" }
        if !hasGrok, let grok = client.context.grokPercent {
            all.append(UsageBar.grok(percent: grok, resetsAt: client.context.grokResetsAt))
        }
        // A second Claude account's run sits beside Main's
        // (`UsageAccountRules`); with one account this is the list as sent.
        return UsageAccountRules.ordered(all)
    }

    /// True when this chip is the first of its run — the bars arrive grouped
    /// (Claude's windows, then Grok's), so "first of its run" is the same
    /// test as "run differs from the one before it". A run is a provider and,
    /// within Claude, an account (`UsageAccountRules.runKey`).
    private func opensRun(at index: Int, in list: [UsageBar]) -> Bool {
        guard index > 0 else { return true }
        return UsageAccountRules.runKey(list[index])
            != UsageAccountRules.runKey(list[index - 1])
    }

    /// The hover's account line, only where two Claude accounts are drawn:
    /// with one, the hover is what it always was.
    private func accountHover(_ bar: UsageBar, several: Bool) -> String {
        guard UsageAccountRules.namesAccount(bar, several: several) else { return "" }
        let email = client.context.accountEmails[UsageAccountRules.accountKey(bar)] ?? ""
        return UsageAccountRules.hoverLine(label: UsageAccountRules.accountName(bar),
                                           email: email)
    }

    var body: some View {
        let list = bars
        let several = UsageAccountRules.hasSeveralClaudeAccounts(list)
        HStack(alignment: .top, spacing: 14) {
            ForEach(Array(list.enumerated()), id: \.element.id) { index, bar in
                // A rule between providers, not between chips. Three Claude
                // windows and one Grok window are two different *accounts*,
                // and without a break the row reads as one series of four —
                // which is what made the mark alone insufficient. The mark
                // says whose; the rule says where one ends.
                if index > 0, opensRun(at: index, in: list) {
                    Divider()
                        .frame(height: 26)
                        .padding(.horizontal, 4)
                }
                // Each provider's *run* opens with its mark, exactly as the
                // strip does it — not every chip, which would repeat the
                // Claude burst three times to say something the first one
                // already said.
                // With two Claude accounts, each one's run opens with its
                // name ("Work · 5h"), and every chip's hover names the
                // account's email.
                UsageChip(bar: bar, showsMark: opensRun(at: index, in: list),
                          accountName: opensRun(at: index, in: list)
                              && UsageAccountRules.namesAccount(bar, several: several),
                          accountHover: accountHover(bar, several: several))
            }
        }
    }
}

/// The panel's top bar, drawn **in the window's title row**: the window hides
/// its title and lets the content run under it (`fullSizeContentView`), so the
/// close, minimise and zoom buttons sit over this bar's leading edge and the
/// board gains the height a second row cost. The window keeps its title
/// ("Dark Army") for the Dock, the Window menu and Lead Agents.
///
/// Four groups, read left to right, each one job:
/// - **which view** — right after the mask, one switch: board, terminals,
///   then the rail's rarely opened pages (`PanelView.Tab.tucked`). It decides
///   what fills the window's left side, so it sits there. Exactly one is lit,
///   and board is always one press away;
/// - **where you are** — a prompt whose path is the view that is showing
///   (`BrandBarRules.shown`), never a fixed `~/board`;
/// - **what the fleet is doing** — the status tally (`BrandBarRules.status`)
///   in place of a tagline; a press jumps to Inbox, where Needs you is;
/// - **actions** — the usage rings (`UsageTopBarRings`), then rebuild only
///   when there is something to rebuild (`BrandBarRules.rebuildOnBar`), `?` for the shortcut legend, and `⋯`.
///
/// Identity does not pose — the mark is the mask, still, with a clear ground.
/// Colour is an exception signal, same house rule as the usage meters: the 2pt
/// rule flips red, and the tally's need-you words go red, only when someone is
/// waiting.
///
/// Empty bar is the window's drag handle (`WindowDragArea`): with the title
/// row gone, it is the only place left to grab the window by.
struct BrandBar: View {
    @ObservedObject var client: DaemonClient
    /// Not observed: the bar only hands it to `ProjectScopeLabel`, which
    /// observes what it reads.
    let board: BoardState
    /// Attention rows + cards without a session, not `counts.attention`. The
    /// raw bucket flaps at turn cadence (`Stop` raises a wait, the next
    /// tool drops it); the section holds for `attentionDwell`, and a bar
    /// that disagreed with the section would flash red over a list that
    /// had not moved.
    let attention: Int
    /// Whether the grouped shortcut sheet is open.
    var keysShown: Bool = false
    /// The **?** button's press; nil draws no button.
    var onKeys: (() -> Void)? = nil
    /// Whether the fleet rail is hidden (⌥⌘0, `FleetRailLayout`).
    var railHidden: Bool = false
    /// The rail button's press; nil draws no button.
    var onRail: (() -> Void)? = nil
    /// The **Flags** button's press (feature flags, `docs/feature-flags.md`);
    /// nil draws no button.
    var onFlags: (() -> Void)? = nil
    /// Whether the Terminals view is covering the board.
    var terminalsShown: Bool = false
    /// The **terminals** segment's press; nil draws no segment.
    var onTerminals: (() -> Void)? = nil
    /// Hosted terminals open now, said beside the terminals segment.
    var terminalCount: Int = 0
    /// The rail's rarely-opened pages — Reports, History
    /// (`PanelView.Tab.tucked`) — drawn as segments here, not on the tab strip.
    var pages: [PanelView.Tab] = []
    /// The rail tab showing, so its segment lights.
    var shownPage: PanelView.Tab? = nil
    /// A page segment's press; nil draws no page segments.
    var onPage: ((PanelView.Tab) -> Void)? = nil
    /// The **board** segment's press: take away whatever covers the board.
    var onBoard: (() -> Void)? = nil
    /// The status tally's press: open Inbox, where Needs you is.
    var onStatus: (() -> Void)? = nil
    /// Whether the dashboard covers the window.
    var dashboardShown: Bool = false
    /// The **dashboard** segment's press; nil draws no segment.
    var onDashboard: (() -> Void)? = nil
    /// The ‹ back arrow's press, back to the dashboard; nil draws no arrow
    /// (`BrandBarRules.showsBackToDashboard` decides, `PanelView` hands it).
    var onBackToDashboard: (() -> Void)? = nil
    /// The "+" beside the usage rings ("+ Terminal", `AdhocTerminalButton`);
    /// nil draws nothing (`AdhocSpawn.shouldOffer` decides, `PanelView` hands it).
    var onNewTerminal: (() -> Void)? = nil

    private var needsYou: Bool { client.connected && attention > 0 }
    private var snapshotBoard: Board { client.snapshot.board }

    private var shown: BrandBarRules.View {
        BrandBarRules.shown(terminals: terminalsShown,
                            page: shownPage?.rawValue,
                            pages: pages.map(\.rawValue),
                            dashboard: dashboardShown)
    }

    private var statusParts: [BrandBarRules.Part] {
        let counts = client.snapshot.counts
        return BrandBarRules.status(connected: client.connected,
                                    working: counts.workingWithHelpers,
                                    attention: attention,
                                    idle: counts.idle)
    }

    private var showsRebuild: Bool {
        BrandBarRules.rebuildOnBar(canRebuild: client.context.canRebuild,
                                   stale: client.context.buildStale,
                                   rebuilding: client.context.settings.rebuilding,
                                   outcome: client.context.rebuildOutcome)
    }

    /// The traffic lights' room in this view's own (scaled) points.
    private var leadingInset: CGFloat {
        BrandBarRules.trafficLightsInset
            / PanelScale.factor(client.context.settings.panelScale)
    }

    var body: some View {
        VStack(spacing: 0) {
            GlassGroup(spacing: 10) {
            HStack(spacing: 10) {
                if let onBackToDashboard {
                    // One fixed place for the way back from anything the
                    // dashboard opened: right after the traffic lights.
                    Button(action: onBackToDashboard) {
                        Image(systemName: "chevron.left")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(Theme.phosphor)
                            .frame(width: SettingsButton.hit, height: SettingsButton.hit)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .quietHover()
                    .clickable()
                    .help(BrandBarRules.backToDashboardLabel)
                    .accessibilityLabel(BrandBarRules.backToDashboardLabel)
                    .reportsKeyboardFocus()
                }
                BrandMark(size: 20)
                // The switch sits on the left, beside the mask: it decides
                // what fills the window's left side, so it reads first. A bar
                // too narrow for every segment folds them into one menu, which
                // is what keeps the "+", the rings and the tools in the window.
                // It is served first (priority 1), so it folds only after the
                // path and the rings have given way.
                ViewThatFits(in: .horizontal) {
                    viewSwitch
                    viewMenu()
                    viewMenu(glyph: true)
                }
                .layoutPriority(1)
                if shown == .board || shown == .dashboard, snapshotBoard.available {
                    // On the board and the dashboard the path names the
                    // projects shown (`~/dashboard/<scope>`: the dashboard
                    // follows the rail too). It is read-only: the project
                    // is chosen on the rail.
                    // Q7: the path alone, `~/board/<scope>` — the host and
                    // the `$` were a shell costume the bar has no room for.
                    HStack(spacing: 0) {
                        PromptLine(path: shown.path + "/", size: 12, closes: false,
                                   host: false)
                            .layoutPriority(-1)
                        ProjectScopeLabel(client: client, board: board, size: 12)
                    }
                } else {
                    PromptLine(path: shown.path, size: 12, closes: false, host: false)
                }
                // Served after the view switch and before the rings: a full
                // tally, and a shorter one only where it has no room, so a
                // busy fleet never folds the switch or pushes ⋯ off.
                statusTally
                    .layoutPriority(0.5)
                if let sped = SpeedUpPillRules.shown(snapshotBoard.speedUp) {
                    // A speed-up is on (`docs/speed-up.md`): the daemon's
                    // line, verbatim, and a Stop.
                    SpeedUpPill(client: client, speedUp: sped,
                                stopWritable: snapshotBoard.speedUpStopWritable)
                        .layoutPriority(-1)
                }
                Spacer(minLength: 8)
                if snapshotBoard.available, !snapshotBoard.dispatchEnabled {
                    // A short red pill, the full sentence kept for
                    // VoiceOver: the bar is too busy for a faint sentence.
                    Text("can't start sessions")
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.danger)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .overlay(RoundedRectangle(cornerRadius: 3)
                            .stroke(Theme.danger.opacity(0.6), lineWidth: 1))
                        .accessibilityLabel("Dark Army is not allowed to start sessions")
                }
                UsageTopBarRings(client: client)
                if let onNewTerminal {
                    AdhocTerminalButton(open: onNewTerminal)
                }
                if showsRebuild {
                    // The words where there is room for them, else the glyph.
                    ViewThatFits(in: .horizontal) {
                        RebuildButton(client: client)
                            .fixedSize()
                        RebuildButton(client: client, compact: true)
                    }
                    .layoutPriority(0.5)
                }
                GlassCluster {
                HStack(spacing: 10) {
                if let onRail {
                    // The fleet rail's toggle, ⌥⌘0's twin: the rail's own
                    // glyph, lit while the rail is drawn.
                    Button(action: onRail) {
                        Image(systemName: "sidebar.right")
                            .font(.system(size: 13, weight: .regular))
                            .foregroundStyle(railHidden ? Theme.dim : Theme.phosphor)
                            .frame(width: SettingsButton.hit, height: SettingsButton.hit)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .quietHover()
                    .clickable()
                    .help(FleetRailLayout.tooltip(hidden: railHidden))
                    .accessibilityLabel("Fleet rail")
                    .accessibilityValue(railHidden ? "hidden" : "shown")
                    .accessibilityHint(FleetRailLayout.tooltip(hidden: railHidden))
                    .reportsKeyboardFocus()
                }
                if let onFlags {
                    // Feature flags: opens the Flags window, between the rail
                    // toggle and the shortcut sheet.
                    Button(action: onFlags) {
                        Image(systemName: "flag")
                            .font(.system(size: 13, weight: .regular))
                            .foregroundStyle(Theme.phosphor)
                            .frame(width: SettingsButton.hit, height: SettingsButton.hit)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .quietHover()
                    .clickable()
                    .help("Feature flags")
                    .accessibilityLabel("Feature flags")
                    .reportsKeyboardFocus()
                }
                if let onKeys {
                    // The shortcut sheet, one press away: the letter verbs
                    // are otherwise told to nobody. A sheet, not a tooltip —
                    // `?` is the key that opens it and the glyph that says so.
                    Button("?", action: onKeys)
                        .buttonStyle(AlarmOutline(color: keysShown ? Theme.phosphor : Theme.dim,
                                                  size: 10))
                        // In the glass tool cluster the row is proposed less
                        // than the glyph's width and the `?` vanished; a narrow
                        // flat bar squeezes it the same way.
                        .fixedSize()
                        .clickable()
                        .accessibilityLabel("Keyboard shortcuts")
                        .reportsKeyboardFocus()
                        .accessibilityValue(keysShown ? "shown" : "hidden")
                }
                SettingsButton(client: client)
                    .frame(width: SettingsButton.hit, height: SettingsButton.hit)
                    .fixedSize()
                }
                }
            }
            }
            .padding(.leading, leadingInset)
            .padding(.trailing, 14)
            .frame(height: PanelMetrics.brandBar - 1)
            .background(WindowDragArea())
            // A hairline, never a coloured bar: a full-width green line read
            // as a second gauge beside the usage figures (12 Dec 2026). Who
            // needs you is told by the tally in words, in the alarm colour.
            GlassReader { glass in
                if glass {
                    Color.clear.frame(height: 1)
                } else {
                    Rectangle()
                        .fill(Theme.hair)
                        .frame(height: 1)
                }
            }
        }
        .frame(height: PanelMetrics.brandBar)
    }

    /// The tally, a button when there is somewhere to go. Every part where
    /// there is room, then the part that matters (the alarm, else the first),
    /// then its number alone. VoiceOver always hears all of them.
    @ViewBuilder
    private var statusTally: some View {
        let parts = statusParts
        let spoken = parts.map(\.text).joined(separator: ", ")
        let lead = parts.first(where: \.alarm) ?? parts.first
        let tally = ViewThatFits(in: .horizontal) {
            tallyCapsule(parts)
            if let lead {
                tallyCapsule([lead])
                tallyCapsule([BrandBarRules.Part(
                    text: String(lead.text.prefix { $0 != " " }), alarm: lead.alarm)])
            }
        }
        if let onStatus {
            Button(action: onStatus) { tally.contentShape(Rectangle()) }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel(spoken)
                .accessibilityHint(BrandBarRules.tallyHint)
        } else {
            tally.accessibilityElement(children: .ignore)
                .accessibilityLabel(spoken)
        }
    }

    /// Glass on: the tally is a capsule, tinted only when someone waits.
    private func tallyCapsule(_ parts: [BrandBarRules.Part]) -> some View {
        GlassCluster(tint: needsYou ? .needsYou : .none, horizontal: 10, vertical: 4) {
            HStack(spacing: 0) {
                ForEach(Array(parts.enumerated()), id: \.offset) { index, part in
                    if index > 0 {
                        Text(" · ").foregroundStyle(Theme.faint)
                    }
                    Text(part.text).foregroundStyle(part.alarm ? Theme.needsYou : Theme.dim)
                }
            }
            .font(Theme.mono(11))
            .lineLimit(1)
            .fixedSize()
        }
    }

    /// Board, terminals and the pages, one outlined row with one segment lit.
    private var viewSwitch: some View {
        HStack(spacing: 0) {
            if let onDashboard {
                // First: the overview every other view is a drill into.
                segment("dashboard", count: 0, lit: shown == .dashboard,
                        label11y: "Dashboard", action: onDashboard)
                divider
            }
            if let onBoard {
                segment("board", count: 0, lit: shown == .board,
                        label11y: "Board", action: onBoard)
            }
            if let onTerminals {
                // Every hosted terminal, by project then by card, in the
                // board's place; the rail stays as it is.
                divider
                segment("terminals", count: terminalCount, lit: shown == .terminals,
                        label11y: "Terminals", action: onTerminals)
            }
            if let onPage {
                // Reports, History: whole pages in the board's
                // place, opened from here so the rail's strip stays four.
                ForEach(pages, id: \.self) { page in
                    divider
                    segment(page.rawValue.lowercased(), count: 0,
                            lit: shown == .page(page.rawValue),
                            label11y: page.rawValue) { onPage(page) }
                }
            }
        }
        .modifier(BrandBarSwitchLook())
        .fixedSize()
    }

    private var divider: some View {
        Rectangle().fill(Theme.dim.opacity(0.35)).frame(width: 1)
    }

    /// `viewSwitch` for a bar with no room for it: the lit view's name, every
    /// view behind it. `glyph` drops the name and the count for a bar with
    /// Back, Rebuild and a speed-up all on it; VoiceOver hears both either way.
    private func viewMenu(glyph: Bool = false) -> some View {
        Menu {
            if let onDashboard { viewEntry("dashboard", .dashboard, onDashboard) }
            if let onBoard { viewEntry("board", .board, onBoard) }
            if let onTerminals {
                viewEntry(terminalCount > 0 ? "terminals (\(terminalCount))" : "terminals",
                          .terminals, onTerminals)
            }
            if let onPage {
                ForEach(pages, id: \.self) { page in
                    viewEntry(page.rawValue.lowercased(), .page(page.rawValue)) { onPage(page) }
                }
            }
        } label: {
            // The terminals count stays on the closed control.
            (glyph ? Text(Image(systemName: "rectangle.stack"))
                : Text(terminalCount > 0
                       ? "\(shownName) · \(Image(systemName: "terminal")) \(terminalCount)"
                       : "\(shownName)"))
                .font(Theme.mono(BrandBarRules.segmentType))
                .foregroundStyle(Theme.phosphor)
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .padding(.horizontal, 6)
        .frame(height: BrandBarRules.segmentHeight)
        .modifier(BrandBarSwitchLook())
        .clickable()
        .reportsKeyboardFocus()
        .accessibilityLabel("View: \(shownName)")
        .accessibilityValue(terminalCount > 0 ? "\(terminalCount) terminals" : "")
    }

    /// One view in the folded menu, ticked when it is the one shown. A press
    /// on the ticked one runs its action too, as its segment does.
    private func viewEntry(_ title: String, _ view: BrandBarRules.View,
                           _ action: @escaping () -> Void) -> some View {
        Toggle(title, isOn: Binding(get: { shown == view }, set: { _ in action() }))
    }

    private var shownName: String {
        String(shown.path.dropFirst(2))
    }

    private func segment(_ label: String, count: Int, lit: Bool, label11y: String,
                         action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Text(label).fixedSizeWhenGlass()
                if count > 0 {
                    Text("\(count)")
                        .font(Theme.mono(9))
                        .foregroundStyle(Theme.phosphorBright)
                        .padding(.horizontal, 4)
                        .background(Capsule().fill(Theme.dim.opacity(0.25)))
                }
            }
            .font(Theme.mono(BrandBarRules.segmentType))
            .foregroundStyle(lit ? Theme.phosphor : Theme.dim)
            .padding(.horizontal, 10)
            .frame(height: BrandBarRules.segmentHeight)
            .background(lit ? Theme.phosphor.opacity(0.14) : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .reportsKeyboardFocus()
        .accessibilityLabel(label11y)
        .accessibilityValue(lit ? "shown" : "hidden")
        .accessibilityAddTraits(lit ? .isSelected : [])
    }
}

/// The top bar's view switch: one glass capsule where glass is on, the outlined
/// 5pt box it always was where it is off.
private struct BrandBarSwitchLook: ViewModifier {
    func body(content: Content) -> some View {
        GlassReader { on in
            if on {
                content
                    .clipShape(Capsule(style: .continuous))
                    .glassOnly(in: Capsule(style: .continuous), interactive: true)
            } else {
                content
                    .overlay(RoundedRectangle(cornerRadius: 5)
                        .stroke(Theme.control, lineWidth: 1))
                    .clipShape(RoundedRectangle(cornerRadius: 5))
            }
        }
    }
}

/// The empty stretches of the top bar move the window, and a double-click
/// there does what a double-click on a title bar does (the person's own
/// System Settings choice: zoom, minimise or nothing). Drawn behind the bar's
/// controls, so a button still takes its own click.
struct WindowDragArea: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView { DragView() }
    func updateNSView(_ nsView: NSView, context: Context) {}

    final class DragView: NSView {
        override var mouseDownCanMoveWindow: Bool { true }

        override func mouseDown(with event: NSEvent) {
            guard let window else { return }
            if event.clickCount == 2 {
                let action = UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick")
                switch action {
                case "Minimize": window.performMiniaturize(nil)
                case "None": break
                default: window.performZoom(nil)
                }
                return
            }
            window.performDrag(with: event)
        }
    }
}

/// Rebuild & restart, one press from the window's top bar, drawn only when Dark
/// Army runs from a source checkout (`canRebuild`). It sends the very request
/// the settings row sends — `Panel.send(action: "rebuild")`, the menu bar's one
/// gate — so a second press while it runs does nothing there. It reads
/// "Rebuilding…" and goes grey while the menu bar says one is in flight, amber
/// when the build on disk is older than the source, and red after a failure
/// until the next attempt. No confirmation: a failed build changes nothing and
/// a successful one restarts the app, which is what the press asks for.
struct RebuildButton: View {
    @ObservedObject var client: DaemonClient
    /// A glyph in the bar's square instead of the words, for a narrow bar;
    /// same name, hover, tint and press.
    var compact = false

    private var rebuilding: Bool { client.context.settings.rebuilding }
    private var failed: Bool { client.context.rebuildOutcome == "failed" }

    private var title: String {
        RebuildControl.title(label: client.context.rebuildLabel,
                             rebuilding: rebuilding,
                             outcome: client.context.rebuildOutcome)
    }

    /// The failure text when the last attempt failed; the build-is-old note
    /// when the amber tint is showing (a colour is never the only sign);
    /// otherwise what the press does.
    private var helpText: String {
        if failed, !client.context.rebuildError.isEmpty {
            return client.context.rebuildError
        }
        if client.context.buildStale, !rebuilding {
            return RebuildControl.staleNote
                + " Rebuilds Dark Army from this checkout and restarts it."
        }
        return "Rebuilds Dark Army from this checkout and restarts it. Hosted terminals stay open."
    }

    private var tint: Color {
        if rebuilding { return Theme.faint }
        if failed { return Theme.danger }
        if client.context.buildStale { return Theme.attention }
        return Theme.dim
    }

    var body: some View {
        shape
            .disabled(rebuilding)
            .reportsKeyboardFocus()
            .help(helpText)
            .accessibilityLabel(title)
            .accessibilityValue(client.context.buildStale && !rebuilding && !failed
                                ? RebuildControl.staleNote : "")
            .accessibilityHint(helpText)
    }

    @ViewBuilder
    private var shape: some View {
        if compact {
            Button(action: press) {
                Image(systemName: "arrow.triangle.2.circlepath")
                    .font(.system(size: 13, weight: .regular))
                    .foregroundStyle(tint)
                    .frame(width: SettingsButton.hit, height: SettingsButton.hit)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .fixedSize()
        } else {
            Button(action: press) { Text(title) }
                .buttonStyle(AlarmOutline(color: tint, size: 10))
                .clickable()
        }
    }

    private func press() {
        Panel.send(action: "rebuild")
    }
}

/// The ⋯ control in the brand bar: a plain glyph that asks for the settings
/// window (`SettingsWindow.swift`) by posting `.panelOpenSettings`. The orange
/// tint says the running build is stale; the tooltip names the build.
struct SettingsButton: View {
    @ObservedObject var client: DaemonClient

    /// The press's square (Q7): 28×28, never the glyph's own 20×18.
    static let hit: CGFloat = 28

    var body: some View {
        Button {
            NotificationCenter.default.post(name: .panelOpenSettings, object: nil)
        } label: {
            Image(systemName: "ellipsis.circle")
                .font(.system(size: 13, weight: .regular))
                .foregroundStyle(client.context.buildStale ? Theme.attention : Theme.dim)
                .frame(width: Self.hit, height: Self.hit)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .help(client.context.build.isEmpty
              ? "Settings" : "\(client.context.build) — settings")
        .accessibilityLabel("Settings")
    }
}

/// Pure text of a `UsageChip`: the short name, the model suffix, and the
/// percentage. Extracted so tests can pin the strings without instantiating
/// the view — wrapping is refused structurally, and these are the words
/// that used to wrap.
enum UsageChipText {
    /// Short label keyed on `kind`, falling back to the daemon's own title for a
    /// window this panel has not been taught yet — the same tolerance the
    /// decoding has, so a new limit window appears rather than disappearing.
    ///
    /// The provider is **drawn**, never spelled: the mark beside this label is
    /// `ProviderMark`, the same Canvas the agent rows and the strip use. A
    /// literal "✳" here was wrong twice over — a typed glyph standing in for a
    /// drawn one, and the *Claude* shape (eight rays) sitting on Grok's chip,
    /// whose mark is a slanted X.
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

    /// "Current week (Fable)" → "Fable".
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

/// One rate-limit window as a chip: four lines — the name, then the percentage
/// in larger type, then a meter the width of the chip, then the reset time.
/// A chip's width is a share of a resizable window, so any width argument is a
/// guess and wrapping is refused structurally (one line per text view, trimmed
/// with a trailing ellipsis). Hover still carries the full title.
private struct UsageChip: View {
    let bar: UsageBar
    var showsMark = false
    /// Whether the name line leads with the account's name — the chip
    /// opening one account's run, with more than one Claude account.
    var accountName = false
    /// The hover's account line (`UsageAccountRules.hoverLine`), or empty.
    var accountHover = ""

    /// The strip's tiers, and the same rule with them: neutral up to 75%, amber
    /// to 90%, red above — and at red the digits change colour *and* weight,
    /// because a 3pt bar is not where you put the news.
    private var tint: Color {
        guard let percent = bar.percent, !bar.stale else { return Theme.faint }
        return percent >= 90 ? Theme.danger : percent >= 75 ? Theme.attention : Theme.phosphor
    }

    private var critical: Bool {
        guard let percent = bar.percent, !bar.stale else { return false }
        return percent >= 90
    }

    private var label: String {
        let base = UsageChipText.label(kind: bar.kind, shortLabel: bar.shortLabel,
                                       title: bar.title)
        // Only the chip opening an account's run carries its name.
        guard accountName else { return base }
        return UsageAccountRules.chipLabel(bar: bar, base: base, several: true)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 4) {
                if showsMark {
                    ProviderMark(provider: bar.provider, size: 8)
                }
                Text(label)
                    .font(.system(size: 11))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
                    .truncationMode(.tail)
            }

            Text(figure)
                .font(.system(size: 13, weight: critical ? .semibold : .regular)
                    .monospacedDigit())
                .foregroundStyle(tint)
                .lineLimit(1)
                .truncationMode(.tail)

            // The meter takes the chip's width — a flexible column — with no
            // GeometryReader: the shape is "as wide as the chip".
            meter
                .frame(height: 3)

            Text(resetLabel)
                .font(.system(size: 9).monospacedDigit())
                .foregroundStyle(Theme.subtle)
                .lineLimit(1)
                .truncationMode(.tail)
        }
        // Vertically fixed — the four lines are what they are. Never
        // horizontally: locking width would collapse the column back to the
        // digits and take the wide meter with it.
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .help(helpText)
    }

    /// A stale window shows a dash and **no fill**: the figure we hold did not
    /// merely age, it restarted at zero and ours is wrong. The track is still
    /// drawn so the chip keeps its height and the row keeps one baseline —
    /// vanishing would be indistinguishable from a broken feature.
    @ViewBuilder
    private var meter: some View {
        if let percent = bar.percent, !bar.stale {
            ZStack(alignment: .leading) {
                Rectangle().fill(Theme.hair.opacity(0.45))
                GeometryReader { geo in
                    Rectangle().fill(tint)
                        .frame(width: max(2, geo.size.width * min(percent, 100) / 100))
                }
            }
        } else {
            Rectangle().fill(Theme.hair.opacity(0.35))
        }
    }

    private var figure: String {
        UsageChipText.figure(percent: bar.percent, stale: bar.stale)
    }

    /// Short form on screen — "resets 19:20" today, "resets 13 Dec, 01:00"
    /// on another day (`UsageResetText`, English whatever the Mac's
    /// locale). The full sentence is in `help`.
    private var resetLabel: String {
        var text = "—"
        if let at = bar.resetsAt, !bar.stale {
            text = UsageResetText.label(at: Date(timeIntervalSince1970: at))
        }
        // The line already refuses to wrap and trims with a trailing ellipsis,
        // so a chip too narrow for both loses the tail of the note rather than
        // changing height. The whole sentence is in `help` either way.
        if let note = UsageChipText.ageNote(asOf: bar.asOf, source: bar.source) {
            text += " · \(note)"
        }
        return text
    }

    private var helpText: String {
        var text = bar.title.isEmpty ? label : bar.title
        if bar.stale {
            text += " — this window has already reset, so the figure held is wrong, not old."
        } else if let at = bar.resetsAt {
            text += " — " + UsageResetText.label(at: Date(timeIntervalSince1970: at))
        }
        if let note = UsageChipText.ageNote(asOf: bar.asOf, source: bar.source) {
            text += " (\(note); the last refresh did not get through)"
        }
        if !accountHover.isEmpty {
            text += "\n" + accountHover
        }
        return text
    }
}

/// When a usage window resets, in words: "resets 19:20" for today and
/// "resets 13 Dec, 01:00" otherwise. The words around it are English, so
/// the date is too — a fixed `en_US_POSIX` locale, never the Mac's, which
/// wrote "13 gru 01:00" on a Polish Mac. The calendar's time zone is kept.
/// Panel-only: not part of `UsageChipText`, which is pinned to the phone.
enum UsageResetText {
    static func label(at date: Date, now: Date = Date(),
                      calendar: Calendar = .current) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = calendar
        formatter.timeZone = calendar.timeZone
        formatter.dateFormat = calendar.isDate(date, inSameDayAs: now)
            ? "HH:mm" : "d MMM, HH:mm"
        return "resets " + formatter.string(from: date)
    }
}

extension UsageBar {
    /// Grok's weekly window. It does not come from `/api/usage` — the menu bar
    /// fetches it from a different account entirely — so it arrives over stdin
    /// and is dressed as a bar here so the two read alike.
    static func grok(percent: Double, resetsAt: Double? = nil) -> UsageBar {
        var bar = UsageBar()
        bar.kind = "grok_weekly"
        bar.provider = "grok"
        bar.title = "Grok, this week"
        bar.percent = percent
        bar.resetsAt = resetsAt
        return bar
    }

    init() {
        kind = ""
        provider = "claude"
        shortLabel = ""
        title = ""
        percent = nil
        resetsAt = nil
        stale = false
        asOf = nil
        source = ""
        account = ""
        accountLabel = ""
    }
}

/// The channel back to the menu bar.
///
/// Commands arrive on stdin; anything the panel wants done that only the menu
/// bar can do — rebuilding, restarting, quitting, and now every preference —
/// goes out on **stdout** as one JSON object per line. These are its business,
/// not the daemon's: they act on the app, and the daemon is a thread inside it.
enum Panel {
    /// `value` is the state a switch wants, not a request to flip whatever the
    /// app currently holds — the panel and the app can briefly disagree, and a
    /// flip resolves that disagreement the wrong way exactly when it matters.
    static func send(action: String, value: Any? = nil) {
        var payload: [String: Any] = ["event": "action", "name": action]
        if let value { payload["value"] = value }
        guard let data = try? JSONSerialization.data(withJSONObject: payload) else { return }
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
    }
}
