# ship — implement mode

Loaded after `references/common.md` by every adapter in implement mode
(`/buildidea implement <plan path>`, or a prompt whose first non-empty line is
`Plan: <path>`), and by a plan-mode session the person has explicitly told
to build it now. It runs Phase 6 through the handoff: implement → blind
verify → bug scan → conditional integration review → conditional security
review → handoff. The plan file is the whole brief, and the session that wrote
it is gone.

The steps and branches below, and in the Phase 0 and failure rows of `references/common.md`, are also declared in `.claude/skills/buildidea/step-map.json`; `python3 .claude/skills/buildidea/step_map.py next` answers what is next, advisory only. Where the map and this file disagree this file wins, and `host/tests/test_ship_step_map.py` fails.

## Phase 6: implement

*Implement mode only.* In plan mode the skill ended at Phase 5b, and the card
is picked up by pressing Start on the board. If you are here from `/buildidea
implement <plan path>`, read that plan now — it is the whole brief, and the
session that wrote it is gone. Take the Phase 0 baseline snapshot now if this
session did not already (`SCRATCH="$SCRATCH" bash .claude/skills/buildidea/gate.sh snapshot`).
The card and its plan are the whole package
(`docs/context-board.md`, *A complete Prep card is the handoff*); never ask
for the chat that prepared them.

Read and edit the plan at the absolute path the card or command gave, in the
main checkout; it is never copied into a card worktree's `plans/` (that folder
is git-ignored crew output carried home at release, where a differing twin
keeps the folder, and a partial `plans/` there turned `test_docs_current.py`
red on 16 Dec 2026).

Making a page for the person? Follow *A page opens for every account* in `references/plan.md` first.

Show the **bc-implementer** banner (`banners/implementer.txt`), then spawn
`bc-implementer` with `description: "Implement: <card title, or <slug> where
there is no card>"` and the handoff packet:

```
plan_path: <abs>
context_path: <abs to CLAUDE.md>
references: <the subject documents docs/agent-context.json selects for the
  plan's surfaces and its Files to change — the fallback is every one of them>
baseline_patch: <abs to pre-ship.patch>
baseline_staged: <abs to pre-ship-staged.patch>
baseline_status: <abs to pre-ship-status.txt>
baseline_files: <abs to saved tracked/untracked bytes>
baseline_head: <abs to pre-ship-head.txt>
ledger: <abs to $SCRATCH/ship-attempts.json>
dispatch: <n — 1 for the first spawn, counting every re-dispatch>
Everything already in those patches is pre-existing work by the user. Do not
touch it, do not revert it, do not report on it. Where the plan changes a file
that is already dirty, add your hunks alongside — never rewrite the file whole.

Implement per your brief.
```

Require it to read `.claude/agents/bc-implementer.md` and preserve the
recorded baseline. On a re-dispatch the packet adds `gaps:` — the concrete
unresolved findings, and nothing else from the reviewers' prose.

If the opening prompt carries a line starting `Partner: on`, add `partner: on`
to the packet; otherwise `partner: off`. If it carries a line starting
`Speed-up: on`, add `speed_up: on` too (*Splitting a sped-up card*, below).

### Splitting a sped-up card

Only under `Speed-up: on` (`docs/speed-up.md`), when the plan's `## Files to
change` splits its `## Steps` into groups with **disjoint** files. The split
is this session's (a sub-agent cannot spawn sub-agents).

1. Name up to `3` parts: step numbers and files.
2. Spawn that many `bc-implementer` agents **in one message**, each with
   `isolation: "worktree"`, the packet plus `parts:`, each told to build
   only the steps its `parts:` names; they run no gate,
   verifier or reviewer and report the files they touched.
3. Bring the parts back **one at a time** (`git -C <agent worktree> diff
   <base> | git apply --3way`); a part that does not apply cleanly is re-done
   serially by one `bc-implementer`. Remove each agent worktree after.
4. The gates and Phase 6f onward then run exactly as today, once, serially.
   The Workflow tool is not used.

