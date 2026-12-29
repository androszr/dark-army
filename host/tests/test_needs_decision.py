# host/tests/test_needs_decision.py
"""The needs-decision marker: a one-way question a session parks on its own
card, the gate that holds the card until a person answers, and the answer's
way back into the work.

`plans/2026-12-06-door-cleanup-one-way-park.md`. The store verbs and rings,
the start gate and the hold, the close refusal, the snapshot field, the tool
on both hosts, the API tuples, the answer push, the two prompt blocks, the
goal's park and wake, and the cleanup card's "ready when".
"""
import json
import sqlite3
import time

import pytest

from dark_army_daemon import (board as board_mod, board_queue,
                              board_workflow, channel_server as cs,
                              decision_choices, dispatch, event_log, goals)
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon import api_server as api_mod
from dark_army_daemon.board import (DECISION_CHANGED_REFUSAL,
                                    MAX_DECISION_CHARS, BoardStore)
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon import chief

QUESTION = "Keep the old column or drop it? I recommend keeping it."


def _store(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    return store


def _parked(store, session="s1", question=QUESTION, **kw):
    """A card an agent is working, with a question parked on it."""
    fields = {"title": "rework the store", "project": "bob", "root": "/tmp",
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    store.bind_session(card["id"], session)
    flagged, detail = store.flag_decision(card["id"], session, question)
    assert flagged is not None, detail
    return flagged


def _release(store, card_id, column="backlog"):
    """The run is over and the card waits for a start again."""
    store.update(card_id, {"session_id": "", "link_state": "",
                           "column_name": column}, bump=False)


# --- the store ---------------------------------------------------------------


def test_the_owner_flags_a_question_and_a_stale_answer_is_emptied(tmp_path):
    store = _store(tmp_path)
    try:
        card = _parked(store)
        assert card["decision_question"] == QUESTION
        assert card["decision_session_id"] == "s1"
        assert card["decision_answer"] == ""
        assert card["column_name"] == "in_progress"
        before = card["revision"]
        store.answer_decision(card["id"], "keep it", QUESTION)
        again, detail = store.flag_decision(card["id"], "s1", "Which index?")
        assert detail == "flagged"
        assert again["decision_question"] == "Which index?"
        assert again["decision_answer"] == ""
        assert again["revision"] > before
    finally:
        store.close()


def test_another_session_cannot_flag_a_card_it_does_not_own(tmp_path):
    store = _store(tmp_path)
    try:
        card = _parked(store)
        got, detail = store.flag_decision(card["id"], "s2", "mine now?")
        assert got is None and "not this session's" in detail
        got, _ = store.flag_decision(card["id"], "", "anonymous?")
        assert got is None
        assert store.get(card["id"])["decision_question"] == QUESTION
    finally:
        store.close()


def test_a_card_in_done_is_not_flagged(tmp_path):
    store = _store(tmp_path)
    try:
        card, _ = store.create({"title": "t", "project": "bob",
                                "root": "/tmp", "column_name": "backlog"})
        store.bind_session(card["id"], "s1")
        store.update(card["id"], {"column_name": "done"})
        got, detail = store.flag_decision(card["id"], "s1", "too late?")
        assert got is None and "finished" in detail
        assert store.get(card["id"])["decision_question"] == ""
    finally:
        store.close()


def test_an_empty_question_is_refused_and_a_long_one_clamped(tmp_path):
    store = _store(tmp_path)
    try:
        card, _ = store.create({"title": "t", "project": "bob",
                                "root": "/tmp", "column_name": "backlog"})
        store.bind_session(card["id"], "s1")
        got, detail = store.flag_decision(card["id"], "s1", "   ")
        assert got is None and detail == "a decision needs its question"
        got, _ = store.flag_decision(card["id"], "s1",
                                     "q" * (MAX_DECISION_CHARS + 500))
        assert len(got["decision_question"]) == MAX_DECISION_CHARS
    finally:
        store.close()


def test_an_answer_with_the_right_echo_clears_pending(tmp_path):
    store = _store(tmp_path)
    try:
        card = _parked(store)
        before = card["revision"]
        got, detail = store.answer_decision(card["id"], " keep it ", QUESTION)
        assert detail == "answered"
        assert got["decision_answer"] == "keep it"
        assert got["decision_question"] == QUESTION
        assert got["revision"] > before
        assert not board_queue.decision_pending(got)
        # Answering moves nothing.
        assert got["column_name"] == "in_progress"
    finally:
        store.close()


@pytest.mark.parametrize("echo", ["", "something else"])
def test_a_wrong_or_empty_echo_is_refused_and_writes_nothing(tmp_path, echo):
    store = _store(tmp_path)
    try:
        card = _parked(store)
        got, detail = store.answer_decision(card["id"], "keep it", echo)
        assert got is None and detail == DECISION_CHANGED_REFUSAL
        assert store.get(card["id"])["decision_answer"] == ""
    finally:
        store.close()


def test_an_already_answered_card_and_an_empty_answer_are_refused(tmp_path):
    store = _store(tmp_path)
    try:
        card = _parked(store)
        got, detail = store.answer_decision(card["id"], "", QUESTION)
        assert got is None and "answer" in detail
        store.answer_decision(card["id"], "keep it", QUESTION)
        got, detail = store.answer_decision(card["id"], "drop it", QUESTION)
        assert got is None and detail == DECISION_CHANGED_REFUSAL
        assert store.get(card["id"])["decision_answer"] == "keep it"
        assert store.answer_decision("nope", "x", QUESTION)[1] == "no such card"
    finally:
        store.close()


def test_the_three_columns_are_single_writer_and_in_no_surfaces_ring():
    assert board_mod.SINGLE_WRITER["decision_question"] == "flag_decision"
    assert board_mod.SINGLE_WRITER["decision_session_id"] == "flag_decision"
    assert board_mod.SINGLE_WRITER["decision_answer"] == "answer_decision"
    for name in ("decision_question", "decision_answer",
                 "decision_session_id"):
        assert name not in BoardStore._WRITABLE
        assert name not in ApiServer._BOARD_FIELDS
        assert (name, "TEXT NOT NULL DEFAULT ''") \
            in BoardStore._ADDED_COLUMNS["cards"]
        assert f"{name} TEXT NOT NULL DEFAULT ''" in board_mod._SCHEMA
    for verb in ("flag_decision", "answer_decision"):
        assert callable(getattr(BoardStore, verb))


def test_question_and_answer_step_the_revision_ring():
    assert {"decision_question", "decision_answer"} \
        <= board_mod.REVISED_COLUMNS
    assert "decision_session_id" not in board_mod.REVISED_COLUMNS


def test_a_v37_file_gains_the_columns_and_an_old_insert_still_lands(tmp_path):
    path = tmp_path / "v37.db"
    store = BoardStore(path)
    store.connect()
    card, _ = store.create({"title": "kept", "project": "bob",
                            "root": "/tmp"})
    store.close()
    conn = sqlite3.connect(path)
    conn.execute("UPDATE schema_meta SET value = '37' WHERE key = 'version'")
    for column in ("decision_question", "decision_answer",
                   "decision_session_id"):
        conn.execute(f"ALTER TABLE cards DROP COLUMN {column}")
    conn.commit()
    conn.close()
    store = BoardStore(path)
    store.connect()
    try:
        got = store.get(card["id"])
        assert got["title"] == "kept"
        assert (got["decision_question"], got["decision_answer"],
                got["decision_session_id"]) == ("", "", "")
        version = store._conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'version'").fetchone()
        assert int(version[0]) == board_mod.SCHEMA_VERSION == 45
        # What a v37 build writes: a row naming none of the new columns.
        store._conn.execute(
            "INSERT INTO cards (id, title, project, root, column_name, "
            "position, created_at, updated_at) "
            "VALUES ('legacy', 't', 'bob', '/tmp', 'backlog', 0, 1.0, 1.0)")
        store._conn.commit()
        assert store.get("legacy")["decision_question"] == ""
    finally:
        store.close()


# --- the predicate, the gate and the hold ------------------------------------


@pytest.mark.parametrize("card,pending", [
    ({}, False),
    ({"decision_question": ""}, False),
    ({"decision_question": "  "}, False),
    ({"decision_question": "q"}, True),
    ({"decision_question": "q", "decision_answer": "  "}, True),
    ({"decision_question": "q", "decision_answer": "a"}, False),
    (None, False),
])
def test_decision_pending_is_a_question_with_no_answer(card, pending):
    assert board_queue.decision_pending(card) is pending


def _startable(**kw):
    card = {"id": "c1", "project": "bob", "root": "/tmp", "title": "t",
            "prompt": "go", "tool": "claude", "column_name": "backlog",
            "session_id": "", "link_state": "", "dispatched_at": None}
    card.update(kw)
    return card


def _guard(card):
    return dispatch.guard(card, roots=["/tmp"], in_flight=[], now=1000.0)


def test_the_guard_refuses_a_pending_card_and_passes_it_once_answered():
    pending = _startable(decision_question="q")
    ok, detail = _guard(pending)
    assert not ok and detail == dispatch.DECISION_PENDING_REFUSAL
    assert not dispatch.is_transient(detail)
    answered = _startable(decision_question="q", decision_answer="a")
    ok, detail = _guard(answered)
    assert ok, detail
    assert _guard(_startable())[0]


def test_a_pending_live_card_holds_no_place():
    live = {"id": "a", "project": "bob", "link_state": "live",
            "column_name": "in_progress", "session_id": "s1"}
    assert board_queue.holds(live) is True
    parked = dict(live, decision_question="q")
    assert board_queue.holds(parked) is False
    assert board_queue.claims([parked, live], "bob") == [live]
    # Its agent is working after all (the person typed in its terminal).
    assert board_queue.holds(parked, None, {"s1"}) is True
    assert board_queue.holds(parked, None, {"s2"}) is False
    assert board_queue.holds(dict(parked, decision_answer="a")) is True


# --- the daemon: start, close, snapshot --------------------------------------


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = _store(tmp_path)
    d._board = store
    try:
        yield d, store
    finally:
        store.close()


def _capture(d, monkeypatch):
    seen = {"argv": None, "spawned": 0}
    monkeypatch.setattr(d, "_known_project_roots",
                        lambda: {"/private/tmp", "/tmp"})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/claude")

    async def accept(root, argv, name, **_kw):
        seen["argv"] = argv
        seen["spawned"] += 1
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)
    return seen


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_flagged_card_is_refused_a_start_until_answered_and_the_next_run_carries_the_answer(
        daemon, monkeypatch):
    """The success criterion end to end: flag, refused start, answer with the
    echo, and the answer in the next dispatch's argv."""
    d, store = daemon
    seen = _capture(d, monkeypatch)
    card = _parked(store)
    _release(store, card["id"])
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert not ok and detail == dispatch.DECISION_PENDING_REFUSAL
    assert seen["spawned"] == 0

    ok, detail = await d.answer_card_decision(card["id"], "keep it", QUESTION)
    assert ok, detail
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert ok, detail
    prompt = seen["argv"][-1]
    assert prompt.startswith("go")
    assert dispatch.DECISION_BLOCK_HEAD in prompt
    assert f"Question: {QUESTION}" in prompt
    assert "Answer: keep it" in prompt


@pytest.mark.asyncio
async def test_a_queued_pending_card_is_dequeued_with_the_refusal(
        daemon, monkeypatch):
    d, store = daemon
    seen = _capture(d, monkeypatch)
    card = _parked(store)
    _release(store, card["id"])
    store.update(card["id"], {"queue_state": "queued", "queued_at": 1.0})
    ok, detail = await d.dispatch_card(card["id"], queued_replay=True,
                                       allow_unplanned=True)
    assert not ok
    got = store.get(card["id"])
    assert got["queue_state"] == ""
    assert got["dispatch_error"] == detail == dispatch.DECISION_PENDING_REFUSAL
    assert seen["spawned"] == 0


@pytest.mark.asyncio
async def test_a_session_cannot_close_a_card_waiting_on_a_decision(daemon):
    d, store = daemon
    card = _parked(store)
    got, detail = await d.close_card_by_session("s1", "all done")
    assert got is None and "waiting on the person's decision" in detail
    after = store.get(card["id"])
    assert after["column_name"] == "in_progress"
    assert after["closed_by"] == ""
    # Once answered the session may close its card.
    store.answer_decision(card["id"], "keep it", QUESTION)
    got, detail = await d.close_card_by_session("s1", "all done")
    assert got is not None, detail


@pytest.mark.asyncio
async def test_the_snapshot_says_a_decision_is_due_and_the_phone_may_answer(
        daemon):
    d, store = daemon
    card = _parked(store)
    out = d._decorate_card_for_snapshot(store.get(card["id"]), {})
    assert out["decision_due"] is True
    assert out["decision_question"] == QUESTION
    assert "decision_choices" not in out
    store.answer_decision(card["id"], "keep it", QUESTION)
    out = d._decorate_card_for_snapshot(store.get(card["id"]), {})
    assert out["decision_due"] is False
    plain, _ = store.create({"title": "p", "project": "bob", "root": "/tmp"})
    assert d._decorate_card_for_snapshot(
        store.get(plain["id"]), {})["decision_due"] is False
    assert d._pipeline_writable()["decision_answer_writable"] is True


# --- the tool ----------------------------------------------------------------


@pytest.mark.parametrize("host", [cs.HOST_CLAUDE, cs.HOST_CODEX])
def test_both_hosts_list_the_tool_and_it_takes_no_card_id(host):
    tools = {t["name"]: t for t in cs.tools_for_host(host)}
    tool = tools["dark_army_needs_decision"]
    properties = tool["inputSchema"]["properties"]
    assert properties["choices"]["minItems"] == 2
    assert properties["choices"]["maxItems"] == 4
    assert "detail" in properties
    assert "card_id" not in tool["inputSchema"]["properties"]
    assert "session_id" not in tool["inputSchema"]["properties"]
    assert tool["inputSchema"]["required"] == ["question"]
    # Nothing on either list can answer.
    assert not any("answer_decision" in name for name in tools)


class _Daemon:
    def __init__(self, reply=None):
        self.sent = []
        self.reply = reply if reply is not None else {
            "ok": True, "title": "rework the store"}

    def __call__(self, message):
        self.sent.append(message)
        return self.reply


def _server(daemon):
    import io
    server = cs.ChannelServer(stdin=io.StringIO(), stdout=io.StringIO(),
                              host=cs.HOST_CLAUDE)
    server.call_daemon = daemon
    server.port = 51000
    return server


def test_the_tool_sends_the_question_with_the_port_and_no_card_id():
    daemon = _Daemon()
    result = _server(daemon).call_tool({
        "name": "dark_army_needs_decision",
        "arguments": {"question": QUESTION, "card_id": "forged"}})
    assert not result.get("isError")
    assert len(daemon.sent) == 1
    message = daemon.sent[0]
    assert message["type"] == "board_decision_request"
    assert message["question"] == QUESTION
    assert message["port"] == 51000
    assert "card_id" not in message
    assert "stop now" in result["content"][0]["text"]


def test_an_empty_question_is_refused_locally_and_a_refusal_is_relayed():
    daemon = _Daemon()
    server = _server(daemon)
    result = server.call_tool({"name": "dark_army_needs_decision",
                               "arguments": {"question": "  "}})
    assert result["isError"] is True and daemon.sent == []
    result = server.call_tool({
        "name": "dark_army_needs_decision",
        "arguments": {"question": " ", "choices": [{"label": "a"},
                                                   {"label": "b"}]}})
    assert result["isError"] is True and daemon.sent == []
    refused = _Daemon({"ok": False, "detail": "no card names this session"})
    result = _server(refused).call_tool({
        "name": "dark_army_needs_decision", "arguments": {"question": "q"}})
    assert result["isError"] is True
    assert "no card names this session" in result["content"][0]["text"]


def test_the_message_type_is_registered_on_the_daemon():
    from dark_army_daemon import daemon as daemon_mod
    assert "board_decision_request" in daemon_mod.CHANNEL_MESSAGE_TYPES


@pytest.mark.asyncio
async def test_a_session_parks_a_question_on_its_own_card_only(daemon,
                                                               monkeypatch):
    d, store = daemon
    mine, _ = store.create({"title": "mine", "project": "bob",
                            "root": "/tmp"})
    theirs, _ = store.create({"title": "theirs", "project": "bob",
                              "root": "/tmp"})
    store.bind_session(mine["id"], "s1")
    store.bind_session(theirs["id"], "s2")

    async def fresh(port):
        return "s1" if port == 51000 else ""

    monkeypatch.setattr(d, "_board_request_session_fresh", fresh)
    reply = await d._handle_board_decision_request({
        "type": "board_decision_request", "port": 51000, "question": QUESTION})
    assert reply["ok"] is True and reply["card_id"] == mine["id"]
    assert store.get(mine["id"])["decision_question"] == QUESTION
    assert store.get(theirs["id"])["decision_question"] == ""
    # The forgery case: no attribution, nothing written.
    reply = await d._handle_board_decision_request({
        "type": "board_decision_request", "port": 1, "question": "x"})
    assert reply["ok"] is False
    assert store.get(theirs["id"])["decision_question"] == ""


@pytest.mark.asyncio
async def test_a_card_that_asks_for_a_raise_is_refused(daemon):
    d, store = daemon
    card, _ = store.create({"title": "mine", "project": "bob", "root": "/tmp"})
    store.bind_session(card["id"], "s1")
    before = store.get(card["id"])
    ask = "May I raise the test limit by 2?"
    assert await d.flag_decision_by_session("s1", ask) == (
        None, chief.RAISE_REFUSAL)
    _, detail = await d.flag_decision_by_session("s1", ask + " And which font?")
    assert detail.endswith("Leave the raise out and ask again about the rest.")
    assert store.get(card["id"]) == before


# --- choices as buttons --------------------------------------------------------

NUMBERED = (
    "Export check: every test passes except the one that times the large "
    "report, after 4 tries on a crowded machine (load 6-12). Misses: the "
    "report builds in 41-44 seconds (limit 40; the old build also missed it "
    "once) and uses 510-530 MB of memory (limit 500). Already tried: smaller "
    "pages, fewer fonts. Options: (1) Try again on an idle machine, then "
    "finish if it passes (recommended; load had dropped to 2.5 by noon). (2) "
    "Leave out the charts too: simpler report, may not help. (3) Finish as it "
    "is and judge the time limit later on a slower machine. No slower machine "
    "has been tried. The new report is switched off; readers still see the "
    "old one.")


def test_a_long_numbered_question_reads_as_three_choices():
    got = decision_choices.read(NUMBERED)
    assert got["question"] == (
        "Export check: every test passes except the one that times the large "
        "report, after 4 tries on a crowded machine (load 6-12).")
    assert got["more"] is True
    assert got["lead"].endswith("smaller pages, fewer fonts.")
    assert got["options"] == [
        {"label": "Try again on an idle machine, then finish if it passes",
         "detail": "load had dropped to 2.5 by noon."},
        {"label": "Leave out the charts too",
         "detail": "simpler report, may not help."},
        {"label": "Finish as it is and judge the time limit later on a slower "
                  "machine",
         "detail": "No slower machine has been tried. The new report is "
                   "switched off; readers still see the old one."}]


def test_text_that_is_not_surely_a_list_stays_text():
    read = decision_choices.read
    assert read("Which? (1) Keep it (recommended) (2) Drop it")
    assert read("Does (1) the schema change and (2) the migration ship?") == {}
    assert read("Which? (1) Keep (recommended) (3) Drop") == {}
    assert read("Which? (1) Keep (recommended) (2) Drop (2) Both") == {}
    assert read("Which? (1) a (recommended) (2) b (3) c (4) d (5) e") == {}
    assert read("Which? (1) Keep (2) Drop (recommended: 1)") == {}
    assert read("Which? (1) Keep (recommended) (2) Dr\u202eop") == {}
    assert read("Which? (1) Keep (recommended) (2) " + "x" * 201) == {}
    assert read("(1) Keep (recommended) (2) Drop") == {}
    assert read("Recommended (recommended)? (1) Keep (2) Drop") == {}
    assert read("") == {} and read(None) == {}


def test_the_tools_choices_read_back_as_they_were_given():
    text, problem = cs._decision_text(
        "Keep the old column (2)?", "It holds\n\n the old\tnames.",
        [{"label": "Drop it", "detail": "cannot be undone"},
         {"label": "Keep it (recommended)", "detail": "costs (1) column"}])
    assert problem == ""
    got = decision_choices.read(text)
    assert got["question"] == "Keep the old column 2?"
    assert got["more"] is True
    assert got["options"] == [
        {"label": "Keep it", "detail": "costs 1 column"},
        {"label": "Drop it", "detail": "cannot be undone"}]
    # A name with a colon, a dash or a stop in it comes back whole.
    text, _ = cs._decision_text("Which?", "", [
        {"label": "Keep: old column"}, {"label": "Keep: new column"},
        {"label": "Remove build . (recommended)"}])
    assert [o["label"] for o in decision_choices.read(text)["options"]] == [
        "Remove build .", "Keep: old column", "Keep: new column"]
    text, _ = cs._decision_text("Which?", "", [
        {"label": "Stop. Then go", "detail": "slow"}, {"label": "a \u2014 b"}])
    assert [o["label"] for o in decision_choices.read(text)["options"]] == [
        "Stop. Then go", "a \u2013 b"]
    two = [{"label": "a"}, {"label": "b"}]
    assert cs._decision_text("q", "", two[:1])[0] == ""
    assert cs._decision_text("q", "", two * 3)[0] == ""
    assert cs._decision_text("q", "", [{"label": "a"}, {"label": "A"}])[0] == ""
    assert cs._decision_text("q", "", [{"label": "a (recommended)"},
                                       {"label": "b (recommended)"}])[0] == ""
    assert "41" in cs._decision_text(
        "q", "", [{"label": "x" * 41}, {"label": "b"}])[1]
    assert "90" in cs._decision_text(
        "q", "", [{"label": "a", "detail": "x" * 91}, {"label": "b"}])[1]
    assert "140" in cs._decision_text("q" * 141, "", two)[1]
    whole, problem = cs._decision_text("q", "d" * 1000, two)
    assert whole == "" and "999" in problem


def test_listed_options_are_sent_back_once_and_then_taken():
    daemon = _Daemon()
    server = _server(daemon)
    ask = {"name": "dark_army_needs_decision",
           "arguments": {"question": "Which?\nA) keep\nB) drop"}}
    first = server.call_tool(ask)
    assert first["isError"] is True and daemon.sent == []
    assert "send them as choices" in first["content"][0]["text"]
    assert not server.call_tool(ask).get("isError")
    assert daemon.sent[0]["question"] == "Which?\nA) keep\nB) drop"
    given = server.call_tool({
        "name": "dark_army_needs_decision",
        "arguments": {"question": "Which?",
                      "choices": [{"label": "Keep"}, {"label": "Drop"}]}})
    assert not given.get("isError")
    assert daemon.sent[1]["question"] == (
        "Which?\n\n(1) Keep (recommended)\n(2) Drop")
    assert set(daemon.sent[1]) == set(daemon.sent[0])


@pytest.mark.asyncio
async def test_a_choices_card_is_published_and_a_risky_one_says_so(
        daemon, monkeypatch):
    d, store = daemon
    logged = []
    monkeypatch.setattr(d, "_log_card_event",
                        lambda card, kind, **kw: logged.append((kind, kw)))
    text = "Which way?\n\n(1) Keep it (recommended)\n(2) Rename it \u2014 gone"
    card = _parked(store, question=text)
    out = d._decorate_card_for_snapshot(store.get(card["id"]), {})
    shown = out["decision_choices"]
    assert shown["question"] == "Which way?" and shown["more"] is False
    assert shown["risky"] is False
    assert shown["options"][1] == {"label": "Rename it", "detail": "gone",
                                   "answer": "Rename it \u2014 gone"}
    ok, detail = await d.answer_card_decision(
        card["id"], shown["options"][1]["answer"], text)
    assert ok, detail
    assert store.get(card["id"])["decision_answer"] == "Rename it \u2014 gone"
    assert ("card_decision_answered", {"outcome": "other"}) in logged
    after = d._decorate_card_for_snapshot(store.get(card["id"]), {})
    assert "decision_choices" not in after
    # A risky word inside one choice marks the whole question.
    worse = text.replace("gone", "delete the old rows")
    store.flag_decision(card["id"], "s1", worse)
    out = d._decorate_card_for_snapshot(store.get(card["id"]), {})
    assert out["decision_choices"]["risky"] is True
    risky = decision_choices.risky
    assert risky("This deletes it") and risky("It erases the list")
    assert risky("That cannot be undone") and risky("deleted for good")
    assert risky("It publishes the page") and risky("This costs $40")
    assert risky("It drops the table") and risky("This wipes the disk")
    assert risky("It destroys the backups") and risky("overwrites the file")
    assert risky("It pushes to the public repo") and risky("deploys to prod")
    assert risky("It releases the build") and risky("It buys two seats")
    assert risky("It pays, purchases and forces it")
    assert risky("That can\u2019t be undone") and risky("can never be undone")
    assert not risky("Keep the old name?")
    # A press drawn from the old choices is refused.
    ok, detail = await d.answer_card_decision(card["id"], "Keep it", text)
    assert not ok and detail == DECISION_CHANGED_REFUSAL


# --- the API: a person's verb --------------------------------------------------


def test_the_answer_is_on_every_door_tuple_and_never_a_sessions():
    name = "board_decision_answer"
    for tup in (ApiServer.BOARD_ACTIONS, ApiServer.LAN_ACTIONS,
                ApiServer.REMOTE_ACTIONS):
        assert name in tup
    assert name in ApiServer._LAN_BOARD
    assert name in ApiServer.BOT_NEVER_ACTIONS
    assert name not in api_mod.SESSION_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)
    assert not any(f.startswith("decision_") for f in ApiServer._BOARD_FIELDS)


