"""The merge-conflict trip's pure rule (`merge_trip.py`): three bad verdicts of
the last five, one place per card, `blocked` outside the window, Resume
starting it afresh, and a file that reads whatever it finds."""

import json

from dark_army_daemon import fast_track, merges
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


def test_a_paused_root_keeps_recording_and_stays_paused():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    before = json.dumps(trips, sort_keys=True)
    after, tripped = mt.note(trips, ROOT, "d", "merged", 500.0)
    assert not tripped and mt.held(after, ROOT)
    assert [r["card"] for r in after[ROOT]["results"]] == ["a", "b", "c", "d"]
    assert after[ROOT]["tripped_at"] == 102.0
    assert after[ROOT]["cards"] == ["a", "b", "c"]
    assert json.dumps(trips, sort_keys=True) == before


def _paused(states, cards, landed):
    return {ROOT: {"results": [{"card": f"r{i}", "state": s, "at": 1.0}
                               for i, s in enumerate(states)],
                   "tripped_at": 1.0, "cards": cards, "landed": landed,
                   "resumed_at": 0.0}}


def test_the_pause_ends_only_when_both_halves_hold():
    abc = ["a", "b", "c"]
    few = ["conflict", "conflict", "merged"]
    many = ["conflict", "conflict", "checks_failed"]
    assert not mt.healed(_paused(few, abc, ["a", "b"])[ROOT])
    assert not mt.healed(_paused(many, abc, abc)[ROOT])
    assert not mt.healed(_paused(few, [], [])[ROOT])          # an empty "all"
    assert not mt.healed(_paused(few, ["a", "b"], ["a", "b"])[ROOT])
    stuck = _paused(many, abc, abc)
    assert mt.end_if_healed(stuck, ROOT, 9.0) == (stuck, None)
    good = _paused(few, abc, abc)
    assert mt.healed(good[ROOT])
    after, was = mt.end_if_healed(good, ROOT, 9.0)
    assert was == good[ROOT] and not mt.held(after, ROOT)
    assert after[ROOT] == {"results": good[ROOT]["results"], "tripped_at": 0.0,
                           "cards": [], "landed": [], "resumed_at": 9.0}


def _land(trips, card, now):
    """One landing Dark Army made, as the mixin records it."""
    trips, _ = mt.note(trips, ROOT, card, "merged", now)
    trips = mt.saw_landed(trips, ROOT, [card])
    return mt.end_if_healed(trips, ROOT, now)


def test_the_night_of_27_december_ends_at_the_third_landing():
    trips, tripped = _feed({}, [("7fa8", "checks_failed"),
                                ("239f", "checks_failed"),
                                ("056f", "checks_failed")])
    assert tripped                                              # 04:59
    trips, ended = _land(trips, "7fa8", 200.0)                  # 05:14
    assert ended is None
    trips, _ = mt.note(trips, ROOT, "715d", "checks_failed", 201.0)
    assert mt.bad_count(trips[ROOT]) == 3
    trips, ended = _land(trips, "239f", 202.0)                  # 05:53
    assert ended is None and mt.bad_count(trips[ROOT]) == 2
    trips, ended = _land(trips, "056f", 203.0)                  # 06:27
    assert ended is not None and not mt.held(trips, ROOT)
    assert mt.bad_count(trips[ROOT]) == 1
    # 06:56 to 08:21: no second pause.
    trips, t1 = mt.note(trips, ROOT, "715d", "checks_failed", 300.0)
    trips, _ = _land(trips, "m1", 301.0)
    trips, _ = _land(trips, "m2", 302.0)
    trips, _ = _land(trips, "m3", 303.0)
    trips, t2 = mt.note(trips, ROOT, "c9b6", "checks_failed", 304.0)
    trips, _ = _land(trips, "c9b6", 305.0)
    assert not t1 and not t2 and not mt.held(trips, ROOT)


