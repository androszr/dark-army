# ship — implement mode

Loaded after `references/common.md` in implement mode, and by a plan-mode
session the person has explicitly told to build it now. Phase 6 through the
handoff: implement → the promises → one checker → conditional domain review →
handoff.

## Phase 6: implement

*Implement mode only.* In plan mode the skill ended at Phase 5b, and the card
is picked up by pressing Start on the board. If you are here from `/buildidea
implement <plan path>`, read that plan now — it is the whole brief, and the
session that wrote it is gone. Take the Phase 0 baseline snapshot now if this
session did not already (`SCRATCH="$SCRATCH" bash .claude/skills/buildidea/gate.sh snapshot`).

Read and edit the plan at the absolute path the card or command gave; it is
never copied into a card worktree's `plans/` (that folder is git-ignored crew
output carried home at release, where a differing twin keeps the folder).

Show the **Cipher** banner (`banners/implementer.txt`), then spawn
`{{P}}-implementer` with:

```
plan_path: <abs>
context_path: <abs to docs/context.md>
baseline_patch: <abs to pre-ship.patch>
baseline_staged: <abs to pre-ship-staged.patch>
baseline_status: <abs to pre-ship-status.txt>
baseline_head: <abs to pre-ship-head.txt>
ledger: <abs to $SCRATCH/ship-attempts.json>
dispatch: <n — 1 for the first spawn, counting every re-dispatch>
SCRATCH: <abs — the helper `.claude/skills/buildidea/gate.sh` needs it>
Everything already in those patches is pre-existing work by the user. Do not
touch it, do not revert it, do not report on it. Where the plan changes a file
that is already dirty, add your hunks alongside — never rewrite the file whole.

Implement per your brief.
```

When the start prompt carries a `Taste:` line, add one line to the implementer
packet: `Taste canvas: <the paths> — read its :root values and header first,
then Palette, Fonts, Type scale, Signature, the elements this work needs and
the Application piece; copy the values as they are, reuse the pieces' CSS,
keep every Rule and every Avoid line.`

On a re-dispatch the packet adds `gaps:` — the concrete unresolved findings
and nothing else from the reviewers' prose.

If the opening prompt carries a line starting `Partner: on`, add `partner: on`
to the packet; otherwise `partner: off`.

If the prompt has a `What the person wants changed` block, add its words verbatim
as `change_request:` to the implementer's and checker's packets (the person's
words, not a report); the checker adds one row for them, unmet is `FAIL`.

### Phase 6.5: the run budget and the question

At every implementer spawn — the first, a repair, a domain-review `BLOCK` repair — append one line to the
same ledger **before** spawning, `<n>` being the dispatch ordinal you pass:

```bash
SCRATCH="$SCRATCH" bash .claude/skills/buildidea/gate.sh dispatch <n> initial|verify|audit|domain
```

That appends the row to `$SCRATCH/ship-attempts.json`. It carries the ordinal
in `dispatch`, the same field every implementer
row carries, and `attempt` `null`, because a spawn is not a gate run. The file
is JSON Lines — one object per line, appended, never rewritten — and it is the
count: read it, never memory, before deciding whether another dispatch is
allowed. The cap is **six implementer dispatches** per `/buildidea
implement` run, repair rounds and domain `BLOCK` repairs counted
together. The checker's caps sit under the six.

When the implementer reports `partial` with a spent gate budget (three counted
attempts on one gate, or the same test red on two consecutive attempts — its `LEDGER:`
line says which), **or** a seventh dispatch would be needed, **stop and ask the
person**. Choose the route from the tools actually callable, exactly as Phase 1
states: Claude `AskUserQuestion`; Grok `ask_user_question`; Codex
`request_user_input` where the current collaboration mode permits it, or
`request_user_input_async` where available; otherwise the plain question in the
final response plus `<!-- bob-tldr: <what needs deciding> -->` and "Answer in
the original Codex session". Always the same three options:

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

