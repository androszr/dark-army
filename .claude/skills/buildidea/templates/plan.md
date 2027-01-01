# <Title>

<!-- A list, not five lines of bold text. A single newline is not a line break in
     Markdown — every renderer joins those five into one run-on paragraph, which
     is what Dark Army's own card reader showed. `-` is what makes them five lines. -->

- **Date:** <YYYY-MM-DD>
- **Slug:** <slug>
- **Status:** draft | accepted | implemented
- **Surfaces:** <daemon | menu bar | panel | hooks | extension | tools — all that apply>
- **Stages:** <the specialists this card's dispatched session can still run, in
  order, separated by ` | `. An implementation card normally uses
  `bc-implementer | bc-bug-auditor` (the one checker); add
  `bc-security-reviewer` only when this plan reaches its floor. Do not list
  `bc-planner` on an implementation card because planning finished before the
  card was filed. A planning brief whose next command is `/buildidea <idea>` uses only
  `bc-planner`.>
- **Area:** <slug>
<!-- Area: backbone | desk | pocket | ledger | play | conductor | gate | universal. Choose the area served by the work; a lead grants no permission. -->
- **Card:** <id — only when the prompt gave one; omit the line otherwise>
<!-- Card: the board card id a batch refinement handed this plan (`Card id:`); Dark Army reads it to attach the plan to that card. -->
- **From report:** <path, or omit the line>
<!-- From report: the research report this plan is built on, when the card or idea names one; the planner reads it first. -->
- **Depends on:** <exact titles or ids of cards in this project that must finish first, or omit the line>
<!-- Depends on: only when the idea names an order; exact titles read off /api/state/pretty, never guessed, separated by ` | `. Linked at attach; Start then waits for them. -->
- **Who benefits:** <who this work is for, one short line>
- **Intended benefit:** <what good it should do for them, one to three sentences on one line>
- **Success criterion:** <one observable sentence a person could check to know it worked>
<!-- Objective: the card's Objective: block verbatim when one was given; otherwise your own reading of the idea, in the person's words. Dark Army copies these three lines onto the card's empty objective boxes when the plan is attached, so a placeholder or NONE must not be left here. -->
- **Door:** <two-way | one-way — one-way only where undoing it is expensive: a stored shape, a public contract, deleted user data>
- **Cleanup:** <none | needed — what to delete once this lands>
<!-- Door / Cleanup: the planner's proposal. Review & merge restates both from the real change; a one-way plan stays one-way, and a one-way change waits for the person's own Merge. -->

<!-- ================================================================
     PLAIN-LANGUAGE ZONE — this is what the user reads to approve.
     Register: everyday language a non-programmer follows on first
     read. Banned here: file paths, function/class names, framework
     names (rumps, AppKit, SwiftUI, asyncio), selectors, routes,
     commands, backticks, version numbers, acronyms the user didn't
     use. Say "the menu-bar strip", not "the NSStatusItem title".
     ================================================================ -->

## What this does

<2–4 sentences. What changes for the person watching their agents, and why it is
worth doing. Intent and outcome only — zero implementation vocabulary.>

## How I'll build it

<Numbered steps as plain sentences. Each step says what the user will be able
to see or do differently once it is done, plus one short "how" clause. Every
step here maps to one or more entries in the technical ## Steps below — same
plan at two altitudes, nothing invented, nothing lost.>

1. <What becomes visible or possible — by doing what, in one clause.>

## How you'll know it worked

<The acceptance criteria restated as things a person can observe. Mark every
item only the user can confirm by trying it with "(needs you to check)".>

- <Observable outcome — "the strip shows a red number the moment an agent asks a question".>
- <Observable outcome> (needs you to check)

---

## Technical detail

Everything below is the implementation record — read by the implementer, the
checker, and the preflight. Full precision here: exact paths, symbols,
commands. The two zones are the same plan at two altitudes — nothing above may
exist only down here in spirit, and nothing down here gets summarized away.

## Idea

<One paragraph, in the user's terms. What they asked for and why.>

## Interview record

<!-- One line per question asked or assumption made. Dark Army copies these onto the card when the plan is attached. By: person | assumed. `- none` if there were none. -->

- **Asked:** <question> **Options:** <a> | <b> **Chose:** <a> **By:** person **Why:** <one line>

## Context

<What already exists that this touches. Cite real paths and symbols —
`host/dark_army_daemon/session_stats.py:120`. Note anything in CLAUDE.md, a
subject document or an earlier plan that constrains the design, including
anything already tried and reverted.>

