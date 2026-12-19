"""The daemon seam for the partner's record: `_collect_work_record` against a
temp `paths.SHUNT_LEDGER_DIR`, with `test_taste_canvas.py`'s event capture."""
import json
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import enrollment, paths, work_record
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


def _line(ident, mode, outcome=None, turns=10, cost=0.1, ok=True):
    rec = {"delegation_id": ident, "mode": mode, "turns": turns,
           "worker_cost_usd": cost, "lines_kept_out": 0, "ok": ok}
    if outcome is not None:
        rec["outcome"] = outcome
    return rec


async def _collect(tmp_path, monkeypatch, records, with_partner, plan=True):
    ledger_dir = tmp_path / "shunt"
    ledger_dir.mkdir()
    monkeypatch.setattr(paths, "SHUNT_LEDGER_DIR", ledger_dir)
    (ledger_dir / work_record.ledger_name("s1")).write_text(
        "".join(json.dumps(r) + "\n" for r in records))
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        async def git(argv, root, *, truncate=False):
            return True, b"", ""

        d._run_git = git
        d._publish_board = AsyncMock()
        logged = []
        monkeypatch.setattr(d, "_log_card_event",
                            lambda card, kind, session_id="", **detail:
                            logged.append((kind, detail)))
        monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: "/tmp")
        card, detail = store.create({"title": "t", "project": "p", "root": "/tmp",
                                     "tool": "claude",
                                     "with_partner": "1" if with_partner else ""})
        assert card is not None, detail
        if plan:
            store.attach_plan(card["id"], "/tmp/plan.md", "")
        store.open_run(card["id"], 100.0, "/tmp", "abc")
        await d._collect_work_record(card["id"], "s1", "/tmp", 100.0, "quiet", "", "")
        record = store.run_for(card["id"])
        record["partner_words"] = work_record.partner_words(record)
        return record, logged
    finally:
        store.close()


@pytest.mark.asyncio
async def test_the_partner_is_named_on_the_stored_record(tmp_path, monkeypatch):
    record, logged = await _collect(tmp_path, monkeypatch, [
        _line("a", "check", "done", 30, 0.2), _line("b", "check", "stuck", 5, 0.05),
        _line("c", "check", "refused", 0, 0.0, ok=False),
        _line("d", "bulk_read", None, 0, 0.01)], with_partner=True)
    assert record["partner_handoffs"] == 2 and record["partner_done"] == 1
    assert record["partner_stuck"] == 1 and record["partner_on"] == 1
    assert record["partner_turns"] == 35 and record["partner_cost_usd"] == 0.25
    assert "2 check loops" in record["partner_words"]
    assert "1 done, 1 stuck" in record["partner_words"]
    assert record["shunt_delegations"] == 3
    events = [detail for kind, detail in logged if kind == "card_partner_handoffs"]
    assert len(events) == 1
    assert events[0]["opted_in"] is True and events[0]["count"] == 2
    assert events[0]["cost_bucket"] == "under_0_50" and events[0]["turns"] == 35
    assert "cost" not in json.dumps(events[0]).replace("cost_bucket", "")


@pytest.mark.asyncio
async def test_a_card_with_no_handoffs_and_the_switch_off_logs_nothing(tmp_path, monkeypatch):
    record, logged = await _collect(tmp_path, monkeypatch, [], with_partner=False)
    assert record["partner_on"] == 0 and record["partner_handoffs"] == 0
    assert record["partner_words"] == ""
    assert [k for k, _ in logged if k == "card_partner_handoffs"] == []
    assert any(k == "card_work_recorded" for k, _ in logged)


@pytest.mark.asyncio
async def test_an_opted_in_card_with_no_handoffs_is_logged_with_none(tmp_path, monkeypatch):
    _record, logged = await _collect(tmp_path, monkeypatch, [], with_partner=True)
    (event,) = [detail for kind, detail in logged if kind == "card_partner_handoffs"]
    assert event["count"] == 0 and event["cost_bucket"] == "none"
    assert event["opted_in"] is True and "turns" not in event


@pytest.mark.asyncio
async def test_an_unplanned_card_with_the_switch_on_is_not_recorded_as_partnered(tmp_path, monkeypatch):
    """Its Start prompt carried no `Partner: on` (no plan to implement), so
    the record and the analytics event must not say it was opted in."""
    record, logged = await _collect(tmp_path, monkeypatch, [], with_partner=True, plan=False)
    assert record["partner_on"] == 0
    assert [k for k, _ in logged if k == "card_partner_handoffs"] == []
