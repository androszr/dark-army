# The Delivery Agent

One standing agent that watches how work flows through Dark Army, finds the
step that holds it up, and repairs small causes itself, outside the board and
the start queue. Not to be confused with the characters that lead product
areas (`docs/area-leads.md`).

| Part | Where |
|---|---|
| The figures and the worst step (pure) | `host/dark_army_daemon/factory_flow.py` |
| Reading them, the `factory` section, the wake, read-only | `daemon_factory.py` |
| Each project's pace, one line a day (pure) | `project_pace.py` |
| What it is: name, grant, brief, the lines it gets (pure) | `delivery.py` |
| The repair rules, limits, record and result (pure) | `factory_fix.py` |
| Opening it and the Scout Agent with the Chief Agent | `daemon_standing_open.py` |
| Start, yes, land, measure, take back | `daemon_factory_fix.py` |
| Its brief | `docs/delivery-lead-brief.md` |

## The figures

Once a minute Dark Army reads eight steps: ideas, planned, waiting to start,
building, waiting for tests, review and merge, waiting for a restart, waiting
for you. Reading costs no agent anything. A step that cannot be read says so;
it is never zero and never the bottleneck.

- **Load** is the waiting a step caused in the last 24 hours, in hours. The
  bottleneck is the step with the most load among waiting to start, tests,
  review and merge, and restart, once past a floor (6 hours, 10 for tests) and
  a quarter above its own usual load.
- Ideas, planned cards and running builds are shown and are never it. Waiting
  for the person is shown and never it: Needs you already says so.
- The usual comes from the days before the last one: the test line's own
  record, and an hourly history of 14 days for the rest.
- The same step worst for ten minutes is told once, then not for six hours.

The section carries words and counts: no clock, path, commit or session id, so
it is pushed only when a drawn line changes. Both clients draw it verbatim.

## Each project's pace

Once a local day, after 17:00, every project that finished a card in the last 24
hours gets one line, whether or not the Delivery Agent is open: how long its
middle card took to build (first build attempt, start to finish), what is usual,
how much of it went on checks, and whether it has slowed down.

- **The day** is the cards finished in the last 24 hours; with fewer than five,
  the last five of three days; still fewer, "too few cards to say". Goal and
  scout cards are left out.
- **Usual** is the project's own middle over the 14 days before, from at least
  ten cards.
- **Slower** is 1.5 times the usual and at least half an hour more. It is told
  to the Chief Agent once, again when it is half as bad again, and once more
  when it is over; when only the usual rose to meet it, that line says so
  instead of claiming a recovery. Bigger cards can do this too. Nothing is started. A project
  not judged for over 14 days forgets what it was told.
- **Checks** are read from the session records of the cards that just finished,
  at most ten a project, 64 MB a card, 512 MB and two minutes a day. A command
  counts when its name shows it (tests, plays, builds, lint, type checks), so
  the line says **at least**. No old session is read: the usual for checks
  appears after about ten cards.
- **Not on record:** a Codex or Grok run's checks, a command with no end on
  record, and whose wait a card that "stood still" (no work running for an hour
  or more) was. A start pause is before the build and not in it.
- **Who looks into it:** the Delivery Agent when Dark Army's own test line waits
  are at least half of the rise, or a single check took 1.5 times its usual and
  half the check time fell while a merge was tested; else the project's
  coordinating Lead.

The lines go into the Delivery Agent's daily report, whole lines only while it
fits one typed message, the rest counted as "and N more". The record is the `pace`
key of `factory-fixes.json`: ids, project folders and numbers, never a command;
rows leave after 17 days. An older version drops it, so the usual for checks
starts again and a slowdown may be told twice.

## Who talks to whom

The Chief Agent hands it work and settles its questions. The person may write to
it too: going through him is the better way, and both windows say so without
stopping anybody.

- **Down:** `dark_army_delegate`, `target: "delivery"`. There is one tab, never
  cleared for a new job; a message while it is busy waits in its line. When it
  is not running, the hand-off opens it.
- **Up:** every line Dark Army types into it counts as his hand-off while he
  runs, so its answer reaches him as a `↩` line. A stuck step, a landed fix, a
  measured one and one that did not land are told to him too.
- **Its questions are his.** A `Question for the Chief Agent:` from this tab
  comes to him as `asks you to settle, not the person` and is never filed for
  the person by itself. He answers with `dark_army_delegate` or asks the person
  in his own name.
- **The person may write to it** (27 Dec 2026), from the Mac or their paired
  phone, in the chat or the terminal. It answers there; a turn they started sends
  the Chief Agent no `↩` line, one that answers his hand-off does. A second
  prompt sent before that answer was collected takes the hand-off's place: the
  answer stays in the chat, and he hands it over again if he still needs it.
  Their word
  gives it no right it did not have: the switch, the limits, the protected files
  and every card press stay as they are, and `allow`, `refuse` and `resume`
  still come through the Chief Agent.
- **Whose words they are is decided by the door, never by the text**, here and
  in the Scout Agent's tab:

  | Where the words come in | Counted as |
  |---|---|
  | The panel with the desk token, a banner, the terminal at the desk | the person |
  | Their paired phone, through a sealed door | the person |
  | The paired bot, through the same door | refused at both tabs (`chief_owns`) |
  | A line or a hand-off Dark Army types (`_fast_wrote`) | never the person |
  | A page or a feed | a tool's result, never a prompt |

  `_person_wrote_last` is that record: the latest prompt came through a person's
  door. After a restart nothing is known, which is no.
- With no Delivery Agent open, a stuck step is told to the Chief Agent. It
  opens on a press on its row, on his hand-off, and when he is started (below).

## Opened with the Chief Agent

