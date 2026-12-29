# 0006. A person starts the work

- **Status:** standing
- **Decided:** 2026-09-05
- **Source:** `CLAUDE.md` *Universal invariants*; `docs/context-board.md` *dispatch.py*

## Decision

Only a deliberate human gesture puts work in front of the launcher, and
every start verb re-runs `dispatch.guard` under `_dispatch_lock`. The daemon
never moves a card to Done on its own: only a person's Done press, a
session's own close, or that press lent to Lead Agents on a Chief Agent
hand-off does. The standing gestures the invariant names (goals, maintenance
schedules, the daily review) are bounded exceptions, each behind its own
switch.

A fast track is one more, bounded: behind a switch only the person turns on, a
Lead Agents tab may make a small change the person asked for and Dark Army puts
it on main and closes the card (`docs/fast-track.md`).

The Scout Agent is another, bounded: once his daily reading is switched on Dark Army
types the day's reading to him, he may have links read in depth (ten a day at
most, a pasted one even with the reading off), and behind a
second switch, off by default, he may order a planning run (one a day, three in
seven days, none while three wait). A card he ordered is started by the person
alone (`docs/scout-agent.md`).

The Delivery Agent's repairs are another (agreed by the person, 26 Dec 2026):
behind a switch only they turn on, one agent may start a small repair of how
work flows with no card and no press, one at a time, three hand-ins a day,
never touching what guards the work (`docs/delivery-lead.md`).

The Scout Agent and the Delivery Agent open when the Chief Agent is started, and
never because Dark Army is (the person's word, 28 Dec 2026): two conversations, a greeting each and no work, only
while Dark Army may start sessions and an account has room. It starts no card and
turns nothing on (`docs/delivery-lead.md`, *Opened with the Chief Agent*).

## Why

A card that starts itself spends money and machine time nobody chose to
spend. A card that closes itself says the work is accepted when nobody has
looked.

## Alternatives rejected

- Starting every planned card as soon as the plan lands: no way to hold a
  plan for a later day.
- The daemon closing a card when its session ends: a finished run is not an
  accepted one.

## Revisit if

A class of work is shown to be safe to start unattended (cheap, reversible
and bounded) and a switch the person controls can hold it.
