# Product analytics

Added 13 Dec 2026. Dark Army, and every project it builds, learns from its own
use: every feature ships with the events that say whether it works, and every
plan starts from what the numbers already say. This page is Dark Army's own
contract. The generic one that every enrolled project receives is the pack's
`/analytics` skill (`.claude/skills/analytics/SKILL.md`).

## The choice: PostHog

PostHog is open source (MIT) and runs on PostHog's cloud (free up to a
million events a month) or self-hosted. One family covers every surface Dark
Army builds:

- `posthog-js` for the web;
- `posthog-ios` for iPhone **and** Mac;
- the plain capture API (`POST /batch/`) for Python and any project that
  forbids new dependencies or runtime code loading.

Its HogQL query API lets an agent read the numbers back
(`analytics_pull.py`), and that decided it. Aptabase and TelemetryDeck are
simpler to send to, but neither gives an agent an open query language to
plan from.

## How Dark Army sends

- **One sender: the daemon** (`host/dark_army_daemon/analytics.py`). It is a
  daemon thread that batches every 30 s or every 20 events, and flushes once
  at `_shutdown`. `track` never blocks and never raises.
- **The diary is the main source.** `BobDaemon._log_event` hands every diary
  line to `Analytics.track_diary`. `DIARY_EVENTS` maps each `event_log.KINDS`
  entry to an event, and `DIARY_DETAIL_KEYS` names the only detail keys that
  may pass. `test_every_diary_kind_maps_to_a_well_formed_event` fails when a
  new diary kind has no event.
- **The panel** posts `track_event` to `/api/action` with the desk token
  (`PanelAnalytics.swift`). The verb is in `ApiServer._action`, so the
  session token is refused, and it is on neither `LAN_ACTIONS` nor
  `REMOTE_ACTIONS` (`test_analytics.py`).
- **The phone** sends nothing new. Every sealed press is counted where it
  lands (`_track_phone_action` in `_sealed_run`) as `phone_action_sent` with
  the verb's name, the door (`phone_home` / `phone_away`) and the status.

## What may be sent

`clean_props` keeps bools, finite numbers and enum-like strings
(`[A-Za-z0-9_.:-]`, at most 64 characters), up to 20 properties. A title, a
prompt, a path, a question or a project name has a space or a slash and is
dropped, even when a caller passes it by mistake. The anonymous id is a
random UUID in `~/.dark-army/analytics-id`. There is no identify call, and
`$process_person_profile` is false. `cost` is a money amount, so it is never
mapped.

## Switches

- Nothing is sent until `~/.dark-army/analytics.json` names a
  `project_api_key` (`phc_…`):
  `{"project_api_key": "phc_…", "host": "https://eu.i.posthog.com", "api_host": "https://eu.posthog.com", "project_id": "12345", "personal_api_key": "phx_…"}`.
  The last three are for reading back.
- Settings → Analytics → *Share anonymous usage analytics*
  (`analytics_enabled`, default on). Off drops the queue. It is not on
  `PHONE_PREFERENCES`: consent is decided at the desk.
- `DARK_ARMY_ANALYTICS=0` turns it off for one process.
- Both files are in `paths._PRIVATE_FILES` (0600). The host must be https.

## The workflow

- Every plan has an `## Analytics` section (question, events, signal,
  evidence), or `None — <reason>` for work nobody can observe. Preflight
  check 15 BLOCKs a plan without one.
- The planner reads `analytics/events.md` and runs
  `python3 .claude/skills/analytics/analytics_pull.py summary`. Exit 2 means
  no data yet.
- The implementer adds the events and flips their rows to `live`.
- The verifier runs `python3 .claude/skills/analytics/analytics_check.py`.
  The catalogue's `mapped` status marks an event sent by a table (the diary
  mapping, the phone door) rather than a literal `track("…")` call.
