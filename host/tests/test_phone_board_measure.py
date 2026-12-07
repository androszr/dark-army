# host/tests/test_phone_board_measure.py
"""`tools/phone_board_measure.py`, the gate for the phone's per-card delta.

The tool's arithmetic is tested here on synthetic frames; the live ten-minute
capture against a real daemon with a real agent working is the one manual
step (it cannot be made in-process)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "phone_board_measure.py"
SAMPLE = Path(__file__).parent / "fixtures" / "phone_board_measure" / "sample.jsonl"


def _load():
    spec = importlib.util.spec_from_file_location("phone_board_measure", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _card(i, **kw):
    d = {"id": f"c{i}", "title": f"card {i}", "column_name": "backlog",
         "prompt": "p" * 500, "run_health": {"n": 0}}
    d.update(kw)
    return d


def _board(cards):
    return {"available": True, "cards": cards, "counts": {"backlog": len(cards)}}


def test_one_card_moving_costs_a_fraction_of_the_board():
    m = _load()
    base = [_card(1), _card(2, column_name="in_progress"), _card(3)]
    moved = [base[0], _card(2, column_name="in_progress", run_health={"n": 1}), base[2]]
    frames = [(0.0, _board(base)), (60.0, _board(moved)), (120.0, _board(moved))]
    out = m.summarise(frames)
    assert out["board_changes"] == 1
    assert out["minutes"] == 2.0
    assert out["changed_keys"] == {"run_health": 1}
    assert out["live_card_seen"] is True
    assert 0 < out["median_delta_bytes"] < out["median_whole_bytes"]
    whole, delta = out["median_whole_bytes"], out["median_delta_bytes"]
    assert out["median_saving_pct"] == round(100 * (whole - delta) / whole, 1)
    per_hour = 1 / 2.0 * 60
    expected = round(100 * per_hour * (whole - delta) / (whole * (per_hour + 60)), 1)
    assert out["projected_saving_pct"] == expected


def test_a_repeated_id_counts_as_a_whole_board():
    m = _load()
    a = [_card(1), _card(2)]
    b = [_card(1), _card(1, run_health={"n": 9})]  # id repeats: unkeyable
    out = m.summarise([(0.0, _board(a)), (60.0, _board(b))])
    assert out["board_changes"] == 1
    assert out["median_delta_bytes"] == out["median_whole_bytes"]
    assert out["projected_saving_pct"] == 0.0


def test_no_change_reports_zeros_and_the_summary_still_parses():
    m = _load()
    out = m.summarise([(0.0, _board([_card(1)])), (60.0, _board([_card(1)]))])
    assert out["board_changes"] == 0
    assert out["projected_saving_pct"] == 0.0
    assert out["live_card_seen"] is False
    assert m.summarise([]) ["board_changes"] == 0


@pytest.mark.slow
def test_the_replay_prints_the_json_line_last():
    ran = subprocess.run(
        [sys.executable, str(TOOL), "--frames", str(SAMPLE)],
        capture_output=True, text=True, timeout=60, cwd=ROOT / "host")
    assert ran.returncode == 0, ran.stderr
    last = json.loads(ran.stdout.strip().splitlines()[-1])
    for key in ("board_changes", "changes_per_minute", "live_card_seen",
                "median_whole_bytes", "median_delta_bytes",
                "projected_saving_pct", "changed_keys"):
        assert key in last
    assert last["board_changes"] == 3
    assert last["changed_keys"] == {"run_health": 3}


def test_live_is_the_only_place_a_url_is_built():
    text = TOOL.read_text()
    assert text.count("http://127.0.0.1") == 1
    body = text[text.index("def capture_live"):text.index("def main")]
    assert "http://127.0.0.1" in body
