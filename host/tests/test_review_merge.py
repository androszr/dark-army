"""Review & merge on a Done card (`docs/card-worktrees.md`, *Review & merge*).

Built on `test_merge_card.py`'s seams: a real `BoardStore` on a temp file, a
real git repository, `dispatch.spawn_local` stubbed. The terminal close is a stub
that records the session it was asked to close.
"""

from __future__ import annotations

import os
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (dispatch, git_fingerprint, merges, origin,
                              terminal_title)
from dark_army_daemon.api_server import ApiServer
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    STEPS, _check_text, _done_card, _git, _rev, _settle,
    _stub_spawn, _template_repo, daemon, repo)

#: A complete two-way answer: the verdict, the pull-request rubric under it
#: and the account (a SHIP without the rubric merges nothing).
_RUBRIC = ("Intent: the card does the thing\n"
           "Door: two-way\n"
           "Cleanup: none\n"
           "System recap: the board\n"
           "Risk: low\n")
_SHIP = "VERDICT: SHIP\n" + _RUBRIC + "\nFixed two findings; tests pass."
_SHIP_ONE_WAY = _SHIP.replace("Door: two-way", "Door: one-way")


def _stub_close(d, monkeypatch):
    closed: list = []

    async def close(session_id, **kw):
        closed.append(session_id)
        return True, ""

    monkeypatch.setattr(d, "close_session_terminal", close)
    return closed


async def _open_check_card(d, store, repo, *, status="open"):
    """A Done card whose hand-check is still open (steps flagged)."""
    card = await _done_card(d, store, repo, check=False)
    target = os.path.join(repo, "manual-check", "2026-11-15-open")
    os.makedirs(target, exist_ok=True)
    path = os.path.realpath(os.path.join(target, "check.md"))
    with open(path, "w") as handle:
        handle.write(_check_text(status))
    store.update(card["id"], {"column_name": "in_progress"}, bump=False)
    store.bind_session(card["id"], "s1")
    got, detail = store.flag_manual(card["id"], "s1", STEPS, path)
    assert got is not None, detail
    store.update(card["id"], {"column_name": "done", "link_state": "ended"},
                 bump=False)
    return store.get(card["id"]), path


@pytest.mark.asyncio
async def test_offered_with_open_steps_but_not_for_merge(daemon, repo):
    d, store = daemon
    card, _path = await _open_check_card(d, store, repo)
    assert d._merge_gate_sync(card, busy=False)[0] == merges.MANUAL_OPEN_REFUSAL
    assert d._merge_gate_sync(card, busy=False, open_ok=True)[0] == ""
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(card), {})
    assert snap["review_merge_offered"] is True
    assert snap["merge_offered"] is False
    assert "review_merge_running" not in snap


@pytest.mark.asyncio
async def test_a_failed_check_file_refuses_even_with_open_steps_allowed(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card, path = await _open_check_card(d, store, repo, status="failed")
    assert d._merge_gate_sync(card, busy=False, open_ok=True)[0] \
        == merges.MANUAL_FAILED_REFUSAL
    ok, detail = await d.review_merge_card(card["id"])
    assert (ok, detail) == (False, merges.MANUAL_FAILED_REFUSAL)
    assert opened == []
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(card), {})
    assert snap["review_merge_offered"] is False


