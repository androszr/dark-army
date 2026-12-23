# ship — the common contract

The one authoritative statement of what every `/buildidea` run does regardless of
mode or assistant. Both local adapters — `.claude/skills/buildidea/SKILL.md` for
Claude and `.agents/skills/buildidea/SKILL.md` for Codex and Grok — load this file
**completely** before their mode's reference (`references/plan.md` or
`references/implement.md`), and nothing in an adapter repeats a rule stated
here; the adapter carries only what differs by assistant (tool names, the
spawn shape, its banner directory, its execution notes). A change of mode inside one session —
"build it now" after the plan was written — loads the other mode's reference
before its first phase. Generated copies of these files in other projects are
output of the agent pack, not a second source.

## Spawning an agent

Each assistant spawns a sub-agent its own way. The role text is always
`.claude/agents/<role>.md`, the spawn hands over the handoff packet stated
under **The handoff packet** below, and the canonical role name is the one on
the wire:

Each adapter's *What is …'s here* states its assistant's spawn call — Claude's `Agent`, Codex's project custom agent (`.codex/agents/<role>.toml`), Grok's `spawn_subagent` against `.grok/agents/<role>.md`.

If the assistant cannot spawn a sub-agent at all, that role is **missing**:
see **Required capabilities**. Never run a specialist inline in this
session's context — the blind verifier in particular exists to have never
seen the implementer's account, and a session that did both has.

## Progress and role identity

Announce interview, planning, preflight, attachment, implementation,
verification, repair, bug audit, conditional integration review, security
review and handoff with their results. Use the canonical role in Codex `agent_type`
and name the card title or plan slug. State skipped stages and their reasons.
Helpers report at a gate result and at completion, plus blockers; the coordinator relays
these in one line (`pytest-full 11 failed`) and gives a brief update at least
once a minute during long waits; "still working?" from the person means that
relay was missed. A skipped stage is never announced as completed. If a
custom agent is missing, state the missing role and stop that stage rather
than claim that specialist ran.
Wait up to 60 seconds between updates, subject to the harness limit;
never send a status ping to a working helper. Banners are presentation, not evidence.
In Codex a one-line announcement replaces the ASCII banner; where a banner
is used, read it once and reuse it while unchanged.

Head every question of a pop-up `Routine` only when all are cheap to change
later, spend no money, delete and publish nothing and touch no security; when in
doubt, leave it off.

An async question is pending until answered; continue independent work meanwhile.
Never turn a workflow default into a new approval request when the person
already authorized the action. A missing capability is reported once.

## Required capabilities

Before dependent work, inspect the actual callable agent roster in this session.
Files on disk and nickname labels are not evidence that a role is callable.
Plan mode requires `bc-planner`. Implement mode requires `bc-implementer`,
`bc-verifier` and `bc-bug-auditor`, plus `bc-integration-reviewer` and
`bc-security-reviewer` whenever the accepted plan reaches their review boundaries.
Report each required role as available or missing before implementation starts.
Re-evaluate conditional roles against the final delta using the review stages
in `references/implement.md`. A genuinely unnecessary stage is skipped with its reason.

If a required role is missing, name the role and affected stage, preserve the
plan and card, start no dependent implementation and report incomplete. If a
new conditional need emerges during work, stop before dependent work or a success
handoff. Never substitute `default`, run a specialist inline, or retry a missing
role repeatedly. A new shim requires a fresh session to prove native discovery.
Keep question-tool selection tied to session availability and settled assumptions.

The plan template's `- **Area:**` header names one of the eight area slugs;
it suggests an area without changing a person's existing card selection.

## What every agent reads, and how much

`CLAUDE.md` and `AGENTS.md` are the compact root contract and are read
**completely** by every role, every run. Beyond them a role reads its own brief
whole and the subject documents `docs/agent-context.json` selects — the union
of what the plan's `Surfaces:` header selects, what every changed or planned
path selects and the map's cross-cutting additions. **Uncertainty never selects
less**: an unmapped path, an unknown surface, an empty scope, conflicting
instructions or a boundary discovered mid-work selects the fallback, every
subject document. The planner starts from the idea and its surfaces and
widens on discovery; each reviewer derives the union from the plan and the
delta by itself, never from the implementer's selection. An unavailable
graph result (`UNKNOWN`, stale index, a Python name `impact` cannot
resolve) does **not** widen a verifier, auditor or door reviewer that
already holds `$SCRATCH/ship-delta-paths.txt` — those paths plus the
plan's surfaces are the union. A selected document is read whole; the map
chooses documents, never paragraphs.

The orchestrator does **not** pre-read the subject documents. It puts the
selected paths in the packet; the helper reads them.

Keep every full-file read bounded, record the
path, digest and ranges completed, and reread only the ranges that are missing
or the bytes that changed. A truncated tool output is an incomplete read, never
permission to assume the rest.

