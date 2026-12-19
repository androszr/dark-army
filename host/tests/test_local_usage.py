# host/tests/test_local_usage.py
"""The local-model ledger and the figures made of it (`local_usage.py`)."""

import json
import os

from dark_army_daemon import local_models
from dark_army_daemon import local_usage as lu

DAY = 86400.0
NOW = 1_800_000_000.0


def _row(sid="s1", tag="qwen3.6:27b", tin=0, tout=0, api_ms=0, wall_ms=0,
         fails=0):
    return {"session_id": sid, "local_model": tag, "stop_failures": fails,
            "metrics": {"ctx_input_tokens": tin, "ctx_output_tokens": tout,
                        "api_duration_ms": api_ms, "duration_ms": wall_ms,
                        "local_model": tag}}


# --- the file ---------------------------------------------------------------


def test_a_missing_file_reads_empty(tmp_path):
    state = lu.load(tmp_path / "none.json")
    assert state["entries"] == [] and state["known_models"] == []


def test_a_corrupt_file_reads_empty(tmp_path):
    p = tmp_path / "x.json"
    p.write_text("{not json")
    assert lu.load(p)["entries"] == []
    p.write_text(json.dumps([1, 2]))
    assert lu.load(p)["entries"] == []


def test_save_then_load_round_trips_and_is_private(tmp_path):
    p = tmp_path / "local-usage.json"
    state, _, _ = lu.observe(lu.empty(), [_row(tin=5000, tout=1000)], NOW)
    lu.save(p, state)
    assert (os.stat(p).st_mode & 0o777) == 0o600
    assert lu.load(p)["entries"][0]["input_tokens"] == 5000


def test_entries_are_bounded_by_count_and_age():
    state = lu.empty()
    state["entries"] = [
        {"id": f"s{i}", "kind": "terminal", "first_seen": NOW - i,
         "last_seen": NOW - i, "ended_at": NOW - i, "status": "ok"}
        for i in range(600)]
    state["entries"].append({"id": "old", "kind": "terminal",
                             "first_seen": NOW - 100 * DAY,
                             "last_seen": NOW - 100 * DAY,
                             "ended_at": NOW - 100 * DAY, "status": "ok"})
    out = lu.prune(state, NOW)
    assert len(out["entries"]) == 500
    assert "old" not in [e["id"] for e in out["entries"]]
    assert out["entries"][0]["id"] == "s0"


# --- observing rows ---------------------------------------------------------


def test_observe_upserts_a_live_row():
    state, ended, changed = lu.observe(lu.empty(), [_row(tin=2000)], NOW)
    assert changed is True and ended == []
    entry = state["entries"][0]
    assert entry["id"] == "s1" and entry["status"] == "live"
    assert entry["model"] == "qwen3.6:27b" and entry["kind"] == "terminal"


def test_observe_reports_changed_only_on_a_quantum():
    state, _, _ = lu.observe(lu.empty(), [_row(tin=2000)], NOW)
    state, _, changed = lu.observe(state, [_row(tin=2300)], NOW + 5)
    assert changed is False
    state, _, changed = lu.observe(state, [_row(tin=3400)], NOW + 10)
    assert changed is True


def test_observe_marks_a_row_that_left_as_ended_once():
    state, _, _ = lu.observe(lu.empty(), [_row(tin=2000, tout=100)], NOW)
    state, ended, changed = lu.observe(state, [], NOW + 60)
    assert changed is True and len(ended) == 1
    assert ended[0]["status"] == "ok" and ended[0]["ended_at"] == NOW + 60
    state, ended, changed = lu.observe(state, [], NOW + 120)
    assert ended == [] and changed is False


def test_a_session_with_errors_ends_as_errors():
    state, _, _ = lu.observe(lu.empty(), [_row(fails=2)], NOW)
    state, ended, _ = lu.observe(state, [], NOW + 5)
    assert ended[0]["status"] == "errors"


def test_a_bound_session_is_a_card_run():
    state, _, _ = lu.observe(lu.empty(), [_row()], NOW,
                             card_by_sid={"s1": "card-9"})
    assert state["entries"][0]["kind"] == "card"
    assert state["entries"][0]["card_id"] == "card-9"


def test_observe_remembers_the_models_it_saw():
    state, _, _ = lu.observe(lu.empty(), [_row(tag="a:1")], NOW)
    assert "a:1" in state["known_models"]


def test_remember_models_keeps_the_last_non_empty_list():
    state = lu.remember_models(lu.empty(), ["a:1", "b:2"])
    assert lu.remember_models(state, [])["known_models"] == ["a:1", "b:2"]


# --- helpers ----------------------------------------------------------------


