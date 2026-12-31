# host/dark_army_menubar/preferences.py
"""Persistent preferences for the Dark Army menubar app.

Removed keys still on disk are kept by ``save_preferences`` and ignored by
every reader.

``save_preferences`` never replaces a file it cannot read: a damaged,
unreadable or non-object file is copied aside as ``preferences.json.corrupt-
<stamp>``, left where it is, and the change is refused (returns ``False``).
Each save first keeps the file's previous bytes as ``preferences.json.prev``,
unless the file shrank by more than ``SHRINK_WARN_KEYS`` keys against it, in
which case the good copy is kept and a warning is logged
(``docs/backups.md``, *The settings file's own copies*). Each launch compares
the file with that copy by the same rule (``check_shrink_at_launch``).
"""

import hashlib
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import NamedTuple, Optional

from dark_army_daemon import paths
from dark_army_daemon.paths import (PREFS_PATH, PREFS_SHRINK_WARNED_PATH,
                                    STATE_DIR, ensure_state_dir)

logger = logging.getLogger("dark-army.menubar")

DEFAULTS = {
    # How long a session may go without an event before the daemon evicts
    # it — the one value the daemon reads at startup.
    "session_timeout": 300,
    # Where the board is kept (offsite.py, docs/backups.md, *The off-machine
    # copy*): "local" (this Mac only) or "remote" (a Postgres database is
    # the source of truth; the connection string lives in offsite.env,
    # never here). Chosen on the first-run checklist or in Settings.
    "board_source": "local",
    # Dark Army naming a session Claude Code no longer names (session_title.py).
    # The ⋯ row is gone; the key stays so a stored false still wins — this
    # is the one preference that sends transcript-derived text off the
    # machine, and an upgrade must not re-enable it behind somebody's back.
    "session_title": True,
    "notification_sound": True,
    # Product analytics (docs/analytics.md): anonymous usage events to the
    # person's own PostHog project. On by default because nothing is sent
    # until they write a key into ~/.dark-army/analytics.json themselves;
    # the Settings switch turns it off and drops anything queued.
    "analytics_enabled": True,
    # The daily analytics review (docs/analytics.md, *The daily review*): once
    # a day Lead Agents reads the usage numbers and files up to three Prep
    # cards per project. On by default because the person asked for a daily
    # review, and it does nothing until they have written read credentials
    # (`personal_api_key`) into ~/.dark-army/analytics.json themselves and
    # opened Lead Agents; it never runs while `analytics_enabled` is off,
    # and it can only produce capped, deduplicated Prep cards, which run
    # nothing. Never renamed. Desk-only, so not on `PHONE_PREFERENCES`.
    "analytics_review_enabled": True,
    # macOS banners for alerts that have earned an interruption. On by default
    # like the chime, and safe to default on where the AI-title preference below
    # is not: macOS asks its own permission question before a single banner
    # appears, so the user gets the last word whatever this says.
    "notification_banners": True,
    # Dark Army's channel: the MCP server that lets the daemon put a line in front of
    # a running session, and relay its permission prompts back out — and the
    # server every session's board tools come from. Off here so an upgrade
    # never opts an existing install in behind its back; a fresh install is
    # opted in by `first_run.FIRST_RUN_PREFERENCES`, because without the
    # registration no session can file or attach a card.
    "channel_enabled": False,
    # Reply by typing: deliver the panel's and the phone's free-text reply by
    # typing onto the session's own input line in its Dark Army terminal or
    # Terminal window, so a session does not have to be *started* with the
    # channel command to be answered. The channel stays the fallback. Off for the MVP so
    # a default install behaves byte-for-byte as it did before the switch
    # existed — it is a parallel option to prove, not yet the migration.
    "typed_reply": False,
    # Off here on purpose, and *not* the value a new user gets: a fresh install
    # writes it on (see first_run.py), while an existing one that never touched
    # the row keeps it off — flipping this default would opt them in behind their
    # back, and it is the only preference that sends transcript-derived text off
    # the machine. Until it is on, the Product tab groups by project.
    #
    # Run `/compact` at a session that is out of context instead of raising a
    # banner asking a person to type it (autocompact.py). Safe to default on
    # even though it *writes into* a session, because it can only reach one
    # sitting in a terminal Dark Army can type into (its own pty, or
    # Terminal.app) — a session anywhere else, a hand-started VS Code one
    # included, is never touched, and the banner arrives exactly as it
    # always did.
    "auto_compact": True,
    # Type `continue` at a session stopped by its usage limit once the window
    # has reset (limit_resume.py). On by default for autocompact's reason: it
    # can only reach a session whose terminal Dark Army can type into, it
    # waits for the reset the harness itself named, and it gives up after a
    # few tries — the session then waits for its person as it always did.
    "limit_resume": True,
    # The Chief Agent may have Dark Army rebuilt and restarted once meaningful
    # work is merged (daemon_rebuild.py). On by default: the person said yes;
    # only they can change it.
    "chief_rebuilds": True,
    # A Lead may plan, make and commit a small change on main in one run
    # (daemon_fast_track.py). Off by default: only the person turns it on.
    "fast_track": False,
    # The Delivery Agent may put its own checked repairs on main
    # (daemon_factory_fix.py). Off by default: only the person turns it on.
    "factory_fixes": False,
    # A deploy whose GitHub check goes red repairs and pushes by itself
    # (`docs/deploy.md`); off, it asks whoever pressed Deploy.
    "deploy_repairs": False,
    # Learned command facts (repo_facts.py): a spelling that failed "not found"
    # and then a working variant, seen in three separate sessions, is told to
    # new sessions in that project at their start. Only the commands agents
    # typed are kept, never their output.
    "repo_facts_enabled": True,
    # Mark a session that runs the same failing call three times in one
    # turn (stuck_turn.py): a warning on its row and an amber run-health line.
    # Read-only; nothing is sent to the session.
    "stuck_turn_enabled": True,
    # Suggest turning off a tool server a project stopped using
    # (tool_usage.py): one Prep card a day per project, never the same server
    # twice, and Dark Army never changes any settings itself.
    "tool_suggestions_enabled": True,
    # Send a stuck session one fixed sentence through Dark Army's session
    # channel, once a turn, after a cheap model is fairly sure it is looping.
    # **Off until the person turns it on**; it reaches only sessions started
    # with the channel.
    "stuck_nudge_enabled": False,
    # Scheduled maintenance (maintenance.py, docs/maintenance-runs.md): a
    # nightly docs check, a read-only survey of leftover work folders and
    # Crew check (it grades yesterday's card runs against the crew's briefs).
    # **Off until the person turns it on** and deliberately not in
    # FIRST_RUN_PREFERENCES: a schedule they switched on is the standing
    # gesture that lets these chores start themselves. The per-chore keys
    # are on, under that master switch, except `maintenance_crew` and
    # `maintenance_full_tests`, which are **off even under it**: one spends
    # more of the allowance, the other half an hour of the Mac, and an
    # upgrade must not start either where maintenance is already on. The hour is the
    # night window's start, local time (00 to 06).
    "maintenance_enabled": False,
    "maintenance_hour": 3,
    "maintenance_docs": True,
    "maintenance_sweep": True,
    "maintenance_crew": False,
    "maintenance_full_tests": False,
    # Whether Dark Army may *start* a session from the Kanban board (dispatch.py).
    # On by default, and the argument for that is the arm-then-confirm: a card
    # only ever launches because somebody pressed Start twice on a card they
    # were looking at, in a project Dark Army recognises. A switch defaulted off would
    # make the board's central verb look broken on a fresh install, for a gate
    # the button already has.
    #
    # What turning it off costs is exactly one thing: the board becomes a list.
    # Writing, editing, moving and finishing cards all still work, and Start is
    # *absent* from every card rather than present and inert — `dispatch_enabled`
    # rides in the board snapshot for that reason. It is here for anyone who
    # wants Dark Army to go on only watching, which is what it did for its whole life
    # before this.
    #
    # **The upgrade path was considered, and it is the harder case.** A default
    # is not only a fresh-install choice: a `DEFAULTS` entry reaches back over
    # every existing preferences file that has no key for it, so shipping this
    # on opts every current user into "Dark Army may spawn processes" without being
    # asked — the exact reach-back `first_run.py` exists to avoid for the boxes
    # it ticks. It is accepted here because the *preference is not the gate*.
    # The gate is the armed-then-confirmed Start button, which no upgrade can
    # press; an upgraded user with no board has no cards, and a card cannot
    # start itself: the queue's drain is the one thing that reaches
    # `dispatch.spawn` without a fresh press, and nothing enters that queue
    # without a person having pressed Start on that specific card. What the default actually grants is a visible
    # button on a surface that did not exist before the upgrade, which is a
    # different thing from a capability switched on behind somebody's back.
    "board_dispatch": True,
    # Whether a card Dark Army starts runs on a terminal **Dark Army itself owns** — a
    # pty the daemon opened, drawn in the panel and streamed to the phone —
    # (the only choice besides Terminal.app now: the VS Code launcher is
    # removed). Legacy tick, never renamed: `_set_board_launcher` writes it
    # true so an older build reads a consistent answer, and a stored false
    # (the old "editor") reads as the own terminal.
    "board_own_terminal": False,
    # Where a started card's terminal opens: "own" (Dark Army's panel) or
    # "terminal" (a plain macOS Terminal window) — `dispatch.LAUNCHERS`. A
    # stored "editor" (the removed VS Code launcher) reads as "own". `""` means "read `board_own_terminal`",
    # so an install that never chose, and an older build that only knows the
    # tick, both keep today's answer. `board_own_terminal` is never renamed:
    # `_set_board_launcher` writes both, `board_own_terminal` true.
    "board_launcher": "",
    # Whether Dark Army starts the head of a project's queue by itself when the
    # files it declares come free. **On**, and the argument is narrower than
    # "automation is convenient": nothing is ever in a queue without a person
    # having pressed Start on that specific card or dropped it into In
    # progress, so the drain only ever finishes a gesture already made.
    # Defaulted off, the queue becomes a parking lot where cards a person
    # explicitly started silently never start — the board asserting an intent
    # nobody is serving. Off removes the drain and nothing else: cards still
    # queue, order is still kept, and a press still starts one; a queued
    # card's own wording changes to say so, because a card must never promise
    # an action Dark Army will not take. `board_dispatch` above still removes the
    # whole capability, this switch included.
    "board_autostart": True,
    # Group Prep and Backlog cards into named epics by themselves, a couple of
    # minutes after new cards arrive and twice a day (`docs/epics.md`). Off
    # stops those two; the Settings "Regroup now" press still works.
    "board_epics": True,
    # Where Lead Agents makes a new project (`dark_army_create_project`).
    # Empty means "the parent folder holding the most enrolled projects",
    # worked out by the daemon each time (`new_project.resolve_projects_folder`).
    "projects_folder": "",
    # How many agents may be working at once in any one project — the whole
    # waiting rule, as of 24 Aug 2026. A *slot* is a card of that project an
    # assistant is actually working (`board_queue.holds`: Done holds nothing,
    # a hand-check flag holds nothing, a `live` card whose session Dark Army can no
    # longer hear holds nothing). A press on a card whose project has no free
    # slot queues it; the drain starts it when one frees.
    #
    # **1, and the default is the point.** At 1 a project runs one agent at a
    # time, which is what an upgrade should keep doing until somebody turns
    # the dial — a default above 1 would reach back over every existing
    # preferences file and let two agents into one tree without being asked.
    # The one place 1 is *stricter* than the file gate it replaces: two cards
    # whose plans declared disjoint file tables could run together, and now
    # the second waits.
    #
    # **Raising it accepts two agents in one tree**, including the same file,
    # with nothing mitigating it — that is the trade the file gate used to
    # make the other way, and it was replaced deliberately rather than kept
    # as a quiet extra condition. Clamped to 1..8 by the daemon's own setter,
    # so a hand-edited 50 runs at 8 and the panel's readout never shows a
    # number Dark Army is not obeying.
    "board_parallel": 1,
    # And which projects say otherwise: `{canonical project root: int}`, the
    # per-project override map over `board_parallel` above. An absent root
    # means the shared default; the values are clamped to 1..8 by the
    # daemon's own setter, for `board_parallel`'s stated reason (one bound,
    # not two that can drift). Additive and downgrade-safe: an older build
    # never reads the key and `save_preferences`' read-modify-write keeps it.
    "board_parallel_by_root": {},
    # The load ceiling (`dark_army_daemon/fleet_load.py`): while Dark Army's
    # own processes — every session it knows a pid for, their children, and
    # the app itself — use at least this percent of the processor or the
    # memory, no further card starts while one is running. 0 is off. Clamped
    # to 10..95 by the daemon's own setter (one bound). Additive and
    # downgrade-safe: an older build never reads the key.
    "board_load_ceiling": 50,
    # The assistant a card that names none is given, and the one the new-card
    # composer opens on (Settings → Board → Default assistant). Claude by
    # default; the daemon's setter reads anything it cannot launch as Claude.
    # A new key, never renamed: an older build ignores it.
    "default_tool": "claude",
    # Dark Army's own small helpers (naming sessions, scoring a card's
    # importance, grouping cards, drafting with Prepare) run on the local
    # model: `""` is Claude (the default), else a local choice
    # `local:<ollama tag>` (`docs/local-model.md`). The daemon reads one it
    # cannot serve as Claude. A new key, never renamed: an older build ignores
    # it.
    "helpers_local_model": "",
    # Comm's + may offer a new Lead Agents conversation on the local
    # model (`docs/local-model.md`, *Lead Agents on the local model*). Off
    # by default; the chosen model is `local:<ollama tag>`, `""` meaning the
    # daemon's suggestion. New keys, never renamed: an older build ignores
    # them.
    "mission_local_enabled": False,
    "mission_local_model": "",
    # The model router (`docs/local-model.md`, *The model router*): the
    # Settings switch (off until turned on) and the model names typed when
    # the router lists none. New keys, never renamed: an older build ignores
    # them. The client key is never a preference; it is a private file.
    "model_router_enabled": False,
    "model_router_models": [],
    # Split traffic (`docs/local-model.md`, *Split traffic*): `off` (the
    # default, everything on Anthropic), `background` or `helpers`, and the
    # Ollama tag it runs on (`""` is the default). New keys, never renamed: an
    # older build ignores them.
    "local_split_mode": "off",
    "local_split_model": "",
    # How many times a deploy's watch of the GitHub checks its push started
    # (and Dark Army's own TestFlight step) re-runs a run no runner picked
    # up (`deploys.rerun_rule`). 0 is off; clamped to 0..3 by the daemon's
    # setter. Additive and downgrade-safe: an older build never reads it.
    "deploy_ci_reruns": 2,
    # How many big test runs may go side by side on this Mac, 1 or 2
    # (Settings → Board; `tools/suite_lock.py` reads this file at every look,
    # so a change counts for the next run). Anything else reads as 1. An
    # older build never reads it. **Never renamed.**
    "suite_parallel": 2,
    # Card isolation, per project (`docs/card-worktrees.md`): `{canonical
    # project root: false}`. On by default for every git project — a Start
    # works on its own branch in its own `.worktrees/` folder — so only the
    # projects that switched it **off** are stored, and switching it back on
    # removes the row. Additive and downgrade-safe: an older build never
    # reads the key and `save_preferences`' read-modify-write keeps it.
    # **Never renamed.**
    "board_isolation_by_root": {},
    # Quiet projects (`docs/session-state-contract.md`, *Alerts*):
    # `{canonical project root: True}`. A quiet project's agents chime
    # nothing, post no banner and buzz no phone, but still land in Needs you
    # and still count on the strip and the Dock. Only quiet projects are
    # stored; switching sound back on removes the row. Additive and
    # downgrade-safe: an older build never reads the key and
    # `save_preferences`' read-modify-write keeps it. **Never renamed.**
    "alerts_quiet_by_root": {},
    # Which projects let their agents open a GitHub issue without the
    # person's press (`docs/agent-issues.md`): `{canonical project root:
    # True}`. Absent means off, and a public repository waits for the person
    # even when it is on. Only `True` is stored; switching off removes the
    # row. Additive and downgrade-safe. **Never renamed.**
    "agent_issues_by_root": {},
    # Where each project deploys to, and whether that remote is public
    # (`docs/deploy.md`): `{canonical project root: {"remote": <git remote
    # name or URL>, "public": bool}}`. Either key may be absent — no remote
    # means the branch's own upstream, no `public` means "not said", which
    # the security check treats as public. Cleaned by
    # `deploys.clean_settings` at the daemon. Additive and downgrade-safe.
    # **Never renamed.**
    "deploy_remote_by_root": {},
    # Which model each agent and helper runs on, per assistant:
    # `{provider: {slot: model}}` over `agent_models.PROVIDERS` × `SLOTS`
    # (`main` plus the seven roles). An absent provider or slot means the
    # shipped value (`agent_models.SHIPPED`); `""` means Default — no
    # `--model` flag on the argv and no `model:` line in the brief — and is
    # an explicit choice, never read as absent. Values are validated at the
    # setter (`_set_agent_model`, against `agent_models.allowed`) and again
    # by the daemon's `_agent_model_for` on the way out, so a hand-edited
    # name Dark Army does not know is unset rather than launched. Additive
    # and downgrade-safe: an older build never reads the key and
    # `save_preferences`' read-modify-write keeps it. **Never renamed.**
    "agent_models": {},
    # And which projects say otherwise: `{root: {provider: {slot: model}}}`,
    # the per-project override map over `agent_models`. A missing slot
    # inherits the machine-wide value; `"inherit"` on the wire removes the
    # entry rather than being stored. Same validation, same downgrade
    # safety, same rule about the name.
    "agent_models_by_root": {},
    # The reasoning effort beside each model, as two further keys — never a
    # sub-key of the model tables, which an older build reads with their own
    # meaning. `agent_efforts` is `{provider: {slot: level}}` and
    # `agent_efforts_by_root` `{root: {provider: {slot: level}}}`, with the
    # model keys' rules: an absent slot means the shipped level
    # (`agent_models.SHIPPED_EFFORTS`), `""` is Default (no flag, no brief
    # line), `"inherit"` on the wire removes an override. Validated at
    # `_set_agent_effort` against the slot's resolved model and again by the
    # daemon's `_agent_effort_for`. Additive and downgrade-safe; **never
    # renamed.**
    "agent_efforts": {},
    "agent_efforts_by_root": {},
    # Which version of the approved model-per-role table
    # (`agent_models.ROLE_TABLE_VERSION`) the one-time reset of the machine-wide
    # Claude row has run for. 0 = never; the menu-bar app drops the stored
    # Claude cells once, stamps this, and a later Settings press wins as
    # before. An older build ignores it. **Never renamed.**
    "agent_models_role_table": 0,
    # The panel's size as a percent of the design (100/125/150/175). **100**,
    # because an upgrade must change nothing on screen. The offered steps live
    # in the panel's `PanelScale`; this file only stores the number. The key
    # is never renamed. An out-of-range stored value is drawn at 100 rather
    # than refused — one resolution seam, in the panel.
    "panel_scale": 100,
    # The Matrix-style "cyber" cursor in the panel's hosted terminal. **On** by
    # default. A panel-only look: the pane reads it off the context push, the
    # daemon never reads it. The key is never
    # renamed: a rename reads as absent and resets the switch.
    "cyber_cursor": True,
    # The opaque look from before Liquid Glass (Settings > General > Classic
    # look). **Off** by default. A panel-only look: the panel reads it off the
    # context push, the daemon never reads it. The key is never renamed.
    "classic_look": False,
    # *Always dark* for the new look (the New look window's switch): the Mac's
    # own light mode is ignored. **Off** by default. A panel-only look, the
    # daemon never reads it. The key is never renamed.
    "always_dark": False,
    # Whether the panel draws hosted terminals — Comm's Lead Agents and
    # every agent's Terminal tab — as a chat (Settings ▸ General ▸ Hosted
    # terminal ▸ Terminals as a chat) or as the raw terminal. **On** by default. A panel-only look: the pane reads it off the
    # context push, the daemon never reads it, and the phone always draws the
    # chat. The key is never renamed.
    "comm_chat": True,
    # Whether the panel's board draws one line per card (Settings ▸ Board ▸
    # Show the board as lines) or columns of cards. **Off** by default. A panel-only
    # look: the board reads it off the context push and the daemon never
    # reads it. The key is never renamed.
    "board_compact": False,
    # Whether Prep and Backlog are drawn in epic boxes (Settings ▸ Board ▸ Show
    # cards in epics, and the board's View menu). On by default. A view only:
    # no card or epic is changed by it, and `board_epics` (which makes epics)
    # is a different switch. The panel reads it off the context push, the phone
    # off the board snapshot. The key is never renamed.
    "board_show_epics": True,
    # How the cards stand inside each column (`daemon_board.BOARD_SORTS`), and
    # whether that order is turned round. A view only.
    "board_sort": "score",
    "board_sort_turned": False,
    # Whether the phone's Magpie tile works (Magpie must also be installed).
    "magpie_enabled": True,
    # Whether a card arriving in Done disposes the session's terminal tab.
    # Only the toggle ever writes this key, so every stored value is a
    # deliberate press and sticks.
    "board_close_terminal": True,
    # Bind `/api/state` on 0.0.0.0:19875 so a paired phone on the same Wi-Fi
    # can read the fleet and the board. **Off** by default: this is the first
    # time Dark Army's data leaves loopback, and the per-device token is the entire
    # boundary on that socket. Off means nothing on the network can reach Dark Army
    # at all, which is today's behaviour. A switch that opens a LAN door is
    # not a thing an upgrade should flip on behind somebody's back.
    "lan_access": False,
    # Whether the paired phone keeps working *away* from home, through the
    # sealed mailbox the daemon polls (relay.py / relay_client.py). **Off**
    # by default and a second key deliberately — the one above means "bind
    # 19875 on the LAN", and reusing it would silently turn on an internet
    # path for everyone who already had LAN on. New reach = new consent.
    "remote_access": False,
    # Whether the Mac also holds one live socket per paired phone to the
    # socket relay (the relay socket module and the socket relay folder)
    # beside the mailbox — the away link's fast lane, a trial. **Off** by
    # default, its own key and never renamed: inert without `remote_access`
    # (the socket is started only while both are on) and without a socket
    # address, and the mailbox stays the fallback whatever this says. New
    # reach = new consent.
    "relay_ws": False,
    # Buzz the paired phone (APNs, through the relay's push route) at the
    # moments a Mac banner is raised. On by default because it is inert
    # until three other consents exist — `remote_access` on, a phone paired
    # while it was on, and that phone allowing notifications — each of which
    # is a deliberate act; this key exists so the buzzes can be switched off
    # *without* tearing any of that down. A new key, never a rename.
    "phone_push": True,
    # The battery level (percent) at or below which the paired phone is
    # buzzed once per discharge while the Mac is on battery. `0` is off. A new
    # key, never renamed; an older build ignores it.
    "battery_buzz_percent": 0,
    # The dictation hotkey MacWhisper is bound to, recorded once. Empty means
    # none has been recorded, which is also what an older build writes back.
    # Stored as {key_code, modifiers, label} when a shortcut is recorded; an
    # empty dict is "no shortcut", not a wildcard.
    "dictation_shortcut": {},
    # Hold-to-talk from any app (`docs/comm-composer.md`, *Hold to talk from any
    # app*). Off until a person turns it on; the key defaults to Control-Option-
    # Space (NSEvent control 1<<18 + option 1<<19). New keys, never renamed;
    # an older build ignores them, and a malformed `talk_shortcut` reads as
    # this default. Not `dictation_shortcut`: that one is MacWhisper's.
    "talk_enabled": False,
    "talk_shortcut": {"key_code": 49, "modifiers": 786432, "label": "⌃⌥Space"},
    # Whether the global talk key goes to the Chief Agent (on, the default
    # from 21 Dec 2026) or to Lead Agents. New key, read as `is not False`;
    # an older build ignores it.
    "talk_to_chief": True,
    # Which Claude account the sessions Dark Army opens run on
    # (`docs/launch-accounts.md`). **Off** by default — while off nothing
    # changes and every launch is Main. `launch_accounts` is the person's
    # extra accounts, `[{id, label, config_dir, managed}]` in their order,
    # written by the menu-bar app alone after `launch_accounts.normalise`;
    # the folder paths live here and on the panel's stdin, never anywhere a
    # phone can read. `launch_account_choice` is "Sessions start on": `auto`,
    # `main` or an account id. New keys, never renamed; an older build
    # ignores all three and launches on Main.
    "launch_accounts_enabled": False,
    "launch_accounts": [],
    "launch_account_choice": "auto",
    # The two limits Automatic moves on at (and a hand-off triggers on), each
    # from a closed list (`launch_accounts.FIVE_HOUR_CHOICES` /
    # `SEVEN_DAY_CHOICES`), and the opt-in switch that hands a running
    # session to another account at its limit (`account_handoff.py`). New
    # keys; an older build ignores all three.
    "launch_account_five_hour_percent": 90,
    "launch_account_seven_day_percent": 97,
    "account_handoff_enabled": False,
    # Move the Chief Agent and Lead Agents before their account's limit. A
    # new key, never renamed; an older build ignores it.
    "account_early_move_enabled": True,
    # "Helpers use" (`docs/launch-accounts.md`, *Helpers on another account*):
    # which registered account the agents' shunt helper runs on, `main` (no
    # override) or an account id. A new key, never renamed; an older build
    # ignores it.
    "helper_account_choice": "main",
}


