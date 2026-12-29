# The first-run checklist, the launch line and denied notifications

The contract behind `panel/Sources/BobPanel/FirstRunChecklist.swift`,
`daemon.checklist_facts`, `host/dark_army_menubar/launch_report.py` and
`Notifier.refresh_status`. `CLAUDE.md` carries the two-sentence pointer; this
page is what must hold. Evidence from a real clean-account walk goes in
`docs/2026-09-12-first-run-walkthrough.md`, not here.

## What a newcomer sees

One page of five rows (`FirstRunChecklist.welcomeSteps`): connected to Claude
Code, add a project folder, start an assistant, write the first card, and pair
an iPhone (optional). Completion is still two of them, a folder and a session.
It is drawn above the Dashboard until setup completes, and centred on the
Board **while no folder of the person's own is enrolled**
(`FirstRunChecklist.centred`), at most 520pt; never in the Chief Agent's
column. A failed hook install offers *Open the log*. The two completion steps:

1. **Add a project folder**
2. **Start an assistant**

Exactly one step is labelled *Current step* until both are *Done*; the
rest are *Next*. The words are the accessibility labels
(`Step.accessibleLabel`, "Done: Add a project folder"); colour is never the
only signal. Under the current step is one instruction: step 1 explains that
adding writes a private key file into the folder (and starts git there, with a
first commit, when the folder has none) and offers **Add a folder…** (the
settings window's own `NSOpenPanel`, through
`SettingsActions.enrolChosenFolder`; a cancel is inert, a refusal is drawn
in the daemon's words, a success ticks nothing itself — the next snapshot
listing the folder is the tick). What the success said beyond *done* (no first
commit because git has no name and email, files left out as secrets, a GitHub
refusal) is drawn under the steps (`SettingsActions.enrolNote`), and Settings'
own **Enrol a folder…** shows it in an alert. Step 2 says Claude Code must be
installed and signed in once (`claude` in Terminal), offers **New terminal…**
with the followed folder chosen, and says an assistant started in any terminal
there counts, with no prompt sent. It names no card: "write a card and press
Start" would lead a newcomer to a composer before any session has shown the
folder is watched. Step 5 says the iPhone app is not on the App Store and is
built with Xcode. The board's source (local or remote) is not asked here; it
lives in Settings ▸ Board.

**Show Setup Again** is in the window's **More** menu: it clears the completion
flag and draws the list, whatever is already running.

When both steps are done the heading reads *Setup complete*, the line under
it names the next move — write your first card, refine it in Prep, press Start
in Backlog — and one button, **Write your first card**, opens the card
composer.
Claude Code is required; Codex and Grok are optional. See
[assistant permissions](cli-permission-modes.md).

## The evidence, per root (daemon)

`daemon.checklist_facts(roots, rows, root_enrolled)` is pure and
`BobDaemon._observe_checklist(snapshot)` feeds it on the **snapshot
executor** inside `_push_agents_snapshot`, in its own `try`, storing one
immutable tuple in `_checklist_facts`. `enrollment_snapshot()` **reads** it
and starts no walk — the API path and `detailed_snapshot` cost nothing new.
It is published inside the existing `enrollment` section:

```json
"checklist": {"available": true,
              "roots": [{"root": "/p/a", "session_observed": false,
                         "own_checkout": false}]}
```

- Roots come from the ledger (`enrollment.enrolled_roots()`), sorted; a root
  that left the ledger since the last cycle is filtered at publication.
- A legacy `editor_observed` key from an older daemon is ignored by the panel;
  the daemon no longer publishes it.
- **`session_observed`** is an admitted **main** session — a row
  `_bindable_candidate` admits from the three live buckets (`running`,
  `sleeping`, `waiting`); never `abandoned` or `finished`, never a background
  agent or a stray child a parent claims — whose `cwd` resolves through
  `enrollment.root_enrolled` to this exact root. Registered, idle, parked and
  unprompted all count. An empty or unresolvable cwd counts for nobody.
