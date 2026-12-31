# Launch accounts: which Claude account a new session uses

Someone who pays for more than one Claude subscription can register each
extra one with Dark Army and choose which account the sessions Dark Army
opens will use. This page is the long-form contract. `docs/context-board.md`
(under `dispatch.py`) and `docs/context-host.md` (under *Rate-limit windows*)
point here.

**It is off until switched on.** With `launch_accounts_enabled` false no
argv gets an account lead, no card records an account, no row carries
`account`. The account ledger is still kept, for Main's reading alone
(*Readings and the ledger*). Remote Control and the session name (*Remote
Control is on for every account*) do not depend on the switch.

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
The shunt wrappers also read a folder, by id, from `preferences.json` on the
same Mac (*Helpers on another account*); it never leaves that file, the
panel's stdin and the wrappers' own process.

**No folder ever rides a snapshot, the phone or the relay.** The list reaches
the panel on its stdin context push only; `api_server.py` names a folder on one
loopback-only read alone, `GET /api/claude-accounts` (*Other apps on this Mac ask which account*): any
process on this Mac can already read the same folders in `preferences.json`, a
browser page cannot read the answer, and it is on no snapshot, sealed door or
relay route. None of the
six folder verbs (switch, add, remove, repair, sign in, and the choice's own
panel route) is on `LAN_ACTIONS` or `REMOTE_ACTIONS`. Three **dial** verbs
joined both tuples on 13 Dec 2026 (*The phone's Accounts page*), and the
state frame carries an `accounts` section; it names accounts by id and label
only, never a folder, email or reset clock. A phone otherwise sees an account
as a row's `account` label and a card's `account_line`, which the phone's card screen draws verbatim (`docs/phone-contract.md`, *The card screen says which account ran it*).

## The three choices

`launch_account_choice`, "Sessions start on" in Settings ▸ Accounts
(the plan's "New sessions use"; the panel may not carry the string "New
session", which is the daemon's own unnamed-row word):

- **Automatic** (`auto`, the default) — Main, then the first ready account
  with room once Main has used its five-hour limit (`SWAP_AT_PERCENT`, 90%,
  the strip's red line, `menu_format.USAGE_CRIT_PERCENT`) **or** its seven-day
  limit (`SEVEN_DAY_SWAP_AT_PERCENT`, 97%) — each editable, see *Two
  thresholds*.
  An account with no reading yet counts as room for an ordinary launch.
  With every account near its limit, Main.
- **Main** (`main`) — always Main, however full.
- **An account by id** — always that account, even near its own limit (the
  log says `pinned, near its limit`). One that is not ready launches on Main
  with the reason `<label> is not ready`.

A choice naming an account that has gone reads **Main**, never Automatic: a
pinned account that vanished must not silently become a policy the person
did not pick. `launch_accounts.choose` is the whole rule, pure.

**A Review & merge never opens on a spent account**
(`launch_accounts.choose_unspent`, pure; `docs/card-worktrees.md`, *Review and
merge*). Spent is a reading at its limit, or a reviewer's limit stop whose
reset is still ahead. No reading counts as room, and a full reading with no
reset time counts only for 30 minutes. Off or Main: Main unless spent. Pinned:
that account or none, never another (one that is not ready falls to Main, as
above). Automatic: `choose`'s answer, else the unspent ready account with the
smallest share used, Main on a tie. With none, the press
waits in the merge line. Every other launch still uses `choose`.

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
8. `_spawn_review_merge_locked` — Review & merge, through
   `_review_account_wrap`: it chooses among unspent accounts only and refuses
   when there are none (*The three choices*).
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

**Stays on Main by decision:** the small `claude -p` helpers
(card text, priority, session titles) and the `claude agents` poller. They
are Dark Army's own background work and bill Main. The **agents'** shunt
helper (`bulk_read.py`, `code_write.py`, `research.py`, `check_loop.py`) is
not on this list: it is the agent's helper and follows **Helpers use**
(*Helpers on another account*). An account **hand-off**
may move a running Lead Agents terminal or tab to another account (*Handing
a running session over*); the next `open_mission` picks its account afresh
(below).

**A Lead Agents terminal takes the least used account.** The main terminal
(`open_mission`), the Comm tab's **+** and the Chief Agent's tab
(`_spawn_mission_terminal(least_used=True)`) run on the ready account that has spent the least of its usage —
`launch_accounts.least_used`, pure: an account's share is the larger of its
five-hour and seven-day percents (a passed reset reads 0), compared in whole
percents. **An account at its limit** (`launch_accounts.at_limit`: 100% of
either window, its reset ahead or unknown) **is never chosen**, Main
included. Main on a tie and while Main has no reading; an account with no
reading is chosen only when Main is at its limit and no read account is
under it. When every account is at its limit nothing opens and Dark Army
says so (`MISSION_ALL_AT_LIMIT_REFUSAL`); with the switch off only Main is
weighed, its argv carrying no account lead under its limit. A Lead Agents terminal is held
by no per-project or machine-wide launch bound (`adhoc_guard(lead_tab=True)`:
it is bound by its minted session id, and `_candidate_matches` never takes
its row for a card's). It ignores "Sessions start on": the tab's rule is its own. The
account rides the same argv lead through `_wrap_on_account`, the folder
re-checked on the executor.

## Remote Control is on for every account

Every Claude session Dark Army starts has Remote Control on, on Main and on
every added account, so it can be followed and steered from the Claude app of
the account it runs on. Only that account can see it
(`code.claude.com/docs/en/remote-control`). `_remote_wrap(argv, account)` adds
`dispatch.REMOTE_CONTROL_FLAG` (`--remote-control=`) straight after the
executable when `launch_accounts.remote_control_for(account)` says so. The `=`
form is load-bearing: the CLI's option is `--remote-control [name]`, an
optional value, so a bare flag would take a following prompt as the session's
name; the empty value in one element maps to "on" in the CLI's own parser and
swallows nothing. The rule is on for Main and every registered account, off
for `other`, no id or a non-account. An account entry may carry
`remote_control` (a bool, carried by `normalise` only when stored as one) to
override it either way; Main has no entry, so it is always on.

Every launch goes through it: `_wrap_on_account` (cards, planning, consults,
reviews, merges, + Terminal, hand-offs, Lead Agents and the Chief Agent),
`_account_wrap` with the accounts switch off and the Lead and Chief launch
with the switch off (both as Main), and a maintenance run (as Main). Left out:
local-model and model-router sessions (they do not talk to Anthropic, and
return before the rule), Codex and Grok (no such feature), **Sign in** (the
account has no login yet) and the short `claude -p` background calls, which
nobody follows. Split traffic sets a custom model address, for which Claude
Code starts the session with Remote Control off; the flag stays and the
session still starts. No running session is changed; `/remote-control` turns
it on in an open one.

**Sessions started by hand**, on an added account only, have it through Claude
Code's own setting: `account_setup.fill_defaults` sets
`remoteControlAtStartup: true` and `agentPushNotifEnabled: true` (Claude may
send that account's phone a notification) in the folder's `settings.json`,
each only where the key is **absent**, so a stored value of any kind stays:
"off" in `/config` stays off, "default" is filled on again at the next start.
With `remote_control: false` on the account the first is not added (a value an
earlier fill wrote is not taken back). Nothing is written when the file cannot
be read, and Main's file, an unmanaged folder and Remove are untouched.

**Turning it off.** For an account whose folder has already been filled, set
**both** `remote_control: false` on the account and "off" in that account's
`/config`; with only one of them, some of its sessions stay reachable from the
Claude app. The `/config` "off" governs only sessions started by hand: Dark
Army's own launches pass the flag whatever it says, and only
`remote_control: false` stops that. Main has no off switch in Dark Army.

**The name.** A session appears in the app under the name of its tab, passed
as `--name` (`dispatch.with_session_name`): the card's title at Start,
`refine:` / `ask:` / `fix:` / `review:` / `review+merge:` and the title for
the helpers, the pane's name on a card's hand-off, `Review · <project>`,
`Merge · <project>` or `Deploy: <project> v<version>` for a review run; a
batch, the Chief Agent, Lead Agents and maintenance already had one. A
+ Terminal, a hand-off of a session with no card, a local-model or router
session and Codex and Grok get none. Claude Code reports the name back as the
session's own, so the launch records it (`_note_launch_plan`'s `launch_name`)
and `_session_name` and the history title ignore exactly that string: Dark
Army's rows and tab titles read as before, and a `/rename` still wins. A
session with `--name` may get no `ai-title` from Claude Code, and then Dark
Army writes its own title as it does for any session without one.

## History and the spending figure

The transcript scan reads every added account's `<config_dir>/projects` beside
`~/.claude/projects`, so History, the insights, skill costs and the
dashboard's figure for today count the work done on every account. A turn is
unique by its `message_id`, so a conversation moved between accounts counts
once. The figure is kept in `spend-last.json` for the seconds after a start;
while today's files are unread it is marked still counting.

**One price rule** (`pricing.turn_cost`): the price stamped on a reply first,
else the list price with its cache writes split (five minutes 1.25x, one hour
2x; a reply with no split is all five-minute). Old days are priced by it as
they are read, so their totals rose; a session's stored estimate is priced once
more at the end of a scan (`mark:estimates_split_v1`), a measured one never.
The Costs page (`cost_breakdown.py`) splits the same priced replies by role,
card, step and helper, so its parts add up to this figure.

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
account, Main with the switch off and with no extra account too. A reading is
put together **window by window** (five-hour and weekly alike) from the live
payloads and the remembered one (`limits.pick_live`): the later reset (in
whole minutes) wins, with the same reset the higher percentage, because an
idle chat sends old lines again under a new received time. That time decides
only where a reset is missing: such a figure counts from the moment it
arrived. So a line without a window never hides it, and an old line changes
nothing. Signing one folder in to a different subscription looks the same: the
old login's figure stands until its reset passes, if that is the later one.
Each window keeps its percentage, reset and own time
(`five_hour_received_at`, `seven_day_received_at`; `received_at` is the newest
of them, and serves a file written before). A window whose reset has passed
reads 0; so does one with no reset once it is older than the window is long
(five hours, seven days). The ledger,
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
cannot vouch for a budget it cannot see. With the switch off it reads Main's
live rows and remembered reading the same way
(`launch_accounts.reading`).

## Setting a folder up, and resync

`account_setup.py` points the main install's own routines at the folder —
`hooks.install_claude_hooks`, `statusline.install_statusline`,
`hooks._set_claude_title_env`, `channel_install.install_in` — after a
timestamped `settings.json.<stamp>.bak`. It also fills two of Claude Code's own
settings, `remoteControlAtStartup` and `agentPushNotifEnabled`, where the key
is absent (`fill_defaults`); resync does the same for every managed folder it
visits, whatever its state. **A real file, never a link to the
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

Adding one is a sheet in Settings ▸ Accounts: a name, a new folder or one the
person has, and what will be written, above **Set up**. It waits for the answer
and keeps the name on a refusal (`docs/settings-window.md`).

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

## Two thresholds

`preferences.json` carries `launch_account_five_hour_percent` (default 90,
one of `launch_accounts.FIVE_HOUR_CHOICES` 80, 85, 90, 95) and
`launch_account_seven_day_percent` (default 97, one of `SEVEN_DAY_CHOICES`
90, 93, 95, 97, 99), cleaned on read by `launch_accounts.normalise_threshold`
(an unlisted value, a string or a bool reads its default). They are plain
attributes on the daemon (`set_account_thresholds`), fed at startup and by
the AppKit-thread setter. `near_limit(…, seven_day_ceiling=)` judges the
five-hour window at `ceiling` and the seven-day window at its own; without
it one ceiling judges both, as it always did, and a goal's share (autopilot)
still overrides both. `_launch_account_for` passes the two limits when no
goal share is given. Older builds ignore the three new keys.

## Handing a running session over

With **Hand off running sessions when their account reaches its limit**
(`account_handoff_enabled`, off by default, and the master switch on) a
session that is working when its account passes either limit, or stops on
the usage limit, is replaced by a fresh one on an account with room. The
policy is pure (`account_handoff.py`, `limit_resume.py`'s shape); the daemon
half is `daemon_handoff.HandoffMixin`. The long form, with the steps and the
precedence over `limit_resume`, is `docs/session-state-contract.md`,
*Account handoff*.

- **Which sessions.** Claude, in a terminal Dark Army hosts, of four kinds: a
  card run (bound by `session_id`, a goal's pilot included), Lead
  Agents' main terminal, one of its tabs, and an ad-hoc terminal. A
  pilot's successor opens on `goals.pilot_prompt` (`/autopilot <charter>`)
  above the hand-off prompt, so the skill loads before the brief; left out,
  a pilot stopped on its limit stalled the whole goal until the window
  reset. Planning runs, consults, review and merge helpers and review runs
  are out of scope.
- **Which model.** The role it continues: a card keeps its own `model` /
  `effort`, else the slot of the old session's `launch_plan`; Lead Agents and
  the Chief Agent go back through `_spawn_mission_terminal`; a cardless
  ad-hoc one keeps the observed model when it is on `dispatch.MODELS`
  (`docs/agents.md`, *Which model each one runs on*).
- **Where to.** `account_handoff.target`: the pinned account, then Main, then
  ready accounts in the person's order, never the source, each at least
  `HEADROOM_PERCENT` (10) under both limits. An unknown reading holds, except
  for a usage-limit stop. A move made before the limit chooses by most room
  instead (next).
- **Before the limit: the Chief Agent and Lead Agents.** With
  `account_early_move_enabled` (on unless turned off, so upgrading with more
  than one account on starts these moves with no press) and the master switch,
  the Chief Agent's tab and Lead Agents' main terminal and tabs are moved
  before their limit. The roles are `EARLY_ROLES` (`chief`, `lead`,
  `lead_tab`): the Delivery Agent and the Scout Agent are tabs of the same kind and are
  left out, as are card runs and ad-hoc terminals. The marks are
  `EARLY_FIVE_HOUR_PERCENT` (80) and `EARLY_SEVEN_DAY_PERCENT` (93), never
  later than the person's own two limits, on the account's current reading
  (`early_trigger`); an unknown reading never moves. The target is
  `roomiest`: the ready account with the lowest `usage_share` in whole
  percents, both known windows under the marks and at least
  `EARLY_MARGIN_POINTS` (20) less used than the account left; ties go to
  `target`'s order. No Chief Agent hand-off may be open on the session. The
  episode then rests until the session has been at a turn boundary (stopped,
  no prompt, question or unread reply, no line from the person) for
  `QUIET_SECONDS`; only then is it asked for its brief, and the successor
  starts only once that reply's turn has ended. A session found `running`
  again at the spawn, bind or close (a background watch counts) is
  `turn_running`: before the bind the move pauses and tries later. A source
  that no longer nears its limit at the launch ends it as `not_needed`. The
  hold and the carry-over are those of *What is held and what follows*. It
  does not bounce: a lineage is not moved again for 30 minutes, never back to
  an account it left until that account's five-hour reset (in memory; five
  hours when no reset is known), and a given-up early move is tried again only
  after 30 minutes. While it rests it types nothing, holds no hand-off slot
  and does not hold back a Lead's fresh start or `limit_resume`: a deliberate
  exception to counting a paused episode, safe because every way out of
  resting re-checks the one slot. It is dropped when its reason goes. With
  this switch on, the Chief Agent or a Lead stopped on its usage limit is
  moved (`rate_limit`, to `target`'s account) even with the hand-off switch
  off. It is a fresh session with a brief and not `--resume`: the CLI's
  `--allow-account-switch` works only with `--print`, and the transcript sits
  under the account that started it.
- **The brief.** The old session is asked once, after the kill-line and at a
  turn boundary, for a Markdown brief under nine headings; if it cannot
  answer in five minutes (or it is stopped on the usage limit) Dark Army
  composes one from the card, its plan and the end of the conversation. It
  is written 0600 under `~/.dark-army/handoffs/` (the 20 newest, none older
  than a week).
- **The launch.** Under `_dispatch_lock`: `launch_guard` and
  `dispatch.adhoc_guard` again, the argv built the way the original launch
  was (a card: `argv_for` with the card's model and effort and the hand-off
  prompt; Lead Agents: `_spawn_mission_terminal(account=, prompt=)`;
  ad-hoc: `adhoc_argv` plus the prompt), `dispatch.handoff_argv` pinning
  `--session-id`, then `_wrap_on_account` (folder re-check, trust copy,
  Remote Control). Property 5 holds: the prompt is one element, last.
- **Bind, then close.** The card is moved by its own guarded store verb
  (`board.hand_over_run`, `WHERE session_id = old AND column_name <> 'done'`,
  no `revision` step) — never a second `dispatch_card`, which would refuse a
  card that already has a session. Lead Agents' record keeps its extras,
  tab ids and names. Only then is the old terminal closed, by identity
  (handle, pid and not exited as recorded), never as a person, so no card is
  finished.
- **What is held and what follows.** From the ask until the bind, Dark Army
  holds the Chief Agent's briefings and the hand-offs and messages waiting
  for a moving Lead Agents tab (an untied hand-off may still go to a free
  Lead). A finished report is taken just before the ask, and the brief is
  never read as one while the move is on. At the bind they follow to the successor
  (`_chief_follow_successor`): the Chief's session id, a Lead's unanswered
  hand-off, its later-report window, its waiting line and its open questions; a Lead tab's
  successor also takes its face.
- **Consent while it runs.** Before the spawn, the bind and the close the
  task re-checks (`_handoff_consent`): both switches on, the episode still
  the policy's, no permission prompt or question on the old session, and no
  prompt typed since the ask. A failure closes the **new** pane by its handle
  and ends the episode as `switched_off` or `prompt_open`; a `person_typed`
  before the bind only pauses it: the hand-off waits for `QUIET_SECONDS` of
  quiet and tries again (three tries in all), ending as `person_typed` on the
  third; after the bind it ends as before;
  turning the switch off never drops a launching episode from `owns`, so
  `limit_resume` stays off a session mid-hand-off. The close re-checks the
  recorded handle and pid before each attempt.
- **A finished card stops it.** For a card run the card is read fresh from the
  board at the ask, before the brief is written and under `_dispatch_lock`
  just before the spawn; a card in Done ends the episode as `card_done` (one
  bound to another session as `bind_refused`) and nothing is typed or started.
  A card reaching Done after the spawn is refused at the bind as before, now
  named `card_done`.
- **The brief is notes, not orders.** The new session's prompt wraps it in
  `<previous-session-brief>…</previous-session-brief>` (those tags are
  stripped from the text first) under a head saying the card and its plan are
  authoritative. A composed brief carries no transcript text. The file is
  created `O_EXCL | O_NOFOLLOW` in a 0700 folder.
- **Run figures.** After `hand_over_run` the successor is recorded as an
  implementation run (`_record_outcome_binding`), so the card's cost and
  attempts keep the old session's rows and add the new one's.
- **Guards.** Nothing moves while a permission or a question is open, or a
  reply is unread; a person typing during the ask pauses the episode, which
  tries again once the session has been quiet (the third interruption ends it
  as `person_typed`); one episode per session; a lineage (card, Lead
  Agents, tab) is not moved again for 30 minutes; one hand-off at a time.
  With no account with room, `limit_resume`'s `continue` is kept. A launch
  refused only because Dark Army was busy starting another session waits
  `BUSY_RETRY_SECONDS` and tries again, three tries in all (`docs/session-state-contract.md`,
  *A busy launch waits and tries again*); the log names every refusal and
  every limited session that was not moved.
- **Not a place beyond five.** It is the fourth place the daemon acts on a
  session (the stuck-turn nudge is the fifth); it starts no card and moves no column, and it continues a session
  a person already started.

**The restart gap.** Episodes are in memory. A restart between the spawn and
the close leaves both sessions live; the journal logs `action_interrupted`
and recovery never asks, spawns or closes again.

## The phone's Accounts page

Menu ▸ Your Mac (`AccountsView.swift`), which the word `accounts` opens too.
`AccountsCard` is drawn when the Mac publishes the `accounts` section with the
switch on (`AccountsScreen.listed`): which account sessions start on, each
account by name with its state word, its reading, a five-hour bar and the
sessions line. With more than Main registered (`AccountsScreen.published`)
`AccountDials`, under Advanced, holds both limits (from the section's own
`five_hour_choices` / `seven_day_choices`) and the hand-off switch. Every word is the daemon's
(`accounts_section`). A press posts one of three verbs, on both
`LAN_ACTIONS` and `REMOTE_ACTIONS` and in `BOT_NEVER_ACTIONS`:
`set_launch_account_choice` (`choice`: `auto`, `main` or an id),
`set_account_thresholds` (`five_hour` and/or `seven_day`, digits from the
closed lists) and `set_account_handoff` (`enabled`: `on` / `off`). Each goes
through `request_preference` to the menu-bar app's setters; a 200 means
accepted and the phone holds its value until a snapshot shows it. With no
section from the Mac, Your Mac draws no accounts. Adding, removing, repairing,
signing in and the master switch stay at the desk; "Hand off running
sessions now" is a Mac button (`account_handoff_now`), and the switch for
moving the Chief Agent and Lead Agents before their limit is a Mac setting
only.

## Helpers on another account

Settings ▸ Accounts ▸ **Helpers use** (`helper_account_choice` in
`preferences.json`: `main`, the default, or a registered account's id; there
is no Automatic) sends the agents' cheap shunt helper to another account, so
a long card's reading and boilerplate bill that account and Main's five-hour
window is kept for the lead. It is machine-wide, desk-only (the setter
`set_helper_account_choice` is on `PANEL_ACTIONS` and on neither
`LAN_ACTIONS` nor `REMOTE_ACTIONS`) and Claude only; Codex and Grok helpers
never move.

**"Main" means no override, not "force Main".** The helper has always
inherited `CLAUDE_CONFIG_DIR` from the lead, so a card started on account B
already sends its helper to B. Helpers use on Main changes nothing: no env
key, no ledger key, byte for byte as before.

**Dark Army publishes the decision, never the folder.** The menu bar's
30-second limits worker and the two setters (the choice, the master switch)
write `~/.dark-army/helper-account.json` (`paths.HELPER_ACCOUNT_PATH`, 0600,
in `_PRIVATE_FILES`): `{version, choice, account, reason, decided_at}`, ids
and an enum only. The decision is `launch_accounts.choose_helper`, over the
readiness and thresholds a launch uses: the account when ready and with room
(an unknown reading counts as room), else Main with reason `not_ready` or
`near_limit`. Unlike a pinned launch, a helper **never** lands on a full
account. With the switch off or the choice Main the file is removed.

**The wrapper resolves it itself.** `helper_account(env, provider)`, one
block copied byte for byte into the four wrappers, reads `preferences.json`
(switch on, a non-Main choice; else it returns at once), then the decision
file. It uses the account only when the decision is at most 120 seconds old
(and no more than 60 s ahead), names the stored choice and says `ready`; the
folder comes from `preferences.json` by id, must be absolute, a directory,
and not `~/.claude`, the home folder or above it, or inside Dark Army's state
folder. Then `CLAUDE_CONFIG_DIR` is set on the helper's environment alone.
Any other outcome falls back to where the lead runs and never waits; a quit
or crashed Dark Army degrades to that within two minutes. Nothing in the
account folder is opened beyond `isdir` and `realpath`: no credential is
read, and Claude Code opens the folder's own sign-in.

**The ledger says which account.** A record gains `account` (an id, `main`
or `other`: where the job ran, by the inherited folder on a fallback) and,
on a fallback, `account_fallback` (`not_ready`, `near_limit`, `no_decision`
or `folder_missing`). Neither key appears with the switch off, Helpers use on
Main or a Codex/Grok helper. `read_shunt_ledger` and `shunt` counting ignore
them; `work_record.helper_account_counts` feeds the diary
`card_helper_accounts` (`on_account`, `fallbacks`: counts only), and
`work_record.helper_tally_since` the Accounts page.

**The Accounts page counts them.** Each account's row on the Mac gets
"Helpers today: N hand-off(s)" (`launch_accounts.helper_line`; Main's also
says how many fell back to it) and the phone's sessions line gains
" · N helper hand-offs today" from `accounts_section(helpers_by_account=…)`.
A `-p` helper sends no statusline payload, so the account's five-hour reading
catches up only when a live session there reports; the count is the immediate
evidence.

## Other apps on this Mac ask which account

`GET /api/claude-accounts` tells another app on this Mac (Magpie first) which
account folder to run `claude` on, by a new session's rule. Ungated, past
`_loopback_host`, on no sealed door, action list, relay route or snapshot
(`docs/transport-contract.md`); no `Access-Control-Allow-Origin`, so a browser
page cannot read it. A query string is ignored; any other method is a 404.

The body is `{"schema": 1, "enabled": bool, "accounts": [{"id", "config_dir",
"room"}]}`, no label, email, reading or key. `enabled` false (switch off, or a
failure composing it) means `accounts` is `[]`: the caller keeps its default.
Otherwise the first entry is `launch_accounts.choose`'s account as a launch
calls it, then the other ready accounts in Automatic's walk order (Main, then
registered order), those with room ahead of full ones
(`launch_accounts.caller_accounts`, pure). `room` is false at or over the
person's five-hour or seven-day limit; no reading, or a passed reset, is room.
A pinned account near its limit is still first, with `room` false.

`config_dir` is absolute; Main's is its real `~/.claude`. Dark Army never sets
`CLAUDE_CONFIG_DIR` for Main, so a caller reading `id == "main"` leaves it
unset (set explicitly, even to `~/.claude`, it may reach a different sign-in).
A `claude -p` caller sends no statusline payload, so readings lag: it moves to
the next entry when an account refuses it. A daemon without the route answers
404; the caller keeps its default. An answer counts `claude_accounts_read` at
most once a minute while its first entry's kind (Main, other, off) holds, and
at once when it changes, so a polling caller cannot flood the analytics queue.

## A page opens for every account

A claude.ai page opens only for the account that published it, and the
artifact tools cannot change sharing, so only its owner can, in the page's
Share box. So an agent that makes a page for the person also saves a complete,
self-contained copy as `plans/<YYYY-MM-DD>-<slug>.design.html` in the
project's main checkout, with `<!-- page: <link> -->` on its second line, and
gives both. The rule is one block, byte for byte, in the Chief Agent's and
Lead Agents' briefs, the planner and `references/plan.md`, here and in the
agent pack (`test_page_copy_rule.py`); the Chief Agent makes no page himself.

On the Mac, a page link in a card's plan header lines, in its instructions or
in an agent's chat message gets a row beneath it (`PageCopies.swift`):

- **Open copy**, only where a copy was found: the file whose head comment
  names the link's id (the card's own project first, then the newest), else,
  for a text with one link naming one listed file, that file, unless its
  comment names another page or only several other projects hold the name.
  Copies are
  `plans/*.html` of the enrolled projects, not nested, never behind a symlink,
  at most 200 per project. The containment check is repeated at the press and
  the file opens in the app that handles `https`. It is never drawn in the
  panel or served over loopback, where its scripts would share Dark Army's
  origin.
- **Copy my accounts' emails**, only with two or more known: Main first, then
  the registered order, comma-separated, onto this Mac's clipboard only
  (`currentHostOnly`). Paste them into Share on the page. The addresses are
  the ones the context push already carries (`account_emails`); they are never
  drawn, logged or sent on.

Nothing is shared automatically and no page is made public. The phone keeps
the link alone, which opens once the page is shared with the account signed in
there; copies and emails stay on the Mac.

## Scoped out

Codex and Grok accounts; per-session "Hand off now" and "Hand off now" on the
phone; handing off planning runs and goal pilots; measuring per-account cost
on the card's figures.
