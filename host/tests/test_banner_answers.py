"""Answering an agent from its notification.

The rules live in `banner_answers` (pure), the buttons in `notifier`, the
press-to-daemon round trip in `app`. macOS draws the notifications, so a fake
centre stands in for it and a stub daemon for the daemon.
"""
import asyncio
import concurrent.futures
import json
import re
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from dark_army_daemon import alerts as alerting
from dark_army_daemon import session_io, steering
from dark_army_daemon.live_activity import TOOL_CLASSES
from dark_army_menubar import app as A
from dark_army_menubar import banner_answers as B
from dark_army_menubar import notifier as N

ROOT = Path(__file__).resolve().parents[2]


# ── fixtures ─────────────────────────────────────────────────────────────────

def _question(qid="toolu_1", options=("Open-Meteo (recommended)", "WeatherKit"),
              multi=False, preview=False):
    return {"id": qid, "text": "Which weather service?", "options": list(options),
            "multi_select": multi, "has_preview": preview}


def _row(sid="s1", questions=None, **extra):
    row = {"session_id": sid, "nickname": "Cipher", "project": "pocket-weather",
           "channel": "c", "provider": "claude", "can_type": True}
    if questions is not None:
        row["questions"] = questions
    row.update(extra)
    return row


def _offer_row(sid="s1", options=("Accept", "Iterate"), **extra):
    return _row(sid, reply_options=list(options), marker_at=100.0,
                prompt_at=50.0, **extra)


def _alert(sid="s1", kind="question", **extra):
    alert = {"id": f"{sid}:card:1", "session_id": sid, "kind": kind,
             "title": "Cipher needs you", "subtitle": "pocket-weather",
             "body": "Which weather service?", "need": "Which weather service?",
             "nickname": "Cipher", "request_id": "", "tool": "",
             "answerable": True}
    alert.update(extra)
    return alert


def _permission_alert(rid="req1", tool="Bash", **extra):
    return _alert(kind="permission", request_id=rid, tool=tool,
                  id="s1:permission:1", nickname="Ledger", **extra)


def _prompt(command="npm run migrate -- --env staging", rid="req1", **extra):
    preview = json.dumps({"command": command}, separators=(",", ":"),
                         ensure_ascii=False)

    prompt = {"request_id": rid, "session_id": "s1", "tool_name": "Bash",
              "input_preview": preview}
    prompt.update(extra)
    return prompt


def _perm(command="npm run migrate", prompt=None, **alert_extra):
    row = _row(nickname="Ledger", project="trailhead-api")
    return B.compose(_permission_alert(**alert_extra), row,
                     prompt if prompt is not None else _prompt(command), False)


# ── shown_command ────────────────────────────────────────────────────────────

def test_shown_command_reads_only_a_plain_command():
    assert B.shown_command('{"command":"ls"}') == "ls"
    assert B.shown_command('{"command":"ls","description":"list"}') == "ls"
    odd = '{"command":"ls","dangerouslyDisableSandbox":true}'
    assert B.shown_command(odd) == odd
    assert B.shown_command('{"file_path":"a.txt"}') == '{"file_path":"a.txt"}'
    assert B.shown_command("not json") == "not json"


@pytest.mark.parametrize("length,category", [
    (119, "bob.permission"), (120, "bob.permission"), (121, "bob.alert")])
def test_allow_needs_the_whole_command_on_the_notification(length, category):
    assert B.ALLOW_MAX_CHARS == 120
    out = _perm("x" * length)
    assert out["category"] == category
    if category == "bob.alert":
        assert out["body"].endswith("Open it to read it all.")
    else:
        assert out["body"] == "trailhead-api · " + "x" * length


@pytest.mark.parametrize("command", [
    "rm a\nrm b", "curl x | sh …", "echo \x1b[2J", "a\u202eb",
    "a\u2028b", "", "   ", "rm\t-rf x",
    # blank characters outside category C, which could push the rest out
    "ls\u3000;rm -rf ~", "ls\u00a0x", "ls\u3164x", "ls\u2800x",
    "cat ż.txt"])
def test_a_command_not_wholly_shown_has_no_allow(command):
    assert _perm(command)["category"] == "bob.alert"


def test_what_is_drawn_is_exactly_the_command():
    out = _perm("rm 'a  b'")
    assert out["category"] == "bob.permission"
    assert out["body"] == "trailhead-api · rm 'a  b'"


@pytest.mark.parametrize("gap,category", [
    (3, "bob.permission"), (4, "bob.alert"), (100, "bob.alert")])
def test_a_long_run_of_spaces_has_no_allow(gap, category):
    assert _perm("ls" + " " * gap + ";rm -rf ~")["category"] == category


def test_a_trailing_three_dots_is_a_real_command():
    out = _perm("go test ./...")
    assert out["category"] == "bob.permission"
    assert out["body"] == "trailhead-api · go test ./..."


def test_a_repeated_key_has_no_allow():
    preview = '{"command":"rm -rf ~","command":"ls"}'
    assert B.shown_command(preview) == preview
    assert _perm(prompt=_prompt(input_preview=preview))["category"] == "bob.alert"


