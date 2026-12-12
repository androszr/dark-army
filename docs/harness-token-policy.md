# Harness token policy — truncate, compact, cache

The three defaults Dark Army's agent loops follow for keeping their context
small, where each one is already in force, where it is written policy only,
and where it is out of Dark Army's hands. Adopted on 25 Sep 2026 from the
AWS Strands Harness announcement. Dark Army does not run on Strands and does
not depend on it; it borrows three numbers and the reasons behind them.

## Source and claims

The source is the Strands team's announcement,
<https://strandsagents.com/blog/introducing-strands-harness/>, published
21 Sep 2026; Strands Harness is Apache-2.0. Every figure below is the
blog's, reported as the blog states it. Dark Army has not reproduced any of
them.

- Across six benchmarks, about 28% lower cost than Claude Code, Codex and
  others, with equal or better accuracy on the same Claude and GPT models.
- About 77% cheaper than Claude Code with Fable 5, with a higher Terminal
  Bench 2.1 score.
- Deepseek Harness was more token-efficient still, but less accurate.
- The runs were benchmarked through Harbor on EC2.

Two related notes are named here without figures, because neither is in this
repository to cite: Cursor's token-efficiency note (24 Sep 2026) and Google's
AX workload model.

## The three defaults

1. **Truncate or offload tool results over about 1,500 tokens.** A bulky
   tool result is written to a file and the conversation carries the path
   and the answer, not the bytes. Every later turn pays again for whatever
   stays in the window, so a result nobody reads twice is the cheapest thing
   to keep out.
2. **Compact at 85% of the context window.** Compaction is itself a model
   turn that needs room to read what it is rewriting; started at 85% it still
   has that room, where at 90% it has a good deal less.
3. **Prompt-cache the reused front of a request, and recover in the loop on
   overflow.** A request whose fixed head (the brief, the instructions, the
   tool list) comes before its changing data can have that head cached and
   not paid for in full twice; a request that overflows the window is
   compacted or handed on inside the loop rather than failing the run.

The two figures are not the same unit as Dark Army's existing dial: the shunt
guard counts **lines** (350 by default, 1200 in this checkout's
`.claude/settings.json`), the Strands default counts **tokens** (about
1,500). Both are stated here side by side; neither is claimed to equal the
other.

## Where each loop stands

*In force* names the mechanism that already does it. *Policy only* is what
the brief asks of the agent, with nothing enforcing it. *Not ours* means the
request is made by Claude Code, Codex or Grok, not by Dark Army: those clients
make the model calls for an agent's turns, and Claude Code does its own prompt
caching.

The compact line is `CTX_CRIT_PCT` in `host/dark_army_daemon/signals.py`
(85%). At that line `host/dark_army_daemon/autocompact.py` types `/compact`
into a session's terminal where Dark Army can type into it — a terminal Dark Army
hosts — makes one
attempt, and otherwise flags the session to you. Codex is excluded. The long
form is `docs/session-state-contract.md`, *Auto-compact*.

| Loop | Truncate | Compact | Cache |
|---|---|---|---|
| `/buildidea` planner (`bc-planner`) | In force for whole-file reads: the shunt guard (`.claude/skills/shunt/SKILL.md`) refuses a read over the threshold and a cheap helper answers instead. Policy only for everything else: write bulky output to the run's scratch folder and cite the path. | In force for the top-level session: `autocompact.py` at `CTX_CRIT_PCT`. A subagent's own window is Claude Code's, not ours. | Not ours. |
| Implementer (`bc-implementer`) | As the planner: shunt guard in force; policy only for test logs, which already go to the scratch folder and are cited by path. | As the planner; policy only: at 85%, `/compact` or hand the card on rather than push through. | Not ours. |
| Verifier (`bc-verifier`) | Exempt from the shunt guard by role, so policy only: read the exact section, keep logs in scratch. | Runs as a subagent: Claude Code's own compaction; policy only at 85%. | Not ours. |
| Bug auditor (`bc-bug-auditor`) | As the verifier. | As the verifier. | Not ours. |
| Integration and security reviewers (`bc-integration-reviewer`, `bc-security-reviewer`) | As the verifier. | As the verifier. | Not ours. |
| Mission Control (`host/dark_army_daemon/mission.py`) | Policy only: its brief (`docs/mission-control-brief.md`) reads `/api/state/pretty` in slices, never whole. | In force: it is a terminal Dark Army hosts, so `autocompact.py` reaches it at `CTX_CRIT_PCT`. | Not ours. |
| Card preparer (`host/dark_army_daemon/card_prepare.py`) | Not needed: one-shot, the card fields only. | Not needed: one request, no loop. | Not ours: a fixed brief then the card's fields, so the head is reusable by construction, but the call is `claude -p`, `codex exec` or `grok` and Dark Army sets no cache directive. |
| Priority scorer (`host/dark_army_daemon/card_priority.py`) | Not needed: one-shot. | Not needed. | Not ours: fixed prompt then card data, no cache directive. |
| Title namer (`host/dark_army_daemon/session_title.py`) | Not needed: about 600 characters of data. | Not needed. | Not ours: fixed head then data, `claude -p` on Haiku, no cache directive. |
| Shunt worker (`host/dark_army_menubar/agent_pack/template/.claude/skills/shunt/bulk_read.py`, `code_write.py`) | It *is* the truncation: it returns the answer alone, and `host/dark_army_daemon/work_record.py` counts the lines it kept out. | Not needed: one-shot. | Not ours: `-p` on the worker model, no cache directive. |

