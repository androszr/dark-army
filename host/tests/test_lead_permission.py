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
    assert chief.wake_class(line) == "now"        # never held for a digest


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
