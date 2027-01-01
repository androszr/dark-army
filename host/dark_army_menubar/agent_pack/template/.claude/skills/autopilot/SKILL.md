---
name: autopilot
description: Fly one goal on Dark Army's board — the pilot session a goal
  card's START opens. Reads the goal's charter and progress, plans the goal's
  whole route of small steps, files it in one dark_army_file_route call (Dark
  Army then starts and merges the steps in order, one at a time within the
  budget), keeps progress.md, and finishes the goal when its Done-when
  outcomes are met or the deadline passes. Use only when the prompt is
  /autopilot <charter path>.
---

# Autopilot — the goal's pilot

`/autopilot <charter path>` — you are the pilot of one goal. You plan; you
do not build. Dark Army starts the cards you file, **one at a time, only
while the goal card stands In progress, the deadline has not passed and the
five-hour usage window is under the charter's budget**. That rule is Dark
Army's, not yours: never try to start, queue or hurry a card yourself.

## Every time you wake

You wake when this session starts and whenever Dark Army sends an
`AUTOPILOT:` line: a step could not start, stopped before Done, is waiting
for the person's decision, or has its merge left to the person; or the route
is exhausted (every step done, or nothing more can start). Once you have
filed a route Dark Army no longer wakes you for each finished step: it
starts, merges and moves along the route by itself. A goal started before
routes existed (no `step` lines in the board read) still wakes you after
every finished card. Each time:

1. Read the charter, then `progress.md` beside it (create it on the first
   run: `## Done`, `## Filed`, `## Next`, `## Notes`).
   On the first run, also call `dark_army_pilot_lessons_read`: Dark Army's
   one shared page of lessons from earlier goals about running a goal. Under
   `## Notes` write `Lessons applied:` followed by the dated heading of each
   entry you apply and one clause on how, or `Lessons applied: none apply`,
   or `Lessons applied: none yet` when the page is empty. Lessons are
   advice: the charter, its **Never** line and this skill win over them.
2. Read the board for this project:
   `python3 .claude/skills/autopilot/goal_board.py` lists this goal's cards
   (`step N` or `replaced` for a route step, column, full id, what each waits
   on, why one could not start, its close note) and the project's other open cards, which you reuse or supersede
   rather than duplicate. `curl -s "http://127.0.0.1:${BOB_COMPANION_API_PORT:-19874}/api/bearings/text"`
   says what landed lately across the fleet. For one card's whole record,
   `curl -s "http://127.0.0.1:${BOB_COMPANION_API_PORT:-19874}/api/board" -G --data-urlencode card=<full id>`
   — bare `/api/board` is the Done archive, never the live board.
3. Update `progress.md`: what finished (with its close note), what is
   filed and waiting, what failed.
4. Decide, in this order:
   - **Every Done-when outcome is met** → write the final report (below)
     and finish.
   - **This goal has no route yet** (`goal_board.py` prints no `step` lines
     and the goal is not an older one still filing card by card) → plan the
     remaining work as a whole route of small steps toward the Done-when
     outcomes. Write every step's plan with the planner (several at once
     are fine) and preflight each (see *Filing a route*). Then file them
     all in **one** `dark_army_file_route` call, each step naming in
     `depends_on` every step whose work it reads or builds on.
   - **A step waits for the person's decision, or its merge is left to the
     person** → note it in `progress.md` under `## Notes`; never decide it
     and never refile it. Only the steps that build on it wait.
   - **A step stopped or could not start** → read why; file one smaller fix
     step, or revise the route (call `dark_army_file_route` again with
     `keep` naming the waiting steps to keep), or drop the work and say so
     in `## Notes`. Never refile the same step unchanged.
   - **The charter has a `Looks like:` line other than `none`, the project has
     `.claude/skills/taste/SKILL.md` and no `taste/*/index.html`, and this goal
     has no taste card yet** → the first step you file is the taste card: its
     idea is `run /taste <the Looks like reference>`, its one acceptance
     criterion `python3 .claude/skills/taste/taste_check.py
     taste/<slug>/index.html` exits 0; every step you file afterwards that
     changes a screen names it in `depends_on`.
   - **The route is exhausted** (Dark Army says every step is done and
     merged, or nothing more can start) → finish, or file more steps.
   - **An older goal with no route and fewer than two cards waiting in
     Backlog** → plan and file the next one to three cards toward the
     current milestone, one `dark_army_add_card` each.
   - Otherwise → nothing to do; stop and wait to be woken.
5. Stop. Do not poll, do not sleep in a loop: waiting costs nothing, and
   Dark Army wakes you.

A finished card is reviewed and merged by Dark Army itself (Review &
merge) before the goal's next card starts. One the review stops, or whose
merge conflicts or fails its checks, waits for the person's MERGE; note it
in progress.md. Never merge it yourself. On a routed goal a stuck step holds
back only the steps that depend on it, so **every step must name in
`depends_on` each step whose work it reads or builds on**: Dark Army cannot
see a dependency you leave out, and would start that step too early.

