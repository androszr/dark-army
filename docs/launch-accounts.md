# Launch accounts: which Claude account a new session uses

Someone who pays for more than one Claude subscription can register each
extra one with Dark Army and choose which account the sessions Dark Army
opens will use. This page is the long-form contract. `docs/context-board.md`
(under `dispatch.py`) and `docs/context-host.md` (under *Rate-limit windows*)
point here.

**It is off until switched on, and off changes nothing.** With
`launch_accounts_enabled` false every argv is byte-equal to what it was
before the feature, no card records an account, no row carries `account`,
and the account ledger is never even loaded.

## An account is a folder

Claude Code keeps everything for one sign-in — `settings.json`,
`.claude.json`, the keychain entry it names, `projects/` — in one folder,
`~/.claude` unless `CLAUDE_CONFIG_DIR` names another. An extra account is
therefore just another such folder. **Main** is `~/.claude`; it is implicit,
always ready and never stored.

The registered accounts live in `preferences.json` alone
(`launch_accounts`: `[{id, label, config_dir, managed}]`), cleaned on every
read by `launch_accounts.normalise`: a bad id or label, a relative folder, the
main folder, the home folder (or anything above it), anything under
`~/.dark-army` or `~/.bob-companion`, a duplicate folder (by realpath), id or
label, and anything past `MAX_ACCOUNTS` (4) are dropped. The folder is stored
as its realpath. `managed` marks a folder Dark Army prepared and resyncs.

**No folder ever rides a snapshot or a door.** The list reaches the panel on
its stdin context push only; `api_server.py` names no folder, choice or
ceiling, and none of the six verbs is on `LAN_ACTIONS` or `REMOTE_ACTIONS`.
A phone sees an account only as a row's `account` label and a card's
`account_line`.

## The three choices

