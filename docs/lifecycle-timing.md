# Lifecycle timing

Queue wait, execution, human review and rework are reported separately as
**card-time**, not labour. Confirmed `[utc_start,utc_end)` spans are the only
elapsed source. Sleep, restart, clock jumps and missing observations are
gaps, never filled in. Rework overlaps the other three categories: do not
add the four rows.

**One quiet interval is one row.** A confirmed span ends at `previous_utc +
monotonic_delta` and the next starts at a fresh wall-clock read, so the two
never agree to the microsecond; `_confirm_spans` extends the newest
complete span of the same key whose end lies within `SPAN_JOIN_TOLERANCE`
(2s, the same bound past which a sample is already a `utc_disagreement`
gap) rather than matching on equality. The equality join wrote one row per
checkpoint on a real Mac — 960k rows, a 27s report read under the store
lock, a phone's card write queued behind it — and `_coalesce_spans_once`
folds such a file on its next open (`lifecycle_meta` `spans_coalesced`),
gap rows untouched, then VACUUMs.

**An idle card's clock gap is not kept.** Sleep stops the monotonic clock,
so each wake is a gap on every card; with no episode open and no fact that
opens one, `_mark_gap(idle=True)` writes no row, since no reader counts it.
`_drop_idle_gaps_once` deleted the older rows (`idle_gaps_dropped`).

**A span's end is in no index** but the execution total's
(`lifecycle_span_execution`), since it moves on every pass for every open
card. `_confirm_spans` finds the newest span of its key by start, through
`lifecycle_span_card`; `lifecycle_span_join` held the end, and is dropped on
every open because an older build makes it again.

**Repeated gaps are one row with a count.** Retention never takes a gap row,
so each open folds an episode's gaps of one reason into the earliest, with
the others counted in `folded` (`_fold_gaps`). No figure moves: the earliest
gap alone decides whether a sample is partial, and `gap_count` adds `folded`
(an older build shows the smaller count). A file holding over
10,000 empty pages is then shrunk (`_give_back_pages`), on a connection of its
own since a VACUUM is refused beside an open statement; once on a real Mac: 804k rows to 355k, 190 MB to 84 MB, 7.5 seconds.

## What is measured

- **Queue wait.** From `queue_state='queued'` until the dispatching update
  that runs only after `spawned=True` (clears the queue, stamps
  `dispatched_at`). Reorder does not restart it. Unqueue, reset, hard
  refusal and deletion cancel it. A direct successful start is a measured
  **zero**, only when that dispatch boundary was observed. Binding after
  launcher success is unclassified launch time, not queue or execution.
- **Execution.** One episode per implementation attempt, opened when
  dispatching is committed. Active seconds accrue only while the bound
  session is `link_state == 'live'` **and** working, minus
  question/permission. Dispatching, roster stubs, idle terminals and
  refinement do not count. `mark_ended` / submission close; reset /
  replacement / deletion cancel. `mark_live` reopens the same identity.
- **Human review.** Submitted-result waiting from the outcome ledger's
  submission until acceptance, revision request or reopen, plus due
  manual-check episodes as a named cause. Store both and their union.
  Acknowledging Reviewed is not acceptance.
- **Rework.** Overlay from the first qualifying reopen/revision until the
  next submission. Scope-change acceptance removal is not rework.

## Cohort and quantiles

Period is finite `[from,to)` UTC, at most 366 days; default last 30 days
frozen at first request. Episodes with a **known start in the period** are
denominator `N`. Completed, correctly closed episodes with both observed
boundaries and uninterrupted eligible coverage are `n`. Cancellations are
never completed samples. Direct-start queue zero is eligible. No `N` means
coverage unavailable; no `n` means every quantile unavailable.

Quantiles use sorted complete durations and **nearest rank**, index
`max(0, ceil(p*n)-1)` for p50 and p90. Histogram buckets `[0,60)`,
`[60,300)`, `[300,1800)`, `[1800,7200)`, `[7200,∞)` seconds; counts sum to
`n`. Only episodes closed by `as_of = min(to, report snapshot time)` count
as completed: later `mark_live` cannot rewrite an earlier report. Carry-in
(start before `from`) is reported separately and never enters the main
distribution.

## Seeded 120-second fixture

Fake clocks, observe every ≤10 seconds: queue 0–10, launcher/bind at 10,
execution 10–30, question pause 30–40, execution 40–50, review 50–80,
revision at 80, queue 80–90, execution 90–110, review 110–120, acceptance
120.

Expected: queue episodes 10/10; first execution 30 and second 20;
human-review 30/10; one rework overlay 30. The four-category sum exceeds a
partition because rework overlaps. For values 0/10/20/30, nearest-rank
p50=10, p90=30; bucket totals=4.

## Retention and collector health

Detailed evidence is kept **366 UTC days**. Compact card metadata and
retention counts survive. Open episode identity and the initial boundary
are kept; old spans on an open episode are trimmed with an explicit
retention gap. Prune in batches of 1,000 during connect, never during a
report read. Schema 21 is additive; old cards seed as left-censored with
`tracking_since` now and no historical duration backfill. A downgrade /
re-upgrade is a new continuity gap.

