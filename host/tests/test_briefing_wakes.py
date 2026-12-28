"""Fewer, shorter briefings (22 Dec 2026): what wakes the Chief Agent, when,
how long a briefing is and how its room is filled
(`docs/chief-agent.md`, *The briefing*)."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from dark_army_daemon import chat_cards, chief, chief_rebuild, conversation
from dark_army_daemon import daemon_chief, paths
from tests.test_chat_cards import _journal
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "briefings_2026_12_27.txt"

#: Every mark a briefing line opens with, and the class it is placed in.
CLASSES = {
    "\u2753": "now", "\u23f3": "now", "\u26d4": "now", "\u26a0": "now",
    "\u23cf": "now", "\u29d7": "now", "\u23e9": "now", "\u23f9": "now", "\U0001f4a4": "now",
    "\u21a9": "soon",
    "\u2934": "news", "\u2713": "news", "\U0001f4c4": "digest",
    "\u21e0": "digest",
    "\uff0b": "ride", "\u25b8": "ride", "\u21c4": "ride", "\u2212": "ride",
    "\u22ef": "ride", "\U0001f50d": "ride", "\u2714": "ride",
    "\u21e2": "ride", "\u23f8": "ride",
}

LINES = {
    "now": "\u23f3 NEEDS YOU: fixer (p)",
    "soon": "\u21a9 Lead Agents (Bravo) answered: done",
    "digest": "\U0001f4c4 The report is ready: a card (p)",
    "news": "\u2934 Merged: a card (p)",
    "ride": "\u25b8 Started: a card (p)",
}


# --- classes -----------------------------------------------------------------


def test_every_chat_mark_is_placed_on_purpose():
    # The held-line mark is not one the chat reads, so it is pinned here.
    assert set(CLASSES) == set(chat_cards.MARKS) | {chief.HELD_LINE_MARK}
    for mark, cls in CLASSES.items():
        assert chief.wake_class(f"{mark} something") == cls, repr(mark)


@pytest.mark.parametrize("line", ["\u2b50 a new mark", ""])
def test_an_unknown_mark_is_now(line):
    assert chief.wake_class(line) == "now"


# --- when --------------------------------------------------------------------


@pytest.mark.parametrize("cls,due", [
    ("now", 1000.0), ("soon", 1000.0), ("digest", 1000.0), ("news", 1600.0),
    ("ride", 4600.0)])
def test_each_class_alone_when_the_last_briefing_is_old(cls, due):
    assert chief.due_at({cls: 1000.0}, 0.0) == due


def test_the_earliest_wins_and_nothing_gathered_is_never_due():
    assert chief.due_at({"now": 1000.0, "ride": 1000.0}, 999.0) == 1000.0
    assert chief.due_at({"soon": 1000.0, "digest": 1000.0}, 999.0) == 1119.0
    assert chief.due_at({"digest": 1000.0, "ride": 10.0}, 999.0) == 1599.0
    assert chief.due_at({}, 0.0) is None


def _simulate(events):
    """`[(send time, classes)]` for `[(time, classes)]` through `due_at`, the
    way the briefer's clock does it."""
    sends, held, sent_at = [], {}, -10.0 ** 9

    def send(t):
        nonlocal sent_at
        sends.append((t, set(held)))
        held.clear()
        sent_at = t

    for t, classes in events:
        while held and chief.due_at(held, sent_at) < t:
            send(chief.due_at(held, sent_at))
        for cls in classes:
            held.setdefault(cls, t)
        if chief.due_at(held, sent_at) <= t:
            send(t)
    if held:
        send(chief.due_at(held, sent_at))
    return sends


