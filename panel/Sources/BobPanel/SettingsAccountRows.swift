import Foundation

// Settings ▸ Board ▸ Accounts: which Claude account the sessions Dark Army
// opens use (`docs/launch-accounts.md`). The master switch, the "Sessions start
// on" choice and the list. Every press goes out on `Panel.send` to the menu
// bar, never the loopback API: the folders live in `preferences.json` alone.
extension SettingsMenuModel {
    static let accountsGroupId = "submenu:accounts"
    static let accountsToggleAction = "set_launch_accounts_enabled"
    static let accountChoiceAction = "set_launch_account_choice"
    static let addAccountRowId = "custom:addAccount"
    static let accountsTitle = "Use more than one Claude account"
    static let accountsTooltip =
        "Lets the sessions Dark Army opens — Start, Refine, Ask and the rest — "
        + "run on another Claude subscription you sign in to yourself. Sessions "
        + "already running never move, Mission Control and Dark Army's small "
        + "background helpers stay on Main, and Dark Army never sees your "
        + "sign-in. Off, every session runs on your main account."
    static let automaticChoiceLabel = "Automatic — Main, then an account with room at 90%"

    /// The plain-language state of an account nobody has signed in to yet,
    /// with the one step that finishes it.
    static let waitingForSignIn =
        "Waiting for you to sign in — then start one session there"

    /// The armed Remove's title, spelled once for the tests.
    static func removeAccountArmedTitle(_ label: String) -> String {
        "Press again: remove \(label)"
    }

    /// The five-hour reading in words, or that there is none yet.
    static func accountReading(_ account: DaemonClient.LaunchAccount) -> String {
        guard let pct = account.fiveHourPct else { return "No reading yet" }
        return "5h \(Int(pct.rounded()))% used"
    }

    /// Whether the account can take a session now, in words.
    static func accountState(_ account: DaemonClient.LaunchAccount) -> String {
        if account.ready { return "Ready" }
        if account.status == "current" && !account.seen {
            return waitingForSignIn
        }
        let words = account.statusWords
        if words.isEmpty { return "Checking…" }
        return words.prefix(1).uppercased() + words.dropFirst()
    }

    static func accountRows(_ s: DaemonClient.Settings,
                            removeArmed: String? = nil) -> [SettingsRow] {
        var rows: [SettingsRow] = [
            toggle(accountsTitle, action: accountsToggleAction,
                   isOn: s.launchAccountsEnabled, tooltip: accountsTooltip),
        ]
        var choices: [SettingsRow] = [
            pick(automaticChoiceLabel, action: accountChoiceAction,
                 value: .string("auto"), selected: s.launchAccountChoice == "auto",
                 tooltip: "Start on Main; once Main has used 90% of its five-hour "
                     + "allowance, start on the first ready account with room."),
            pick("Main", action: accountChoiceAction, value: .string("main"),
                 selected: s.launchAccountChoice == "main",
                 tooltip: "Every new session on your main account."),
        ]
        for account in s.launchAccounts {
            choices.append(pick(account.label, action: accountChoiceAction,
                                value: .string(account.id),
                                selected: s.launchAccountChoice == account.id,
                                tooltip: "Every new session on \(account.label), "
                                    + "even near its limit."))
        }
        rows.append(submenu("Sessions start on", id: "submenu:new-sessions-use",
                            tooltip: "Which account the next session Dark Army opens "
                                + "signs in as. Sessions already running stay where "
                                + "they are.",
                            rows: choices))

        var list: [SettingsRow] = [
            info("Main · \(DaemonClient.LaunchAccount.main.configDir) · "
                 + accountReading(s.launchAccountMain), id: "info:account:main"),
        ]
        for account in s.launchAccounts {
            let busy = s.accountBusy.contains(account.id)
            var block: [SettingsRow] = [
                info(account.configDir, id: "info:account-folder:\(account.id)"),
                info(busy ? "Working…"
                     : "\(accountState(account)) · \(accountReading(account))",
                     id: "info:account-state:\(account.id)"),
                SettingsRow(id: "custom:accountLogin:\(account.id)", title: "Sign in…",
                            kind: .custom(.accountLogin(id: account.id)),
                            tooltip: "Opens a Terminal window on this account for "
                                + "you to sign in. Dark Army never sees your sign-in.",
                            disabled: busy),
            ]
            if account.status == "stale" || account.status == "not_set_up" {
                block.append(SettingsRow(
                    id: "custom:repairAccount:\(account.id)", title: "Repair",
                    kind: .custom(.repairAccount(id: account.id)),
                    tooltip: "Writes Dark Army's live updates, status line and "
                        + "session channel back into this account's settings, "
                        + "keeping a copy of the file first.",
                    disabled: busy))
            }
            let armed = removeArmed == account.id
            block.append(SettingsRow(
                id: "custom:removeAccount:\(account.id)",
                title: armed ? removeAccountArmedTitle(account.label) : "Remove",
                kind: .custom(.removeAccount(id: account.id)),
                tooltip: "Takes Dark Army's settings back out of this account's "
                    + "folder and forgets it. The folder and its sign-in stay.",
                disabled: busy,
                danger: armed))
            list.append(submenu(account.label, id: "submenu:account:\(account.id)",
                                rows: block))
        }
        rows.append(submenu("Your accounts", id: "submenu:account-list", rows: list))

        let adding = s.accountBusy.contains("new")
        rows.append(SettingsRow(
            id: addAccountRowId,
            title: adding ? "Adding an account…" : "Add an account…",
            kind: .custom(.addAccount),
            tooltip: "Makes a folder for another Claude subscription (or uses one "
                + "you have), prepares it, and opens a Terminal window where you "
                + "sign in yourself.",
            disabled: adding))
        if !s.accountError.isEmpty {
            rows.append(info("Not done: \(s.accountError)", id: "info:account-error"))
        }
        if !s.accountNote.isEmpty {
            rows.append(info("Set up. Note: \(s.accountNote)", id: "info:account-note"))
        }
        return rows
    }
}
