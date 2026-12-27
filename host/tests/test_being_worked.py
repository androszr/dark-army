"""Is somebody still working on a card in In progress?

`plans/2026-12-22-quiet-row-icons-no-done-while-working.md`. The pure rule
(`board_queue.being_worked`), the field the daemon publishes per card, the
drift check that buys its board frame, and the `tool_snag` mark that tells a
failed command apart from an idle reminder.
"""
import asyncio
import time
import types

import pytest

from dark_army_daemon import board_queue, limit_resume, session_store
from dark_army_daemon import daemon as daemon_module
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


def _card(**fields):
    card = {"id": "c1", "column_name": "in_progress", "link_state": "live",
            "session_id": "s1"}
    card.update(fields)
    return card


def _worked(card, *, active=("s1",), open_turns=("s1",), mid_turn=(),
            goal_running=False):
    return board_queue.being_worked(
        card, active=set(active),
        open_turns=None if open_turns is None else set(open_turns),
        mid_turn=set(mid_turn), goal_running=goal_running)


# --- the pure rule ------------------------------------------------------------


def test_a_start_in_flight_is_being_worked():
    assert _worked(_card(link_state="dispatching", session_id=""),
                   active=(), open_turns=()) is True


def test_a_heard_session_with_an_open_turn_is_being_worked():
    assert _worked(_card()) is True


def test_a_finished_turn_is_not():
    assert _worked(_card(), open_turns=()) is False


def test_a_session_nobody_hears_is_a_leftover_row():
    """In the running bucket, neither heard nor mid-turn: a stale roster row."""
    assert _worked(_card(), active=(), open_turns=("s1",)) is False


@pytest.mark.parametrize("link", ["ended", ""])
def test_an_ended_or_unlinked_card_is_not(link):
    assert _worked(_card(link_state=link)) is False


@pytest.mark.parametrize("column", ["prep", "backlog", "done"])
def test_only_in_progress_cards_are_ever_worked(column):
    assert _worked(_card(column_name=column, link_state="dispatching")) is False


def test_an_evicted_mid_turn_session_is_still_at_it():
    assert _worked(_card(), active=(), open_turns=(), mid_turn=("s1",)) is True


def test_an_evicted_idle_session_is_not():
    assert _worked(_card(), active=(), open_turns=(), mid_turn=()) is False


def _goal(**fields):
    return _card(kind="goal", **fields)


def test_a_sleeping_goal_pilot_is_still_running_the_goal():
    assert _worked(_goal(), open_turns=(), goal_running=True) is True


def test_a_goal_parked_on_a_decision_is_not():
    assert _worked(_goal(), open_turns=(), goal_running=False) is False


def test_a_goal_whose_pilot_is_gone_is_not():
    assert _worked(_goal(), active=(), open_turns=(), goal_running=True) is False
    assert _worked(_goal(link_state="ended"), open_turns=(),
                   goal_running=True) is False


def test_before_the_first_snapshot_it_answers_run_active():
    assert _worked(_card(), open_turns=None) is True
    assert _worked(_card(), active=(), open_turns=None) is False
    assert _worked(_card(link_state="ended"), open_turns=None) is False


# --- through the daemon -------------------------------------------------------


@pytest.fixture
def board(tmp_path):
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    yield daemon, store
    store.close()


def _bound(daemon, store, sid="s1", title="a card"):
    card, _ = store.create({"title": title, "project": "bob"})
    store.bind_session(card["id"], sid)
    return card["id"]


def _snapshot(daemon, running=(), waiting=(), sleeping=()):
    daemon._agents_snapshot_cache = {
        "running": [dict(r) for r in running],
        "waiting": [dict(r) for r in waiting],
        "sleeping": [dict(r) for r in sleeping], "finished": []}


def _published(daemon, cid):
    for card in daemon._build_board_state()["cards"]:
        if card["id"] == cid:
            return card
    raise AssertionError(cid)


def _row(sid="s1", **extra):
    return {"session_id": sid, **extra}


def _stop(hook="Stop", sid="s1", **extra):
    return {"event": "add", "hook": hook, "session_id": sid, "project": "shop",
            "message": "Waiting for input", **extra}


def _tool(event="tool_use", tool="Bash", sid="s1", **extra):
    return {"event": event, "session_id": sid, "tool_name": tool, **extra}


async def _send(daemon, *messages):
    for message in messages:
        await daemon._handle_message(dict(message))


def _reading(daemon, cid):
    """The published bit after the hooks, with the row in the sleeping bucket
    so only the held state can say the turn is open."""
    _snapshot(daemon, sleeping=[_row()])
    return _published(daemon, cid)["being_worked"]