def _clean_launch_accounts(result: dict) -> None:
    """A malformed account list reads `[]`; an unknown choice reads `auto`,
    and a choice naming an account that is gone reads `main`."""
    from dark_army_daemon import launch_accounts
    raw = result.get("launch_accounts")
    accounts = (launch_accounts.normalise(raw, Path.home())
                if isinstance(raw, list) else [])
    result["launch_accounts"] = accounts
    result["launch_account_choice"] = launch_accounts.normalise_choice(
        result.get("launch_account_choice"), accounts)
    result["launch_accounts_enabled"] = (
        result.get("launch_accounts_enabled") is True)
    result["launch_account_five_hour_percent"] = (
        launch_accounts.normalise_threshold(
            result.get("launch_account_five_hour_percent"),
            launch_accounts.FIVE_HOUR_CHOICES, 90))
    result["launch_account_seven_day_percent"] = (
        launch_accounts.normalise_threshold(
            result.get("launch_account_seven_day_percent"),
            launch_accounts.SEVEN_DAY_CHOICES, 97))
    result["account_handoff_enabled"] = (
        result.get("account_handoff_enabled") is True)
    result["account_early_move_enabled"] = (
        result.get("account_early_move_enabled") is not False)
    result["helper_account_choice"] = launch_accounts.normalise_helper_choice(
        result.get("helper_account_choice"), accounts)


