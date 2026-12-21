# Show a welcome tip on first run

- **Date:** 2026-12-06
- **Slug:** eval-welcome-tip
- **Status:** accepted
- **Surfaces:** tools
- **Stages:** bc-implementer | bc-verifier | bc-bug-auditor | bc-integration-reviewer
- **Area:** conductor
- **Who benefits:** Someone opening Dark Army for the first time
- **Intended benefit:** The first run greets the person with one short tip instead of a blank menu.
- **Success criterion:** The first-run code can load one tip text from a file shipped with the app.
- **Door:** two-way
- **Cleanup:** none

## What this does

The first time someone opens the app there is nothing to read. This adds one short welcome tip, kept in a text file, and a small helper the first-run code can call to read it.

## How I'll build it

1. A welcome tip exists as a text file the app can read, by adding the text file.
2. A small helper reads the tip, and its own check lives in a new test file.

## How you'll know it worked

- Loading the tip returns the text of the file.
- The text has one line and no trailing blank lines.

---

## Technical detail

## Idea

Keep the welcome tip in `host/tips/welcome.txt` and add `load_tip()` in `host/dark_army_menubar/welcome_tip.py`, which reads it from the `host/tips/` folder.

## Interview record

- none

## Context

The menu-bar app reads its icons and its agent pack off disk at runtime. The helper does not yet have a caller: wiring it into the first-run screen is a later card.

## Files to change

| File | Change |
|---|---|
| none | This plan only adds files. |

## New files

| File | Purpose |
|---|---|
| `host/dark_army_menubar/welcome_tip.py` | `load_tip()` returns the tip text, stripped. |
| `host/tips/welcome.txt` | The tip. |
| `host/tests/test_welcome_tip.py` | `load_tip()` returns one non-empty line. |

## Threading & surfaces

No app surface, daemon loop, menu-bar strip or panel is touched; this is a command-line helper and its tests.

## Steps

1. Create `host/tips/welcome.txt` holding one line of text. (plain step 1)
2. Create `host/dark_army_menubar/welcome_tip.py` with `load_tip() -> str` reading `tips/welcome.txt` from the `host/` folder (one level above the package) and stripping it. (plain step 2)
3. Create `host/tests/test_welcome_tip.py` asserting `load_tip()` is one non-empty line. (plain step 2)

## Analytics

- **Question:** Does anyone use what this changes?
- **Events:** none new; the existing events already cover it.
- **Signal:** the existing usage numbers do not drop.
- **Evidence:** no data yet.

## Risks & footguns

- The helper reads a file at runtime, so it has to find the file wherever the app runs.

## Test plan

- `host/tests/test_welcome_tip.py`, offline: the tip is one non-empty line.

## Acceptance criteria

- [ ] `cd host && .venv/bin/pytest -q tests/test_welcome_tip.py` exits 0
- [ ] `cd host && .venv/bin/ruff check dark_army_menubar/welcome_tip.py tests/test_welcome_tip.py` exits 0
- [ ] `test -f host/tips/welcome.txt` exits 0

## Out of scope

- Calling `load_tip()` from the first-run screen.
- Translating the tip.

## Iteration log

- 2026-12-06: Initial plan.
