import Foundation

/// Mission Control's Settings proposals: the panel's own rule for which
/// switches Apply may flip. **The Swift twin of `setting_asks.PROPOSABLE`**,
/// pinned byte for byte (id, action, in order) by `test_setting_asks.py`; never
/// derived from the wire. A proposal that names a row or an action off this
/// list gets no Apply, even if the daemon were wrong.
enum SettingProposalRules {
    struct Entry: Equatable {
        let id: String
        let action: String
    }

    static let settings: [Entry] = [
        Entry(id: "board_compact", action: "set_board_compact"),
        Entry(id: "notification_sound", action: "set_notification_sound"),
        Entry(id: "notification_banners", action: "set_notification_banners"),
        Entry(id: "cyber_cursor", action: "set_cyber_cursor"),
        Entry(id: "comm_chat", action: "set_comm_chat"),
        Entry(id: "stuck_turn_enabled", action: "set_stuck_turn_enabled"),
    ]

    /// What Apply sends: the row's own toggle action and the wanted value,
    /// through `SettingsActions.sendToggle`. Found only when the proposal's
    /// `rowId` is a live `.toggle` row in `rows`, that row's action equals the
    /// proposal's, and the pair is on the twin list for the proposal's
    /// setting. Otherwise nil, and the bar draws no Apply.
    static func command(for proposal: SettingProposal,
                        rows: [SettingsRow]) -> (action: String, wanted: Bool)? {
        guard settings.contains(where: {
            $0.id == proposal.setting && $0.action == proposal.action
        }) else { return nil }
        guard let row = flatten(rows).first(where: { $0.id == proposal.rowId }),
              case .toggle(let action, _) = row.kind,
              action == proposal.action,
              row.id == "toggle:" + action else { return nil }
        return (action, proposal.on)
    }

    /// Every row of the tree, submenus walked.
    static func flatten(_ rows: [SettingsRow]) -> [SettingsRow] {
        var out: [SettingsRow] = []
        for row in rows {
            out.append(row)
            if case .submenu(_, let nested) = row.kind {
                out.append(contentsOf: flatten(nested))
            }
        }
        return out
    }
}
