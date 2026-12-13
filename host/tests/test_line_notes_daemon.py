"""Notes left on a card's changed lines: the store, the verb, the API door and
Start's delivery (`docs/card-worktrees.md`, *Notes on changed lines*)."""
import json
import sqlite3
import time

import pytest

from dark_army_daemon import board as board_mod
from dark_army_daemon import card_line_notes as cln
from dark_army_daemon import daemon as dm
from dark_army_daemon import dispatch
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from tests.typing_seam import foreign_terminal

TIP = "abcdef1234567890"
LANDED = {"matched": True, "sent": True, "terminalName": "zsh"}


def _note(**kw):
    note = {"path": "host/x.py", "side": "new", "line": 42, "text": "rename"}
    note.update(kw)
    return note


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json", headless=True)
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    d._board = s
    try:
        yield d, s
    finally:
        s.close()


def _make(store, branch=True, **kw):
    fields = {"title": "do the thing", "project": "bob", "root": "/tmp",
              "prompt": "go", "tool": "claude", "summary": "make it work"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    if branch:
        store.record_worktree(card["id"], "", "card/abc-do-the-thing")
    return store.get(card["id"])


def _live(d, store, **kw):
    card = _make(store, **kw)
    store.update(card["id"], {"session_id": "sess-live",
                              "link_state": "live"})
    d._session_states["sess-live"] = {"provider": "claude", "pid": 4242,
                                      "last_event": 0}
    return store.get(card["id"])


def _arm_send(monkeypatch, sent):
    vr = foreign_terminal(monkeypatch)

    async def _send(pid, tty, text, newline=True):
        sent.append((pid, tty, text, newline))
        return LANDED

    monkeypatch.setattr(vr, "send_text", _send)


def _forbid_send(monkeypatch):
    vr = foreign_terminal(monkeypatch)

    async def _send(*a, **k):
        raise AssertionError("nothing may be typed")

    monkeypatch.setattr(vr, "send_text", _send)


def _kept(*notes):
    kept, why = cln.clean(list(notes), TIP)
    assert why == ""
    return kept


# --- the store -----------------------------------------------------------------


def test_queue_waiting_delivered_round_trip(store):
    card = _make(store)
    count, why = store.line_notes_queue(
        card["id"], _kept(_note(), _note(line=7, text="second")))
    assert (count, why) == (2, "")
    waiting = store.line_notes_waiting(card["id"])
    assert [w["line"] for w in waiting] == [42, 7]
    assert waiting[0]["tip"] == TIP and waiting[0]["text"] == "rename"
    assert store.line_notes_delivered(
        card["id"], [waiting[0]["id"], "nope"]) == 1
    assert [w["line"] for w in store.line_notes_waiting(card["id"])] == [7]
    # Another card's id never deletes this card's rows.
    assert store.line_notes_delivered("other", [waiting[1]["id"]]) == 0
    assert len(store.line_notes_waiting(card["id"])) == 1


def test_a_missing_card_is_refused(store):
    assert store.line_notes_queue("ghost", _kept(_note())) == (0, "no such card")


def test_the_waiting_ceiling_refuses_with_nothing_written(store):
    card = _make(store)
    for _ in range(2):
        assert store.line_notes_queue(
            card["id"], _kept(*[_note(line=i + 1) for i in range(20)]))[1] == ""
    count, why = store.line_notes_queue(card["id"], _kept(_note()))
    assert (count, why) == (0, cln.WAITING_FULL_REFUSAL)
    assert len(store.line_notes_waiting(card["id"])) == cln.MAX_WAITING


def test_the_schema_is_the_new_number_and_cards_gains_no_column(store):
    assert board_mod.SCHEMA_VERSION == 42
    cols = {r[1] for r in store._conn.execute("PRAGMA table_info(cards)")}
    assert not {c for c in cols if "line_note" in c}
    assert store._conn.execute(
        "SELECT value FROM schema_meta WHERE key='version'").fetchone()[0] == "42"


@pytest.mark.parametrize("how", ["delete", "clear", "prune"])
def test_deleting_a_card_deletes_its_notes(store, how):
    card = _make(store)
    store.line_notes_queue(card["id"], _kept(_note()))
    if how == "delete":
        assert store.delete(card["id"])[0] is True
    elif how == "clear":
        store.update(card["id"], {"column_name": "done"})
        assert store.clear_done(*store.done_scope())[0] is True
    else:
        store.update(card["id"], {"column_name": "done", "done_at": 1.0})
        assert store.prune_done(older_than=2.0) == 1
    assert store.get(card["id"]) is None
    assert store.line_notes_waiting(card["id"]) == []
    assert store._conn.execute(
        "SELECT COUNT(*) FROM card_line_notes").fetchone()[0] == 0


def test_old_and_orphan_rows_are_swept_on_reopen(tmp_path):
    path = tmp_path / "board.db"
    s = BoardStore(path)
    s.connect()
    card = _make(s)
    s.line_notes_queue(card["id"], _kept(_note(), _note(line=2)))
    old = time.time() - (cln.WAITING_DAYS + 1) * 86400
    s._conn.execute(
        "UPDATE card_line_notes SET created_at=? WHERE line=2", (old,))
    s._conn.execute(
        "INSERT INTO card_line_notes(id, card_id, path, side, line, tip, text,"
        " created_at) VALUES ('o','ghost','p','new',1,'','x',?)",
        (time.time(),))
    s._conn.commit()
    s.close()
    s = BoardStore(path)
    s.connect()
    try:
        rows = s._conn.execute("SELECT line FROM card_line_notes").fetchall()
        assert [r[0] for r in rows] == [42]
    finally:
        s.close()


# --- the live path ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_two_notes_type_one_line_naming_both(daemon, monkeypatch):
    d, store = daemon
    card = _live(d, store)
    sent = []
    _arm_send(monkeypatch, sent)
    ok, detail = await d.send_line_notes(card["id"], TIP, [
        _note(text="rename this"),
        _note(path="panel/Y.swift", side="old", line=10, text="why did this go")])
    assert (ok, detail) == (True, "sent")
    assert len(sent) == 1
    text = sent[0][2]
    assert text.startswith(dm.INPUT_LINE_CLEAR + "Review notes")
    body = text[1:]
    assert "\n" not in body and all(ord(c) >= 32 for c in body)
    assert "host/x.py:42 — rename this" in body
    assert "panel/Y.swift (removed line 10) — why did this go" in body
    rows = store.messages(card["id"])
    assert len(rows) == 1 and rows[0]["via"] == "terminal"
    assert store.line_notes_waiting(card["id"]) == []


@pytest.mark.asyncio
async def test_a_line_over_the_limit_types_nothing(daemon, monkeypatch):
    d, store = daemon
    card = _live(d, store)
    _forbid_send(monkeypatch)
    notes = [_note(line=i + 1, text="x" * 500) for i in range(5)]
    assert await d.send_line_notes(card["id"], TIP, notes) == (
        False, cln.TOO_LONG_FOR_ONE_MESSAGE_REFUSAL)
    assert store.messages(card["id"]) == []
    assert store.line_notes_waiting(card["id"]) == []


@pytest.mark.asyncio
async def test_a_permission_prompt_refuses_in_message_cards_words(
        daemon, monkeypatch):
    d, store = daemon
    card = _live(d, store)
    monkeypatch.setattr(d, "_prompts_by_session",
                        lambda: {"sess-live": {"request_id": "r1"}})
    _forbid_send(monkeypatch)
    assert await d.send_line_notes(card["id"], TIP, [_note()]) == (
        False, dm.PROMPT_BLOCKED_REFUSAL)
    assert store.line_notes_waiting(card["id"]) == []


@pytest.mark.asyncio
async def test_a_session_that_ended_between_the_reads_queues_instead(
        daemon, monkeypatch):
    d, store = daemon
    card = _live(d, store)

    async def gone(card_id, text):
        return False, dm.CARD_MESSAGE_NO_SESSION_REFUSAL

    monkeypatch.setattr(d, "message_card", gone)
    ok, detail = await d.send_line_notes(card["id"], TIP, [_note()])
    assert (ok, detail) == (True, cln.QUEUED_NOTE)
    assert len(store.line_notes_waiting(card["id"])) == 1


@pytest.mark.asyncio
async def test_bad_notes_a_missing_card_and_no_branch_are_refused(daemon):
    d, store = daemon
    card = _make(store)
    assert await d.send_line_notes(card["id"], TIP, []) == (
        False, cln.EMPTY_REFUSAL)
    assert await d.send_line_notes("ghost", TIP, [_note()]) == (
        False, "no such card")
    bare = _make(store, branch=False, title="bare")
    assert await d.send_line_notes(bare["id"], TIP, [_note()]) == (
        False, cln.NO_BRANCH_REFUSAL)


# --- the queued path and Start's delivery ----------------------------------------


@pytest.mark.asyncio
async def test_with_nobody_working_the_card_the_notes_are_held(
        daemon, monkeypatch):
    d, store = daemon
    card = _make(store)
    _forbid_send(monkeypatch)
    ok, detail = await d.send_line_notes(
        card["id"], TIP, [_note(), _note(line=3, text="two")])
    assert (ok, detail) == (True, cln.QUEUED_NOTE)
    assert len(store.line_notes_waiting(card["id"])) == 2
    msgs = store.messages(card["id"])
    assert len(msgs) == 1
    assert msgs[0]["author"] == "bob" and msgs[0]["kind"] == "note"
    assert msgs[0]["text"] == cln.queued_thread_note(2)


def _capture(d, monkeypatch, accept=True):
    seen = {"argv": None, "spawned": 0}
    monkeypatch.setattr(d, "_known_project_roots",
                        lambda: {"/private/tmp", "/tmp"})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/claude")

    async def spawn(root, argv, name, **_kw):
        seen["argv"] = argv
        seen["spawned"] += 1
        if not accept:
            return False, "no terminal host", None
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", spawn)
    return seen


@pytest.mark.slow
@pytest.mark.asyncio
async def test_the_next_start_carries_the_notes_and_says_they_went(
        daemon, monkeypatch):
    d, store = daemon
    card = _make(store, success_criterion="it works")
    await d.send_line_notes(card["id"], TIP, [_note(text="-rename this")])
    seen = _capture(d, monkeypatch)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert ok, detail
    prompt = seen["argv"][-1]
    assert prompt.rstrip().endswith("host/x.py:42 — -rename this")
    assert prompt.index("Objective:") < prompt.index("Review notes")
    assert "Review notes on this card's changes" in prompt
    assert store.line_notes_waiting(card["id"]) == []
    last = store.messages(card["id"])[-1]
    assert last["author"] == "bob" and last["kind"] == "note"
    assert last["text"] == cln.delivered_thread_note(1)


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_refused_spawn_leaves_the_notes_waiting(daemon, monkeypatch):
    d, store = daemon
    card = _make(store)
    await d.send_line_notes(card["id"], TIP, [_note()])
    seen = _capture(d, monkeypatch, accept=False)
    ok, _detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert not ok and seen["spawned"] == 1
    assert len(store.line_notes_waiting(card["id"])) == 1


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_card_with_no_notes_starts_byte_identically(daemon, monkeypatch):
    d, store = daemon
    card = _make(store)
    seen = _capture(d, monkeypatch)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert ok, detail
    assert "Review notes" not in seen["argv"][-1]


# --- the API door --------------------------------------------------------------


def test_the_door_is_loopback_only():
    name = "board_line_notes"
    assert name in ApiServer.BOARD_ACTIONS
    for tup in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS,
                ApiServer._LAN_BOARD):
        assert name not in tup


