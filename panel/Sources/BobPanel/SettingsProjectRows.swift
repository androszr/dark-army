import Foundation

// The Projects group: one submenu per enrolled root with its agent-pack
// rows, plus Enrol a folder…. Split out of `SettingsMenuModel.swift` on
// 20 Sep 2026.
extension SettingsMenuModel {
    static let packProfiles: [(id: String, label: String)] = [
        ("web", "Web"),
        ("ios", "iOS"),
        ("both", "Both"),
        ("mac", "Mac app"),
    ]

    static func projectRows(_ enrollment: Enrollment,
                                    unenrolArmed: String?,
                                    pack: DaemonClient.AgentPack,
                                    packArmed: String?,
                                    stopSyncArmed: String?,
                                    agentModels: DaemonClient.AgentModels = DaemonClient.AgentModels(),
                                    deployRemotes: [String: DeployRemoteSetting] = [:],
                                    quietRoots: Set<String> = [],
                                    agentIssueRoots: Set<String> = [],
                                    githubNotes: [String: String] = [:]
    ) -> [SettingsRow] {
        var rows: [SettingsRow] = []
        if !enrollment.available {
            rows.append(info("This daemon does not report enrolment",
                             id: "info:enrollment"))
        } else if enrollment.enrolled.isEmpty {
            rows.append(info("No project is enrolled", id: "info:enrollment"))
        } else {
            for project in enrollment.enrolled {
                let armed = unenrolArmed == project.root
                var nested: [SettingsRow] = [
                    info(project.root, id: "info:project-root:\(project.root)"),
                ]
                nested.append(contentsOf: packRows(
                    for: project.root, pack: pack,
                    packArmed: packArmed, stopSyncArmed: stopSyncArmed))
                nested.append(SettingsRow(
                    id: "custom:knowledge:\(project.root)",
                    title: "Knowledge",
                    kind: .custom(.knowledge(root: project.root))))
                nested.append(SettingsRow(
                    id: "custom:manualChecks:\(project.root)",
                    title: "Checks",
                    kind: .custom(.manualChecks(root: project.root))))
                nested.append(readinessRow(enrollment, root: project.root))
                nested.append(hardRulesRow(enrollment, root: project.root))
                nested.append(SettingsRow(
                    id: "custom:githubRemote:\(project.root)",
                    title: "Make a private GitHub repository",
                    kind: .custom(.githubRemote(root: project.root)),
                    tooltip: "With this Mac's signed-in GitHub tool (gh): a "
                        + "private repository named after the folder becomes "
                        + "its origin. Nothing is pushed. A remote is optional."))
                if let note = githubNotes[project.root], !note.isEmpty {
                    nested.append(info("    \(note)",
                                       id: "info:githubRemote:\(project.root)"))
                }
                if agentModels.available {
                    nested.append(submenu(
                        "Agent models",
                        id: projectAgentModelsPrefix + project.root,
                        tooltip: "This project's own choices. Inherit keeps "
                            + "the machine-wide setting for that row.",
                        rows: agentModelRows(agentModels, root: project.root)))
                }
                nested.append(submenu(
                    "Deploy",
                    id: "submenu:deploy:\(project.root)",
                    tooltip: "Where the board's Deploy pushes this project, and "
                        + "whether that remote is public. A public remote, or one "
                        + "not marked, gets the stricter security check.",
                    rows: deployRows(root: project.root,
                                     setting: deployRemotes[project.root]
                                        ?? DeployRemoteSetting())))
                nested.append(divider("quiet:\(project.root)"))
                nested.append(contentsOf: quietRows(
                    root: project.root, quiet: quietRoots.contains(project.root)))
                nested.append(divider("issues:\(project.root)"))
                nested.append(contentsOf: issueRows(
                    root: project.root,
                    on: agentIssueRoots.contains(project.root)))
                nested.append(divider("unenrol:\(project.root)"))
                nested.append(SettingsRow(
                    id: "custom:unenrol:\(project.root)",
                    title: armed ? "Un-enrol — really?" : "Un-enrol",
                    kind: .custom(.unenrol(root: project.root))))
                rows.append(submenu(
                    project.label,
                    id: "submenu:project:\(project.root)",
                    rows: nested))
            }
        }
        rows.append(divider("projects-end"))
        rows.append(SettingsRow(
            id: "custom:enrolFolder",
            title: "Enrol a folder…",
            kind: .custom(.enrolFolder)))
        return rows
    }

    /// The project's readiness for unattended work: the same rows the goal
    /// card draws, from `enrollment.readiness`, in the daemon's words. "Not
    /// measured yet" where the table has no row for the root.
    static func readinessRow(_ enrollment: Enrollment, root: String) -> SettingsRow {
        guard let summary = enrollment.readiness?.summary(for: root),
              !summary.items.isEmpty else {
            return submenu(
                "Readiness · not measured yet",
                id: "submenu:readiness:\(root)",
                rows: [info("Dark Army has not measured this project yet",
                            id: "info:readiness:\(root):none")])
        }
        var rows: [SettingsRow] = []
        for item in summary.items {
            var words = "\(item.passes ? "✓" : "✗") \(item.label) · \(item.stateWord)"
            if !item.detail.isEmpty { words += " — \(item.detail)" }
            rows.append(info(words, id: "info:readiness:\(root):\(item.id)"))
            if !item.passes, !item.fix.isEmpty {
                rows.append(info("    \(item.fix)",
                                 id: "info:readiness:\(root):\(item.id):fix"))
            }
        }
        return submenu(
            "Readiness · \(summary.score) of \(summary.total)",
            id: "submenu:readiness:\(root)",
            tooltip: "A warning, never a gate: you can still press Start.",
            rows: rows)
    }

