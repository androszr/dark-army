"""The strip's right click (`docs/panel-window-contract.md`, *The strip's
menu*): which way the click goes, what crosses the pipe for an answer the
panel still holds, and that the menu opens no new door.
"""

import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_menubar import app as A
from dark_army_menubar import banner_answers as B
from dark_army_menubar import notifier as N
from dark_army_menubar.panel_process import PanelProcess

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"


def _swift(name: str) -> str:
    text = (PANEL / name).read_text(encoding="utf-8")
    assert text.strip()
    return text


class _Panel:
    available = True

    def __init__(self, opens=True, alive=True):
        self.opens, self.running = opens, alive
        self.calls = []

    def set_context(self, **_fields):
        self.calls.append("context")
        return True

    def strip_menu(self, anchor=None):
        self.calls.append(("strip_menu", anchor))
        return self.opens

    def toggle(self, anchor=None):
        self.calls.append(("toggle", anchor))
        return True

    def undo_press(self, ident):
        self.calls.append(("undo_press", ident))
        return self.running


class _Notifier:
    def __init__(self):
        self.said = []

    def post_undo(self, ident, title, session_id):
        self.said.append(("undo", ident, title, session_id))
        return True

    def post_failed(self, session_id, sentence, title=N.FAILED_TITLE):
        self.said.append(("failed", session_id, sentence, title))
        return True

    def remove(self, ident):
        self.said.append(("remove", ident))

    def of(self, kind):
        return [row for row in self.said if row[0] == kind]


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(A, "callAfter", lambda fn, *a: fn(*a))
    app = object.__new__(A.BobCompanionApp)
    app._panel = _Panel()
    app._notifier = _Notifier()
    app._daemon = None
    app._menu = SimpleNamespace(keys=lambda: [])
    app._status_anchor = lambda: (10.0, 20.0, 30.0, 22.0)
    app._refresh_notification_status = lambda: None
    app.pushes = 0

    def push():
        app.pushes += 1
        app._panel.calls.append("context")
    app._push_panel_context = push
    return app


def _click(app, monkeypatch, kind, flags=0):
    import AppKit
    event = SimpleNamespace(type=lambda: kind, modifierFlags=lambda: flags)
    monkeypatch.setattr(AppKit, "NSApp",
                        SimpleNamespace(currentEvent=lambda: event), raising=False)
    handler = A._StatusClickHandler.alloc().initWithApp_(app)
    handler.statusItemClicked_(None)
    return handler


def test_the_right_and_the_control_click_ask_for_the_menu(app, monkeypatch):
    import AppKit
    for kind, flags in ((AppKit.NSEventTypeRightMouseDown, 0),
                        (AppKit.NSEventTypeLeftMouseDown, 1 << 18)):
        app._panel.calls.clear()
        handler = _click(app, monkeypatch, kind, flags)
        assert app._panel.calls == [
            "context", ("strip_menu", (10.0, 20.0, 30.0, 22.0))]
    # VoiceOver's own way to it.
    app._panel.calls.clear()
    assert handler.showWhatNeedsYou_(None)
    assert app._panel.calls[-1][0] == "strip_menu"


def test_the_left_click_still_toggles_the_window(app, monkeypatch):
    import AppKit
    _click(app, monkeypatch, AppKit.NSEventTypeLeftMouseDown)
    assert app._panel.calls[-1] == ("toggle", (10.0, 20.0, 30.0, 22.0))


def test_a_panel_that_cannot_open_the_menu_goes_the_windows_way(app):
    app._panel.opens = False
    app._popup_menu()
    assert app._panel.calls[-1][0] == "toggle"


def test_the_native_rows_win_while_there_is_a_reason_for_them(app):
    shown = []
    item = SimpleNamespace(setMenu_=shown.append,
                           button=lambda: SimpleNamespace(performClick_=lambda _s: None))
    app._nsapp = SimpleNamespace(nsstatusitem=item)
    app._menu = SimpleNamespace(update=lambda _rows: None, _menu="rows")
    app._restart_gave_up = True
    app._popup_menu()
    assert shown == ["rows", None]
    assert app._panel.calls == []


# ── an answer the panel holds ────────────────────────────────────────────────

HELD = {"id": "a-1", "words": "You answered Cipher: Open-Meteo",
        "session_id": "cipher-1", "sending": False}
IDENT = A.PANEL_HELD_PREFIX + "a-1"


def _end(app, outcome, sentence="", ident="a-1"):
    app._on_panel_action("held_press_ended",
                         {"id": ident, "outcome": outcome, "sentence": sentence})


