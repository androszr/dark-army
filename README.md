<p align="center">
  <img src="assets/app-icon.svg" width="96" height="96" alt="Dark Army app icon">
</p>

<h1 align="center">Dark Army</h1>

<p align="center">
  <img src="https://img.shields.io/badge/macOS-26%2B-black" alt="macOS 26+">
  <img src="https://img.shields.io/badge/agents-Claude%20Code%20%7C%20Codex%20%7C%20Grok-orange" alt="Claude Code, Codex and Grok">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT">
</p>

**Dark Army is a Mac app that shows every Claude Code, Codex and Grok session
you run, across all your projects, in one window.** Agents plan, build, test and
review each other's work. You see all of it from above, and step in when you
want to.

<img src="docs/images/hero.png" alt="Dark Army's Dashboard: five agents at work, every card's stage from idea to main, limits, spend and testing machines in one window, and an iPhone beside it with the same four builds." width="880">

<p align="center"><em>Every picture on this page is the real app, showing a made-up day.</em></p>

## What it does for you

One agent is easy to follow. Five agents in three projects are not.

- **Shows everything at once.** The Dashboard has every card's stage from idea
  to main, who works on it, today's spend, how full each account's limit is and
  how busy your Mac is. The menu bar keeps the short version: how many agents
  work, and a ring for your limits.

  <img src="docs/images/menubar-strip.png" alt="The menu-bar strip: seven agents working and the usage ring." width="78">

- **Moves work along.** Each piece of work is a card: an idea, then a plan, then
  a running agent, then a review by a second agent and a merge.
- **Shows the cost.** Each agent's row and card shows what it has cost so far,
  how full its context is and, for a card, about how long is left.
- **Keeps you in control.** What needs a person gathers at the top of the
  Dashboard, and the menu bar shows a red count. You can open the terminal
  of any agent Dark Army started, message it or stop it.
- **Comes with you.** A paired iPhone shows the same day and takes the same
  answers.

Each agent has a name and a face. When one that Dark Army started needs a
decision that is really yours, it takes one tap:

<img src="docs/images/agent-question.png" alt="An agent waiting on a question, with three suggested answers, the time left on its card and how far the work has come." width="880">

## The crew

You can run every agent yourself. When there is more work than you want to
steer, open a standing helper from the sidebar's **Team** list. None of them
runs before you first open it or start the Chief Agent. When you start him, the
Scout Agent and the Delivery Agent open beside him: each writes one line of
greeting, does no other work and waits. Close one and it stays closed until you
open it, or next start the Chief Agent. Opening Dark Army starts none of them;
only the Scout Agent comes back by himself once a day, if his daily reading is
on.

