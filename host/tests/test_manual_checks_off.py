"""Manual checks are off in every project: the flag is declined without
touching the card, the tool reply is not an error, and checks already on
cards are cleared at startup."""

from pathlib import Path

import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.daemon_board import (BoardVerbsMixin,
                                           MANUAL_CHECKS_OFF_DETAIL)


@pytest.fixture(autouse=True)
def _off(monkeypatch):
    monkeypatch.setattr(BoardVerbsMixin, "MANUAL_CHECKS_TAKEN", False)


def test_the_product_ships_with_manual_checks_off():
    # The conftest fixture patches the class; the module source is the truth.
    import inspect
    from dark_army_daemon import daemon_board
    assert "    MANUAL_CHECKS_TAKEN = False\n" in inspect.getsource(daemon_board)


@pytest.mark.asyncio
async def test_the_flag_is_declined_and_nothing_is_written(tmp_path):
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    card, _ = store.create({"title": "mine", "project": "bob"})
    store.bind_session(card["id"], "s1")
    reply = await daemon._handle_board_manual_request({
        "type": "board_manual_request", "port": 51000,
        "steps": "1. look\nWhy not automated: a screen."})
    assert reply == {"ok": True, "declined": True,
                     "detail": MANUAL_CHECKS_OFF_DETAIL}
    assert not store.get(card["id"]).get("manual_steps")


@pytest.mark.asyncio
async def test_startup_clears_checks_already_on_cards(tmp_path):
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    card, _ = store.create({"title": "mine", "project": "bob"})
    store.bind_session(card["id"], "s1")
    flagged, _ = store.flag_manual(card["id"], "s1", "1. look")
    assert flagged["manual_steps"]
    assert await daemon.drop_manual_checks() == 1
    assert not store.get(card["id"]).get("manual_steps")
    assert await daemon.drop_manual_checks() == 0


def test_the_tool_reply_to_a_decline_is_not_an_error():
    server = cs.ChannelServer.__new__(cs.ChannelServer)
    server.port = 51000
    server.call_daemon = lambda message: {
        "ok": True, "declined": True, "detail": MANUAL_CHECKS_OFF_DETAIL}
    out = server._call_needs_manual_check({"steps": "1. look"})
    assert not out.get("isError")
    assert "nothing was flagged" in str(out)


_ROOT = Path(__file__).resolve().parents[2]
_PACK = _ROOT / "host/dark_army_menubar/agent_pack/template/.claude"


def test_no_instruction_asks_a_run_to_flag():
    """Manual checks are off, so no instruction a run reads asks for a flag
    (15 Dec 2026). Turning checks back on means reverting these too
    (docs/agent-checks.md)."""
    files = [_ROOT / ".claude/skills/buildidea/SKILL.md",
             *sorted((_ROOT / ".claude/skills/buildidea/references").glob("*.md")),
             *sorted((_ROOT / ".claude/agents").glob("*.md")),
             _ROOT / ".claude/skills/autopilot/SKILL.md",
             _PACK / "skills/autopilot/SKILL.md",
             _PACK / "skills/buildidea/references/implement.md",
             *sorted((_PACK / "agents").glob("*.md"))]
    asking = [str(f.relative_to(_ROOT)) for f in files
              if "dark_army_needs_manual_check" in f.read_text()]
    assert asking == []
    for f in (_ROOT / ".claude/skills/buildidea/references/implement-check-file.md",
              _ROOT / ".claude/agents/bc-implementer.md"):
        assert "takes no manual checks" in " ".join(f.read_text().split()), f
    from dark_army_menubar import hooks
    assert "takes no manual checks" in hooks.NOTIFY_SCRIPT
