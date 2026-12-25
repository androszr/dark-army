"""The phone composer's source: the state and verbs in `ComposerView.swift`,
the pages it draws in `IdeaPages.swift`."""
from pathlib import Path

PHONE = Path(__file__).resolve().parents[2] / "ios" / "BobPhone"


def composer_text() -> str:
    return ((PHONE / "ComposerView.swift").read_text()
            + (PHONE / "IdeaPages.swift").read_text())
