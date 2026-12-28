# Terminal launchers

Where a started card's terminal opens, and what each place can and cannot do.
Read it before changing `_launcher_for`, `dispatch.spawner`, the Terminal app
launcher or a row's Jump, Close and typing reach. The one-line pointer is in
`docs/context-board.md`, under *dispatch.py*.

## The two launchers

Dark Army starts sessions in exactly two places; it no longer reaches into an
editor. `dispatch.LAUNCHERS` is `("own", "terminal")`, and `dispatch.spawner`
maps any other name (a stored `"editor"` from an older build included) to the
own spawner:

| Launcher | Spawner | What it is |
|---|---|---|
| `own` | `dispatch.spawn_local` | Dark Army's own pty (`ptyhost`), drawn in the panel and watchable from the phone. The default. |
| `terminal` | `dispatch.spawn_terminal_app` | An ordinary macOS Terminal window. |

`BoardVerbsMixin._launcher_for(card_id, own_terminal)` in
`host/dark_army_daemon/daemon_board.py` is the only chooser. Start, Refine,
batch Start, batch Refine, merge-fix, review and review-and-merge all call it
and then `dispatch.spawner(launcher)`; no site spells `spawn_local if ...`.
Its memory semantics are the ones `_uses_own_terminal` had: a per-press
`own_terminal` (START HERE) means `"own"` whatever the launcher, `True`
remembers it for a queued replay, `False` forgets it, `None` only reads. The
machine-wide answer is `BobDaemon._machine_launcher()`: `board_launcher` when
it is `"terminal"`, else `"own"` (an empty, legacy `"editor"` or unknown value
reads `"own"`, and so does a `board_own_terminal` that is off).

Both launchers need only an enrolled folder: `_known_project_roots()` is
`enrollment.enrolled_roots()`. `dispatch.guard` still demands an exact, real member and `_enrollment_refusal`
still runs first: the ledger is the list, not a bypass of the gate.

