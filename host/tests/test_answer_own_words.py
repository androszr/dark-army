"""Answering the Chief Agent's question in the person's own words (21 Dec 2026).

A line that matches none of his options is typed into the one-question
pick-one dialog's free-text row. The row is reached by Down steps confirmed on
the hosted screen, the words are typed only once the screen shows it focused
and empty, and the Enter follows only once the screen shows them. No digit,
no Escape. The seams: a scripted screen that reacts to the keystrokes it is
sent, and a terminal that records them.
"""

from tests.typing_seam import foreign_terminal
import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import steering
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"
WORDS = "do the second one but skip the tests"


class FakeScreen:
    """The dialog's screen, moved by the keys the burst sends."""

    def __init__(self, options=3, focus=0, lag=False, hide_typing=False,
                 no_row=False, prefilled=""):
        self.options = options
        self.focus = focus
        self.lag = lag
        self.hide_typing = hide_typing
        self.no_row = no_row
        self.typed = prefilled

    def key(self, text):
        if text == "\x1b[B":
            if not self.lag:
                self.focus = min(self.focus + 1, self.options)
        elif self.focus == self.options and text != "\r":
            if not self.hide_typing:
                self.typed += text

    def text(self):
        rows = ["Which should I do next?", ""]
        for i in range(self.options):
            pointer = "❯" if self.focus == i else " "
            rows.append(f"{pointer} {i + 1}. Option {i + 1}")
        if not self.no_row:
            pointer = "❯" if self.focus == self.options else " "
            rows.append(f"{pointer} {self.options + 1}. "
                        + (self.typed or "Type something else"))
        return rows


def _held(options=("A", "B", "C"), **flags):
    q = {"text": "Which?", "options": list(options), "header": "",
         "id": "tu_1", "multi_select": False}
    q.update(flags)
    return dict(q, questions=[dict(q, index=0)])


class Rec:
    def __init__(self):
        self.events = []

    def track(self, event, props=None, **_):
        self.events.append((event, dict(props or {})))
        return True


def _daemon(monkeypatch, screen, reading=None, timeline=None, provider="claude"):
    timeline = [] if timeline is None else timeline
    d = BobDaemon()
    d._questions["s1"] = reading if reading is not None else _held()
    d._session_states["s1"] = {"state": "waiting", "last_event": 0.0,
                               "pid": 4242}
    monkeypatch.setattr(d, "_ensure_session_pid", lambda sid, st: 4242)
    monkeypatch.setattr(d, "_session_provider", lambda sid: provider)
    monkeypatch.setattr(d, "_pty_handle_for", lambda *a, **k: "h1")
    monkeypatch.setattr(d, "_pty", SimpleNamespace(
        screen=lambda handle: screen), raising=False)
    rec = Rec()
    monkeypatch.setattr(d, "analytics", lambda: rec)
    d._rec = rec

    async def _send(pid, tty, text, newline=True):
        timeline.append(("send", text))
        if screen is not None:
            screen.key(text)
            if text == "\r":
                screen.submitted = True
        return {"matched": True, "sent": True, "terminalName": "zsh"}

    monkeypatch.setattr(foreign_terminal(monkeypatch), "send_text", _send)
    real_sleep = asyncio.sleep

    async def _sleep(seconds):
        timeline.append(("gap", seconds))
        await real_sleep(0)

    monkeypatch.setattr("asyncio.sleep", _sleep)
    d._timeline = timeline
    return d


def _sends(d):
    return [t for kind, t in d._timeline if kind == "send"]


def _events(d):
    return [p for e, p in d._rec.events if e == "question_answered_own_words"]


def test_the_constants_are_the_read_ones():
    assert daemon_mod.OWN_WORDS_STEP_KEY == "\x1b[B"
    assert daemon_mod.OWN_WORDS_SUBMIT_KEYS == ("\r",)
    assert daemon_mod.OWN_WORDS_MAX_CHARS == 500


def test_steering_has_no_new_typing_site():
    # Eighteen, plus `_input_line_ready`, which clears Dark Army's own unsent
    # words (`docs/pty-broker-contract.md`, *A draft keeps apart*), and the
    # typed-line watch's three: one more Enter, clearing a line never taken,
    # and the Ctrl-U loop both share; and quiet time's carry-on line.
    assert len(steering.TYPING_SITES) == 24
    assert "_type_answer_burst" in steering.TYPING_SITES