Pass the same rule to every helper you spawn, in the packet.

## Phase 0: preconditions

An adapter may show steps 1, 3, 4 and 5 and the banner already answered at
load; a filled value counts as run, an unfilled one is run as written. A step 4
showing the test environment counts; confirm a missing one after step 2, where a
card folder's snapshot links it. Step 2 may share a turn with the first reads:
it writes only scratch and that one git-ignored link.

0. Announce the mode. Codex uses one line; other assistants may show `intro.txt`.
1. `git rev-parse --abbrev-ref HEAD`. If `main`: **this user works directly on
   `main`.** Note it in one sentence and continue — do not block, and do not
   create a branch for them. Ask only if the change is unusually risky.
   If `HEAD` is a `card/` or `batch/` branch and `git rev-parse
   --show-toplevel` sits inside a `.worktrees/` folder, Dark Army made this
   worktree for the card: this run owns that branch and commits there once, at
   Phase 7 — never to `main`, never a push. An earlier run's commits or edits
   may already be there; the baseline holds them.
2. **Snapshot the tree as a baseline patch, not as a path list.** This tree is
   habitually dirty — 79 entries at the time of writing, including `daemon.py`,
   `app.py` and `Models.swift`, which are the centre of gravity of almost any
   change. Do not ask whether to proceed. Run, before anything is written:

   ```bash
   SCRATCH="$SCRATCH" bash .claude/skills/buildidea/gate.sh snapshot
   ```

   That writes `pre-ship.patch`, `pre-ship-staged.patch`, `pre-ship-status.txt`
   and `pre-ship-head.txt`. The patches are **text-only**: `*.vsix`, images
   and zip files are excluded, because `git apply` cannot replay a binary
   hunk (no full index line) and one dirty packaged binary would mark
   the whole baseline unbuildable.

   In a `.worktrees/` card folder with no `host/.venv`, the snapshot also links
   the main checkout's test environment and says so in one line. Git ignores the
   link and nothing existing is replaced; it refuses in one line when that
   environment holds an editable install of the main checkout, or the folder's
   ignore rules would not hide the link. Step 4 is therefore asked after it.

   A **path** list cannot express "this file, but only those hunks", so a plan
   that touches an already-dirty file — the normal case — would put the
   implementer in contradiction with its own dispatch. The baseline patch can:
   downstream agents diff the tree against it and attribute only the new hunks.
   Pass these paths and the captured file bytes to every downstream agent, and tell them the rule: *files
   dirty at baseline and **not** in the plan's `## Files to change` are entirely
   out of scope; files dirty at baseline **and** in the plan are in scope only
   for hunks absent from the baseline patch.*
   Also capture the tracked and untracked file bytes required by **Review delta**.
3. Confirm `CLAUDE.md` exists — it is the agents' ground truth. If not, stop.
4. Run `bash .claude/skills/buildidea/gate.sh venv` (`SCRATCH` set): the gates'
   venv, borrowed from main in a card worktree. Exit 2: none; offer
   CONTRIBUTING.md's setup line.
5. Note whether `swift` is on PATH. Without a toolchain the panel gate is
   *skipped*, not passed, and any panel-facing criterion becomes MANUAL.
6. If a task modifies a symbol, obey the GitNexus impact requirement in
   `CLAUDE.md` before editing it. **One** upstream `impact` per named symbol, `repo` bound; `query`
   locates a symbol but does not replace impact. On `UNKNOWN`, inspect text
   callers and dynamic entry points; proceed only when that evidence bounds
   the change, otherwise report the unresolved dependency. Warn before any
   HIGH or CRITICAL change. Packet the evidence and source revision to the
   implementer; repeat only when the target or its dependencies changed. In a
   card worktree use `gate.sh gitnexus <command>`.

**Point every reviewer at the delta identity, never a branch range.** On
`main` there is no `main...HEAD`; on a card branch nothing is committed until
Phase 7. Omitting this makes them silently review nothing.

## The handoff packet

Every stage is spawned with a **small, neutral packet** — paths, never
narrative — and a fresh context. The required fields:

- `role` — the canonical role, and `task` — `"<stage>: <card title or plan slug>"`
- `plan_path` and the plan's digest (`shasum -a 256`), so a plan edited
  mid-run is noticed rather than assumed
- `baseline_patch`, `baseline_staged`, `baseline_status`, `baseline_files`,
  `baseline_head` — the Phase 0 snapshot, and the rule about it
- the **current delta identity**: `$SCRATCH/ship-delta-paths.txt` and
  `$SCRATCH/ship-delta.patch` from **Review delta**, refreshed after every
  repair, plus their digest
- `context_path` (`CLAUDE.md`) and the reference **paths** the map selected
  (not their contents — the helper reads them), with the widening rule
  stated above
- unresolved scope questions, in one line each, or `none`
- the role's own inputs: `ledger` and `dispatch` for the implementer,
  `iteration` and, from iteration 2, `filed_followups` for the auditor,
  `gaps` — in-scope findings only — on a re-dispatch

