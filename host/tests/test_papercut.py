"""Agent papercut reports (`docs/agent-issues.md`, *Papercuts*): the pure
module and the daemon's door, on a real `BoardStore` over a temp `board.db`."""
from __future__ import annotations

import io
import os

import pytest

from dark_army_daemon import analytics
from dark_army_daemon import channel_server as cs
from dark_army_daemon import card_source
from dark_army_daemon import enrollment
from dark_army_daemon import papercut as pc
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

PORT = 51000


@pytest.fixture
def world(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    root = tmp_path / "proj"
    root.mkdir()
    real = os.path.realpath(str(root))
    d._handle_channel_message({
        "type": "channel_attach", "port": PORT, "pid": 4242, "cwd": str(root),
        "session_id": "s1", "is_channel": True, "secret": "chan-secret-0123456789",
        "host": cs.HOST_CLAUDE})
    d._session_states["s1"] = {"pid": 4242, "last_event": 0, "project": "proj"}
    d._agents_snapshot_cache = {"running": [
        {"session_id": "s1", "cwd": str(root), "project": "proj"}]}
    monkeypatch.setattr(d, "_known_project_roots", lambda: {real})
    monkeypatch.setattr(d, "_board_projects",
                        lambda: [{"name": "proj", "root": real}])
    monkeypatch.setattr(enrollment, "root_enrolled",
                        lambda cwd: real if cwd else "")
    from dark_army_daemon import daemon_board
    monkeypatch.setattr(daemon_board, "_find_own_checkout", lambda: "")
    published = []

    async def publish():
        published.append(1)
    monkeypatch.setattr(d, "_publish_board", publish)
    pushes = []
    monkeypatch.setattr(d, "_push_phone_alerts",
                        lambda *a, **k: pushes.append(a), raising=False)
    d._test = {"root": real, "pushes": pushes, "published": published,
               "tmp": tmp_path}
    try:
        yield d, store, real
    finally:
        store.close()


def _args(**over):
    base = {"type": "board_papercut_request", "port": PORT, "pid": 4242,
            "subject_kind": "skill", "subject": "buildidea",
            "tried": "Ran close-out.sh", "expected": "It frees the worktree",
            "happened": "It exited 2 with no output. Nothing was freed.",
            "fix": "Print the reason", "excerpt": "exit 2"}
    base.update(over)
    return base


def _cards(store):
    return [c for c in store.cards() if c["title"].startswith("Papercut: ")]


async def _file(d, **over):
    return await d._handle_board_papercut_request(_args(**over))


# --- the daemon's door ---------------------------------------------------------

@pytest.mark.asyncio
async def test_files_one_prep_card_with_the_four_headings(world):
    d, store, real = world
    reply = await _file(d)
    assert reply["ok"], reply
    [card] = _cards(store)
    assert card["title"].startswith("Papercut: buildidea — ")
    assert card["column_name"] == "prep"
    assert card["filed_by"] == "papercut"
    assert card["finding_key"] == "papercut:skill:buildidea"
    assert card["author"] == "s1"
    assert card["root"] == real
    for heading in ("## What I tried", "## What I expected",
                    "## What happened", "## What would fix it", "## Excerpt"):
        assert heading in card["prompt"]
    assert card_source.source_of(card) == "papercut"


@pytest.mark.asyncio
async def test_no_interruption_by_a_papercut(world):
    d, store, real = world
    before_notes = dict(d._active_notifications) \
        if isinstance(d._active_notifications, dict) else list(d._active_notifications)
    before_counts = d._activity_counts()
    await _file(d)
    assert d._test["pushes"] == []
    after_notes = dict(d._active_notifications) \
        if isinstance(d._active_notifications, dict) else list(d._active_notifications)
    assert after_notes == before_notes
    assert d._activity_counts() == before_counts
    assert {c["column_name"] for c in _cards(store)} == {"prep"}


@pytest.mark.asyncio
async def test_seen_again_adds_a_note_not_a_card(world):
    d, store, real = world
    await _file(d)
    [card] = _cards(store)
    reply = await _file(d, happened="Again it failed. Same exit.")
    assert reply["ok"] and "added to" in reply["detail"]
    assert len(_cards(store)) == 1
    notes = [m for m in store.messages(card["id"])
             if "Papercut seen again" in str(m.get("body") or m.get("text") or "")]
    assert len(notes) == 1
    store.update(card["id"], {"column_name": "done"})
    d._papercut_ledger = pc.Ledger()
    await _file(d)
    assert len(_cards(store)) == 2


@pytest.mark.asyncio
async def test_the_fourth_call_from_one_session_is_refused(world):
    d, store, real = world
    await _file(d, subject="a")
    await _file(d, subject="a")  # a fold counts
    await _file(d, subject="b")
    reply = await _file(d, subject="c")
    assert not reply["ok"] and reply["detail"] == pc.SESSION_CAP_REFUSAL
    assert len(_cards(store)) == 2


@pytest.mark.asyncio
async def test_the_sixth_new_subject_in_a_day_is_refused(world):
    d, store, real = world
    for n in range(5):
        d._papercut_ledger = pc.Ledger()
        assert (await _file(d, subject="s%d" % n))["ok"]
    d._papercut_ledger = pc.Ledger()
    reply = await _file(d, subject="s9")
    assert not reply["ok"] and reply["detail"] == pc.DAY_CAP_REFUSAL
    assert len(_cards(store)) == 5


@pytest.mark.asyncio
async def test_the_eleventh_fold_writes_no_note(world):
    d, store, real = world
    await _file(d)
    [card] = _cards(store)
    for _ in range(10):
        d._papercut_ledger.spend_note(card["id"], __import__(
            "dark_army_daemon.analytics_review", fromlist=["x"]).local_day())
    before = len(store.messages(card["id"]))
    reply = await _file(d)
    assert reply["ok"] and "enough notes" in reply["detail"]
    assert len(store.messages(card["id"])) == before


@pytest.mark.asyncio
async def test_a_planted_secret_never_reaches_the_card(world):
    d, store, real = world
    token = "ghp_" + "a1B2c3D4e5" * 4
    await _file(d, happened="It printed %s in the log." % token,
                excerpt="TOKEN=%s\nat %s/x.py" % (token, real))
    [card] = _cards(store)
    assert token not in card["prompt"] and token not in card["title"]
    assert real not in card["prompt"]
    assert "<project>" in card["prompt"]


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [{"tried": ""}, {"subject_kind": "nope"},
                                  {"subject": "Has Space/../x"}])
