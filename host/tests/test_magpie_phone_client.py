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
    assert 'fields: ["url": url, "send_id": sendId]' in screen
    assert 'fields: ["question": q]' in screen
    for line in ("is too old for Magpie", "Magpie is not installed on the Mac",
                 "Magpie is switched off"):
        assert line in screen
    assert "3_000_000_000" in screen and "client.refreshAfterWrite()" in screen


def test_the_screen_is_in_the_phone_project():
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    assert project.count("/* MagpieScreen.swift in Sources */") == 2
    assert "path = MagpieScreen.swift;" in project


def test_a_link_is_queued_and_the_screen_refreshes_on_appear():
    screen = _read("MagpieScreen.swift")
    assert "post(action: PhoneActions.magpieAdd" not in screen
    assert "client.enqueue(action: PhoneActions.magpieAdd" in screen
    assert "client.magpieRecent" in screen
    # On appear, on the ten-second loop, on Check again and beside the ask's
    # own two; never `refreshNow`, whose spinner belongs to a person's pull.
    assert screen.count("client.refreshAfterWrite()") == 5
    assert "refreshNow" not in screen
    assert "10_000_000_000" in screen
    assert "Checking with the Mac" in screen


def test_the_new_files_are_in_the_phone_project():
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    for name in ("MagpieRecent.swift", "MagpieRecentStore.swift",
                 "MagpieRecentTests.swift"):
        assert project.count("/* %s in Sources */" % name) == 2, name


def test_the_phone_keeps_its_copy_behind_the_face_gate_and_before_each_lock():
    app = _read("BobPhoneApp.swift")
    assert app.count("client.flushMagpieRecent()") == 2
    assert app.count("client.magpieStore.load()") == 1
    for chunk in app.split("lock.lock()")[:-1]:
        assert "client.flushMagpieRecent()" in chunk
    client = _read("Client.swift")
    assert "magpieStore.adopt(record.token)" in client
    assert "magpieStore.forget()" in client
    assert "keepMagpieRecent(token: record.token)" in client


def test_discard_in_the_profile_list_goes_through_recent():
    profile = _read("ProfileView.swift")
    # Discard asks once: the id is read at the press, the sheet's button sends.
    assert "let id = receipt.id" in profile
    assert "client.discardUnlessGone(id, asked: asked)" in profile
    client = _read("Client.swift")
    gone = client.split("func discardUnlessGone(", 1)[1].split("\n    }\n", 1)[0]
    assert "discardPress(id)" in gone
    assert "receipts.remove(" not in profile
