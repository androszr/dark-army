"""The phone's main screen keeps its modifier chain in small stages.

`ContentView.body` in `ios/BobPhone/BobPhoneApp.swift` failed the TestFlight
archive twice (12 and 13 Dec 2026) with "unable to type-check this expression
in reasonable time": one long chain of watchers passed on a fast Mac and timed
out on CI's slower runner, so a local build is no warning. This pins the split:
each stage exists and stays at or under `BUDGET` modifiers, so adding a watcher
to the wrong place fails here, on every push, before an archive does."""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "ios" / "BobPhone" / "BobPhoneApp.swift"
STAGES = ("body", "arrivalWatchers", "snapshotWatchers", "placeWatchers")
BUDGET = 8


def _content_view() -> str:
    text = SOURCE.read_text(encoding="utf-8")
    start = text.index("struct ContentView")
    end = text.index("private var tabs: some View", start)
    return text[start:end]


def _stage(source: str, name: str) -> list[str]:
    m = re.search(r"^    (?:private )?var " + name + r": some View \{\n",
                  source, re.M)
    assert m, f"ContentView lost its `{name}` stage"
    lines = []
    for line in source[m.end():].split("\n"):
        if line.startswith("    }"):
            break
        lines.append(line)
    return lines


def _chain_length(lines: list[str]) -> int:
    """Modifiers applied at the stage's own level (eight spaces in)."""
    return sum(1 for line in lines if re.match(r"^ {8,12}\.[a-zA-Z]", line)
               and not re.match(r"^ {13,}", line))


def test_every_stage_is_there():
    source = _content_view()
    for name in STAGES:
        _stage(source, name)


def test_each_stage_stays_within_its_budget():
    source = _content_view()
    for name in STAGES:
        n = _chain_length(_stage(source, name))
        assert 1 <= n <= BUDGET, (
            f"ContentView.{name} chains {n} modifiers (budget {BUDGET}); "
            "start a new stage instead of growing this one")


def test_the_sheet_binding_is_not_built_inline():
    body = "\n".join(_stage(_content_view(), "body"))
    assert "Binding(" not in body
