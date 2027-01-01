import Foundation

/// Finds a Settings row by its id, for the ways Dark Army opens Settings at a
/// row (a Needs you proposal, Lead Agents' open request, *Stop Everything…*),
/// and flattens the inventory the daemon is given. **A projection of the one
/// tree** (`SettingsMenuModel.rows`); no second inventory lives here.
enum SettingsLocator {
    /// One flattened row, as the daemon's `clean_inventory` reads it.
    struct Entry: Equatable {
        var id: String
        var title: String
        var crumb: String
        /// The wire's section word (`SettingsSections.wireMembers`).
        var section: String
        var kind: String
        var on: Bool?

        var json: [String: Any] {
            var out: [String: Any] = ["id": id, "title": title, "crumb": crumb,
                                      "section": section, "kind": kind]
            if let on { out["on"] = on }
            return out
        }
    }

    /// The hit for a row id, or nil.
    static func hit(rowId: String, rows: [SettingsRow]) -> SettingsSearch.Hit? {
        SettingsSearch.all(SettingsHomes.pages(rows)).first { $0.entry.id == rowId }
    }

    /// Every row a person can reach, in the wire's order: no divider and no
    /// info line, kinds named, `on` where the row is a switch or a chosen
    /// pick. The order and the section words are the old window's; the title
    /// and the place in words are today's.
    static func entries(rows: [SettingsRow]) -> [Entry] {
        let places = Dictionary(
            SettingsSearch.all(SettingsHomes.pages(rows)).map { ($0.entry.id, $0.crumb) },
            uniquingKeysWith: { first, _ in first })
        let groups = SettingsSearch.groups(rows)
        var out: [Entry] = []
        for (word, ids) in SettingsSections.wireMembers {
            for id in ids {
                guard let group = groups.first(where: { $0.id == id }) else { continue }
                for entry in group.entries {
                    if let flat = flatten(entry, section: word,
                                          crumb: places[entry.id] ?? "") {
                        out.append(flat)
                    }
                }
            }
        }
        return out
    }

    private static func flatten(_ entry: SettingsEntry, section: String,
                                crumb: String) -> Entry? {
        var kind: String
        var on: Bool?
        switch entry.row.kind {
        case .toggle(_, let isOn): kind = "toggle"; on = isOn
        case .pick(_, _, let selected): kind = "pick"; on = selected
        case .send: kind = "send"
        case .custom(let custom):
            kind = "custom"
            if case .packKind = custom { on = entry.row.checked }
        case .submenu: kind = "submenu"
        case .info, .divider: return nil
        }
        return Entry(id: entry.row.id, title: entry.row.title, crumb: crumb,
                     section: section, kind: kind, on: on)
    }
}
