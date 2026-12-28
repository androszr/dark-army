import Foundation

/// One question before a Settings press that cannot be taken back. `rowId`
/// and `action` together name what is asked, so two rows about one device are
/// two different questions.
struct SettingsAsk: Equatable, Identifiable {
    var rowId: String
    var action: SettingsRow.CustomAction
    var title: String
    var detail: String
    var act: String
    var keep: String
    /// `settings_question_answered`'s `question`.
    var question: String

    var id: String { rowId + "|" + String(describing: action) }
}

/// The table of questions. Read fresh from the facts every time, so a
/// question whose facts moved no longer equals the one on screen.
enum SettingsAsks {
    /// What a question may name. Every field is what the row was drawn from.
    struct Facts {
        /// Device id to name, paired phones only.
        var devices: [String: String] = [:]
        /// Phones that hold an away grant.
        var awayDevices: Set<String> = []
        /// Enrolled root to label.
        var projects: [String: String] = [:]
        var installedPacks: Set<String> = []
        /// Account id to label.
        var accounts: [String: String] = [:]
        var scratch: ScratchSpaceReport?
        var scratchBusy = false
        var restore = DaemonClient.SettingsRestore()
        var deskKeyHeld = false
    }

    /// Whether this action never runs without its question.
    static func asks(_ action: SettingsRow.CustomAction) -> Bool {
        switch action {
        case .unpair, .awayOff, .unenrol, .installPack, .stopPackSync, .removeAccount,
             .accountHandoffNow, .freeScratch, .restoreSettings, .copyDeskToken,
             .killSwitch:
            return true
        default:
            return false
        }
    }

    static let unenrolDetail =
        "Dark Army stops watching this project and it leaves the list. Its cards "
        + "stay on the board; enrol it again from + or Settings."

    /// What an install really does (`pack_install`,
    /// `enrollment.commit_new_files`).
    static let packInstallDetail = "Adds about 180 to 200 files: agent "
        + "instructions, skills and checks; the iOS and web packs also add "
        + "GitHub workflows that build and deploy. New files are committed to "
        + "the current branch. Files of yours are kept: Dark Army only adds "
        + "its own section to CLAUDE.md and AGENTS.md and its entries to "
        + ".claude/settings.json, and leaves those for you to commit."

    private static func packKind(_ profile: String) -> String {
        switch profile {
        case "web": return "a web app"
        case "ios": return "an iOS app"
        case "mac": return "a Mac app"
        case "both": return "a web and iOS app"
        default: return "a \(profile) app"
        }
    }

    /// The question for `action` on the row `rowId`, or nil where there is
    /// none to ask: the action never asks, or what it names has gone.
    static func ask(for action: SettingsRow.CustomAction, rowId: String,
                    facts: Facts) -> SettingsAsk? {
        func make(_ question: String, _ title: String, _ detail: String,
                  _ act: String, _ keep: String = "Keep it") -> SettingsAsk {
            SettingsAsk(rowId: rowId, action: action, title: title, detail: detail,
                        act: act, keep: keep, question: question)
        }
        switch action {
        case .unpair(let id):
            guard let name = facts.devices[id] else { return nil }
            return make("unpair", "Un-pair \(name)?",
                        "It can no longer answer or start anything. To use it again, "
                            + "pair it with a new code.", "Un-pair")
        case .awayOff(let id):
            guard let name = facts.devices[id], facts.awayDevices.contains(id) else {
                return nil
            }
            return make("end_away", "End away access for \(name) now?",
                        "At home it works as before.", "End it now")
        case .unenrol(let root):
            guard let label = facts.projects[root] else { return nil }
            return make("unenrol", "Un-enrol \(label)?", unenrolDetail, "Un-enrol")
        case .installPack(let root, let profile):
            guard let label = facts.projects[root] else { return nil }
            return make("install_pack",
                        "Install the agent pack for \(packKind(profile)) in \(label)?",
                        packInstallDetail, "Install", "Not now")
        case .stopPackSync(let root):
            guard let label = facts.projects[root], facts.installedPacks.contains(root)
            else { return nil }
            return make("stop_pack", "Stop updating the agent pack in \(label)?",
                        "The files stay as they are.", "Stop updating")
        case .removeAccount(let id):
            guard let label = facts.accounts[id] else { return nil }
            return make("remove_account", "Remove \(label)?",
                        "Takes Dark Army's settings back out of this account's folder "
                            + "and forgets it. The folder and its sign-in stay.",
                        "Remove")
        case .accountHandoffNow:
            return make("hand_off", "Hand off running sessions now?",
                        "Asks every running session that has another account with "
                            + "room to hand its work over now. Needs the switch above.",
                        "Hand off", "Not now")
        case .freeScratch:
            guard let report = facts.scratch,
                  ScratchSpaceRules.canFree(report, measuring: facts.scratchBusy,
                                            freeing: false) else { return nil }
            return make("free_folders",
                        "Free \(ScratchSpaceRules.amount(report.freeableBytes))?",
                        ScratchSpaceRules.freeTooltip, "Free it", "Keep them")
        case .restoreSettings(let stamp):
            let r = facts.restore
            guard r.available, r.readable, !r.same, !stamp.isEmpty, r.stamp == stamp else {
                return nil
            }
            var detail = r.currentKeys < 0
                ? "The file now cannot be read. "
                : "The file now holds \(r.currentKeys). "
            detail += "Your current settings file is kept beside it first, then Dark "
                + "Army restarts."
            if !r.consentBack.isEmpty {
                detail += " These come back from the copy too: "
                    + r.consentBack.joined(separator: ", ") + "."
            }
            return make("restore_settings",
                        "Put back \(r.prevKeys) settings and restart?", detail,
                        "Put back and restart", "Keep mine")
        case .copyDeskToken:
            guard facts.deskKeyHeld else { return nil }
            return make("copy_desk_key", "Copy the desk key?",
                        SettingsMenuModel.deskTokenTooltip
                            + " It leaves the clipboard after a minute.",
                        "Copy it", "Not now")
        case .killSwitch:
            return make("stop_everything", "Stop everything now?",
                        SettingsMenuModel.killTooltip, "Stop everything", "Keep running")
        default:
            return nil
        }
    }
}
