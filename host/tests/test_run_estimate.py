"""Estimated progress on a running card, judged against similar finished work.

The pure judgement (`run_estimate.py`), the pool the daemon builds from Done
cards and the one working-time ledger, the decorate's absent-unless-running
rule, and the panel/phone byte-pin of the shared wording (it lives in the
`RunFigures.swift` pair, below the `enum RunFigures {` marker).
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import run_estimate
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

REPO = Path(__file__).resolve().parents[2]
PANEL_FILE = REPO / "panel" / "Sources" / "BobPanel" / "RunFigures.swift"
PHONE_FILE = REPO / "ios" / "BobPhone" / "RunFigures.swift"
MODULE_FILE = REPO / "host" / "dark_army_daemon" / "run_estimate.py"
PHONE_ROW = REPO / "ios" / "BobPhone" / "ProcessTable.swift"
PANEL_ROW = REPO / "panel" / "Sources" / "BobPanel" / "ProcessTable.swift"


def _card(i, *, root="/p", area="backbone", kind="", crew=3):
    return {"id": f"c{i}", "root": root, "area": area, "kind": kind,
            "workflow": "\n".join(f"bc-r{n}" for n in range(crew))}


def _pool(seconds, **kw):
    return [(_card(i, **kw), 4000, s) for i, s in enumerate(seconds)]


# --- the judgement ---------------------------------------------------------

def test_no_estimate_from_too_little_history():
    me = _card("me")
    assert run_estimate.estimate(me, 4000, 600, _pool([1800, 1800])) is None
    assert run_estimate.estimate(me, 4000, 600, _pool([1800] * 3)) is not None


def test_runs_too_short_to_be_evidence_are_skipped():
    me = _card("me")
    pool = _pool([30, 45, 60, 1800, 1800])
    assert run_estimate.estimate(me, 4000, 600, pool) is None


def test_the_running_card_is_never_its_own_benchmark():
    me = _card(0)
    pool = _pool([1800, 1800, 1800])
    assert run_estimate.estimate(me, 4000, 600, pool) is None


def test_progress_at_and_before_the_median():
    me = _card("me")
    pool = _pool([1200, 1200, 1200, 1200])
    half = run_estimate.estimate(me, 4000, 600, pool)
    assert half["progress"] == pytest.approx(0.4)
    assert half["expected_seconds"] == 1200
    assert half["remaining_seconds"] == 600
    assert half["over"] is False
    assert half["basis"] == 4 and half["similar"] == 4
    at = run_estimate.estimate(me, 4000, 1200, pool)
    assert at["progress"] == pytest.approx(run_estimate.AT_MEDIAN)
    assert at["remaining_seconds"] == 0


def test_progress_never_reaches_full_and_says_over_past_p90():
    me = _card("me")
    pool = _pool([600, 900, 1200, 1500, 1800])
    est = run_estimate.estimate(me, 4000, 10 * 3600, pool)
    assert est["progress"] == run_estimate.CEILING
    assert est["progress"] < 1.0
    assert est["over"] is True


def test_progress_is_monotonic_in_working_time():
    me = _card("me")
    pool = _pool([600, 900, 1200, 1500, 1800, 2400])
    seen = [run_estimate.estimate(me, 4000, t, pool)["progress"]
            for t in range(0, 6000, 60)]
    assert seen == sorted(seen)


def test_similar_work_outweighs_dissimilar_work():
    me = _card("me", area="phone", crew=3)
    alike = _pool([600] * 4, area="phone", crew=3)
    unlike = [(_card(f"u{i}", root="/other", area="panel", kind="scout", crew=0),
               40000, 6000) for i in range(6)]
    est = run_estimate.estimate(me, 4000, 300, alike + unlike)
    assert est["expected_seconds"] == 600
    assert est["similar"] == 4


def test_plan_length_pulls_towards_runs_of_the_same_size():
    me = _card("me")
    small = [(_card(f"s{i}"), 2000, 600) for i in range(4)]
    large = [(_card(f"l{i}"), 32000, 6000) for i in range(4)]
    assert run_estimate.estimate(me, 2000, 60, small + large)["expected_seconds"] == 600
    assert run_estimate.estimate(me, 32000, 60, small + large)["expected_seconds"] == 6000


def test_a_bad_reading_gives_no_estimate_rather_than_a_crash():
    me = _card("me")
    assert run_estimate.estimate(me, None, "x", _pool([1200] * 4)) is None
    pool = _pool([1200] * 4) + [(_card("bad"), None, "nan?")]
    assert run_estimate.estimate(me, None, 60, pool) is not None


# --- the daemon: pool and decorate ------------------------------------------

@pytest.fixture
def setup(tmp_path, monkeypatch):
    d = BobDaemon(headless=True)
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    d._board = s
    monkeypatch.setattr(d, "_publish_board", AsyncMock())
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    yield d, s, tmp_path
    s.close()


def _finished(s, root, n):
    ids = []
    for i in range(n):
        c, _ = s.create(dict(title=f"Done {i}", root=root, tool="claude"))
        s.update(c["id"], {"column_name": "done"}, bump=False)
        ids.append(c["id"])
    return ids


def test_benchmark_cards_lists_done_cards_only(setup):
    d, s, tmp = setup
    done = _finished(s, str(tmp), 3)
    s.create(dict(title="Open", root=str(tmp), tool="claude"))
    assert {r["id"] for r in s.benchmark_cards()} == set(done)


def test_the_pool_reads_working_time_from_run_figures(setup):
    d, s, tmp = setup
    done = _finished(s, str(tmp), 3)
    parts = {done[0]: {"seconds": 900.0}, done[1]: {"seconds": None}}
    pool = d._estimate_pool(parts)
    assert [(row["id"], secs) for row, _, secs in pool] == [(done[0], 900.0)]


def test_decorate_stamps_an_estimate_only_on_a_live_in_progress_card(setup):
    d, s, tmp = setup
    plan = tmp / "plan.md"
    plan.write_text("x" * 3000)
    done = _finished(s, str(tmp), 4)
    figures = {cid: {"cost": {}, "seconds": 1200.0, "ticking": False,
                     "attempts": 1} for cid in done}
    running, _ = s.create(dict(title="Now", root=str(tmp), tool="claude",
                               plan_path=str(plan)))
    figures[running["id"]] = {"cost": {}, "seconds": 600.0, "ticking": True,
                              "attempts": 1}
    pool = d._estimate_pool(figures)
    card = dict(s.get(running["id"]), column_name="in_progress",
                link_state="live")
    out = d._decorate_card_for_snapshot(card, {}, run_figures=figures,
                                        ctx_by_session={}, estimate_pool=pool)
    est = out["run_estimate"]
    assert est["progress"] == pytest.approx(0.4)
    assert est["basis"] == 4
    for column, link in (("in_progress", "lost"), ("backlog", "live"),
                         ("done", "live")):
        other = dict(card, column_name=column, link_state=link)
        out = d._decorate_card_for_snapshot(
            other, {}, run_figures=figures, ctx_by_session={}, estimate_pool=pool)
        assert "run_estimate" not in out, (column, link)


def test_a_broken_store_costs_the_ring_not_the_frame(setup, monkeypatch):
    d, s, _ = setup
    monkeypatch.setattr(s, "benchmark_cards",
                        lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert d._estimate_pool({}) == []


def test_the_board_frame_builds_with_the_estimate_wired_in(setup):
    d, s, tmp = setup
    _finished(s, str(tmp), 2)
    assert isinstance(d._build_board_state()["cards"], list)


# --- purity and the shared wording ------------------------------------------

def test_the_module_is_pure():
    src = MODULE_FILE.read_text()
    for name in ("sqlite3", "daemon", "time", "samples", "session_stats"):
        assert not re.search(rf"^\s*(import|from)\s+[.\w]*\b{name}\b", src, re.M), name


def _shared(path: Path) -> str:
    text = path.read_text()
    return text[text.index("enum RunEstimate {"):]


def test_the_panel_and_phone_share_one_estimate_wording():
    panel, phone = _shared(PANEL_FILE), _shared(PHONE_FILE)
    assert panel == phone
    for needle in ('"expected_seconds"', '"remaining_seconds"',
                   "static func line(", "past runs", "longer than usual"):
        assert needle in panel, needle


def test_both_rows_draw_the_ring_from_the_bound_card():
    phone = PHONE_ROW.read_text()
    panel = PANEL_ROW.read_text()
    for src in (phone, panel):
        assert "struct EstimateRing: View" in src
    # Agents says "N min left"; on the agent's own sheet the card carries the
    # estimate as a bar (step 4b), the daemon's figure drawn verbatim.
    sheet = (REPO / "ios" / "BobPhone" / "AgentSheetViews.swift").read_text()
    assert "LookProgressBar(value: progress, spoken: left)" in sheet
    assert "RunEstimate.fraction(estimate)" in panel
    assert "RunEstimate.spoken(estimate)" in panel
    assert "runEstimate" in (REPO / "ios" / "BobPhone" / "FleetView.swift").read_text()
    assert "bound?.runEstimate" in (
        REPO / "panel" / "Sources" / "BobPanel" / "PanelView.swift").read_text()