def test_reaches_the_row_with_down_steps_then_types_then_one_enter(monkeypatch):
    screen = FakeScreen(options=3, focus=0)
    d = _daemon(monkeypatch, screen)
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert ok, detail
    sends = _sends(d)
    assert sends[:3] == ["\x1b[B"] * 3
    assert "".join(sends[3:-1]) == WORDS
    assert sends[-1] == "\r" and sends.count("\r") == 1
    assert not any(s.isdigit() or (s.startswith("\x1b") and s != "\x1b[B")
                   for s in sends)
    assert "s1" not in d._answering


def test_already_on_the_row_sends_no_down(monkeypatch):
    screen = FakeScreen(options=3, focus=3)
    d = _daemon(monkeypatch, screen)
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert ok, detail
    assert "\x1b[B" not in _sends(d)
    assert "".join(_sends(d)[:-1]) == WORDS
    assert _sends(d)[-1] == "\r"


def test_a_row_never_reached_types_nothing(monkeypatch):
    screen = FakeScreen(options=3, focus=0, lag=True)
    d = _daemon(monkeypatch, screen)
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_ROW_NOT_SHOWN_REFUSAL)
    assert set(_sends(d)) == {"\x1b[B"}
    assert len(_sends(d)) == 3 + 2
    assert _events(d)[0]["outcome"] == "row_not_shown"
    assert "s1" not in d._answering


def test_no_free_text_row_is_refused_before_any_keystroke(monkeypatch):
    d = _daemon(monkeypatch, FakeScreen(no_row=True))
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_ROW_NOT_SHOWN_REFUSAL)
    assert _sends(d) == []


def test_no_hosted_screen_is_refused_before_any_keystroke(monkeypatch):
    d = _daemon(monkeypatch, None)
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_ROW_NOT_SHOWN_REFUSAL)
    assert _sends(d) == []


def test_a_row_holding_the_persons_own_text_is_refused(monkeypatch):
    d = _daemon(monkeypatch, FakeScreen(focus=3, prefilled="half a thou"))
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_ROW_NOT_SHOWN_REFUSAL)
    assert _sends(d) == []


def test_words_not_visible_after_typing_get_no_enter(monkeypatch):
    d = _daemon(monkeypatch, FakeScreen(focus=3, hide_typing=True))
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_NOT_SENT_REFUSAL)
    assert "\r" not in _sends(d)
    assert _events(d)[0]["outcome"] == "not_sent"
    assert "s1" not in d._answering


@pytest.mark.parametrize("flags", [{"multi_select": True},
                                   {"has_preview": True}])
def test_multi_select_and_preview_are_a_shape_refusal(monkeypatch, flags):
    d = _daemon(monkeypatch, FakeScreen(), reading=_held(**flags))
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_SHAPE_REFUSAL)
    assert _sends(d) == []


def test_no_options_is_a_shape_refusal(monkeypatch):
    d = _daemon(monkeypatch, FakeScreen(), reading=_held(options=()))
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_SHAPE_REFUSAL)


def test_two_questions_keep_the_count_refusal(monkeypatch):
    held = _held()
    held["questions"].append(dict(held["questions"][0], index=1))
    d = _daemon(monkeypatch, FakeScreen(), reading=held)
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert not ok and "2 questions" in detail
    assert _sends(d) == []


@pytest.mark.parametrize("text", ["a\nb", "a\tb", "a\x1bb", "a\x7fb", "a\rb"])
def test_a_control_character_is_refused_not_stripped(monkeypatch, text):
    d = _daemon(monkeypatch, FakeScreen())
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=text))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_ONE_LINE_REFUSAL)
    assert _sends(d) == []


def test_too_long_and_blank_are_refused_before_any_keystroke(monkeypatch):
    d = _daemon(monkeypatch, FakeScreen())
    ok, detail = asyncio.run(
        d.answer_question("s1", "tu_1", -1, other_text="x" * 501))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_TOO_LONG_REFUSAL)
    ok, detail = asyncio.run(
        d.answer_question("s1", "tu_1", -1, other_text="   "))
    # A blank is not an own-words answer: it falls to the index check.
    assert not ok and _sends(d) == []


