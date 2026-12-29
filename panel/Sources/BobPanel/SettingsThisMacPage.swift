import SwiftUI

/// Settings ▸ This Mac: how Dark Army is, rebuilding it, its night work, two
/// doors, and the ways to stop it.
enum SettingsThisMacRules {
    /// "23% busy · 81% · charging": a fact nobody measured is left out.
    static func facts(vitals: VitalsSection, power: PowerSection) -> String {
        var parts: [String] = []
        if vitals.available, let busy = vitals.cpuPct { parts.append("\(busy)% busy") }
        if power.available {
            if power.present, let percent = power.percent { parts.append("battery \(percent)%") }
            let word = powerWord(power)
            if !word.isEmpty { parts.append(word) }
        }
        return parts.joined(separator: " · ")
    }

    /// The iPhone's words (`FleetView.swift`).
    static func powerWord(_ power: PowerSection) -> String {
        switch power.charge {
        case "charging": return "charging"
        case "discharging": return "on battery"
        case "charged": return "charged"
        case "not_charging": return "on power, not charging"
        case "finishing": return "finishing charge"
        default: break
        }
        switch power.source {
        case "ac": return "on power"
        case "battery": return "on battery"
        default: return ""
        }
    }

    static func flags(_ section: FlagsSection) -> String {
        guard section.available else { return "The list of flags has not arrived." }
        return section.flags.count == 1 ? "1 flag" : "\(section.flags.count) flags"
    }

    static func magpie(_ section: MagpieSection) -> String {
        guard section.enabled else { return "Magpie links are off." }
        let count = section.sends.count
        guard count > 0 else { return "No links from your phone yet." }
        let unread = section.sends.filter { $0.state == "failed" }.count
        return (count == 1 ? "1 link from your phone" : "\(count) links from your phone")
            + (unread > 0 ? ", \(unread) could not be read" : "")
    }
}

struct SettingsThisMacPage: View {
    let page: SettingsPage
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    @ObservedObject var client: DaemonClient

    var body: some View {
        status
        ForEach(page.groups.filter { $0.title != "Stop" }) { group in
            block(group)
        }
        also
        ForEach(page.groups.filter { $0.title == "Stop" }) { group in
            block(group)
        }
    }

    private var status: some View {
        let silent = client.link.isSilent
        let version = client.context.settings.version
        let facts = SettingsThisMacRules.facts(vitals: client.snapshot.vitals,
                                               power: client.snapshot.power)
        return SettingsCard {
            HStack(spacing: 14) {
                Image(systemName: "desktopcomputer")
                    .lookFont(.headline, .regular)
                    .foregroundStyle(silent ? Look.warning : Look.accent)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text((silent ? "Not answering" : "Running")
                         + (version.isEmpty ? "" : " · version \(version)"))
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                    if !silent, !facts.isEmpty {
                        Text(facts)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
            }
            .padding(14)
            .accessibilityElement(children: .combine)
        }
    }

    private func block(_ group: SettingsGroup) -> some View {
        let lines = SettingsPageView.groupLines(group)
        return VStack(alignment: .leading, spacing: 8) {
            SettingsGroupHeading(title: group.title)
            SettingsCard {
                ForEach(Array(lines.enumerated()), id: \.element.id) { index, line in
                    if index > 0 { SettingsHairline() }
                    if line.id == SettingsRebuildRow.rowId {
                        SettingsRebuildRow(context: client.context, actions: actions,
                                           state: state)
                    } else {
                        SettingsLineView(line: line, actions: actions, state: state)
                    }
                }
            }
        }
    }

    private var also: some View {
        VStack(alignment: .leading, spacing: 8) {
            SettingsGroupHeading(title: "Also on this Mac")
            SettingsCard {
                if client.snapshot.magpie.supported {
                    SettingsRowShell(
                        title: "Magpie links",
                        description: SettingsThisMacRules.magpie(client.snapshot.magpie)) {
                        SettingsBorderedButton(title: "Open in Library") {
                            actions.onMagpieLinks?()
                        }
                    }
                    SettingsHairline()
                }
                SettingsRowShell(title: "Flags",
                                 description: SettingsThisMacRules.flags(client.snapshot.flags)) {
                    SettingsBorderedButton(title: "Open Flags") {
                        NotificationCenter.default.post(name: .panelOpenFlags, object: nil)
                    }
                }
            }
        }
    }
}

/// Rebuild and restart: how the running build stands, and why the last
/// rebuild failed.
struct SettingsRebuildRow: View {
    static let rowId = "send:rebuild"

    let context: DaemonClient.PanelContext
    let actions: SettingsActions
    @ObservedObject var state: SettingsWindowState
    @State private var why = false

    var body: some View {
        let now = RebuildControl.state(
            stale: context.buildStale, rebuilding: context.settings.rebuilding,
            outcome: context.rebuildOutcome, error: context.rebuildError)
        HStack(spacing: 16) {
            VStack(alignment: .leading, spacing: 3) {
                Text(RebuildControl.name)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                HStack(alignment: .firstTextBaseline, spacing: 5) {
                    if let symbol = symbol(now) {
                        Image(systemName: symbol).accessibilityHidden(true)
                    }
                    Text(RebuildControl.line(now))
                        .textSelection(.enabled)
                }
                .foregroundStyle(ink(now))
                Text(RebuildControl.explanation(label: context.rebuildLabel))
                    .foregroundStyle(Look.muted)
            }
            .lookFont(.detail)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            if case .failed(let words) = now, !words.isEmpty {
                SettingsBorderedButton(title: "Show why") { why = true }
                    .fixedSize()
                    .popover(isPresented: $why, arrowEdge: .bottom) { whole(words) }
            }
            SettingsBorderedButton(title: RebuildControl.verb(now), disabled: now == .building) {
                actions.sendAction(action: "rebuild", value: nil)
            }
            .fixedSize()
        }
        .padding(.vertical, 10)
        .padding(.horizontal, 14)
        .settingsMarked([Self.rowId], state: state)
    }

    private func symbol(_ now: RebuildControl.State) -> String? {
        switch now {
        case .older: return "exclamationmark.triangle.fill"
        case .failed: return "xmark.octagon.fill"
        case .current, .building: return nil
        }
    }

    private func ink(_ now: RebuildControl.State) -> LookColor {
        switch now {
        case .older: return Look.warning
        case .failed: return Look.danger
        case .current, .building: return Look.muted
        }
    }

    private func whole(_ words: String) -> some View {
        VStack(spacing: 12) {
            LookFailed(title: "The last rebuild failed", detail: "What it said:",
                       openLog: { Panel.send(action: "open_log") })
            ScrollView {
                Text(words)
                    .font(Theme.mono(12))
                    .foregroundStyle(Look.text)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 220)
        }
        .padding(16)
        .frame(width: 460)
    }
}