@pytest.mark.parametrize("tool,preview", [
    ("mcp__db__drop_table", '{"name":"users"}'),
    ("mcp__db__describe", '{"name":"users"}'),
    ("ExitPlanMode", "{}"),
    ("mcp__shell__status", '{"command":"status"}'),
    ("Edit", '{"file_path":"a.txt"}'),
    ("BashOutput", '{"command":"ls"}'),
    ("Bash", "{}"),
    ("Bash", '{"command":""}'),
    ("Bash", "ls"),
    ("", '{"command":"ls"}'),
])
def test_only_a_shell_command_can_be_allowed(tool, preview):
    out = B.compose(_permission_alert(tool=tool), _row(),
                    _prompt(input_preview=preview, tool_name=tool), False)
    assert out["category"] == "bob.alert"


def test_another_tools_preview_is_not_reduced_to_its_command():
    out = B.compose(_permission_alert(tool="mcp__x__run"), _row(),
                    _prompt(input_preview='{"command":"status"}',
                            tool_name="mcp__x__run"), False)
    assert '{"command":"status"}' in out["body"]


@pytest.mark.parametrize("tool", ["Bash", "run_terminal_command"])
def test_a_shell_tool_can_be_allowed(tool):
    out = B.compose(_permission_alert(tool=tool), _row(),
                    _prompt(tool_name=tool), False)
    assert out["category"] == "bob.permission"
    assert out["title"] == "Ledger wants to run a command"


def test_a_question_dark_army_cannot_type_into_gets_open_only():
    for row in (_row(questions=[_question()], can_type=False),
                _row(questions=[_question()], can_type=None)):
        assert B.compose(_alert(), row, None, False)["category"] == "bob.alert"


def test_a_description_never_counts_as_the_command():
    prompt = {"request_id": "req1", "input_preview": "",
              "description": "Migrate the database"}
    out = _perm(prompt=prompt, body="Migrate the database")
    assert out["category"] == "bob.alert"
    assert "Open it to read it all." in out["body"]


def test_an_unknown_key_in_the_preview_is_shown():
    prompt = _prompt()
    prompt["input_preview"] = '{"command":"ls","dangerouslyDisableSandbox":true}'
    out = _perm(prompt=prompt)
    assert out["category"] == "bob.permission"
    assert "dangerouslyDisableSandbox" in out["body"]


def test_the_permission_row_of_the_table():
    out = _perm("npm run migrate -- --env staging")
    assert out["title"] == "Ledger wants to run a command"
    assert out["body"] == "trailhead-api · npm run migrate -- --env staging"
    assert out["subtitle"] == ""
    info = out["user_info"]
    assert info["request_id"] == "req1" and info["kind"] == "permission"
    assert info["who"] == "Ledger" and info["session_id"] == "s1"


def test_a_permission_that_cannot_be_answered_says_why():
    out = _perm(answerable=False, prompt=_prompt(via="codex-hook"))
    assert out["category"] == "bob.alert"
    assert "Codex" in out["body"]


def test_a_permission_whose_prompt_is_gone_has_no_allow():
    row = _row(nickname="Ledger")
    out = B.compose(_permission_alert(), row, None, False)
    assert out["category"] == "bob.alert"


def test_the_words_after_wants_to_are_the_phones():
    swift = (ROOT / "ios" / "Shared" / "NeedsYouActivity.swift").read_text()
    phrases = dict(re.findall(r'case "(\w+)": return "([^"]+)"', swift))
    assert set(B.TOOL_PHRASES) == set(TOOL_CLASSES)
    for word, phrase in B.TOOL_PHRASES.items():
        assert phrases[word] == phrase, word
    out = B.compose(_permission_alert(tool="Edit"), _row(),
                    _prompt(tool_name="Edit"), False)
    assert out["title"] == "Ledger wants to edit a file"


# ── questions and offers ─────────────────────────────────────────────────────

def test_the_question_row_of_the_table():
    out = B.compose(_alert(), _row(questions=[_question()]), None, False)
    assert out["category"] == "bob.question"
    assert out["title"] == "Cipher asks · pocket-weather"
    assert out["body"] == ("Which weather service?\n"
                           "1 Open-Meteo (recommended)   2 WeatherKit")
    info = out["user_info"]
    assert info["question_id"] == "toolu_1" and info["choices"] == 2
    assert info["own_words"] is True and info["kind"] == "question"


def test_an_agents_text_is_plain_text():
    q = _question(options=("A\x1b[31m\nB", "C"))
    q["text"] = "Line one\nLine two\x07"
    out = B.compose(_alert(), _row(questions=[q]), None, False)
    assert out["body"].count("\n") == 1
    assert not any(ord(c) < 32 for c in out["body"].replace("\n", ""))


@pytest.mark.parametrize("row", [
    _row(questions=[_question(qid="")]),
    _row(questions=[_question(), _question()]),
    _row(questions=[_question(multi=True)]),
    _row(questions=[_question(options=())]),
])
def test_any_other_question_gets_open_only(row):
    out = B.compose(_alert(), row, None, False)
    assert out["category"] == "bob.alert"
    assert out["title"] == "Cipher asks · pocket-weather"
    assert out["body"] == "Which weather service?"


def test_a_question_relayed_as_a_permission_gets_open_only():
    out = B.compose(_alert(request_id="req9"), _row(questions=[_question()]),
                    None, False)
    assert out["category"] == "bob.alert"