def test_stale_question_prompt_and_provider_are_refused(monkeypatch):
    d = _daemon(monkeypatch, FakeScreen())
    ok, detail = asyncio.run(d.answer_question("s1", "tu_OLD", -1, other_text=WORDS))
    assert (ok, detail) == (False, "That question has already been answered.")
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {"s1": {}})
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert not ok and "permission prompt" in detail
    d2 = _daemon(monkeypatch, FakeScreen(), provider="grok")
    ok, detail = asyncio.run(d2.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert (ok, detail) == (False, daemon_mod.OWN_WORDS_PROVIDER_REFUSAL)
    assert _sends(d) == [] and _sends(d2) == []


def test_answering_is_held_during_the_burst(monkeypatch):
    screen = FakeScreen(focus=3)
    d = _daemon(monkeypatch, screen)
    seen = []
    orig = screen.key

    def key(text):
        seen.append("s1" in d._answering)
        orig(text)

    screen.key = key
    asyncio.run(d.answer_question("s1", "tu_1", -1, other_text="hi"))
    assert seen and all(seen)
    assert "s1" not in d._answering


def test_the_steering_payload_carries_other_text_only_when_given(monkeypatch):
    d = BobDaemon()
    seen = []

    async def steer(kind, sid, payload):
        seen.append(payload)
        return True, ""

    monkeypatch.setattr(d, "_steer", steer)
    asyncio.run(d.answer_question("s1", "tu_1", 1))
    asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert seen[0] == {"question_id": "tu_1", "option_index": 1}
    assert seen[1]["other_text"] == WORDS


def test_the_words_reach_no_intent_capture_or_event(monkeypatch):
    screen = FakeScreen(focus=3)
    d = _daemon(monkeypatch, screen)
    intents, captured = [], []

    async def begin(kind, sid):
        return "j1"

    async def intent(jid, kind, sid, verb, payload):
        intents.append(json.dumps(payload))
        return "i1"

    async def result(i, outcome, detail, extra=None):
        intents.append(json.dumps([outcome, detail, extra]))

    monkeypatch.setattr(d, "_journal_begin", begin)
    monkeypatch.setattr(d, "_journal_intent", intent)
    monkeypatch.setattr(d, "_journal_result", result)
    d._decisions = SimpleNamespace(
        session_items={}, submit=lambda *a, **k: captured.append(repr((a, k))))
    ok, detail = asyncio.run(d.answer_question("s1", "tu_1", -1, other_text=WORDS))
    assert ok, detail
    blob = " ".join(intents + captured + [repr(d._rec.events)])
    assert "second one" not in blob
    assert '"own_words": true' in intents[0]
    assert any("own words" in c for c in captured)


def test_one_event_per_run_with_the_door_and_a_bucket(monkeypatch):
    d = _daemon(monkeypatch, FakeScreen(focus=3))
    async def press():
        with steering.calling(steering.Caller("phone", "x")):
            return await d.answer_question("s1", "tu_1", -1, other_text=WORDS)

    ok, _ = asyncio.run(press())
    assert ok
    assert _events(d) == [{"door": "phone", "outcome": "typed",
                           "chars_bucket": "lt_50"}]
    d2 = _daemon(monkeypatch, FakeScreen(), reading=_held(multi_select=True))
    asyncio.run(d2.answer_question("s1", "tu_1", -1, other_text="x" * 300))
    assert _events(d2) == [{"door": "mac", "outcome": "refused",
                            "chars_bucket": "gte_200"}]


def test_a_pick_still_types_its_digit_and_tracks_nothing(monkeypatch):
    d = _daemon(monkeypatch, FakeScreen())
    ok, _ = asyncio.run(d.answer_question("s1", "tu_1", 1))
    assert ok
    assert _sends(d) == ["2"]
    assert _events(d) == []


# --- the doors ---------------------------------------------------------------


def test_the_door_parses_other_text():
    parse = ApiServer._answer_choice
    assert parse({"other_text": " hi there "}) == (-1, "hi there")
    assert parse({"option_index": "2"}) == (2, "")
    assert parse({"option_index": "2", "other_text": "  "}) == (2, "")
    assert parse({"option_index": "2", "other_text": "hi"}) is None
    assert parse({"other_text": 5}) is None
    assert parse({"other_text": ["a"]}) is None
    assert parse({"option_index": "-1"}) is None
    assert parse({}) is None


# --- the clients' typed route ------------------------------------------------


def _func_body(source, name):
    start = source.index(name)
    return source[start:start + 6000]


def test_typed_route_both_chats_send_through_the_own_words_write():
    pane = (PANEL / "MissionChatPane.swift").read_text()
    assert "answerQuestionInOwnWords" in _func_body(pane, "func send(")
    view = (PHONE / "CommView.swift").read_text()
    assert "AnswerBox.answerInOwnWords" in _func_body(view, "func send(")


def test_the_own_words_write_posts_only_from_the_answer_box():
    hits = [p.name for p in PHONE.glob("*.swift")
            if "\"other_text\": text" in p.read_text()]
    assert hits == ["AnswerBox.swift"]
    assert "other_text" in (PANEL / "DaemonClient.swift").read_text()
