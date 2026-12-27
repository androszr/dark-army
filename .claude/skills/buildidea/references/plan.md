# ship — plan mode

Loaded after `references/common.md` by every adapter in plan mode. It runs
Phases 1–5b: interview, plan, deterministic preflight, file the plan on Dark Army's
Kanban board, close out with `--plan` (Phase 5b). It **stops there**. It does not
implement, and it does not end its turn asking whether it may. A session that
is told to build it now loads `references/implement.md` before Phase 6.

The steps and branches below are also declared in `.claude/skills/buildidea/step-map.json`; `python3 .claude/skills/buildidea/step_map.py next` answers what is next, advisory only. Where the map and this file disagree this file wins, and `host/tests/test_ship_step_map.py` fails.

## Phase 1: interview

Load `templates/questions.md` before assessing the idea. Resolve branches from
the brief, the objective and the tree first; ask **at most 3** material design
questions, one at a time, with at most three unanswered questions. When zero
questions are needed, state the settled assumptions and proceed. Never ask the
person to restate a settled objective. If they say "use recommendations" or
"go with your recommendations", record the recommendations as assumptions and
proceed. Record each answer and assumption as a record (question, options, chosen,
person or assumed, why) and pass them to the planner with the `Objective:`
block verbatim.

**An `AUTOPILOT —` paragraph in the prompt overrides this phase and
Phase 4's question.** The card belongs to a running goal and nobody is
watching: ask nothing, settle every two-way question with your
recommendation, pass those as assumptions and have the plan list them under
`## Decisions made without you`; iterate a preflight BLOCK yourself instead of
offering `iterate` or `stop`. Only a one-way choice the card does not settle
goes to `dark_army_needs_decision`, and the run stops there.

Choose the question route from the tools actually callable in this session:
Claude uses `AskUserQuestion`; Grok uses `ask_user_question`. Codex uses
`request_user_input` only when its current collaboration mode permits it, or
`request_user_input_async` when available. An async acknowledgement only means
the question was registered: await the person's answer before dependent work.
Never use a question tool for permission when the environment forbids that.
If no supported question tool is callable, ask one concise plain-language
question in the final response, add `<!-- bob-tldr: <what needs deciding> -->`,
say "Answer in the original Codex session", and end the turn. Do not invent
reply buttons or require an unavailable Claude tool. On the next answer,
resume the interview and planning stage with the recorded map; the reply is
not a new request to implement. Refine owns this assessment; Prepare only
produces an editable draft.

**The card is the whole brief.** A Refine session sees the card's title,
summary, instructions and `Objective:` block, nothing of the chat that filed
it (`docs/context-board.md`, *A complete Prep card is the handoff*). A
missing or stub field becomes one of the three questions, never a guess; when
more is missing than three settle, write no plan and say the card belongs
back in Prep.

**Nothing to plan.** When the card needs no work (already fixed on main, a
duplicate, no longer applies), write no plan, spawn no `bc-planner` and ask
nothing: call `mcp__dark-army__dark_army_nothing_to_plan({ reason: "<why, in
plain words>" })`. The card stays in Prep under Needs you with Delete as its
primary, and Delete closes this terminal. Then run
`bash .claude/skills/buildidea/close-out.sh` bare, never `--plan`.

## Phase 2: derive the plan path

1. Kebab-case slug from the idea, ≤40 chars, ASCII.
2. `plans/<YYYY-MM-DD>-<slug>.md`. On collision, suffix `-2`, `-3`.

## Phase 3: spawn the planner

Show the **Overwatch** banner (`banners/planner.txt`), then spawn `bc-planner`
— the project custom agent of that name on Codex, `subagent_type` on Claude,
`spawn_subagent` on Grok — with `description: "Plan: <card title, or <slug>
where there is no card>"` and this prompt:

```
Mode: new
Idea: <idea text>
Answers:
- <question> | <options> | <chosen> | person or assumed | <why>
objective: <the Objective: block from the dispatched prompt, verbatim — omit
  the line when there was none>
plan_path: <abs path>
template_path: <abs path to .claude/skills/buildidea/templates/plan.md>
context_path: <abs path to CLAUDE.md>
references: <the subject documents docs/agent-context.json selects for the
  idea's surfaces — widen on discovery; the fallback is every one of them>
shunt: .claude/skills/shunt/SKILL.md — bulk-read a survey or a generated
  file through the helper; never an edit or anything security-relevant

Write the plan per your brief. Read the context file FIRST, then the
references, then verify every path and symbol you cite against the actual
host/ and panel/ trees before quoting it.
```