- **`own_checkout`** is that root being exactly Dark Army's own checkout —
  the folder `enroll_self()` enrols on a source build, found by
  `enrollment.self_root()` (`dev_build.find_repo_root()`, normalised,
  memoised once per process so no snapshot cycle walks or reads the stamp;
  `""` with no source tree, which marks nothing). The checklist never
  follows that root and the folder picker never offers it: a newcomer who
  built from source has not enrolled *their* project yet. An older daemon
  omits the key; the panel reads it as false. A session there does not skip
  a newcomer's setup either.
- No key, digest, session id, pid or session content rides here.
- `_handle_message`'s admission gate is untouched; there is no second filter.
- The 10 s `SNAPSHOT_REFRESH_SECONDS` refresh is the cadence; there is no
  second poller. An absent `checklist` key means an older daemon — the panel
  keeps its existing enrolment UI on that, never draws steps.

## The opening (panel)

`FirstRunChecklist.Opening` is per opening and decided **once**, on the
first authoritative snapshot (`generatedAt > 0` and `enrollment.available`)
after the panel appears; `focus.shown` and `client.visible` going false
reset it. The decision (`FirstRunChecklist.decide`):

| State | Decision |
|---|---|
| no `checklist` on the wire / no enrolment section | `unsupported` — ordinary UI, untouched |
| `first_run_checklist_completed` already true | `alreadyDone` — ordinary UI (a completed install with no roots keeps the plain enrolment prompt; completion is never cleared) |
| any root that is not `own_checkout` has `session_observed` | `skipAndComplete` — nothing drawn, completion recorded: the install is already monitoring |
| otherwise | `show` |

While shown, every snapshot recomputes the steps for **one root**, chosen
among `FirstRunChecklist.candidates(enrollment:)` — the enrolled folders
minus every root marked `own_checkout`, sorted — by `selectRoot` (the
followed root while it stays a candidate, else the first by canonical sort;
a picker listing the candidates appears with two or more, and a pick
recomputes every tick from that root alone). With Dark Army's checkout the
only enrolled folder there is no candidate, so step 1 stays current, and a
session in it does not skip the list. No step from root A may combine with root
B.

When both are settled for the followed root the placement becomes
`completed`: the ticks and *Setup complete* for the rest of this opening,
and `PanelPlacement.saveChecklistCompleted(true)` merge-writes
`first_run_checklist_completed: true` into `panel-position.json` (frames,
board keys and unknown keys preserved; `false` removes the key; anything but
a genuine JSON boolean reads as false). The next opening is ordinary. A
session that arrives *after* the checklist appeared never makes it vanish;
only a session present on the opening's first snapshot skips it.

The completion key grants nothing: un-enrolling stops observation the same
instant whatever it says, and the daemon never reads it.

**Write your first card** (`FirstRunChecklist.firstCardAction`) calls
`PanelView.openFirstCard()`: `deselect()`, then `BoardState.openComposer` —
the path **+ NEW CARD** takes. What it is pre-filled with is
`FirstRunChecklist.firstCardFiling(selectedRoot:boardProjects:)`: the root
the checklist followed, under the board's own name for it, **only** when
`board.projects` offers that root; otherwise the composer opens blank and the
person picks from what the board can file under. Never `filingProject`'s
busiest live project, which on a developer's Mac is the checkout. The
composer is the card window, so it opens from any tab; nothing reaches the
daemon until the card is saved.

## The replay

`tools/first_run_walkthrough.py` replays a newcomer's first launch in a
throwaway home: it installs the login item (launchctl
stubbed), the hook script and the hook groups; starts a headless daemon on
spare ports in its own process; enrols a `git init`ed project through the
loopback API; and fires a
`SessionStart` through the installed hook script under `/usr/bin/python3`.
It checks the facts go false → true, that the
project is not marked `own_checkout`, and that enrolment wrote `.dark-army/`
(key 0600, its own `.gitignore` of `*`, one line in the project's
`.gitignore`) and no legacy key folder. It prints one JSON evidence line and
`VERDICT: PASS` or `FAIL`.

