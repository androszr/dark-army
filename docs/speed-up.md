# Speed up

More agents on one project for a while, on the person's word to the Chief
Agent (21 Dec 2026, `plans/2026-12-21-speed-up-agent-swarms.md`). The code is
`host/dark_army_daemon/speed_up.py` (pure rules, stdlib only) and
`daemon_speed_up.py` (`SpeedUpMixin`, the verbs and the decide/act pair).

## The trigger

The Chief Agent's `dark_army_speed_up` (`speed_up_request`): `action: start`
with `persons_word` (the person's own words, quoted, 1..400 characters),
`project` (its name on the board, matched case-blind to exactly one enrolled
folder) or `root`, `minutes` (30..480, default 120), `runs` (2..6, default 4,
and above the project's own limit) and `budget` (`light` / `half` / `most`,
default `half`). `action: stop` ends it. Only his session may call it
(`_is_chief_session`, `CHIEF_ONLY_REFUSAL`): not a Lead Agents tab, not an
ordinary session, not the phone. It is the person's standing delegate's verb
and the quoted word is the gesture, as his Start is. The person's words ride
memory only: never on a wire, never in a log (only their length), never in an
analytics property.

A start installs the record, then presses `start_project(root)` once, the
existing one-press path with every gate per card. `board_dispatch` off
refuses; a second speed-up refuses (`SPEED_UP_MAX_ACTIVE` = 1, machine-wide:
the load ceiling is machine-wide); a project with nothing to start and nothing
to plan refuses.

## The bounds

- **The lift.** `_parallel_limit_for(root)` returns
  `speed_up.lifted_limit(base, record, now)`: `max(base, min(runs, 6))` while
  the record is live, else `base`. `_base_parallel_limit_for` is today's body.
  The lift never goes below the project's own limit, and `_clamp_parallel`
  still bounds the stored dials at 1..8: `SPEED_UP_CEILING` (6) is a second,
  temporary bound on the effective limit only. A project whose own limit is
  already 6 or more is refused ("that project already runs up to 8 at once,
  and a speed-up goes no higher than 6"); an 8 set during a speed-up stays 8.
- **Holds, never ends.** An *extra place* (claims at or over the project's own
  limit) starts only while `_speed_up_holds(root)` is empty: the Mac under the
  person's load ceiling (`SPEED_UP_LOAD_CEILING`, 50 %, when they switched it
  off), the five-hour window under the budget's share
  (`goals.BUDGET_SHARES`, read through `_goal_window_reading`, which already
  judges the account a launch would use) and the person's usage limits not
  near (`_scout_usage_holds`). An unknown load or five-hour reading holds
  (fail closed). The same test sits in `_slot_refusal` and `_queue_decision`,
  and the waiting card wears the sentence (`decoration`, `_enqueue_card`).
  Base places are never held by it.
- **The other hold.** Places under the project's own limit but past the
  fourth wear the lasting hold below, not this one.
- **Still one launch at a time.** `MAX_CONCURRENT_DISPATCH` (2) and the one
  launch per project are unchanged; the queue still names one card per project
  per pass.

## The same hold on a lasting limit above four

The dials offer `board_queue.PARALLEL_CHOICES` (1, 2, 3, 4, 6, 8; the daemon
clamps to 1..8 and obeys a hand-edited 5 or 7), published as the snapshot's
`parallel_choices`, so no client spells its own list. An older Mac publishes
none and the clients offer 1 to 4. Each place has one hold, decided afresh
from the current numbers (`_extra_place_hold`, `running` = places taken):

| Place being filled | Hold |
|---|---|
| `running` at or over the project's own limit (a speed-up's place) | the speed-up's |
| `running` 4 or more, under the project's own limit or on a lent place (`docs/context-board.md`) | the lasting hold |
| `running` under 4, under the project's own limit | none |

The lasting hold (`_lasting_place_hold`) is the speed-up's test without a
budget: the Mac under the person's load ceiling (50 % when switched off), and,
for Claude cards only, a known five-hour reading and usage limits not near.
Codex and Grok cards obey the load test alone. An unknown or failed reading
holds; places one to four never ask. The card reads `Queued — past 4 agents at
once Dark Army adds no more while <why>`. So 8 means "up to 8", and no running
agent is stopped. A scout takes its own lane and is never held by it. A start
there sends `card_started_above_four`.

## Planning ahead

While live, Prep build cards of the project with no plan (not a scout or a
goal, no goal or batch, no `refine_state`, no `no_work_note`) get the ordinary
Refine (`refine_card`), at most `SPEED_UP_MAX_PLANNING` (2) at once, and only
while `claims + planning < SPEED_UP_CEILING`. A refinement claims no place.
When the plan attaches and the card sits in Backlog unlinked and unqueued, the
speed-up presses `dispatch_card` once and nothing else (no `skip_plan_gate`,
no `queued_replay`), so every gate runs and a full project queues it.
`_auto_start_hold` (the merge trip) holds planning too.

## Splitting a card

A Claude card started while sped up carries `dispatch.SPEED_UP_LINE`
(`Speed-up: on. …`) after the partner line. `implement.md` turns it into
`speed_up: on` in the packet and sends the run to
`references/implement-speed-up.md`, *Splitting a sped-up card*: only
when the plan's `## Files to change` partitions its steps into disjoint
groups, up to `SPLIT_MAX` (3) `bc-implementer` agents run in one message with
`isolation: "worktree"`, their diffs are brought back one at a time, and the
gates run once, serially, after. There is no daemon machinery for it, and the
Workflow tool is not used.

## Wind-down

The decision runs in the board reconcile (executor) and the action on the loop
after goals' starts (`_flush_speed_up`). It ends, `why` being one of
`expired`, `stopped`, `empty` (nothing queued, planning or to start, and
nothing to plan, for `EMPTY_GRACE_SECONDS`), `budget` (the five-hour window at
or over the share, or every account near its limit) or `switched_off`
(`board_dispatch` off). **Nothing is ever stopped**: the limit returns to the
project's own, running runs finish, queued cards wait as before. The Chief
Agent's next briefing carries a `⏹` line with the reason, the extra runs and
the cards planned ahead; a start carries a `⏩` line. A restart ends it
silently (memory only), and his brief says not to claim otherwise.

## The wire

The board snapshot's `speed_up` is a list (`speed_up.wire`): `project`,
`root`, `running`, `limit`, `planning`, `ends_at`, `budget`, `line`; the
clients draw `line` verbatim (`Sped up · 4 of 6 running · 1h12 left · budget
Half`, plus ` · planning 1`). `speed_up_stop_writable` (on
`_pipeline_writable()`) is the version marker for Stop. `board_speed_up_stop`
(field `root`) sits on `BOARD_ACTIONS`, both phone tuples, `_LAN_BOARD` and
`BOT_NEVER_ACTIONS`: a person's press on the Mac's top bar or the phone's
dashboard, handled above the `no card_id` line, `{ok, detail}` with 200 / 409
/ 400 (no root). It clears, never sets.

## Never

No Settings row, no new tab kinds, no persistence, no menu-bar change, no
change to `MAX_CONCURRENT_DISPATCH`, `BOARD_PARALLEL_MAX` or the load ceiling's
default, and no speed-up for a batch or a goal's pilot. Above a limit of 1 two
cards may edit the same files; card worktrees (on by default) contain it, and
a project with isolation off gets more collisions.
