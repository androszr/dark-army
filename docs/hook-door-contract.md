# The hook door is a private socket

The contract for the door every Claude Code hook, status-line refresh and
channel call reaches Dark Army's daemon through. Kept apart from
`docs/transport-contract.md`, which names it in its opening paragraph and is
held under this checkout's whole-file read threshold. `docs/context-host.md`
(*dark-army-notify*) carries the short form; *The handler* below is the long
form of what the script does on the way. Plan:
the *hook socket private unix socket* plan.

## The door

**Every hook message reaches the daemon through `~/.dark-army/hook.sock`**
(`paths.HOOK_SOCK_PATH`; `DARK_ARMY_HOOK_SOCKET` overrides it for the daemon
and every client). A port is first come, first served: while Dark Army
restarted, another account could bind `127.0.0.1:19873` and hear every
message — each carries the project's enrolment key, a channel's heartbeat its
port and secret — and push `kind=user` into live sessions (review finding S1,
22 Sep 2026). `SocketServer.start()` clears a leftover file first
(`_clear_stale_socket`: probe-connect; nothing answering, or not a socket, is
unlinked; an answerer is unlinked too, with a WARNING, because `daemon.lock`
already proves no second daemon — never the pty broker's refusal), binds under
`umask(0o177)` for that one `bind()` alone, `chmod`s 0600 and records
`(st_dev, st_ino)`; `stop()` unlinks only that inode, so a late shutdown never
removes a successor's door. `hook.sock` is in `paths._PRIVATE_FILES`. Each
accepted connection is asked `getpeereid(2)` over `ctypes` (`_peer_uid`, a
capability probe): another uid is closed unread with one WARNING per process,
no reading at all is accepted — the 0700 folder is the boundary. A path over
103 bytes (`sun_path`) is one ERROR and the port serves alone. The message,
`_serve_one`'s one line up and one line back, and `_handle_message` are
unchanged: the door moved, the message did not.

## The address rule

**One address rule, in all three scripts and the channel**
(`NOTIFY_SCRIPT` and `STATUSLINE_SCRIPT` `_hook_connect`,
`channel_server.daemon_address`): `DARK_ARMY_HOOK_SOCKET` set → that socket
and nothing else; else `BOB_COMPANION_PORT` / `CLAWD_TANK_PORT` set → that
TCP port and nothing else; else the default socket, spelled under
`.dark-army`. **Explicit means exclusive** — no client falls through to a
second door, and no client dials `19873` unless an environment names it.
Hosted terminals are told the socket: `PtyHost(hook_sock=)` puts
`DARK_ARMY_HOOK_SOCKET` in the child's environment and the port only when no
socket is known; `_spawn_broker` passes `--hook-sock` and the broker's hello
carries `hook_sock`.

**One line may be 1 MiB** (`socket_server.LINE_LIMIT_BYTES`, both doors):
asyncio's own 64 KiB dropped a full non-ASCII question dialog.

## The bridge

**The port is a bridge for one release.** Still on it: sessions in terminals
an older broker opened (it hands `BOB_COMPANION_PORT=19873` to every terminal
until it is replaced, and it outlives the app on purpose — the daemon logs one
WARNING at attach when the hello has no `hook_sock`), channel processes
started before the upgrade, and any shell exporting the old variable
(`clean_env` keeps it). While the bridge stands, an account that binds the
port during a restart still hears those sources. The bridge logs one INFO
line per session (`hook over the network port from session …`, twelve
characters of the id and the event, never a key); a follow-up retires the
listener and every client's TCP leg once that line has been absent a week and
the broker has been replaced. A downgrade rewrites the three scripts to its
own TCP copies and binds the port; the socket file is left behind harmlessly.

## The quiet helpers

**The quiet helpers stay quiet on both doors.** `card_prepare.env_for` and
the shunt wrappers' `worker_env` set `DARK_ARMY_HOOK_SOCKET` to
`QUIET_HOOK_SOCKET` (`/dev/null`: `connect()` fails at once) beside
`BOB_COMPANION_PORT` = `QUIET_HOOK_PORT`, so a hook from a notify script of
either age reaches nobody; an old wrapper setting only the port is still quiet
under the rule. Pinned by `test_socket_server.py`, `test_notify_script.py`,
`test_statusline.py`, `test_channel.py`, `test_ptyhost.py`,
`test_pty_persist.py`, `test_card_prepare.py` and `test_shunt_wrappers.py`.

## The handler

What `dark-army-notify` does on the way through the door — the standing
hints, the read guard, the close-out helper and the `PermissionRequest`
broker — relocated from `docs/context-host.md` on 25 Sep 2026 (the
*trim role load context host* plan; `docs/ship-efficiency.md` tracks the
paragraph as `3171734ffe6d`).

An argument of another process that is not UTF-8 never costs an event: the
handler's `ps` listing is read with the bad bytes replaced.

Besides the `PermissionRequest` broker, the script may wait in one other place: at `SubagentStop`, up to 255 s, to keep a helper that is waiting on its own command awake, after the event has been sent (`docs/session-state-contract.md`, *A waiting helper is held awake*).

> **It carries two standing hints into every Claude session.** On
> `session_start`, for Claude only (never Grok), the handler prints
> `TLDR_HINT` and `WORK_REPORT_HINT` on stdout, unconditionally; a third,
> `NEXT_STEP_HINT` (the `<!-- dark-army-next: rebuild -->` marker, parsed by
> `session_stats._NEXT_RE`), and a fourth, `SEARCH_SCOPE_HINT`, which lists
> `search-scope.json`'s folders (`docs/agent-pack.md`), follow them; a fifth,
> `BUILD_SCRATCH_HINT`: build output goes in a folder named
> `build` in the session's own scratch folder, never bare `/tmp`
> (`docs/session-state-contract.md`, *A finished session's scratch folder*); a
> sixth, `BLOCKS_HINT`, comes last: the three native blocks the panel and
> phone draw (`docs/agent-pack.md`, *Native blocks*). `bob-tldr`
> / `bob-actions` mark a turn that is **waiting on somebody** and are
> parsed by `session_stats._TLDR_RE` / `_parse_actions`; the `## Work done`
> report marks a turn waiting on **nobody**; `work_report` parses it for
> drawing, never state. On its
> heading, `session_stats._work_report` slices from `## Work done` to the
> end of the message into **`last_report`**, kept beside `last_text`,
> carried across every later message and cleared by the person's next
> prompt. Grok lifts the same heading from `chat_history.jsonl`. The panel
> draws it under the latest words as *Work done*
> (`AgentSaid.reportToShow`), never twice. Contract tests pin
> the marker at both ends and forbid a literal `bob-tldr`/`bob-actions`
> comment inside the report text.
>
> **`WORK_REPORT_HINT` is also the machine-wide lever for how a leftover
> check is written.** An `**Unchecked:**` item is **numbered imperative
> steps** — what to open, what to press, what the person should see —
> followed by one required line beginning `Why not automated:`, written
> to its own file at `manual-check/<YYYY-MM-DD>-<slug>/check.md`, and a
> session working a board card flags nothing — Dark Army takes no manual
> checks (15 Dec 2026), so the file and the Unchecked steps are the record
> — and **then** closes the card; the close is the last act whether or not a
> check is left. A
> machine-wide `~/.claude/CLAUDE.md`, outside the repo, carries the same
> two rules for sessions Dark Army's hooks do not reach. Contract tests pin the
> wording.
>
> **It lives as a string, not a file**: `NOTIFY_SCRIPT` in `dark_army_menubar/hooks.py`, written out to `~/.dark-army/` on install. Edit the string.
>
> **A second script guards big reads: `SHUNT_SCRIPT`** — the bytes of
> the real module `dark_army_menubar/shunt_hook.py` (ruff reads it,
> `test_shunt_script.py` imports `decide()`; edit the file and bump its
> version line), installed by `install_shunt_script()` to
> `paths.SHUNT_SCRIPT_PATH` under the notify script's rules, in a
> **second Dark Army-managed `PreToolUse` group**
> (`SHUNT_COMMAND`, `SHUNT_MATCHER`; `_command_is_ours` knows both, so
> the group is pruned and rewritten as Dark Army's beside the untouched notify
> group). The size guard is armed only where the home-skipping walk from `cwd` finds
> `.claude/skills/shunt/SKILL.md`, it denies a whole-file read over the
> dial (`BOB_SHUNT_MIN_LINES`: the environment, then the project's
> `.claude/settings.json` `env`, else 350); what passes is that
> SKILL.md's list. **Never for a reviewer**: an `agent_type` ending in
> `SHUNT_REVIEWER_SUFFIXES` or a per-session marker under
> `paths.SHUNT_EXEMPT_DIR` (0700). **Any failure is an allow**: bounded
> reads, no socket, no subprocess, exit 0, silent. Grok's file carries
> the group too; Codex gets it alone, key-merged into
> `~/.codex/hooks.json` (`CODEX_HOOKS_PATH`, foreign groups kept), run
> once hooks are trusted (`docs/codex-ship.md`, step 7). **`install_hooks()`
> writes both scripts before any group names them** — a registered
> `PreToolUse` command whose file is missing exits 2 and refuses every
> Read and Bash on the machine; Grok and Codex writes are best-effort,
> the Claude settings write must succeed. The wrappers append one line
> per delegation to a ledger under `paths.SHUNT_LEDGER_DIR` (0700, never
> content), folded into the card's work record.
>
> **The key check** (24 Dec 2026). The same script has a second job, run
> first by `main()` (`key_refusal`, in its own `try`: an error there still
> lets the size guard run). It is a **partial guard**: it reads the command's
> text and is not a lock on the file. Protected: `key` in a `.dark-army` or
> `.bob-companion` folder anywhere but directly under home, and `api-token`,
> `relay.json`, `devices.json`, `grok-bot.json`, `grok-bot.secrets`,
> `grok-bot-mcp-token`, `offsite.env`, `router-settings.json` and
> `analytics.json` in Dark Army's own. **Refused:** a `Read` of one (a
> link followed); a shell command whose argument or `<` source names an
> existing one, spelled out or with a wildcard matched against that short
> list (no folder is ever listed, a leading dot must be typed and letter case
> is ignored), behind `cd` / `pushd` (a subshell's ends at `)`), `sh -c`,
> `eval`, `gate.sh … --`, `$(…)`, backticks, brace lists and the usual
> prefixes, `timeout` included, and a `sh -c` handed to `xargs` or
> `find -exec`; an inline `python` / `node` / `awk` program (a versioned
> `python3.11` too) spelling one; and a recursive search that would read a key folder:
> `git grep --no-index` (or `--no-exclude-standard`); `rg` where the folder's
> ignore file does not hold it back (`-u`, `--no-ignore`, `--no-ignore-vcs`,
> a `.gitignore` that is not exactly `*`, or no `.git` at or above it) and,
> from above the folder, only with hidden search (`--hidden`, `-.`, `-uu`);
> and `grep -r` naming the folder, or from above it in every session,
> because which `grep` a shell runs cannot be told: it is taken to be the
> Mac's own, which reads ignored files. From above, `-l`, `-L`, `-c` and `-q`
> pass while the folder's `.gitignore` is exactly `*` and `--no-ignore-files`
> is absent, and only
> until something reads the list. The guard follows the list through a pipe,
> `$(…)`, backticks, `<(…)`, `>(…)`, `sh -c` and `eval`, and refuses where it
> sees it reach anything but a filter of text (`sort` without `--files0-from`,
> `grep` without `--from`, `head`, `wc`, another search and the like; `echo`, `wc` and `[` around
> `$(…)`). It does not see every way there: see what still prints a key below.
> A search passes when `--exclude-dir`
> (or an exclusion glob or pathspec) names the folder, or its `--include` /
> `-g` globs cannot match `key`, or `grep --exclude` names `key`. `grep`'s
> exclusions count only as the Mac's `grep` obeys them (no `/`, no bracket or
> backslash, the same letter case). A folder exclusion counts only without an
> `--include-dir` and without an `--exclude-dir` that starts with `!`; a file
> filter counts only without one that starts with `!` or is the assistant's own
> (`-g`, `-M` and the like). A `grep --include` is held against the base name
> and against the path as typed, and a bracket or an escaped character in any
> pattern stands for any one character. **Dark
> Army's own folder** has its own check, run before those early passes: a
> recursive search (and, in a Claude session, its own `grep` naming the
> folder without `-r`) is refused when a listed secret exists there, it prints
> lines (`-l`, `-c`, `-q` and the like pass; `--json` does not), it reaches
> the folder (the folder itself, or from above when it goes into dot folders,
> as an `rg` inclusion matching the folder makes it, and no folder exclusion
> names it as typed, which no `rg` glob does when the command runs in the
> folder itself; `!…/.dark-army/**` drops the files only until a later
> inclusion, and through the `.bob-companion` link only
> when links are followed; a subfolder never counts), and some secret's name
> survives its file filters (the last matching filter wins; unsure means read,
> and so does `git` pathspec magic the guard does not know).
> So one file, one subfolder, only the logs (`--include='*.jsonl'`,
> `rg -g '*.jsonl'`) or exclusions covering every secret pass. The Codex rule follows its published hook
> fields and has not been tried live.
> **Allowed:** commands that only name a file (`ls`, `stat`, `test`,
> `rm`, `chmod`, `git status` and the like), a search pattern that spells a
> key's path, a quoted message or heredoc body, and `api-token` alone inside
> `$(…)` (the daemon probe's recipe). **Armed in every project and for
> reviewers too**: neither the skill marker nor the exemption applies. It
> **fails open**: a command it cannot parse, or a call with no `cwd` to place
> a relative path, is allowed. **It cannot see** a name built from a
> variable, a script file the agent wrote, a heredoc fed to an interpreter,
> an archive of the whole project, a search of a parent folder holding
> several projects, or what an already-allowed
> test or build runs. These also still print a key: a path built by a
> substitution (`"$(pwd)/.dark-army/key"`), `find … -exec` or `| xargs` with
> no key path spelled, `diff -r`, `grep -d recurse`, and `$(…)` inside an
> unquoted heredoc. So do a names-only list saved to a file, or made by
> `rg --files`, `find` or `git ls-files`, and read later; a list that reaches
> a reader through a shell function, a nested `cat` (`| cat $(cat)`),
> `${F:=…}` or an `awk` or `sed` program that opens the files; a
> `grep --include` spelled like a path beside a target with a wildcard in its
> middle (`../p*/.d*`), which is not written out before they are compared;
> an `--exclude-from` file that takes the folder back; and yes-or-no questions
> about the key with `-c`, `-l` or `-q`.

> **The `/buildidea` close-out script is installed the same way** —
> `hooks.install_close_out_script()` copies `.claude/skills/buildidea/close-out.sh`
> (bundle resource `dark-army-close-out.sh`, copied by `build.sh`) to
> `~/.dark-army/dark-army-close-out` on every launch, compared by
> content; every project's copy is a shim handing off to it, arguments
> forwarded, under `BOB_CLOSE_OUT_SHIM` — and only to a copy carrying the
> `# close-out-contract: leaves-open` and `# close-out-mode: plan`
> markers, so a helper from before the leave-open rule or the `--plan`
> mode is never handed the job. No source found leaves the
> installed copy alone, never unlinked. The helper reads
> `~/.dark-army/api-token`, which is the **session token** and never the
> desk token: its two verbs (`close_terminal`, `close_refinement_terminal`, never
> `by_person`) are the session tier's, so an agent closing its own tab still
> works and finishes no card (`docs/transport-contract.md`, *The loopback
> door has two tokens*).
>
> **And on one event it *holds*: the `PermissionRequest` broker.** A
> board-dispatched session has no channel, so a "may I run this?" dialog
> would otherwise reach Dark Army as a bare `waiting` row nobody could answer.
> The hook mints a `request_id` + a `claim`, sends `permission_ask` (tool,
> a one-line `description` off `file_path`/`path`/`command`, an
> `input_preview`) and, on a positive `hold`, polls `permission_poll`
> until a verdict comes back, printing `hookSpecificOutput.decision` to
> answer the dialog. **The dialog and the hook run concurrently, and
> whichever answer lands first wins** — watched on 2.1.263
> (`tools/permission_hold_livefire.py`, which **a CLI bump re-runs**). Not
> universal: `awaitAutomatedChecksBeforeDialog` awaits the hooks *before*
> the dialog on the `requestDialog` branch and in the **async-subagent
> spawn** context. **A helper's ask is held all the same** (*A helper's ask*,
> below): Claude's helpers send the parent's `session_id` beside their own
> `agent_id`.
> Bounds: 3s per socket op, a 2s poll, an **1800s** deadline under the
> `"timeout": 1860` on the hook entry — **the two move together or not at
> all**, a raised deadline under the old timeout capping the hold silently
> (`test_permission_broker.py` pins it); **every** failure — no daemon,
> no reply to the ask, `{"hold": 0}`, `"gone"`, 60s without a reply to a poll,
> the deadline — exits 0 having printed
> nothing. Never `updatedPermissions` and never `updatedInput`: an allow
> from Dark Army is an allow *once*. **Silence falls back to the legacy
> message** — nothing at all from the first exchange means a daemon too
> old to know the verb, so the script sends the old
> `{"event": "permission", ...}`; an explicit `{"hold": 0}` is a
> *deliberate* refusal and is never double-sent. Claude only:
> `_EVENT_ALIASES` maps Grok's `permission_request` onto the same name, but
> a Claude-shaped `hookSpecificOutput` is not Grok's stdout contract;
> Grok's hooks file carries no `timeout` key at all (`grok_hooks_config()`
> strips it); Codex asks arrive by its PermissionRequest
> (`docs/cli-permission-modes.md`). Refused for an ask whose `session_id` is
> **a child's own** (Grok, Codex), for
> **AskUserQuestion**, for a session with a **live channel that proves its asks**, for a session
> Dark Army has no state for, and for a **request id already open** — a refused
> hold still runs the ordinary `permission` event, so the row goes to
> `waiting` either way. Daemon side: `permission_ask` / `permission_poll`
> are `LIFECYCLE_EVENTS` that *reply*; the row carries `via="hook"` and no
> `port`, so `_reap_permissions` substitutes **the broker stopped polling**
> (`HOOK_PROMPT_POLL_LAPSE_SECONDS`, 15s) for "the channel is gone", with
> `hold_until` behind it; `answer_permission` **stages** the verdict for
> the next poll and refuses in words once the poll has lapsed. `claim` is a
> secret with the channel secret's discipline — stripped in
> `_permission_snapshot`, never published, asserted absent. An open prompt
> also clears `can_close`.

