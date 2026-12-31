"""What the "Work in hand" card says, from the board's own facts
(`work_in_hand.py`, `docs/comm-composer.md`, *Work in hand*)."""

import json

from dark_army_daemon import bearings, card_run_steps, work_in_hand, work_mark
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon_work import WorkMixin

NOW = 1_700_000_000.0


def card(cid, title, column="backlog", **extra):
    return {"id": cid, "title": title, "column_name": column,
            "project": "dark-army", "parallel_limit": 4, **extra}


def building(cid, title, **extra):
    base = {"work_active": True, "run_active": True, "link_state": "live",
            "session_id": "s-" + cid, "dispatched_at": NOW - 600}
    base.update(extra)
    return card(cid, title, "in_progress", **base)


def queued(cid, title, at=0.0, **extra):
    return card(cid, title, "backlog", queue_state="queued",
                queued_at=NOW - 3600 + at, queue_reason="Queued — Dark Army "
                "will start it when a place frees up", **extra)


def dep(cid, title, word="not yet", met=False):
    return {"id": cid, "title": title, "met": met, "word": word,
            "column_name": "in_progress"}


def helper(kind):
    return {"subagent_type": kind, "agent_id": kind}


def row(sid, nickname="Bravo", bucket="running", helpers=()):
    return bucket, {"session_id": sid, "nickname": nickname,
                    "subagent_rows": [helper(k) for k in helpers]}


def facts(cards=(), rows=(), needs=(), coordinating=None, wanted=(),
          steps=None, last_merge=0.0):
    table = {r["session_id"]: (bucket, r) for bucket, r in rows}
    return {"cards": list(cards), "rows": table, "needs": list(needs),
            "coordinating": coordinating or {}, "wanted": set(wanted),
            "steps": steps or {}, "last_merge": last_merge}


def body_of(*args, **kwargs):
    return work_in_hand.compose(facts(*args, **kwargs))["body"]


def titles(rows):
    return [r["title"] for r in rows]


def heavy():
    cards = [building(f"b{i}", f"Build {i}") for i in range(4)]
    cards.append(card("m1", "Merge one", "done", review_merge_phase="reviewing"))
    cards.append(card("m2", "Merge two", "done", review_merge_phase="waiting",
                      review_merge_place=1))
    cards += [queued(f"q{i}", f"Queue {i}", i,
                     dependencies=[dep("b0", "Build 0")]) for i in range(3)]
    cards += [queued(f"w{i}", f"Waiting {i}", 10 + i) for i in range(5)]
    return cards


def test_heavy_load_counts():
    got = work_in_hand.compose(facts(heavy(), needs=[{
        "source": "queue", "title": "Push it?", "who": "Lead Agents",
        "ask_id": "a1", "at": NOW - 360}]))
    assert got["counts"] == {"needs": 1, "building": 4, "held": 4, "slots": 4,
                             "merging": 2, "queued": 8, "ready": 0,
                             "planning": 0}


def test_heavy_load_sections():
    body = body_of(heavy())
    assert titles(body["building"]) == [f"Build {i}" for i in range(4)]
    assert titles(body["merging"]) == ["Merge one", "Merge two"]
    assert [g["title"] for g in body["queue"]] == [
        "Waits for: Build 0", "Waits for a free slot"]
    assert body["queue"][0]["unblocks"] == 3


def test_light_load_says_free_slots():
    cards = [building("b", "Only one"),
             queued("q", "Next", dependencies=[dep("b", "Only one")])]
    got = work_in_hand.compose(facts(cards))
    assert got["counts"]["slots"] == 4 and got["body"]["free"] == 3
    assert not got["body"]["needs"] and not got["body"]["merging"]


def test_empty_board_one_project():
    body = body_of([card("a", "Old", "done")], last_merge=NOW - 60)
    assert body["empty"] == {"line": "All 4 slots free", "merge_at": NOW - 60}


def test_empty_without_a_merge_says_no_time():
    body = body_of([card("a", "Old", "done")])
    assert body["empty"] == {"line": "All 4 slots free", "merge_at": 0}


def test_empty_two_projects_never_adds_limits():
    body = body_of([card("a", "A", "done"),
                    card("b", "B", "done", project="other", parallel_limit=2)])
    assert body["empty"]["line"] == "All slots free"


def test_no_helper_gives_no_step():
    body = body_of([building("b", "B")], rows=[row("s-b")])
    assert body["building"][0].get("state", "") == ""
    assert body["building"][0]["who"] == "Bravo"


