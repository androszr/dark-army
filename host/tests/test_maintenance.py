# host/tests/test_maintenance.py
"""Scheduled maintenance's pure half (`maintenance.py`): the rulebook, the
window, the ledger, the lines and the chores' tool rules. Nothing here opens
a pty, reads a real clock or touches the state folder."""

import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from dark_army_daemon import dispatch, goals, maintenance, scout_index
from dark_army_daemon.daemon_board import BoardVerbsMixin

DOCS = maintenance.chore_by_id("docs")
SWEEP = maintenance.chore_by_id("sweep")
ROOT = "/Users/me/Code/dark-army"

#: Inside the 03:00 window, with plenty of five-hour headroom.
NIGHT = datetime(2026, 12, 7, 3, 30)
OPEN_READING = (10.0, NIGHT.timestamp() + 3600)


def _prefs(enabled=True, hour=3, **chores):
    return maintenance.prefs(enabled, hour, chores)


def _due(chore=DOCS, prefs=None, ledger=None, now=NIGHT,
         reading=OPEN_READING, terminal_open=False, dispatch_on=True):
    return maintenance.due(
        chore, prefs or _prefs(), ledger or maintenance.empty_ledger(), now,
        reading, terminal_open, dispatch_on)


# ── due(): every rung has its own sentence ─────────────────────────────


def test_everything_on_inside_the_window_starts():
    assert _due() == ""


def test_dispatch_off_holds_first_with_its_own_words():
    said = _due(dispatch_on=False, prefs=_prefs(enabled=False))
    assert said == maintenance.DISPATCH_OFF_HOLD
    assert "not allowed to start sessions" in said


def test_master_off_holds():
    assert _due(prefs=_prefs(enabled=False)) == maintenance.MASTER_OFF_HOLD


def test_chore_off_holds_only_that_chore():
    prefs = _prefs(docs=False)
    assert _due(DOCS, prefs) == maintenance.CHORE_OFF_HOLD
    assert _due(SWEEP, prefs) == ""


def test_before_and_after_the_window_hold_with_the_clock_times():
    before = _due(now=datetime(2026, 12, 7, 2, 59))
    after = _due(now=datetime(2026, 12, 7, 7, 0))
    for said in (before, after):
        assert "03:00" in said and "07:00" in said
        assert said.startswith("Waiting for the night window")
    assert _due(now=datetime(2026, 12, 7, 6, 59)) == ""


def test_already_ran_today_holds_and_names_the_time():
    started = datetime(2026, 12, 7, 3, 4).timestamp()
    ledger = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "ab12cd34", "chore": "docs", "day": "2026-12-07",
        "started_at": started, "state": "started"})
    said = _due(ledger=ledger)
    assert said == "Done for tonight — ran at 03:04"
    # The other chore has not run.
    assert _due(SWEEP, ledger=ledger) == ""


def test_previous_terminal_open_holds_and_says_to_close_it():
    said = _due(terminal_open=True)
    assert said == maintenance.TERMINAL_OPEN_HOLD
    assert "close" in said


def test_over_the_share_holds_and_exactly_the_share_holds():
    over = _due(reading=(60.0, NIGHT.timestamp() + 3600))
    assert over.startswith("Waiting — the five-hour window is at about 60%")
    assert "25% maintenance may use" in over
    assert _due(reading=(float(maintenance.SHARE),
                         NIGHT.timestamp() + 3600)) != ""
    assert _due(reading=(maintenance.SHARE - 0.5,
                         NIGHT.timestamp() + 3600)) == ""


def test_no_reading_holds_in_words():
    assert _due(reading=(None, None)) == maintenance.NO_READING_HOLD
    assert _due(reading=None) == maintenance.NO_READING_HOLD


def test_a_reset_that_has_passed_reads_as_zero_and_starts():
    stale = (97.0, NIGHT.timestamp() - 3600)
    assert _due(reading=stale) == ""


