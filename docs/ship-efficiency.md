# Ship token efficiency — the measured contract

<!-- ship-efficiency: claim key=coverage value=static -->
<!-- ship-efficiency: claim key=runtime_input_reduction value=unmeasured -->
<!-- ship-efficiency: claim key=cost_saving value=none -->
<!-- ship-efficiency: claim key=usage_missing value=yes -->
<!-- ship-efficiency: claim key=reduced_default value=retired -->
<!-- ship-efficiency: claim key=shunt value=unmeasured -->
<!-- ship-efficiency: claim key=observed value=measured -->
<!-- ship-efficiency: claim key=observed_results value=docs/ship-efficiency-observed.json -->

What the *ship token efficiency* plan changed about how much a
`/buildidea` run makes its agents read, what was measured, what was **not**, and
the map that proves nothing was lost on the way. `python3
tools/ship_efficiency.py` computes every figure here from files on disk; it
launches no agent and executes no recorded command. **Static counts,
observed usage and money are three different things and are kept in three
sections below.**

## What changed

- **`CLAUDE.md` is a compact root** — the universal invariants, the
  architecture map and a table naming which subject document holds each
  area's full contract — under a 30,000-byte ceiling
  (`host/tests/test_claude_md_size.py`). The detail moved **verbatim** into
  four subject documents: `docs/context-board.md`, `docs/context-panel.md`,
  `docs/context-host.md`, `docs/context-development.md`.
- **`docs/agent-context.json` chooses documents, never paragraphs.** The
  union of what a plan's surfaces select, what every changed path selects and
  the cross-cutting additions; an unknown surface, an unmapped path or an
  empty scope selects every reference. Uncertainty never selects less.
- **The buildidea workflow is written once.** `.claude/skills/buildidea/SKILL.md` and
  `.agents/skills/buildidea/SKILL.md` are thin adapters; the workflow is
  `.claude/skills/buildidea/references/common.md`, `plan.md` and `implement.md`.
  Plan mode loads common + plan, implement mode common + implement, and a
  change of mode loads the other reference. The generic agent pack has the
  same split under its template, rendered and mirrored by the existing pipeline.
- **Handoffs are packets, not conversations**, the blind verifier's packet
  omits the implementer's report entirely, and repairs pass the changed delta
  and the unresolved findings only (`references/common.md`, *The handoff
  packet*).
- **A command runs once per verifier pass, and no report crosses a role**
  (`references/implement.md`, Phase 6f; `bc-verifier.md`; the implementer
  keeps its own table). The full-suite runs are one per role unless the
  verifier's own `gate.sh reuse` re-proves the implementer's green log.
- **Stale statements corrected**, each named here rather than dropped
  silently: the planner's and auditor's warnings that `CLAUDE.md` still
  documented the deleted menu-bar dropdown; the integration reviewer's threat
  model saying the app talks to nothing on the network (the LAN door and the
  relay are the security reviewer's) and its `NSAlert` sentence; the
  verifier's parenthetical about `test_statusline.py` being known-failing;
  and the TODO rule, which said the file is read whole.
- **Models, reasoning, sandboxes, role independence, the six-dispatch cap,
  the verify and audit limits and the review triggers are unchanged**
  (`host/tests/test_ship_provider_parity.py`, `test_agent_briefs.py`,
  `test_ship_context.py`).

## Static measurements

Byte counts of the explicit load sets — the files a role is told to read
completely — not observed request tokens and not billing. A path is counted
once per load set. The baseline is the tree after the Codex ship reliability
prerequisite landed (`host/tests/fixtures/ship_efficiency/baseline-inventory.json`,
recorded by `tools/ship_efficiency.py inventory --source` on that tree under
the legacy rule: every role reads `AGENTS.md`, the whole `CLAUDE.md` and its
brief; the parent reads the whole skill). **Its `CLAUDE.md` is the saved
pre-ship copy, 140,021 bytes** — the one figure every table here uses and
the same bytes `claude-md-baseline.json` digests; the fixture's `source`
field says so, like the paragraph fixture's. The original audit figures in the plan
(`CLAUDE.md` 139,987 bytes, `AGENTS.md` 6,931, the Claude skill 34,175) are
the same tree a few commits earlier; the post-reliability baseline is the
denominator used here, and the difference between the two is the
prerequisite's own growth, not an efficiency effect.

The "Now" column is the tree on 21 Sep 2026 after the wall-time cuts
(462 bytes under the then 28% ceiling), kept as the record of the
compaction; the subject documents and the briefs grow with the contract (the
shunt delegation section alone added roughly 1.5 KB to every brief between
the two passes), so the figure moves. Since 6 Dec 2026 what `inventory
--check` holds is each role's own budget (below), not this table.

| Document | Baseline bytes | Now |
|---|---:|---:|
| `CLAUDE.md` | 140,021 | 23,429 |
| `AGENTS.md` | 7,232 | 9,038 |
| `.claude/skills/buildidea/SKILL.md` (adapter) | 39,848 | 6,867 |
| `.claude/skills/buildidea/references/common.md` | — | 13,956 |
| `.claude/skills/buildidea/references/plan.md` | — | 15,206 |
| `.claude/skills/buildidea/references/implement.md` | — | 29,445 |
| `docs/context-host.md` | — | 54,627 |
| `docs/context-panel.md` | — | 41,482 |
| `docs/context-development.md` | — | 9,781 |
| `docs/context-board.md` | — | 49,500 |

Three mandatory scenarios, each the sum of every role's load set (the parent
in its mode plus the roles the scenario spawns), measured by
`inventory --root . --check`, which prints their aggregate against the
baseline as information, not a gate. Until 6 Dec 2026 it failed unless the
aggregate was a floor below the baseline (30% until 21 Sep 2026, 28% until
12 Nov 2026, 27% until 1 Dec 2026, 26% until 5 Dec 2026, 25% and then 24%
until the per-role budgets replaced it; the paragraphs below say why). The
figures are 21 Sep 2026's:

| Scenario | Surfaces | Baseline bytes | Now | Smaller by | References selected |
|---|---|---:|---:|---:|---|
| `plan-only` | tools | 346,588 | 125,350 | 63.8% | development |
| `python-only` | host | 658,695 | 508,349 | 22.8% | host, panel |
| `cross-surface` | host, panel | 972,113 | 789,564 | 18.8% | host, panel |
| **aggregate** | | **1,977,396** | **1,423,263** | **28.0%** | |

**Room with a reserve** (22 Dec 2026). `inventory --check` prints `usable
<reader>: N bytes`: the budget less the reader's largest load with 2,000 more
bytes in `docs/context-host.md` (`BUDGET_RESERVE`), and fails with a `reserve:`
line when one is negative, the verdict the two-kilobyte test reaches in a test
run. Nine builds of 22 Dec met it only there. Room was made without raising a
limit, word for word: the terminal pane's socket passage went to
`docs/transport-contract.md`, the build-check, log and rebuild bullets to
`docs/menubar-app-contract.md`, the sped-up split to
`references/implement-speed-up.md`, and `common.md` stopped repeating what
`CLAUDE.md` already says.

**The floor was the aggregate, not the row** (superseded on 6 Dec 2026,
below). The plan's criterion — and the only load figure `inventory --check`
refused on — was the three scenarios *summed* at least `LOAD_REDUCTION`
below the summed baseline; at 30% that was
1,384,177 bytes against the day's 1,346,527, **37,650 bytes of headroom**.
Two of the three scenarios are individually under the floor and that is not
a failure; it is the cost of the cross-cutting rule, stated below.

**6 Dec 2026 — the floor is replaced by per-role budgets.** The aggregate
floor had been lowered five times (30% → 28% → 27% → 26% → 25% → 24%)
instead of cutting contract text, and it sat 106 bytes under its ceiling
(`scenario loads: 1,977,396 -> 1,502,714 bytes (24.0% smaller)` against
1,502,820), so almost any edit to a brief or a subject document turned it
red. On the person's instruction `inventory --check` now judges **each
reader against its own budget**: every role, and the parent in each of its
two modes, may not load more than its entry in `ROLE_BUDGETS`
(`tools/ship_efficiency.py`). A role's load is the largest load set it
reads across the three mandatory scenarios. The check prints one line per
reader — `budget <who>: N of B bytes (~T tokens est.), L left`, the token
figure at four bytes per token and never gated on — and the aggregate line
above keeps printing, suffixed `— information, not a gate`. A reader with
no budget, or a budget for a reader no scenario measures, is a problem by
name, never a silent pass. The budgets were set on the committed tree at
`59bb02d2` by one rule, the measured load plus `BUDGET_HEADROOM` (10%),
rounded up to the next 1,000 bytes:

| Reader | Largest scenario | Bytes on 6 Dec 2026 | Budget | Room |
|---|---|---:|---:|---:|
| `parent/plan` | plan-only | 71,393 | 79,000 | 7,607 |
| `parent/implement` | python-only / cross-surface | 88,349 | 98,000 | 9,651 |
| `bc-planner` | plan-only | 56,367 | 63,000 | 6,633 |
| `bc-implementer` | python-only / cross-surface | 153,402 | 169,000 | 15,598 |
| `bc-verifier` | python-only / cross-surface | 149,291 | 165,000 | 15,709 |
| `bc-bug-auditor` | python-only / cross-surface | 147,802 | 163,000 | 15,198 |
| `bc-integration-reviewer` | cross-surface | 149,399 | 165,000 | 15,601 |
| `bc-security-reviewer` | cross-surface | 147,867 | 163,000 | 15,133 |

**15 Dec 2026 — the budgets re-measured.** The implementer had about 20 bytes
of room and a run trimmed contract text to fit, the failure the budgets were
meant to stop. On the person's instruction (the card's idea asks for headroom)
all eight were reset by the same rule on the card's own tree, after the two
trimmed sentences were restored: six rose, `parent/plan` and
`parent/implement` came down.

| Reader | Largest scenario | Bytes on 15 Dec 2026 | Budget | Room |
|---|---|---:|---:|---:|
| `parent/plan` | plan-only | 70,401 | 78,000 | 7,599 |
| `parent/implement` | python-only / cross-surface | 81,666 | 90,000 | 8,334 |
| `bc-planner` | plan-only | 57,444 | 64,000 | 6,556 |
| `bc-implementer` | python-only / cross-surface | 167,129 | 184,000 | 16,871 |
| `bc-verifier` | python-only / cross-surface | 163,132 | 180,000 | 16,868 |
| `bc-bug-auditor` | python-only / cross-surface | 159,359 | 176,000 | 16,641 |
| `bc-integration-reviewer` | cross-surface | 160,717 | 177,000 | 16,283 |
| `bc-security-reviewer` | cross-surface | 159,578 | 176,000 | 16,422 |

The budgets are **a ceiling to lower, not a target to grow into**: once the
fixed load is trimmed, re-measure and reset the table by the same rule, so
the trim's savings are kept rather than turned into headroom. Changing the
rule is a one-line edit to one table. `test_ship_context.py` holds the
shape: every reader inside its budget, the budgets covering exactly the
measured readers, and each budget equal to the rule applied to the figure
it was set from — `ROLE_BUDGET_BASIS`, the "Bytes on 15 Dec 2026" column,
recorded beside the budgets — and at least 5% above it (so a red check
cannot be "fixed" by setting a budget to the current size without editing
the basis, which the reviewer sees; the live tree's growth answers to the
budgets alone, never to a second, tighter margin),
a 2,000-byte paragraph added to `docs/context-host.md` passing, and one
reader one byte over its budget named. Unchanged: the preservation map, the
compact root's 30,000-byte ceiling, the reference, fallback and adapter
checks, the recorded baseline (still read for the information line) and the
inventory running in CI with the host suite. The dated floor moves below
are the history this paragraph supersedes.

**21 Sep 2026 — the floor moved from 30% to 28%.** The headroom the contract
reserved for growth had been spent to 76 bytes by the Lead Agents, run
health and shunt paragraphs. The out-of-scope-findings rule
(the *out of scope findings to prep card* plan) grows the auditor
and reviewer briefs and `references/implement.md` by about 11 KB weighted —
`implement.md` and the auditor count twice, `common.md` three times. A rule
that stops fix rounds growing saves more runtime input than it costs in
prompt bytes, and the person chose to move the floor rather than cut contract
text: `LOAD_REDUCTION = 0.28` in `tools/ship_efficiency.py`, the 28% ceiling
being 1,423,725 bytes. (Superseded 12 Nov 2026, below.) The baseline itself is untouched. The headroom is what the next
person editing a subject document spends: a scenario reads every selected
subject document once per role, so a byte added to `docs/context-host.md`
counts once per load set that selects it — three in the python-only
scenario, five in the cross-surface, eight in all (a five-byte edit to the
host document moved the aggregate by 40 while this pass was open) — so about
4,700 bytes of new host or panel contract flips the floor.
A byte added to a brief or to `AGENTS.md` counts in every scenario it is read
in, so those are dearer still.

**6 Dec 2026 — the floor moved from 25% to 24%.** Main sat 142 bytes under
the 25% ceiling (1,482,905), and the scratch-cleanup card's one CLAUDE.md
sentence — the close-out empties `$SCRATCH/build`, where build output goes,
never `/tmp` — counts twelve times, taking the aggregate to 1,483,744
(24.96%) after the card gave back its host and development document
growth. Offered a cut of other contract text, dropping the rule from
`CLAUDE.md`, or the floor, the person chose the floor a fifth time:
`LOAD_REDUCTION = 0.24`, the 24% ceiling being 1,502,820 bytes. The
baseline is untouched.

