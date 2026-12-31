# host/dark_army_daemon/paths.py
"""Central state-directory paths for Dark Army.

All persistent state lives under ~/.dark-army. Until 22 Sep 2026 the folder was
``~/.bob-companion``, kept as a link (``docs/first-run-checklist.md``, *The
``~/.bob-companion`` link*).

``ensure_state_dir`` is the single seam every real read/write path funnels
through, which makes it the right place to narrow permissions: the directory is
0700 and the files that hold more than "Dark Army is installed" are 0600. They
were not — the directory was world-readable and ``history.db`` inside it was
0644, which put every project path, session title and cost on this machine
within reach of any other account on it.
"""

import contextlib
import contextvars
import json
import logging
import os
import pwd
import sys
import tempfile
import time
from pathlib import Path

logger = logging.getLogger("dark-army")


#: On while a picture is being drawn: the three ledgers (`enrollment`,
#: `devices`, `relay`) then answer from the parse they hold, without a `stat`.
_LEDGERS_HELD = contextvars.ContextVar("ledgers_held", default=False)


def ledgers_are_held() -> bool:
    return _LEDGERS_HELD.get()


@contextlib.contextmanager
def ledgers_held(on: bool = True):
    """Answer the ledgers from what is held in memory, for this block.

    For what is **drawn**, never for a gate: a held answer can be behind the
    file. One synchronous block, with no ``await``, no task and no timer
    inside — a task or a ``call_later`` copies the context and would keep the
    switch on after the block has ended. ``on=False`` reads afresh inside a
    held block.
    """
    token = _LEDGERS_HELD.set(bool(on))
    try:
        yield
    finally:
        _LEDGERS_HELD.reset(token)


def running_under_pytest() -> bool:
    """True inside a test run: ``pytest`` imported or ``PYTEST_CURRENT_TEST`` set."""
    return "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))


def real_state_dirs() -> tuple:
    """The real account's state folders, whatever ``$HOME`` says.

    Taken from the password database, so a test that monkeypatches ``HOME``
    cannot hide them. Resolved: ``~/.bob-companion`` is a link to
    ``~/.dark-army`` on a migrated Mac.
    """
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    return tuple((home / name).resolve()
                 for name in (".dark-army", ".bob-companion"))


#: Set to ``"1"`` for a test run's child processes and a measuring tool: they
#: may not write into the real state folder even without pytest imported.
STATE_FENCE_ENV = "DARK_ARMY_STATE_FENCE"


def state_fenced() -> bool:
    """True when this process must not write the real state folder. Never in
    the installed app, whatever environment it inherited."""
    if getattr(sys, "frozen", False):
        return False
    return running_under_pytest() or os.environ.get(STATE_FENCE_ENV) == "1"


def refuse_real_state(path) -> None:
    """Raise ``RuntimeError`` when a fenced process would write at or under one
    of `real_state_dirs`."""
    if not state_fenced():
        return
    resolved = Path(path).resolve()
    for real in real_state_dirs():
        if resolved == real or real in resolved.parents:
            raise RuntimeError(
                "refused a write into the real state folder from a test or "
                f"tool run: {resolved}")


def _home() -> Path:
    """Where state lives — the user's home, except under pytest.

    Every constant below is derived from this at import time, so a test that
    forgets to redirect one of them still cannot reach the running fleet's
    files. The panel learned the same lesson the expensive way: its draft store
    defaulted to the real folder, and a plain `swift test` filled the user's
    Drafts sheet with rows a test had typed. Per-file fixtures cover the paths
    somebody remembered; the default is what covers the rest.

    ``pytest`` is only ever importable inside a test run — the frozen py2app
    bundle does not ship it — so production always takes the home branch.
    """
    if running_under_pytest():
        return Path(tempfile.gettempdir()) / f"dark-army-tests-{os.getpid()}"
    return Path.home()


STATE_DIR = _home() / ".dark-army"

SESSIONS_PATH = STATE_DIR / "sessions.json"
PREFS_PATH = STATE_DIR / "preferences.json"
# The file as it stood before the last save (docs/backups.md, *The settings
# file's own copies*). Older builds ignore it.
PREFS_PREV_PATH = STATE_DIR / "preferences.json.prev"
# The launch shrink notice's memory: a digest of the settings' last-good copy
# it already warned about (docs/backups.md). An older build ignores it.
PREFS_SHRINK_WARNED_PATH = STATE_DIR / "preferences-shrink-warned.json"
PID_PATH = STATE_DIR / "daemon.pid"
LOCK_PATH = STATE_DIR / "daemon.lock"
# The PTY broker that outlives a Dark Army restart. The socket is how the
# new daemon reclaims live terminals; the pid file is how a stale socket
# is recognised. Neither holds a transcript — the grid stays in the
# broker's memory.
PTY_SOCK_PATH = STATE_DIR / "pty.sock"
PTY_PID_PATH = STATE_DIR / "pty.pid"
# Why the terminal keeper stopped (broker_stop.py), beside its pid file: times,
# pids, causes, terminal counts and a force-quit app's name. In
# `_PRIVATE_FILES`; a missing or damaged file reads as empty.
PTY_STOPS_PATH = STATE_DIR / "pty-stops.json"
# The hook door (`socket_server.SocketServer`): where the notify script, the
# status-line collector and the channel hand the daemon every hook message.
# A Unix socket rather than a loopback port, so only this account can open it
# — 0600 inside the 0700 state folder, and in `_PRIVATE_FILES` below so the
# re-check narrows it too. `docs/hook-door-contract.md`.
HOOK_SOCK_PATH = STATE_DIR / "hook.sock"
# Note: there is no daemon.log. The daemon logs to stderr, which the menu bar app
# captures into ~/Library/Logs/DarkArmy/dark-army.log.
NOTIFY_SCRIPT_PATH = STATE_DIR / "dark-army-notify"
# The /buildidea close-out script, installed machine-wide by the menu bar app on
# every launch (hooks.install_close_out_script) so a project's own copy can
# hand off to it and never go stale. 0755 like the notify script, so not in
# _PRIVATE_FILES.
CLOSE_OUT_SCRIPT_PATH = STATE_DIR / "dark-army-close-out"
STATUSLINE_SCRIPT_PATH = STATE_DIR / "dark-army-statusline"
# The shunt guard (hooks.SHUNT_SCRIPT): the PreToolUse hook that refuses a
# whole-file read over the delegation threshold and points the agent at the
# shunt skill instead. A second stdlib-only string installed beside the
# notify script, 0755 like it, so not in _PRIVATE_FILES.
SHUNT_SCRIPT_PATH = STATE_DIR / "dark-army-shunt"