@pytest.mark.asyncio
async def test_a_failed_command_stays_in_progress(board):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _tool(), _tool("tool_failed"))
    assert daemon._session_states["s1"]["state"] == "confused"
    assert _reading(daemon, cid) is True


@pytest.mark.asyncio
async def test_a_finished_turn_offers_done(board):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _tool(), _stop())
    assert _reading(daemon, cid) is False


@pytest.mark.asyncio
async def test_the_idle_reminder_after_a_stop_is_still_over(board):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _tool(), _stop(), _stop("Notification"))
    assert daemon._session_states["s1"]["state"] == "confused"
    assert _reading(daemon, cid) is False


@pytest.mark.asyncio
async def test_a_failure_then_a_reminder_is_over(board):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _tool(), _tool("tool_failed"), _stop("Notification"))
    assert "tool_snag" not in daemon._session_states["s1"]
    assert _reading(daemon, cid) is False


@pytest.mark.asyncio
async def test_a_permission_prompt_stays_in_progress(board):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _tool(), _tool("permission"))
    assert _reading(daemon, cid) is True


@pytest.mark.asyncio
async def test_a_just_started_session_is_in_progress(board):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, {"event": "session_start", "session_id": "s1"})
    assert _reading(daemon, cid) is True


@pytest.mark.asyncio
async def test_a_held_stop_is_in_progress_and_settles_to_done(board):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _tool(),
                {"event": "subagent_start", "session_id": "s1", "agent_id": "k"},
                _stop())
    assert daemon._session_states["s1"].get("turn_parked_at")
    assert _reading(daemon, cid) is True
    daemon._session_states["s1"]["subagents"] = set()
    daemon._session_states["s1"]["state"] = "confused"
    daemon._session_states["s1"]["tool_snag"] = True
    daemon._settle_parked_turn(
        "s1", daemon._session_states["s1"],
        {"msg": _stop("Notification"), "held_on": "helper",
         "at": time.monotonic()}, False)
    assert "tool_snag" not in daemon._session_states["s1"]
    assert _reading(daemon, cid) is False


def test_a_usage_limit_dark_army_will_continue_is_in_progress(board):
    daemon, store = board
    cid = _bound(daemon, store)
    daemon._session_states["s1"] = {"state": "error", "last_event": time.time()}
    _snapshot(daemon, waiting=[_row(limit_resume_at=time.time() + 60)])
    assert _published(daemon, cid)["being_worked"] is True
    _snapshot(daemon, waiting=[_row(limit_resume_at=None)])
    assert _published(daemon, cid)["being_worked"] is False


@pytest.mark.parametrize("bucket,row,expected", [
    ("running", {}, True),
    ("waiting", {"question": "Postgres or SQLite?"}, True),
    ("sleeping", {}, False),
])
def test_codex_working_asking_and_finished(board, bucket, row, expected):
    daemon, store = board
    cid = _bound(daemon, store)
    daemon._codex_records = {"s1": types.SimpleNamespace(is_child=False)}
    _snapshot(daemon, **{bucket: [_row(**row)]})
    assert _published(daemon, cid)["being_worked"] is expected


def test_an_open_permission_prompt_counts(board, monkeypatch):
    daemon, store = board
    cid = _bound(daemon, store)
    daemon._session_states["s1"] = {"state": "idle", "last_event": time.time()}
    monkeypatch.setattr(daemon, "_prompts_by_session", lambda: {"s1": {}})
    _snapshot(daemon, waiting=[_row()])
    assert _published(daemon, cid)["being_worked"] is True


def test_a_hosted_session_idle_for_an_hour_is_run_active_and_not_worked(board):
    daemon, store = board
    cid = _bound(daemon, store)
    daemon._session_states["s1"] = {"state": "idle",
                                    "last_event": time.time() - 3600}
    _snapshot(daemon, sleeping=[_row()])
    card = _published(daemon, cid)
    assert card["run_active"] is True
    assert card["being_worked"] is False


def test_it_is_published_on_in_progress_cards_alone_and_never_with_needs_you(
        board):
    daemon, store = board
    working = _bound(daemon, store, "s1", "working")
    gone = _bound(daemon, store, "gone", "gone")
    backlog, _ = store.create({"title": "waiting", "project": "bob"})
    daemon._session_states["s1"] = {"state": "working",
                                    "last_event": time.time()}
    _snapshot(daemon, running=[_row()])
    cards = daemon._build_board_state()["cards"]
    by_id = {c["id"]: c for c in cards}
    assert by_id[working]["being_worked"] is True
    assert by_id[gone]["being_worked"] is False
    assert by_id[gone]["needs_you"] is True
    assert "being_worked" not in by_id[backlog["id"]]
    for card in cards:
        assert not (card.get("being_worked") and card.get("needs_you"))


