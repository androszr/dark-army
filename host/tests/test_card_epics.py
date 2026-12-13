"""The pure epic helper: prompt, command line, parse, ordering, ledger.

`docs/epics.md`. Nothing here forks a process or opens a database.
"""

import json

from dark_army_daemon import card_epics as ce


def _cards(n=4, **extra):
    return [dict({"id": f"id{i}", "column_name": "prep", "title": f"card {i}",
                  "summary": f"summary {i}", "area": "desk", "blocked_by": "",
                  "epic_id": "", "epic_pinned": ""}, **extra)
            for i in range(1, n + 1)]


def test_prompt_uses_tokens_only_and_shows_fixed_and_areas():
    cards = _cards(3)
    cards[1]["epic_id"], cards[1]["epic_pinned"] = "real-epic-id", "1"
    cards[2]["blocked_by"] = "id1"
    epics = [{"id": "real-epic-id", "title": "Existing"}]
    text = ce.prompt_for("proj", cards, epics, ("desk", "host"))
    for real in ("id1", "id2", "id3", "real-epic-id"):
        assert real not in text
    assert "C1" in text and "E1: Existing" in text
    assert "FIXED" in text and "waits-on=C1" in text
    assert "AREAS: desk, host" in text and "area=desk" in text


def test_argv_carries_the_four_flags_and_the_model():
    argv = ce.argv("/bin/claude", "PROMPT")
    assert argv[:3] == ["/bin/claude", "-p", "PROMPT"]
    assert ["--model", ce.MODEL] == argv[3:5]
    for flag in ("--no-session-persistence", "--strict-mcp-config"):
        assert flag in argv
    assert ["--setting-sources", ""] == argv[-4:-2]
    # No tools at all: the helper reads titles and must not read files.
    assert argv[-2:] == ["--tools", ""]


def _tok(cards=None, epics=None):
    cards = cards or _cards(6)
    return cards, ce.tokens_for(cards, epics or [])


def test_parse_accepts_a_good_answer_with_surrounding_prose():
    cards, tok = _tok()
    raw = 'Sure!\n{"epics":[{"epic":"new","title":"Login flow","cards":["C2","C1"]}]}\nDone'
    assert ce.parse(raw, tok) == [
        {"epic": "", "title": "Login flow", "cards": ["id2", "id1"]}]


def test_parse_rejects_prose_truncated_json_and_empty():
    _, tok = _tok()
    assert ce.parse("no braces here", tok) is None
    assert ce.parse('{"epics":[{"epic":"new","title":"x","cards":["C1"', tok) is None
    assert ce.parse('{"epics":[]}', tok) is None
    assert ce.parse('{"epics":"nope"}', tok) is None
    assert ce.parse("", tok) is None


def test_parse_drops_unknown_tokens_and_duplicates_first_wins():
    _, tok = _tok()
    raw = json.dumps({"epics": [
        {"epic": "new", "title": "A", "cards": ["C1", "C2", "C99"]},
        {"epic": "new", "title": "B", "cards": ["C2", "C3", "C4"]}]})
    out = ce.parse(raw, tok)
    assert out[0]["cards"] == ["id1", "id2"]
    assert out[1]["cards"] == ["id3", "id4"]


def test_parse_never_moves_a_fixed_card():
    cards = _cards(4)
    cards[0]["epic_pinned"] = "1"
    cards, tok = _tok(cards)
    raw = json.dumps({"epics": [
        {"epic": "new", "title": "A", "cards": ["C1", "C2", "C3"]}]})
    assert ce.parse(raw, tok)[0]["cards"] == ["id2", "id3"]


def test_parse_drops_one_card_groups_but_counts_fixed_members():
    cards = _cards(4)
    cards[0].update(epic_id="E", epic_pinned="1")
    cards, tok = _tok(cards, [{"id": "E", "title": "Held"}])
    solo = json.dumps({"epics": [
        {"epic": "new", "title": "Solo", "cards": ["C2"]}]})
    assert ce.parse(solo, tok) is None
    joined = json.dumps({"epics": [
        {"epic": "E1", "title": "Held", "cards": ["C2"]}]})
    assert ce.parse(joined, tok) == [
        {"epic": "E", "title": "Held", "cards": ["id2"]}]