# The Terminal app launcher (`terminal_app.py`, `hooks.LAUNCH_SCRIPT`): the
# helper a Terminal window runs, and the one-time spool it reads. The helper is
# executable (0755) like the notify script, so not in _PRIVATE_FILES; the spool
# folder is 0700 and each file in it 0600, restricted in `ensure_state_dir`.
LAUNCH_SCRIPT_PATH = STATE_DIR / "dark-army-launch"
LAUNCH_SPOOL_DIR = STATE_DIR / "launch"
# The channel server's copy (channel_install.CHANNEL_SCRIPT), named here so
# every helper the app installs into the state dir is listed in one place.
CHANNEL_SCRIPT_NAME = "dark-army-channel"
# One empty marker file per session id that the guard must leave alone
# (`.claude/skills/shunt/exempt.py on` writes it, `off` removes it): the
# reviewers' window. A directory, narrowed to 0700 in ensure_state_dir()
# like HOOK_PID_CACHE_DIR and **not** in _PRIVATE_FILES for the same reason.
SHUNT_EXEMPT_DIR = STATE_DIR / "shunt-exempt"
# The delegation ledger: one JSONL file per session id, appended 0600 by the
# shunt wrappers themselves and folded into the card's work record when the
# run ends (`work_record.read_shunt_ledger`). Paths, counts and a cost —
# never file content, a question or a spec. A directory, so 0700 like the
# two above.
SHUNT_LEDGER_DIR = STATE_DIR / "shunt"
# Durable history. Unlike sessions.json (overwritten wholesale with current
# state), this only ever grows — and it outlives the Claude Code transcripts it
# is partly derived from, which are pruned after about a month.
HISTORY_PATH = STATE_DIR / "history.db"
# The dashboard's last composed spend figure (spend_today.py), shown for the
# seconds after a start before the history store is open. Only a cache.
SPEND_LAST_PATH = STATE_DIR / 'spend-last.json'
# When each project's cards were last grouped into epics, and what that did
# (card_epics.RegroupLedger). Names project roots, so it is in _PRIVATE_FILES.
EPIC_REGROUP_PATH = STATE_DIR / 'epic-regroup.json'
# A standing loop's daily readings (loops.py): one number per project per
# local day, keyed by project root. Names project roots, so it is in
# _PRIVATE_FILES; a missing or damaged file reads as no reading at all, which
# holds a loop's filing (docs/standing-loops.md).
LOOP_READINGS_PATH = STATE_DIR / "loop-readings.json"
# Crew check's grades ledger (`crew_check.py`, docs/maintenance-runs.md): card
# ids, skill and brief digests and repo paths, so the private ring.
CREW_GRADES_PATH = STATE_DIR / "crew-grades.json"
# The own-terminal builder trial (`builder_trial.py`, docs/agents.md): session
# ids and card folder names, so the private ring. A missing or damaged file
# reads as a new trial.
BUILDER_TRIAL_PATH = STATE_DIR / "builder-trial.json"
# The local model's ledger (local_usage.py): one entry per local session and
# helper call, the figures the dashboard draws and the last speed test. Model
# names, token counts and card ids, so it is in _PRIVATE_FILES; a missing or
# damaged file reads empty (docs/local-model.md).
LOCAL_USAGE_PATH = STATE_DIR / "local-usage.json"
# The model router's client key (`docs/local-model.md`, *The model router*):
# `{"env": {"ANTHROPIC_AUTH_TOKEN": "<key>"}}`, handed to a router launch
# through `--settings <this path>` so the key never rides argv. A secret, so
# 0600 and in `_PRIVATE_FILES`; absent means no key.
ROUTER_SETTINGS_PATH = STATE_DIR / "router-settings.json"
# The Kanban board (board.py). Machine-local by decision — nothing is written
# into a user's repository — which makes this the second SQLite file here, and
# the second one to hold every project path on the machine plus the text of
# every instruction anybody queued.
BOARD_PATH = STATE_DIR / "board.db"
# Per-card copies of files somebody attached while writing a card. The panel
# writes each file 0600 into a staging folder here; the daemon re-checks
# containment at every use. Narrowed as a directory (0700) rather than a
# walk of every copy: files inside a 0700 tree are unreachable by other
# accounts whatever their own mode says.
ATTACHMENTS_DIR = STATE_DIR / "attachments"
# The hook handler's per-session memo of the pid walk's answer (one small JSON
# file per session, written 0600 by the script itself). A directory, so it is
# narrowed to 0700 in ensure_state_dir() like ATTACHMENTS_DIR and is **not** in
# _PRIVATE_FILES — that tuple chmods each name to 0600, which would make a
# directory unusable.
HOOK_PID_CACHE_DIR = STATE_DIR / "hook-pids"
# Names Dark Army minted for sessions Claude Code no longer names (session_title.py).
# Kept out of sessions.json deliberately: that file is overwritten with what is
# *live*, and a title outlives the session's liveness by the width of the
# "Recently finished" section.
TITLES_PATH = STATE_DIR / "titles.json"
# Needs you acknowledgements (inbox_ack.py). Hide-until-changed, not a
# dismiss and not an answer. Next to titles.json so a test daemon writes
# beside its own sessions.json.
INBOX_ACKS_PATH = STATE_DIR / "inbox-acks.json"
# Last Grok / Codex rate-limit figures the chips will stand behind when the
# live source has gone quiet. Percentages of an account, so 0600 with the rest.
USAGE_HOLD_PATH = STATE_DIR / "usage-last.json"
# A finished run's last run-health reading per card (run_health.py): the
# frozen line a card keeps after its session's tombstone has gone, and the
# yardstick the next run in that project is judged against. Card ids, roots
# and counts, so 0600 with titles.json (the name is spelled once, in the
# private ring below).
RUN_HEALTH_PATH = STATE_DIR / 'run-health.json'
# The Scouting page's private record (scouting.py): which scouted ideas the
# person deleted or turned into cards, keyed by report folder and idea id.
# Card ids and idea ids, so 0600 with titles.json. Not in the nightly backup:
# losing it only shows deleted ideas again.
SCOUTING_STATE_PATH = STATE_DIR / "scouting.json"
# The Scout Agent's own record (scout_agent.py): his sources, what he has seen, his days
# and the cards he ordered. Card ids, so 0600. Losing it repeats some reading
# and holds his unstarted cards for the person's press; it starts nothing.
SCOUT_AGENT_PATH = STATE_DIR / "scout-agent.json"
# Learned command facts (repo_facts.py): the commands agents typed, keyed by
# project root. The hint file is the confirmed subset keyed by the enrolment
# digest, which the hook script reads at SessionStart. Tool usage per
# project (tool_usage.py): roots and server names. All three are 0600.
REPO_FACTS_PATH = STATE_DIR / 'repo-facts.json'
REPO_FACTS_HINT_PATH = STATE_DIR / 'repo-facts-hint.json'
TOOL_USAGE_PATH = STATE_DIR / 'tool-usage.json'
# The fast tracks' record (daemon_fast_track.py, docs/fast-track.md): card
# ids, project roots and commit hashes, so it is in _PRIVATE_FILES. A missing
# or damaged file reads as none.
FAST_TRACKS_PATH = STATE_DIR / 'fast-tracks.json'
# The Delivery Agent's fixes and the hourly flow readings (daemon_factory.py,
# docs/delivery-lead.md): the checkout's root, commits and the fix's words, so
# it is in _PRIVATE_FILES. A missing or damaged file reads as none, which asks
# the person again and lands nothing more.
FACTORY_FIXES_PATH = STATE_DIR / 'factory-fixes.json'
# The raises of the test limits the person was asked for and said yes to
# (daemon_test_limits.py): card ids and branches, so private. A missing or
# damaged file reads as no yes.
TEST_LIMITS_PATH = STATE_DIR / 'test-limits.json'
# Review & merge in flight (daemon_board.py, `_save_review_merge_state`): the
# bound reviewer per card, a SHIP waiting to merge and a press waiting its
# turn, so a restart picks them up instead of offering the card again. Card
# ids, session ids and branch tips, so 0600 in the private ring below.
REVIEW_MERGE_STATE_PATH = STATE_DIR / 'review-merge.json'
# The merge-conflict trip (merge_trip.py, daemon_merge_trip.py): per project
# root, the last five merge verdicts and whether its automatic starts are
# paused (until a person's Resume, or until the cards that stopped have
# landed and stops are rare again). Roots and card ids, never a title, so 0600 in
# the private ring below; a missing or damaged file reads as nothing paused.
# Not in the nightly backup: losing it only forgets a pause.
MERGE_TRIP_PATH = STATE_DIR / 'merge-trip.json'
#: Quiet time (`docs/quiet-time.md`): the one record, and the hook's per-session
#: notes (who was paused, who has a pass).
QUIET_TIME_PATH = STATE_DIR / 'quiet-time.json'
QUIET_SESSIONS_DIR = STATE_DIR / 'quiet-sessions'
# The board's project strip (daemon_board.py, `set_board_project_shown`): the
# enrolled roots a person added with + and the ones they removed with ×, so the
# strip says what they chose across a restart. Project roots, so 0600 in the
# private ring below; a missing or damaged file reads as no choice at all.
BOARD_PROJECTS_PATH = STATE_DIR / 'board-projects.json'
# The board's Live group (live_cards.py, docs/deploy.md *Live*): card ids,
# titles and the moment each was first seen on the remote. Card titles, so
# 0600 in the private ring below; a missing or damaged file reads as empty.
LIVE_CARDS_PATH = STATE_DIR / 'live-cards.json'
# Versioned deploys (releases.py, docs/deploy.md *Versions*): each project's
# released versions with the notes the deploy run wrote. Project roots and
# release notes, so 0600 in the private ring below; damaged reads as empty.
RELEASES_PATH = STATE_DIR / 'releases.json'
# Lead Agents' identity (mission.py): the pty broker handle of the one
# standing lead terminal, the checkout it runs in and the last
# session id bound to it. A handle and a root are private facts, so 0600 in
# the ring below; read by an older daemon never, by a newer one with a
# default for every key.
MISSION_PATH = STATE_DIR / "mission.json"
# The Chief Agent's waiting hand-offs and the questions he has already been
# told of (`chief.py`'s `load_lines`, `daemon_chief.py`). It holds the Chief's
# own words for as long as they wait — session ids, tab ids, the messages
# themselves and digests of questions — so it is in `_PRIVATE_FILES`; a missing
# or damaged file reads as empty.
CHIEF_LINES_PATH = STATE_DIR / "chief-lines.json"
# The Chief Agent's Rebuild & restart (`chief_rebuild.py`): where the last
# press stands, so the process after a restart can say what became of it. The
# daemon alone writes it; it holds card titles, so it is in `_PRIVATE_FILES`;
# a missing or damaged file reads as empty and an older build ignores it.
CHIEF_REBUILD_PATH = STATE_DIR / "chief-rebuild.json"
# The person's question queue (`chief.py`'s `load_queue`, `daemon_chief.py`):
# the Chief Agent's Next and the Leads' closing questions waiting on an answer.
# It holds question words and session ids, so it is in `_PRIVATE_FILES`; a
# missing or damaged file reads as empty. A card's item is derived from the
# board and never written.
CHIEF_QUEUE_PATH = STATE_DIR / "chief-queue.json"
# The lasting numbers of /waiting (`waiting_numbers.py`): ids and numbers
# only, in `_PRIVATE_FILES`; its own file, so an older build that rewrites the
# queue cannot start the count over. Missing or damaged reads empty.
WAITING_NUMBERS_PATH = STATE_DIR / "waiting-numbers.json"
# A typed line not yet taken (typed_line.py): handles, times and salted
# digests, never the words; missing or damaged reads empty.
TYPED_LINES_PATH = STATE_DIR / "typed-lines.json"
# The last twenty links sent to Magpie (daemon_magpie.py): links, note titles
# and states, so it is in `_PRIVATE_FILES`; missing or damaged reads empty.
MAGPIE_SENDS_PATH = STATE_DIR / "magpie-sends.json"
# The last successful Rebuild & restart (rebuild_state.py): when it started and
# when it finished, written by the menu-bar app just before it restarts, so the
# fresh daemon can say the rebuild landed. It also holds the last phone press's
# one-time command token (so a replay after the restart is refused), so 0600 in
# `_PRIVATE_FILES` like the other files a token rides.
REBUILD_STAMP_PATH = STATE_DIR / "rebuild-stamp.json"
# Review runs (review_run.py, docs/review-runs.md): one record per run with its
# root and broker handle, so 0600 in the ring below (`review-runs.json`), and a
# folder per run (`review-runs/<id>/`) holding run.json, picks.json and the two
# files the assistant writes (findings.md, steps.md). A directory, 0700 like
# the shunt ledger. Nothing under a project is ever written for a review.
REVIEW_RUNS_PATH = STATE_DIR / "review-runs.json"
REVIEW_RUNS_DIR = STATE_DIR / "review-runs"
# Scheduled maintenance's day ledger (maintenance.py, docs/maintenance-runs.md):
# one row per run with the broker handle of its terminal, and the day each chore
# last filed its one Prep card, so 0600 in the ring below like review-runs.json.
MAINTENANCE_PATH = STATE_DIR / "maintenance.json"
# The full test run's record and the last one's output (`tools/full_run.py`,
# which spells the record's place itself).
FULL_RUNS_PATH = STATE_DIR / "full-runs.jsonl"
FULL_RUN_LOG_PATH = STATE_DIR / "full-run.log"
# The tests that fail only on a busy Mac and the merges a suite stopped
# (`tools/flaky_list.py`, `tools/landing_check.py`, which spell both).
FLAKY_TESTS_PATH = STATE_DIR / "flaky-tests.json"
MERGE_STOPS_PATH = STATE_DIR / "merge-stops.jsonl"