def test_the_budget_decision_is_goals_budget_hold_with_the_light_share():
    assert maintenance.SHARE == goals.BUDGET_SHARES["light"] == 25
    for pct in (0.0, 24.9, 25.0, 25.1, 90.0):
        reset = NIGHT.timestamp() + 600
        held = bool(goals.budget_hold(maintenance.SHARE, pct, reset,
                                      NIGHT.timestamp()))
        assert bool(_due(reading=(pct, reset))) == held, pct


# ── the window across midnight, and the day rollover ───────────────────


def test_a_window_at_23_spans_midnight_and_belongs_to_the_day_it_opened():
    assert maintenance.window_day(datetime(2026, 12, 7, 23, 30), 23) == "2026-12-07"
    assert maintenance.window_day(datetime(2026, 12, 8, 0, 30), 23) == "2026-12-07"
    assert maintenance.window_day(datetime(2026, 12, 8, 2, 59), 23) == "2026-12-07"
    assert maintenance.window_day(datetime(2026, 12, 8, 3, 0), 23) == ""
    assert maintenance.window_day(datetime(2026, 12, 7, 22, 59), 23) == ""


def test_clean_hour_reads_anything_but_a_local_hour_as_the_default():
    assert maintenance.clean_hour(24) == maintenance.DEFAULT_HOUR
    assert maintenance.clean_hour(-1) == maintenance.DEFAULT_HOUR
    assert maintenance.clean_hour("x") == maintenance.DEFAULT_HOUR
    assert maintenance.clean_hour(True) == maintenance.DEFAULT_HOUR
    assert maintenance.clean_hour(6) == 6 and maintenance.clean_hour(0) == 0
    assert maintenance.clean_hour(23) == 23
    assert maintenance.HOUR_CHOICES == (0, 1, 2, 3, 4, 5, 6)


def test_a_run_before_midnight_blocks_a_second_one_after_it_in_one_window():
    started = datetime(2026, 12, 7, 23, 10).timestamp()
    ledger = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "aaaa0001", "chore": "docs", "day": "2026-12-07",
        "started_at": started, "state": "started"})
    p = maintenance.prefs(True, 23, {})
    after = datetime(2026, 12, 8, 0, 20)
    said = maintenance.due(DOCS, p, ledger, after, OPEN_READING, False, True)
    assert said.startswith("Done for tonight")


def test_the_next_day_runs_again():
    ledger = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "aaaa0001", "chore": "docs", "day": "2026-12-06",
        "started_at": 1.0, "state": "started"})
    assert _due(ledger=ledger) == ""


# ── the ledger ─────────────────────────────────────────────────────────


def test_load_keeps_unknown_keys_and_defaults_missing_ones(tmp_path):
    path = tmp_path / "maintenance.json"
    path.write_text(json.dumps({
        "version": 1, "future": {"x": 1},
        "runs": [{"id": "r1", "chore": "docs", "day": "2026-12-07",
                  "extra": "kept"}, "junk", {"id": "", "chore": "docs"}],
        "cards": {"docs": "2026-12-07"}}))
    ledger = maintenance.load_ledger(path)
    assert ledger["future"] == {"x": 1}
    assert len(ledger["runs"]) == 1
    run = ledger["runs"][0]
    assert run["extra"] == "kept"
    assert run["handle"] == "" and run["state"] == "" and run["started_at"] == 0.0
    assert ledger["cards"] == {"docs": "2026-12-07"}


def test_a_corrupt_or_missing_file_reads_as_no_runs(tmp_path):
    assert maintenance.load_ledger(tmp_path / "nope.json") == maintenance.empty_ledger()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert maintenance.load_ledger(bad) == maintenance.empty_ledger()
    bad.write_text("[1, 2]")
    assert maintenance.load_ledger(bad) == maintenance.empty_ledger()


def test_save_round_trips_at_0600(tmp_path):
    path = tmp_path / "maintenance.json"
    ledger = maintenance.with_card(maintenance.with_run(
        maintenance.empty_ledger(), {"id": "r1", "chore": "docs",
                                     "day": "2026-12-07"}), "docs", "2026-12-07")
    maintenance.save_ledger(path, ledger)
    assert maintenance.load_ledger(path) == maintenance.normalise_ledger(ledger)
    assert (os.stat(path).st_mode & 0o777) == 0o600


