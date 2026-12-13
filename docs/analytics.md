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
  `REMOTE_ACTIONS` (`test_analytics.py`). The daemon passes on only an event
  whose **name and every value** are on `panel_analytics.PANEL_EVENTS`
  (`admit`): an unlisted name answers `queued: false` and is never queued, an
  unlisted property or a value outside its set is dropped, and
  `analytics.clean_props` runs after as a second net. A project slug or a
  branch name would pass `clean_props` alone, so the allow-list is the
  boundary. **A new panel event adds its row to `PANEL_EVENTS` in the same
  change**, or it is dropped without a sound (`test_panel_analytics.py` fails
  on a `track("…")` literal with no row). The usage notes
  (`PanelUsage.swift`: screens and their dwell, window shown and hidden, card
  and agent verbs by origin, shortcuts, the composer's end, Settings sections
  and switches, failures and reconnects) are measured when a view is left,
  never polled, and carry only enums, integers and bools; durations are whole
  seconds. **The hold.** The panel sends before the context push brings the
  desk token, and the daemon may be restarting, so `PanelAnalytics` keeps an
  event in memory (at most 100, at most an hour old, never persisted) while
  the token is empty or its post is refused or unanswered, and drains it when
  the token arrives or any post lands. A held event carries `age_ms`, which
  the daemon turns into the moment it happened (`panel_analytics.event_time`,
  `Analytics.track(..., at=)`).
- **The phone** never talks to PostHog and holds no key. Every sealed press
  is counted where it lands (`_track_phone_action` in `_sealed_run`) as
  `phone_action_sent` with the verb's name, the door (`phone_home` /
  `phone_away`) and the status. Its own use (screens, how the app was opened,
  failures, abandoned sheets) is kept on the phone as anonymous notes and sent
  to the Mac in a bundle of the sealed `analytics` kind; `phone_analytics.py`
  checks each against a closed allow-list (a phone can never pose as the Mac
  or the desk window), `Analytics.track(..., at=)` stamps its moment, and the
  platform is `ios`. Consent is the Mac's: off, the Mac answers and drops, and
  the snapshot's `devices.phone_analytics` bool tells the phone to stop
  collecting (`docs/transport-contract.md`, *The phone's usage rides a sealed
  kind*; `docs/phone-contract.md`).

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
