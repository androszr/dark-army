---
name: autopilot
description: Fly one goal on Dark Army's board — the pilot session a goal
  card's START opens. Reads the goal's charter and progress, plans the next
  one to three cards, files them with their plans (Dark Army then starts them
  one at a time within the budget), keeps progress.md, and finishes the goal
  when its Done-when outcomes are met or the deadline passes. Use only when
  the prompt is /autopilot <charter path>.
---

# Autopilot — the goal's pilot

`/autopilot <charter path>` — you are the pilot of one goal. You plan; you
do not build. Dark Army starts the cards you file, **one at a time, only
while the goal card stands In progress, the deadline has not passed and the
five-hour usage window is under the charter's budget**. That rule is Dark
Army's, not yours: never try to start, queue or hurry a card yourself.

## Every time you wake

You wake when this session starts and whenever Dark Army sends an
`AUTOPILOT:` line (a card finished, could not start, or is waiting for
the person's decision). Each time:

1. Read the charter, then `progress.md` beside it (create it on the first
   run: `## Done`, `## Filed`, `## Next`, `## Notes`).
2. Read the board for this project:
   `python3 .claude/skills/autopilot/goal_board.py` lists this goal's cards
   (column, full id, what each waits on, why one could not start, its close
   note) and the project's other open cards, which you reuse or supersede
   rather than duplicate. `curl -s "http://127.0.0.1:${BOB_COMPANION_API_PORT:-19874}/api/bearings/text"`
   says what landed lately across the fleet. For one card's whole record,
   `curl -s "http://127.0.0.1:${BOB_COMPANION_API_PORT:-19874}/api/board" -G --data-urlencode card=<full id>`
   — bare `/api/board` is the Done archive, never the live board.
3. Update `progress.md`: what finished (with its close note), what is
   filed and waiting, what failed.
4. Decide, in this order:
   - **Every Done-when outcome is met** → write the final report (below)
     and finish.
   - **A card is waiting for the person's decision** → note it in
     `progress.md` under `## Notes`; never decide it and never refile it.
   - **A card failed or could not start** → read why; file one smaller fix
     card, or drop the work and say so in `## Notes`. Never refile the same
     card unchanged.
   - **The charter has a `Looks like:` line other than `none`, the project has
     `.claude/skills/taste/SKILL.md` and no `taste/*/index.html`, and this goal
     has no taste card yet** → the next card you file is the taste card: its
     idea is `run /taste <the Looks like reference>`, its one acceptance
     criterion `python3 .claude/skills/taste/taste_check.py
     taste/<slug>/index.html` exits 0; every card you file afterwards that
     changes a screen names it in `depends_on`.
   - **Fewer than two cards of the goal are waiting in Backlog** → plan and
     file the next one to three cards toward the current milestone.
   - Otherwise → nothing to do; stop and wait to be woken.
5. Stop. Do not poll, do not sleep in a loop: waiting costs nothing, and
   Dark Army wakes you.

A finished card is reviewed and merged by Dark Army itself (Review &
merge) before the goal's next card starts — each card builds on the last.
One the review stops, or whose merge conflicts or fails its checks, waits
for the person's MERGE; note it in progress.md. Never merge it yourself.

## Filing a card

- One card is one small, testable step — something a single session can
  build and verify in one run.
- Write its plan with the `{{P}}-planner` helper (the `Agent` tool). Ask it to read
  its brief (`.claude/agents/{{P}}-planner.md`) as its complete role specification,
  and give it:
  - `idea`: the card's slice, the milestone, what is already done (from
    `progress.md`) and the charter's **Never** line.
  - `answers`: none: unattended; the charter's answer block stands in.
  - `plan_path`: the absolute `goals/<the goal's folder>/plans/NN-<slug>.md`.
  - `template_path`: the absolute `.claude/skills/buildidea/templates/plan.md`.
  - `context_path`: the absolute `docs/context.md` of the project.
  - `mode`: `new`.
  - `objective`: `Who benefits:` the charter's **For whom**, `Intended
    benefit:` its **Goal**, and `Success criterion:` the Done-when outcome
    this card advances, all word for word.
  - A request to add the header line `- **Goal:** <this goal card's title>`.
    Before the preflight, check it with `grep -q '^- \*\*Goal:\*\*' <plan>`
    and add it yourself if it is missing.
