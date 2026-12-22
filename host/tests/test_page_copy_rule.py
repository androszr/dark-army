"""A page an agent publishes opens only for its publisher, so every brief that
makes pages for the person says to save a copy (`docs/launch-accounts.md`, *A
page opens for every account*). The rule is one block, byte for byte, in every
brief and in the rendered pack; and the accounts' emails stay on this Mac."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from dark_army_daemon import mission
from dark_army_menubar import pack_render

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "host" / "dark_army_menubar" / "agent_pack" / "template"
PANEL = ROOT / "panel" / "Sources" / "BobPanel"

RULE = """\
**A page opens for every account.** A claude.ai page opens only for the
account that published it, and no tool of yours can change that. So when you
publish a design or report page for the person, first save a complete,
self-contained HTML copy (styles, scripts and pictures inside it, nothing
fetched, no key and no email address) as
`plans/<YYYY-MM-DD>-<slug>.design.html` in the project's main checkout. Once
the page has its link, put `<!-- page: <link> -->` on the copy's second line.
Give the person both: the link and the copy's path. In a plan, both go on one
header line: `- **Design:** <link> (copy: plans/<file>)`. If you cannot
publish, give the copy alone. Never share the page yourself or make it public.
"""

BRIEFS = (
    ROOT / "docs" / "chief-agent-brief.md",
    ROOT / "docs" / "mission-control-brief.md",
    ROOT / ".claude" / "agents" / "bc-planner.md",
    ROOT / ".claude" / "skills" / "buildidea" / "references" / "plan.md",
    PACK / ".claude" / "agents" / "{{P}}-planner.md",
    PACK / ".claude" / "skills" / "buildidea" / "references" / "plan.md",
)


@pytest.mark.parametrize("path", BRIEFS, ids=lambda p: str(p.relative_to(ROOT)))
def test_every_brief_holds_the_rule_once(path):
    assert path.read_text(encoding="utf-8").count(RULE) == 1


@pytest.mark.parametrize("profile", ["web", "ios", "both"])
def test_the_rendered_pack_carries_the_rule(profile):
    rendered = pack_render.render(profile, "xx", "sample-app")
    for path in (".claude/agents/xx-planner.md",
                 ".claude/skills/buildidea/references/plan.md"):
        text = rendered[path]
        if isinstance(text, bytes):
            text = text.decode("utf-8")
        assert text.count(RULE) == 1, path


@pytest.mark.parametrize("name", ["chief-agent-brief.md",
                                  "mission-control-brief.md"])
def test_both_tab_briefs_stay_under_the_cap(name):
    assert (ROOT / "docs" / name).stat().st_size < mission.MAX_BRIEF_BYTES


def test_the_chief_hands_the_page_to_lead_agents():
    text = (ROOT / "docs" / "chief-agent-brief.md").read_text(encoding="utf-8")
    before = text.split(RULE)[0]
    assert "Lead Agents" in before[-400:]
    assert "both the link and the copy" in before[-400:]


def test_implement_points_at_the_rule_in_one_short_line():
    text = (ROOT / ".claude" / "skills" / "buildidea" / "references"
            / "implement.md").read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines()
             if "A page opens for every account" in ln]
    assert len(lines) == 1
    assert len(lines[0].encode("utf-8")) <= 200


# --- the emails stay on this Mac --------------------------------------------

#: The panel files that may name the emails: the push's decode and storage,
#: the usage chips' hovers, and the clipboard button.
EMAIL_FILES = {"SettingsSection.swift", "UsageDialRow.swift", "Settings.swift",
               "UsageTopBarRings.swift", "StdinCommands.swift",
               "PageCopies.swift"}


def test_no_other_panel_file_reads_the_emails():
    named = {p.name for p in PANEL.rglob("*.swift")
             if "accountEmails" in p.read_text(encoding="utf-8")}
    assert named <= EMAIL_FILES, named - EMAIL_FILES
    assert "PageCopies.swift" in named


def _page_copies() -> str:
    return (PANEL / "PageCopies.swift").read_text(encoding="utf-8")


def test_the_events_carry_no_address_link_id_or_path():
    calls = re.findall(r"PanelAnalytics\.track\((.*?)\)\n", _page_copies(), re.S)
    assert len(calls) == 3
    for call in calls:
        keys = set(re.findall(r'"(\w+)":', call))
        assert keys <= {"place", "has_copy", "ok", "count"}, call
        for banned in ("email", "url", ".id", "path", "name", "root"):
            values = re.sub(r'"[^"]*"', "", call)
            assert banned not in values.lower(), call


def test_the_page_copy_file_logs_nothing():
    text = _page_copies()
    for banned in ("print(", "NSLog", "Logger", "Trace"):
        assert banned not in text


def test_the_clipboard_stays_on_this_mac():
    assert "currentHostOnly" in _page_copies()