# The other Macs that run our tests (machine_link.py, `docs/testing-machines.md`):
# the person's list, what each has shown, one line a run; and a folder a
# machine with its own key, 0700 in ensure_state_dir(). An older build ignores
# all of them.
TEST_MACHINES_PATH = STATE_DIR / "test-machines.json"
TEST_MACHINES_STATE_PATH = STATE_DIR / "test-machines-state.json"
TEST_MACHINE_RUNS_PATH = STATE_DIR / "test-machine-runs.jsonl"
TEST_MACHINES_DIR = STATE_DIR / "test-machines"

#: The pilots' shared lessons about running a goal (`pilot_lessons.py`,
#: `docs/pilot-lessons.md`): the current text and its last 30 versions.
PILOT_LESSONS_NAME = "pilot-lessons.json"
PILOT_LESSONS_PATH = STATE_DIR / PILOT_LESSONS_NAME
# The board's daily copies (backups.py, contract in docs/backups.md): one
# folder per local day holding board.db.gz, preferences.json and a
# manifest.json, the last seven kept, plus the `before-restore-*` folders a
# restore moves the replaced files into. A directory, so narrowed to 0700 in
# ensure_state_dir() and **not** in _PRIVATE_FILES (that tuple chmods to 0600,
# which would make a directory unusable); every file inside is written 0600.
BACKUPS_DIR = STATE_DIR / "backups"
# The off-machine copy (offsite.py, docs/backups.md, *The off-machine copy*):
# the remote database's connection string, and what the server last
# acknowledged. Both 0600 and in _PRIVATE_FILES.
OFFSITE_ENV_PATH = STATE_DIR / "offsite.env"
OFFSITE_STATE_PATH = STATE_DIR / "offsite-state.json"
# The account hand-off's briefs (account_handoff.py, `docs/launch-accounts.md`):
# one Markdown file per hand-off, written 0600. A directory, so narrowed to
# 0700 in ensure_state_dir() and **not** in _PRIVATE_FILES.
HANDOFFS_DIR = STATE_DIR / "handoffs"
# Pictures the person pasted into a Claude Code message, written out of the
# journal's base64 so the chat can draw them under the person's words
# (`conversation.pasted_pictures`). A directory, created 0700 by its writer;
# every file inside is 0600. **Not** in _PRIVATE_FILES.
PASTED_PICTURES_DIR = STATE_DIR / "pasted-pictures"
# The GitHub issue body `daemon_issues` hands `gh issue create --body-file`
# (`docs/agent-issues.md`): one 0600 file per press, deleted in a `finally`.
# A directory, narrowed to 0700 in ensure_state_dir() and **not** in
# _PRIVATE_FILES (that tuple chmods to 0600).
ISSUE_DRAFTS_DIR = STATE_DIR / "issue-drafts"
# Prepare's helper runs in one empty `prepare-*` folder per press in here, never
# the project (`card_prepare.py`), removed in a `finally`. A directory, narrowed
# to 0700 in ensure_state_dir() and **not** in _PRIVATE_FILES.
PREPARE_SCRATCH_DIR = STATE_DIR / "prepare-scratch"
# The statusLine command we displaced, if the user already had one. Our script
# shells out to it and prints its output verbatim, so installing Dark Army never costs
# someone the status line they built.
STATUSLINE_CHAIN_PATH = STATE_DIR / "statusline-chain"
# Which projects Dark Army is allowed to watch (enrollment.py). Holds one SHA-256
# digest per enrolled project and never a key, but it also names every enrolled
# project's full path — and it is the authority the gate reads, so it is 0600
# on the same re-check as `board.db`.
ENROLLMENT_PATH = STATE_DIR / "enrollment.json"
# Which projects the user pressed Install agent pack for (pack_ledger.py).
# Names every chosen project path, so 0600 with enrollment.json.
AGENT_PACK_PATH = STATE_DIR / "agent-pack.json"
# The feature-flag store (feature_flags.py, `docs/feature-flags.md`): the one
# list of switches on this Mac. Project roots and phone ids, so it is in
# `_PRIVATE_FILES`.
FEATURE_FLAGS_PATH = STATE_DIR / "feature-flags.json"
# The Claude Code trust entries Dark Army wrote for enrolled projects
# (trust_marks.trust_enrolled), so the setup-script gate can tell them from
# the person's own. Project roots, so the 0600 ring.
CLAUDE_TRUST_GRANTS_PATH = STATE_DIR / "claude-trust-grants.json"
# Which Claude account each extra config folder last reported, and whether a
# session from it has ever reported at all (launch_accounts.py). Account ids
# and percentages, so the 0600 ring.
ACCOUNT_READINGS_PATH = STATE_DIR / "account-readings.json"
# What the shunt helper wrappers read to learn whether Settings' "Helpers use"
# account can take work now (launch_accounts.helper_decision): ids and an enum
# and a clock, never a folder. Private; an older build never reads it.
HELPER_ACCOUNT_PATH = STATE_DIR / "helper-account.json"
# The daily analytics review's memory (analytics_review.py): the last day it
# ran and the findings it filed, keyed by project root, so the 0600 ring.
ANALYTICS_REVIEW_NAME = "analytics-review.json"
ANALYTICS_REVIEW_PATH = STATE_DIR / ANALYTICS_REVIEW_NAME
# The per-folder signature of the session channel's registration in a second
# account's folder (channel_install.install_in): folder paths, so the same ring.
CHANNEL_ACCOUNTS_MARKER = STATE_DIR / "channel-install-accounts.json"
# The folders an agent may search (search_scope.py): Dark Army's own checkout
# and every enrolled project (never this state folder, which holds key files),
# rewritten on every ledger write
# and once at launch, read by the notify script by exact path. Roots only,
# never a digest or a key, but it names every enrolled project's full path,
# so 0600 with enrollment.json.
SEARCH_SCOPE_PATH = STATE_DIR / "search-scope.json"
# A person's own agent-pack profiles, one folder each holding a
# `profile.json` (pack_render.available_profiles). Read-only to Dark Army:
# nothing writes here, and it names no project, so it is not private.
USER_PROFILES_PATH = STATE_DIR / "profiles"
# The menu-bar app's note to its own replacement (self_restart.py): a schema
# number, up to three unix timestamps of self-restarts inside the last hour,
# and a one-word marker saying the fresh copy still owes the user a notice.
# Deliberately **not** in `_PRIVATE_FILES`: that tuple is the 0600 re-check for
# files naming project paths, instructions, titles or costs, and for files a
# third party (SQLite) creates at 0644. This one names nothing, its only writer
# already passes mode=0o600, and it sits inside a 0700 directory.
RESTART_WATCH_PATH = STATE_DIR / "restart-watch.json"
# Phones paired for LAN read access (devices.py). Holds each device's token
# as a SHA-256 digest, never the token, but its home key in the clear, and it
# names every paired phone — 0600 on the same re-check as `enrollment.json`.
DEVICES_PATH = STATE_DIR / 'devices.json'
# The away-path key store (relay.py). Unlike `devices.json`, this one holds
# the shared secret itself in the clear — the relay key is symmetric and the
# Mac must hold it to seal and open envelopes, so it cannot live in a
# digest-only ledger. 0600 on the same re-check as the rest.
RELAY_PATH = STATE_DIR / 'relay.json'
#: The headless bot's copy of its own pair reply — the phone keeps the
#: same secrets in its Keychain. The daemon never reads it; the bot
#: process does. 0600, beside the other ledgers that hold a key.
BOT_PAIR_NAME = "grok-bot.json"
BOT_PAIR_PATH = STATE_DIR / BOT_PAIR_NAME
#: The three secrets that used to ride in the pair file. The file the bot
#: is given does not carry them; this one stays on the Mac. 0600.
BOT_SECRETS_NAME = "grok-bot.secrets"
BOT_SECRETS_PATH = STATE_DIR / BOT_SECRETS_NAME
#: Bearer for the local connector Grok calls. Not a relay key. 0600.
BOT_MCP_TOKEN_NAME = "grok-bot-mcp-token"
BOT_MCP_TOKEN_PATH = STATE_DIR / BOT_MCP_TOKEN_NAME
# The daemon's diary (event_log.py): one name, so the private-files tuple and
# the path constant below cannot disagree.
EVENT_LOG_NAME = "event-log.jsonl"
# Product analytics (analytics.py, docs/analytics.md): the person's PostHog
# configuration (a project key, and for reading back a personal key, which
# is a secret) and the one anonymous id. Same one-name rule as the diary.
ANALYTICS_NAME = "analytics.json"
ANALYTICS_ID_NAME = "analytics-id"
# The phone doors' access log (access_log.py): every refused knock on the
# LAN door and the relay mailbox, and every burst alert raised over them.
# Same one-name rule as the diary above.
ACCESS_LOG_NAME = "access-log.jsonl"
# The improvement loop's run record (`.claude/skills/buildidea/loop.py`): one
# line per finished build run, holding project roots and card titles, so it is
# in `_PRIVATE_FILES`. Same one-name rule as the diary above.
SHIP_RUNS_NAME = "ship-runs.jsonl"
# The buzz ledger (buzz_ledger.py): one line per alert the daemon handed to
# the phone leg — session ids, kinds, counts and clock readings, never a word
# of a question, a summary or a banner. Same one-name rule as the diary.
BUZZ_LEDGER_NAME = "buzz-ledger.jsonl"
# The CPU ledger (cpu_watch.py): one line a minute of where the host's and
# the machine's CPU went — thread names, program names, session titles, never
# an argument or a path. Same one-name rule as the diary.
CPU_WATCH_NAME = "cpu-watch.jsonl"
# The dashboard's meters across a restart (dashboard_memory.py): the hour of
# machine readings and the samples the rates are measured against. Session
# ids, so in `_PRIVATE_FILES`; losing it only costs the past hour.
DASHBOARD_MEMORY_NAME = "dashboard-memory.json"


