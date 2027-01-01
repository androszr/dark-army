# The crew

Seven helpers do the work on this project. Each one has a file under
`.claude/agents/` — that file is the brief the helper itself reads, written for
the helper. **This page is the one a person reads**: who they are, what each one
does, at which point it takes its turn, and whether it is allowed to change
anything.

Cipher is chief of staff; the other nineteen faces lead product areas. The
steps under a lead keep their canonical agent names. A portrait changes neither
a helper's job nor what it may touch. See [Area leads and areas](area-leads.md).

## The seven

In the order they take their turn.

| Agent | Character | What it does | When it runs | Writes? |
|---|---|---|---|---|
| `bc-card-preparer` | — | Drafts a board card — title, summary, goal and instructions — from a sentence you type. | When somebody presses Prepare on the board. | No |
| `bc-planner` | Overwatch (Cipher's alter ego — chief of staff) | Turns an idea into a written plan a person can read and approve. | First, before anything is built (`/buildidea` Phase 3), and again on `iterate` (Phase 5). | One new file under `plans/`, and nothing else |
| `bc-implementer` | — | Builds an approved plan, then runs the tests and the lint. | When somebody presses Start (`/buildidea` Phase 6). | Yes — source, tests and docs. Never commits or pushes |
| `bc-verifier` | — | Answers *did it do what the plan said*, one promise at a time, without reading the builder's own account of it. | Straight after the build (`/buildidea` Phase 6f). | No |
| `bc-bug-auditor` | — | Answers *is it broken in a way the plan never mentioned*, in the code that just changed, and says of each finding whether it is inside the plan's scope. | Beside the promises check (`/buildidea` Phase 6.7). | No |
| `bc-integration-reviewer` | — | Answers *does it survive being installed* — as a real app, not only in the test suite. | Before release (`/buildidea` Phase 6.8), when packaging, saved data or a press that ends or deletes something changed, and on demand via `/integration-pass`. | No |
| `bc-security-reviewer` | — | Answers *can something outside get in* — the phone, pairing, enrolment, and the secrets the app must never hand out. | Before release (`/buildidea` Phase 6.9) when the change touches a door into the app, and on demand. | No |

The four checkers each answer a **different** question, and the four questions
are what separates them. A finding that belongs to one of the others is that
one's to report.

## Findings outside the plan

The bug auditor and the two reviewers mark each finding as inside or outside
the plan's scope — judged
against the plan's own *Out of scope* list and its acceptance criteria. Only
in-scope findings send the build back to the implementer. An out-of-scope
finding becomes a new card in Prep naming the card and plan it came from, for
the person to decide on; where the session has no card-filing tool it is
listed under *Follow-ups not filed* in the handoff and appended to the plan,
never dropped. A serious out-of-scope finding stops the run and is put to the
person in five parts — requirement, expansion, smallest compliant alternative,
consequences, recommendation — with three choices: fix it here, file it, or
stop. Those three mark; the implementer never answers its own finding.

A defect the app already had, which a run noticed outside its own plan, is
not a follow-up: the agent reports it with `dark_army_report_issue`, which
files one "Bug:" card in a fixed format and, on the person's press (or the
project's switch, for a private repository), opens it as a GitHub issue
(`docs/agent-issues.md`).

## The improvement loop

Three paths close what a run used to forget. The friction and rule paths run
in Dark Army's own checkout and in every project with the agent pack (the same
`loop.py`, `docs/agent-pack.md`); the weekly retrospective is Dark Army's only.

- **Friction.** At handoff the coordinating assistant names the one thing that
  slowed the run most, or says nothing did. `.claude/skills/buildidea/loop.py
  close` checks the title against every card on the board in the project
  (`loop.py dedup`: equal after normalising, or word overlap of 0.6 or more)
  and keeps a marker in the run's scratch folder, so a run files **at most one**
  Prep card. The title carries the prefix `Friction: ` (a title prefix, the
  same convention as `Scout:`; cards have no tag column), and its notes begin
  `Friction from: <card title> — <abs plan path>`. With no daemon the helper
  answers `unknown` and the line goes under `Follow-ups not filed`.
  Papercuts are its any-time sibling: any session may file one the moment a
  skill, brief, hook or helper gets in its way (`docs/agent-issues.md`,
  *Papercuts*).
