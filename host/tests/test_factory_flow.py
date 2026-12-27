"""The factory's figures (`factory_flow.py`): each step's wait, the worst one,
and the words both clients draw."""

from __future__ import annotations

import json

import pytest

from dark_army_daemon import factory_flow as flow

NOW = 2_000_000.0
HOUR = 3600.0


def _got(**loads):
    out = {key: flow.missing() for key, _ in flow.STATIONS}
    for key, load in loads.items():
        out[key] = {"available": True, "count": 1, "load": load, "typical": 60}
    return out


def test_a_step_that_cannot_be_read_is_never_zero_and_never_the_worst():
    got = flow.tests_reading(None, [], NOW)
    assert got["available"] is False
    assert flow.station_line("tests", got) == "Cannot be read right now"
    assert flow.bottleneck({**_got(), "tests": {**got, "load": 999}}, {}) == ""


def test_the_worst_step_is_the_one_with_the_most_waiting():
    assert flow.bottleneck(_got(tests=40.0, review=9.0), {}) == "tests"
    assert flow.bottleneck(_got(tests=9.9, review=5.9), {}) == "", \
        "under the floor nothing is stuck"
    assert flow.bottleneck(_got(tests=40.0, review=9.0),
                           {"tests": 39.0}) == "review", "its usual day"


@pytest.mark.parametrize("step", ["idea", "planned", "build", "you"])
def test_waiting_that_is_nobodys_fault_is_never_the_bottleneck(step):
    assert flow.bottleneck(_got(**{step: 900.0}), {}) == ""


def test_a_step_is_told_after_ten_minutes_and_then_not_for_six_hours():
    state, due = flow.watch({}, "tests", NOW)
    assert due == ""
    state, due = flow.watch(state, "tests", NOW + 599)
    assert due == ""
    state, due = flow.watch(state, "tests", NOW + 600)
    assert due == "tests"
    state, due = flow.watch(state, "tests", NOW + 5 * HOUR)
    assert due == ""
    state, due = flow.watch(state, "tests", NOW + 7 * HOUR)
    assert due == "tests"


def test_a_step_that_changes_starts_its_ten_minutes_again():
    state, _ = flow.watch({}, "tests", NOW)
    state, _ = flow.watch(state, "review", NOW + 500)
    state, due = flow.watch(state, "review", NOW + 900)
    assert due == ""


def test_the_test_line_counts_the_day_and_who_stands_there_now():
    rows = [{"at": NOW - HOUR, "wait_s": 3600}, {"at": NOW - 2 * HOUR,
            "wait_s": 7200}, {"at": NOW - 30 * HOUR, "wait_s": 99_999}]
    text = "\n".join([*map(json.dumps, rows), "{broken", "[]"])
    got = flow.tests_reading(flow.parse_runs(text), [1800.0], NOW)
    assert got == {"available": True, "count": 1, "load": 3.5,
                   "typical": 5400.0}


def test_the_usual_test_day_needs_a_day_with_work():
    day = [{"at": NOW - 30 * HOUR, "wait_s": 360}] * flow.MIN_TURNS
    assert flow.tests_usual(day, NOW) == pytest.approx(2.0)
    assert flow.tests_usual(day[1:], NOW) is None


def test_each_card_stands_in_one_step():
    cards = [
        {"column_name": "prep", "created_at": NOW - 10},
        {"column_name": "backlog", "plan_path": "/p.md", "created_at": NOW},
        {"column_name": "backlog", "queue_state": "queued",
         "queued_at": NOW - 100},
        {"column_name": "in_progress", "dispatched_at": NOW - 50},
        {"column_name": "backlog", "kind": "goal"},
        None,
    ]
    got = flow.card_waits(cards, NOW)
    assert {k: len(v) for k, v in got.items()} == {
        "idea": 1, "planned": 1, "start": 1, "build": 1, "review": 0, "you": 0}
    assert got["start"] == [100.0]


def test_the_usual_load_needs_a_day_of_readings_older_than_today():
    rows: list = []
    for hour in range(60, -1, -1):
        rows = flow.add_history(rows, _got(review=4.0), NOW - hour * HOUR)
    assert flow.usual_of(rows, "review", NOW) == 4.0
    assert flow.usual_of(rows[-20:], "review", NOW) is None
    assert flow.usual_of(["x", {"load": 3}], "review", NOW) is None
    assert len(flow.add_history(rows, _got(), NOW + 60)) == len(rows)


def test_the_section_carries_words_and_counts_only():
    got = flow.section(_got(tests=40.0), "tests", [], landing=False, open_=True)
    assert set(got) == {"available", "open", "landing", "stations", "fixes"}
    assert [s["id"] for s in got["stations"] if s["worst"]] == ["tests"]
    assert all(set(s) == {"id", "label", "line", "count", "available", "worst"}
               for s in got["stations"])