#: Files here that hold more than the fact that Dark Army is installed, and so are
#: narrowed to this user on every startup. `api-token` — the loopback door's
#: session token; the desk token is never on disk — is created 0600 by
#: `api_server.load_or_create_token` and needs no help; these predate the habit.
#: `history.db` is the one that matters — every project path, session title,
#: model and cost this machine has ever run, and it was mode 0644.
#: `board.db` is here for exactly the reason `history.db` is, and it is the
#: reason the narrowing below is a re-check rather than a latch: SQLite creates
#: a `.db` at 0644 on first connect, long after `ensure_state_dir` first ran, so
#: a once-per-process latch would narrow every file here except the two that
#: matter. It holds every project path and the full text of every instruction
#: anybody queued on the board.
_PRIVATE_FILES = (MAINTENANCE_PATH.name, FAST_TRACKS_PATH.name,
                  QUIET_TIME_PATH.name,
                  FULL_RUNS_PATH.name, FULL_RUN_LOG_PATH.name,
                  FLAKY_TESTS_PATH.name, MERGE_STOPS_PATH.name,
                  # The other Macs that run tests: addresses, card ids.
                  TEST_MACHINES_PATH.name, TEST_MACHINES_STATE_PATH.name,
                  TEST_MACHINE_RUNS_PATH.name,
                  FACTORY_FIXES_PATH.name, TEST_LIMITS_PATH.name,
                  PTY_STOPS_PATH.name,
                  OFFSITE_ENV_PATH.name, OFFSITE_STATE_PATH.name,
                  SPEND_LAST_PATH.name,
                  LOCAL_USAGE_PATH.name,
                  ROUTER_SETTINGS_PATH.name,
                  "decisions.db", "decisions.db-wal", "decisions.db-shm",
                  "history.db", "history.db-shm", "history.db-wal",
                  "board.db",
                  "board.db-shm",
                  "board.db-wal",
                  "sessions.json", "titles.json",
                  # The saved list as read when an entry was damaged.
                  "sessions-damaged.json",
                  "inbox-acks.json",
                  # Dark Army's one importance suggestion per card
                  # (card_priority.py). Card ids and numbers, so it lives in
                  # the 0600 ring beside titles.json.
                  "card-priority.json",
                  # Dark Army's epic regroup ledger (card_epics.py): when each
                  # project was last regrouped, keyed by project root.
                  "epic-regroup.json",
                  # A standing loop's daily readings (loops.py): project
                  # roots and counts, the same ring.
                  "loop-readings.json",
                  # Crew check's grades (crew_check.py): card ids, digests
                  # and repo paths, the same ring.
                  "crew-grades.json",
                  # The own-terminal builder trial (builder_trial.py).
                  "builder-trial.json",
                  # Dark Army's frozen run-health readings (run_health.py): card
                  # ids, project roots and counts, so the same ring.
                  "run-health.json",
                  # The Scouting page's deleted and planned ideas
                  # (scouting.py): idea keys and card ids, the same ring.
                  "scouting.json",
                  # The Scout Agent's sources, days and ordered cards (scout_agent.py):
                  # card ids, the same ring.
                  "scout-agent.json",
                  # Learned command facts and the hint file the hook script
                  # reads (repo_facts.py): command strings and enrolment
                  # digests; and the per-project MCP usage (tool_usage.py):
                  # project roots and server names.
                  "repo-facts.json", "repo-facts-hint.json",
                  "tool-usage.json",
                  # Review & merge in flight (daemon_board.py): card and
                  # session ids, so the same ring.
                  "review-merge.json",
                  # The merge-conflict trip (merge_trip.py): project roots
                  # and card ids, so the same ring.
                  "merge-trip.json",
                  # The board strip's added and removed projects
                  # (daemon_board.py): project roots, so the same ring.
                  "board-projects.json",
                  # The board's Live group (live_cards.py): card ids and
                  # titles, so the same ring.
                  "live-cards.json",
                  # Versioned deploys (releases.py): roots and notes.
                  "releases.json",
                  # The last Rebuild & restart (rebuild_state.py): it holds
                  # the press's one-time command token, so the same ring.
                  "rebuild-stamp.json",
                  # Lead Agents' record (mission.py): a broker handle
                  # and a project root, so the same ring.
                  "mission.json",
                  # The Chief Agent's waiting hand-offs, in his own words,
                  # and digests of the questions already carried to him
                  # (`CHIEF_LINES_PATH`): removed from the file the moment a
                  # line is typed or handed back, like `steer_queue`.
                  CHIEF_LINES_PATH.name,
                  CHIEF_QUEUE_PATH.name,
                  WAITING_NUMBERS_PATH.name,
                  TYPED_LINES_PATH.name,
                  # The Chief Agent's Rebuild & restart record.
                  CHIEF_REBUILD_PATH.name,
                  # The saved Magpie sends (daemon_magpie.py): links a
                  # person sent from the phone.
                  "magpie-sends.json",
                  # Review runs' records (review_run.py): project roots and
                  # broker handles, so the same ring.
                  "review-runs.json",
                  # The feature-flag store (feature_flags.py): project roots
                  # and phone ids, so the same ring.
                  "feature-flags.json",
                  # The pilots' shared lessons (pilot_lessons.py): prose
                  # written by pilots and the person that may name projects,
                  # so the same ring.
                  PILOT_LESSONS_NAME,
                  CLAUDE_TRUST_GRANTS_PATH.name,
                  # Written by the panel, never read by the daemon: half-typed
                  # cards, which is project paths and instructions nobody has
                  # submitted. The panel chmods it 0600 on every write; this
                  # sweep is the belt to that braces, for a file left behind by
                  # an interrupted or older panel.
                  "card-drafts.json",
                  "preferences.json",
                  PREFS_PREV_PATH.name,  # last-good copy, 0600 like its original
                  # the launch shrink notice's memory: a digest of the
                  # settings' last-good copy
                  PREFS_SHRINK_WARNED_PATH.name,
                  "enrollment.json",
                  AGENT_PACK_PATH.name,
                  # The second accounts' readings and channel marker
                  # (launch_accounts.py, channel_install.py).
                  ACCOUNT_READINGS_PATH.name,
                  HELPER_ACCOUNT_PATH.name,
                  ANALYTICS_REVIEW_NAME,
                  CHANNEL_ACCOUNTS_MARKER.name,
                  SEARCH_SCOPE_PATH.name,
                  "devices.json",
                  "relay.json",
                  # The bot's pair reply (relay_bot.py). Keys, so the same
                  # ring as relay.json. The daemon does not read it.
                  BOT_PAIR_NAME,
                  BOT_SECRETS_NAME,
                  BOT_MCP_TOKEN_NAME,
                  "identities.json", "statusline-chain",
                  "usage-last.json",
                  # The diary the phone reads: every project name, session
                  # title and permission ask of the last day.
                  EVENT_LOG_NAME,
                  # Product analytics: the PostHog keys (the personal one
                  # reads data) and the anonymous id.
                  ANALYTICS_NAME, ANALYTICS_ID_NAME,
                  # And the access log: the address of every stranger who
                  # knocked, and which paired phone's mailbox a bad envelope
                  # landed in. Never a key, a channel id or a pairing code.
                  ACCESS_LOG_NAME,
                  # The improvement loop's run record: roots and card titles.
                  SHIP_RUNS_NAME,
                  # And the buzz ledger: which session was buzzed about, when
                  # and why — session ids, kinds, counts and clocks, no words.
                  BUZZ_LEDGER_NAME,
                  # And the CPU ledger: session titles and program names.
                  CPU_WATCH_NAME,
                  # The dashboard's meters: session ids.
                  DASHBOARD_MEMORY_NAME,
                  "pty.pid",
                  # The hook door: bound 0600 already, narrowed again here
                  # in case a bind ever raced a looser umask.
                  HOOK_SOCK_PATH.name)

