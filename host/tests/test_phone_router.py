"""Source-contract pins over `ios/BobPhone` for the model router
(`test_phone_switch_local.py`'s shape): the three decode keys with defaults,
the new-terminal sheet offering the router's choices, the ROUTER mark's call
sites, and the byte-equal copies of `LocalMark` and `AdhocSpawn`."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
PANEL = ROOT / "panel" / "Sources" / "BobPanel"


def _read(name: str) -> str:
    path = PHONE / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def test_the_phone_decodes_the_three_keys_with_defaults():
    models = _read("Models.swift")
    assert 'case routerModel = "router_model"' in models
    assert 'routerModel = c.value(.routerModel, "")' in models
    assert 'case routerModels = "router_models"' in models
    assert "routerModels = c.value(.routerModels, [])" in models
    assert 'case routerNote = "router_note"' in models
    assert 'routerNote = c.value(.routerNote, "")' in models


def test_the_label_names_the_router():
    assert '"Router \\u{00B7} "' in _read("Models.swift")


def test_new_terminal_offers_the_routers_choices_and_the_note_by_prefix():
    sheet = _read("NewTerminalSheet.swift")
    assert sheet.count("board.localModels + board.routerModels") == 2
    assert "routerNote: board.routerNote" in sheet
    assert "PhoneAdhocTerminal.note(" in sheet


def test_the_mark_call_sites_ask_for_the_word():
    # The dashboard's live-fleet rows left on 21 Dec 2026 (the Map replaced them).
    assert "LocalMark.word(agent)" in _read("ProcessTable.swift")
    for name in ("DashboardView.swift", "ProcessTable.swift"):
        assert "LocalMark.word)" not in _read(name)


def _block(text: str, start: str) -> str:
    match = re.search(r"^" + re.escape(start) + r".*?^}", text,
                      re.DOTALL | re.MULTILINE)
    assert match, start
    return match.group(0)


def test_local_mark_is_byte_equal_with_the_panels():
    panel = (PANEL / "DashboardModels.swift").read_text()
    assert _block(panel, "enum LocalMark {") == _block(
        _read("Models.swift"), "enum LocalMark {")


def test_adhoc_spawn_rules_are_byte_equal_with_the_panels():
    panel = (PANEL / "AdhocTerminal.swift").read_text()
    phone = _read("ParityVerbs.swift")
    for name in ("static func localChoices", "static func model(tool",
                 "static func note(picked"):
        pat = re.compile(re.escape(name) + r".*?^    }", re.DOTALL | re.MULTILINE)
        a, b = pat.search(panel), pat.search(phone)
        assert a and b, name
        assert a.group(0) == b.group(0), name
