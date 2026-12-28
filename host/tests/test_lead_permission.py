"""`lead_permission.py`: the pure table, the card references, the refusals and
what the file keeps (`docs/chief-agent.md`, *What a hand-off may do*)."""

from __future__ import annotations

import json

import pytest

from dark_army_daemon import chief, lead_permission as lp

CARD = "0123456789abcdef0123456789abcdef"
OTHER = "fedcba9876543210fedcba9876543210"


def _grant(tab="main", terminal="pty-a", state=lp.HELD, at=1.0, how="listed"):
    return {"tab": tab, "terminal": terminal, "label": "Alpha", "at": at,
            "how": how, "state": state, "typed": False}


def _decide(**kw):
    args = dict(lead=True, switch_on=True, card_id=CARD, grant=None,
                tab="main", terminal="pty-a", live=None, finished=False)
    args.update(kw)
    return lp.decide(**args)


@pytest.mark.parametrize("kw,want", [
    ({"lead": False, "grant": _grant()}, (False, "not_lead")),
    ({"switch_on": False, "grant": _grant()}, (False, "switched_off")),
    ({"grant": _grant(state=lp.TAKEN_BACK)}, (False, "taken_back")),
    ({"grant": _grant(state=lp.TAKEN_BACK, tab="t2"),
      "live": {"cards": None}}, (True, "turn")),
    ({"live": {"cards": None, "taken": [CARD]}}, (False, "taken_back")),
    ({"grant": _grant()}, (True, "handed")),
    ({"grant": _grant(tab="t2")}, (False, "not_handed")),
    ({"grant": _grant(terminal="pty-b")}, (False, "not_handed")),
    ({"grant": _grant(terminal=""), "terminal": ""}, (False, "not_handed")),
    ({"grant": _grant(), "finished": True}, (False, "finished")),
    ({"live": {"kind": "milestone", "card": CARD}}, (True, "milestone")),
    ({"live": {"kind": "milestone", "card": OTHER}}, (False, "not_handed")),
    ({"live": {"kind": "handoff", "cards": None}}, (True, "turn")),
    ({"live": {"target": "mission"}}, (True, "turn")),
    ({"live": {"kind": "answer", "cards": []}}, (False, "not_handed")),
    ({"live": {"kind": "answer", "cards": None}}, (True, "turn")),
    ({"live": {"kind": "handoff", "cards": []}}, (False, "not_handed")),
    ({"live": {"kind": "handoff", "cards": [OTHER]}}, (False, "not_handed")),
    ({"live": {"kind": "handoff", "cards": None}, "finished": True},
     (True, "turn")),
    ({"finished": True}, (False, "finished")),
    ({}, (False, "not_handed")),
])
def test_the_table(kw, want):
    assert _decide(**kw) == want


def _cards():
    return [{"id": CARD, "title": "One", "column_name": "backlog"},
            {"id": OTHER, "title": "Two", "column_name": "done"},
            {"id": "0123456700000000", "title": "Three"}]


@pytest.mark.parametrize("ref", [CARD, CARD[:12], OTHER[:8]])
def test_a_full_or_long_enough_reference_resolves(ref):
    ids, error = lp.resolve_refs([ref], _cards())
    assert not error and len(ids) == 1 and ids[0].startswith(ref)


@pytest.mark.parametrize("ref,words", [
    (CARD[:7], "no card has the id"),
    ("abababababab", "no card has the id"),
    (CARD[:8], "names 2 cards"),
    ("", "empty card id"),
])
def test_a_short_unknown_or_ambiguous_reference_refuses_the_list(ref, words):
    ids, error = lp.resolve_refs([OTHER, ref], _cards())
    assert ids == [] and words in error


def test_a_finished_card_refuses_the_list_and_twice_named_is_once():
    ids, error = lp.resolve_refs(
        [OTHER], _cards(), lambda c: c["column_name"] == "done")
    assert ids == [] and "is finished" in error
    assert lp.resolve_refs([CARD, CARD[:12]], _cards())[0] == [CARD]
    assert lp.resolve_refs([CARD] * 13, _cards())[1].startswith("name at most")
    assert lp.resolve_refs("abc", _cards())[1]