async def test_a_bad_report_is_refused_in_words(world, over):
    d, store, real = world
    reply = await _file(d, **over)
    assert not reply["ok"] and reply["detail"]
    assert _cards(store) == []


def test_a_long_excerpt_is_cut_to_twelve_lines():
    out = pc.clean_fields(_args(excerpt="\n".join("l%d" % i for i in range(40))))
    assert len(out["excerpt"].splitlines()) <= pc.MAX_EXCERPT_LINES


@pytest.mark.asyncio
async def test_unattributed_and_maintenance_sessions_are_refused(world, monkeypatch):
    d, store, real = world

    async def none(port):
        return None
    monkeypatch.setattr(d, "_board_request_session_fresh", none)
    reply = await _file(d)
    assert not reply["ok"] and "could not tell which session" in reply["detail"]
    assert _cards(store) == []

    async def sid(port):
        return "s1"
    monkeypatch.setattr(d, "_board_request_session_fresh", sid)
    monkeypatch.setattr(d, "_maintenance_card_rung",
                        lambda s, m: ("no", ""))
    reply = await _file(d)
    assert reply["detail"] == pc.MAINTENANCE_REFUSAL
    assert _cards(store) == []


@pytest.mark.asyncio
async def test_a_card_folder_files_for_its_project(world):
    d, store, real = world
    wt = os.path.join(real, ".worktrees", "card-x")
    os.makedirs(wt)
    d._agents_snapshot_cache = {"running": [
        {"session_id": "s1", "cwd": wt, "project": "proj"}]}
    d._channels[PORT]["cwd"] = wt
    reply = await _file(d)
    assert reply["ok"], reply
    assert _cards(store)[0]["root"] == real


@pytest.mark.asyncio
async def test_the_diary_gets_status_and_kind_only(world):
    d, store, real = world
    seen = []
    d._log_event = lambda kind, **kw: seen.append((kind, kw.get("detail")))
    await _file(d)
    await _file(d, subject_kind="nope")
    assert seen[0] == ("papercut_report", {"status": "filed", "kind": "skill",
                                         "mirror": "none"})
    assert seen[1] == ("papercut_report", {"status": "refused"})
    assert analytics.DIARY_EVENTS["papercut_report"] == "papercut_reported"


def test_the_channel_restates_the_limits():
    assert cs.PAPERCUT_FIELD_LIMITS == pc.FIELD_LIMITS
    assert tuple(cs.PAPERCUT_SUBJECT_KINDS) == pc.SUBJECT_KINDS


def test_codex_reaches_the_daemon_without_a_project(monkeypatch):
    server = cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO(),
                              host=cs.HOST_CODEX)
    sent = []
    monkeypatch.setattr(server, "call_daemon",
                        lambda msg: sent.append(msg) or {"ok": True, "detail": "ok"})
    result = server.call_tool({"name": "dark_army_report_papercut",
                               "arguments": {**_args(), "project": "x",
                                             "root": "/", "card_id": "c"}})
    assert result.get("isError") is not True, result
    assert sent[0]["type"] == "board_papercut_request"
    assert not {"project", "card_id", "root"} & set(sent[0])


def test_the_instructions_name_the_verb_under_both_names():
    assert "dark_army_report_papercut" in cs.instructions_for("dark-army")
    legacy = cs.instructions_for("bob")
    assert "bob_report_papercut" in legacy and "dark_army_" not in legacy


def test_the_module_touches_no_notification_path():
    src = open(pc.__file__, encoding="utf-8").read()
    for word in ("_push_phone_alerts", "_active_notifications", "dispatch_card"):
        assert word not in src


def test_denied_to_maintenance_runs():
    from dark_army_daemon import maintenance as m
    rules = m.mcp_deny_rules()
    assert "mcp__dark-army__dark_army_report_papercut" in rules
    assert "mcp__bob__bob_report_papercut" in rules


@pytest.mark.asyncio
@pytest.mark.parametrize("subject", ["xoxb-1234567890-0987654321-abcdefabcdef",
                                     "ghp_" + "a1b2c3d4e5" * 3 + "a1b2c3"])
async def test_a_secret_shaped_subject_is_refused(world, subject):
    d, store, real = world
    reply = await _file(d, subject=subject)
    assert not reply["ok"]
    assert store.cards() == []


@pytest.mark.asyncio
async def test_parallel_calls_from_one_session_write_at_most_three(world):
    import asyncio
    d, store, real = world
    await asyncio.gather(*[_file(d, subject="s%d" % n) for n in range(5)])
    assert len(_cards(store)) == 3


def test_the_prompt_limit_matches_the_board():
    from dark_army_daemon import board
    assert pc.MAX_PROMPT_CHARS == board.MAX_PROMPT_CHARS
