# Maintenance runs

Scheduled maintenance is a clock for **card-less chores**: every night a
switched-on chore opens one read-only session in Dark Army's own checkout,
the session writes a report in the scout shape, and it may file **one Prep
card a day**. It never starts work, never moves a card past Prep and never
merges or pushes. This is the long-form contract; `CLAUDE.md`,
`docs/context-host.md`, `docs/context-board.md` and `docs/kill-switch.md`
point here. Code: `maintenance.py` (pure), `daemon_maintenance.py` (the
verbs), the `maintenance` section in `api_server.py`.

## The standing gesture, and its seven bounds

`CLAUDE.md`: *only a deliberate human gesture puts work in front of the
launcher.* **A schedule the person switched on is a standing gesture for its
chores**, as a goal card's START is for the cards its pilot files
(`docs/context-board.md`, *Goals and autopilot*). It is bounded seven ways,
and every bound is decided by Dark Army, never by the run:

1. The master switch `maintenance_enabled` is **off by default**, not in
   `first_run.FIRST_RUN_PREFERENCES`, and each chore has its own switch
   (`maintenance_docs`, `maintenance_sweep`, on under the master).
2. `board_dispatch_enabled` must be on: the desk switch gates everything and
   the phone cannot turn it on.
3. A run starts only inside the **night window**: `maintenance_hour` to
   `+ WINDOW_HOURS` (4), local time, default 03:00. There is no catch-up later
   in the day. A window opening at 23 spans midnight and belongs to the day it
   opened (`window_day`).
4. Each chore runs **at most once per window day**. The day is written to the
   ledger **before** the spawn, so neither a restart nor the kill switch can
   fire it twice. A crash between the write and the spawn costs that night's
   run and never causes a second one.
5. The five-hour window must be under `goals.BUDGET_SHARES["light"]` (25%).
   `goals.budget_hold` decides: a reset instant already past reads as 0%, and
   an unknown reading holds, with words. The scheduler remembers the last
   reading (`_maintenance_reading`) because at 03:00 there may be no live
   Claude row; a daemon restarted overnight with nothing running waits until
   one exists. This fails closed on purpose.
6. A chore does not start while its previous run's terminal is still open
   (the person closes it). One open terminal per chore, at most.
7. The run files **at most one card per chore per day, in Prep only, never
   with a plan and never a goal**. Enforced in `_handle_board_card_request`
   (`_maintenance_card_rung`), before the plan route, not in the prompt. The same
   stamp is refused on `attach_plan_by_session`, which would otherwise move
   the Prep card to Backlog, and `dark_army_attach_plan` and every other
   channel verb but `add_card` are denied in the run's argv.

**What it does not change.** *The daemon acts on a session in exactly seven
places* (`docs/session-state-contract.md`) is untouched: the scheduler starts
a session, types into none, closes none and answers no prompt. A run that
meets a permission prompt waits in Needs you; autopilot's rule holds, Dark
Army never answers it.

## Why the daemon is the clock

It already holds the five-hour reading, `board_dispatch`, `_dispatch_lock`,
`_launch_inflight` and the pty broker; a launchd or CLI-scheduled run would
bypass all five and appear as a session Dark Army did not stamp. The kill
switch takes the daemon down, so the clock dies with everything else and needs
no stop path of its own.

## The ledger

`paths.MAINTENANCE_PATH` (`maintenance.json`, 0600, in `paths._PRIVATE_FILES`:
it holds pty handles). `{"version": 1, "runs": [{id, chore, day, started_at,
handle, state, line}], "cards": {chore: day}}`, the newest `MAX_RUNS` (30)
runs. Forward-compatible: unknown keys kept, missing keys defaulted, a corrupt
file reads as no runs (which could allow one extra run that night, bounded by
the window, the share and the open-terminal rung). Written on the executor.

A transient start refusal (`dispatch.is_transient`) removes the day mark so
the next tick retries inside the window; a lasting one keeps it and stores the
refusal's words as the run's `line`.

## The guard and the lock

`start_maintenance` runs under `_dispatch_lock`, **re-runs `due` at the moment
of the start**, and then follows `open_mission`'s sequence: own checkout
(`_find_own_checkout`), enrolled, `dispatch.adhoc_guard` (with
`_maintenance_attempt` for `DISPATCH_COOLDOWN`), `dispatch.resolve_executable`,
`dispatch.mission_argv` with `card_prepare.agents_json`, then
`dispatch.spawn_local` stamped `origin.stamp("maintenance", run_id, chore_id)`.
The launch is recorded in `_adhoc_launches`, which `_launch_inflight` already
sweeps, so the one-per-project bound holds against `dispatch.guard` in both
directions and no new leak-able map exists. A chore holds **no parallel
slot** (`board_queue.claims` counts cards); it is read-only, so sharing a tree
with a card run is harmless. At most one chore starts per tick.

