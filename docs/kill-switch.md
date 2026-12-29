# The kill switch

One press, and nothing of Dark Army's is left running on this Mac.

Quit is the polite verb. It stops the daemon cleanly and *deliberately leaves
the hosted terminals up*, so a relaunch reconnects to them instead of SIGHUPing
them. This is the other verb, for the moment when that is exactly the wrong
answer: the app is not answering, something is wedged, or you simply want it
all off. The daemon is **not** shut down cleanly — a clean stop is what you
press when the app is still listening. The stores are SQLite in WAL mode and
survive the process ending under them.

## A terminate signal is Quit

A SIGTERM to the app (`host/dark_army_menubar/signal_quit.py`) is read by the
`sigterm-watch` thread and crosses by `callAfter` to the same `_on_quit` the
Quit button uses. A second SIGTERM is absorbed. If the process is still alive
13 seconds after the first, it ends itself with status 1. The limits fit
together: a clean Quit takes at most 2 + 2 + 8 s, under the 13 s deadline,
which is under the 14 s a new copy waits for the old one
(`TAKEOVER_WAIT_SECONDS`). SIGKILL is unchanged, and so is the kill switch's
SIGTERM then SIGKILL. SIGINT stays rumps' `NSApp().terminate_`. A headless
daemon keeps its own handlers (`_stop_on_signals`).

The module is `host/dark_army_menubar/kill_switch.py`. Its identification
half is pure and table-testable — no psutil, no signals, no clock. `snapshot()`
and `terminate()` are the only two functions that touch the machine. Pinned by
`host/tests/test_kill_switch.py`.

## What it may signal is a proof, never a guess

`owns(argv, ...)` names a process only because that process's **own argv** says
it is running Dark Army's code. Four rules, and every one of them is an exact
element or an exact path — never a substring, because `grep`, an editor and
this project's own tests all mention these names:

| Rule | Matches |
|---|---|
| `app bundle` | `argv[0]` inside the `.app` this code is executing from |
| `module <name>` | `-m` and one of `OWN_PACKAGES` as **two adjacent exact elements** (`ptyhost.stray_broker_pids`' rule) |
| a helper's name | an argv element that is exactly `<state dir>/<one of STATE_HELPERS>` |
| `panel` | `argv[0]` equal to a path the app named outright |

**`dev_build.is_frozen()` gates the bundle root, and that gate is
load-bearing.** Outside a bundle `dev_build.bundle_path()` falls back to
`NSBundle.mainBundle()`, which for a plain interpreter answers the *Python
framework's* own `Python.app` — a real bundle, just not ours. Believed, that
puts every process running under that interpreter on the list, which on a
development machine is most of them. Both functions read the same `__file__`,
so the gate is exact.

The fourth rule exists because a checkout has no bundle and the panel binary
sits outside one; `PanelProcess.executable_path` is the immutable choice the
app made at startup, so it can be named rather than guessed at.

Containment is component-aware: `/Applications/Dark Army.app` does not
admit `/Applications/Dark Armyista.app`. A session whose *prompt* quotes
`~/.dark-army` is saying a word, not running our code, and is never
signalled for it. `STATE_HELPERS` names each helper once, by its
`dark-army-*` name.

## Then the tree below each

`plan()` sweeps the descendants of every named process. That is how an agent
inside one of Dark Army's **own hosted terminals** is reached: those are
started with `start_new_session=True`, so killing the broker alone would orphan
them, and being the broker's child is the same kind of proof. The list is
ordered **children before parents**, by depth computed from the ppid chain
(a target may itself be another target's child — the broker under the app —
and would otherwise sort as a root).

The Delivery Agent's and the Scout Agent's tabs end with the rest. The next
start of Dark Army opens neither; the next start of the Chief Agent opens both
(`docs/delivery-lead.md`, *Opened with the Chief Agent*).

A maintenance run (`docs/maintenance-runs.md`) is a hosted terminal like any
other and goes with the rest; the daemon's day ledger keeps it from re-firing
that day.

A hosted terminal from a newer keeper hangs under a **carrier** of its own
(`terminal_carrier`, `docs/pty-broker-contract.md`, *Each terminal is its own
app group*) rather than under the broker. A carrier's parent is launchd; its
own argv names it (`-m dark_army_daemon.terminal_carrier`), and its agent is
swept as its child, child first.

The keeper has such a helper of its own (*The keeper has its own group too*,
there), named by the same rule, with the keeper swept as its child. Before the
plan is made, `_kill_now` stands the terminal host down (`PtyHost.stand_down`),
so the dropped link starts no fresh keeper during the press; a refused,
over-wide plan stands it back up.

Above `MAX_VICTIMS` (240) the plan **signals nothing at all** and says so. An
over-wide sweep is the one failure this button must never have. It was 200
until carriers added one process per terminal (34 terminals have been seen in
one day).

## What it never touches

A `claude`, `codex` or `grok` session running in another app's terminal — a
**VS Code terminal** or a Terminal.app tab the person opened by hand. The
process is that app's child and the person's work. It loses Dark Army — its channel server is ours and does go
— and carries on.

## Signalling

`terminate()` sends SIGTERM to every victim, waits `GRACE_SECONDS`, then
SIGKILLs whichever pid is **still the same process**: start time is the
identity, because the machine may recycle a number inside the grace window.
One pid at a time, and **never a process group**, whose membership this module
has not proved.

The press is noted before anything is signalled: when the pty broker is among
the victims, `_kill_now` writes the stop's `kill_switch` entry
(`docs/pty-broker-contract.md`, *When it stops*), so it is never read as
something that happened to the person.

## The three surfaces, each confirmed

- **Settings ▸ This Mac ▸ Stop everything…** (`SettingsMenuModel.killRowId`,
  first in the inventory, drawn as red words). The press asks *Stop everything
  now?* with **Stop everything** and **Keep running**. *Stop Everything…* in
  the app menu and in More opens the same page with that question showing,
  and never fires by itself. The confirmed press sends `kill_all` on the panel's stdout channel — the
  menu-bar app owns every process here, this one included. Nothing is sent
  back: the surface a reply would land on is one of the things being stopped.
- **The strip's menu**, last and in red words after a line
  (`docs/panel-window-contract.md`, *The strip's menu*). The first press
  retitles the row, the second within `KILL_SWITCH_ARM_SECONDS` sends the same
  `kill_all`. A second press within a second is the same double-click and does
  nothing. Here and in Settings every held press in the window is dropped
  unsent (`AskPresses.dropEverythingHeld`).
- **The last of the native rows** a click opens while the window cannot
  (`_menu_reason`), after a line. A menu item has no second surface to
  arm on, so the first click retitles the row and the second one goes;
  `KILL_SWITCH_ARM_SECONDS` later it disarms itself, because an armed row left
  armed for ever is a trap. rumps keys an item by the title it was *built*
  with, so the retitle does not move the key.

## Where it is not

No board verb, no channel tool, no loopback verb, and not on `LAN_ACTIONS` or
`REMOTE_ACTIONS`. **The phone may not press it**, and neither may an agent.
