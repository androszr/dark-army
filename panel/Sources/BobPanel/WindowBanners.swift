import SwiftUI

// Warnings about the whole Mac, as full sentences under the toolbar, each
// with its one button (`docs/panel-window-contract.md`, *The window's
// frame*). `WindowBannerRules` decides which show and in what order; it is
// plain data, so a test says it without a window.

enum WindowBannerRules {
    /// At most this many are drawn; the rest are "N more".
    static let limit = 3

    enum Action: Equatable {
        case restart, openLog, turnOnStarting, stopSpeedUp(root: String)
        case rebuild, relayAddress, enrol(root: String), notificationSettings
        case resume(root: String), showPaused, quiet(op: String)
    }

    struct Button: Equatable {
        let title: String
        let action: Action
        /// `panel_banner_pressed`'s `verb`: `fix` or `open_log`.
        let verb: String
        /// What VoiceOver reads where the title alone would not say which.
        var spoken = ""
    }

    struct Banner: Identifiable, Equatable {
        let id: String
        /// `panel_banner_pressed`'s `banner`, `""` where nothing is pressed.
        let kind: String
        let tone: LookBanner.Tone
        let title: String
        var detail: String = ""
        var buttons: [Button] = []
        var busy = false
    }

    struct Facts: Equatable {
        var silentSince: Date? = nil
        var startingOff = false
        var speedUpLine = ""
        var speedUpRoot = ""
        var speedUpStopWritable = false
        var quiet = QuietTime()
        var quietWritable = false
        var canRebuild = false
        var buildStale = false
        var rebuilding = false
        var rebuildOutcome = ""
        var rebuildError = ""
        var phoneLine = ""
        var phoneSince = ""
        var openRefusal = ""
        var signals: [String] = []
        var reconcilerLine = ""
        var pendingFolders: [(label: String, root: String)] = []
        /// The shown projects whose automatic starts are paused, on the Board.
        var paused: [MergeTrip] = []
        var pausedOpen = false
        /// macOS itself refuses them; "not known yet" is not a refusal.
        var notificationsDenied = false

        static func == (a: Facts, b: Facts) -> Bool {
            a.silentSince == b.silentSince && a.startingOff == b.startingOff
                && a.speedUpLine == b.speedUpLine && a.speedUpRoot == b.speedUpRoot
                && a.speedUpStopWritable == b.speedUpStopWritable
                && a.quiet == b.quiet && a.quietWritable == b.quietWritable
                && a.canRebuild == b.canRebuild && a.buildStale == b.buildStale
                && a.rebuilding == b.rebuilding && a.rebuildOutcome == b.rebuildOutcome
                && a.rebuildError == b.rebuildError
                && a.phoneLine == b.phoneLine && a.signals == b.signals
                && a.phoneSince == b.phoneSince && a.openRefusal == b.openRefusal
                && a.reconcilerLine == b.reconcilerLine
                && a.pendingFolders.map(\.root) == b.pendingFolders.map(\.root)
                && a.paused == b.paused && a.pausedOpen == b.pausedOpen
                && a.notificationsDenied == b.notificationsDenied
        }
    }

    /// A rebuild is worth saying only when the running build is older than
    /// the source, one is running, or the last one failed.
    static func rebuildShown(canRebuild: Bool, stale: Bool, rebuilding: Bool,
                             outcome: String) -> Bool {
        canRebuild && (stale || rebuilding || outcome == "failed")
    }

    static let supportRefused = "Dark Army refused to open Support Agents."

