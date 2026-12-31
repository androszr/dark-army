# The terminal-hosting broker

Lifted out of `CLAUDE.md` on 6 Sep 2026, which keeps the short contract and
points here. `host/dark_army_daemon/ptyhost.py` (the daemon's side) and
`host/dark_army_daemon/pty_broker.py` (the helper process) keep a hosted
agent terminal alive across a restart of Dark Army.

## The line they speak

`BROKER_LINE_LIMIT` lives in `ptyhost.py` — **one definition**, referenced as a
module global on both sides so a test can patch it. It is sized for the
greeting's worst case: `HELLO_TERMINALS_HEADROOM` full rings plus
`HELLO_SCREEN_HEADROOM_BYTES` each, because the hello and the `start` / `reap`
replies carry every terminal's whole ring as base64. asyncio's 64 KiB default
was what once left a new daemon detached from three live agents.

The broker's `data` frames are sliced at `DATA_FRAME_BYTES` **in order from one
coroutine**, so a not-yet-upgraded daemon still reads them. One rung on, the
pane's stream slices its opening paint at `terminal_stream.PAINT_CHUNK_BYTES`
(half `MAX_FRAME_BYTES`, or the codec's `max_plain` where smaller) and stops
coalescing live `D` frames at the same figure, so one further `DATA_FRAME_BYTES`
item overshoots it and still fits the frame cap.

The `close` request may carry an optional number of seconds to wait before
SIGKILL, under the key `grace`. The broker clamps it to
`[0, CLOSE_GRACE_SECONDS]` and an absent or unusable value
means the 2-second default. An older broker ignores the key. Only tests send a
shorter wait; the daemon's own closes send the default.

**Close is a hangup.** `PtyHost.close` sends SIGHUP to the child's process
group, as closing a Terminal window does, and SIGKILL only after the grace, for
a process that ignores SIGHUP on purpose. The broker itself ignores SIGHUP
(`main()`), and an ignored disposition is inherited across `exec`, so
`PtyHost.start`'s pre-exec hook resets it to `SIG_DFL` in the child. Before
that reset (13 Dec 2026) every Close ended in SIGKILL. A broker started before
the upgrade keeps children that ignore it until the broker is replaced, which
only its own exit or the kill switch may do. Pinned by `test_ptyhost.py` and
`test_pty_persist.py`.

## Each terminal is its own app group

On 25 Dec 2026 at 00:24 a Force Quit of a Chrome that an agent's browser test
had started closed the keeper and ten agents. macOS's Force Quit window ends
a whole **coalition**, a coalition is inherited from the parent, and Dark
Army, the keeper, every agent and everything an agent started were in one.
Only launchd can make a new one: `coalition_create` and a spawn that names a
coalition both answer `EPERM` for an ordinary process.

So a keeper started with `--own-groups` (the daemon's `PtyHost(own_groups=
True)`; off for every other caller) starts each terminal through
`terminal_carrier`: a one-terminal launchd job (`com.dark-army.terminal.<token>`,
`RunAtLoad`, `LaunchOnlyOnce`, `ProcessType=Interactive`) running the keeper's
own interpreter. The keeper listens on `carrier-<token>.sock` beside its own
socket (0600, folder 0700), checks that the peer is this user's process running
that module with that socket, unlinks the socket and plist, and sends
`{argv, cwd, env}` with the pty's slave side as `SCM_RIGHTS`. The carrier
checks the keeper's uid, forks, and the child takes the terminal (`setsid`,
default signals, controlling tty) and execs. The agent's environment and argv
cross that socket only, never the plist, the job's argv or the log; the plist
names only `PYTHONHOME`, `PYTHONPATH`, `RESOURCEPATH` and
`PYTHONDONTWRITEBYTECODE`, which launchd would not pass on.

- **The keeper-carrier exchange only ever gains keys**: a live older keeper
  runs the carrier from whatever bundle is on disk, so no key is renamed,
  removed or newly required.
- **The peer check filters a wrong peer; it is not authentication** against
  another process of the same user.
- **The agent is unchanged to everything else**: the reported pid is its own,
  it leads its session, and typing, resize, Ctrl-C, Close and exit statuses
  are as before. Only its parent is the carrier rather than the keeper
  (`cpu_watch.group_machine`, the process list and the kill switch know it).
  The status comes back over the carrier's socket, so a carried terminal is
  marked exited by that, not by the pty's end of output. A carrier that dies
  alone leaves its agent running; the keeper then watches the agent's pid and
  never calls a live one exited.
- **The keeper still holds the terminal**, so a restart of Dark Army keeps it,
  and a keeper that goes hangs the agent up by closing the master.
- **The fallback**: a refused, silent (`START_BUDGET_SECONDS`) or impostor job
  is booted out, its files removed, and the terminal starts the old way, once.
  Dark Army's log gets a WARNING naming the reason, written by the daemon from
  the keeper's reply: the keeper's own output is discarded. After the hand-over there is no second attempt: two agents
  must never start for one press. `start` is a slow op, so other terminals'
  keystrokes do not wait on launchd.
- **The agent that started the app still shares its group** and ends with it,
  helpers included: a program cannot put what it starts outside its own group.
- **A keeper from before this** sends no `own_groups` in its hello. The daemon
  attaches as ever, warns once per keeper pid and **never replaces it**. The
  protection starts only when the person replaces the keeper (a Mac restart,
  or the kill switch then opening Dark Army); no build, install or agent does.
  An older Dark Army ignores the new keys a newer keeper sends.
- **Permissions** (read on 25 Dec, no prompt raised): macOS attributes a
  carried agent to the same identity as before, so what was allowed for
  folders stays allowed and the microphone answer is unchanged. Notifications
  are posted by the app process, which does not move; that was not tested with
  a new notification.

Each job's outcome is counted as `terminal_group_set`. `tools/force_quit_test_app.py`
is the harmless window for the one check by hand. Pinned by
`test_terminal_carrier.py`.

## The keeper has its own group too

A terminal's own group protects it from what its agent opens. The keeper that
holds every terminal was still born in Dark Army's group, so a Force Quit of
Dark Army itself ended the keeper and every agent.

So the daemon's host (`PtyHost(keeper_job=True)`; off for every other caller)
starts the keeper through the same carrier as a terminal:
`terminal_carrier.start`, with `/dev/null` in place of a terminal, the label
`com.dark-army.keeper.<token>` and the keeper's usual command line. The
keeper's parent is that helper (about 8 MB more, once per keeper) and both are
in a group of their own. The environment crosses the 0600 socket; the plist
names only the four Python variables. The daemon then lets go of the helper
(`CarriedProc.let_go`). One attach runs at a time, and a keeper is started
only on `refused`, so two callers cannot start two.

- **launchd refuses** (`CarrierUnavailable`: nothing was handed over): one
  WARNING with the reason, and the keeper starts the old way once, in Dark
  Army's group. An unprotected keeper beats no terminal.
- **Handed over and silent** (`OSError`): nothing else is started in that
  attempt. The wait that follows finds the keeper, or the attach fails as
  before.
- **launchd never restarts it.** The job is `LaunchOnlyOnce` with no
  `KeepAlive`: a keeper that closes itself (idle, stranded, `shutdown`), is
  stopped by the kill switch or crashes stays gone until Dark Army needs one.
- **The stop record** (*When it stops*) rests on `broker_stop.ExitWatch`,
  which reads the status of a process that is not Dark Army's child. The old
  `Popen.poll()` leg exists only for a keeper started the old way. Where macOS
  refuses the watch the cause is `unknown`, never guessed.
- **The reading, not a flag.** Once per keeper pid, `app_group.shared` compares
  the daemon's groups with the keeper's. Shared is one WARNING and changes
  nothing else; unreadable is `unknown`. Each reading is counted as
  `keeper_group_read`.
- **An older keeper** is found by its socket, used as it is and never
  replaced. One the app started directly shares Dark Army's group only until
  Dark Army is next restarted from its bundle, which gives the app a new group.
  The next keeper to start (a Mac restart, login or the kill switch) is the
  first to use the job.
- **Logout ends it**, as it ends each terminal's job; the next login starts a
  new keeper on demand.

## Connecting, and never doubling up

`_broker_connect()` answers `connected` / `refused` / `unreadable`, and
`attach()` spawns **only on `refused`** — a second broker over a live socket
unlinks its path and strands its terminals. The broker itself probes before
unlinking and exits 3 when somebody answers.

A link that drops mid-run is a WARNING (`pty broker link dropped (pid N, M
terminal(s)); reconnecting`) and `_reconnect_loop`
(`RECONNECT_FIRST_SECONDS` doubling to `RECONNECT_MAX_SECONDS`), which
`disconnect()` alone ends (`_closing`); a reattach carries each terminal's
subscribers over and feeds the gap, so the panel's open socket keeps drawing.

The broker is always spawned with `--sock` **and** `--pidfile`.

## When a broker stops

Two rules, and the second was added on 6 Sep 2026 after four unreachable
brokers piled up on one machine in an afternoon.

**Idle.** With no live terminal and nobody connected, it quits by itself on
`IDLE_EXIT_SECONDS`, checked every `ORPHAN_CHECK_SECONDS`.

**Stranded — the moment its socket is no longer the one it bound.**
`Broker._stranded()` compares `(st_dev, st_ino)` recorded in `start()` against
the path today, so a *replaced* door counts as a deleted one: either way nobody
will ever reach this process again. That rung **outranks** the live-terminal
rung in `_should_exit()`, which made the old existence check dead code for any
broker actually doing its job; the terminals it holds go with it, through the
idle exit's own `await self.engine.close_all()`. It never fires with no
recorded identity, and never while `_writer` is set — a connected daemon **is**
reachability, whatever the path says.

**Only a stat that answers strands it.** `FileNotFoundError` /
`NotADirectoryError` — and an inode that has moved — are the whole rule. Any
other `OSError` is *cannot tell*, not *unreachable*: one WARNING per process
and the broker stays up. This rung closes live terminals, so a transient EIO
at a 30s tick must never be enough to fire it.

**Never by hand.** The broker is the one process that keeps a hosted
terminal — and the agent inside it — across a daemon restart: Quit and
Restart both go through `_shutdown(keep_terminals=True)` and leave it up on
purpose. `pkill -f pty_broker`, `kill` on its pid, `osascript quit` followed
by a sweep of "everything Dark Army" — any of these closes every hosted
terminal and kills every session inside, and the rows come back after the
relaunch as ghosts. An agent rebuilding or relaunching Dark Army from a
terminal stops the *app* (`osascript -e 'quit app "Dark Army"'`, or the
panel's Restart) and nothing else; the only sanctioned way to end the broker
is the kill switch, which a person presses.

**The `~/.bob-companion` link keeps a live broker reachable, and it is
permanent.** A broker that bound `~/.bob-companion/pty.sock` before the
folder became `~/.dark-army` stats a path that still resolves, through the
link, to the same `(st_dev, st_ino)`, so `_stranded()` never fires. No step
may restart the broker to "pick up the new path", and no code may remove the
link. Learned on 12 Sep 2026, when a
sibling agent's rebuild command ended in `pkill -TERM -f
bob_companion_daemon.pty_broker` (the module's name then) and took a colleague's ad-hoc terminal with
it.

**And the daemon notices when one has.** Every session named for a hosted
terminal carries `hosted` on its own state, persisted with `sessions.json`
(the pid is not). After the attach at startup — before the first snapshot —
`BobDaemon._retire_hostless_sessions` forgets every `hosted` session the
broker's hello no longer lists, with the `terminal closed` verdict
(`TERMINAL_CLOSED_REASON`), its restored question dropped with it;
`_check_liveness` applies the same rung to a pidless hosted row. The broker's
list is read only while the link is up (`PtyHost.connected`): an empty map
during a reconnect is not a list of zero terminals. A hosted row with a live
pid is the identity check's, as before — a session resumed in an editor after
its terminal went is not re-judged by a list it is no longer on. Pinned by
`test_hosted_terminal_gone.py`.

**A terminal's name follows `/clear` to the live successor.** `/clear` keeps
the process and changes the session id; `_forget_session` unbinds the old
name so the next enrich names the successor. Two rules in
`BobDaemon._pty_handle_for` keep that true. First, a *finished* or
*abandoned* row never names a terminal by its pid: the old id's Recently
finished row has the same pid as the successor, and before this rule it
re-took the pane every frame, which left the live row with no terminal and
no Jump. Second, a name the broker still holds for a session Dark Army no
longer tracks — a missed unbind, or one kept across a restart — is re-pointed
by `_pty_name_is_stale`. That happens only when a bindable snapshot row
whose pid **is** the terminal's own child asks for it, so a descendant or
background agent can never take the pane. Pinned by
`test_pty_clear_successor.py`.

## When it stops, it is written down

On 25 Dec 2026 the broker ended with ten agents and nothing said why: the
Force Quit told under *Each terminal is its own app group*. A keeper from
before that section, or a terminal that fell back to the old way, still shares
its group with what its agents open, and the app can be in it too. A keeper
can also crash, be signalled or close itself, so every stop is recorded.

**The file.** `pty-stops.json` beside the pid file (`broker_stop.py`,
`paths.PTY_STOPS_PATH`, private), the last 20 stops: `pid`, `at`, `via`,
`cause`, `signal`, `exit_code`, `terminals`, `app`, `noted`. An entry whose
`noted` is false and has the same pid **is the same stop** and is merged;
the keeper's or the kill switch's cause, count and time win over what the
daemon read off a status. A noted one with that pid was an earlier process.
A missing or damaged file reads as empty.

**Three writers.** The broker leaves a last word before its idle, stranded
and `shutdown` exits, and records `crashed` for an exception after it bound
(nothing before binding). The kill switch notes the press before it signals.
The daemon records the rest: `PtyHost` watches the hello's pid with
`kqueue` (`NOTE_EXITSTATUS`, which reads a reparented non-child's wait
status) and, on a dropped link that neither `disconnect()` nor
`stop_broker()` asked for, takes the pid and count before the reconnect and
waits up to `EXIT_WAIT_SECONDS` in its own task. A broker still alive means
only the link dropped, and nothing is recorded.

**Seen at the next start.** Before the first attach (a new broker overwrites
the pid file) the daemon looks for un-noted entries and for a gone pid-file
broker nobody recorded. A pid file older than the boot is `mac_restart`. The
count is then the `hosted` rows last saved, so it counts agents, and can be
low.

**Causes.** `idle`, `stranded`, `shutdown`, `kill_switch`, `crashed`,
`force_quit`, `signal`, `exited`, `mac_restart`, `unknown`. For a SIGKILL or
`unknown` one bounded `log show --info` of loginwindow's lines names a Force
Quit, only after `Forcequit confirmed`: either `NAME [pid] calling back to
client to terminate`, or `_LSForceQuitApplication(asn=… "NAME" (pid)
options={…PresentFirstForceQuitDialogKey = 1…})`. The same call with that key
at 0 is a process taken along, and is ignored. At most three names, each once.
It is best effort, the wording is Apple's private text. At startup it is read
only when the daemon's own pid file was left behind (it was cut off too).

**Its own exits** (idle, stranded, `shutdown`) end with status 0. A broker
from before this change ends them with 1 and leaves no word, so `exited`
states the status and calls nothing an error.

**Who is told.** Each stop is one diary line (`terminal_host_stopped`) and
one log line. The line and the notice give the clock time, and the day too
when the stop was not today. A notice goes only when live terminals were lost and the cause
is not `idle`, `shutdown`, `kill_switch` or `mac_restart`.

**What cannot be told apart.** A SIGKILL with no Force Quit line is
"something outside Dark Army"; a Force Quit from the Dock may not go through
loginwindow. An older broker found at startup is `unknown`, `mac_restart` or
`force_quit`. A keeper older than this change that idle-exits while Dark Army
is closed leaves no word, so it can be reported as `unknown`. A stop in the last seconds of a quit can be lost. Pinned by
`test_broker_stop.py`.

## The daemon's backstop sweep

For a broker too wedged to notice, `PtyHost._sweep_strays()` runs **one shot**
at the first attach that ends connected (`_swept` set first, so a failed sweep
never retries), off the loop via `asyncio.to_thread`, and its failure is logged
at WARNING and never raised into the attach.

**That includes the leg that spawns a broker, and that is the principal case.**
A stranded broker no longer listens, so `_broker_connect()` answers `refused`,
the daemon starts a fresh broker and connects to *that* — the ordinary
startup-beside-strays picture. `attach()` therefore has **one** sweep site,
below both legs, reached only once `connected` is true: by then
`_broker_connect()` has taken the live broker's pid out of its hello, so the
exclusion below is intact whichever leg got there.

It signals `SIGTERM` at a single pid — never `os.killpg`, never `SIGKILL`,
never `_signal_group`; the stray's pty children take their SIGHUP from the
master fds closing, which holds because each child resets SIGHUP to `SIG_DFL`
at spawn (a broker started before that reset keeps children that ignore it). Targets come from the pure classifier
`stray_broker_pids(entries, sock_path, live)`, which admits a `(pid, argv)`
entry only on an **exact argv match**: an element `-m` immediately followed by
`BROKER_MODULE` as an exact element, never a prefix, and this exact socket by `realpath` in either `--sock P` or
`--sock=P` form — never a substring of a joined command line, since `grep`, an
editor and this project's own tests all mention that module name. An argv
naming no socket never matches. `live` — the daemon's own pid, the pid the
broker announced in its hello (`{"hello": True, "pid": …}`), and the pid file's
— is excluded, and the list truncates to `MAX_STRAY_SWEEP`, lowest pid first.
An entry whose real uid is not this user's is skipped, and an **unreadable**
uid (psutil answers `None` where the platform refused) is not ownership: it is
skipped too, because over-excluding is the safe direction for something that
ends in a signal. `_spawn_broker` passes `self.pid_path` as `--pidfile`
whenever it is set, so the pid file the sweep reads and the one the broker
writes have **one derivation**.

**The target is proved twice.** The scan names a pid; `_signal_stray` then
re-reads that one process's argv (`psutil.Process(pid).cmdline()`) and runs the
single entry back through `stray_broker_pids` immediately before `os.kill`. A
stray that exited in between frees its number for anything on the machine to
inherit, so a mismatch — or a `psutil.Error` — returns without signalling.
`_signal_stray` returns whether it signalled: the WARNING names the pids
actually signalled, never the candidates, and a refusal (gone, recycled, not
permitted) is one INFO line saying which.

**The hello pid alone enables the sweep**, and the pid file is an exclusion
only. `self._broker_pid > 0` is the gate: the connected broker is the one
process this daemon positively identifies. A broker from a build older than
the hello's `pid` key sends none, so the sweep does nothing at all against it
— a stale `pty.pid` from a previous boot, naming a number the machine has
since recycled, must never be the thing that licenses a `SIGTERM`. Such a
broker cannot retire itself either, and the sweep starts working after one
upgrade cycle; that is the right cost. The pid file is read with
`Path(...).read_text()`, never `open(...)`:
`test_ptyhost.py::test_nothing_here_reaches_a_file_under_paths` greps for it.

Pinned by `host/tests/test_ptyhost.py` and `host/tests/test_pty_persist.py`.

## The child's environment

The broker is started by the app, and the app is routinely relaunched by a
dev rebuild — or an `open -a` — from *inside* an assistant's terminal. The
broker then keeps that environment for as long as it lives, across every
daemon restart. A child started on its pty must not be told it is that
session: with `GROK_SESSION_ID` inherited the hook stamps `provider=grok`,
liveness asks `looks_like_grok` of a claude binary and evicts a live session
as "PID gone" at the first tick; the channel announces the other session's
id and is refused as "already held"; a stale `BOB_COMPANION_ORIGIN` says the
row was opened to plan a card it never saw.

So `PtyHost.start` runs `subprocess_env.clean_env`, which strips
`SESSION_ENV_VARS` (Grok, Claude and Codex ids, `CLAUDECODE`, `CLAUDE_PID`,
the origin stamp, `TERM_PROGRAM`) and the `SESSION_ENV_PREFIXES` families
(`CLAUDE_CODE_SESSION_*`, `CLAUDE_CODE_MESSAGING_*`, `CLAUDE_CODE_BRIDGE_*`)
and keeps what a person set (`CLAUDE_CODE_DISABLE_TERMINAL_TITLE`,
`CLAUDE_CONFIG_DIR`, `ANTHROPIC_*`). The one stamp put back is the caller's
own, read off the `env` argument after the strip — `spawn_local`'s or the
broker allow-list's — never the inherited one. Pinned by
`test_subprocess_env.py` and `test_ptyhost.py`.

**The PATH, including from a broker older than the fix.** `clean_env` and
`adopt_login_path` give a child a login shell's PATH (`/etc/paths.d`,
Homebrew's `/opt/homebrew/bin` among them), but only in code the broker
actually runs. A broker from before 22 Sep 2026 hands every child launchd's
bare PATH and never retires while a terminal lives. On 25 Sep 2026 a standing
Lead Agents chat had kept one alive for three days, and every agent it
opened reported `node` missing. Its `env` allow-list takes no PATH, so
`PtyHost._login_path_argv` leads the argv with
`/usr/bin/env PATH=<the app's login PATH>` whenever the hello lacks the
`hook_sock` key, the mark of a broker that adopts the PATH itself. `env`
execs in place, so the pid the broker reports is the agent's own. Pinned by
`test_pty_persist.py`.

**The person's profile, through their own shell.** Nothing a person exports
in `~/.zprofile` or `~/.zshrc` reached an agent on Dark Army's terminal: a key
read from the Keychain there (`MESHY_API_KEY`) was missing in every card's
session on 18 Oct 2026. `_broker_start` sends
`subprocess_env.shell_argv(argv)` — `<login shell> -l -i -c 'exec "$@"'
<name> <argv…>` — and `_login_path_argv` wraps the whole. The shell computes
the exports inside the child, so no secret rides the broker's `env` (one
origin key, on purpose) or the argv (`ps`); `exec` keeps the pid the agent's
own. The shell is the account database's (`pwd`), used only when it is an
absolute `zsh` or `bash`; anything else keeps the bare argv. The suite sets
`USER_SHELL_ENV` off (`conftest.py`), so no test runs the machine's profile.
Pinned by `test_subprocess_env_user_shell.py`.

**A typed line is the words, then Enter as its own write.** One write of
`text + "\r"` reaches Claude Code as one burst, which it reads as a paste:
from about 140 characters the Enter lands as a line break in the input box
and nothing is submitted, while the sender is told ok (18 Oct 2026). Two
writes are not enough either: a drain only proves the bytes left Dark Army's
queue for the kernel. A program that stalls longer than the gaps reads the
waiting pieces and the Enter in one burst (26 Dec 2026: a 1,270-character
hand-off sat unsent for five hours as 256 characters and
`[Pasted text #1 +1 line]`; reproduced on Claude Code 2.1.352 by freezing it
0.3 s). So both typing routes — `session_io._type_into_pty` and the daemon's
`_terminal_line_input` (Comm, the phone, a review run's Continue) — type
through one helper, `typed_line.put`, under the handle's lock (typed lines
only: raw desk keys never wait). Pinned by `test_typed_line_sent.py` (with a
stand-in box that stalls, `tests/fixtures/stalling_box.py`, and opt-in cases
on a real CLI, `DARK_ARMY_REAL_CLAUDE=1`) and `test_terminal_line_enter.py`.

*The words.* A tab outside a bracketed paste is typed as four spaces (`typed_line.spell_tabs`): Claude
Code 2.1.352 draws an unfenced tab as four but moves its cursor by one, so the
pieces after it land early and the message arrives reordered. So no tab key is ever sent for words, and
the phone's line takes a tab like the desk's (every other C0 byte and DEL is still refused from the
phone). A chat that still finds a message in another order says so (`docs/comm-composer.md`, *A
message that arrived changed*). Pieces of
`PTY_WRITE_CHUNK` (256); a leading Ctrl-U stays on the first piece. After each
piece it looks every 20 ms until the box shows the words so far. A box that is
empty or shows an earlier point is a program behind: after `BEHIND_SECONDS`
(5) over the line, no Enter and the busy refusal. A box showing anything else,
or unreadable, for 0.3 s goes on with the 30 ms gaps, unsure; it never
refuses for that. With no box to read (no grid, Codex, Grok) the writes and
pauses are as before and nothing is looked at afterwards.

*The Enter.* After `session_io.PTY_ENTER_GAP_SECONDS` the shared last look
below and the caller's `still_clear` run again, so a dialog that came up in the
pause and is reported or recognised is never confirmed by it
(`TERMINAL_TYPED_NOT_SENT_REFUSAL`). After that or the busy refusal the words
sit in the input box unsent; both refusals say so, since a blind retry would
submit them twice.

**The shared last look.** Every line with an Enter, on both routes, is asked
for a permission prompt or question, on record or on the screen, before its
first byte, before and after each piece and right before the Enter
(`daemon._dialog_in_the_way`, `port.hint`). On record means reported on the
session given, the terminal's bound one or any with its pid, since the name can
trail a `/clear`. Unsure is yes. A stopped line goes the way of any line that
did not arrive, and `typed_line_prompt_met` counts it once. A caller's
`still_clear` is for what it asks beyond that. Keys sent with `newline=False`,
raw desk keys and a bare Enter do not pass it. Not closed: a dialog neither on
record nor recognised on the screen still types as before, as do the few
milliseconds between the last look and the program reading the byte.

**While the screen shows "Send or clear your message to answer" above the
box**, nothing more of a typed line is written, on either route. It is asked
before the first byte (nothing typed, the prompt refusal), after each piece
(no further piece and no Enter: typed, not sent) and right before the Enter.
The same answer stops every later Enter and every Ctrl-U on Dark Army's own
words, the bare kill-line after a dropped Lead line included. It is known by
its shape, not its words alone: the whole sentence ending its line or followed
by `·` (with ctrl+s unbound nothing follows it), or its start, at least
"Send or clear your", on a line cut off (`…`, or at the right edge). It is
looked for up to 12 rows above the box, not past the nearest rule, since a
notice may sit between (measured: the hint five rows up at 32 columns),
so ordinary text above the box that opens the same way does not count. The
hint is Claude Code's own: with words waiting, a permission prompt or a
question is drawn above a box that still reads as those words (measured on
2.1.352; one Enter sent the message and approved nothing, a second could
approve). It stands after a restart too, when no dialog record exists yet. If
a Claude Code update rewords it, the other guards remain.

**A box grown towards the top of the window can hide the hint**, which sits
above the box with any notice between, so the upper rule needs eight rows over
it (`hint_hidden`); Claude Code keeps the box at the bottom of the window, so a
short message leaves them. Without that room, no second or third Enter is
written. The first Enter is: refusing it
would leave every long message on a small pane unsent. It rests on the hint
having been asked while there was still room and on the recorded prompts and
questions; a dialog that appears after the box outgrew the window and before
any record is not seen, and the measurement says that one Enter approves
nothing. A Ctrl-U is pressed there and checked again as the box shrinks.

*Was it taken?* Yes where the box held the words before the Enter and now
reads empty or without them (a line queued into a running turn counts), or the
session's prompt hook came and the box does not hold them. `typed_line.judge`
says `own`, `swallowed`, `gone`, `other` or unread. Own words are the folded
line (no white space or invisible characters), its end where the box's top has
scrolled off, or at least 40 characters of its start followed by exactly one
paste placeholder whose line count accounts for the rest. **A second Enter is
written only when the box proves every Enter written was read and
swallowed**: a line break under the words for each, or the same in the
placeholder's count, seen twice 0.2 s apart. A row filled to the edge proves
nothing (a wrapped cursor looks the same). Three Enters in all. It is never
written where the shared last look above says no (a prompt or question on
record for any of the terminal's sessions, the hint or a window on the screen,
or a check that fails), for a session Dark Army holds no state for, where the
person pressed a key since the typing, or where the hint could not be seen.

*The answer.* `taken`, else after at most `INLINE_SECONDS` (3) `pending`, or
`unseen` for a box that cannot be read. `_terminal_line_input` answers
`(True, "")` or `(True, <note>)`; `send_text` keeps `sent: True` and adds
`taken` and `note`. A hand-off says "handed to" only for a taken line.

*The watch* (`daemon._watch_typed_lines`) exists only while a line is
unresolved: each second for a minute, then every 5 s. A closed terminal or a
key of the person's drops the record; taken drops it; a swallowed Enter is
pressed again through the terminal's lane (`line_finish`). Own words never
proved swallowed after `STUCK_SECONDS` (60): a line Dark Army composed is
cleared (the first Ctrl-U must change the box within a second), its late
prompt hook is waited for 5 s, and the sender is told, the Chief Agent with
one line and the delegation dropped (a lost briefing of his is told the same
way, by its first words). A person's chat message is never cleared:
it is listed as not delivered and stays. A clear stopped partway (a dialog, a
busy or slow terminal) is resumed: from the first Ctrl-U written, what is left
counts as Dark Army's. A Ctrl-U that changes nothing within a second is not
followed by another while the box stays as it was, and the sender is told
once; a press that takes effect late is carried on from. A
lost line says what it was (hand-off, the person's answer, a card notice),
undoes only the delegation record that send made (an older one it replaced
comes back with no permission, so a take-back in between stands), and a routed
question
climbs instead. **Nothing is ever typed again by itself**, and a reload retype
takes the line over from the watch, still as its first sender's (the Chief
Agent's hand-off is cleared and told to him if the retype sticks too). A typed line is armed for that retype at
its first Enter, so a prompt hook during the look confirms it.

*Across a restart.* `~/.dark-army/typed-lines.json` (0600, at most 64) holds a
line not taken: handle, pid, session, times, Enters, sender and salted
digests of the words and of the box, never the words. It is read before the
broker is attached and taken back only
where the broker still lists that terminal with that pid (without the broker
the rows are held, never written over, and taken at the first attach), and the watch waits
`STEER_REPLAY_SETTLE_SECONDS` before it presses. A box that matches no digest
is nobody's to press. A missing or damaged file is no record.

**A draft keeps apart** (`input_draft.py`, 25 Dec 2026). Dark Army's line was
appended to whatever a person had half typed, and its Enter submitted both.
Now nothing of Dark Army's is typed into a box holding words that are not its
own: it waits, or a person's message is refused (`PTY_DRAFT_REFUSAL`) with
nothing typed. Nothing erases or puts back a draft. A bare Enter from the
desk (an empty line) is the person sending their box and is let through.

*How the box is read*, off the `Screen` the daemon already keeps (measured on
Claude Code 2.1.352), on the loop only since reading parses: from the cursor,
a rule of `─` below and one above (the upper may carry a label), `❯` or `!`
plus a no-break space on the first row, two blanks on every following row.
Content is any cell from column 2 that is neither blank nor dim; the inverse
cell under the cursor does not count where the box also holds dim cells (a
greyed-out hint's first letter). The suggested next prompt and a fresh
session's placeholder are drawn wholly dim, cursor at column 2 and no
inverse cell, so they read as empty (measured on 2.1.352 at 100 columns).
`!` is always a draft. With the upper rule
scrolled off, indented rows with content are a draft. Anything else is
unread. A picker, a search or the transcript view is unread **and** a window
(below): nothing is typed into it.

*A window over the box* (`input_draft.window_over_box`, 28 Dec 2026). An
unread box whose screen shows one of Claude Code's own windows takes no words:
it would swallow them. A window is a footer naming how to leave it (`esc to
cancel` / `close` / `go back` / `exit`, never `esc to interrupt`) under a
full-width rule of `─` or `▔`, holding the cursor or ending the screen.

A window with no footer to read is known by a mark only a window draws
(`input_draft._window_marks`, measured on 2.1.352, 29 Dec 2026). A rule here
is a row whose first three cells and last cell are `▔`, or `─`, so a passing
notice may sit inside it (`▔▔▔ Kept model as Sonnet 4.5 ▔`, seen on `/model`,
`/resume`, `/theme`, `/config`, `/plugin` and `/btw` when a window opens soon
after another closed). The marks are: a topmost `▔` rule whose next row does not
start with `❯`, `!` or `>` (a notice on the edge, and a window cut off at the bottom
of a small terminal: `/status`, `/stats`, `/help`, `/usage`, `/theme`,
`/sandbox`); the row under the last rule starting `Showing detailed` or
`q/ctrl+o to exit` (the Ctrl-O transcript and its `?` list, also wrapped at
33 columns); and the cursor on a row starting `⌕` under a rule (the history
search at 100x8 and 33x10, the transcript's own search). A box redrawn with
`▔`, above or below too, keeps its marker under the topmost one and is no
window. Nothing is ever pressed on a mark: the
offer with a notice on its edge reads as an unknown window.

Nothing of Dark Army's is typed into a window, on either typing route
(`PTY_WINDOW_REFUSAL`), and the answer hint is true while it is up, so no
Enter or Ctrl-U reaches it; one that opens between pieces stops the line. One
window is closed first: Claude Code's offer to set auto mode up, matched whole
(its title as the block's first words, then exactly one of its two screens'
rows and footer, folded so a narrow screen reads the same). `_clear_the_way`
writes one Esc per screen of it, at most two, never an Enter, a digit or an
arrow, so nothing is chosen, and only with no permission prompt, no question
and no key of the person's within `KEYS_FRESH_SECONDS`; if the box does not
read empty within `WINDOW_CLOSE_SECONDS`, the line is refused. A footer that
wraps on a narrow screen is read over its last three rows. A waiting hand-off
refused by a window goes back on its Lead's line (held as `window`) and is not
tried again while a window is up, so one hand-off counts and presses once. The first
screen is raised by Claude Code itself, so its match rests on measurements of
2.1.352; the second is checked against the real program
(`DARK_ARMY_REAL_CLAUDE=1`). `typed_line_window_met` counts each meeting.
Dark Army also launches its own sessions with the offer switched off
(`dispatch.offer_off_argv`); this reading covers tabs started by hand or
before that.

*Which way it fails.* A sure draft holds; a sure empty box types; a window
over the box refuses; any other unread box (one with none of those marks)
types as before, unless the person's keys say words are open (a printable
key or a paste since the last Enter, Ctrl-U or Ctrl-C; terminal reports are
not keys). A key under `KEYS_FRESH_SECONDS` (2) old holds too, since the echo
may trail. Codex and Grok terminals are not judged. `input_box_unread` counts
boxes that could not be read; `typed_line_held` counts lines held.

*Its own words.* `typed_line.RECORDS` keeps the last line typed per handle,
with its words in memory only. A line counts as Dark Army's only where its
composer marked it (`steering.composing`); a person's line that was not typed
to the end drops the record, so it is never cleared. The one exception: a
retype after a reload that finds exactly its own words in the box, with no key
since, clears and types them again; where a key has followed, the person has
taken the line over and it is not retyped. Words in the box that are those
(ignoring wrapping, or a piece of 40 characters or more of them), with no key
of the person's since, are Dark Army's (a key pressed while a permission
prompt or a question was open on the session answers the dialog and does not
count). Where its Enter was **held back** (a dialog, a busy terminal) the next
line looks again up to 20 times at 0.05 s, then clears them with at most 80
single Ctrl-U writes, stopping on a dialog, the hint, a key, a box that is no
longer what is left of them or an empty box. Where it was **entered** and not
taken, the box holds: the line is the watch's to finish, never cleared to make
room. After a restart an entered line is known by its digest; a held-back one
is not remembered and reads as a draft.

*Whose words* (`_unsent_whose`): Dark Army's own (with who sent it), a
person's (a key of theirs since Dark Army last typed there) or unknown. Every
line about a held message says which.

*Where.* The hosted line leg (`_terminal_line_input`) gates under the pty
lock and holds back its Enter if a key got in between. The kill-line routes
(typed reply, Dark Army's own `/clear`, auto-compact, limit resume, the
account hand-off's ask, the analytics review) ask `_input_line_ready` before
their journal intent. So do the autopilot and goal-thread wakes (`wake`), a
card message and a Lead's (`card`), and a Wrap up or Low priority press
(`press`). A wake waits (the pilot's tab is never swapped over a draft, and
after `GOAL_DRAFT_NOTE_SECONDS` the goal's thread says so once); a message or
a press is refused and, if it had waited in line, listed as not delivered. A
dropped Lead line is cleared whole by `_clear_own_words`. A refused
auto-compact tries again after `DRAFT_RETRY_SECONDS`, and a refused hand-off
ask pauses its move. A line retyped after a reload waits up to
`TYPED_LINE_RETYPE_HOLD_SECONDS` (600) for an empty box.

*Ctrl-U removes one drawn row, not the draft* (2,000 characters on 100
columns took 22 presses). The kill-line in front of a slash command therefore
never made a draft safe: it submitted the rest of it with the command. So
every sender asks first, and one Ctrl-U meets only a stray character, or a box
that cannot be read (typed as before). Pinned by `test_input_draft.py`,
`test_draft_keeps_apart.py` and the sender sweep in
`test_steering_routes.py`.