### Phase 6.5: the run budget and the question

At every implementer spawn — the first, a verify re-dispatch, an audit
iteration, an integration or security `BLOCK` repair — append one line to the
same ledger **before** spawning, `<n>` being the dispatch ordinal you pass:

```bash
SCRATCH="$SCRATCH" bash .claude/skills/buildidea/gate.sh dispatch <n> initial|verify|audit|integration|security
```

That appends the row to `$SCRATCH/ship-attempts.json`, the one ledger every
implementer row lands in.

That row carries the ordinal in `dispatch`, the same field every implementer
row carries, and `attempt` `null`, because a spawn is not a gate run. The file
is JSON Lines — one object per line, appended, never rewritten — and it is the
count: read it, never memory, before deciding whether another dispatch is
allowed. The cap is **six implementer dispatches** per `/buildidea
implement` run, verify cycles, audit iterations and `BLOCK` repairs counted
together. "Max 2 verify cycles" and "Max 3 iterations" stay as written; the six
sit above them.

When the implementer reports `partial` with a spent gate budget, **or** a seventh dispatch would be needed, **stop and ask the person**: the question, its three options and its routes are `references/implement-questions.md`. Never continue past a spent budget on your own, and never relabel a retry as a new phase to escape the count.

### Reporting each step

When `dark_army_report_step` is callable, report each check as its phase
returns, one call per verdict, so the card's journey shows which way the run
went. Word it only from the list; there is no free text.

| Check | Native verdict | `step` · `verdict` |
|---|---|---|
| Blind verify (6f) | PASS / PASS-WITH-MANUAL / FAIL | `verify` · `pass` / `warn` / `block` |
| Bug scan (6.7) | SHIP / ITERATE | `audit` · `pass` / `block` |
| Integration, security (6.8, 6.9) | CLEAN / WARN / BLOCK | `integration` / `security` · `pass` / `warn` / `block` |

- The 6.6 fast lane reports `audit`, `integration` and `security` as
  `skipped` with `reason: "fast_lane"`; a door review whose floor did not
  match reports `skipped` with `reason: "not_triggered"`.
- At every non-initial `gate.sh dispatch`, copy its `REPORT:` line into one
  `dark_army_report_step` call (`step: "repair"`, its `round` and `cause`).
- In Phase 7, after `loop.py close`, make one `dark_army_report_step` `handoff` call: `verdict: "pass"`
  when the card will close to Done, `"block"` when it is left open, with
  `repairs` and `gate_attempts` copied from its `TALLY` line. Then Phase 7b closes.
- Tool not callable (Grok, an older session): skip every call. A refusal is
  never retried and a report never stops, delays or reorders a phase. In a
  batch, each card's reports precede its `dark_army_next_card`.

### Phase 6f: blind verify

Show the **bc-verifier** banner (`banners/verifier.txt`), then spawn `bc-verifier`
with **only** `plan_path`, `context_path`, the selected references and the
baseline artifacts, including the saved tracked/untracked file bytes and the
delta identity, and `SCRATCH`: its tests row classifies red ids through
`gate.sh classify`, which replays them in a worktree under `$SCRATCH`, never
in this tree. Never pass it the implementer's report. It must read
`.claude/agents/bc-verifier.md`, remain read-only, and verify the plan
blindly. Window open first (`exempt.py on`).

- `FAIL` → close the window (`exempt.py off`),
  then re-dispatch `bc-implementer` with the FAIL list as `gaps`. **Max 2
  verify cycles** (at most two repair rounds), then surface to the user rather
  than looping.
- `PASS` / `PASS-WITH-MANUAL` → Phase 6.6 (the lane), then the 6.7–6.9
  panel. Surface MANUAL items to the user as a checklist; they are not
  done until the user confirms.

