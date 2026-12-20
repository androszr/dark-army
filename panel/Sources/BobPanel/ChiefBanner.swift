import AppKit
import SwiftUI

/// **The Chief Agent's banner** (`plans/2026-12-20-chief-banner.md`): one
/// strip at the top of the right panel, always there, saying what the Chief
/// Agent is up to — working, browsing, having a coffee, off duty — and turning
/// into an alert while he waits on the person. A press opens his
/// conversation (the rail tile's own verb); while his conversation is the one
/// on show the banner is gone, so the alert disappears the moment it has done
/// its job.
enum ChiefBannerRules {
    enum Mood: Equatable {
        /// His session is waiting on a person: a question or a dialog.
        case needsYou
        /// Working, and the tool in hand reads the web or the files.
        case browsing
        case working
        /// Alive and at rest.
        case coffee
        /// No Chief Agent tab is alive.
        case offDuty
    }

    /// The tools that read rather than change: his "browsing".
    static func isBrowsingTool(_ tool: String) -> Bool {
        let t = tool.lowercased()
        if ["webfetch", "websearch", "read", "grep", "glob"].contains(t) { return true }
        return t.contains("browser") || t.contains("chrome")
    }

    /// His mood from the facts the snapshot carries; waiting outranks all.
    static func mood(tabAlive: Bool, waiting: Bool, running: Bool,
                     currentTool: String) -> Mood {
        if waiting { return .needsYou }
        guard tabAlive else { return .offDuty }
        if running { return isBrowsingTool(currentTool) ? .browsing : .working }
        return .coffee
    }

    /// The banner is drawn unless his own conversation is the one on show.
    static func visible(chiefShown: Bool) -> Bool { !chiefShown }

    /// The banner's one line, in plain words.
    static func line(_ mood: Mood) -> String {
        switch mood {
        case .needsYou: return "Chief Agent has a question for you"
        case .browsing: return "Chief Agent is browsing"
        case .working: return "Chief Agent is working"
        case .coffee: return "Chief Agent is having a coffee"
        case .offDuty: return "Chief Agent is off duty"
        }
    }

    /// The small action word at the banner's right.
    static func action(_ mood: Mood) -> String {
        switch mood {
        case .needsYou: return "answer"
        case .offDuty: return "open"
        default: return "chat"
        }
    }

    static func symbol(_ mood: Mood) -> String {
        switch mood {
        case .needsYou: return "exclamationmark.bubble.fill"
        case .browsing: return "magnifyingglass"
        case .working: return "hammer"
        case .coffee: return "cup.and.saucer"
        case .offDuty: return "moon.zzz"
        }
    }
}

/// The banner itself. It reads the snapshot and the chosen Comm tab, and
/// hands the press to the panel, which owns the view switch.
struct ChiefBanner: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject private var tabChoice = MissionTabChoice.shared
    /// Lead Agents' terminals fill the window (the rail's `missionShown`).
    let missionShown: Bool
    let onOpen: () -> Void
    @State private var pulse = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var mood: ChiefBannerRules.Mood {
        let snap = client.snapshot
        let tab = ProjectRailRules.chiefTab(in: snap.mission)
        let sid = tab?.sessionId ?? ""
        let chiefIds = Set(snap.mission.tabs.filter(\.chief).map(\.sessionId)
            .filter { !$0.isEmpty })
        let waiting = snap.agents.waiting.contains { chiefIds.contains($0.sessionId) }
        let runningRow = sid.isEmpty ? nil
            : snap.agents.running.first { $0.sessionId == sid }
        return ChiefBannerRules.mood(tabAlive: tab != nil, waiting: waiting,
                                     running: runningRow != nil,
                                     currentTool: runningRow?.currentTool ?? "")
    }

    private var chiefShown: Bool {
        ProjectRailRules.chiefShown(missionShown: missionShown,
                                    selected: tabChoice.selected,
                                    mission: client.snapshot.mission)
    }

    var body: some View {
        if ChiefBannerRules.visible(chiefShown: chiefShown) {
            banner(mood)
        }
    }

    private func banner(_ mood: ChiefBannerRules.Mood) -> some View {
        let alert = mood == .needsYou
        let tint = alert ? Theme.needsYou : Theme.dim
        return Button(action: onOpen) {
            HStack(spacing: 10) {
                portrait
                    .overlay(alignment: .topTrailing) {
                        if alert {
                            Circle().fill(Theme.needsYou)
                                .frame(width: 9, height: 9)
                                .opacity(pulse ? 1 : 0.35)
                                .offset(x: 2, y: -2)
                        }
                    }
                Image(systemName: ChiefBannerRules.symbol(mood))
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(tint)
                Text(ChiefBannerRules.line(mood))
                    .font(.system(size: 12, weight: alert ? .semibold : .regular))
                    .foregroundStyle(alert ? Theme.needsYou : Theme.muted)
                    .lineLimit(1)
                Spacer(minLength: 6)
                Text(ChiefBannerRules.action(mood))
                    .font(Theme.mono(11))
                    .foregroundStyle(alert ? Theme.needsYou : Theme.faint)
                Image(systemName: "chevron.right")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(alert ? Theme.needsYou : Theme.faint)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .background(RoundedRectangle(cornerRadius: 8)
                .fill(alert ? Theme.needsYou.opacity(pulse ? 0.20 : 0.10) : Theme.card))
            .overlay(RoundedRectangle(cornerRadius: 8)
                .stroke(alert ? Theme.needsYou : Theme.rule, lineWidth: alert ? 1.5 : 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .padding(.horizontal, 14)
        .padding(.top, 10)
        .help(ChiefAgent.openHint)
        .accessibilityLabel(ChiefBannerRules.line(mood))
        .accessibilityHint(ChiefAgent.openHint)
        .onAppear { startPulse(alert) }
        .onChange(of: alert) { startPulse($0) }
    }

    @ViewBuilder private var portrait: some View {
        if let image = ChiefAgent.portrait {
            Image(nsImage: image)
                .resizable()
                .interpolation(.high)
                .frame(width: 26, height: 26)
                .clipShape(RoundedRectangle(cornerRadius: 6))
        } else {
            Image(systemName: ChiefAgent.railSymbol)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(Theme.dim)
                .frame(width: 26, height: 26)
        }
    }

    private func startPulse(_ on: Bool) {
        guard on else { pulse = false; return }
        let beat = Animation.easeInOut(duration: 0.9).repeatForever(autoreverses: true)
        Motion.animate(beat, reduced: reduceMotion) {
            pulse = true
        }
    }
}