- **Findings become rules.** A bug-auditor FUNC blocker marked `In scope: yes`,
  or an in-scope integration or security `BLOCK`, ends with the test that
  would have caught it, reported `RULE: <#> => <test id | path:line>`. Only
  agent behaviour no test can observe may take a brief or doc line instead,
  offset in the same file because brief bytes are budgeted. `loop.py close
  --rule` prints `RULE ok` or `RULE missing` after checking that the test
  or line exists. Out-of-scope rows already become Prep cards.
- **The weekly retrospective.** A scout card, **Scout: Weekly retrospective**,
  that a person starts. `.claude/skills/scout/references/retro.md` is its
  procedure: `tools/retro.py` writes the figures, the scout writes the
  report, files at most three Prep cards for the worst trends and files next
  week's retrospective card. Agents only file Prep cards; nothing starts.

**`ship-runs.jsonl`** is the run record, in the state folder, 0600 (in
`paths._PRIVATE_FILES`), one JSON line per finished run, trimmed from 2,000 to
1,500 lines. Fields: `v` (1), `at`, `root` (where the run ran, a card worktree
included), `project` (the project's main checkout; the retrospective reads only
its own project's rows), `card`, `plan`, `dispatches`
(count per reason), `gate_attempts`, `gate_seconds`
(`{gate: {cpu, wall, runs}}`), `pre_existing`, `in_flight`, `verify`,
`audit`, `integration`, `security`, `closed`, `check_file`, `friction`
(`title`, `status`), `rules` (`finding`, `rule`, `ok`), `failed_tests`
(`{gate: [ids]}`, every id seen red in the run's attempt ledger, at most 200
a gate and 300 characters an id, with `failed_tests_dropped` when ids were
cut; `{}` is a run with no red test) and `tests_added` (`{functions, files}`:
test functions added minus removed and new test files since the run's
baseline commit, as `loop.py tests-added` prints; Python, Swift, JavaScript and
Blood) and `test_proof` (`new`, `before`, `planted`, `weak`, `not_proven`,
`mistakes`, `caught`, `seconds`, `first_weak`, `survived`, numbers from the `proof.json` that
`proof.py report` wrote; `proof.py figures [--days 30]` prints a line per
project and the retrospective's `tests_proven_share` folds it). A row without
`failed_tests`, `tests_added` or `test_proof` means not recorded, never none or
zero; `tools/suite_cost.py failing`
lists the tests red on most cards, and a test that never fails is not thereby
safe to delete. It is a persisted
shape: readers ignore unknown keys and default missing ones. The event log
keeps only a day, so the retrospective's API-error figure is the last day,
machine-wide.

## The step map

`/buildidea`'s route is also declared once, as data, in
`.claude/skills/buildidea/step-map.json`: four modes (`plan`, `plan-batch`,
`implement`, `implement-batch`), each a list of steps of one of four kinds
(`script`, `judgment`, `review`, `person`), every outcome naming the step it
leads to and the prose phrase it transcribes, and the caps (two verify
cycles, three audit iterations, six implementer dispatches, two preflight
rounds). An implement run has one full test run (`full_run`) between its last
review and the handoff. It is **advisory**: the references stay in charge, no run is told to
obey the map, and where the two disagree the prose wins and
`host/tests/test_ship_step_map.py` fails. Whoever changes a branch in
`references/plan.md`, `references/implement.md` or the failure table in
`references/common.md` changes the map in the same edit.

`python3 .claude/skills/buildidea/step_map.py` has four commands: `validate`
(the map is consistent), `drift` (every step, outcome and cap cite is found in
the prose, and every `Phase` heading, arrow bullet, bold cap phrase and
failure-table row in the prose is in the map; only those patterns are the
coverage, so a branch written as an ordinary sentence is caught only through
its cap or table row), `check --path <file>` (a run's recorded path is a legal
walk, with `inferred:` lines where a person step the run passed through is not
recorded) and `next --mode <mode> [--path <file>]` (what comes next; says
`unstated` where the instructions name no next step, as after the third audit
round). The six recorded step ids (`preflight`, `verify`, `audit`,
`integration`, `security`, `repair`) and the verdicts (`pass`, `warn`,
`block`, `skipped`) are the vocabulary of the run path the board records for
a card.

## The card is the handoff

Pressing Refine or Start opens a brand-new session that has none of the
conversation that wrote the card. The card, and for Start its plan, is
everything that session gets, so whatever was decided has to be written on
it. A card with empty boxes stays in Prep until somebody fills them in. The
list of boxes a ready card holds is in `docs/context-board.md`,
*A complete Prep card is the handoff*.

**Tests first.** An implement run writes the plan's tests before any product
file and runs them once with `.claude/skills/buildidea/tests_first.py red`,
which saves a record in the run's scratch (`tests-first.json`): the tests and,
where the runner prints names, which failed, which were already green and which
never ran. A collection, import or compile error is *never ran*, not red. `check`
says `CHANGED SINCE` when a test was edited after the record. A plan with nothing
testable says so with `none`. The verifier runs `check`, re-runs the tests
itself and reports one line,
`Tests first: RED BEFORE / NEVER RAN / NOT FIRST / NOT RECORDED / NONE / INHERITED`,
that never fails the run. It is the author's report, never a gate. `INHERITED`: the card was started again and an earlier run had
left its product files, so no test can be shown to have failed before them. A finished card lists its tests first.

**Test proof.** The standard is `.claude/skills/buildidea/references/good-tests.md`
(shipped with the pack). The author of a test never proves it: the verifier does,
with `.claude/skills/buildidea/proof.py`, in throwaway copies holding only what
git lists. A Python test whose only change is rows taken out of its table (how
the test budget is paid) is not one of them. `before` runs the card's test files against the code as it was;
`plant` changes one text in a changed product file (never a test) and runs
again, after an unplanted run that must be green. A verdict is `PROVEN before`,
`PROVEN planted`, `WEAK` (`survived`, `wording`, `fixed_wait`, `own_copy`) or
`NOT PROVEN` (`time`, `unreadable`, `no_build`, `no_safe_mistake`, `not_tried`).
A test that reads source text is never proven by a red before: it needs one
mistake that turns it red and one harmless change that leaves it green. A
repaired or removed weak test stays counted (`first_weak`, and every planted
mistake in `mistakes`, `caught` and `survived`). A
`WEAK` test fails the first verify pass once; after that it is left to the
review, which reads new tests first. `NOT PROVEN` fails nothing.

**It starts only test commands it knows** (`known_command`), judged by the last
part of the program's path: `pytest`, `python -m pytest` or `-m unittest`,
`swift test` or `swift build`, `cargo test`, `blood test`, `xcodebuild test`,
`node --test` (with no code on the command line), `vitest`, and `npm`, `pnpm`
or `yarn test`. A shell, a script or anything with a launcher in front is
`REFUSED` and nothing runs: name the runner itself. A project whose gate is a
shell script names the runner inside it.

The copy is sealed with `sandbox-exec`: it writes only inside itself, talks only
to this Mac, and reads neither the project's data folder in the home folder
(`~/.<folder name>`) nor the checkout's own `.dark-army`, `.bob-companion` or
`.env*` files. Which of the person's private folders it is refused depends on
the seal. The helper's own shorter profile refuses a list (`PRIVATE_HOME`).
Dark Army's `tools/fault_box.py` refuses only the folders it names itself (Dark
Army's, the agents', SSH, the keychains and `~/.claude*`), so there `~/.config/gh`
or `~/.fly`, say, can still be read. It opens no USB
device or serial port, reaches no phone-tool server and starts no flashing tool
(`adb`, `fastboot`, `mtk` and their kin). The USB doors are refused by Apple's
class names, and an unknown name refuses nothing, so a new macOS needs them
checked (`ioclasscount`). `CLAUDECODE` is passed on, so a tool can still tell an
assistant started it. Dark Army's checkout uses `tools/fault_box.py` (the helper
adds these refusals to its profile) while that file and `tools/suite_lock.py`
are what `main` holds; a card that changed them gets `no_build`, never a weaker
seal. A compiled run waits in the queue unsealed, so there a card that changed
anything the queue can load or start gets `no_build` too: anything under
`tools/`, `host/dark_army_daemon/machine_link.py` and `machine_projects.py`, and
`gate.sh`. A project without a fault box gets the shorter profile. The helper
proves only the checkout it sits in. It sits under the
run's scratch folder when that path is short enough for a test's socket, else in
the system's short temporary folder, and is removed after each run. Blood's cache
is put beside the copied tree, because Blood refuses one inside it. **The Mac
window's Swift tests cannot be built inside the seal** (SwiftPM writes to the
user's temporary folder and `~/.swiftpm`): they are `NOT PROVEN no_build`, so no
figure for them is claimed. The iPhone simulator cannot be sealed: only an
`xcodebuild test` of a fixed shape runs, in the copy, through the copy's own
`gate.sh simulator`, never planted in code that sends, deletes, stops, signs or
pairs, only in an app `.swift` source, and not at all on a card that changed the
project file, a scheme or a package manifest, or changed `gate.sh`, each
measured from where the card left `main`. The copy's own `gate.sh` and build
files are compared with it again before the copy first runs, so a patch of the
caller's cannot change or add one. A build file is every file inside a
`*.xcodeproj` or `*.xcworkspace` folder, anything else of such a name, and `.pbxproj`, `.xcscheme`,
`.xcconfig`, `.xctestplan`, `Package.swift` and `Package.resolved` wherever they
sit, in any case of letters. A linked folder refuses the run, except the copy's
own link to the checkout's installed `.venv` or `node_modules`, and the run
folder, the project and the workspace must be folders of the copy's own, not
reached through a link or inside an installed one. That run builds and runs the card's own code
unsealed.