**6 Dec 2026 — the helper load trimmed.** The aggregate went from
1,554,509 to 1,496,697 bytes, 57,812 fewer; `inventory --check` reads
21.4% under the 1,977,396 baseline before and 24.3% after, as information,
not a gate. Per load set, the largest of the three scenarios:

| Load set | Before | After | Difference |
|---|---:|---:|---:|
| parent, plan mode | 72,078 | 66,828 | −5,250 |
| parent, implement mode | 90,007 | 78,135 | −11,872 |
| `bc-planner` | 57,871 | 54,669 | −3,202 |
| `bc-implementer` | 160,127 | 156,925 | −3,202 |
| `bc-verifier` | 155,980 | 152,778 | −3,202 |
| `bc-bug-auditor` | 152,668 | 149,466 | −3,202 |
| `bc-integration-reviewer` | 154,265 | 151,063 | −3,202 |
| `bc-security-reviewer` | 152,731 | 149,529 | −3,202 |

The four on-demand files (`implement-questions.md` 2,770 bytes,
`implement-check-file.md` 1,888, `implement-batch.md` 2,126,
`implement-release.md` 1,033; 7,817 in all) are read only when
`implement.md` sends a run there, so they are not in the default load.
The Codex parent's loads, summed over the three scenarios, went from
214,263 to 203,922 bytes in plan mode and from 268,050 to 235,905 in
implement mode. `AGENTS.md` keeps its GitNexus markers with a
`<!-- gitnexus:keep -->` line and a pointer, so `gitnexus analyze` leaves
it alone and `CLAUDE.md` holds the one full block. Every paragraph that left
an edited file is found in its new home by
`host/tests/test_helper_load_trim.py`. No floor is added and the baseline
is unchanged; the headroom is the next card's.

**5 Dec 2026 — the floor moved from 26% to 25%.** The tree was already over
the 26% ceiling (1,465,887 bytes at `23c7b7fd`), and the pages-usability,
review-run, Comm and History-speed pointer lines took the aggregate to
1,483,319 (25.0%). Asked to leave no test red, the person's standing choice
was repeated rather than cutting contract text: `LOAD_REDUCTION = 0.25`, the
25% ceiling being 1,483,047 bytes, and the History paragraph in
`docs/context-panel.md` was tightened to fit under it. The baseline is
untouched.

**1 Dec 2026 — the floor moved from 27% to 26%.** Merging the phone's
permission answer, its quiet check-ins and the per-card board delta left the
aggregate at 26.8% (1,447,679 bytes, about 4,200 over the 27% ceiling) after
their pointer lines were tightened. The person chose to move the floor rather
than cut contract text: `LOAD_REDUCTION = 0.26`, the 26% ceiling being
1,463,273 bytes. The baseline is untouched.

**12 Nov 2026 — the floor moved from 28% to 27%.** The headroom had been
spent again, and two plans each need a pointer line in a subject document
every role reads: the steering queue's in `docs/context-host.md` and the
message-queue list's in `docs/context-panel.md`. The person chose to move
the floor rather than cut contract text: `LOAD_REDUCTION = 0.27` in
`tools/ship_efficiency.py`, the 27% ceiling being 1,443,499 bytes. The
baseline itself is untouched, and the 28% entry above stays as history.

**25 Sep 2026 — the host document gave bytes back.** Other sessions'
uncommitted edits had spent the headroom and more: on the live tree
`inventory --check` printed `scenario loads: 1,977,396 -> 1,450,800 bytes
(26.6% smaller)`, 27,075 weighted bytes over the 1,423,725 floor, so any new
line in a subject document failed a card that had not caused it. The
*trim role load context host* plan moved the hook handler's long aside
(relocated paragraph `3171734ffe6d`) on from `docs/context-host.md` into
`docs/hook-door-contract.md`, *The handler*, and shrank the host document's
Live Activity paragraph to a pointer at the phone and transport contracts
that already state every rule it held; the host document went from 56,423 to
48,261 bytes. Afterwards: `scenario loads: 1,977,396 -> 1,385,504 bytes
(29.9% smaller)`, **38,221 weighted bytes under the floor**. The rule this
adds: a relocated paragraph may move on from its subject document into the
long-form contract that document points at, when the task that needs it is
the one that reaches that contract; the map names the new file, the
*Edited after the move* row says where it went, and no role loads the
long-form contract by default, so the move costs nothing in any scenario.
`LOAD_REDUCTION` and the baseline are unchanged. This supersedes the
21 Sep figure for the host document in the table above.

The python-only scenario changes `session_stats.py`, and the session state
model is drawn by both clients, so the map's cross-cutting rule adds the
panel document to that scope — the figure was 47.9% while the rule added the
host document alone, and it is 27.4% now that the rule says what its own
`why` says. The rule was widened to match its reason, not narrowed to hit a
budget. The cross-surface figure is the honest one: a change reaching the
daemon and the panel reads two of the four subject documents, and most of the
old root was those two subjects. The full-contract fallback (every subject
document) is allowed to exceed the budget by design.

**Duplicate reads and commands.** The instruction set no longer asks any role
to read a document twice: the roots are read once, a subject document once,
and the parent no longer carries both modes. The verifier's execution table
removes the second full-suite run that the acceptance criterion and the
standing convention used to name separately inside one pass; the implementer's
and the verifier's suites remain two runs by design. These are counts of what
the instructions ask for; whether an agent obeys them is what the runtime
evaluation below would have measured.

`inventory --check` also prints the instruction lint's `warning:` lines
(all-caps `MUST`, `NEVER`, `IMPORTANT` and effort phrases, from
`tools/skill_lint.py`; see `docs/agents.md`, *The lint every skill and brief
passes*). They are information, not a gate: they are never problems and do not
change the exit code.

## Observed usage

**The compact root's paired comparison is not measured.** A full-versus-lean
brief evaluation has been run and is reported in `docs/brief-evaluation.md`;
its figures are about role briefs, are the provider's reported cost, and are
not the compact root's runtime claim (`runtime_input_reduction` stays
`unmeasured`, `cost_saving` stays `none`). No paired evaluation of the
compact root has been run, so there are no paired observed input, output, cache-read,
cache-write or elapsed figures, and every such field is **unavailable** —
never zero. The runtime target the
plan set — a ≥15% median observed input reduction over paired complete runs —
was therefore **not measured** and is **not claimed**. `tools/ship_efficiency.py
report --baseline <runs> --candidate <runs> --output <file>` is ready to
import run evidence when a bounded evaluation is run: it aggregates each
unique provider/session/turn once, never adds a parent total known to include
its children to those children, keeps cold and warm cache records apart,
computes the median only over complete pairs and lists every excluded pair
with its reason. `host/tests/fixtures/ship_efficiency/runs-*.json` are
synthetic shapes for that importer, not observations.