def test_only_the_newest_max_runs_are_kept():
    ledger = maintenance.empty_ledger()
    for i in range(maintenance.MAX_RUNS + 7):
        ledger = maintenance.with_run(ledger, {
            "id": f"r{i:03d}", "chore": "docs", "day": f"2026-11-{i % 28 + 1:02d}"})
    assert len(ledger["runs"]) == maintenance.MAX_RUNS
    assert ledger["runs"][-1]["id"] == f"r{maintenance.MAX_RUNS + 6:03d}"
    assert ledger["runs"][0]["id"] == "r007"


def test_with_run_replaces_by_id_and_never_mutates():
    ledger = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "r1", "chore": "docs", "day": "2026-12-07", "state": "starting"})
    again = maintenance.with_run(ledger, {
        "id": "r1", "chore": "docs", "day": "2026-12-07", "state": "started"})
    assert ledger["runs"][0]["state"] == "starting"
    assert [r["state"] for r in again["runs"]] == ["started"]
    assert maintenance.without_run(again, "r1")["runs"] == []


def test_card_allowed_is_false_for_a_second_card_the_same_day():
    ledger = maintenance.empty_ledger()
    assert maintenance.card_allowed(ledger, "docs", "2026-12-07")
    ledger = maintenance.with_card(ledger, "docs", "2026-12-07")
    assert not maintenance.card_allowed(ledger, "docs", "2026-12-07")
    assert maintenance.card_allowed(ledger, "docs", "2026-12-08")
    assert maintenance.card_allowed(ledger, "sweep", "2026-12-07")


def test_card_day_is_the_window_day_or_the_calendar_day():
    assert maintenance.card_day(maintenance.empty_ledger(), "docs", datetime(2026, 12, 8, 0, 30), 23) == "2026-12-07"
    assert maintenance.card_day(maintenance.empty_ledger(), "docs", datetime(2026, 12, 8, 12, 0), 3) == "2026-12-08"


# ── the lines ──────────────────────────────────────────────────────────

_RELATIVE = re.compile(r"\bago\b|\bin\b", re.I)


def _every_hold_line():
    started = datetime(2026, 12, 7, 3, 4).timestamp()
    ran = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "r1", "chore": "docs", "day": "2026-12-07", "started_at": started,
        "state": "failed", "line": "that project folder is not there any more"})
    cases = [
        _due(dispatch_on=False), _due(prefs=_prefs(enabled=False)),
        _due(prefs=_prefs(docs=False)), _due(now=datetime(2026, 12, 7, 12, 0)),
        _due(ledger=ran), _due(terminal_open=True),
        _due(reading=(80.0, NIGHT.timestamp() + 60)), _due(reading=(None, None)),
        "",
    ]
    for hold in cases:
        yield maintenance.line(DOCS, maintenance.empty_ledger(), hold)
        yield maintenance.line(DOCS, ran, hold)


def test_no_line_uses_a_relative_time_word():
    for said in _every_hold_line():
        assert not _RELATIVE.search(said), said


def test_a_line_names_when_it_last_ran_and_what_happened():
    started = datetime(2026, 12, 7, 3, 4).timestamp()
    ledger = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "r1", "chore": "docs", "day": "2026-12-07", "started_at": started,
        "state": "failed", "line": "the terminal host is not reachable"})
    said = maintenance.line(DOCS, ledger, "")
    assert said.startswith("Last ran 2026-12-07 at 03:04 — the terminal host")
    assert said.endswith("Ready — starts at the next check")
    assert maintenance.line(SWEEP, ledger, "").startswith("Has not run yet.")


def test_the_drift_key_moves_with_the_section_and_not_with_the_clock():
    ledger = maintenance.empty_ledger()
    lines = ["a", "b"]
    key = maintenance.drift_key(ledger, lines)
    assert maintenance.drift_key(ledger, list(lines)) == key
    assert maintenance.drift_key(ledger, ["a", "c"]) != key
    assert maintenance.drift_key(
        maintenance.with_card(ledger, "docs", "2026-12-07"), lines) != key


