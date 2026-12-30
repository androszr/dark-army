# Dark Army reference

The front page ([README.md](../README.md)) is the story and the quick start.
This page holds the rest: what Dark Army needs, what it installs, how the parts
fit together, every surface and every setting. What it opens on your machine
and your network is [SECURITY.md](../SECURITY.md).

## Requirements

| | |
|---|---|
| **macOS 26 or newer** | Built and used on macOS 27; 26 is untested. The menu bar is `rumps`/PyObjC, the window is SwiftUI, the chime is `afplay`, packaging is `py2app`. There is no Linux or Windows build. |
| **Apple silicon** | Required, for the download and for building. Intel Macs are not supported. |
| **[Claude Code](https://claude.com/claude-code)** | Required. Codex and Grok are optional CLIs; Dark Army checks all three before Start. See [assistant permissions](cli-permission-modes.md). |
| **Python 3.12** | For building: what releases and CI use (3.11 or newer installs). The system `python3` (3.9) cannot install `pyobjc-core`; the installed app carries its own frozen interpreter. |
| **Apple's command line tools** | `xcode-select --install`, or a `python3` from elsewhere: the hooks run under `python3`. |
| **Xcode 27** | For building only (needs macOS 26.6 or newer). Builds the window (`panel/`) and, if you want it, the phone app (`ios/`). |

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

You need Xcode 27, opened once and selected, and Python 3.12 (a stock Mac's
`python3` is 3.9; `brew install python@3.12`). The build refuses without the
first, and runs the finished app's own Python before it says *Built*.

```bash
cd host && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
./build.sh --allow-untagged --install     # build, bundle, install to /Applications
```

`build.sh` builds `panel/` with `swift build -c release`, runs `py2app`, assembles the bundle and ad-hoc signs it. Its version
comes from the `vX.Y.Z` tag on HEAD. The flags, in any order:

| Flag | Effect |
|---|---|
| `--install` | Replace `/Applications/Dark Army.app` and stamp the checkout's path into the bundle, which is what enables *Rebuild* under Settings → **This Mac**. Without it the app lands in `host/dist/`. |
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

An ordinary macOS window: titled, resizable, in Cmd-Tab and Mission Control. Its
size and position are remembered per screen. The **sidebar** lists every place:

| Place | What it shows |
|---|---|
| **Dashboard** (⌘1) | What needs you, answered in place; the **Map**; agents working, the Mac's load and today's spend; usage limits; Testing Machines when there are any; what uses the Mac. |
| **Board** (⌘2) | The cards, in four rows (below). Its **View** menu shows or hides the epic boxes and sorts each column. |
| **Agents** (⌘7) | Every session of the projects shown. Press one for its detail. |
| **Terminals** (⌘3) | The terminals Dark Army hosts, each as a chat or as the raw screen. |
| **Library** (⌘4) | Plans, plans to approve, and reports. |
| **Projects** | Press one to see only its work on every page; **+** enrols a folder. |
| **Team** | The Chief Agent, the Delivery Agent, Lead Agents, Support Agents and the Scout Agent, each a conversation of its own. |
| **Autopilot** (⌘5), **History** (⌘6), **Testing Machines** (⌘8) | Goals under way; what finished runs cost; the other Macs that run Dark Army's tests. |

The toolbar carries Back and Forward, the *need you* count with its list, the
usage limits, search, a new card, and the button for the **Chief Agent's
column**. The column is open on the Dashboard and stays as you left it on every
other page. ⌘J goes to the next thing waiting, ⌘K finds anything, and Help
lists every shortcut.

**What needs you** is a question, a permission prompt, a card that asks for a
check or a decision, or an agent that stopped. The first is open with its
answers as buttons (1 to 3 pick one, Return sends); the rest stand beside it.

**The Map** has two sides. *Work* is the road from Prep through Queue, Building
and Review & merge to main, with the agents on it and how long the oldest card
has waited; when a stage holds the rest up, its first line says which. *Team*
draws the agents and who is talking to whom.

An agent's detail shows its question, its progress (time left, what it does now,
its card's journey), its last words or its `## Work done` report, and one row of
figures. What acts on it:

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

Jump, auto-compact and Close terminal work on sessions Dark
Army started in its own terminal (and Jump and Close on a Terminal.app window
it opened). A session you started by hand in another app, such as VS Code, is
shown but view-only.

Stop, Retire and Close terminal are armed by the first press and confirmed by
the second; none has an undo. Escape backs out a level. A session on a terminal
Dark Army hosts gets a second tab, **Terminal**, with the live screen.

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
cards with none gather under *Not in an epic*. A small helper model proposes the
groups and their order from titles and summaries only, a few minutes after
new cards stop arriving, every 12 hours and on *Regroup now*; a card you
placed by hand is never moved. Each epic is a foldable tray with a stage bar and
a one-line summary, and **START n PLANNED** (twice) builds its planned cards in
one session, in order ([docs/epics.md](epics.md)). A goal's autopilot cards sit
in their own band per goal, apart from yours.

*Show cards in epics* (Settings → **Board**, or the board's **View** menu; on)
turns the epic boxes off: Prep and Backlog become one list, highest score first,
on the Mac and the iPhone. Every epic stays and no card changes.

*Sort cards by* (the same two places) orders the cards inside every column, on
the Mac and the iPhone: Score (the default), Epic, Name, Date added or Project,
and *Turn the order round*. It changes only what you see: the Queue starts cards
in the same order. A card is ranked by dragging only under Score.

**+ New card** opens the composer; **Prepare** writes the title, summary and
instructions from one sentence, or press *fill in myself*. A half-typed card
is kept under **DRAFTS (n)**. **Plan it** on a Prep card opens a planning
session that attaches a plan and moves the card to Backlog; a tick beside it
starts the card by itself once the plan lands. **Start** or a drag into In progress opens an agent in the project with the
card's plan; a card with no plan asks *Start without a plan?* first. *Start in a new tab* starts
it on a terminal Dark Army hosts. **Done** on a running card moves it to Done.
When an agent closes a card and its run built nothing, the card goes back to
Backlog instead.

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

### Waiting and finding a card

A plan can name the cards it depends on. Start holds a card whose
prerequisites are not built yet, and refuses one whose prerequisite names
no card or branch at all, rather than building on missing work.

*Agents per project* (Settings → **Board**,
1 by default, up to 8) sets how many agents may work in one project at once; a
press beyond that queues the card and says what it is waiting for. *Start
queued cards automatically* (on by default) starts the next one when a place
frees.

**Finding a card.** Beside the board's search, **FILTER** narrows the board
by who added a card, its kind, its area, its assistant and whether it needs
you; each choice shows as a chip you clear with ×, on the Mac and the phone.
Every card says who added it: you, a Dark Army workflow (an agent's
follow-up, badged **FOLLOW-UP**) or the daily analytics review (badged
**ANALYTICS**). **WAITS** narrows the board to the cards one card waits on.

Agents run their own checks and attach the
proof to the card, and a choice that is hard to undo is parked for you
rather than made for you.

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

## What runs by itself

Building starts from a press of yours, or from the Chief Agent and Lead Agents
once you have opened them. These run without a press. *Dark Army may start
sessions* off (Settings → **Board**) stops the ones that open a session.

| What | When | What it can do | Its switch |
|---|---|---|---|
| **The Scout Agent and the Delivery Agent opening** | When you start the Chief Agent, each only if it is not open yet; never because Dark Army starts. One you close stays closed until you open it or next start him. | Opens one conversation each, which writes one line of greeting and does no work. | Settings → **Board** → *Dark Army may start sessions* |
| **The Scout Agent's daily reading** | Once a day, after your first visit to the Scout Agent's page on the Mac. Needs Dark Army's source folder on this Mac. | Reads his sources, opens him if he is closed and something is new, and he writes a brief. He can start up to ten deeper readings a day, each a card with its own session. He files a plan when you ask him, or by himself (one a day, three a week) with *Let the Scout Agent order a plan for a must-steal*, off by default. Only you start building it. | *Read every day* on the Scout Agent's page, on from that first visit |
| **Daily analytics review** | Once a day, while Lead Agents is open and quiet | Files up to three Prep cards per project | *Review the numbers daily and suggest cards*, on, but idle until you add analytics credentials |
| **Unused tool server hint** | When a session ends | Files one Prep card a day per project | *Suggest turning off unused tool servers*, on |
| **Night maintenance** | At night | Opens a session per chore; each may file one Prep card a day | *Run maintenance at night*, off |
| **Helper calls** | When a session starts work or cards change | Name sessions, rank cards and group them into epics, with a small model on your account | *Group new cards into epics automatically*, on; names and ranks have none |
| **Auto-compact** | A session has filled its context | Types `/compact` into it | *Compact full sessions*, on |
| **Resume after a limit** | A usage limit has reset | Types `continue`, at most three times | *Resume after usage limit*, on |
| **Nudge** | A session repeats the same failure | A small model checks it, then one short message goes in (needs the session channel) | *Nudge a stuck session*, off |
| **Account hand-off** | A session's account runs out | Continues it on another account | Settings → **Accounts**, off |
| **The queue and goals** | A place is free | Starts cards you already pressed Start on, and the steps of a goal you started. A running goal's own session gets a fixed line when there is news. | *Start queued cards automatically*, on; stopping the goal |
| **Testing machines** | A test run of Dark Army itself starts and a Mac you added is free | Copies Dark Army's code to that Mac and runs the tests there | The machine's own switch on **Testing Machines** |
| **The Delivery Agent's repairs** | While it is open and finds a small cause | Builds a fix to Dark Army itself, with no card, and puts it on main once a check passes. It never pushes. | *Delivery Agent: puts its own fixes on main*, off |
| **The Chief Agent and his team** | While they are open | Get lines about what happened and answer them, which uses your usage. They can answer a card's question that its agent marked routine, before it reaches you. A quiet Lead is closed or cleared after ten minutes. | Close their tabs |

## The channel and the board tools

Replying to a session and relaying its permission prompts need a way into the
running agent: Dark Army's channel, a small MCP server the daemon reaches over a
loopback port. It is off by default and works only for a session *started*
with it:

```bash
claude --dangerously-load-development-channels server:dark-army
```

Switching it on under Settings → **Board** (*Session channel*) installs the server and shows that command.
Sessions started without it still appear; they cannot take a typed reply.

The same server gives agents Dark Army's board tools, such as filing a card,
attaching a plan or closing their own card. Claude gets all of them, Codex
some and Grok none. Which tools there are, and what each may touch, is in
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
answered from Dark Army. It gets some of the board tools.
**Grok** sessions are watched and named like Claude's and get no board tools.
Any of the three can be the assistant a card starts. Codex's rules in full are
[docs/codex-contract.md](codex-contract.md).

## Costs, accounts and history

- **The strip's ring** shows the tightest of the Claude, Codex and Grok usage
  windows with its number, and its hover names the others; the window shows
  every one with its reset time. Both turn amber past 75% and red past 90%.
- **Every running card** carries cost so far, working minutes, context and
  attempts, plus a one-line reading of how the run is going (typical, large or
  worrying), on the board and in the card's window, and a progress ring
  estimated from similar finished cards. A cost Dark Army cannot measure says
  "cost unknown" rather than $0.
- **More than one Claude account.** Settings → **Accounts** adds a
  second subscription and shows each account's five-hour and seven-day
  limits; you can switch accounts there on the Mac or the phone. *Automatic*
  starts the next card on Main, or on the first other account under 90% of
  its five-hour window, and each card says which account it ran on. With
  hand-off on, a running session or Lead Agents that reaches its limit
  continues on another account with a full brief of where it was.
- **Default assistant and load ceiling.** Settings → **Board** sets the
  assistant a new card gets (Claude unless you pick another), and *Load
  ceiling* holds further card starts while Dark Army's agents use too much
  of the Mac.
- **History** (a page in the sidebar) is the ledger of what
  finished runs cost: a filter bar (range, project, person, assistants),
  four tiles that switch the chart, a daily chart with its scale and
  average, the chosen day pinned beside it, the costliest cards, and
  breakdowns by project, model and helper. The phone has a compact copy
  under its Menu.
- **The phone's Dashboard** carries the limits (Claude's five-hour and
  seven-day windows); a tap opens the same meters.
- Session titles, card priorities and **Prepare** use small helper calls on
  your own Claude account (Haiku). A card set to Codex or Grok prepares on that
  assistant's own cheap model instead.

## The iPhone app

The app asks for Face ID on every open and has five tabs:
Dashboard, which it opens on (what needs you now, limits and the Map, with the
full Needs you list one press away), Chief, Board, Agents and Search, on a
floating bar along the bottom that carries the Needs you count on Dashboard.
Everything used less often is behind the mask at the top left, and one search
finds cards, agents, plans and reports.
Agents shows each agent as a card tile with one state mark, the
same as the Mac's. Each card line on the Board carries its next step (Plan it
in Prep, Start in Backlog) as a button, the Board's FILTER and badges match
the Mac's, and the Board also shows what is live after a deploy. A card opens
on fixed tabs (Summary, Work, Plan, Messages, Edit), an agent reopens on the
page you last left it on, its Main opens on what it needs from you and how
far its card has come, and Comm, in the Menu, pages through Lead
Agents' terminals with a swipe. The Menu holds the Autopilot page, History and a read-only
Flags list. Long-press a project chip to hide that
project on the phone and the Mac alike. A Lock Screen card shows the agent at
the top of Needs you, and the home-screen widget carries the dashboard: the
live fleet and the pipeline, up to a large size.

