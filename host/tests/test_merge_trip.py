"""The merge-conflict trip's pure rule (`merge_trip.py`): three bad verdicts of
the last five, one place per card, `blocked` outside the window, Resume
starting it afresh, and a file that reads whatever it finds."""

import json

from dark_army_daemon import merge_trip as mt
from dark_army_daemon.daemon import PLAN_CHANGED_REFUSAL, PLAN_GATE_REFUSAL

ROOT = "/work/alpha"


def _feed(trips, rows, root=ROOT, start=100.0):
    tripped = False
    for i, (cid, state) in enumerate(rows):
        trips, tripped = mt.note(trips, root, cid, state, start + i)
    return trips, tripped


def test_three_of_five_bad_trips():
    trips, tripped = _feed({}, [("a", "conflict"), ("b", "merged"),
                                ("c", "checks_failed"), ("d", "merged"),
                                ("e", "conflict")])
    assert tripped and mt.held(trips, ROOT)
    assert mt.bad_count(trips[ROOT]) == 3
    assert trips[ROOT]["cards"] == ["a", "c", "e"]
    assert trips[ROOT]["tripped_at"] == 104.0


def test_two_of_five_does_not_trip():
    trips, tripped = _feed({}, [("a", "conflict"), ("b", "merged"),
                                ("c", "checks_failed"), ("d", "merged")])
    assert not tripped and not mt.held(trips, ROOT)


def test_blocked_neither_counts_nor_takes_a_place():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict")])
    before = dict(trips)
    trips, tripped = mt.note(trips, ROOT, "c", "blocked", 200.0)
    assert not tripped and trips == before
    trips, tripped = mt.note(trips, ROOT, "d", "", 201.0)
    assert not tripped and trips == before
    trips, tripped = mt.note(trips, ROOT, "e", "conflict", 202.0)
    assert tripped


def test_a_sixth_result_drops_the_oldest():
    trips, tripped = _feed({}, [("a", "conflict"), ("b", "conflict"),
                                ("c", "merged"), ("d", "merged"),
                                ("e", "merged"), ("f", "merged")])
    assert not tripped
    assert [r["card"] for r in trips[ROOT]["results"]] == [
        "b", "c", "d", "e", "f"]
    trips, tripped = mt.note(trips, ROOT, "g", "conflict", 300.0)
    assert not tripped          # b is the only other bad one left


def test_one_card_takes_one_place():
    trips, tripped = _feed({}, [("a", "conflict")] * 3)
    assert not tripped
    assert len(trips[ROOT]["results"]) == 1


def test_a_card_merged_after_its_conflict_heals_its_place():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict")])
    trips, _ = mt.note(trips, ROOT, "a", "merged", 150.0)
    trips, tripped = mt.note(trips, ROOT, "c", "conflict", 151.0)
    assert not tripped and mt.bad_count(trips[ROOT]) == 2


def test_a_tripped_root_ignores_further_results():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    before = json.dumps(trips, sort_keys=True)
    trips2, tripped = mt.note(trips, ROOT, "d", "merged", 500.0)
    assert not tripped and json.dumps(trips2, sort_keys=True) == before


def test_note_never_mutates_its_argument():
    trips, _ = _feed({}, [("a", "conflict")])
    snapshot = json.dumps(trips, sort_keys=True)
    mt.note(trips, ROOT, "b", "conflict", 9.0)
    mt.note(trips, "/other", "b", "conflict", 9.0)
    assert json.dumps(trips, sort_keys=True) == snapshot


def test_another_root_is_its_own_window():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict")])
    trips, tripped = mt.note(trips, "/work/beta", "c", "conflict", 9.0)
    assert not tripped and not mt.held(trips, "/work/beta")
    assert not mt.held(trips, ROOT)


def test_resume_empties_the_window_so_one_conflict_does_not_trip():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    trips, entry = mt.resume(trips, ROOT, 900.0)
    assert entry is not None and entry["tripped_at"] == 102.0
    assert not mt.held(trips, ROOT)
    assert trips[ROOT]["results"] == [] and trips[ROOT]["resumed_at"] == 900.0
    trips, tripped = mt.note(trips, ROOT, "d", "conflict", 901.0)
    assert not tripped
    # And the same old cards need three fresh stops to trip again.
    trips, tripped = _feed(trips, [("a", "conflict"), ("b", "conflict")],
                           start=902.0)
    assert tripped


