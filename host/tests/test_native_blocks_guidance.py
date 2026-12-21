"""The native blocks ride every carrier an agent reads.

The three kinds (`MarkdownBlocks.kinds`) are said by the hook's standing hint
(Claude), the agent pack's `AGENTS.md` (every enrolled project, so Codex and
Grok too) and `docs/agent-pack.md`, which holds the grammar. Each names every
kind, says an invalid block shows as ordinary code and that the theme decides.
`choice` is a deliberate non-goal and is never offered as a block to write.
"""
import re
from pathlib import Path

from dark_army_menubar.hooks import NOTIFY_SCRIPT

REPO = Path(__file__).resolve().parents[2]
PANEL_BLOCKS = REPO / "panel" / "Sources" / "BobPanel" / "MarkdownBlocks.swift"
PACK_AGENTS = REPO / "host" / "dark_army_menubar" / "agent_pack" / "template" / "AGENTS.md"
AGENT_PACK_DOC = REPO / "docs" / "agent-pack.md"
HEADING = "## Native blocks\n"


def _kinds() -> list:
    match = re.search(r"static let kinds = \[([^\]]*)\]", PANEL_BLOCKS.read_text())
    assert match, "MarkdownBlocks.kinds not found"
    return re.findall(r'"([a-z]+)"', match.group(1))


def _section(text: str) -> str:
    start = text.index(HEADING) + len(HEADING)
    rest = text[start:]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


def _bodies() -> dict:
    ns = {"__name__": "dark_army_notify_under_test"}
    exec(compile(NOTIFY_SCRIPT, "dark-army-notify", "exec"), ns)
    return {
        "hook hint": ns["BLOCKS_HINT"],
        "pack AGENTS.md": _section(PACK_AGENTS.read_text()),
        "docs/agent-pack.md": _section(AGENT_PACK_DOC.read_text()),
    }


def test_the_kinds_are_the_three_the_plan_names():
    assert _kinds() == ["chart", "compare", "checklist"]


def test_every_carrier_names_every_kind_and_the_fallback():
    for name, body in _bodies().items():
        lowered = body.lower()
        for kind in _kinds():
            assert kind in body, f"{name} does not name {kind}"
        assert "ordinary code" in lowered, f"{name} does not state the fallback"
        assert "the theme decides" in lowered, f"{name} does not say the theme decides"


def test_no_carrier_offers_choice_as_a_block_to_write():
    for name, body in _bodies().items():
        assert "```choice" not in body, name
        if name != "docs/agent-pack.md":
            # The page may name it as the non-goal; the agents' carriers never.
            assert "choice" not in body.lower(), name