Most answers never need the app open: a question's buzz carries its options
and a reply box, and a permission prompt can be allowed or denied from the
Lock Screen card, the Dynamic Island or the widget (each asks you to unlock
first), and *Acknowledge* there takes the agent off the card. Control Center gets a Needs you count and a New card button, and
*Quick decisions* on Needs you walks finished and planned cards one at a
time. Comm on the phone can send Lead Agents a photo or a screenshot.

At home it talks to the Mac over your Wi-Fi
(*Phone access*). Away from home it goes through a relay you deploy yourself
(*Away access*; the mailbox in `relay/`, plus the optional live line in
`relay-ws/` behind *Live link (trial)*). Every frame is sealed with a key only your
two devices hold; the buzzes are not, and SECURITY.md says what they carry.

[ios/README.md](../ios/README.md) has the build.

## Testing Machines

Other Macs of yours that run Dark Army's own tests, so this Mac's line is
shorter. Each kind (Python, Mac app, iPhone) has its own **Try** on the
machine's card, and its switch comes once a trial has passed. While another Mac
is free, *This Mac* says why a run stays here. The page needs Dark Army's own checkout on this Mac and never runs
another project's tests. *Add a machine* gives you one line to paste on the
other Mac. Each machine shows its load, chip temperature, battery and disk
(free room, what the tests use, when leftovers were last cleared), what
it is testing, and how often its result matched this Mac's. A merge is tested on
both, and this Mac alone decides. The contract is
[docs/testing-machines.md](testing-machines.md).