def test_replay_of_27_december_wakes_him_at_most_212_times():
    """`n` now, `s` soon, `d` digest; `a` a report (soon until now), `h`
    housekeeping (now until now), `l` landed (digest until now)."""
    before = {"n": "now", "s": "soon", "d": "digest",
              "a": "soon", "h": "now", "l": "digest"}
    after = {**before, "a": "news", "h": "news", "l": "news"}
    entries = [(float(e.rstrip("nsdahl")), e[len(e.rstrip("nsdahl")):])
               for e in FIXTURE.read_text().split()]

    def sends(classes):
        return len(_simulate([(at, [classes[c] for c in letters])
                              for at, letters in entries]))

    assert sends(before) == 242
    assert sends(after) <= 212


def _old_sends(events):
    """The rule before 22 December: an answer or question at once, anything
    else a minute (needs-you) or ten (progress) after the last briefing."""
    urgent_marks = ("\u23f3", "\u26d4", "\u26a0", "\u23cf", "\u23e9",
                    "\u23f9", "\U0001f4a4", "\u2753", "\u21a9")
    sends, held, sent_at = [], [], -10.0 ** 9

    def due(t):
        if any(m in ("\u2753", "\u21a9") for _, m in held):
            return t
        hold = 60 if any(m in urgent_marks for _, m in held) else 600
        return max(t, sent_at + hold)

    def send(t):
        nonlocal sent_at
        sends.extend((born, m, t) for born, m in held)
        held.clear()
        sent_at = t

    for t, mark in events:
        while held and due(held[-1][0]) < t:
            send(due(held[-1][0]))
        held.append((t, mark))
        if due(t) <= t:
            send(t)
    if held:
        send(due(held[-1][0]))
    return sends


def test_no_decision_is_later_than_under_the_old_rule():
    marks = sorted(CLASSES)
    for seed in range(200):
        rng = random.Random(seed)
        t, events = 0.0, []
        for _ in range(rng.randint(1, 40)):
            t += rng.choice((0, 5, 30, 90, 300, 900, 4000))
            events.append((t, rng.choice(marks)))
        new = _simulate([(t, [CLASSES[m]]) for t, m in events])
        old = {(born, mark): at for born, mark, at in _old_sends(events)}
        for born, mark in events:
            if CLASSES[mark] != "now":
                continue
            arrived = min(at for at, _ in new if at >= born)
            assert arrived <= old[(born, mark)], (seed, born, mark)


# --- room --------------------------------------------------------------------


def _answer(n, label="Bravo"):
    return chief.answer_line("mission", "y" * n, label)


def test_one_long_answer_arrives_whole():
    text = chief.render([_answer(1400)], rules=False)
    assert "y" * 1400 in text
    assert len(text) <= chief.BRIEFING_CHARS


def test_an_answer_is_quoted_up_to_answer_chars():
    assert chief.ANSWER_CHARS == 1500 and chief.QUOTE_CHARS == 600
    assert _answer(1400).endswith("y")
    assert _answer(1600).endswith("\u2026")


@pytest.mark.asyncio
async def test_answers_that_do_not_fit_come_whole_in_the_next_briefings(
        daemon, monkeypatch):
    d, _ = daemon
    _, pushed, _ = _wire(d, monkeypatch)
    state = await _baseline(d)                  # sent_at is 1000
    first, second = _answer(1400, "Alpha"), _answer(1400, "Bravo")
    short = _answer(200, "Delta")
    d._chief_gather(state, [first, second, short], 1010.0)
    await d._chief_pass(1000.0 + chief.SOON_SECONDS)
    assert pushed[0].split("\n")[1:] == [first, short]
    await d._chief_pass(1000.0 + 2 * chief.SOON_SECONDS - 1)
    assert len(pushed) == 1
    await d._chief_pass(1000.0 + 2 * chief.SOON_SECONDS)
    assert pushed[1].split("\n")[1:] == [second]
    assert state["lines"] == []
    assert all(len(text) <= chief.BRIEFING_CHARS for text in pushed)