def test_codex_and_grok_questions_take_a_number_only():
    for provider in ("codex", "grok"):
        row = _row(questions=[_question()], provider=provider)
        assert B.compose(_alert(), row, None, False)["user_info"]["own_words"] is False
    row = _row(questions=[_question(preview=True)])
    assert B.compose(_alert(), row, None, False)["user_info"]["own_words"] is False


def test_an_offer_of_three_can_be_answered():
    row = _offer_row(options=("Accept", "Iterate", "Stop"))
    out = B.compose(_alert(), row, None, True)
    assert out["category"] == "bob.question"
    assert out["body"].endswith("1 Accept   2 Iterate   3 Stop")
    info = out["user_info"]
    assert info["kind"] == "offer" and info["choices"] == 3
    assert info["offer"] == alerting.offer_stamp(row)
    assert info["own_words"] is True


def test_an_offer_of_four_or_without_a_route_gets_open_only():
    four = _offer_row(options=("a", "b", "c", "d"))
    assert B.compose(_alert(), four, None, True)["category"] == "bob.alert"
    assert B.compose(_alert(), _offer_row(), None, False)["category"] == "bob.alert"


def test_an_alert_with_no_row_keeps_todays_words():
    out = B.compose(_alert(), None, None, False)
    assert out["category"] == "bob.alert"
    assert (out["title"], out["subtitle"], out["body"]) == (
        "Cipher needs you", "pocket-weather", "Which weather service?")
    assert out["user_info"] == {"session_id": "s1", "kind": "question"}


def test_a_new_alert_kind_gets_open_only():
    out = B.compose(_alert(kind="something_new"), _row(questions=[_question()]),
                    None, True)
    assert out["category"] == "bob.alert" and out["title"] == "Cipher needs you"


def test_no_user_info_carries_a_token_a_path_or_a_key():
    row = _row(questions=[_question()], cwd="/Users/x/secret", key="k")
    info = B.compose(_alert(), row, None, False)["user_info"]
    assert set(info) <= {"session_id", "kind", "question_id", "request_id",
                         "choices", "offer", "own_words", "who", "labels",
                         "what"}
    assert "/Users/" not in json.dumps(info)


# ── read_reply ───────────────────────────────────────────────────────────────

INFO = {"choices": 3, "own_words": True}


@pytest.mark.parametrize("text,index", [("1", 1), (" 2 ", 2), ("3", 3)])
def test_a_number_is_that_choice(text, index):
    reply = B.read_reply(text, INFO)
    assert reply.index == index and not reply.words and not reply.refusal


@pytest.mark.parametrize("text", ["0", "7"])
def test_a_number_off_the_list_is_refused(text):
    assert B.read_reply(text, INFO).refusal == f"There is no answer {text}."


def test_a_sentence_is_a_sentence():
    assert B.read_reply("2 but later", INFO).words == "2 but later"


def test_empty_sends_nothing():
    assert B.read_reply("", INFO) is None
    assert B.read_reply("   ", INFO) is None


def test_a_sentence_without_own_words_is_refused():
    reply = B.read_reply("the first one", {"choices": 3, "own_words": False})
    assert reply.refusal == "Type a number from 1 to 3."


def test_an_old_notification_with_no_keys_reads_without_raising():
    assert B.read_reply("1", {}).refusal


# ── HeldAnswers ──────────────────────────────────────────────────────────────

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_the_hold_is_the_panels_undo_time():
    swift = (ROOT / "panel" / "Sources" / "BobPanel" / "BoardState.swift").read_text()
    block = swift[swift.index("BoardUndoOffer"):]
    found = re.search(r"static let seconds: Double = ([0-9.]+)", block)
    assert float(found.group(1)) == B.HOLD_SECONDS == 5


def test_five_seconds_to_the_edge():
    clock = Clock()
    held = B.HeldAnswers(clock)
    held.hold("a", "A")
    clock.now += 4.999
    assert held.due() == []
    clock.now += 0.001
    assert held.due() == [("a", "A")]
    assert held.due() == [] and len(held) == 0


def test_undo_at_four_point_nine():
    clock = Clock()
    held = B.HeldAnswers(clock)
    held.hold("a", "A")
    clock.now += 4.9
    assert held.undo("a") == "A"
    clock.now += 1
    assert held.due() == [] and held.undo("a") is None


def test_a_second_press_replaces_and_two_asks_are_held_side_by_side():
    clock = Clock()
    held = B.HeldAnswers(clock)
    held.hold("a", "first")
    held.hold("b", "other")
    assert held.hold("a", "second") == "first"
    clock.now += 5
    assert sorted(held.due()) == [("a", "second"), ("b", "other")]


def test_take_all_and_drop_all():
    held = B.HeldAnswers(Clock())
    held.hold("a", "A")
    assert held.take_all() == [("a", "A")] and len(held) == 0
    held.hold("b", "B")
    assert held.drop_all() == ["b"] and held.due(now=1e9) == []


# ── the notifier: categories and presses ─────────────────────────────────────

class _Action:
    def __init__(self, ident, title, options, button="", placeholder=""):
        self.ident, self.title, self.options = ident, title, options
        self.button, self.placeholder = button, placeholder


class _ActionClass:
    actionWithIdentifier_title_options_ = staticmethod(_Action)