## Optional extras

- **Reply and permission relay.** Settings → **Board** → *Session channel
  (new sessions)*, then start sessions with
  `claude --dangerously-load-development-channels server:dark-army`.
- **Grok and Codex.** Install their CLIs and their sessions appear beside
  Claude's. Codex rows can be watched and jumped to, and do less than
  Claude's: the full list is above.
- **Where cards run.** Settings → **Board** → *Where Start opens its terminal*
  picks Dark Army's own terminal (hosted, shown in the window) or a Terminal.app
  window.
- **Lead Agents.** The **Lead Agents** page (**Comm** in the phone's
  Menu) is a standing lead session that you can ask about the whole board or tell to file a card, start
  one or set up a new project folder. Four shortcuts sit above the field:
  *Clear*, *Stop*, *Needs me* and *Continue*; Esc stops a reply too. Its chat
  shows the words with day dividers and a copy button on each row, completes
  paths and slash commands as you type, says *Can't reach the Mac* when the
  link drops, and a chat | terminal switch shows the raw screen. Helpers it
  spawns show in the conversation while they run. Extra Lead
  Agents terminals close from their own tab (× on the Mac, a long press on
  the phone).
- **Goals and autopilot.** `/goal` asks what done means, the deadline and a
  budget, and files a goal card. Its START turns on a pilot that plans and
  files the next few cards, which Dark Army starts one at a time inside that
  deadline and budget. A goal card shows a *READY n of 7* score before you
  start it. While a goal runs, Dark Army presses Review & merge on its
  finished cards itself; a STOP, a conflict or a failed check waits for you,
  and autopilot never pushes or answers a permission prompt. The
  **Autopilot** page (the Mac's sidebar, the phone's Menu) shows a goal's
  progress, what needs you, each card's review and where it had trouble,
  with *Fix with an agent* beside the trouble.
