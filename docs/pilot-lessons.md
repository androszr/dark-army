# The pilots' shared lessons

The long form of the one-sentence pointers in `docs/context-board.md` (*Goals
and autopilot*), `docs/context-host.md` (the channel tools) and
`docs/knowledge-notes.md`: one short page of lessons about **running a goal**,
shared by every goal on every project, which each new pilot reads when it
starts and rewrites when its goal ends. Plan:
`plans/2026-12-17-pilot-lessons.md`; borrowed from OpenSwarm's `lessons.py`.

## The store

`host/dark_army_daemon/pilot_lessons.py`, one file, `~/.dark-army/pilot-lessons.json`
(`paths.PILOT_LESSONS_PATH`, 0600, in `paths._PRIVATE_FILES`):

```json
{"versions": [{"version": 12, "at": 1.7e9, "by": "pilot|person|restore",
               "restored_from": 9, "author": "<session id, pilot only>",
               "text": "…"}]}
```

Newest first; the current text is `versions[0]`; `LIMIT_CHARS = 8000` (Python
`len`, code points) and `KEEP_VERSIONS = 30`, the current one included. Text
and history move in **one atomic write** (`paths.atomic_write_json`), and a
module lock serialises every read-modify-write, so a pilot's write and a
person's Save never interleave. A missing file reads as empty (version 0);
unknown top-level and per-entry keys are kept on the next write and a missing
key reads with a default. A file that is not the shape reads `available: false`
with a sentence, and the first good write renames it aside to
`pilot-lessons.corrupt-<epoch>.json` rather than overwriting it.

**Refusals, in order**, each in words and writing nothing, each with a machine
`reason` for analytics: unknown author (`bad_by`); over 8,000 characters
(`over_cap` — refused, never cut); `based_on` not the current version
(`stale`); for a pilot only, empty (`empty`) and no `### YYYY-MM-DD` heading for
the local today or yesterday (`undated`; yesterday allows a goal that finishes
across midnight). Identical text is `unchanged` and makes no version. Restore
writes the named version's text as a **new** version (`by="restore"`), so
nothing is ever lost; an unknown version is `unknown_version`.

## Who may read and write

**Reads are open, writes are the pilot's.** `dark_army_pilot_lessons_read` and
`dark_army_pilot_lessons_write` (`channel_server.py`, Claude **and** Codex: they
write one file in Dark Army's own folder and type nothing, attributed by the
same fresh proof as `dark_army_add_card`; Grok reaches no channel tool).
Neither schema names a project, root, session or card; the write takes `text`
and `based_on` only. `daemon_pilot_lessons.PilotLessonsMixin` places the caller
with `_knowledge_place` (any session in an enrolled project may read, so the
read cannot fail in a pilot's first seconds) and, for a write, requires
`_pilot_goal_card(session_id, root)`: the session bound to a kind-`goal` card In
progress in that root, else `PILOT_LESSONS_NOT_PILOT_REFUSAL`. Both types are
on `CHANNEL_MESSAGE_TYPES`, on `_route_channel` **and** in `_handle_message`'s
reply-on-refusal tuple. `maintenance.mcp_deny_rules()` denies both to
maintenance runs by walking `VERBS`.

**The person** has the loopback door, desk token only: `GET /api/pilot-lessons`,
and `pilot_lessons_save` / `pilot_lessons_restore` through `/api/action`
(`api_server.PILOT_LESSONS_ACTIONS`), on neither `LAN_ACTIONS` nor
`REMOTE_ACTIONS` nor `SESSION_ACTIONS`, and the read not on `SESSION_READS`. A
session token hears `DESK_TOKEN_REFUSAL`. Nothing rides SSE; the panel reads
when its page appears (not while an edit is unsaved, so the draft and the
version it is based on survive a trip to another section) and after each
press.

## Why this is a deliberate cross-project channel

Enrolment exists so an untrusted repository's agent cannot use Dark Army as a
lateral channel into other projects; one shared page is exactly such a channel,
chosen by the person. Its bounds: only the pilot of a goal a person started may
write; the text is capped; every write is a kept, restorable version; the
reader is told in the tool result that the lessons are advice that never
overrides the charter, its Never line or the autopilot skill; the write runs
nothing, types nothing and moves no card. A prompt-injected pilot gains
misleading planning advice in other pilots' context until the person restores.

## What belongs in it

Lessons about **running a goal**: card size, splits that collide, ordering
mistakes, what to check before filing. Facts about one project stay in that
project's knowledge notes (`docs/knowledge-notes.md`). The autopilot skill (both
copies, equal modulo `AUTO_SUBSTITUTIONS`) has the pilot read the page on its
first run, list the entries it applies under `## Notes` as `Lessons applied:`,
and write a dated entry before `dark_army_close_card`, a deadline or card-limit
finish included.

## The reminders are words, not a new wake

`goals.pilot_prompt` (charter branch), `GOAL_IDLE_NUDGE` and the done-card wake
in `_goal_decision` mention the lessons. No new moment, route or steering kind:
the daemon still acts on a session in exactly the same places.

## The page, and what it does not cover

Autopilot ▸ **Lessons for every pilot**, at the foot of the goals (the
Library's *Pilot lessons* opens the same page): `PilotLessonsEditor.swift`
draws the report verbatim and computes only the character counter (Unicode
scalars, as Python's `len`) and whether Save and Restore are pressable. ⌘S
saves at once and a refused save keeps the text; Restore is held with Undo
and is off while an edit is unsaved. The page is
**not** in the daily backup (`docs/backups.md`); the 30 versions are the
rollback. The phone has no page. Analytics: `pilot_lessons_read`,
`pilot_lessons_written`, `pilot_lessons_write_failed` (`analytics/events.md`).
Pinned by `test_pilot_lessons.py`, `test_pilot_lessons_channel.py`,
`test_pilot_lessons_api.py`, `test_goal_autopilot_skills.py` and
`PilotLessonsTests.swift`.