`launch_account_choice`, "Sessions start on" in Settings ▸ Board ▸ Accounts
(the plan's "New sessions use"; the panel may not carry the string "New
session", which is the daemon's own unnamed-row word):

- **Automatic** (`auto`, the default) — Main, then the first ready account
  with room once Main has used `SWAP_AT_PERCENT` (90%, the strip's red line,
  `menu_format.USAGE_CRIT_PERCENT`) of its five-hour **or** seven-day window.
  An account with no reading yet counts as room for an ordinary launch.
  With every account near its limit, Main.
- **Main** (`main`) — always Main, however full.
- **An account by id** — always that account, even near its own limit (the
  log says `pinned, near its limit`). One that is not ready launches on Main
  with the reason `<label> is not ready`.

A choice naming an account that has gone reads **Main**, never Automatic: a
pinned account that vanished must not silently become a policy the person
did not pick. `launch_accounts.choose` is the whole rule, pure.

**Ready** means the folder reads `current` (`account_setup.status`, read on
the menu bar's limits worker) **and** a session from it has reported at
least once (`seen_at` in the ledger) — the credential-free sign that the
person signed in there. Dark Army never reads a credential.

## The argv lead, and why not the environment

A launch is pointed at an account by its argv:
`/usr/bin/env CLAUDE_CONFIG_DIR=<folder> <claude> …`
(`dispatch.account_argv`). Not `env=`: the pty broker's allow-list,
`LAUNCH_SCRIPT`'s `ALLOWED_ENV` and the login shell each drop or override an
inherited variable, and the lead works on an old broker and an old launch
helper alike. `dispatch.py`'s property 5 still holds — the lead is two
constant elements and the realpath of a registered folder, never anything a
card wrote, and the prompt is still last. `NOTIFY_SCRIPT` and `LAUNCH_SCRIPT`
are unchanged; `hooks.py` never names `CLAUDE_CONFIG_DIR`.

**Folder trust follows the account.** Claude Code reads "trust this folder?"
answers from `$CLAUDE_CONFIG_DIR/.claude.json`, so trust written only to
Main's `~/.claude.json` left every launch on another account on the trust
screen, where no hook fires (the 12 Dec 2026 autopilot stall). Every launch
on another account first copies Main's trust for the enrolled projects and
the folders under them into that account's file
(`trust_marks.copy_to_account`, from `_wrap_on_account`), and a card start
also writes `trust_enrolled` for its folder and root there
(`dispatch.argv_config_dir` reads the folder back off the argv). Neither
lists a key in the grants file, nor creates the account's file.

## The ten seams, and what stays on Main

`_account_wrap(tool, argv)` chooses on the daemon loop at the instant of the
launch and re-checks the folder on the executor (gone: Main, reason `folder
missing`); one log line names the account and why. Claude only — any other
tool's argv comes back untouched. It is called at:

1. `_dispatch_card_locked` — Start, *Start in a new tab*, `start_project`,
   the queue drain, the start after a plan, autopilot and batch Start. A card
   that waited in the queue chooses with the readings at replay time.
2. `_refine_card_locked` — a plan run.
3. `_refine_cards_locked` — a batch plan run.
4. `_ask_card_consult_locked` — a consult.
5. `open_adhoc_terminal` — + TERMINAL with Claude.
6. `_spawn_merge_fix_locked` — Fix, when its tool is Claude.
7. `_spawn_card_review_locked` — Run review.
8. `_spawn_review_merge_locked` — Review & merge.
9. `start_review` (`daemon_review.py`) — review runs, deploys and branch
   merges, when their tool is Claude.
10. `open_account_login` — the sign-in terminal, always the named account.
    It opens in an **enrolled project** — Dark Army's own checkout when
    enrolled, else the first enrolled root by path — **not** the account
    folder, as the plan first said. A session in the account folder (under
    home, where every key walk-up stops) sends hooks with no project key,
    the door refuses them, and the account could never become ready. In an
    enrolled project its hooks carry that project's key and are admitted;
    the account still rides the argv lead, so its transcript lands under the
    account folder and that first report sets `seen_at`. Nothing is
    enrolled for it, an unkeyed message is still refused, and a refused
    message's transcript path is never trusted. With nothing enrolled, Sign
    in is refused in words. Because it opens where cards run, it is an
    **ad-hoc launch** held to `open_adhoc_terminal`'s rules under
    `_dispatch_lock`: `dispatch.adhoc_guard` against `_launch_inflight`
    for that root (a card starting there refuses it, in words on the
    account row), and an `_adhoc_launches` entry from the spawn receipt, so
    binding by elimination never hands the sign-in session to a card.

Seams 1–3 write the label into the card's `run_account` column (board v36)
in their existing `update(..., bump=False)`, and only after a spawn that
succeeded; a batch Start writes the head's label onto every member in its
marking update. The key is written only when there is a label, or an
earlier run's to clear, so with the switch off every update is
byte-identical to before. `_decorate_card_for_snapshot` composes `account_line` — "Ran on
account <label>" — which both clients draw verbatim; absent when nothing was
recorded.

**Stays on Main by decision:** Mission Control's main terminal
(`open_mission`) and the small `claude -p` helpers (card text, priority,
session titles) and the `claude agents` poller. They are Dark Army's own
background work and bill Main.

**A new Mission Control tab takes the least used account.** The Comm tab's
**+** (`open_mission_tab` → `_spawn_mission_terminal(least_used=True)`) runs
on the ready account that has spent the least of its usage —
`launch_accounts.least_used`, pure: an account's share is the larger of its
five-hour and seven-day percents (a passed reset reads 0), compared in whole
percents. Main, the tab's account before this rule, on a tie, while Main has
no reading and with the switch off; an account with no reading is never
chosen. It ignores "Sessions start on": the tab's rule is its own. The
account rides the same argv lead through `_wrap_on_account`, the folder
re-checked on the executor.

## Remote Control on the second account

A Claude session Dark Army launches on the **second** Claude account — the
first registered one, Main being the first — starts with Remote Control on:
`_wrap_on_account` adds `dispatch.REMOTE_CONTROL_FLAG` (`--remote-control=`)
straight after the executable when `launch_accounts.remote_control_for`
says so. The `=` form is load-bearing: the CLI's option is
`--remote-control [name]`, an optional value, so a bare flag would take a
following prompt as the session's name; the empty value in one element maps
to "on" in the CLI's own parser and swallows nothing. An account entry may
carry `remote_control` (a bool, carried by `normalise` only when stored as
one) to override the default either way; an absent key is the default, so
a list written by an older build reads as before, and an older build drops
the key on read. Main's argv is never touched, and a session the person
starts by hand on that folder is unaffected — this is a launch flag, not
the account's `.claude.json` setting.

## Attribution

A session belongs to the account whose folder its transcript sits under
(`launch_accounts.attribute`, component-aware: `/a/acct` never claims
`/a/acct2`): Main under `~/.claude`, a registered account's id, `other` for
anything else, Main while unknown. `_session_account` memoises per session.
Rows carry `account` — the registered label, or `Other` for a folder
nobody registered (a session hand-run under its own `CLAUDE_CONFIG_DIR`) —
on every Claude row that is not Main's, whether or not the switch is on, so
such a session is kept out of Main's chips, signals and goal gate exactly as
the strip keeps it out. Main rows carry no key.

Everything that reads a five-hour window reads **one account's**:
`limits.claude_payloads(…, account="")` keeps Main's rows for the strip, the
footer and the API; `signals.evaluate_global` groups Claude rows by account
(a non-main budget is the rule `budget:<label>`, its text naming the
account); the panel's footer draws a chip per account ("Claude · <label>");
`limit_resume` waits for the session's **own** account's reset.

## Readings and the ledger

`launch_account_readings()` gives `{id: reading + seen_at}` for Main and every
account: the newest live payload (`limits.pick_live`), else the remembered
one; a window whose reset has passed reads 0. The ledger,
`~/.dark-army/account-readings.json` (0600, in `paths._PRIVATE_FILES`), is
written on the snapshot executor by `_observe_account_readings` only when a
whole percent or a reset moved, or an account reports for the first time.
A corrupt file reads empty. `other` is never recorded.

## Goals and the queue

Autopilot judges and launches on **one** account: `_goal_window_reading`
— for the gate and for the goal card's own line alike, each at its goal's
share — reads the account `_launch_account_for("claude", ceiling=share,
unknown_holds=True)` chooses, and `_flush_goal_starts` passes the same share
as `account_ceiling` to `dispatch_card` — an internal keyword, never read
from a payload. For a goal an account with no reading **holds**: the gate
cannot vouch for a budget it cannot see.

## Setting a folder up, and resync

`account_setup.py` points the main install's own routines at the folder —
`hooks.install_claude_hooks`, `statusline.install_statusline`,
`hooks._set_claude_title_env`, `channel_install.install_in` — after a
timestamped `settings.json.<stamp>.bak`. **A real file, never a link to the
main `settings.json`**: an atomic replace through a link turns it into a
file, the main file carries the person's `env` block (an API key there
would bill the main account), and a backup of a link means nothing. A status
line of the person's own in that folder is left alone (`foreign_statusline`)
and the machine-wide chain file is never touched. **The hooks are judged
apart from the status line**: Dark Army's groups out of date read `stale`
ahead of `foreign_statusline`, so resync rewrites them and Settings offers
Repair even in a folder with a status line of its own — a renamed hook
script must never leave that folder's sessions reporting nothing. The channel is registered
with the CLI run under `CLAUDE_CONFIG_DIR=<folder>`, remove-first, keyed on a
per-folder signature in `channel-install-accounts.json`.

Remove takes Dark Army's groups, status line and channel back out (after a
copy) and forgets the account; the folder and its sign-in stay. Removing the
pinned account sets the choice to Main. A set-up that worked with
something to say (its own status line, the channel not registered yet) is
a note (`account_note`), drawn plainly; only a refusal (`account_error`)
reads "Not done". An account set up but not yet reported reads "Waiting for
you to sign in". At launch an `account-resync` thread
rewrites any **managed** folder that reads `stale` and re-registers a channel
whose signature moved; it never creates a folder or touches an unmanaged one.

All of this is blocking and runs on worker threads (`account-setup`,
`account-resync`, the limits worker); the AppKit thread only validates,
saves `preferences.json`, swaps the daemon's attributes whole and pushes the
context. Sign in crosses to the loop with `run_coroutine_threadsafe` and a
done-callback, never `.result()`.

## What the menu bar does not have

Clicking the menu-bar figure still opens the panel, exactly as before.
There is no menu for switching accounts; it lives in Settings alone, and the
strip's usage ring stays Main's.

## Scoped out

Codex and Grok accounts; the phone drawing `account_line` or offering the
choice; measuring per-account cost on the card's figures.