def test_a_question_goes_first_and_whole_and_the_long_answer_next():
    ask = ("\u2753 Lead Agents (Bravo) asks: Which? " + "q" * 540
           + " Options: 1) keep 2) drop")
    assert 580 < len(ask) < 640
    text, left = chief.compose([_answer(1500), ask])
    assert text.split("\n")[1:] == [ask] and left == [_answer(1500)]
    assert len(text) <= chief.BRIEFING_CHARS
    text, left = chief.compose(left)
    assert text.split("\n")[1:] == [_answer(1500)] and left == []
    assert len(text) <= chief.BRIEFING_CHARS


def test_one_leads_answers_never_change_order():
    alpha, bravo = _answer(1400, "Alpha"), _answer(1400, "Bravo")
    later = _answer(200, "Bravo")               # it would fit beside Alpha's
    text, left = chief.compose([alpha, bravo, later], rules=False)
    assert text.split("\n")[1:] == [alpha] and left == [bravo, later]
    # A waiting report goes after the answers of other Leads, never before
    # its own Lead's earlier one.
    other = chief.Waiting(_answer(60, "Charlie"))
    older = chief.Waiting(_answer(80, "Bravo"))
    text, left = chief.compose([other, older, later], rules=False)
    assert text.split("\n")[1:] == [older, later, other] and left == []


@pytest.mark.asyncio
async def test_the_full_rules_never_cut_an_answer(daemon, monkeypatch):
    d, _ = daemon
    _, pushed, _ = _wire(d, monkeypatch)
    state = await _baseline(d)
    d._chief_gather(state, [_answer(1400)], 1010.0)
    await d._chief_pass(1000.0 + chief.SOON_SECONDS)
    assert pushed[0].split("\n")[1:] == [_answer(1400)]
    assert chief.ASK_RULE not in pushed[0]
    d._chief_note("\u26a0 something")
    await d._chief_pass(1200.0)
    assert chief.ASK_RULE in pushed[1]


@pytest.mark.asyncio
async def test_the_oldest_answer_waits_behind_urgent_lines_once(
        daemon, monkeypatch):
    d, _ = daemon
    _, pushed, _ = _wire(d, monkeypatch)
    state = await _baseline(d)
    asks = [f"\u2753 Lead Agents (Alpha) asks: q{i} " + "q" * 550
            for i in (1, 2)]
    d._chief_gather(state, [_answer(1500), asks[0]], 1010.0)
    await d._chief_pass(1010.0)
    assert pushed[0].split("\n")[1:] == [asks[0]]
    assert state["lines"] == [_answer(1500)]
    d._chief_gather(state, [asks[1]], 1020.0)
    await d._chief_pass(1020.0)
    body = pushed[1].split("\n")[1:]
    assert body[0] == asks[1] and len(body) == 2
    assert body[1].startswith(_answer(1500)[:200])
    assert body[1].endswith("\u2026") and state["lines"] == []
    assert len(pushed[1]) <= chief.BRIEFING_CHARS
    # Clipped either way, so the full rules give way when they are due too.
    both = [_answer(1500), asks[1]]
    assert (chief.compose(both, waited=both[0])
            == chief.compose(both, rules=False, waited=both[0]))


def test_a_line_with_no_share_comes_next():
    lines = [f"\u23f3 NEEDS YOU: s{i} " + "z" * 200 for i in range(20)]
    text, left = chief.compose(lines)
    assert left and len(text) <= chief.BRIEFING_CHARS
    assert "more" not in text.split("\n")[-1]
    seen = []
    pending = lines
    for _ in range(20):
        text, pending = chief.compose(pending)
        seen.append(text)
        if not pending:
            break
    joined = "\n".join(seen)
    assert all(f"NEEDS YOU: s{i} " in joined for i in range(20))


def test_111_removed_cards_still_fit_and_are_counted():
    lines = [f"\u2212 Removed: card number {i} with a longish title"
             for i in range(111)]
    text, left = chief.compose(lines + [_answer(1400)])
    assert len(text) <= chief.BRIEFING_CHARS and left == []
    assert text.split("\n")[-1].endswith(" more")


