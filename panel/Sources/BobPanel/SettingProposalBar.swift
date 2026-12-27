import SwiftUI

/// What a proposal's two presses do, whichever surface drew them: Apply flips
/// the switch through the row's own path (`SettingsActions.sendToggle`, the
/// call the row's switch makes), then tells the daemon the proposal is
/// answered. Nothing here writes a preference.
@MainActor
enum SettingProposalPress {
    static func apply(_ proposal: SettingProposal,
                      command: (action: String, wanted: Bool),
                      client: DaemonClient, actions: SettingsActions) async {
        // The row's own call first; the daemon is told only after it returns.
        actions.sendToggle(action: command.action, wanted: command.wanted)
        _ = await client.applySettingProposal(setting: proposal.setting,
                                              proposalId: proposal.id)
        await client.refresh()
    }

    static func dismiss(_ proposal: SettingProposal, client: DaemonClient) async {
        let fp = InboxFingerprint.value(wire: .settingProposed, material: proposal.id)
        _ = await client.inboxAck(key: "g:" + proposal.setting,
                                  kind: "setting_proposed", fingerprint: fp)
        await client.refresh()
    }
}

/// The card above a Settings page that carries Lead Agents' proposals for the
/// rows on that page, one at a time: the daemon's sentence verbatim,
/// **Dismiss** and **Apply** (⌘⏎).
struct SettingProposalBar: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: SettingsWindowState
    let actions: SettingsActions
    @State private var busy = false

    /// The proposals whose row sits on the shown section's page. Pure.
    static func proposals(_ all: [SettingProposal], rows: [SettingsRow],
                          section: SettingsSectionID) -> [SettingProposal] {
        all.filter { SettingsLocator.hit(rowId: $0.rowId, rows: rows)?.section == section }
    }

    var body: some View {
        let rows = actions.rows()
        let shown = Self.proposals(client.snapshot.settingAsks.proposals,
                                   rows: rows, section: state.section)
        if !state.isSearching, state.page == nil, let proposal = shown.first {
            card(proposal, of: shown.count, rows: rows)
                .padding(.horizontal, SettingsWindowMetrics.pagePadding)
                .padding(.bottom, 10)
        }
    }

    private func card(_ proposal: SettingProposal, of total: Int,
                      rows: [SettingsRow]) -> some View {
        let command = SettingProposalRules.command(for: proposal, rows: rows)
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(total > 1 ? "Lead Agents propose · 1 of \(total)"
                               : "Lead Agents propose")
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.needsYou)
                Text(proposal.sentence)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            Button("Dismiss") {
                busy = true
                Task { @MainActor in
                    await SettingProposalPress.dismiss(proposal, client: client)
                    busy = false
                }
            }
            .buttonStyle(.look(.quiet))
            .clickable(!busy)
            .disabled(busy)
            if let command {
                Button {
                    busy = true
                    Task { @MainActor in
                        await SettingProposalPress.apply(proposal, command: command,
                                                         client: client, actions: actions)
                        busy = false
                    }
                } label: {
                    HStack(spacing: 6) {
                        Text("Apply")
                        LookKeys("⌘↩", onFill: true)
                    }
                }
                .buttonStyle(.look(.main))
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(busy || state.ask != nil)
            }
        }
        .padding(12)
        .background(shape.fill(Look.card))
        .background(shape.fill(Look.needsSoft))
        .clipShape(shape)
        .lookContrastEdge(shape)
    }
}
