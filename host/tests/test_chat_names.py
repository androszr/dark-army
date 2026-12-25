"""Card codes become card names on the way to the screen
(`dark_army_daemon/chat_names.py`): the rule, its refusals, and the short-id
lookup that says when two cards share a code."""

from __future__ import annotations

import pytest

from dark_army_daemon import chat_names
from dark_army_daemon.board import BoardStore

ID = "3751d995" + "a" * 24
TITLE = "A card agent's question goes to its Lead first"
OTHER_ID = "45dd2ac1" + "b" * 24
OTHER = "Count every agent's wake-ups"
TRICKY_ID = "c0ffee11" + "c" * 24
TRICKY = "Follow up on 45dd2ac1"
NAMES = {
    ID: TITLE, "3751d995": TITLE, OTHER_ID: OTHER, "45dd2ac1": OTHER,
    TRICKY_ID: TRICKY, "c0ffee11": TRICKY, "12345678": "Digits only",
    "deadbeef": "Letters only",
}


def names(text):
    return chat_names.card_names(text, NAMES.get)


def test_the_screenshot_question():
    got = names("The start queue is full at eight, so 3751d995 can't get in. "
                "What should we do?")
    assert got == (f'The start queue is full at eight, so "{TITLE}" can\'t '
                   "get in. What should we do?")


@pytest.mark.parametrize("code", ["3751d995", ID])
def test_eight_and_thirty_two_characters(code):
    assert names(f"Start {code} now.") == f'Start "{TITLE}" now.'


@pytest.mark.parametrize("text", [
    "Start 9999abcd now.",                       # unknown
    "Start 3751d995a now.",                      # nine characters
    "Start 3751d99 now.",                        # seven
    "Start x3751d995 now.",                      # inside a longer word
    "Start 3751d995_x now.",
    "Branch 3751d995-queue-names.",
    "See commit 3751d995 for it.",
    "It was merged as `3751d995`.",
    "Open https://example.test/3751d995 now.",
    "Open cards/3751d995 now.",
    "The file 3751d995.md is there.",
    "Wait 12345678 ticks.",                      # digits only
    "The deadbeef marker.",                      # letters only
])
def test_left_alone(text):
    assert names(text) == text


def test_the_word_card_lets_digits_or_letters_through():
    assert names("card 12345678 waits") == 'card "Digits only" waits'
    assert names("Card deadbeef waits") == 'Card "Letters only" waits'


def test_a_code_two_cards_share_is_left_alone():
    assert chat_names.card_names("Start 3751d995.", lambda c: None) == \
        "Start 3751d995."


@pytest.mark.parametrize("text,want", [
    (f'"{TITLE}" (3751d995) waits', f'"{TITLE}" waits'),
    (f"**{TITLE}** (card 3751d995) waits", f"**{TITLE}** waits"),
    (f"{TITLE.upper()} 3751d995.", f"{TITLE.upper()}."),
    (f'card 3751d995 "{TITLE}" waits', f'"{TITLE}" waits'),
    (f"3751d995 ({TITLE}) waits", f"({TITLE}) waits"),
    (f"\u201c{TITLE}\u201d [`3751d995`] waits",
     f"\u201c{TITLE}\u201d waits"),
])
def test_a_title_beside_the_code_leaves_only_the_title(text, want):
    assert names(text) == want


def test_backticks_around_only_the_code_go_with_it():
    assert names("Start `3751d995` now") == f'Start "{TITLE}" now'
    assert names("Run `start 3751d995` now") == f'Run `start "{TITLE}"` now'


def test_two_cards_in_one_sentence():
    assert names("3751d995 waits on 45dd2ac1.") == \
        f'"{TITLE}" waits on "{OTHER}".'


def test_a_swapped_title_is_not_searched_again():
    assert names("Start c0ffee11 now") == f'Start "{TRICKY}" now'