def test_a_held_answer_offers_one_undo_and_its_ending_takes_it_down(app, caplog):
    with caplog.at_level(logging.DEBUG):
        app._on_panel_action("held_press", dict(HELD))
        assert app._notifier.said == [("undo", IDENT, HELD["words"], "cipher-1")]
        _end(app, "sent")
    assert ("remove", IDENT) in app._notifier.said
    assert app._notifier.of("failed") == []
    assert app._panel_held == {}
    assert app.pushes == 0, "nothing here may start a panel that is quitting"
    assert "Open-Meteo" not in caplog.text


def test_a_refusal_after_the_menu_closed_is_one_notification(app):
    app._on_panel_action("held_press", dict(HELD, sending=True))
    assert app._notifier.of("undo") == [], "nothing to take back any more"
    _end(app, "refused", "The terminal is busy.")
    _end(app, "refused", "The terminal is busy.")
    assert app._notifier.of("failed") == [
        ("failed", "cipher-1", "The terminal is busy.", N.FAILED_TITLE)]
    app._on_panel_action("held_press", dict(HELD))
    _end(app, "refused", B.ALREADY_ANSWERED)
    assert app._notifier.of("failed")[-1] == (
        "failed", "cipher-1", "", "This was already answered.")
    # A parked question on a card nobody works on has no session to name.
    app._on_panel_action("held_press", dict(HELD, id="a-2", session_id=""))
    _end(app, "refused", "That card is gone.", ident="a-2")
    assert app._notifier.of("failed")[-1] == (
        "failed", "", "That card is gone.", N.FAILED_TITLE)


def test_the_menu_open_again_takes_its_undo_back_quietly(app):
    app._on_panel_action("held_press", dict(HELD))
    _end(app, "shown")
    assert app._notifier.said[-1] == ("remove", IDENT)
    assert app._notifier.of("failed") == []


def _undo(app):
    app._on_notification_action(N.ACTION_UNDO,
                                {"session_id": "cipher-1", "held": IDENT})


def test_undo_crosses_as_an_id(app):
    # From macOS's own door, for a card nobody works on: no session to name.
    app._on_panel_action("held_press", dict(HELD, session_id=""))
    door = object.__new__(N.Notifier)
    door._on_action = app._on_notification_action
    door._handle_response(N.ACTION_UNDO, {"session_id": "", "held": IDENT})
    assert app._panel.calls == [("undo_press", "a-1")]
    _end(app, "undone")
    assert app._notifier.of("failed") == []


@pytest.mark.parametrize("late", ["ended", "crossed", "no panel"])
def test_an_undo_that_came_too_late_says_so(app, late):
    app._on_panel_action("held_press", dict(HELD))
    if late == "ended":
        _end(app, "sent")
    app._panel.running = late != "no panel"
    _undo(app)
    if late == "crossed":
        _end(app, "sent")
    assert app._notifier.of("failed") == [
        ("failed", "cipher-1", "", B.MAYBE_SENT if late == "no panel"
         else "That answer was already sent.")]


@pytest.mark.parametrize("sending,why", [(False, B.PANEL_WENT), (True, B.PANEL_WENT_SENDING)])
def test_a_panel_that_dies_with_an_answer_says_what_is_not_known(app, sending, why):
    app._on_panel_action("held_press", dict(HELD, sending=sending))
    app._on_panel_action("panel_visibility", False)
    assert app._notifier.of("failed") == [
        ("failed", "cipher-1", why, "Your answer may not have been sent")]
    assert app._panel_held == {}


def test_stop_everything_takes_the_undo_down(app):
    app._answers = lambda: SimpleNamespace(drop_all=lambda: [])
    app._flights = lambda: []
    app._held_timer_sync = lambda: None
    app._on_panel_action("held_press", dict(HELD))
    app._drop_held_answers()
    assert ("remove", IDENT) in app._notifier.said
    assert app._panel_held == {}


@pytest.mark.parametrize("value", [
    None, "a-1", {}, {**HELD, "id": 7}, {**HELD, "id": "a b"}, {**HELD, "id": "x" * 65},
    {**HELD, "words": ["x"]}, {**HELD, "words": "\n"},
    {**HELD, "session_id": "s" * 201}])
def test_a_line_that_is_not_a_held_press_does_nothing(app, value):
    app._on_panel_action("held_press", value)
    app._on_panel_action("held_press_ended", value)
    assert app._notifier.said == []


