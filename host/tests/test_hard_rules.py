# host/tests/test_hard_rules.py
"""Which hard rules are enforced and which are only asked for
(`hard_rules.py`, `docs/goal-readiness.md`, *Hard rules: enforced or only
asked for*).

The pure module's table tests, then the daemon and the route over a temp
enrolled project: every count, row and route the plan names. The report only
reads; nothing here lets a rule gate a start.
"""
import json
import os
import time
from pathlib import Path

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import dispatch
from dark_army_daemon import enrollment
from dark_army_daemon import hard_rules as hr
from dark_army_daemon import readiness
from dark_army_daemon.api_server import ApiServer, _Request
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


# ── extraction ─────────────────────────────────────────────────────────


def _rules(text, rel="CLAUDE.md"):
    rows, truncated = hr.extract({rel: text})
    return rows, truncated


def test_extract_finds_never_and_always_sentences_with_their_line():
    rows, _ = _rules("# Title\n\nSome words.\nNever push to `main`. Fine.\n"
                     "\n- Always write clear messages.\n")
    assert [r["text"] for r in rows] == [
        "Never push to `main`.", "Always write clear messages."]
    assert [r["source"] for r in rows] == ["CLAUDE.md:3", "CLAUDE.md:6"]


def test_extract_skips_fenced_code():
    rows, _ = _rules("```\nNever do this in a fence.\n```\n~~~\nAlways no.\n~~~\n"
                     "Never outside.\n")
    assert [r["text"] for r in rows] == ["Never outside."]


def test_extract_joins_a_wrapped_bullet_and_starts_at_its_first_line():
    rows, _ = _rules("intro\n\n- You must keep the\n  strip within budget.\n")
    assert rows[0]["text"] == "You must keep the strip within budget."
    assert rows[0]["line"] == 3


@pytest.mark.parametrize("text", [
    "Do not touch it.", "Don't touch it.", "Don\u2019t touch it.",
    "It must hold.", "It must not hold.", "ALWAYS tidy up.",
])
def test_trigger_words_make_a_rule(text):
    rows, _ = _rules(text)
    assert len(rows) == 1


def test_a_sentence_without_a_trigger_is_not_a_rule():
    rows, _ = _rules("The cat sat. Nevertheless it moved.")
    assert rows == []


def test_extract_clamps_dedupes_and_truncates():
    long = "Never " + "x" * 400 + "."
    rows, _ = _rules(long)
    assert len(rows[0]["text"]) == hr.MAX_TEXT_CHARS
    rows, _ = hr.extract({"AGENTS.md": "Never  stash.\n",
                          "CLAUDE.md": "never stash.\n"})
    assert len(rows) == 1 and rows[0]["source"].startswith("AGENTS.md")
    many = "\n".join("- Never do thing %d." % n for n in range(hr.MAX_RULES + 5))
    rows, truncated = _rules(many)
    assert len(rows) == hr.MAX_RULES and truncated is True


def test_the_judgment_marker_marks_its_sentences():
    rows, _ = _rules("Never run `git reset --hard`. <!-- judgment -->\n")
    assert rows[0]["marked"] is True
    assert "judgment" not in rows[0]["text"]
    assert hr.classify(rows[0])["kind"] == hr.JUDGMENT


# ── subjects ───────────────────────────────────────────────────────────


def test_subjects_find_backticked_commands_paths_and_test_files():
    got = hr.subjects("Never run `git reset --hard` or edit `docs/a.txt`; "
                      "keep `test_x.py` and `FooTests.swift` green, `ls`.")
    assert got == ["git reset --hard", "docs/a.txt", "test_x.py",
                   "FooTests.swift"]


def test_word_subjects_need_the_word_git():
    assert hr.subjects("Never force-push with git.") == ["git push --force"]
    assert hr.subjects("Never stash in git.") == ["git stash"]
    assert hr.subjects("Never stash your feelings.") == []
    assert hr.subjects("Never reset --hard in git.") == ["git reset --hard"]


# ── deny_covers ────────────────────────────────────────────────────────