@pytest.mark.asyncio
async def test_the_answer_verb_reaches_the_daemon_with_the_echo(daemon):
    d, store = daemon
    card = _parked(store)
    got = {}

    async def answer(card_id, text, expected, resend=False):
        assert resend is False
        got.update(card_id=card_id, text=text, expected=expected)
        return True, "answered"

    d.answer_card_decision = answer
    srv = ApiServer.__new__(ApiServer)
    srv._daemon = d
    status, _, body = await srv._board_action(
        "board_decision_answer",
        {"card_id": card["id"], "answer": "keep it",
         "expected_decision_question": QUESTION})
    assert status == 200 and json.loads(body)["ok"] is True
    assert got == {"card_id": card["id"], "text": "keep it",
                   "expected": QUESTION}


# --- the answer's way back ----------------------------------------------------


@pytest.mark.asyncio
async def test_answering_a_bound_card_pushes_one_user_event(daemon,
                                                            monkeypatch):
    d, store = daemon
    card = _parked(store)
    pushed = []

    async def push(session_id, content, meta=None):
        pushed.append((session_id, content, meta))
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    # A session Dark Army holds, with a channel: the reply box's route.
    d._session_states["s1"] = {"state": "working", "provider": "claude",
                               "last_event": time.time()}
    monkeypatch.setattr(d, "_channel_for_session", lambda sid: {"port": 1})
    ok, detail = await d.answer_card_decision(card["id"], "keep it", QUESTION)
    assert ok, detail
    assert len(pushed) == 1
    session_id, content, meta = pushed[0]
    assert session_id == "s1" and meta == {"kind": "user"}
    assert "keep it" in content and QUESTION in content
    assert store.get(card["id"])["decision_answer"] == "keep it"