@pytest.mark.asyncio
async def test_the_door_hands_tip_and_notes_through_unfiltered(daemon):
    d, store = daemon
    got = {}

    async def verb(card_id, tip, notes):
        got.update(card_id=card_id, tip=tip, notes=notes)
        return False, "refused in words"

    d.send_line_notes = verb
    srv = ApiServer.__new__(ApiServer)
    srv._daemon = d
    payload = [{"path": "a", "side": "new", "line": 1, "text": "t"}]
    status, _, body = await srv._board_action(
        "board_line_notes", {"card_id": "c1", "tip": TIP, "notes": payload})
    assert status == 409
    assert json.loads(body) == {"ok": False, "detail": "refused in words"}
    assert got == {"card_id": "c1", "tip": TIP, "notes": payload}

    async def ok(card_id, tip, notes):
        return True, "sent"

    d.send_line_notes = ok
    status, _, body = await srv._board_action(
        "board_line_notes", {"card_id": "c1", "tip": TIP, "notes": payload})
    assert status == 200 and json.loads(body)["ok"] is True


# --- no second typing route -----------------------------------------------------


def test_send_line_notes_reaches_the_session_only_through_message_card():
    import ast
    import inspect
    from dark_army_daemon import daemon_board
    tree = ast.parse(inspect.getsource(daemon_board))
    fn = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)
          and n.name == "send_line_notes"][0]
    src = ast.get_source_segment(inspect.getsource(daemon_board), fn)
    assert "self.message_card(" in src
    for word in ("send_text", "_steer(", "push_channel_event"):
        assert word not in src