def test_a_cause_that_left_the_window_still_counts_as_landed():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    trips, _ = _land(trips, "a", 200.0)
    trips, _ = _feed(trips, [(x, "conflict") for x in "xyzwv"], start=201.0)
    assert "a" not in [r["card"] for r in trips[ROOT]["results"]]
    assert trips[ROOT]["landed"] == ["a"]
    trips, _ = _land(trips, "b", 300.0)
    trips, ended = _land(trips, "c", 301.0)
    assert ended is None and mt.bad_count(trips[ROOT]) == 3
    trips, ended = _land(trips, "q", 302.0)
    assert ended is not None


def test_an_unheard_landing_heals_its_own_place_and_adds_none():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    got = mt.saw_landed(trips, ROOT, ["b", "zz"])
    assert [(r["card"], r["state"]) for r in got[ROOT]["results"]] == [
        ("a", "conflict"), ("b", "merged"), ("c", "conflict")]
    assert got[ROOT]["landed"] == ["b"] and trips[ROOT]["landed"] == []
    assert mt.saw_landed(trips, ROOT, ["zz"]) == trips
    assert mt.saw_landed(trips, "/other", ["a"]) == trips
    free, _ = _feed({}, [("a", "conflict")])
    assert mt.saw_landed(free, ROOT, ["a"]) == free
    assert mt.landed_here({"merge_state": "merged", "merge_note":
                           merges.MERGED_NOTE.format("main", "abc")})
    assert mt.landed_here({"merge_state": "merged", "merge_note":
                           fast_track.NOTE_LANDED.format("main", "abc", 4)})
    assert not mt.landed_here({"merge_state": "merged", "merge_note":
                               merges.ALREADY_MERGED_NOTE})
    assert not mt.landed_here({"merge_state": "merged", "merge_note":
                               fast_track.NOTE_TAKEN_BACK.format("main", "a")})
    assert not mt.landed_here({"merge_state": "conflict", "merge_note":
                               merges.MERGED_NOTE.format("main", "abc")})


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


def test_the_line_says_what_the_pause_waits_for():
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    titles = {"a": "One", "b": "Two", "c": "Three"}
    head = ("Automatic starts are paused since 3 of the last 5 merges stopped "
            "(One, Two, Three). ")
    tail = " Press Resume to let them carry on now."
    assert mt.line(trips[ROOT], titles) == head + (
        "Once those cards have merged and fewer than 3 of the last 5 merges "
        "are stops, they resume by themselves.") + tail
    some = mt.saw_landed(trips, ROOT, ["a", "c"])[ROOT]
    assert mt.line(some, titles) == head + (
        "Still to merge: Two. Once that is done and fewer than 3 of the last "
        "5 merges are stops, they resume by themselves.") + tail
    done = dict(trips[ROOT], landed=["a", "b", "c"])
    assert mt.line(done, titles) == head + (
        "Those cards have merged, but 3 of the last 5 merges are stops. They "
        "resume by themselves once fewer than 3 are.") + tail
    gone = mt.line(some, {"a": "One", "c": "Three"}, by_hand=["b"])
    assert gone.endswith("(One, a deleted card, Three). A deleted card can no "
                         "longer merge, so they resume only when you press "
                         "Resume.")
    assert mt.line(some, titles, by_hand=["b"]) == head + (
        "Dark Army did not merge Two itself, so they resume only when you "
        "press Resume.")
    assert "deleted" not in mt.line(trips[ROOT])            # unknown titles
    assert mt.queue_reason(some) == (
        "Queued — paused since 3 of the last 5 merges in this project "
        "stopped. Dark Army starts it by itself once those cards have merged "
        "and fewer than 3 of the last 5 merges are stops, or press Resume on "
        "the board, or press Start yourself.")


def test_the_file_round_trips(tmp_path):
    trips, _ = _feed({}, [("a", "conflict"), ("b", "conflict"),
                          ("c", "conflict")])
    path = tmp_path / "merge-trip.json"
    path.write_text(json.dumps(mt.to_json(trips)))
    assert mt.load(path) == trips
    landed = mt.saw_landed(trips, ROOT, ["a"])
    path.write_text(json.dumps(mt.to_json(landed)))
    assert mt.load(path)[ROOT]["landed"] == ["a"]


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
    assert got["/ok"]["landed"] == []                   # and an older file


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
