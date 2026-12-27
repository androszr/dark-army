"""A window for each card: what only the source can say.

Behaviour is `CardWindowsTests` and `CardConversationTests`
(`docs/panel-window-contract.md`, *A window for each card*)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"


def _read(name: str) -> str:
    return (PANEL / name).read_text(encoding="utf-8")


def test_no_card_file_asks_which_one_card_is_open():
    for path in [*PANEL.glob("Card*.swift"), PANEL / "OutcomeEditor.swift"]:
        if path.name == "CardWindow.swift":
            continue
        assert "state.editing ==" not in path.read_text(encoding="utf-8"), path.name


def test_both_ways_the_panel_is_put_away_close_every_card():
    main = _read("main.swift")
    assert len(re.findall(r"cardWindow\?\.forceClose\(\)\n\s+cardWindows\?\.closeAll\(\)",
                          main)) == 2
    assert "cardWindows?.isVisiblyOnScreen" in main
    assert "cardWindows?.applyScale(" in main
    assert "cardWindows?.owns(event.window)" in _read("KeyMonitor.swift")


def test_the_new_pieces_wear_the_new_look_only():
    for name in ("LookForm.swift", "LookWriteBar.swift", "CardConversation.swift",
                 "CardEditMode.swift"):
        assert "Theme." not in _read(name), name


def test_the_window_delegate_names_the_systems_notification():
    source = _read("CardWindows.swift")
    assert not re.search(r"_ notification: Notification\)", source)
    assert source.count("_ notification: System.Notification)") >= 8