def test_the_first_needs_you_line_is_always_sent():
    # Two different Leads: equal lines would fold into one.
    text, left = chief.compose([_answer(1400), _answer(1400, "Alpha")],
                               limit=700)
    assert len(text.split("\n")) >= 2 and len(left) == 1


# --- fold --------------------------------------------------------------------


def test_one_cards_review_steps_leave_one_line():
    lines = ["\u22ef Review & merge waiting its turn: A: the card (p)",
             "\U0001f50d Review & merge reviewing: A: the card (p)",
             "\u2714 Review said SHIP, merging: A: the card (p)",
             "\u2934 Merged: A: the card (p)"]
    assert chief.fold_progress(lines) == [lines[-1]]


def test_two_cards_keep_both_and_only_the_newest_idle_line():
    lines = ["\U0001f50d Review & merge reviewing: A: one (p)",
             "\u23f8 Idle Leads: old",
             "\U0001f50d Review & merge reviewing: A: two (p)",
             "\u23f8 Idle Leads: new",
             "\u23f3 NEEDS YOU: x"]
    assert chief.fold_progress(lines) == [lines[0], lines[2], lines[3],
                                          lines[4]]


# --- the head ----------------------------------------------------------------


def test_the_short_head_is_short_and_still_reads_as_a_briefing():
    text = chief.render(["x"], rules=False)
    assert text.startswith("BRIEFING from Dark Army \u2014") and len(text) < 200
    assert chief.ASK_RULE not in text and chief.ASK_RULE in chief.render(["x"])
    short = chief.render(["\u2753 Bravo asks: ?"], rules=False)
    assert "never ask it again" in short and chief.ABOUT_RULE not in short
    assert chat_cards.shape_of("user", text)


# --- words -------------------------------------------------------------------


def test_the_wake_note_and_both_briefs_say_it():
    note = chief.WAKE_NOTE
    assert "Do not wait for it." in note
    assert "schedule" in note and "timer" in note and "watcher" in note
    lead = (ROOT / "docs/mission-control-brief.md").read_text()
    assert "schedule" in lead and "all merged or gone" in lead
    assert len(lead.encode()) < 29000
    bob = (ROOT / "docs/chief-agent-brief.md").read_text()
    assert "ride along" in bob and "\u2026" in bob
    assert "ride" in (ROOT / "docs/chief-agent.md").read_text()


# --- through the Chief Agent's pass ------------------------------------------


def _card(cid, column="backlog", **kw):
    return {"id": cid, "title": f"Card {cid}", "column_name": column,
            "project": "p", "plan_path": "plans/x.md", **kw}


def _wire(d, monkeypatch):
    bob = {"sid": "bob", "ok": True}
    pushed: list = []
    logged: list = []

    async def push(sid, text, meta=None):
        if bob["ok"]:
            pushed.append(text)
        return bob["ok"]

    async def no_typing(sid, text):
        return (False, "refused")

    monkeypatch.setattr(d, "push_channel_event", push)
    monkeypatch.setattr(d, "_reply_to_hosted_terminal", no_typing)
    monkeypatch.setattr(d, "_chief_session_id", lambda: bob["sid"])
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    monkeypatch.setattr(
        d, "_log_event",
        lambda kind, **kw: logged.append(kw["detail"])
        if kind == "chief_briefing_sent" else None)
    d._board_state = {"cards": []}
    d._agents_snapshot_cache = {"waiting": []}
    return bob, pushed, logged


async def _baseline(d, now=1000.0):
    await d._chief_pass(now)
    return d._chief_state()


