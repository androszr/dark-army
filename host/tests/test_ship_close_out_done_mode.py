"""`close-out.sh --done`: a finished implement run closes its own tab.

The person asked on 18 Dec 2026: a card that closed to Done left its terminal
asleep until somebody closed it by hand. The run's work is on the card (note,
evidence, commit), so the tab closes itself — decided off Dark Army's own
board: at least one card names this session as its run and every such card is
in Done. A refused close, or a batch with a card still open, stays open.
"""
import json
import os

import pytest

from tests.test_ship_close_out import (  # noqa: F401  (fixtures used by name)
    CODEX_ID, CODEX_SID, SESSION_ID, _EVERY_REPLY, _Stub, _codex_rows, _run,
    home, script,
)

DONE = ("--done",)


def _state(sid, rows, columns, per=(), **extra):
    cards = [{"id": f"c{i}", "column_name": col, "session_id": sid, **extra,
              **(per[i] if per else {})}
             for i, col in enumerate(columns)]
    cards.append({"id": "other", "column_name": "in_progress",
                  "session_id": "someone-else"})
    return json.dumps({"agents": rows, "board": {"cards": cards}}).encode()


def _case(provider, columns, **extra):
    if provider == "claude":
        rows = {"running": [{"session_id": SESSION_ID, "pid": os.getpid()}]}
        return {}, _state(SESSION_ID, rows, columns, **extra), "close_terminal", SESSION_ID
    if provider == "grok":
        return ({"GROK_SESSION_ID": "grok-sess-1"},
                _state("grok-sess-1", {"running": []}, columns),
                "close_terminal", "grok-sess-1")
    return ({"CODEX_THREAD_ID": CODEX_ID},
            _state(CODEX_SID, _codex_rows(can_close=True), columns),
            "close_refinement_terminal", CODEX_SID)


def _go(script, home, provider, columns, **extra):
    env, raw, action, sid = _case(provider, columns, **extra)
    stub = _Stub(dict(_EVERY_REPLY), raw_state=raw)
    try:
        result = _run(script, home, stub.port, env, args=DONE)
    finally:
        stub.close()
    return result, stub, action, sid


@pytest.mark.parametrize("provider", ["claude", "grok", "codex"])
def test_a_run_whose_card_is_done_closes_its_own_tab(script, home, provider):
    result, stub, action, sid = _go(script, home, provider, ["done"])
    assert result.returncode == 0
    assert stub.actions == [action]
    assert stub.session_ids == [sid]
    assert result.stdout.strip() == "close-out: closed the terminal."


def test_a_batch_closes_only_when_every_card_is_done(script, home):
    result, stub, action, _sid = _go(script, home, "claude", ["done", "done"])
    assert stub.actions == [action]
    result, stub, _action, _sid = _go(script, home, "claude",
                                      ["done", "in_progress"])
    assert stub.actions == []
    assert "terminal left open" in result.stdout
    # A parked card never hides another card that keeps its place.
    result, stub, _action, _sid = _go(
        script, home, "claude", ["in_progress", "in_progress"], per=[
            {"decision_question": "Is it there?", "work_active": True},
            {"work_active": True}])
    assert "keeps its run place" in result.stdout


@pytest.mark.parametrize("columns,extra,says", [
    (["in_progress"], {"work_active": True}, "keeps its run place"),
    (["backlog"], {"decision_question": "Is it there?",
                       "decision_answer": ""}, "holds no run place"),
    ([], {}, "this session's card is not in Done."),
])
def test_a_run_whose_card_is_not_done_stays_open(script, home, columns, extra,
                                                 says):
    result, stub, _action, _sid = _go(script, home, "claude", columns, **extra)
    assert result.returncode == 0
    assert stub.actions == []
    assert result.stdout.startswith("close-out: terminal left open")
    assert says in result.stdout


def test_an_installed_copy_without_the_done_marker_is_not_handed_the_job(
        script, home):
    """An installed helper from before `--done` would call it unknown."""
    old = home / ".dark-army" / "dark-army-close-out"
    old.write_text("#!/bin/bash\n# close-out-contract: leaves-open\n"
                   "# close-out-mode: plan\necho old-helper\n")
    old.chmod(0o755)
    env, raw, action, _sid = _case("claude", ["done"])
    stub = _Stub(dict(_EVERY_REPLY), raw_state=raw)
    try:
        result = _run(script, home, stub.port, env, args=DONE)
    finally:
        stub.close()
    assert "old-helper" not in result.stdout
    assert stub.actions == [action]


def test_the_implement_references_end_on_the_done_close():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    pack = root / "host/dark_army_menubar/agent_pack/template/.claude/skills/buildidea/references"
    for ref in (root / ".claude/skills/buildidea/references/implement.md",
                root / ".claude/skills/buildidea/references/implement-batch.md",
                pack / "implement.md"):
        text = " ".join(ref.read_text().split())
        assert "close-out.sh --done" in text, ref
        assert "very last act" in text, ref
        assert "the terminal stays open" not in text, ref