def test_drift_buys_one_frame_per_flip_and_none_for_a_tool_call(board):
    daemon, store = board
    _bound(daemon, store)
    daemon._session_states["s1"] = {"state": "working",
                                    "last_event": time.time()}
    _snapshot(daemon, running=[_row()])
    active = daemon._claiming_session_ids()

    def drifted():
        return daemon._being_worked_drifted(
            store.cards(), daemon._agents_snapshot_cache, active)

    assert drifted() is True
    assert drifted() is False
    daemon._session_states["s1"]["state"] = "thinking"
    assert drifted() is False
    daemon._session_states["s1"]["state"] = "idle"
    _snapshot(daemon, sleeping=[_row()])
    assert drifted() is True
    assert drifted() is False


# --- a reload is not a new turn -----------------------------------------------


def _session_start(source):
    return {"event": "session_start", "session_id": "s1", "source": source}


@pytest.mark.parametrize("source", ["compact", "resume"])
@pytest.mark.asyncio
async def test_reloading_a_finished_session_stays_done(board, source):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _tool(), _stop(),
                {"event": "compact", "session_id": "s1"}, _session_start(source))
    assert daemon._session_states["s1"]["state"] == (
        "idle" if source == "compact" else "registered")
    assert _reading(daemon, cid) is False
    # A second compaction keeps the reading.
    await _send(daemon, _session_start("compact"))
    assert _reading(daemon, cid) is False


@pytest.mark.parametrize("before", [[_tool()], [_tool(), _tool("tool_failed")]])
@pytest.mark.asyncio
async def test_compacting_in_mid_turn_stays_in_progress(board, before):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, *before, _session_start("compact"))
    assert _reading(daemon, cid) is True


@pytest.mark.asyncio
async def test_a_first_startup_is_in_progress(board):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _session_start("startup"))
    assert _reading(daemon, cid) is True


# --- Dark Army's own continue --------------------------------------------------


def test_the_pass_that_sends_continue_does_not_flash_done(board):
    daemon, store = board
    cid = _bound(daemon, store)
    daemon._session_states["s1"] = {"state": "error", "last_event": time.time()}
    policy = limit_resume.LimitResumePolicy()
    policy._episodes["s1"] = limit_resume._Episode(due_at=0, known=True)
    daemon._limit_resume = policy
    policy.note_sent("s1", time.time())
    assert policy.due_at("s1") is None
    _snapshot(daemon, waiting=[_row(limit_resume_at=None)])
    assert _published(daemon, cid)["being_worked"] is True
    policy._episodes["s1"].gave_up = True
    assert _published(daemon, cid)["being_worked"] is False


# --- the parked re-check -------------------------------------------------------


@pytest.mark.asyncio
async def test_a_reminder_found_parked_keeps_the_failed_commands_mark(
        board, monkeypatch):
    daemon, store = board
    cid = _bound(daemon, store)
    await _send(daemon, _tool(), _tool("tool_failed"), _stop("Notification"))
    assert "tool_snag" not in daemon._session_states["s1"]
    monkeypatch.setattr(daemon, "_card_verdict",
                        lambda sid, msg: ("background task", False))
    await daemon._grace_recheck("s1", _stop("Notification"), "confused", True)
    assert daemon._session_states["s1"]["tool_snag"] is True
    assert _reading(daemon, cid) is True


@pytest.mark.asyncio
async def test_the_grace_timer_carries_the_mark(board, monkeypatch):
    daemon, store = board
    daemon._session_states["s1"] = {"state": "confused", "tool_snag": True,
                                    "last_event": time.time()}
    seen = []

    async def recheck(sid, msg, prior=None, prior_snag=False):
        seen.append((prior, prior_snag))

    monkeypatch.setattr(daemon, "_grace_recheck", recheck)
    monkeypatch.setattr(daemon_module, "CARD_GRACE_SECONDS", 0.01)
    assert daemon._defer_card("s1", _stop())
    await asyncio.sleep(0.05)
    assert seen == [("confused", True)]


# --- the mark on disk ---------------------------------------------------------


def test_the_mark_is_saved_and_a_file_without_it_reads_as_over(tmp_path, board):
    daemon, store = board
    cid = _bound(daemon, store)
    path = tmp_path / "sessions.json"
    now = time.time()
    session_store.save_sessions(
        {"s1": {"state": "confused", "last_event": now, "tool_snag": True}}, path)
    daemon._session_states.update(session_store.load_sessions(path))
    assert _reading(daemon, cid) is True
    session_store.save_sessions(
        {"s1": {"state": "confused", "last_event": now}}, path)
    daemon._session_states.clear()
    daemon._session_states.update(session_store.load_sessions(path))
    assert _reading(daemon, cid) is False
