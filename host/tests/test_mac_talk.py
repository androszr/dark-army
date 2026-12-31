"""Hold to talk to Lead Agents from any app: the host-side pins.

The Swift side (`TalkRules`, `TalkShortcut`, `TalkController`) is tested in
`panel/Tests/BobPanelTests`; this file holds what only the host can see — the
byte pair with the phone's pure dictation region, both plists, the two
preferences, the two menu-bar actions, the context push, the launch warm and
the greps that keep the recogniser on the Mac and the feature clear of the
outside dictation app (`docs/comm-composer.md`, *Hold to talk from any app*).
"""
import json
import plistlib
import re
from pathlib import Path

import pytest

from dark_army_daemon import panel_analytics
from dark_army_menubar import app as A
from dark_army_menubar.app import BobCompanionApp
from dark_army_menubar.preferences import DEFAULTS

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE_DICTATION = ROOT / "ios" / "BobPhone" / "Dictation.swift"
TALK_FILES = ("TalkController.swift", "TalkEngine.swift", "TalkShortcut.swift",
              "TalkWindows.swift", "TalkRules.swift")
USAGE_KEYS = ("NSMicrophoneUsageDescription", "NSSpeechRecognitionUsageDescription")


def _read(name: str) -> str:
    return (PANEL / name).read_text(encoding="utf-8")


def _phone_region() -> str:
    text = PHONE_DICTATION.read_text(encoding="utf-8")
    start = text.index("// MARK: - Merge")
    end = text.index("// MARK: - Refusal")
    return text[start:end].rstrip()


def _action_app():
    instance = object.__new__(BobCompanionApp)
    instance._settings = {}
    instance._daemon = None
    instance._push_panel_context = lambda *a, **k: None
    return instance


def _dispatch(instance, name, value=None):
    original = A.callAfter
    A.callAfter = lambda fn, *a: fn(*a)
    try:
        instance._on_panel_action(name, value)
    finally:
        A.callAfter = original


class _Panel:
    available = True
    executable_path = None

    def __init__(self, alive=True):
        self._alive = alive
        self.contexts = []

    def set_context(self, **fields):
        self.contexts.append(fields)
        return True

    def alive(self):
        return self._alive


# (1) the byte pair -----------------------------------------------------------

def test_dictation_rules_is_a_byte_copy_of_the_phones_pure_region():
    mac = _read("DictationRules.swift")
    region = mac[mac.index("// MARK: - Merge"):].rstrip()
    assert region == _phone_region()
    for needle in ("enum DictationMerge", "struct DictationSession",
                   "enum DictationLocale"):
        assert needle in region
        assert needle in _phone_region()
    imports = re.findall(r"^import (\w+)", mac, re.M)
    assert imports == ["Foundation"]


# (2)(3) both plists ----------------------------------------------------------

def test_the_panel_plist_carries_both_usage_strings():
    with (PANEL / "Info.plist").open("rb") as handle:
        plist = plistlib.load(handle)
    for key in USAGE_KEYS:
        assert plist.get(key, "").strip(), key
        assert "this Mac" in plist[key]


def test_setup_py_carries_the_usage_strings_inside_options():
    text = (ROOT / "host" / "setup.py").read_text(encoding="utf-8")
    options = text[text.index("OPTIONS = {"):]
    for key in (*USAGE_KEYS, "NSLocalNetworkUsageDescription"):  # the daemon's own
        assert f'"{key}"' in options.split('"plist": {', 1)[1].split("},", 1)[0]


# (4) preferences -------------------------------------------------------------

def test_the_talk_preferences_default_off_with_control_option_space():
    assert DEFAULTS["talk_enabled"] is False
    assert DEFAULTS["talk_shortcut"] == {
        "key_code": 49, "modifiers": 786432, "label": "⌃⌥Space"}


def test_the_talk_key_goes_to_the_chief_agent_by_default():
    assert DEFAULTS["talk_to_chief"] is True


def test_set_talk_to_chief_is_a_panel_action_and_stores_a_bool(monkeypatch):
    assert "set_talk_to_chief" in BobCompanionApp.PANEL_ACTIONS
    saved = []
    monkeypatch.setattr(A, "save_preferences", lambda updates: saved.append(updates))
    instance = _action_app()
    _dispatch(instance, "set_talk_to_chief", False)
    assert instance._settings["talk_to_chief"] is False
    _dispatch(instance, "set_talk_to_chief", 1)
    assert instance._settings["talk_to_chief"] is True
    assert saved == [{"talk_to_chief": False}, {"talk_to_chief": True}]