def test_the_words_are_one_short_line_and_the_list_is_bounded(app):
    app._on_panel_action("held_press", {**HELD, "words": "a\nb\u202e" + "c" * 400})
    words = app._notifier.said[0][2]
    assert "\n" not in words and "\u202e" not in words and len(words) <= 200
    for index in range(40):
        app._on_panel_action("held_press", {**HELD, "id": f"n-{index}"})
    assert len(app._panel_held) == B.PANEL_HELD_MAX


# ── the pipe ─────────────────────────────────────────────────────────────────

def test_the_two_lines_to_the_panel(monkeypatch):
    panel = object.__new__(PanelProcess)
    sent, queued = [], []
    panel._send = lambda payload: sent.append(payload) or True
    panel._enqueue = lambda payload: queued.append(payload) or True
    assert panel.strip_menu((10, 20, 30, 22))
    assert sent == [{"action": "strip_menu", "x": 40, "y": 20,
                     "ax": 10, "ay": 20, "aw": 30, "ah": 22}]
    panel.alive = lambda: False
    assert panel.undo_press("a-1") is False, "never starts a panel for an Undo"
    panel.alive = lambda: True
    assert panel.undo_press("a-1")
    assert queued == [{"action": "undo_press", "id": "a-1"}]
    commands = _swift("StdinCommands.swift")
    for line in ('case "strip_menu":', 'case "undo_press":'):
        assert line in commands


# ── the panel's half, read as text ───────────────────────────────────────────

def test_the_menu_adds_no_write_of_its_own():
    text = "".join(_swift(f"StripMenu{part}.swift")
                   for part in ("Rules", "Window", "View")) + _swift("NeedsYouDoor.swift")
    code = re.sub(r"(?m)//.*$", "", text)
    assert set(re.findall(r'send\("(\w+)"', code)) == {
        "held_press", "held_press_ended", "quit_app", "kill_all",
        "pause_notifications"}
    for door in ("URLSession", "client.request", "deskToken", "Panel.send(action: \"",
                 "answerQuestion", "sendAnswer", "sendPermission", "UserDefaults"):
        assert door not in code, door
    assert "Inbox.items(" not in code


def test_the_menu_is_never_the_window_being_seen():
    client, main = _swift("DaemonClient.swift"), _swift("main.swift")
    assert "visible || boardOpen || stripMenuOpen" in client
    union = main[main.index("private func seenNow()"):]
    assert "stripMenu" not in union[:union.index("\n    }")]
    assert ".visible = " not in _swift("StripMenuWindow.swift")


def test_every_way_the_window_goes_takes_the_menu_down():
    main = _swift("main.swift")
    for start in ("func hide(", "func windowWillClose(", "func applicationShouldTerminate(",
                  "@objc private func quitFromMenu("):
        body = main[main.index(start):]
        body = body[:body.index("\n    }")]
        assert body.index("AskPresses.shared.flush()") < body.index("stripMenu?.close()"), start


def test_stop_everything_arms_as_long_as_the_menu_bar_app():
    seconds = re.search(r"static let armSeconds: TimeInterval = (\d+)",
                        _swift("StripMenuRules.swift"))
    assert float(seconds.group(1)) == A.KILL_SWITCH_ARM_SECONDS
    stop = _swift("StripMenuWindow.swift")
    stop = stop[stop.index("private func pressStop()"):]
    assert stop.index("guard model.armed else") < stop.index('send("kill_all"')
    assert stop.index("armGuardSeconds") < stop.index('send("kill_all"')
    # Both surfaces that send it drop every held press first, by one call.
    settings = _swift("SettingsActions.swift")
    for text in (stop, settings[settings.index("case .killSwitch:\n            // The menu"):]):
        assert text.index("AskPresses.dropEverythingHeld(") < text.index('"kill_all"')


def test_a_question_that_replaces_another_starts_clean_wherever_it_is_drawn():
    for name in ("StripMenuView.swift", "AskBand.swift", "NeedsYouList.swift"):
        assert ".id(ask.proof)" in _swift(name), name
    assert "wantsKeys: keyed == ask.proof" in _swift("StripMenuView.swift")


def test_escape_is_the_menus_and_never_a_deny():
    card = _swift("AskCards.swift")
    assert "press.key == .escape, openWord == nil" in card
    monitor = _swift("KeyMonitor.swift")
    assert monitor.index("self.stripMenu?.owns(event.window)") < monitor.index(
        "CommandPaletteKeys.isOpen")