**When something outside the card stops the run** (the plan builds on work that
is not on main, a tool, role or machine it needs is missing, or main no longer
fits the plan; not a red test or a spent budget), leave the work where it is and
call `dark_army_needs_decision`, mark `routine`, with
`ask: This card cannot go on yet: <what> is not there. Is it there now?` and
`option: Yes, go on` and `option: Go on without it`. Drop the mark when the
question touches money, deletion, publishing or security, or changes what the
person asked for. Name what is missing and where you looked; say that no run
place is held meanwhile and that closing the terminal ends the run. Then print
`## Work done` with `**Card:** Left open: waiting for <what>`, run the close-out
and ask nothing else in prose. On the answer, look again first: still missing,
park once more; there, run `git merge main` on a `card/` branch, take a new
`gate.sh snapshot` if nothing was built yet, and go on. Where the tool is not
callable, ask by the question route above and say in the report that the card
keeps its run place.

A test never forks; it starts a fresh interpreter. Only `gate.sh run` judges
crashes: its `SIMULATOR CRASHED` (exit 75) means Apple's home screen crashed
under a phone run, not an attempt, run it again; its `CRASH REPORT:` lines name
programs that crashed while the gate ran and change no exit code.
`SIMULATOR LOOPING` (exit 75): the phone kept crashing; run again on the one
`gate.sh simulator-pick` names. For a phone of your own (never
`simctl create`): `gate.sh simulator-own -- sh -c '<command>'`, the command
naming it `-destination "platform=iOS Simulator,id=$DARK_ARMY_SIMULATOR_OWN"`
(the one use of `id=`, not for a phone gate). The
`gate.sh simulator --` form judges none: on a red run there with a new
`SpringBoard-*.ips` for that iPhone, run it once more.

### Phase 6f: the promises

Read the lane (Phase 6.6), then start the program in the background and spawn,
in the same message, each security reviewer the lane names (Phase 6.8; open the
shunt window first, `python3 .claude/skills/shunt/exempt.py on`):

```bash
SCRATCH="$SCRATCH" python3 .claude/skills/buildidea/promises.py run --plan <plan path> --scratch "$SCRATCH" --dispatch <n>
```

It runs the plan's acceptance commands and the gates in the Identity table of
`docs/context.md`, and writes `$SCRATCH/promises.md`. A project whose sessions
ask before each command asks once for it. When it ends, spawn
`{{P}}-bug-auditor` (Phase 6.7), whatever it found. Exit 2 (unreadable plan) or
3 (`TREE MOVED`): run it once more, then report an incomplete check; never skip
it. A plan whose `Stages:` still names `{{P}}-verifier` or
`{{P}}-integration-reviewer` runs this way: both are read as the one checker.

The checker's `VERIFY VERDICT` is the promises' verdict. A `FAIL` joins the one
repair; close the window (`python3 .claude/skills/shunt/exempt.py off`) before
it. On `PASS` / `PASS-WITH-MANUAL`, surface MANUAL items to the user as a
checklist; they are not done until the user confirms. `Taste FIX` lines are
surfaced like the success-criterion row: they never gate; list them under
`## Work done`, and Review & merge fixes FIX findings.

**Before surfacing a MANUAL item, drive it first.** Try it with the driver the
project's self-check rules name for its surface (a stubbed seam, a headless
browser, the simulator) and attach what you ran as `evidence.md` (Phase 7b); a
passing run is PASS, not a chore. Only `feel`, `device`, `judgement`, `outside`
or `no-driver` (what was tried) survives, as **numbered steps somebody can
follow** and a line beginning `Why not automated:`. More than two means going
back to the seams.

**The `Success criterion` row is reported, never gated.** When the plan tags a
criterion `(success criterion)` — the person's own test of the work, carried
in from the card's `Objective:` block — the checker adds one row under its
table: `MET` / `NOT MET` / `CANNOT TELL` and a sentence. Surface that row to
the user verbatim. It never changes `VERIFY VERDICT`: a `NOT MET` beside an
all-PASS table is still `PASS`, a sentence for the person to weigh, and only
the person accepts the outcome.