#: The daemon's bounded diary of what happened (`event_log.py`), read by the
#: phone's Recently section. One JSON line per event, ≤ 500 lines, ≤ 24 h.
EVENT_LOG_PATH = STATE_DIR / EVENT_LOG_NAME
ANALYTICS_PATH = STATE_DIR / ANALYTICS_NAME
ANALYTICS_ID_PATH = STATE_DIR / ANALYTICS_ID_NAME
#: The improvement loop's run record (`loop.py`): one JSON line per finished
#: build run, ≤ 2000 lines trimmed to 1500.
SHIP_RUNS_PATH = STATE_DIR / SHIP_RUNS_NAME
#: The phone doors' access log (`access_log.py`): one JSON line per refused
#: knock or burst alert, ≤ 2000 lines, ≤ 30 days.
ACCESS_LOG_PATH = STATE_DIR / ACCESS_LOG_NAME
#: The buzz ledger (`buzz_ledger.py`): one JSON line per alert handed to the
#: phone leg, ≤ 2000 lines, ≤ 30 days.
BUZZ_LEDGER_PATH = STATE_DIR / BUZZ_LEDGER_NAME
#: The CPU ledger (`cpu_watch.py`): one JSON line per minute, ≤ 1440 lines.
CPU_WATCH_PATH = STATE_DIR / CPU_WATCH_NAME
#: Present = the CPU watch pauses (checked once a window).
CPU_WATCH_OFF_PATH = STATE_DIR / "cpu-watch.off"


