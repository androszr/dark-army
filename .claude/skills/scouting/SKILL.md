---
name: scouting
description: Read an article link and Dark Army's current state, then write a
  ranked list of ideas Dark Army could borrow, as scout/<date>-scouting-<slug>/
  findings.json plus a report. Never code, never a plan. Use when the user says
  /scouting <url>, or a scout card's brief names this skill.
---

# Scouting

`/scouting <url>` — read the page, learn Dark Army's current state, write a
ranked list of ideas (`findings.json`) and a readable `report.md` beside it,
check both, and on a card's run attach the report and close the card.

**This file is the adapter; the workflow is `references/scouting.md` beside
it.** Read that reference **completely** before doing anything, then follow
it. The list's checker is `scouting_check.py` beside this file:
`python3 .claude/skills/scouting/scouting_check.py <findings.json>` prints
`ok` or one problem per line. The report's checker is
`python3 .claude/skills/scout/scout_check.py <report.md>`.

A YouTube link is watched, not fetched: `youtube_read.py` beside this file
downloads the video, transcribes its voice on this Mac, cuts its key
frames and reads their words on this Mac into `slides.md`; the run reads the
transcript and `slides.md`, opens every frame the manifest's `look_frames`
lists (at most 48) and writes `research/watch.md` — frames opened and a
said / shown / Dark Army section per chapter — before any idea (the
reference's *Phase 1V*; the checker refuses a run without it).

Read for the big picture first (the reference's *Phase 1B*): the source's
bet, what using it feels like and where Dark Army stands, written as the
file's `inspiration`, with at least one `direction` idea beside the
`feature` and `polish` ones. Never drop the source's central idea because
Dark Army has nothing like it — that is the gap.

Write a shortlist, not an inventory: 3 to 6 ideas (10 for a repository), at
most two `high`, one idea per card, and every idea's `today` line naming what
Dark Army does now at a `path:line` you read, and no premise left "not
checked" under the report's Open questions — the checker refuses the rest.

No plan, no implementation. Turning ideas into cards is the person's, from
the Scouting page's Create plans.
