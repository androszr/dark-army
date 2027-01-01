# host/tests/slow_tier.py
"""The ``slow`` marker's one registry, the hook that applies it, and the
guard that keeps it honest. A pytest plugin, registered by ``conftest.py``.

The full suite stays the default: a bare ``pytest`` runs every test, and CI
does nothing else. The fast tier is no longer a card's fix-loop gate (that is
the touched run, ``gate.sh run pytest-touched``); it stays an explicit opt-in
by hand, with ``--dist load``::

    cd host && python3 ../tools/suite_lock.py -- .venv/bin/pytest -q -n 8 -p no:cacheprovider -m "not slow"

**What ``slow`` means**: the test spawns ``git``, ``swiftc``, a shell or an
interpreter (``SLOW_PROGRAMS``) — a script started by path counts as its
``#!`` interpreter — or builds a Swift program through
``tests/swift_build.py`` (cached or not). Marking is never by hand on a
function: a whole file is listed in ``SLOW_MODULES``, or a fixture in
``SLOW_FIXTURES`` by the file that *defines* it and its name, so a test
that imports ``test_merge_card``'s ``repo`` from another file is marked
too. Nothing is ever deselected here; ``-m`` does that.

**The guard.** ``subprocess.Popen._execute_child`` is wrapped once per
process; every spawn of a slow program — and every ``note()`` a helper
makes — is charged to the test running at that moment, setup, call and
teardown alike (a module fixture is built inside its first test's setup).
A test that is charged and carries no ``slow`` marker fails at teardown,
naming the programs and the fix. It sees direct spawns, a script by its ``#!``
line, and nothing else: not ``os.fork``/``os.posix_spawn``/``pty.fork`` called by hand, nor what a
spawned shell starts, which is why the shell-driven files are listed whole.
"""
from __future__ import annotations

import inspect
import os
import subprocess
import sys
import threading

import pytest