def test_unknown_helper_gives_no_step():
    body = body_of([building("b", "B")],
                   rows=[row("s-b", helpers=["Explore"])])
    assert body["building"][0].get("state", "") == ""


def test_implementer_wins_over_a_checker():
    body = body_of([building("b", "B")], rows=[row(
        "s-b", helpers=["bc-verifier", "bc-implementer"])])
    assert body["building"][0]["state"] == "building"


def test_checkers_read_checking():
    for kind in ("bc-verifier", "bc-bug-auditor", "bc-integration-reviewer",
                 "bc-security-reviewer"):
        body = body_of([building("b", "B")], rows=[row("s-b", helpers=[kind])])
        assert body["building"][0]["state"] == "checking", kind


def test_a_repair_reads_fixing():
    steps = {"b": {"step": "repair", "verdict": "", "session_id": "s-b"}}
    body = body_of([building("b", "B")], steps=steps,
                   rows=[row("s-b", helpers=["bc-implementer"])])
    assert body["building"][0]["state"] == "fixing"
    block = {"b": {"step": "verify", "verdict": "block", "session_id": "s-b"}}
    assert body_of([building("b", "B")], steps=block,
                   rows=[row("s-b")])["building"][0]["state"] == "fixing"


def test_another_sessions_repair_is_not_this_runs():
    steps = {"b": {"step": "repair", "verdict": "", "session_id": "old"}}
    body = body_of([building("b", "B")], steps=steps, rows=[row("s-b")])
    assert body["building"][0].get("state", "") == ""


def test_waiting_on_the_person_is_needs():
    body = body_of([building("b", "B")], rows=[row(
        "s-b", bucket="waiting", helpers=["bc-implementer"])])
    assert body["building"][0]["state"] == "needs"


def test_a_scout_takes_no_place():
    cards = [building("b", "B"),
             building("s", "Look", kind="scout", work_active=False)]
    got = work_in_hand.compose(facts(cards))
    assert titles(got["body"]["building"]) == ["B", "Look"]
    assert got["body"]["building"][1]["note"] == "takes no place"
    assert got["counts"]["held"] == 1 and got["body"]["free"] == 3


def test_a_lead_names_the_row():
    body = body_of([building("b", "B")], rows=[row("s-b")],
                   coordinating={"b": {"label": "Delta"}})
    assert body["building"][0]["who"] == "Delta"


def test_two_projects_name_the_project_and_show_no_of_n():
    cards = [building("a", "A"), building("b", "B", project="other")]
    got = work_in_hand.compose(facts(cards))
    assert got["counts"]["slots"] == 0
    assert [r["project"] for r in got["body"]["building"]] == [
        "dark-army", "other"]
    one = work_in_hand.compose(facts(cards[:1]))["body"]
    assert "project" not in one["building"][0]


def test_two_unmet_cards_group_under_the_most_wanted():
    cards = [queued("x", "Needs both", 0,
                    dependencies=[dep("a", "Alpha card"),
                                  dep("b", "Beta card")]),
             queued("y", "Needs beta", 1, dependencies=[dep("b", "Beta card")])]
    groups = body_of(cards)["queue"]
    assert [g["title"] for g in groups] == ["Waits for: Beta card"]
    assert groups[0]["rows"][0]["note"] == "also waits for Alpha card"
    assert groups[0]["unblocks"] == 1


def test_no_unblocks_chip_when_nothing_is_held_alone():
    cards = [queued("x", "X", dependencies=[dep("a", "A"), dep("b", "B")])]
    assert body_of(cards)["queue"][0]["unblocks"] == 0


def test_a_merge_pending_dependency_says_so():
    cards = [queued("x", "X", dependencies=[
        dep("a", "A", word="merge pending")])]
    assert body_of(cards)["queue"][0]["title"] == "Waits for: A to be merged"


def test_a_met_dependency_is_not_a_wait():
    cards = [queued("x", "X", dependencies=[dep("a", "A", met=True)])]
    assert body_of(cards)["queue"][0]["title"].startswith("Queued")


def test_a_paused_project_keeps_its_own_reason():
    cards = [queued("x", "X")]
    cards[0]["queue_reason"] = "Queued — autostart is paused here"
    assert body_of(cards)["queue"][0]["title"] == \
        "Queued — autostart is paused here"


