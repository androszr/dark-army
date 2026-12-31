# Quiet time

One press on the Mac (the moon beside the board) and, for the time chosen,
Dark Army starts nothing by itself and every working Claude agent it started
rests at its next step. When the time is over each one is carried on. Nothing
is closed, no queue is emptied and no try is spent.

## The record

`~/.dark-army/quiet-time.json` (0600): `version`, `id`, `start`, `until`,
`by`, `set_at`, `finishing` (the deploy and branch-merge run ids under way at
the start), the presses it kept (`held`), `deploy_waiting` (folders, only so a
restart can say a Deploy was lost), `counted_to` (below) and, once over,
`ended` and `easing_since`. It is quiet only while `start <= now < until` and `until - now` is
at most a day; anything missing, damaged or past reads as not quiet, so a lost
file never leaves the Mac silent. A damaged one is removed at start.
`quiet_time.active` is the rule and `NOTIFY_SCRIPT` carries a copy
(`_quiet_active`). Ends are one instant worked out from the local clock.
A press that cannot write the record is refused in words; End now removes the
file when it cannot rewrite it, also when the daemon holds no record. A later
window is refused while quiet time is on or agents are being woken, and the
menu hides "Between two times" then.

## The pause

The installed hook handler answers a `PreToolUse` with `continue: false` when
the record is active, the session is Claude, the project is enrolled, the
session carries Dark Army's origin stamp, it is not the Chief Agent, its run
is not in `finishing` and it holds no pass. The Chief Agent's own call
gives his session a pass, so his helpers work too. A prompt the person types gives
that session a pass until the quiet time ends, also when another length is
chosen meanwhile; a machine's prompt or Dark
Army's takes it back. The message carries `quiet_paused`, and a note goes to
`quiet-sessions/<session>.json` for a daemon that was not listening. Any
error in the hook is no pause.

The daemon marks a session only when `quiet_paused` is `true`, the session has
its own origin stamp and it is not the Chief Agent; it asks again before the
carry-on line. A note counts only when it names the current or just-ended
quiet time, and a saved session with a note survives a restart however old.
Neither a paused session's Stop nor its idle reminder raises a card.

A paused session is filed as sleeping ("Paused until 18:00"), keeps its
card's place, is not evicted, judged stuck or buzzed about. A paused helper
counts as ended; one paused beside its session's open question marks nothing,
so the question stays under Needs you. Codex and Grok finish their current turn.

**What was seen.** In `claude -p` the stop ends the turn (the parent plan's
research). In an interactive terminal (Claude Code 2.1.352, 30 Dec 2026) the
tool call was refused, the screen said "PreToolUse:Bash hook stopped Claude",
the turn ended and the input line came back. **Not seen interactively:** that a
typed line then carries the session on; a setup question of Claude Code's own
took the keys. That is the plan's manual check.

## What is held

`BobDaemon._quiet_hold()` answers `""`, `quiet` or `easing` (paused agents
still being woken, at most 15 minutes, from the moment the time is over). `quiet_time.STARTERS` lists
everything that starts something by itself, `held` or `runs`, and
`test_quiet_time.py` checks it against the code: **a new flush, task, helper
process or steering kind needs a row there.** The last gate is
`dispatch.spawn_local` and `spawn_terminal_app`, which refuse while it is
quiet unless `quiet_ok=True`: the person's own new terminal, account login and
the Chief Agent's tab. The Chief Agent's own chat is never held; Dark Army's
briefings into it are.

A person's Start joins the queue with "Quiet until 18:00". Refine, a batch
Refine and a question on a card are kept in the record and run once the time
is over. Merge, Merge all and Review & merge presses keep their places; a
merge already landing, and the deploy and branch-merge runs listed in
`finishing`, finish. **Merging a branch no card owns is refused** during quiet
time (`start_branch_merge`): press it again afterwards. An answer for a paused
agent is kept and sent at the end.

Dark Army's lines **typed** into a Lead, Support, Delivery Agent or Scout Agent tab (a
hand-off, an answer, a fresh start's notes) would read as the person's prompt,
so none is typed until the end: a hand-off joins the tab's line without a
`/clear`, its waiting time not counted (the covered time is taken off each
waiting line and saved, so a restart or a sleep does not hand it back), and a Lead's message to a card's
session is refused in words. The person's own chat with the Chief Agent stays
open.

A kept **Deploy** lives in memory only, with the Lead Agents tab that pressed
it (`docs/deploy.md`, *Who pressed*), and a `deploy` entry read from the
file is ignored. A restart drops it and says so on the project's Deploy line;
so does a new quiet time set before it ran, even one set while it was being
run. At the end it is refused in words
when it is over a day old or the phone that pressed it is no longer paired.

Quiet time counts toward no work limit: a fast track's twenty minutes and a
factory fix's two hours start later by what passed of it (`counted_to`), its
reader waits, and the fix's landing wait is not timed. A too-big card waits
queued rather than spend a splitting try.

## The end

Paused agents are woken in board order, two every 45 seconds, only under the
load ceiling, with one line typed into the session's steering lane and
journalled: "Quiet time is over. Carry on where you stopped. A helper or
command that came back empty or was ended had been paused, not finished: run
it again." An open prompt, an open question or unsent words put it off; after six tries the row
asks the person. A session that was closed stays closed. The kept presses run
once all are woken, or after the 15 minutes when one still cannot be. A press refused for a passing reason (cooldown, launcher
busy) stays and is tried again, for up to 30 minutes; each leaves the record
only once it has gone or been refused for good, and the record is removed when
none is left.

## Limits

- No `Stop` hook follows a pause.
- Commands already running are not ended, the second Mac is not paused, and
  there is no daily time, phone control or Chief Agent press yet.
- A clock set back more than a day reads as ended.
