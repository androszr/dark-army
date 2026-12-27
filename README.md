<p align="center">
  <img src="assets/app-icon.svg" width="128" height="128" alt="Dark Army app icon">
</p>

<h1 align="center">Dark Army</h1>

<p align="center">
  <img src="https://img.shields.io/badge/macOS-14%2B-black" alt="macOS 14+">
  <img src="https://img.shields.io/badge/agents-Claude%20Code%20%7C%20Codex%20%7C%20Grok-orange" alt="Claude Code, Codex and Grok">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT">
</p>

**Mission control for your coding agents.** Dark Army puts the Claude Code,
Codex and Grok sessions you run — in its own terminal or Terminal.app — on one
board, named, counted and answered: who is working, who needs you, what it
cost, and a card that turns an idea into a running agent.

<img src="docs/images/showcase/hero-mission-control.png" alt="Dark Army at a glance: the menu-bar strip, the window with the board and the inbox of agents waiting on you, and the iPhone app's fleet beside it, all on made-up projects." width="880">

## Why Dark Army

<img src="docs/images/showcase/five-terminals-one-of-you.png" alt="Five terminals, one of you: a pile of terminals on the left, two of them waiting unnoticed; on the right the menu-bar strip's red count and a table naming each agent, its state, age and context." width="880">

**Five terminals. One of you.** Coding agents work fast and then wait without a
sound. Run three or four at once and the same four questions come back every few
minutes; Dark Army answers each one where you already look.

- **Who is working?** The menu-bar strip: one face and a count for the agents
  working (their helpers included), a red count for the ones waiting on you,
  and your tightest usage limit as a ring with its number (a second Claude
  account gets one of its own).

  <img src="docs/images/menubar-strip.png" alt="The menu-bar strip: five agents working, one waiting on you in red, and the usage ring." width="217">

- **What is the whole picture?** The window opens its top bar on
  **dashboard**: what needs a decision now, the live fleet with each run's
  estimated progress, Lead Agents, usage limits, the Mac's load (a
  resources box names which agent and card is using how much CPU and memory)
  and a pipeline from Prep to Live, narrowed to the project you picked on the
  rail.
- **Who is stuck waiting on me?** The window's **Inbox** lists everything
  waiting on a person, and nothing else: a question, a permission prompt, a
  card that asks for a hand-check. Press an entry and the **Agents** tab opens
  on that agent, with its question as buttons, a reply box, and Allow / Deny
  for a permission prompt, answered in place.

  <img src="docs/images/agent-question.png" alt="An agent waiting on a question, with its three suggested answers as buttons." width="880">

- **What has it cost, and how full is each context?** Every row says, and so
  does every card an agent is working on.
- **Where is the next piece of work written down?** On the board: one card per
  piece of work, from a rough idea in Prep to a plan in Backlog, an agent in
  In progress and a finished card in Done, with related cards gathered under
  a named epic. Pressing **START** is what opens the agent. Nothing starts on
  its own.

Each agent gets a name and a face from a fixed cast, so "Cipher is blocked" is
something you can say out loud and act on. A paired iPhone carries the same
picture when you are away from the desk.

## Quick start

