"""The phone's card screen is drawn by several files; the pins that protect
it read them as one source."""
from pathlib import Path

PHONE = Path(__file__).resolve().parents[2] / "ios" / "BobPhone"

#: The screen, its Details and Edit pages, and the plan's text.
FILES = ("CardDetailView.swift", "CardDetailsPage.swift",
         "CardEditPage.swift", "CardPlanBody.swift")


def source() -> str:
    return "\n".join((PHONE / name).read_text() for name in FILES)
