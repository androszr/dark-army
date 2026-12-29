"""What the strip and the notifications say outside the window
(`docs/menubar-strip-contract.md`): the one limit beside the ring, the native
rows for a window that cannot open, and the hour's pause.
"""

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_menubar import app as A
from dark_army_menubar import menu_format as mf
from dark_army_menubar import notifier as N

FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "strip_reading_cases.json").read_text())
NOW = float(FIXTURE["now"])


# ── the one limit ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("case", FIXTURE["cases"], ids=lambda c: c["name"])
def test_the_ring_shows_the_windows_own_pick(case):
    got = mf.strip_reading({"bars": case["claude"]}, {"bars": case["codex"]},
                           case["grok"], NOW)
    want = case["want"]
    if want is None:
        assert got is None
        return
    assert {k: getattr(got, k) for k in want} == want


def test_damaged_readings_never_raise():
    for claude in (None, [], {"bars": None}, {"bars": ["x", {"kind": "session"}]}):
        mf.strip_reading(claude, {"bars": [{"kind": "codex_x", "label": "h"}]},
                         {"percent": True}, NOW)


def test_the_words_name_a_full_week_and_say_nothing_twice():
    week = mf.strip_reading({"bars": [
        {"kind": "session", "percent": 25}, {"kind": "weekly_all", "percent": 92}]},
        None, None, NOW)
    assert mf.strip_words([("work", "2", ""), ("attn", "1", "")],
                          [("claude", "25%")], ring=week) == (
        "1 needs you · Claude 7 days 92% · 2 working · Claude 25%")
    hours = mf.strip_reading({"bars": [{"kind": "session", "percent": 25}]},
                             None, None, NOW)
    assert mf.strip_words([("work", "2", "")], [("claude", "25%")], ring=hours) == (
        "Claude 5 hours 25% · 2 working")


def test_a_crowded_strip_still_speaks_its_working_number():
    last = len(A.STRIP_LADDER) - 1
    groups = A.BobCompanionApp._compose_strip(7, 0, 2, 1, last)
    assert groups == [("work", "", ""), ("attn", "2", "")]
    assert mf.strip_words(groups, [], working=8, attention=2) == (
        "2 need you · 8 working")


# ── the pictures ─────────────────────────────────────────────────────────────

#: The seven drawn states: the counts, Main's limit and how much of its window
#: is left, the second account's, and the rung. None: the glyph with no daemon.
DRAWN = {
    "quiet": ((0, 0), (34, 0.6), None, 0),
    "working": ((4, 0), (78, 0.3), None, 0),
    "waiting-and-working": ((4, 2), (78, 0.3), None, 0),
    "limit-tight": ((3, 0), (92, 0.15), None, 0),
    "two-accounts": ((4, 0), (78, 0.3), (22, 0.8), 0),
    "offline": (None, (34, 0.6), None, 0),
    "crowded": ((4, 2), (78, 0.3), None, 3),
}
HOURS = 5 * 3600.0


def _title(state, dark):
    """The strip's own title for one state, as the status item is handed it."""
    from AppKit import NSAppearance
    counts, main, second, level = DRAWN[state]
    app = object.__new__(A.BobCompanionApp)
    app._usage_cache, app._frame_cache, app._fonts = {}, {}, None
    app._strip_sig = app._strip_width = None
    app._anim_i = 6                          # some lines typed, the eyes open
    app._codex_limits, app._grok_limits = {}, {}
    app._limits = {"bars": [{"kind": "session", "percent": float(main[0]),
                             "resets_at": time.time() + main[1] * HOURS}]}
    if second:
        app._account_ring = {"label": "Work", "usage": f"{second[0]}%",
                             "percent": float(second[0]),
                             "resets_at": time.time() + second[1] * HOURS}
    look = NSAppearance.appearanceNamed_(
        "NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua")
    titles = []
    button = SimpleNamespace(
        image=lambda: None, effectiveAppearance=lambda: look,
        setAttributedTitle_=titles.append)
    app._status_button = lambda: button
    app._speak_strip = lambda *_a: None
    rung = A.STRIP_LADDER[level]
    groups = ([("off", "", "")] if counts is None
              else A.BobCompanionApp._compose_strip(counts[0], 0, counts[1], 0, level))
    app._render_strip(groups, show_usage=rung.usage)
    return titles[0], look


