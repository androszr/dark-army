"""The journey rail's rule (`CardJourney`) is one rule on the Mac and the
phone: the panel's copy in `panel/Sources/BobPanel/CardJourney.swift` is the
phone's in `ios/BobPhone/AgentDetailView.swift`, written exactly alike."""
from __future__ import annotations

from pathlib import Path

from tests.test_card_timeline import _block, _read, _squashed

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel" / "CardJourney.swift"
PHONE = ROOT / "ios" / "BobPhone" / "AgentDetailView.swift"
START = "enum CardJourney {"


def test_the_panel_copy_is_written_exactly_as_the_phones():
    assert _squashed(_block(_read(PANEL), START)) == _squashed(_block(_read(PHONE), START))
    assert _read(PANEL).count(START) == 1
    assert _read(PHONE).count(START) == 1


def test_a_doctored_copy_is_noticed():
    panel = _block(_read(PANEL), START)
    doctored = panel.replace('return "IDEA"', 'return "IDEAS"', 1)
    assert doctored != panel
    assert _squashed(doctored) != _squashed(panel)


def test_the_opened_card_draws_the_rail():
    view = _read(ROOT / "panel" / "Sources" / "BobPanel" / "BoardCardView.swift")
    assert "if face == .opened {\n                CardJourneyRail(client: client, card: card)" in view


def test_the_run_rails_ride_inside_the_pinned_rule():
    """The other runs' rails (Prep, Review & merge, Deploy) are part of the
    one rule, so the byte-pin above covers every word of them."""
    block = _block(_read(PANEL), START)
    for needle in ('"PREP"', '"REVIEW & MERGE"', '"DEPLOY"',
                   '["START", "INTERVIEW", "PLAN", "FILED"]',
                   '["START", "REVIEW", "VERDICT", "MERGE", "MERGED"]',
                   '["REVIEW", "FIX", "SECURITY", "COMMIT", "PUSH"]',
                   "static func runRails(", "static func deployRail(runId:",
                   "card.reviewMergePhase",
                   "pushed && !DeployRules.running(run) ? DeployRun() : run"):
        assert needle in block, needle


def test_a_doctored_rail_label_is_noticed():
    panel = _block(_read(PANEL), START)
    doctored = panel.replace('"VERDICT"', '"VERDICTS"', 1)
    assert _squashed(doctored) != _squashed(panel)


def test_every_surface_draws_the_run_rails():
    """Mac: the opened tile and the card window through `CardJourneyRail`,
    the agent detail through its `runRails`; phone: the agent screen and
    the card screen."""
    mac = ROOT / "panel" / "Sources" / "BobPanel"
    assert "ForEach(CardJourney.runRails(" in _read(PANEL)
    assert "CardJourneyRail(client: client, card: live, held: timeline, fetches: false)" \
        in _read(mac / "BoardCardSheet.swift")
    pane = _read(mac / "AgentDetailPane.swift")
    assert "CardJourneyRail(client: client, card: card)" in pane
    assert "CardJourney.deployRail(runId: agent.originCard" in pane
    phone = _read(PHONE)
    assert "CardJourney.runRails(" in phone
    assert "CardJourney.deployRail(runId: agent.originCard" in phone
    card_screen = _read(ROOT / "ios" / "BobPhone" / "CardDetailView.swift")
    assert "ForEach(CardJourney.runRails(" in card_screen
    assert "RunRailView(rail: rail)" in card_screen


def test_both_clients_decode_the_review_merge_phase_tolerantly():
    for path in (ROOT / "panel" / "Sources" / "BobPanel" / "BoardModels.swift",
                 ROOT / "ios" / "BobPhone" / "Models.swift"):
        text = _read(path)
        assert 'case reviewMergePhase = "review_merge_phase"' in text
        assert 'reviewMergePhase = c.value(.reviewMergePhase, "")' in text


def test_a_card_in_done_that_is_not_done_turns_off_before_done():
    # A Done card with a hand check due is not done: the rule names why on
    # Check and leaves Done ahead, never ticked, and both rails draw the turn
    # (`NotDoneBranch`). A branch not on main is not a reason: Review & merge
    # is its own workflow, and a finished card waiting for it reads Done.
    block = _block(_read(PANEL), START)
    assert "static func notDone(_ card: BoardCard) -> [String]" in block
    assert 'guard card.column == "done" else { return [] }' in block
    assert 'if card.manualCheckDue { why.append("manual check") }' in block
    assert "mergeState" not in block[block.index("static func notDone"):
                                     block.index("static func stage(")]
    assert "return Step(stage: stage, mark: .ahead, time: \"\")" in block
    assert "diverted: stage == .check ? why : []" in block
    for path in (PANEL, PHONE):
        text = _read(path)
        assert "NotDoneBranch(reasons: step.diverted" in text, path
        assert "struct NotDoneBranch: View" in text, path


def test_the_check_marks_ride_inside_the_pinned_rule_and_every_face_passes_them():
    block = _block(_read(PANEL), START)
    for needle in ("enum Tone: Equatable", "struct CheckMark: Identifiable",
                   "static func checkMarks(_ report: CardTimelineReport?)",
                   "static func spokenMarks(_ marks: [CheckMark])",
                   "String(card.runStepCount)"):
        assert needle in block, needle
    mac = ROOT / "panel" / "Sources" / "BobPanel"
    assert "marks: CardJourney.checkMarks(read))" in _read(PANEL)
    assert "marks: CardJourney.checkMarks(report))" in _read(PHONE)
    assert "marks: CardJourney.checkMarks(cardFull?.timeline))" in _read(
        ROOT / "ios" / "BobPhone" / "CardDetailView.swift")
    # The drawing is outside the pinned rule, once in each file.
    for path in (PANEL, PHONE):
        text = _read(path)
        assert text.count("struct CheckMarksRow: View") == 1, path
        assert "struct CheckMarksRow" not in _block(text, START), path
    sheet = _read(mac / "BoardCardSheet.swift")
    assert "timeline?.runPath?.line" in sheet
    assert "cardFull?.timeline?.runPath?.line" in _read(
        ROOT / "ios" / "BobPhone" / "CardDetailView.swift")