**Before surfacing a MANUAL item, drive it first.** Try it with the driver
`docs/agent-checks.md` names for its surface — a stubbed seam, the test-harness
render, a headless browser, the simulator — and attach what you ran as
`evidence.md` (Phase 7b); a passing run is PASS, not a chore. Only `feel`,
`device`, `judgement`, `outside` or `no-driver` (what was tried) survives, as
**numbered steps somebody can follow** and a line beginning `Why not
automated:`. More than two means going back to the seams.

**The `Success criterion` row is reported, never gated.** When the plan tags a
criterion `(success criterion)` — the person's own test of the work, carried
in from the card's `Objective:` block — the verifier adds one row under its
table: `MET` / `NOT MET` / `CANNOT TELL` and a sentence. Surface that row to
the user verbatim. It never changes `VERIFY VERDICT`: a `NOT MET` beside an
all-PASS table is still `PASS`, a sentence for the person to weigh, and only
the person accepts the outcome.

**The `Tests first` line is reported, never gated.** Surface the verifier's
`Tests first:` line verbatim beside the Success criterion row and carry it
into the handoff's **Verified:** line, which the card's work record keeps.

Independent `bc-verifier` is required even when every criterion is an executable
command. The implementer's test execution is not independent verification.

**One execution table per verifier pass, and no report crosses a role.** The
verifier builds its table before it checks the first criterion: owner, exact
argv and cwd, the toolchain and environment identity, the digest of the
tracked, staged and untracked inputs the command reads, exit status and the
full local log path. Where an acceptance criterion and a standing convention
name the **same** command in the same cwd and environment, one verifier-owned
execution satisfies both rows and both cite the same evidence — the full host
suite runs **once** per unchanged verifier pass, never twice to say the same
thing. If the standing Tests gate is that full suite, a criterion whose
pytest argv is a subset of `tests/` (the plan's related-files list included)
cites the full-suite row; do not run the subset first. The implementer still
runs every gate its brief names. The verifier never cites the implementer's
report or claimed results; for the full host suite and the panel tests only,
it first runs `SCRATCH=<scratch> bash .claude/skills/buildidea/gate.sh reuse
pytest-full` (or `swift`), and on `REUSE` the verifier re-proves it itself:
the helper recomputes the tree fingerprint, reads the builder's `gate.sh run`
log and checks the canonical command, an exit 0 and a passing summary, and the
verifier quotes those lines and the summary it read from the log. On any
`RERUN` it runs the suite itself, and it asks once more at the end of its
pass. Any
change to code, tests, dependencies, configuration or the environment
invalidates every applicable row; a fingerprint that cannot be proved forces
a rerun; there is no cross-session pass cache; a nonzero exit or an incomplete
log is never a reusable pass. The orchestrator consumes the latest valid
evidence a reviewer produced rather than launching a third copy to restate it.
Failure output is preserved in full on disk before anything is trimmed for a
prompt.

### Phase 6.6: the lane

After the verifier's `PASS`, run `SCRATCH="$SCRATCH" bash
.claude/skills/buildidea/gate.sh lane` against the refreshed delta identity. It
prints `LANE: fast` when the delta is at or under 150 added-plus-deleted
lines, touches no integration path and matches neither security floor (the
patterns live in `gate.sh`, the one copy); otherwise `LANE: full`.

- **fast** → skip Phase 6.7, 6.8 and 6.9 and go to Phase 7; the handoff says
  `Lane: fast (<n> lines; no door, no packaging)`. A fast lane is not a blind
  one: when the delta does a thing the *floor* paragraphs of 6.8 and 6.9 below
  name — a new file read off disk, a new thread or subprocess, a new action in
  a tuple, a new place a header is trusted — spawn that reviewer anyway and
  say why.
- **full** → Phases 6.7, 6.8 and 6.9 **together**, next heading.

### Phases 6.7–6.9: one parallel panel

After verifier `PASS` / `PASS-WITH-MANUAL` and `LANE: full`, open the
shunt exemption window **once** and spawn every reviewer that applies, in
one parallel panel — they are all read-only on a stable delta:

- always `bc-bug-auditor` (Phase 6.7 below)
- `bc-integration-reviewer` when the integration floor or its judgment
  paragraph matches (Phase 6.8)
- `bc-security-reviewer` when either security floor or its judgment
  paragraph matches (Phase 6.9)

Wait for all. Then apply the `ITERATE` / `BLOCK` / out-of-scope filing
rules already written on those phases. An auditor `ITERATE` or a door
`BLOCK` still returns to the implementer. After the repair, re-run affected
verification, the checker that raised it and every door reviewer whose
`gate.sh lane` floor still matches, all in delta mode: a door verdict is
tied to the delta digest it saw. Do not wait for the auditor to finish
before starting a door review. A blocker's repair adds its guarding test or line: `RULE: <#> => <test id | path:line>`.

**Door verdicts.** A `BLOCK` returns to `bc-implementer` from either door review; rerun affected verification and the blocking review after repair. It does not consume the bug-audit allowance and never permits a success handoff while unresolved; the repair dispatch is counted against Phase 6.5's six. A `BLOCK` the reviewer marked `In scope: no` does not return to the implementer: it is escalated as Phase 6.7's *Out of scope* paragraph states, and the reviewer's `WARN` and `NOTE` rows marked `In scope: no` are filed as Prep cards the same way.

### Phase 6.7: bug scan

Show the **bc-bug-auditor** banner (`banners/bugauditor.txt`), then spawn
`bc-bug-auditor` with `iteration: <n>`. It must read
`.claude/agents/bc-bug-auditor.md`. Window open first (`exempt.py on`).

- `ITERATE` → close the window (`exempt.py off`),
  then re-dispatch `bc-implementer` with the **in-scope findings only** as
  `gaps`. **Max 3
  iterations** (at most three audit/repair rounds). From iteration 2 the
  auditor runs in delta mode.
- `SHIP` → consume the door reviewers' results from the same panel (already
  spawned), or Phase 7 when neither door review ran.