@pytest.mark.parametrize("rule,subject,covered", [
    ("Bash(git reset:*)", "git reset --hard", True),
    ("Bash(git reset:*)", "git reset", True),
    ("Bash(git reset:*)", "git resetx", False),
    ("Bash(git push:*)", "git reset --hard", False),
    ("Bash(git push --force*)", "git push --force", True),
    # A trailing ` *` also bars the bare command.
    ("Bash(git restore *)", "git restore", True),
    ("Bash(git clean *)", "git clean", True),
    ("Bash(git clean *)", "git cleanup", False),
    ("Read(**/.dark-army/key)", ".dark-army/key", True),
    ("Read(**/.dark-army/key)", "a/b/.dark-army/key", True),
    ("Edit(**/.dark-army/worktree-setup.sh)", ".dark-army/worktree-setup.sh",
     True),
    ("Read(~/.dark-army/api-token)", "~/.dark-army/api-token", True),
    ("Read(**/.dark-army/key)", "git reset --hard", False),
    ("WebFetch(domain:x.com)", "x.com", False),
    ("Bash", "git reset", False),
    ("", "git reset", False),
])
def test_deny_covers_table(rule, subject, covered):
    assert hr.deny_covers(rule, subject) is covered


# ── classification ─────────────────────────────────────────────────────


def _row(text="Never run `git reset --hard`."):
    rows, _ = _rules(text)
    return rows[0]


FILTER_WORKFLOW = """name: phone
on:
  push:
    paths:
      - 'host/**'
      - 'ios/**'
      - 'tests/'
jobs:
  a:
    steps:
      - name: grep host/ wholesale
        run: xcodebuild test -scheme X
      - run: |
          ruff check .
          pytest -q
"""


def test_a_deny_row_enforces_and_names_the_row_and_file():
    got = hr.classify(_row(), deny=[("Bash(git reset:*)", "settings.json")])
    assert got["kind"] == hr.DENY
    assert got["how"] == "Blocked by Bash(git reset:*) in settings.json"


def test_deny_beats_ask_beats_hook_beats_ci():
    hooks = [{"event": "PreToolUse", "file": "s", "text": "git reset --hard"}]
    flows = [("w.yml", "run: git reset --hard")]
    ask = [("Bash(git reset:*)", "s")]
    deny = [("Bash(git reset:*)", "s")]
    assert hr.classify(_row(), deny=deny, ask=ask, hooks=hooks,
                       workflows=flows)["kind"] == hr.DENY
    assert hr.classify(_row(), ask=ask, hooks=hooks,
                       workflows=flows)["kind"] == hr.ASK
    assert hr.classify(_row(), hooks=hooks, workflows=flows)["kind"] == hr.HOOK
    # A workflow running the barred command is no block (see below); CI
    # enforces an obligation: "Always run X" with X in a `run:`.
    assert hr.classify(_row(), workflows=flows)["kind"] == hr.PROSE
    pos = _row("Always run `git reset --hard` first.")
    assert hr.classify(pos, workflows=flows)["kind"] == hr.CI


def test_bypass_permissions_demotes_ask_to_prose():
    got = hr.classify(_row(), ask=[("Bash(git reset:*)", "s")], bypass=True)
    assert got["kind"] == hr.PROSE
    assert "Only asked for" in got["how"]


def test_a_hook_counts_only_on_a_literal_subject_and_its_own_events():
    hooks = [{"event": "Stop", "file": "s", "text": "run git reset --hard x"}]
    assert hr.classify(_row(), hooks=hooks)["kind"] == hr.HOOK
    other = [{"event": "SessionStart", "file": "s", "text": "git reset --hard"}]
    assert hr.classify(_row(), hooks=other)["kind"] == hr.PROSE
    miss = [{"event": "Stop", "file": "s", "text": "git reset"}]
    assert hr.classify(_row(), hooks=miss)["kind"] == hr.PROSE


def test_dark_armys_own_reporting_hook_never_counts():
    hooks = [{"event": "PreToolUse", "file": "s",
              "text": "~/.dark-army/dark-army-notify git reset --hard"}]
    assert hr.classify(_row(), hooks=hooks)["kind"] == hr.PROSE


def test_a_workflow_running_the_command_verbatim_is_ci():
    row = _row("Always run `ruff check .` first.")
    got = hr.classify(row, workflows=[(".github/workflows/ci.yml",
                                       "run: ruff check .")])
    assert got["kind"] == hr.CI
    assert got["how"] == "Run by CI: .github/workflows/ci.yml"