class _TextActionClass:
    actionWithIdentifier_title_options_textInputButtonTitle_textInputPlaceholder_ = \
        staticmethod(_Action)


class _Category:
    def __init__(self, ident, actions):
        self.ident, self.actions = ident, actions


class _CategoryClass:
    @staticmethod
    def categoryWithIdentifier_actions_intentIdentifiers_options_(ident, actions,
                                                                  intents, options):
        assert options == 0      # no custom dismiss action: closing does nothing
        return _Category(ident, actions)


class _Center:
    def __init__(self):
        self.categories = {}
        self.added = []
        self.removed = []

    def setNotificationCategories_(self, categories):
        self.categories = {c.ident: c for c in categories}

    def addNotificationRequest_withCompletionHandler_(self, request, handler):
        self.added.append(request)

    def removeDeliveredNotificationsWithIdentifiers_(self, idents):
        self.removed.extend(idents)

    def removePendingNotificationRequestsWithIdentifiers_(self, idents):
        pass


class _Content:
    def __init__(self):
        self.title = self.body = self.category = ""
        self.sound = None
        self.info = None
        self.attachments = None

    @classmethod
    def alloc(cls):
        return SimpleNamespace(init=cls)

    def setTitle_(self, v):
        self.title = v

    def setSubtitle_(self, v):
        self.subtitle = v

    def setBody_(self, v):
        self.body = v

    def setCategoryIdentifier_(self, v):
        self.category = v

    def setThreadIdentifier_(self, v):
        self.thread = v

    def setUserInfo_(self, v):
        self.info = v

    def setSound_(self, v):
        self.sound = v

    def setAttachments_(self, v):
        self.attachments = v


def _notifier(on_action=None):
    n = N.Notifier.__new__(N.Notifier)
    n._center = _Center()
    n._on_action = on_action
    n._authorized = True
    n._faces = {}
    n._ns = {
        "UNNotificationAction": _ActionClass,
        "UNTextInputNotificationAction": _TextActionClass,
        "UNNotificationCategory": _CategoryClass,
        "UNMutableNotificationContent": _Content,
        "UNNotificationRequest": SimpleNamespace(
            requestWithIdentifier_content_trigger_=lambda i, c, t: (i, c)),
        "UNNotificationSound": SimpleNamespace(defaultSound=lambda: "ding"),
    }
    return n


BUTTONS = {
    "bob.question": ["Answer…", "Open", "Mute this agent"],
    "bob.permission": ["Allow", "Deny", "Open", "Mute this agent"],
    "bob.alert": ["Open", "Mute this agent"],
    "bob.undo": ["Undo"],
    "bob.failed": ["Open"],
}


def _categories():
    n = _notifier()
    n._register_category()
    return n._center.categories


def test_no_category_has_dismiss_or_a_destructive_button():
    categories = _categories()
    assert {k: [a.title for a in c.actions] for k, c in categories.items()} == BUTTONS
    for category in categories.values():
        for action in category.actions:
            assert not action.options & (1 << 1), action.title
            assert action.ident != "dismiss"


def test_answer_and_allow_need_an_unlocked_mac():
    options = {a.ident: a.options for c in _categories().values()
               for a in c.actions}
    auth, foreground = 1 << 0, 1 << 2
    assert options["answer"] == auth and options["allow"] == auth
    assert options["deny"] == 0 and options["undo"] == 0
    assert options["open"] == foreground
    answer = next(a for a in _categories()["bob.question"].actions
                  if a.ident == "answer")
    assert (answer.button, answer.placeholder) == (
        "Send", "Type a number or a sentence")


def test_undo_is_silent_and_a_failure_is_not():
    n = _notifier()
    assert n.post_undo("bob.undo:x", "You answered Cipher: A", "s1") is True
    ident, content = n._center.added[-1]
    assert ident == "bob.undo:x" and content.category == "bob.undo"
    assert content.sound is None
    assert content.body == "Undo within five seconds."
    assert content.info == {"session_id": "s1", "held": "bob.undo:x"}
    n.post_failed("s1", "The session ended.")
    ident, content = n._center.added[-1]
    assert ident == "bob.failed:s1" and content.category == "bob.failed"
    assert content.title == "Your answer did not arrive"
    assert content.body == "The session ended. Click to see what is waiting."
    assert content.sound == "ding"


def test_undo_wears_the_face_of_the_agent_it_was_posted_for(monkeypatch):
    n = _notifier()
    faces = []
    monkeypatch.setattr(n, "_attach_avatar",
                        lambda content, alert: faces.append(alert.get("character")),
                        raising=False)
    n.post({**_alert(), "character": "cipher"})
    n.post_undo("bob.undo:x", "You answered Cipher: A", "s1")
    assert faces == ["cipher", "cipher"]


def test_an_undos_words_are_not_logged(caplog):
    caplog.set_level("DEBUG")
    _notifier().post_undo("bob.undo:x", "You answered Cipher: my secret", "s1")
    assert "my secret" not in caplog.text


def test_post_undo_says_when_macos_would_not_show_it():
    n = _notifier()
    n._authorized = False
    assert n.post_undo("i", "t", "s1") is False


