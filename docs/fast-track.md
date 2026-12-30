# Fast track

One Lead Agents tab plans, makes and commits a small change on main in one run.
No Review & merge press is needed and nothing is pushed. Large or risky changes
keep the full route with every check it has. The pure rules are
`host/dark_army_daemon/fast_track.py`; the run is
`host/dark_army_daemon/daemon_fast_track.py`; the tool is
`dark_army_fast_track` (`start`, `land`, `stop`, `take_back`).

## Who may use it

- The switch **Fast track: a Lead makes small changes on main** (Settings,
  preference `fast_track`) is off until the person turns it on. It is the
  person's alone: a hand-off cannot press it and a setting ask cannot propose
  it. It also needs session starting to be allowed.
- Only a Lead Agents tab on Claude, proved by the channel's secret. Never the
  Chief Agent, a Support Agents tab or a card session.
- A start needs the person's own request typed into that tab (a prompt counted
  that is the latest one there), or a card the tab was handed, with their words
  quoted in `persons_word`. Another session's message
  (`peer_prompt`) is not the person's either. A line Dark Army types or pushes into the tab, and
  the line it starts a tab with, is not the person's, and nothing is known
  after a restart: they type again. Nor is anything the paired bot sends; after
  its raw keys only the person's own Enter counts again (`_fast_bot_keys`).
- One run per tab and one per project; Dark Army's own checkout only, with its
  landing check.
- The card is in Prep or Backlog and free: not queued, running, refining, a
  goal, a scout, a goal's child or waiting on another card. A card that has
  already landed a fast track takes no second one that day, or ever while that
  one can still be taken back.

## What is small

| Limit | Value |
|---|---|
| Product files | 5 |
| Changed product lines | 150 |
| Changed lines in all, tests and docs included | 500 |
| Fast commits in a project in 24 hours | 6 |
| Declared files at start | 12 |
| Plan | 1,200 characters |

Fast changes to the same file within 24 hours are added together against the
limits. The area is the `fast_track` block of `docs/agent-context.json`
(`allow`, `never`, `limits`): screens, their tests and their docs. Outside it
are the iPhone widget, whose folder takes a security review on the full route,
and the files that hold keys, tokens, the sealed connection, the panel's
command input, the Settings presses and the tests that pin them. The map may
only narrow. `ALWAYS_NEVER` in code wins over it (rules, agent briefs, tools,
workflows, build and lint configuration, the map itself), and its limits may
only lower the code's. A missing or damaged map refuses everything.

It pays for a new test like any change (`docs/test-budget.md`), and as it may
remove none, it can only add checks to a test that exists.

A finished change is also refused for a deleted, renamed, binary, linked or
mode-changed file, a removed or skipped test, and a product line carrying one
of `gate.sh`'s integration, sending or security words; a test or doc line with a
security word is refused too, as `gate.sh` reads the whole patch (held equal by
`test_fast_track.py`).

## The run

1. **start**: the declared files are judged by path. The card moves to In
   progress with no session of its own, its folder is prepared and the Lead is
   told where. Start, Refine, move, reset and delete refuse a card on a
   fast track.
2. **working**: the Lead edits only in the card's folder, runs the covering
   tests and commits on the card's branch, never on main. The work clock is 20
   minutes; checks and waiting do not count against it.
3. **land**: the folder is clean and the branch has a commit. Dark Army waits,
   up to 30 minutes, for a rebuild, a deploy or another merge of the project.
4. **checking**: the change is judged, trial-merged with main and written as
   one single-parent commit (`Card:`, `Fast-Track: yes`, `Review: ship`,
   `Checked-Tree:`). Side by side: the landing check with
   `DARK_ARMY_CHECK_SCOPE=fast` (the touched tests; the iPhone suite whenever
   `ios/` changed, red on a Mac with no simulator) and a fresh Claude reader
   whose built-in tools are Read, Grep and Glob, whose `VERDICT:` counts only from
   the session bound to that check and that commit. If main moved, the commit
   is built and checked again, at most twice. Both the tests and the reader
   count only if the folder is still on that commit with nothing changed, and a
   new commit on the card's branch stops the landing with the branch and folder
   kept.
5. **landing**: main moves by the merge gate with no carry, and the switches,
   the card and any deploy or rebuild are read again with nothing awaited
   before the move. Any clash with unsaved work, including an untracked or
   ignored file at an added path, refuses with the checkout untouched.
6. **landed**: the card is in Done, marked merged, its folder released.

A failed test run or a reader's STOP allows one more hand-in. A run that proved
nothing (test queue busy, reader unavailable) does not count. Anything else, or
a second failure, sends the card back to Prep with the reason, the figures and
the work kept on its branch.

The person's quoted word on a start or a take back goes to the diary, and a
start's is also kept in the owner-only record (`fast-tracks.json`). It never
reaches the card's thread or analytics.

## Stop, take back, restart

`stop` ends the tab's own run with the work kept. `take_back`, on the person's
typed request, or their quoted word under a hand-off covering that card, adds one commit that reverses a landed fast
track: it is checked the same way, without a reader, and is refused with the
files named on a conflict or unsaved edits. It works while the fast track
switch is off, not while session starting is.

Main moves first; the record stays open until the card is Done, so a restart or
a refused card update is finished later and never sends the card back.

The record is `~/.dark-army/fast-tracks.json` (owner only). After a restart a
run being prepared is prepared again, a working run keeps its clock, a check
is handed in again, and a landing is finished if main already holds the commit.
A tab that has been gone for two minutes sends its card back.

## What it does not prevent

- A Lead with an ordinary shell can still commit on main by hand, as before
  this existed. Its brief forbids it; nothing here enforces it.
- A program running as the same user could imitate a session or a reader, as
  it could for Review & merge.
- An edit made in the card's folder and undone again while the tests run would
  pass: the folder is looked at before and after, not throughout.
- The check for weakened tests counts assertions: replacing one with
  `assert True` passes it, and only the reader stands there.
- The reader keeps any other MCP server the person has set up; those ask
  before they act.
- The judge reads paths, lines and words, not meaning. A small screen change
  can still be wrong: that is what `take_back` is for.
