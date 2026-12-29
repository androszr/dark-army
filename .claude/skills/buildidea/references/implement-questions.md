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

## When something outside the card stops the run

**When:** the plan builds on work that is not on main or not committed there; a
tool, a role or a machine this run needs is missing; the implementer reports
`blocked` because main no longer fits the plan; phone tests cannot start. Not
for a red test, a spent budget, `STILL WAITING` or `STUCK TWICE`, which keep
their own rules.

**What:** leave the work where it is. Call `dark_army_needs_decision`, mark
`routine`, with
`ask: This card cannot go on yet: <what> is not there. Is it there now?` and
`option: Yes, go on` and `option: Go on without it`. Name the missing thing and
where it was looked for. Say that the question may stay open until it is there,
that no run place is held meanwhile, and that closing the terminal ends the
run. Drop the mark when the question touches money, deletion, publishing or
security, or changes what the person asked for.

**Then:** print `## Work done` with
`**Card:** Left open: waiting for <what>`, run the close-out and ask nothing
else in prose.

**On the answer:** look again before believing it. Still missing: park once
more, naming what is missing. There: in a `card/` folder run `git merge main`
on the card branch, as a Fix does; when nothing was built yet, remove
`$SCRATCH/pre-ship-scope.txt`, then `gate.sh snapshot --plan <plan path>`
(`--shared` in a batch); go on from where the run stopped.

**Tool not callable:** ask by the spent-budget question's route and say in the
report that the card keeps its run place.

## When the queue stops a card (Phase 6.5)

The test queue counts each card's runs (`docs/machine-load.md`, *A card's run
allowance*). Three cases, none of which is a fix round.

**Runs used up** (`CARD RUNS USED`). Ask with `dark_army_needs_decision`,
mark `routine`, so the card's Lead Agent answers:
`ask: This card has used up its test runs and <what> is still red. What next?`
with `option: Add 5 runs`, `option: Stop here` and
`option: Split the rest into a new card`. Say in the message what the runs went
on, and record the answer yourself in the Lead's words. **Add** is followed, in
the card's folder, by
`python3 tools/suite_lock.py --grant 5 --by lead --reason "<why>"` (1 to 5
runs; `--by person` when the person said it; a reason is required), then the
run goes on. **Stop** and **split** hand off with `STATUS: partial`, the card
left open. The exact whole-suite command on finished code still starts without
any of this.

**Stuck twice** (`STUCK TWICE ON THIS CARD`). The fault is in the tools: do not
look for its cause in this card. Call `dark_army_report_papercut` once, naming
the last test in each log, and hand off with `STATUS: partial`, the card left
open. No question. When the last test shows the hang is the card's own, the
Lead adds runs, which clears the stop.

**The test line is slow** (`STILL WAITING`). No papercut and no question:
`STATUS: partial`, `**Card:** Left open: still waiting for the test line;
nothing is wrong with the change.`

**Phone tests cannot start** (the run is refused or there is no iPhone). One
papercut, no checker is spawned, `STATUS: partial`, and
`**Card:** Left open: the phone tests cannot run here: <why>`, then park it
as above.