    /// The project's hard rules, in the daemon's one line
    /// (`readiness.rules.line`), pressing which opens the list. "Not measured
    /// yet" where the table has no `rules` for the root.
    static func hardRulesRow(_ enrollment: Enrollment, root: String) -> SettingsRow {
        let line = enrollment.readiness?.summary(for: root)?.rules?.line ?? ""
        return SettingsRow(
            id: "custom:hardRules:\(root)",
            title: line.isEmpty ? "Hard rules · not measured yet"
                                : "Hard rules · \(line)",
            kind: .custom(.hardRules(root: root)),
            tooltip: "Which of the project's never and always rules are "
                + "enforced and which are only asked for. A warning, never "
                + "a gate.")
    }

    /// The project's quiet switch: sound and banners, or quiet — no chime,
    /// no banner, no phone buzz. A quiet project's agents still land in
    /// Needs you and still count on the strip and the Dock.
    static func quietRows(root: String, quiet: Bool) -> [SettingsRow] {
        let action = "set_alerts_quiet_root"
        return [
            pick("Sound and banners", action: action,
                 value: .map(["root": root, "quiet": "false"]),
                 selected: !quiet),
            pick("Quiet — no sound, banner or phone buzz", action: action,
                 value: .map(["root": root, "quiet": "true"]),
                 selected: quiet),
        ]
    }

    /// The project's GitHub-issue switch (`docs/agent-issues.md`): a bug
    /// report an agent filed waits for the person to open it on GitHub, or
    /// the agents may open it themselves. The daemon still holds a public
    /// repository's report for the person whatever this says.
    static func issueRows(root: String, on: Bool) -> [SettingsRow] {
        let action = "set_agent_issues_root"
        return [
            pick("Bug reports wait for you to open them on GitHub",
                 action: action,
                 value: .map(["root": root, "on": "false"]),
                 selected: !on),
            pick("Agents may open GitHub issues — private repositories only",
                 action: action,
                 value: .map(["root": root, "on": "true"]),
                 selected: on),
        ]
    }

    /// The project's Deploy page: the remote, the press that changes it,
    /// and Private / Public / Not said.
    static func deployRows(root: String, setting: DeployRemoteSetting) -> [SettingsRow] {
        let action = "set_deploy_remote_root"
        return [
            info(setting.remoteLine, id: "info:deploy-remote:\(root)"),
            SettingsRow(
                id: "custom:deployRemote:\(root)",
                title: "Set the remote…",
                kind: .custom(.deployRemote(root: root, current: setting.remote))),
            divider("deploy-visibility:\(root)"),
            pick("Private", action: action,
                 value: .map(["root": root, "public": "false"]),
                 selected: setting.visibility == "private"),
            pick("Public — stricter security check", action: action,
                 value: .map(["root": root, "public": "true"]),
                 selected: setting.visibility == "public"),
            pick("Not said — checked as public", action: action,
                 value: .map(["root": root, "public": ""]),
                 selected: setting.visibility == "unset"),
        ]
    }

    static func packRows(
        for root: String,
        pack: DaemonClient.AgentPack,
        packArmed: String?,
        stopSyncArmed: String?
    ) -> [SettingsRow] {
        guard pack.available else { return [] }
        if pack.isSelf(root) {
            return [info(
                "Dark Army does not install the pack into its own project",
                id: "info:pack-self:\(root)")]
        }
        if pack.isInstalling(root) {
            return [info("Installing the agent pack…",
                         id: "info:pack-installing:\(root)")]
        }
        var rows: [SettingsRow] = []
        let installed = pack.project(root: root)
        if let installed {
            rows.append(info(
                packSyncLine(installed),
                id: "info:pack-status:\(root)"))
        }
        let submenuTitle = installed == nil
            ? "Install agent pack" : "Re-install agent pack"
        rows.append(submenu(
            submenuTitle,
            id: "submenu:pack:\(root)",
            rows: (pack.profiles.isEmpty ? packProfiles : pack.profiles).map { option in
                let key = "\(root)|\(option.id)"
                let title = packArmed == key
                    ? "\(option.label) — overwrite files?" : option.label
                return SettingsRow(
                    id: "custom:installPack:\(root):\(option.id)",
                    title: title,
                    kind: .custom(.installPack(root: root, profile: option.id)),
                    checked: option.id == installed?.profile)
            }))
        if installed != nil {
            let stopArmed = stopSyncArmed == root
            rows.append(SettingsRow(
                id: "custom:stopPackSync:\(root)",
                title: stopArmed ? "Stop syncing — really?" : "Stop syncing",
                kind: .custom(.stopPackSync(root: root))))
        }
        return rows
    }

    static func packSyncLine(_ project: DaemonClient.AgentPackProject,
                                     now: Date = Date()) -> String {
        let name = project.profile.isEmpty ? "pack" : project.profile
        if project.lastResult != "ok" && !project.lastResult.isEmpty {
            return "Agent pack: \(name) · last sync: \(project.lastResult)"
        }
        guard project.lastSyncAt > 0 else {
            return "Agent pack: \(name)"
        }
        let age = now.timeIntervalSince1970 - project.lastSyncAt
        if age < 15 {
            return "Agent pack: \(name) · synced just now"
        }
        return "Agent pack: \(name) · synced \(relativeSpan(age)) ago"
    }
}