**`Tests first` and `Test proof` are reported, never gated.** Carry both lines
into the handoff's **Verified:** line, which the card's record keeps.

The implementer's test execution is not independent verification; the checker is
required on every build.

### Phase 6.6: the lane

Read the lane before the program starts, and again after a repair, from the
delta alone:

```bash
SCRATCH="$SCRATCH" bash .claude/skills/buildidea/gate.sh lane '<regex>' '<regex>' …
```

— the regexes are the **Reviewers** table's, one argument each, pasted from
`docs/context.md`. It prints `LANE: fast` or `LANE: full` and why: **fast**
when the delta is at or under 150 added-and-deleted lines and no changed path
matches any reviewer row; **full** otherwise. The helper rebuilds the delta
(`$SCRATCH/ship-delta-paths.txt`, `ship-delta.patch`) from the tree minus the
Phase 0 baseline each time.

- **fast** → skip Phase 6.8 only; the checker always runs. The handoff says
  `Lane: fast (<n> lines; no reviewer path)`. A short review is not a blind one:
  when the delta does a thing the *floor* paragraph of 6.8 names — a new
  outbound call, a new background task, a new file read at runtime, a new
  persisted key — spawn that reviewer anyway and say why, subject to Phase
  6.8's exception.
- **full** → Phase 6.8 beside the program, then Phase 6.7.

### Phase 6.7: the one checker

Show the **Hex** banner (`banners/bugauditor.txt`), then spawn
`{{P}}-bug-auditor` with `iteration: <n>` and only `plan_path`, `context_path`,
the baseline paths, `SCRATCH`, `promises:` (the table's path), `installed:`
(each `Reviewers` row ending in `-integration-reviewer` that the lane named,
with its agent) and `change_request:`. Never pass it the implementer's report.
Open the shunt exemption window first — `python3
.claude/skills/shunt/exempt.py on`. **Max 2 looks by the checker**; from
iteration 2 it reads the repair only.

**Wait for all checks, then one repair:** every FAIL, in-scope finding and
in-scope `BLOCK`, one numbered list, is the `gaps` of one dispatch. **Max 2
repair rounds from the checker**, then surface to the user. After repair 1 the
program runs again, whole; the checker looks once more, in delta mode, when it
stopped the card, or when a `HAND` row or a changed `JUDGE` row needs an
answer. Otherwise the program is the recheck. Repair 2, when that recheck still
says `ITERATE` or `FAIL`: the checker names `PROOF: <#> => <command>` for each
fault, and the implementer runs `promises.py proof --scratch "$SCRATCH" --fault
<#> -- '<command>'` before the fix (red) and after (green), the command quoted.
Then the program again; no third look. This session checks each `PROVEN` row's
command is the checker's `PROOF:` command and runs that proof once itself. A
new `FAIL` row there has no proof: `STATUS: partial`. Every fault `PROVEN`: name each with its proof in
**Verified:** and in the commit message. Otherwise `STATUS: partial`, the card
stays open. A blocker's repair, this one or a Phase 6.8 `BLOCK`'s, adds its
guarding test or line: `RULE: <#> => <test id | path:line>`.

**A later run's rows are owned too.** A `FAIL` in any later run of the program
(after a repair of any kind, or `--closing`) is a finding: to the checker while
a look is unused, else `STATUS: partial`. A `HAND` or changed `JUDGE` row nobody
is left to answer is reported unchecked and blocks the close.

**A kit half brought up to date.** If `.claude/agents/{{P}}-bug-auditor.md` has no
`## The promises` section, the kit is incomplete: also run the reviewers its own
briefs describe (the verifier, and each `-integration-reviewer` row).

- `ITERATE` → close the window (`python3 .claude/skills/shunt/exempt.py off`),
  then the one repair takes the **in-scope findings only** and the FAIL rows.
- `SHIP` → consume the reviewers' results, then Phase 7.

**Out-of-scope rows never drive an iteration.** Before any re-dispatch, and on
`SHIP` alike, file each row `{{P}}-bug-auditor` marked `In scope: no` as a
**Prep** card with `dark_army_add_card` — same-theme rows merged into one card —
using the plan-mode shape: `title` the finding as an imperative change,
`summary` one sentence a non-developer could read, `notes` beginning
`Follow-up from: <card title or plan slug> — <abs plan path>, audit iteration
<n>, finding #<k>` then the finding's *Why it breaks* and *Fix* columns (for a
reviewer row: the phase, the reviewer, the finding's first words, then its
*Impact* and *Fix*), `tool` the assistant running this, `stages: ["{{P}}-planner"]`. The card lands in
Prep whatever the tool's reply says. From iteration 2 pass the titles of every
card filed and every follow-up listed so far to the auditor as
`filed_followups`.

