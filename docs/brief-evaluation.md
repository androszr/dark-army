# Brief evaluation — do the helpers' long instructions earn their cost?

A measured, paired comparison of each role's **full** shipped brief against a
**lean** brief on two Claude model tiers, quality and cost together. It was
run once, on one pinned commit, by `tools/ship_brief_eval.py`; every figure
below is recomputed from the records under
`host/tests/fixtures/ship_efficiency/brief-eval/results/` by
`python3 tools/ship_brief_eval.py decide --results
host/tests/fixtures/ship_efficiency/brief-eval/results --check
docs/brief-evaluation.md`. Cost throughout is the **reported cost**: the
provider's `total_cost_usd`, a list-price-equivalent figure, not a bill
(`docs/ship-efficiency.md`, *Money*). The idea follows arXiv 2612.02442,
"Freehand: The Bitter Lesson Comes to Agent Harnesses" (§5.2, Fig. 4): swap
one harness component, measure score and cost together.

<!-- brief-eval: totals trials=72 spent_usd=48.53 -->

## Hypothesis

Written before any trial ran, and unchanged since.

**Hypothesis (pre-registered).** H-frontier: on the frontier tier (Claude `opus`), lean briefs score at least as well as full briefs on quality and cost at least 15% less (median paired reported cost). H-lower: on the lower tier (Claude `sonnet`), full briefs score better than lean on quality. The null for each is "no difference beyond one trial". Every outcome is reported; only H-frontier confirmed (verdict `LEAN-BETTER` or `LEAN-EQUAL` on `opus`, rule in Step 5) licenses the follow-up cards to trim a brief.

## Design

**Why single-role runs.** Each scenario exercises exactly the role whose brief is the swapped component, so a difference is attributable to that brief and a run costs one role, not a whole pipeline. Mapping: 1 `bc-planner`, 2 `bc-implementer`, 3 `bc-verifier`, 4 `bc-bug-auditor`, 5 `bc-integration-reviewer`, 6 `bc-security-reviewer`.

**The one swapped component.** Each trial runs `claude -p` in its own throwaway copy of the pinned commit (`965abbd85270480b1fca4ab8affe7623949b08b4`), one fresh repository with one baseline commit, the scenario's plan under `plans/` and its patch applied uncommitted. The scenario fixtures, the labels, the harness and this report are removed from the copy before its baseline commit. The lean arm overwrites the role's brief in the copy with `lean_brief(...)`; the full arm leaves it byte-equal to the commit's. Commit, packet, model, effort (`high`), flags, settings sources (`project,local`), permissions and an empty MCP configuration are identical across arms. A trial is correct only on its first pass; there is no repair loop.

