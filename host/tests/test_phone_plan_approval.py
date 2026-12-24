"""Source pins for the phone's plan approval on the card screen.

The approval's one status sentence stands above the plan's text on the Plan
tab — not approved yet / approved on a date / changed since approval — and,
where a press is still wanted, the button is in the card's one bar, which the
shared controls keep at touch measure. These read the Swift as text: the
sentences are exact literals, every ink is the new look's, the approval is
gated on the Mac's version marker and the status rule is the panel's.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHONE_DIR = ROOT / "ios" / "BobPhone"
PHONE_VIEW = PHONE_DIR / "CardDetailView.swift"
PLAN_BODY = PHONE_DIR / "CardPlanBody.swift"
BAR = PHONE_DIR / "CardBarRule.swift"

SYSTEM_COLOURS = (".orange", ".secondary", ".primary", ".red", ".green",
                  ".gray", ".white", ".black", ".blue", ".yellow", "Color(")
INKS = ("Look.muted", "Look.accent", "Look.warning")


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _block(text: str, head: str) -> str:
    """From `head` to the line that closes it at its own indent."""
    start = text.index(head)
    line = text.rfind("\n", 0, start) + 1
    indent = text[line:start]
    indent = indent[:len(indent) - len(indent.lstrip())]
    return text[start:text.index(f"\n{indent}}}", start)]


def _enum() -> str:
    return _block(_read(PLAN_BODY), "enum PlanApprovalStatus {")


def test_the_sentence_stands_above_the_plan():
    tab = _block(_read(PHONE_VIEW), "private var planTab: some View {")
    assert tab.index("Text(status.sentence)") < tab.index("CardPlanBody(")
    assert ".accessibilityHint(status.hint)" in tab


def test_the_three_sentences_are_literals():
    enum = _enum()
    for words in ('"Not approved yet"', '"Changed since you approved it"',
                  '"Approved on "'):
        assert enum.count(words) == 1, words


def test_no_system_colour_in_the_status():
    enum = _enum()
    for needle in SYSTEM_COLOURS:
        assert needle not in enum, needle
    for ink in INKS:
        assert ink in enum, ink


def test_the_approval_is_gated_on_the_version_marker():
    open_ = _block(_read(PHONE_VIEW), "var approvalOpen: Bool {")
    assert "board.planApprovalSupported" in open_
    assert "!plan.digest.isEmpty" in open_
    assert "offersButton" in open_
    tab = _block(_read(PHONE_VIEW), "private var planTab: some View {")
    assert "board.planApprovalSupported && !plan.digest.isEmpty" in tab


def test_the_status_rule_is_the_panels():
    enum = _enum()
    assert "approved.isEmpty" in enum
    assert "approved == digest" in enum
    # `0` is "never stamped", never the first second of 1970.
    assert "approvedAt > 0" in enum


def test_the_button_is_the_bars_on_the_plan_tab():
    assert "if i.onPlanTab && i.approvalOpen { return .approve }" in _read(BAR)
    assert "i.approvalOpen = approvalOpen" in _read(PHONE_VIEW)
    # The shared controls keep every bar button at touch measure.
    controls = _read(PHONE_DIR / "LookControls.swift")
    assert "Look.Size.main" in controls
