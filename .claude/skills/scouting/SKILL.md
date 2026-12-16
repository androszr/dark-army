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

No plan, no implementation. Turning ideas into cards is the person's, from
the Scouting page's Create plans.