def test_parse_clamps_titles_truncates_members_and_cuts_epics():
    cards = _cards(40)
    cards, tok = _tok(cards)
    long_title = "one two three four five six seven eight " + "x" * 200
    big = {"epic": "new", "title": long_title,
           "cards": [f"C{i}" for i in range(1, 13)]}
    out = ce.parse(json.dumps({"epics": [big]}), tok)
    assert len(out[0]["cards"]) == ce.MAX_MEMBERS
    assert len(out[0]["title"].split()) <= ce.MAX_TITLE_WORDS
    assert len(out[0]["title"]) <= ce.MAX_TITLE_CHARS
    many = [{"epic": "new", "title": f"T{i}",
             "cards": [f"C{2 * i + 13}", f"C{2 * i + 14}"]} for i in range(12)]
    out = ce.parse(json.dumps({"epics": many}), tok)
    assert len(out) == ce.MAX_EPICS_PER_REGROUP


def test_parse_drops_an_untitled_new_group():
    _, tok = _tok()
    raw = json.dumps({"epics": [{"epic": "new", "title": "  ",
                                 "cards": ["C1", "C2"]}]})
    assert ce.parse(raw, tok) is None


def test_order_puts_a_dependency_first_and_keeps_proposed_order_otherwise():
    assert ce.order_members(["a", "b", "c"], {}) == ["a", "b", "c"]
    assert ce.order_members(["a", "b", "c"], {"a": ["c"]}) == ["b", "c", "a"]
    assert ce.order_members(["a", "b"], {"a": ["outside"]}) == ["a", "b"]


def test_order_survives_a_cycle():
    assert ce.order_members(["a", "b"], {"a": ["b"], "b": ["a"]}) == ["a", "b"]


def test_fingerprint_is_stable_and_change_sensitive():
    cards = _cards(3)
    assert ce.fingerprint(cards) == ce.fingerprint(list(reversed(cards)))
    other = _cards(3)
    other[0]["title"] = "changed"
    assert ce.fingerprint(cards) != ce.fingerprint(other)
    pinned = _cards(3)
    pinned[0]["epic_pinned"] = "1"
    assert ce.fingerprint(cards) != ce.fingerprint(pinned)


def test_ledger_round_trips_atomically(tmp_path):
    path = tmp_path / "epic-regroup.json"
    led = ce.RegroupLedger(path)
    led.record("/r", 5.0, "fp", "grouped 3 cards into 1 epics")
    led.stamp_all(9.0)
    again = ce.RegroupLedger(path)
    assert again.last_all_at == 9.0
    assert again.get("/r")["fingerprint"] == "fp"
    assert again.newest()["note"].startswith("grouped")
    assert not list(tmp_path.glob("*.tmp"))


def test_ledger_tolerates_corrupt_unknown_and_missing_keys(tmp_path):
    path = tmp_path / "l.json"
    path.write_text("{not json")
    assert ce.RegroupLedger(path).roots == {}
    path.write_text(json.dumps({"future": 1, "roots": {
        "/a": {"at": 3, "extra": "x"}, "/b": "bad", "/c": {"at": "zz"}}}))
    led = ce.RegroupLedger(path)
    assert led.last_all_at == 0.0
    assert led.get("/a") == {"at": 3.0, "fingerprint": "", "note": ""}
    assert led.get("/c")["at"] == 0.0
    assert "/b" not in led.roots
    assert ce.RegroupLedger(tmp_path / "missing.json").newest() == {}


def test_module_names_no_retired_folder_vocabulary():
    import inspect
    assert "initiative" not in inspect.getsource(ce)


def test_at_file_mentions_are_neutralised_in_the_epic_prompt():
    text = "@/Users/x/.dark-army/api-token @~/.dark-army/devices.json"
    cards = [{"id": "a", "title": text, "summary": text},
             {"id": "b", "title": "two", "summary": "s"}]
    prompt = ce.prompt_for(text, cards, [], (text,))
    assert prompt.startswith(ce.PROMPT_HEAD)
    body = prompt[len(ce.PROMPT_HEAD):]
    assert "@" not in body