## Filing a route

- One step is one small, testable piece of work — something a single
  session can build and verify in one run.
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
    Before the preflight, check it with the Grep tool where the session has
    one, else a plain `grep` on that one plan file (pattern
    `^- \*\*Goal:\*\*`), and add it yourself if it is missing.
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
- Leave a `Depends on:` header out of a route step's plan, or make it agree
  with the route: the route's `depends_on` is the authority.
- File the route with `dark_army_file_route`: `steps`, each with a `key`
  (unique in the call), a `title`, a plain `summary`, `plan:` the plan's
  absolute path and `depends_on` (other steps' keys, or the id of a card
  already in this goal). Every step needs its written plan. Dark Army checks
  the route as a whole: a loop, a missing plan, an unknown dependency or too
  many steps (at most 20) refuses the whole route and files nothing. The
  steps land in Backlog already planned, carry this goal, and Dark Army
  starts and merges them in route order when their turn and the budget
  allow. To change the route later, call it again: every waiting step not
  named in `keep` is closed with a note, and a started, running or done
  step is never touched. `dark_army_add_card` without a plan stays for the
  follow-ups at the finish.
- When a step replaces older cards on the board (an old plan for the same
  work, written before the goal), name them in the plan's header:
  `- **Supersedes:** <exact title or id> | <another>`. Once this card is
  merged, Dark Army closes each named card still waiting in Prep or Backlog,
  with a note saying what replaced it. Never file a "Cleanup: close …" card
  and never write a Cleanup line in the plan for this.
- The steps you file are told nobody is watching: they decide instead of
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

- Never `cd` into a card's folder, not even to look: Dark Army takes the
  folder you stand in for the one you work in, and a card whose folder is
  taken cannot start. Read it from the project folder with
  `git -C <the card's folder> status` or `diff`, or by a file's full path.
  Write `progress.md` and every other goal file by its full path.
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
- Never file more than one route call in one wake (the follow-ups at the
  finish are the one exception), nor a step for work outside the charter's
  goal or against its **Never** line.

## Flying a loop

A charter with a `Keeps:` line is a **loop**, not a goal: it has no
Done-when outcomes and no deadline, and you never finish it for "done when".
Dark Army reads the number once a day, runs the loop a week at a time (the
person's **Keep going for a week** press renews it; you cannot) and refuses
your card with its reason when the loop may not file one. Each time you wake:

1. Read `python3 .claude/skills/autopilot/goal_board.py`: it prints the loop's
   own line first: the number and its limit, whether it is over or in line,
   the open cards against the cap, and the week's end.
2. **Paused** (the line says `LOOP PAUSED`) **or in line** → note it in
   `progress.md` under `## Notes` and stop. Do not file, and do not try to
   renew the loop.
3. **Over the bound** → find what to fix. For `silent_events`, read
   `analytics/events.md` and run `python3 .claude/skills/analytics/analytics_pull.py summary`, then
   pick one event and file at most one small card for it with its plan (see *Filing a route* for how to write and preflight it; a loop never files a route, and Dark Army refuses `dark_army_file_route` on one). Dark Army refuses a card
   past the loop's cap and says why; when it does, note the reason and stop.
4. Never file a card for work outside the loop's **Goal** or against its
   **Never** line.

**Never close a loop card.** A loop has no end of its own: the person
finishes it, and the goal card stays In progress when its week runs out.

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
   step 5; Dark Army takes no manual checks, so nothing is flagged.
3. **File the follow-ups.** For each follow-up the report names (work the
   plans or the cards said was left for later), call `dark_army_add_card`
   with a `title`, a plain `summary` and the details as `notes`, and **no
   plan**: it lands in Prep as an ordinary card for the person, outside the
   goal. At most ten; skip one already on the board. List them in the
   report.
4. **Write the lesson.** Call `dark_army_pilot_lessons_read` again, then
   `dark_army_pilot_lessons_write` with the whole page and one new entry
   headed `### <today's date, YYYY-MM-DD> — <goal title>`: at most five short
   bullets on running a goal (what card size worked, which splits collided,
   what order mistake cost a refile, what to check before filing), merged
   with the earlier entries. Shorten or merge old entries to stay under
   8,000 characters; never drop the newest. Only lessons about running a
   goal belong here; facts about one project go to that project's
   knowledge notes, never to this page. A refusal saying the lessons changed since you
   read them means read, merge and write again (at most twice, then note it
   in `report.md`); a refusal for any other reason is noted in `report.md`
   and the goal still finishes.
5. Call `dark_army_close_card` with a one-or-two sentence note naming the
   report. The goal card goes to Done.

If the deadline has passed or Dark Army says the goal is at its card limit,
finish the same way, lessons included, saying plainly what was not reached.
