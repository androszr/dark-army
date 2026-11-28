---
name: scout
description: Investigate or scout a question and write a report — never
  code, never a plan. Writes scout/<YYYY-MM-DD>-<slug>/report.md with a
  checked answer block, attaches it to Dark Army's board card and closes the
  card. Use when the user says /scout (or its alias /buildidea scout), or asks to
  investigate or scout a question and write a report.
---

# Scout

`/scout <brief>` — investigate, write a report, attach it to this card,
close the card with the report's path in the note, and stop.
`/buildidea scout <brief>` is an alias for this skill.

**This file is the adapter; the workflow is `references/scout.md` beside
it.** Read that reference **completely** before doing anything, then follow
it. It borrows two rules from the buildidea skill and names that file by path
when it does. The report's checker is `scout_check.py` beside this file:
`python3 .claude/skills/scout/scout_check.py <report>` prints `ok` or what
is wrong.

No plan, no planner, no implementation. The board tools it uses are
`dark_army_attach_report` then `dark_army_close_card`. Promote — turning
the report into a build card — is the person's. A session started before
the rename carries the same verbs as `bob_*`; a session keeps the tool list
it was born with.
