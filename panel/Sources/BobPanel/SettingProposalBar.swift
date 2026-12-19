import SwiftUI

/// The strip above the Settings page that carries Mission Control's proposals
/// for the rows on that page: the daemon's sentence verbatim, **Apply** and
/// **Dismiss**. Apply flips the switch through the row's own path
/// (`SettingsActions.sendToggle`, the call the row's switch makes), then tells
/// the daemon the proposal is answered. Nothing here writes a preference.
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
        if !state.isSearching, !shown.isEmpty {
            VStack(spacing: 6) {
                ForEach(shown) { proposal in
                    strip(proposal, rows: rows)
                }
            }
            .padding(.horizontal, 20)
            .padding(.top, 12)
        }
    }

    private func strip(_ proposal: SettingProposal, rows: [SettingsRow]) -> some View {
        let command = SettingProposalRules.command(for: proposal, rows: rows)
        return HStack(spacing: 10) {
            Text(proposal.sentence)
                .font(Theme.prose(13, weight: .semibold))
                .foregroundStyle(Theme.text)
                .frame(maxWidth: .infinity, alignment: .leading)
            if let command {
                Button("Apply") { apply(proposal, command) }
                    .buttonStyle(GlassOutlineButtonStyle(
                        prominent: true, outline: AlarmOutline(variant: .primary)))
                    .clickable(!busy)
                    .disabled(busy)
            }
            Button("Dismiss") { dismiss(proposal) }
                .buttonStyle(AlarmOutline(variant: .quiet))
                .clickable(!busy)
                .disabled(busy)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        // Plain glass (accent tint is a card's one primary verb); Apply is
        // the one accent element, drawn flat inside it.
        .glassSurface(radius: Glass.barRadius, classicRadius: 6,
                      classicStroke: Theme.accent)
    }

    private func apply(_ proposal: SettingProposal,
                       _ command: (action: String, wanted: Bool)) {
        busy = true
        // The row's own call first; the daemon is told only after it returns.
        actions.sendToggle(action: command.action, wanted: command.wanted)
        Task { @MainActor in
            _ = await client.applySettingProposal(setting: proposal.setting,
                                                  proposalId: proposal.id)
            await client.refresh()
            busy = false
        }
    }

    private func dismiss(_ proposal: SettingProposal) {
        busy = true
        Task { @MainActor in
            let fp = InboxFingerprint.value(wire: .settingProposed,
                                            material: proposal.id)
            _ = await client.inboxAck(key: "g:" + proposal.setting,
                                      kind: "setting_proposed", fingerprint: fp)
            await client.refresh()
            busy = false
        }
    }
}