def test_a_present_test_file_with_a_runner_in_a_workflow_is_ci():
    row = _row("Always keep `test_thing.py` green.")
    flows = [("w.yml", "run: pytest -q")]
    assert hr.classify(row, workflows=flows,
                       tests_present={"test_thing.py"})["kind"] == hr.CI
    assert hr.classify(row, workflows=flows)["kind"] == hr.JUDGMENT
    assert hr.classify(row, workflows=[("w.yml", "run: echo hi")],
                       tests_present={"test_thing.py"})["kind"] == hr.JUDGMENT


def test_no_subject_is_judgement():
    got = hr.classify(_row("Always write clear messages."))
    assert got["kind"] == hr.JUDGMENT
    assert got["how"] == "Nothing a machine can check"


def test_a_subject_nothing_covers_is_only_asked_for():
    got = hr.classify(_row())
    assert got["kind"] == hr.PROSE
    assert got["how"] == "Only asked for \u2014 nothing stops it"


# ── summary and line ───────────────────────────────────────────────────


def _kinds(*kinds):
    return [{"kind": k} for k in kinds]


def test_summary_counts_and_the_line_wording():
    s = hr.summary(_kinds(hr.PROSE, hr.PROSE, hr.PROSE, hr.DENY, hr.ASK,
                          hr.HOOK, hr.CI, hr.JUDGMENT))
    assert (s["total"], s["enforced"], s["judgment"], s["prose_only"]) \
        == (8, 4, 1, 3)
    assert s["line"] == ("3 rules are only asked for \u00b7 4 enforced "
                         "\u00b7 1 left to judgement")


def test_the_line_is_singular_for_one_and_says_none_at_zero():
    assert hr.summary(_kinds(hr.PROSE))["line"].startswith(
        "1 rule is only asked for \u00b7")
    zero = hr.summary(_kinds(hr.DENY, hr.JUDGMENT))["line"]
    assert zero == ("No checkable rule is only asked for \u00b7 1 enforced "
                    "\u00b7 1 left to judgement")


def test_the_line_never_runs_past_its_cap():
    big = {"prose_only": 10 ** 200, "enforced": 10 ** 200,
           "judgment": 10 ** 200}
    assert len(hr.line(big)) <= readiness.MAX_FIX_CHARS == hr.MAX_LINE_CHARS


def test_every_launch_prompt_rule_is_in_dispatch():
    source = Path(dispatch.__file__).read_text()
    for subject, words in hr.LAUNCH_PROMPT_RULES:
        assert words in source, words
        assert subject.startswith("git ")
    assert "git reset --hard" in dict(hr.LAUNCH_PROMPT_RULES)
    assert all(r["source"] == hr.LAUNCH_SOURCE for r in hr.launch_rows())


def test_the_module_is_pure_and_dispatch_never_names_it():
    text = Path(hr.__file__).read_text()
    for banned in ("import os", "import subprocess", "open(", "import json"):
        assert banned not in text
    assert "hard_rules" not in Path(dispatch.__file__).read_text()


# ── the daemon, the snapshot, the goal card and the route ──────────────


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "CLAUDE.md").write_text(
        "# Rules\n\n- Never run `git reset --hard`.\n"
        "- Never `git push --force`.\n- Always write clear messages.\n")
    (root / ".claude").mkdir()
    (root / ".claude" / "settings.json").write_text(json.dumps({
        "permissions": {"deny": ["Bash(git reset:*)"]}}))
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(
        "jobs:\n  a:\n    steps:\n      - run: ruff check .\n")
    return Path(os.path.realpath(root))


@pytest.fixture
def d(tmp_path, project, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    daemon = BobDaemon(sessions_path=tmp_path / "sessions.json")
    # No git is spawned: the readiness items read as unknown, the rules
    # (files only) are what these tests are about.
    monkeypatch.setattr(daemon, "_git_checkout", lambda root: False)
    monkeypatch.setattr(daemon, "_git_blocking",
                        lambda *a, **k: (False, b"", ""))
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: {str(project)})
    monkeypatch.setattr(enrollment, "snapshot", lambda: {
        "available": True,
        "enrolled": [{"root": str(project), "label": "proj"}]})

    async def publish():
        return None

    monkeypatch.setattr(daemon, "_publish_board", publish)
    try:
        yield daemon
    finally:
        store.close()


def _measure(d, project):
    """What `_measure_readiness_task` does on the loop, without the hops."""
    summary = d._measure_readiness(str(project))
    rows, _own = d._hard_rules_pending.pop(dispatch.normalise_root(
        str(project)))
    key = dispatch.normalise_root(str(project))
    d._readiness_by_root = {key: {"summary": summary, "stale": False}}
    d._hard_rules_by_root = {key: rows}
    return summary, rows