## The scheduler

`_maintenance_scheduler` wakes every `TICK_SECONDS` (60) and reads the wall
clock fresh, so a Mac asleep overnight only shortens the window. Per tick, on
the loop, it does dict reads only. It is created in `run()` beside
`_scratch_task`, never by a bare `BobDaemon()`, and does nothing while the
master switch is off. A raise is logged and the next tick still comes.
`_maintenance_notify` calls `_notify_board` only when `maintenance.drift_key`
changes, so the section is news when a line changes and never on the clock;
the menu-bar setters ask for it over the loop (`call_soon_threadsafe`).

## The two chores

Both are `maintenance.CHORES`, with their own brief, constant opening prompt
and `--allowed-tools` narrowing: the checkout's `Read(//<root>/**)`, `Grep`,
`Glob`, the exact commands the brief runs, `Edit(//<root>/scout/**)` and the
one card verb. **Never a bare `Read`, `Bash(*)` or a write outside `scout/`.**

- **`docs`** (Docs check): `tools/ship_efficiency.py inventory --check`,
  `tests/test_docs_current.py` and `tests/test_claude_md_size.py`, and the
  paths and symbols the root and subject documents cite, against the tree.
- **`sweep`** (Leftover folders): `git worktree list --porcelain`, the
  `.worktrees/` folders and their sizes (`du -sk .worktrees/*`) and
  `git branch --merged`. It deletes nothing: DELETE stays the person's press
  (`docs/card-worktrees.md`), and scratch stays with the automatic sweeper
  (`scratch_sweep.py`).

Each writes `scout/<YYYY-MM-DD>-maintenance-<id>/report.md` in the scout
shape (`- **Card:** none — scheduled maintenance`), checked by
`.claude/skills/scout/scout_check.py`; `scout_index` lists it in the Mac's
Reports tab and the phone's Scouting tile with no new reader. The run ends
with `## Work done` and no `bob-tldr`, so it lands in Idle, not Needs you, and
its terminal stays open until the person closes it (rung 6).