1. **Build it.** You need macOS 14 or newer, Xcode and **Python 3.11 or
   newer**. A stock Mac's own `python3` is 3.9, which cannot install what Dark
   Army needs, so check first:

   ```bash
   python3 --version        # 3.11 or newer? if it says 3.9, run: brew install python
   ```

   Then clone, create the virtual environment and build:

   ```bash
   git clone https://github.com/androszr/dark-army.git && cd dark-army
   cd host && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
   ./build.sh --allow-untagged --install
   ```

   `--allow-untagged` lets a working checkout build: without it the build
   refuses any tree that is not a clean, tagged release. The first build takes
   10 to 20 minutes, most of it compiling the window; its counter sits near
   the end for several minutes, which is normal. Later builds take a minute or
   less. **You'll see:** `/Applications/Dark Army.app`.

   Dark Army requires the Claude Code CLI; Codex and Grok are optional.
   See [assistant permissions](docs/cli-permission-modes.md) for installation
   checks and what happens when an assistant asks to run a command.

   No ready-made download is published yet. When the
   [releases page](https://github.com/androszr/dark-army/releases) lists
   `dark-army-macos-arm64.zip`, you may unzip it and drag **Dark Army** into
   Applications instead. The app is ad-hoc signed, so the first open is
   refused: open **System Settings → Privacy & Security** and press
   **Open Anyway**.

2. **Open it.** On its first launch Dark Army writes these into your home
   folder: its Claude Code hooks and statusline collector in
   `~/.claude/settings.json`; the Codex hook file `~/.codex/hooks.json` and
   the Grok hook file `~/.grok/hooks/dark-army.json` (with
   `~/.grok/rules/dark-army.md`), written even before you install those two
   tools so they are covered from their first session; Dark Army's board
   server, registered with Claude Code at user scope (`claude mcp add -s user
   dark-army`) and with Codex when it is installed (`dark-army-board`), which
   every new session starts; a login item (`~/Library/LaunchAgents`); and a
   log folder, `~/Library/Logs/DarkArmy`. Dark Army also keeps its own state
   in `~/.dark-army`. The full list, including the title keys in
   `~/.codex/config.toml` and `~/.grok/config.toml`, is in
   [CONTRIBUTING's *Running it*](CONTRIBUTING.md#running-it). A build run from
   the source folder (not the installed app) points the login item at the
   clone's own Python and enrols the clone itself as a project (its
   `.dark-army/key`), until the installed app repoints the login item at
   itself on its first launch. [Uninstall](#uninstall) removes it. Click the
   face in the menu bar to open the window. **You'll see:** a
   resting face in the menu bar, and the window with a two-step checklist at
   the top of its rail.

   <img src="docs/images/first-run.png" alt="The two-step checklist a new user sees first." width="584">

3. **Enrol a project.** Press *Enrol a folder…* in the checklist and pick a
   project folder. Dark Army writes a small private key file into it
   (`.dark-army/key`, git-ignored) and watches nothing outside the
   folders you enrol. **You'll see:** step one ticked, *Start a session*
   next.

4. **Start a Claude Code session there.** Open a terminal in that folder and
   run `claude`; no prompt is needed. **You'll see:** its row under the
   project's tab on **Agents**, and the strip's working count go up while it
   runs.

5. **Your first "needs you".** Give the session something that makes it ask
   you a question. **You'll see:** a red count on the strip, a banner (allow
   notifications when macOS asks), and an *answer* entry on **Inbox**. Press
   the entry and pick one of its answers.

## A day with Dark Army

<img src="docs/images/showcase/write-it-once.png" alt="Write it once, agents pick it up: six steps from a rough note to a reviewed card: say what's needed, refine, press START, watch it work, answer when it needs you, review it." width="880">

**Agents do the typing; you make the three calls:** what to build, when to
start, and whether it's done.

1. **+ NEW CARD** on the board writes an idea down. **Prepare** turns a
   sentence into a title, a summary and instructions (or press *fill in
   myself*). The card lands in **Prep**.
2. **Refine** opens a planning session on the card. It asks you at most a few
   questions, writes a plan and attaches it, and the card moves to
   **Backlog**.
3. **START** is armed by the first press and confirmed by the second (a card
   with no plan asks *Start unplanned?* first). It opens an agent in that
   project's terminal with the plan, and the card moves to **In progress**.
4. When the agent asks something, it appears on Inbox, on the strip, as a
   banner and on your phone. Answer from any of them.
5. The agent ends with a `## Work done` report. The card reaches **Done**
   when the agent closes it, when you drag it there, or when you press
   *Close terminal* on the finished session. Closing a run that built
   nothing (no commit, no edits) sends the card back to **Backlog** instead.
6. **Review & merge** on a Done card has a reviewer fill in a short rubric
   (what it was for, whether it can be undone, what to clean up, the risk)
   and merges the card's branch with that rubric in the commit. A change
   that cannot be undone always waits for your own Merge press, and a merged
   card counts as reviewed. **Deploy**, under Done, lists per project what is
   merged but not pushed; one press reviews it, checks it for secrets,
   commits it as a numbered release and pushes. Cards that reached the
   remote sit under **Live** for a week.

A plan can name the cards it depends on. START holds a card whose
prerequisites are not built yet, and refuses one whose prerequisite names
no card or branch at all, rather than building on missing work.

Nothing starts without a press. *Agents per project* (Settings → **Board**,
1 by default, up to 8) sets how many agents may work in one project at once; a
press beyond that queues the card and says what it is waiting for. *Start
queued cards automatically* (on by default) starts the next one when a place
frees.

**Epics.** A small helper model groups related cards in Prep and Backlog
under a named epic and suggests their order, a few minutes after new cards
stop arriving and on Settings → **Board** → *Regroup now*. Each epic is a
foldable tray with a stage bar and a one-line summary, and **START n
PLANNED** builds its planned cards in one session, in order. A card you
placed by hand is never moved, and a goal's autopilot cards sit in their own
band per goal, apart from yours.

**Finding a card.** Beside the board's search, **FILTER** narrows the board
by who added a card, its kind, its area, its assistant and whether it needs
you; each choice shows as a chip you clear with ×, on the Mac and the phone.
Every card says who added it: you, a Dark Army workflow (an agent's
follow-up, badged **FOLLOW-UP**) or the daily analytics review (badged
**ANALYTICS**). **WAITS** narrows the board to the cards one card waits on.

One click on a card opens it: its status and message box, then five tabs.
Summary; Work (what the run changed with full file paths, its cost and its
timeline); Plan, which scrolls on its own; Messages, each a separate card
with rendered text; and Edit. Agents run their own checks and attach the
proof to the card, and a choice that is hard to undo is parked for you
rather than made for you.

<img src="docs/images/board.png" alt="The board with a card open on its Plan tab, showing the plan's stages, files and text." width="880">

## Cost and usage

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
- **History** (a chip on the window's top bar) is the ledger of what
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

## Your phone

<img src="docs/images/showcase/walk-away-from-the-desk.png" alt="Walk away from the desk: three iPhone screens above the floating tab bar: Fleet with every agent on its own tile, Board with the cards, and an agent's card journey from idea to done." width="880">

Pair once: Settings → **Devices** → *Pair a device…*, and scan the QR code with
the phone. The app asks for Face ID on every open and has five tabs:
Dashboard, which it opens on (what needs you now, limits and the Map, with the
full Needs you list one press away), Chief, Board, Agents and Search, on a
floating bar along the bottom that carries the Needs you count on Dashboard.
Everything used less often is behind the mask at the top left, and one search
finds cards, agents, plans and reports.
Agents shows each agent as a card tile with one state mark, the
same as the Mac's. Each card line on the Board carries its next step (Refine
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

The phone app is **not on the App Store**. Build `ios/` in Xcode with your own
Apple developer team; [ios/README.md](ios/README.md) has the build.

## Optional extras

- **Reply and permission relay.** Settings → **Board** → *Session channel
  (new sessions)*, then start sessions with
  `claude --dangerously-load-development-channels server:dark-army`.
- **Grok and Codex.** Install their CLIs and their sessions appear beside
  Claude's. Codex rows can be watched and jumped to, and do less than
  Claude's: the full list is in [docs/reference.md](docs/reference.md).
- **Where cards run.** Settings → **Board** → *Where Start opens its terminal*
  picks Dark Army's own terminal (hosted, shown in the window) or a Terminal.app
  window.
- **Lead Agents.** **Comm** (a group in the window's Terminals view, and
  a tab on the phone) is a standing lead session, wearing Captcha's
  face, that you can ask about the whole board or tell to file a card, start
  one or set up a new project folder. Four shortcuts sit above the field:
  *Clear*, *Stop*, *Needs me* and *Continue*; Esc stops a reply too. Its chat
  shows the words with day dividers and a copy button on each row, completes
  paths and slash commands as you type, says *Can't reach the Mac* when the
  link drops, and a chat | terminal switch shows the raw screen. Helpers it
  spawns show in the conversation and on Fleet while they run. Extra Lead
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
  with *Fix with an agent* beside the trouble. On the Mac you answer an
  agent's question there, pause a goal, and edit the lessons every pilot reads.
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
- **Checks by hand.** ⇧⌘K opens what is still to check, across your
  projects or for one; tick the steps and answer Passed or Failed there.
- **Feature flags.** The **Flags** window (⇧⌘F) holds switches Dark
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

## Safety in brief

- Everything stays on this Mac by default: every listener is on loopback,
  and the only outbound calls are the few usage reads listed in SECURITY.md,
  plus anonymous usage counts once you give Dark Army an analytics key.
- The phone and away doors are off until you switch them on, and every frame
  through them is sealed.
- Only folders you enrol are watched.
- Agents start only from your own press: START, a drag, a card you ticked to
  start when planned, a goal you started, or Lead Agents; *Dark Army
  may start sessions* removes that entirely. The things Dark Army sets going
  by itself are the daily analytics review, which only types one line into a
  Lead Agents you already opened, and nightly maintenance once you switch
  it on; both only file Prep cards.
- A phone buzz shows the agent's question and the card's title on your Lock
  Screen and travels through Apple's push service in plaintext.
- The reply channel is the sharp edge, and it is off unless you turn it on.

What each part opens, sends and stores is in [SECURITY.md](SECURITY.md).

## Troubleshooting

**Nothing in the menu bar.** Check the log,
`~/Library/Logs/DarkArmy/dark-army.log` (rotated nightly, kept 7 days).

**The window does not open.** Click the menu-bar strip: it says why, with the
log, Restart, Quit and the kill switch under it. From source,
rebuild it with `cd panel && swift build -c release`.

**No sessions appear.** Most often the project is not enrolled: enrol it from
Settings → **Projects** → *Enrol a folder…*. Otherwise reinstall the hooks from
Settings → **Advanced** → *Reinstall hooks*. The hooks do not start the app:
while Dark Army is not running, events are dropped.

**Costs and context are blank.** Those come from Claude Code's statusline,
installed on every launch; *Restart* under Settings ▸ This Mac puts it back.

**Jump, auto-compact or Close terminal do nothing.** They work on sessions Dark
Army started in its own terminal (and Jump and Close on a Terminal.app window
it opened). A session you started by hand in another app, such as VS Code, is
shown but view-only.

**The board looks wrong after a crash.** Dark Army keeps a checked copy of
the board and settings for each of the last seven days. Quit it, then follow
[docs/backups.md](docs/backups.md) to put a day back.

**It will not quit.** Settings → **This Mac** → *Stop everything…* stops every
Dark Army process at once.

## Uninstall

Quit Dark Army (Settings → **This Mac** → *Quit*), then:

```bash
rm -rf "/Applications/Dark Army.app"
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.dark-army.menubar.plist
rm -f ~/Library/LaunchAgents/com.dark-army.menubar.plist
rm -rf ~/.dark-army                    # state, history, the hook scripts
rm -f ~/.bob-companion                 # on an upgraded Mac: the old name, a link
rm -rf ~/Library/Logs/DarkArmy         # the log
code --uninstall-extension dark-army.dark-army-ide    # only if an older build installed it
claude mcp remove -s user dark-army    # a first launch registers it
claude mcp remove -s user bob          # its legacy name, only on an upgraded Mac
```

Then remove the `dark-army-*` hook entries, the `statusLine` command and the
`CLAUDE_CODE_DISABLE_TERMINAL_TITLE` env key from `~/.claude/settings.json`.
Delete `~/.grok/hooks/dark-army.json`, `~/.grok/rules/dark-army.md` and
`~/.codex/hooks.json`'s `dark-army-*` groups: Dark Army writes them even if you
never installed Grok or Codex. Remove the title keys Dark Army set in
`~/.codex/config.toml` and `~/.grok/config.toml` too. If Codex is installed,
run `codex mcp remove dark-army-board` (and, on a Mac upgraded through the
dual-name window, `codex mcp remove bob-companion-board`).
Each enrolled project keeps its `.dark-army/` key folder (and, for now, the
old `.bob-companion/` one) until you delete them.

## Everything else

Every setting, how the parts fit together and the component map are in
[docs/reference.md](docs/reference.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Design proposals go under
`assets/proposals/`, which is git-ignored: only what the ingest tools bake out
of it is tracked.

## Why I built it

Day job is product, with a lot of agents and automation in it, and the
guardrails that come with a company. This is the side-project cockpit: a way to
move fast on small things, mostly iPhone apps and web pages, for fun. It is vibe
coded, by someone with limited programming experience, and very much a work in
progress. It works for me and it might work for you; or just steal the ideas.

## Credits

Built with [Claude Code](https://claude.com/claude-code). The components the app ships
with are credited in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
Copyright (c) 2026 Robert Androsz, as [LICENSE](LICENSE) states.

## License

MIT; see [LICENSE](LICENSE).