**Out-of-scope rows never drive an iteration.** Before any re-dispatch, and on
`SHIP` alike, file each row the auditor marked `In scope: no` as a **Prep**
card with `dark_army_add_card` — same-theme rows merged into one card — using the
plan-mode shape: `title` the finding as an imperative change, `summary` one
sentence a non-developer could read, `notes` beginning `Follow-up from: <card
title or plan slug> — <abs plan path>, audit iteration <n>, finding #<k>` then
the finding's *Why it breaks* and *Fix* columns (for a reviewer row: the phase,
the reviewer, the finding's first words, then its *Impact* and *Fix*), `tool`
the assistant running this, `stages: ["bc-planner"]`. The card lands in Prep whatever the tool's
reply says. From iteration 2 pass the titles of every card filed and every
follow-up listed so far to the auditor as `filed_followups`.

**Never file what the plan names.** The planning run filed every `## Out of
scope` follow-up; a second copy sits in Prep until Refine finds the work
planned or done. A finding or `FOLLOW-UPS` line the plan's `## Out of scope`
already names is reported by title, not filed.

**A defect the app already had** (a real `PRE-EXISTING` bug, an auditor
`BASELINE:` line, anything a role saw break outside the plan) goes to
`dark_army_report_issue`, never `dark_army_add_card`; a refusal goes under
`Follow-ups not filed`.

**When `dark_army_add_card` is not among this session's callable tools** (Grok
never has it) the rows go under **`Follow-ups not filed`** in the Phase 7
handoff, one line each in the same `Follow-up from:` form, and are appended to
the plan under `## Iteration log` as a dated entry. A follow-up is **never
dropped** and never becomes a fix round.

**An out-of-scope row marked `ESCALATE`** — a FUNC blocker the auditor placed outside the plan, or a `BLOCK` a Phase 6.8 / 6.9 reviewer marked `In scope: no` — stops the run and asks the person; the five-part question and its three answers are `references/implement-questions.md`. Never decide it yourself.

