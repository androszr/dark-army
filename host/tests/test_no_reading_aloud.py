"""Nothing reads answers aloud: not the Mac, the phone or the daemon.

The reading of the Chief Agent's replies was removed whole (25 Dec 2026), and
its saved `speak_replies` is now an unknown key that nobody reads and nobody
deletes. This holds the removal: a name that comes back turns it red.
"""
import inspect
import json
import re
from pathlib import Path

from dark_army_daemon import panel_analytics
from dark_army_menubar.app import BobCompanionApp
from dark_army_menubar.preferences import DEFAULTS, load_preferences, save_preferences

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel"
IOS = ROOT / "ios"
HOST = ROOT / "host"

READING_ALOUD = re.compile(
    "SpeakArm|speakArm|speakDue|speakStep|speakLoop|armReading|stopReading|speakingRow|"
    "speakingLine|ReplySpeak|SpokenEnd|SpeechScript|speechScript|spokenReply|AVSpeech|"
    "speakReplies|speak_replies|speakTitle|speakHint|replySpoken|reply_spoken|"
    "shownSpeaking|speakBubble")


def _sources():
    trees = [PANEL, IOS, HOST / "dark_army_daemon", HOST / "dark_army_menubar"]
    for tree in trees:
        for path in tree.rglob("*"):
            if path.suffix not in (".swift", ".py", ".plist"):
                continue
            parts = path.relative_to(tree).parts
            if any(p.startswith(".") or p in ("build", "__pycache__") for p in parts):
                continue
            yield path


def test_no_speech_symbol_or_setting_is_left_in_the_code():
    files = list(_sources())
    assert PANEL / "Sources" / "BobPanel" / "TalkController.swift" in files
    assert IOS / "BobPhone" / "CommChat.swift" in files
    found = [f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
             for path in files
             for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if READING_ALOUD.search(line)]
    assert not found, "\n".join(found)


def test_no_settings_row_offers_reading_aloud():
    menu = (PANEL / "Sources" / "BobPanel" / "SettingsMenuModel.swift").read_text(encoding="utf-8")
    assert "aloud" not in menu.lower()
    assert "set_speak_replies" not in BobCompanionApp.PANEL_ACTIONS
    assert "speak_replies" not in DEFAULTS


def test_the_speaker_file_is_gone():
    assert not (PANEL / "Sources" / "BobPanel" / "ReplySpeaker.swift").exists()


def test_the_phone_holds_no_audio_background_mode():
    plist = (IOS / "BobPhone" / "Info.plist").read_text(encoding="utf-8")
    modes = plist.split("UIBackgroundModes", 1)[1].split("</array>", 1)[0]
    assert "audio" not in modes


def test_the_shared_rule_is_one_file_on_both_sides():
    assert (PANEL / "Sources" / "BobPanel" / "CommChat.swift").read_bytes() == (
        IOS / "BobPhone" / "CommChat.swift").read_bytes()


def test_the_event_is_refused_and_retired_in_the_catalogue():
    props = {"surface": "bubble", "ended": "finished", "cut": True, "code": False,
             "question": False, "duration_seconds": 12}
    assert panel_analytics.admit("reply_spoken", props) is None
    rows = [line for line in (ROOT / "analytics" / "events.md").read_text(
        encoding="utf-8").splitlines() if line.startswith("| `reply_spoken` |")]
    assert len(rows) == 1
    assert rows[0].rstrip().endswith("| retired |")


def test_a_saved_choice_loads_is_not_pushed_and_survives_a_save(tmp_path):
    path = tmp_path / "preferences.json"
    path.write_text(json.dumps({"speak_replies": True}), encoding="utf-8")
    loaded = load_preferences(path)
    assert loaded["speak_replies"] is True

    # The push spreads `self._settings`, which `__init__` builds from a
    # literal of named keys, so a stored key that literal does not name never
    # reaches the panel.
    built = inspect.getsource(BobCompanionApp.__init__)
    assert "self._settings: dict = {" in built
    assert '"talk_to_chief": prefs.get(' in built
    assert "speak_replies" not in built
    assert "**prefs" not in built

    assert save_preferences(path, updates={"talk_to_chief": False})
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["speak_replies"] is True
    assert stored["talk_to_chief"] is False


def test_holding_the_key_to_talk_is_still_there():
    pinned = (PANEL / "Sources" / "BobPanel" / "CommChat.swift").read_text(encoding="utf-8")
    assert "static func spokenPick" in pinned
    assert (PANEL / "Sources" / "BobPanel" / "TalkEngine.swift").exists()
    assert panel_analytics.admit("talk_used", {"outcome": "sent", "opened": True,
                                               "target": "chief"})
