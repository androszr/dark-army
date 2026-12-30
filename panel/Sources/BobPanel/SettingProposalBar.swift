import SwiftUI

/// What a proposal's two presses do, whichever surface drew them: Apply flips
/// the switch through the row's own path (`SettingsActions.sendToggle`, the
/// call the row's switch makes), then tells the daemon the proposal is
/// answered. Nothing here writes a preference.
@MainActor
enum SettingProposalPress {
    @discardableResult
    static func apply(_ proposal: SettingProposal,
                      command: (action: String, wanted: Bool),
                      client: DaemonClient, actions: SettingsActions,
                      from place: SettingPlace = .settings) async -> Bool {
        // The row's own call first; the daemon is told only after it returns.
        actions.sendToggle(action: command.action, wanted: command.wanted, from: place)
        let taken = await client.applySettingProposal(setting: proposal.setting,
                                                      proposalId: proposal.id)
        await client.refresh()
        return taken
    }

    static func dismiss(_ proposal: SettingProposal, client: DaemonClient) async {
        let fp = InboxFingerprint.value(wire: .settingProposed, material: proposal.id)
        _ = await client.inboxAck(key: "g:" + proposal.setting,
                                  kind: "setting_proposed", fingerprint: fp)
        await client.refresh()
    }
}

/// **Apply** and **Dismiss** on a proposed setting in Needs you, wherever the
/// entry is drawn. Apply is `SettingProposalPress`; Dismiss is the list's own.
@MainActor
final class SettingProposalNeeds: ObservableObject {
    static let shared = SettingProposalNeeds()
    static let gone = "That suggestion has gone. Nothing was changed."
    /// The switch went out first, so this says only what is known.
    static let notTaken = "The switch was sent, but Dark Army did not mark this as answered."

    /// Set by the app; without it nothing offers Apply.
    weak var actions: SettingsActions?
    @Published private(set) var busy: Set<String> = []
    /// Why an Apply was refused, by entry id.
    @Published private(set) var refusals: [String: String] = [:]

    private func found(_ item: InboxItem) -> (proposal: SettingProposal,
                                              command: (action: String, wanted: Bool))? {
        guard item.wire == .settingProposed, let actions,
              let proposal = actions.client.snapshot.settingAsks.proposals.first(where: {
                  "g:" + $0.setting == item.target.key && $0.id == item.material
              }),
              let command = SettingProposalRules.command(for: proposal, rows: actions.rows())
        else { return nil }
        return (proposal, command)
    }

    func apply(_ item: InboxItem?) -> LookVerb? {
        guard let item, found(item) != nil else { return nil }
        return LookVerb(id: "apply", title: "Apply", role: .outlined,
                        spoken: "Apply, \(item.title)") { [weak self] in self?.press(item) }
    }

    /// The proposal is read again at the press: a gone one sends nothing.
    func press(_ item: InboxItem) {
        guard !busy.contains(item.id) else { return }
        guard let actions, let (proposal, command) = found(item) else {
            refusals[item.id] = Self.gone
            return
        }
        refusals[item.id] = nil
        busy.insert(item.id)
        Task { @MainActor in
            let taken = await SettingProposalPress.apply(
                proposal, command: command, client: actions.client, actions: actions,
                from: .needsYou)
            busy.remove(item.id)
            if !taken { refusals[item.id] = Self.notTaken }
        }
    }

    /// The list's own Dismiss, in words where it stands beside Apply.
    static func dismiss(_ item: InboxItem, beside apply: LookVerb?,
                        press: @escaping () -> Void) -> AnyView {
        guard apply != nil else {
            return AnyView(NeedsDismissButton(title: item.title, action: press))
        }
        return AnyView(LookVerbButton(verb: LookVerb(
            id: "dismiss", title: "Dismiss", role: .quiet,
            spoken: "Dismiss, \(item.title)", action: press)))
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