@pytest.mark.asyncio
async def test_an_unbound_card_sends_nothing_and_still_succeeds(daemon,
                                                                monkeypatch):
    d, store = daemon
    card = _parked(store)
    _release(store, card["id"])
    pushed = []

    async def push(*args, **kwargs):
        pushed.append(args)
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    ok, detail = await d.answer_card_decision(card["id"], "keep it", QUESTION)
    assert ok, detail
    assert pushed == []
    assert store.get(card["id"])["decision_answer"] == "keep it"


@pytest.mark.asyncio
async def test_an_unreachable_session_still_keeps_the_answer(daemon,
                                                              monkeypatch):
    d, store = daemon
    card = _parked(store)

    async def push(*args, **kwargs):
        return False

    monkeypatch.setattr(d, "push_channel_event", push)
    ok, _ = await d.answer_card_decision(card["id"], "keep it", QUESTION)
    assert ok
    assert store.get(card["id"])["decision_answer"] == "keep it"


@pytest.mark.asyncio
async def test_a_stale_echo_is_refused_and_pushes_nothing(daemon, monkeypatch):
    d, store = daemon
    card = _parked(store)
    pushed = []

    async def push(*args, **kwargs):
        pushed.append(args)
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    ok, detail = await d.answer_card_decision(card["id"], "keep it", "old q")
    assert not ok and detail == DECISION_CHANGED_REFUSAL
    assert pushed == []