def test_resume_of_a_project_not_paused_is_none():
    trips, _ = _feed({}, [("a", "conflict")])
    again, entry = mt.resume(trips, ROOT, 5.0)
    assert entry is None and again == trips
    again, entry = mt.resume({}, ROOT, 5.0)
    assert entry is None


def test_trip_state_names_what_the_bad_results_say():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    assert mt.trip_state(trips[ROOT]) == "conflict"
    trips, _ = _feed({}, [("a", "checks_failed")] * 1
                     + [("b", "checks_failed"), ("c", "checks_failed")])
    assert mt.trip_state(trips[ROOT]) == "checks_failed"
    trips, _ = _feed({}, [("a", "conflict"), ("b", "checks_failed"),
                          ("c", "conflict")])
    assert mt.trip_state(trips[ROOT]) == "mixed"


def test_queue_reason_never_opens_like_the_plan_gate():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    text = mt.queue_reason(trips[ROOT])
    assert text.startswith("Queued — paused")
    assert "3 of the last 5" in text and "Resume" in text
    for refusal in (PLAN_GATE_REFUSAL, PLAN_CHANGED_REFUSAL):
        first = " ".join(refusal.split()[:3])
        assert not text.startswith(first)


def test_line_names_the_cards_and_a_deleted_one():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    text = mt.line(trips[ROOT], {"a": "One", "b": "Two"})
    assert "3 of the last 5" in text
    assert "One, Two, a deleted card" in text
    assert text.endswith("Press Resume to let them carry on.")


def test_the_file_round_trips(tmp_path):
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    path = tmp_path / "merge-trip.json"
    path.write_text(json.dumps(mt.to_json(trips)))
    assert mt.load(path) == trips


def test_load_reads_whatever_it_finds(tmp_path):
    path = tmp_path / "merge-trip.json"
    assert mt.load(path) == {}                          # missing
    path.write_text("{not json")
    assert mt.load(path) == {}                          # damaged
    path.write_text("[1, 2]")
    assert mt.load(path) == {}                          # not a dict
    path.write_text(json.dumps({"roots": "nope"}))
    assert mt.load(path) == {}
    path.write_text(json.dumps({
        "schema": 9, "future": {"x": 1},
        "roots": {"/ok": {"results": [{"card": "a", "state": "conflict",
                                        "at": 1}, {"card": 5}, "junk"],
                          "tripped_at": 7, "cards": ["a", 3], "novel": True},
                  "/bad": "junk", "": {"results": []}}}))
    got = mt.load(path)
    assert list(got) == ["/ok"]
    assert got["/ok"]["results"] == [{"card": "a", "state": "conflict",
                                      "at": 1.0}]
    assert got["/ok"]["tripped_at"] == 7.0 and got["/ok"]["cards"] == ["a"]
    assert got["/ok"]["resumed_at"] == 0.0              # a default on read


def test_at_most_sixty_four_roots_least_recent_dropped(tmp_path):
    trips = {}
    for i in range(70):
        trips, _ = mt.note(trips, f"/r{i}", "a", "conflict", float(i))
    assert len(trips) == mt.MAX_ROOTS
    assert "/r0" not in trips and "/r69" in trips
    path = tmp_path / "t.json"
    rows = {f"/r{i}": {"results": []} for i in range(70)}
    path.write_text(json.dumps({"roots": rows}))
    assert len(mt.load(path)) == mt.MAX_ROOTS


def test_a_pause_outlives_the_cap():
    trips, _ = _feed({}, [("a", "conflict")] * 0
                     + [("a", "conflict"), ("b", "conflict"),
                        ("c", "conflict")], root="/paused")
    for i in range(70):
        trips, _ = mt.note(trips, f"/r{i}", "a", "conflict", 500.0 + i)
    assert mt.held(trips, "/paused") and len(trips) == mt.MAX_ROOTS