Both conditional review stages below run independently, each reviewer reading
its authoritative `.claude/agents/<role>.md` brief and remaining read-only.
Packaging, hooks, API/auth, persistence, dependencies, panel launch,
destructive actions and installed-runtime behavior require integration review.
Access and secrets require security review.

### Phase 6.8: conditional integration review

Run against this run's baseline delta, including staged and new content:
`gate.sh lane` (Phase 6.6) printed `integration:` — `no`, or the paths in
`$SCRATCH/ship-delta-paths.txt` that match `INTEGRATION_PATHS` in
`.claude/skills/buildidea/gate.sh`, the executable copy of the pattern: `host/setup.py`,
`host/build.sh`, `host/requirements*`, the menu bar's `hooks`, `first_run`,
`preferences`, `notifier` and `panel_process`, the daemon's `api_server`,
`session_store`, `jobs_store` and `signals`, the panel's `Package.swift`,
`Lifecycle.swift` and its API layer (`Models`,
`BoardModels`, `EnrollmentModels`, `TerminalModels`, `ActionModels`,
`DaemonClient`, `BoardClient`, `Fetchers`, `OutcomeClient`).

If it names a path, show the **bc-integration-reviewer** banner (`banners/integration.txt`) and
spawn `bc-integration-reviewer`. Window open first (`exempt.py on`).

**This path grep is a floor, not a ceiling.** It is file-path based and misses
integration-relevant work that touches none of those files — a module that starts
**reading a new file off disk** (invisible until the bundle is built), a new
**thread, timer or subprocess**, a new **shell-out** (`afplay`, `swift`,
`osascript`, `claude agents --json`), or new **parsing of output we do not own**
(the transcript JSONL, `~/.claude.json`), or a **reference a rendered or
packaged copy has to reach** (a new file under the agent pack template, a
resource the frozen bundle must carry). When the diff does any of those, spawn
the reviewer on judgment and say why. Its verdicts follow **Door verdicts** under *Phases 6.7–6.9*. The two door
triggers are independent; security may already have been spawned beside
this one.

### Phase 6.9: conditional security review

Evaluate independently, whether or not integration review ran.
Two floors, both printed by `gate.sh lane` on its `security:` line, and
**either** match spawns the agent. The first is over the paths the change
touched — `$SCRATCH/ship-delta-paths.txt` against `SECURITY_PATHS` in
`.claude/skills/buildidea/gate.sh`, the executable copy:
`ios/BobPhone/(Client|Pairing|Push|RelayTransport|RemoteAuth|HomeTransport|HostAddress|Outbox|LeaseReminder|BobPhoneApp)\.swift`,
`ios/BobPhoneWidget/`,
`dark_army_daemon/(relay|relay_client|devices|lan_hosts|enrollment|paths|channel_server|terminal_stream|command_receipts|api_server)\.py`
and `panel/Sources/BobPanel/(PairingView|RelaySheet)\.swift`. That is the
phone's transport, pairing, push and auth files, **not every phone file**: a
phone screen that draws a card is the verifier's to check, and until 21 Sep
2026 a blanket `ios/BobPhone/` match sent every phone card through a security
review with nothing to find. The second is over the diff's own **content** —
`$SCRATCH/ship-delta.patch` against `SECURITY_CONTENT`,
`LAN_ACTIONS|REMOTE_ACTIONS|_home_open|SealedCodec|note_lan_proof|set_lease_days|_PRIVATE_FILES|X-Bob-Token`
— because a hunk that touches a door is security-relevant wherever it lives.

If either names a match, show the **bc-security-reviewer** banner (`banners/security.txt`) and
spawn `bc-security-reviewer`. Window open first (`exempt.py on`).

**This path grep is a floor, not a ceiling.** Both greps are mechanical and miss
work that is security-relevant without naming any of those strings — a **new
action added to a tuple in a file not on the list**, a **new file read out of
the state directory**, a **new header** or a new place an old one is trusted, or
a **new refusal that fails open**. When the diff does any of those, spawn the
reviewer on judgment and say why. Its verdicts follow **Door verdicts** under *Phases 6.7–6.9*.

