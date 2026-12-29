"""The lines above the Mac board's columns, the end of Done and Ship
(`docs/panel-window-contract.md`, *Above, beside and at the end of the
columns*)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"


def _from(path: Path, head: str) -> str:
    text = path.read_text(encoding="utf-8")
    return text[text.index(head):]


def test_the_shared_words_are_the_phones():
    for mac, phone, head in (("MergeRunRule", "MergeRunRule", "enum MergeRunRule {"),
                             ("ShipWords", "ShipWords", "enum ShipWords {"),
                             ("IdeaCard", "IdeaRules", "enum IdeaCard {")):
        ours = _from(PANEL / f"{mac}.swift", head).rstrip()
        assert _from(PHONE / f"{phone}.swift", head).startswith(ours), mac



def test_a_merge_result_never_leaves_by_itself():
    """What a press came to stays until the person closes it: the rule's fade
    is gone from both apps."""
    readers = [p.name for home in (PANEL, PHONE) for p in home.glob("*.swift")
               if "refusalsHoldSeconds" in p.read_text()]
    assert readers == []
    state = (PANEL / "BoardState.swift").read_text()
    assert "@Published var mergeRun: BoardMergeRun?" in state
    for page in ("PanelView.swift", "BoardView.swift"):
        assert "holdMergeAll(client: client" in (PANEL / page).read_text(), page


def test_the_removed_screens_are_gone():
    for name in ("BoardAutopilot", "DraftsSheet", "MergeTripBanner"):
        assert not (PANEL / f"{name}.swift").exists(), name
    assert 'client.boardMergeTripResume(' in (PANEL / "WindowBanners.swift").read_text()