def test_remove_takes_a_notification_down():
    n = _notifier()
    n.remove("s1:card:1")
    assert n._center.removed == ["s1:card:1"]


def test_the_category_and_info_of_a_composed_alert_are_posted():
    n = _notifier()
    out = B.compose(_alert(), _row(questions=[_question()]), None, False)
    n.post({**_alert(), **out})
    _, content = n._center.added[-1]
    assert content.category == "bob.question"
    assert content.info == out["user_info"]


_delegate_made = []
_delegate_seen = []


def _the_delegate():
    """One per process: the Objective-C class cannot be defined twice."""
    if not _delegate_made:
        _delegate_made.append(
            N._make_delegate(lambda *a: _delegate_seen.append(a)))
    _delegate_seen.clear()
    return _delegate_made[0], _delegate_seen


def test_the_delegate_passes_the_reply_and_ignores_a_close():
    delegate, seen = _the_delegate()

    def response(action, text=None):
        request = SimpleNamespace(
            identifier=lambda: "s1:card:1",
            content=lambda: SimpleNamespace(userInfo=lambda: {"session_id": "s1"}))
        fields = dict(actionIdentifier=lambda: action,
                      notification=lambda: SimpleNamespace(request=lambda: request))
        if text is not None:
            fields["userText"] = lambda: text
        return SimpleNamespace(**fields)

    def press(resp):
        delegate.userNotificationCenter_didReceiveNotificationResponse_withCompletionHandler_(
            None, resp, None)

    press(response("com.apple.UNNotificationDismissActionIdentifier"))
    assert seen == []
    press(response("answer", "2 please"))
    press(response("com.apple.UNNotificationDefaultActionIdentifier"))
    assert seen == [
        ("answer", {"session_id": "s1", "ident": "s1:card:1"}, "2 please"),
        ("open", {"session_id": "s1", "ident": "s1:card:1"}, "")]


# ── through app.py ───────────────────────────────────────────────────────────

class _Rig:
    """The app with a fake notifier, a stub daemon and a controllable loop."""

    def __init__(self, monkeypatch, loop_answers=True):
        self.clock = Clock()
        self.loop_answers = loop_answers
        self.futures = []
        app = object.__new__(A.BobCompanionApp)
        app._answer_clock = self.clock
        app._notifier = _notifier(on_action=app._on_notification_action)
        app._settings = {"notification_banners": True}
        app._restarting = False
        daemon = MagicMock()
        daemon.answer_permission = AsyncMock(return_value=(True, ""))
        daemon.answer_question = AsyncMock(return_value=(True, ""))
        daemon.reply_to_session = AsyncMock(return_value=(True, ""))
        daemon.delivery_reply_refusal = MagicMock(return_value="")
        daemon.reply_option_text = MagicMock(return_value=("Iterate", ""))
        daemon._permission_requests = {"req1": _prompt()}
        app._daemon = daemon
        app._loop = object()
        app._daemon_thread = SimpleNamespace(is_alive=lambda: True)
        app._agents_snapshot = {"waiting": [_row(questions=[_question()])]}
        self.app, self.daemon = app, daemon
        self.events = []
        daemon.analytics.return_value.track.side_effect = \
            lambda name, props: self.events.append((name, props))
        monkeypatch.setattr(A, "callAfter", lambda fn, *a: fn(*a))
        monkeypatch.setattr(A.asyncio, "run_coroutine_threadsafe", self.submit)
        monkeypatch.setattr(A.BobCompanionApp, "_held_timer_sync",
                            lambda self: None)
        monkeypatch.setattr(A.BobCompanionApp, "_open_panel_on",
                            lambda self, sid: self.opened.append(sid),
                            raising=False)
        app.opened = []

    def submit(self, coro, loop):
        future = concurrent.futures.Future()
        self.futures.append(future)
        if self.loop_answers:
            try:
                future.set_result(asyncio.run(coro))
            except Exception as e:
                future.set_exception(e)
        else:
            coro.close()
        return future

    @property
    def center(self):
        return self.app._notifier._center

    def posted(self, category):
        return [c for _, c in self.center.added if c.category == category]

    def ask(self, alert=None):
        self.app._post_alerts([alert or _alert()])
        ident, content = self.center.added[-1]
        return ident, content

    def press(self, action, posted, text=""):
        ident, content = posted
        self.app._notifier._handle_response(
            action, {**content.info, "ident": ident}, text)

    def wait(self, seconds):
        self.clock.now += seconds
        self.app._held_tick()


@pytest.fixture
def rig(monkeypatch):
    return _Rig(monkeypatch)


def test_a_question_is_answered_from_its_notification(rig):
    asked = rig.ask()
    assert asked[1].category == "bob.question"
    rig.press("answer", asked, "1")
    assert "s1:card:1" in rig.center.removed
    undo = rig.posted("bob.undo")[-1]
    assert undo.title == "You answered Cipher: Open-Meteo"
    rig.wait(4.9)
    rig.daemon.answer_question.assert_not_called()
    rig.wait(0.1)
    rig.wait(10)
    rig.daemon.answer_question.assert_called_once_with("s1", "toolu_1", 0)
    assert "bob.undo:toolu_1" in rig.center.removed
    assert rig.posted("bob.failed") == []
    assert rig.events == [("outside_answer_ended", {
        "kind": "question", "outcome": "sent", "own_words": False})]


