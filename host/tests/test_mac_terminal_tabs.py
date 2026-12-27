"""The Mac's terminal tabs, source rules: one question for a close, no broker
word in the tab files, no fixed colour, and a picture test that never starts a
client or waits for ever (`docs/panel-window-contract.md`, *The Terminals
view*)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel"
TESTS = ROOT / "panel" / "Tests" / "BobPanelTests"

VIEW = MAC / "TerminalTabView.swift"
RULES = MAC / "TerminalTabRules.swift"


def _code(path: Path) -> str:
    text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def test_both_rows_draw_the_one_tab_row():
    for name in ("TerminalsPane.swift", "CommRail.swift"):
        assert "TerminalTabRow(" in _code(MAC / name), name


def test_the_tab_files_never_reach_for_a_process():
    for path in (VIEW, RULES):
        assert not re.search(r"kill\(|terminate\(|SIGHUP|SIGTERM|pty-?broker|panel_terminal",
                             path.read_text()), path.name


def test_the_rules_are_foundation_only():
    code = _code(RULES)
    assert re.findall(r"^import (\w+)", code, flags=re.M) == ["Foundation"]


def test_no_fixed_colour_in_the_tabs():
    code = _code(VIEW)
    assert not re.search(r"Color\.(red|green|blue|orange|yellow|gray|white|black)\b", code)
    assert not re.search(r"Color\((red|white|hue):", code)


def test_one_question_and_it_is_the_look_s():
    code = _code(VIEW)
    assert code.count(".lookAsk(") == 1
    for name in ("CommRail.swift", "TerminalsPane.swift"):
        assert "ArmedVerbStrip(prompt: MissionTabRules.closeQuestion" not in _code(MAC / name)


def test_the_close_goes_through_the_existing_verbs():
    code = _code(MAC / "Triage.swift")
    assert "func closeTerminal(_ agent: Agent, client: DaemonClient)" in code
    assert "func stopNow(_ agent: Agent, client: DaemonClient)" in code
    panel = _code(MAC / "PanelView.swift")
    assert "actions.closeTerminal(" in panel and "actions.stopNow(" in panel


def test_the_pictures_never_start_a_client_and_never_wait_for_ever():
    pictures = TESTS / "TerminalTabPictures.swift"
    code = _code(pictures)
    assert ".start()" not in code
    assert "DARK_ARMY_LOOK_OUT" in code
    assert "RunLoop.main.run(until: .distantFuture)" not in code


def test_an_untouched_name_and_a_busy_or_renaming_tab_are_left_alone():
    panel = _code(MAC / "PanelView.swift")
    assert "TerminalTabNames.chosen(typed, default: usual)" in panel
    assert "busy: actions.isWrappingUp(row.agent) || actions.isStopping(row.agent)" in panel
    assert "sessionDesk.renaming == nil, leadDesk.renaming == nil" in panel
    assert "desk.reveal(item.id)" in _code(VIEW)
