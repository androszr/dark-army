import Foundation

/// Finds a Settings row by its id, for the two ways Dark Army opens Settings at
/// a row (a Needs you proposal, Mission Control's open request), and flattens
/// the inventory the daemon is given. **A projection of the one tree**
/// (`SettingsMenuModel.rows` through `SettingsSearch.groups` and
/// `SettingsSections.pages`); no second inventory lives here.
enum SettingsLocator {
    /// One flattened row, as the daemon's `clean_inventory` reads it.
    struct Entry: Equatable {
        var id: String
        var title: String
        var crumb: String
        /// A `SettingsSectionID` raw value, or `footer`.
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

    /// The hit for a row id, or nil. The sidebar foot's rows (the kill switch,
    /// Restart, Quit) give `section == nil`.
    static func hit(rowId: String, rows: [SettingsRow]) -> SettingsSearch.Hit? {
        let groups = SettingsSearch.groups(rows)
        for page in SettingsSections.pages(groups) {
            for group in page.groups {
                guard let entry = group.entries.first(where: { $0.id == rowId })
                else { continue }
                return SettingsSearch.Hit(
                    section: page.id,
                    crumb: SettingsSearch.crumb(section: page, group: group,
                                                entry: entry),
                    entry: entry,
                    projectRoot: SettingsSearch.projectRoots(group.entries)[entry.id])
            }
        }
        if let entry = SettingsSections.footer(groups).first(where: { $0.id == rowId }) {
            return SettingsSearch.Hit(section: nil, crumb: SettingsSearch.footerCrumb,
                                      entry: entry, projectRoot: nil)
        }
        return nil
    }

    /// Every row a person can reach, flattened in page order and then the
    /// foot: no divider and no info line, kinds named, `on` where the row is
    /// a switch or a chosen pick.
    static func entries(rows: [SettingsRow]) -> [Entry] {
        let groups = SettingsSearch.groups(rows)
        var out: [Entry] = []
        for page in SettingsSections.pages(groups) {
            for group in page.groups {
                for entry in group.entries {
                    if let flat = flatten(entry, section: page.id.rawValue,
                                          crumb: SettingsSearch.crumb(
                                            section: page, group: group,
                                            entry: entry)) {
                        out.append(flat)
                    }
                }
            }
        }
        for entry in SettingsSections.footer(groups) {
            if let flat = flatten(entry, section: "footer",
                                  crumb: SettingsSearch.footerCrumb) {
                out.append(flat)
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
        case .custom: kind = "custom"
        case .submenu: kind = "submenu"
        case .info, .divider: return nil
        }
        return Entry(id: entry.row.id, title: entry.row.title, crumb: crumb,
                     section: section, kind: kind, on: on)
    }
}