def test_the_diary_names_the_card_and_never_the_words():
    for kind in ("card_decision", "card_decision_answered"):
        assert kind in event_log.KINDS
        line = event_log.sentence(kind, title="rework the store",
                                  detail={"question": QUESTION,
                                          "answer": "secret"})
        assert "rework the store" in line
        assert QUESTION not in line and "secret" not in line


# --- the two prompt blocks -----------------------------------------------------


def test_the_decision_block_is_empty_until_both_halves_exist():
    assert dispatch.decision_block({}) == ""
    assert dispatch.decision_block({"decision_question": "q"}) == ""
    assert dispatch.decision_block({"decision_answer": "a"}) == ""
    assert dispatch.decision_block(
        {"decision_question": "q", "decision_answer": "  "}) == ""


def test_the_decision_block_holds_the_question_and_the_answer_on_one_line_each():
    block = dispatch.decision_block({
        "decision_question": "Keep\nthe column?",
        "decision_answer": "- keep it\n  please"})
    assert block.startswith(dispatch.DECISION_BLOCK_HEAD)
    assert "Question: Keep the column?" in block
    assert block.endswith("Answer: - keep it please")


def test_the_door_block_is_empty_without_a_door_and_orders_with_one():
    assert dispatch.door_block({}) == ""
    assert dispatch.door_block({"cleanup": "needed"}) == ""
    block = dispatch.door_block({"door": "one-way", "cleanup": "needed",
                                 "delete": "the v37 column"})
    assert block.startswith(dispatch.DOOR_BLOCK_HEAD)
    assert "Door: one-way" in block and "Cleanup: needed" in block
    assert "the v37 column" in block
    assert "dark_army_needs_decision" in block
    assert "Ready when:" in block
    assert "Cleanup: none|done|needed" in block


