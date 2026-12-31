"""Pytest plugin: counts and times a whole run against the test budget
(`tools/suite_budget.py`, `docs/test-budget.md`). Registered by `conftest.py`.

It acts in the controlling process only, on the ids and reports xdist already
hands it, and only when the run is the whole suite: a run of chosen files is
not judged. It writes no file in the repository; in a merge check's detached
commit, `judge` writes the measured overrun down in that commit's git note
(`refs/notes/test-time`). With
`DARK_ARMY_BUDGET_TIMES=<path>` it also writes the run's ids and seconds
there, which is what `suite_budget.py ratchet --times` reads.

Not collected: no `test_` prefix.
"""
from __future__ import annotations

import collections
import importlib.util
import json
import os
from pathlib import Path

ENV = "DARK_ARMY_BUDGET_TIMES"
REPO = Path(__file__).resolve().parents[2]


def whole_run(config, env):
    """Whether this run is the whole suite and nothing narrowed it."""
    opt = config.option
    return (getattr(config.args_source, "name", "") == "TESTPATHS"
            and not env.get("DARK_ARMY_LINE_RECORD")
            # On another Mac (`docs/testing-machines.md`): judged on this one.
            and not env.get("DARK_ARMY_BUDGET_ELSEWHERE")
            and not any(getattr(opt, name, None) for name in (
                "keyword", "markexpr", "deselect", "ignore", "ignore_glob",
                "collectonly", "lf", "maxfail")))


def _budget():
    spec = importlib.util.spec_from_file_location(
        "dark_army_suite_budget", str(REPO / "tools/suite_budget.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Watch:
    def __init__(self, config):
        self.config = config
        self.dump = os.environ.pop(ENV, None)
        self.ids: set = set()
        self.seconds: dict = collections.defaultdict(float)
        self.said: list = []

    def pytest_xdist_node_collection_finished(self, node, ids):
        self.ids.update(ids)

    def pytest_collection_finish(self, session):
        self.ids.update(item.nodeid for item in session.items)

    def pytest_runtest_logreport(self, report):
        self.seconds[report.nodeid.split("[", 1)[0]] += report.duration

    def pytest_sessionfinish(self, session, exitstatus):
        if exitstatus not in (0, 1) or not self.ids \
                or not whole_run(self.config, os.environ):
            return
        if self.dump:
            with open(self.dump, "w", encoding="utf-8") as handle:
                json.dump({
                    "ids": sorted(self.ids), "seconds": self.seconds,
                    "count": collections.Counter(
                        i.split("[", 1)[0] for i in self.ids)}, handle)
        timed = not (os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"))
        try:
            red, self.said = _budget().judge(
                REPO, base=os.environ.get("DARK_ARMY_BUDGET_BASE"),
                suites=("host",), ids=sorted(self.ids),
                measured=dict(self.seconds), timed=timed, protected=False,
                keep=True)
        except Exception as error:  # never the reason a run cannot report
            red, self.said = True, ["test budget: could not be judged: %r" % error]
        if red:
            # `landing_check.Proof` keeps this line: a run red on the budget is
            # never turned green by running its flaky tests again.
            self.said = self.said + ["test budget: red"]
            session.exitstatus = 1

    def pytest_terminal_summary(self, terminalreporter):
        for line in self.said:
            terminalreporter.write_line(line)


def pytest_configure(config):
    if hasattr(config, "workerinput"):
        os.environ.pop(ENV, None)
        return
    if config.pluginmanager.get_plugin("dark-army-budget-watch") is None:
        config.pluginmanager.register(Watch(config), "dark-army-budget-watch")
