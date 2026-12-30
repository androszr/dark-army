"""The tests of our own build and test machinery, and what wakes each.

Their subject is a tool under ``tools/``, the ``/buildidea`` gate or the build
script, never the app. A landing, a card's small runs and a build's closing run
leave a file out while nothing it reads has changed; it still runs whole on
every push (CI), in a deploy and wherever nobody could say what changed.

``TOOLING`` maps each file to the paths that wake it, from the repository root;
a path ending in ``/`` or ``_`` is a prefix. ``test_tooling_tier.py`` fails for
a file that reaches a part of the product it does not list, or that is a safety
test. To add one: list every path it reads. ``docs/ship-efficiency.md``,
*Tests of the test tools*.

Also a pytest plugin, registered by ``conftest.py``: it skips the files named in
``DARK_ARMY_TOOLING_ASLEEP``, and only those registered here. Imported by
``tools/touched_tests.py`` under a bare ``python3``: standard library only.
"""
from __future__ import annotations

import os

ENV = "DARK_ARMY_TOOLING_ASLEEP"

#: A change here can change any run, so nothing sleeps. (`slow_tier.py` and the
#: other lists of names do not: they change with most cards.)
ALWAYS: tuple[str, ...] = (
    "host/pytest.ini", "host/conftest.py", "host/requirements",
    "host/tests/conftest.py", "host/tests/__init__.py",
    "host/tests/tooling_tier.py", "host/tests/state_fence.py",
    "host/tests/balance.py", "host/tests/gate_setup.py",
    "host/tests/worker_share.py", "tools/run_tmp.py",
)
_GATE = (".claude/skills/buildidea/gate.sh",
         ".claude/skills/buildidea/low-priority.sh")
_PACK = ("host/dark_army_menubar/agent_pack/",)
_PACK_GATE = ("host/dark_army_menubar/agent_pack/template/.claude/skills/buildidea/",)
_LINE = ("tools/suite_lock.py", "tools/quiet_mac.py", "tools/phone_test_guard.py",
         "tools/phone_run_check.py", "tools/phone_archive_check.py")
_PICKER = ("tools/touched_tests.py", "host/tests/guard_tier.py",
           "host/tests/swift_pin_keep.py")

TOOLING: dict[str, tuple[str, ...]] = {
    "test_agent_pack_gate.py": (*_GATE, *_PACK),
    "test_brief_packet.py": (".claude/skills/buildidea/", ".claude/agents/",
                             ".codex/agents/", ".grok/agents/", *_PACK_GATE,
                             "host/tests/fixtures/brief_packet/",
                             "host/tests/fixtures/plan_filing/",
                             "host/tests/fixtures/ship_efficiency/"),
    "test_build_check.py": ("host/build.sh", "host/setup.py",
                            "host/dark_army_menubar/build_check.py",
                            "host/dark_army_menubar/app.py", "panel/Package.swift",
                            "tools/semgrep_gate.py"),
    "test_checks_report.py": ("tools/checks_report.py",
                              "tools/suite_line_report.py", "tools/suite_lock.py"),
    "test_ci_workflows_parse.py": (".github/",),
    "test_deploy_suites.py": (*_GATE, *_LINE, *_PICKER, "tools/deploy_suites.py"),
    "test_fault_box.py": ("tools/fault_box.py",),
    "test_fault_check.py": ("tools/fault_", "host/tests/line_record.py",
                            "host/tests/guard_tier.py", "host/tests/swift_pin_keep.py"),
    "test_gate_failing_names.py": (*_GATE, *_PACK_GATE, *_LINE,
                                   "host/tests/fixtures/gate_logs/"),
    "test_landing_check.py": (*_GATE, *_LINE, *_PICKER, "tools/landing_check.py",
                              "tools/suite_budget.py", "tools/train_blame.py",
                              "host/dark_army_daemon/merges.py"),
    "test_other_mac.py": (*_LINE, "tools/other_mac.py",
                          "tools/other_mac_projects.py",
                          "host/dark_army_daemon/machine_",
                          "host/dark_army_daemon/enrollment.py"),
    "test_quiet_mac.py": (*_LINE,),
    "test_run_tmp.py": (*_LINE,),
    "test_ship_brief_eval.py": (*_GATE, ".claude/agents/", "tools/ship_brief_eval.py",
                                ".claude/skills/buildidea/templates/",
                                "tools/ship_efficiency.py", "host/setup.py",
                                "docs/brief-evaluation.md",
                                "host/tests/fixtures/ship_efficiency/"),
    # The briefs' words are `test_ship_gate_briefs.py`, which never sleeps.
    "test_ship_gate.py": (*_GATE, *_PACK_GATE, *_LINE, *_PICKER, ".gitignore",
                          ".claude/agents/bc-verifier.md",
                          ".claude/skills/buildidea/inherited.py"),
    "test_ship_gate_worktree.py": (*_GATE,),
    "test_simulator_lock.py": (*_GATE, *_PACK, *_LINE, *_PICKER,
                               "tools/landing_check.py", "tools/train_blame.py",
                               "host/dark_army_menubar/pack_"),
    "test_suite_lock.py": (*_GATE, *_LINE, "host/tests/fixtures/suite_lock/"),
    "test_suite_places.py": (*_GATE, *_LINE, "host/tests/fixtures/suite_lock/",
                             "host/dark_army_menubar/app.py",
                             "host/dark_army_menubar/preferences.py"),
    "test_touched_tests.py": (*_GATE, *_PICKER),
}

#: On ``guard_tier.PROTECTED_EXTRA`` too (never removed, since they end
#: programs), and tests of a tool all the same.
PROTECTED_TOOLS: frozenset[str] = frozenset({
    "test_suite_lock.py", "test_simulator_lock.py"})


def _wakes(path: str, listed: str) -> bool:
    return path == listed or listed.endswith(("/", "_")) and path.startswith(listed)


def asleep(changed: "list[str]") -> "list[str]":
    """The files a run of this change leaves out, sorted. None on any doubt:
    no path at all, or one that can change every run."""
    if not changed or any(p.startswith(ALWAYS) for p in changed):
        return []
    return sorted(
        name for name, listed in TOOLING.items()
        if not any(_wakes(path, one) for path in changed
                   for one in ("host/tests/" + name, *listed)))


def pytest_ignore_collect(collection_path, config):
    names = os.environ.get(ENV, "")
    if names and collection_path.name in names.split() \
            and collection_path.name in TOOLING:
        return True
    return None
