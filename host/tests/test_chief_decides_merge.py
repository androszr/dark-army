"""The Chief Agent decides on Review & merge himself: a finished card is
pressed without a question to the person, who is asked only about a STOP, a
conflict or failed check, or a card they asked to see first
(`plans/2026-12-22-chief-decides-review-merge.md`, `docs/chief-agent.md`,
*He decides on Review & merge*)."""

from __future__ import annotations

import re
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (bearings, channel_server, chief, daemon_chief,
                              merges)
from tests.test_chief_queue import _as_bob, _events, _rows
from tests.test_lead_coordinates_cards import _card, _lead
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

REPO = Path(__file__).resolve().parents[2]


def _done(cid="c1", **kw):
    kw.setdefault("review_merge_offered", True)
    kw.setdefault("closed_by", "s-card")
    kw.setdefault("closed_by_name", "Cipher")
    kw.setdefault("worktree_branch", f"card/{cid}")
    return _card(cid, column="done", **kw)


def _lines(d, pushed):
    return d._chief_state()["lines"] + [text for _sid, text in pushed]


async def _finish(d, monkeypatch, coordinated=True, **done):
    """A card in progress, then finished; returns `(events, pushed, queued)`."""
    events, pushed, queued = _lead(d, monkeypatch, [
        _card(column="in_progress", session_id="s-card")])
    now = time.time()      # a coordination record is aged against it
    await d._chief_pass(now)
    if coordinated:
        d._chief_coordinate("lead-main", "c1")
    d._board_state = {"cards": [_done(**done)]}
    await d._chief_pass(now + 10)
    return events, pushed, queued


# --- the one rule ------------------------------------------------------------


@pytest.mark.parametrize("card,want", [
    (_done(), True),
    (_done(review_verdict="ship"), True),
    (_done(review_verdict="stop"), False),
    (_done(merge_state="conflict"), False),
    (_done(merge_state="checks_failed"), False),
    (_done(merge_state="merged"), False),
    (_done(merge_state="queued"), False),
    (_done(goal_merging=True), False),
    (_done(manual_steps="1. Open the page."), False),
    (_done(manual_steps="  "), True),
    (_done(review_merge_offered=False), False),
    (_card(column="in_progress", review_merge_offered=True), False),
    ({}, False),
    (None, False),
])
def test_one_rule_for_a_card_that_may_be_pressed(card, want):
    assert merges.awaits_press(card) is want


# --- a followed card ---------------------------------------------------------


@pytest.mark.asyncio
async def test_a_followed_card_is_pressed_without_asking(daemon, monkeypatch):
    d, _ = daemon
    _, pushed, queued = await _finish(d, monkeypatch)
    assert len(queued) == 1
    text = queued[0][1]
    assert "press Review & merge (dark_army_review_merge) now" in text
    assert "nobody's word" in text
    assert "asked for it" not in text
    assert d._chief_state()["open_asks"] == []
    assert not any(chief.UNFOLLOWED_WORDS in ln for ln in _lines(d, pushed))


@pytest.mark.asyncio
async def test_the_followed_press_is_the_ordinary_review_merge_card(
        daemon, monkeypatch):
    d, _ = daemon
    _, _, _ = await _finish(d, monkeypatch, done_at=time.time() - 90)
    seen: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: seen.append((kind, kw)))
    press = AsyncMock(return_value=(True, "review started"))
    monkeypatch.setattr(d, "review_merge_card", press)
    card, detail = await d.chief_review_merge("lead-main", "c1")
    assert card, detail
    press.assert_awaited_once_with("c1")
    kind, kw = seen[-1]
    assert kind == "chief_card_reviewed"
    assert kw["detail"]["kind"] == "lead"
    assert 80 <= kw["detail"]["duration_seconds"] <= 200


@pytest.mark.asyncio
async def test_an_unknown_finish_time_leaves_the_duration_out(
        daemon, monkeypatch):
    d, _ = daemon
    await _finish(d, monkeypatch)
    seen: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: seen.append((kind, kw)))
    monkeypatch.setattr(d, "review_merge_card",
                        AsyncMock(return_value=(True, "review started")))
    assert (await d.chief_review_merge("bob", "c1"))[0]
    assert seen[-1][1]["detail"] == {"kind": "chief"}


# --- a finish nobody follows -------------------------------------------------


@pytest.mark.asyncio
async def test_nobody_follows_it_so_the_done_line_names_it_as_his(
        daemon, monkeypatch):
    d, _ = daemon
    _, pushed, queued = await _finish(d, monkeypatch, coordinated=False)
    assert queued == []
    done = [ln for ln in _lines(d, pushed) if "\u2713 Done:" in ln]
    assert done and chief.UNFOLLOWED_WORDS in done[0]
    assert "hand it to a Lead for Review & merge, or hold it" in done[0]
    assert d._chief_state()["open_asks"] == []