It sets `HOME` and the port variables before importing any Dark Army module
and then refuses to run unless every home-derived path lies inside the
throwaway home — a process that imported them first would write the real
`~/.claude/settings.json`. The CLI refuses the real home, anything above it,
a non-empty folder and ports 19873–19876 before importing anything, and
`walk()` repeats the home check for a programmatic caller; `$HOME` counts as
a real home too where it differs from the account's. A `--hook-socket` that
already exists, or lies under a real home, or outside the throwaway home and
`/tmp`, is refused — the daemon clears a stale socket at that path before
binding. It stubs, by name, launchctl, the pty broker, the background
agents poller, terminal titles, `/compact` and the session-title namer. The
home must be short (`/tmp/da-…`) for the hook socket's path to bind, or
`--hook-socket` names one. `host/tests/test_first_run_walkthrough.py` runs it
as a subprocess — never in-process, for the same reason — at a one-second
cadence. What it cannot see is the native half: the panel drawing the ticks, the status item.

## The launch line

`launch_report.LaunchReport` (`app.LAUNCH_REPORT`, one per process) holds a
status and a bounded safe detail (`MAX_DETAIL_CHARS` 160, never stderr, never
a path) for two fields. Statuses: `pending`, `changed`, `unchanged`,
`skipped`, `failed`, `unknown`; anything else is written as `unknown`.

| Field | Read from | Rules |
|---|---|---|
| `hooks` | `_hooks_current()` before and after `app._install_hooks_at_launch()` — the handler script byte-current **and Claude Code's** groups current; Grok's and Codex's files have no say on the row | `unchanged` when current before and after; `changed` when it became current; `failed` otherwise, with `hooks.claude_settings_problem()` as the detail (the file and the remedy: not UTF-8, byte order mark, comments, not JSON with the line, not an object, read-only folder, `~/.claude` a file, a link to a file that is not there, which is never written through). The launch step never raises. *Reinstall hooks* records the same way and alerts *Hooks not installed* with that reason. |
| `login_item` | `first_run.apply_first_run()` → `FirstRunReport`, then `app._repair_login_item_if_stale` in `__init__` | **Writing never loads** (`launchd.py`): the job is `RunAtLoad` and the app is running, so a bootstrap would start a second copy. An installed app's item is `/usr/bin/open -g -a <bundle>`, with `AssociatedBundleIdentifiers` naming the app so System Settings need not list it as `open` (its own interpreter run with `-m` finds no module and exits 1); a source run's is `-m dark_army_menubar.app` with `host/` as the working folder. A write is `changed`, its detail naming the next login and drawn verbatim (*login item set up, starts at your next login*; *updated* for a repair, which `is_stale()` asks for when the command or folder differs). An app outside `/Applications` and `~/Applications` (a disk image, Downloads, a translocated copy) records nothing and leaves an item already there alone: `failed` with *move Dark Army to Applications first* (the status that draws the detail), and, where there is no item, a `.pending` marker beside the plist makes the next launch from Applications write it. A write that raises is `failed` and the app keeps starting; a plist already there is `unchanged`; a stub returning `None` is `unknown`. `FIRST_RUN_PREFERENCES` holds `channel_enabled: true` alone. |

It rides the context push as `settings["launch"]` and is drawn by
`FirstRunChecklist.launchLine`: *This launch: Claude Code connection in place;
start at login turned on.* A `changed` login item whose
detail names the next login (every write) is drawn in those words instead of
*turned on*.
A pending field reads *checking…*;
a failed one leads the sentence with *This launch had a problem:* and
carries its detail; nothing here ever calls an attempt a success. It sits
under the checklist and, permanently, as an info row under **Settings ▸
Troubleshooting** (`SettingsMenuModel.launchRowId`). A result landing from
the worker calls `_push_panel_context(respawn=False)` through `callAfter` —
a background completion may update the line, never open a panel — and a
result landing before the app exists is held in the report until the first
push.

**A login item the person switched off** (System Settings, General, Login
Items). The repair keeps the label, never runs `launchctl enable` or
`bootstrap`, and only rewrites the plist. Neither `launchd.plist(5)` nor
`launchctl(1)` says how that switch is kept, and `launchctl print-disabled`
lists only `enable`/`disable` overrides, so **check by hand**: switch the item
off, update, launch once, log out and in, and see that it stays off and the
app stays down. The name System Settings shows needs the same Mac.

