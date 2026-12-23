# ship — implement mode, on demand: the two questions that stop a run

Read completely when `references/implement.md` sends a run here; the rules around it are there.

## The spent-budget question (Phase 6.5)

When the implementer reports `partial` with a spent gate budget (three attempts
on one gate, or the same test red on two consecutive attempts — its `LEDGER:`
line says which) **and the confirming run was red or refused, or no fix is written for one** (`gate.sh` gives a
stopped gate one more run when the tree changed since the red one, never
`pytest-full`), **or** a seventh dispatch would be needed, **stop and ask the
person**. Choose the route from the tools actually callable, exactly as Phase 1
states: Claude `AskUserQuestion`; Grok `ask_user_question`; Codex
`request_user_input` where the current collaboration mode permits it, or
`request_user_input_async` where available; otherwise the plain question in the
final response plus `<!-- bob-tldr: <what needs deciding> -->` and "Answer in
the original Codex session". Always the same three options:

This question carries the `Routine` header (`references/common.md`); the
`ESCALATE` question and the stop after failed checks never do. Word it as
`ask: The checks are still red after three tries. What next?` with
`option: Try once more`, `option: Stop here` and `option: Hand it back`: money
or deletion words ("budget", "spend") send it to the person.

- **continue** — one more dispatch and a fresh budget on the spent gate; asked
  again on the next spend.
- **stop** — hand off now with `STATUS: partial`, the card left open, never
  `dark_army_close_card`.
- **hand back** — stop, the card left open, the failing ids listed as the
  **Unchecked:** steps in `## Work done`, and no manual flag (Dark Army takes none).

The message summarises the ledger in plain words — which gate, how many
attempts, which tests are still red — and says the question puts the session
under Needs you until it is answered. Never continue past a spent budget on
your own, and never relabel a retry as a new phase to escape the count.

## The `ESCALATE` question (Phase 6.7)

**An out-of-scope row marked `ESCALATE`** — a FUNC blocker the auditor placed
outside the plan, or a `BLOCK` a Phase 6.8 / 6.9 reviewer marked `In scope:
no` — stops the run and asks the person, through the question route Phase 6.5
states, in five parts: **requirement** (what the plan promised), **expansion**
(what the finding would add), **smallest compliant alternative**,
**consequences** (of fixing here and of not), **recommendation**. Three
options: **fix here** — one implementer dispatch with that finding as `gaps`,
counted against Phase 6.5's six and recorded in the plan's `## Iteration log`,
then rerun affected verification and the checker that raised it (delta mode),
ledger `reason: audit`; **file it** — the Prep card `references/implement.md` (Phase 6.7) describes, and the run continues; **stop** — hand off
with `STATUS: partial`, the card left open. A second `ESCALATE` on the same
theme in a later round is a repeat and goes to **file it** by default, so the
ceiling is not laundered. This is the second question of the run's own, beside
the spent-budget question — Phase 6f's stop after two failed verify cycles is
the third way a run ends on the person — and the same rule applies: never
decide it yourself.
