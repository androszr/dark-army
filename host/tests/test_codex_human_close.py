"""A finished native Codex root is shown, never closed by Dark Army: real
journals, fake OS only. Dark Army reaches only terminals it started itself."""
import json
from types import MappingProxyType

import pytest

from dark_army_daemon import codex_rollouts
from dark_army_daemon.daemon import CODEX_TERMINAL_CLOSE_REFUSAL
from tests.test_board_refine import refinement_handoff  # noqa: F401 — shared fixture


def _event(kind, turn="turn-1", stamp="2026-09-12T19:00:02Z"):
    return {"timestamp": stamp, "type": "event_msg",
            "payload": {"type": kind, "turn_id": turn}}


def _append(record, row):
    with record.path.open("a") as stream:
        stream.write(json.dumps(row) + "\n")


def _reload(d, records, index=0):
    old = records[index]
    record = codex_rollouts.parse_rollout(old.path)
    record.process_seen = True
    stat = record.path.stat()
    record.revision = (stat.st_mtime_ns, stat.st_size)
    records[index] = record
    d._codex_records[record.session_id] = record
    return record


@pytest.fixture
def stopped_native(refinement_handoff):
    d, store, card, plan, records, processes, posts = refinement_handoff
    record = records[0]
    rows = [json.loads(line) for line in record.path.read_text().splitlines()]
    rows[1]["timestamp"] = "2026-09-12T19:00:01Z"
    record.path.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
    _append(record, _event("task_complete"))
    _reload(d, records)
    d._codex_navigation = MappingProxyType(codex_rollouts.resolve_navigation_proofs(
        codex_rollouts.project_title_roots(records)))
    return refinement_handoff


def _row(d, record):
    stub = {"session_id": record.session_id, "pid": None, "cwd": record.cwd,
            "provider": "codex", "can_stop": False, "_category": "waiting"}
    return d._enrich_agent_stubs([stub])["waiting"][0]


@pytest.mark.asyncio
async def test_finished_native_root_is_view_only_and_close_says_why(stopped_native):
    d, store, card, plan, records, processes, posts = stopped_native
    record = records[0]
    row = _row(d, record)
    assert row["can_close"] is False
    assert row["can_stop"] is False and row["can_type"] is False
    assert not d.stop_codex_session(record.session_id)[0]
    assert await d.close_session_terminal(record.session_id, by_person=True) == (
        False, CODEX_TERMINAL_CLOSE_REFUSAL)
    assert not posts and record.session_id not in d._closed_ids
    assert record.session_id in d._codex_records


@pytest.mark.asyncio
async def test_a_planning_terminal_is_never_closed_by_a_receipt(stopped_native):
    d, store, card, plan, records, processes, posts = stopped_native
    sid = records[0].session_id
    assert (await d.attach_plan_by_session(sid, str(plan)))[0]
    assert await d.close_refinement_terminal(sid) == (False, CODEX_TERMINAL_CLOSE_REFUSAL)
    assert sid in d._codex_records and sid not in d._closed_ids
