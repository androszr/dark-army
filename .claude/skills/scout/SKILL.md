---
name: scout
description: Investigate or scout a question about Dark Army and write a
  report — never code, never a plan. Writes scout/<YYYY-MM-DD>-<slug>/report.md
  with a checked answer block, attaches it to the board card and closes the
  card. Use when the user says /scout (or its alias /buildidea scout), or asks to
  investigate or scout a question and write a report.
---

# Scout

`/scout <brief>` — investigate, write a report, attach it to this card,
close the card with the report's path in the note, and stop.
`/buildidea scout <brief>` is an alias for this skill.

## At load

Claude Code fills these in as the skill opens, so Phase S0's checks and the
opening banner cost no turn:

- Branch: !`git rev-parse --abbrev-ref HEAD 2>/dev/null | head -n 1`
- Checkout: !`git rev-parse --show-toplevel 2>/dev/null | head -n 1`
- Present: !`ls -1d ${CLAUDE_SKILL_DIR}/../../../CLAUDE.md ${CLAUDE_SKILL_DIR}/../../../host/.venv/bin/pytest 2>/dev/null | head -n 2`
- Swift: !`which swift 2>/dev/null | head -n 1`
- Opening banner, to paste verbatim as a fenced block:

!`cat ${CLAUDE_SKILL_DIR}/../buildidea/banners/intro.txt 2>/dev/null | head -n 30`

A line here that still shows its command, shows a bracketed note instead
of a value, or is empty was not filled in at load: run that check yourself.
A file missing from *Present* means it was not found from this skill's
checkout; confirm it before stopping.

**This file is the adapter; the workflow is `references/scout.md` beside
it.** Read that reference **completely** before doing anything, then follow
it. It borrows two rules from the buildidea skill and names that file by path
when it does. The report's checker is `scout_check.py` beside this file:
`python3 .claude/skills/scout/scout_check.py <report>` prints `ok` or what
is wrong.

No plan, no `bc-planner`, no implementation. The board tools it uses are
`dark_army_attach_report` then `dark_army_close_card`. Promote — turning
the report into a build card — is the person's.
