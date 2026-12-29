"""No raw system colour where a Signal role exists (UI audit F1/F2, 6 Dec 2026).

Dark Army has one alarm colour. Before this pass the Mac and the phone drew
"needs you" in system red on some surfaces, the danger pink on others and the
widget's amber on a third, and greys came from SwiftUI's hierarchical
`.secondary` / `.tertiary`, which resolve against the system's own palette,
not `tokens.json`. Every one of them now names its role:

- `Theme.needsYou` — a person is waiting (raw `Color.red` / `.red`)
- `Theme.danger` — a destructive verb or a failure
- `Theme.attention` — a warning (raw `.orange`)
- `Theme.muted` — the second text tier (raw `.secondary`)
- `Theme.subtle` — the third text tier (raw `.tertiary`)

The test reads every Swift source under `panel/Sources/BobPanel` and `ios/`
(app, widget, Live Activity, notification extension and shared code) with
comments stripped, and fails on any raw spelling. A file may be excused only
through `ALLOWED`, and only with a written reason.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TREES = (ROOT / "panel" / "Sources" / "BobPanel", ROOT / "ios")

#: `(relative path, raw spelling) -> reason`. Empty today; an entry needs a
#: sentence a reviewer can check.
ALLOWED: dict[tuple[str, str], str] = {}

_RAW = re.compile(
    r"\bColor\.(?P<a>red|orange|secondary|tertiary)\b"
    r"|(?<![\w.])\.(?P<b>red|orange|tertiary)\b"
    # `.secondary` is also `AlarmOutline.Variant.secondary`: a variant is
    # always spelled `variant: .secondary` or matched in a `case`.
    r"|(?<![\w.])(?<!variant: )(?<!case )\.(?P<c>secondary)\b"
)
_STRING = re.compile(r'"(?:\\.|[^"\\])*"')


def _code(line: str) -> str:
    """The line with string literals blanked and any `//` comment cut."""
    blanked = _STRING.sub('""', line)
    cut = blanked.find("//")
    return blanked if cut < 0 else blanked[:cut]


def _sources() -> list[Path]:
    files = []
    for tree in TREES:
        files += sorted(p for p in tree.rglob("*.swift") if "/.build/" not in str(p))
    return files


def _findings(text: str) -> list[tuple[int, str]]:
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in _RAW.finditer(_code(line)):
            hits.append((number, match.group(0)))
    return hits


def test_the_scan_reads_both_trees():
    files = _sources()
    assert any("BobPanel" in str(p) for p in files)
    assert any("BobPhoneWidget" in str(p) for p in files)
    assert len(files) > 200, "parsed too few Swift sources to mean anything"


def test_no_raw_red_orange_secondary_or_tertiary():
    found = []
    for path in _sources():
        rel = str(path.relative_to(ROOT))
        for number, raw in _findings(path.read_text(encoding="utf-8")):
            if (rel, raw) in ALLOWED:
                continue
            found.append(f"{rel}:{number}: {raw}")
    assert found == [], (
        "use Theme.needsYou / danger / attention / muted / subtle, not a raw "
        "system colour:\n" + "\n".join(found))


def test_every_allowance_has_a_reason():
    for key, reason in ALLOWED.items():
        assert len(reason.split()) >= 5, f"{key} needs a written reason"


def test_the_scan_catches_each_raw_spelling():
    """The scanner's own preflight: each banned spelling is caught, and the
    legitimate look-alikes are not."""
    for bad in (
        "x.foregroundStyle(.red)", "Rectangle().fill(Color.red)",
        "y.foregroundStyle(.orange)", "let c = Color.orange",
        "z.foregroundStyle(.secondary)", "var tint: Color = .secondary",
        "w.foregroundStyle(.tertiary)", "AnyShapeStyle(.tertiary)",
        "a ? .red : Theme.dim", "case .waiting: return .red",
    ):
        assert _findings(bad), bad
    for fine in (
        "x.foregroundStyle(Theme.needsYou)",
        ".buttonStyle(AlarmOutline(variant: .secondary))",
        "case .secondary: break",
        '// a comment about Color.red',
        'Text("the .red team")',
        "Theme.redacted", "foo.reduce(0, +)",
    ):
        assert not _findings(fine), fine


def test_the_theme_names_every_role_the_scan_points_at():
    for side in ("panel/Sources/BobPanel", "ios/BobPhone"):
        theme = (ROOT / side / "Theme.swift").read_text()
        for role in ("needsYou", "onNeedsYou", "danger", "attention", "muted", "subtle"):
            assert f"static let {role} = SignalTokens.{role}" in theme, (side, role)


#: The Mac files that still draw with the old look. It only gets shorter: a new
#: file, and a page that was redone, draws with `Look` alone.
OLD_LOOK = set("""
AgentChatter AgentDetailPane AgentsColumn AgentsPage Areas Blankslate BoardBeside
BoardCardSheet BoardCardView BoardSource CardJourney CardWindow CardWindowView
CardWindows Cast ChatCardView ChatOpening ChatPictureViewer ChatProse ChiefBanner
ChiefColumn ChiefQueue CodexReview CollaborationView ColumnText CommCompletion CommRail
CommSelection CommandPaletteView DashboardProcesses DashboardStack DashboardView
Dictation FirstRunChecklist FlagsView FleetMapView FleetRailLayout FleetRing Glass
HeatHour Look Markdown MessageQueueBand MissionChatPane NewLookView OutcomeEditor
OutcomeViews PageCopies PanelView ProcessTable ProjectPicker ProjectRail ProjectSwitches
ProjectTabs ProviderSwitch RailWidgets RowBars ScoutPlace SettingsAccountsPage
SettingsPages SettingsRows SettingsThisMacPage Specialists StateMarkView TalkWindows
TerminalWindow TestMachineAddSheet TestMachineCard Theme UsageChip UsageDialRow
WindowScaffold WorkInHandCard WorkReportBlock WrappingField main
""".split())


def test_only_the_old_files_still_wear_the_old_look():
    code = {p.stem: "\n".join(line for line in p.read_text(encoding="utf-8").splitlines()
                              if not line.lstrip().startswith("//"))
            for p in TREES[0].glob("*.swift")}
    assert {name for name, text in code.items() if "Theme." in text} <= OLD_LOOK
    assert {name for name, text in code.items() if "LoadingLine(" in text} \
        == {"ChatPictureViewer", "TalkWindows"}
    assert not [name for name, text in code.items() if "PageColumnHeader(" in text]