**The second script refuses a browser in a home-made box** (`shunt_hook.py`,
`box_refusal`, in every project): a shell command holding `sandbox-exec` or
`sandbox_init` and a Chrome, Chromium, Edge or Brave program is denied, naming
`boxed_browser.py` (`docs/machine-load.md`, *A browser in a box*). A command of
reading programs with no heredoc passes, as does a `boxed_browser.py` call with
no `sandbox-exec` of its own. It reads the typed command alone: it cannot see a
script written with the Write tool or one already on disk. It is a pointer,
not a wall, and any error allows.

**The one spawn the handler may rewrite.** On `PreToolUse` for a
`bc-implementer` with no model named, from the person's own interactive Claude
session, it asks `builder_spawn` and, only on `{"model": "opus"}`, prints
`updatedInput` (the whole input plus the model) with no `permissionDecision`
(`docs/agents.md`, *Own-terminal builders: the trial*). Any other reply, or
none, prints nothing. The broker above is unchanged: it never sends
`updatedInput`.

## A helper's ask

A broker row with an `agent_id` (clamped, `subagent_watch.SAFE_ID`, else none;
never published) is one helper's own dialog. It is held like the session's own,
several stand side by side, and nothing another helper or the main thread does
removes it: it evicts nothing, is evicted by nothing, and `_reap_permissions`
skips it whole. While one is open the row reads `waiting`
(`docs/session-state-contract.md`, *A helper's question stays*).

**What ends it** (`_end_helper_ask`, on the loop, counted as
`helper_ask_ended`): the verdict is collected (`here`); its own record, the
helper's transcript (`subagent_watch.ask_call`, read back past the ask however
old it is), no longer shows the call open (`elsewhere`); the parent recorded its return after the ask
(`BackgroundSpawns.returned`, `helper_ended`; a parked note is no return);
the session is forgotten or starts again other than by a compaction
(`session_ended`). The transcript is read by the regular pass, at once after an
event of the same helper. A row never matched to a call keeps the older
limits (the script stopped polling, the hold ran out, or that helper's
`subagent_stop` or a later tool call past `HOOK_PROMPT_SIBLING_GRACE_SECONDS`;
`no_record`). Silence alone ends nothing.