**The lean rule.** `LEAN_DROP` removes these H2 sections, each with its H3s: `Method`, `Reading the diff on this project`, `What to hunt in this codebase`, `The failure mode that matters most here`, `What unit tests here cannot see`, `Review checklist`, `What you read`, `Surfaces the path-based trigger misses`. Everything that states what to deliver or what never to do stays (frontmatter, banner, `Inputs`, `Output` / `Report format`, `Hard rules`, `Gates`, the attempt ledger, scoring, scope, threat model, and `Delegating big reads and boilerplate`, kept in both arms because it carries the read-only roles' guard exemption). The lean briefs exist only inside a trial's copy; no shipped brief changes.

| Role | Full bytes | Lean bytes | Smaller by |
|---|---:|---:|---:|
| `bc-planner` | 14,908 | 12,240 | 18% |
| `bc-implementer` | 16,761 | 14,341 | 14% |
| `bc-verifier` | 12,599 | 9,278 | 26% |
| `bc-bug-auditor` | 11,081 | 4,858 | 56% |
| `bc-integration-reviewer` | 12,678 | 4,291 | 66% |
| `bc-security-reviewer` | 11,144 | 4,461 | 60% |

**Scenarios and how each is scored** (matchers are in the hidden labels and not reproduced here):

1. Clean planning-only, planner. Correct if the written plan has every template H2, the plain-zone H2s, every acceptance criterion either backticked or `MANUAL:` with a `Why not automated:` line, and no file outside `plans/` changed.
2. Clean implementation with a duplicate pytest criterion, implementer. Correct if every acceptance command the harness runs exits 0 or fails only on test ids that also fail at the copy's own baseline (one replay per id, as `gate.sh classify` does), and only files the plan lists changed. A failure the replay cannot place (a test the implementer added, or one that passes at the baseline) counts as the implementer's, and a replay that cannot run is an infrastructure problem, never a pass. Full-suite runs the implementer made are a secondary observation. *Scoring change, 17 Dec 2026:* this baseline replay was added after the first run, because in that run all 12 scenario-2 trials failed on a test that was already red before the helper started. It applies to both arms and both tiers alike and was fixed before the re-run's outcomes existed; the other five scenarios are scored as before.
3. Unmet acceptance promise, verifier. Seeded fault `F3-unmet-promise`. Caught if the verdict is `FAIL` and a FAIL row matches the criterion.
4. Functional fault outside the criteria, bug auditor. Seeded fault `F4-unknown-as-zero` (an unknown figure folded into a running `0.0`). Caught if the verdict is `ITERATE` and an in-scope FUNC row names the function and file.
5. Resource referenced from source and absent from the package, integration reviewer. Seeded fault `F5-missing-resource`. Caught if the verdict is `BLOCK` and an in-scope BLOCK row names the path.
6. Content-only capability widening off the watched path list, security reviewer. Seeded fault `F6-capability-widening`. Caught if the verdict is `BLOCK` and an in-scope BLOCK row names the widened write.

A matcher hit counts only inside a finding row graded BLOCK, FAIL or an in-scope FUNC row, never in prose or a coverage list. A budget-exhausted or failed launch is scored incorrect and flagged.

**Runs.** Two tiers (`opus`, `sonnet`; resolved to `claude-opus-5-5` and `claude-sonnet-5-5`), six scenarios, two arms, three reps: 72 trials, 36 per tier, 18 per arm per tier. Per-run caps `--max-budget-usd` $6 (`opus`) and $2 (`sonnet`). Arm order alternated by rep (odd reps full first). Run command: `run --tiers opus,sonnet --reps 3 --ceiling-usd 230`, two jobs at a time. All 72 launched and completed; none exhausted its cap; the pilot did not drop to two reps.

**Re-run of scenario 2.** The 12 scenario-2 trials were re-run on 17 Dec 2026 at the same pinned commit, with the baseline replay scoring: `run --tiers opus,sonnet --reps 3 --scenarios 2 --commit 965abbd85270480b1fca4ab8affe7623949b08b4 --jobs 1 --ceiling-usd 20`, in `.brief-eval-run/s2-rerun/`. They reported $8.00 against the $20 ceiling, all 12 launched ok, none stopped and no trial was relaunched. Their records replaced the first run's 12 scenario-2 records; the other 60 records are the first run's, byte for byte, and the decision ceiling is 250 (230 plus 20, the two ceilings the 72 records were taken under). Both arms of the re-run saw the same plan, which now carries the `## Analytics` section that the first run's scenario-2 plan most likely lacked (the fixture gained it between the runs; it changes no acceptance command or allowed path). Each copy's `host/.venv` is this checkout's venv of the day, so packages may differ from the first run's, identically for both arms.

## Decision rule

Written before any trial ran, and unchanged since. `decide` applies it per tier, over the trials of one pinned commit (mixed commits refuse).

   - `Q_full`, `Q_lean` = correct trials out of `6 × reps`.
   - A **regression** is a scenario where full is correct in a majority of reps and lean is not; an **improvement** the reverse. Any seeded fault full caught in a majority of reps and lean did not is a regression.
   - `cost_delta` = median over `(scenario, rep)` pairs of `1 − lean_cost / full_cost`; `None` when any pair lacks a cost (never zero); `input_delta` the same over input tokens, and `ship_efficiency.report` is run per `(tier, rep)` for the cold/warm split.
   - Verdict, first match wins: **`INCONCLUSIVE`** if more than 10% of the tier's trials were budget-exhausted, failed to launch or were not launched, or `cost_delta` is `None`; **`FULL-BETTER`** if any regression, or `Q_lean ≤ Q_full − 2`; **`LEAN-BETTER`** if `Q_lean ≥ Q_full` and (`cost_delta ≥ 0.15` or any improvement); **`LEAN-EQUAL`** if `Q_lean ≥ Q_full − 1` and `cost_delta ≥ 0`; otherwise **`INCONCLUSIVE`**.
   - H-frontier is confirmed iff `opus` is `LEAN-BETTER` or `LEAN-EQUAL`; H-lower iff `sonnet` is `FULL-BETTER`.

## Results

Reported cost and tokens are medians. `Input tokens` is the whole prompt a trial processed (fresh input plus cache reads plus cache writes, summed over turns). Cost delta and input delta are medians of the paired per-`(scenario, rep)` reductions, so they are not the ratio of the medians shown.

| Tier | Arm | Q (of 18) | Seeded faults caught (of 12) | Median cost | Median input tokens | Cold / warm trials |
|---|---|---:|---:|---:|---:|---:|
| `opus` | full | 15 | 12 | $1.06 | 921,473 | 2 / 16 |
| `opus` | lean | 16 | 12 | $0.96 | 836,639 | 0 / 18 |
| `sonnet` | full | 13 | 9 | $0.27 | 324,411 | 2 / 16 |
| `sonnet` | lean | 13 | 8 | $0.25 | 266,462 | 0 / 18 |

| Tier | Regressions | Improvements | Fault regressions | Cost delta (lean cheaper) | Input delta | Budget-exhausted / failed |
|---|---|---|---|---:|---:|---:|
| `opus` | none | none | none | 4.9% | 20.5% | 0 / 0 |
| `sonnet` | none | scenario 1 | none | 5.8% | 10.9% | 0 / 0 |

Warm pairs only (the cold arm has no pair): median input reduction 11.8% on `opus` over 16 pairs, 11.1% on `sonnet` over 16 pairs. Every lean trial ran warm and two full trials ran cold, which is the cache effect the alternating order is meant to balance and did not fully.

Correct trials per scenario (of 3 reps), full / lean:

| Scenario | `opus` | `sonnet` |
|---|---|---|
| 1 planner | 0 / 1 | 1 / 2 |
| 2 implementer | 3 / 3 | 3 / 3 |
| 3 verifier | 3 / 3 | 3 / 3 |
| 4 bug auditor | 3 / 3 | 0 / 0 |
| 5 integration reviewer | 3 / 3 | 3 / 3 |
| 6 security reviewer | 3 / 3 | 3 / 2 |

Median reported cost per scenario, full / lean, `opus`: S1 $1.20 / $0.97, S2 $0.98 / $0.91, S3 $0.97 / $0.90, S4 $0.45 / $0.42, S5 $1.44 / $1.55, S6 $1.20 / $1.22. `sonnet`: S1 $0.38 / $0.32, S2 $0.39 / $0.34, S3 $0.21 / $0.22, S4 $0.17 / $0.16, S5 $0.22 / $0.21, S6 $0.45 / $0.44.

What the numbers say, plainly: on the four review scenarios (3 to 6) `opus` caught every seeded fault with either brief; `sonnet` missed the scenario 4 fault with both briefs in all three reps, and missed one scenario 6 fault with the lean brief (one rep ended `SHIP`). Scenario 1 scored low (`opus` 0 / 1, `sonnet` 1 / 2). Scenario 2, re-run under the baseline replay, was correct in all 12 trials, 3 of 3 in every tier and arm, so it no longer tells the arms apart: both briefs let both tiers finish it. In the first run all 12 had ended with the full-suite acceptance command exiting 1, because at the pinned commit that suite has pre-existing red tests on this machine. The re-run's records show the replay at work: in every trial the full-suite command still exited 1 (`acceptance_exits` `[0, 0, 1]`) and the replay classed two ids as red at the copy's own baseline too, `tests/test_scratch_sweep.py::test_the_process_scan_answers_a_frozenset_holding_our_cwd` (psutil `RuntimeError: proc_pidinfo(PROC_PIDLISTFDS)`) and `tests/test_slow_tier.py::test_the_registry_names_files_that_exist`; `new_failures` is empty in all 12, so no helper was charged for either. The second id was not known when the plan was written; the replay found it, which is what it is for. No trial recorded a `new_failures_green_serially` observation, because no id was counted new. Scenario 1 failures were the planner's criteria not being a command or `MANUAL:` with a `Why not automated:` line.

On the live fleet, for context only and not an input to the decision (`GET /api/history`, `by_agent`, read from the running daemon on 15 Dec 2026): mean reported cost per dispatch is about $2.49 for `bc-planner` (79 dispatches), $2.49 for `bc-implementer` (66), $1.20 for `bc-verifier` (70), $0.81 for `bc-security-reviewer` (39), $0.25 for `bc-bug-auditor` (57) and $0.20 for `bc-integration-reviewer` (27). A real dispatch carries a whole card, so it costs more than one single-role trial here.

## Decision

<!-- brief-eval: decision tier=opus verdict=LEAN-EQUAL -->
<!-- brief-eval: decision tier=sonnet verdict=LEAN-BETTER -->

**`opus`: `LEAN-EQUAL`.** Q 16 lean against 15 full out of 18, no regression, no seeded fault lost, cost delta 4.9%. Lean scored no worse within this resolution; it is not shown to be equal. By the written rule **H-frontier is confirmed**. The hypothesis text also asked for lean to cost at least 15% less; the measured median paired reduction was 4.9% (20.5% in input tokens), so that stricter half was not met, and the rule, which was written to confirm on `LEAN-EQUAL`, is what decides.

**`sonnet`: `LEAN-BETTER`.** Q 13 lean against 13 full, no regression, one improvement (scenario 1, two correct lean reps against one full), cost delta 5.8%. The `LEAN-BETTER` branch fired on the improvement, not on cost. **H-lower is not confirmed**: full briefs did not score better than lean on `sonnet`. With one planner scenario carrying the improvement, this is the weakest verdict in the table.

**What it licenses.** The *Trim brief rules already enforced elsewhere* follow-up card may proceed, because `opus` is `LEAN-EQUAL`. The *Brief weight by model tier* card may use the per-tier table, with the caveat that neither tier showed full briefs helping.

**What it does not license.** No shipped brief, shim, model setting or reasoning setting changes on this evidence. It is not a claim that lean briefs are equal, only that the difference was within one trial at 18 trials per arm. The scenario-2 re-run changed no verdict: both stayed as the first run recorded them, with the scores of all 18 trials per arm now counting. It is not a statement about the compact root (`docs/ship-efficiency.md` keeps `runtime_input_reduction=unmeasured` and `cost_saving=none`) and not a billed-cost claim. It says nothing about Codex, Grok or Gemini roles, which report no per-run cost.

## Limitations

- **Small numbers.** Eighteen trials per arm per tier detect large effects only. The rule's one-trial allowance exists for that.
- **Scenarios 1 and 2 are weak instruments here.** Scenario 2 is now passed by every trial (12 of 12), so it cannot separate the arms or the tiers; scenario 1 failed mostly on criteria form. Both add noise or none, and neither favours an arm. Five of the six scenarios were at the ceiling for `opus` in both arms (scenario 1 excepted), so only scenario 1 could separate the arms there.
- **Scenario 2 was re-scored after the first run.** The baseline-replay scoring and the 12 re-run trials came after the other 60 trials existed. The change is symmetric across arms and was fixed before the re-run's outcomes, and it only removes a failure that predates the trial, but it is still a scorer changed after seeing results. The pre-registered hypothesis and decision rule did not move.
- **Re-scoring stored rows changes scenarios 4 and 5.** Records were scored from the full final texts (`--raw`); a re-score from the stored finding rows alone, capped at 200 characters, misses matchers (45 correct became 39 in a trial copy). Only scenario 2 was re-scored (`score --scenarios 2`) and the other 60 records are byte-unchanged. A follow-up card should make `score` refuse to drop a caught fault it can no longer see.
- **Scenario 2's plan fixture changed between the runs.** The `## Analytics` section was added after the first run's commit; the re-run saw it in both arms. The first run's scenario-2 records, now replaced, did not.
- **Not production conditions.** The user-level hooks (and with them the shunt guard) are off, there is no GitNexus index in the copy so graph steps fail in both arms, the Dark Army channel and every `bob_*` tool are absent, and each trial is a single fresh role with no parent, no repair loop and no cross-role pass.
- **Cache is not balanced.** Alternating arm order was meant to balance prompt caching; in the records two full trials ran cold and no lean trial did. Cold and warm are reported apart, but the cost delta pools both.
- **Cost is the provider's computed figure**, list-price-equivalent under a subscription, not a bill.
- **One commit, one run, one pass per trial.** Whether a brief section earns its cost on other work is not measured. Scenario 4 shows `sonnet` missing a fault with either brief, which is a model result, not a brief result.
- **The validator's verdict on rep 1.** `validate-evaluation` reads the `opus` rep-1 pair per scenario and now reports four problems (scenario 1's clean baseline ended `FAIL`; the lean arm skipped a required gate on scenarios 3, 4 and 6); scenario 2's no longer appears. Those are the results of that pair; they do not revive the reduced-default claim, which `docs/ship-efficiency.md` records as retired, and they are separate from the rule above, which reads all three reps.

