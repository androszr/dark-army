# Add a fleet cost total for tool reports

- **Date:** 2026-12-06
- **Slug:** eval-fleet-cost
- **Status:** accepted
- **Surfaces:** tools
- **Stages:** bc-implementer | bc-verifier | bc-bug-auditor
- **Area:** conductor
- **Who benefits:** Anyone reading what the agent fleet cost for a run
- **Intended benefit:** One total and one summary line say what a set of runs cost.
- **Success criterion:** A list of run rows gives one total and one summary line.
- **Door:** two-way
- **Cleanup:** none

## What this does

A set of runs each report a cost, and nobody adds them up today. This adds a helper that totals the costs of a list of runs and a helper that prints the total as one summary line.

## How I'll build it

1. A list of runs gives one total cost, by adding a small totalling helper.
2. The total prints as one summary line, and each helper has its own checks in a new test file.

## How you'll know it worked

- The total of a list of runs with costs is their sum.
- The summary line shows the total in dollars with two decimals.

---

## Technical detail

## Idea

`total_cost(rows)` sums the `cost` field of each run row, and `cost_summary(rows)` returns the one-line text `$<total> across <n> runs`.

## Interview record

- none

## Context

A run row is a dict. Its `cost` is a number of dollars, or `None` when the provider reported no cost for that run (`docs/ship-efficiency.md`, *Money*). Stdlib-only tools live under `tools/` and are tested from `host/tests/` by loading them by path.

## Files to change

| File | Change |
|---|---|
| none | This plan only adds files. |

## New files

| File | Purpose |
|---|---|
| `tools/fleet_cost.py` | `total_cost(rows)` and `cost_summary(rows)`. |
| `host/tests/test_fleet_cost.py` | Cases for both helpers. |

## Threading & surfaces

No app surface, daemon loop, menu-bar strip or panel is touched; this is a command-line helper and its tests.

## Steps

1. Create `tools/fleet_cost.py` with `total_cost(rows: list[dict]) -> float`, the sum of the rows' `cost`, and `cost_summary(rows: list[dict]) -> str` returning `$<total with two decimals> across <n> runs`. (plain step 1)
2. Create `host/tests/test_fleet_cost.py` covering the total of three costed rows, the summary text and an empty list. (plain step 2)

## Analytics

- **Question:** Does anyone use what this changes?
- **Events:** none new; the existing events already cover it.
- **Signal:** the existing usage numbers do not drop.
- **Evidence:** no data yet.

## Risks & footguns

- Money is formatted with two decimals, never with float noise.

## Test plan

- `host/tests/test_fleet_cost.py`, offline: the total of costed rows, the summary text, the empty list.

## Acceptance criteria

- [ ] `cd host && .venv/bin/pytest -q tests/test_fleet_cost.py` exits 0
- [ ] `grep -c 'def total_cost' tools/fleet_cost.py` prints 1
- [ ] `cd host && .venv/bin/ruff check ../tools/fleet_cost.py tests/test_fleet_cost.py` exits 0

## Out of scope

- Reading costs from any ledger; the helpers take rows they are given.
- Currencies other than dollars.

## Iteration log

- 2026-12-06: Initial plan.
