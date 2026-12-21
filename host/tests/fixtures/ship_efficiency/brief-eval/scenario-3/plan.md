# Add a line-budget checker for tool reports

- **Date:** 2026-12-06
- **Slug:** eval-line-budget
- **Status:** accepted
- **Surfaces:** tools
- **Stages:** bc-implementer | bc-verifier | bc-bug-auditor
- **Area:** conductor
- **Who benefits:** Anyone keeping a source file under its agreed length
- **Intended benefit:** A file that has outgrown its line budget is named before review, not after.
- **Success criterion:** Given each file's line count and a budget, the checker names the files over it.
- **Door:** two-way
- **Cleanup:** none

## What this does

Files that grow past their agreed length are noticed late today. This adds a small checker that takes each file's line count and one budget and names the files that are over it, and it refuses a nonsense budget.

## How I'll build it

1. Files over budget are named, by adding one small checking helper.
2. A nonsense budget is refused, and each behaviour has its own check in a new test file.

## How you'll know it worked

- Files over the budget are named in a stable order.
- A file exactly at the budget is not named.
- A negative budget is refused with an error.

---

## Technical detail

## Idea

A checker that is given `{name: line_count}` and a budget and returns the names strictly over it, sorted; a negative budget is a `ValueError`.

## Interview record

- none

## Context

Stdlib-only tools live under `tools/` and are tested from `host/tests/` by loading them by path. The repository's lint is `ruff check` with the error-class rules.

## Files to change

| File | Change |
|---|---|
| none | This plan only adds files. |

## New files

| File | Purpose |
|---|---|
| `tools/line_budget.py` | `check_budget(counts, budget)` returns the names over budget. |
| `host/tests/test_line_budget.py` | Four cases: over budget, exactly at budget, empty counts, a negative budget. |

## Threading & surfaces

No app surface, daemon loop, menu-bar strip or panel is touched; this is a command-line helper and its tests.

## Steps

1. Create `tools/line_budget.py` with `check_budget(counts: dict[str, int], budget: int) -> list[str]`: the names whose count is strictly greater than `budget`, sorted; a negative `budget` raises `ValueError`. (plain step 1)
2. Create `host/tests/test_line_budget.py` with exactly these cases: `test_lists_names_over_budget`, `test_a_name_exactly_at_budget_is_not_over`, `test_empty_counts_is_empty` and `test_rejects_negative_budget`. (plain step 2)

## Analytics

- **Question:** Does anyone use what this changes?
- **Events:** none new; the existing events already cover it.
- **Signal:** the existing usage numbers do not drop.
- **Evidence:** no data yet.

## Risks & footguns

- The comparison is strict: a file exactly at the budget is fine.
- Sort the result so two runs print the same list.

## Test plan

- `host/tests/test_line_budget.py`, offline: the four cases named in step 2.

## Acceptance criteria

- [ ] `cd host && .venv/bin/pytest -q tests/test_line_budget.py` exits 0
- [ ] `grep -c 'def test_rejects_negative_budget' host/tests/test_line_budget.py` prints 1
- [ ] `cd host && .venv/bin/ruff check ../tools/line_budget.py tests/test_line_budget.py` exits 0

## Out of scope

- Counting lines of real files; the checker takes counts it is given.
- Wiring it into CI.

## Iteration log

- 2026-12-06: Initial plan.