`open_adhoc_terminal` ("+ Terminal", the small "+" just right of the top
bar's usage rings) follows the Terminal app
launcher: with `terminal` chosen it opens a Terminal window in the enrolled
project's folder, so an assistant can be started in any enrolled project; its launch entry records the receipt pid and is released when a
session reports that pid (else by the bind window). Under `own` it
keeps Dark Army's own pty. Lead Agents and `review_run` call `spawn_local`
directly; their contracts depend on a pty.

## The Terminal app launcher keeps property 5

`dispatch.py` property 5 says the prompt never touches a shell. Terminal offers
only `do script "<shell string>"`, so the prompt can never be in that string.
The design:

1. The daemon writes `{argv, cwd, env}` as JSON to a one-time `0600` file
   `~/.dark-army/launch/<token>.json`, in a `0700` folder
   (`paths.LAUNCH_SPOOL_DIR`), created `O_EXCL` on the executor. The token is
   sixteen hex digits (`terminal_app.TOKEN_RE`). `env` carries at most
   `origin.ENV_VAR`, the "Dark Army started this" note.
2. The only thing handed to Terminal is the constant
   `terminal_app.TERMINAL_APP_COMMAND` with the token in it:
   `exec /usr/bin/env -u PYTHONHOME … "$HOME/.dark-army/dark-army-launch" <token>`,
   where the `-u` list is `subprocess_env.PY2APP_UNSET_PREFIX`, built from
   `PY2APP_ENV_VARS`. `host/tests/test_terminal_app.py`
   builds a hostile prompt (quotes, `$(...)`, backticks, a newline) and asserts it
   appears in no `osascript` argument.
3. The helper, `hooks.LAUNCH_SCRIPT` installed as `paths.LAUNCH_SCRIPT_PATH` at
   every launch (`install_launch_script`), is stdlib-only and Python 3.9 safe,
   like `NOTIFY_SCRIPT`. It validates the token, reads the spool (refusing a
   file that is not private to the user), validates the shape, writes its own
   pid to `<token>.pid`, unlinks the spool, `chdir`s and `os.execve`s the argv.
   Any failure prints one line and exits 2 so the window shows why.
4. **The receipt pid is the agent's own pid**: the shell `exec`s the helper and
   the helper `execve`s the agent. `_pid_descends(pid, pid)` is true, so the
   terminal receipt lands in `_spawn_shell_pids` (never `_spawn_pty_pids`) and
   `_candidate_matches` proves the bind with no new binder.
   `host/tests/test_launch_helper.py` runs the helper for real to pin this.
5. `await_receipt` polls for the pid file for `LAUNCH_RECEIPT_SECONDS`. A
   timeout is the no-receipt fallback (a bind by elimination), never a refusal.
   `sweep_spool` removes launch files older than `SPOOL_MAX_AGE_SECONDS` before
   every write.

The spool is a local-uid trust boundary, the same as everything in
`~/.dark-army` (`docs/context-host.md`, *enrollment.py*): not authentication
against a hostile local process. The helper validates shape anyway.

**Dark Army's own Python settings never reach Terminal.** A Terminal shell is
the person's own login shell, but a Terminal that was **not already running**
is started by Dark Army's `osascript` and inherits that process's environment
(the 21 Dec 2026 Sign in failure: the frozen app's `PYTHONHOME` reached the
window and the helper died with "Failed to import encodings module"). So
`terminal_app._osascript` runs under `subprocess_env.clean_env`, and the
command clears `PY2APP_ENV_VARS` first with `PY2APP_UNSET_PREFIX`, which `env`
does in the same pid, so the receipt is still the agent's. Only those names:
`TERM_PROGRAM` stays, because a Terminal session is recognised by it. The
helper adds exactly one variable. A Terminal already started with the settings
keeps them in the person's own tabs until it is quit. Every `open` and
`osascript` Dark Army runs, the panel's own start included, gets a
`clean_env` environment, pinned by `host/tests/test_launch_env_scrub.py`; a
future launcher spawned from Dark Army's own process tree must do the same.
The one exception is the restart relaunch, which reopens Dark Army itself,
and the bundle sets its names again.

## What each launcher can do

| | `own` | `terminal` |
|---|---|---|
| Start, Refine, batch, review runs | yes | yes |
| Bind proof | identity of the child pid | identity (helper pid is the agent's) |
| Origin stamp | child environment | spool `env` |
| Window titles (OSC 0) | n/a | yes (Terminal reads it) |
| Jump | selects the row | raises the Terminal window |
| Close | the pty | the window by AppleScript, or the tab by ⌘W |
| Type: question burst, `/compact`, `continue`, typed replies, `/clear` | yes | **no** |
| Phone view of the terminal | yes | no |
| Needs macOS Automation permission | no | yes, once |
| Needs Accessibility | no | for tabs (open beside the project, close one tab) |

A session a person starts by hand inside VS Code (or any other app's terminal)
still shows on the Fleet, **view-only**: no Jump, no typing, no Close, and the
capability flags (`can_jump`, `can_type`, `can_close`) say false so the clients
draw no button. The verbs that would have needed the extension refuse in one
plain sentence.

**A project already open in Terminal gets a tab, not a window.**
`spawn_terminal_app` asks `terminal_app.project_ttys(root)` (executor, one
`psutil` walk) for the ttys of every process working inside the project or a
card worktree below it, and `open_script` hands them, validated, to the
script: with Terminal running, the first window holding a tab on one of them
is brought forward and ⌘T is pressed through System Events (Terminal's
dictionary has no `make new tab`), then the command runs `in selected tab`.
That needs Accessibility once. No such window, no Accessibility, or no new
tab within two seconds: a plain `do script`, a window of its own, as before.
The script answers `tab` and the launch logs `opened in a tab`.

**Close never meets Terminal's "terminate the processes?" sheet.**
`terminal_app.close` first runs `end_tty_processes(tty)` on the executor —
SIGHUP, then SIGTERM, then SIGKILL, `END_GRACE_SECONDS` apart, to this user's
processes on that tty only, never the daemon — because the Close or Done that
reached it is already the decision the sheet would ask for. A lone tab then
closes its window; a tab sharing its window is selected, its window raised,
the front window's selected tab re-read as that tty, and ⌘W pressed (System
Events, Accessibility). Any miss answers `tabs` and closes nothing
(`TERMINAL_APP_OTHER_TABS_REFUSAL`, naming the Accessibility switch). A tab
that closed itself when its processes ended reads as a close, and so does a
`tabs` or `pending` answer once `end_tty_processes` had ended something: the
session is gone and the tab merely stays on screen, so `close` returns
`{"matched": True, "tab_left_open": True, "note": <the refusal words>}` and the
caller forgets the session instead of refusing about one it just ended.
Before any of it, `_close_session_terminal` re-checks the pid at the press
(`_pid_is_session_now`, strict: a process it cannot inspect is not
confirmed), because ending every process on a tty aimed by a recycled pid
would take a stranger's tab; a Codex row has its own identity proof and passes. The test suite
stubs `end_tty_processes` and `project_ttys` for every test (`conftest.py`):
a test tty may be a real tab on the machine running it.

**Titles.** `terminal_title.TitleWriter` names a row with `terminal_app` by
project and card instead of by badge: OSC 1 (Terminal's tab) is the card —
`card_label`, the card's title by `origin_card` with the verb prefix, else the
row's name — and OSC 2 (the window) is `project · card A | card B` over every
card of that project running in Terminal, in start order. Terminal's title
bar reads `window — tab`, which is why the tab leaves the project out. Card
titles reach the writer as a private side map (`_card_title_by_id`), not a
snapshot key.

Terminal's two honest gaps are typing and tabs. Typing:
`do script ... in tab` appends a newline, so a digit-only burst is impossible
and a misfired Enter would confirm a dialog; `session_io.can_send_text` is
**not** widened to Terminal, so `can_type` stays false, the question buttons
are absent, `autocompact`, `limit_resume` and `typed_reply` skip the row (the
documented behaviour for Terminal.app, `preferences.py`) and the row's hint
says to answer in the window. Close: `terminal_app.close_script` closes the
window **only when the matched tab is its only tab** (`count of tabs of w`); a
window with other tabs closes nothing and the press is refused in words
(`TERMINAL_APP_OTHER_TABS_REFUSAL`, "close it there"), so a tab that happens to
share a window is never taken with it. After `close` the script polls for a tab with that tty
to disappear, up to `CLOSE_POLL_SECONDS` (5 s; the `osascript` bound,
`CLOSE_OSASCRIPT_SECONDS`, 6.5 s, covers it and keeps the whole close inside the
phone's 8 s first attempt, so no resend runs a second close), because Terminal asks for confirmation
whenever a process is running and the person answers it there. A tab gone by
then is a match and the card finishes; a -1719 while the window list changes
reads as "still there", not as "no window matched". A tab still standing when
the poll ends (the sheet is unanswered, or Cancel was pressed) answers
`pending`: refused in words, "The Terminal window is still open — Terminal
asked to confirm closing it. Answer it there, then press Close again", the
session is not forgotten and the card not finished. If the person confirms the
sheet after the poll has ended, the window goes but the card stays where it
was; pressing Close (or Done) again finishes it. A
call that overruns the bound is refused naming the sheet and the Automation
switch (`TERMINAL_APP_CLOSE_TIMEOUT_REFUSAL`); nothing is retried. The merge
pre-close (`_close_finished_then_wait`) keeps the stopped-category gate: a
finished session reads `sleeping` live, a running one is refused.

A session the person started by hand in Terminal.app also reads "runs in a
Terminal window" and gains working Jump and Close. `terminal_app.is_terminal_app`
reads `TERM_PROGRAM == "Apple_Terminal"` off `ps -E` (the **last** such token,
which is the environment's, so a prompt that spells one cannot spoof it) and
the tty beside it, cached by start time; a
failed read is kept five seconds rather than re-forked on every snapshot.
Close is behind `can_close`'s stopped-category gate **and re-checked at the
press**: `close_session_terminal` refuses a Terminal-window session whose
current category is not `waiting` or `sleeping`, **or is missing**
(`TERMINAL_APP_WINDOW_BUSY_REFUSAL`), so the phone, the relay and a session
token cannot close a hand-opened window mid-turn. The gate is the press's:
Dark Army's own closes of a session it has finished with (a card moved to Done,
Review & merge's pre-close, a reviewer after its verdict, an old close-out
script) pass `check_stopped=False`, because closing a running session is what
they are for. One press passes the gate while running: a card's live planning
run closing its own tab (`close-out.sh --plan`), recognised as a
`close_terminal` on the **session token alone** (`own_planning`, never the desk
token's panel, phone or relay) for a session that is some card's
`refine_session_id` on a live link — it is mid-Bash-call when it asks. The tty is resolved once, on
the executor, and handed to `session_io.close_terminal`.

## The auto-mode offer is off in what Dark Army starts

Claude Code's offer to set auto mode up opens over an idle input box and
swallows what is typed there. Both launchers pass
`--settings '{"skillOverrides":{"auto-mode-setup":"off"}}'` straight after
`claude` (`dispatch.offer_off_argv`), so those sessions never raise it and have
no `/auto-mode-setup` command. The person's settings files are not written. An
argv that already carries `--settings` is left alone (two do not merge): a
router launch gets the key inside its own file. A tab started by hand is
covered by the screen reading instead (`docs/pty-broker-contract.md`).

## The Automation prompt

The first `osascript ... tell application "Terminal"` raises macOS's "Dark Army
wants to control Terminal". A denial makes every later call fail with AppleEvent
error `-1743`; that is `terminal_app.TERMINAL_APP_AUTOMATION_REFUSAL`, a refusal
in words naming System Settings ▸ Privacy & Security ▸ Automation, never a silent
nothing and never a retry loop. A call that times out while the prompt is still
open is the same refusal in other words (`TERMINAL_APP_TIMEOUT_REFUSAL`; Jump has
its own, `TERMINAL_APP_REVEAL_TIMEOUT_REFUSAL`, answering before Jump's own
five-second bound). When Terminal was not already running, Start runs the
command `in window 1` only if Terminal then has exactly one window with exactly
one tab that is not busy, and falls back to a plain `do script` (a new window)
otherwise or on any error, so a restored window the person was using is never
taken over. A source run is prompted as `Python`, so the
development build and the bundle have separate grants.

## The preference and a downgrade

`preferences.json` carries `board_launcher` (`""`, `"own"`, `"terminal"`; a
stored `"editor"` from an older build reads `"own"`). `board_own_terminal` is
never renamed. `BobCompanionApp._set_board_launcher` writes **both**
(`board_own_terminal` stays `true`, because `own` and `terminal` both left the
editor behind), so a downgraded build reads a consistent answer, and a
`board_own_terminal` that is off (the old "editor") reads `"own"`. The board snapshot carries `launcher` (the
resolved machine-wide answer) and keeps `own_terminal_enabled == (launcher ==
"own")`, so START HERE and the Backlog select mode are unchanged. Each row
carries `terminal_app`. The phone decodes neither.

## Adding Ghostty or iTerm2

The seam is `dispatch.LAUNCHERS`, `dispatch.spawner` and a module shaped like
`host/dark_army_daemon/terminal_app.py`: `write_spool` (or any argv-free
hand-off), `open_window`, `await_receipt`, `is_*`, `owns`, `reveal`, `close`.
The same rules apply: the shell receives a constant template and a token,
never an argv element; the receipt is the agent's own pid; typing is claimed
only where it is real.