- **Usage analytics.** Dark Army counts which of its features are used and
  what fails, anonymously, through PostHog: never a title, a path or a word
  you typed. Nothing is sent until you put a project key in
  `~/.dark-army/analytics.json`, and Settings → **General** → *Analytics*
  switches it off. Every project Dark Army builds gets the same `/analytics`
  skill, and every plan starts from the numbers.
- **Daily analytics review.** With read access configured, once a day
  Lead Agents reads each project's numbers and files at most three
  suggestion cards per project in Prep: what to improve, rebuild, add or
  start measuring. It runs only when Lead Agents is already open and
  quiet, never repeats an open card, and never starts or moves anything.
  Settings → **General** → *Analytics* → *Review the numbers daily and
  suggest cards* turns it off.
- **Feature flags.** The **Flags** window (the Dark Army menu) holds switches Dark
  Army evaluates for itself and for every project it manages, per project,
  version or device.
- **Temporary folders.** Settings → **Advanced** → *Temporary folders* shows
  how much space the agents' scratch folders take and frees it.
- **Nightly maintenance.** Settings → **This Mac** → *Night maintenance* → *Run
  maintenance at night* (off until you switch it on) runs card-less chores
  overnight, such as checking the docs against the code and finding leftover
  folders. Each writes a report and may file one Prep card a day; nothing
  starts, moves past Prep, merges or pushes.