## Setup rows

What this Mac still lacks (`dark_army_menubar/setup_checks.py`). On the wire:
`settings["setup_rows"]` on the context push, a list beside `launch`, so an
older panel ignores the key and draws nothing wrong. Looked at again on the
menu bar's 30 s limits timer, on a thread of its own (`setup-check`, one at a
time, never the AppKit thread and never in the limit bars' way), so a row goes
away by itself. A change is pushed at once.

Each row is `{"id", "state", "title", "detail", "command"}`, all strings.
`state` is `ok` or `problem`; an `ok` row carries empty words and is drawn as
nothing (or a tick). A panel draws `title`, `detail` and, when non-empty,
`command` (something to copy into Terminal) **verbatim**, tolerates an absent
or empty list (an older app, or the first check not yet back), and ignores an
unknown id or state. Order, when present:

| id | `problem` when | title | command |
|---|---|---|---|
| `apple_tools` | the only `python3` is Apple's stub and `xcode-select -p` fails or names a missing folder (the stub is never run) | *Apple's command line tools are missing* | `xcode-select --install` |
| `claude_code` | `claude` is on neither PATH, the known list nor the login shell's PATH (the words and command differ for a shell other than zsh and bash) | *Claude Code was not found* | empty; for another shell, a link into `~/.local/bin` |
| `app_location` | the bundle is outside `/Applications` and `~/Applications` (a source run never is) | *Move Dark Army to Applications* | empty |
| `daemon_port` | the loopback bind failed; added at push time, and the list may hold this row alone before the first check | *Dark Army's address on this Mac is taken* | empty |

Claude Code arriving after launch, with the board server's switch on and no
install marker, registers the server without a restart.

**The login shell** (`subprocess_env.ShellAsk`) runs the person's whole
profile, so it is rationed: asked no sooner than 5 minutes after a miss, and
after 3 misses only once more each time a person opens Dark Army
(`setup_checks.look_again`), or on a relaunch. Every wait on it is bounded and
the answer is read as soon as its line is in; a file or folder anybody may
write is refused.

**A port somebody else holds.** Every 10 s the daemon connects to it (never a
trial bind), and takes it only after it has stayed free for 180 s
(`API_FREE_SECONDS`), longer than the holder's rebuild and restart, so a
waiting account does not take the port from one that is only restarting. The
first bind at launch is not delayed.

**The panel connects to nothing until the port is known to be its own.** That
is a non-empty `desk_token` on the context push, with an empty or absent
`api_blocked`. Two exceptions: a push with no `desk_token` key at all (a menu
bar from before the token; `client.context.olderApp`) and a panel run by hand
(`client.byHand`). `api_blocked` non-empty is the daemon saying somebody else
holds the port. Losing the right to connect drops the stream and everything
read (the snapshot, the finished column, the card holds, usage, history and
insights). `client.context.apiBlocked` is the string to draw.

The panel draws them in one strip over the page (`FirstHourStrip`,
`FirstHour.swift`), on the Dashboard and the welcome, after setup is finished
too. With `api_blocked` set the window says so in place of every page.

## A Claude that has not reported in

Claude Code's own theme, sign-in and folder-trust screens fire no hook, so a
terminal Dark Army opened would show nothing. `quiet_launch.py` publishes such
a launch after 20 s (`enrollment.quiet`), and the same strip says, on every
page, *Claude has not reported in yet. It may be waiting for you to sign in.*
with **Open terminal**, which opens that very terminal. The line goes when the
session reports or the terminal ends. Dark Army writes nothing into Claude's
own files to get past those screens.

A key git still shows after enrolment (a project tracking its own
`.dark-army/.gitignore`) is named in the clone's `info/exclude`
(`_keep_key_ignored`, at enrolment and each launch). A started Claude that
says nothing is `quiet_launch.py`.

## An agent's first press