**Never file what the plan names.** The planning run filed every `## Out of
scope` follow-up; a second copy sits in Prep until Refine finds the work
planned or done. A finding or `FOLLOW-UPS` line the plan's `## Out of scope`
already names is reported by title, not filed.

**A defect the app already had** (a real `PRE-EXISTING` bug, an auditor
`BASELINE:` line, anything a role saw break outside the plan) goes to
`dark_army_report_issue`, never `dark_army_add_card`; a refusal goes under
`Follow-ups not filed`.

**When `dark_army_add_card` is not among this session's callable tools** — Grok never
has it, and a session keeps the tool list it was born with — the rows go under
a heading **`Follow-ups not filed`** in the Phase 7 handoff, one line each in
the same `Follow-up from:` form, and the same lines are appended to the plan
under `## Iteration log` as a dated entry. A follow-up is **never dropped** and
never becomes a fix round.

**An out-of-scope row marked `ESCALATE`** — a FUNC blocker the auditor placed
outside the plan, or a `BLOCK` a `Reviewers`-table reviewer marked `In scope:
no` — stops the run and asks the person, through the question route Phase 6.5
states, in five parts: **requirement** (what the plan promised), **expansion**
(what the finding would add), **smallest compliant alternative**,
**consequences** (of fixing here and of not), **recommendation**. Three
options: **fix here** — one `{{P}}-implementer` dispatch with that finding as
`gaps`, counted against Phase 6.5's six and recorded in the plan's
`## Iteration log`, then rerun affected verification and the checker that
raised it (delta mode), ledger `reason: audit`; **file it** — the Prep card above, and the run continues;
**stop** — hand off with `STATUS: partial`, the card left open. A second
`ESCALATE` on the same theme in a later round is a repeat and goes to **file
it** by default, so the ceiling is not laundered. This is the second question of the
run's own, beside the spent-budget question — the spent repair rounds are the third way a run ends on the person — and the same rule
applies: never decide it yourself.

### Phase 6.8: conditional domain review

`docs/context.md` has a **Reviewers** table: one row per domain reviewer, each
with a path regex. A row whose agent ends in `-integration-reviewer` spawns
nobody: its match is the checker's `installed`, and the checker reads that
agent's brief for the questions. A table's sentence "spawns every reviewer that
matches" is read this way. Every other row (`-security-reviewer`,
`-app-reviewer`, a project's own) spawns its agent; an app reviewer that
stopped the card looks again once, like the checker. Phase 6.6's `gate.sh lane` already matched every row's
regex against the delta's paths (`$SCRATCH/ship-delta-paths.txt` — the run's
own changes, never the baseline's) and printed the rows that hit under
`reviewers:`. Each such row that matched gets its reviewer spawned: show the **Watch** banner
(`banners/reviewer.txt`) and spawn that agent with `plan_path`, `context_path`
and the baseline paths. Open the shunt exemption window first — `python3
.claude/skills/shunt/exempt.py on`.