def test_mentioned_cards_are_the_open_unlisted_ones():
    done = lambda c: c.get("column_name") == "done"
    got = lp.mentioned_only(f"see {CARD[:8]} and {OTHER[:8]}", _cards(), [], done)
    assert [c["id"] for c in got] == [CARD, "0123456700000000"]
    assert lp.mentioned_only(f"see {CARD[:8]}", _cards(),
                             [CARD, "0123456700000000"], done) == []


def test_each_refusal_says_what_is_missing():
    asked = lp.refusal("not_handed", "T", CARD, True)
    assert "you do not hold \u201cT\u201d (01234567)" in asked
    assert "Dark Army has asked him." in asked and "Do not ask the person" in asked
    assert "asked him" not in lp.refusal("not_handed", "T", CARD)
    assert "took \u201cT\u201d back" in lp.refusal("taken_back", "T", CARD)
    assert "is finished" in lp.refusal("finished", "T", CARD)
    assert "may not start work" in lp.refusal("switched_off", "T", CARD)


def test_a_damaged_entry_is_dropped():
    got = lp.clean_grants({
        "good": _grant(), "noterm": _grant(terminal=""),
        "state": {**_grant(), "state": "odd"}, "how": {**_grant(), "how": "x"},
        "notab": _grant(tab=""), "junk": 5})
    assert list(got) == ["good"]
    assert lp.clean_grants(None) == {} and lp.clean_work([1]) == {}
    assert list(lp.clean_work({"main": {"terminal": "pty-a", "open": True},
                               "t2": {"terminal": ""}})) == ["main"]


def test_the_caps_keep_the_newest():
    many = {f"c{i:03d}": _grant(at=float(i)) for i in range(100)}
    kept = lp.clean_grants(many)
    assert len(kept) == lp.MAX_HELD_PER_TAB and "c099" in kept
    assert "c000" not in kept
    spread = {f"c{i:03d}": _grant(tab=f"t{i % 10}", at=float(i))
              for i in range(150)}
    assert len(lp.clean_grants(spread)) == lp.MAX_GRANTS


def _spread(n, tabs=5, first=1.0):
    """`n` held records, one a second from `first`, round `tabs` tabs."""
    return {f"h{i:03d}": _grant(tab=f"t{i % tabs}", at=first + i)
            for i in range(n)}


def _stop(at, typed=False, tab="t0"):
    return {**_grant(tab=tab, state=lp.TAKEN_BACK, at=at), "typed": typed}


def test_the_file_stays_bounded_when_every_record_is_an_untyped_take_back():
    grants = {f"c{i:03d}": _stop(float(i)) for i in range(lp.MAX_GRANTS + 3)}
    assert list(lp.clean_grants(grants)) == list(grants)[3:]


def test_the_file_and_the_limit_let_the_same_records_go():
    grants = _spread(lp.MAX_GRANTS + 2, tabs=6, first=10.0)
    grants.update(old=_stop(1.0), typed=_stop(1000.0, typed=True))
    dropped = set(grants) - set(lp.clean_grants(grants))
    assert dropped == set(lp.over_cap(grants, "t0"))
    # The typed stop goes though it is the newest, the untyped one stays
    # though it is the oldest, and held cards go oldest first.
    assert dropped == {"typed", "h000", "h001", "h002"}


def test_an_old_take_back_outlives_a_save_and_a_load(tmp_path):
    path = tmp_path / "chief-lines.json"
    chief.save_lines(path, {"grants": {
        "stop": _stop(1.0), **_spread(lp.MAX_GRANTS, first=2.0)}})
    first = chief.load_lines(path)["grants"]
    assert first["stop"]["state"] == lp.TAKEN_BACK
    assert first["stop"]["typed"] is False
    chief.save_lines(path, {"grants": first})
    assert chief.load_lines(path)["grants"] == first