If the prompt that started this session ends with an `Objective:` block
(`Who benefits:` / `Intended benefit:` / `Success criterion:` lines Dark Army
appended from the card), hand that block to the planner verbatim as
`objective:` — it is the person's own objective, never reworded, and the
plan's `## What this does` names who benefits while at least one acceptance
criterion is tagged `(success criterion)`.

Wait for `PLAN: <path>` + abstract.

**A page opens for every account.** A claude.ai page opens only for the
account that published it, and no tool of yours can change that. So when you
publish a design or report page for the person, first save a complete,
self-contained HTML copy (styles, scripts and pictures inside it, nothing
fetched, no key and no email address) as
`plans/<YYYY-MM-DD>-<slug>.design.html` in the project's main checkout. Once
the page has its link, put `<!-- page: <link> -->` on the copy's second line.
Give the person both: the link and the copy's path. In a plan, both go on one
header line: `- **Design:** <link> (copy: plans/<file>)`. If you cannot
publish, give the copy alone. Never share the page yourself or make it public.

## Phase 4: deterministic preflight

From the project root run the plan check, one command and **no agent spawn**:

```bash
bash .claude/skills/buildidea/preflight.sh "<plan path>"
```

For each check that finds something it prints the check's name, the text it
matched (indented) and its `BLOCK:` / `WARN:` lines, and it exits 1 on a BLOCK.
Classify each finding `BLOCK` or `WARN`.
Open `PREFLIGHT-CHECKLIST.md` only to explain a finding.

- **Any BLOCK** → do not proceed to Phase 5. Show the abstract plus the BLOCK
  findings with fix hints, and offer `iterate` or `stop`.
- WARN-only → carry the warnings into the Phase 5 summary and continue.
- The *moving main* WARN (check 17) is the exception: correct the command in
  the plan file before it is filed.

When `mcp__dark-army__dark_army_report_step` is callable, report the outcome
once the checks are classified: `step: "preflight"` with `verdict: "pass"`,
`"warn"` or `"block"`. The card is still in Prep under this session, which is
the one place that call may reach it. On a refusal or an absent tool, carry
on; never retry.

This is the one place plan mode is allowed to end on a question. A preflight
BLOCK means the plan is not fit to be filed, and a card carrying a plan nobody
can build is worse than an interruption. Do **not** file it and do not close out:
leave the turn open with a `<!-- bob-tldr -->` saying what needs deciding, and
resume at Phase 4 when the user answers.

**Two rounds, then the user decides.** If the *same* check BLOCKs after two
iterate rounds, stop translating and show the **raw matched lines** (the
indented lines the command printed), name the check, and offer an explicit override — the plan proceeds with that check waived
and the waiver recorded in the plan's `## Iteration log`. These checks are
keyword-triggered against prose; a false BLOCK the user cannot see is a stall
they cannot diagnose, and this loop is the only one in `/buildidea` without a natural
cap.

Whenever a BLOCK or WARN is surfaced to the user (here or in Phase 5),
**translate each finding into one plain sentence** — what it means and why it
matters (e.g. "the plan would do slow work on the thread that draws the menu bar,
which is how the icon stops responding to clicks"). Never show raw check names,
check numbers, or command output; those stay in your context.

## Phase 5: file the plan on the board

**The plan is the deliverable, and this is where plan mode stops.** The handoff
is a card on Dark Army's Kanban board.

1. Re-read the plan file. Everything on the card comes from its
   **plain-language zone**, never the technical zone. A preflight BLOCK attaches
   nothing and starts no implementation.
2. **Attach first**, before any other board call: after Refine, a card for this
   work already sits in Prep.

   ```
   mcp__dark-army__dark_army_attach_plan({ path: "<abs plan path>" })
   ```

   - If it answers ok, that card now carries the plan in **Backlog**: do not
     create a card for this plan. File any follow-ups (below), then Skip
     straight to the user summary below, naming that card and Backlog.
   - If it refuses because this session is not refining any card (a hand-run
     `/buildidea`), go to step 3. Only this confirmed no-refinement attribution
     result permits a new card.
   - Any other attribution or ownership refusal, or an unknown reply: report it
     and leave the existing card alone; never create a duplicate or guess
     another identity.
   - If attach is absent (check the tool exists; a missing tool is not a
     refusal), create a card (step 3) only when this is known to be a hand-run
     planning session without an existing refinement card; otherwise hand back
     the plan path and the missing tool. Either way, say in one plain sentence
     that attach is missing and name the plan path as the handoff. Never send
     the person to Refine as the repair (it writes a second plan), and never
     bypass missing attribution through a generic board API write.
   A reply saying the plan is too big is followed at once: write the stage
   plans and call the split tool, or write the reason to keep it whole into
   the plan (`docs/card-size.md`).

3. File it:

   ```
   mcp__dark-army__dark_army_add_card({
     title: "<the change, one line, imperative: 'Add X', not 'Plan for X'>",
     summary: "<what this is for, 1-3 sentences a non-developer could read>",
     plan: "<abs plan path>",
     notes: "Plan: <abs plan path>\n\nRead that plan first, then run: /buildidea implement <abs plan path>\nThe plan carries its own acceptance criteria — implement it, do not re-plan it.\n\n<the plan's `## What this does`, verbatim>",
     tool: "<claude | codex | grok — the assistant running this>",
     stages: ["<each specialist from the plan's Stages header, in order>"]
   })
   ```

   - `summary` is required and is not the title again: take it from the plan's
     `## What this does`, at most 400 characters.
   - Keep the `Plan:` line first and the implement line next in `notes`: the
     board shows only the first 400 characters.
   - `stages`: split the plan's `Stages` value on `|`, trim each name, keep the
     order, omit blanks, add none.
   - Leave `project` out. Ask for no column and never reach past this tool for
     one (`/api/action` `board_create`): Start is the person's.
   - `plan` attaches in this call and the card lands in **Backlog**, so do not
     call `dark_army_attach_plan` for it.
   - Only if the tool refuses the `plan` argument: file without it, then attach
     once with the same path. File this session's other cards only after that
     attach, or it fails closed.
   - An unsuccessful attachment leaves Prep, not an invented Backlog: report the
     actual column.