def test_groups_order_by_unblocks_and_free_slot_last():
    cards = [building(f"r{i}", f"R{i}") for i in range(4)]
    cards.append(queued("s", "Slot", 0))
    cards.append(queued("a", "A1", 1, dependencies=[dep("r0", "R0")]))
    cards += [queued(f"b{i}", f"B{i}", 2 + i,
                     dependencies=[dep("r1", "R1")]) for i in range(2)]
    assert [g["title"] for g in body_of(cards)["queue"]] == [
        "Waits for: R1", "Waits for: R0", "Waits for a free slot"]


def test_seven_groups_show_five_rows():
    cards = [queued(f"q{i}", f"Q{i}", i,
                    dependencies=[dep(f"d{i}", f"D{i}")]) for i in range(7)]
    body = body_of(cards)
    assert sum(len(g["rows"]) for g in body["queue"]) == 5
    assert len(body["queue"]) == 5 and body["queue_more"] == 2


def test_the_free_slot_group_keeps_its_heading_past_the_cap():
    cards = [building(f"r{i}", f"R{i}") for i in range(4)]
    cards += [queued(f"q{i}", f"Q{i}", i,
                     dependencies=[dep("r0", "R0")]) for i in range(5)]
    cards += [queued(f"w{i}", f"W{i}", 10 + i) for i in range(3)]
    body = body_of(cards)
    last = body["queue"][-1]
    assert last["title"] == "Waits for a free slot"
    assert last["rows"] == [] and last["count"] == 3
    assert body["queue_more"] == 3


def test_ready_by_a_lead_by_a_refused_start_and_neither():
    cards = [card("l", "By lead", plan_path="p.md"),
             card("w", "Wanted", plan_path="p.md"),
             card("n", "Nobody", plan_path="p.md"),
             card("u", "Unplanned"),
             queued("q", "Queued", plan_path="p.md")]
    body = body_of(cards, coordinating={"l": {"label": "Bravo"},
                                        "u": {"label": "Bravo"},
                                        "q": {"label": "Bravo"}},
                   wanted=["w"])
    assert titles(body["ready"]) == ["By lead", "Wanted"]
    assert body["ready"][0]["who"] == "Bravo"


def test_three_and_four_ready():
    cards = [card(f"c{i}", f"C{i}", plan_path="p") for i in range(4)]
    three = body_of(cards[:3], wanted=[c["id"] for c in cards])
    assert len(three["ready"]) == 3 and three["ready_more"] == 0
    four = work_in_hand.compose(facts(cards, wanted=[c["id"] for c in cards]))
    assert len(four["body"]["ready"]) == 3
    assert four["body"]["ready_more"] == 1 and four["counts"]["ready"] == 4


def test_the_queue_is_full_only_while_it_is():
    cards = [card("c", "C", plan_path="p")]
    assert body_of(cards, wanted=["c"])["full"] == 0
    cards += [queued(f"q{i}", f"Q{i}", i) for i in range(20)]
    assert body_of(cards, wanted=["c"])["full"] == 20
    cards[-1]["dependencies"] = [dep("x", "X")]
    assert body_of(cards, wanted=["c"])["full"] == 0
    # A waiting card is judged by the waiting limit, never by the ready one.
    cards = [card("c", "C", plan_path="p", dependencies=[dep("x", "X")])]
    ready = [queued(f"q{i}", f"Q{i}", i) for i in range(20)]
    assert body_of(cards + ready, wanted=["c"])["full"] == 0
    for row_ in ready:
        row_["dependencies"] = [dep("x", "X")]
    assert body_of(cards + ready, wanted=["c"])["full"] == 20


def test_being_planned():
    cards = [card("r", "Refining", "prep", refine_state="live",
                  refine_session_id="s-r"),
             card("p", "Handed", "prep"),
             card("n", "Unhanded", "prep")]
    body = body_of(cards, rows=[row("s-r", "Delta")],
                   coordinating={"p": {"label": "Bravo"}})
    assert [(r["title"], r["who"]) for r in body["planning"]] == [
        ("Refining", "Delta"), ("Handed", "Bravo")]
    assert "since" not in body["planning"][0]


def test_at_most_four_being_planned():
    cards = [card(f"r{i}", f"R{i}", "prep", refine_state="live")
             for i in range(6)]
    got = work_in_hand.compose(facts(cards))
    assert len(got["body"]["planning"]) == 4
    assert got["counts"]["planning"] == 6