def test_over_cap_drops_a_finished_card_first():
    grants = {f"c{i}": _grant(at=float(i))
              for i in range(lp.MAX_HELD_PER_TAB + 1)}
    assert lp.over_cap(grants, "main") == ["c0"]
    assert lp.over_cap(grants, "main", ["c7"]) == ["c7"]


def test_the_lines_file_keeps_the_records_and_none_and_empty_apart(tmp_path):
    path = tmp_path / "chief-lines.json"
    entry = {"text": "go", "at": 1.0, "target": "mission", "kind": "handoff"}
    chief.save_lines(path, {
        "queued": {"main": [{**entry, "cards": None}, {**entry, "cards": []},
                            {**entry, "cards": [CARD]}]},
        "grants": {CARD: _grant()},
        "work": {"main": {"terminal": "pty-a", "at": 2.0, "open": True}}})
    got = chief.load_lines(path)
    assert [e["cards"] for e in got["queued"]["main"]] == [None, [], [CARD]]
    assert got["grants"][CARD]["terminal"] == "pty-a"
    assert got["work"]["main"]["open"] is True


@pytest.mark.parametrize("text", [None, "not json", "[]", json.dumps({"v": 1})])
def test_an_older_or_damaged_file_holds_nothing(tmp_path, text):
    path = tmp_path / "chief-lines.json"
    if text is not None:
        path.write_text(text)
    got = chief.load_lines(path)
    assert got["grants"] == {} and got["work"] == {}


def _report(marker, words):
    return f"Planned it.\n\n**{marker}** {words}\n1. Yes (recommended)\n2. No"


@pytest.mark.parametrize("marker,words,refused,want", [
    (chief.SETTLE_MARKER, "Which card goes first?", False, "chief"),
    (chief.SETTLE_MARKER, "May I delete the branch?", False, "person"),
    (chief.ASK_MARKER, "Which card goes first?", False, "person"),
    (chief.ASK_MARKER, "The hand-off lapsed. Renew it?", True, "chief"),
    (chief.ASK_MARKER, "The hand-off lapsed. Renew it?", False, "person"),
    (chief.ASK_MARKER, "May I have permission again?", True, "chief"),
    (chief.ASK_MARKER, "Renew it and push?", True, "person"),
    (chief.ASK_MARKER, "Blue or red?", True, "person"),
    (chief.LEGACY_ASK_MARKER, "Renew the permission?", True, "chief"),
    # Whether to merge is the Chief Agent's, marked or not; a STOP is not.
    (chief.ASK_MARKER, "Should I merge the lamp card?", False, "chief"),
    (chief.ASK_MARKER, "Review said STOP. Should I merge it?", False, "person"),
])
def test_whose_question_it_is(marker, words, refused, want):
    assert chief.question_owner(_report(marker, words), refused) == want


def test_a_report_with_no_block_is_nobodys_to_settle():
    assert chief.question_owner("All done.", True) == "person"
    assert chief.asks(_report(chief.SETTLE_MARKER, "Order?"))
    line = chief.settle_line("mission", _report(chief.SETTLE_MARKER, "Order?"),
                             "Bravo")
    assert line.startswith("\u26a0 Lead Agents (Bravo) " + chief.SETTLE_WORDS)
    assert ": For the Chief Agent to settle: Order?" in line   # no bold mark
    assert chief.wake_class(line) == "now"        # never held for a digest


def _marked(question, *options, bold=True):
    heading = chief.SETTLE_MARKER
    if bold:
        heading = f"**{heading}**"
    rows = "".join(f"\n{i}. {o}" for i, o in enumerate(options, 1))
    return f"{heading} {question}{rows}"


_HELD = ("Two finished cards are held for Release 2. Should they go ahead now?",
         "Release both now (recommended): I press mine, they merge in turn, "
         "and a new count must happen anyway.",
         "Keep holding them.")


