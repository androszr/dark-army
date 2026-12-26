# Standing loops — a goal that keeps one number in line

The long-form contract behind *a goal that never finishes*
(`docs/context-board.md`, *Goals and autopilot*; `docs/context-panel.md`, *The
Autopilot page*). Plan: `plans/2026-12-17-standing-loops.md`. Code:
`host/dark_army_daemon/loops.py` (pure), `daemon_loops.py` (`LoopsMixin`),
`goals.py`, `autopilot_view.py`, `board.py` (`renew_loop`).

A **loop** is a goal card (kind `goal`) whose charter has a `Keeps:` line in
place of `Done when` and `Deadline`: one purpose and one number from a fixed
catalogue, kept under a bound. It runs **a week at a time**. The person's own
press of **Keep going for a week** renews it, and a loop nobody renews pauses
by itself. While its number is over the bound it may file small cards, never
more than its open-card cap, until the number is back in line.

## The charter

`/goal` writes a loop's charter through its own path (`.claude/skills/goal/
SKILL.md`, *A loop instead of a goal*). The answer block is read by
`goals.parse_charter`, whose `CHARTER_KEYS` gain `keeps`, `renews` and
`open cards`:

```
- **Goal:** Keep the analytics list honest.
- **Keeps:** silent_events at most 3
- **Renews:** 2026-12-23
- **Open cards:** 2
- **Budget:** half
```

`goals.check_charter` delegates to `loops.check_loop` whenever `Keeps:` is
present, so every existing caller (add-card, `_goal_allows`, `goal_line`, the
Autopilot page) judges a loop by the loop's own required lines: `Goal`,
`Keeps` (a catalogue number and a whole-number bound, `at most`, `<=` or `≤`),
`Renews` (a date), `Budget`. `Open cards` is 1 to 5 and defaults to 2.

An older build knows none of the three keys and refuses the charter
(`CHARTER_UNFIT`), so **a downgrade starts nothing**.

## The catalogue

`loops.NUMBERS` holds the numbers a loop may keep. **Adding one is a code
change**, not a charter word. There is one today:

| Number | Words | Where Dark Army reads it |
|---|---|---|
| `silent_events` | analytics events listed as live that sent nothing in 30 days | the daily analytics review's gather |

Two numbers the interview named are **not** here, because Dark Army reads
neither: the docs chore's failures (its report is prose and a scout answer
block with no count) and test-suite time (nothing records a duration; the merge
check's `merge_check_ran` event is `planned`). Each is a follow-up that must
first make Dark Army measure the number. Adding a number means adding it to
`NUMBERS` and giving it a reader that writes its reading through
`_record_loop_readings`.

## The readings ledger

`~/.dark-army/loop-readings.json` (`paths.LOOP_READINGS_PATH`, 0600, in
`_PRIVATE_FILES`: it names project roots):

```
{"version": 1, "readings": {"<number>|<project root>": [{"day", "value", "at"}]}}
```

- **At most one reading per number, project and local day**: the first of the
  day is kept, a second is ignored. The newest 60 are kept.
- Written by `LoopsMixin._record_loop_readings`, called from
  `_analytics_review_pass` right after the gather and before the line is typed,
  on the review's own one-worker pool. **No new query runs**: the count is
  `len(analytics_review.silent_events(data))`, the same list the digest's
  *Listed as live but silent* line prints. A raise there is one log line and
  never blocks the review.
- The in-memory ledger (`self._loop_readings`) is **replaced, never mutated**;
  readers on the reconcile and snapshot executors take one reference per pass.
- Unknown keys survive a round trip; a corrupt or absent file reads as empty.
- **Fail closed.** A loop never gets a reading Dark Army did not take. The
  review needs Lead Agents open and idle after nine, consent and read
  credentials; a Mac that never has those gives a silent-events loop no
  readings, and the loop then files nothing. A second gather would be a second
  way to run the queries, so there is none.

## The filing gate

A loop's pilot files a card with `dark_army_add_card` and a plan. When the
request carries the channel's inbound `secret` and a plan, and the pilot's goal
is a loop, `loops.filing_refusal` judges it. A card is allowed only while
**all** hold, and the first rung that fails is the refusal, in this order:

| Reason | Holds back the card when |
|---|---|
| `lapsed` | the loop's week has run out |
| `cap` | the loop already has its open-card cap open (Backlog, In progress or Done awaiting merge) |
| `week_cap` | the loop filed `MAX_LOOP_CARDS_PER_WEEK` (10) cards in the last 7 days |
| `no_reading` | there is no reading, or the newest is older than 3 local days (`READING_FRESH_DAYS`) |
| `in_line` | the latest reading is within the bound |

Dark Army answers in words, logs `loop_card_refused` with the reason and files
nothing. A pilot's card filed **without** a plan stays an ordinary Prep card.
Cards already filed start one at a time on the goal's own rules
(`_goal_decision`): the gate stops filing, not starting, so half-done work is
never stranded when the number returns to line.

A second loop over the same number in the same project is refused at filing
with `loops.DUPLICATE_REFUSAL` (reason `duplicate`). If two running loops
somehow share a number, the younger holds (`loops.duplicate_ids`).

**A loop never files a route**: `dark_army_file_route` on a loop's pilot is
refused whole in words (reason `route`, `loops.ROUTE_REFUSAL`), because a
route would skip every rung above.

The bound and the open-card cap come from the agent-writable charter, within
the hard limits (5 open, 10 a week); only the week cannot be extended by the
charter.

A loop is **exempt from the goal's card limit** (40 unless raised): it is meant to run for
months. It is bounded by its week, its open-card cap (at most 5), the weekly
bound above, one start at a time and the budget share.

## The week, the renewal and the lapse

`loops.end_day(goal, charter)` is the later of two dates:

1. the charter's `Renews:`, **capped at a week after the card was filed**; and
2. the card's `loop_renewed_until`.

The charter file is agent-writable, so it can open the **first** week and
never extend one: an edit to `Renews: 2030-01-01` still lapses a week after
filing (`test_loops.py`). The renewal lives in a **single-writer column**:
`cards.loop_renewed_until` (`TEXT NOT NULL DEFAULT ''`, an ISO local date;
added through the ADD COLUMN list with no version bump, `no_work_note`'s
precedent; in `SINGLE_WRITER` as `renew_loop`, in `REVISED_COLUMNS`, in neither
`_WRITABLE` nor `ApiServer._BOARD_FIELDS`).

**Renewing.** The panel's **Keep going for a week** posts `board_loop_renew`
with the goal's id. The verb is **loopback only**: on `BOARD_ACTIONS`, behind
`_authorised` (the desk token, memory only, never a file), and on neither
`LAN_ACTIONS`, `REMOTE_ACTIONS` nor `_LAN_BOARD`. No agent and no paired bot
can renew a loop. `LoopsMixin.renew_loop` refuses in words (no such card; that
card is not a loop; that loop is finished; an unfit charter), then
`BoardStore.renew_loop(card, today + 7 days)` writes with its guard in the
UPDATE's own WHERE (a goal, not Done, and the date never shortens), so a second
press the same day changes nothing. It logs `loop_renewed` and publishes the
board, so the card's line shows the new end within a few seconds. A paused
loop picks up where it stopped; its readings are kept.

**Lapsing.** When the week has run out, `_goal_allows` (the one seam every
start, relaunch and nudge asks) holds the loop, and `_goal_decision` queues one
`loop_lapsed` notice per lapse, keyed by the goal and the week's end, which
`_flush_goal_starts` logs. The loop card **stays In progress**: the daemon
never moves it, because sending a goal to Backlog switched off its merges and
relaunches by accident, and a card is never moved to Done by the daemon. Its
pilot is not reopened or prompted. Finished cards still waiting are reviewed
and merged under the unchanged `goals.goal_merges_on`, as for a goal past its
deadline.

`_goal_allows` takes `kids` as a keyword; a caller that forgets it holds the
loop (`loops.stop_reason` treats a missing list as "cannot judge").

## What the person sees

- **The board card's line** (`loops.loop_line`, via `_decorate_goal`):
  `LOOP · silent events 5, keep ≤ 3 · over · 2 of 2 open · renews 24 Dec ·
  window 31% of 50%`; `LOOP · autopilot off · …`; `LOOP PAUSED — the week ran
  out; Keep going for a week on the Autopilot page resumes it`; `LOOP
  FINISHED`. Words and absolute day names only, so the line changes only when
  its words do.
- **The Autopilot page** (`autopilot_view`): the list row gains `loop`, a
  lapsed loop's state is `lapsed` ("Paused — renew to resume"), and the detail
  gains a `loop` block (`{}` for a goal): `number_words`, `bound`,
  `unit_words`, `latest_words`, `in_line`, `readings` (newest first, at most
  14, each `day_words`, `value`, `in_line`), `open`, `cap`, `renews_words`,
  `lapsed`, `renew_offered`. The header's `deadline_words` and `days_words`
  carry the week's end. Needs you gains kind `renew` when the loop is paused or
  its week ends today. **No path, root or token is in any of it** (`sealed-reads-
  contract.md`, *`autopilot` is a sealed read*).
- **The panel**: a **Readings** section and the **Keep going for a week**
  button, which is disabled while in flight and then draws the daemon's words.
  The phone's copy of `AutopilotModels.swift` is byte-equal to the panel's
  (`test_autopilot_view.py` pins it) and decodes the new block, but the phone
  draws no readings and offers no renewal: that is a follow-up, which will add
  `board_loop_renew` to `LAN_ACTIONS`, `REMOTE_ACTIONS` and
  `BOT_NEVER_ACTIONS`.

## Measured

Four anonymous events, mapped from the diary (`analytics/events.md`): 
`loop_renewed` (`status`: `lapsed` or `running`), `loop_lapsed` (`count` of
open cards), `loop_reading_taken` (`kind`, `count`) and `loop_card_refused`
(`reason`, one of `loops.REFUSAL_REASONS`, otherwise `other`). No title, path
or word anybody typed is a property.

## Not seen by the suite

The readings depend on the real daily review running (Lead Agents open and
idle, consent, credentials), and the Readings section's legibility on a real
screen is a person's judgement; the composition and decode tests cover every
state and word.
