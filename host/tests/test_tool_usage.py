"""`tool_usage.py` and the suggestion card it files."""
import asyncio
import json
import time

import pytest

from dark_army_daemon import card_source, paths, tool_usage as tu
from dark_army_daemon import analytics_review as ar
from dark_army_daemon.daemon import BobDaemon

ROOT = "/p/proj"
TODAY = "2026-12-13"


def _fold(store, n, used=(), calls=5, start=0):
    for i in range(n):
        store.fold(ROOT, "s%d" % (start + i), used, calls, 100.0 + i)


def test_server_of():
    assert tu.server_of("mcp__github__create_issue") == "github"
    assert tu.server_of("mcp__claude_ai_Foo__do__it") == "claude_ai_Foo"
    for name in ("Bash", "", None, "mcp__", "mcp__x", "mcp____t", "mcp__x__",
                 "mcp__bad name__t", "mcp__" + "a" * 70 + "__t"):
        assert tu.server_of(name) == ""


def test_dark_armys_own_server_is_never_a_candidate():
    assert tu.server_of("mcp__dark-army__dark_army_add_card") == ""
    assert tu.server_of("mcp__bob__bob_add_card") == ""


def test_the_fold_ignores_short_sessions_and_repeated_ids():
    store = tu.Store()
    assert store.fold(ROOT, "a", {"gh"}, tu.MIN_TOOL_CALLS - 1) is False
    assert store.data["projects"] == {}
    assert store.fold(ROOT, "a", {"gh"}, 5) is True
    assert store.fold(ROOT, "a", set(), 5) is False
    assert store.data["projects"][ROOT]["servers"]["gh"]["unused"] == 0


def test_due_at_five_unused_sessions_in_a_row():
    store = tu.Store()
    store.fold(ROOT, "first", {"gh"}, 5)
    _fold(store, 4)
    assert store.due(ROOT, TODAY) == ""
    _fold(store, 1, start=10)
    assert store.due(ROOT, TODAY) == "gh"
    assert store.unused(ROOT, "gh") == 5


def test_a_use_resets_the_run():
    store = tu.Store()
    store.fold(ROOT, "first", {"gh"}, 5)
    _fold(store, 4)
    store.fold(ROOT, "back", {"gh"}, 5)
    _fold(store, 4, start=20)
    assert store.due(ROOT, TODAY) == ""


def test_a_server_never_used_is_never_suggested():
    store = tu.Store()
    _fold(store, 12)
    assert store.due(ROOT, TODAY) == ""


def test_one_card_per_project_per_day_and_never_the_same_server_twice():
    store = tu.Store()
    store.fold(ROOT, "x", {"a", "b"}, 5)
    _fold(store, 5)
    assert store.due(ROOT, TODAY) in ("a", "b")
    first = store.due(ROOT, TODAY)
    store.record_filed(ROOT, first, TODAY)
    assert store.due_detail(ROOT, TODAY) == ("", "capped_today")
    other = "b" if first == "a" else "a"
    assert store.due(ROOT, "2026-12-14") == other
    store.record_filed(ROOT, other, "2026-12-14")
    assert store.due(ROOT, "2026-12-15") == ""
    assert store.due_detail(ROOT, "2026-12-15") == ("", "")


def test_the_card_words_name_the_server_and_say_nothing_was_changed():
    fields = tu.card_fields(ROOT, "Proj", "gh", 5)
    assert fields["title"] == "Turn off gh in this project's settings"
    assert "Dark Army changed nothing" in fields["summary"]
    assert "never changes any settings itself" in fields["prompt"]
    assert "DA " not in fields["prompt"]


def test_load_is_forward_compatible(tmp_path):
    path = tmp_path / "tool-usage.json"
    path.write_text(json.dumps({"version": 3, "x": 1, "projects": {
        ROOT: {"servers": {"gh": {"unused": 4, "last_used": 1.0, "n": 1},
                           "bad name": {}, "ok": 5},
               "suggested": ["a", 3], "seen": "no", "k": 1},
        "junk": 4}}), encoding="utf-8")
    store = tu.Store.load(path)
    out = store.to_dict()
    assert out["x"] == 1 and out["projects"][ROOT]["k"] == 1
    assert list(out["projects"][ROOT]["servers"]) == ["gh"]
    assert out["projects"][ROOT]["servers"]["gh"]["n"] == 1
    assert out["projects"][ROOT]["suggested"] == ["a"]
    assert out["projects"][ROOT]["seen"] == []
    assert "junk" not in out["projects"]
    assert tu.Store.load(tmp_path / "none.json").data["projects"] == {}


# ── filing through a temp board ──────────────────────────────────────────────

def _daemon(tmp_path):
    return BobDaemon(headless=True, sessions_path=tmp_path / "sessions.json"), None


def _due_store(d, servers=("gh",)):
    store = d._usage_store()
    store.fold(ROOT, "first", set(servers), 5)
    _fold(store, tu.UNUSED_SESSIONS)
    return store