**The path regex is a floor, not a ceiling.** It misses domain-relevant work
that touches none of those files — a new outbound network call, a new
background task or timer, a new file read off disk at runtime, new parsing of
output the project does not own, a new persisted key. When the diff does any
of those, spawn the relevant reviewer on judgment and say why — except where
the table is followed by a line `**Only these paths:**
\`{{P}}-security-reviewer\``: then that reviewer is spawned on judgment only
when the change touches a key, publishing or usage counting. A `BLOCK`
verdict returns to `{{P}}-implementer` and does not count against the checker's
two rounds — domain fixes are never traded away for loop budget — but
the repair dispatch is counted against Phase 6.5's six. After a repair a
`-security-reviewer` whose regex still matches the refreshed delta (`gate.sh
lane`) is re-run in delta mode until clean, a reviewer's verdict being tied to
the delta digest it saw; another reviewer that stopped the card looks once
more; an `-integration-reviewer` row never.
A `BLOCK` the reviewer marked `In scope: no` does not return to the
implementer: it is escalated as Phase 6.7's *Out of scope* paragraph states,
and the reviewer's `WARN` and `NOTE` rows marked `In scope: no` are filed as
Prep cards the same way.

**The exemption window is closed before any repair and at the handoff.** A
reviewer `BLOCK`, a `FAIL` or an `ITERATE` runs `python3
.claude/skills/shunt/exempt.py off` before the `{{P}}-implementer`
re-dispatch, so the implementer works under the guard; Phase 7 runs it once
more. Read access inside a read-only role is never restricted — a reviewer
refused a read anyway runs `python3 .claude/skills/shunt/exempt.py on`
itself (`references/common.md`, *The handoff packet*).

## Phase 7: handoff

Close the shunt exemption window first: `python3 .claude/skills/shunt/exempt.py off`.

Same principle as Phase 5: lead with plain language, reference technical detail by
path. Open with a 2–4 sentence plain-language summary of what the user can now see
or do (mirror the plan's `## What this does` register), then report:

- plan path, with `## Acceptance criteria` checkboxes updated to reflect verdicts
  — point at the file rather than pasting the criteria list
- files changed (`git diff --stat`), with the Phase 0 out-of-scope paths excluded
  from the count so the number means something
- gate results, one plain line each ("the whole test suite passes") with the raw
  output available on request, then the lane (`Lane: fast (…)` or `Lane: full`)
  and any `PRE-EXISTING` or `IN-FLIGHT` ids the implementer or the checks
  classed, by id, each with its class — never fixed here, named so the person
  knows the red is not this card's
- outstanding MANUAL items as a **numbered checklist somebody can follow** —
  what to open, what to press, what they should see — each ending in its
  one-line `Why not automated:`, and the absolute path of the check file that
  holds them (`manual-check/<YYYY-MM-DD>-<slug>/check.md`, Phase 7b)
- any WARN or NOTE a domain reviewer left — one plain sentence each
- follow-ups filed as Prep cards, by title; those that could not be filed
  under **`Follow-ups not filed`**, each line in the `Follow-up from:` form

**A card that closes to Done commits its work, manual check or not.** After
`dark_army_close_card` succeeds (Phase 7b), and after any check the project
requires before a commit, commit with a real message — what changed and why.
On a `card/` or `batch/` branch inside a `.worktrees/` folder (Phase 0 step
1), `git add -A`. Anywhere else, `main` included, stage **by path** only this
run's delta — `$SCRATCH/ship-delta-paths.txt`, never the plan or the check file (both are git-ignored and never committed), and never `-A`: other sessions edit the same checkout at once. In a batch,
one commit per card, after that card's close. A run left open commits
nothing. Never push, merge or tag; the person merges the branch.

**The plan's Status line is the handoff's, at the main checkout.** Once the card has
closed to Done and its commit is made, set the plan's `- **Status:**` header to
`implemented` in the file at the card's `plan_path`. That is the main checkout's
absolute path, from a card worktree too. Like every edit to the plan (Phase 6),
it is made there: the plan is the one file outside its card folder a run writes. It is allowed because `plans/` is crew output the
pack's ignore list keeps out of git, so no branch, merge or review delta carries it.
Never copy the plan into the folder to make the edit, and never stage it. A run
left open leaves the line as it was.

Run `loop.py close` (`python3 .claude/skills/buildidea/loop.py close --help`
is the procedure; `--friction` is what slowed the run, or `none`; one `--rule`
per `RULE:` line). File a `FRICTION NEW` title as one Prep card with
`dark_army_add_card`, notes beginning `Friction from: <card> — <plan>`, else
under `Follow-ups not filed`; list each `RULE ok` in the report and the plan's
`## Iteration log`.

**The very last act is the close-out**, after the completion report below
is printed: `SCRATCH="$SCRATCH" bash .claude/skills/buildidea/close-out.sh --done`.
It frees the baseline worktree and, when Dark Army's board shows this
session's card in Done (Phase 7b's close went through), closes this terminal
— the work is on the card, so the tab has nothing left to read. After a close
say nothing; when it prints a `close-out:` line instead (a refused or missing
close, a run left open), end the turn on that line, verbatim. Never retry a
refusal and never `/clear`.