**The exemption window is closed before any repair and at the handoff.** A
reviewer `BLOCK`, a verifier `FAIL` or an auditor `ITERATE` runs `python3
.claude/skills/shunt/exempt.py off` before the `bc-implementer` re-dispatch,
so the implementer works under the guard; Phase 7 runs it once more. Read
access inside a read-only role is never restricted — a reviewer refused a
read anyway runs `exempt.py on` itself (`references/common.md`, *The handoff
packet*).

## Gates

Run gates reached by the final delta:

- Always: `cd host && python3 ../tools/suite_lock.py -- .venv/bin/pytest -q -n 8 -p no:cacheprovider` —
  across workers, eight (never one per core); single-process under fleet load is where the two-hour runs went
- Fix loop only, after a red full run: `cd host && python3 ../tools/suite_lock.py -- .venv/bin/pytest -q -n 8 -p no:cacheprovider -m "not slow" --dist load`
  (`pytest-fast`; the wrapper and worker argument follow the full suite's)
- Python: `cd host && .venv/bin/python -m compileall -q -x agent_pack dark_army_daemon dark_army_menubar`
- Swift: `cd panel && python3 ../tools/suite_lock.py -- sh -c 'swift build --build-tests && swift test --skip-build'`
- Packaging/hooks: `cd host && ./build.sh --allow-untagged`
- Phone, only when `gate.sh phone` prints `PHONE: run` (an `ios/` path in the delta), once, at the end: `xcrun simctl bootstatus '<an available iPhone>' -b` first (boot it and leave it booted: `xcodebuild` shuts down a simulator it booted itself, and a cut-short cold boot crashes SpringBoard on the person's screen — `docs/machine-load.md`), then `cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone -destination 'platform=iOS Simulator,name=<the same iPhone>' -skipPackagePluginValidation -derivedDataPath "$SCRATCH/build/phone"`; otherwise CI's phone job

`gate.sh run` runs every gate at low priority through
`.claude/skills/buildidea/low-priority.sh`; `SHIP_PRIORITY=normal` is the
person's switch, never set by an agent. Priority is no part of a command's
identity: a comparison of commands strips the helper.

Development packaging uses `--allow-untagged` for the version gate alone;
panel and extension freshness stay strict. Never use `--dev` or `--install`
for this gate. Release builds keep their strict tagged, clean version gate.

Whole-suite gates queue on the machine-wide suite lock (`tools/suite_lock.py`),
which `gate.sh run` applies to `pytest-full`, `pytest-fast` and `swift`; a lock timeout
(exit 75) is not an attempt.

The implementer runs them through `gate.sh run`, in its brief's order (`bc-implementer.md`, `## Gates`): the targeted tests first, the other gates the delta reaches, the full suite once at the end — after a fix the failing ids and the targeted files again, the full suite at most once more and only after a red final run was fixed, never a third time. Three counted attempts per gate per dispatch (not counted when red only on `PRE-EXISTING` ids; two per gate); a red id outside the delta goes through `gate.sh classify` once and comes back `PRE-EXISTING`, `IN-FLIGHT` or `YOURS`. The full suite runs once per clean run when the verifier's own `gate.sh reuse` re-proves the implementer's green log for an unchanged tree, and twice when it answers `RERUN`. After a red full run the fix loop adds the fast tier (`pytest-fast`) before the one allowed rerun. A Swift build is waited on.

Before any explicitly authorized commit, run GitNexus
`detect_changes({scope: "all"})`, or the CLI fallback
`node .gitnexus/run.cjs detect-changes --scope all --repo .`.
Compare mode may supplement branch regression review; it cannot replace the
all-changes check on this checkout. `partial`, `truncated`, unavailable and
`UNKNOWN` results are unresolved: do not commit on any of them. Resolve the
failure and rerun; report incomplete if a complete result cannot be obtained.
Commit, push, install and release still require explicit authorization,
but for the one commit of a card closed to Done (Phase 7).

In a card worktree run it as `gate.sh gitnexus detect-changes --scope all`
(main's index, this worktree's diff).

## Phase 7: handoff

Close the shunt exemption window first: `python3 .claude/skills/shunt/exempt.py off`.

Same principle as Phase 5: lead with plain language, reference technical detail by
path. Open with a 2–4 sentence plain-language summary of what the user can now see
or do (mirror the plan's `## What this does` register), then report:

- plan path and verifier verdicts; never rewrite the accepted acceptance criteria
- the lane (`Lane: fast|full`, with the line count) and which phases it skipped
- the `PRE-EXISTING:` and `IN-FLIGHT:` ids with the helper's line for each;
  an in-flight id names the other run's file, and it is that run's to fix
- files changed (`git diff --stat`), with the Phase 0 out-of-scope paths excluded
  from the count so the number means something
- gate results, one plain line ("the whole test suite passes") with the raw
  output available on request — the role that owns each execution named, and
  skipped gates with their reasons
- outstanding MANUAL items as a **numbered checklist somebody can follow** —
  what to open, what to press, what they should see ("1. Open the menu bar with
  three sessions running. 2. Expect the strip to still fit inside its budget.")
  — each ending in its one-line `Why not automated:`, and the absolute path of
  the check file that holds them (`manual-check/<YYYY-MM-DD>-<slug>/check.md`,
  Phase 7b)
- any WARN or NOTE the integration or security reviewer left — one plain
  sentence each, and any baseline files left untouched
- follow-ups filed as Prep cards, by title; those that could not be filed
  under **`Follow-ups not filed`**, each line in the `Follow-up from:` form

**A card that closes to Done commits its work, manual check or not.** After
`dark_army_close_card` succeeds (Phase 7b), and after the GitNexus change check
below, commit with a real message — what changed and why. On a `card/` or
`batch/` branch inside a `.worktrees/` folder (Phase 0 step 1), `git add -A`.
Anywhere else, `main` included, stage **by path** only this run's delta —
`$SCRATCH/ship-delta-paths.txt`, never the plan or the check file (both are git-ignored and never committed), and never `-A`:
other sessions edit the same checkout at once. In a batch, one commit per
card, after that card's close. A run left open commits nothing. Never push,
merge or tag; the person merges the branch.

**The plan's Status line is the handoff's, at the main checkout.** Once the card has
closed to Done and its commit is made, set the plan's `- **Status:**` header to
`implemented` in the file at the card's `plan_path`. That is the main checkout's
absolute path, from a card worktree too. Like every edit to the plan (Phase 6),
it is made there: the plan is the one file outside its card folder a run writes. It is allowed because `plans/` is git-ignored crew
output that is never committed, so no branch, merge or review delta carries it.
Never copy the plan into the folder to make the edit, and never stage it. A run
left open leaves the line as it was.

Discoveries go to the plan's report, a knowledge note (`dark_army_knowledge_write`)
or the subject document; follow-ups are Prep cards. Installation and
release remain separate explicit decisions.

Run `loop.py close` (`python3 .claude/skills/buildidea/loop.py close --help`; `--friction`: what slowed the run). It prints `TALLY repairs=<r> gate_attempts=<g>`; the `handoff` report (*Reporting each step*) copies both. File a `FRICTION NEW` title as one Prep card (`Friction from: <card> — <plan>`, else `Follow-ups not filed`); list each `RULE ok` in **Changed:** and the log.

**The very last act is the close-out**, after the completion report below
is printed: `SCRATCH="$SCRATCH" bash .claude/skills/buildidea/close-out.sh --done`.
It frees the baseline worktree and, when Dark Army's board shows this
session's card in Done (Phase 7b's close went through), closes this terminal
— the work is on the card, so the tab has nothing left to read. After a close
say nothing; when it prints a `close-out:` line instead (a refused or missing
close, a run left open), end the turn on that line, verbatim. Never retry a
refusal and never `/clear`.

**End the handoff message with the standard completion report** — the same
shape Dark Army's SessionStart hint asks every agent for, so a finished run reads
the same in every project. This is also the only route by which a Codex-run
pipeline (no hooks, no SessionStart hint) produces the standard report:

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

A freshly initialized Codex board MCP can expose `dark_army_close_card`; it changes
only the bound card, not the terminal. After all gates and reviews pass — with
no outstanding manual work, or with every leftover check written down as a check
file — call it when available and report its actual success or refusal; a
check that is written down is checked as far as this run can take it, and no
longer holds the card back (below). Never claim Done
from a report, silence or session exit. Dark Army
takes no manual checks (`docs/agent-checks.md`): write the check file, close
the card, list the unchecked steps and `Why not automated:` in
`## Work done`, and do not claim a manual flag. When close is absent or refused, name
the missing tool or returned reason on `**Card:**`. Tool lists last for the
session lifetime; a newly installed tool needs a new session, not retries.
Card closure and the private planning-terminal close are separate outcomes.

Born before the rename: `bob_*`.

If this session was started from a Dark Army board card and the tool `dark_army_close_card`
is available, calling it is the **required last act** of a card-bound run whose
gates hold — not an optional extra. The note is the report's substance
distilled: at most two sentences drawn from the `**Asked:**` and `**Verified:**`
lines (the store clamps it at 400 characters, so never paste the report). When
the card stated a success criterion, **the note's second sentence says how the
result meets, or does not meet, that criterion** — the verifier's
`Success criterion` row, in one plain sentence. The
card moves itself to Done carrying your name and that note, lands at the top of
the Done column wearing a **FINISHED · REVIEW** banner until a person presses
Reviewed, and nobody has to drag it across on trust.

**Only when every one of these holds:**

- Phase 6f returned `PASS`, or `PASS-WITH-MANUAL` with every MANUAL item on
  disk as a check file that passes the checker (`references/implement-check-file.md`)
- Phase 6.7 returned `SHIP`, or Phase 6.6 explicitly skipped it on the fast
  lane with no judgment floor requiring that review
- no integration or security reviewer returned `BLOCK`
- no required capability or review remains incomplete

A finding marked `In scope: no` — filed or listed — never blocks the close; an
`ESCALATE` row awaiting the person's answer does, because the run ended on that
question.

**What you ran is evidence; a leftover check is a file.** At every close, what you drove yourself is written as `manual-check/<YYYY-MM-DD>-<slug>/evidence.md`, `manual_check.py --evidence <file>` must print `ok`, and its absolute path goes to `dark_army_close_card` as `evidence`; `Result: failed` never closes a card. Every MANUAL item that survived the drive-it-first rule (*Before surfacing a MANUAL item, drive it first*, Phase 6f) is also written as a check file before any board call, and then the card is closed. Read `references/implement-check-file.md` at every close: the evidence file's shape, the check file's shape and checker, and where its steps go in the report are there.

**The `## Work done` report prints either way.** The gate decides what the
`**Card:**` line *says*, never whether the report appears: on a close it reads
"Moved to Done:" with the note and the check file's path; when the run stopped
short it reads "Left open:" and says why, so what nobody checked is on screen
in the terminal and not only in the transcript.

Either tool may simply not exist — a session that was already open when Dark Army was
upgraded keeps the tool list it was given at startup. Report the missing tool and leave the card alone.

Closing a card is not authorization to push or release. The rule below is
unchanged but for its one exception.

**Commit only a card closed to Done; never push.** Pressing Start on a card
authorises the *work* in that card's plan and, once the card closes to Done,
one commit of that work (Phase 7) — on its card branch, or by path on the
checkout it ran in — nothing else: not a push, a merge, or anything the plan
does not name. Ask separately.

## Phase 8: install and release (only when the user explicitly asks)

Only when the person explicitly asks: `references/implement-release.md`.

## Batch: several cards in one session

Read `references/implement-batch.md` completely, then run each card as it says.