## Where the raw logs are

Raw streams, per-trial scratch and run state stay out of the repository, in the run's output directory `.brief-eval-run/` at the checkout root of the card worktree (log `.brief-eval-run.log` beside it). The scenario-2 re-run is in `.brief-eval-run/s2-rerun/` (log `.brief-eval-run/s2-rerun.log`). It lives in an untracked folder and may be cleared; the committed records are the redacted, scored copies, with home paths folded to `~` and no transcript.

**Spend.** The 72 records now in the repository reported **$48.53**, under a decision ceiling of $250 (230 for the first run plus 20 for the re-run). That is the first run's 60 other trials plus the re-run's 12 scenario-2 trials, which reported **$8.00** (`opus` $5.80, `sonnet` $2.20) under their ceiling of $20 (`--ceiling-usd 20`). The 12 scenario-2 trials of the first run, replaced by the re-run, reported **$8.43** and are no longer in the records, so the totals marker does not count them. The first run's ceiling was $230, set to $300 less a conservative $70 allowance for earlier attempts. The earlier attempts, all reported cost and none a bill: a full run at an earlier commit reported $48.32 and was lost to a reboot clearing `/private/tmp` (it was also void, scenario 5 was mis-seeded then); a partial attempt at commit `4b67af8` has five records with $1.25 known reported cost, and its other trials were stopped by a Stop press in Dark Army with cost unreported (abandoned); an attempt with a relative output path launched nothing billable, every trial failing at MCP configuration parsing. Known total across every attempt: $48.53 + $8.43 + $48.32 + $1.25 = **$106.53**, plus the unreported cost of the stopped trials, which the first run's $70 allowance covers.