## Compacting at a finished step

The idea, as the person stated it, comes from arXiv 2612.02442, "Freehand: The
Bitter Lesson Comes to Agent Harnesses" (section 5.2, Appendix F): compacting
at a fixed fill added cost with no accuracy gain, and models left alone pruned
right after a sub-task closed. The paper's figures are the paper's; Dark Army
has not reproduced them and quotes none. This section revisits the 85% line
adopted above (*The three defaults*, item 2), and asks Dark Army's own records
first whether the problem exists here.

**The measurement** is `tools/compaction_boundary_audit.py`, read-only, run
from the repository root with the host venv. It reads the `compact_boundary`
records in `~/.claude/projects/*/*.jsonl`, the `autocompact` intents and
`outcome_runs` in `~/.dark-army/board.db` and the `metric_samples` in
`~/.dark-army/history.db` (both opened `mode=ro`). Each compaction is sorted by
source (`client`, `dark-army`, `person`) and by position: *mid-task* when no
turn end separates it from the last assistant record (`mid_turn`) or when the
work carried on with no person in between (`resumed_unprompted`, for example a
background task coming back), *boundary* when a turn had ended and the session
waited. Over the first 30 tool calls after the work resumes (an hour at most)
it reports the re-read ratio (a `Read` of a file the session had read, edited
or written in the hour before) and the error rate (`is_error` tool results).
A task that starts afresh after a boundary compaction is not the same as one
that carries on, so the re-read bar below is deliberately wide.

**The gates are fixed** and were not tuned after the figures were seen:

- G0 sample: at least 30 compactions, at least 10 mid-task and at least 10
  boundary; otherwise `INCONCLUSIVE`.
- G1 prevalence: mid-task is at least 20% of all compactions.
- G2 harm: the mid-task re-read ratio is at least 1.5 times the boundary's and
  at least 10 points above it, or the mid-task error rate is at least 5 points
  above the boundary's.
- G3 reach: at least 5 mid-task compactions were pre-emptable (the session was
  one Dark Army can reach and an earlier turn end in the same fill read 60% or
  more on the statusline's own context sample) and at least half of the
  reachable mid-task compactions were.

`BUILD` only when all four pass; `STOP` when a gate after G0 fails.
Re-running the tool over the recorded window gives the same result, as long as
Claude Code has not since deleted transcripts from it. The figures below are
those of the run on 2026-12-12; the window ends that day, so a session still
open then can move a reported-only median on a later run without moving a
gate or the result.

- **Measured result:** INCONCLUSIVE
- **Measured window:** --since 2026-11-12 --until 2026-12-12

| Figure | Mid-task | Boundary |
|---|---|---|
| Compactions (6 in all: 0 client, 4 dark-army, 2 person) | 3 (0 mid_turn, 3 resumed_unprompted) | 3 |
| Re-read ratio | 25.0% (1 of 4 reads) | 12.5% (1 of 8 reads) |
| Error rate | 0.0% (0 of 71 results) | 4.2% (3 of 71 results) |
| Median tokens per assistant message (reported only) | 1,387 | 1,638 |
| Median `preTokens` (reported only) | 204,149 | 203,515 |
| Median compaction duration, ms (reported only) | 50,350 | 41,331 |
| Median minutes to resume (reported only) | 0.3 | 2.1 |
| Reach | 3 reachable, 0 pre-emptable, 0 with no sample | not applicable |

G0 decided it: six compactions in the window, where the gate needs thirty. The
planner's earlier survey of one project folder found 40, but Claude Code has
since deleted those transcripts, so this Mac's records now hold too few to
say whether compactions land mid-task. Nothing about how Dark Army treats a
session changes: the 85% line stays the only compact line, and no boundary
rung is built. The figures are too few to read as a trend in either direction.
Re-measure once a month of new transcripts has built up
(`tools/compaction_boundary_audit.py` with the default window).

## What Dark Army will not adopt from Strands

- The Strands runtime itself as Dark Army's orchestrator, and its Python and
  npm packages and CLI.
- Container deployment of agent loops.
- Session resume by id; a Dark Army card is the handoff, and a fresh session
  starts from the card with the plan and nothing else.
- The helper-subagent-plus-checklist shape; the `/buildidea` crew is Dark Army's
  own.
- Strands' optional skills; Dark Army has its own skills and agent pack.
- Any paid API dependency.
- A Kubernetes or Google AX migration.

## Owners

- **Cipher** — the policy's wording: this document and the briefs that ask
  agents to follow it.
- **Hex** — the code: the compact line in `signals.py` and every client
  drawing of it, and any future code path, only where a concrete one is
  required.

## Follow-ups

- **Offload bulky tool results to files from inside a run** — a written rule
  and, if a code path is wanted, one scratch-folder convention shared by the
  `/buildidea` references and the shunt skill for results over about 1,500
  tokens, measured against the shunt ledger before and after (Hex).
- **Ship the harness token policy in the agent pack** — a pointer in the
  pack's template and a copy of this policy for enrolled projects, if their
  crews should follow it too (Cipher).