def test_a_title_is_drawn_as_one_plain_line():
    got = chat_names.card_names("card 3751d995", lambda c: "a\nb\x07\u2028c")
    assert got == 'card "a b c"'


def test_codes_in_names_every_candidate_in_order():
    assert chat_names.codes_in(
        "45dd2ac1 then `3751d995`, commit c0ffee11", "", None) == [
            "45dd2ac1", "3751d995"]


def test_garbage_never_raises():
    for junk in (None, "", 7, object()):
        assert chat_names.card_names(junk, NAMES.get) == str(junk or "")


def test_the_store_lookup_says_when_two_cards_share_a_code(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        def card(title, ident):
            made, detail = store.create({"title": title, "root": "/tmp/p",
                                         "project": "p"})
            assert made, detail
            store._conn.execute("UPDATE cards SET id = ? WHERE id = ?",
                                (ident, made["id"]))
            store._conn.commit()

        card("One", ID)
        card("Two", "abcd1234" + "1" * 24)
        card("Three", "abcd1234" + "2" * 24)
        got = store.cards_by_codes(
            ["3751d995", ID, "abcd1234", "abcd1234" + "2" * 24, "9999abcd",
             "not a code%"])
        assert got["3751d995"]["title"] == "One"
        assert got[ID]["id"] == ID
        assert got["abcd1234"] is None
        assert got["abcd1234" + "2" * 24]["title"] == "Three"
        assert "9999abcd" not in got and "not a code%" not in got
        assert store.cards_by_codes([]) == {}
    finally:
        store.close()


@pytest.mark.parametrize("text,want", [
    ('"Queue names" (**3751d995**) waits', '"Queue names" waits'),
    ("Queue names (**card 3751d995**) waits", "Queue names waits"),
    ('card **3751d995** "Queue names" waits', '"Queue names" waits'),
    ('"Queue names" **(3751d995)** waits', '"Queue names" waits'),
])
def test_bold_beside_the_title_goes_with_the_code(text, want):
    lookup = {"3751d995": "Queue names"}.get
    assert chat_names.card_names(text, lookup) == want
    # A chat's briefing row drops the stars first; both surfaces must agree.
    row = chat_names.card_names(text.replace("**", ""), lookup)
    assert row == want.replace("**", "")


def test_bold_stays_round_a_name_put_in():
    lookup = {"3751d995": "Queue names", "12345678": "Digits"}.get
    assert chat_names.card_names("Ship **3751d995**", lookup) == \
        'Ship **"Queue names"**'
    assert chat_names.card_names("card **12345678**", lookup) == \
        'card **"Digits"**'


# --- the names beside a chat turn (`names_in`) ---------------------------------

CARDS = {
    ID: {"id": ID, "title": TITLE}, "3751d995": {"id": ID, "title": TITLE},
    OTHER_ID: {"id": OTHER_ID, "title": OTHER},
    "45dd2ac1": {"id": OTHER_ID, "title": OTHER}, "aaaa1111": False,
}
SUBJECTS = {"abcdef1": "Stop the helper overwriting the charter",
            "fedcba9876": "Merge card/3751d995: Route questions"}


def look(**over):
    given = dict(
        card=CARDS.get,
        plan=lambda name: CARDS[OTHER_ID] if name == "2026-12-22-wakeups.md" else None,
        commit=SUBJECTS.get,
        tabs={"0a1b2c3d": "Bravo", "99aa88bb": "New session"})
    given.update(over)
    return chat_names.Lookup(**given)


def found(*texts, **over):
    return {e["code"]: (e["kind"], e["id"], e["name"])
            for e in chat_names.names_in(texts, look(**over))}


@pytest.mark.parametrize("code", ["3751d995", ID])
def test_a_card_is_named_at_eight_and_thirty_two(code):
    assert found(f"See {code}.") == {code: ("card", ID, TITLE)}


def test_a_branch_reads_as_its_card():
    branch = "card/3751d995-route-questions"
    assert found(f"On `{branch}` now.") == {branch: ("branch", ID, TITLE)}


def test_a_plan_reads_as_its_card_or_the_files_own_words():
    got = found("plans/2026-12-22-wakeups.md and plans/2026-12-22-chat-names.md")
    assert got["plans/2026-12-22-wakeups.md"] == ("plan", OTHER_ID, OTHER)
    assert got["plans/2026-12-22-chat-names.md"] == ("plan", "", "Chat names")


def test_a_commit_reads_as_its_first_line_or_the_card_it_merged():
    assert found("committed abcdef1 today")["abcdef1"] == (
        "commit", "", SUBJECTS["abcdef1"])
    assert found("merged as fedcba9876")["fedcba9876"] == ("commit", ID, TITLE)


def test_a_commit_word_stops_the_card_from_winning():
    got = found("merged as 3751d995", commit={"3751d995": "Fix it"}.get)
    assert got == {"3751d995": ("commit", "", "Fix it")}


def test_a_tab_and_a_session_read_as_the_agents_name():
    assert found("Tab 0a1b2c3d asks")["0a1b2c3d"] == ("tab", "", "Bravo")
    assert found("99aa88bb is stuck")["99aa88bb"] == ("tab", "", "New session")


def test_an_unknown_code_is_left_unless_it_is_called_a_card():
    assert found("Ship 9999abcd now.") == {}
    assert found("See card 9999abcd now.") == {
        "9999abcd": ("card", "", chat_names.GONE)}


def test_a_shared_code_is_never_named_and_never_gone():
    assert found("card aaaa1111 and aaaa1111", commit=lambda c: "x") == {}


@pytest.mark.parametrize("text", [
    "see https://example.test/3751d995 here",
    "x3751d995y",
    "Wait 12345678 ticks.",
    "/Users/me/plans/2026-12-22-wakeups.md",
])
def test_names_in_leaves_addresses_words_and_digits(text):
    assert found(text) == {}


def test_the_entry_limit():
    cards = {f"{i:07x}a": {"id": f"{i:07x}a" + "0" * 24, "title": f"T{i}"}
             for i in range(1, 100)}
    got = chat_names.names_in(
        [" ".join(f"card {c}" for c in cards)],
        look(card=cards.get, commit=lambda c: None))
    assert len(got) == chat_names.MAX_NAMES == 40


def test_a_title_is_sent_as_one_plain_line():
    card = {"id": ID, "title": "Two\nlines\x07 here"}
    got = found("3751d995", card=lambda c: card)
    assert got["3751d995"][2] == "Two lines here"


# --- one row of the audit each -------------------------------------------------


def _daemon(tmp_path, monkeypatch, *cards):
    from dark_army_daemon import paths
    from dark_army_daemon.daemon import BobDaemon

    monkeypatch.setattr(paths, "CHIEF_QUEUE_PATH", tmp_path / "queue.json")
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d._board_state = {"cards": list(cards) or [
        {"id": ID, "title": TITLE, "column": "done",
         "plan_path": "plans/2026-12-22-wakeups.md"}]}
    return d


def _turn_names(d, turn):
    namer = d._chat_namer("", [])
    namer.prepare([turn.get("text", "")])
    return {e["code"]: e["name"] for e in namer(turn)}


@pytest.mark.parametrize("turn", [
    # a briefing row's text, question, quote and whole answer
    {"shape": {"kind": "briefing", "rows": [
        {"text": "done 3751d995", "ask": "", "quote": "", "full": ""}]}},
    {"shape": {"kind": "briefing", "rows": [{"full": "see 3751d995"}]}},
    # a hand-off's title, tasks and body
    {"shape": {"kind": "handoff", "title": "do 3751d995", "tasks": [], "body": ""}},
    {"shape": {"kind": "handoff", "tasks": ["build 3751d995"]}},
    # a milestone, and the folded line that holds the whole id
    {"text": f'"{TITLE}" (card {ID}): planned'},
    # a reply, and a person's message
    {"text": "I will start 3751d995."},
    # a tool line
    {"kind": "tool", "brief": f"card={ID}"},
    # a helper's description, carried by the call that started it
    {"kind": "tool", "tool": "Agent", "brief": "Verify 3751d995"},
])
def test_each_chat_element_carries_the_name(tmp_path, monkeypatch, turn):
    d = _daemon(tmp_path, monkeypatch)
    assert TITLE in _turn_names(d, turn).values()


def test_a_plan_path_is_looked_up_on_the_board(tmp_path, monkeypatch):
    d = _daemon(tmp_path, monkeypatch)
    assert _turn_names(d, {"text": "plans/2026-12-22-wakeups.md"}) == {
        "plans/2026-12-22-wakeups.md": TITLE}


def test_a_questions_words_are_named_as_before(tmp_path, monkeypatch):
    assert chat_names.card_names("Start 3751d995?", NAMES.get) \
        == f'Start "{TITLE}"?'


def test_a_notification_reads_with_the_name_and_keeps_the_input(tmp_path, monkeypatch):
    d = _daemon(tmp_path, monkeypatch)
    alert = {"body": "3751d995 needs you", "need": "Start 3751d995?",
             "title": "Vex needs you"}
    named = d._named_alerts([alert])[0]
    assert TITLE in named["body"] and TITLE in named["need"]
    assert alert["body"] == "3751d995 needs you"


def test_a_permission_alerts_preview_is_byte_identical(tmp_path, monkeypatch):
    d = _daemon(tmp_path, monkeypatch)
    alert = {"rule": "permission", "kind": "permission",
             "title": "Vex needs you",
             "body": "git show 3751d995", "need": "Approve 3751d995"}
    named = d._named_alerts([alert])[0]
    assert named["body"].encode() == alert["body"].encode()
    assert named["need"].encode() == alert["need"].encode()
    # A channel's `AskUserQuestion` comes by the same rule and is a question.
    asked = d._named_alerts([dict(alert, kind="question",
                                  body="Start 3751d995?",
                                  need="Start 3751d995?")])[0]
    assert TITLE in asked["body"] and TITLE in asked["need"]


def test_the_lock_screen_card_holds_no_code(tmp_path, monkeypatch):
    from dark_army_daemon import live_activity

    item = {"question": f"Start {ID}?", "who": "Lead", "lane": "blocking",
            "at": 1.0, "card_id": ID}
    fields = live_activity.queue_fields([item])
    assert ID not in str(fields) and "3751d995" not in str(fields)


def test_a_departed_author_is_never_a_session_code():
    from dark_army_daemon import goal_thread

    assert goal_thread.author_label("0a1b2c3d-ffff", []) == "an agent"
    assert goal_thread.author_label(
        "0a1b2c3d-ffff", [], names={"0a1b2c3d-ffff": "Vex"}) == "Vex"


def test_a_session_nothing_named_reads_new_session(tmp_path, monkeypatch):
    d = _daemon(tmp_path, monkeypatch)
    d._agents_snapshot_cache = {"waiting": [
        {"session_id": "99aa88bb-cccc", "name": "New session"}]}
    assert _turn_names(d, {"text": "99aa88bb is stuck"}) == {
        "99aa88bb": "New session"}


def test_the_briefs_say_to_name_a_card_by_its_title():
    from pathlib import Path

    docs = Path(__file__).resolve().parents[2] / "docs"
    for name in ("mission-control-brief.md", "chief-agent-brief.md"):
        assert "Name a card by its title." in (docs / name).read_text()


# --- git, and the page's byte bound --------------------------------------------


def test_a_slow_or_missing_git_gives_no_commit_name(tmp_path, monkeypatch):
    import subprocess

    from dark_army_daemon import daemon_chief

    for failure in (subprocess.TimeoutExpired("git", 2), FileNotFoundError()):
        d = _daemon(tmp_path, monkeypatch)

        def boom(*a, _f=failure, **k):
            raise _f

        monkeypatch.setattr(daemon_chief.subprocess, "run", boom)
        d._read_commit_names(str(tmp_path), ["abcdef1"])
        # Not remembered as "no name": the next page asks again.
        assert (str(tmp_path), "abcdef1") not in d._commit_names()


def test_commit_names_are_one_hardened_git_per_page(tmp_path, monkeypatch):
    import subprocess

    from dark_army_daemon import daemon_chief, work_record

    d = _daemon(tmp_path, monkeypatch)
    ran = []

    def fake(argv, **kw):
        ran.append((argv, kw))
        raise subprocess.TimeoutExpired("git", 2)

    monkeypatch.setattr(daemon_chief.subprocess, "run", fake)
    namer = daemon_chief._ChatNamer(d, str(tmp_path), {}, lambda code: None, {})
    texts = ["commit abcdef1", "commit fedcba9"]
    namer.prepare(texts)
    for text in texts:
        assert namer({"text": text}) == []
    assert len(ran) == 1
    argv, kw = ran[0]
    assert argv == work_record.argv_subjects(str(tmp_path),
                                             ["abcdef1", "fedcba9"])
    assert kw["stdin"] == subprocess.DEVNULL
    assert kw["timeout"] == daemon_chief.GIT_NAMES_SECONDS
    assert kw["env"]["GIT_OPTIONAL_LOCKS"] == work_record.git_env()[
        "GIT_OPTIONAL_LOCKS"]


def test_a_commit_only_in_a_cards_whole_answer_is_named(tmp_path, monkeypatch):
    import json
    import subprocess

    from dark_army_daemon import conversation, daemon_chief

    d = _daemon(tmp_path, monkeypatch)
    ran = []

    def fake(argv, **kw):
        ran.append(argv)
        out = "abcdef1" + "0" * 33 + "\x1fFix the tiles\n"
        return subprocess.CompletedProcess(argv, 0, out.encode(), b"")

    monkeypatch.setattr(daemon_chief.subprocess, "run", fake)
    rows = [{"type": "assistant", "timestamp": "2026-12-22T10:00:00Z",
             "message": {"role": "assistant", "id": f"m{i}",
                         "model": "claude-x",
                         "content": [{"type": "text", "text": f"turn {i}"}]}}
            for i in range(2)]
    path = tmp_path / "s.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def shape(kind, text, truncated):
        return {"kind": "briefing",
                "rows": [{"text": "A row", "full": "Merged as abcdef1."}]}

    namer = daemon_chief._ChatNamer(d, str(tmp_path), {}, lambda code: None, {})
    page = conversation.ConversationReader().page(
        "claude", str(path), 0, "", shape=shape, namer=namer)
    for turn in page["turns"]:
        assert [(n["code"], n["name"]) for n in turn["names"]] == [
            ("abcdef1", "Fix the tiles")]
    assert len(ran) == 1


def test_no_lookup_is_made_once_a_turns_names_are_full():
    asked = []
    codes = [f"abc{i:04d}" for i in range(chat_names.MAX_NAMES + 10)]
    got = chat_names.names_in(
        [" ".join(codes)],
        chat_names.Lookup(card=lambda c: None,
                          commit=lambda c: asked.append(c) or "Fix"))
    assert len(got) == len(asked) == chat_names.MAX_NAMES


@pytest.mark.slow
def test_one_git_log_reads_a_pages_commits(tmp_path, monkeypatch):
    import subprocess

    def git(*args):
        return subprocess.run(
            ["git", "-c", "user.name=a", "-c", "user.email=a@b.c", *args],
            cwd=tmp_path, capture_output=True, text=True, check=True).stdout

    git("init", "-q")
    (tmp_path / "f").write_text("x")
    git("add", "f")
    git("commit", "-qm", "Add the file")
    head = git("rev-parse", "HEAD").strip()[:10]
    d = _daemon(tmp_path, monkeypatch)
    # Files named like the codes: git must not call them ambiguous.
    (tmp_path / head).write_text("x")
    (tmp_path / "deadbee1234").write_text("x")
    d._read_commit_names(str(tmp_path), [head, "deadbee1234"])
    assert d._commit_names()[(str(tmp_path), head)] == "Add the file"
    assert d._commit_names()[(str(tmp_path), "deadbee1234")] is None


def test_a_work_cards_turn_is_named_from_its_new_words(tmp_path):
    """The work card writes the turn's words first; the names go with those."""
    import json
    from dark_army_daemon import conversation, work_in_hand

    path = tmp_path / "s.jsonl"
    path.write_text(json.dumps(
        {"type": "assistant", "timestamp": "2026-12-22T10:00:00Z",
         "message": {"role": "assistant", "id": "m0", "model": "claude-x",
                     "content": [{"type": "text", "text":
                                  "Start 3c4112cd.\n<!-- dark-army:work -->"}]}}) + "\n")
    got = work_in_hand.compose({"unreadable": True})
    seen = []

    def namer(turn):
        seen.append(turn["text"])
        return [{"code": "3c4112cd", "kind": "card", "id": "x", "name": "Tiles"}]

    page = conversation.ConversationReader().page(
        "claude", str(path), 0, "",
        shape=lambda kind, text, cut: {"kind": "work", "above": "Start 3c4112cd."},
        namer=_Prepared(namer),
        work=lambda newest: work_in_hand.PageWork(got, newest, "0", {}, 0.0))
    turn = page["turns"][0]
    assert seen == [turn["text"]]
    assert turn["text"].startswith("Start 3c4112cd.\n\nWork in hand")
    assert turn["names"][0]["name"] == "Tiles"
    assert page["work"]["rev"] == got["rev"]


def test_every_phone_message_opens_a_pressed_name():
    """A name is a link of Dark Army's own scheme: a row that draws one and
    does not take the press would hand it to iOS, which opens nothing."""
    from pathlib import Path

    view = (Path(__file__).resolve().parents[2]
            / "ios/BobPhone/CommChatView.swift").read_text()
    for row in ("ChatFoldRow(pill: asksInField, fold: bubble.fold!",
                "ChatPersonMessage(client: client, sessionId: session, "
                "text: bubble.text",
                "MarkdownText(source: bubble.text, base: asksInField ? replyBase : 15)"):
        assert view.count(row) == 1
        after = view[view.index(row):]
        assert "OpenURLAction { openName($0) }" in after[:900], row


class _Prepared:
    def __init__(self, call):
        self._call = call

    def prepare(self, values):
        pass

    def __call__(self, turn):
        return self._call(turn)


def test_names_count_in_the_page_and_go_before_a_message_does(tmp_path):
    from dark_army_daemon import conversation
    import json

    class Namer:
        def prepare(self, texts):
            pass

        def __call__(self, turn):
            return [{"code": "3751d995", "kind": "card", "id": ID,
                     "name": "n" * 500}]

    rows = [{"type": "assistant", "timestamp": "2026-12-22T10:00:00Z",
             "message": {"role": "assistant", "id": f"m{i}",
                         "model": "claude-x",
                         "content": [{"type": "text", "text": "w" * 3000}]}}
            for i in range(120)]
    path = tmp_path / "s.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    reader = conversation.ConversationReader()
    bare = reader.page("claude", str(path), 0, "")
    named = reader.page("claude", str(path), 0, "", namer=Namer())
    assert len(json.dumps(named)) <= conversation.PAGE_BYTES
    assert len(named["turns"]) >= len(bare["turns"]) - 10
    assert named["turns"] and "names" in named["turns"][0]
