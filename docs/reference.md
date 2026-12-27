# Dark Army reference

The front page ([README.md](../README.md)) is the story and the quick start.
This page holds the rest: what Dark Army needs, what it installs, how the parts
fit together, every surface and every setting. What it opens on your machine
and your network is [SECURITY.md](../SECURITY.md).

## Requirements

| | |
|---|---|
| **macOS 14 or later** | The menu bar is `rumps`/PyObjC, the window is SwiftUI, the chime is `afplay`, packaging is `py2app`. There is no Linux or Windows build. |
| **Apple silicon** | Built and tested on arm64. An Intel Mac should build from source; untested. |
| **[Claude Code](https://claude.com/claude-code)** | Required. Codex and Grok are optional CLIs; Dark Army checks all three before Start. See [assistant permissions](cli-permission-modes.md). |
| **Python 3.11+** | For building only. The system `python3` (3.9) cannot install `pyobjc-core`; the installed app carries its own frozen interpreter. |
| **Xcode** | Builds the window (`panel/`) and, if you want it, the phone app (`ios/`). |

## What every launch installs

Launching the app is the whole setup. On every launch it installs or refreshes:

- **The Claude Code hooks**: `~/.dark-army/dark-army-notify` and its entries in
  `~/.claude/settings.json`. This is what feeds Dark Army.
- **The statusline collector**, where cost and context figures come from. A
  `statusLine` command you already had keeps running: Dark Army chains to it
  and prints its output unchanged.
- Hook files for Grok (`~/.grok/hooks/dark-army.json`) and Codex
  (`~/.codex/hooks.json`), written
  whether or not those assistants are installed yet: the files are inert until they are, and covered from their
  first session.

A machine with no `~/.dark-army/preferences.json` is a fresh install, and the
one thing switched on is launch at login. An upgrade never re-ticks a box you
cleared. The first-run checklist and the launch line under it are described in
[docs/first-run-checklist.md](first-run-checklist.md).

## Building from source

Check `python3 --version` first: it must say 3.11 or newer (a stock Mac's is
3.9; `brew install python` fixes that).

```bash
cd host && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
./build.sh --allow-untagged --install     # build, bundle, install to /Applications
```

`build.sh` builds `panel/` with `swift build -c release`, runs `py2app`, assembles the bundle and ad-hoc signs it. Its version
comes from the `vX.Y.Z` tag on HEAD. The flags, in any order:

| Flag | Effect |
|---|---|
| `--install` | Replace `/Applications/Dark Army.app` and stamp the checkout's path into the bundle, which is what enables *Rebuild* under **Advanced**. Without it the app lands in `host/dist/`. |
| `--allow-untagged` | Build an untagged or dirty checkout. It bypasses the version check only; the panel freshness check stays strict. |
| `--check-only` | Run the checks and stop before `py2app`. |
| `--dev` | Warn and carry on without Swift. Never for a release. |

The build is strict: it refuses a panel that did not compile in this run or is
older than its sources. It also scans the code for security mistakes first:
"NOT SCANNED" means the scanner did not run (a release refuses then), and
`host/.venv/bin/python tools/semgrep_gate.py install` installs it
(`docs/security-scan.md`).

Running without installing:

```bash
cd panel && swift build -c release
cd ../host && .venv/bin/python -m dark_army_menubar
```

Tests, each suite whole, once, on finished code:

```bash
cd host && python3 ../tools/suite_lock.py -- .venv/bin/pytest -q -n 8 -p no:cacheprovider
cd panel && python3 ../tools/suite_lock.py -- sh -c 'swift build --build-tests && python3 ../tools/panel_tests.py'
```

## How it works

```
Claude Code hooks ─→ ~/.dark-army/dark-army-notify ─→ unix socket ~/.dark-army/hook.sock
                                                              │
                                                              ▼
                                                      dark_army_daemon
                                                     (inside the app)
                                                              │
                                     HTTP + SSE 127.0.0.1:19874 ─┬──────────────┐
                                                                 ▼              ▼
                                                        menu-bar strip       BobPanel
                                                        (Python/AppKit)      (SwiftUI)
                                     sealed phone door 0.0.0.0:19875 (only while Phone access is on)
```

A hook fires on every session start, tool call, prompt and stop. The handler is
a standalone script that runs under any `python3`, and forwards the event over
loopback. The daemon keeps per-session state, reads each transcript for models,
tokens, cost and branch, reconciles that with `claude agents --json`, Grok's
and Codex's own session records, and serves the result on the local API. The
strip, the window and the phone all read that one picture.

Dark Army makes two outbound requests of its own, both for usage figures: Grok's
billing endpoint (only if you use Grok) and Anthropic's `api/oauth/usage` for the
per-model weekly window. [SECURITY.md](../SECURITY.md) says exactly what each
sends.

## Components

| | |
|---|---|
| `host/dark_army_daemon/` | The daemon: hook intake, session state, transcript stats, history, the board store, the local API |
| `host/dark_army_menubar/` | The menu-bar app, the animated strip, hook installation |
| `panel/` | `BobPanel`, the window |
| `ios/` | `BobPhone`, the iPhone app and its widget ([ios/README.md](../ios/README.md)) |
| `relay/` | The sealed mailbox you deploy for the phone away from home ([relay/README.md](../relay/README.md)) |
| `relay-ws/` | The optional live line beside the mailbox ([relay-ws/README.md](../relay-ws/README.md)) |
| `assets/` | The cast art, portraits and brand mark, all generated by `tools/` |
| `tools/` | The asset pipelines and `tools/demo_shots.py`, which draws the front page's pictures |

## The menu-bar strip

A click shows or hides the window. A right-click opens a small menu under the
strip: what needs you, answered there with five seconds to undo, who is
working, your limits, and Settings, Quit and Stop everything. The strip shows a face
and a count for the agents working (their helpers counted in), a red count
for the agents waiting on you, then your tightest limit of Claude, Codex and
Grok: a ring with its number, green, amber from 75 and red from 90, and a dot
where the clock stands in that limit's window. Hover the strip to read every
limit in words. A second Claude account adds a ring and a number of its own,
and the hover names each account's email.
Resting sessions are not drawn; when nothing is working and nobody needs you,
one resting face holds the place. The cards still to do are on the board, not
the strip. When the menu bar is crowded the strip measures itself and drops
the second account's ring, then the first one, then the working number. The
contract is [docs/menubar-strip-contract.md](menubar-strip-contract.md).

When the window cannot open, either button says why in two lines, with the
log, Restart, Quit and the kill switch under them.

**The Dock icon** shows how many things need you. A click brings the window
forward and never hides it; a right-click lists what waits, and each line opens
that item. **Pause for an hour**, in Settings → General → Notifications and in
the strip's menu, holds this Mac's agent notifications and their sound; what
waits is still counted, and security messages still come. A restart ends it.

## The window

The window's top bar switches between **dashboard**, **board** and
**terminals**, with **reports** and **history** beside them, and shows the
fleet counts. Below it: the project rail on the left (pick one project or
all), the wide pane, and a rail on the right.

**The dashboard** covers the whole window: what needs a decision now, the
live fleet with each run's estimated progress, Lead Agents' terminals,
usage limits per account, the Mac's load and spend, and a pipeline from Prep
to Live. Its lists follow the project rail; any press on it leaves a ‹ on the
top bar that returns to it.

The right-hand rail opens with the fleet counts and usage bars, then three
tabs:

| Tab | What it shows |
|---|---|
| **Inbox** | Everything waiting on a person, grouped by project: *answer* (a question or a permission prompt), *look* (a card asking for a hand-check, or one whose assistant has gone), *stopped* (an agent waiting on somebody). Pressing an entry opens its agent or its card. **Dismiss** hides an entry until its subject changes. |
| **Agents** | One tab per project, then a process table: face, name, state, age, what it is doing, context. Selecting a row opens its detail in the wide pane. |
| **Map** | The chosen project's live agents as portraits on a ring of stations, Lead Agents' included. |

**Comm** (Lead Agents, a standing lead session) lives under
**terminals**; **history** is the ledger of finished sessions and what they
cost; **reports** lists every scout report.

An agent's detail opens on **Summary**: an amber Needs you band holding its
asks, its progress (the estimate as a ring and bar, a Now line, the card's
journey), its last words or its `## Work done` report, and one row of
figures. **Card** holds the card's brief and every fact. The bars that act on
it:

- **Reply**: a text box, or one button per answer the agent named.
- **Allow / Deny** a permission prompt, relayed to the live session.
- **Answer a question**: its options as buttons.
- **Close terminal**: closes that session's terminal tab and finishes its card.
- **Low priority**: for a Claude session stopped on a usage limit, types
  `/low-priority` so it can carry on.
- **Switch to local model**: for the same stopped session, when the local model
  is running, replaces it with one on the local model that carries the same card on.
- **Jump** (↗) to the session's terminal, and ⌗ to reveal its card.
- **Stop** a live session, or **Retire** a stuck background agent.

Stop, Retire and Close terminal are armed by the first press and confirmed by
the second; none has an undo. Escape backs out a level. A session on a terminal
Dark Army hosts gets a second tab, **Terminal**, with the live screen.

The window is an ordinary macOS window: titled, resizable, in Cmd-Tab and
Lead Agents. Its size and position are remembered per screen.

## The board

Four stacked rows, each with a caption, their cards laid out as tiles:

| Row | What it holds |
|---|---|
| **Prep** | Written down, not yet planned. Every new card lands here, typed by you or filed by an agent. |
| **Backlog** | Planned, waiting to be started. A card gets here by having a plan attached. |
| **In progress** | Somebody is working on it, usually an agent Dark Army started. |
| **Done** | Finished, by your drag, the agent closing it, or your press on Close terminal. Folded by default. |

Under Done, **Deploy** lists per project what is merged but not yet pushed
(see [docs/deploy.md](deploy.md)), and **Live** lists the cards whose merge
reached the remote, for seven days or until *Clear all*.

In Prep and Backlog, related cards sit under a named, foldable **epic**;
cards with none gather under *No epic*. A small helper model proposes the
groups and their order from titles and summaries only, a few minutes after
new cards stop arriving, every 12 hours and on *Regroup now*; a card you
placed by hand is never moved. **START EPIC** (twice) builds an epic's
planned cards in one session, in order ([docs/epics.md](epics.md)).

**+ NEW CARD** opens the composer; **Prepare** writes the title, summary and
instructions from one sentence, or press *fill in myself*. A half-typed card
is kept under **DRAFTS (n)**. **Refine** on a Prep card opens a planning
session that attaches a plan and moves the card to Backlog; a tick beside it
starts the card by itself once the plan lands. **START** (armed, then
confirmed) or a drag into In progress opens an agent in the project with the
card's plan; a card with no plan asks *Start unplanned?* first. **HERE** starts
it on a terminal Dark Army hosts. **Done** on a running card moves it to Done.

Opening a card shows one row: its name, three tabs and the one next step.
**Summary** says where it stands, **Work** what the run did, changed and cost,
**Plan** the plan in full. The button beside them opens **Messages**; the ⋯
list holds **Edit** and everything else, and Remove asks once. Most presses
wait five seconds with **Undo**. A running card carries
a progress ring estimated from similar finished cards.

**Review & merge** on a Done card has a reviewer fill in a rubric (what the
change is for, whether it can be undone, what to clean up, a recap and the
risk), keeps it on the card and writes it into the merge commit. A change
that cannot be undone never merges by itself: it waits for your Merge press.
Merging counts as reviewing. Clearing Done checks the exact set it showed you; if a
card arrives or leaves while you decide, nothing is cleared.

## Projects Dark Army may watch

Dark Army sees only projects you have **enrolled**. Enrolling writes a small
key file into the project (`.dark-army/key`, with a `.gitignore` line) and
records its fingerprint; every hook event carries the key, and anything from a
folder Dark Army does not recognise is turned away: no row, no count. An agent
in a repository you were only passing through cannot use the board to reach
your other projects. Enrol and un-enrol under Settings → **Projects**.

## How many agents at once

A project runs one agent at a time by default. Raise it to 2, 3, 4, 6
or 8 for every project (Settings → **Board** → *Agents per project*) or for one
project (the In progress heading, while the board shows that project alone).
Above one, two agents may edit the same file. The fifth and later places fill
only while the Mac and your usage limits have room, so 8 means "up to 8". A card started with no free place
**queues**, in the order you pressed, says in words what it is waiting for, and
starts by itself when a place frees if *Start queued cards automatically* is on.

## Notifications

A banner fires when a session starts waiting on you, or a usage window goes
critical: at most once per agent per cooldown. Clicking the banner opens the window on that agent. macOS shows banner buttons when the pointer is over
the notification, sometimes behind **Options**, and may hide them in the
Banners style; *Open System Settings…* under **Notifications** switches it to
Alerts.

You can answer from a notification:

- **A question** with one choice to make, from an agent whose terminal Dark
  Army can type into: **Answer…**, then type a number, or a sentence for
  Claude or for named choices, and **Send**.
- **A permission to run a shell command**: **Allow** or **Deny**, only when
  the whole command fits in the notification as it will run (plain
  characters, one line, no run of four or more spaces). Any other command, and every other tool, has
  **Open** alone.
- You have five seconds to take an answer back, with **Undo** on the
  notification that follows. Quitting or restarting Dark Army in those seconds
  sends it first; **Stop everything** sends nothing.
- If an answer does not reach the agent, a notification says **Your answer did
  not arrive** and why. Nothing is sent again by itself.

No button ends a card, and closing a notification only closes it. **Open** and
**Mute this agent** are on every agent's notification.

## The channel and the board tools

Replying to a session and relaying its permission prompts need a way into the
running agent: Dark Army's channel, a small MCP server the daemon reaches over a
loopback port. It is off by default and works only for a session *started*
with it:

```bash
claude --dangerously-load-development-channels server:dark-army
```

Switching it on under **Sessions** installs the server and shows that command.
Sessions started without it still appear; they cannot take a typed reply.

The same server gives agents eight tools, each scoped so a forged message gains
nothing a person would not have to approve: file a card (always into Prep),
attach a plan, attach a scout's report, close its own card, flag a hand-check
on its own card, answer a question on its own card, and read and write the
project's knowledge notes. None takes a card id or a project. Claude gets all
eight, Codex gets four (file a card, attach a plan or a report, close its own
card) and Grok none. The full contract is
[docs/channel-tools.md](channel-tools.md).

## Claude, Codex and Grok

Claude Code sessions have every power on this page. **Codex** sessions are
watched with their context and, where the reading is measured, their cost; a
row can be jumped to where Dark Army can prove which terminal it is in,
stopped only when it is an exactly resumed session, closed once a stopped
native session is proven, and replied to (opt-in) only while stopped. A Codex
session cannot be typed into, and its questions are answered in its own
terminal. A trusted Codex permission hook shows command asks under Needs you;
the [permission modes guide](cli-permission-modes.md) says when they can be
answered from Dark Army. It gets five board tools.
**Grok** sessions are watched and named like Claude's and get no board tools.
Any of the three can be the assistant a card starts. Codex's rules in full are
[docs/codex-contract.md](codex-contract.md).

## Settings

Every setting is in the settings window (⌘, or the button at the top of the
window): a sidebar of nine sections, each a page of cards where every row
shows its explanation under its name, and a search box at the top right
(⌘F) that looks across every section — each result carries a trail such as
*Board ▸ Starting*, and pressing it opens that section on the row. ⌘1 to ⌘9
switch sections.

| Section | What is in it |
|---|---|
| **General** | The look and window size, **Notifications** (Sound, Banners, *Open System Settings…*), **Chats and terminals**, **Voice** (talking and dictation), **Privacy** (usage analytics). |
| **Board** | Starting (*Dark Army may start sessions*, off makes Start absent everywhere, with *Agents per project*, *Start queued cards automatically* and *Dark Army's own terminal* dimmed while it is off), what happens while agents work (*Session channel*, *Compact full sessions*), finishing, how the board looks and where it is kept. |
| **Accounts** | The Claude accounts sessions sign in as: *Automatic* starts on Main, or on the first other account under 90% of its five-hour window; see [docs/launch-accounts.md](launch-accounts.md). |
| **Models** | A table of which model each assistant runs on for Start, Refine and the helpers, machine-wide (each project has its own under **Projects**), the local models and the **Model router** (off until you turn it on; see [docs/local-model.md](local-model.md), *The model router*). |
| **Projects** | Enrolled folders as a list, *Enrol a folder…*, and for the chosen one its agent pack, *Knowledge*, *Checks*, its own model table and un-enrol. |
| **Devices** | *Pair a device…* and per phone its away window, *Answer from the lock screen* and Un-pair (for the bot its Read and Write access: Off / 1 hour / 6 hours / 24 hours / No timer), then what works on this Wi-Fi and away from home. |
| **Security** | Refused tries on the phone doors and the *Access log…*. |
| **This Mac** | The build line and *Rebuild*, *Restart*, *Quit*, **Night maintenance**, and *Stop everything…*, which asks first ([docs/kill-switch.md](kill-switch.md)). |
| **Advanced** | *Reinstall hooks*, *Open log*, restoring settings, **Temporary folders**, the **Pilot lessons** page ([docs/pilot-lessons.md](pilot-lessons.md)) and Developer tools (the desk key and the design system). |

A press that cannot be taken back asks one question first. A changed switch or choice offers **Undo** for five seconds.