**Accepted limits.** An edited `proof.py` or `tests_first.py` still runs under
the same permission row, without a question. Code committed straight onto
`main`, or a `main` moved by hand, counts as reviewed. A renamed flashing tool,
or one run as `python …/mtk.py`, passes the name rule; the USB rule is what
stops it. No real device has been refused: the rule's form is tried on a
harmless part of the Mac. Any accepted test may itself start programs, so the
seal is the wall, not the list of runners.

Fast tracks and the Delivery Agent's repairs have no second agent and no
proof.

## Area leads and banners

Area selection belongs to the card. Its usual lead is offered in the Area
picker; Start names the session from the area's available pool. Refine
prefers Cipher, the chief of staff. The crew band draws the lead once and
labels the work beneath it with canonical stages, preserving faces already
recorded on older cards.

| Spawn | Banner identity |
|---|---|
| `bc-planner` | Overwatch, Cipher's alter ego — chief of staff |
| `bc-implementer` | bc-implementer |
| `bc-verifier` | bc-verifier |
| `bc-bug-auditor` | bc-bug-auditor |
| `bc-integration-reviewer` | bc-integration-reviewer |
| `bc-security-reviewer` | bc-security-reviewer |

The eight briefs live under `.claude/leads/` and ship through the managed
agent pack. They guide an area's work and grant no additional permissions.
Model settings and callable role identities remain attached to the standard
agent names, not the cast.