@pytest.mark.slow
@pytest.mark.asyncio
async def test_a_plan_with_a_door_line_adds_the_orders_and_one_without_adds_nothing(
        daemon, monkeypatch, tmp_path):
    d, store = daemon
    seen = _capture(d, monkeypatch)
    root = tmp_path / "proj"
    (root / "plans").mkdir(parents=True)
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})

    def planned(name, header):
        path = root / "plans" / f"{name}.md"
        path.write_text(f"# {name}\n\n{header}\n\n## Files to change\n\n"
                        "| File | Change |\n|---|---|\n| `a.py` | x |\n")
        card, _ = store.create({"title": name, "project": "bob",
                                "root": str(root), "prompt": "go",
                                "tool": "claude", "column_name": "prep"})
        attached, detail = store.attach_plan(card["id"], str(path), "")
        assert attached is not None, detail
        return attached

    plain = planned("plain", "- **Stages:** bc-implementer")
    ok, detail = await d.dispatch_card(plain["id"])
    assert ok, detail
    baseline = seen["argv"]
    assert dispatch.DOOR_BLOCK_HEAD not in baseline[-1]

    d._dispatch_attempts.clear()
    store.update(plain["id"], {"column_name": "done", "link_state": "",
                               "session_id": ""})
    doored = planned("doored", "- **Stages:** bc-implementer\n"
                     "- **Door:** one-way — a new stored column\n"
                     "- **Cleanup:** needed — drop the old column")
    ok, detail = await d.dispatch_card(doored["id"])
    assert ok, detail
    prompt = seen["argv"][-1]
    assert board_workflow.read_plan_rubric(
        doored["plan_path"], str(root), {str(root)}).get("door") == "one-way"
    assert dispatch.DOOR_BLOCK_HEAD in prompt
    assert "Door: one-way" in prompt
    assert "dark_army_needs_decision" in prompt