def test_needs_are_at_most_five_then_more():
    entries = [{"source": "queue", "title": f"Q{i}?", "who": "Lead",
                "ask_id": f"a{i}", "at": NOW} for i in range(7)]
    body = body_of([], needs=entries)
    assert len(body["needs"]) == 5 and body["needs_more"] == 2
    assert body["needs"][0]["note"] == "Lead asks"
    assert body["needs"][0]["press"] == "answer"


def test_the_press_is_answer_or_open():
    entries = bearings.call_entries(
        {"waiting": [{"session_id": "s", "nickname": "Bravo"}]},
        {"s": {"tool_name": "Bash", "description": "run it"}}, ["s"],
        [card("d", "Decide", "in_progress", decision_question="x",
              decision_due=True),
         card("m", "Check me", "done", manual_check_due=True,
              manual_steps="look")], [])
    rows = body_of([], needs=entries)["needs"]
    by = {r["title"]: r["press"] for r in rows}
    assert by["Bravo"] == "answer"


def test_the_structured_list_renders_to_the_same_digest():
    cards = [card("d", "Done one", "done", closed_by="s9")]
    entries = bearings.call_entries({}, {}, [], cards, [])
    assert [e["item"] for e in entries] == bearings.needs_your_call(
        {}, {}, [], cards, [])
    assert entries[0]["source"] == "card" and entries[0]["title"] == "Done one"


def test_names_are_whole_and_no_id_is_drawn():
    ident = "3751d995" + "a" * 24
    long = "A card title that goes on " * 6
    cards = [building(ident, long),
             queued("9f" * 16, "Next", dependencies=[dep(ident, long)])]
    body = body_of(cards, rows=[row("s-" + ident)])
    assert body["building"][0]["title"] == long.strip()
    drawn = []
    for section in ("needs", "building", "merging", "ready", "planning"):
        for r in body[section]:
            drawn += [r.get(k, "") for k in ("title", "note", "who")]
    for group in body["queue"]:
        drawn.append(group["title"])
    assert not [d for d in drawn if ident[:8] in d or "9f9f9f9f" in d]


def test_the_revision_is_steady_over_time_and_moves_with_the_board():
    one = work_in_hand.compose(facts(heavy()))
    assert one["rev"] == work_in_hand.compose(facts(heavy()))["rev"]
    changed = heavy()
    changed[0]["title"] = "Renamed"
    assert work_in_hand.compose(facts(changed))["rev"] != one["rev"]
    assert all(c in "0123456789abcdef" for c in one["rev"])
    assert 1 <= len(one["rev"]) <= 16


def test_the_body_stays_inside_its_bytes():
    big = "x" * 3000
    cards = [card(f"r{i}", big + str(i), "prep", refine_state="live")
             for i in range(8)]
    cards += [card(f"c{i}", big + str(i), plan_path="p") for i in range(3)]
    cards += [building(f"b{i}", big + str(i)) for i in range(4)]
    got = work_in_hand.compose(facts(cards, wanted=[c["id"] for c in cards]))
    assert len(json.dumps(got["body"])) <= work_in_hand.BODY_BYTES
    assert got["counts"]["planning"] == 8 and got["counts"]["ready"] == 3
    assert not got["body"]["planning"]


def test_the_plain_words_carry_the_counts_then_the_names():
    got = work_in_hand.compose(facts(heavy()))
    text = work_in_hand.plain(got, NOW)
    first = text.splitlines()[0]
    assert first.startswith("Work in hand, as of ")
    assert "4 building" in first and "8 queued" in first
    for wanted in ("Build 0", "Merge two", "Waits for: Build 0", "Waiting 0",
                   "Open the board"):
        assert wanted in text, wanted


def test_the_plain_words_when_nothing_runs():
    got = work_in_hand.compose(facts([card("a", "Old", "done")]))
    text = work_in_hand.plain(got, NOW)
    assert "nothing running, nothing queued" in text
    assert "All 4 slots free" in text


def test_an_older_mark_points_down():
    assert work_in_hand.older(NOW).endswith(". The newest is below.")


# --- the daemon's half (`daemon_work.py`) ------------------------------------


def _work_host(chief="", pool=(), state=None):
    host = WorkMixin()
    host._is_chief_session = lambda sid: sid == chief
    host._delegate_pool = lambda target: [{"session_id": s} for s in pool]
    host._board_state = state or {}
    return host


