# ship — implement mode, on demand: several cards in one session

Read completely when `references/implement.md` sends a run here; the rules around it are there.

## Batch: several cards in one session

Entered when the prompt's first line begins `/buildidea batch: implement` — Dark
Army's START n TOGETHER on several planned Backlog cards. The prompt lists
`## Card k of n — <title>` blocks, each with a `Card id:` and a `Plan:`
line. Dark Army binds this session to one card at a time: card 1 at the
start, each next card when you call `dark_army_next_card`. For each card, in
order, one at a time:

1. `SCRATCH=<run scratch>/card-<k>`, then Phase 6 → 7b on that card's plan
   **exactly as a single run**: its own `gate.sh snapshot --plan <plan path> --shared` baseline (so card
   k's work is pre-existing to card k+1's review), its own six-dispatch
   ledger, lane, panel and check file.
2. Print that card's `## Work done` **first** — Dark Army records it as
   that card's report when you move on — then close as Phase 7b says:
   `dark_army_close_card`, then commit that card's work on the batch's
   branch (Phase 7), then set its plan's Status line to `implemented` at its `plan_path` (Phase 7), then `dark_army_next_card`.
3. A run that stops short (a spent budget answered `stop`, `hand back`, a
   missing role, an `ESCALATE` answered `stop`) prints its report with
   `**Card:** Left open: …`, leaves that card unclosed and still calls
   `dark_army_next_card`; Dark Army leaves it as ended work for a person. A
   card you left stays left: never close it later.
4. Run `close-out.sh` bare with that card's scratch. Never start card
   k+1's implementer before card k's close or next call.

`dark_army_next_card` answers with the next card's title and plan, or says
the batch is finished; refused right after the start, wait a few seconds and
retry once. The batch shares one branch and one worktree, and each card
commits on it; never commit anywhere else, and never push, install or
release. End with one summary
naming every card and the column it actually landed in, then, as the very
last act, run `SCRATCH="$SCRATCH" bash .claude/skills/buildidea/close-out.sh --done`:
it closes the terminal only when every card of the batch is in Done.