@pytest.mark.parametrize("above,asked,stopped,want", [
    ("", _marked(*_HELD), False, "chief"),
    ("", _marked(*_HELD, bold=False), False, "chief"),
    ("", _marked("Should the lag fix wait?", "Yes: Release 2 comes first."),
     False, "chief"),
    ("", _marked("May I restart now?", "Not before the 8 am deploy."),
     False, "chief"),
    ("", _marked("The force-quit fix is in. Rebuild now?"), False, "chief"),
    ("The review said STOP.", _marked(
        "Start it again?", "No: it starts once a merge has cleared."),
     False, "chief"),
    ("", _marked(*_HELD), True, "person"),
    ("", _marked("Two cards are held, one with a failed check. Go ahead?",
                 "Release both"), False, "person"),
    ("", _marked("Two cards are held. Go ahead?",
                 "Release both: they go to TestFlight"), False, "person"),
    ("", _marked("Both are ready. Go ahead?", "Release both now"),
     False, "person"),
    ("", _marked("Should Release 2 go out today?"), False, "person"),
    ("", _marked("May the deploy go ahead?"), False, "person"),
    ("", _marked("May I clean up?", "Yes: I delete the old folder"),
     False, "person"),
    ("", _marked("May I run it?", "Yes: it costs $5"), False, "person"),
    ("", _marked("What about the lamp card?",
                 "Go on: I press Review & merge, though the review said STOP"),
     False, "person"),
    *[("", _marked("Go ahead with the lamp card?", f"Yes: {why}"),
       True, "person") for why in (
        "merge it despite the failed check", "merge it anyway",
        "Dark Army merges it tonight", "I'll then merge it",
        "the card is merged tonight", "I press it and it merges",
        "it will merge tonight", "the lamp card merges now",
        "merging despite the failed check")],
    *[("", _marked(asked), False, "person") for asked in (
        "May I cut Release 2?", "May I make Release 2 tonight?",
        "May I send Release 2 out?", "Release 2 is ready. Send it?",
        "Shall I start Release 2?",
        "Which one?\n1. Release 2 tonight",
        "May I press Review & merge? There is a merge clash.",
        "May I press Review & merge on the lamp card with the merge clash?",
        "May I force-quit card 12's session?")],
    *[("", _marked("Two cards are held. Go ahead?", f"Release both {to}"),
       False, "person") for to in (
        "to production", "to the store")],
])
def test_a_marked_block_is_judged_by_the_act_it_asks_for(above, asked,
                                                         stopped, want):
    words = f"{above}\n\n{asked}".strip()
    assert chief.question_owner(words, stopped=stopped) == want


@pytest.mark.parametrize("words", [
    "Is deletion fine?", "It deletes the folder.", "Keep what was deleted?",
    "It costs a little, go on?", "The cost is small, go on?",
    "Was the budget spent right?", "Is the payment due?",
    "It needs money, go on?", "Upload it?", "It was uploaded, keep it?",
    "Approve the removal?"])
def test_a_risky_word_form_stays_with_the_person(words):
    assert chief.question_owner(
        _report(chief.SETTLE_MARKER, words)) == "person"


def test_the_channel_refuses_a_lead_hand_off_without_cards():
    from dark_army_daemon import channel_server
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    sent: list = []
    server.call_daemon = lambda msg: sent.append(msg) or {"ok": True}
    for extra in ({}, {"cards": None}):
        out = server._call_delegate(
            {"target": "mission", "message": "m", **extra})
        assert out["isError"] and "cards is required" in str(out["content"])
    assert sent == []
    server._call_delegate({"target": "mission", "message": "m", "cards": []})
    server._call_delegate({"target": "support", "message": "m"})
    assert sent[0]["cards"] == [] and "cards" not in sent[1]


@pytest.mark.parametrize("words,want", [
    ("Rename the payload field?", "chief"), ("Use a dropdown?", "chief"),
    ("Is the WIP card first?", "chief"), ("Force it through?", "person"),
    ("Is forcing it fine?", "person"), ("Discard the branch work?", "person"),
    ("Ten dollars, go on?", "person"), ("It is $5, go on?", "person"),
    ("It is \u20ac5, go on?", "person"), ("The rows get dropped?", "person"),
    ("It was removed, keep going?", "person"), ("Who pays?", "person"),
])
def test_the_stems_are_bounded_where_words_collide(words, want):
    assert chief.question_owner(_report(chief.SETTLE_MARKER, words)) == want