**The rule spellings were measured** on CLI 2.1.332 with `claude -p` (12 Dec
2026), an unlisted command asked beside each, and **under the project's real
`.claude/settings.json` allow list** (loaded with `--settings`, because `-p`
ignores a project's allow entries for an untrusted folder):

- `--allowed-tools` only **adds** to that allow list, which pre-approves
  `git add:*`, `git commit:*`, `.venv/bin/pytest:*`,
  `cd host && .venv/bin/pytest:*`, the `suite_lock.py` wrappers and, wholesale,
  every `mcp__dark-army` / `mcp__bob` verb. Measured with only the run's own
  allows: `git add -A`, `git commit`, `cd host && .venv/bin/pytest
  ../scout/x/test_x.py` (a test file the run itself wrote under `scout/`) all
  ran unprompted. A maintenance run is therefore **not** read-only unless it
  also carries `--disallowed-tools`.
- A **deny outranks an allow**: with the same allows plus the deny list
  (`maintenance.disallowed_tools`), `git add`, `git commit`, both wildcard
  pytest spellings and `suite_lock.py` were all denied, and an exact allow of
  `cd host && .venv/bin/pytest …` was denied too. So the docs chore runs
  `host/.venv/bin/pytest -q -p no:cacheprovider -c host/pytest.ini --rootdir
  host host/tests/test_docs_current.py host/tests/test_claude_md_size.py` from
  the root: it starts with `host/`, matches neither project wildcard, is
  allowed as the exact string, and ran; the same binary on `scout/x/test_x.py`
  was denied.
- **Nothing from the project's Bash allow list is kept.** `ship_efficiency.py
  inventory:*` takes `--output <path>` (JSON written anywhere) and argparse
  accepts any unique abbreviation: `--o`, `--outp`, `--o=path` all write (a
  reviewer wrote a file with `--outp`), and `--root` / `--baseline` read any
  path. A deny on the long spelling cannot close that, so the wildcard is
  denied with the rest and the run allows only the exact string
  `python3 ./tools/ship_efficiency.py inventory --root . --check`. The leading
  `./` is what makes the project rule miss it. Measured under the project
  allow list with every project Bash rule denied: that exact string ran;
  `--outp scout/x/o1.json`, `--o=scout/x/o2.json`, `--root /tmp`,
  `--baseline /etc/hosts` and the same command without the `./` were all
  denied, and no file was written. `scout_check.py` is spelled the same way
  (`python3 ./.claude/skills/scout/scout_check.py <path>` ran; the spelling
  without `./` was denied). It takes any path, so the allow ends in `*`, which
  is harmless: it opens its argument read-only (`O_RDONLY | O_NOFOLLOW`),
  writes nothing and executes nothing.
- **A trailing `*` does not cover a shell redirect or a chained command.**
  Measured (12 Dec 2026, same method): with `Bash(python3
  ./.claude/skills/scout/scout_check.py *)` and `Bash(du -sk .worktrees/*)`
  allowed, `… scout/x/report.md > probe1.txt`, `du -sk .worktrees/a > probe2.txt`,
  both `>>` forms, `…; touch probe5.txt`, `… && touch probe6.txt` and `… | tee
  probe7.txt` were all denied and no probe file was written; the bare
  `scout_check.py scout/x/report.md` and `du -sk .worktrees/a` ran. No extra
  deny rule was needed. `test_maintenance.py` checks that every command a brief
  names is allowed and matched by no deny rule.
- The deny list is built at spawn: the static doors, every project
  `Bash(...)` allow rule, and every channel verb but
  `add_card` under both registrations. Measured with a stand-in MCP server
  named `dark-army`: with `mcp__dark-army` allowed wholesale and
  `--disallowed-tools mcp__dark-army__dark_army_attach_plan`, that tool is
  **removed from the session** while `add_card` still ran. `--setting-sources
  user` is not used: it would drop the project's key-protecting deny rules.
  The test in `test_maintenance.py` checks the deny list against the real
  project allow list, so a new project rule that could run code fails it.
- `Edit(//<root>/scout/**)` allows the write tool inside `scout/` and denies
  it outside (`Write(...)` alone allowed neither).

A rule that stops matching turns every night into a stuck prompt, so
re-measure after a CLI major version.

## The card rung

A card request from a session whose stored origin parses as `maintenance` is
refused when it carries a `plan` or `kind=goal`
(`MAINTENANCE_PREP_ONLY_REFUSAL`), when its chore is not one Dark Army knows,
and when `maintenance.card_allowed` says the chore already filed today
(`MAINTENANCE_CARD_CAP_REFUSAL`). The day's card is **reserved synchronously**
just before `create_card` (no await between check and mark, so two concurrent
requests cannot both pass) and given back when the create fails. A **forged
stamp only restricts the forger** (`origin.py`): nothing here grants anything
to a stamp. Any other session is untouched.

## The wire

- Section `maintenance` (in `_OMITTABLE_SECTIONS`, composed by
  `maintenance.snapshot`): `{available, enabled, hour, window_hours, chores:
  [{id, title, enabled, line}]}`. `line` is prose with absolute clock times
  only (no "in 3 hours", no "ago"); **no handle, path or run id** rides it.
  Both clients draw `line` verbatim.
- The Maintenance group in Settings shows Dark Army's own checkout's
  hard-rules line above the switch, with *See the rules*
  (`docs/goal-readiness.md`); it warns and never gates the chores.
- Markers in `_pipeline_writable()`: `maintenance_supported`,
  `maintenance_writable`; an older Mac sends neither, which decodes false and
  hides the phone's tile.
- Actions `set_maintenance` (`enabled`: `on` or `off`) and
  `set_maintenance_chore` (`chore`, `enabled`), on `LAN_ACTIONS` **and**
  `REMOTE_ACTIONS`, handed through `request_preference` to the menu-bar app
  (`PHONE_PREFERENCES`, `PREFERENCE_REQUESTS`). **The start hour stays at the
  desk**: `set_maintenance_hour` is a `PANEL_ACTIONS` verb only.
- Panel: `MaintenanceModels.swift`, the Board page's Maintenance group
  (`SettingsMenuModel.maintenanceRows`). Phone: `MaintenanceView.swift`, the
  Menu's Maintenance tile, a press held as `settlingPreferences` until a
  snapshot reports it.

## What is not here

The dependency audit and the retrospective scout chores (they plug into
`CHORES`), chores in other projects (the agent pack would carry the brief),
chores that edit, a run closing its own terminal (`close-out.sh --close` means
the person asked in words), and anything that deletes. The v1 chores run in
Dark Army's own checkout only. The docs chore's failure count is not a
standing loop's number yet: its report holds prose, not a count
(`docs/standing-loops.md`).

## Not seen by the suite

The real assistant in a real hosted terminal against the installed CLI's
permission rules, and a paired phone over the real door. The manual checks in
the plan cover both: a real scheduled run appears as an ordinary session and
leaves a report; the phone's switch reaches the Mac.
