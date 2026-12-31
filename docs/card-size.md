# Card size: a plan that is too big is split into stages

The contract for how big one card may be. The limits live in one module,
`host/dark_army_daemon/card_size.py`, and nowhere else.

## The limit

A plan is **too big** when it lists more than **8** things to build (numbered
lines at column 0 under `## How I'll build it`), or when its `## Steps` section
is longer than **14,000** characters. Fenced code is no part of either number.
The second limit is there so that squeezing two things into one line does not
help. A plan whose list is missing or cannot be read is never too big, and
neither is a card with a `kind` (a scout, a goal).

`python3 host/dark_army_daemon/card_size.py <plan>` prints the two numbers and
`ok`, `too big` or `cannot tell` (exit 0, 1, 2).

## The evidence, and what it does not show

Measured on 24 Dec 2026 over 42 cards with a test record, of which 12 were
long (over 120 minutes of own work or over 20 test runs).

| Limit | Long cards caught | Wrongly caught | Missed |
|---|---|---|---|
| more than 8 steps, or more than 14,000 characters | 10 | 2 | 2 |
| more than 8 steps | 9 | 2 | 3 |
| more than 35 files | 8 | 1 | 4 |

On 150 merged cards the chosen limit flags 14. The limits of this evidence: a
small sample led by one redesign; only Dark Army's own cards; plan files read
as they are now; the text limit was picked on the same sample (it holds from
13,000 to 14,500 characters and loses one card at 14,700).

Most of a long card's time was waiting for a turn in the test queue. One wait
is as long for a small card as for a big one, so size multiplies the number of
turns.

## The exception

A big plan stays whole only with a header line, before the first `## `:

    - **One card because:** <reason of at least 20 characters>

The card shows the reason (at most 160 characters of it).

## What the card says

`card_size.card_line` goes in front of `dependents_line` on any card not in
Done, and the bare "Unblocks" words stay under `unblocks_line`:

- `Too big for one card: 12 things to build, and the limit is 8.`
- `Too big for one card: its instructions are 22,800 characters, and the limit
  is 14,000.`
- `Kept as one card: <reason>.`
- `Stage 2 of 3.`

## Where a plan is measured

Every Backlog card with a plan is measured on each board pass
(`_consider_size`), so a drag, a reset, a reopen or a plan edited in place is
seen. The reading is memoised on the file's time and length. An attach reply,
an add-card reply that carried a plan and the Lead's attach detail carry the
split orders (`split_orders`).

A plan that 6 stages cannot hold (more than 48 things, or more than 84,000
characters) is told instead to cut its scope or give a written reason.

## The split

`dark_army_split_card` takes all the stages at once, and the request carries
the channel's own inbound secret: without it every caller is refused. Each stage plan carries
`- **Stage:** N of M` and `- **Split from:** <whole plan>`, has `## Steps` and
`## Acceptance criteria`, and is under both limits (a written reason does not
count in a stage). `check_stages` wants the fewest number of stages that could
fit, or one more, at most 6, and no fewer things to build than the whole. The
daemon also refuses two stages on one file, the whole plan's own file, a title
an open card of the project already has, and a `Depends on:` title that names
neither a card nor an earlier stage.

The card holding the whole plan must be in Backlog and either refined by the
caller or pressable by it as a Lead. `BoardStore.split_card` is one
transaction: new cards for all but the last stage, the first taking what the
whole card waited for, each next waiting for the one before; the original
keeps its id, title and notes, takes the last stage's plan and waits for the
one before, so whatever waited for it still does. A card that was moved
or started in between is not split.

A card of a goal is not split past the goal's cap: the goal's own card limit (40
unless raised), or for a standing loop its open-card and weekly caps.

A **queued** card may be split: every stage takes its `queue_state`,
`queued_at` and `queue_rank` in the same transaction, so the stages stand where
the whole card stood and the queue may hold up to five more ready cards than
`MAX_QUEUED_PER_PROJECT`, one press's worth of work. `refine_state` is cleared
and `refine_session_id` stays the session that split it.

