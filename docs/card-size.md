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
one before, so whatever waited for it still does. A card that was moved,
queued or started in between is not split.

A card of a goal is not split past the goal's cap: the 40-card lifetime cap,
or for a standing loop its open-card and weekly caps.

**Never split:** a stage, a queued or running card, a route step already filed,
a goal, a scout.

## Start when planned

A ticked card over the limit waits for its stages. The split then presses the
standing start for each stage in order: the first starts, the others join the
queue behind their dependency. With no split after 30 minutes the card starts
whole; after a restart the 30 minutes count afresh.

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

## Not yet

Start is not refused on a card over the limit, and cards already waiting are
only labelled. That is the second part of this work.