def test_the_context_push_carries_talk_to_chief_absent_meaning_on():
    app = _pushing_app({})
    app._push_panel_context()
    assert app._panel.contexts[-1]["settings"]["talk_to_chief"] is True
    off = _pushing_app({"talk_to_chief": False})
    off._push_panel_context()
    assert off._panel.contexts[-1]["settings"]["talk_to_chief"] is False


# (5)(6) the two actions ------------------------------------------------------

def test_both_talk_actions_are_panel_actions_and_store(monkeypatch):
    assert "set_talk_enabled" in BobCompanionApp.PANEL_ACTIONS
    assert "set_talk_shortcut" in BobCompanionApp.PANEL_ACTIONS
    saved = []
    monkeypatch.setattr(A, "save_preferences", lambda updates: saved.append(updates))
    instance = _action_app()
    _dispatch(instance, "set_talk_enabled", True)
    assert instance._settings["talk_enabled"] is True
    combo = {"key_code": 40, "modifiers": A._DICTATION_CONTROL | A._DICTATION_OPTION,
             "label": "⌃⌥K"}
    _dispatch(instance, "set_talk_shortcut", combo)
    assert instance._settings["talk_shortcut"] == combo
    assert saved == [{"talk_enabled": True}, {"talk_shortcut": combo}]


def test_set_talk_shortcut_declines_the_unusable(monkeypatch):
    saved = []
    monkeypatch.setattr(A, "save_preferences", lambda updates: saved.append(updates))
    instance = _action_app()
    control = A._DICTATION_CONTROL
    for bad in (
        {"key_code": 49, "modifiers": 0, "label": "Space"},           # no modifier
        {"key_code": 55, "modifiers": control, "label": "⌘"},          # a modifier key
        {"key_code": 128, "modifiers": control, "label": "x"},         # out of range
        {"key_code": 49, "modifiers": control, "label": "1234567890123"},  # label over the 12 cap
        "not a dict",
        None,
    ):
        _dispatch(instance, "set_talk_shortcut", bad)
    assert "talk_shortcut" not in instance._settings
    assert saved == []
    # A long modifier stack plus a named key (⌃⌥⇧⌘Space) is within the cap.
    ok = {"key_code": 49, "modifiers": control, "label": "⌃⌥⇧⌘Space"}
    _dispatch(instance, "set_talk_shortcut", ok)
    assert instance._settings["talk_shortcut"]["label"] == "⌃⌥⇧⌘Space"


# (7) the context push --------------------------------------------------------

def _pushing_app(settings):
    app = object.__new__(BobCompanionApp)
    app._panel = _Panel()
    app._settings = settings
    app._vscode_installing = False
    app._rebuilding = False
    app._repo_root = None
    app._grok_limits = {}
    app._panel_probes = {"build_info": None, "accessibility_trusted": False,
                         "macwhisper_installed": False}
    return app


def test_the_context_push_carries_the_talk_settings():
    combo = {"key_code": 40, "modifiers": A._DICTATION_CONTROL | A._DICTATION_OPTION,
             "label": "⌃⌥K"}
    app = _pushing_app({"talk_enabled": True, "talk_shortcut": combo})
    app._push_panel_context()
    settings = app._panel.contexts[-1]["settings"]
    assert settings["talk_enabled"] is True
    assert settings["talk_shortcut"] == combo


def test_a_malformed_stored_shortcut_reads_as_the_default():
    app = _pushing_app({"talk_enabled": False, "talk_shortcut": {"key_code": "x"}})
    app._push_panel_context()
    settings = app._panel.contexts[-1]["settings"]
    assert settings["talk_enabled"] is False
    assert settings["talk_shortcut"] == DEFAULTS["talk_shortcut"]


def test_the_status_anchor_is_read_on_the_main_thread_only(monkeypatch):
    app = _pushing_app({})
    app._status_anchor = lambda: (1.0, 2.0, 3.0, 4.0)

    class _Thread:
        main = True

        @classmethod
        def isMainThread(cls):
            return cls.main

    monkeypatch.setattr(A, "NSThread", _Thread)
    app._push_panel_context()
    assert app._panel.contexts[-1]["status_anchor"] == [1.0, 2.0, 3.0, 4.0]
    _Thread.main = False
    app._push_panel_context()
    assert "status_anchor" not in app._panel.contexts[-1]


# (8) the launch warm ---------------------------------------------------------

def _warming_app(enabled, alive):
    app = object.__new__(BobCompanionApp)
    app._settings = {"talk_enabled": enabled}
    app._panel = _Panel(alive=alive)
    app.pushes = []
    app._push_panel_context = lambda respawn=True: app.pushes.append(respawn)
    return app


def test_the_warm_spawns_the_panel_once_when_enabled_and_dead():
    app = _warming_app(enabled=True, alive=False)
    app._warm_panel_for_talk()
    assert app.pushes == [True]