def _picture(title, look, dark, path):
    """The title on a bar of its own, at twice the size, as a PNG."""
    from AppKit import (NSBezierPath, NSBitmapImageRep, NSCalibratedRGBColorSpace,
                        NSColor, NSGraphicsContext, NSPNGFileType)
    from Foundation import NSMakeRect, NSMakeSize
    size = title.size()
    width, height = round(size.width) + 24, 28
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(  # noqa: E501
        None, width * 2, height * 2, 8, 4, True, False, NSCalibratedRGBColorSpace, 0, 0)
    rep.setSize_(NSMakeSize(width, height))

    def draw():
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.setCurrentContext_(
            NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
        NSColor.colorWithSRGBRed_green_blue_alpha_(
            *((0.10, 0.14, 0.12, 1) if dark else (0.93, 0.95, 0.93, 1))).setFill()
        NSBezierPath.fillRect_(NSMakeRect(0, 0, width, height))
        title.drawAtPoint_((12, (height - size.height) / 2))
        NSGraphicsContext.restoreGraphicsState()

    look.performAsCurrentDrawingAppearance_(draw)
    assert rep.representationUsingType_properties_(NSPNGFileType, {}).writeToFile_atomically_(
        str(path), True)
    return rep


@pytest.mark.parametrize("dark", [True, False], ids=["dark", "light"])
@pytest.mark.parametrize("state", DRAWN)
def test_each_drawn_state_reaches_the_strips_pixels(state, dark, tmp_path):
    """Kept as pictures with `DARK_ARMY_LOOK_OUT` set; `OutsideRenderTests`
    writes the page that sets them beside the drawings."""
    out = Path(os.environ.get("DARK_ARMY_LOOK_OUT") or tmp_path)
    out.mkdir(parents=True, exist_ok=True)
    title, look = _title(state, dark)
    words = "".join(c for c in title.string() if c.isdigit())
    assert words == {"quiet": "34", "working": "478", "waiting-and-working": "4278",
                     "limit-tight": "392", "two-accounts": "47822", "offline": "",
                     "crowded": "42"}[state]
    path = out / f"strip-{state}--{'dark' if dark else 'light'}.png"
    rep = _picture(title, look, dark, path)
    ground = rep.colorAtX_y_(1, 1)
    inked = sum(rep.colorAtX_y_(x, rep.pixelsHigh() // 2) != ground
                for x in range(rep.pixelsWide()))
    assert inked > 4, "nothing was drawn"


# ── the rows for a window that cannot open ───────────────────────────────────

class _Item:
    def __init__(self, title, callback=None, key=""):
        self.title, self.callback, self.key = title, callback, key

    def set_callback(self, callback):
        self.callback = callback


class _Menu:
    _menu = "rows"

    def __init__(self):
        self.rows = {}

    def update(self, rows):
        self.rows.update((row.title, row) for row in rows if row is not None)

    def clear(self):
        self.rows.clear()

    def keys(self):
        return list(self.rows)

    def __getitem__(self, key):
        return self.rows[key]


class _Panel:
    def __init__(self):
        self.available, self.opens, self.tries = True, True, 0

    def toggle(self, _anchor):
        self.tries += 1
        return self.opens

    strip_menu = toggle


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(A.rumps, "MenuItem", _Item)
    monkeypatch.setattr(A.rumps, "alert", lambda *a, **k: pytest.fail("an alert box"))
    monkeypatch.setattr(A, "callAfter", lambda fn, *a: fn(*a))
    app = object.__new__(A.BobCompanionApp)
    app._panel = _Panel()
    app._menu = _Menu()
    app._restarting = app._restart_gave_up = app._kill_armed = False
    app._daemon_thread = SimpleNamespace(is_alive=lambda: True)
    app._daemon = None
    app._settings = {"notification_banners": True, "notification_sound": True}
    app._status_anchor = lambda: None
    app._refresh_notification_status = lambda: None
    app._push_panel_context = lambda *a, **k: None
    app.shown = []
    app._nsapp = SimpleNamespace(nsstatusitem=SimpleNamespace(
        setMenu_=lambda _m: None,
        button=lambda: SimpleNamespace(
            performClick_=lambda _s: app.shown.append(app._menu.keys()))))
    return app


def _break(app, reason):
    if reason == "not_built":
        app._panel.available = False
    elif reason == "would_not_start":
        app._panel.opens = False
    elif reason == "gave_up":
        app._restart_gave_up = True
    else:
        app._daemon_thread = SimpleNamespace(is_alive=lambda: False)


@pytest.mark.parametrize("reason,press", [
    ("gave_up", "_on_open_panel"), ("no_daemon", "_on_open_panel"),
    ("not_built", "_on_open_panel"), ("would_not_start", "_on_open_panel"),
    ("no_daemon", "_popup_menu"), ("would_not_start", "_popup_menu")])
def test_either_button_says_why_and_offers_the_way_on(app, reason, press):
    _break(app, reason)
    click = getattr(app, press)
    click(None) if press == "_on_open_panel" else click()
    assert app.shown == [[*A.MENU_REASONS[reason], "Open the Log",
                          "Restart Dark Army", "Quit Dark Army", A.KILL_SWITCH_TITLE]]
    rows = app._menu.rows
    assert [rows[t].callback for t in A.MENU_REASONS[reason]] == [None, None]
    assert [rows[t].key for t in ("Open the Log", "Restart Dark Army",
                                  "Quit Dark Army", A.KILL_SWITCH_TITLE)] == [
        "l", "r", "q", ""]


def test_the_rows_go_with_their_reason(app):
    _break(app, "no_daemon")
    app._on_open_panel(None)
    app._daemon_thread = SimpleNamespace(is_alive=lambda: True)
    app._on_open_panel(None)
    assert app._menu.keys() == [] and len(app.shown) == 1 and app._panel.tries == 1


def test_a_window_that_would_not_start_is_tried_again(app):
    _break(app, "would_not_start")
    app._on_open_panel(None)
    app._on_open_panel(None)
    assert app._panel.tries == 2 and len(app.shown) == 2
    app._panel.opens = True
    app._on_open_panel(None)
    assert app._panel.tries == 3 and app._menu.keys() == [] and len(app.shown) == 2


def test_the_switch_fires_while_the_window_would_not_start(app, monkeypatch):
    fired = []
    monkeypatch.setattr(A.threading, "Timer",
                        lambda *_a: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(A.threading, "Thread",
                        lambda **_k: SimpleNamespace(start=lambda: fired.append(1)))
    app._drop_held_answers = lambda: None
    _break(app, "would_not_start")
    app._on_open_panel(None)
    app._on_kill_switch(app._menu.rows[A.KILL_SWITCH_TITLE])
    app._popup_menu()                       # tried again, failed again
    app._install_emergency_menu_if_needed()
    row = app._menu.rows[A.KILL_SWITCH_TITLE]
    assert row.title == A.KILL_SWITCH_ARMED_TITLE and app._panel.tries == 3
    app._on_kill_switch(row)
    assert fired == [1]


def test_the_menu_opening_takes_the_rows_away(app):
    _break(app, "would_not_start")
    app._on_open_panel(None)
    app._panel.opens = True
    app._popup_menu()
    assert app._menu.keys() == [] and app._menu_row_reason is None


def test_a_launch_is_not_a_death(app):
    del app._daemon_thread
    assert app._menu_reason() is None


def test_an_open_menu_is_never_rebuilt_under_the_pointer(app):
    _break(app, "no_daemon")
    app._nsapp.nsstatusitem.button = lambda: SimpleNamespace(
        performClick_=lambda _s: (setattr(app, "_restart_gave_up", True),
                                  app._install_emergency_menu_if_needed(),
                                  app.shown.append(app._menu.keys())))
    app._on_open_panel(None)
    assert app.shown[0][0] == "Dark Army is not answering"


def test_restart_and_the_switch_still_find_their_rows(app, monkeypatch):
    monkeypatch.setattr(A.threading, "Timer",
                        lambda *_a: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(A.threading, "Thread",
                        lambda **_k: SimpleNamespace(start=lambda: None))
    app._tell_daemon_rebuild = app._take_leaving_answers = lambda: None
    _break(app, "gave_up")
    app._on_open_panel(None)
    switch = app._menu.rows[A.KILL_SWITCH_TITLE]
    app._on_kill_switch(switch)
    assert switch.title == A.KILL_SWITCH_ARMED_TITLE and not app._restarting
    app._on_open_panel(None)                       # the same rows, still armed
    assert app._menu.rows[A.KILL_SWITCH_TITLE] is switch and app._kill_armed
    row = app._menu.rows["Restart Dark Army"]
    app._on_restart(row)
    assert row.title == A.RESTART_PENDING_TITLE and row.callback is None
    app._on_open_panel(None)
    assert app._menu.rows["Restart Dark Army"] is row


# ── the pause ────────────────────────────────────────────────────────────────

ALERTS = [{"kind": "question", "session_id": "a", "title": "Cipher"},
          {"kind": "security", "id": "s", "title": "A phone knocked"},
          {"kind": "notice", "id": "n", "title": "Dark Army updated"}]


@pytest.fixture
def pausing(app, monkeypatch):
    app.clock = NOW
    monkeypatch.setattr(A, "time", SimpleNamespace(time=lambda: app.clock))
    monkeypatch.setattr(A.threading, "Timer",
                        lambda *_a: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(A, "save_preferences", lambda updates: app.saved.append(updates))
    app.saved, app.said, app.events, app.pushed = [], [], [], []
    app._push_panel_context = lambda **k: app.pushed.append(k)
    app._compose_alert = lambda _alert: {}
    app._notifier = SimpleNamespace(
        post=lambda a: app.said.append(a["title"]),
        post_notice=lambda _id, title, _body: app.said.append(title))
    app._daemon = SimpleNamespace(
        notification_sound_enabled=True,
        analytics=lambda: SimpleNamespace(
            track=lambda name, props: app.events.append((name, props))))
    return app


def _posted(app):
    app.said.clear()
    app._post_alerts(ALERTS)
    return list(app.said)


def test_a_pause_holds_back_agents_and_nothing_else(pausing):
    everything = _posted(pausing)
    assert len(everything) == 3
    pausing._on_panel_action("pause_notifications", True)
    assert _posted(pausing) == ["A phone knocked", "Dark Army updated"]
    assert pausing._daemon.notification_sound_enabled is False
    assert pausing.saved == [] and pausing._settings["notification_sound"] is True
    assert pausing.pushed, "the window is told until when"
    pausing._on_panel_action("pause_notifications", False)
    assert _posted(pausing) == everything
    assert pausing._daemon.notification_sound_enabled is True
    assert pausing.events == [("notifications_paused", {"on": True}),
                              ("notifications_paused", {"on": False})]


def test_the_hour_ends_by_the_clock_with_or_without_its_timer(pausing):
    pausing._on_pause_notifications(True)
    pausing.clock += A.PAUSE_SECONDS - 1
    pausing._end_pause_if_over()
    assert "Cipher" not in _posted(pausing)
    pausing.clock += 1
    assert "Cipher" in _posted(pausing), "before any timer has run"
    pausing.pushed.clear()
    pausing._end_pause_if_over()
    assert pausing._daemon.notification_sound_enabled is True
    assert pausing.pushed == [{"respawn": False}]
    pausing._end_pause_if_over()
    assert len(pausing.pushed) == 1


def test_a_clock_set_back_does_not_stretch_a_pause(pausing):
    pausing._on_pause_notifications(True)
    pausing.clock -= 60
    assert "Cipher" in _posted(pausing)


@pytest.mark.parametrize("waiting,said", [(2, ["2 need you"]), (1, ["1 needs you"]), (0, [])])
def test_the_end_of_a_pause_says_once_who_waits(pausing, waiting, said):
    pausing._attention_count = waiting
    pausing._on_pause_notifications(True)
    pausing.clock += A.PAUSE_SECONDS
    pausing._end_pause_if_over()
    pausing._end_pause_if_over()
    assert pausing.said == said


def test_the_strip_says_until_when_it_is_quiet():
    until = datetime(2026, 12, 27, 15, 20).timestamp()
    assert mf.strip_words([("work", "4", "")], [], paused_until=until) == (
        "4 working · notifications paused until 15:20")


def test_the_sound_switch_moved_during_a_pause_counts_after_it(pausing):
    pausing._on_pause_notifications(True)
    pausing._set_notification_sound(False)
    pausing._set_notification_sound(True)
    assert pausing.saved[-1] == {"notification_sound": True}
    assert pausing._daemon.notification_sound_enabled is False
    pausing._set_notification_sound(False)
    pausing._on_pause_notifications(False)
    assert pausing._daemon.notification_sound_enabled is False


def test_a_restart_forgets_the_pause():
    from dark_army_menubar.preferences import DEFAULTS
    assert not [key for key in DEFAULTS if "pause" in key]


@pytest.mark.parametrize("answer,buttons", [
    (SimpleNamespace(returncode=0, stderr="Signature=adhoc\n"), False),
    (SimpleNamespace(returncode=0, stderr="Authority=Developer ID\n"), True),
    (SimpleNamespace(returncode=1, stderr="not signed at all"), True),
    (subprocess.TimeoutExpired("codesign", 10), True)])
def test_only_a_known_ad_hoc_build_says_it_has_no_buttons(monkeypatch, answer, buttons):
    def run(argv, **kwargs):
        assert argv[:2] == ["/usr/bin/codesign", "-dv"] and kwargs["timeout"]
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(N.subprocess, "run", run)
    assert N.bundle_draws_buttons() is buttons


# ── the Dock ─────────────────────────────────────────────────────────────────

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"


def test_a_click_on_the_dock_icon_never_hides_the_window():
    main = (PANEL / "main.swift").read_text(encoding="utf-8")
    body = main.split("func applicationShouldHandleReopen", 1)[1].split("\n    }\n", 1)[0]
    assert "show(x: nil, y: nil)" in body and "hide()" not in body
    for path in PANEL.glob("*.swift"):
        text = path.read_text(encoding="utf-8")
        assert "becameActiveAt" not in text and "activationWindow" not in text, path.name


def test_the_docks_list_has_no_stream_of_its_own():
    """Built from memory, with one read when the badge moves and one after the
    menu was opened: no timer."""
    dock = (PANEL / "DockMenu.swift").read_text(encoding="utf-8")
    assert "Timer" not in dock and "visible = " not in dock
    readers = [path.name for path in sorted(PANEL.glob("*.swift"))
               if "client.readOnce()" in path.read_text(encoding="utf-8")]
    assert readers == ["StdinCommands.swift", "main.swift"]