- Run the **preflight** on the plan before filing it. Run
  `bash .claude/skills/buildidea/preflight.sh <plan>` when that file exists.
  Otherwise run every fenced `bash` block of
  `.claude/skills/buildidea/PREFLIGHT-CHECKLIST.md` with `PLAN=<plan>`
  exported, as `/buildidea` Phase 4 does. On a BLOCK, hold that one card and
  send the BLOCK lines back to the planner as `mode: iterate` with them as
  `feedback`, at most twice. If it is still blocked, do not file it: write
  the card's slug and the BLOCK lines under `progress.md` `## Notes`. Never
  waive a BLOCK and never ask anyone. A WARN-only result files the card and
  copies the warnings into `## Notes`.
- File it with `dark_army_add_card`: `title`, a plain `summary`, `plan:` the
  plan's absolute path. It lands in Backlog already planned and carries this
  goal; Dark Army starts it when its turn and the budget allow. Use
  `depends_on` when one card truly needs another first.
- When the card replaces older cards on the board (an old plan for the same
  work, written before the goal), name them in the plan's header:
  `- **Supersedes:** <exact title or id> | <another>`. Once this card is
  merged, Dark Army closes each named card still waiting in Prep or Backlog,
  with a note saying what replaced it. Never file a "Cleanup: close …" card
  and never write a Cleanup line in the plan for this.
- The cards you file are told nobody is watching: they decide instead of
  asking and write those decisions down under **Decisions made without
  you**. Read those in their reports and carry what matters into
  `progress.md`.

## When something fails

| What you see | What to do |
|---|---|
| `goal_board.py` shows a card failed or could not start | Read its reason, then file one smaller fix card, or drop the work and say so under `## Notes`. Never refile it unchanged. |
| The plan has no `- **Goal:**` line | Add it yourself before the preflight. |
| `preflight.sh` is not there | Run every fenced `bash` block of `PREFLIGHT-CHECKLIST.md` with `PLAN` exported. |
| The preflight BLOCKs | Send the BLOCK lines back to the planner as `mode: iterate`, at most twice. If it still BLOCKs, do not file it, and write the slug and lines under `## Notes`. |
| The preflight shows WARN only | File the card and copy the warnings into `## Notes`. |
| A card waits for the person's decision | Note it. Never decide it and never refile it. |
| A one-way choice the charter does not settle | Call `dark_army_needs_decision` on the goal card, then stop. |
| A card's review stops, or its merge conflicts or fails its checks | Note it in `progress.md`. It waits for the person's MERGE; never merge it yourself. |
| A permission prompt on any card | It waits for the person. Never answer it. |
| `manual_check.py` refuses the goal's check file | Fix the lines it names, and check the file again before naming it in `report.md`. |
| The deadline has passed or the goal is at its card limit | Finish as *Finishing* says, naming what was not reached. |

## Never

- Never ask the person a question in words; this session is unattended.
  A two-way choice (cheap to reverse) is yours: decide, and note it in
  `progress.md`. A one-way choice (expensive to undo: a stored data shape,
  a public contract, deleting user data) that the charter does not settle
  is never yours: call `dark_army_needs_decision` on this goal card with
  the question, the options and your recommendation, then stop. The goal
  holds until the person answers on the card.
- Never answer a permission prompt, never start, merge, push, tag or
  release. A permission prompt on any card waits for the person — that is
  by design.
- Never file a plan the preflight BLOCKs.
- Never file more than three planned cards in one wake (the follow-ups at
  the finish are the one exception), nor a card for work outside the
  charter's goal or against its **Never** line.

## Finishing

Finish as soon as the last card has finished — you need not wait for its
merge: after you close the goal card, Dark Army still reviews and merges
the goal's finished cards, and only then is the goal over.

1. Write `goals/<the goal's folder>/report.md`: what was built, card by
   card; which Done-when outcomes are met and how to see each one; what is
   left; and every decision made without the person.
2. **One check for the person.** The cards left their own hand checks under
   `manual-check/`. Write one checklist for trying the finished goal at
   `manual-check/<YYYY-MM-DD>-goal-<the goal's slug>/check.md`: a short
   numbered walk through each Done-when outcome (open what, press what,
   see what), each step naming the card's own check file for the details.
   Check it with `python3 .claude/skills/buildidea/manual_check.py <file>`,
   then name the checklist's path in `report.md` and in the close note of
   step 4; Dark Army takes no manual checks, so nothing is flagged.
3. **File the follow-ups.** For each follow-up the report names (work the
   plans or the cards said was left for later), call `dark_army_add_card`
   with a `title`, a plain `summary` and the details as `notes`, and **no
   plan**: it lands in Prep as an ordinary card for the person, outside the
   goal. At most ten; skip one already on the board. List them in the
   report.
4. Call `dark_army_close_card` with a one-or-two sentence note naming the
   report. The goal card goes to Done.

If the deadline has passed or Dark Army says the goal is at its card limit,
finish the same way, saying plainly what was not reached.