    static func all(_ facts: Facts) -> [Banner] {
        var out: [Banner] = []
        if !facts.openRefusal.isEmpty {
            out.append(Banner(id: "open_refused", kind: "", tone: .warning,
                              title: facts.openRefusal))
        }
        if let since = facts.silentSince {
            out.append(Banner(
                id: "not_answering", kind: "not_answering", tone: .failed,
                title: "Dark Army is not answering · since \(WindowLinkRule.stamp(since))",
                detail: "You see what it said then. Nothing you press now is sent.",
                buttons: [Button(title: "Restart", action: .restart, verb: "fix"),
                          Button(title: LookWords.openLog, action: .openLog,
                                 verb: "open_log")]))
        }
        if facts.startingOff {
            out.append(Banner(
                id: "cannot_start", kind: "cannot_start", tone: .warning,
                title: "Dark Army is not allowed to start sessions",
                buttons: [Button(title: "Turn on", action: .turnOnStarting, verb: "fix")]))
        }
        if facts.quiet.state != "off", !facts.quiet.line.isEmpty {
            out.append(Banner(
                id: "quiet", kind: "", tone: .plain, title: facts.quiet.line,
                detail: facts.quiet.detail,
                buttons: facts.quietWritable
                    ? QuietTimeRules.running(facts.quiet.state).map {
                        Button(title: $0.title, action: .quiet(op: $0.op), verb: "")
                    } : []))
        }
        if !facts.speedUpLine.isEmpty {
            out.append(Banner(
                id: "speed_up", kind: "speed_up", tone: .warning, title: facts.speedUpLine,
                buttons: facts.speedUpStopWritable
                    ? [Button(title: "Stop", action: .stopSpeedUp(root: facts.speedUpRoot),
                              verb: "fix")] : []))
        }
        if rebuildShown(canRebuild: facts.canRebuild, stale: facts.buildStale,
                        rebuilding: facts.rebuilding, outcome: facts.rebuildOutcome) {
            let now = RebuildControl.state(
                stale: facts.buildStale, rebuilding: facts.rebuilding,
                outcome: facts.rebuildOutcome, error: facts.rebuildError)
            var title = RebuildControl.name
            var buttons = [Button(title: RebuildControl.verb(now), action: .rebuild,
                                  verb: "fix")]
            switch now {
            case .building:
                title = RebuildControl.line(now)
                buttons = []
            case .failed:
                title = RebuildControl.failedTitle
                buttons.append(Button(title: LookWords.openLog, action: .openLog,
                                      verb: "open_log"))
            case .current, .older: break
            }
            out.append(Banner(
                id: "build", kind: "build", tone: .warning,
                title: title, detail: now == .building ? "" : RebuildControl.line(now),
                buttons: buttons, busy: facts.rebuilding))
        }
        if !facts.phoneLine.isEmpty {
            out.append(Banner(
                id: "phone_link", kind: "phone_link", tone: .warning, title: facts.phoneLine,
                detail: facts.phoneSince,
                buttons: [Button(title: AwayLinkBanner.button, action: .relayAddress,
                                 verb: "fix")]))
        }
        if facts.notificationsDenied {
            out.append(Banner(
                id: "notifications_off", kind: "notifications_off", tone: .warning,
                title: "Notifications are off for Dark Army",
                detail: "You will not hear when an agent asks.",
                buttons: [Button(title: "Turn on…", action: .notificationSettings,
                                 verb: "fix")]))
        }
        for (index, signal) in facts.signals.enumerated() {
            out.append(Banner(id: "signal:\(index)", kind: "", tone: .plain, title: signal))
        }
        if !facts.reconcilerLine.isEmpty {
            out.append(Banner(id: "reconciler", kind: "", tone: .warning,
                              title: facts.reconcilerLine))
        }
        out += paused(facts)
        if let first = facts.pendingFolders.first {
            let count = facts.pendingFolders.count
            out.append(Banner(
                id: "not_enrolled", kind: "not_enrolled", tone: .plain,
                title: count == 1
                    ? "\(first.label) is not enrolled — Dark Army is ignoring it"
                    : "\(count) folders are not enrolled — Dark Army is ignoring them",
                buttons: count == 1
                    ? [Button(title: "Enrol", action: .enrol(root: first.root), verb: "fix")]
                    : []))
        }
        return out
    }

    /// One line for each paused project, or one for them all where there are
    /// more than two. After every failure, so none is hidden by it.
    private static func paused(_ facts: Facts) -> [Banner] {
        if facts.paused.count > 2 && !facts.pausedOpen {
            return [Banner(id: "paused", kind: "", tone: .warning,
                           title: "\(facts.paused.count) projects are paused",
                           buttons: [Button(title: "Show", action: .showPaused, verb: "")])]
        }
        return facts.paused.map { trip in
            Banner(id: "paused:\(trip.root)", kind: "", tone: .warning,
                   title: trip.project.isEmpty ? "Automatic starts are paused"
                       : "Automatic starts are paused in \(trip.project)",
                   detail: trip.line,
                   buttons: [Button(title: "Resume", action: .resume(root: trip.root), verb: "",
                                    spoken: "Resume automatic starts"
                                        + (trip.project.isEmpty ? "" : " in \(trip.project)"))])
        }
    }

    /// The first three, and how many more there are.
    static func shown(_ facts: Facts, expanded: Bool = false)
        -> (banners: [Banner], more: Int) {
        let every = all(facts)
        if expanded || every.count <= limit { return (every, 0) }
        return (Array(every.prefix(limit)), every.count - limit)
    }
}

/// The banners under the toolbar.
struct WindowBanners: View {
    @ObservedObject var client: DaemonClient
    /// A refused open the folded sidebar has no room to say.
    var openRefusal = ""
    /// The shown projects that are paused, while the Board is on screen.
    var paused: [MergeTrip] = []

