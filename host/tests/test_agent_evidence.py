"""The agent's own proof on a close: `evidence.md` beside the check, the four
refusals, the hoist out of a card's side folder, the single-writer column and
the card read (`docs/agent-checks.md`).

A store on a temp file, an enrolled temp root and the daemon's own verbs.
"""

from __future__ import annotations

import os

import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon import daemon_board, enrollment, manual_check
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

EVIDENCE = """# The strip fits

- **Card:** Fit the strip
- **Project:** proj
- **Ran at:** 2026-12-06T10:00:00+01:00
- **Driver:** test-harness render
- **Result:** %s

## Checks

1. `swift test --filter DemoShotsTests` - %s - the sheet drew

## Files

- sheet.png
- run.log
"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = os.path.realpath(tmp_path / "proj")
    os.makedirs(root)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {root})
    d = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        yield d, store, root
    finally:
        store.close()


def _card(store, root, session="s1"):
    card, _ = store.create({"title": "Fit the strip", "project": "proj",
                            "root": root})
    store.bind_session(card["id"], session)
    return card


def _evidence(folder, result="passed", files=("sheet.png", "run.log"),
              text=None):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "evidence.md")
    with open(path, "w") as handle:
        handle.write(text or EVIDENCE % (result, result))
    for name in files:
        with open(os.path.join(folder, name), "wb") as handle:
            handle.write(b"bytes of " + name.encode())
    return path


async def _close(d, evidence):
    return await d.close_card_by_session("s1", "done and checked",
                                         evidence=evidence)


@pytest.mark.asyncio
async def test_a_close_with_good_evidence_writes_evidence_path(world):
    d, store, root = world
    card = _card(store, root)
    path = _evidence(os.path.join(root, "manual-check", "2026-12-06-x"))
    done, detail = await _close(d, path)
    assert done is not None, detail
    assert store.get(card["id"])["evidence_path"] == path
    assert store.get(card["id"])["column_name"] == "done"


@pytest.mark.asyncio
async def test_a_close_without_evidence_is_as_it_was(world):
    d, store, root = world
    card = _card(store, root)
    done, _ = await _close(d, "")
    assert done is not None
    assert store.get(card["id"])["evidence_path"] == ""


async def _refused(world, path, words):
    d, store, root = world
    card = store.cards()[0]
    done, detail = await _close(d, path)
    assert done is None and words in detail, detail
    after = store.get(card["id"])
    assert after["column_name"] != "done" and after["evidence_path"] == ""
    assert after["closed_by"] == ""


@pytest.mark.asyncio
async def test_evidence_outside_manual_check_is_refused(world):
    d, store, root = world
    _card(store, root)
    path = _evidence(os.path.join(root, "elsewhere"))
    await _refused(world, path, "manual-check")


@pytest.mark.asyncio
async def test_a_symlinked_evidence_file_is_refused(world, tmp_path):
    d, store, root = world
    _card(store, root)
    real = _evidence(str(tmp_path / "outside"))
    folder = os.path.join(root, "manual-check", "2026-12-06-x")
    os.makedirs(folder)
    link = os.path.join(folder, "evidence.md")
    os.symlink(real, link)
    await _refused(world, link, "manual-check")


@pytest.mark.asyncio
async def test_a_listed_file_that_is_missing_is_refused(world):
    d, store, root = world
    _card(store, root)
    path = _evidence(os.path.join(root, "manual-check", "2026-12-06-x"),
                     files=("sheet.png",))
    await _refused(world, path, "run.log")


@pytest.mark.asyncio
async def test_a_symlinked_listed_file_is_refused(world, tmp_path):
    d, store, root = world
    _card(store, root)
    folder = os.path.join(root, "manual-check", "2026-12-06-x")
    path = _evidence(folder, files=("sheet.png",))
    os.symlink(str(tmp_path / "board.db"), os.path.join(folder, "run.log"))
    await _refused(world, path, "run.log")


@pytest.mark.asyncio
async def test_failing_evidence_never_closes_a_card(world):
    d, store, root = world
    _card(store, root)
    path = _evidence(os.path.join(root, "manual-check", "2026-12-06-x"),
                     result="failed")
    await _refused(world, path, "failed")


@pytest.mark.asyncio
async def test_malformed_evidence_is_refused_with_the_command(world):
    d, store, root = world
    _card(store, root)
    path = _evidence(os.path.join(root, "manual-check", "2026-12-06-x"),
                     text="# nothing\n")
    await _refused(world, path, "manual_check.py --evidence")


@pytest.mark.asyncio
async def test_a_side_folder_evidence_is_hoisted_with_its_files(world):
    d, store, root = world
    side = os.path.join(root, ".worktrees", "c1")
    # The card works in its own folder: its root is the worktree.
    side_card = _card(store, side)
    path = _evidence(os.path.join(side, "manual-check", "2026-12-06-x"))
    done, detail = await _close(d, path)
    assert done is not None, detail
    kept = store.get(side_card["id"])["evidence_path"]
    assert kept == os.path.join(root, "manual-check", "2026-12-06-x",
                                "evidence.md")
    for name in ("evidence.md", "sheet.png", "run.log"):
        assert os.path.isfile(os.path.join(os.path.dirname(kept), name))


@pytest.mark.asyncio
async def test_another_cards_evidence_is_refused(world):
    d, store, root = world
    _card(store, root)
    path = _evidence(os.path.join(root, "manual-check", "2026-12-06-x"),
                     text=(EVIDENCE % ("passed", "passed")).replace(
                         "Fit the strip", "Some other card"))
    await _refused(world, path, "does not match this card's title")


@pytest.mark.asyncio
async def test_the_card_line_is_compared_after_collapsing_whitespace(world):
    d, store, root = world
    card = _card(store, root)
    path = _evidence(os.path.join(root, "manual-check", "2026-12-06-x"),
                     text=(EVIDENCE % ("passed", "passed")).replace(
                         "Fit the strip", "  Fit   the strip "))
    done, detail = await _close(d, path)
    assert done is not None, detail


@pytest.mark.asyncio
async def test_a_stray_result_above_the_title_cannot_hide_a_failure(world):
    d, store, root = world
    _card(store, root)
    text = "- **Result:** passed\n\n" + EVIDENCE % ("failed", "failed")
    path = _evidence(os.path.join(root, "manual-check", "2026-12-06-x"),
                     text=text)
    await _refused(world, path, "failed")


def test_a_hoist_refuses_a_symlinked_destination_and_folder(tmp_path):
    source = tmp_path / "a"
    target = tmp_path / "b"
    elsewhere = tmp_path / "e"
    for folder in (source, target, elsewhere):
        folder.mkdir()
    (source / "sheet.png").write_bytes(b"new")
    os.symlink(str(elsewhere / "x"), str(target / "sheet.png"))
    hoist = daemon_board.BoardVerbsMixin._evidence_hoist
    assert hoist(str(source), str(target), ["sheet.png"])
    assert not (elsewhere / "x").exists()
    linked = tmp_path / "link"
    os.symlink(str(elsewhere), str(linked))
    assert hoist(str(source), str(linked), ["sheet.png"])
    assert list(elsewhere.iterdir()) == []


def test_a_hoist_leaves_no_temporary_file_and_fixed_tmp_is_never_followed(
        tmp_path):
    source = tmp_path / "a"
    target = tmp_path / "b"
    elsewhere = tmp_path / "x"
    for folder in (source, target):
        folder.mkdir()
    (source / "sheet.png").write_bytes(b"new")
    os.symlink(str(elsewhere), str(target / "sheet.png.tmp"))
    assert daemon_board.BoardVerbsMixin._evidence_hoist(
        str(source), str(target), ["sheet.png"]) == ""
    assert not elsewhere.exists()
    assert sorted(p.name for p in target.iterdir()) == [
        "sheet.png", "sheet.png.tmp"]


def test_a_hoist_never_overwrites_different_bytes(tmp_path):
    source = tmp_path / "a"
    target = tmp_path / "b"
    source.mkdir()
    target.mkdir()
    (source / "sheet.png").write_bytes(b"new")
    (target / "sheet.png").write_bytes(b"old")
    detail = daemon_board.BoardVerbsMixin._evidence_hoist(
        str(source), str(target), ["sheet.png"])
    assert "different" in detail
    assert (target / "sheet.png").read_bytes() == b"old"
    (target / "sheet.png").write_bytes(b"new")
    assert daemon_board.BoardVerbsMixin._evidence_hoist(
        str(source), str(target), ["sheet.png"]) == ""


def test_the_column_is_single_writer_and_cleared_when_a_card_leaves_done(
        world):
    d, store, root = world
    from dark_army_daemon import board
    assert board.SINGLE_WRITER["evidence_path"] == "declare_done"
    assert "evidence_path" in board.REVISED_COLUMNS
    assert "evidence_path" not in BoardStore._WRITABLE
    card = _card(store, root)
    store.declare_done(card["id"], "s1", "ok", "/x/manual-check/d/evidence.md")
    assert store.get(card["id"])["evidence_path"]
    store.update(card["id"], {"column_name": "backlog"})
    assert store.get(card["id"])["evidence_path"] == ""


@pytest.mark.asyncio
async def test_the_card_read_carries_evidence_on_both_shapes(world):
    d, store, root = world
    card = _card(store, root)
    folder = os.path.join(root, "manual-check", "2026-12-06-x")
    path = _evidence(folder)
    os.remove(os.path.join(folder, "run.log"))  # listed, now missing
    store.declare_done(card["id"], "s1", "ok", path)
    api = ApiServer(d)
    for with_plan in (False, True):
        report = api._card_collect(card["id"], with_plan=with_plan)
        evidence = report["evidence"]
        assert evidence["available"] is True and evidence["path"] == path
        assert [f["name"] for f in evidence["files"]] == ["sheet.png"]
        assert len(evidence["text"].encode()) <= manual_check.MAX_CHECK_BYTES
    os.remove(path)
    gone = api._card_collect(card["id"], with_plan=False)["evidence"]
    assert gone["available"] is False and gone["reason"]
    none = _card(store, root, "s2")
    assert api._card_collect(none["id"], with_plan=False)["evidence"][
        "available"] is False


def test_the_channel_close_message_carries_evidence_only_when_given():
    assert "evidence" in cs.CLOSE_TOOL["inputSchema"]["properties"]
