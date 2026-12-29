import Foundation

// Settings ▸ Accounts: which Claude account the sessions Dark Army
// opens use (`docs/launch-accounts.md`). The master switch, the "Sessions start
// on" choice and the list. Every press goes out on `Panel.send` to the menu
// bar, never the loopback API: the folders live in `preferences.json` alone.
extension SettingsMenuModel {
    static let accountsGroupId = "submenu:accounts"
    static let accountsToggleAction = "set_launch_accounts_enabled"
    static let accountChoiceAction = "set_launch_account_choice"
    static let helperChoiceAction = "set_helper_account_choice"
    static let addAccountRowId = "custom:addAccount"
    static let accountsTitle = "Use more than one Claude account"
    static let accountsTooltip =
        "Lets the sessions Dark Army opens — Start, Refine, Ask and the rest — "
        + "run on another Claude subscription you sign in to yourself. Dark "
        + "Army's own small background work stays on Main, the helper your "
        + "agents hand big jobs to follows Helpers use, and Dark Army never "
        + "sees your sign-in. Off, every session runs on your main account."
    static let thresholdsAction = "set_account_thresholds"
    static let handoffToggleAction = "set_account_handoff_enabled"
    static let handoffNowRowId = "custom:accountHandoffNow"
    static let handoffTitle = "Hand off running sessions when their account reaches its limit"
    static let handoffTooltip =
        "A session that is working when its account reaches a limit, or stops "
        + "on the usage limit, writes a full brief; Dark Army then starts a "
        + "fresh session on an account with room, in the same folder and on "
        + "the same card, and closes the old one. Lead Agents moves too."
    static let handoffNowTitle = "Hand off running sessions now"
    static let earlyMoveToggleAction = "set_account_early_move_enabled"
    static let earlyMoveTitle =
        "Move the Chief Agent and Lead Agents before their account's limit"
    static let earlyMoveTooltip =
        "When the Chief Agent's or a Lead Agents tab's account passes 80% of "
        + "five hours or 93% of seven days, and another account has at least "
        + "20 points more room, Dark Army moves that conversation to the "
        + "account with the most room at a quiet moment, with a brief. It "
        + "never moves an agent in the middle of a step, and never back until "
        + "the first account has reset."

    /// The Automatic label, composed from the two limits.
    static func automaticChoiceLabel(_ s: DaemonClient.Settings) -> String {
        "Automatic: Main, then an account with room (5h "
            + "\(s.launchAccountFiveHourPercent)% · 7d "
            + "\(s.launchAccountSevenDayPercent)%)"
    }
    static let fiveHourChoices = [80, 85, 90, 95]
    static let sevenDayChoices = [90, 93, 95, 97, 99]

    /// The plain-language state of an account nobody has signed in to yet,
    /// with the one step that finishes it.
    static let waitingForSignIn =
        "Waiting for you to sign in — then start one session there"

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

    static func accountRows(_ s: DaemonClient.Settings) -> [SettingsRow] {
        var rows: [SettingsRow] = [
            toggle(accountsTitle, action: accountsToggleAction,
                   isOn: s.launchAccountsEnabled, tooltip: accountsTooltip),
        ]
        var choices: [SettingsRow] = [
            pick(automaticChoiceLabel(s), action: accountChoiceAction,
                 value: .string("auto"), selected: s.launchAccountChoice == "auto",
                 tooltip: "Start on Main; once Main reaches either limit below, "
                     + "start on the first ready account with room."),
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

        var helperChoices: [SettingsRow] = [
            pick("Main", action: helperChoiceAction, value: .string("main"),
                 selected: s.helperAccountChoice == "main",
                 tooltip: "Helper jobs your agents hand off run where the agent runs."),
        ]
        for account in s.launchAccounts {
            helperChoices.append(pick(
                account.label, action: helperChoiceAction,
                value: .string(account.id),
                selected: s.helperAccountChoice == account.id,
                tooltip: "Helper jobs your agents hand off run on \(account.label) "
                    + "while it is ready and has room; otherwise where the agent runs."))
        }
        rows.append(submenu(
            "Helpers use", id: "submenu:helpers-use",
            tooltip: "Which account pays for the cheap helper your agents hand "
                + "big reads, new files and research to. Claude only.",
            rows: helperChoices))

        let five = s.launchAccountFiveHourPercent
        let seven = s.launchAccountSevenDayPercent
        rows.append(submenu(
            "Switch accounts at", id: "submenu:account-limits",
            tooltip: "Automatic moves on, and a hand-off starts, at whichever "
                + "limit an account reaches first.",
            rows: [
                submenu("Five-hour window  \(five)%",
                        id: "submenu:account-five-hour",
                        rows: fiveHourChoices.map { value in
                            pick("\(value)%", action: thresholdsAction,
                                 value: .map(["five_hour": String(value)]),
                                 selected: value == five)
                        }),
                submenu("Seven-day window  \(seven)%",
                        id: "submenu:account-seven-day",
                        rows: sevenDayChoices.map { value in
                            pick("\(value)%", action: thresholdsAction,
                                 value: .map(["seven_day": String(value)]),
                                 selected: value == seven)
                        }),
            ]))
        rows.append(toggle(handoffTitle, action: handoffToggleAction,
                           isOn: s.accountHandoffEnabled,
                           tooltip: handoffTooltip))
        rows.append(toggle(earlyMoveTitle, action: earlyMoveToggleAction,
                           isOn: s.accountEarlyMoveEnabled,
                           tooltip: earlyMoveTooltip))
        rows.append(SettingsRow(
            id: handoffNowRowId,
            title: handoffNowTitle,
            kind: .custom(.accountHandoffNow),
            tooltip: "Asks every running session that has another account with "
                + "room to hand its work over now. Needs the switch above.",
            disabled: !s.accountHandoffEnabled,
            danger: true))

        var list: [SettingsRow] = [
            info("Main · \(DaemonClient.LaunchAccount.main.configDir) · "
                 + accountReading(s.launchAccountMain), id: "info:account:main"),
        ]
        if !s.launchAccountMain.helperLine.isEmpty {
            list.append(info(s.launchAccountMain.helperLine,
                             id: "info:account-helpers:main"))
        }
        for account in s.launchAccounts {
            let busy = s.accountBusy.contains(account.id)
            var block: [SettingsRow] = [
                info(account.configDir, id: "info:account-folder:\(account.id)"),
                info(busy ? "Working…"
                     : "\(accountState(account)) · \(accountReading(account))",
                     id: "info:account-state:\(account.id)"),
            ]
            if !account.helperLine.isEmpty {
                block.append(info(account.helperLine,
                                  id: "info:account-helpers:\(account.id)"))
            }
            block += [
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
            block.append(SettingsRow(
                id: "custom:removeAccount:\(account.id)",
                title: "Remove",
                kind: .custom(.removeAccount(id: account.id)),
                tooltip: "Takes Dark Army's settings back out of this account's "
                    + "folder and forgets it. The folder and its sign-in stay.",
                disabled: busy,
                danger: true))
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