**Terminal-only.** Once a verdict can no longer reach the script (no claim, the
poll lapsed or `hold_until` passed) the row stays, publishes
`answerable: false` with "Answer this in its terminal. Dark Army can no longer
answer it from here.", a press is refused in those words and a verdict staged
but never collected is thrown away. It is listed again after a restart. It
holds back Rebuild & restart unless its request id and call id are in the last
`open_asks` written without an error.

**After a restart** (`docs/session-state-contract.md`, *Session persistence*).
The script outlives Dark Army. Once a hold is granted, a poll without a reply
no longer ends the wait: it goes on every 2s until `BROKER_AWAY_SECONDS` (60)
have passed since the last reply, never past the first ask's deadline. A new
Dark Army answers `{"verdict": "again"}` to the poll of a saved question whose
claim matches the saved digest (`hmac.compare_digest`, an empty claim or
digest refused first), and `gone` to any other. The script then sends the same
`permission_ask` with `again: true`, accepted only where request id, digest,
session and helper id all match: the row takes the claim and words, keeps its
old `asked_at` and `hold_until`, and is offered without a diary line, a count
or a buzz. Anything else gets `{"hold": 0}` and changes nothing, and a normal
ask cannot take a saved id. A main-thread prompt comes back the same way and is
listed only once its script has offered it. **Terminal-only instead**, for a
helper's question already matched to its call: a script from before this (it
leaves at the restart), one past its half hour, and a Dark Army away for more
than 60s. In those cases a question not yet matched, and a main-thread prompt,
is not listed at all: it expires unlisted after `ASK_TICKET_SECONDS` (120). A
question open when this build is first installed has no `open_asks` saved and
is not restored. A press not yet collected when Dark Army stopped is lost and
never applied later.