#: Whole files: every test in them is slow.
SLOW_MODULES: frozenset[str] = frozenset({
    "test_phone_light.py",
    "test_promises.py",
    "test_quiet_time_hook.py",
    "test_phone_agent_sheet.py",
    "test_agent_pack_commit.py",
    "test_phone_catch_up_page.py",
    "test_terminal_carrier.py",
    "test_agent_pack_keeps_edits.py",
    "test_balance.py",
    "test_delivery_lead.py",
    "test_standing_open.py",
    "test_factory_fix_daemon.py",
    "test_fast_track_daemon.py",
    "test_landing_check.py",
    "test_full_run.py",
    "test_flaky_list.py",
    "test_suite_budget.py",
    "test_signal_quit_process.py",
    "test_takeover_wait.py",
    "test_test_limits.py",
    "test_other_mac.py",
    "test_testing_machines.py",
    "test_merge_lanes.py",
    "test_merge_train.py",
    "test_merge_overlap.py",
    "test_chief_agent.py",
    "test_checks_report.py",
    "test_preflight_moving_main.py",
    "test_preflight_script.py",
    "test_chief_rebuild_daemon.py",
    "test_scouting_ocr_vision.py",
    "test_agent_pack_gate.py",
    "test_gate_failing_names.py",
    "test_agent_pack_gitignore.py",
    "test_board_batch_start.py",
    "test_broker_stop.py",
    "test_brief_packet.py",
    "test_board_queue.py",
    "test_branch_merges.py",
    "test_review_timing.py",
    "test_card_changes_api.py",
    "test_card_run_steps.py",
    "test_change_risk.py",
    "test_ci_panel_job.py",
    "test_ci_phone_job.py",
    "test_ci_workflows_parse.py",
    "test_conftest_dock.py",
    "test_daemon_insights.py",
    "test_dispatch.py",
    "test_docs_current_worktree.py",
    "test_enrollment.py",
    "test_builder_trial.py",
    "test_enrollment_git.py",
    "test_epic_start.py",
    "test_feature_flag_rules.py",
    "test_feature_flags_git.py",
    "test_first_run_walkthrough.py",
    "test_frozen_bundle.py",
    "test_git_fingerprint.py",
    "test_goal_readiness.py",
    "test_ios_profile_privacy_preflight.py",
    "test_launch_accounts.py",
    "test_launch_helper.py",
    "test_manual_check_case_sensitive_image.py",
    "test_mission_local.py",
    "test_mission_tabs.py",
    "test_no_changelog.py",
    "test_notify_script.py",
    "test_phone_archive_check.py",
    "test_phone_run_check.py",
    "test_pre_deploy_review_fixes.py",
    "test_product_name.py",
    "test_project_git.py",
    "test_project_scripts.py",
    "test_pty_clear_successor.py",
    "test_relay_latency_bench.py",
    "test_relay_ws_server.py",
    "test_release_version.py",
    "test_review_run_api.py",
    "test_rules_after_update.py",
    "test_scouting.py",
    "test_scouting_api.py",
    "test_scouting_lane.py",
    "test_scouting_rules.py",
    "test_scouting_skill.py",
    "test_security_audit_upstream.py",
    "test_ship_brief_eval.py",
    "test_ship_close_out.py",
    "test_ship_close_out_plan_mode.py",
    "test_ship_close_out_done_mode.py",
    "test_ship_gate.py",
    "test_simulator_lock.py",
    "test_ship_gate_worktree.py",
    "test_ship_observed.py",
    "test_shunt_check_loop.py",
    "test_shunt_research.py",
    "test_shunt_wrappers.py",
    "test_queue_open_link.py",
    "test_semgrep_gate.py",
    "test_shunt_account.py",
    "test_skill_lint.py",
    "test_skill_lint_reference_files.py",
    "test_skill_load_context.py",
    "test_slow_tier.py",
    "test_sse_frame_audit.py",
    "test_stray_dependency.py",
    "test_suite_line_report.py",
    "test_fault_box.py",
    "test_fault_check.py",
    "test_line_record.py",
    "test_suite_places.py",
    "test_run_tmp.py",
    "test_suite_lock.py",
    "test_quiet_mac.py",
    "test_swift_build.py",
    "test_taste_planning.py",
    "test_tests_first.py",
    "test_touched_tests.py",
    "test_work_record_api.py",
    "test_worker_share.py",
    "test_worktree_copies.py",
    "test_worktree_managed_ignore.py",
    "test_worktree_remove.py",
    "test_worktrees_read.py",
})

