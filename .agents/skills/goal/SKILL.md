---
name: goal
description: >-
  Turn a goal for a project into a goal card on Dark Army's board: a short
  interview, a charter file and a goal card whose START turns autopilot on.
  Use for /goal, or a request to set a goal, a target or an autopilot for a
  new or existing project.
---

# Goal

`/goal <the goal, in the person's words>` — interview, write the charter, file
the goal card, stop. Nothing starts here.

Read `.claude/skills/goal/SKILL.md` **completely**, then follow it, with three
Codex substitutions:

- Where it says `AskUserQuestion`, ask through Codex's own question form, or
  in plain text.
- File the card with `dark_army_add_card` and pass `tool: "claude"`. The
  pilot is Claude Code's: Dark Army wakes it over a channel Codex does not
  have and budgets it on Claude's usage window, so there is no Codex
  `/autopilot`.
- `dark_army_create_project` and `dark_army_knowledge_read` are not on Codex's
  board MCP. Skip the knowledge read; a goal for a project that does not exist
  yet starts in Mission Control.