@pytest.mark.asyncio
async def test_the_press_records_unchecked_spawns_and_names_the_orders(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card, path = await _open_check_card(d, store, repo)
    tip = _rev(repo, card["worktree_branch"])
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    with open(path) as handle:
        text = handle.read()
    assert "Status:** unchecked" in text
    assert merges.REVIEW_MERGE_UNCHECKED_NOTE in text
    assert "Status:** passed" not in text
    assert store.get(card["id"])["manual_steps"] == ""
    assert len(opened) == 1
    spawn = opened[0]
    assert spawn["kw"]["cwd"] == card["worktree_path"]
    assert spawn["kw"]["stamp"].startswith("card-review-merge|")
    assert spawn["name"] == "review+merge: do the thing"[:40]
    assert spawn["argv"][0] == "/bin/claude"
    prompt = spawn["argv"][-1]
    assert prompt.startswith(dispatch.REVIEW_MERGE_PREAMBLE.strip())
    assert f"/review {card['worktree_branch']}" in prompt
    assert "BLOCK and FIX" in prompt
    assert "VERDICT: SHIP" in prompt and "VERDICT: STOP" in prompt
    assert dispatch.CONSULT_ANSWER_TOOL in prompt
    assert "never merge into main" in prompt
    assert "never push, tag, install, release or delete a branch" in prompt
    # A missing package set is restored from the lockfile, never left as a
    # reason the tests could not run, and never changed.
    assert "--frozen-lockfile" in prompt
    assert "adding, removing or upgrading a package is not" in prompt
    assert "not restoring the locked packages the tests need" in prompt
    assert prompt.rstrip().endswith("bob-tldr or bob-actions blocks.")
    # A project with no `review` skill gets the review written out, and no
    # STOP for having no tests; the joined and read-only reviews likewise.
    plain = dict(card, skill_missing=True)
    written = [
        dispatch.review_merge_prompt(plain, branch="card/x", trunk="master",
                                     worktree=str(repo)),
        dispatch.review_prompt(plain, branch="card/x", trunk="master",
                               worktree=str(repo)),
        dispatch.review_batch_prompt([], branch="batch/x", trunk="master",
                                     worktree=str(repo), skill_missing=True)]
    every = "\n".join(written)
    # Each review reads the new tests first, packed or not.
    assert every.count(dispatch.NEW_TESTS_ORDERS) == 3
    assert prompt.count(dispatch.NEW_TESTS_ORDERS) == 1
    assert every.count("against master (`git diff master...HEAD`)") == 3
    assert "/review " not in every and "SKILL.md" not in every
    assert "no tests is no reason to STOP" in written[0]
    entry = d._consults[card["id"]]
    assert entry["purpose"] == "review_merge" and entry["tip"] == tip
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert snap["review_running"] is True
    assert snap["review_merge_running"] is True
    # No session bound yet: nothing to jump to.
    assert "review_session_id" not in snap
    entry["session_id"] = "rev-1"
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert snap["review_session_id"] == "rev-1"
    entry["session_id"] = ""
    # Busy rungs: merge, Run review and a second press all wait.
    assert (await d.merge_card(card["id"]))[1] == merges.REVIEW_RUNNING_REFUSAL
    assert (await d.run_card_review(card["id"]))[1] \
        == merges.REVIEW_RUNNING_REFUSAL
    assert (await d.review_merge_card(card["id"]))[1] \
        == merges.REVIEW_RUNNING_REFUSAL
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_with_no_check_file_the_press_clears_the_steps(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo, check=False)
    store.update(card["id"], {"column_name": "in_progress"}, bump=False)
    store.bind_session(card["id"], "s1")
    store.flag_manual(card["id"], "s1", STEPS, "")
    store.update(card["id"], {"column_name": "done", "link_state": "ended"},
                 bump=False)
    assert store.get(card["id"])["manual_steps"]
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    assert store.get(card["id"])["manual_steps"] == ""


@pytest.mark.asyncio
async def test_ship_arms_the_pending_merge_with_the_fresh_tip_and_closes(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    ok, _ = await d.review_merge_card(card["id"])
    assert ok
    old_tip = d._consults[card["id"]]["tip"]
    d._consults[card["id"]]["session_id"] = "rm-1"
    started = d._consults[card["id"]]["review_since"] = time.time() - 1200
    # The helper committed a fix before answering.
    wt = card["worktree_path"]
    with open(os.path.join(wt, "fix.txt"), "w") as fh:
        fh.write("fixed\n")
    _git(wt, "add", ".")
    _git(wt, "commit", "-q", "-m", "fix a finding")
    new_tip = _rev(repo, card["worktree_branch"])
    assert new_tip != old_tip
    _, detail = await d.answer_card_by_session("rm-1", _SHIP)
    assert detail == "answered"
    row = store.get(card["id"])
    assert row["review_verdict"] == "ship" and row["review_tip"] == new_tip
    pending = d._review_merge_pending[card["id"]]
    assert pending["tip"] == new_tip and pending["session_id"] == "rm-1"
    assert closed == ["rm-1"]
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(row), {})
    assert snap["review_merge_running"] is True
    assert snap["merge_line"] == merges.REVIEW_MERGE_WAITING_LINE
    # A second press is refused while the merge waits.
    assert (await d.review_merge_card(card["id"]))[1] \
        == merges.REVIEW_MERGE_PENDING_REFUSAL
    # The press's first start travels to the merge: the Flow view's clock.
    assert pending["review_since"] == started
    monkeypatch.setattr(d, "_merge_card_task", AsyncMock())
    await d._flush_review_merge_pending()
    assert d._merging[card["id"]]["review_since"] == started


@pytest.mark.asyncio
async def test_stop_arms_nothing(daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    ok, _ = await d.review_merge_card(card["id"])
    assert ok
    d._consults[card["id"]]["session_id"] = "rm-2"
    d._session_states["rm-2"] = {"state": "working", "last_event": 0,
                                 "prompted": True}
    stop = {"event": "add", "hook": "Stop", "session_id": "rm-2",
            "message": "Waiting for input"}
    assert d._card_verdict("rm-2", stop) == ("", False)
    await d.answer_card_by_session("rm-2", "VERDICT: STOP — it is unsafe\n\nx")
    # Its verdict is on the card, so its own terminal asks nobody ...
    assert d._card_verdict("rm-2", stop) == ("", True)
    # ... unless that turn asks something too, or its reminder follows one.
    assert d._card_verdict("rm-2", dict(stop, asks_person=True)) == ("", False)
    # The staff rows' stricter verdict is not an ordinary session's.
    assert d._card_verdict("rm-2", dict(stop, asks_person=True,
                                        asks_outright=False)) == ("", False)
    assert d._card_verdict("rm-2", dict(stop, hook="Notification")) == ("", False)
    assert d._card_verdict("rm-2", stop) == ("", True)
    # A machine's line does not change that, and typing to it does.
    typed = {"event": "dismiss", "hook": "UserPromptSubmit",
             "session_id": "rm-2"}
    await d._handle_message(dict(typed, machine_prompt=True))
    assert d._card_verdict("rm-2", stop) == ("", True)
    await d._handle_message(typed)
    assert d._card_verdict("rm-2", stop) == ("", False)
    assert d._review_merge_pending == {}
    assert closed == []
    assert store.get(card["id"])["review_verdict"] == "stop"
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert "review_merge_running" not in snap
    assert "limits_stop" not in snap

    def read():
        return d._decorate_card_for_snapshot(
            d._trim_card_for_snapshot(store.get(card["id"])), {})

    branch = card["worktree_branch"]
    await d._review_merge_from_answer(card["id"], {}, (
        f"VERDICT: STOP \u2014 the test limit\n{_RUBRIC}\n{merges.STOP_CAUSE}\n"
        f"host +3 tests +0.42 s on {branch} as {'a' * 64} because it guards"))
    assert '"limits"' in store.get(card["id"])["review_rubric"]
    assert d._review_merge_pending == {} and closed == []
    assert store.get(card["id"])["column_name"] == "done"
    snap = read()
    assert snap["limits_stop"] == "refused" and "review_rubric" not in snap
    d._needs_you_drifted(store.cards(), active=set())
    assert git_fingerprint.branch_tip(repo, branch) == _rev(repo, branch)
    _git(card["worktree_path"], "commit", "-q", "--allow-empty", "-m", "more")
    assert read()["limits_stop"] == "changed"
    assert d._needs_you_drifted(store.cards(), active=set()) is True
    assert d._needs_you_drifted(store.cards(), active=set()) is False
    _git(repo, "pack-refs", "--all")
    assert git_fingerprint.branch_tip(repo, branch) == _rev(repo, branch)

    def prompt():
        return dispatch.review_merge_prompt(
            card, branch=branch, trunk="main", worktree=str(tmp_path))

    d._consults.clear()                    # the first reviewer is done
    d._review_attempts.clear()             # and its cooldown over
    ok, detail = await d._spawn_review_merge_locked(card["id"])
    assert ok, detail
    assert merges.TEST_LIMIT_AGAIN_ORDERS in opened[-1]["argv"][-1]
    assert "ask-raise" not in opened[-1]["argv"][-1] + merges.TEST_LIMIT_ORDERS
    d._consults.clear()
    d._review_attempts.clear()
    d._drop_hold(card["id"])
    # A yes given after the stop: its raise is a commit, so this is `changed`.
    assert read()["limits_stop"] == "changed"
    monkeypatch.setattr(d, "_limits_yes", lambda cid: cid == card["id"])
    ok, detail = await d._spawn_review_merge_locked(card["id"])
    assert ok, detail
    assert merges.TEST_LIMIT_AGAIN_ORDERS not in opened[-1]["argv"][-1]
    assert merges.STOP_CAUSE not in prompt()
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "suite_budget.py").write_text("")
    assert merges.STOP_CAUSE in prompt() and "ask-raise" not in prompt()


async def _armed(d, store, repo, monkeypatch):
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    await d.review_merge_card(card["id"])
    d._consults[card["id"]]["session_id"] = "rm-3"
    await d.answer_card_by_session("rm-3", _SHIP)
    assert card["id"] in d._review_merge_pending
    return card


def _lead_tab(d, path, monkeypatch, sid="lead-1", state="idle"):
    """A Lead's tab standing in `path`, Bravo, its turn in hook `state`."""
    term = SimpleNamespace(exited=False, session_id=sid)
    monkeypatch.setattr(d._pty, "get",
                        lambda h: term if h == "h-lead" else None)
    d._mission = {"handle": "h-lead", "session_id": sid}
    d._nicknames_shown = {sid: "Bravo"}
    d._session_states[sid] = {"state": state, "cwd": path}
    d._agents_snapshot_cache = {"sleeping": [{"session_id": sid,
                                              "cwd": path}]}


@pytest.mark.asyncio
async def test_a_resting_lead_in_the_folder_does_not_hold_the_merge(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    cid, path = card["id"], card["worktree_path"]
    tip = d._review_merge_pending[cid]["tip"]
    # The folder's release is already queued behind whoever stands in it.
    d._worktree_release_queue = [cid]
    calls: list = []
    real = d.merge_card

    async def spy(card_id, expected_tip=None):
        calls.append((card_id, expected_tip))
        return await real(card_id, expected_tip=expected_tip)

    monkeypatch.setattr(d, "merge_card", spy)
    _lead_tab(d, path, monkeypatch, state="working")
    await d._flush_review_merge_pending()
    assert calls == [] and cid in d._review_merge_pending
    line = d._merge_line(store.get(cid))
    assert "Bravo (Lead Agents) has left the card's folder" in line
    assert "reviewer" not in line.split("merging once")[1]
    d._session_states["lead-1"]["state"] = "idle"
    assert d._finished_card_sessions_sync(store.get(cid)) == []
    assert d._merge_gate_sync(store.get(cid), landing_ok=True)[0] == ""
    await d._flush_review_merge_pending()
    await _settle(d)
    assert calls == [(cid, tip)]
    assert cid not in d._review_merge_pending
    assert store.get(cid)["merge_state"] == "merged"
    assert os.path.isdir(path)
    await d._flush_review_merge_pending()
    assert len(calls) == 1
    # The Lead steps out: the folder goes.
    d._agents_snapshot_cache = {}
    await d._maybe_release_worktree({"id": cid})
    assert not os.path.isdir(path)


@pytest.mark.asyncio
async def test_the_pending_merge_drops_when_the_card_left_done(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    entry = dict(d._review_merge_pending[card["id"]])
    store.update(card["id"], {"column_name": "backlog"})
    await d._flush_review_merge_pending()
    assert d._review_merge_pending == {}
    assert store.get(card["id"])["merge_state"] == ""
    # Back in Done with the SHIP armed, then the branch moves: it drops too.
    store.update(card["id"], {"column_name": "done"}, bump=False)
    d._review_merge_pending = {card["id"]: entry}
    wt = card["worktree_path"]
    with open(os.path.join(wt, "late.txt"), "w") as fh:
        fh.write("late\n")
    _git(wt, "add", ".")
    _git(wt, "commit", "-q", "-m", "late")
    await d._flush_review_merge_pending()
    assert d._review_merge_pending == {}
    row = store.get(card["id"])
    assert row["merge_state"] == "blocked"
    assert row["merge_note"] == merges.REVIEW_MERGE_TIP_MOVED_NOTE


def _timed_out(d, cid):
    entry = dict(d._review_merge_pending[cid])
    entry["since"] = time.time() - merges.REVIEW_MERGE_WAIT_SECONDS - 5
    d._review_merge_pending = {cid: entry}


def _events(d, monkeypatch):
    sent: list = []
    monkeypatch.setattr(d.analytics(), "track",
                        lambda e, p=None, **kw: sent.append((e, p)))
    return sent


@pytest.mark.asyncio
async def test_the_stop_blames_the_reviewer_when_it_is_the_reviewer(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    sent = _events(d, monkeypatch)
    d._agents_snapshot_cache = {"running": [
        {"session_id": "rm-3", "cwd": card["worktree_path"]}]}
    _timed_out(d, card["id"])
    await d._flush_review_merge_pending()
    assert d._review_merge_pending == {}
    row = store.get(card["id"])
    assert row["merge_state"] == "blocked"
    assert row["merge_note"] == merges.REVIEW_MERGE_TIMEOUT_NOTE
    assert "close it and press MERGE" in row["merge_note"]
    assert [p for e, p in sent if e == "merge_wait_timed_out"] == [
        {"holder": "reviewer", "joined": False}]


@pytest.mark.asyncio
async def test_the_stop_names_the_building_session(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    sent = _events(d, monkeypatch)
    store.update(card["id"], {"session_id": "own-1"}, bump=False)
    d._agents_snapshot_cache = {"sleeping": [
        {"session_id": "own-1", "cwd": card["worktree_path"],
         "nickname": "Rook"}]}
    _timed_out(d, card["id"])
    await d._flush_review_merge_pending()
    note = store.get(card["id"])["merge_note"]
    assert "Rook, which built this card" in note
    assert "reviewer" not in note
    assert [p for e, p in sent if e == "merge_wait_timed_out"] == [
        {"holder": "builder", "joined": False}]


def test_origin_and_title_know_the_new_press():
    assert "card-review-merge" in origin.KINDS
    assert origin.stamp("card-review-merge", "abc").startswith(
        "card-review-merge|")
    assert terminal_title.ORIGIN_PREFIX["card-review-merge"] \
        == "review+merge: "
    assert "to review and merge" in origin._VERBS["card-review-merge"]


def test_the_action_is_on_every_list_and_routes():
    verb = "board_review_merge"
    assert ApiServer._MERGE_PRESSES["review_merge"] == "review_merge_card"
    assert ApiServer.BOARD_ACTIONS.count(verb) == 1
    assert ApiServer.LAN_ACTIONS.count(verb) == 1
    assert ApiServer.REMOTE_ACTIONS.count(verb) == 1
    assert verb in ApiServer._LAN_BOARD


def _snap(d, store, cid):
    return d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(cid)), {})


@pytest.mark.asyncio
async def test_a_refused_spawn_does_not_record_the_check_unchecked(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)

    async def refuse(spawn_root, argv, name, **kw):
        return False, "no terminal", None

    monkeypatch.setattr(dispatch, "spawn_local", refuse)
    card, path = await _open_check_card(d, store, repo)
    ok, detail = await d.review_merge_card(card["id"])
    assert (ok, detail) == (False, "no terminal")
    assert merges.REVIEW_MERGE_UNCHECKED_NOTE not in open(path).read()
    assert store.get(card["id"])["manual_steps"] != ""
    assert card["id"] not in d._consults


@pytest.mark.asyncio
async def test_a_settle_refusal_after_the_spawn_keeps_the_check_open_in_words(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card, _path = await _open_check_card(d, store, repo)

    async def refuse(path):
        return False, "The check file changed under you."

    monkeypatch.setattr(d, "_record_unchecked_for_merge", refuse)
    ok, detail = await d.review_merge_card(card["id"])
    # The helper is running, so the press is ok; nothing is closed or cleared.
    assert ok and "The check file changed under you." in detail
    assert len(opened) == 1 and card["id"] in d._consults
    row = store.get(card["id"])
    assert row["manual_steps"] != ""
    assert "The check file changed under you." in row["merge_note"]


@pytest.mark.asyncio
async def test_only_the_place_refusal_falls_back_to_clearing_the_steps(
        daemon, repo, monkeypatch):
    from dark_army_daemon import board
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card, _path = await _open_check_card(d, store, repo)

    async def outside(path, status, note=""):
        return False, board.MANUAL_CHECK_PLACE_REFUSAL

    monkeypatch.setattr(d, "record_manual_outcome", outside)
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    assert store.get(card["id"])["manual_steps"] == ""


@pytest.mark.asyncio
async def test_the_flush_drops_silently_when_already_merged_or_merging(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    cid = card["id"]
    monkeypatch.setattr(d, "_session_inside", lambda p: False)
    # A person's own merge is under way.
    d._merging = {cid: {"root": card["root"], "since": time.time(),
                        "token": "t"}}
    await d._flush_review_merge_pending()
    assert d._review_merge_pending == {}
    assert store.get(cid)["merge_state"] == ""
    assert store.get(cid)["merge_note"] == ""
    d._merging = {}
    # Merged meanwhile: nothing is written over it.
    d._review_merge_pending = {cid: {"tip": "a" * 40, "session_id": "",
                                     "since": time.time()}}
    store.record_merge(cid, "merged", "Merged by hand.")
    await d._flush_review_merge_pending()
    assert d._review_merge_pending == {}
    row = store.get(cid)
    assert row["merge_state"] == "merged" and row["merge_note"] == "Merged by hand."


@pytest.mark.asyncio
async def test_stop_never_overwrites_a_merged_state(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    store.record_merge(card["id"], "merged", "Merged.")
    await d._review_merge_stop(card["id"], "late stop")
    assert d._review_merge_pending == {}
    row = store.get(card["id"])
    assert row["merge_state"] == "merged" and row["merge_note"] == "Merged."


@pytest.mark.asyncio
async def test_merge_and_the_batch_refuse_while_a_review_merge_waits(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    cid = card["id"]
    monkeypatch.setattr(d, "_session_inside", lambda p: False)
    tip = d._review_merge_pending[cid]["tip"]
    assert (await d.merge_card(cid))[1] == merges.REVIEW_MERGE_PENDING_REFUSAL
    ok, detail = await d.merge_cards([(cid, tip)])
    assert merges.REVIEW_MERGE_PENDING_REFUSAL in detail
    assert store.get(cid)["merge_state"] == ""
    snap = _snap(d, store, cid)
    assert snap["merge_offered"] is False
    assert snap["review_merge_offered"] is False
    assert d._review_merge_pending[cid]["tip"] == tip


@pytest.mark.asyncio
async def test_an_unreadable_tip_keeps_waiting_until_the_limit(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _armed(d, store, repo, monkeypatch)
    cid = card["id"]
    monkeypatch.setattr(d, "_session_inside", lambda p: False)

    async def unreadable(root, ref):
        return ""

    monkeypatch.setattr(d, "_merge_tip", unreadable)
    await d._flush_review_merge_pending()
    assert cid in d._review_merge_pending
    assert store.get(cid)["merge_state"] == ""
    entry = dict(d._review_merge_pending[cid])
    entry["since"] = time.time() - merges.REVIEW_MERGE_WAIT_SECONDS - 5
    d._review_merge_pending = {cid: entry}
    await d._flush_review_merge_pending()
    assert d._review_merge_pending == {}
    row = store.get(cid)
    assert row["merge_note"] == merges.REVIEW_MERGE_TIP_UNREAD_NOTE
    assert row["merge_note"] != merges.REVIEW_MERGE_TIP_MOVED_NOTE


# -- The card's own assistant finished but still sits in its terminal --
# (its tests are in test_review_merge_queue.py)

def _sitting(d, store, card, bucket="sleeping", sid="own-1"):
    """The card's finished assistant still open in its folder."""
    store.update(card["id"], {"link_state": "live", "session_id": sid},
                 bump=False)
    row = {"session_id": sid, "cwd": card["worktree_path"]}
    if bucket == "finished":
        row["alive"] = True
    d._agents_snapshot_cache = {bucket: [row]}
    return store.get(card["id"])


def _gone(d, store, card):
    store.update(card["id"], {"link_state": "ended"}, bump=False)
    d._agents_snapshot_cache = {}


# --- the main line overtakes a SHIP (its tests are in test_review_merge_queue.py)

async def _ship_round(d, store, card, sid):
    d._consults[card["id"]]["session_id"] = sid
    await d.answer_card_by_session(sid, _SHIP)
    assert card["id"] in d._review_merge_pending
    d._review_attempts.clear()  # the test runs inside the start cooldown
    await d._flush_review_merge_pending()
    await _settle(d)


# --- the pull-request rubric (`docs/card-worktrees.md`, *The review carries the
# pull-request rubric*) -------------------------------------------------------


async def _answered(d, store, repo, monkeypatch, answer, sid="rm-r", **kw):
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo, **kw)
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    d._consults[card["id"]]["session_id"] = sid
    for _ in range(merges.REVIEW_FORM_TRIES + 1):
        _, detail = await d.answer_card_by_session(sid, answer)
        if not merges.answer_unusable(answer):
            break
    assert detail == "answered"
    return card, opened, closed


@pytest.mark.asyncio
async def test_a_complete_rubric_ship_arms_the_merge_and_the_body_carries_it(
        daemon, repo, monkeypatch):
    d, store = daemon
    card, opened, closed = await _answered(d, store, repo, monkeypatch, _SHIP)
    prompt = opened[0]["argv"][-1]
    assert dispatch.RUBRIC_ORDERS in prompt
    assert dispatch.RUBRIC_PLAN_ONE_WAY not in prompt
    assert card["id"] in d._review_merge_pending
    assert closed == ["rm-r"]
    row = store.get(card["id"])
    assert merges.load_rubric(row["review_rubric"], row["review_tip"])[
        "door"] == "two-way"
    d._review_attempts.clear()
    await d._flush_review_merge_pending()
    await _settle(d)
    assert store.get(card["id"])["merge_state"] == "merged"
    body = _git(repo, "log", "-1", "--format=%b", "main")
    assert body.startswith("the card does the thing\n\nthe board")
    assert "Review: SHIP" in body and "Door: two-way" in body
    assert "Cleanup: none" in body and "Risk: low" in body


@pytest.mark.asyncio
async def test_a_scrubbed_review_answer_is_logged_by_count_and_kind(
        daemon, repo, monkeypatch):
    d, store = daemon
    logged = []
    monkeypatch.setattr(d, "_event_log", object())
    monkeypatch.setattr(d, "_log_event", lambda kind, **kw: logged.append(
        (kind, kw.get("detail"))))
    await _answered(d, store, repo, monkeypatch,
                    _SHIP.replace("Risk: low", "Risk: mail a@example.com"))
    assert [kw for kind, kw in logged if kind == "merge_body_scrubbed"] == [
        {"count": 1, "kind": "email"}]


@pytest.mark.asyncio
async def test_a_ship_missing_door_arms_nothing_and_names_it(
        daemon, repo, monkeypatch):
    d, store = daemon
    logged = []
    real_log = d._log_card_event
    monkeypatch.setattr(d, "_log_card_event", lambda card, kind, *a, **kw: (
        logged.append((kind, kw)), real_log(card, kind, *a, **kw)))
    card, _o, closed = await _answered(
        d, store, repo, monkeypatch, _SHIP.replace("Door: two-way\n", ""))
    assert d._review_merge_pending == {}
    assert ("card_review_verdict",
            {"verdict": "ship", "door": "", "risk": "none",
             "missing": "Door"}) in logged
    assert closed == []
    row = store.get(card["id"])
    assert row["review_verdict"] == "ship" and row["review_rubric"] == ""
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(row), {})
    assert snap["merge_line"] == \
        merges.REVIEW_RUBRIC_MISSING_NOTE.format("Door")
    # The next press starts over.
    d._review_attempts.clear()
    d._drop_hold(card["id"])
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    assert store.get(card["id"])["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_ship_missing_what_to_delete_arms_nothing(
        daemon, repo, monkeypatch):
    d, store = daemon
    card, _o, _c = await _answered(
        d, store, repo, monkeypatch,
        _SHIP.replace("Cleanup: none", "Cleanup: needed"))
    assert d._review_merge_pending == {}
    note = store.get(card["id"])["merge_note"]
    assert note == merges.REVIEW_RUBRIC_MISSING_NOTE.format("What to delete")


@pytest.mark.asyncio
async def test_a_one_way_ship_merges_on_the_press_that_asked_for_it(
        daemon, repo, monkeypatch):
    """The Review & merge press is the person's go-ahead: a one-way SHIP
    arms its merge like a two-way one, and the door rides the commit."""
    d, store = daemon
    card, _o, closed = await _answered(d, store, repo, monkeypatch,
                                       _SHIP_ONE_WAY)
    assert closed == ["rm-r"]
    assert card["id"] in d._review_merge_pending
    row = store.get(card["id"])
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(row), {})
    assert snap["merge_line"] == merges.REVIEW_MERGE_WAITING_LINE
    d._review_attempts.clear()
    await d._flush_review_merge_pending()
    await _settle(d)
    assert store.get(card["id"])["merge_state"] == "merged"
    assert _git(repo, "log", "-1",
                "--format=%(trailers:key=Door,valueonly)", "main").strip() \
        == "one-way"


def _strand_one_way(d, card_id):
    """A one-way SHIP whose merge was never armed — a verdict stored before
    the press armed one-way merges, or a pending merge lost."""
    d._review_merge_pending.pop(card_id, None)


@pytest.mark.asyncio
async def test_a_stranded_one_way_ship_merges_on_the_next_press_unreviewed(
        daemon, repo, monkeypatch):
    d, store = daemon
    card, opened, _c = await _answered(d, store, repo, monkeypatch,
                                       _SHIP_ONE_WAY)
    _strand_one_way(d, card["id"])
    row = store.get(card["id"])
    assert merges.one_way_ship(row)
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(row), {})
    assert snap["merge_line"] == merges.REVIEW_ONE_WAY_LINE
    assert snap["review_merge_offered"] is True
    assert snap["merge_offered"] is True
    assert "review_rubric" not in snap and "review_tip" not in snap
    d._review_attempts.clear()
    d._drop_hold(card["id"])
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    assert len(opened) == 1  # no second review
    await _settle(d)
    assert store.get(card["id"])["merge_state"] == "merged"
    assert _git(repo, "log", "-1",
                "--format=%(trailers:key=Door,valueonly)", "main").strip() \
        == "one-way"


@pytest.mark.asyncio
async def test_a_one_way_ship_is_reviewable_again_once_the_branch_moved(
        daemon, repo, monkeypatch):
    d, store = daemon
    card, opened, _c = await _answered(d, store, repo, monkeypatch,
                                       _SHIP_ONE_WAY)
    _strand_one_way(d, card["id"])
    wt = card["worktree_path"]
    with open(os.path.join(wt, "more.txt"), "w") as fh:
        fh.write("more\n")
    _git(wt, "add", ".")
    _git(wt, "commit", "-q", "-m", "more")
    d._review_attempts.clear()
    d._drop_hold(card["id"])
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    assert len(opened) == 2


@pytest.mark.asyncio
async def test_a_one_way_ship_does_not_hold_the_projects_line(
        daemon, repo, monkeypatch):
    d, store = daemon
    first, opened, _c = await _answered(d, store, repo, monkeypatch,
                                        _SHIP_ONE_WAY)
    _strand_one_way(d, first["id"])
    second = await _done_card(d, store, repo, "the second", file="d.txt")
    d._review_attempts.clear()
    ok, detail = await d.review_merge_card(second["id"])
    assert ok, detail
    assert d._consults[second["id"]]["purpose"] == "review_merge"
    assert len(opened) == 2


@pytest.mark.asyncio
async def test_a_plan_door_one_way_stays_one_way_over_a_two_way_answer(
        daemon, repo, monkeypatch):
    d, store = daemon
    plans = os.path.join(repo, "plans")
    os.makedirs(plans, exist_ok=True)
    plan = os.path.join(plans, "work.md")
    with open(plan, "w") as fh:
        fh.write("# Work\n\n- **Door:** one-way — a stored shape\n"
                 "- **Cleanup:** needed — the old column\n\n## Steps\n")
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    store._conn.execute("UPDATE cards SET plan_path = ? WHERE id = ?",
                        (plan, card["id"]))
    store._conn.commit()
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    prompt = opened[0]["argv"][-1]
    assert dispatch.RUBRIC_PLAN_ONE_WAY in prompt
    assert "The plan proposed Cleanup: needed — the old column." in prompt
    assert d._consults[card["id"]]["plan_door"] == "one-way"
    d._consults[card["id"]]["session_id"] = "rm-p"
    await d.answer_card_by_session("rm-p", _SHIP)
    row = store.get(card["id"])
    rubric = merges.load_rubric(row["review_rubric"], row["review_tip"])
    assert rubric["door"] == "one-way" and rubric["plan_door"] == "one-way"
    assert card["id"] in d._review_merge_pending
    assert closed == ["rm-p"]
    page = d._card_changes_sync(card["id"])
    assert merges.PLAN_ONE_WAY_KEPT_LINE in page["review"]["rubric_lines"]


@pytest.mark.asyncio
async def test_a_plan_door_restored_without_the_key_is_read_again(
        daemon, repo, monkeypatch):
    """A consult restored from a file written before `plan_door` was kept
    reads the plan again at the answer."""
    d, store = daemon
    plan = os.path.join(repo, "plans", "w.md")
    os.makedirs(os.path.dirname(plan), exist_ok=True)
    with open(plan, "w") as fh:
        fh.write("- **Door:** one-way\n\n## Steps\n")
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    store._conn.execute("UPDATE cards SET plan_path = ? WHERE id = ?",
                        (plan, card["id"]))
    store._conn.commit()
    ok, _ = await d.review_merge_card(card["id"])
    assert ok
    entry = d._consults[card["id"]]
    entry["plan_door"] = None
    entry["session_id"] = "rm-q"
    await d.answer_card_by_session("rm-q", _SHIP)
    row = store.get(card["id"])
    assert merges.load_rubric(row["review_rubric"], row["review_tip"])[
        "door"] == "one-way"


@pytest.mark.asyncio
async def test_no_snapshot_or_archive_page_carries_the_rubric(
        daemon, repo, monkeypatch):
    d, store = daemon
    card, _o, _c = await _answered(d, store, repo, monkeypatch, _SHIP_ONE_WAY)
    _strand_one_way(d, card["id"])
    assert store.get(card["id"])["review_rubric"]
    by_id = {c["id"]: c for c in d._build_board_state()["cards"]}
    assert card["id"] in by_id
    assert "review_rubric" not in by_id[card["id"]]
    archive = d.done_archive_cards()
    rows = [c for c in archive["cards"] if c["id"] == card["id"]]
    assert rows, archive.get("reason")
    assert "review_rubric" not in rows[0] and "review_tip" not in rows[0]
    assert rows[0]["merge_line"] == merges.REVIEW_ONE_WAY_LINE




async def _empty_done_card(d, store, repo, title="already on main"):
    """A Done card whose branch was cut and never committed to: its run
    found the work already on main."""
    from tests.test_merge_card import _make, _settle_checks
    card = _make(store, repo, title=title)
    path, branch, error = await d._prepare_worktree(card, repo)
    assert not error, error
    store.record_worktree(card["id"], path, branch)
    await _settle_checks(d, store, card["id"], repo,
                         folder=f"2026-12-20-{card['id'][:8]}")
    return store.get(card["id"])


@pytest.mark.asyncio
async def test_an_empty_branch_is_recorded_merged_and_no_reviewer_starts(
        daemon, repo, monkeypatch):
    """A run that changed nothing leaves a branch with nothing ahead of
    main: the press records it merged instead of sending a reviewer that
    can only answer STOP (card b5ec1c3c, 20 Dec 2026)."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _empty_done_card(d, store, repo)
    ok, detail = await d.review_merge_card(card["id"])
    assert (ok, detail) == (True, merges.NOTHING_TO_MERGE_REFUSAL)
    assert opened == []
    got = store.get(card["id"])
    assert got["merge_state"] == "merged"
    assert got["merge_note"] == merges.ALREADY_MERGED_NOTE
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(got), {})
    assert snap.get("review_merge_offered") is not True


@pytest.mark.asyncio
async def test_a_tidied_empty_branch_whose_reviewed_tip_is_on_main_is_merged(
        daemon, repo, monkeypatch):
    """The empty branch and its folder deleted after a STOP: the reviewed
    tip is on main, so there is still nothing to merge."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _empty_done_card(d, store, repo)
    tip = _rev(repo, card["worktree_branch"])
    _git(repo, "worktree", "remove", "--force", card["worktree_path"])
    _git(repo, "branch", "-D", card["worktree_branch"])
    store.clear_worktree(card["id"])
    store.record_review_verdict(card["id"], "stop", tip)
    ok, detail = await d.review_merge_card(card["id"])
    assert (ok, detail) == (True, merges.NOTHING_TO_MERGE_REFUSAL)
    assert opened == []
    assert store.get(card["id"])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_a_gone_branch_whose_reviewed_tip_is_not_on_main_is_not_merged(
        daemon, repo):
    """Work main never received is never recorded merged on a guess."""
    d, store = daemon
    card = await _done_card(d, store, repo, title="real work")
    tip = _rev(repo, card["worktree_branch"])
    _git(repo, "worktree", "remove", "--force", card["worktree_path"])
    _git(repo, "branch", "-D", card["worktree_branch"])
    card = {**card, "review_tip": tip, "worktree_path": ""}
    assert d._nothing_to_merge_sync(card, repo, card["worktree_branch"],
                                    "") is False
    # A live branch with a commit of its own is never "nothing" either.
    other = await _done_card(d, store, repo, title="more work", file="d.txt")
    assert d._nothing_to_merge_sync(other, repo, other["worktree_branch"],
                                    other["worktree_path"]) is False