`lifecycle_supported` is false-by-absence. Collector failure is a separate
flag (`measurements_available`) and must not set `_outcomes_unavailable` or
stop reconcile. Observational writes use a SAVEPOINT so a board action
still commits.

## Reads

`GET /api/lifecycle` and sealed kind `lifecycle` (home allowlist **and**
`_sealed_run`; no lease, not on the action tuples). One paged collection
per response (`cards` for a project, `episodes` for a card). `all=1`, with
neither `root` nor `card` (any other value or pairing is refused), is every
project in one report; the board says `lifecycle_all_supported`. A project
report is built episode by episode (`_project_report` in
`board_lifecycle_store.py`) and matches `metrics.build_report` over the same
rows (`test_a_report_fed_in_parts_is_the_same_report`), so a large project
answers in about a second. No duration
arrays on SSE. The board snapshot carries per-card `run_figures` — the
execution total at **minute** granularity beside the outcome ledger's cost
(`docs/context-board.md`, *Cost and time on the card*); duration arrays
still never ride SSE.

**History's insights are a third reader over the same ledger**
(`lifecycle_insight_facts`, composed by `insights.py`; `docs/sealed-reads-contract.md`).
A card is **finished** at its first `completed` attempt's `ended_at` (`done_at`
is cleared, so it is the only finished-at there is); the read takes only
`coverage='complete'` spans of the four categories in SQL — the `gap` rows are
never read — and `insights.partition` counts each instant once in the priority
execution > queue > rework > review > manual check, because rework overlays
the other categories. On the seeded 120-second fixture that is execution 50 s,
queue 20 s, rework 0 s, review 40 s (110 s, never the raw 140 s). Medians are
nearest rank; a day with fewer than three finished cards draws no line.
The daily project pace (`project_pace.py`, `docs/delivery-lead.md`) reads the
same read for the last 17 days.

**The card timeline is a second read over the same ledger, and it adds one
boundary.** `attach_plan` writes a `plan_attached` boundary (provenance
`attach`) inside its own lock and `_lifecycle_try`'s SAVEPOINT, so a ledger
failure never refuses the attach. It carries no `episode_id`: the report's
replays (`replay_close_time`, `replay_disposition`) skip it and
`lifecycle_prune` never selects it — a moment on the card's timeline, not
episode bookkeeping, and cards planned before it exist read "not observed".
`card_timeline_facts(card_id)` is a read under one lock — the ledger row,
the card's boundaries `ORDER BY ts, id`, its outcome events and run session
ids, no evidence text — composed by `card_timeline.compose` into the
`timeline` the two on-open card reads carry (the *card timeline* plan).
Nothing here rides SSE, and the phone's background sweep never asks for it.

**The Flow view adds five moments** (`docs/fleet-map-contract.md`, *Flow*), each
a `lifecycle_boundaries` row with no `episode_id`, so, like `plan_attached`, the
replays skip it and the prune never takes it: `flow_checking` and
`flow_repairing` (the reconcile, from a run's timed helper starts),
`flow_merge_review` (the reconcile, while a card's Review & merge runs; a later
round of the same press carries that press's start as its reason),
`flow_merge_stopped` (with the state as its reason) and `flow_merged` (both from
`record_merge`, on a change of state only). Each is written once, by its
`request_key`, and a failed write never refuses the act it notes. `flow_history`
reads them in one lock. They exist from the day the card first ran under this
build; earlier runs have none.

**A build run's own path rides the same read, declared and not observed.**
`card_run_steps` rows (`board_run_steps_store.py`, written by
`dark_army_report_step`) are read in the same `card_timeline_facts` lock and
become `run_*` steps and a `run_path` (`marks` plus one summary line, composed
once in `card_run_steps.run_path`) on the `timeline`. The daemon stamps only
when each report arrived and which session sent it; the verdict is the run's
statement, so nothing is interpolated and a run that reports nothing draws
nothing. The `run_*` kinds map to no journey stage, so stage times do not move;
the board frame carries one integer per card (`run_step_count`) so an open rail
reads the timeline again when a report arrives.

## Validation

Host lifecycle tests 70 passed; related outcome/queue/agent-report 201
passed; full host suite 7156 passed in file-disjoint batches. Panel 953
tests and release build. Phone `xcodebuild` on iPhone 17 Pro with
`LifecycleReportTests` executed (`-skipPackagePluginValidation` for
SwiftTerm). Integration review: new modules live in the already-frozen
`dark_army_daemon` package; write authority unchanged (`lifecycle` is
a read). Security review: sealed `lifecycle` on both doors, no lease, not
on `LAN_ACTIONS`/`REMOTE_ACTIONS`, no key/digest/claim/token on the wire.
Both reviews CLEAN, no unresolved BLOCK. Installed-bundle freeze was not
built this run.