def test_the_snapshot_carries_no_path_handle_or_run_id():
    started = datetime(2026, 12, 7, 3, 4).timestamp()
    ledger = maintenance.with_run(maintenance.empty_ledger(), {
        "id": "deadbeef", "chore": "docs", "day": "2026-12-07",
        "started_at": started, "handle": "pty-77", "state": "started",
        "line": "opened /Users/me/x"})
    holds = {c.id: "" for c in maintenance.CHORES}
    section = maintenance.snapshot(_prefs(), ledger, holds)
    assert section["available"] is True and section["enabled"] is True
    assert [c["id"] for c in section["chores"]] == [
        "docs", "sweep", "crew", "full_tests"]
    blob = json.dumps(section)
    assert "/" not in blob
    assert "pty-77" not in blob and "deadbeef" not in blob


# ── the chores ─────────────────────────────────────────────────────────


def test_the_tool_rules_are_a_narrowing():
    for chore in maintenance.SESSION_CHORES:
        rules = chore.allowed_tools(ROOT)
        name = chore.id
        assert "Read" not in rules, name
        assert not any(r in ("Bash", "Bash(*)", "Write", "Edit")
                       for r in rules), name
        assert not any(r.startswith("Bash(*") for r in rules), name
        assert f"Read(//{ROOT.lstrip('/')}/**)" in rules, name
        writes = [r for r in rules if r.startswith(("Write(", "Edit("))]
        assert writes, name
        for rule in writes:
            assert rule.endswith(f"//{ROOT.lstrip('/')}/scout/**)"), (name, rule)
        # `argv`: one rule per element, no comma-joining.
        assert all("," not in r for r in rules), name


def test_every_brief_is_prep_only_read_only_and_checked():
    for chore in maintenance.SESSION_CHORES:
        brief, name = chore.brief, chore.id
        assert "Prep" in brief, name
        assert "scout_check.py" in brief, name
        assert "never edit, commit, push or merge" in brief, name
        assert "dark_army_add_card" in brief, name
        assert "no `plan`" in brief, name
        assert "bob-tldr" in brief, name  # named only to forbid it
        assert "## Work done" in brief, name


def test_the_prompts_are_constants_the_cli_would_not_read_as_flags():
    for chore in maintenance.SESSION_CHORES:
        assert dispatch.prompt_refusal("claude", chore.opening_prompt) is None
        assert not chore.opening_prompt.startswith("-")


def test_the_sweep_says_scratch_is_not_its_business_and_deletes_nothing():
    assert "Scratch is cleared automatically" in SWEEP.brief
    assert "delete nothing" in SWEEP.brief
    assert "du -sk .worktrees/*" in SWEEP.brief


def test_the_card_filing_verb_is_allowed_under_both_channel_names():
    for chore in maintenance.SESSION_CHORES:
        rules = chore.allowed_tools(ROOT)
        assert "mcp__dark-army__dark_army_add_card" in rules
        assert "mcp__bob__bob_add_card" in rules


def test_the_chore_registry_is_ordered_and_keyed():
    assert maintenance.chore_ids() == ("docs", "sweep", "crew", "full_tests")
    assert maintenance.chore_by_id("nope") is None
    assert maintenance.chore_by_id(None) is None
    assert [c.pref_key for c in maintenance.CHORES] == [
        "maintenance_docs", "maintenance_sweep", "maintenance_crew",
        "maintenance_full_tests"]
    assert maintenance.pty_name("ab12cd34").startswith("maintenance ab12cd34")


def test_only_crew_defaults_off():
    assert maintenance.prefs(True, 3, {})["chores"] == {
        "docs": True, "sweep": True, "crew": False, "full_tests": False}
    assert maintenance.prefs(True, 3, {"crew": True})["chores"]["crew"] is True
    assert [c.default_on for c in maintenance.CHORES] == [True, True, False, False]
    assert [c.prepares_input for c in maintenance.CHORES] == [
        False, False, True, False]


