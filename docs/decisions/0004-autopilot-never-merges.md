# 0004. Autopilot never merges

- **Status:** standing
- **Decided:** 2026-12-05
- **Source:** `plans/2026-12-05-autopilot-goals.md`; `CLAUDE.md` *Universal invariants*; `docs/context-board.md` *Goals and autopilot*

## Decision

In version one, autopilot never merges, pushes or answers a permission
prompt on its own. A goal's pilot files cards and a person presses Review &
merge, or Dark Army presses it only where the invariant in `CLAUDE.md` says
so. Where the plan that built autopilot says the pilot merges each finished
card, this record is the decision that stands; that plan's Iteration log
records "no auto-merge in v1".

## Why

A merge is the point where work becomes part of the product, and a push
leaves the machine. Both are the person's gesture; a standing START for a
goal is bounded by a deadline, a budget and a card cap, none of which is a
review of the change.

## Alternatives rejected

- The pilot merges each finished card (the autopilot plan's body text): not
  built in version one.
- Merging only when every check is green: a green check is not a review.

## Revisit if

The scoped merge tool of `plans/2026-12-05-autopilot-goals.md` (its step 14)
is built, or a goal's own deadline, budget and review rules are shown to make
an unattended merge safer than the person's press.
