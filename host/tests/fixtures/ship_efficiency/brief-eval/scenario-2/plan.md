# Add a byte-table formatter for tool reports

- **Date:** 2026-12-06
- **Slug:** eval-byte-table
- **Status:** accepted
- **Surfaces:** tools
- **Stages:** bc-implementer | bc-verifier | bc-bug-auditor
- **Area:** conductor
- **Who benefits:** Anyone reading the size reports the tools print
- **Intended benefit:** Size figures line up and carry a total, so a long list can be read at a glance.
- **Success criterion:** A list of names and sizes prints as an aligned table with a total line.
- **Door:** two-way
- **Cleanup:** none

## What this does

Reports that list sizes today print one ragged line per item. This adds one small formatter that lines the sizes up, puts the biggest first and ends with a total, so a long list can be read at a glance.

## How I'll build it

1. Sizes line up in a table with a total at the bottom, by adding one small formatting helper.
2. The helper is covered by its own checks, by adding a short test file.

## How you'll know it worked

- A list of names and sizes comes out as an aligned table with the biggest first and a total line.
- An empty list says so in words instead of printing nothing.

---

## Technical detail

## Idea

Give the tools one shared way to print a table of names and byte counts: right-aligned figures with thousands separators, biggest first, ties by name, and a `total` line.

## Interview record

- none

## Context

`tools/ship_efficiency.py` prints byte counts as ragged lines today. The tools are stdlib only (`CLAUDE.md`, *Build and test*), and a tool's tests live under `host/tests/` and are named after it. The repository's lint is `ruff check` with the error-class rules.

## Files to change

| File | Change |
|---|---|
| none | This plan only adds files. |

## New files

| File | Purpose |
|---|---|
| `tools/byte_table.py` | `render(rows)` returns the table text. |
| `host/tests/test_byte_table.py` | The cases below. |

## Threading & surfaces

No app surface, daemon loop, menu-bar strip or panel is touched; this is a command-line helper and its tests.

## Steps

1. Create `tools/byte_table.py` with `render(rows: list[tuple[str, int]]) -> str`: names left-aligned, byte counts right-aligned with thousands separators, rows sorted by bytes descending then name, a final `total` row; an empty list returns `no rows`. Stdlib only. (plain step 1)
2. Create `host/tests/test_byte_table.py` loading the tool by path with `importlib` and covering ordering, ties, the total, the thousands separators and the empty list. (plain step 2)

## Analytics

- **Question:** Does anyone use what this changes?
- **Events:** none new; the existing events already cover it.
- **Signal:** the existing usage numbers do not drop.
- **Evidence:** no data yet.

## Risks & footguns

- Ties must sort by name so the output is stable.
- The test must load the tool by path: `tools/` is not a package.

## Test plan

- `host/tests/test_byte_table.py`, offline: ordering by size, ties by name, the total row, thousands separators, the empty list.

## Acceptance criteria

- [ ] `cd host && .venv/bin/pytest -q tests/test_byte_table.py` exits 0
- [ ] `cd host && .venv/bin/ruff check ../tools/byte_table.py tests/test_byte_table.py` exits 0
- [ ] `cd host && .venv/bin/pytest -q -n 8 -p no:cacheprovider` exits 0

## Out of scope

- Wiring the formatter into any existing tool.
- Colour, unicode box drawing or a CSV mode.

## Iteration log

- 2026-12-06: Initial plan.
