"""The terminals' output on the Mac: one sender, one place for a question, one
window for one session (`docs/panel-window-contract.md`, *The Terminals view*).
Source rules only; what is drawn is `TerminalFrameTests`' and the windows'
`TerminalWindowTests`'."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
TESTS = ROOT / "panel" / "Tests" / "BobPanelTests"
NEW = ("TerminalFrame.swift", "TerminalBeat.swift", "TerminalWindow.swift")


def _code(path: Path) -> str:
    return "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("//"))


def test_one_file_says_which_terminal_is_read():
    senders = [p.name for p in sorted(PANEL.glob("*.swift")) if '"panel_terminal"' in p.read_text()]
    assert senders == ["TerminalBeat.swift"]
    # Every terminal and every standing chat tells it.
    assert "TellsTerminalBeat(session: agent.sessionId, kind: .terminal" \
        in _code(PANEL / "TerminalPane.swift")
    assert "TellsTerminalBeat(session: session, kind: .chat" \
        in _code(PANEL / "MissionFocusHeartbeat.swift")


def test_nothing_here_ends_a_process():
    for name in NEW:
        assert not re.search(r"kill\(|terminate\(|SIGHUP|SIGTERM|pty-?broker",
                             (PANEL / name).read_text()), name


def test_the_question_over_a_terminal_answers_through_the_one_place():
    code = _code(PANEL / "TerminalFrame.swift")
    assert code.count("AgentAskView(") == 1
    # It sends nothing and keeps no answer of its own.
    for word in ("answerQuestion", "resolvePermission", "client.", "Panel.send"):
        assert word not in code, word


def test_no_key_reaches_a_question_that_was_not_given_the_keyboard():
    """A shortcut on a button is heard by the whole window, the terminal's keys
    included, so nothing a question over a terminal draws may have one."""
    for name in ("TerminalFrame.swift", "AgentAskView.swift", "AskCards.swift",
                 "LookCards.swift", "LookControls.swift"):
        assert ".keyboardShortcut(" not in _code(PANEL / name), name
    frame = _code(PANEL / "TerminalFrame.swift")
    # One way in, a press, and the terminal lets go first.
    assert frame.count("wantsKeys = true") == 1
    take = frame[frame.index("func takeKeys()"):]
    assert take.index("onLetGo()") < take.index("wantsKeys = true")
    # The key that gave the caret back is not typed at the agent while held.
    typed = _code(PANEL / "KeyMonitor.swift")
    typed = typed[typed.index("func terminalKey("):]
    assert typed.index("stillHandedOver(") < typed.index("TerminalKeys.verdict(")
    # Both claims of the caret ask whether the question has the keys.
    assert _code(PANEL / "TerminalPane.swift").count("askHolds: ") == 2


def test_every_terminal_shows_the_question():
    """An agent's, a Lead's, and one in a window of its own."""
    for name in ("PanelView.swift", "AgentDetailPane.swift", "CommRail.swift",
                 "TerminalWindow.swift"):
        code = _code(PANEL / name)
        call = code[code.index("TerminalPane(agent:"):]
        assert "asks: true" in call[:400], name


def test_an_ended_session_closes_by_the_one_rule():
    # Never straight: a close may finish or move the session's card.
    detail = _code(PANEL / "AgentDetailPane.swift")
    assert "onClose: agent.canClose ? { closer.press(byKey: false) } : nil" in detail
    assert "actions.closeTerminal(" not in detail


def test_the_rows_above_the_output_are_gone():
    pane = _code(PANEL / "TerminalsPane.swift")
    for word in ("projectStrip", "modeSwitch", "projectTab(", "Blankslate("):
        assert word not in pane, word
    assert "terminalsMemory" not in (PANEL / "PanelView.swift").read_text()
    for name in ("TerminalsPane.swift", "ProjectGitPane.swift", "AdhocTerminal.swift"):
        assert not re.search(r"Theme\.(phosphor|dim|faint|bg)|Theme\.mono",
                             (PANEL / name).read_text()), name


def test_a_terminal_window_never_outlives_the_main_one():
    main = _code(PANEL / "main.swift")
    assert main.count("terminalWindows.forceClose()") == 2
    assert "terminalWindows.isVisiblyOnScreen" in main
    window = _code(PANEL / "TerminalWindow.swift")
    assert "isReleasedWhenClosed = false" in window
    # The same client: no second event reader.
    assert "DaemonClient(" not in window
    # Its keys are asked for before any of the main window's rungs.
    keys = _code(PANEL / "KeyMonitor.swift")
    assert keys.index("TerminalWindows.shared.owner(of:") \
        < keys.index("if self.keys.terminalFocused || TerminalFocus.holdsCaret(")


def test_the_pictures_start_no_client():
    pictures = _code(TESTS / "TerminalOutputPictures.swift")
    assert ".start()" not in pictures and "NativeTerminalHost" not in pictures
