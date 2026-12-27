# Scout Agent

The Scout Agent is a standing agent beside the Chief Agent. Once a day Dark Army collects
what is new on his sources, he reads the best of it, compares it with what Dark
Army has and writes a short brief. Built 26 Dec 2026
(`plans/2026-12-26-scout-agent.md`). Code: `scout_sources.py` (the list, the
fetch, the feeds), `scout_agent.py` (who he is, his record, his rules; pure),
`daemon_scout.py` (`ScoutAgentMixin`: the clock, the lines, the verb). His brief
is `docs/scout-agent-brief.md`. The list he fills is `docs/scouting.md`.

## What he is

**A Lead Agents tab of another kind**, as the Chief Agent is:
`open_mission_tab(scout=True)`, at most one, `scout: true` on the record and on
`mission.tabs[]`, on no other tab's budget, continued as himself by an account
hand-off and by a clear on old rules. `_is_mission_session` is false for him, so
no verb that acts on the person's word is his. He wears an ordinary cast name.

He and the Delivery Agent open when the Chief Agent is started
(`docs/delivery-lead.md`, *Opened with the Chief Agent*): a greeting, no reading. That leaves `on` as it was.

**The person may write to him** in his chat or his terminal; a quiet line in the
window says the Chief Agent is the better way. The paired bot may not
(`chief_owns`), and whose words they are is decided by the door
(`docs/delivery-lead.md`, *Who talks to whom*). The Chief Agent reaches him with `dark_army_delegate`, `target:
"scout"` (one tab, never cleared, no cards). His daily brief goes back to the
Chief Agent as any delegate's answer, and a question he asks is the Chief
Agent's to settle (`_question_owner`).

## The web is kept away from everything that acts

- **He cannot fetch a page.** `--agent` runs him with a closed tool list
  (`scout_agent.TOOLS`): reads, writes, his reader and his verb. `page-reader`,
  defined beside him, has `WebFetch` and nothing else. Measured on CLI 2.1.352
  (26 Dec 2026): the main conversation had no `WebFetch`, the reader did.
- His writes are allowed under `scout/` only; elsewhere they raise the ordinary
  prompt. No shell, no search, no board verb: denied, and a deny outranks the
  project's allow list.
- **The collector** takes https on port 443, refuses a host with any address
  that is not public, connects to the address it checked, checks again after
  each redirect, stops at 4 MiB and is cut at 25 seconds, and parses no feed that declares
  an entity. What reaches him is short plain text marked untrusted.
- **A card he ordered is started by the person alone.** It carries `filed_by`
  `scout`; `scout_start_refusal` is asked inside `_dispatch_card_locked` and by
  the fast track, so the Chief Agent, a Lead, a speed-up, the queue and
  autopilot are all refused. The person's own Start (one card, a batch, an
  epic or a project's Backlog, on the Mac or the paired phone, never the bot) or their Approve lets go
  **that version of the plan**: one written or changed since holds again
  (`scout_person_start`, `scout_plan_approved`). The stamp is on the card, so a
  lost record holds the card, and a card filed by a reading or planning run he
  caused carries it too (`scout_stamp_for`). The stages of a card split after
  a Start are new plans, so each waits for its own press.
- **No name a run chose reaches his terminal unless it is plain**: a report's
  path is typed only when its folder is letters, digits, `-`, `_` and `.`
  (`PLAIN_FOLDER_RE`), else its date alone, and every line loses its control
  characters (`typed_line`).
- **His words reach the Chief Agent marked** as from the web (`FROM_THE_WEB`),
  and a question of his that names spending, deleting or publishing is the
  person's (`chief.names_risk`).

What is left. A `read` and a planning run are ordinary card sessions that read
the page themselves, with more tools than the reader has; nothing is built from
either before the person has seen it. And a page that steers him could have the
reader fetch an address carrying words from this checkout: his brief forbids it
and the reader takes one link at a time, but no wall stops it. The person's
last word there is a right for the conversation, not for one idea: until another
prompt comes, he may put any idea on the board on it, not only the one they
meant. A papercut card such a run
files is not stamped; it has no plan and waits in Prep.

## His day

`_scout_watch` looks once a minute. From the person's hour (`hour`, 7 by
default) the first look of a local day collects, if the daily reading is on,
sessions may be started and an account has room (`_scout_usage_holds`). A Mac
that was asleep collects when it wakes. The day is written before the fetches,
so a restart never repeats it.

New means unseen and dated within 14 days, at most 8 a source and 60 a day. A
page with no feed is compared with the links it held before, so its first look
only sets the baseline. **Nothing new wakes nobody.** Otherwise
`scout/<day>-scouting-daily/` gets `items.json` and `board.md` (the open cards'
titles), and one line is typed to him once he is free; he is opened if he is
closed, unless the person closed him while the line waited. Waiting lines
survive a restart, a day cut off half way is collected again once, and an item counts as
seen only once it is on disk for him.

A source that fails says why on his page, and one silent for three days is
named in the day's line.

## `dark_army_scout`

His alone, resolved from the channel port and its secret; one call at a time.

| `action` | Does |
|---|---|
| `brief` | Checks the day's `findings.json` (`daily_problems`: up to six ideas, each with its link and a `path:line`, at most one must-steal with its five answers), records the day's line and orders a must-steal's plan when he may |
| `read` | One link read in depth by its own scouting run (`scouting_add`); at most ten a day. He is told when it is finished |
| `plan` | Plans for ideas asked for in his chat: only when the person wrote last or a hand-off of the Chief Agent's stands unanswered (`_scout_was_asked`), so never in a turn Dark Army's own line opened nor, until somebody writes again, after a restart; at most five a day |
| `sources`, `add_source`, `drop_source` | His list. A pasted repository becomes its releases, a page the feed it names, else the page itself |

**He orders a plan himself** only while the person's switch is on
(`orders`, off by default), at most one a day and three in seven days, and never
while three of his cards wait unstarted (`order_refusal`). Ordering is the
page's own **Create plans** (`scouting_plan`): a Prep card and a planning run.

## His record

`~/.dark-army/scout-agent.json` (0600, `_PRIVATE_FILES`): `on` (null until the person
first comes to him on the Mac, open already or not, which turns the daily reading on), `orders`, `hour`, `sources`,
`seen`, `health`, `days`, `ordered`, `reads`, `lines`. Unknown keys are kept.

## Where he is seen

The Mac's sidebar has **Scout Agent** under Agents, after the Chief Agent. The place
holds his conversation and, beside it, the Scouting list with his day, his
switches and his sources above it. The old Scouting row under More is gone; its
page is this one. `scout_set` is desk only. On the phone he has a row and a page of his own
with a message field, his ideas behind the button at the top
(`docs/phone-contract.md`, *The Scout Agent and the Delivery Agent*).
`scout_open` from a phone opens his tab or finds it alive
(`open_mission_tab(scout=True)`) and never turns the daily reading on.

## Counted

`scout_brief_written {items, read, must, nice}`, `scout_find_planned {bar, by}`,
`scout_find_dismissed {bar}`, `scout_plan_start_pressed {count}`, `scout_source_failed {kind,
days}`, `scout_source_changed {change, kind}`, `scout_setting_changed {setting,
on}`; `scouting_plans_created` and `scouting_page_added` gain the `surface`
`scout`. Never a link, a title or a word he wrote.