def test_only_the_chief_and_lead_chats_raise_the_card():
    host = _work_host(chief="c", pool=("l",))
    assert host._work_chat("c") == "chief"
    assert host._work_chat("l") == "lead"
    assert host._work_chat("builder") == ""
    assert host._work_chat("") == ""


def test_a_refused_start_is_forgotten_once_its_card_moves_on():
    host = _work_host(state={"available": True, "cards": [
        {"id": "waits", "column_name": "backlog"},
        {"id": "queued", "column_name": "backlog", "queue_state": "queued"},
        {"id": "moved", "column_name": "in_progress"},
    ]})
    host._queue_wanted = {"waits": 1.0, "queued": 1.0, "moved": 1.0, "gone": 1.0}
    assert set(host._prune_queue_wanted()) == {"waits"}


def test_an_unreadable_board_forgets_no_refused_start():
    host = _work_host(state={"available": False, "cards": []})
    host._queue_wanted = {"waits": 1.0}
    assert set(host._prune_queue_wanted()) == {"waits"}


def test_the_mark_counts_only_alone_on_a_line_outside_a_fence():
    mark = work_mark.WORK_MARK
    assert work_mark.split_work(f"Here.\n{mark}") == "Here."
    assert work_mark.split_work(f"say {mark} in a line") is None
    assert work_mark.split_work(f"```\n{mark}\n```") is None


def test_the_newest_report_of_each_card(tmp_path):
    # `dark_army_daemon/board_run_steps_store.py`, on a real board file.
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        made, _ = store.create({"title": "Reset the waveform", "project": "bob",
                                "prompt": "go", "tool": "claude",
                                "root": "/tmp/x", "column_name": "in_progress"})
        for verdict in ("block", "pass"):
            fields, _ = card_run_steps.clean(
                {"step": "audit", "verdict": verdict})
            store.record_run_step(made["id"], "s1", fields)
        got = store.latest_run_steps([made["id"], "nobody", ""])
        assert list(got) == [made["id"]]
        assert got[made["id"]]["verdict"] == "pass"
        assert got[made["id"]]["session_id"] == "s1"
    finally:
        store.close()


# --- the audit's repairs -----------------------------------------------------


def test_a_sessions_answer_row_names_the_session_and_no_card():
    # Open and Answer prefer a card; a permission or a dialog is answered in
    # the session, so its row carries none.
    body = body_of([building("b", "Reset the waveform", session_id="s9")],
                   needs=[{"source": "session", "who": "Bravo",
                           "item": {"session_id": "s9",
                                    "text": "Bravo wants to run Bash"}}])
    [row] = body["needs"]
    assert row["title"] == "Reset the waveform"
    assert row["session_id"] == "s9" and "card_id" not in row
    assert row["press"] == "answer"


def test_trimmed_rows_are_counted_in_more(monkeypatch):
    monkeypatch.setattr(work_in_hand, "BODY_BYTES", 900)
    cards = [building(f"b{i}", f"Build {i}") for i in range(4)]
    cards += [card(f"m{i}", f"Merge {i}", "done", review_merge_phase="waiting",
                   review_merge_place=i + 1) for i in range(30)]
    cards += [queued(f"q{i}", f"Queue {i}", i) for i in range(8)]
    body = body_of(cards)
    assert len(body["merging"]) < 30
    assert len(body["merging"]) + body["merging_more"] == 30
    assert len(body["building"]) + body["building_more"] == 4
    shown = sum(len(g["rows"]) for g in body["queue"])
    assert shown + body["queue_more"] == 8
    words = work_in_hand.plain({"body": body, "counts": body["counts"]}, NOW)
    assert f"+{body['merging_more']} more" in words


def test_a_card_being_planned_again_is_not_also_ready():
    cards = [card("p", "Planned twice", "backlog", plan_path="plans/x.md",
                  refine_state="live")]
    body = body_of(cards, wanted=("p",))
    assert titles(body["ready"]) == []
    assert titles(body["planning"]) == ["Planned twice"]


def test_an_unreadable_board_says_so_and_counts_nothing():
    got = work_in_hand.compose({"unreadable": True})
    assert got["body"] == {"unreadable": work_in_hand.UNREADABLE, "counts": {}}
    assert got["counts"] == {}
    words = work_in_hand.plain(got, NOW)
    assert "cannot read the board" in words and "nothing running" not in words