# --- goals ---------------------------------------------------------------------


def test_a_goal_whose_own_pilot_parked_a_question_is_not_running():
    goal = {"id": "g1", "kind": "goal", "column_name": "in_progress"}
    assert goals.goal_running(goal)
    assert not goals.goal_running(dict(goal, decision_question="q"))
    assert goals.goal_running(
        dict(goal, decision_question="q", decision_answer="a"))


def test_the_child_preamble_splits_two_way_from_one_way():
    text = goals.child_preamble("G")
    assert "dark_army_needs_decision" in text
    assert "one-way" in text and "two-way" in text
    assert "Decisions made without you" in text
    assert '"G"' in text


def test_a_goal_cards_planning_run_decides_for_itself():
    # A pilot-filed card's Refine used to open a bare `/buildidea` and the
    # planning run asked the person through AskUserQuestion; it carries the
    # planning preamble now, below the slash line the skill loads from.
    from dark_army_daemon import dispatch
    card = {"id": "c1", "title": "T", "summary": "do the thing",
            "goal_id": "g1", "goal_title": "G", "tool": "claude"}
    text = dispatch.refine_prompt(card)
    assert text.splitlines()[0] == "/buildidea do the thing"
    assert goals.plan_preamble("G") in text
    assert "AskUserQuestion" in text and "dark_army_needs_decision" in text
    assert "Decisions made without you" in text
    assert "AUTOPILOT" not in dispatch.refine_prompt(
        dict(card, goal_id="", goal_title=""))
    assert "this goal" in dispatch.refine_prompt(dict(card, goal_title=""))


