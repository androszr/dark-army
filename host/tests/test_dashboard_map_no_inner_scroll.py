"""Source pins: the Mac dashboard's Map has no scroll of its own, and the
phone's Dashboard holds no map (`docs/fleet-map-contract.md`, *Layout*)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"


def _code(path: Path) -> str:
    return re.sub(r"//.*", "", path.read_text())


def _region(code: str, marker: str, span: int = 1800) -> str:
    start = code.index(marker)
    return code[start:start + span]


def test_the_mac_map_has_no_scroll_of_its_own():
    assert "ScrollView" not in _code(PANEL / "FleetMapView.swift")


def test_the_dashboard_map_box_has_no_fixed_height():
    code = _code(PANEL / "DashboardView.swift")
    region = _region(code, "private func mapPanel", 1500)
    region = region[:region.index("// MARK") if "// MARK" in region else len(region)]
    assert ".frame(height:" not in region
    assert "\\.fleetRailWidth" in region
    assert "900" in region and "640" in region
    assert "DashMapWidth" in region


def test_the_phone_dashboard_holds_no_map():
    """The redesign's step 3: the Menu's Map row is the way in."""
    assert "FleetMapScreen" not in _code(PHONE / "DashboardView.swift")


def test_the_phone_menu_map_keeps_its_scroll():
    assert "FleetMapScreen(client: client, selected: selected)" in _code(PHONE / "MenuView.swift")
    code = _code(PHONE / "FleetMapScreen.swift")
    assert "var embedded: Bool = false" in code
    assert len(re.findall(r"ScrollView", code)) == 1
    assert len(re.findall(r"onPreferenceChange\(FleetWidthKey", code)) == 1


def test_the_contract_states_it():
    text = (ROOT / "docs" / "fleet-map-contract.md").read_text()
    assert text.count("no scroll of its own") >= 1
    assert "the phone's Dashboard holds no map" in text