# --- the order, the room and the drop -----------------------------------------


@pytest.mark.parametrize("card,want", [
    ({"link_state": "dispatching"}, lp.BUSY),
    ({"link_state": "live"}, lp.BUSY),
    ({"column_name": "in_progress"}, lp.BUSY),
    ({"column_name": "done"}, lp.BUSY),
    ({"column_name": "backlog", "queue_state": "queued"}, lp.QUEUED),
    ({"column_name": "backlog"}, lp.WAITING),
    ({}, lp.WAITING),
    (None, lp.WAITING),
])
def test_stage_of_each_kind_of_card(card, want):
    assert lp.stage(card) == want


def test_the_drop_order_is_finished_waiting_queued_then_busy():
    cards = ["busy-old", "queued-old", "wait-new", "wait-old", "done"]
    grants = {c: _grant(at=float(i)) for i, c in enumerate(cards)}
    grants["wait-new"]["at"] = 9.0
    for i in range(lp.MAX_HELD_PER_TAB):
        grants[f"busy{i:02d}"] = _grant(at=100.0 + i)
    stages = {c: lp.BUSY for c in grants if c.startswith("busy")}
    stages["queued-old"] = lp.QUEUED
    assert lp.over_cap(grants, "main", ["done"], stages) == [
        "done", "wait-old", "wait-new", "queued-old", "busy-old"]


def test_drop_keeps_a_building_card_over_a_newer_waiting_one():
    grants = {f"c{i}": _grant(at=float(i))
              for i in range(lp.MAX_HELD_PER_TAB + 1)}
    stages = {"c0": lp.BUSY}
    assert lp.over_cap(grants, "main", stages=stages) == ["c1"]


def test_drop_takes_a_taken_back_record_first_at_the_overall_limit():
    grants = {f"c{i:03d}": _grant(tab=f"t{i % 6}", at=float(i))
              for i in range(lp.MAX_GRANTS + 1)}
    grants["c090"].update(state=lp.TAKEN_BACK, typed=True)
    assert lp.over_cap(grants, "t0") == ["c090"]


def test_drop_keeps_an_untyped_take_back_over_any_held_card():
    grants = {f"c{i:03d}": _grant(tab=f"t{i % 6}", at=float(i))
              for i in range(lp.MAX_GRANTS + 1)}
    grants["c000"]["state"] = lp.TAKEN_BACK
    assert lp.over_cap(grants, "t0") == ["c001"]
    only = {c: {**g, "state": lp.TAKEN_BACK} for c, g in grants.items()}
    assert lp.over_cap(only, "t0") == ["c000"]


def test_room_and_drop_count_an_untyped_take_back():
    grants = {}
    for t in range(4):
        grants.update(_full(23, tab=f"t{t}", terminal="x", prefix=f"t{t}-"))
    for i in range(3):
        grants[f"back{i}"] = _grant(tab="t9", state=lp.TAKEN_BACK)
    assert lp.room(grants, "new", "", [], ()) == 1
    assert _would(grants, ["n0"], tab="new", terminal="") == []
    drop = _would(grants, ["n0", "n1"], tab="new", terminal="")
    assert len(drop) == 1 and not drop[0].startswith("back")
    grants["back0"]["typed"] = True
    assert lp.room(grants, "new", "", [], ()) == 2


def test_drop_counts_only_the_records_on_the_tabs_terminal():
    grants = {f"c{i}": _grant(at=float(i))
              for i in range(lp.MAX_HELD_PER_TAB + 2)}
    grants["c0"]["terminal"] = grants["c1"]["terminal"] = "pty-old"
    assert lp.over_cap(grants, "main", terminal="pty-a") == []
    assert lp.over_cap(grants, "main") == ["c0", "c1"]


def _full(n, tab="main", terminal="pty-a", prefix="h"):
    return {f"{prefix}{i:02d}": _grant(tab=tab, terminal=terminal,
                                       at=float(i)) for i in range(n)}