def test_measuring_a_project_sorts_its_rules(d, project):
    summary, rows = _measure(d, project)
    rules = summary["rules"]
    assert rules["enforced"] >= 1
    assert rules["judgment"] >= 1
    assert rules["prose_only"] >= 1
    by_text = {r["text"]: r for r in rows}
    reset = by_text["Never run `git reset --hard`."]
    assert reset["kind"] == hr.DENY
    assert "Bash(git reset:*)" in reset["how"]
    assert by_text["Never `git push --force`."]["kind"] == hr.PROSE
    assert by_text["Always write clear messages."]["kind"] == hr.JUDGMENT
    assert any(r["source"] == hr.LAUNCH_SOURCE for r in rows)
    assert rows[0]["kind"] == hr.PROSE


def test_a_project_is_walked_only_for_a_test_file_a_rule_names(
        d, project, monkeypatch):
    walked, walk = [], os.walk

    def walking(top, *args, **kwargs):
        walked.append(str(top))
        return walk(top, *args, **kwargs)

    monkeypatch.setattr(os, "walk", walking)
    d._measure_hard_rules(str(project))
    assert str(project) not in walked
    (project / "AGENTS.md").write_text(
        "Always run `test_login.py`.\n\nAlways run `test_gone.py`.\n")
    (project / "tests").mkdir()
    (project / "tests" / "test_login.py").write_text("")
    (project / ".github" / "workflows" / "ci.yml").write_text(
        "jobs:\n  a:\n    steps:\n      - run: pytest -q\n")
    _summary, rows = d._measure_hard_rules(str(project))
    assert walked.count(str(project)) == 1
    # The walk's own answer: the file that is there counts, the other not.
    kinds = {r["subject"]: r["kind"] for r in rows}
    assert kinds["test_login.py"] == hr.CI
    assert kinds["test_gone.py"] != hr.CI


def test_a_measure_leaves_readiness_unchanged_apart_from_rules(d, project):
    with_rules = d._measure_readiness(str(project))
    items = {key: (readiness.NOT_APPLICABLE, "") for key in readiness.KEYS}
    items.update({i["key"]: (i["state"], i["detail"])
                  for i in with_rules["items"]})
    plain = readiness.compose(items,
                              with_rules["root"], with_rules["checked_at"])
    assert {k: v for k, v in with_rules.items() if k != "rules"} == plain


def test_the_snapshot_carries_the_same_rules(d, project):
    summary, _ = _measure(d, project)
    (row,) = d.enrollment_snapshot()["readiness"]["roots"]
    assert row["rules"] == summary["rules"]


def test_a_backlog_goal_card_carries_the_prose_only_count_goal(d, project):
    summary, _ = _measure(d, project)
    goal = {"id": "g1", "kind": "goal", "title": "Goal: X",
            "column_name": "backlog", "plan_path": "", "session_id": "",
            "root": str(project)}
    d._decorate_goal(goal, {}, [goal])
    line = goal["readiness"]["rules"]["line"]
    assert line == summary["rules"]["line"]
    assert "only asked for" in line
    n = summary["rules"]["prose_only"]
    assert line.startswith("%d rules are only asked for" % n)


def test_the_goal_decoration_never_scans(d, project, monkeypatch):
    _measure(d, project)

    def boom(*a, **k):
        raise AssertionError("scanned on the frame path")

    monkeypatch.setattr(d, "_measure_hard_rules", boom)
    goal = {"id": "g1", "kind": "goal", "title": "Goal: X",
            "column_name": "backlog", "plan_path": "", "session_id": "",
            "root": str(project)}
    d._decorate_goal(goal, {}, [goal])
    assert goal["readiness"]["rules"]["line"]


def test_the_scan_never_raises(d, project, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no")

    monkeypatch.setattr(hr, "extract", boom)
    assert d._measure_hard_rules(str(project)) == ({}, [])
    summary = d._measure_readiness(str(project))
    assert "rules" not in summary


def test_a_settings_file_outside_the_root_by_link_is_not_read(
        d, project, tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"permissions": {
        "deny": ["Bash(git push:*)"]}}))
    local = project / ".claude" / "settings.local.json"
    local.symlink_to(outside)
    _, rows = _measure(d, project)
    push = next(r for r in rows if r["text"] == "Never `git push --force`.")
    assert push["kind"] == hr.PROSE