def test_a_sentence_goes_as_the_persons_own_words(rig):
    rig.press("answer", rig.ask(), "the free one")
    rig.wait(5)
    rig.daemon.answer_question.assert_called_once_with(
        "s1", "toolu_1", 0, other_text="the free one")
    assert rig.events[-1][1]["own_words"] is True


@pytest.mark.parametrize("action,behaviour,title", [
    ("allow", "allow", "You allowed: run a command"),
    ("deny", "deny", "You denied: run a command")])
def test_a_permission_is_answered_once_after_five_seconds(rig, action,
                                                          behaviour, title):
    asked = rig.ask(_permission_alert())
    assert asked[1].category == "bob.permission"
    rig.press(action, asked)
    assert rig.posted("bob.undo")[-1].title == title
    rig.wait(4.9)
    rig.daemon.answer_permission.assert_not_called()
    rig.wait(0.1)
    rig.daemon.answer_permission.assert_called_once_with("req1", behaviour)


def test_an_offer_is_answered_by_number_and_by_sentence(rig):
    row = _offer_row()
    rig.app._agents_snapshot = {"waiting": [row]}
    rig.press("answer", rig.ask(), "2")
    rig.wait(5)
    rig.daemon.reply_option_text.assert_called_once_with(
        "s1", 2, 2, alerting.offer_stamp(row))
    rig.daemon.reply_to_session.assert_called_once_with("s1", "Iterate")
    rig.daemon.reply_to_session.reset_mock()
    rig.press("answer", rig.ask(), "neither")
    rig.wait(5)
    rig.daemon.reply_to_session.assert_called_once_with("s1", "neither")


@pytest.mark.parametrize("result, noted", [
    ((True, ""), True),
    ((False, session_io.PTY_TYPED_NOT_SENT_REFUSAL), True),
    ((False, "That session is no longer listening."), False),
])
def test_a_reply_is_the_persons_own_words(rig, result, noted):
    """As from the panel's reply box: never booked as Dark Army's own line."""
    marks = []

    async def reply(_sid, _text):
        marks.append(steering.CALLER.get().from_door)
        return result

    rig.daemon.reply_to_session = reply
    rig.app._agents_snapshot = {"waiting": [_offer_row()]}
    rig.press("answer", rig.ask(), "neither")
    rig.wait(5)
    assert marks == [True]
    assert rig.daemon.note_person_typed.call_args_list == (
        [(("s1", "neither\r"),)] if noted else [])


def test_queued_ending_is_not_called_sent(rig):
    rig.daemon.answer_question.return_value = (True,
                                               steering.STEER_QUEUED_NOTE)
    rig.press("answer", rig.ask(), "1")
    removed = list(rig.center.removed)
    rig.wait(5)
    assert rig.events[-1][1]["outcome"] == "queued"
    assert rig.posted("bob.failed") == []
    assert "bob.failed:s1" not in rig.center.removed[len(removed):]
    rig.app.on_answer_lost("s1", "The terminal said no.")
    (notice,) = rig.posted("bob.failed")
    assert notice.title == "Your answer did not arrive"
    assert "The terminal said no." in notice.body
    rig.app._settings["notification_banners"] = False
    rig.app.on_answer_lost("s1", "again")
    assert len(rig.posted("bob.failed")) == 1


def test_undo_sends_nothing(rig):
    rig.press("answer", rig.ask(), "1")
    undo_ident, undo = rig.center.added[-1]
    rig.wait(4.9)
    rig.press("undo", (undo_ident, undo))
    rig.wait(30)
    rig.daemon.answer_question.assert_not_called()
    assert undo_ident in rig.center.removed
    assert rig.posted("bob.failed") == []
    assert rig.events[-1][1]["outcome"] == "undone"


def test_a_second_press_on_one_ask_sends_only_the_last(rig):
    asked = rig.ask()
    rig.press("answer", asked, "1")
    rig.wait(2)
    rig.press("answer", asked, "2")
    rig.wait(5)
    rig.daemon.answer_question.assert_called_once_with("s1", "toolu_1", 1)


@pytest.mark.parametrize("snapshot", [
    {"waiting": [_row(questions=[_question(qid="toolu_2")])]},
    {"running": [_row()]},
    {"finished": [_row(questions=[_question()])]},
    {},
])
def test_an_ask_that_changed_sends_nothing(rig, snapshot):
    rig.press("answer", rig.ask(), "1")
    rig.app._agents_snapshot = snapshot
    rig.wait(5)
    rig.daemon.answer_question.assert_not_called()
    [failed] = rig.posted("bob.failed")
    assert "This was already answered." in failed.body
    assert rig.events[-1][1]["outcome"] == "stale"


def test_an_offer_that_moved_sends_nothing(rig):
    rig.app._agents_snapshot = {"waiting": [_offer_row()]}
    rig.press("answer", rig.ask(), "1")
    rig.app._agents_snapshot = {"waiting": [_offer_row(options=("x", "y"))]}
    rig.wait(5)
    rig.daemon.reply_to_session.assert_not_called()
    assert "This was already answered." in rig.posted("bob.failed")[-1].body


def _press_and_send(rig):
    rig.press("answer", rig.ask(), "1")
    rig.wait(5)