| Who | What they do |
|---|---|
| **Chief Agent** | The one you talk to. He knows the whole board, hands work to the others, starts cards, decides on Review & merge and tells you what happened. He never writes code. |
| **Lead Agents** | Up to four conversations that do what he, or you, ask: file cards, start them, press Review & merge. |
| **Support Agents** | Read your code and answer questions on a free model on your own Mac, through [Ollama](https://ollama.com). They spend no Claude usage, are slower and weaker, and cannot file or start cards. |
| **Delivery Agent** | Watches where cards get stuck and tells the Chief Agent. It can also repair Dark Army's own tools, behind a switch that is off by default. |
| **Scout Agent** | Reads your chosen sources once a day and writes a short brief, on your Claude usage. Your first visit to his page on the Mac turns this on; *Read every day* there turns it off. Only you can start building a card he suggests. |

None of them answers a permission prompt for you, and none pushes your code
unless you say so.

<img src="docs/images/chief-agent.png" alt="A chat with the Chief Agent: he lists what reached main since yesterday and says what comes next." width="880">

## Quick start

You need:

- **A Mac with Apple silicon** and **macOS 26 or newer**. Dark Army is built and
  used on macOS 27; macOS 26 is untested.
- **Claude Code**, installed and signed in
  ([how to install it](https://code.claude.com/docs/en/setup)). Sign in once
  before your first session by running `claude` in Terminal. Codex and Grok are
  optional.
- **Apple's command line tools**, because Dark Army's hooks run under
  `python3`: run `xcode-select --install` once. A `python3` you installed some
  other way also does.

1. **Get it.** Download
   [dark-army-macos-arm64.zip](https://github.com/androszr/dark-army/releases/latest/download/dark-army-macos-arm64.zip),
   double-click it to unzip, and drag **Dark Army** into **Applications**. Or
   [build it yourself](#building-it-yourself).

   The first open needs your permission, because the app is signed with a
   self-made certificate and Apple has not checked it (it is not notarised):

   1. Open **Dark Army** in Applications. macOS refuses. Press **Done**, and
      **not** *Move to Trash*.
   2. Open **System Settings → Privacy & Security** and scroll down.
   3. Press **Open Anyway** next to the line about Dark Army.
   4. Confirm once more; macOS may ask for your password.

2. **Open it.** On its first launch Dark Army writes these into your home
   folder: its Claude Code hooks and statusline collector in
   `~/.claude/settings.json`; the Codex hook file `~/.codex/hooks.json` and
   the Grok hook file `~/.grok/hooks/dark-army.json` (with
   `~/.grok/rules/dark-army.md`), written even before you install those two
   tools so they are covered from their first session; Dark Army's board
   server, registered with Claude Code at user scope (`claude mcp add -s user
   dark-army`) and with Codex when it is installed (`dark-army-board`), which
   every new session starts; a login item (`~/Library/LaunchAgents`), which
   starts Dark Army each time you log in (switch it off in Settings; in
   0.13.0 and 0.14.0 it does not work yet, so open the app yourself); and a
   log folder, `~/Library/Logs/DarkArmy`. Dark Army also keeps its own state
   in `~/.dark-army`. The full list, including the title keys in
   `~/.codex/config.toml` and `~/.grok/config.toml`, is in
   [CONTRIBUTING's *Running it*](CONTRIBUTING.md#running-it). A build run from
   the source folder (not the installed app) points the login item at the
   clone's own Python and enrols the clone itself as a project (its
   `.dark-army/key`), until the installed app repoints the login item at
   itself on its first launch. [Uninstall](#uninstall) removes it. Click the
   face in the menu bar to open the window. **You'll see:** a
   resting face in the menu bar, and the window with a five-step checklist at
   the top of its Dashboard.

   <img src="docs/images/first-run.png" alt="The five-step checklist a new user sees first." width="767">

3. **Add a project folder.** Press *Add a folder…* in the checklist (*Enrol a
   folder…* up to 0.14.0) and pick a project folder. Dark Army watches nothing outside the folders you enrol.
   Adding one:

   - writes a small private key file into it (`.dark-army/key`, git-ignored),
     and in a git project adds `.dark-army/` to `.gitignore`;
   - marks the folder as trusted for Claude Code, so a session Dark Army opens
     there does not stop to ask;
   - starts git there if it is not in a repository, and makes a first commit of
     its files if there is none (files such as `.env` and private keys are left
     out).

   **You'll see:** that step ticked, and the one that starts a session next.

4. **Start a Claude Code session.** Press **+** (*New terminal*, ⌘T) at the top
   of the window, choose the project and **Claude**, and press **Start**. Then
   open the **Terminals** page (⌘3): Claude Code runs there, in Dark Army's own
   terminal. **You'll see:** its row on the **Agents** page too.

5. **Answer your first question.** Type something that makes it ask you, such as
   *Ask me which colour I like, with three answers to choose from.* Then go to
   the **Dashboard** (⌘1). **You'll see:** a red count in the menu bar, a banner
   (allow notifications when macOS asks), and the question at the top of the
   page. Pick one of its answers.

   A session you start yourself in another terminal app is shown too, but you
   answer it there.

### Building it yourself

You need Apple silicon, **macOS 26.6 or newer**, **Xcode 27** (from the App
Store; open it once), [Homebrew](https://brew.sh) and **Python 3.12**, the
version releases are built with. The Mac's own `python3` is too old. Allow
about 1 GB of disk for the clone after a build, plus room for Xcode and the
download caches.

```bash
brew install python@3.12
sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
git clone https://github.com/androszr/dark-army.git && cd dark-army
cd host && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
./build.sh --allow-untagged --install
```

`--allow-untagged` lets a working checkout build: without it the build refuses
any tree that is not a clean, tagged release. The first build takes a few
minutes on a fast Mac and up to 20 minutes on a slower one, most of it
compiling the window; its counter sits near the end for a while, which is
normal. A build of your own that ends with *NOT SCANNED for security* is fine:
the optional scanner is not installed. **You'll see:**
`/Applications/Dark Army.app`; open it and go on from step 2.

## A day with Dark Army

You decide what gets built. The agents do the work in between, and every step is
on the board.

1. **Write it down.** **+ New card** takes one sentence; **Prepare** turns it
   into a title, a summary and instructions. The card lands in **Prep**.
2. **Plan it.** The **Plan it** button opens a planning session. It asks what it
   needs to, attaches a plan, and the card moves to **Backlog**.
3. **Start it.** **Start** opens an agent in that project with the plan, and the
   card moves to **In progress**. A card with no plan asks you first.
4. **Answer when it asks.** On the Dashboard, the card, the banner or the phone.
5. **Merge it.** The finished card reaches **Done** with a report of what was
   changed and checked. **Review & merge** has a second agent review the change,
   then merges the card's branch. A change that cannot be undone waits for your
   own press. Merging needs a main line: `main`, the branch your remote names as
   default, or, after 0.14.0, the only branch in the project.
6. **Ship it.** **Deploy**, under Done, lists what is merged but not pushed. One
   press reviews it, looks for secrets, commits a numbered release and pushes.

<img src="docs/images/board.png" alt="The board: ideas in Prep, planned cards in Backlog, four cards being built with the time left on each, and finished ones in review or merged." width="880">

Every plan is written in plain words, and you can read it before the work starts:

<img src="docs/images/card.png" alt="A card open on its plan: what it does, the steps to build it and the files it will change, in plain words." width="596">

One agent works in each project at a time; Settings → **Board** → *Agents per
project* raises that to as many as 8, and further cards queue. Related cards
gather under a named epic, and a card can wait for another to finish.

After 0.14.0, planning and building work in any git project without the agent
pack; the pack adds this project's own review and goals.

**For a bigger goal,** type `/goal` in an agent's session. The command comes
with the agent pack (Settings → **Projects** → your project: tick each kind of
app it is, then *Install*). It asks
what done means, the deadline and a budget, and files a goal card. Your Start on that card
lets a pilot plan, start and merge its small steps, one at a time, inside those
limits. The **Autopilot** page shows how far it is.

## Your iPhone

<img src="docs/images/phone.png" alt="Three iPhone screens: the Dashboard, the board with four cards being built and the time left on each, and the chat with the Chief Agent." width="880">

Pair once: Settings → **Devices** → *Pair a device…*, and scan the code. The app
opens with Face ID and has five tabs: Dashboard, Chief, Board, Agents and
Search. You can answer many questions from the notification itself, and a Lock
Screen card and a widget show who is waiting.

At home it talks to the Mac over your Wi-Fi (*Phone access*). Away from home it
goes through a relay you deploy yourself (*Away access*). Both are off until you
switch them on.

The iPhone app is **not on the App Store**. Build it in Xcode with your own Apple
developer team; [ios/README.md](ios/README.md) says how.

## Costs and limits

<img src="docs/images/limits.png" alt="The lower half of the Dashboard: agents working, spend today, how full each limit is, the testing machines and this Mac's last hour." width="854">

- The ring in the menu bar and the dials on the Dashboard show the Claude, Codex
  and Grok usage limits. They turn amber past 75% and red past 90%.
- The Dashboard also shows how busy this Mac was, minute by minute, for the last
  hour.
- **History** is the ledger: what finished runs cost, by day, project and model.
  A cost Dark Army cannot measure says so; it never shows as $0.
- With a second Claude account, Settings → **Accounts** can start the next card
  on whichever account has room. This is off by default.
- Card titles, priorities and **Prepare** use small calls on your own Claude
  account (Haiku).

## Testing Machines

This page is for people who work on Dark Army itself. It lends spare Macs to
Dark Army's own tests, so your main Mac stays free. It needs Dark Army's source
folder and cannot run your projects' tests.

<img src="docs/images/testing-machines.png" alt="The Testing Machines page: two other Macs running tests, with their load, temperature and progress." width="880">

## Safety in brief

- By default every listener is on loopback. What Dark Army itself sends out is in
  SECURITY.md: usage reads, short helper calls to your assistant, the Scout Agent's sources
  once you have visited his page, Dark Army's own code to testing machines you add, and
  anonymous usage counts once you add an analytics key. The agents and anything you deploy use the network as they need to.
- The phone and away doors are off until you switch them on, and every frame
  through them is sealed with a key only your two devices hold.
- Only folders you enrol are watched.
- Building starts from your press: Start, a drag, a card you ticked to start when
  planned, or a goal you started. The Chief Agent and Lead Agents can start
  cards too, once you open them. Settings → **Board** → *Dark Army may start
  sessions* removes starting entirely.
- Some things run by themselves:
  - The **Scout Agent** and the **Delivery Agent** open when you start the Chief
    Agent, say hello in one line and wait.
  - The **Scout Agent's daily reading**, once you have visited his page on the Mac
    (*Read every day* there turns it off). Each day Dark Army reads his sources
    and, when something is new, opens him if he is closed. He writes a brief and
    can start up to ten deeper readings a day, each a card with its own session.
    He files a plan when you ask, or by himself behind a switch that is off.
  - **Chores that only file cards in Prep:** a daily look at your usage numbers
    (when Lead Agents is open and you have set analytics up), a hint about a tool
    server nobody uses, and night maintenance (off until you switch it on).
  - **Short helper calls** on your own account, which name sessions and rank and
    group cards.
  - **Lines typed into sessions in Dark Army's own terminal:** `/compact` when one
    is full, `continue` after a usage limit resets, and news for the Chief Agent
    and his team.

  The switches are in [What runs by itself](docs/reference.md#what-runs-by-itself).
- A phone buzz shows the agent's question and the card's title on your Lock
  Screen and travels through Apple's push service in plaintext.
- The reply channel is the sharp edge, and it is off unless you turn it on.

What each part opens, sends and stores is in [SECURITY.md](SECURITY.md).

## What is new

- **A redesigned Mac window.** One sidebar for every page, and a Dashboard that
  shows the whole team at once.
- **A map of the work.** Cards move from Prep to main on one line, with the
  agents building them, so you see where work waits.
- **The Chief Agent beside every page.** Open his column and talk while you look
  at the board.
- **The Scout Agent, the Delivery Agent and Testing Machines** joined the sidebar.
- **Terminals as a chat.** Every terminal Dark Army hosts reads as a
  conversation; the raw screen is one press away.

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
Army started in its own terminal (and Jump and Close on a Terminal.app window it
opened). A session you started by hand in another app, such as VS Code, is shown
but view-only.

**The board looks wrong after a crash.** Dark Army keeps a checked copy of
the board and settings for each of the last seven days. Quit it, then follow
[docs/backups.md](docs/backups.md) to put a day back.

**It will not quit.** Settings → **This Mac** → *Stop everything…* stops every
Dark Army process at once.

## Updating

Dark Army does not check for new versions. To hear about them, on GitHub press
**Watch → Custom → Releases**. Let your agents finish first. Your cards,
history, settings and paired phone live in `~/.dark-army`, outside the app, so
replacing the app keeps them.

- **Downloaded app:** Settings → **This Mac** → *Quit*, download the new zip,
  drag **Dark Army** into Applications and choose **Replace**. Then allow it
  again, as on the first open.
- **Built from source:** in the clone,

  ```bash
  git pull
  cd host && .venv/bin/pip install -r requirements-dev.txt
  ./build.sh --allow-untagged --install
  ```

  then Settings → **This Mac** → *Restart*.

## Uninstall

Follow this order. Your own status line, if you had one, is saved **only**
inside `~/.dark-army`, and the hooks must go before the scripts they call.

**1. In Dark Army.** If you added other Claude accounts, remove them under
Settings → **Accounts**: that takes Dark Army's lines back out of their
folders (their `CLAUDE_CODE_DISABLE_TERMINAL_TITLE` entry stays; delete it
by hand).

**2. Stop it.** Settings → **This Mac** → *Stop everything…*. This also ends
the terminals Dark Army runs and the agents in them. *Quit* alone leaves
them running.

**3. Give Claude Code its settings back.** First see whether you had a status
line of your own:

```bash
cat ~/.dark-army/statusline-chain     # your old command, if there was one
```

Then edit `~/.claude/settings.json`: set the `statusLine` command to what
that printed (or delete `statusLine` if there is no such file), delete every
hook entry whose command names `dark-army-notify` or `dark-army-shunt`, and
delete `CLAUDE_CODE_DISABLE_TERMINAL_TITLE` under `env`. If a
`settings.json.before-dark-army` sits beside it, that is the file as it was
before Dark Army's first edit, to compare with.

**4. Codex and Grok.** Dark Army writes these even if you never installed Grok
or Codex:

```bash
rm -f ~/.grok/hooks/dark-army.json ~/.grok/rules/dark-army.md
```

In `~/.codex/hooks.json` delete the groups whose command names `dark-army`.
In `~/.codex/config.toml` delete the `terminal_title = []` line that carries a
*managed by* comment, and in `~/.grok/config.toml` the `enabled = false` line
under `[ui.notifications.title]`.

**5. The board server.** Every install registers it under two names:

```bash
claude mcp remove -s user dark-army
claude mcp remove -s user bob
codex mcp remove dark-army-board          # if Codex is installed
codex mcp remove bob-companion-board      # only on a Mac upgraded from an old version
```

**6. The app and its files.** This deletes your board, its cards and all of
Dark Army's history for good; copy `~/.dark-army` elsewhere first if you may
want them again. If you ran `tools/make_signing_identity.sh`, first run
`security delete-keychain ~/.dark-army/signing.keychain-db`.

```bash
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.dark-army.menubar.plist   # an error here is fine
rm -f ~/Library/LaunchAgents/com.dark-army.menubar.plist
rm -rf "/Applications/Dark Army.app"
rm -rf ~/.dark-army ~/Library/Logs/DarkArmy
rm -f ~/.bob-companion                    # an upgraded Mac only: the old name, a link
defaults delete com.bob-companion.panel
rm -f ~/Library/Preferences/com.bob-companion.panel.plist
rm -rf ~/Library/Caches/com.bob-companion.panel ~/Library/HTTPStorages/com.bob-companion.panel
code --uninstall-extension dark-army.dark-army-ide    # only if an older build installed it
```

**7. In your projects,** remove what you do not want to keep: the `.dark-army/`
folder (and an old `.bob-companion/`), its line in `.gitignore`, the card
folders under `.worktrees/` (`git worktree list` shows them), and, if you
installed the agent pack, its files (`git status` and `git log` show them).
A git repository and first commit Dark Army made stay; they are your files'
history. Claude Code and Codex go on trusting the folder.

## Everything else

Every page, setting and optional extra, and how the parts fit together, is in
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