## Files to change

<!-- The plan itself is never a row: the implement run sets its Status line at the handoff, in the main checkout, and the file is never committed. -->

| File | Change |
|---|---|
| `host/...` | <what and why> |

## New files

| File | Purpose |
|---|---|
| `host/...` | <what it holds> |

## Threading & surfaces

<Required for any plan touching host/dark_army_menubar/ or panel/.
For each piece of new work: which thread it runs on (AppKit main / daemon loop /
a worker), how it crosses (rumps.Timer, callAfter, run_coroutine_threadsafe),
and which existing source of truth it reads (_activity_counts(),
session_stats.categorize(), the agents snapshot). If it adds to the menu-bar
title, say where it sits in STRIP_LADDER and what is given up first.>

## Steps

1. <Ordered, concrete, independently completable. Name the module, the function,
   the constant. "Add the count" is too vague; "add `_mesh_badge()` in
   `host/dark_army_menubar/app.py`, rendered from the `mesh` field the agents
   snapshot already carries, appended by `_compose_strip()` as a new
   `STRIP_LADDER` rung above the usage cluster" is right. Tag each step with the
   plain-language step it realizes, e.g. "(plain step 2)", so the two zones stay
   in lockstep.>

## Analytics

<Required: what this teaches us once people use it
(`.claude/skills/analytics/SKILL.md`). Four lines:>

- **Question:** <what we want to learn about this feature, in one line>
- **Events:** <each new or changed event: its `object_verb` name, when it fires,
  and its properties (enums, counts, durations; never personal or financial
  data). Also add it to `analytics/events.md` as `planned`.>
- **Signal:** <the number that says it works, or that nobody uses it>
- **Evidence:** <what `analytics_pull.py` shows today, or "no data yet">

<Or exactly `None — <reason>`, only for work no person can observe: a
refactor, docs, tests or CI.>

## Risks & footguns

- <What is likely to go wrong here, and the specific thing to watch for.
  Threading, eviction timing, strip width, rumps menu keys, ragged panel decode,
  py2app resource lists, hook handler purity, persisted-state compatibility.>

## Test plan

- <Unit: which file under `host/tests/`, which cases — including the edge cases
  that make the state wrong rather than just absent.>
- <Manual: numbered steps, on which surface, with what expected
  observation — and the one line saying why a test could not make it.>

## Acceptance criteria

Each must be checkable by running something. Prefix human-only checks `MANUAL:`.
`promises.py` runs this list, and the checker settles what it cannot — it stays
fully technical; its human-readable counterpart lives in `## How you'll know it worked` above.

**The planner ran each command once before filing.** `now` is what it printed
on the project as it was, `after` is what it must print when the work is done;
`after` alone is judged, a `PASS` without a reader
only for `exits N`, `prints nothing`, one `` `exact text` ``, a number,
`N or more` or `N passed`. `now: not there yet` means the test does not
exist, `now: not run (<why>)` a whole suite, an app or simulator build, or a
command that writes outside a scratch folder.

**A `MANUAL:` criterion has to earn its place.** It is legitimate only where
the observation genuinely cannot be made in-process: `feel`, `device`,
`judgement`, `outside` or `no-driver` (what was tried). Everything else has a
seam (a stubbed `dispatch.spawn`, a store on a temp file, a snapshot dict, the
test-harness render, a headless browser, the simulator), and the plan must use
it and **name it**. More than two `MANUAL:` criteria is a
plan that has not looked hard enough, not a hard problem — say so and go back
to the seams.

The ones that survive are written as **numbered steps somebody can follow**,
not as a hint about the shape of the test: what to open, what to press, what
they should see, in words a non-developer could act on. Then one line beginning
`Why not automated:` — required, because a check that cannot say why it is
manual is one that should have been a test.

- [ ] `cd host && .venv/bin/pytest -q` — now: not run (whole suite); after: exits 0
- [ ] <`command`> — now: <what it prints today>; after: <what it must print>
- [ ] <`grep -c ...`, only when no test can show it> — now: <count>; after: <count>
- [ ] MANUAL: <one line saying what is being judged.>
      Steps: <1. open this → 2. press that → 3. expect this.>
      Why not automated: <the one sentence.>

## Out of scope

- <What this deliberately does not do, so the implementer does not wander and
  the checker does not fail it for something it was never meant to cover.>
- Follow-up card: <later work worth a card. The planning run files it in
  Prep; the implement run never files it again.>

## Iteration log

<!-- Appended by bc-planner on each `iterate`. Newest last. -->