#: ``(file that defines the fixture, fixture name)``: a test whose fixture
#: closure reaches one of these is slow.
SLOW_FIXTURES: frozenset[tuple[str, str]] = frozenset({
    # Fixtures whose tests spawn git, a shell or an interpreter.
    ("test_phone_library.py", "library_out"),
    ("conftest.py", "enforce_enrolment"),
    ("test_channel_reload.py", "rig"),
    ("test_build_check.py", "fake_repo"),
    ("test_agents_poll.py", "fake_cli"),
    ("test_codex_attribution_freshness.py", "late_terminal"),
    ("test_git_read_hardening.py", "trap"),
    ("test_magpie_phone.py", "magpie"),
    ("test_merges.py", "repo"),
    ("test_pty_persist.py", "persist_host"),
    ("test_review_run_api.py", "project"),
    ("test_work_record.py", "repo"),
    ("test_board_facets.py", "probe"),
    ("test_worktrees.py", "repo"),
    # A git template built once per module and copied per test.
    ("test_merge_card.py", "repo"),
    ("test_merge_card.py", "_template_repo"),
    ("test_dispatch_worktree.py", "repo"),
    ("test_dispatch_worktree.py", "_template_repo"),
    ("test_merge_batch.py", "_second_template"),
    # A Swift program built through tests/swift_build.py, once per module.
    ("test_chat_cards_swift.py", "ran"),
    ("test_chat_cards_swift.py", "naming"),
    ("test_work_in_hand_swift.py", "ran"),
    ("test_comm_chat.py", "ran"),
    ("test_comm_fold.py", "ran"),
    ("test_comm_receipt_helpers.py", "ran"),
    ("test_agent_state_mark.py", "table"),
    ("test_comm_rules.py", "probe"),
    ("test_sent_pictures.py", "split"),
    ("test_markdown_blocks.py", "outputs"),
    ("test_prepare_clock.py", "probe"),
    ("test_deploy_rules.py", "rules_bin"),
    ("test_phone_ask_first.py", "rules"),
    ("test_phone_live_group.py", "live_bin"),
    ("test_ledger_week.py", "week"),
    ("test_limit_pressure.py", "pressure"),
    ("test_mac_keyboard_and_layout.py", "probe"),
    ("test_notification_face.py", "face_bin"),
    ("test_pake_pairing.py", "swift_client"),
    ("test_relay_pass.py", "swift_pass"),
    ("test_phone_away_connect.py", "rules"),
    ("test_panel_keyboard_reach.py", "triage_probe"),
    ("test_phone_action_queue.py", "queue_bin"),
    ("test_phone_background_grace.py", "grace_bin"),
    ("test_phone_batch_refine.py", "rule_bin"),
    ("test_phone_batch_start.py", "rule_bin"),
    ("test_phone_board_project_filter.py", "probe"),
    ("test_phone_picture_order.py", "order_bin"),
    ("test_phone_voice_ask.py", "probe"),
    ("test_chief_voice.py", "probe"),
    ("test_phone_board_search.py", "search_bin"),
    ("test_phone_card_batch_rank.py", "rank_bin"),
    ("test_phone_card_account_line.py", "account_bin"),
    ("test_phone_card_hold.py", "rule_bin"),
    ("test_phone_card_sheet_swipe.py", "rules_binary"),
    ("test_phone_card_swipe.py", "rule_bin"),
    ("test_phone_flags_screen.py", "probe"),
    ("test_phone_inbox.py", "binaries"),
    ("test_phone_mac_power.py", "probe"),
    ("test_phone_message_field.py", "rules_binary"),
    ("test_phone_mission_pages.py", "rules_binary"),
    ("test_phone_place.py", "place_bin"),
    ("test_phone_plans.py", "plans_bin"),
    ("test_phone_prepare_parity.py", "probe"),
    ("test_phone_rebuild_away.py", "table"),
    ("test_phone_sheet_lead.py", "rules_binary"),
    ("test_phone_sheet_position.py", "rules_binary"),
    ("test_phone_sheet_swipe.py", "rules_binary"),
    ("test_phone_terminal_pages.py", "rules_binary"),
    ("test_phone_sheets.py", "rules_binary"),
    ("test_phone_agents.py", "ran"),
    ("test_phone_history_magpie.py", "rules_binary"),
    ("test_phone_tabs_and_search.py", "ran"),
    ("test_phone_widget_reload_budget.py", "budget_bin"),
    ("test_review_rules.py", "probe"),
    ("test_scout_reports_surface.py", "shared_bin"),
    ("test_work_report_parse.py", "probe"),
})

#: The programs whose spawn makes a test slow, by basename. Any ``python*``
#: and ``sys.executable`` count too (``_slow_program``).
SLOW_PROGRAMS: frozenset[str] = frozenset({
    "git", "swiftc", "swift", "swift-frontend", "xcrun", "xcodebuild",
    "hdiutil", "bash", "sh", "zsh", "node",
})

HINT = ("add the module to SLOW_MODULES or the fixture to SLOW_FIXTURES "
        "in tests/slow_tier.py")

_lock = threading.Lock()
_stack: list[pytest.Item] = []
_phase: dict[str, str] = {}
_charged: dict[str, list[tuple[str, str]]] = {}
_wrapped = False


def note(reason: str) -> None:
    """Charge ``reason`` to the running test, as a spawn would be."""
    with _lock:
        if not _stack:
            return
        item = _stack[-1]
        _charged.setdefault(item.nodeid, []).append(
            (reason, _phase.get(item.nodeid, "setup")))