# ── the report is listed by the scout index with no new reader ─────────

REPORT = """# Docs check, 2026-12-07

- **Card:** none — scheduled maintenance
- **Project:** Dark Army
- **Question:** Do the documents still describe the code?
- **Verdict:** Two cited paths no longer exist.
- **Confidence:** high
- **Recommendation:** build
- **Sources:** CLAUDE.md, docs/context-host.md

## Question

Do they?

## What was found

Two stale paths.

## Evidence

Seen at 03:04.

## Recommendation

Fix them.

## Open questions

None.
"""


def test_a_maintenance_report_is_listed_by_the_scout_index(tmp_path):
    root = os.path.realpath(tmp_path)
    report = Path(root) / "scout" / "2026-12-07-maintenance-docs" / "report.md"
    report.parent.mkdir(parents=True)
    report.write_text(REPORT)
    built = scout_index.build(
        [root], [], refusal=BoardVerbsMixin._plan_path_refusal)
    assert [Path(r["path"]).name for r in built["rows"]] == ["report.md"]
    assert built["rows"][0]["path"].endswith(
        "scout/2026-12-07-maintenance-docs/report.md")
    assert built["rows"][0]["verdict"].startswith("Two cited paths")


# ── the deny list covers the project's own allow list ──────────────────

SETTINGS = Path(__file__).resolve().parents[2] / ".claude" / "settings.json"


def test_every_project_bash_allow_that_could_run_code_or_commit_is_denied():
    """`--allowed-tools` only adds to `.claude/settings.json`'s allow list, so
    the run's deny list must cover every project `Bash(...)` allow rule it
    does not deliberately keep (measured: a deny outranks an allow)."""
    allow = json.loads(SETTINGS.read_text())["permissions"]["allow"]
    denied = set(maintenance.disallowed_tools(allow))
    bash = [r for r in allow if r.startswith("Bash(")]
    assert bash
    for rule in bash:
        assert rule in denied or rule in maintenance.KEPT_PROJECT_RULES, rule
    for must in ("Bash(git add:*)", "Bash(git commit:*)",
                 "Bash(git commit -m *)", "Bash(.venv/bin/pytest:*)",
                 "Bash(cd host && .venv/bin/pytest:*)",
                 "Bash(python3 tools/suite_lock.py:*)"):
        assert must in denied, must
    # Even with no settings file the static doors are shut.
    assert "Bash(git commit:*)" in maintenance.disallowed_tools(())


def test_no_project_bash_rule_is_kept_and_the_inventory_wildcard_is_denied():
    assert maintenance.KEPT_PROJECT_RULES == ()
    denied = maintenance.disallowed_tools(())
    assert "Bash(python3 tools/ship_efficiency.py inventory:*)" in denied
    assert "Bash(python3 .claude/skills/scout/scout_check.py:*)" in denied


def _bash_allows(chore):
    return [r[5:-1] for r in chore.allowed_tools(ROOT) if r.startswith("Bash(")]


@pytest.mark.parametrize("chore", maintenance.SESSION_CHORES, ids=lambda c: c.id)
def test_the_run_allows_no_inventory_call_but_the_exact_check(chore):
    """`ship_efficiency.py`'s argparse takes any unique abbreviation of
    `--output` (`--o`, `--outp`, `--o=path`), which writes JSON anywhere, and
    `--root` / `--baseline` read any path: so the only inventory spelling a
    run may run is one fixed string, with no wildcard anywhere in it."""
    inventory = [r for r in _bash_allows(chore) if "ship_efficiency" in r]
    assert inventory in ([], [maintenance.INVENTORY_COMMAND])
    for rule in inventory:
        assert "*" not in rule and ":" not in rule.split(" ", 1)[1]
        assert "--o" not in rule and "--root ." in rule and "--check" in rule
    # And it cannot be the spelling the project's wildcard matches.
    assert maintenance.INVENTORY_COMMAND.startswith("python3 ./tools/")


