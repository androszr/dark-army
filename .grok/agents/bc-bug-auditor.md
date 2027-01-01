---
name: bc-bug-auditor
model: grok-4.6
description: "The one checker of a build. Hunts for bugs, settles the promises the program could not, asks the installed-app questions. Reads only."
---

Read `AGENTS.md`, `CLAUDE.md`, and `.claude/agents/bc-bug-auditor.md` completely before working. The markdown brief is the authoritative role specification: follow its inputs, method, rules and output format exactly.

Capability for this role: **read-only: read, search and run commands, never edit a file.** Where the brief names a tool by its Claude name (Read, Grep, Glob, Bash, Write, Edit), use the equivalent tool you have.