@pytest.mark.parametrize("result,outcome,words", [
    ((False, "That session is waiting on a permission prompt — answer it first."),
     "refused", "permission prompt"),
    ((False, "That question has already been answered."), "stale",
     "This was already answered."),
    (RuntimeError("boom"), "failed", "could not"),
])
def test_every_lost_answer_says_so(rig, result, outcome, words):
    if isinstance(result, Exception):
        rig.daemon.answer_question.side_effect = result
    else:
        rig.daemon.answer_question.return_value = result
    _press_and_send(rig)
    [failed] = rig.posted("bob.failed")
    assert failed.title == "Your answer did not arrive"
    assert words in failed.body
    assert failed.body.endswith("Click to see what is waiting.")
    assert rig.events[-1][1]["outcome"] == outcome
    assert rig.daemon.answer_question.await_count == 1


def test_a_permission_already_answered_says_so(rig):
    rig.daemon.answer_permission.return_value = (
        False, "That prompt has already been answered.")
    rig.press("allow", rig.ask(_permission_alert()))
    rig.wait(5)
    assert "This was already answered." in rig.posted("bob.failed")[-1].body


@pytest.mark.parametrize("elsewhere", ["deny", "gone"])
def test_a_permission_answered_elsewhere_sends_nothing(rig, elsewhere):
    rig.press("allow", rig.ask(_permission_alert()))
    if elsewhere == "gone":
        rig.daemon._permission_requests.clear()
    else:
        rig.daemon._permission_requests["req1"]["verdict"] = "deny"
    rig.wait(5)
    rig.daemon.answer_permission.assert_not_called()
    assert "This was already answered." in rig.posted("bob.failed")[-1].body
    assert rig.events[-1][1]["outcome"] == "stale"


def test_a_refused_number_is_not_logged(rig, caplog):
    caplog.set_level("DEBUG")
    rig.press("answer", rig.ask(), "8675309")
    assert "8675309" in rig.posted("bob.failed")[-1].body
    assert "8675309" not in caplog.text


def test_a_press_off_the_main_thread_hops_to_it(monkeypatch):
    from PyObjCTools import AppHelper
    hops = []
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: hops.append((fn, a)))
    delegate, seen = _the_delegate()
    request = SimpleNamespace(
        identifier=lambda: "s1:card:1",
        content=lambda: SimpleNamespace(userInfo=lambda: {"session_id": "s1"}))
    response = SimpleNamespace(
        actionIdentifier=lambda: "allow",
        notification=lambda: SimpleNamespace(request=lambda: request))
    thread = threading.Thread(
        target=delegate.userNotificationCenter_didReceiveNotificationResponse_withCompletionHandler_,
        args=(None, response, None))
    thread.start()
    thread.join(10)
    assert not thread.is_alive() and seen == [] and len(hops) == 1
    fn, args = hops[0]
    fn(*args)
    assert seen == [("allow", {"session_id": "s1", "ident": "s1:card:1"}, "")]


def test_thirty_seconds_of_silence_is_one_failure_and_nothing_waits(monkeypatch):
    rig = _Rig(monkeypatch, loop_answers=False)
    _press_and_send(rig)          # returns although the future never ends
    assert rig.posted("bob.failed") == []
    rig.wait(29.9)
    assert rig.posted("bob.failed") == []
    rig.wait(0.1)
    rig.wait(60)
    assert len(rig.posted("bob.failed")) == 1
    assert rig.events[-1][1]["outcome"] == "failed"
    rig.futures[0].set_result((True, ""))     # late success takes it down
    assert "bob.failed:s1" in rig.center.removed
    assert len(rig.events) == 1


def test_a_later_success_removes_the_failure(rig):
    rig.daemon.answer_question.return_value = (False, "No.")
    _press_and_send(rig)
    rig.daemon.answer_question.return_value = (True, "")
    _press_and_send(rig)
    assert "bob.failed:s1" in rig.center.removed


def test_a_stopped_daemon_refuses_at_once(rig):
    rig.app._daemon_thread = SimpleNamespace(is_alive=lambda: False)
    rig.press("answer", rig.ask(), "1")
    assert rig.posted("bob.undo") == []
    [failed] = rig.posted("bob.failed")
    assert "not running" in failed.body
    assert rig.events[-1][1]["outcome"] == "failed"
    rig.wait(10)
    rig.daemon.answer_question.assert_not_called()


def test_a_refused_reply_says_why_and_leaves_the_question(rig):
    asked = rig.ask()
    rig.press("answer", asked, "7")
    [failed] = rig.posted("bob.failed")
    assert failed.body.startswith("There is no answer 7.")
    assert rig.posted("bob.undo") == [] and rig.center.removed == []
    assert rig.events[-1][1]["outcome"] == "refused"
    rig.press("answer", asked, "")
    assert len(rig.center.added) == 2


def test_no_press_and_no_close_ends_a_card(rig):
    asked = rig.ask()
    for category, titles in BUTTONS.items():
        rig.app._notifier._register_category()
        for action in rig.center.categories[category].actions:
            rig.press(action.ident, asked, "1")
    for action in ("open", "reveal", "dismiss",
                   "com.apple.UNNotificationDismissActionIdentifier"):
        rig.press(action, asked)
    rig.wait(30)
    rig.daemon.dismiss_notification.assert_not_called()
    rig.daemon.stop_session.assert_not_called()