_NOW = 1_900_000_000.0


@pytest.fixture
def goal_daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    d._agents_snapshot_cache = {"running": [{
        "session_id": "x", "provider": "claude",
        "metrics": {"five_hour_pct": 10, "five_hour_resets_at": _NOW + 3600,
                    "received_at": _NOW}}]}
    return d


def _charter(tmp_path):
    from datetime import datetime, timedelta
    deadline = (datetime.fromtimestamp(_NOW) + timedelta(days=9)).strftime(
        "%Y-%m-%d")
    path = tmp_path / "charter.md"
    path.write_text(
        "# Goal: Model trains\n\n## Charter\n\n- **Goal:** build it\n"
        f"- **Deadline:** {deadline}\n- **Budget:** half\n"
        "- **Done when:** it runs\n")
    return str(path)


def _goal_card(tmp_path, **kw):
    card = {"id": "g1", "kind": "goal", "title": "Goal: Model trains",
            "column_name": "in_progress", "session_id": "pilot",
            "plan_path": _charter(tmp_path), "root": ""}
    card.update(kw)
    return card


def _kid(cid, column="backlog", **kw):
    card = {"id": cid, "goal_id": "g1", "title": f"card {cid}",
            "column_name": column, "plan_path": f"/p/{cid}.md",
            "link_state": "", "queue_state": "", "dispatch_error": "",
            "root": ""}
    card.update(kw)
    return card