#: When the narrowing below last ran, and how often it may run again. Not a
#: once-per-process latch, which is what this was first: `history.db` is created
#: by SQLite on first connect — 0644, and long after the first
#: ``ensure_state_dir`` — so a latch would narrow every file except the one that
#: matters most. Re-checking is what heals that, and the cost is a handful of
#: ``stat`` calls.
#:
#: **This is not a timer, and the interval is a floor rather than a period.**
#: Nothing schedules ``ensure_state_dir``: it runs when something else touches
#: the state directory, so the narrowing happens on the next such touch that is
#: at least ``_RESTRICT_INTERVAL`` after the last one. Measured on a live
#: daemon, ``board.db`` stayed 0644 for over two minutes after SQLite created
#: it. The exposure window is bounded by how busy the fleet is, not by the
#: clock, and that is accepted — it is the same for ``history.db``, and a timer
#: to shorten it would be a thread whose whole job is a ``chmod`` that has
#: almost always already happened.
_RESTRICT_INTERVAL = 60.0
_restricted_at = 0.0


def atomic_write_json(path, obj, mode: int = 0o600, indent=None) -> None:
    """Write `obj` as JSON at `path`, durably and atomically.

    One shape for every JSON writer under the state dir: a `mkstemp` sibling in
    the target's own directory (so `os.replace` is a same-filesystem rename),
    narrowed to `mode` before a byte is written, flushed **and fsynced** before
    the replace — without the fsync a crash between the rename and the kernel's
    own writeback can leave a zero-length or truncated file wearing the real
    name, which is exactly the corruption an "atomic" writer exists to prevent.

    Raises `OSError` on failure — how loud to be is the caller's decision — and
    the temp file never survives, success or not.
    """
    path = Path(path)
    refuse_real_state(path)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=indent)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, str(path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _restrict(path: Path, mode: int) -> None:
    """Narrow `path` to this user. Never raises: a permission we could not set
    is worth a log line, not a daemon that will not start."""
    try:
        if path.exists() and (path.stat().st_mode & 0o777) != mode:
            path.chmod(mode)
    except OSError:
        logger.warning("Could not restrict permissions on %s", path)


def ensure_state_dir() -> Path:
    """Create the state dir and keep it private.

    Idempotent and cheap: between permission sweeps it only does the
    ``mkdir(exist_ok=True)``. Safe to call from any process, on every state
    read/write. Returns ``STATE_DIR``.
    """
    refuse_real_state(STATE_DIR)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    global _restricted_at
    now = time.monotonic()
    if now - _restricted_at >= _RESTRICT_INTERVAL:
        # Not on every call: this function is on every state read and write and
        # its docstring promises to be cheap.
        _restricted_at = now
        _restrict(STATE_DIR, 0o700)
        for name in _PRIVATE_FILES:
            _restrict(STATE_DIR / name, 0o600)
        # Directory only, and only when it exists: the panel creates this on
        # the first attach, and a chmod of a missing path is a wasted stat.
        if ATTACHMENTS_DIR.exists():
            _restrict(ATTACHMENTS_DIR, 0o700)
        if HOOK_PID_CACHE_DIR.exists():
            _restrict(HOOK_PID_CACHE_DIR, 0o700)
        if LAUNCH_SPOOL_DIR.exists():
            _restrict(LAUNCH_SPOOL_DIR, 0o700)
        # The shunt guard's exemption markers and the delegation ledgers are
        # written by scripts running inside an agent's session, so the
        # daemon narrows the directories on the same re-check rather than
        # trusting every writer to have passed the mode.
        if SHUNT_EXEMPT_DIR.exists():
            _restrict(SHUNT_EXEMPT_DIR, 0o700)
        if SHUNT_LEDGER_DIR.exists():
            _restrict(SHUNT_LEDGER_DIR, 0o700)
        if TEST_MACHINES_DIR.exists():
            _restrict(TEST_MACHINES_DIR, 0o700)
        if QUIET_SESSIONS_DIR.exists():
            _restrict(QUIET_SESSIONS_DIR, 0o700)
        if REVIEW_RUNS_DIR.exists():
            _restrict(REVIEW_RUNS_DIR, 0o700)
        if BACKUPS_DIR.exists():
            _restrict(BACKUPS_DIR, 0o700)
        if HANDOFFS_DIR.exists():
            _restrict(HANDOFFS_DIR, 0o700)
        if ISSUE_DRAFTS_DIR.exists():
            _restrict(ISSUE_DRAFTS_DIR, 0o700)
        if PREPARE_SCRATCH_DIR.exists():
            _restrict(PREPARE_SCRATCH_DIR, 0o700)
    return STATE_DIR