def _would(grants, ids, incoming=(), done=(), tab="main", terminal="pty-a"):
    return lp.would_drop(grants, tab, terminal, ids, incoming, done, {})


def test_would_drop_counts_what_would_go_and_never_the_grants_given():
    grants = _full(22)
    before = json.dumps(grants, sort_keys=True)
    new = [f"n{i:02d}" for i in range(12)]
    assert _would(grants, new + new[:3]) == [f"h{i:02d}" for i in range(10)]
    assert json.dumps(grants, sort_keys=True) == before


def test_would_drop_is_empty_for_cards_already_held_or_coming():
    grants = _full(lp.MAX_HELD_PER_TAB)
    assert _would(grants, ["h00", "h01"]) == []
    assert _would(_full(22), ["n0", "n0"], incoming=["n0"]) == []
    assert _would(_full(20), [f"n{i}" for i in range(4)],
                  incoming=["w0"]) == ["h00"]


def test_would_drop_lets_finished_cards_make_room():
    grants = _full(lp.MAX_HELD_PER_TAB)
    done = [f"h{i:02d}" for i in range(12)]
    assert _would(grants, [f"n{i}" for i in range(12)], done=done) == []


def test_would_drop_moves_a_card_from_another_lead():
    grants = {**_full(23), **_full(3, tab="t2", terminal="pty-b", prefix="o")}
    assert _would(grants, ["o00"]) == []
    assert _would(grants, ["o00", "o01"]) == ["h00"]


@pytest.mark.parametrize("held", range(lp.MAX_HELD_PER_TAB + 1))
def test_room_agrees_with_would_drop(held):
    grants = {**_full(held), **_full(5, tab="t2", terminal="pty-b",
                                     prefix="o")}
    incoming = ["w0", "w1"] if held <= 22 else []
    free = lp.room(grants, "main", "pty-a", incoming, ())
    assert free == lp.MAX_HELD_PER_TAB - held - len(incoming)
    new = [f"n{i:02d}" for i in range(free)]
    assert _would(grants, new, incoming) == []
    assert _would(grants, new + ["extra"], incoming)


def test_room_is_bound_by_the_overall_limit():
    grants = {}
    for t in range(4):
        grants.update(_full(23, tab=f"t{t}", terminal="x", prefix=f"t{t}-"))
    assert lp.room(grants, "new", "", [], ()) == lp.MAX_GRANTS - 92


def _named(n):
    return [{"id": f"{i:08d}rest", "title": f"Card number {i} " + "x" * 60}
            for i in range(n)]


@pytest.mark.parametrize("n,titles,ids", [(1, 1, 0), (5, 5, 0), (6, 5, 1),
                                          (12, 5, 7)])
def test_names_gives_five_titles_then_short_ids(n, titles, ids):
    words = lp.names(_named(n))
    assert words.count("\u201c") == titles
    for i in range(n):
        assert f"{i:08d}" in words
    assert ("and %d more" % ids in words) is bool(ids)


def test_names_an_unknown_card_by_its_id():
    assert lp.names([{"id": "abcdef0123", "title": ""}]) == "a card (abcdef01)"


def test_let_go_words_fit_and_drop_the_rooms_before_a_name():
    words = lp.let_go_words("Lead Agents (Delta)", _named(12),
                            [("Alpha", 9), ("Bravo", 24)])
    assert len(f"\u21e0 {words}") <= lp.LET_GO_CHARS
    assert "12 cards were let go" in words and "Room: Alpha 9, Bravo 24" in words
    assert all(f"{i:08d}" in words for i in range(12))
    crowd = lp.let_go_words("Lead Agents (Delta)", _named(20),
                            [("A" * 100, 9), ("B" * 100, 24)])
    assert "Room:" not in crowd and all(f"{i:08d}" in crowd
                                        for i in range(20))
    one = lp.let_go_words("Lead Agents (Delta)", _named(1), [])
    assert "1 card was let go" in one and "No Lead holds it now" in one