def test_a_parked_child_wakes_the_pilot_once_and_starts_nothing(goal_daemon,
                                                                tmp_path):
    d = goal_daemon
    goal = _goal_card(tmp_path)
    quiet = [goal, _kid("a", "in_progress", link_state="live")]
    assert d._goal_decision(quiet, active={"a"}, now=_NOW) == ([], [])
    parked = [goal, _kid("a", "in_progress", link_state="live",
                         decision_question="q"), _kid("b")]
    starts, wakes = d._goal_decision(parked, active=set(), now=_NOW)
    assert starts == []
    assert len(wakes) == 1
    pilot, line = wakes[0]
    assert pilot == "pilot"
    assert "waiting for the person's decision" in line
    # Seen once: the next pass says nothing more and still starts nothing.
    starts, wakes = d._goal_decision(parked, active=set(), now=_NOW)
    assert (starts, wakes) == ([], [])


def test_a_pending_backlog_child_is_never_picked(goal_daemon, tmp_path):
    d = goal_daemon
    goal = _goal_card(tmp_path)
    cards = [goal, _kid("a", decision_question="q"), _kid("b")]
    starts, _ = d._goal_decision(cards, active=set(), now=_NOW)
    assert starts == ["b"]


def test_an_old_three_element_seen_entry_is_tolerated(goal_daemon, tmp_path):
    d = goal_daemon
    goal = _goal_card(tmp_path)
    d._goal_seen = {"g1": (set(), set(), set())}
    cards = [goal, _kid("a", "in_progress", link_state="live",
                        decision_question="q")]
    starts, wakes = d._goal_decision(cards, active={"a"}, now=_NOW)
    assert starts == []
    assert len(wakes) == 1 and "decision" in wakes[0][1]
    assert len(d._goal_seen["g1"]) == 4


# --- the cleanup card's "ready when" -------------------------------------------


@pytest.mark.parametrize("notes", [
    "Ready when: 2027-03-01 — the old column has no readers",
    "Ready when: `grep -c old_col host/x.py` prints 0",
    "\n  \nReady when: 2027-03-01",
])
def test_a_cleanup_card_with_a_falsifiable_ready_when_passes(notes):
    assert board_workflow.cleanup_ready_refusal("Cleanup: drop col",
                                                notes) == ""


@pytest.mark.parametrize("notes", [
    "Ready when: soon", "", "Drop the column.\nReady when: 2027-03-01",
    "Ready when:", "ready when 2027-03-01",
])
def test_a_cleanup_card_without_one_is_refused(notes):
    assert board_workflow.cleanup_ready_refusal(
        "cleanup: drop col", notes) == board_workflow.CLEANUP_READY_WHEN_REFUSAL


def test_a_card_that_is_not_a_cleanup_card_is_never_refused():
    assert board_workflow.cleanup_ready_refusal("Fix the bug", "") == ""
    assert board_workflow.cleanup_ready_refusal("", "") == ""
    assert board_workflow.cleanup_ready_refusal("Not a cleanup: x", "") == ""


@pytest.mark.asyncio
async def test_the_add_card_door_refuses_a_bad_cleanup_before_writing(
        daemon, monkeypatch):
    d, store = daemon

    async def fresh(port):
        return "s1"

    monkeypatch.setattr(d, "_board_request_session_fresh", fresh)
    before = len(store.all()) if hasattr(store, "all") else None
    reply = await d._handle_board_card_request({
        "type": "board_card_request", "port": 51000,
        "title": "Cleanup: drop the old column", "notes": "Ready when: soon"})
    assert reply["ok"] is False
    assert reply["detail"] == board_workflow.CLEANUP_READY_WHEN_REFUSAL
    if before is not None:
        assert len(store.all()) == before