The Delivery Agent and the Scout Agent **open when the Chief Agent is started**
(the person's word, 28 Dec 2026, `daemon_standing_open.py`), each only if it is
not open yet. A start, restart or rebuild of Dark Army opens neither, and
neither does finding him again, or his tab being renewed on new rules, cleared
or moved to another account. There is one of each, with a greeting (`QUIET_PROMPT`) and no
work, no banner and no line to the Chief Agent. Until the person or the Chief
Agent has written in it, a Delivery Agent that opened itself also gets neither
the daily report nor a stuck step (`_delivery_untouched`; the mark `quiet` is on
the tab's record, so a restart of the app keeps it): a stuck step is told to the
Chief Agent as when none is open, and the report comes once somebody has
written. One that is open is left alone.
They wait while Dark Army may not start sessions, while the terminals are not
back and while no account has room, and then open; if he is closed first, they
do not. One that is closed, or stops, stays closed until he is next started or
somebody opens it. Closing him closes neither. Every setting stays as it was.

`AskUserQuestion` and every channel verb but its own, `add_card`,
`report_papercut` and `knowledge_read` are denied to it.

## The repair lane

**The switch** *Delivery Agent: puts its own fixes on main* (Settings,
preference `factory_fixes`) is off until the person turns it on. It is theirs
alone: no hand-off presses it and no agent may propose it. Off, `start` is
refused, a check under way stops before main moves, and a take back does not
run either. It also needs session starting to be allowed.

| Step | What happens |
|---|---|
| `start` | A title, the cause, the step whose wait should fall and by how many percent, one to ten files. The step's figures are written down before anything changes. A file a running card is changing refuses it. |
| copy | `.worktrees/factory-<id>` on `factory/<id>-<title>` from main, set up like a card's folder. |
| `land` | Dark Army commits, judges the whole diff, builds a two-parent merge commit in the object store, and runs the complete landing check on exactly that commit beside a fresh reader, both in a new copy (`.worktrees/fixcheck-*`) the agent never wrote in, so nothing git ignores in its own folder answers for the check. |
| main moves | Through the fast track's own gate: only forward, never over unsaved edits, never while a merge, deploy or restart runs. When main moved first the commit is built and checked again; the third time the merge slot is held first. |
| live | When the app changed, the merged work joins what waits for a restart, and the Chief Agent decides that as always (`docs/chief-agent.md`, *He decides on Rebuild & restart*). |
| measured | From when it is live (for the app, the restart that runs it), after at least 12 hours and enough work: better or worse past 15%, else no real difference; more failed test turns is worse whatever the wait did. "Cannot tell" after three days is an answer. |
| `take_back` | One commit that undoes it. When main is then exactly what it was before the fix, no test runs, so it works when the fix broke the test line itself; else the complete check runs. |

It never pushes. A restart in the middle is settled from what main holds: a
fix main has is landed, any other goes back to work with its try given back.

**Limits:** one fix at a time, three hand-ins in 24 hours (failed ones count),
ten files, 600 lines, two hours of work. After two in a row that failed, were
taken back or got worse it only watches, until the Chief Agent sets it going
with `resume` and the person's words.

**What it may touch** is code too (`factory_fix._AREAS`): the tools, docs,
host tests, skills and briefs, and product files named one by one. Everything
else is refused, a new module included, and so is a file `start` did not name
(its plain tests aside).

**What it never touches** even there (`factory_fix._NEVER`), whatever a map, a
brief or an answer says: its own rules, how a landing is judged, the guard
tests, doors, keys, pairing, permissions, saved shapes, the terminal keeper,
building and releasing. A removed or skipped test, and any changed line about
who is let in, refuses the fix. An unreadable diff or guard list refuses.

**What needs a yes** (`_ASK_FIRST`): the test line's scripts, skills, agent
briefs and how the start queue shares its places. For the first two weeks after
the switch first went on, the yes is the person's. The Chief Agent asks with
`dark_army_queue_ask` and the fix's id as `card_id`; Dark Army itself writes
the files and the two answers into that question. Only a press on the first
answer, or one risky code for it that Dark Army carried in
(`docs/chief-agent.md`, *Risky ones*), is a yes: free words, an answer to
several at once, silence or a lost record are not. The Chief Agent hears it again every hour; while he is
closed Dark Army puts the question to the person itself, and a day without an
answer ends the fix. A question it closes a turn on while he is closed waits
in its own conversation until he is back. After two weeks he answers with `allow` or `refuse`.

**What this does not promise.** It runs tests it wrote itself, so what its
test code does is limited by the Mac's own permissions, not by the list above.
The list decides what this lane puts on main. The grant to run tests and to
write in its own copies stands while the switch is off as well.

The record is `~/.dark-army/factory-fixes.json` (0600, private). A damaged one
reads as empty: the two weeks start again and nothing more lands from it.

**An older version** reads its tab as one more Lead Agents tab, and an iPhone
app that was not updated only reads it. Close the tab before going back to an older version.

## Where it shows

Its row stands under the Chief Agent on the Mac and last among the
Leads in Agents on the phone; both open `delivery_open`, which reads no field and is refused to
the paired bot. Above its conversation: every step with the worst one marked,
and its last fixes with before and after. After 17:00, once on a day with any
work in it, it is asked for a six-line report, followed by the project lines.

## Measured

`delivery_opened`, `factory_bottleneck_found`, `factory_fix_ended`,
`factory_fix_measured` and `project_slowdown_noted` (`analytics/events.md`). Tests:
`test_factory_flow.py`, `test_factory_fix.py`, `test_factory_fix_daemon.py`,
`test_delivery_lead.py`, `test_project_pace.py`.