def _shebang_program(path: str) -> str | None:
    """The slow interpreter a script started by ``path`` names on its ``#!``
    line (``env`` looked through), or ``None``. Never raises."""
    if os.sep not in path:
        return None
    try:
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as handle:
            head = handle.read(256)
        if not head.startswith(b"#!"):
            return None
        tokens = head[2:].split(b"\n", 1)[0].decode("utf-8").split()
        if not tokens:
            return None
        interpreter = os.path.basename(tokens[0])
        if interpreter == "env":
            rest = [t for t in tokens[1:] if not t.startswith("-")]
            if not rest:
                return None
            interpreter = os.path.basename(rest[0])
    except (OSError, ValueError):
        return None
    if interpreter in SLOW_PROGRAMS or interpreter.startswith("python"):
        return interpreter
    return None


def _slow_program(argv0: str) -> str | None:
    name = os.path.basename(argv0)
    if name in SLOW_PROGRAMS or name.startswith("python"):
        return name
    try:
        if os.path.realpath(argv0) == os.path.realpath(sys.executable):
            return name
    except (OSError, ValueError):
        return None
    return _shebang_program(argv0)


def _program_of(args, executable, shell) -> str | None:
    if shell:
        return "sh"
    if executable:
        return _slow_program(os.fsdecode(executable))
    if isinstance(args, (str, bytes, os.PathLike)):
        return _slow_program(os.fsdecode(args))
    try:
        first = list(args)[0]
    except (IndexError, TypeError):
        return None
    return _slow_program(os.fsdecode(first))


def _wrap_popen() -> None:
    global _wrapped
    if _wrapped:
        return
    original = subprocess.Popen._execute_child
    signature = inspect.signature(original)

    def _execute_child(self, *args, **kwargs):
        try:
            bound = signature.bind(self, *args, **kwargs).arguments
            program = _program_of(bound.get("args"), bound.get("executable"),
                                  bound.get("shell"))
        except TypeError:
            program = None
        if program:
            note(program)
        return original(self, *args, **kwargs)

    subprocess.Popen._execute_child = _execute_child
    _wrapped = True


def _defining_file(fixturedef) -> str:
    func = inspect.unwrap(getattr(fixturedef, "func", None) or (lambda: None))
    func = getattr(func, "__func__", func)
    code = getattr(func, "__code__", None)
    return os.path.basename(code.co_filename) if code else ""


def is_slow(item: pytest.Item) -> bool:
    """The registry's answer for ``item``: its file is listed, or a fixture
    in its closure is."""
    if os.path.basename(str(item.path)) in SLOW_MODULES:
        return True
    info = getattr(item, "_fixtureinfo", None)
    for argname, defs in getattr(info, "name2fixturedefs", {}).items():
        for fixturedef in defs:
            if (_defining_file(fixturedef), argname) in SLOW_FIXTURES:
                return True
    return False


def pytest_configure(config):
    _wrap_popen()


def pytest_collection_modifyitems(config, items):
    for item in items:
        if is_slow(item) and item.get_closest_marker("slow") is None:
            item.add_marker(pytest.mark.slow)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item, nextitem):
    with _lock:
        _stack.append(item)
        _charged.pop(item.nodeid, None)
    try:
        return (yield)
    finally:
        with _lock:
            if _stack and _stack[-1] is item:
                _stack.pop()
            elif item in _stack:
                _stack.remove(item)
            _phase.pop(item.nodeid, None)
            _charged.pop(item.nodeid, None)


def _enter(item, when: str) -> None:
    with _lock:
        _phase[item.nodeid] = when


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    _enter(item, "setup")
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_call(item):
    _enter(item, "call")
    return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item, nextitem):
    _enter(item, "teardown")
    return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.when != "teardown":
        return report
    with _lock:
        charged = _charged.pop(item.nodeid, [])
    if charged and item.get_closest_marker("slow") is None:
        seen: dict[str, list[str]] = {}
        for program, phase in charged:
            phases = seen.setdefault(program, [])
            if phase not in phases:
                phases.append(phase)
        named = ", ".join(f"{p} ({'/'.join(ph)})" for p, ph in sorted(seen.items()))
        report.outcome = "failed"
        report.longrepr = (f"slow_tier: spawned {named} without the slow marker; "
                           f"{HINT}")
    return report