**What card runs spend — observed since 6 Dec 2026.** `python3
tools/ship_efficiency.py observed [--project DIR] [--days N] [--output
FILE]` reads Dark Army's own run records without changing them: the
project's bound card runs over the last `N` days (30) from `outcome_runs`
in `~/.dark-army/board.db`, then each run's turns from `turns` in
`~/.dark-army/history.db`, where the harness stamps a helper's turns with
its name (`attr_agent`) under its parent's session. Both files are opened
read-only, one after the other and never attached; a missing one is
`error:` and exit 2. A card's worktree reads its main checkout's runs,
because that is the root the ledger records. Per phase (planning is
`refinement`, building `implementation`) it prints the runs, the sessions
and the phase's **measured** cost — the amounts the runs recorded, graded
exactly as the card's own cost line grades them — then, per helper, its
dispatches, turns and input, cache-read, cache-write and output tokens.
Turns with no helper name are the session's own, `(parent)`; a name outside
the load set (a project's own agent, `general-purpose`) keeps its own line.
`test_ship_observed.py` pins the fold equal to the daemon's
`HistoryStore.by_agent` and the cost to `board_outcome_store._card_cost`
over the same records.

What it does not claim: **dollars per helper are shown only where every one
of its turns carried a measured cost** (Grok's ticks); a Claude turn carries
none, so those rows say `unavailable`, and nothing is estimated from tokens
— the desk's agent ledger already shows that estimate, labelled as one. A
session holds the parent and all its helpers under one measured amount, so
the phase's dollars are not split between them. Only bound card runs are
seen: ad-hoc sessions and unbound refinements are absent.

The first reading, `docs/ship-efficiency-observed.json` (6 Dec 2026, the
last 30 days, this project; counts and amounts only, no path or
identifier):

| Phase | Runs | Sessions (with history) | Measured cost | Coverage |
|---|---:|---:|---:|---|
| `implementation` | 39 | 39 (39) | $402.00 | complete |
| `refinement` | 40 | 40 (39) | $333.44 | partial |

Building (`implementation`), heaviest reader first:

| Helper | Dispatches | Turns | Input | Cache read | Cache write | Output | Dollars |
|---|---:|---:|---:|---:|---:|---:|---|
| `bc-implementer` | 38 | 2,471 | 5,060 | 320,067,539 | 14,551,890 | 1,690,724 | unavailable |
| `(parent)` | — | 1,316 | 3,170 | 166,884,051 | 7,579,645 | 741,918 | unavailable |
| `bc-verifier` | 54 | 1,683 | 3,472 | 135,974,987 | 8,643,837 | 939,278 | unavailable |
| `bc-bug-auditor` | 43 | 769 | 1,548 | 48,731,463 | 3,591,916 | 581,391 | unavailable |
| `bc-integration-reviewer` | 23 | 289 | 590 | 15,885,972 | 1,405,667 | 159,498 | unavailable |
| `bc-security-reviewer` | 22 | 248 | 502 | 12,502,518 | 1,500,434 | 185,266 | unavailable |
| `web-fetch` | 1 | 3 | 6 | 12,140 | 34,568 | 4,991 | unavailable |

Planning (`refinement`):

| Helper | Dispatches | Turns | Input | Cache read | Cache write | Output | Dollars |
|---|---:|---:|---:|---:|---:|---:|---|
| `bc-planner` | 45 | 1,565 | 12,108 | 192,919,451 | 10,188,967 | 2,011,974 | unavailable |
| `(parent)` | — | 1,271 | 2,718 | 153,749,700 | 5,382,521 | 855,422 | unavailable |
| `general-purpose` | 4 | 126 | 252 | 13,563,689 | 617,284 | 74,864 | unavailable |
| `bc-bug-auditor` | 3 | 98 | 196 | 8,682,189 | 369,666 | 74,277 | unavailable |
| `bc-security-reviewer` | 2 | 28 | 56 | 1,429,245 | 132,084 | 25,127 | unavailable |
| `web-fetch` | 3 | 8 | 16 | 81,988 | 80,297 | 12,178 | unavailable |

Almost all of what a helper reads is cache: the input column is the
uncached remainder. The reading is one window on one Mac; rerun the command
for a current one.

## Skill cost per invocation

What a skill costs each time it runs, split by the version of its text and by
who started it, so an edit to a skill can be judged before and after on
numbers. The method is Uber's (*Optimizing Uber's agent skills*): everything a
session spends from the moment a skill starts until the turn ends, summed per
skill per day and divided by the runs. Claude only: Codex reads a skill as a
file through its shell and Grok's records carry no attribution, so neither has
a window to measure.

**The window is the harness's.** Claude Code stamps every assistant response a
skill causes with `attributionSkill`, from the first response after the skill
loads to the turn's end, tool calls and subagent turns included.
`transcript_scan` already stores it as `turns.attr_skill`. `skill_costs.fold`
assigns each stamped turn to the latest run of the same skill in the same
session at or before it (main and sidechain alike) and lands the run's whole
spend on the run's own day. A skill that invokes another is stamped with the
inner name, so the outer run's mean drops, which is Uber's next-skill-boundary
rule too. A turn with no earlier run counts in `unmatched_turns`.

**Why not the statusline's dollars.** `total_cost_usd` reaches the daemon only
by polling, is stored at most once a minute (`METRIC_SAMPLE_INTERVAL`) and is
absent for a session without the collector, and a skill window is often
seconds long: a before-and-after delta would mostly measure the neighbouring
work. The dollars here are **estimated from tokens** (`pricing.cost_usd`, the
History page's own rule, an unknown model is `unpriced`, never $0); the tokens
are counted. Both are published and the words say "estimated" wherever a
dollar is drawn.

**A run, its origin and its version** come from the same transcripts
(`skill_costs.parse_invocations`):

- A load is one `user` record with `isMeta` whose text starts `Base directory
  for this skill: <dir>`; the skill is the directory's name. With
  `sourceToolUseID` (the id of the assistant's `Skill` call) the origin is
  `agent`; without it, a slash command typed on the input line, `typed`. A
  `Skill` call with no load record (a built-in, say) is still a run, version
  empty. A typed built-in with no load record cannot be told from `/clear` and
  is not counted. `typed` includes Dark Army's launcher typing `/buildidea
  implement ...` at a card start; splitting that out is a follow-up.
- The version is the SHA-256 of the loaded body without its first line and
  without the `\n\nARGUMENTS: ` tail (cut at the last one), stripped, first 12
  hex digits. By hand: `skill_costs.file_version(open('SKILL.md').read())`
  gives the same digest for the file on disk with its front matter stripped, so
  "before my edit" and "after my edit" are visible as data. Arguments that
  themselves contain `\n\nARGUMENTS: ` move the version for that one run.
- Nothing else is kept: no arguments, no prompt, no skill text.

**The table.** `skill_invocations` in `history.db` (schema 8, one-way; an older
build reads the file and ignores the table, and runs made while downgraded are
missing after the upgrade, because the version is not stamped down). Private
with the rest of `history.db`, pruned at `DEFAULT_RETENTION_DAYS`. A run is
upserted on its id; a bare `Skill` call is filled with the load record's
version and no other column is rewritten. Upgrading into schema 8 forgets the
Claude scan positions once (never Grok's) so past runs are counted; turns
dedupe on `message_id`. One cold scan on a copy of the real 9 MB `history.db`
(826 transcripts) took 4.0 s.

**Reading it.**

- `GET /api/skills/costs?days=1..90&skill=` on loopback, either token, no sealed
  door, on neither `LAN_ACTIONS` nor `REMOTE_ACTIONS`: `{available, window_days,
  measurement, unmatched_turns, skills, days}`. Each skill row has `invocations`,
  `typed`, `agent`, token counts, `estimated_cost_usd`, `mean_cost_usd`,
  `versions` (newest first, each with its own mean) and `change_pct`, the
  newest version's mean against the one before as a whole percent, present only
  when both have at least 3 runs.
- `by_skill` on `/api/history` feeds the History page's **Skills** box beside
  Helpers.
- `python3 tools/ship_efficiency.py skills [--history PATH] [--days N]
  [--skill NAME] [--project DIR] [--output FILE]` prints one block per skill
  and a line per version, marking the version equal to the `SKILL.md` on disk
  `(on disk now)`. It works with the daemon stopped, reads `history.db`
  read-only and runs the same `fold`, so its numbers equal the route's.

**Not claimed.** Dollars are an estimate from tokens. A run's spend is what the
harness stamped, so work before the stamp or after the turn's end is not in it.
Skills Dark Army does not ship are counted as `other` in analytics
(`skill_invoked`; never a cost).

## Delegation

What the shunt skill (the *shunt delegation layer* plan,
`.claude/skills/shunt/SKILL.md`) recorded: every `bulk_read.py` and
`code_write.py` call appends one line to a per-session ledger under
`~/.dark-army/shunt/`, and `python3 tools/ship_efficiency.py shunt
--ledgers <dir> --output <file>` counts them — `delegations`,
`lines_kept_out` (the lines of the files the wrappers sent to the helper or
wrote from it; a delegation whose helper failed is counted with no lines,
because the caller then read the files itself) and `worker_cost`, in total
and per provider and per mode, de-duplicated by `delegation_id`. `worker_cost` is **`unavailable` unless
every record carries a measured USD figure**: Claude's `-p --output-format
json` reports `total_cost_usd`; Codex and Grok report nothing, and nothing is
invented. The same fold puts three figures on a card's *What changed* record
(`work_record.read_shunt_ledger`, `shunt_words`), so the person reading a
finished card sees "3 delegations kept 2,140 lines out of the main model;
helper cost unknown" in the daemon's own words.

**Helper account.** While Settings' Helpers use names another account, a
Claude record also carries `account` and, on a fallback, `account_fallback`
(`docs/launch-accounts.md`, *Helpers on another account*). Both are optional,
and the `shunt` counter, `read_shunt_ledger` and `research_delegations`
ignore them.

**Research hand-offs.** `research.py` (the shunt skill's third wrapper, Claude
sessions only) appends a record with `mode: "research"`, so `per_mode`
buckets it under `research` with no change to the counter. Beside the common
fields it carries `turns` (the helper's turn count) and `stop` (its stop
reason, `subtype` in Claude's JSON), and `worker_cost_usd` is the measured
`total_cost_usd` or null. `lines_kept_out` is 0 by design: the lead reads and
checks the helper's findings instead of redoing the reading. A card's record
counts them in `delegations`, and the diary's `card_work_recorded` carries
`research`, the count of research hand-offs (a number, never a cost). The
ledger records what the helper cost; the lead's own saving is **unmeasured**
here and shows only in a comparison of two runs' card costs.

**Check loops.** `check_loop.py` (the shunt skill's fourth helper wrapper,
Claude sessions only, *Running a card with a partner* in `docs/agents.md`)
appends a record with `mode: "check"`, so `per_mode` buckets it under `check`
with no change to the counter. Beside the common fields it carries `turns` (the
wrapper's own count of the helper's assistant events, or the CLI's figure),
`stop` and an `outcome` of `done`, `stuck`, `budget`, `failed` or `refused`;
`work_record.read_shunt_ledger` skips a `refused` line, which started no helper.
The partner's cost is **kept apart from the card's `run_figures`**: the helper
is a separate process, so its spend is on the shunt ledger and the card's
`partner_cost_usd` only, and a pair card's cost is the lead's plus the
partner's. The lead's own saving is still **unmeasured** until a measured
comparison of pair and solo runs; the claim marked at the top of this page stands.

**Not measured on this landing.** No ledger exists yet — the skill is being
installed by this change — so there is no delegation figure here, and the
figures that would come are counts of what the wrappers recorded, **not** a
measurement of the main model's context, its input tokens or its cost, and
not a comparison with what the same run would have read without the helper.
The 90% context reduction the Spotify Portal write-up reports for its own
setup is **not claimed**; whether any reduction holds here is what a paired
run with and without the guard would show, and it has not run. A sub-agent
on Codex or Grok with a session id of its own writes its own ledger file,
which this report counts and no card reads. **A read-only role delegates
nothing**: the verifier, the bug auditor and the two reviewers edit no file
and read nothing through a summary, so their briefs carry the guard
exemption alone (`exempt.py on`, read the file whole; pinned by
`test_agent_briefs.py` and `test_agent_pack_contract.py`) and a ledger of
theirs is empty by design, not by omission.
`host/tests/fixtures/ship_efficiency/shunt-ledger-sample.jsonl` is a
synthetic shape for the counter (five delegations, one duplicate id, one
measured cost), not an observation.

## Bounded agent evaluation

<!-- ship-efficiency: evaluation scenario=1 status=ran claims=none -->
<!-- ship-efficiency: evaluation scenario=2 status=ran claims=none -->
<!-- ship-efficiency: evaluation scenario=3 status=ran claims=none -->
<!-- ship-efficiency: evaluation scenario=4 status=ran claims=none -->
<!-- ship-efficiency: evaluation scenario=5 status=ran claims=none -->
<!-- ship-efficiency: evaluation scenario=6 status=ran claims=none -->

The six paired scenarios (clean planning-only; clean implementation with a
duplicate pytest criterion; an unmet acceptance promise; a functional fault
outside the criteria; a resource referenced from source but absent from the
package; a content-only capability widening off the watched path list) **have
been run**, but not as originally written. The root-versus-root comparison
this section was drafted for cannot be run: the post-reliability tree is not
recoverable from this repository's history, and
`host/tests/fixtures/ship_efficiency/claude-md-baseline.json` holds paragraph
digests, not text. The six markers were therefore re-purposed for a different
paired comparison: **the arms are the full shipped role brief (baseline) and a
lean brief derived from it by one written rule (candidate), on the `opus`
tier, rep 1**, one role per scenario. The records are
`scenario-<n>-baseline.json` and `scenario-<n>-candidate.json`, written by
`tools/ship_brief_eval.py decide --emit-evidence`, never by hand. The design,
the decision rule written before any number existed, every figure and the
limitations are in `docs/brief-evaluation.md`; this document makes no
runtime or cost claim from them (`runtime_input_reduction` stays
`unmeasured`, `cost_saving` stays `none`). The validator's verdict on lean
against full is a result of that run, not a defect of the check: a lean arm
that missed a seeded fault on scenarios 3–6 is reported by
`tools/ship_efficiency.py validate-evaluation docs/ship-efficiency.md
--fixtures host/tests/fixtures/ship_efficiency`. The markers no longer
decide the reduced-default claim, which is retired (below); these runs do
not revive it.
(`host/tests/fixtures/ship_efficiency/evaluation-synthetic/` holds a complete
*synthetic* set of the twelve, so the validator's own pass path is tested;
those files are shapes, not observations, and the shipped check does not
point at them.)

The procedure below is kept for the validator's rules; the post-reliability
tree it was first written against could not be recovered, and the run above
used the full briefs as the baseline arm instead.

1. Snapshot the baseline arm and the candidate arm, as the evaluation that
   runs them defines them, into two isolated copies of the repository.
2. For each scenario, run baseline and candidate once each, alternating the
   order, with the same model, reasoning, tool availability, input fixture and
   initial tree; every reviewer in a fresh session; no live app installation
   and no board write.
3. Scenarios 3–6 carry hidden expected blocker or finding labels held by the
   evaluator, never in a reviewer prompt.
4. Record each arm as `scenario-<n>-<arm>.json` in the fixtures directory —
   source-linked, redacted, with the seeded faults, what was caught, whether
   the clean verdict held, the gates that ran, the models and reasoning, and
   whether any pass crossed a role or any verifier saw the implementer's report.
5. Mark each scenario `status=ran` in this document only when both records
   exist; the validator then requires the candidate to catch every seeded
   critical fault and every finding the baseline caught, preserve clean
   verdicts, run every required gate, keep models and reasoning unchanged,
   share no pass across roles and leak no report. It also refuses vacuous
   evidence: a record marked `synthetic`, an empty `gates_run`, unstated
   `models` or `reasoning`, a `verdict` outside SHIP / ITERATE / STOP / PASS /
   FAIL / BLOCK, and — on scenarios 3–6 — an empty `seeded_faults` or a
   SHIP / PASS verdict on either arm, because a planted fault that did not
   stop the work was not caught. Any miss fails the check.

**The reduced-default claim is retired** (6 Dec 2026). The claim was that the
compact root could be the default once six paired runs showed planted faults
still caught in place of the old full `CLAUDE.md`, 140,021 bytes. It can never
run as written. This repository's history begins at `7fe6c30a` (24 Sep 2026),
after the 20 Sep compaction; the saved pre-ship copy was never committed, and
its nearest commit, `5f02fd9`, lies outside this history and differs from it
in 6 of 172 paragraphs; `claude-md-baseline.json` holds paragraph digests, not
text. So the exact baseline is unrecoverable. *Retired* is neither on nor off:
the compact root stays the only root in the tree, and nothing here claims the
fault-detection half passed or failed. The static evidence stands unchanged:
the preservation map, budgets, routing parity, `inventory --check` and an
instruction set that widens on uncertainty. `validate-evaluation` accepts
`retired` with the runs absent, refuses an unknown value, and refuses `on`
until all six scenarios ran clean.

## Money

No cost figure is claimed, estimated or implied. Actual billed cost enters a
report only when a provider supplies an attributable amount with its currency
and provenance; fewer bytes of instruction is not a smaller bill, because
automatic instruction injection, repeated tool reads, inherited history,
compaction and provider caching change both accounting and cost.

## Preservation map

Every paragraph of the old `CLAUDE.md` (140,021 bytes, 172 paragraphs
after de-duplication; `host/tests/fixtures/ship_efficiency/claude-md-baseline.json`
holds their digests) is either **retained** in the compact root, **relocated**
verbatim to one subject document — or, since 25 Sep 2026, on into a long-form
contract the map names — or a **deliberate exception** with its reason
and replacement. A digest is the first twelve hex characters of the SHA-256
of the paragraph with its whitespace folded, so a re-wrap survives and a
changed word does not. The subject documents are living contracts, so a
relocated paragraph a later change edits in its new home is found by its
recorded opening (the fixture's first 70 characters) and listed by
`inventory --check` as *edited after the move* — a note, because the
paragraph travelled whole and what the edit did to it is that change's own
review — while a paragraph found by neither is lost, and a problem. The
opening is an anchor and not a proof, so it is held against the length the
fixture recorded (`words`): a head-matched block under half that length is
refused as **gutted** (`GUTTED_FRACTION`), a problem and never a note, and
every note states `old→new words` so a reader can judge the rest.
`inventory --check` and `host/tests/test_ship_context.py` re-derive this map
from the files and fail on any paragraph that has no home.

**The baseline is the saved pre-ship copy of the file, and nothing else.**
The fixture is written by `tools/ship_efficiency.py baseline-paragraphs` from
the copy of `CLAUDE.md` the buildidea run saved before it began (the working tree's
file, `HEAD 5f02fd9` plus the uncommitted edits then present, 140,021 bytes).
`HEAD` with the pre-ship patch reapplied by hand does not reproduce those
bytes (it yields 140,055), and an earlier fixture built that way disagreed
with the true baseline in nine paragraphs; the fixture's `source` field says
where its bytes came from. Four sentences the earlier fixture had lost are
back in their paragraphs: the phone's `PipelineView` staying
(`docs/context-board.md`), the enrolment scoping rule's "not a local process
that reads the key file" (`docs/context-host.md`), the two reasons for the
strip's pixel art and the icon's LANCZOS resample (`docs/context-development.md`),
and the background-task figure "399 of 2,038, 20 Sep 2026", which
`docs/context-host.md` carries verbatim and `docs/session-state-contract.md`
states in full. One paragraph was extended by a concurrent change while this
card was open (the access-log alert floor, `ALERT_FLOOR_SECONDS`): that
sentence stands as its own paragraph in `docs/context-host.md`, so the baseline
paragraph beside it is still relocated whole.

**Edited after the move.** The relocated paragraphs concurrent work has since
edited in their new homes, as `inventory --check` notes them on 20 Sep 2026.
`test_the_preservation_map_resolves_and_every_old_paragraph_has_a_home` bounds
the notes by this table: a note for a digest not listed here is a relocation
nobody has accounted for and fails the test, so a later edit to a relocated
paragraph adds its row here in the same change. Word counts are the fixture's
against the tree on that date; the digests are the bound, the counts a reading.

| Digest | Opening | Now in | Words then → now |
|---|---|---|---:|
| `3171734ffe6d` | It carries two standing hints into every Claude session | `docs/hook-door-contract.md` (moved on from the host document, 25 Sep 2026: the *trim role load context host* plan) | 766 → 1090 |
| `73a633db9cf2` | Two art trees, one roster. Twenty nickname characters | `docs/context-development.md` | 191 → 218 |
| `8c7abaa2a11f` | bash # Strip: snap the hand-drawn GIF | `docs/context-development.md` | 68 → 63 |
| `e4d8c73fad3c` | Specialists.swift keeps seven stage de | `docs/context-panel.md` | 98 → 107 |
| `9474c08e9d7e` | **Collaboration** lists task/agent evide | `docs/context-host.md` (a pointer sentence to the goal thread, 17 Dec 2026) | 60 → 71 |
| `3698506c2f36` | What Dark Army observed a run do is a fifth writer ring, and it is a table | `docs/context-board.md` | 294 → 310 |
| `43b3b222d567` | The board (`BoardView.swift`, with | `docs/context-panel.md` | 135 → 153 |
| `5390d3970fe7` | 1. Only a deliberate human gesture put | `docs/context-board.md` | 93 → 100 |
| `69e00bc67248` | Field \| Written by \| Why not wider | `docs/context-board.md` | 232 → 257 |
| `ae654eeeee34` | Both card verbs ask for a summary besi | `docs/context-host.md` | 218 → 219 |
| `4e8667646457` | Everything waiting on a person is one list | `docs/context-panel.md` | 200 → 254 |
| `624fde40351a` | The daemon acts on a session in exactly three places | deliberate exception: the count is inside the recorded opening and became "four" with the account hand-off and "five" with the stuck-turn nudge (13 Dec 2026), now `docs/context-host.md`, '**The daemon acts on a session in exactly seven places**' (the sixth is the goal-thread wake, 17 Dec 2026; the seventh the Chief Agent's briefing, 20 Dec 2026) | 83 → 134 |
| `70a13ec1fd8e` | Close out afterwards — `bash .claude/skills/buildidea/close-out.sh` | `CLAUDE.md` (retained, edited in place: leaves the terminal open) | 178 → 138 |
| `9ca0c1ed7e6a` | Any request for a change to this codebase goes through `/buildidea` | `CLAUDE.md` (retained, edited in place: leave the terminal for the person) | 61 → 64 |
| `9a38cdce7bc4` | **Outcomes are explicit human decisions, | `docs/context-board.md` (the phone may accept or ask for a revision, 3 Dec 2026) | 229 → 250 |
| `d2fdb422a543` | And a way to finish reading. `WrapUpBar` closes the terminal tab | `docs/context-panel.md` (close-out posts `close_terminal` only under `--close`) | 267 → 269 |
| `6611c6b0b977` | ```bash # Python tests (host daemon) cd host && .venv/bin/pytest -v | `docs/context-development.md` (the parallel full-suite line, 21 Sep 2026) | 23 → 57 |
| `6640b9eb9f83` | `board.py` — the Kanban store, and the writer rings | `docs/context-board.md` | 125 → 125 |
| `929bbe62b430` | `paths.py` — `ensure_state_dir` is the seam every read and write funnels through | `docs/context-host.md` | 131 → 136 |
| `4056d44de344` | **Bounds are refused at the store**: `MAX_CARDS` (500) | `docs/context-board.md` (`MAX_CARDS` retired: the board holds any number of cards, 18 Dec 2026) | 43 → 81 |
| `a258cd9e62e7` | Codex observation and control | `docs/context-host.md` | 152 → 152 |
| `c0edeaae6851` | `terminal_title.py` — the agent's badge on its own tab | `docs/context-host.md` | 231 → 323 |
| `d0c2d8e32680` | Inside the rail, projects are tabs and the fleet is an htop table | `docs/context-panel.md` (the terminal pane's socket passage moved on to `docs/transport-contract.md`, 23 Dec 2026) | 841 → 800 |
| `7e3c27c40067` | Phone sheets, detents, the terminal cover, the 4s/8s cadence | `docs/context-host.md` | 129 → 145 |
| `3bc874381db8` | The LAN door and the relay are two sea | `docs/context-host.md` | 175 → 211 |
| `64bda82b7bfb` | BoardCardSheet is one surface for re | `docs/context-panel.md` | 210 → 249 |
| `3fc05a2f95b4` | The Kanban **board** is ordinary SwiftUI | `CLAUDE.md` | 81 → 80 |
| `b79ba37518fe` | The composer is the same view with `card | `docs/context-panel.md` | 90 → 91 |
| `dbcfa3643416` | **The return leg** — a card *arriving* i | `docs/context-board.md` | 116 → 114 |
| `3a2cc71a589f` | Prepare writes a card's fields from plain words | `docs/context-panel.md` (the Codex helper model, 22 Sep 2026) | 554 → 554 |
| `aefb499e503f` | A frame that says nothing is not sent | `docs/context-host.md` (the echo floor and the once-per-frame build, 23 Sep 2026) | 96 → 101 |
| `a55e92a6b4c9` | A turn nobody is waiting on is parked | `docs/context-host.md` (one helper reader and the daemon's own re-ask, detail pointed at `docs/session-state-contract.md`, 22 Dec 2026) | 333 → 312 |
| `04a6c347a220` | A Default card runs on the model chosen for its assistant | `docs/context-board.md` (every launch site asks `_role_launch`, the model-per-role table, 22 Dec 2026) | 105 → 111 |
| `118846449ed7` | `?sections=changed` is the opt-in that keeps an unchanged section off | `docs/context-host.md` (no idle frame to a slim client, the third opt-in `?cards=delta`, 23 Sep 2026) | 128 → 93 |
| `c789627ddbf0` | **One press gets a whole project moving. | `docs/context-board.md` (the queue holds 20, so one press walks at most 24, 22 Dec 2026) | 169 → 175 |
| `5ae52505c5ca` | The ledger survives delete, Clear Done and archival | `docs/context-board.md` (only moved samples written, 23 Sep 2026) | 89 → 89 |
| `29a9177fe2b9` | Clearing Done is a bulk destruction | `docs/context-panel.md` (one project's clear pointed at `docs/card-worktrees.md`, 22 Dec 2026) | 124 → 122 |
| `cc83b1808503` | `?done=review` is the second opt-in | `docs/context-host.md` (the real news slot's name, 22 Sep 2026) | 168 → 168 |
| `5954c0889294` | Both buildidea entries require a callable roster | `CLAUDE.md` (one checker and a security review on its floor, 31 Dec 2026) | 61 → 67 |
| `130d1aa9bad7` | Claude Code hooks (the data-flow diagram) | `CLAUDE.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 105 → 105 |
| `6493eadfcdb8` | The product is called `Dark Army` | `CLAUDE.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 166 → 155 |
| `09d9af449624` | The build flags table | `docs/context-development.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 55 → 72 |
| `12b0deee60fe` | `enrollment.py` — which projects | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 95 → 95 |
| `3494e2ad7aac` | A half-typed composer survives its own close | `docs/context-panel.md` (the drafts are a menu, `DraftsMenu.swift`, 27 Dec 2026) | 86 → 90 |
| `173ed4d685d0` | **A queued card is a confirmed card.** The drain's replay | `docs/context-board.md` (a landed merge is the person's review too, 7 Dec 2026) | 256 → 275 |
| `3429cecc2fc5` | The panel is an ordinary macOS window | `docs/context-panel.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 309 → 309 |
| `30335a2130cf` | A card is never moved to Done by the daemon | `docs/context-board.md` (the channel's tools renamed `dark_army_*`, 23 Sep 2026) | 22 → 22 |
| `390f28c44216` | Refine (a Prep card) → `refine_card` | `docs/context-board.md` (the channel's tools renamed `dark_army_*`, 23 Sep 2026) | 63 → 63 |
| `88620543ce52` | Refinement is `dispatch_card`'s sibling | `docs/context-board.md` (the channel's tools renamed `dark_army_*`, 23 Sep 2026) | 180 → 180 |
| `a0cda1a78752` | A card reaches Done only because somebody | `docs/context-board.md` (the channel's tools renamed `dark_army_*`, 23 Sep 2026) | 219 → 219 |
| `81e740756c3a` | And a way to carry on past a usage limit | `docs/context-panel.md` (the typing router named correctly, 3 Oct 2026) | 214 → 214 |
| `514b3ced68b0` | How many agents may work at once in one project | `docs/context-board.md` (a re-scored queued card is re-placed, 21 Dec 2026) | 205 → 231 |
| `ad0d0a6af80e` | How important a card is, is the third | `docs/context-board.md` (the channel's tools renamed `dark_army_*`, 23 Sep 2026) | 183 → 183 |
| `d46331c22687` | A card can name its area (`Areas.swift`) | `docs/context-panel.md` (the channel's tools renamed `dark_army_*`, 23 Sep 2026) | 177 → 177 |
| `38c4fb148689` | dark_army_menubar/ — macOS status bar app | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 991 → 991 |
| `45762d689958` | `session_title.py` — the name a row wears | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 105 → 105 |
| `61e33fa6fa29` | dark_army_daemon/ — Async Python daemon | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 204 → 204 |
| `67b511833b04` | The pid walk is memoised per session | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 85 → 85 |
| `7241dbd2b0fb` | `channel_server.py` is the one route | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 269 → 269 |
| `9a7ecdd64f41` | `event_log.py` — the Mac's diary | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 99 → 99 |
| `b21323c80b45` | The most damaging bug available here is the walk-up | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 60 → 70 |
| `b9c8624f1beb` | bob-companion-notify — Standalone hook handler | `docs/context-host.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 103 → 109 |
| `c71aacfefc02` | A SwiftUI/AppKit executable (`BobPanel`) | `docs/context-panel.md` (the installed paths moved to Dark Army, 22 Sep 2026) | 37 → 39 |
| `aee5a611d5c2` | - **Start** (armed, then confirmed) or a | `docs/context-board.md` (the Terminal launcher, 29 Nov 2026: `_launcher_for` picks the spawner) | 76 → 90 |
| `4d925876cccc` | Do not end the turn on "shall I build it?" | `CLAUDE.md` (the product-name sweep, 22 Sep 2026) | 53 → 54 |
| `2f8029f1db92` | A card may name the model | `docs/context-board.md` (the product-name sweep, 22 Sep 2026) | 89 → 90 |
| `ec32208975d6` | A `.md` file is drawn as a document | `docs/context-panel.md` (live web links in Markdown, 6 Dec 2026) | 79 → 95 |
| `d7b7c5e6cd98` | 5. **argv only, and that is not enough.** | `docs/context-board.md` (a card's title rides a Claude launch as `--name`'s value, 22 Dec 2026) | 63 → 70 |
| `c79af5f046f6` | Start's prompt is `dispatch.start_prompt` | `docs/context-board.md` (the taste canvas line, 13 Dec 2026) | 28 → 46 |
| `4088b45f3aef` | `ptyhost.py` and `pty_broker.py` keep a hosted terminal | `docs/context-host.md` (the product-name sweep, 22 Sep 2026) | 166 → 167 |
| `4577b76a0050` | Every card carries a change number | `docs/context-board.md` (the product-name sweep, 22 Sep 2026) | 164 → 166 |
| `59180d68faf7` | Two splits are deliberate | `docs/context-board.md` (the product-name sweep, 22 Sep 2026) | 88 → 89 |
| `6b05f9d006e1` | Two of the three assistants knock; one is filtered | `docs/context-host.md` (the product-name sweep, 22 Sep 2026) | 112 → 113 |
| `846bdb9820b0` | Prepare also offers an opinion about which project | `docs/context-panel.md` (the product-name sweep, 22 Sep 2026) | 251 → 252 |
| `899e989df0ea` | Which side decided each | `docs/context-panel.md` (the product-name sweep, 22 Sep 2026) | 108 → 109 |
| `8dfe52ea92c8` | The drop is the dispatch | `docs/context-panel.md` (the product-name sweep, 22 Sep 2026) | 134 → 135 |
| `a6940c4394e4` | A claim ends when the work does | `docs/context-board.md` (the product-name sweep, 22 Sep 2026) | 161 → 162 |
| `140c71e6f1c9` | A queued card says why in the daemon's words | `docs/context-board.md` (the places that show the sentence named, the card window included, 23 Dec 2026) | 334 → 353 |
| `ad232a6f9f92` | Cards follow the rename, and they must | `docs/context-board.md` (the product-name sweep, 22 Sep 2026) | 74 → 75 |
| `b40865bf2b54` | At most one item per row and one per card | `docs/context-panel.md` (the product-name sweep, 22 Sep 2026) | 89 → 90 |
| `d87f40572036` | Extension dependencies use `npm ci` | `docs/context-development.md` (the product-name sweep, 22 Sep 2026) | 37 → 38 |
| `387a53d2fbc0` | One source of truth for the buckets | `docs/context-host.md` (`confused` counts only beside a card, 22 Sep 2026) | 61 → 70 |
| `2a7838738357` | workspace.py`** — which project a s | `docs/context-board.md` (the VS Code extension's removal, 29 Nov 2026) | 103 → 70 |
| `46ac20be2379` | A quiet machine says why.** `enrollmen | `docs/context-host.md` (the VS Code extension's removal, 29 Nov 2026) | 69 → 67 |
| `96c75879b53b` | The workspace is a wide pane beside a | `docs/context-panel.md` (the VS Code extension's removal, 29 Nov 2026) | 411 → 421 |
| `a448c508b07c` | Strict build:** `build_check.py` (buil | `docs/context-development.md` (the VS Code extension's removal, 29 Nov 2026) | 44 → 37 |
| `d8dc25fe23c8` | Every app carries `Contents/Resources/bu | `docs/context-development.md` (the VS Code extension's removal, 29 Nov 2026) | 22 → 20 |
| `dccf23073986` | The enrolment rungs are one rule with | `docs/context-board.md` (the VS Code extension's removal, 29 Nov 2026) | 92 → 91 |
| `e7202dcecf54` | 4. **It refuses a directory that is not | `docs/context-board.md` (the VS Code extension's removal, 29 Nov 2026) | 43 → 38 |
| `fe576598d895` | Binding is by elimination, narrowed to | `docs/context-board.md` (the VS Code extension's removal, 29 Nov 2026) | 159 → 162 |
| `6d0674c31f24` | "Needs you" is a property carried on t | `docs/context-panel.md` (one agent-state mark, 6 Dec 2026: the tab's `!` mark and the narrowed row edge) | 157 → 169 |
| `c9f6912ee3d4` | SwiftPM builds only the panel.** `test | `docs/context-development.md` (the phone job moved to the Xcode 27 runner, 1 Dec 2026) | 46 → 58 |
| `87a6fa8164e0` | The gate lives inside `_dispatch_card_locked` | `docs/context-board.md` (card dependencies, 24 Sep 2026) | 84 → 74 |
| `4a16e136909b` | Three rules in the API layer (`Models.swift` — envelope and fleet | `docs/context-panel.md` (the flag count dropped, 3 Oct 2026: the *split transport contract* plan) | 127 → 126 |
| `602f3af9a2c4` | The inbox routes; it does not answer | `docs/context-panel.md` (the phone's Needs you row answers a permission ask, 14 Nov 2026) | 209 → 233 |
| `184597b10778` | Host dependencies (rumps, psutil, etc.) live in | `docs/context-development.md` (tightened for the role-load floor, 6 Dec 2026: the *tests speed fast tier* plan) | 16 → 14 |
| `54785d73681c` | The phone does not clip prose | `docs/context-development.md` (same tightening, 6 Dec 2026) | 31 → 23 |
| `ac1e783183f6` | `/review` reviews a commit (`/review <sh | `docs/context-development.md` (the review reads the main checkout's code map from a card folder, 16 Dec 2026) | 119 → 138 |
| `57bdfa7e207c` | The detail sheet gains a first-class Plan | `docs/context-panel.md` (document readers select across paragraphs, 24 Dec 2026) | 57 → 57 |
| `3b72522bd9ed` | A card leads with its summary | `docs/context-panel.md` (the summary is read in the card window, not on the tile, 26 Dec 2026) | 96 → 97 |
| `2b0f099f586e` | A banner can aim the panel | `docs/context-panel.md` (a banner naming a Lead Agents session opens its conversation, 27 Dec 2026) | 79 → 89 |

| Old section | Paragraphs | Where they are now |
|---|---:|---|
| `# CLAUDE.md` | 2 | deliberate exception (below) |
| `## Project Overview` | 6 | retained in `CLAUDE.md` |
| `### Panel` | 2 | `docs/context-development.md` |
| `### Menu Bar App (.app bundle)` | 1 | `docs/context-development.md` |
| `# Releases omit --allow-untagged and require a clean vX.Y.Z tag.` | 4 | `docs/context-development.md` |
| `### Tests` | 2 | `docs/context-development.md` |
| `# Venv: python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt` | 2 | `docs/context-development.md` |
| `### Cast Pipeline` | 7 | `docs/context-development.md` |
| `### Data Flow` | 1 | retained in `CLAUDE.md` |
| `### Data Flow` | 12 | `docs/context-board.md` |
| `### Panel (`panel/`)` | 32 | `docs/context-panel.md` |
| `### Host (`host/`)` | 32 | `docs/context-host.md` |
| `### Host (`host/`)` | 36 | `docs/context-board.md` |
| `### Session State Model` | 5 | `docs/context-host.md` |
| `## Key Constraints` | 3 | retained in `CLAUDE.md` |
| `## How a request becomes work` | 7 | retained in `CLAUDE.md` |
| `## TODO Tracking` | 1 | deliberate exception (below) |
| `## Reviewing a change` | 1 | `docs/context-development.md` |
| `## Reviewing a change` | 1 | retained in `CLAUDE.md` |
| `# GitNexus — Code Intelligence` | 1 | retained in `CLAUDE.md` |
| `# GitNexus — Code Intelligence` | 1 | deliberate exception (below) |
| `## Always Do` | 6 | retained in `CLAUDE.md` |
| `## Never Do` | 4 | retained in `CLAUDE.md` |
| `## Resources` | 1 | deliberate exception (below) |
| `## CLI` | 2 | retained in `CLAUDE.md` |

```json
{
 "exceptions": {
  "602f3af9a2c4": {
   "replacement": "docs/context-panel.md, '**What can be answered is answered where it is read, on both surfaces**'",
   "why": "The inbox answers since the Mac's Dashboard answers in place (Mac redesign 3a, 25 Dec 2026), as the phone's already did; the recorded opening says it does not."},
  "624fde40351a": {
   "replacement": "docs/context-host.md, '**The daemon acts on a session in exactly eight places**'",
   "why": "The daemon acts on a session in eight places since the account hand-off, the stuck-turn nudge (13 Dec 2026), the goal-thread wake (17 Dec 2026) the Chief Agent's briefing (20 Dec 2026) and the Scout Agent's lines (26 Dec 2026); the count is inside the recorded opening, so it could not stay 'three'."},
  "91bca2b35cb8": {
   "replacement": "docs/context-host.md, '**A newcomer sees two steps first**'",
   "why": "The first-run checklist lost its middle step (Open it in VS Code) on 29 Nov 2026 with the extension; the opening word is the count, so the paragraph's opening could not stay 'three steps'."},
  "d87f40572036": {
   "replacement": "docs/context-development.md, '**Strict build:**' (the extension and its npm lockfile rules are gone)",
   "why": "The VS Code extension was removed on 29 Nov 2026, so its dependency and lockfile paragraph has nothing to describe."},
  "9d240e931e6b": {
   "replacement": "CLAUDE.md, '## Universal invariants', '**The menu-bar strip measures itself** against `STRIP_BUDGET_PT` (310pt)'",
   "why": "The strip budget went from 300pt to 310pt on 25 Sep 2026 when a three-digit to-do count measured 300.2pt and the ladder dropped the Codex cluster; the figure is inside the paragraph's recorded opening, so the opening could not stay '(300pt)'. On 28 Nov 2026 the Key Constraints bullet was removed: the universal invariant states the same budget and spacer rule, and the ladder is docs/menubar-strip-contract.md's; the bytes paid for the skill's rename to /buildidea."
  },
  "413b39a0ca65": {
   "replacement": "docs/context-host.md, 'Eight tools, the only inbound verbs here'",
   "why": "The inbound channel verbs went from seven to eight (bob_attach_report); the opening word is the count, so the paragraph's opening could not stay 'Seven tools'."
  },
  "47bfe5c79b1b": {
   "replacement": "none — TODO.md retired 22 Sep 2026 (the *retire todo md* plan); the CI sentence is in CLAUDE.md '## Build and test'",
   "why": "'Read TODO.md at the start of a session' described a whole-file read; the rule became a bounded read (latest three dated sections, widened by heading or topic), and on 22 Sep 2026 the to-do file, its archive and every rule keeping them were retired (the *retire todo md* plan). The paragraph's CI sentence survives in CLAUDE.md '## Build and test'."
  },
  "7222001e5826": {
   "replacement": "CLAUDE.md, first paragraph; host/tests/test_claude_md_size.py",
   "why": "The 140,000-byte ceiling sentence is stale: the root's ceiling is 30,000 bytes now and the test pins the new figure."
  },
  "b738f1813304": {
   "replacement": "CLAUDE.md, the GitNexus block's '## Resources' table (tool-managed)",
   "why": "The GitNexus resources table opens with the index's registry name in its first `gitnexus://repo/<name>/` row, and the indexer rewrites it between the gitnexus:start/end markers. The re-index of 23 Sep 2026 (the *reindex gitnexus dark army name* plan) renamed the index to dark-army, so the opening could not stay; the four rows and their meanings are unchanged."
  },
  "c49bd0cd3165": {
   "replacement": "CLAUDE.md, the GitNexus block (tool-managed)",
   "why": "The GitNexus banner line ('This project is indexed by GitNexus as <the index name> (N symbols, ...)') is rewritten by the indexer on every `analyze` run between the gitnexus:start/end markers; its counts moved during this run and are the tool's, not a rule."
  },
  "cd8285a58210": {
   "replacement": "CLAUDE.md, first paragraph",
   "why": "The one-line header ('Project guidance for coding agents.') was replaced by a paragraph stating the compact contract and its ceiling."
  },
  "3a47448626a1": {
   "replacement": "docs/context-development.md, '**The app icon and the top-bar mark are one picture.**'",
   "why": "On 22 Sep 2026 the Dock tile and the top-bar mark became the same glitch face. The paragraph opened by saying they were two pictures on purpose, so the opening could not stay."
  },
  "39c21aa5042d": {
   "replacement": "docs/context-development.md, '**Cipher is chief of staff; the other nineteen lead eight areas.**'",
   "why": "The paragraph opens with the chief of staff's callsign, which changed in the 22 Sep 2026 cast rebrand, so the opening could not stay."
  },
  "f89ec2ae1817": {
   "replacement": "CLAUDE.md, '## Project Overview': 'Dark Army monitors Claude Code sessions: a Python daemon reads hooks,'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "59f446d87b63": {
   "replacement": "docs/context-panel.md, '**Dark Army talks while it waits; nothing spins**'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "b9c8624f1beb": {
   "replacement": "docs/context-host.md, '- **dark-army-notify** — Standalone hook handler'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "61e33fa6fa29": {
   "replacement": "docs/context-host.md, '- **dark_army_daemon/** — Async Python daemon (asyncio)'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "12b0deee60fe": {
   "replacement": "docs/context-host.md, '- **`enrollment.py`** — **which projects Dark Army is allowed to watch at all**'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "b21323c80b45": {
   "replacement": "docs/context-host.md, '**The most damaging bug available here is the walk-up.** Dark Army's own state folder'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "3aad295e9317": {
   "replacement": "docs/context-host.md, '**Dark Army's own checkout enrols itself on upgrade, and nothing else does**'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "3698506c2f36": {
   "replacement": "docs/context-board.md, '**What Dark Army observed a run do is a fifth writer ring, and it is a table.**'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "268ea9d4e385": {
   "replacement": "docs/context-board.md, '- **`dispatch.py`** — Dark Army as launcher'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "38c4fb148689": {
   "replacement": "docs/context-host.md, '- **dark_army_menubar/** — macOS status bar app (rumps)'",
   "why": "The product-name sweep of 22 Sep 2026 (the *scrap bob names for dark army* plan) changed the paragraph's opening word: the old product or package name opened it, so the opening could not stay. The paragraph itself is where the replacement says, its rule unchanged."
  },
  "09d9af449624": {
   "replacement": "docs/context-development.md, '| Flag | Effect |' under 'Menu Bar App (.app bundle)'",
   "why": "The `--install` row opens the paragraph and named the old bundle's retirement, which the 23 Sep 2026 retirement of the migration code made false."
  },
  "c71aacfefc02": {
   "replacement": "docs/context-panel.md, '## Panel (`panel/`)': 'A SwiftUI/AppKit executable (`BobPanel`). Reads `~/.dark-army/api-token`,'",
   "why": "The paragraph opened by naming the token file through the old settings folder's path (`~/.bob-companion/api-token`'s successor) inside its first seventy characters; the 23 Sep 2026 retirement of the migration code left it the last sentence routing a reader through the old name, and its follow-up (the *reword panel context opening* plan) reworded the sentence to name only `~/.dark-army/api-token`. The rest of the paragraph is byte-identical."
  }
 },
 "relocated": {
  "01f77691b8b4": "docs/context-panel.md",
  "04a6c347a220": "docs/context-board.md",
  "087f61c816e8": "docs/context-panel.md",
  "0a59f229f29d": "docs/context-board.md",
  "118846449ed7": "docs/context-host.md",
  "140c71e6f1c9": "docs/context-board.md",
  "173ed4d685d0": "docs/context-board.md",
  "184597b10778": "docs/context-development.md",
  "23c8974d9c19": "docs/context-board.md",
  "24d42b03d713": "docs/context-development.md",
  "29a9177fe2b9": "docs/context-panel.md",
  "2a7838738357": "docs/context-board.md",
  "2b0f099f586e": "docs/context-panel.md",
  "2f22193dbb3f": "docs/context-host.md",
  "2f8029f1db92": "docs/context-board.md",
  "30335a2130cf": "docs/context-board.md",
  "3171734ffe6d": "docs/hook-door-contract.md",
  "3429cecc2fc5": "docs/context-panel.md",
  "347b12b81587": "docs/context-host.md",
  "3494e2ad7aac": "docs/context-panel.md",
  "387a53d2fbc0": "docs/context-host.md",
  "390f28c44216": "docs/context-board.md",
  "397599bd0eff": "docs/context-board.md",
  "3a2cc71a589f": "docs/context-panel.md",
  "3b72522bd9ed": "docs/context-panel.md",
  "3bc874381db8": "docs/context-host.md",
  "4056d44de344": "docs/context-board.md",
  "4088b45f3aef": "docs/context-host.md",
  "43b3b222d567": "docs/context-panel.md",
  "45762d689958": "docs/context-host.md",
  "4577b76a0050": "docs/context-board.md",
  "462277a7bf44": "docs/context-board.md",
  "46ac20be2379": "docs/context-host.md",
  "4a16e136909b": "docs/context-panel.md",
  "4d0321430695": "docs/context-host.md",
  "4e8667646457": "docs/context-panel.md",
  "514b3ced68b0": "docs/context-board.md",
  "52502ad3235f": "docs/context-panel.md",
  "5390d3970fe7": "docs/context-board.md",
  "54785d73681c": "docs/context-development.md",
  "57bdfa7e207c": "docs/context-panel.md",
  "59180d68faf7": "docs/context-board.md",
  "5a2e75388331": "docs/context-board.md",
  "5ae52505c5ca": "docs/context-board.md",
  "62d471b527bd": "docs/context-host.md",
  "64bda82b7bfb": "docs/context-panel.md",
  "6611c6b0b977": "docs/context-development.md",
  "6640b9eb9f83": "docs/context-board.md",
  "67b511833b04": "docs/context-host.md",
  "681bcab59880": "docs/context-development.md",
  "68f8526827aa": "docs/context-development.md",
  "69e00bc67248": "docs/context-board.md",
  "6b05f9d006e1": "docs/context-host.md",
  "6cb1e04effd6": "docs/context-board.md",
  "6d0674c31f24": "docs/context-panel.md",
  "7241dbd2b0fb": "docs/context-host.md",
  "73a633db9cf2": "docs/context-development.md",
  "7d1fd4e9af60": "docs/context-board.md",
  "7e3c27c40067": "docs/context-host.md",
  "8159d716d328": "docs/context-board.md",
  "81e740756c3a": "docs/context-panel.md",
  "846bdb9820b0": "docs/context-panel.md",
  "87a6fa8164e0": "docs/context-board.md",
  "88620543ce52": "docs/context-board.md",
  "89151e3518e5": "docs/context-host.md",
  "899e989df0ea": "docs/context-panel.md",
  "8c7abaa2a11f": "docs/context-development.md",
  "8dfe52ea92c8": "docs/context-panel.md",
  "929bbe62b430": "docs/context-host.md",
  "9474c08e9d7e": "docs/context-host.md",
  "96c75879b53b": "docs/context-panel.md",
  "989ed746ac93": "docs/context-panel.md",
  "9a38cdce7bc4": "docs/context-board.md",
  "9a7ecdd64f41": "docs/context-host.md",
  "9e08aa01f70c": "docs/context-host.md",
  "a0cda1a78752": "docs/context-board.md",
  "a258cd9e62e7": "docs/context-host.md",
  "a448c508b07c": "docs/context-development.md",
  "a55e92a6b4c9": "docs/context-host.md",
  "a6940c4394e4": "docs/context-board.md",
  "a85d1eeef27d": "docs/context-board.md",
  "a95084cf761c": "docs/context-panel.md",
  "ac1e783183f6": "docs/context-development.md",
  "ad0d0a6af80e": "docs/context-board.md",
  "ad232a6f9f92": "docs/context-board.md",
  "ae654eeeee34": "docs/context-host.md",
  "aee5a611d5c2": "docs/context-board.md",
  "aefb499e503f": "docs/context-host.md",
  "b15238b891f6": "docs/context-board.md",
  "b40865bf2b54": "docs/context-panel.md",
  "b79ba37518fe": "docs/context-panel.md",
  "bb512c236907": "docs/context-host.md",
  "bc38244bf2ab": "docs/context-board.md",
  "c0edeaae6851": "docs/context-host.md",
  "c531624135b8": "docs/context-board.md",
  "c789627ddbf0": "docs/context-board.md",
  "c79af5f046f6": "docs/context-board.md",
  "c9f6912ee3d4": "docs/context-development.md",
  "cc6f02a04e07": "docs/context-board.md",
  "cc83b1808503": "docs/context-host.md",
  "d0c2d8e32680": "docs/context-panel.md",
  "d2fdb422a543": "docs/context-panel.md",
  "d46331c22687": "docs/context-panel.md",
  "d6c7057236ac": "docs/context-development.md",
  "d76179495c41": "docs/context-host.md",
  "d7b7c5e6cd98": "docs/context-board.md",
  "d8dc25fe23c8": "docs/context-development.md",
  "dbcfa3643416": "docs/context-board.md",
  "dbd2798a76b4": "docs/context-development.md",
  "dccf23073986": "docs/context-board.md",
  "e4d8c73fad3c": "docs/context-panel.md",
  "e7202dcecf54": "docs/context-board.md",
  "ea1597ef2abb": "docs/context-board.md",
  "ec32208975d6": "docs/context-panel.md",
  "ef8c55b1ccd8": "docs/context-board.md",
  "f02da1dba3ba": "docs/context-board.md",
  "f67313e5ece0": "docs/context-development.md",
  "fe576598d895": "docs/context-board.md"
 },
 "retained": [
  "6493eadfcdb8",
  "cfb4d0b112d3",
  "af163777a480",
  "3fc05a2f95b4",
  "e152c6d53fae",
  "130d1aa9bad7",
  "b772522344c7",
  "1fcccf69db95",
  "f09c6def7fda",
  "9ca0c1ed7e6a",
  "b2c01b42c8e6",
  "4d925876cccc",
  "70a13ec1fd8e",
  "5954c0889294",
  "1f5ad9d2b175",
  "cf994d2145e0",
  "4f68d53deb5e",
  "55b6a74fa169",
  "beca796bc978",
  "24efa1cfad19",
  "e90c55a520e5",
  "7abbb86d7b6e",
  "ef0ca6e23b55",
  "fdb55632ccb4",
  "1b5d259b2d60",
  "7be4bd66b770",
  "96146118dfc3",
  "d90352092611",
  "7cf9f4c3c667"
 ]
}
```

## Wall time — the 21 Sep 2026 audit

Token loads were measured above; **time** was not, and time is what the
person waits on. Four implement runs of two small cards on 21 Sep 2026 read
from their transcripts and gate logs:

- The full host suite (9,270 tests) took **9:00–10:10 single-process** under
  fleet load, and each card ran it **four to six times** — the implementer
  once or twice, the verifier once plus a whole-suite replay in a baseline
  worktree (10 min, 70 foreign failures to classify), and a repair round all
  over again. 40–55 of each cut run's 70 minutes were pytest wall time; both
  cut runs ($38, $40) never reached the handoff.
- The baseline was never green: `tests/test_review_fixes.py` (a helper
  missing the field commit `f6f2dee` added) and `tests/test_ship_context.py`
  (a retained `CLAUDE.md` paragraph edited in place, which the preservation
  check counted as lost) were red on every run, so every run spent attempts
  deciding what was PRE-EXISTING.
- Every card ran every phase: four helpers minimum, and any `ios/BobPhone/`
  path sent the card through security review with nothing to find.
- The ledger row, the delta digest and the worktree recipe were retyped
  inline per gate, slowly and not always the same way.
- Not a cause: the shunt guard (threshold 1,200 lines here; three refusals
  that day).

What changed, and what it measured:

- **`host/pytest.ini`** gives every test a 300 s ceiling (`pytest-timeout`)
  and the full suite runs `-n auto` (`pytest-xdist`): **3:14 across eight
  workers** against 9–10 minutes, 9,267 passed. Both plugins are in
  `requirements-dev.txt`; a single-file run stays one process. The
  same-day test audit (21 Sep 2026) then cut 180 tests and
  the critical path — the notify session-start pair, the parse-all-sources
  check, the terminal picture test, the pty teardowns — and `--dist
  loadfile` keeps a file's tests on one worker: **2:43 across eight
  workers, 9,166 passed**, the longest single test now the phone's
  parse-all at 26 s.
- **`.claude/skills/buildidea/gate.sh`** — `snapshot`, `dispatch`, `run`,
  `baseline`, `classify`, `lane`, `digest` — is the one copy of the ledger
  row, the budget and same-failure stops (exit 3 and 4), the text-only
  Phase 0 patch (binaries excluded so a dirty `.vsix` cannot poison
  `git apply`), the baseline replay **by id** in a worktree under `$SCRATCH`
  (never the whole suite, never this tree), and the review floors.
  Failing ids are read whole off pytest's summary line (through the
  parameter's closing bracket, else up to the ` - ` that opens the message),
  **never word-split**, so `[ /clear]` matches the pre-existing list.
  Every other gate records failed test names, else compile errors or one
  error line, else nothing (the failure reader both helpers share,
  `docs/agent-pack.md`), so two different failures no longer compare equal.
  `host/tests/test_ship_gate.py` runs it on a throwaway repository.
- **The snapshot knows a restart (28 Dec 2026).** `snapshot --plan` calls
  `inherited.py`: in a card's own folder the baseline is the trunk commit, and
  in a shared one only files an earlier run recorded and nobody changed are the
  card's (`docs/card-worktrees.md`, *A card started again*).
- **Three failure classes.** `YOURS` (the delta touches the test or its
  module, or a tree the test greps *and* the id is green at the baseline,
  or the id is green at the baseline),
  `PRE-EXISTING` (red at the baseline too — never fixed in the run) and
  `IN-FLIGHT` (a candidate dirty now, clean at this run's baseline, and
  absent from the delta — including `ios/BobPhone/`, `docs/`, or the agent trees
  `.claude/agents/`, `.codex/agents/`, `.grok/agents/` for tests that read
  them; or a test green at baseline and red at clean HEAD, broken by a commit
  landed since). Two cards building in one
  tree stop sorting each other's red tests. **28 Dec 2026** added the
  clean-HEAD case: on 13 Dec `683edf0` landed on main mid-run and its red pins
  were called `YOURS (green at baseline)`. An unbuildable baseline still
  classifies those dirty sources as `IN-FLIGHT`, not `YOURS`.
- **The full suite runs once per clean run when the tree is unchanged** — the
  implementer's, which the verifier's own `gate.sh reuse` re-proves — and
  twice when it answers `RERUN`; after a fix only the failing ids and the
  targeted files, the full suite at most once more when the fix reached a
  module outside them.
- **The lane.** `gate.sh lane` reads the delta and prints `fast` through one of
  two doors (Phases 6.7–6.9 skipped, said so in the handoff), else `full`. Both
  need no security match, no integration match and no path on
  `FULL_LANE_PATHS` (the old integration list, which refuses the short review and
  nothing else). *small*: at or under 150 changed lines. *looks* (23 Dec 2026):
  at least one drawing file (`.swift` directly in `panel/Sources/BobPanel/` or
  `ios/BobPhone/` whose name ends in a drawing word such as `View`, `Card`,
  `Row`, `Sheet`, `Pane` or `Look`; `DRAWING_PATHS` is the list, and a name it
  does not hold is not drawing), every other path a test beside it or a `docs/`
  `.md`, at most 300 product lines, and no product line holding a listed
  sending spelling. It refuses those spellings only: a view helper outside the
  list still passes. It fails closed on the receiver: any method on a client, home, outbox,
  transport or actions value, `PhoneActions.`, `enqueue(`, a method handed
  `client:` a client, the write verbs on any receiver, the bare `send(` /
  `post(` / `press…(` calls and the listed view helpers that send (`merge(`,
  `deploy(`, `start(`, `delete(` and the rest) (`SENDING_CALLS`). The judgment floors still apply on a short review.
- **The security path floor names the phone's doors**, not every phone file.

**21 Sep 2026 — wall time, second cut.** Classify: `docs/` sibling is
`IN-FLIGHT` (inventory tests). Orchestrator packets paths; one impact,
one grep. Verifier cites the full suite for a subset pytest. `LANE:
full` spawns 6.7–6.9 together. New API prose goes in the long-form
contract; inventory is a standing convention; a load-set REQ-minor does
not `ITERATE` when the floor is already over.

**7 Dec 2026 — measured again.** On an idle 18-core Apple M5 Max: 14,937
host tests collect in about 2 s; the full host suite (`-n auto`) takes 60 s
wall; the panel's warm `swift build --build-tests` 4 s and `swift test` 52 s.
On CI's `macos-15` runners the host job takes about 8 minutes and the panel
job about 3. The briefs and `docs/context-development.md` say "about a minute
on an idle Mac, several under load" rather than a figure so they do not go
stale; this paragraph is the dated figure, and the next measurement adds a
paragraph rather than editing this one.

**7 Dec 2026 — a tree-owned id replays at baseline first.** A test the delta
owns only through a broad candidate (`docs/`, `ios/BobPhone/`, the agent
trees, `CLAUDE.md` / `AGENTS.md`) is replayed once at the baseline: red there
is `PRE-EXISTING`, green there is `YOURS` (`— green at baseline` after the
parenthesis). The test's own file and its module still own at once, with no
replay. A `docs/` delta had made an inventory failure that predated the card
`YOURS`.

**24 to 25 Dec 2026 — a fourth answer, tried and dropped.** An id green at the
baseline and owned by nobody could be called flaky when it passed alone in a
kernel sandbox that refused every changed file. The sandbox ended each process
it refused, and macOS opened a crash window for each one, in every full suite.
Without the kill the system log was the only proof against a test that hid the
refusal, and 5 of 189 tries excused a guilty test: nothing was logged and no
loss was reported. It had excused no test in real use. The person chose that
such an id is always `YOURS`, so the answer must not come back; a test that
fails by chance is fixed at its cause.

**7 Dec 2026 — the fast tier in fix loops.** The fix loop after a red final
run is the failing ids plus the targeted files (`pytest-targeted`), then the
quick set (`pytest-fast`: `-m "not slow" --dist load`, the full suite's wrapper
and worker argument); the full suite runs once at the end and once more only
after a red final run was fixed, never skipped after a fix and never a third
time. `--dist load` spreads the tier per test, not per file, because it builds
no Swift fixture. The guard also learned the script gap: a stand-in script
started by path counts as its `#!` interpreter, which moved the 30 s
`test_query_kills_and_reaps_on_timeout` (via the `fake_cli` fixture) to the
slow side. Measured on this Mac, back to back, fast first (load average 1.8 to
5.8 for the fast run, 10.7 to 15 for the full one, other agents running; three
pre-existing reds in both):

| Run | Tests | Wall |
|---|---|---|
| before, fast, `-n auto`, `--dist loadfile` | 12,706 | 47.1 s |
| before, fast, `-n auto`, `--dist load` | 12,706 | 38.4 s |
| before, full, `-n auto` | 14,937 | 59.9 s |
| after, fast, `-n 8`, `--dist load` | 12,780 of 15,128 | 42.7 s |
| after, full, `-n 8` | 15,128 | 78.4 s |

The tree grew between the two measurements (so the counts differ), and the
full run met a busier machine; the fast tier took 0.54 of the full suite's
time. What still bounds the fast tier is the 20 s privacy-walk test, a
wall-clock wait owned by plan 3, plus the worker start-up.

**7 Dec 2026 — the verifier reuses a re-proved green run.** Measured on an
18-core Mac: the full host suite 60 s wall (211 s user, 202 s sys) and the
panel `swift test` 52 s, each run twice per clean card. `gate.sh run` now
stamps a `pytest-full` or `swift` log with a tree fingerprint before and after
the run and an `exit:` line, and `gate.sh reuse <gate>` (read-only) answers
`REUSE <log>` or `RERUN <reason>`: the helper is the reviewed copy, the last
ledger row is exit 0 and its log agrees, the logged command is the canonical
one (the suite-lock and low-priority wrappers stripped), the two fingerprints
match each other and a fresh one taken now, and the summary shows a passing
count. The fingerprint covers every tracked or untracked-not-ignored path
(name, mode, bytes, and whether git tracks it) and the toolchain, which
`delta_digest` does not. It leaves the commit out: the log names it, and it must
be `HEAD` or its ancestor. The
verifier takes its own fingerprint and reads the log itself; it never reads the
implementer's report. A forged log is not prevented, only made deliberate: the
implementer can write `$SCRATCH`, and the briefs forbid a hand-written row.
The second run is skipped only on a re-proved, unchanged, green, canonical run.
The agent pack's generic helper is untouched.

Not changed: the role loads. `CLAUDE.md`'s rule that a selected document is
read whole stands, and each role's own budget in `inventory --check`
(`ROLE_BUDGETS` since 6 Dec 2026; the 24% aggregate floor before it) is the
bound on any brief growing.

## Tests of the test tools

*27 Dec 2026.* Eighteen host files test our own build and test machinery (the
gate helper, the test queue, the simulator lock, the brief evaluation, the build
check). They were about 40% of the host suite's test time and said nothing about
the app. `host/tests/tooling_tier.py` lists each with every path that wakes it.

- **They sleep** in a landing's whole run and in a build's closing run while
  nothing on their list, nor the file itself, changed. The run says how many.
- **Any doubt runs them all**: no baseline, a commit that is no merge, a change
  that cannot be read, or one to what every run shares (`ALWAYS`: `conftest.py`,
  `pytest.ini`, the requirements and the like).
- **Nothing of the app can hide there.** `test_tooling_tier.py` fails for a file
  that imports a module, or opens a path from the checkout's root, that it does
  not list; for a `SAFETY` test; and past 20 files. A test of the shipped daemon
  (`test_merge_lanes.py`, `test_chief_rebuild_daemon.py`) is no such test. The
  briefs' wording about the gate is `test_ship_gate_briefs.py`, which never
  sleeps, so an edited brief does not wake the gate's own tests.
- **They still run whole** on every push (`.github/workflows/tests.yml`), in a
  deploy (`docs/deploy.md`: it has no baseline, so nothing sleeps), in a release
  and in any plain `pytest`. There is no run of its own at night: a maintenance
  chore is a read-only agent session (`docs/maintenance-runs.md`), and a
  scheduled test run would need a new kind of job.

## One full run per card

*22 Dec 2026.* A card ran the whole host suite about twice and queued for each
turn: over the 45 rows of `ship-runs.jsonl` naming this project, 2.13
`pytest-full` runs a card, not counting the verifier's own (1.37 at one
dispatch, 2.5 at two, 3.4 at three; 14 of 44 cards had a `verify` repair, 14 an
`audit` repair), and nine leftover logs showed queue waits of 0:51 to 6:00 for
runs of 153 to 273 s over about 20,680 tests.

**The rules.**

- While building and repairing, a card runs the failing ids
  (`pytest-targeted`), then `gate.sh run pytest-touched`: the files
  `tools/touched_tests.py` picks, plus the checks of the guard set
  (`host/tests/guard_tier.py`) the change can affect. It takes no command and no suite lock, and runs
  on four workers under the shared worker budget. `pytest-fast` left the briefs;
  `gate.sh` still accepts the name for runs already going.
- **The pick**, first match wins (23 Dec 2026: unsure picks what it can name
  and says `unsure: <path> — <reason>`; it no longer answers `full`). A deleted
  or renamed file → the tests naming it, and for a module those importing it.
  `gate.sh`, the picker, a configuration file, a package entry point → the
  tests naming it. A test file → itself and the tests importing it. A test
  registry (`slow_tier`, `guard_tier`, `ui_counts`, `swift_pin_keep`) whose
  list entries alone changed → the files named; new or changed beyond them,
  and any other shared file under `host/tests/` → the tests importing or naming
  it (for `fixtures/<folder>/…`, also those naming the folder). A daemon or
  menu-bar module → its own tests and every test importing or naming it, when
  at most 25 do; a wider module → its own and the change's tests if one reaches
  it directly or through one importing module; a module no test names or
  reaches, unsure → its own tests, the change's tests and the named pick (a
  module that does not parse: without the named pick). A `panel/` or `ios/`
  file → every test naming it, plus that app's *walkers*: the tests that
  mention the app and, themselves or through a helper, walk folders or compose
  Swift names (about 125 files each); no walker → unsure, the naming tests.
  Anything else (docs, briefs and the rest) → every test naming it, else
  unsure. A registry name moved between two lists counts as moved. The files
  red in the newest red pytest row are added. More than half of all test files
  picked is cut to the changed tests, each changed module's own tests, the red
  files and the guard set; still more than half, to the red files and the guard
  set. `full` is left for a picker failure: no readable baseline, a git error,
  an unreadable or empty guard set, an unexpected error.
- **Changed names** (22 Dec 2026). For every changed, not new, daemon or
  menu-bar module, the innermost function or top-level constant holding a
  changed line (old and new copy), and the functions of the new copy that call
  one, add the test files that say the name as a whole word, when 1 to 8 do
  (`NAMED`). It only adds; a module that does not parse is unsure. It finds the three files missed on 887e8a7b and
  aecb80d5 (a limit of 6 misses one), with a median of 8 more files over the
  last 40 merges (mean 18, most 77), an estimated 10 s on a 110 s run. It did
  not find c1d3af93's `test_merge_trip_daemon.py`: the full run stays.
- **Only red quick runs count** (22 Dec 2026): a green `pytest-targeted` or
  `pytest-touched` run no longer spends an attempt. `pytest-full`, `swift` and
  `phone` count as before, since each costs a turn in the line.
- **One confirming run** (22 Dec 2026), per gate per dispatch, for
  `pytest-targeted`, `pytest-touched`, `swift` and `phone`, never
  `pytest-full`: when the gate is stopped (budget spent, or the same ids red
  twice), its last row is red and the tree has changed since, `gate.sh` runs it
  once more and marks the row `confirm`. Red ends the gate for the dispatch
  (exit 3), unless every red id is PRE-EXISTING, which proves the fix; an unchanged tree behaves as before. Over the 25 builds of
  22 Dec, five stopped with the fix written and were asked about.
- A `full` pick (the picker failed) is recorded as `pytest-full`, with its
  command, lock and budget. A hand-run `gate.sh run pytest-full` without
  `--closing` is refused (exit 2, nothing runs).
- **The apps' suites follow the same rule** (26 Dec 2026). While repairing, a
  card runs the changed test classes alone (`gate.sh run swift-targeted <n> --
  <Class…>`, `phone-targeted`).
- **On a card branch no whole suite runs at all** (26 Dec 2026): the merge runs
  every one the card reaches, on the merge commit, before main moves. Measured
  over 43 merged cards: 2.06 h of a card's 6.7 h stood in the test line, and
  whole runs inside cards were most of it. The price is that a failure outside
  the touched tests shows at the merge, where its reviewer repairs it; judge it
  by red landings (under one in ten) and test-line runs a card (from 6 to 2).
  A run on another branch has no merge check, so it keeps its one full run.
- **One repair for every finding** (26 Dec 2026). The verifier and the reviewers
  all look before anything is repaired, and one builder gets every finding:
  78 repair rounds were counted in one week. The order is in
  `references/implement.md`, checked by `step_map.py`.
- **A call that ran no test costs nothing** (26 Dec 2026). `gate.sh run` goes to
  each gate's own folder, drops a leading `cd` to it and refuses a dispatch that
  is no number; `tests_first.py red` refuses a run in which no test ran.
- **The guard set** is every security, secret, locked-door, data-loss and
  destructive-action test (`SAFETY`), the checks over the whole tree
  (`REPO_WIDE`) and the byte-equal pins. **A small run that a whole run follows
  holds the part of it the change can affect** (27 Dec 2026): the checks over
  the whole tree (a slow one that reads one app, `NARROW`, when that app
  changed), the byte pins when `panel/` or `ios/` changed, and a safety test
  when it is picked, or when the test, or a module it imports, imports a changed
  module. A doubt about any path but a page (`unsure:`) takes the whole set.
  What the short list misses, the whole run on the merge commit finds before
  main moves. **A fast track and a carried landing have no whole run after them
  and hold the whole set, always** (`touched_tests.pick`'s own default). The cap is 130 CPU-seconds and only
  `REPO_WIDE` entries may leave to meet it. A safety-named file in neither list
  fails `test_guard_tier.py`.
- **One full run** (off a card branch), on the finished code, after the lane or the reviewers
  (`references/implement.md`, *Phase 6.10*). It is run with `--closing`, a
  budget of its own that only a red run spends (two a dispatch), so a builder
  that used both `pytest-full` attempts cannot leave it without one. `gate.sh reuse pytest-full` proves
  it: the logged commit is `HEAD` or its ancestor, and every file's name, mode,
  bytes and whether git tracks it, the toolchain and the command are the same,
  with exit 0 and a passing summary, so a commit of the same files does not
  repeat the run. A red there is repaired, re-reviewed and run again.
  Nothing is reused between sessions, and GitHub's checks are unchanged.
- Each gate row carries `cpu_s` and `wall_s` (the lock wait left out), folded
  into `ship-runs.jsonl` as `gate_seconds`.

*23 Dec 2026: fewer repeated checks.* Measured over the builds since the rule
of 22 Dec: 66 `pytest-full` runs in 30 builds (2.2 a card, 12 with exactly one);
in 13 builds `run pytest-touched` became `pytest-full` 42 times, 29 of the 36
extra runs; two builds ran `pytest-full` by hand. The integration review ran on
47 of the last 75 merged cards; the short review took 4 of 75. Where each kind of integration finding is caught now:

| Kind | Cards | Caught by |
|---|---|---|
| Installed copy differs from the source | bd615eba, a5036d5b, d092a693, 2a1c849d | integration review |
| Saved data, and what comes back after a restart | c4dd3055, 959e81eb, 2aa6b4e4, 7a0711af, 37dedbed | integration review |
| A press that ends or deletes something | d32edbde | integration review |
| A press that does nothing, a control missing on some rows | 3c4112cd, 37dedbed | bug auditor; Review & merge |
| Threads, subprocesses, locks, timeouts | 15e1cd72, d806e5fc | bug auditor |
| The workflow's own tools and CI wording | bc10ee57, afae7306, c4dd3055 | bug auditor; `gate.sh`; `analytics_check.py` |

Replayed over the last 75 merged cards, the two new floors match 41 (the plan
estimated 33): **55%, over the half target**, before any review spawned on
judgment. The extra matches are content words such as a saved-data write. The
short review takes 4 of the same 75 (3 *small*, 1 *looks*: dcb14a8f), against 3
for the old gate on those cards: **a net gain of one card**, not the two the
plan estimated (b77b4aa0 changes `ChiefTeam.swift` and `ColumnText.swift`,
whose names the drawing list does not hold).
`python3 tools/checks_report.py` reads the next 20 finished builds and ends on
`checks: MET`, `NOT MET` (naming the figure past its line and what to turn
back) or `TOO FEW`.

**What the shorter small run saves** (27 Dec 2026), replayed over the last 20
card merges with each test file's own seconds: a median of 3,246 s fell to
1,393, 326 entries to 256. Most of it is the tests of the test tools, which an
app file used to pick because they walk both apps (*Tests of the test tools*);
with the whole guard set the same runs take 1,446 s. Naming what reads the
apps' Swift (`swift_pin`) is done only for a run that asks by that mark: it was
16 of the 28 CPU-seconds each worker of every run spent collecting the suite.

**Figures.** The guard set on 22 Dec 2026: 151 entries, about 4,600 tests,
**108.5 CPU-seconds** (81.2 user, 27.3 system) and 42 s wall on four workers at
low priority, load 6.7 at the start. An earlier draft of the list measured 128
CPU-seconds and 90 s at load 14. `test_state_fence.py` joined `SAFETY` later the
same day, alone about 19 CPU-seconds, so the set sits close to its cap. The pick, simulated over the last 120 card
merges, answered `full` for 20 (17%: 12 a fixture, 5 `conftest.py`, 2 a wide
module with no test of its own, 1 a deleted file); the rest picked a median of
1,910 tests beyond the guard set (90th percentile 5,335). At 0.027 CPU-seconds
a test that is an **estimated** saving of 5 to 7 processor-minutes a card and
one queued full run; `gate_seconds` is what will measure it. The first gated
full run that carried the figures, the same day: 21,061 tests, **1,160
CPU-seconds** and 239 s wall on eight workers at low priority, which is more
than the 0.027 a test the estimate assumed.

With the walker rule, a replay of the same 120 merges answers `full` for **37
(31%)**: 17 a shared test file, 8 more than half the suite, 12 the rest. That
is above the 17% simulated before the rules were built; answering `full` for
every unnamed app file made it 54%.

A card that edits `gate.sh` still runs the suite more than once: `reuse`
refuses a changed helper.

**The phone follows the same rule** (22 Dec 2026). Over 45 cards, 19 ran the
phone gate 31 times (1.6 a phone card) before the checker's own unrecorded
build. The checker now reuses a green phone run for unchanged code, the build
takes its turn in the suite queue, and a repair outside `ios/` waits for the
final run. A repaired phone card still builds twice. The contract is
`docs/machine-load.md`, *The phone's simulator tests*.

*22 Dec 2026: the review's run.* Over 24 merged cards (11:19 to 19:48) a
Review & merge took a median 16.2 minutes, 15.3 of them tests (356 of 379
minutes); 7 reviews finished a whole host run in one process (median 921 s
against 203 s on several workers), and 37 whole runs finished for the 24
cards, 1.5 each. The reviewer's orders now ask for one whole run, on the last
commit, written as `CLAUDE.md` writes it
(`dispatch.REVIEW_TEST_ORDERS`). The aim, over the next 20 merged cards: a
median of at most 10 minutes and no one-process run.
`python3 tools/review_timing.py --last 20 --since <the restart that carried
this>` answers MET, NOT MET or TOO FEW from the reviewers' own transcripts;
`--last 24 --until 2026-12-22T19:55` repeats the baseline. It counts commands
as written (an abandoned or waited-out one too), so its run counts read higher
than the finished runs above, and its lock wait is a floor. The orders reach a
review once the app is rebuilt and restarted; one already running keeps the
orders it opened with.

*26 Dec 2026: the before figures, and one command.* `python3
tools/suite_cost.py report` prints the test work per card on both sides; a card
that ran `pytest-touched` is *after*, any other *before*. Read off this
project's rows that day:

| | before | after |
|---|---|---|
| Cards | 172 | 79 |
| Full runs a card | 2.3 | 1.23 |
| Small runs a card | 3.31 | 6.73 |
| Phone runs per phone card | 1.96 (57 cards) | 4.18 (22 cards) |
| Processor-minutes a card | 65.6, estimated | 70.95, measured |
| Tests added a card | not recorded | not recorded |

Before processor-minutes are each card's run counts times the median measured
cost of one run, so read them as an estimate; the verifier's own runs are on
neither side. Once 20 cards carry `tests_added` and `failed_tests`, run the
command again and write its table here. The weekly retrospective carries the
same four figures per card. A deploy's suites run through
`tools/deploy_suites.py` (`docs/deploy.md`).

## Weekly retrospective

Observed crew figures are no longer kept by hand. `tools/retro.py` reads a
window of `ship-runs.jsonl` (`.claude/skills/buildidea/loop.py` writes it at
every run's handoff), the daemon's own `/api/outcomes` cost and rework
figures and the last day of the event log, compares them with the previous
retrospective and ranks what got worse: manual-check rate, verdict mix,
repair rounds, cost per phase, rework rate, API-error loops, friction and
the share of findings that left a rule. A figure it could not read is
`unavailable` with a reason, never zero, and a comparison needs at least
three runs on each side. The weekly scout (`scout/<date>-weekly-retrospective/`,
git-ignored) writes the report and files at most three Prep cards; the
procedure is `.claude/skills/scout/references/retro.md` and the contract is
`docs/agents.md`, *The improvement loop*. The hand-written *Wall time* audit
below is history and is not extended.

## Load-time context

Claude Code can run a shell command as a skill loads and inline its output, the
inline form `!` followed by a backticked command, so the small facts a skill
always looks up first arrive with its instructions and cost no model turn.
Three skills use it: `review`, `buildidea` and `scout`, each under an
`## At load` heading. `host/tests/test_skill_load_context.py` pins the closed
list of injected lines. The five rules:

1. **Only Claude Code's built-in read-only commands** (`git rev-parse`,
   `git status`, `git log`, `grep`, `ls`, `cat`, `which`, with `head`, `wc` and
   `cut`), so no settings row or `allowed-tools` line is needed. Nothing that
   writes, opens the network, reads outside the project, climbs a path with
   `..`, or uses `$(...)`, `;`, `&&` or a redirect other than `2>/dev/null`.
2. **Always exits 0.** A command that exits non-zero, or one the permission
   check does not allow, stops the skill from loading; it does not prompt.
3. **Bounded** to 30 lines and 4 KB per line through `head -n`, `wc -l` or
   `cut -c`.
4. **The step stays written** beside a fallback sentence (`was not filled in
   at load`) for every place the line does not run: Codex, Grok, a session
   whose Bash permission asks, `disableSkillShellExecution`, a bracketed note.
5. **Synced copies move together**, in the inline form only, never a fenced
   `!` block. The `/review` twin is written by `tools/sync_review_skill.py`;
   the pack template and the Codex and Grok buildidea and scout adapters are
   separate texts and are not converted.

**No `..` in a path.** Claude Code's permission check refuses a read whose
path climbs with `..` (`${CLAUDE_SKILL_DIR}/../../../CLAUDE.md` was refused
when probed in a real `claude -p` session on 2026-12-15), and a refused line
stops the whole skill from opening. *Present* and the scout banner therefore
read paths relative to the session's folder, which is the repository root
whenever these skills run; from anywhere else they come out empty and the
fallback runs the step.

Known limit: `${CLAUDE_SKILL_DIR}` is unquoted in buildidea's banner line, so
a checkout path with a space leaves the banner empty; the fallback then shows
the file itself, and nothing fails.

If a converted skill fails to open in a real session, its `## At load` block
comes out; permissions are never widened to rescue it.

**The audit, every skill under `.claude/skills/`:**

| Skill | Verdict | Why |
|---|---|---|
| `review` | converted | Step 0's code-map commit **and folder**, and Step 1's count and five commits are tiny, read-only and needed before the first question. |
| `buildidea` | converted | Phase 0 steps 1, 3, 4, 5 and the `intro.txt` banner. Step 2's snapshot writes scratch files, so it stays a model step. |
| `scout` | converted | Phase S0 is Phase 0 minus the snapshot, plus the same banner. |
| `daemon-probe` | not converted | Reads sockets, processes and `~/.dark-army/`, outside the project and the read-only set. |
| `autopilot` | not converted | `goal_board.py` goes through Python, not in the read-only set, and is needed on every wake. |
| `goal` | not converted | Its opening `curl` is not read-only, and the project depends on the person. |
| `knowledge` | not converted | Step 1 is an MCP call; `questions.md` is over the bound; seed-once pack template. |
| `analytics` | not converted | The opening depends on the mode, and `pull` reaches the network. |
| `releasing` | not converted | Rare, and its opening uses `$(...)`. |
| `integration-pass` | not converted | Phase 1 is long and slow; its banner is needed only at Phase 2. |
| `security-audit`, `security-audit-update` | not converted | Synced from the template and upstream; large reads or network fetches. |
| `shunt` | not converted | No opening step; used on demand. |
| `gitnexus-*` (six) | not converted | GitNexus's own reference text, no fixed opening command. |

**Before, 2026-12-14** (`python3 tools/ship_efficiency.py observed --days 14`):
refinement 89 runs, 61 sessions with history, `(parent)` 1,140 turns;
implementation 91 runs, 49 with history, `(parent)` 1,728 turns.

**After: not yet measured.** On or after 2026-12-28 re-run `python3
tools/ship_efficiency.py observed --days 14` and write the figures here. One
turn is about 5% of a refinement parent, close to the noise in a 14-day window.

## Fewer reviews per card (31 Dec 2026)

A build is checked by a program and one agent instead of three agents.
`promises.py` runs the plan's acceptance commands and the standing checks;
`bc-bug-auditor` settles what it could not, hunts for bugs and asks the
installed-app questions; after a repair it looks once more, and a second repair
must prove each fault with a command seen red before. `bc-security-reviewer`
keeps its floor in Dark Army. `bc-verifier` and `bc-integration-reviewer` are
kept, and no build spawns them. Every project gets the same rules through the
agent pack.

The page's figures for 226 cards, 27–30 Dec 2026: about 5.9 to 2.3 reviews an
average card, checking 17 to about 5½ minutes, and 330 of 362 serious faults
still caught before the merge review. The merge review then found something
serious on 46 of 186 cards, about 10 in 40.

Where each installed-app question went:

| Question | New home |
|---|---|
| The frozen bundle; dependencies; read off disk at runtime; packaged copies | the one checker, from the integration brief when `installed:` names a match or the change does such work |
| The installed hook path | the same, and hunt item 9 always |
| The loopback API | the same; the doors stay with `bc-security-reviewer` |
| Destructive verbs | hunt items 2 and 12 always; the full list on a match |
| Persisted state | the always-asked list; the full list on a match |
| Panel launch contract; threads and shell-outs | hunt items 8 and 13 always |
| Restart, update, installed app, saved data, words typed and not yet sent | the always-asked list, every card |

**Go back** if, over the first 40 merged cards, the merge review found something
serious on 16 or more, or any door or saved-data fault reached main.

**Undo:** revert this card's merge commit and Rebuild & restart; revert the kit
commit in model-trains, magpie, recap and stockHODL, and the table row in
arpg-blood and model-trains. Nothing stored changes.

## Limitations

- Byte counts are not tokens: the plan's rule of four characters per token is
  approximate, and non-ASCII text is longer in bytes than in characters.
- Explicit load sets are what the instructions ask for. Automatic instruction
  injection by an assistant, a tool read an agent chooses to make, inherited
  history and compaction are not counted and were not observed.
- Keyword and parity tests prove routing and required text, not model
  behaviour; the paired runs that would have tested the compact root against
  the old one can no longer be built, so that claim is retired (*Bounded agent
  evaluation*); the six markers were filled instead by a full-versus-lean
  brief comparison on one pinned commit (`docs/brief-evaluation.md`).
- The map proves paragraphs survived relocation; it does not prove an agent
  reads the subject document the map selects. The rule that uncertainty widens
  is the guard, and it is a rule in prose.
- A delegation to the shunt helper costs a round trip of 10–30 seconds, so
  a small delegation is counterproductive and a project with many files just
  over the 350-line threshold pays that latency often; the threshold
  (`env.BOB_SHUNT_MIN_LINES` in the project's `.claude/settings.json`) is the
  dial, and the ledger records time per delegation without judging it.
- The observed report's dollars are per phase: per helper they are
  `unavailable` except where the provider measured every turn's cost, and
  nothing is estimated. It sees bound card runs only, and Codex and Grok
  stamp no helper name on a turn, so their helpers appear as `(parent)` or
  not at all.