def load_preferences(path: Path = PREFS_PATH) -> dict:
    """Load preferences from disk, merged with defaults for missing keys."""
    if path.parent == STATE_DIR:
        ensure_state_dir()
    result = dict(DEFAULTS)
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        # A file holding valid JSON that is not an object (a list, a string)
        # would raise out of `update` and take the whole launch down with it.
        if isinstance(stored, dict):
            result.update(stored)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    _clean_launch_accounts(result)
    return result


SHRINK_WARN_KEYS = 3

_guard_reporter = None
# Incidents already reported this run, so one damaged file or one wipe is
# counted once, not again on every later save that meets the same state.
_reported = set()


def set_guard_reporter(fn) -> None:
    """Register ``fn(guard, keys_dropped)``, called once per incident a run."""
    global _guard_reporter
    _guard_reporter = fn
    _reported.clear()


def _report(guard: str, keys_dropped: int, path: Path, evidence: bytes) -> None:
    fn = _guard_reporter
    if fn is None:
        return
    incident = (str(path), guard, hashlib.sha256(evidence).hexdigest())
    if incident in _reported:
        return
    _reported.add(incident)
    try:
        fn(guard, keys_dropped)
    except Exception:  # a reporter must never break a save
        logger.debug("preferences guard reporter failed", exc_info=True)