## Who may write an ask

**Whoever supplies the text is the only one who can receive the verdict.** The
door above authenticates nothing, so an open request's words are written once:
a second message with its id is turned away, the row, its `asked_at`, the
counters and the diary unchanged, with one log line that names no id and no
text (an exact resend logs nothing).

- **A Claude channel** sends its attach secret with `channel_permission_request`
  and says `proves_asks: true` in `channel_attach`. An ask without the secret,
  or with a wrong one, shows nothing. The row keeps only a digest of the secret
  (private, on no snapshot); Allow or Deny is sent only while the port's secret
  still matches it, else the row is dropped as "its channel was replaced" and
  the press says the session is no longer listening.
- **The hook broker** was already held to this by its `claim`.
- **Grok** rows are bound to the newest unresolved line of Grok's own
  `events.jsonl`: while Dark Army runs, the same request keeps its first words,
  even after its row was dropped (every open request is remembered, and settled
  ones up to 64 in all), and the log's command is shown, as the description and
  the preview, before anything a message says. A newest line that cannot be
  read shows nothing new, and Allow or Deny presses the key only while the
  request that was read is still the newest open one. A session id that is not
  one plain folder name reads no log. **A key is pressed only for a command
  that was matched**: the row keeps the exact command from Grok's own records
  (the permission line, else the one open call in `updates.jsonl`), on no
  snapshot, and Allow or Deny writes a digit only when the dialog on the
  terminal's screen shows exactly it on one row. A message's words never fill
  it (`docs/cli-permission-modes.md`, *What Allow and Deny check in a Grok
  terminal*).

**Old channel copies** send no secret with an ask, so it is refused and their
session is held by the hook route, which still shows Allow and Deny. An idle
copy renews itself; one with a prompt open does not.

**What stays possible** for a program running as the same user. This closes one
cheap door, a line of JSON to a socket, and is no wall against the user's own
account. Such a program can still:

- replace the hook socket file, or answer on the old network port while Dark
  Army is down, and so hear a channel's secret at its next heartbeat;
- edit the installed channel or hook script or Claude Code's own permission
  rules, or attach a debugger;
- take a port or a session first after a restart or a long silence, without the
  secret: real requests are then hidden, or an Allow reads as delivered when it
  was not (the real dialog stays unanswered, never answered with foreign text);
- send forged hook events that hide an open request or show an invented one (an
  Allow on an invented one goes to the forger, not to the agent);
- for Grok, have false words shown where Grok recorded no command (between its
  log entry and its own hook, or after Dark Army restarts): no key is pressed
  for them;
- for Grok, write Grok's own session files or draw in its terminal: the check
  compares those two, and does not stop a program that controls both.

None of these changes the dialog in the agent's own terminal, which shows the
true command.