def test_the_suggestion_card_files_into_prep_as_a_workflow_card(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path)
    created = []

    async def create_card(fields, **kw):
        created.append(fields)
        return {"id": "c1", **fields}, ""

    async def board_call(method, *a, **k):
        return []

    monkeypatch.setattr(d, "create_card", create_card)
    monkeypatch.setattr(d, "_board_call", board_call)
    monkeypatch.setattr(d, "_board_projects", lambda: [{"root": ROOT, "name": "Proj"}])
    d._board = object()
    store = _due_store(d)
    asyncio.run(d._file_tool_suggestion(ROOT, "gh"))
    assert len(created) == 1
    card = created[0]
    assert card["column_name"] == "prep" and card["root"] == ROOT
    assert card["project"] == "Proj"
    assert card_source.source_of(card) == "workflow"
    assert card["title"] == "Turn off gh in this project's settings"
    assert store.due(ROOT, ar.local_day(time.time())) == ""
    assert store.data["projects"][ROOT]["suggested"] == ["gh"]


def test_switch_off_files_nothing(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path)
    created = []

    async def create_card(fields, **kw):
        created.append(fields)
        return {"id": "c1"}, ""

    async def board_call(*a, **k):
        return []

    monkeypatch.setattr(d, "create_card", create_card)
    monkeypatch.setattr(d, "_board_call", board_call)
    monkeypatch.setattr(d, "_board_projects", lambda: [])
    d._board = object()
    _due_store(d)
    d.set_tool_suggestions_enabled(False)
    asyncio.run(d._file_tool_suggestion(ROOT, "gh"))
    assert created == []


def test_an_open_card_with_the_same_title_is_never_doubled(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path)
    created = []

    async def create_card(fields, **kw):
        created.append(fields)
        return {"id": "c1"}, ""

    async def board_call(*a, **k):
        return [{"root": ROOT, "column_name": "backlog",
                 "title": "Turn off gh in this project's settings"}]

    monkeypatch.setattr(d, "create_card", create_card)
    monkeypatch.setattr(d, "_board_call", board_call)
    monkeypatch.setattr(d, "_board_projects", lambda: [])
    d._board = object()
    store = _due_store(d)
    asyncio.run(d._file_tool_suggestion(ROOT, "gh"))
    assert created == []
    assert store.data["projects"][ROOT]["suggested"] == ["gh"]


def test_a_closed_board_files_nothing(tmp_path):
    d, _ = _daemon(tmp_path)
    d._board = None
    _due_store(d)
    asyncio.run(d._file_tool_suggestion(ROOT, "gh"))


def test_a_real_card_lands_in_prep_with_no_settings_file_written(tmp_path, monkeypatch):
    """Through `create_card` and a temp board: the card is in Prep, its
    source reads `workflow`, and nothing outside the board and the usage
    store is written."""
    from pathlib import Path
    from dark_army_daemon import board as board_mod
    d = BobDaemon(headless=True, sessions_path=tmp_path / "sessions.json")
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(d, "_board_projects",
                        lambda: [{"root": str(root), "name": "proj"}])
    d._board = board_mod.BoardStore(tmp_path / "board.db")
    d._board.connect()
    written = []
    real_write_text = Path.write_text

    def guard_write_text(self, *a, **k):
        written.append(str(self))
        return real_write_text(self, *a, **k)

    monkeypatch.setattr(Path, "write_text", guard_write_text)
    ustore = d._usage_store()
    ustore.fold(str(root), "first", {"gh"}, 5)
    for i in range(tu.UNUSED_SESSIONS):
        ustore.fold(str(root), "s%d" % i, set(), 5)

    async def go():
        await d._file_tool_suggestion(str(root), "gh")
        return await d._board_call("cards")

    cards = asyncio.run(go())
    assert [c["title"] for c in cards] == ["Turn off gh in this project's settings"]
    assert cards[0]["column_name"] == "prep"
    assert card_source.source_of(cards[0]) == "workflow"
    assert not [w for w in written if "settings" in w or ".claude" in w]


# ── B6: a refused suggestion is not retried, and its skip is told once ───────

def test_a_refused_card_is_recorded_and_never_retried(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path)
    attempts, events = [], []

    async def create_card(fields, **kw):
        attempts.append(fields)
        return None, "that folder is not a project Dark Army can see"

    async def board_call(*a, **k):
        return []

    class T:
        def track(self, event, props=None, **kw):
            events.append((event, props or {}))

    monkeypatch.setattr(d, "create_card", create_card)
    monkeypatch.setattr(d, "_board_call", board_call)
    monkeypatch.setattr(d, "_board_projects", lambda: [])
    monkeypatch.setattr(d, "analytics", lambda: T())
    d._board = object()
    store = _due_store(d)

    async def go():
        await d._file_tool_suggestion(ROOT, "gh")
        assert store.due(ROOT, ar.local_day(time.time())) == ""
        await d._file_tool_suggestion(ROOT, "gh")

    asyncio.run(go())
    assert len(attempts) == 1
    assert store.data["projects"][ROOT]["suggested"] == ["gh"]
    # Refusing does not spend the day's one card.
    assert store.data["projects"][ROOT]["last_filed_day"] == ""
    assert [e for e in events if e[0] == "tool_suggestion_skipped"] \
        == [("tool_suggestion_skipped", {"reason": "refused"})]


def test_a_closed_board_skip_is_told_once(tmp_path, monkeypatch):
    d, _ = _daemon(tmp_path)
    events = []

    class T:
        def track(self, event, props=None, **kw):
            events.append(event)

    monkeypatch.setattr(d, "analytics", lambda: T())
    d._board = None
    _due_store(d)

    async def go():
        for _ in range(3):
            await d._file_tool_suggestion(ROOT, "gh")

    asyncio.run(go())
    assert events == ["tool_suggestion_skipped"]