# --- a batch start leaves the notes alone ---------------------------------------


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_batch_start_leaves_waiting_notes_untouched(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    root = tmp_path / "proj"
    (root / "plans").mkdir(parents=True)
    cards = []
    for i in (1, 2):
        card, why = store.create({
            "title": f"card {i}", "project": "bob", "prompt": "go",
            "tool": "claude", "root": str(root), "column_name": "prep"})
        assert card is not None, why
        plan = root / "plans" / f"p{i}.md"
        plan.write_text(f"# p{i}\n\n- **Stages:** bc-implementer\n")
        card, why = store.attach_plan(card["id"], str(plan), "")
        assert card is not None, why
        time.sleep(0.002)
        cards.append(card)
    store.record_worktree(cards[0]["id"], "", "card/abc-one")
    await d.send_line_notes(cards[0]["id"], TIP, [_note()])
    opened = []
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: "/bin/claude")

    async def accept(r, argv, name, **_kw):
        opened.append(list(argv))
        return True, "opened", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)
    ok, detail = await d.start_cards([c["id"] for c in cards])
    assert ok, detail
    assert "Review notes" not in opened[0][-1]
    assert len(store.line_notes_waiting(cards[0]["id"])) == 1


# --- analytics -------------------------------------------------------------------


def test_the_diary_kind_maps_to_diff_notes_sent_with_counts_only():
    from dark_army_daemon import analytics, event_log
    assert "card_diff_notes" in event_log.KINDS
    event, props = analytics.event_from_diary("card_diff_notes", {
        "detail": {"count": 2, "files": 2, "status": "typed",
                   "text": "never sent"}})
    assert event == "diff_notes_sent"
    assert props == {"count": 2, "files": 2, "status": "typed"}


@pytest.mark.asyncio
async def test_a_send_writes_one_diary_line_without_words(daemon, monkeypatch):
    d, store = daemon
    card = _make(store)
    seen = []
    monkeypatch.setattr(d, "_log_card_event",
                        lambda c, kind, **detail: seen.append((kind, detail)))
    await d.send_line_notes(card["id"], TIP, [_note(text="secret words")])
    assert seen == [("card_diff_notes",
                     {"count": 1, "files": 1, "status": "held"})]
