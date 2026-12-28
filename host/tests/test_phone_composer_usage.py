"""Pins for the phone composer's usage figures under the assistant tiles.

plans/2026-09-20-phone-composer-usage-percent.md: a compact read-only row
under PhoneProviderSwitch, fed by client.usage through ComposerUsageRule.
No new poll. A stale or missing bar is no reading.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build
from tests.composer_source import composer_text

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
MODELS = PHONE / "Models.swift"
RULES = PHONE / "ComposerUsageRule.swift"
COMPOSER = PHONE / "ComposerView.swift"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _brace_chunk(text: str, start: int) -> str:
    brace = text.find("{", start)
    assert brace >= 0, f"no opening brace after {start}"
    depth = 0
    for i, ch in enumerate(text[brace:], brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise AssertionError("unclosed brace")


def _struct_chunk(text: str, name: str) -> str:
    needle = f"struct {name}"
    start = text.find(needle)
    assert start >= 0, f"no struct {name}"
    return _brace_chunk(text, start)


@pytest.mark.slow
def test_the_rule_picks_the_named_windows(tmp_path):
    models = _read(MODELS)
    helper = _brace_chunk(models, models.index("extension KeyedDecodingContainer"))
    usage = _struct_chunk(models, "UsageBar")
    rules_src = _read(RULES)
    start = rules_src.find("enum ComposerUsageRule")
    assert start >= 0, "no enum ComposerUsageRule"
    rule = _brace_chunk(rules_src, start)
    widget_start = rules_src.find("enum WidgetUsageRule")
    assert widget_start >= 0, "no enum WidgetUsageRule"
    rule += "\n" + _brace_chunk(rules_src, widget_start)
    program = "import Foundation\n" + helper + "\n" + usage + "\n" + rule + r'''
func decode(_ text: String) throws -> [UsageBar] {
    try JSONDecoder().decode([UsageBar].self, from: Data(text.utf8))
}
let bars = try decode("""
[
  {"kind":"weekly_scoped","provider":"claude","title":"Current week (Fable)","percent":61,"stale":false},
  {"kind":"session","group":"session","provider":"claude","label":"5h","title":"Current session","percent":18,"stale":false},
  {"kind":"weekly_all","group":"weekly","provider":"claude","label":"7d","title":"Current week (all models)","percent":42,"stale":false},
  {"kind":"codex_primary","group":"session","provider":"codex","label":"5h","title":"Codex, 5h","percent":73,"stale":false},
  {"kind":"codex_secondary","group":"weekly","provider":"codex","label":"7d","title":"Codex, 7d","percent":9,"stale":false},
  {"kind":"grok_weekly","group":"weekly","provider":"grok","label":"7d","title":"Grok, this week","percent":55,"stale":true}
]
""")
let rows = ComposerUsageRule.rows(tools: ["claude", "codex", "grok"], bars: bars)
assert(rows.count == 3)
assert(rows[0].provider == "claude")
assert(rows[0].figures.count == 2)
assert(rows[0].figures[0].window == "7d")
assert(rows[0].figures[0].percent == 42.0)
assert(rows[0].figures[0].stale == false)
assert(rows[0].figures[1].window == "5h")
assert(rows[0].figures[1].percent == 18.0)
assert(rows[1].provider == "codex")
assert(rows[1].figures.count == 1)
assert(rows[1].figures[0].window == "7d")
assert(rows[1].figures[0].percent == 9.0)
assert(rows[2].provider == "grok")
assert(rows[2].figures.count == 1)
assert(rows[2].figures[0].window == "7d")
assert(rows[2].figures[0].percent == nil)
assert(rows[2].figures[0].stale == true)

let primaryWeek = try decode("""
[
  {"kind":"codex_primary","group":"weekly","provider":"codex","label":"7d","percent":9,"stale":false},
  {"kind":"codex_secondary","group":"session","provider":"codex","label":"5h","percent":73,"stale":false}
]
""")
let fromPrimary = ComposerUsageRule.rows(tools: ["codex"], bars: primaryWeek)
assert(fromPrimary[0].figures[0].percent == 9.0)
assert(ComposerUsageRule.fiveHour(for: "codex", in: primaryWeek) == nil)

let noGroup = try decode("""
[{"kind":"codex_secondary","provider":"codex","label":"7d","title":"Codex, 7d","percent":11,"stale":false}]
""")
assert(noGroup[0].group == "")
assert(ComposerUsageRule.rows(tools: ["codex"], bars: noGroup)[0].figures[0].percent == 11.0)

// A second Claude account's bars come first here, and Main still wins:
// the top-bar ring, the composer and the widget read Main's alone.
let twoAccounts = try decode("""
[
  {"kind":"session","group":"session","provider":"claude","account":"ab12","account_label":"Work","title":"Current session · Work","percent":91,"stale":false},
  {"kind":"weekly_all","group":"weekly","provider":"claude","account":"ab12","account_label":"Work","title":"Current week (all models) · Work","percent":77,"stale":false},
  {"kind":"session","group":"session","provider":"claude","account":"main","account_label":"Main","title":"Current session","percent":18,"stale":false},
  {"kind":"weekly_all","group":"weekly","provider":"claude","account":"main","account_label":"Main","title":"Current week (all models)","percent":42,"stale":false}
]
""")
assert(twoAccounts[0].accountLabel == "Work")
assert(ComposerUsageRule.fiveHour(for: "claude", in: twoAccounts)?.percent == 18.0)
assert(ComposerUsageRule.sevenDay(for: "claude", in: twoAccounts)?.percent == 42.0)
let workOnly = Array(twoAccounts.prefix(2))
assert(ComposerUsageRule.fiveHour(for: "claude", in: workOnly) == nil)
assert(ComposerUsageRule.sevenDay(for: "claude", in: workOnly) == nil)
assert(ComposerUsageRule.rows(tools: ["claude"], bars: workOnly)[0].figures[0].percent == nil)

let absent = try decode("""
[{"kind":"weekly_all","group":"weekly","provider":"claude","stale":false}]
""")
assert(ComposerUsageRule.rows(tools: ["claude"], bars: absent)[0].figures[0].percent == nil)
assert(ComposerUsageRule.rows(tools: ["claude"], bars: absent)[0].figures[0].stale == false)

// The widget's limit: the account most agents use, among those freshly read.
func bar(_ account: String, _ kind: String, _ percent: Double, _ stale: Bool = false,
         _ provider: String = "claude") -> UsageBar {
    try! decode("""
    [{"kind":"\(kind)","provider":"\(provider)","account":"\(account)",\
    "percent":\(percent),"stale":\(stale)}]
    """)[0]
}
func account(_ id: String, _ sessions: Int, next: Bool = false) -> WidgetUsageRule.Account {
    WidgetUsageRule.Account(id: id, label: id == "main" ? "Main" : id, sessions: sessions,
                            next: next, main: id == "main")
}
func first(_ bars: [UsageBar], _ accounts: [WidgetUsageRule.Account]) -> String {
    guard let pick = WidgetUsageRule.picks(bars: bars, accounts: accounts).first else { return "" }
    return "\(pick.name)|\(pick.window)|\(Int(pick.percent))|\(pick.stale)"
}
let both = [bar("main", "session", 20), bar("b", "session", 60.6)]
assert(first(both, [account("main", 1), account("b", 12)]) == "b|5 hours|61|false")
assert(first(both, [account("main", 3), account("b", 3, next: true)]) == "b|5 hours|61|false")
assert(first(both, [account("b", 3), account("main", 3)]) == "Main|5 hours|20|false")
assert(first([bar("main", "session", 0, true), bar("b", "session", 61)],
             [account("main", 12), account("b", 1)]) == "b|5 hours|61|false")
assert(first([bar("b", "session", 9, true), bar("b", "weekly_all", 47)],
             [account("main", 0), account("b", 2)]) == "b|the week|47|false")
assert(first([bar("", "session", 0, true)], [account("main", 4)]) == "Claude|5 hours|0|true")
assert(first([bar("", "session", 33)], []) == "Claude|5 hours|33|false")
let others = [bar("", "codex_primary", 9, true, "codex"),
              bar("", "grok_weekly", 55.4, false, "grok")]
assert(first(others, []) == "Grok|the week|55|false")
// The Mac lists Main for everyone: unused and unread, it is no Claude account.
assert(first(others, [account("main", 0, next: true)]) == "Grok|the week|55|false")
assert(first(others, [account("main", 2)]) == "Claude|5 hours|0|true")
assert(first([], []) == "")
'''
    swift_build.build([], name="pick", harness=program, timeout=60,
                      missing="skip", into=tmp_path)
    ran = subprocess.run(
        [str(tmp_path / "pick")], capture_output=True, text=True, timeout=60,
    )
    assert ran.returncode == 0, ran.stderr + ran.stdout


def test_the_rule_is_foundation_only():
    text = _read(RULES)
    imports = re.findall(r"^import (\S+)", text, re.M)
    assert imports == ["Foundation"]
    assert "PhoneClient" not in text
    assert "snapshot" not in text
    assert "SwiftUI" not in text


def test_the_row_sits_under_the_switch_once():
    text = composer_text()
    assert text.count("ComposerUsageRow(") == 1
    call = text.index("ComposerUsageRow(")
    switch = text.index("PhoneProviderSwitch(tools: ProviderChoice.offered(")
    assert switch < call
    assert "bars: client.usage" in text[call:call + 200]


def test_the_composer_polls_nothing_new():
    text = _read(COMPOSER)
    for needle in ("Timer", "Task.sleep", "pollUsage", "TimelineView"):
        assert needle not in text, needle


def test_the_row_speaks_as_one_element():
    text = _read(COMPOSER)
    start = text.find("struct ComposerUsageLine")
    assert start >= 0, "no struct ComposerUsageLine"
    chunk = _brace_chunk(text, start)
    assert ".accessibilityElement(children: .ignore)" in chunk
    assert ".accessibilityLabel(spoken)" in chunk
    assert "private var spoken: String" in chunk


def test_the_figure_is_the_usage_tabs_own():
    text = _read(COMPOSER)
    assert "UsageChipText.figure(" in text
    assert "Int(percent))%" not in text


def test_the_bar_decodes_group_tolerantly():
    chunk = _struct_chunk(_read(MODELS), "UsageBar")
    assert 'group = c.value(.group, "")' in chunk

