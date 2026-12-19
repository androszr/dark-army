"""The phone's half of Magpie on the phone: the verbs, the section decode, the
Menu tile and the screen's registration in the project (text pins)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"


def _read(name: str) -> str:
    return (PHONE / name).read_text()


def test_the_two_verbs_are_constants_and_never_replayed():
    actions = _read("Actions.swift")
    assert 'static let magpieAdd = "magpie_add"' in actions
    assert 'static let magpieAsk = "magpie_ask"' in actions
    receipts = _read("Receipts.swift")
    never = receipts.split("static let neverReplayed: Set<String> = [", 1)[1].split("]", 1)[0]
    assert "PhoneActions.magpieAdd" in never and "PhoneActions.magpieAsk" in never


def test_the_tile_is_appended_last_and_lit_by_supported():
    menu = _read("MenuView.swift")
    enum = re.search(r"enum MenuSection\b.*?\n\}\n", menu, re.S).group(0)
    assert re.search(r"case maintenance\n(?:\s*//[^\n]*\n)*\s*case magpie\n", enum)
    assert 'case .magpie: return "Magpie"' in enum
    assert 'case .magpie: return "bird"' in enum
    assert "magpie: client.snapshot.magpie.supported" in menu
    assert "MagpieScreen(client: client)" in menu


def test_the_section_decodes_tolerantly_and_is_carried():
    models = _read("Models.swift")
    assert "magpie = c.value(.magpie, MagpieSection())" in models
    assert "case .magpie: magpie = held.magpie" in models
    block = models.split("struct MagpieSection: Decodable", 1)[1].split("\n}\n", 1)[0]
    for key in ("supported", "enabled", "installed", "sends", "asks", "busy"):
        assert f"c.value(.{key}," in block, key
    assert "FlagLossy<MagpieSend>" in block and "FlagLossy<MagpieAsk>" in block
    assert 'case answerMarkdown = "answer_markdown"' in models
    assert 'case notCovered = "not_covered"' in models


def test_the_screen_sends_strings_and_explains_the_unlit_states():
    screen = _read("MagpieScreen.swift")
    assert 'fields: ["url": url]' in screen
    assert 'fields: ["question": q]' in screen
    for line in ("is too old for Magpie", "Magpie is not installed on the Mac",
                 "Magpie is switched off"):
        assert line in screen
    assert "3_000_000_000" in screen and "client.refreshAfterWrite()" in screen


def test_the_screen_is_in_the_phone_project():
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    assert project.count("/* MagpieScreen.swift in Sources */") == 2
    assert "path = MagpieScreen.swift;" in project