    @State private var expanded = false
    @State private var pausedOpen = false
    @State private var busy: Set<String> = []
    @State private var refusals: [String: String] = [:]

    var facts: WindowBannerRules.Facts {
        let snap = client.snapshot
        let context = client.context
        var facts = WindowBannerRules.Facts()
        if case .silent(let since) = client.link { facts.silentSince = since }
        facts.startingOff = snap.board.available && !snap.board.dispatchEnabled
        if let sped = SpeedUpPillRules.shown(snap.board.speedUp) {
            facts.speedUpLine = sped.line
            facts.speedUpRoot = sped.root
            facts.speedUpStopWritable = snap.board.speedUpStopWritable
        }
        facts.quiet = snap.board.quietTime
        facts.quietWritable = snap.board.quietTimeWritable
        facts.canRebuild = context.canRebuild
        facts.buildStale = context.buildStale
        facts.rebuilding = context.settings.rebuilding
        facts.rebuildOutcome = context.rebuildOutcome
        facts.rebuildError = context.rebuildError
        facts.phoneLine = snap.devices.awayOutage?.line ?? ""
        facts.phoneSince = AwayLinkBanner.sinceLine(since: snap.devices.awayOutage?.since ?? 0,
                                                    now: snap.generatedAt)
        facts.openRefusal = openRefusal
        facts.notificationsDenied = FirstRunChecklist.notificationsDenied(
            context.settings.notificationStatus)
        facts.signals = snap.signals.map(\.text)
        facts.paused = paused
        facts.pausedOpen = pausedOpen
        if snap.reconcilerAvailable == false {
            facts.reconcilerLine = snap.reconcilerError.isEmpty
                ? "Background agents unavailable — `claude agents` is not answering."
                : "Background agents unavailable — \(snap.reconcilerError)"
        }
        if snap.enrollment.available, !snap.enrollment.enrolled.isEmpty {
            facts.pendingFolders = snap.enrollment.pending.map { ($0.label, $0.root) }
        }
        return facts
    }

    var body: some View {
        let shown = WindowBannerRules.shown(facts, expanded: expanded)
        if !shown.banners.isEmpty {
            VStack(spacing: 6) {
                ForEach(shown.banners) { banner in
                    LookBanner(tone: banner.tone, title: banner.title, detail: banner.detail,
                               verb: verb(banner, 0), second: verb(banner, 1),
                               busy: banner.busy || busy.contains(banner.id),
                               refusal: refusals[banner.id] ?? "")
                }
                if shown.more > 0 {
                    Button("\(shown.more) more") { expanded = true }
                        .buttonStyle(.plain)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.muted)
                        .clickable()
                }
            }
            .padding(.horizontal, WindowLayout.inset)
            .padding(.bottom, 6)
        }
    }

    private func verb(_ banner: WindowBannerRules.Banner, _ index: Int) -> LookVerb? {
        guard index < banner.buttons.count else { return nil }
        let button = banner.buttons[index]
        return LookVerb(id: "\(banner.id):\(index)", title: button.title,
                        role: index == 0 ? .plain : .quiet,
                        spoken: button.spoken.isEmpty ? nil : button.spoken) {
            press(banner, button)
        }
    }

    private func press(_ banner: WindowBannerRules.Banner, _ button: WindowBannerRules.Button) {
        if !banner.kind.isEmpty {
            PanelAnalytics.track("panel_banner_pressed",
                                 ["banner": banner.kind, "verb": button.verb])
        }
        switch button.action {
        case .restart: Panel.send(action: "restart")
        case .openLog: Panel.send(action: "open_log")
        case .turnOnStarting: Panel.send(action: "set_board_dispatch", value: true)
        case .rebuild: Panel.send(action: "rebuild")
        case .notificationSettings: Panel.send(action: "open_notification_settings")
        case .relayAddress:
            NotificationCenter.default.post(name: .panelOpenSettingsRow,
                                            object: AwayLinkBanner.settingsRow)
        case .stopSpeedUp(let root):
            run(banner.id) { await client.stopSpeedUp(root: root) }
        case .enrol(let root):
            run(banner.id) { await client.enrollProject(root) }
        case .resume(let root):
            run(banner.id) { await client.boardMergeTripResume(root: root) }
        case .quiet(let op):
            run(banner.id) { await client.quietTime(op: op) }
        case .showPaused:
            pausedOpen = true
            expanded = true
        }
    }

    private func run(_ id: String, _ call: @escaping () async -> ActionResult) {
        guard !busy.contains(id) else { return }
        busy.insert(id)
        refusals[id] = nil
        Task { @MainActor in
            let result = await call()
            busy.remove(id)
            if !result.ok { refusals[id] = result.detail }
            await client.refresh()
        }
    }
}