@pytest.mark.asyncio
async def test_the_head_is_full_once_then_again_after_three_hours(
        daemon, monkeypatch):
    d, _ = daemon
    bob, pushed, _ = _wire(d, monkeypatch)
    await _baseline(d)

    async def brief(now):
        d._chief_note("\u26a0 something")
        await d._chief_pass(now)
        return pushed[-1]

    bob["ok"] = False                       # refused: not counted
    d._chief_note("\u26a0 something")
    await d._chief_pass(1010.0)
    assert pushed == []
    bob["ok"] = True
    await d._chief_pass(1040.0)
    assert chief.ASK_RULE in pushed[-1]
    assert chief.ASK_RULE not in await brief(1100.0)
    assert chief.ASK_RULE in await brief(1040.0 + chief.RULE_REPEAT_SECONDS)
    bob["sid"] = "bob2"                     # a new session is told again
    await d._chief_pass(30000.0)
    assert chief.ASK_RULE in await brief(30010.0)


@pytest.mark.parametrize("line,kind", [
    ("now", "decision"), ("soon", "answer"), ("news", "news"),
    ("ride", "progress")])
@pytest.mark.asyncio
async def test_the_diary_says_why_it_was_sent(daemon, monkeypatch, line, kind):
    d, _ = daemon
    _, pushed, logged = _wire(d, monkeypatch)
    state = await _baseline(d)
    d._chief_gather(state, [LINES[line]], 1010.0)
    await d._chief_pass(1010.0 + chief.RIDE_SECONDS)
    assert len(pushed) == 1
    assert logged[-1]["kind"] == kind and logged[-1]["count"] == 1
    assert daemon_chief._BRIEFING_KINDS == {
        "now": "decision", "soon": "answer", "digest": "landed",
        "news": "news", "ride": "progress"}
    assert logged[-1]["state"] == ("urgent" if line in ("now", "soon")
                                   else "digest")


@pytest.mark.parametrize("line,wait", [
    ("now", 0.0), ("soon", 110.0), ("digest", 590.0),
    ("news", float(chief.NEWS_SECONDS))])
@pytest.mark.asyncio
async def test_the_clock_and_the_pass_agree(daemon, monkeypatch, line, wait):
    d, _ = daemon
    _, pushed, _ = _wire(d, monkeypatch)
    state = await _baseline(d)                  # sent_at is 1000
    d._chief_gather(state, [LINES[line]], 1010.0)
    assert d._chief_wait_seconds(1010.0) == max(chief.TICK_SECONDS, wait)
    if wait:
        await d._chief_pass(1010.0 + wait - 1)
        assert pushed == []
    await d._chief_pass(1010.0 + wait)
    assert len(pushed) == 1


@pytest.mark.asyncio
async def test_a_leftover_and_a_line_noted_while_typing_are_both_kept(
        daemon, monkeypatch):
    d, _ = daemon
    _, pushed, _ = _wire(d, monkeypatch)
    state = await _baseline(d)

    async def push(sid, text, meta=None):
        pushed.append(text)
        if len(pushed) == 1:
            d._chief_note("\u26a0 noted while typing")
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    lines = [f"\u23f3 NEEDS YOU: s{i} " + "z" * 200 for i in range(20)]
    d._chief_gather(state, lines + [LINES["news"]], 1010.0)
    await d._chief_pass(1010.0)
    assert LINES["news"] in state["lines"]      # no room: due soon, not later
    assert (state["line_at"]["news"] + chief.NEWS_SECONDS
            == 1010.0 + chief.SOON_SECONDS)
    assert state["lines"][-1] == "\u26a0 noted while typing"
    assert len(state["lines"]) > 1
    for i in range(1, 8):
        await d._chief_pass(1010.0 + i * 30)
    assert state["lines"] == []
    assert "noted while typing" in "\n".join(pushed)


@pytest.mark.asyncio
async def test_a_line_with_no_stamp_is_due_now(daemon, monkeypatch):
    d, _ = daemon
    _, pushed, _ = _wire(d, monkeypatch)
    state = await _baseline(d)
    state["lines"].append(LINES["ride"])
    await d._chief_pass(1001.0)
    assert len(pushed) == 1


