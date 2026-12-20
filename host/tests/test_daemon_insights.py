"""`InsightsMixin`: the daemon half of History's insights, against a real
board file and a real throwaway git repository."""
from __future__ import annotations

import asyncio
import subprocess
import time
from pathlib import Path

import pytest

from dark_army_daemon import daemon_board, daemon_insights
from dark_army_daemon.board import BoardStore


class _Daemon(daemon_insights.InsightsMixin):
    _board_call = daemon_board.BoardVerbsMixin._board_call

    def __init__(self, board):
        self._board = board
        self._history = None


def _git(root: Path, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.email=a@b.c", "-c", "user.name=t",
                    *args], check=True, capture_output=True)


@pytest.fixture
def board(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    yield store
    store.close()


def _finished_cards(board, n, now):
    for i in range(n):
        cid = f"c{i}"
        board._conn.execute(
            "INSERT INTO lifecycle_cards(card_id, root, title, tracking_since) "
            "VALUES (?,?,?,?)", (cid, "/p", f"t{i}", 0.0))
        end = now - 3600 * (i + 1)
        board._conn.execute(
            "INSERT INTO lifecycle_attempts(card_id, started_at, ended_at, disposition, "
            "session_id) VALUES (?,?,?,?,?)", (cid, end - 900, end, "completed", f"s{i}"))
        board._conn.execute(
            "INSERT INTO lifecycle_spans(card_id, utc_start, utc_end, category, cause) "
            "VALUES (?,?,?,?,?)", (cid, end - 900, end, "execution", ""))


def test_the_report_is_composed_from_the_real_ledger_and_memoised(board, monkeypatch):
    monkeypatch.setattr(daemon_insights.enrollment, "enrolled_roots", lambda: set())
    now = time.time()
    _finished_cards(board, 4, now)

    async def run():
        daemon = _Daemon(board)
        first = await daemon.insights_report("7d", "", [])
        again = await daemon.insights_report("7d", "", [])
        return first, again

    first, again = asyncio.run(run())
    assert first["available"] is True and first["range"] == "7d"
    assert first["sub"].endswith("4 cards finished their run")
    assert first["figures"][0]["value_text"] == "15 min"
    assert again is first, "the second ask inside 30 s is the memo"


def test_an_unknown_range_and_a_shut_board_answer_unavailable(board):
    async def run():
        assert (await _Daemon(board).insights_report("5y"))["available"] is False
        return await _Daemon(None).insights_report("7d")

    out = asyncio.run(run())
    assert out["available"] is False and out["reason"]


def test_releases_come_from_tags_else_from_release_commits(tmp_path):
    repo = tmp_path / "proj"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a").write_text("1")
    _git(repo, "add", "a")
    _git(repo, "commit", "-q", "-m", "Release 0.7.0: finished runs close their own tab")
    (repo / "a").write_text("2")
    _git(repo, "commit", "-q", "-am", "an ordinary change")
    rows = _Daemon._insight_release_rows(repo)
    assert [r["label"] for r in rows] == ["Release 0.7.0: finished runs close their own tab"]
    assert rows[0]["project"] == "proj"
    _git(repo, "tag", "v0.8.0")
    rows = _Daemon._insight_release_rows(repo)
    assert [r["label"] for r in rows] == ["v0.8.0"]


def test_a_missing_project_gives_no_markers(tmp_path):
    assert _Daemon(None)._insight_releases_sync([str(tmp_path / "nope")]) == []