The first **start** of the Chief Agent, the Delivery Agent, Support Agents or
the Scout Agent, wherever it is pressed, says what it runs on and may do, with
an **Open** button (`FirstVisitGate`, `panel-position.json` key
`agents_visited`); a spoken hold, or a message written to the closed Chief
Agent, that would start him is refused instead. His own sentence says that the
Scout Agent and the Delivery Agent open with him, and nothing opens before his
**Open**. Opening one that already runs never asks, except the Scout Agent: the
person's first visit to his page turns his daily reading on, so it asks first
although he is there, and **Not now** leaves the reading off. Nor does one this
Mac has opened before: `mission.opened` on the state frame, from
`mission.json`'s `opened` list (never one that opened beside the Chief Agent)
and, for what came before it, the Scout Agent's switch, the Delivery Agent's
record and the Chief Agent's own questions. A Mac whose setup was complete
without the list being shown counts as having opened all four; one shown the
list counts none, even after completing it.

## Denied notifications

`Notifier.refresh_status(on_status)` asks
`getNotificationSettingsWithCompletionHandler:` (block signature declared
by hand like the other two) and maps `authorizationStatus` through
`authorization_status_name`: 0 → `not_determined`, 1 → `denied`, 2/3/4 →
`authorized`, anything else → `error`; a Mac with no bundle identity or
framework answers `unavailable` at once. One query in flight at a time —
duplicate returns coalesce onto it and every waiter hears the answer. A
`denied` read closes `post`'s gate, an `authorized` read opens it, nothing
else touches it; a request-callback error is **not** a denial. It runs after
the startup authorization callback, on every deliberate open of the panel
(`_on_open_panel`, `_open_panel_on`) and on the panel's
`refresh_notification_status` action, which `applicationDidBecomeActive`
sends while the panel is visible. It never raises the authorization dialog.

The answer rides as `settings["notification_status"]`. Only an explicit
`denied` draws *Notifications are off for Dark Army* with **Notification
Settings…**, which sends the existing `open_notification_settings` action
(`x-apple.systempreferences:com.apple.Notifications-Settings.extension?id=<bundle id>`).
`unknown`, `not_determined`, `unavailable` and `error` draw nothing. Allowing
notifications in System Settings and returning to the panel clears the line
on the next context push, with no relaunch.

## The `~/.bob-companion` link

Until 22 Sep 2026 the app was called Bob Companion and kept its state in
`~/.bob-companion`. That folder was renamed in place to `~/.dark-army` on the
first launch of the renamed app, and the code that carried an install across
was retired on 23 Sep 2026.

On a Mac that made the move, `~/.bob-companion` stays behind as a relative
link to `.dark-army`, **for good**. A pty broker that bound its socket through
the old name keeps resolving to the same socket (`docs/pty-broker-contract.md`),
and a downgrade reads and writes the same folder through it. Because a
project's key folder has the same name, every key walk-up — the notify
script, the status-line collector, the channel server and enrolment — skips
`Path.home()`, so a session under the home directory never reads the link as
a key folder and enrols the whole of `$HOME` (`docs/context-host.md`,
*enrollment.py*).

No code path creates, moves or deletes the link; a fresh install never has
one. The bundle identifiers kept their names. The per-project key folder
**does** move: on every launch Dark Army copies each enrolled project's
`<root>/.bob-companion/key` to `<root>/.dark-army/key` (a folder that
ignores itself, so no project's `.gitignore` is edited), and leaves the old
folder where it is for the read window, read behind the new name. The
shunt wrappers and the close-out shim still use
`~/.dark-army` where it exists, else `~/.bob-companion`.

## Tests

`host/tests/test_first_run_checklist.py`,
`host/tests/test_first_run_walkthrough.py` (the replay),
`panel/Tests/BobPanelTests/FirstRunChecklistTests.swift`, the checklist
cases in `SnapshotStreamTests.swift`, `SettingsMenuModelTests.swift` and
`SettingsWindowTests.swift`. What none of them can see — the frozen bundle's
identity, the native permission dialog, the System Settings destination, the
first launch on a clean account — is the walkthrough document's job.