**End the handoff message with the standard completion report.** This is on
disk here, and not only in a hook, because Codex has no hooks and this is the
only route by which a Codex-run pipeline produces it:

```
## Work done

**Asked:** <the request, one or two sentences, in the user's terms>
**Changed:** <what changed, up to ~6 short bullets or sentences; file paths welcome>
**Verified:** <each check that ran and its result, in plain words>
**Unchecked:** <numbered steps a person can follow — open this, press that,
  expect this — then one line beginning "Why not automated:"; or exactly
  "Nothing - every check above ran.">
**Card:** <"Moved to Done: <one-sentence note>", plus " — check: <absolute
  path of the check file>" when one was left, or "Left open: <why>" when the
  run stopped short — reflecting Phase 7b's outcome below>
```

The four labelled lines always appear in that order; an empty section says so
out loud ("Nothing - every check above ran.") rather than going quiet; the
whole report stays under ~25 lines; and the message carries no `bob-tldr` and
no `bob-actions` marker — a completion report is the end of the work, not a
wait.

### Phase 7b: close the card once every check ran or is written down as a check file

A session started before the rename carries the same verbs as `bob_*`; a
session keeps the tool list it was born with.

If this session was started from a Dark Army board card and the tool `dark_army_close_card`
is available, calling it is the **required last act** of a card-bound run whose
gates hold — not an optional extra. The note is the report's substance
distilled: at most two sentences drawn from the `**Asked:**` and `**Verified:**`
lines (the store clamps it at 400 characters, so never paste the report). When
the card stated a success criterion, **the note's second sentence says how the
result meets, or does not meet, that criterion** — the checker's
`Success criterion` row, in one plain sentence.

**Only when every one of these holds:**

- either `VERIFY VERDICT` was `PASS` or `PASS-WITH-MANUAL` and the checker
  returned `SHIP`, or every fault of repair 2 is `PROVEN` with no new `FAIL`
  row: no known fault without its proof
- every MANUAL item is on disk as a check file that passes the check (below)
- no `FAIL` row the checker has not overturned, and no unanswered row, in the
  program's last run
- no domain reviewer returned `BLOCK`

A finding marked `In scope: no` — filed or listed — never blocks the close; an
`ESCALATE` row awaiting the person's answer does, because the run ended on that
question.

