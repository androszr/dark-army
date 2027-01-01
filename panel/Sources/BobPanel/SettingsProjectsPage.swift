import Foundation

/// The Projects section: the enrolled folders as one list, and each project's
/// rows on a page of its own (`SettingsWindowState.page`). Pure, over the
/// `submenu:projects` row `SettingsMenuModel.projectRows` built — the rows are split, never
/// rebuilt or retitled.
enum SettingsProjectsPage {
    struct ProjectItem: Equatable, Identifiable {
        /// Off the `submenu:project:<root>` id, never the label: two projects
        /// may share a label.
        var root: String
        var label: String
        /// The project's nested rows, `info:project-root:<root>` first and
        /// Un-enrol last.
        var rows: [SettingsRow]

        var id: String { root }

        /// The folder in the words its own row uses.
        var folder: String {
            rows.first { $0.id.hasPrefix("info:project-root:") }?.title ?? root
        }

        /// The installed kinds in words, off the pack's status row, never the
        /// ticks.
        var packWords: String? {
            let lead = "Agent pack: "
            guard let title = rows.first(where: { $0.id.hasPrefix("info:pack-status:") })?.title,
                  title.hasPrefix(lead) else { return nil }
            return String(title.dropFirst(lead.count))
                .components(separatedBy: " · ").first
        }

        /// "8 of 8 ready", or that nobody measured it, off its Readiness row.
        var ready: String? {
            guard let title = rows.first(where: { $0.id.hasPrefix("submenu:readiness:") })?.title
            else { return nil }
            let words = title.replacingOccurrences(of: SettingsProjectsPage.readinessWords,
                                                   with: "")
            return words.contains(" of ") ? words + " ready" : words
        }
    }

    /// Its readiness as the list says it.
    private static let readinessWords = "Readiness · "

    struct Layout: Equatable {
        var projects: [ProjectItem]
        /// What sits under the list: the enrolment line where there is one,
        /// and **Enrol a folder…**. Dividers dropped.
        var listFooter: [SettingsRow]
    }

    static let projectPrefix = "submenu:project:"

    /// The name of a project's page: its row's id, so keyed by the folder.
    static func page(root: String) -> String { projectPrefix + root }

    /// The folder a page names; nil for any other page.
    static func root(page: String?) -> String? {
        guard let page, page.hasPrefix(projectPrefix) else { return nil }
        return String(page.dropFirst(projectPrefix.count))
    }

    /// The project a page shows, while the rows still hold it.
    static func open(page: String?, in layout: Layout) -> ProjectItem? {
        guard let root = root(page: page) else { return nil }
        return layout.projects.first { $0.root == root }
    }

    static func build(projectsRow: SettingsRow) -> Layout {
        guard case .submenu(_, let nested) = projectsRow.kind else {
            return Layout(projects: [], listFooter: [])
        }
        var projects: [ProjectItem] = []
        var footer: [SettingsRow] = []
        for row in nested {
            switch row.kind {
            case .submenu(let title, let rows) where row.id.hasPrefix(projectPrefix):
                projects.append(ProjectItem(
                    root: String(row.id.dropFirst(projectPrefix.count)),
                    label: title, rows: rows))
            case .divider:
                continue
            default:
                footer.append(row)
            }
        }
        return Layout(projects: projects, listFooter: footer)
    }
}