def test_a_hook_script_in_the_root_counts_and_one_outside_is_not_read(
        d, project, tmp_path):
    (project / "guard.sh").write_text("#!/bin/sh\ngrep 'git push --force'\n")
    outside = tmp_path / "elsewhere.sh"
    outside.write_text("git reset --hard\n")
    (project / ".claude" / "settings.json").write_text(json.dumps({
        "hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": "sh %s/guard.sh" % project},
            {"type": "command", "command": "sh %s" % outside}]}]}}))
    _, rows = _measure(d, project)
    by_text = {r["text"]: r for r in rows}
    assert by_text["Never `git push --force`."]["kind"] == hr.HOOK
    assert by_text["Never run `git reset --hard`."]["kind"] == hr.PROSE


class _Tracker:
    def __init__(self):
        self.events = []

    def track(self, event, props=None, **kw):
        self.events.append((event, dict(props or {})))
        return True


def test_counts_are_tracked_once_and_again_only_on_a_change(d, project,
                                                            monkeypatch):
    tracker = _Tracker()
    monkeypatch.setattr(d, "analytics", lambda: tracker)
    summary, _ = _measure(d, project)
    d._track_hard_rules(None, summary["rules"], True)
    d._track_hard_rules(summary["rules"], dict(summary["rules"]), True)
    assert len(tracker.events) == 1
    event, props = tracker.events[0]
    assert event == "hard_rules_counted"
    assert set(props) == {"prose_only", "enforced", "judgment", "total",
                          "own_checkout"}
    assert all(isinstance(v, (int, bool)) for v in props.values())
    changed = dict(summary["rules"], prose_only=summary["rules"][
        "prose_only"] + 1)
    d._track_hard_rules(summary["rules"], changed, False)
    assert len(tracker.events) == 2


@pytest.mark.asyncio
async def test_the_task_stores_the_rows_and_tracks_once(d, project,
                                                       monkeypatch):
    tracker = _Tracker()
    monkeypatch.setattr(d, "analytics", lambda: tracker)
    key = dispatch.normalise_root(str(project))
    await d._measure_readiness_task(key)
    assert d._hard_rules_by_root[key]
    assert d._hard_rules_pending == {}
    assert [e for e, _ in tracker.events] == ["hard_rules_counted"]
    await d._measure_readiness_task(key)
    assert [e for e, _ in tracker.events] == ["hard_rules_counted"]


# ── the route ──────────────────────────────────────────────────────────


def _server(d):
    server = ApiServer(d)
    server.token = "desk-secret"
    server.session_token = "session-secret"
    return server


def _get(token=None, query=""):
    headers = {"host": "127.0.0.1"}
    if token:
        headers["x-bob-token"] = token
    return _Request("GET", "/api/hard-rules", {}, headers, b"")


def test_api_the_desk_token_alone_may_read(d):
    server = _server(d)
    assert server._authorised(_get("desk-secret"))
    assert not server._authorised(_get("session-secret"))
    assert not server._authorised(_get())


def test_api_the_route_is_on_no_other_list():
    assert "/api/hard-rules" not in api_mod.SESSION_READS
    assert "/api/hard-rules" in Path(api_mod.__file__).read_text()
    for name in ("LAN_ACTIONS", "REMOTE_ACTIONS"):
        assert "hard-rules" not in repr(getattr(api_mod.ApiServer, name))
        assert "hard_rules" not in repr(getattr(api_mod.ApiServer, name))


@pytest.mark.asyncio
async def test_api_returns_every_rule_with_a_known_kind(d, project):
    _measure(d, project)
    server = _server(d)
    status, _c, body = await server._hard_rules_for("root=%s" % project)
    assert status == 200
    report = json.loads(body)
    assert report["available"] is True
    assert report["line"] == d._readiness_by_root[
        dispatch.normalise_root(str(project))]["summary"]["rules"]["line"]
    assert report["rules"]
    assert {r["kind"] for r in report["rules"]} <= set(hr.KINDS)
    assert {r["kind"] for r in report["rules"]} >= {
        hr.DENY, hr.PROSE, hr.JUDGMENT}
    for rule in report["rules"]:
        assert {"text", "source", "line", "kind", "how", "subject"} \
            <= set(rule)
    assert "marked" not in json.dumps(report)