**Never split:** a stage, a running card or one that ran before, a route step
already filed, a goal, a scout.

## Start when planned

A ticked card over the limit waits for its stages. The split then presses the
standing start for each stage in order: the first starts, the others join the
queue behind their dependency. With no split after 30 minutes the card is
started, and the start splits it (*Splitting at the start*); after a restart
the 30 minutes count afresh.

A person who takes the card in hand first (Start, queueing, unqueue, reset or
send back, a move to another column) spends the tick and ends the wait, so
Dark Army does not start it by itself afterwards. A queue replay is not such a
gesture, and neither is autopilot or Speed up pressing Start: a refused one
leaves the tick. A card that does start, by anyone, spends it, every member of
a batch press included; a card in a batch is not waiting. At the end of the wait the card is read again and starts only if it
is still in Backlog with its tick.

## Autopilot routes

A route with a step over the limit is refused whole (`refused_size`), naming
each step, and nothing is filed.

## Splitting at the start

A card in **Backlog** over the limit with no written reason never starts whole.
Every start of such a card reaches one rung in `_dispatch_card_locked` (a
press on the Mac or the phone, a drop into In progress, a Lead's or the Chief
Agent's start, a goal's, *Start when planned*, the queue's drain), after the
dependency and place gates and before the assistant is resolved. It opens **one
short session that only splits the plan** (`dispatch.split_prompt`), through
Refine's own launch, and never an implement prompt; a confirmed *Start without
a plan* does not pass it. A card started from Prep or already in In progress is
not split. The press answers: *This card is too big, so it is being split into
stages first. The first stage then starts by itself.* A Chief Agent or Lead
start reads that answer as taken up, not refused. A refused split call is
corrected and repeated at most twice more before the session closes.

The card is **queued** for the length of the run, so the one press covers all
of the stages. A full queue refuses the press and opens nothing. A card that
waits for another, or for a place, waits first and is split when it is next,
against the newest code. While it is split its queued tile reads *Being split
into stages*; it takes no place, so the next card may start. **One card of a
project is split at a time**: another too-big one waits and reads *Too big for
one card. It is split into stages when its turn comes.* If the session that
attached the plan was told to split it less than 30 minutes ago and is still
open, the card only queues and waits for it.

**With automatic starting off** (`board_autostart`) nothing drains the queue,
so no words promise it: the reply and the queued line say Start must be pressed
again, a failed run takes the card out of the queue after one try with
*splitting it did not work*, and the stages wait for a press.

**What is never split at the start:** a written reason, a stage (`Split
from:`), a filed route step, a scout, a goal card, a card with a session or
link on record, a card a build session ever ran (`has_build_run`, so *Back to
Backlog*, *Reopen* and *Clear* do not make it new; a planning run does not
count), a card whose branch holds work or whose folder has an unsaved edit, a
plan that cannot be read. Such a card starts as before. A batch or epic press
leaves a too-big card out and names why.

**Which assistant.** The card's own, on the planning model, where it has the
split tool (Claude and Codex). Grok is offered no board tool
(`channel_server.tools_for_host`), so a Grok card is split by Claude; the
stages keep Grok.

**When it ends without stages** (the session closed, or never appeared, or the
terminal did not open) the card stays queued and its next turn opens a second
session. After the second it leaves the queue with: *This card is too big, and
splitting it did not work twice. Press Start to try again, or ask a Lead Agent
to split it.* A person's press starts the count again, and so does a restart of
Dark Army. A written reason added during the run makes the card start whole on
its next turn. Taking it out of the queue leaves the session alone, and its
stages land unqueued. The one gap: a splitting session that stays open without
splitting holds its own card, and every other too-big card of that project,
until its terminal closes.

A goal's card is split under the goal's running START; the goal's flush takes
it out of the plain queue as it does any goal card, and the goal starts nothing
else while the split runs. Its stages are then the goal's to start.

`card_split_run_ended` counts each run: `split`, `retry` or `gave_up`.
