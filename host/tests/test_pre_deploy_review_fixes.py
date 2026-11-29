"""Review regressions at the serialized board-event seams."""
import pytest

from dark_army_daemon import dispatch
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.decision_capture import DecisionCapture
from dark_army_daemon.decision_store import DecisionStore


@pytest.mark.asyncio
@pytest.mark.parametrize("refine", [False, True])
async def test_real_retry_event_resolves_failure_only_after_spawn(tmp_path, monkeypatch, refine):
    daemon = BobDaemon(sessions_path=tmp_path / "sessions.json")
    board = BoardStore(tmp_path / "board.db")
    board.connect()
    daemon._board = board
    capture = DecisionCapture(DecisionStore(tmp_path / "decisions.db"))
    daemon._decisions = capture
    root = str(tmp_path.resolve())
    monkeypatch.setattr(daemon, "_known_project_roots", lambda: {root})
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: "/bin/claude")
    spawn_ok = False

    async def spawn(*args, **_kw):
        return spawn_ok, "opened" if spawn_ok else "window unavailable", None

    monkeypatch.setattr(dispatch, "spawn_local", spawn)
    try:
        card, error = board.create(dict(title="Recover", project="test", root=root,
                                        prompt="Implement this", summary="Plan this", tool="claude"))
        assert card, error
        daemon._log_card_event(card, "card_dispatch_failed", error="window unavailable")
        first = (await capture.call("query", roots={root}))["items"][0]
        receipt = await capture.call("receipt", "phone", [first["id"]])
        if refine:
            retry = lambda: daemon.refine_card(card["id"])
        else:
            retry = lambda: daemon.dispatch_card(card["id"], allow_unplanned=True)
        ok, _ = await retry()
        assert not ok
        assert (await capture.call("query", roots={root}))["items"][0]["status"] == "open"
        spawn_ok = True
        ok, error = await retry()
        assert ok, error
        page = await capture.call("query", roots={root}, device="phone", receipt_id=receipt)
        item = page["items"][0]
        assert item["id"] == first["id"] and item["status"] == "superseded"
        assert item["question_text"] == "window unavailable"
        assert ("refinement" if refine else "implementation") in item["outcome"]
        assert "completion is not yet observed" in item["outcome"]
        assert len((await capture.call("query", roots={root}))["items"]) == 1
    finally:
        await capture.close()
        board.close()