@pytest.mark.asyncio
async def test_a_question_left_over_is_not_marked_told(daemon, monkeypatch):
    d, _ = daemon
    _, pushed, _ = _wire(d, monkeypatch)
    state = await _baseline(d)
    state["carrying"] = {"lead-1": "digest"}
    lines = [f"\u2753 Bravo asks: q{i} " + "z" * 200 for i in range(20)]
    d._chief_gather(state, lines, 1010.0)
    await d._chief_pass(1010.0)
    assert state["carrying"] and state["delivered"] == {}
    for i in range(1, 8):
        await d._chief_pass(1010.0 + i * 30)
    assert state["delivered"] == {"lead-1": "digest"}


@pytest.mark.parametrize("words", [1100, 3000])
def test_a_long_quote_still_finds_the_leads_whole_reply(tmp_path, words):
    """Clipped at `ANSWER_CHARS` or not, the chat's lookup
    (`chat_cards._fill_answer`) finds the message the quote came from."""
    reply = ("It is done. " + "lamp " * 1000)[:words].rstrip()
    lead = _journal(tmp_path, [("agent", "Something older."),
                               ("agent", reply)], "lead")
    line = chief.answer_line("mission", reply, "Charlie")
    assert line.endswith("\u2026") == (len(reply) > chief.ANSWER_CHARS)
    context = chat_cards.Context(
        leads={"Lead Agents (Charlie)": lambda: ("claude", lead)},
        reply=conversation.ConversationReader().reply_containing)
    text = chief.render([line], rules=False)
    assert line in text                     # quoted as composed
    row = chat_cards.shape_of("user", text, context=context)["rows"][0]
    assert row["full"] == reply


@pytest.mark.asyncio
async def test_a_held_hand_off_line_goes_at_once(daemon, monkeypatch):
    d, _ = daemon
    _, pushed, logged = _wire(d, monkeypatch)
    state = await _baseline(d)                  # sent_at is 1000
    line = chief.held_line("mission", "Charlie", "turn", 6, 6, 1, "do x")
    assert chief.wake_class(line) == "now"
    d._chief_gather(state, [line], 1001.0)
    await d._chief_pass(1001.0)
    assert len(pushed) == 1 and line in pushed[0]
    assert logged[-1]["kind"] == "decision"


@pytest.mark.parametrize("rules", [True, False])
def test_a_long_answer_never_loses_a_landed_card(rules):
    done = "\u2713 Done: the lamp card with a fairly long title (p)"
    merged = "\u2934 Merged: B: another card with a fairly long title (p)"
    old = [f"\u25b8 Started: card {i} " + "w" * 80 + " (p)" for i in range(9)]
    pending = old + [_answer(1500), done, merged]
    seen = []
    for _ in range(4):
        text, pending = chief.compose(pending, rules=rules)
        assert len(text) <= chief.BRIEFING_CHARS
        seen.extend(text.split("\n"))
        if not pending:
            break
    assert pending == []
    assert seen.count(done) == 1 and seen.count(merged) == 1


def test_a_landed_line_goes_before_older_progress():
    done = "\u2713 Done: the lamp card (p)"
    old = [f"\u25b8 Started: card {i} " + "w" * 200 for i in range(20)]
    text, left = chief.compose(old + [done])
    assert done in text.split("\n") and left == []