def test_the_scout_check_spelling_misses_the_project_wildcard():
    for chore in maintenance.SESSION_CHORES:
        rules = [r for r in _bash_allows(chore) if "scout_check.py" in r]
        assert rules == [f"{maintenance.SCOUT_CHECK_COMMAND} *"], chore.id
        assert not rules[0].startswith(
            "python3 .claude/skills/scout/scout_check.py"), chore.id


def test_every_wildcard_a_run_allows_is_a_path_for_the_read_only_checker():
    for chore in maintenance.SESSION_CHORES:
        wild = [r for r in _bash_allows(chore) if "*" in r]
        assert all(r in (f"{maintenance.SCOUT_CHECK_COMMAND} *",
                         "du -sk .worktrees/*") for r in wild), wild


def test_no_run_allow_rule_is_one_a_project_wildcard_would_cover_with_code():
    # The pytest the docs chore runs starts with `host/`: it matches neither
    # `.venv/bin/pytest:*` nor `cd host && .venv/bin/pytest:*`.
    assert maintenance.PYTEST_COMMAND.startswith("host/.venv/bin/pytest ")
    assert f"Bash({maintenance.PYTEST_COMMAND})" in DOCS.allowed_tools(ROOT)
    for chore in maintenance.SESSION_CHORES:
        assert not set(chore.allowed_tools(ROOT)) & set(
            maintenance.disallowed_tools(()))


def test_every_channel_verb_but_add_card_is_denied_under_both_names():
    from dark_army_daemon import channel_server
    denied = set(maintenance.mcp_deny_rules())
    for verb in channel_server.VERBS:
        for name in channel_server.NAMES:
            rule = f"mcp__{name}__{channel_server.tool_name(verb, name)}"
            assert (rule in denied) == (verb != "add_card"), rule


# ── every command a brief names is one the run may run ─────────────────

_BACKTICKS = re.compile(r"`([^`]+)`")
_COMMAND_STARTS = ("python3 ", "host/.venv/bin/pytest ", "git ", "du ")


def _rule_matches(rule: str, command: str) -> bool:
    """A `Bash(...)` rule body against a command, as the CLI reads one:
    `prefix:*` is a prefix, `*` anywhere is a wildcard, else exact."""
    if rule.endswith(":*"):
        prefix = rule[:-2]
        return command == prefix or command.startswith(prefix + " ")
    if "*" in rule:
        return re.fullmatch(".*".join(map(re.escape, rule.split("*"))),
                            command) is not None
    return rule == command


def _brief_commands(chore):
    for span in _BACKTICKS.findall(chore.brief):
        if span.startswith(_COMMAND_STARTS):
            # `<report>` is the placeholder for the path the run writes.
            yield span.replace("<report>", "scout/x/report.md")


@pytest.mark.parametrize("chore", maintenance.SESSION_CHORES, ids=lambda c: c.id)
def test_every_command_a_brief_names_is_allowed_and_matched_by_no_deny(chore):
    allow = [r[5:-1] for r in chore.allowed_tools(ROOT) if r.startswith("Bash(")]
    deny = [r[5:-1] for r in maintenance.disallowed_tools(
        json.loads(SETTINGS.read_text())["permissions"]["allow"])
        if r.startswith("Bash(")]
    commands = list(_brief_commands(chore))
    assert commands
    for command in commands:
        assert any(_rule_matches(r, command) for r in allow), command
        assert not any(_rule_matches(r, command) for r in deny), command


def test_the_briefs_build_their_commands_from_the_constants():
    assert maintenance.INVENTORY_COMMAND in DOCS.brief
    assert maintenance.PYTEST_COMMAND in DOCS.brief
    for chore in maintenance.SESSION_CHORES:
        assert maintenance.SCOUT_CHECK_COMMAND + " <report>" in chore.brief
        # The spellings the project's wildcards cover are denied, so a brief
        # that named them would be refused every night.
        assert "python3 tools/ship_efficiency" not in chore.brief
        assert "python3 .claude/skills/scout/scout_check.py" not in chore.brief
        assert "cd host" not in chore.brief