4. With no board tools at all, say so in one sentence, name the plan path as the
   whole handoff, and carry on to Phase 5b.

**The plan's follow-ups are filed here and only here.** After the plan's own
card, each `## Out of scope` bullet beginning `Follow-up card:` becomes one Prep
card (`notes` beginning `Follow-up from: <plan slug> — <abs plan path>, Out of
scope`, `stages: ["bc-planner"]`, `depends_on: ["<the plan's own card id>"]`),
so it waits for this plan's work. With no add verb, list them in the summary.
The implement run never files them.

Then tell the user four things:

- the card's title and the column it actually landed in, as the board shows it;
- the plan path;
- the plan's `## What this does`, quoted;
- any Phase 4 WARN, one plain sentence each.

**Do not paste the technical zone**, ask for `accept`, offer `iterate` or add an
approval question: implementation starts from the card or existing explicit
authorization. Put **no** `<!-- bob-tldr -->` and **no** `<!-- bob-actions -->`
on that message: they mark a turn waiting on somebody.

## Phase 5b: close out

After the card is filed, write the summary above as your message and then,
as the **very last act** of the run, run
`bash .claude/skills/buildidea/close-out.sh --plan`. The plan is on the card, so
the tab has nothing left to read: it frees the baseline worktree and closes
this planning terminal, for Claude, Codex and Grok alike, but only when Dark
Army's board names this session as a card's planning run; otherwise it
prints `close-out: terminal left open; …`. After a close say nothing;
when it prints a `close-out:` line instead, end the turn on that line,
verbatim, as the last line of your final message (that line is what files
the tab under Idle rather than *Needs you*). Never retry a refusal and
never `/clear`. Editing the project copy does not update the
installed helper.

## Batch: several cards in one session

Entered when the prompt's first line begins `/buildidea batch:` — Dark Army's
Refine on several ticked Prep cards. The prompt lists `## Card k of n —
<title>` blocks, each with a `Card id:` line, the card's summary,
instructions and `Objective:` lines. Every card is its own refinement, but
the person is asked **once, at the start**, and the plans are written
**in parallel**:

1. Phase 1 for **every** card before any planner runs: assess each card
   (at most 3 questions per card), then ask them all together — one
   question call carrying as many as it takes (Claude: up to 4 per
   `AskUserQuestion`, calls back to back), every question's text
   prefixed `Card k of n — <title>: `. A card needing none records its
   assumptions. Never ask again once planning starts.
2. Phase 2 for every card: its plan path from its title, distinct across
   the batch (suffix on a clash within it, as on disk).
3. Phase 3 for every card **at once**: one `bc-planner` spawn per card in
   the same message (parallel), each with its own answers, its own
   `plan_path` and one extra packet line, `card_id: <that Card id>`; the
   planner writes it into the plan's `- **Card:**` header.
4. As each planner returns: Phase 4 on its plan, then Phase 5, attach
   **immediately** — `dark_army_attach_plan({ path })`, no card argument,
   the header names the card — so an early exit leaves every finished
   card attached. A BLOCK holds only that card: attach the rest, then end
   the turn with one `<!-- bob-tldr -->` naming every blocked card; on the
   answer, resume Phase 4 for those cards alone.

Never file a new card for a batch member; a refused attach is reported in
the summary and that card stays in Prep. The summary names every card and
the column it actually landed in. Phase 5b runs once, after the last card.
