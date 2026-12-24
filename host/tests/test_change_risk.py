"""How much a finished card's change can hurt (`change_risk.py`).

Contract: `docs/card-worktrees.md`, *How much a finished card's change can
hurt*. The rule, the map read, the store, the decoration, the held-copy token,
analytics and the source pins that keep both clients honest.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import subprocess

import pytest

from dark_army_daemon import analytics, board, change_risk, enrollment

ROOT = pathlib.Path(__file__).resolve().parents[2]
REAL_MAP = ROOT / "docs" / "agent-context.json"

RULES = change_risk.Rules(
    sensitive=("host/dark_army_daemon/api_server.py", "relay/", "relay*.py"),
    docs=("docs/", "plans/", "README.md"))


def _real_rules():
    rules = change_risk.load_rules(ROOT)
    assert rules is not None
    return rules


# --- the rule ---------------------------------------------------------------

def test_docs_only_paths_read_docs():
    assert change_risk.classify(["docs/a.md", "plans/x.md"], RULES,
                                complete=True) == "docs"


def test_one_sensitive_path_among_docs_reads_sensitive():
    assert change_risk.classify(
        ["docs/a.md", "host/dark_army_daemon/api_server.py"], RULES,
        complete=True) == "sensitive"


def test_code_with_no_sensitive_path_reads_ordinary():
    assert change_risk.classify(["host/x.py", "docs/a.md"], RULES,
                                complete=True) == "ordinary"


def test_no_rules_is_no_word():
    assert change_risk.classify(["docs/a.md"], None, complete=True) == ""


def test_no_paths_is_no_word():
    assert change_risk.classify([], RULES, complete=True) == ""


def test_a_cut_list_with_no_sensitive_path_is_no_word():
    assert change_risk.classify(["docs/a.md"], RULES, complete=False) == ""
    assert change_risk.classify(["host/x.py"], RULES, complete=False) == ""


def test_a_cut_list_with_a_sensitive_path_still_reads_sensitive():
    assert change_risk.classify(["relay/api/x.js"], RULES,
                                complete=False) == "sensitive"


def test_a_leading_dot_slash_is_stripped():
    assert change_risk.classify(["./docs/a.md"], RULES, complete=True) == "docs"


def test_normalise_is_the_closed_set():
    assert change_risk.normalise("Sensitive") == "sensitive"
    assert change_risk.normalise("fourth") == ""
    assert change_risk.normalise(None) == ""


def _ship_efficiency():
    spec = importlib.util.spec_from_file_location(
        "ship_efficiency_for_change_risk", ROOT / "tools" / "ship_efficiency.py")
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("path,patterns", [
    ("host/dark_army_daemon/relay_ws.py", ["host/dark_army_daemon/relay*.py"]),
    ("host/a/b/c.py", ["host/*.py"]),
    ("docs/x.md", ["docs/"]),
    ("docsx/x.md", ["docs/"]),
    ("README.md", ["README.md"]),
    ("sub/README.md", ["*/README.md"]),
    ("a/b/README.md", ["*/README.md"]),
    ("relay/api/x.js", ["relay/"]),
    ("relayx/api.js", ["relay/"]),
    ("x.py", []),
    ("x.py", ["y.py", "x.py"]),
    ("X.PY", ["x.py"]),
])
def test_matches_equals_the_ship_efficiency_matcher(path, patterns):
    assert change_risk.matches(path, patterns) == \
        _ship_efficiency()._matches(path, patterns)


# --- the map ----------------------------------------------------------------

def _write_map(root, body):
    (root / "docs").mkdir(parents=True, exist_ok=True)
    path = root / "docs" / "agent-context.json"
    path.write_text(body if isinstance(body, str) else json.dumps(body))
    return path


def test_load_rules_reads_a_good_map(tmp_path):
    _write_map(tmp_path, {"change_risk": {"sensitive": ["a/"], "docs": ["d/"]}})
    rules = change_risk.load_rules(tmp_path)
    assert rules == change_risk.Rules(("a/",), ("d/",))


@pytest.mark.parametrize("body", [
    "not json",
    {"other": 1},
    {"change_risk": []},
    {"change_risk": {"sensitive": "a/", "docs": []}},
    {"change_risk": {"sensitive": [1], "docs": []}},
    {"change_risk": {"sensitive": []}},
    [],
])
def test_load_rules_gives_none_for_a_bad_map(tmp_path, body):
    _write_map(tmp_path, body)
    assert change_risk.load_rules(tmp_path) is None


def test_load_rules_none_for_missing_oversize_and_directory(tmp_path, monkeypatch):
    assert change_risk.load_rules(tmp_path) is None
    path = _write_map(tmp_path, {"change_risk": {"sensitive": [], "docs": []}})
    monkeypatch.setattr(change_risk, "MAX_MAP_BYTES", 5)
    assert change_risk.load_rules(tmp_path) is None
    path.unlink()
    path.mkdir()
    monkeypatch.undo()
    assert change_risk.load_rules(tmp_path) is None


def test_load_rules_is_memoised_until_the_file_changes(tmp_path):
    path = _write_map(tmp_path, {"change_risk": {"sensitive": ["a/"], "docs": []}})
    first = change_risk.load_rules(tmp_path)
    assert change_risk.load_rules(tmp_path) is first
    path.write_text(json.dumps(
        {"change_risk": {"sensitive": ["bb/"], "docs": []}}))
    assert change_risk.load_rules(tmp_path).sensitive == ("bb/",)


# --- the success criterion, against this repository's own map ---------------

def test_success_criterion_docs():
    assert change_risk.classify(["docs/card-worktrees.md", "plans/x.md"],
                                _real_rules(), complete=True) == "docs"


def test_success_criterion_api_server():
    assert change_risk.classify(
        ["host/dark_army_daemon/api_server.py", "docs/x.md"],
        _real_rules(), complete=True) == "sensitive"


def test_every_sensitive_pattern_matches_a_tracked_path():
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=str(ROOT), capture_output=True, text=True,
        check=True).stdout.splitlines()
    for pattern in _real_rules().sensitive:
        assert any(change_risk.matches(p, [pattern]) for p in tracked), pattern


# --- the store --------------------------------------------------------------

@pytest.fixture()
def store(tmp_path):
    s = board.BoardStore(tmp_path / "board.db")
    s.connect()
    yield s
    s.close()


def _rows(*paths):
    return [{"path": p, "added": 1, "removed": 0, "binary": False,
             "new": False} for p in paths]


def _done_card(store, root="/r"):
    card, _ = store.create({"title": "t", "project": "p", "root": root,
                            "prompt": "x", "tool": "claude",
                            "column_name": "done"})
    return card["id"]


def test_the_view_token_moves_when_the_label_lands_and_the_membership_token_does_not(store):
    cid = _done_card(store)
    store.open_run(cid, 1.0, "/r", "abc")
    store.close_run(cid, 1.0, "s", "closed", "r", "t", _rows("a.py"), True)
    count, member, view = store.done_tokens()
    store.close_run(cid, 1.0, "s", "closed", "r", "t", _rows("a.py"), True,
                    change_risk="sensitive")
    count2, member2, view2 = store.done_tokens()
    assert (count, member) == (count2, member2)
    assert view != view2
    assert store.run_headlines()[cid]["change_risk"] == "sensitive"


# --- end to end --------------------------------------------------------------

def _git(root, *args):
    subprocess.run(["git", *args], cwd=str(root), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _repo(tmp_path, with_map=True):
    root = tmp_path / "proj"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "T")
    (root / "a.py").write_text("one\n")
    (root / "docs").mkdir()
    (root / "docs" / "a.md").write_text("x\n")
    (root / "host" / "dark_army_daemon").mkdir(parents=True)
    (root / "host" / "dark_army_daemon" / "api_server.py").write_text("x\n")
    if with_map:
        (root / "docs" / "agent-context.json").write_text(REAL_MAP.read_text())
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "first")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(root),
                          capture_output=True, text=True, check=True).stdout.strip()
    return root, head


async def _finish(tmp_path, monkeypatch, root, head, edits, diff_root=None):
    from dark_army_daemon.board import BoardStore
    from dark_army_daemon.daemon import BobDaemon

    daemon = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: str(cwd))

    async def quiet():
        return None

    monkeypatch.setattr(daemon, "_publish_board", quiet)
    card, _ = store.create({"title": "t", "project": "proj", "root": str(root),
                            "prompt": "x", "tool": "claude",
                            "column_name": "backlog"})
    cid = card["id"]
    folder = diff_root or root
    store.open_run(cid, 5.0, str(folder), head)
    for rel, text in edits.items():
        target = folder / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    await daemon._collect_work_record(cid, "s1", str(folder), 5.0, "closed",
                                      "report", "tldr")
    return daemon, store, cid


def _card_in(daemon, cid):
    return next(c for c in daemon._build_board_state()["cards"]
                if c["id"] == cid)


def _move(store, cid, column):
    ok = store.update(cid, {"column_name": column})
    assert ok[0] is not None, ok


@pytest.mark.asyncio
async def test_end_to_end_docs_only_card_reads_docs(tmp_path, monkeypatch):
    root, head = _repo(tmp_path)
    daemon, store, cid = await _finish(
        tmp_path, monkeypatch, root, head, {"docs/a.md": "changed\n"})
    try:
        _move(store, cid, "done")
        card = _card_in(daemon, cid)
        assert card["change_risk"] == "docs"
        assert "change_risk" not in card["work_record"]
        _move(store, cid, "in_progress")
        moved = _card_in(daemon, cid)
        assert "change_risk" not in moved
        assert "change_risk" not in moved["work_record"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_end_to_end_api_server_card_reads_sensitive(tmp_path, monkeypatch):
    root, head = _repo(tmp_path)
    daemon, store, cid = await _finish(
        tmp_path, monkeypatch, root, head,
        {"host/dark_army_daemon/api_server.py": "changed\n"})
    try:
        _move(store, cid, "done")
        assert _card_in(daemon, cid)["change_risk"] == "sensitive"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_end_to_end_ordinary_code_reads_ordinary(tmp_path, monkeypatch):
    root, head = _repo(tmp_path)
    daemon, store, cid = await _finish(
        tmp_path, monkeypatch, root, head, {"a.py": "two\n"})
    try:
        _move(store, cid, "done")
        assert _card_in(daemon, cid)["change_risk"] == "ordinary"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_end_to_end_a_project_with_no_map_has_no_word(tmp_path, monkeypatch):
    root, head = _repo(tmp_path, with_map=False)
    daemon, store, cid = await _finish(
        tmp_path, monkeypatch, root, head, {"docs/a.md": "changed\n"})
    try:
        _move(store, cid, "done")
        assert "change_risk" not in _card_in(daemon, cid)
        assert store.run_for(cid)["change_risk"] == ""
    finally:
        store.close()


@pytest.mark.asyncio
async def test_end_to_end_a_worktree_side_map_cannot_lower_the_label(
        tmp_path, monkeypatch):
    root, head = _repo(tmp_path)
    tree = tmp_path / "proj" / ".worktrees" / "card-x"
    _git(root, "worktree", "add", "-q", "-b", "card/x", str(tree))
    empty = {"change_risk": {"sensitive": [], "docs": ["docs/"]}}
    daemon, store, cid = await _finish(
        tmp_path, monkeypatch, root, head,
        {"docs/agent-context.json": json.dumps(empty),
         "host/dark_army_daemon/api_server.py": "changed\n"},
        diff_root=tree)
    try:
        _move(store, cid, "done")
        assert _card_in(daemon, cid)["change_risk"] == "sensitive"
    finally:
        store.close()


# --- analytics and source pins ----------------------------------------------

def test_analytics_keeps_the_risk_property():
    event, props = analytics.event_from_diary(
        "card_work_recorded", {"detail": {"risk": "docs", "files": 2}})
    assert props["risk"] == "docs" and props["files"] == 2


def _text(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_source_pins():
    for rel in ("panel/Sources/BobPanel/RunHealth.swift",
                "ios/BobPhone/RunHealth.swift"):
        assert "enum ChangeRiskLabel" in _text(rel)
    for rel in ("panel/Sources/BobPanel/BoardCardView.swift",
                "panel/Sources/BobPanel/BoardCardSheet.swift",
                "ios/BobPhone/CardDetailsPage.swift",
                "ios/BobPhone/BoardView.swift"):
        assert "ChangeRiskLabel." in _text(rel), rel
    for rel in ("panel/Sources/BobPanel/CardActionWeight.swift",
                "ios/BobPhone/CardActionWeight.swift"):
        src = _text(rel).lower()
        assert "changerisk" not in src and "change_risk" not in src, rel
    for rel in ("panel/Sources/BobPanel/BoardModels.swift",
                "ios/BobPhone/Models.swift"):
        assert 'case changeRisk = "change_risk"' in _text(rel), rel
    for rel in ("host/dark_army_daemon/daemon_board.py",
                "panel/Sources/BobPanel/BoardModels.swift",
                "ios/BobPhone/Models.swift"):
        assert "changeRiskSupported" not in _text(rel)
        assert "change_risk_supported" not in _text(rel)
    src = _text("host/dark_army_daemon/change_risk.py")
    assert "subprocess" not in src
    assert "sys." + "platform" not in src