## What each helper reads

Every helper reads `CLAUDE.md` — the compact root — and `AGENTS.md`
completely, then its own brief whole, then the subject documents
`docs/agent-context.json` selects for the plan's surfaces and the changed
paths (`docs/context-board.md`, `docs/context-panel.md`,
`docs/context-host.md`, `docs/context-development.md`). The rule is
conservative: an unmapped path, an unknown surface or an empty scope selects
every subject document, and a reviewer derives its own set from the plan and
the delta rather than inheriting the implementer's. The
`/buildidea` skill itself is one workflow in three references
(`.claude/skills/buildidea/references/`) behind two thin adapters, one per
assistant. What that costs and saves in bytes, and what was **not** measured,
is `docs/ship-efficiency.md`.

## Which model each one runs on

The current defaults are defined in `agent_models.SHIPPED` and each role's
resolved configuration; the Codex shims under `.codex/agents/` are pinned to
`agent_models.SHIPPED` by `test_agent_models_own_checkout.py`. Machine and
project choices may override these.
Read the actual `model` field; do not copy a model identifier from an old plan.

**The approved table** is `agent_models.ROLE_TABLE`, the one place to edit;
`SHIPPED["claude"]` and `SHIPPED_EFFORTS["claude"]` are derived from it. Each
cell is a preferred pin and a thinking level, and a slot ships the pin only
where `dispatch.MODELS["claude"]` offers it, else its family alias, so the
table picks the 5.6 ids up the day the model list names them:

Opus 5.6 (`claude-opus-5-6`): `chief` high, `lead` medium, `refine` high
(the planner session), `planner` high, `verifier` high, `security-reviewer`
medium, `review` medium (Review & merge, card review, `/review`). Sonnet 5.6
(`claude-sonnet-5-6`): `main` medium (the builder session: Start, queue,
restart, merge Fix, consult, maintenance), `implementer` medium,
`bug-auditor` medium, `integration-reviewer` low, `card-preparer` low. The
small `claude -p` helpers and the shunt `worker` stay `haiku` at Default.

A model picked by hand on a card, or for one project, still wins. Every
launch asks `_role_launch` (which asks `_agent_model_for` / `_agent_effort_for`)
for its slot; Chief and Lead Agents pass `--model --effort` through
`dispatch.mission_argv` (a router or local tab keeps its own single `--model`),
and an account hand-off continues the slot of the session it continues. A
pinned id also gets `--fallback-model <family alias>`, so an account that
cannot use it carries on with the older model and the row says so. The
one-time reset (`ROLE_TABLE_VERSION`, `agent_models_role_table`) drops the
stored machine-wide Claude cells once so the table shows through; project
overrides stay. Each run's `outcome_runs` row records `role`, `planned_model`,
`planned_effort` and `observed_model`.

Change it once for the whole machine under **Agent models** in Dark Army's
settings; a project under **Projects** may say otherwise for any single row
(**Inherit** keeps the machine-wide value). A card that names its own model
still wins for Start. The choice reaches a project's briefs at the press
(and on every install and launch resync); the main-session slots (`main`,
`refine`, `review`, `chief`, `lead`) are applied at every launch that has one.

The shared pack includes generic integration and security reviewers; profiles
may supply more specific briefs.

`bc-implementer` and `bc-verifier` carry `experimental: cacheTtl: 1h`, so what
they read is kept for an hour, not five minutes. **Agent models** leaves it
alone. It is ignored on usage credits, and its maker marks it experimental.
The Codex, Grok and pack copies have no such line. To undo it, remove the two
header lines, `test_the_real_briefs_keep_the_one_hour_memory` and this paragraph.

A helper on the five-minute memory that ends its turn on its own background command is kept awake by the hook handler for up to 34 minutes; one that has handed in its report, or stores for an hour, is not (`docs/session-state-contract.md`, *A waiting helper is held awake*). Creating the empty file `~/.dark-army/waiting-helpers-off` turns that off for every helper within seconds, and deleting it turns it on.

### Own-terminal builders: the trial

**Cause.** A terminal that sends a `general-purpose` helper to write code gives
it the terminal's own model, which is the dearer one; the project's
`bc-implementer` brief pins the cheaper one, and nothing said which to send.
The root rules now name `bc-implementer`.

**Who is in it.** A `bc-implementer` sent with no model named, by the person's
own interactive Claude terminal in Dark Army's own checkout. Card sessions,
the Lead, Chief, Delivery and Scout Agents, reviewers and other projects are
not asked about; a named model is used and not counted.

**Turns.** Six builds, cheaper then dearer. Before the spawn the hook asks
Dark Army (`builder_spawn`); for the dearer arm it adds `model: opus`, for the
cheaper one nothing (`sonnet` resolves to an older model). A helper naming a
build's `.worktrees/` folder joins it, keeps its model and adds to its cost.
A build whose helper never appears, or replies on another model, is void and
gives its turn back. Only builds under the same review rules are compared: a
change of rules starts the six again.

**Following a build.** Landed: a commit subject on `main` appears in the
builder's own commit commands or written files. Review stops: the verdict
words of the reviewers' reports. Cost: the builder's and its repairs', at list
prices from `history.db`. A build closes 6 hours after it landed and fell
quiet, or after 72 quiet hours.

**The rule.** When six are closed, or after 21 days, the cheaper model stays
only if each model has three builds, two landed and two with a readable
review, every cost is known, reviews stopped the cheaper builds no more often
and each landed cheaper build cost at least 30% less. Otherwise every such
builder runs on the dearer model from then on. One Prep card says which, with
the numbers; Dark Army follows the answer by itself. State:
`~/.dark-army/builder-trial.json` (`builder_trial.py`,
`daemon_builder_trial.py`).