def test_the_warm_does_nothing_when_disabled_or_already_alive():
    for enabled, alive in ((False, False), (True, True), (False, True)):
        app = _warming_app(enabled=enabled, alive=alive)
        app._warm_panel_for_talk()
        assert app.pushes == []


def test_the_dock_warm_spawns_a_dead_panel_whatever_talk_says():
    app = _warming_app(enabled=False, alive=False)
    app._warm_panel_for_dock()
    assert app.pushes == [True]
    app = _warming_app(enabled=False, alive=True)
    app._warm_panel_for_dock()
    assert app.pushes == []


def test_a_launch_from_the_dock_opens_the_panel():
    app = _warming_app(enabled=False, alive=False)
    opened = []
    app._open_panel_on = lambda session_id, card=False: opened.append(session_id)
    app._warm_panel_for_dock(show=True)
    assert opened == [""]


def test_the_dock_hand_off_names_match_the_panel():
    swift = (ROOT / "panel" / "Sources" / "BobPanel" / "Lifecycle.swift").read_text(encoding="utf-8")
    from dark_army_menubar.app import DOCK_OPEN_NOTIFICATION, SHOW_PANEL_ARGUMENT
    assert f'"{DOCK_OPEN_NOTIFICATION}"' in swift
    assert f'"{SHOW_PANEL_ARGUMENT}"' in swift


def test_the_warm_is_a_one_shot_timer_in_main():
    source = (ROOT / "host" / "dark_army_menubar" / "app.py").read_text(encoding="utf-8")
    assert "rumps.Timer(app._warm_panel_for_talk" in source
    assert "timer.stop()" in source.split("def _warm_panel_for_talk", 1)[1][:400]


# (9)(10)(11) the greps -------------------------------------------------------

def test_the_engine_recognises_on_the_device_and_reaches_no_network():
    engine = _read("TalkEngine.swift")
    assert engine.count("requiresOnDeviceRecognition = true") == 1
    assert "supportsOnDeviceRecognition" in engine
    assert "requiresOnDeviceRecognition = speech.supportsOnDeviceRecognition" not in engine
    assert "URLSession" not in engine
    assert "http" not in engine.lower()


def test_no_talk_file_mentions_the_outside_dictation_app():
    for name in TALK_FILES:
        text = _read(name).lower()
        for banned in ("macwhisper", "dictate_down", "dictate_up", "accessibilitytrusted"):
            assert banned not in text, (name, banned)


def test_the_talk_windows_stay_out_of_the_sse_gate():
    main = _read("main.swift")
    body = main[main.index("func publishSeen"):]
    body = body[:body.index("\n    }\n")]
    assert "Talk" not in body
    assert "seenNow" not in _read("TalkController.swift")


# A paired device's clip (`ClipWords.swift`) ---------------------------------

def test_a_clip_is_turned_into_words_on_the_device_and_asks_for_nothing():
    clip = _read("ClipWords.swift")
    assert clip.count("requiresOnDeviceRecognition = true") == 1
    assert "supportsOnDeviceRecognition" in clip
    banned = r"requestAuthorization|requestAccess|AVAudioEngine|URLSession|http|Trace"
    assert re.findall(banned, clip) == []


def test_a_clips_words_reach_the_desk_without_the_main_thread_or_a_push():
    app = _action_app()
    crossed, pushed = [], []
    app._push_panel_context = lambda *a, **k: pushed.append(True)
    app._loop = type("L", (), {
        "call_soon_threadsafe": lambda self, fn, *a: crossed.append((fn, a))})()
    app._daemon = type("D", (), {})()
    app._daemon.dictation = type("K", (), {"answered": "answered",
                                           "lost": "lost"})()
    original = A.callAfter
    A.callAfter = lambda fn, *a: pytest.fail("the AppKit thread was asked")
    try:
        app._on_panel_action("clip_words_done", {"id": "aa", "reason": "busy"})
        app._daemon.note_panel_visible = lambda shown: None
        app._on_panel_action("panel_visibility", False)
    finally:
        A.callAfter = original
    assert crossed == [("answered", ({"id": "aa", "reason": "busy"},)),
                       ("lost", ())]
    assert pushed == []


# (12) analytics --------------------------------------------------------------

def test_talk_used_is_admitted_with_its_two_properties():
    props = panel_analytics.admit("talk_used", {"outcome": "sent", "opened": True})
    assert props == {"outcome": "sent", "opened": True}
    dropped = panel_analytics.admit("talk_used", {"outcome": "nonsense", "opened": True})
    assert "outcome" not in (dropped or {})


def test_talk_used_is_catalogued():
    text = (ROOT / "analytics" / "events.md").read_text(encoding="utf-8")
    assert len(re.findall(r"^\| `talk_used` \|", text, re.M)) == 1