- **Bug reports and GitHub issues.** An agent that notices the app is
  broken somewhere its own plan does not cover files one *Bug:* card in Prep
  in a fixed format. One press on that card opens it as an issue on the
  project's GitHub repository, with secrets stripped from the text.
- **The improvement loop.** Every agent run that was slowed down files at
  most one *Friction:* card, a finding a reviewer blocks on ends with the
  test that would have caught it, and a **Scout: Weekly retrospective** card
  that you start reads the week's runs and files at most three cards for the
  worst trends.
- **Terminals as a chat.** Every hosted terminal, Lead Agents' included,
  reads as a conversation: your words on the right, the agent's under its
  name, tool calls folded into one line, and questions and permission prompts
  answered in place. Settings → **General** → *Chats and terminals* → *Terminals
  as a chat* switches back to the raw screen on the Mac.
- **Auto-compact.** Settings → **Board** → *Compact full sessions* types
  `/compact` into a session that has filled its context.
- **Per-assistant models.** Settings → **Models**.
- **Dictation.** Settings → **General** → *Voice* records a shortcut for speaking
  into the card composer.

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
| **Projects** | Enrolled folders as a list, *Enrol a folder…*, and for the chosen one its agent pack, *Knowledge*, *Manual Checks* (⇧⌘K), its own model table and un-enrol. |
| **Devices** | *Pair a device…* and per phone its away window, *Answer from the Lock Screen* and Un-pair (for the bot its Read and Write access: Off / 1 hour / 6 hours / 24 hours / No timer), then what works on this Wi-Fi and away from home. |
| **Security** | Open alerts about refused tries, each with *That was me*, and every refused try in a table. |
| **This Mac** | The build line and *Rebuild*, *Restart*, *Quit*, **Night maintenance**, and *Stop everything…*, which asks first ([docs/kill-switch.md](kill-switch.md)). |
| **Advanced** | *Reinstall hooks*, *Open log*, restoring settings, **Temporary folders** and Developer tools (the desk key and the design system). |

A press that cannot be taken back asks one question first. A changed switch or choice offers **Undo** for five seconds.