**To undo it,** remove the `_builder_model` call in the hook script: spawns
then run as written.

## Running a card with a partner

A card has a switch, **Run with a partner** (`with_partner`, off by default,
Claude cards only, set on the Mac by a person and refused by the sealed
doors). When it is on, Start's prompt gains a `Partner: on` line, the
`/buildidea implement` packet carries `partner: on`, and the **lead**
(`bc-implementer`, on the `implementer` slot's model) may hand a long
fix-and-check loop to the **partner**, the cheap `worker` slot's model, with
`python3 .claude/skills/shunt/check_loop.py` (shunt skill, *When to hand off a
check loop*). No new Agent models slot exists.

The partner is fenced by the assistant's own flags on the helper's command
line, not by its prompt: Bash only as `bash <a script the wrapper wrote>`, one
exact rule per check, each check being the first backticked span of a line in
the plan's `## Acceptance criteria`; Edit and Write only on the files the
plan's `## Files to change` and `## New files` tables list, never under
`.git/`, `.claude/`, `plans/` or a key folder; no web, MCP or settings; a cap
on money (`--budget-usd`), turns (`--max-turns`, counted by the wrapper
because this CLI has no turn flag) and time (540 s). The wrapper runs every
check itself afterwards, so `outcome: done` is the wrapper's own reading. The
outcomes are `done`, `stuck` (the helper's last message began `stuck:
<question>`), `budget` and `failed`; every edit comes back as a diff the lead
reads before keeping it, and `--undo <id>` restores the pre-images only where
the file still holds the helper's bytes.

The residual risk is stated: a check runs code the partner may have edited in a
listed file, with the lead's own power and the network. An OS-level sandbox is
a follow-up. The switch is a statement, not a permission: the wrapper cannot
see the card, and the `opted_in` analytics property shows a lead that ignored
its brief.

The finished card's record says what the partner did ("The partner took 3
check loops: 2 done, 1 stuck; 84 turns; partner cost $0.41",
`work_record.partner_words`), on the Mac and the phone, with the partner's cost
kept apart from the lead's `run_figures`.

**Dark Army does not route whole cards between models automatically.** The
evidence is against it: in the article the scout report *Collaboration beats
routing (revisited)* rests on, routers that pick one model up front scored
38.8% (Auto Router) and 36.7% (Jev Router), below the no-choice frontier,
while a strong lead handing pieces to a cheap partner matched the strong model
alone at about half the cost. The switch stays **off by default** until the
planned side-by-side measurement says pairs are as good and cheaper; that
measurement gates any change of the default.

## Local Codex roles

This checkout keeps seven same-named `.codex/agents/*.toml` definitions beside
its seven authoritative `.claude/agents/*.md` briefs. Planner and implementer
use `workspace-write`; the preparer and four reviewers use `read-only`. Every
shim requires complete reads of `AGENTS.md`, `CLAUDE.md` and its own brief, and
keeps the existing high reasoning effort; its `model =` line, like each Claude
and Grok brief's `model:` line, is pinned in place from **Agent models** by
`pack_install.pin_own_checkout`. Otherwise these local files are maintained
separately; Dark Army's own checkout is excluded from pack installation.

Ship checks the actual callable canonical roster before dependent work. Passing
TOML/roster tests does not prove the current host loaded a role: a fresh session
must expose and successfully spawn `bc-security-reviewer` by that `agent_type`.
The [Codex ship troubleshooting ladder](codex-ship.md) records this check and
separates discovery, graph, board and close-out evidence.

## Local Grok roles

Seven same-named `.grok/agents/bc-*.md` shims point at the same briefs. Each
carries one **Capability** line — read-only for the preparer and the four
reviewers, edit-the-checkout (never commit or push) for planner and
implementer — pinned against the role by `host/tests/test_agent_briefs.py`.

## The shape a new agent file copies

Every agent file that carries an introduction opens with the same blockquote,
with the same labelled facts in the same order, directly under the frontmatter:

```
> **What I do:** <one or two plain sentences.>
>
> **When I run:** <the phase in words, plus the `/buildidea` phase number in
> parentheses where one exists.>
>
> **What I may touch:** <the write scope, in plain words.>
>
> **Common failures:** <only where the file has one; today only bc-planner does.>
>
> **Codename:** <the character, and the sentence saying the codename is
> cosmetic.>
```

The frontmatter `description:` says the same three things in three sentences —
what it does, when it runs, what it may touch — in words a non-programmer can
act on. It is not only decoration: `card_prepare.read_roster` hands every
agent's `(name, description)` pair to the Prepare helper, which picks a card's
expected specialists from it.

**`bc-card-preparer.md` is the one exception, deliberately.** Everything below
its closing `---` *is* the prompt Dark Army sends the Prepare helper — see
`card_prepare._body_after_frontmatter` and `read_brief`, and the byte-for-byte
pins in `host/tests/test_card_preparer_brief.py`. A blockquote added there would
ride inside the helper's prompt on every Prepare. That file's `description:` is
rewritten in this shape; nothing below the frontmatter changes. Its plain
sentence, its turn and its character are the row above.

## The words the read-only helpers share

The four checkers state their write scope in identical words, so four
different-sounding promises stop reading as four different promises:

```
> **What I may touch:** Nothing. It reads, searches and runs commands, and
> never edits a file — the `tools:` line in this file's frontmatter is what
> enforces that, not this sentence.
```

That last clause is the important one: the `tools:` line in the frontmatter is
the guarantee. Prose in a brief is a statement of intent; the tool list is what
the harness enforces.

## Adding one

A new helper needs four things, not one:

1. A file under `.claude/agents/`, in the shape above, plus an un-ignore line in
   `.gitignore` (the directory is ignored with a per-file allowlist).
2. A stage description in `Specialists.table`
   (`panel/Sources/BobPanel/Specialists.swift`, byte-mirrored in
   `ios/BobPhone/Specialists.swift`) and a name in
   `host/dark_army_daemon/crew.py`'s `ROLES`, so the board can label it. `host/tests/test_agent_briefs.py` refuses an agent file with no
   stage and a stage with no agent file.
3. A row in this table, and a row in `.claude/skills/buildidea/SKILL.md`'s spawn table
   if `/buildidea` is to spawn it.

4. A same-named `.codex/agents/<role>.toml` referencing the authoritative brief,
   with the correct sandbox, plus a fresh-session native discovery check.

## The lint every skill and brief passes

`python3 tools/skill_lint.py [--report]` reads every
`.claude/skills/<name>/SKILL.md` and every `.claude/agents/*.md` and prints
one line per broken rule, `<path>: <rule>: <what was measured>`; it exits 1
on any, and `host/tests/test_skill_lint.py` runs it inside the host suite, so
CI refuses a change that breaks one. It is stdlib-only and offline. The
listing budget counts characters because the standard library has no
tokenizer; the figures come from Uber's agent-skill checks
(<https://www.uber.com/us/en/blog/optimizing-ubers-agent-skills/>) and the
open Agent Skills format's own limits.

| Rule | Why | Detection |
|---|---|---|
| `frontmatter` | Every loader reads the header first. | Opens with `---`, closes with `---`, has `name` and a non-empty `description`; other keys (`model`, `tools`) are ignored. |
| `name` | The picker and the folder must agree. | `[a-z0-9]` words joined by `-`, at most 64 characters, equal to the folder (skill) or file stem (brief). |
| `description-max` | The format's hard ceiling. | `len(description)` at most 1024. |
| `listing-budget` | Name and description load into every session, used or not, and the briefs' pairs go to the Prepare helper. | `len(name) + len(description)` at most 512 characters (about 128 tokens). |
| `body-length` | A long body costs every run that loads it. | At most 500 lines after the frontmatter. |
| `no-mcp-json` | A server definition travelling inside a skill folder, and through the pack into every enrolled project, is a supply-chain path; the person configures servers in the project's own settings. | No file named `.mcp.json` at any depth under `.claude/skills`, `.agents/skills`, `.claude/plugins`, the pack template's skills and the pack profiles' skills. |
| `references-exist` | A pointer to a file that is not there sends the agent hunting. | Backticked spans and Markdown link targets outside fenced code that hold a `/` and whose first component exists in the checkout or the skill's folder must exist, unless git ignores them (build output); for the pack, inside the rendered project. The same check runs over every other `.md` file in a skill's folder (its reference files, nested ones included), where a path may also resolve against that file's own folder; `host/tests/test_skill_lint_reference_files.py`. Placeholders (`<` `>` `{` `}` `$` `*` `\|`), `~`, absolute paths and URLs are skipped; `NOT_REFERENCES` lists deliberate non-paths with a reason. |
| `numbered-steps` | A procedure with order is followed in order. | Workflow skills only (the body runs a command in an inline span or a shell fence): at least two numbered items or `Step`/`Phase`/`Stage N` headings outside fences, in `SKILL.md` or the `.md` files it names inside its own folder. |
| `recovery-table` | A step that fails needs a named next action. | Workflow skills only: a heading naming failure, error, recovery or troubleshooting (or "goes wrong") followed, in its section, by a Markdown table with a header, a separator and at least one row. |
| `bare-retry` | "Try again" is not a recovery. | No list item or table cell, on its own, reading `try again`, `retry`, `rerun`, `run again` and the like. Applies to briefs too. |

**Structural and style.** The first six rules and `references-exist` bind
every skill and brief. `numbered-steps`, `recovery-table` and `bare-retry`
are house style and skip `STYLE_EXEMPT`: the `gitnexus-*` skills (rewritten
by `gitnexus analyze`) and `shunt`, `knowledge`, `security-audit` (the pack
template is the master; `tools/sync_*_skill.py` copies them). A skill's reference files get `references-exist` alone; the other rules read them only to find a workflow skill's steps and failure table.

**The pack's rendered skills.** `host/tests/test_skill_lint_pack.py` renders
the agent pack (`pack_render.render`) for `web`, `ios` and `both`, with the
longest prefix and a 32-character sample project name, and lints each through
`skill_lint.lint_rendered` in a temporary folder deleted afterwards. The rules
and `STYLE_EXEMPT` are the same. References resolve against the rendered
project, so a path under a folder the pack does not ship is the project's and
is skipped, and nothing is git-ignored. A failure line names the profile, the
rendered path and the master file to edit. The pack's own exception list,
`PACK_EXCEPTIONS` in that test, is listed, reasoned, ceilinged and refuses an
entry that has started passing. The checker stays stdlib-only, because the
render import lives in the test.

**The allowlist.** A skill that fails a rule today is either fixed or listed
in `ALLOWLIST` in `tools/skill_lint.py` as `(path, rule): reason`, the reason
naming its follow-up card. `ALLOWLIST_CEILING` caps the count; raising it is a
deliberate edit in the same diff as the new entry. The test refuses an entry
that has started passing ("delete this entry"), so the list only shrinks. A
skill whose twin is byte-pinned (`.agents/skills/<name>`) is listed rather
than edited, because the twin only syncs from a normal terminal.

**Warnings: shouting and effort phrases.** Newer models take a shouted rule
too literally and apply it where it does not belong, and effort belongs to the
effort level, not to words in a brief. So the lint also warns, by file and
line, on the capitalised words `MUST`, `NEVER` and `IMPORTANT` (case-sensitive:
`Never` and `must` pass) and on the phrases "think hard", "think harder",
"ultrathink" and "be thorough". It reads `CLAUDE.md`, `AGENTS.md`, every `.md`
inside every skill folder, every `.claude/agents/*.md` and the same four sets
inside the agent pack template. It skips fenced code, inline code spans and
identifiers such as `NEVER_RETRY` or `MUST-HAVE` (quoted text is not an
instruction), the block between `<!-- gitnexus:start -->` and
`<!-- gitnexus:end -->` unless it carries `<!-- gitnexus:keep -->` (the tool
writes it and rewrites it on every re-index; a kept block is hand-written), the
`gitnexus-*` skills (same reason) and `security-audit/upstream/` (Cloudflare's
files byte for byte, pinned). `ALWAYS` and `CRITICAL` are not flagged:
`CRITICAL` is a risk level used as an identifier. A phrase split across a line
break is missed. A line reads `warning: <path>:<line>: <rule>: <what>; fix:
<hint>`, rule `shouting` or `effort-phrase`; the fix is a plain sentence of
reason, or a deny row in `.claude/settings.json` or a hook for a rule that must
never break. It prints from `tools/skill_lint.py` before the ok line and from
`tools/ship_efficiency.py inventory --check`, and fails neither; making it a
failure is a later card, once the tree has stayed at zero.