def test_record_helper_counts_without_tokens():
    state = lu.record_helper(lu.empty(), "title", True, 12.5,
                             "qwen3.6:27b", NOW)
    entry = state["entries"][0]
    assert entry["kind"] == "helper" and entry["helper"] == "title"
    assert entry["input_tokens"] == 0 and entry["status"] == "ok"
    state = lu.record_helper(state, "title", False, 3.0, "qwen3.6:27b", NOW)
    assert state["entries"][0]["status"] == "errors"


# --- figures ----------------------------------------------------------------


def _ended(sid, at, tin, tout, api_ms, wall_ms, status="ok", kind="card"):
    return {"id": sid, "kind": kind, "model": "m:1", "first_seen": at - 60,
            "last_seen": at, "ended_at": at, "input_tokens": tin,
            "output_tokens": tout, "api_ms": api_ms, "wall_ms": wall_ms,
            "errors": 0 if status == "ok" else 1, "status": status,
            "card_id": "", "helper": ""}


def test_figures_split_today_from_thirty_days():
    state = lu.empty()
    state["entries"] = [
        _ended("a", NOW - 100, 1000, 500, 10_000, 60_000),
        _ended("b", NOW - 5 * DAY, 2000, 1000, 20_000, 120_000,
               status="errors"),
        _ended("c", NOW - 40 * DAY, 9, 9, 9, 9)]
    fig = lu.figures(state, {}, NOW)
    assert fig["today"]["sessions"] == 1
    assert fig["month"]["sessions"] == 2
    assert fig["month"]["tokens_in"] == 3000
    assert fig["month"]["tokens_out"] == 1500
    assert fig["month"]["finished"] == 1 and fig["month"]["errored"] == 1


def test_figures_median_speed_and_run_minutes():
    state = lu.empty()
    state["entries"] = [
        _ended("a", NOW - 10, 0, 100, 10_000, 60_000),    # 10 tok/s
        _ended("b", NOW - 20, 0, 300, 10_000, 180_000),   # 30 tok/s
        _ended("c", NOW - 30, 0, 500, 10_000, 120_000)]   # 50 tok/s
    today = lu.figures(state, {}, NOW)["today"]
    assert today["tok_s"] == 30.0
    assert today["run_minutes"] == 2.0


def test_figures_saved_usd_to_the_cent_matches_the_reference_price():
    state = lu.empty()
    state["entries"] = [_ended("a", NOW - 10, 1_000_000, 100_000, 1, 1)]
    saved = lu.figures(state, {}, NOW)["today"]["saved_usd"]
    assert saved == round(local_models.saved_usd(1_000_000, 100_000), 2)


def test_figures_count_helper_calls_apart_from_sessions():
    state = lu.record_helper(lu.empty(), "title", True, 2.0, "m:1", NOW - 5)
    state = lu.record_helper(state, "priority", False, 2.0, "m:1", NOW - 4)
    today = lu.figures(state, {}, NOW)["today"]
    assert today["sessions"] == 0
    assert today["helper_calls"] == 2 and today["helper_failed"] == 1


def test_figures_with_no_speed_say_none_not_zero():
    assert lu.figures(lu.empty(), {}, NOW)["today"]["tok_s"] is None


# --- the card's line --------------------------------------------------------


def test_card_line_live_and_ended_are_quantised():
    live = {"id": "s", "model": "qwen3.6:27b", "status": "live",
            "kind": "card", "card_id": "c1"}
    assert lu.card_line(live) == "Running on this Mac \u00b7 qwen3.6:27b \u00b7 free"
    done = {"id": "s", "model": "qwen3.6:27b", "status": "ok", "kind": "card",
            "card_id": "c1", "input_tokens": 41234, "output_tokens": 6212,
            "api_ms": 163_000}
    line = lu.card_line(done)
    assert line.startswith("Ran on this Mac \u00b7 qwen3.6:27b \u00b7 41k in / 6.2k out")
    assert "tok/s" in line and "saved" in line
    # a few more tokens do not move the words
    done2 = dict(done, input_tokens=41300, output_tokens=6240)
    assert lu.card_line(done2) == line


def test_latest_for_card_picks_the_newest_entry():
    state = lu.empty()
    state["entries"] = [
        dict(_ended("a", NOW - 100, 1, 1, 1, 1), card_id="c1"),
        dict(_ended("b", NOW - 10, 1, 1, 1, 1), card_id="c1"),
        dict(_ended("c", NOW - 5, 1, 1, 1, 1), card_id="other")]
    assert lu.latest_for_card(state, "c1")["id"] == "b"
    assert lu.latest_for_card(state, "none") is None