def _read_existing(path: Path):
    """Classify the file: (kind, stored dict or None, raw bytes or None)."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return "missing", {}, None
    except OSError:
        return "unreadable", None, None
    try:
        stored = json.loads(raw.decode("utf-8"))
    except ValueError:  # JSONDecodeError and UnicodeDecodeError
        return "damaged", None, raw
    if not isinstance(stored, dict):
        return "not_an_object", None, raw
    return "ok", stored, raw


def _write_private_copy(dest: Path, data: bytes) -> None:
    """Atomic 0600 write of ``data`` to ``dest`` (mkstemp sibling, fsync, replace)."""
    fd, tmp_name = tempfile.mkstemp(dir=str(dest.parent),
                                    prefix=dest.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, dest)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _copy_aside(path: Path, raw: bytes):
    """Keep a dated byte copy of a damaged file; the original stays put.

    Returns the copy's name, or None when it could not be made. An existing
    ``.corrupt-*`` sibling with identical bytes is reused.
    """
    try:
        for sibling in path.parent.glob(path.name + ".corrupt-*"):
            try:
                if sibling.read_bytes() == raw:
                    return sibling.name
            except OSError:
                continue
        dest = path.with_name(
            f"{path.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
        _write_private_copy(dest, raw)
        return dest.name
    except OSError:
        logger.warning("preferences: could not copy %s aside", path.name,
                       exc_info=True)
        return None


def save_preferences(path: Path = PREFS_PATH, updates: dict = None) -> bool:
    """Read-modify-write: load existing, merge updates, save back.

    Returns True when the file was written, False when the change was refused
    because the existing file could not be read as an object.
    """
    if updates is None:
        updates = {}
    path = Path(path)
    paths.refuse_real_state(path)
    if path.parent == STATE_DIR:
        ensure_state_dir()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
    kind, existing, raw = _read_existing(path)
    if existing is None:
        copied = _copy_aside(path, raw) if raw is not None else None
        logger.warning(
            "preferences: refused to save %s (%s); the file was left as it "
            "is%s", sorted(updates), kind,
            f"; a copy is {copied}" if copied else "")
        _report("refused_" + kind, 0, path, raw or b"")
        return False
    prev = path.with_name(path.name + ".prev")
    prev_keys = None
    prev_raw = b""
    try:
        prev_raw = prev.read_bytes()
        parsed = json.loads(prev_raw.decode("utf-8"))
        if isinstance(parsed, dict):
            prev_keys = set(parsed)
    except (OSError, ValueError):
        pass
    keep_prev = False
    if prev_keys is not None:
        dropped = len(prev_keys - set(existing))
        if dropped > SHRINK_WARN_KEYS:
            keep_prev = True
            logger.warning(
                "preferences: %s holds %d keys where its last-good copy "
                "holds %d; the copy is kept", path.name, len(existing),
                len(prev_keys))
            _report("shrank", dropped, path, prev_raw)
    if raw is not None and not keep_prev:
        try:
            _write_private_copy(prev, raw)
        except OSError:
            logger.warning("preferences: could not write %s", prev.name,
                           exc_info=True)
    existing.update(updates)
    # Write-then-rename. A truncating write that dies partway leaves an
    # unparseable file, and the loader above treats that exactly like a missing
    # one — so a crash mid-save silently resets every preference, including the
    # opt-outs `first_run` promises never to re-tick. A unique `mkstemp`
    # sibling rather than a fixed `.tmp` name: two writers racing on one fixed
    # temp path can interleave and rename each other's half-written file.
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent),
                                    prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(existing, indent=2) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return True


class ShrinkFinding(NamedTuple):
    """What a launch found when it compared the settings with their last-good copy."""
    reason: str          # "shrank" | "unreadable"
    live_keys: int
    prev_keys: int
    dropped: int
    prev_sha256: str
    already_warned: bool


def check_shrink_at_launch(path: Path = PREFS_PATH, prev_path: Path = None,
                           warned_path: Path = PREFS_SHRINK_WARNED_PATH
                           ) -> Optional[ShrinkFinding]:
    """Compare the settings file with ``.prev``; a finding when it has shrunk
    by more than ``SHRINK_WARN_KEYS`` keys, or cannot be read. Never raises."""
    try:
        if prev_path is None:
            prev_path = path.with_name(path.name + ".prev")
        try:
            prev_bytes = prev_path.read_bytes()
            prev = json.loads(prev_bytes.decode("utf-8"))
        except (OSError, ValueError):
            logger.debug("preferences: no last-good copy to compare with")
            return None
        if not isinstance(prev, dict):
            logger.debug("preferences: last-good copy is not an object")
            return None
        kind, live, _raw = _read_existing(path)
        if kind == "ok":
            reason, live_keys = "shrank", len(live)
            dropped = len(set(prev) - set(live))
            tripped = dropped > SHRINK_WARN_KEYS
        elif kind == "missing":
            reason, live_keys, dropped = "shrank", 0, len(prev)
            tripped = dropped > SHRINK_WARN_KEYS
        else:
            reason, live_keys, dropped = "unreadable", 0, len(prev)
            tripped = len(prev) >= 1
        if not tripped:
            try:
                warned_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("preferences: could not forget %s",
                               warned_path.name, exc_info=True)
            return None
        digest = hashlib.sha256(prev_bytes).hexdigest()
        already = False
        try:
            memory = json.loads(warned_path.read_text(encoding="utf-8"))
            already = isinstance(memory, dict) and memory.get(
                "prev_sha256") == digest
        except (OSError, ValueError):
            pass
        return ShrinkFinding(reason, live_keys, len(prev), dropped, digest,
                             already)
    except Exception:
        logger.warning("preferences: the launch check failed", exc_info=True)
        return None


def remember_shrink_warned(finding: ShrinkFinding,
                           warned_path: Path = None) -> None:
    """Remember which last-good copy was warned about. Never raises."""
    if warned_path is None:
        warned_path = PREFS_SHRINK_WARNED_PATH
    try:
        paths.atomic_write_json(
            warned_path, {"prev_sha256": finding.prev_sha256,
                          "reason": finding.reason,
                          "warned_at": int(time.time())}, mode=0o600)
    except OSError:
        logger.warning("preferences: could not write %s", warned_path.name,
                       exc_info=True)


def keys_dropped_bucket(n: int) -> str:
    """A rough size of the loss, for the anonymous count."""
    if n >= 20:
        return "20_plus"
    if n >= 10:
        return "10_19"
    if n >= 4:
        return "4_9"
    return "under_4"
