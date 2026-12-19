---
name: goal
description: Turn a goal for a project ("a working model-trains game that keeps
  players coming back, in two weeks") into a goal card on Dark Army's board —
  a short interview of at most two question screens (what done means, the
  deadline, the budget), a charter file, and a goal card whose START turns
  autopilot on. Use when the user says /goal, or asks to set a goal, a target
  or an autopilot for a new or existing project.
---

# Goal

`/goal <the goal, in the person's words>` — interview, write the charter,
file the goal card, stop. **Nothing starts here**: autopilot begins only when
the person presses START on the goal card.

## 0. Started from an existing goal card

This applies only when the prompt says *"This goal card has no charter yet"*.
This session is then bound to that goal card, and the card must not be
duplicated.

- Run sections 1 to 3 as usual: the project, the interview, the charter.
- **Skip section 4.** Call `dark_army_attach_plan` with the charter's
  absolute path instead.
- On success, continue in this session as the pilot: read
  `.claude/skills/autopilot/SKILL.md` and follow it for
  `/autopilot <charter path>`.
- On refusal, never file a second goal card, never edit the board's files and
  never move the card. Tell the person in one or two plain sentences that the
  charter is written at `<path>`, that Dark Army would not put it on this card,
  and its reason. Then stop. (Dark Army takes a plan only on a card in Prep, so
  a goal card that START has already moved to In progress is refused.)

## 1. Which project

The project this session works in, unless the person named another one
(Mission Control usually will). Find its folder on the board
(`curl -s "http://127.0.0.1:${BOB_COMPANION_API_PORT:-19874}/api/bearings/text"`, or the project's cards)
— never guess a path. A project that does not exist yet is made first with
`dark_army_create_project` (Mission Control only).

## 2. The interview — at most two screens

Read what is already known first: the project's knowledge notes
(`dark_army_knowledge_read`, when this session is in that project) and its
`README` / `CLAUDE.md`. Never ask what the tree already answers.

Ask with `AskUserQuestion`, every question in one call per screen, each
option short, the recommended one first and marked `(Recommended)`:

**Screen 1 — the goal itself** (skip a question the sentence already
answers):

- *What does done look like?* — 2–4 concrete, checkable outcomes you
  propose from the goal (multiSelect), e.g. "a playable first level in the
  browser", "an XP and badge system that grows with play", "a daily
  challenge that brings players back".
- *Who is it for?* — two or three likely audiences.
- *What must it never do?* — e.g. "no payments", "no accounts or personal
  data", "nothing posted publicly", "no new paid services".
- *Should it look like something?* — only when the goal makes something
  people see **and** the goal's project has `.claude/skills/taste/SKILL.md`:
  **No reference** (Recommended) · a website address · an image, video or app
  in the project. Nothing is fetched here; the answer is the charter's
  `Looks like:` line.

**Screen 2 — time and budget:**

- *Deadline?* — 1 week / 2 weeks (Recommended) / 1 month.
- *Budget per five-hour usage window?* — **Light**: autopilot starts work
  only while the window is under 25% · **Half** (Recommended): under 50% ·
  **Most**: under 80%.

The person's own words always win over the options.

## 3. The charter

Write `goals/<YYYY-MM-DD>-<slug>/charter.md` inside the project (the folder
is git-ignored, like `plans/`). The answer block comes first and is read by
Dark Army — keep every line exactly this shape:

```
# Goal: <short title>

- **Goal:** <one sentence, the person's words>
- **Done when:** <outcome> | <outcome> | <outcome>
- **For whom:** <one line>
- **Never:** <what must not happen, or none>
- **Looks like:** <the reference, or none>
- **Deadline:** <YYYY-MM-DD>
- **Budget:** light | half | most

## Milestones

1. <the first slice that is worth having on its own>
2. <…>

## Decisions

- <what the interview settled, one line each>
```

Milestones: three to six, each small enough for two or three cards,
ordered so the first one is already something a person can try.

## 4. File the goal card

Only for a goal no card exists for yet.

`dark_army_add_card` with `kind: "goal"`, `plan:` the charter's absolute
path, a title `Goal: <short title>`, a summary a non-developer can read,
and — only when the goal is for another project than this session's —
`project:` that project's name. Dark Army refuses a charter that does not
parse and says why; fix the file and file again.

Then one line to the person: the goal card is on the board; **START on it
turns autopilot on, moving it back to Backlog pauses it.** Finished cards
wait on the Worktrees screen while Dark Army reviews and merges them by itself (Review &
merge); one the review stops or a merge cannot land waits for the person's
MERGE — autopilot never pushes. Stop there.

## A loop instead of a goal

A **loop** is a goal that never finishes: one purpose and one number to keep
under a limit, run a week at a time. Use it when the person wants part of the
project kept healthy over months (docs drift, unused features), not built
once. Follow sections 1, 3 and 4 above as for a goal, with these changes.

**The one screen** (instead of the two above; read what the tree answers
first). Offer a loop only when the project has `analytics/events.md`:

- *Which number should it keep?* — **Silent analytics events** (Recommended):
  the events the list calls live that sent nothing for 30 days. It is the
  only number Dark Army reads today, so offer no other.
- *How many silent events are acceptable?* — a whole number, 0 to start.
- *How many of the loop's cards may be open at once?* — 1 / **2
  (Recommended)** / 3.
- *Budget per five-hour usage window?* — Light / **Half (Recommended)** /
  Most, as for a goal.

**The loop charter** replaces `Done when` and `Deadline` with `Keeps`,
`Renews` and `Open cards`; the answer block stays exactly this shape:

```
# Loop: <short title>

- **Goal:** <one sentence, the person's words>
- **Keeps:** silent_events at most <n>
- **Renews:** <today plus six days, YYYY-MM-DD>
- **Open cards:** 1 | 2 | 3
- **Never:** <what must not happen, or none>
- **Budget:** light | half | most
```

File it as in section 4. Dark Army refuses a second loop over the same number
in the same project and says why.

Then one line to the person: the loop card is on the board; **START turns it
on, it runs a week at a time, and Keep going for a week on the Autopilot page
renews it; unrenewed, it pauses by itself.** Stop there.

## When a step fails

| What you see | What to do |
|---|---|
| `dark_army_attach_plan` refuses | Never file a second goal card and never move the card. Tell the person where the charter is written and Dark Army's reason, then stop. |
| The project's folder is not on the board | Never guess a path. A project that does not exist yet is made with `dark_army_create_project`, from Mission Control only. |
| `dark_army_add_card` refuses the charter | Fix the answer-block line it names (the exact shape is in section 3), then file it once more. |
| The project has no `.claude/skills/taste/SKILL.md` | Skip the *Should it look like something?* question and write `Looks like: none`. |