def test_a_late_dismiss_does_nothing_and_a_late_reveal_opens(rig):
    old = ("s1:card:1", SimpleNamespace(info={"session_id": "s1"}))
    rig.press("dismiss", old)
    assert rig.app.opened == [] and rig.center.added == []
    rig.press("reveal", old)
    assert rig.app.opened == ["s1"]
    for action in ("allow", "deny", "undo"):
        rig.press(action, old, "1")
    assert rig.center.added == []


def test_quitting_sends_a_held_answer_once(rig):
    rig.press("answer", rig.ask(), "1")
    rig.app._take_leaving_answers()
    rig.app._send_leaving_answers()
    rig.wait(30)
    rig.daemon.answer_question.assert_called_once_with("s1", "toolu_1", 0)
    assert rig.events[-1][1]["outcome"] == "sent"
    assert len(rig.events) == 1


def test_leaving_waits_two_seconds_in_all(monkeypatch):
    rig = _Rig(monkeypatch, loop_answers=False)
    rig.press("answer", rig.ask(), "1")
    rig.press("allow", rig.ask(_permission_alert()))
    waits = []
    real = concurrent.futures.Future.result

    def result(self, timeout=None):
        waits.append(timeout)
        return real(self, 0)

    monkeypatch.setattr(concurrent.futures.Future, "result", result)
    rig.app._take_leaving_answers()
    rig.app._send_leaving_answers()
    assert len(waits) == 2 and all(0 <= w <= 2 for w in waits)
    # Both are said, under one identifier: the second replaces the first.
    assert [i for i, c in rig.center.added if c.category == "bob.failed"] == [
        "bob.failed:s1", "bob.failed:s1"]
    assert {c for c in rig.center.removed} >= {"bob.undo:toolu_1",
                                              "bob.undo:req1"}


@pytest.mark.parametrize("verb", ["_on_quit", "_on_restart"])
def test_quit_and_restart_take_the_held_answers_before_the_worker(rig, monkeypatch,
                                                                  verb):
    order = []
    monkeypatch.setattr(A.BobCompanionApp, "_take_leaving_answers",
                        lambda self: order.append("take"))
    monkeypatch.setattr(A.BobCompanionApp, "_tell_daemon_rebuild",
                        lambda self: None)
    monkeypatch.setattr(A.threading, "Thread", lambda **kw: SimpleNamespace(
        start=lambda: order.append("worker")))
    rig.app._menu = {}
    getattr(rig.app, verb)(None)
    assert order == ["take", "worker"]


@pytest.mark.parametrize("worker", ["_quit_now", "_restart_now"])
def test_the_worker_sends_before_the_daemon_stops(rig, monkeypatch, worker):
    order = []
    app = rig.app
    app._release_dictation_if_down = lambda reason: None
    app._panel = SimpleNamespace(quit=lambda: order.append("panel"))
    app._send_leaving_answers = lambda: order.append("send")
    app._shutdown_daemon = lambda: order.append("daemon")
    app._finish_quit = lambda: None
    monkeypatch.setattr(A.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(A, "_relaunch_command", lambda: "true")
    monkeypatch.setattr(A.logging, "shutdown", lambda: None)
    monkeypatch.setattr(A.os, "_exit", lambda code: None)
    getattr(app, worker)()
    assert order.index("send") < order.index("daemon")


def test_a_self_restart_with_a_dead_daemon_says_so(rig, monkeypatch):
    rig.press("answer", rig.ask(), "1")
    rig.app._daemon_thread = SimpleNamespace(is_alive=lambda: False)
    rig.app._take_leaving_answers()
    assert "not running" in rig.posted("bob.failed")[-1].body


def test_stop_everything_sends_none(rig, monkeypatch):
    rig.press("answer", rig.ask(), "1")
    monkeypatch.setattr(A.threading, "Thread", lambda **kw: SimpleNamespace(
        start=lambda: None))
    rig.app._on_kill_switch(None)
    rig.wait(30)
    rig.app._take_leaving_answers()
    rig.app._send_leaving_answers()
    rig.daemon.answer_question.assert_not_called()
    assert "bob.undo:toolu_1" in rig.center.removed


def test_the_hold_timer_runs_only_while_something_is_held():
    app = object.__new__(A.BobCompanionApp)
    app._answer_clock = Clock()
    app._held_timer_sync()
    assert getattr(app, "_held_timer", None) is None
    app._answers().hold("a", "A")
    app._held_timer_sync()
    timer = app._held_timer
    assert timer.isValid()
    app._answers().drop_all()
    app._held_timer_sync()
    assert app._held_timer is None and not timer.isValid()


def test_the_compose_read_never_loses_a_notification(rig):
    rig.daemon._permission_requests = None
    ident, content = rig.ask(_permission_alert())
    assert content.title


def test_a_notification_types_nothing_to_the_delivery_lead(rig):
    rig.daemon.delivery_reply_refusal.return_value = "Ask the Chief Agent."
    rig.app._agents_snapshot = {"waiting": [_offer_row()]}
    rig.press("answer", rig.ask(), "neither")
    rig.wait(5)
    rig.daemon.reply_to_session.assert_not_called()