@pytest.mark.asyncio
async def test_api_answers_400_404_and_unavailable(d, project, monkeypatch):
    server = _server(d)
    status, _c, _b = await server._hard_rules_for("")
    assert status == 400
    status, _c, _b = await server._hard_rules_for("root=/not/enrolled")
    assert status == 404
    marks = []
    monkeypatch.setattr(d, "_mark_readiness_stale", marks.append)
    status, _c, body = await server._hard_rules_for("root=%s" % project)
    assert status == 200 and json.loads(body) == {"available": False}
    assert marks


@pytest.mark.asyncio
async def test_api_and_the_goal_card_answer_from_the_cache_alone(
        d, project, monkeypatch):
    _measure(d, project)

    def boom(*a, **k):
        raise AssertionError("scanned")

    monkeypatch.setattr(d, "_measure_hard_rules", boom)
    server = _server(d)
    status, _c, body = await server._hard_rules_for("root=%s" % project)
    assert status == 200 and json.loads(body)["available"] is True
    goal = {"id": "g1", "kind": "goal", "column_name": "backlog",
            "plan_path": "", "session_id": "", "root": str(project)}
    d._decorate_goal(goal, {}, [goal])
    assert goal["readiness"]["rules"]


def test_the_report_marks_nothing_but_the_cache_is_filtered_to_enrolled(
        d, project):
    _measure(d, project)
    d._hard_rules_by_root["/gone"] = []
    assert "/gone" not in json.dumps(d.hard_rules_report(str(project)))
    assert d.hard_rules_report("/gone") == {"available": False}


# ── conservative matching: the repairs of the audit ────────────────────


def test_a_paths_filter_is_not_a_command_a_workflow_runs():
    flows = [(".github/workflows/phone-tests.yml", FILTER_WORKFLOW)]
    for text in ("Never grep `host/` wholesale.",
                 "Never touch `ios/` by hand, delete it never.",
                 "Never delete `tests/` here."):
        assert hr.classify(_row(text), workflows=flows)["kind"] in (
            hr.JUDGMENT, hr.PROSE)
        assert hr.classify(_row(text), workflows=flows)["kind"] != hr.CI


def test_run_text_holds_only_run_commands():
    text = hr.run_text(FILTER_WORKFLOW)
    assert "ruff check ." in text and "xcodebuild test" in text
    assert "ios/" not in text and "paths" not in text
    row = _row("Always run `ruff check .` before pushing.")
    assert hr.classify(row, workflows=[("w.yml", FILTER_WORKFLOW)])[
        "kind"] == hr.CI


@pytest.mark.parametrize("span", [
    "/Applications", "/buildidea", "tests/", "ios/", "x/", "/", "~/.claude/jobs/",
    "docs/context-panel.md", "analytics/events.md", "$SCRATCH/build/out",
    ".claude/skills/releasing/SKILL.md",
])
def test_pointers_and_bare_directories_are_not_subjects(span):
    assert hr.subjects("Never delete `%s` by hand." % span) == []
    assert hr.subjects("Always read `%s` first." % span) == []


def test_a_path_is_a_subject_only_with_an_access_verb():
    assert hr.subjects("Never edit `assets/cast/a.png` by hand.") == [
        "assets/cast/a.png"]
    assert hr.subjects("See `assets/cast/a.png` for the art.") == []


def test_a_slash_span_is_never_a_hook_match():
    hooks = [{"event": "PreToolUse", "file": "s",
              "text": "sh /Users/me/check.sh --root /"}]
    row = _row("Never delete `/Users/me/x/y`.")
    assert hr.classify(row, hooks=hooks)["kind"] != hr.HOOK
    row = _row("Never run `find` from the root.")
    hooks = [{"event": "PreToolUse", "file": "s", "text": "grep -rn finding"}]
    assert hr.classify(row, hooks=hooks)["kind"] == hr.PROSE
    hooks = [{"event": "PreToolUse", "file": "s", "text": "deny find /"}]
    assert hr.classify(row, hooks=hooks)["kind"] == hr.HOOK


def test_short_subjects_are_dropped():
    assert hr.subjects("Never run `ab`.") == []


