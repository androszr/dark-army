"""Lead Agents reports each Review & merge verdict as it lands."""

from __future__ import annotations

from pathlib import Path

BRIEF = Path(__file__).resolve().parents[2] / "docs" / "mission-control-brief.md"


def test_the_brief_reports_each_merge_verdict_as_it_lands():
    """21 Dec 2026: a watch that waited for a batch of two sat on one card's
    SHIP for half an hour until the person asked for progress."""
    text = BRIEF.read_text()
    assert "watch **each card on its own**" in text
    assert "never a watch that waits for the whole batch" in text