**What you ran is evidence; a leftover check is a file.** What you drove
yourself is written, before any board call, as
`manual-check/<YYYY-MM-DD>-<slug>/evidence.md` at the project root with its
screenshots and logs beside it (`manual_check.py --evidence-template` prints the
shape), and `python3 .claude/skills/buildidea/manual_check.py --evidence <file>`
must print `ok`; pass its absolute path to `dark_army_close_card` as `evidence`.
`Result: failed` never closes a card, and you never write Passed into a person's
check. Every MANUAL item no tool could make is written as `check.md` in the same
folder (`manual_check.py --template` prints the shape), git-ignored, its first
line under `## Why not automated` beginning `feel:`, `device:`, `judgement:`,
`outside:` or `no-driver:` (what was tried); `manual_check.py <file>` and
`--reason <file>` must both print `ok`. The run's checks share one file unless
they are genuinely separate. Dark Army takes no manual checks, so nothing is
flagged: the file's absolute path and its numbered steps with the `Why not
automated:` line go under **Unchecked:** in `## Work done`; then
`dark_army_close_card`.
The `**Card:**` line reads `Moved to Done: <note> — check: <absolute path>`.

A MANUAL item that is only a sentence in the terminal does not qualify: what
nobody has verified must be somewhere a person will find it.

**The `## Work done` report prints either way.** The gate decides what the
`**Card:**` line *says*, never whether the report appears.

A freshly initialized Codex board MCP can expose `dark_army_close_card`; it changes
only the bound card, not the terminal. After all gates and reviews pass — with
no outstanding manual work, or with every leftover check written down as a check
file — call it when available and report its actual success or refusal; a
check that is written down is checked as far as this run can take it, and no
longer holds the card back. Never claim Done from a
report, silence or session exit. Dark Army
takes no manual checks: write the check file, close
the card, list the exact unchecked steps and `Why not automated:` in
`## Work done`, and do not claim a manual flag was written. When close is absent or refused, name
the missing tool or returned reason on `**Card:**`. Tool lists last for the
session lifetime; a newly installed tool needs a new session, not retries.
Card closure and the private planning-terminal close are separate outcomes.

Closing a card is not authorization to push or release. The rule below is
unchanged but for its one exception.

**Commit only a card closed to Done; never push.** Pressing Start on a card
authorises the *work* in that card's plan and, once the card closes to Done,
one commit of that work (Phase 7) — on its card branch, or by path on the
checkout it ran in — nothing else: not a push, a merge, or anything the plan
does not name. Ask separately.

## Phase 8: deploy or release (only when the user explicitly asks)

Deploying is the user's push. The pipeline never does it. When asked, follow the
profile's skill — `/deploy-web` for the web app, `/release-ios` for the phone
app — which is the runbook for what a push to the default branch sets in
motion and how to confirm it landed. Do not improvise a release here.

Prefer several small conventional commits with real reasoning in the message over
one blob — the history is bisectable and the *why* is what a future reader needs.

## Batch: several cards in one session

Entered when the prompt's first line begins `/buildidea batch: implement` — Dark
Army's START n TOGETHER on several planned Backlog cards. The prompt lists
`## Card k of n — <title>` blocks, each with a `Card id:` and a `Plan:`
line. Dark Army binds this session to one card at a time: card 1 at the
start, each next card when you call `dark_army_next_card`. For each card, in
order, one at a time:

1. `SCRATCH=<run scratch>/card-<k>`, then Phase 6 → 7b on that card's plan
   **exactly as a single run**: its own `gate.sh snapshot` baseline (so card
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
4. Run `loop.py close` with that card's scratch, then `close-out.sh` bare with that card's scratch. Never start card
   k+1's implementer before card k's close or next call.

`dark_army_next_card` answers with the next card's title and plan, or says
the batch is finished; refused right after the start, wait a few seconds and
retry once. The batch shares one branch and one worktree, and each card
commits on it; never commit anywhere else, and never push, install or
release. End with one summary
naming every card and the column it actually landed in, then, as the very
last act, run `SCRATCH="$SCRATCH" bash .claude/skills/buildidea/close-out.sh --done`:
it closes the terminal only when every card of the batch is in Done.