def _marks(**kw):
    return chief.card_marks([_done(**kw)])


def test_it_is_named_once_when_it_becomes_pressable_later():
    early = _marks(review_merge_offered=False)
    now = _marks()
    lines, _ = chief.diff(early, now, {}, {})
    assert lines == [f"{chief.READY_HEAD}Card c1 (p) \u2014 "
                     f"{chief.UNFOLLOWED_WORDS}"]
    assert chief.diff(now, now, {}, {})[0] == []


def test_a_followed_card_has_no_tail_and_no_ready_line():
    before = chief.card_marks([_card(column="in_progress")])
    assert chief.diff(before, _marks(), {}, {}, followed={"c1"})[0] == [
        "\u2713 Done: Card c1 (p)"]
    early = _marks(review_merge_offered=False)
    assert chief.diff(early, _marks(), {}, {}, followed={"c1"})[0] == []


@pytest.mark.parametrize("state", [
    {"review_verdict": "stop"}, {"merge_state": "conflict"},
    {"merge_state": "checks_failed"}, {"goal_merging": True},
    {"review_merge_phase": "reviewing", "review_merge_offered": False},
    {"review_merge_offered": False},
])
def test_no_ready_line_for_a_stop_conflict_goal_or_merge_under_way(state):
    before = chief.card_marks([_card(column="in_progress")])
    lines, _ = chief.diff(before, _marks(**state), {}, {})
    assert not any(chief.UNFOLLOWED_WORDS in ln for ln in lines)


def test_an_older_mark_and_the_first_look_say_nothing():
    old = {"c1": _marks(review_merge_offered=False)["c1"][:9]}
    assert chief.diff(old, _marks(), {}, {})[0] == []


# --- whose question ----------------------------------------------------------


def _block(question, *options):
    rows = "\n".join(f"{i}. {o}" for i, o in enumerate(options, 1))
    return f"I looked.\n**{chief.ASK_MARKER}** {question}\n{rows}"


TABLE = [
    ("Should I press Review & merge on the meeting-list card, or wait?",
     (), "chief"),
    ("The lamp card is finished. Merge it now?",
     ("Merge (recommended) - pushes nothing",), "chief"),
    ("What next for the lamp card?", ("Review & merge it",), "chief"),
    ("Checks are green, no conflicts. Shall Bravo merge it?", (), "chief"),
    ("The review said STOP on the lamp card. Should I press Review & merge "
     "again?", (), "person"),
    ("The merge stopped on a conflict. Merge again?", (), "person"),
    ("A check failed. Should I merge anyway?", (), "person"),
    ("Merge and push?", (), "person"),
    ("Merge it?", ("Merge and release it",), "person"),
    ("Should the Review & merge button be green?", (), "person"),
    ("Should the two lists be merged into one?", (), "person"),
    # The same bad news in other words, and a card asked to be seen first.
    ("The checks did not pass. Merge it?", (), "person"),
    ("The checks aren't passing. Merge it?", (), "person"),
    ("The tests are red. Merge it?", (), "person"),
    ("CI is broken. Should I merge?", (), "person"),
    ("Verdict BLOCK. Should I press Review & merge?", (), "person"),
    ("The review said no. Should I merge?", (), "person"),
    ("The review found a blocker. Merge it?", (), "person"),
    ("The review found two problems. Merge it?", (), "person"),
    ("You asked to see the lamp card first. Merge it now?", (), "person"),
    ("You wanted to see it first. Shall I merge it?", (), "person"),
    ("Do you want to look at it before I merge? Merge it?", (), "person"),
    ("The tests are red.", ("Review & merge it",), "person"),
    ("Merge it?", ("Merge it", "Wait, the build is broken"), "person"),
    # Clean denials stay his.
    ("Checks are green. Should I merge it?", (), "chief"),
    ("Nothing is blocked. Merge it?", (), "chief"),
    ("No blockers and no failed checks. Should I merge?", (), "chief"),
    ("No problems found, not blocked. Shall Bravo merge it?", (), "chief"),
    ("Merged cleanly without conflicts. Merge it now?", (), "chief"),
    ("Should I merge it or not?", (), "chief"),
    ("Merge it?", ("Merge it", "Not yet"), "chief"),
    ("Should I press Review & merge on the Magpie card, or wait?", (), "chief"),
    ("All tests passed. The review said SHIP. Merge it now?", (), "chief"),
    ("The work is done, checks are green and it pushes nothing. OK to merge?",
     ("Yes, merge it", "Hold it"), "chief"),
    ("Both cards are done. Merge them?", (), "chief"),
] + [(q, (), "person") for q in (
    "Nothing failed except the phone tests. Merge it?",
    "No conflicts apart from the lock file. Merge it?",
    "The two branches clash. Should I merge?",
    "Three tests timed out. Merge it?",
    "Two tests are flaky. Merge it?",
    "The merge was declined. Should I merge again?",
    "You said hold it. Merge now?",
    "You said to wait for your look. Merge it?",
    "The review says ITERATE. Merge it?",
    "The review asks for changes. Merge it?",
    "The verdict is HOLD. Merge it?",
    "One acceptance criterion is unmet. Merge it?",
    "The suite errored. Merge it?",
    "The review is a FIX verdict. Merge it?",
    "The review found a security hole. Merge it?",
    "You have a hand check still open. Merge it?",
    "It needs a migration that is irreversible. Merge it?",
    "Merge it and approve the permission?",
    "Merge it and send the email to customers?",
    "Should I merge it and rewrite history?",
    "It bumps the version and ships to everyone. Merge it?",
    "Merge it and send it to testers?",
    "Should I merge it despite the review?",
    "You said to show you this one. Merge it?",
    "The person wants to review it himself first. Merge it?",
    "Something unheard of happened. Merge it?",
)] + [
    ("Merge it?", ("Override the review",), "person"),
]