def test_the_commit_push_tag_sentence_names_git_actions_not_a_skill_file():
    got = hr.subjects("Never commit, push, tag, install or release from an "
                      "agent run; see `.claude/skills/releasing/SKILL.md`.")
    assert got == ["git push", "git commit", "git tag"] or sorted(got) == [
        "git commit", "git push", "git tag"]


def test_one_plain_verb_without_git_is_not_a_subject():
    assert hr.subjects("Never push your luck.") == []
    assert hr.subjects("Never tag it by hand.") == []


def test_a_partly_covered_rule_is_prose_and_says_what_is_not():
    row = _row("Never run `git commit`, `git push` or `git checkout`.")
    got = hr.classify(row, deny=[("Bash(git checkout:*)", "s.json")])
    assert got["kind"] == hr.PROSE
    assert got["how"].startswith("Partly: git checkout \u2014 Blocked by")
    assert "nothing stops git commit, git push" in got["how"]
    full = hr.classify(row, deny=[("Bash(git checkout:*)", "s"),
                                  ("Bash(git commit:*)", "s"),
                                  ("Bash(git push:*)", "s")])
    assert full["kind"] == hr.DENY


def test_an_uncovered_thing_to_do_is_judgement_not_a_gap():
    row = _row("Always run `python3 tools/check.py` first.")
    assert hr.classify(row)["kind"] == hr.JUDGMENT


def test_a_covered_thing_to_do_is_still_enforced():
    row = _row("Always run `ruff check .` first.")
    got = hr.classify(row, workflows=[("w.yml", "run: ruff check .")])
    assert got["kind"] == hr.CI


# ── the route, driven through the real request path ────────────────────


class _Writer:
    def __init__(self):
        self.buf = bytearray()

    def write(self, data):
        self.buf.extend(data)

    async def drain(self):
        return None

    def close(self):
        return None

    async def wait_closed(self):
        return None


async def _routed(server, target, token=None):
    import asyncio
    lines = ["GET %s HTTP/1.1" % target, "host: localhost"]
    if token is not None:
        lines.append("x-bob-token: %s" % token)
    reader = asyncio.StreamReader()
    reader.feed_data("\r\n".join(lines + ["", ""]).encode())
    reader.feed_eof()
    writer = _Writer()
    await server._handle_client(reader, writer)
    head, _, body = bytes(writer.buf).partition(b"\r\n\r\n")
    return int(head.split()[1]), body


@pytest.mark.asyncio
async def test_api_routed_gate_403_without_the_desk_token(d, project):
    _measure(d, project)
    server = _server(d)
    target = "/api/hard-rules?root=%s" % project
    for token in (None, "session-secret", "wrong"):
        status, body = await _routed(server, target, token)
        assert status == 403, token
        assert json.loads(body) == {"error": "forbidden"}


@pytest.mark.asyncio
async def test_api_routed_200_400_404_with_the_desk_token(d, project):
    _measure(d, project)
    server = _server(d)
    status, body = await _routed(
        server, "/api/hard-rules?root=%s" % project, "desk-secret")
    assert status == 200
    report = json.loads(body)
    assert report["available"] is True
    assert {r["kind"] for r in report["rules"]} <= set(hr.KINDS)
    status, _b = await _routed(server, "/api/hard-rules", "desk-secret")
    assert status == 400
    status, _b = await _routed(
        server, "/api/hard-rules?root=/not/enrolled", "desk-secret")
    assert status == 404


def test_a_workflow_that_runs_a_barred_command_never_enforces_the_ban():
    flows = [(".github/workflows/ci.yml", "steps:\n  - run: rm -rf build\n")]
    row = _row("Never run `rm -rf build` by hand.")
    assert row["negated"] is True
    got = hr.classify(row, workflows=flows)
    assert got["kind"] == hr.PROSE
    pos = hr.classify(_row("Always run `rm -rf build` first."), workflows=flows)
    assert pos["kind"] == hr.CI


def test_a_negator_past_the_clamp_is_still_seen():
    row = _row("Always " + "x " * 150 + "and never run `rm -rf build`.")
    assert row["negated"] is True and "never" not in row["text"]
    flows = [("w.yml", "run: rm -rf build")]
    assert hr.classify(row, workflows=flows)["kind"] == hr.PROSE


def test_launch_rows_read_once_and_count_as_prohibitions():
    for row in hr.launch_rows():
        assert row["text"].lower().count("never") <= 1
        assert row["negated"] is True
        assert hr.classify(row)["kind"] == hr.PROSE