def test_only_what_asks_nothing_waits_for_company():
    news = [
        "\u2934 Merged: a card (p)", "\u2713 Done: a card (p)",
        chief.RULES_LINE,
        chief.queue_remind_line([{"who": "Bravo", "question": "Which?"}]),
        chief.withdrawn_line("Bravo", "Which one?", "answered in chat"),
        chief_rebuild.restarted_line(0.0, ["Quiet icons"], 1),
        chief.Waiting(_answer(10))]
    digest = [
        chief.READY_HEAD + "a card (p)",
        "\u2713 Done: a card (p) \u2014 not merged and "
        + chief.UNFOLLOWED_WORDS, chief.FIX_FAILED_HEAD + "a repair",
        LINES["digest"], chief.LET_GO_MARK + " a card was let go"]
    now = [chief_rebuild.offer_line(["Quiet icons"], 1),
           chief.not_withdrawn_line("Bravo", "it gave no reason"),
           "\u26d4 Merge stopped on a conflict: a card (p)"]
    ride = [chief.queue_answer_line("Bravo", "Which one?", "The first"),
            "\u2212 Removed: a card (p)",
            "\u2212 Removed: who took back its question (p)"]
    assert [chief.wake_class(x) for x in news] == ["news"] * len(news)
    assert [chief.wake_class(x) for x in digest] == ["digest"] * len(digest)
    assert [chief.wake_class(x) for x in now] == ["now"] * len(now)
    assert [chief.wake_class(x) for x in ride] == ["ride"] * len(ride)
    assert chief.due_at({"news": 1000.0}, 999.0) == 1600.0


@pytest.mark.parametrize("event", ["cleared", "closed", "restarted"])
@pytest.mark.asyncio
async def test_a_held_answer_outlives_his_cleared_or_closed_tab(
        daemon, monkeypatch, event):
    d, _ = daemon
    bob, pushed, logged = _wire(d, monkeypatch)
    state = await _baseline(d)                  # sent_at is 1000
    first, second = _answer(1400, "Alpha"), _answer(1400, "Bravo")
    waiting = chief.Waiting(_answer(600, "Charlie"))
    d._chief_gather(state, [first, second, waiting, LINES["ride"]], 1010.0)
    await d._chief_pass(1010.0)
    assert pushed == []                         # held for the group
    await d._chief_pass(1120.0)
    assert first in pushed[0] and second not in pushed[0]
    assert logged[-1]["kept"] == 1
    await d._chief_saves_done()
    assert chief.load_lines(paths.CHIEF_LINES_PATH)["notes"] == [
        second, waiting]
    once = [] if event == "restarted" else [
        chief.queue_remind_line([{"who": "Bravo", "question": "Which?"}]),
        chief_rebuild.restarted_line(0.0, ["Quiet icons"], 1),
        chief.withdrawn_line("Bravo", "Which one?", "answered in chat")]
    d._chief_gather(state, once, 1121.0)
    if event == "restarted":
        d.__dict__.pop("_chief")
        d._chief_load_lines()
    else:
        if event == "closed":
            bob["sid"] = ""
            await d._chief_pass(1130.0)
            await d._chief_pass(1135.0)
        bob["sid"] = "bob2"
    await d._chief_pass(1140.0)
    await d._chief_pass(1140.0 + chief.SOON_SECONDS)
    assert len(pushed) == 2
    assert pushed[1].split("\n").count(second) == 1 and first not in pushed[1]
    # No room beside the long answer: it follows, soon.
    await d._chief_pass(1140.0 + 2 * chief.SOON_SECONDS)
    sent = "\n".join(pushed).split("\n")
    assert sent.count(str(waiting)) == 1
    assert [sent.count(line) for line in once] == [1] * len(once)
    await d._chief_saves_done()
    assert chief.load_lines(paths.CHIEF_LINES_PATH)["notes"] == []


@pytest.mark.asyncio
async def test_a_changed_number_alone_wakes_nobody(daemon, monkeypatch):
    """The number rides a briefing's head; a new queued item adds no line."""
    d, _store = daemon
    pushed: list = []

    async def push(sid, text, meta=None):
        pushed.append(text)
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    d._board_state = {"cards": []}
    d._agents_snapshot_cache = {"waiting": []}
    await d._chief_pass(1000.0)
    d._chief_state()["open_asks"] = [{"id": "a", "question": "Merge?",
                                      "lane": "blocking", "at": 5000.0,
                                      "source": "chief", "session_id": "bob"}]
    await d._chief_pass(5001.0)
    assert pushed == []