@pytest.mark.parametrize("question,options,want", TABLE)
def test_whose_merge_question_it_is(question, options, want):
    assert chief.question_owner(_block(question, *options)) == want
    assert chief.merge_question(question, options) is (want == "chief")


@pytest.mark.parametrize("words", [
    _block("Merge it now?") + "\nThe review said STOP.",
    _block("Merge it now?", "Yes", "No, the checks failed"),
    _block("Merge it now?") + "\nThe review said no.",
    _block("Merge it now?", "Yes") + "\nThe checks did not pass.",
])
def test_a_stop_anywhere_in_the_question_block_stays_with_the_person(words):
    assert chief.question_owner(words) == "person"


def test_a_card_title_in_quotes_is_not_an_ask():
    titles = ("Delete the old merge button",)
    q = 'Should I merge "Delete the old merge button" now?'
    assert chief.merge_question(q, titles=titles)


def test_merge_question_never_raises():
    assert chief.merge_question(None) is False
    assert chief.merge_question(5, options=7, titles=None) is False


def _say(question):
    return f"Done. **{chief.ASK_MARKER}** {question}"


async def _lead_asks(d, monkeypatch, question, delegated):
    _as_bob(d, monkeypatch)
    events = _events(d, monkeypatch)
    state = d._chief_state()
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    if delegated:
        state["delegations"]["l1"] = {"target": "mission", "text": "x",
                                      "label": "main tab", "at": 1000.0,
                                      "tab": "main"}
        lines, _ = d._chief_report_lines(state, "l1", "mission",
                                         _say(question), "main tab")
        return events, lines
    d._agents_snapshot_cache = _rows(l1=_say(question), l2="quiet")
    return events, d._chief_asks(state, now=1010.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("delegated", [True, False])
async def test_a_leads_merge_question_is_his_and_enters_no_queue(
        daemon, monkeypatch, delegated):
    d, _ = daemon
    events, lines = await _lead_asks(d, monkeypatch,
                                     "Should I merge the lamp card?",
                                     delegated)
    assert any(chief.SETTLE_WORDS in ln for ln in lines)
    assert d._chief_state()["open_asks"] == []
    assert ("lead_question_settled", {"why": "merge"}) in events


@pytest.mark.asyncio
async def test_a_stop_question_reaches_the_persons_queue(daemon, monkeypatch):
    d, _ = daemon
    _, lines = await _lead_asks(
        d, monkeypatch, "The review said STOP. Merge anyway?", False)
    assert any(ln.startswith("\u2753") for ln in lines)
    assert len(d._chief_state()["open_asks"]) == 1


# --- his filing --------------------------------------------------------------


@pytest.mark.parametrize("kw", [
    {"question": "Should I merge the lamp card?"},
    {"question": "What next?", "options": [{"label": "Review & merge it"}]},
    {"question": "", "questions": [
        {"question": "Which colour?",
         "options": [{"label": "Red"}, {"label": "Blue"}]},
        {"question": "Shall Bravo merge it?",
         "options": [{"label": "Yes"}, {"label": "No"}]}]},
])
def test_he_cannot_file_a_merge_question(daemon, monkeypatch, kw):
    d, _ = daemon
    _as_bob(d, monkeypatch)
    events = _events(d, monkeypatch)
    got = d.chief_queue_file("bob", kw.pop("question"), **kw)
    assert got == (False, chief.MERGE_ASK_REFUSAL)
    assert d._chief_state()["open_asks"] == []
    assert ("chief_merge_ask_refused", {"how": "question"}) in events


@pytest.mark.parametrize("state", [
    {"review_verdict": "stop"}, {"merge_state": "conflict"},
    {"merge_state": "checks_failed"},
])
@pytest.mark.parametrize("by_id", [True, False])
def test_he_may_ask_about_a_card_whose_merge_was_stopped(
        daemon, monkeypatch, state, by_id):
    d, _ = daemon
    _as_bob(d, monkeypatch)
    d._board_state = {"cards": [
        _done(title="Reset the live waveform", **state),
        _done("c2", title="Another finished card")]}
    kw = ({"question": "Should I merge it?", "card_id": "c1"} if by_id else
          {"question": "Should I merge Reset the live waveform?"})
    ok, detail = d.chief_queue_file(
        "bob", kw.pop("question"),
        options=[{"label": "Review & merge"}, {"label": "Hold"}], **kw)
    assert ok, detail
    got = d.chief_queue_file("bob", "Should I merge this one?", card_id="c2")
    assert got == (False, chief.MERGE_ASK_REFUSAL)


def test_a_ready_merge_needs_their_words_and_is_accepted_after(
        daemon, monkeypatch):
    d, _ = daemon
    _as_bob(d, monkeypatch)
    events = _events(d, monkeypatch)
    d._board_state = {"cards": [_done()]}
    for words in ("", "   "):
        got = d.chief_queue_file("bob", "Merge it?", ready="merge",
                                 card_id="c1", persons_word=words)
        assert got == (False, chief.READY_MERGE_WORD_REFUSAL)
    assert not d._chief_state().get("ready_asked")
    assert ("chief_merge_ask_refused", {"how": "ready"}) in events
    ok, ident = d.chief_queue_file(
        "bob", "Merge it?", ready="merge", card_id="c1",
        persons_word="show me that one first")
    assert ok, ident
    item = d._chief_state()["open_asks"][0]
    assert "show me that one first" not in str(item)


def test_a_stop_question_and_a_quoted_merge_title_are_accepted(
        daemon, monkeypatch):
    d, _ = daemon
    _as_bob(d, monkeypatch)
    d._board_state = {"cards": [_done(title="Merge the two lists")]}
    ok, detail = d.chief_queue_file(
        "bob", "The review said STOP. Press Review & merge again?")
    assert ok, detail
    ok, detail = d.chief_queue_file(
        "bob", 'Which colour for "Merge the two lists"?')
    assert ok, detail


def test_the_channel_carries_their_words():
    props = channel_server.QUEUE_ASK_TOOL["inputSchema"]["properties"]
    assert props["persons_word"]["maxLength"] == 300
    server = channel_server.ChannelServer.__new__(channel_server.ChannelServer)
    server.port, server.secret = 1, "s"
    sent: list = []
    server.call_daemon = lambda msg: sent.append(msg) or {"ok": True}
    server._call_queue_ask({"question": "Merge?", "ready": "merge",
                            "card_id": "c1", "persons_word": "show me first"})
    assert sent[0]["persons_word"] == "show me first"


@pytest.mark.asyncio
async def test_the_request_passes_their_words_to_the_first_check(
        daemon, monkeypatch):
    d, store = daemon
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(d, "_board_request_session_fresh",
                        AsyncMock(return_value="bob"))
    monkeypatch.setattr(store, "get", lambda cid: _done(review_tip="t1"))
    d._channels[1] = {"secret": "s3"}
    msg = {"port": 1, "secret": "s3", "question": "Merge?", "ready": "merge",
           "card_id": "c1"}
    reply = await d._handle_chief_queue_request(msg)
    assert reply == {"ok": False, "detail": chief.READY_MERGE_WORD_REFUSAL}
    reply = await d._handle_chief_queue_request(
        {**msg, "persons_word": "show me first"})
    assert reply["ok"], reply


# --- the digest --------------------------------------------------------------


def _digest(cards, chief_on, queue=()):
    out = bearings.compose(
        snapshot={}, prompts={}, notified=(), cards=cards, acks={}, events=[],
        diary_available=True, now=1.0, queue=queue, chief_on=chief_on)
    return {s["key"]: [i["text"] for i in s["items"]] for s in out["sections"]}


def test_the_digest_with_him_running_shows_it_under_way():
    got = _digest([_done()], True)
    assert got["needs_your_call"] == []
    assert got["underway"] == [
        "Card c1 in p \u2014 finished, waiting for the Chief Agent to have "
        "it merged"]


def test_the_digest_with_him_closed_reads_as_before():
    got = _digest([_done()], False)
    assert len(got["needs_your_call"]) == 1
    assert got["underway"] == []


@pytest.mark.parametrize("state", [
    {"review_verdict": "stop"}, {"merge_state": "conflict"},
    {"merge_state": "checks_failed"},
])
def test_a_stop_or_conflict_stays_the_persons_call(state):
    got = _digest([_done(**state)], True)
    assert len(got["needs_your_call"]) == 1
    assert got["underway"] == []


def test_a_card_asked_to_see_first_stays_in_the_queue():
    ask = {"id": "q", "source": "chief", "who": "Chief Agent", "at": 1.0,
           "question": "Merge?", "ready": "merge", "card_id": "c1"}
    got = _digest([_done()], True, [ask])
    assert got["needs_your_call"] == ["Chief Agent asks: Merge?"]
    assert got["underway"] == []


def test_the_daemon_passes_whether_he_is_running(daemon, monkeypatch):
    d, _ = daemon
    d._board_state = {"cards": [_done()]}
    d._agents_snapshot_cache = {}
    for sid, call in (("", 1), ("bob", 0)):
        monkeypatch.setattr(d, "_chief_session_id", lambda sid=sid: sid)
        out = d.bearings_snapshot()
        assert len(out["sections"][0]["items"]) == call


# --- the texts agree ---------------------------------------------------------


OLD_RULE = (
    "only on the person's word",
    "only when the person asked for it",
    "asked for the merge",
    "Review & merge if the hand-off",
    "if the hand-off asked for it, else report that it is ready to merge",
    "Hand it down only on the person's word",
    "on the person's word, presses Review & merge",
    "press Review & merge on the person's word",
)


def _flat(path):
    return " ".join((REPO / path).read_text(encoding="utf-8").split())


def _texts():
    out = {name: _flat(name) for name in (
        "docs/chief-agent-brief.md", "docs/mission-control-brief.md",
        "docs/chief-agent.md", "CLAUDE.md")}
    out["tools"] = " ".join(
        t["description"] for t in (channel_server.REVIEW_MERGE_TOOL,
                                   channel_server.QUEUE_ASK_TOOL))
    out["daemon_chief"] = " ".join((daemon_chief.__doc__ or "").split())
    return out


def test_the_texts_agree_on_the_rule_in_the_briefing():
    assert len(chief.MERGE_RULE) <= 220
    assert chief.MERGE_RULE in chief.OPENING_PROMPT
    full, _ = chief.compose(["\u2713 Done: x"], rules=True)
    assert chief.MERGE_RULE in full
    short, _ = chief.compose(["\u2713 Done: x"], rules=False)
    assert chief.MERGE_RULE not in short


@pytest.mark.parametrize("name", [
    "docs/chief-agent-brief.md", "docs/mission-control-brief.md",
    "docs/chief-agent.md", "CLAUDE.md", "tools"])
def test_the_texts_agree_and_keep_a_stop_as_the_persons(name):
    text = _texts()[name]
    assert re.search(r"nobody's word|needs no word|yours to decide", text), name
    assert "STOP" in text and "conflict" in text and "failed check" in text


def test_no_text_agrees_with_the_old_rule():
    for name, text in _texts().items():
        for old in OLD_RULE:
            # "only on the person's words" is the speed-up's own rule.
            assert not re.search(re.escape(old) + r"(?!s)", text), (name, old)


@pytest.mark.parametrize("path", [
    "docs/chief-agent-brief.md", "docs/mission-control-brief.md"])
def test_both_briefs_agree_push_tag_install_release_stay_forbidden(path):
    text = _flat(path).lower()
    assert re.search(r"never\*?\*? (commit, )?push", text)
    for word in ("tag", "install", "release"):
        assert word in text


# --- the report above the block ----------------------------------------------


@pytest.mark.parametrize("report,question", [
    ("Review & merge on the lamp card was turned down: the review said STOP "
     "because the migration loses rows.",
     "Should I press Review & merge again?"),
    ("The merge stopped on a conflict in board.py.", "Merge it?"),
    ("You asked to see this card first.", "Merge it now?"),
    ("VERDICT: STOP", "Merge it?"),
    ("The verdict is HOLD.", "Merge it?"),
    ("Nothing failed except the phone tests.", "Merge it?"),
    ("Three tests timed out.", "Merge it?"),
])
@pytest.mark.parametrize("marker", [chief.ASK_MARKER, chief.SETTLE_MARKER])
def test_bad_news_above_the_block_stays_with_the_person(
        report, question, marker):
    words = f"{report}\n\n**{marker}** {question}"
    assert chief.question_owner(words) == "person"


def test_a_clean_report_above_the_block_is_still_his():
    words = ("VERDICT: SHIP. No conflicts, and it pushes nothing.\n\n"
             f"**{chief.ASK_MARKER}** Merge it?")
    assert chief.question_owner(words) == "chief"


@pytest.mark.parametrize("state,whose", [
    ({"review_verdict": "stop"}, "person"),
    ({"merge_state": "conflict"}, "person"),
    ({"merge_state": "checks_failed"}, "person"),
    ({}, "chief"),
])
def test_a_stopped_card_it_names_stays_with_the_person(
        daemon, monkeypatch, state, whose):
    d, _ = daemon
    d._board_state = {"cards": [_done(title="Reset the live waveform", **state)]}
    words = (f"**{chief.ASK_MARKER}** Should I merge "
             "Reset the live waveform?")
    assert d._question_owner("l1", words) == whose


# --- named once --------------------------------------------------------------


def test_another_cards_merge_names_nothing_twice():
    base = chief.latch_pressable(None, _marks())
    during = chief.latch_pressable(base, _marks(review_merge_offered=False))
    after = chief.latch_pressable(during, _marks())
    assert chief.diff(base, during, {}, {})[0] == []
    assert chief.diff(during, after, {}, {})[0] == []


def test_a_baseline_during_a_merge_sweeps_nothing_up_later():
    base = chief.latch_pressable(None, _marks(review_merge_offered=False))
    after = chief.latch_pressable(base, _marks())
    assert chief.diff(base, after, {}, {})[0] == []


def test_a_card_that_leaves_done_is_named_again():
    base = chief.latch_pressable(None, _marks())
    back = chief.latch_pressable(base, chief.card_marks(
        [_card(column="in_progress")]))
    again = chief.latch_pressable(back, _marks())
    assert any(chief.UNFOLLOWED_WORDS in ln
               for ln in chief.diff(back, again, {}, {})[0])


@pytest.mark.asyncio
async def test_a_goals_card_is_not_the_leads_to_press(daemon, monkeypatch):
    d, _ = daemon
    _, _, queued = await _finish(d, monkeypatch, goal_merging=True)
    assert queued == []


@pytest.mark.asyncio
async def test_an_open_hand_check_waits_for_the_person_then_is_pressed(
        daemon, monkeypatch):
    """The press would record the check as not checked, so nobody is told to
    press until the person has settled it."""
    d, _ = daemon
    _, _, queued = await _finish(d, monkeypatch, manual_steps="1. Look.")
    assert queued == []
    d._board_state = {"cards": [_done(manual_steps="")]}
    await d._chief_pass(time.time() + 20)
    assert ["press Review & merge" in " ".join(text.split())
            for _tab, text in queued] == [True]


def test_an_unfollowed_card_is_named_once_its_hand_check_is_settled():
    before = chief.card_marks([_card(column="in_progress")])
    held = chief.latch_pressable(before, _marks(manual_steps="1. Look."))
    assert not any(chief.UNFOLLOWED_WORDS in ln
                   for ln in chief.diff(before, held, {}, {})[0])
    after = chief.latch_pressable(held, _marks())
    assert chief.diff(held, after, {}, {})[0] == [
        f"{chief.READY_HEAD}Card c1 (p) \u2014 {chief.UNFOLLOWED_WORDS}"]


def test_the_work_card_agrees_with_the_digest(daemon, monkeypatch):
    d, _ = daemon
    d._board_state = {"cards": [_done()]}
    d._agents_snapshot_cache = {}
    for sid, needs in (("", 1), ("bob", 0)):
        monkeypatch.setattr(d, "_chief_session_id", lambda sid=sid: sid)
        assert len(d._work_facts()["needs"]) == needs


# --- ordinary Lead wording ---------------------------------------------------

_WORK_DONE = (
    "## Work done\n- **Fixed:** the lamp colours no longer jump.\n"
    "- **Changed:** removed the old button, added error handling, and the "
    "history page now shows colours.\n- **Added:** a send button.\n\n"
    "## Still open\nThe work is not pushed. Install is yours.\n\n"
    "## Unchecked\n1. Open the app and look at the lamp page.\n\n"
    "GATES: pytest passed (812 passed, 0 failed), no errors.")
CLEAN_REPORTS = (
    "",
    _WORK_DONE,
    "The bug where the list failed to load is fixed. Checks are green.",
    "Fixed the failing test. The history page now shows colours.",
    "I removed the old button and added the new one. Tests green. "
    "I added error handling for a crash.",
    "VERDICT: SHIP. No conflicts, and it pushes nothing. "
    "Nothing was installed or released.",
    "No tests failed. Nothing is blocked.",
    "The checks are green; the refused-login message is clearer now.",
    "Nothing was blocked. The merge did not fail. "
    "analytics_check: 0 fail. It is no longer blocked.",
)
PLAIN_ASKS = (
    ("Do you want me to merge it?", ()),
    ("Do you want me to merge it (now)?", ()),
    ("Do you want me to press Review & merge?", ()),
    ("Ready to merge. Shall I?", ()),
    ("All 12 tests pass. Merge it?", ()),
    ("Should I merge the meeting list?", ()),
    ("Should I merge the lamp card into main?", ()),
    ("The work is committed on its branch. Should I merge it?", ()),
    ("The meeting list fix is committed on its branch. Should I merge it?",
     ()),
    ("Is it OK if I merge this?", ()),
    ("Can I merge the two-column layout card?", ()),
    ("Is the lamp card ready to merge?", ()),
    ("Tests pass, review is clean. Merge it?", ()),
    ("All checks passed with no errors. Want me to merge it?", ()),
    ("The card is finished and waiting for review. Shall I merge it?", ()),
    ("Merge it?", ("Merge now", "Hold for now")),
    ("Merge it?", ("Review & merge", "Leave it in Done")),
    ("The lamp card is finished. What next?",
     ("Review & merge it (recommended)", "Leave it in Done")),
)


# The report and the block are read apart, so each is varied alone.
@pytest.mark.parametrize("report,question,options", [
    *[(_WORK_DONE, *ask) for ask in PLAIN_ASKS],
    *[(report, *PLAIN_ASKS[0]) for report in CLEAN_REPORTS
      if report != _WORK_DONE],
])
def test_an_ordinary_leads_question_is_his(report, question, options):
    for marker in (chief.ASK_MARKER, chief.SETTLE_MARKER):
        rows = "".join(f"\n{i}. {o}" for i, o in enumerate(options, 1))
        words = f"{report}\n\n**{marker}** {question}{rows}"
        assert chief.question_owner(words) == "chief", marker


@pytest.mark.parametrize("name", [
    "unreviewed", "unfinished", "half-finished", "untested"])
def test_a_card_that_is_not_finished_stays_with_the_person(name):
    for question in (f"Should I merge the {name} card?",
                     f"The {name} card is ready. Merge it?"):
        assert chief.question_owner(_block(question)) == "person"


@pytest.mark.parametrize("report", [
    "The review came back negative.",
    "The review was declined.",
    "The reviewer has doubts about it.",
    "The two branches overlap.",
    "Checks are red.",
    "Two tests are still failing.",
    "Fixed one test but three tests still fail.",
    "The tests did not pass.",
    "The build does not compile.",
    "You told me to see it first.",
    "Do not merge this yet.",
    "Keep it until you have seen it.",
    "VERDICT: ITERATE",
    "pytest: 3 failed, 10 passed.",
    "The review found a problem.",
    "The review failed it.",
    "The reviewer is unhappy.",
    "I was told to show it to the person first.",
    "The hand-off says to show it to the person first.",
    "Held: show it to the person first.",
    "It is held for the person.",
    "The review stopped it.",
    "The merge was blocked.",
    "It was blocked by a dirty checkout.",
    "The merge failed.",
    "The security review said BLOCKED.",
    "The verifier returned FAIL.",
    "One acceptance criterion is not met.",
    "I could not run the tests.",
    "The checks have not been run.",
    "The checks never finished.",
    "The review asked for changes.",
    "The reviewer found a serious bug.",
    "The card has a security hole.",
    "The hand check is still open.",
    "The person asked to try this one before it is merged.",
    "You asked to test it yourself first.",
    "You wanted to try it before it goes in.",
    "Please try it on your phone before I merge.",
    "Please check it on your phone before merging.",
    "The merge needs your approval.",
    "This needs your sign-off before merging.",
    "Merging is waiting on your approval.",
])
def test_a_strong_sign_above_the_block_stays_with_the_person(report):
    for marker in (chief.ASK_MARKER, chief.SETTLE_MARKER):
        words = f"{report}\n\n**{marker}** Merge it?"
        assert chief.question_owner(words) == "person", marker


@pytest.mark.asyncio
async def test_a_goals_card_the_review_stopped_is_never_press_now(
        daemon, monkeypatch):
    d, _ = daemon
    now = time.time()
    _, _, queued = _lead(d, monkeypatch, [
        _card(column="in_progress", session_id="s-card")])
    await d._chief_pass(now)
    d._chief_coordinate("lead-main", "c1")
    looks = [_done(goal_merging=True),
             _done(goal_merging=True, review_verdict="stop"),
             _done(review_verdict="stop"),
             _done(review_verdict="stop")]
    for n, card in enumerate(looks, 1):
        d._board_state = {"cards": [card]}
        await d._chief_pass(now + 10 * n)
    assert not any("press Review & merge" in text for _tab, text in queued)


def test_the_words_of_the_finished_milestone_reported_back_are_a_hold():
    milestone = chief.coordination_text("finished", "Card c1", "c1")
    hold = "show it to the person first"
    assert hold in milestone and "it is held" in milestone
    words = (f"It is held: I was told to {hold}.\n\n"
             f"**{chief.ASK_MARKER}** Merge it?")
    assert chief.question_owner(words) == "person"


# --- several ids in one press ------------------------------------------------


@pytest.mark.asyncio
async def test_a_leads_press_with_several_ids_starts_one_group(
        daemon, monkeypatch):
    d, _ = daemon
    await _finish(d, monkeypatch)
    group = AsyncMock(return_value=(True, "started"))
    single = AsyncMock(return_value=(True, "started"))
    monkeypatch.setattr(d, "review_merge_batch", group)
    monkeypatch.setattr(d, "review_merge_card", single)
    seen: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: seen.append((kind, kw)))
    cards = {"c1": _done("c1"), "c2": _done("c2")}

    async def get(method, *args, **kw):
        return cards.get(args[0]) if method == "get" else None

    monkeypatch.setattr(d, "_board_call", get)
    monkeypatch.setattr(d, "_board", object())
    card, detail = await d.chief_review_merge(
        "lead-main", "", ["c1", "c2"], "small ones")
    assert card, detail
    group.assert_awaited_once_with(["c1", "c2"], "small ones", "lead")
    single.assert_not_awaited()
    assert [kw["card_id"] for kind, kw in seen
            if kind == "chief_card_reviewed"] == ["c1", "c2"]


