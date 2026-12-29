"""The Mac's card window is drawn by several files; the pins that protect it
read them as one source. The new-card form is ``BoardCardSheet.swift``."""
from pathlib import Path

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"

#: The window's row, its pages and what they hold.
FILES = ("CardWindowView.swift", "CardSummaryTab.swift", "CardWorkTab.swift",
         "CardPlanTab.swift", "CardConversation.swift", "CardEditMode.swift",
         "CardWindowModel.swift", "CardToolbarRule.swift", "CardWindows.swift",
         "CardStateViews.swift", "CardCheckBlock.swift", "CardPlanBody.swift",
         "CardSessionDoors.swift")


def source() -> str:
    return "\n".join((PANEL / name).read_text() for name in FILES)


class _View:
    """The files as one readable thing, for a pin that holds a path."""

    name = "CardWindowView.swift"

    def is_file(self) -> bool:
        return all((PANEL / name).is_file() for name in FILES)

    exists = is_file

    def read_text(self, *_args, **_kwargs) -> str:
        return source()


VIEW = _View()