**The blind verifier's packet omits the implementer's report, every claimed
pass result and every interpreted summary, entirely.** It receives the plan,
the context, the baseline artifacts and the delta identity, and it reads the
files and runs the criteria itself. Never fork this conversation into the
verifier: on a harness that can start a fresh context, do; on one that cannot
isolate history, say so in the run's report and use the supported fresh-role
mechanism before claiming blindness. Read access inside a read-only role is
never restricted — every reviewer may open any file and widen its own scope.

**Big reads go to the shunt helper; reviewers are exempt.** The shunt skill
(`.claude/skills/shunt/SKILL.md`) sends a whole-file read or a boilerplate
write to a cheap helper, and a guard refuses a whole-file read over the
project's threshold on every assistant. The planner and the implementer
delegate a survey, a *where is X handled* question or a generated file,
never an edit, a debugging read or anything security-relevant; every packet
names the skill. The orchestrator opens a per-session exemption window
(`python3 .claude/skills/shunt/exempt.py on`) before spawning a reviewer
and closes it (`exempt.py off`) before any implementer re-dispatch; a
reviewer refused a read anyway runs `exempt.py on` itself — a reviewer
reads by itself, never through a summary.

**Repairs reuse the implementer** where the harness supports it, passing the
concrete unresolved findings and the changed delta only — never the
reviewers' prose in full and never the whole earlier conversation. The
auditor's iteration ≥2 delta mode still includes plausible regressions. A new
boundary discovered during a repair widens the reference set and invalidates
every review that ran before it; the repair counters and the separate
integration/security `BLOCK` handling in `references/implement.md` are
unchanged by any of this.

## Review delta

Capture tracked working-tree bytes, index changes and untracked file bytes before
implementation, alongside status and the baseline patches. Pass these baseline
artifacts to every reviewer. Compare the final tree with that captured baseline,
including newly staged changes and newly created files/content. Existing dirty
hunks are the user's work; they are not this run's delta. If attribution cannot
be separated confidently, state the uncertainty and review conservatively.

Prepare `$SCRATCH/ship-delta-paths.txt` (one changed path per line) and
`$SCRATCH/ship-delta.patch` (zero-context added/deleted content) from that byte
comparison, including whole content for new files and deleted content for removed
files. Refresh both after every repair. Check `git diff`, `git diff --cached`
and `git ls-files --others --exclude-standard` against the saved baseline to
account for each path; these commands alone do not subtract existing dirty work.
Neither `main...HEAD` alone nor an unstaged-only diff covers this run.
The integration and security stages consume these same artifacts independently.

Independent read-heavy review agents may run in parallel only when their
inputs are stable. Do not let multiple agents edit the same working tree
concurrently.

## When a step fails

Each row points at the reference section that states the rule in full; that section wins.

| What you see | What to do |
|---|---|
| Phase 0: `CLAUDE.md` is absent | Stop. It is the agents' ground truth. |
| Phase 0: `host/.venv/bin/pytest` is absent | Say so and offer the setup line from CONTRIBUTING.md. The gates cannot run until it exists. |
| Phase 0: no `swift` on PATH | The panel gate is *skipped*, not passed, and panel criteria become MANUAL. |
| Phase 0 step 6: `impact` returns `UNKNOWN` | Inspect text callers and dynamic entry points, and proceed only when they bound the change. |
| A banner file cannot be read | Show no banner. |
| Preflight BLOCK (plan.md, Phase 4) | Iterate the plan. If the same check BLOCKs after two rounds, show the raw matched lines and offer the explicit override. |
| Attach refuses, or replies with something unknown (plan.md, Phase 5) | Report it and leave the existing card alone. Never create a duplicate. |
| `close-out.sh` prints a `close-out:` line (plan.md, Phase 5b) | End the turn on that line, verbatim. Never `/clear`, and never repeat a refused close. |
| A gate is red on an id outside the delta (implement.md, Gates) | Run `gate.sh classify` once: the answer is `PRE-EXISTING`, `IN-FLIGHT` or `YOURS`. |
| The suite lock times out (exit 75) | Not an attempt; nor is exit 76 (a stuck run the line ended). Run it through `gate.sh run` once more; `STUCK TWICE` is `partial`. |
| The verifier says `FAIL` (implement.md, Phase 6f) | Re-dispatch the implementer with the FAIL list as gaps. After two verify cycles, surface it to the person. |
| The full run is red after the reviews (Phase 6.10) | `gate.sh classify`; a `YOURS` id is a verify `FAIL`. |
| A door review returns `BLOCK` | Send it back to the implementer, then rerun the affected verification and the blocking review. |
| `detect_changes` is partial, truncated, unavailable or `UNKNOWN` | Do not commit. Resolve it, or report the run incomplete. |