@pytest.mark.asyncio
async def test_one_id_in_the_list_is_the_ordinary_press(daemon, monkeypatch):
    d, _ = daemon
    await _finish(d, monkeypatch)
    press = AsyncMock(return_value=(True, "review started"))
    monkeypatch.setattr(d, "review_merge_card", press)
    card, detail = await d.chief_review_merge("lead-main", "", ["c1"])
    assert card, detail
    press.assert_awaited_once_with("c1")


@pytest.mark.asyncio
async def test_a_session_that_may_not_press_cannot_join_cards(
        daemon, monkeypatch):
    d, _ = daemon
    await _finish(d, monkeypatch)
    group = AsyncMock()
    monkeypatch.setattr(d, "review_merge_batch", group)
    card, detail = await d.chief_review_merge("somebody", "", ["c1", "c2"])
    assert card is None and detail == daemon_chief.REVIEW_MERGE_ONLY_REFUSAL
    group.assert_not_awaited()


def test_a_request_for_a_higher_test_limit_is_the_chiefs_to_refuse():
    assert chief.raise_question("May we lift the limit on tests?")
    assert chief.raise_question("Which way?", ["Raise budget.json", "Wait"])
    assert not chief.raise_question("Increase the parallel limit?")
    assert not chief.raise_question("Which tests should come out?")
    assert not chief.raise_question(
        "Should the refusal for a request to raise a test limit also count Codex?")
    assert not chief.raise_question(
        "Read the plan 'A request to raise a test limit gets a no' and start it?")
    assert not chief.raise_question(
        "Should the test budget check raise an error or warn when budget.json "
        "is missing?")
    assert not chief.raise_question("Start Raise the test limit today now?",
                                    titles=["Raise the test limit today"])
    assert chief.raise_question("Can the test limit be raised by 3?")
    assert chief.raise_question("We are over the test limit, may I raise it?")
    assert chief.question_owner(_block(
        "Shall I raise the test limit? And which database should we use?")) == (
            "person")
    assert chief.question_owner(_block(
        "Raise the test limit, and which database should we use?")) == "person"
    assert chief.question_owner(_block(
        "Raise the test limit and switch the button to blue?", "Yes", "No")) == (
            "person")
    assert chief.question_owner(_block(
        "Should I raise the test limit by 3? The new cases cover the refusal.",
    )) == "chief"
    assert chief.question_owner(_block(
        "Should I raise the test limit or take tests out?")) == "chief"
    assert chief.question_owner(
        f"I looked.\n**{chief.ASK_MARKER}** The host suite is 3 over. Should I "
        "raise the test limit?\n1. Raise the test limit\n2. Split the card"
    ) == "chief"
    assert chief.raise_question("Should I ask for a raise of the test limit?")
    assert chief.raise_question("Raise it, the test limit is too low")
    assert chief.raise_question("The test limit needs to go up by 3")
    assert chief.raise_question("Can the test limit go up by 3?")
    assert chief.raise_question("Can we raise both test limits?")
    assert chief.raise_question("May we raise the limit of tests?")
    words = _block("Shall I raise the test limit by 3?")
    assert chief.question_owner(words) == "chief"
    assert chief.RAISE_REFUSAL in chief.settle_line("mission", words)
    named = "Raise the test limit today"          # a card's title, no request
    assert chief.RAISE_REFUSAL not in chief.settle_line(
        "mission", _block(f"Start {named} now?"), titles=[named])
    assert chief.question_owner(
        _block("Raise the test limit and delete the data?")) == "person"
