"""The Prep card a landed merge files when its review said `Cleanup: needed`.

Pure cases on dicts, then daemon cases on `test_merge_card.py`'s seams: a real
`BoardStore` on a temp file and a real git repository
(`docs/card-worktrees.md`, *A merge that leaves something to delete files one
Prep card*).
"""

from __future__ import annotations

import os

import pytest

from dark_army_daemon import (attachments, board, board_workflow, card_source,
                              merge_cleanup, merges)
from dark_army_daemon.daemon import BobDaemon
from tests.test_merge_card import (  # noqa: F401  (fixtures + seams)
    _RUBRIC_ANSWER, _check_script, _done_card, _git, _merge, _record_rubric,
    _rev, _settle, _template_repo, _trust, daemon, repo)

TIP = "a" * 40
ORIGIN = "0123456789abcdef0123"


def _card(**kw):
    rubric = merges.parse_rubric(_RUBRIC_ANSWER)[0]
    card = {"id": ORIGIN, "title": "Add the thing",
            "review_verdict": "ship", "review_tip": TIP,
            "review_rubric": merges.rubric_json(rubric, TIP, ""),
            "project": "bob", "root": "/r", "area": "", "tool": "claude",
            "session_id": "run-1"}
    card.update(kw)
    return card


def _answer(cleanup="needed", delete="the old flag in /Users/someone/x.py"):
    return _RUBRIC_ANSWER.replace("Cleanup: needed", f"Cleanup: {cleanup}") \
        .replace("What to delete: the old flag in /Users/someone/x.py",
                 f"What to delete: {delete}")


def _with(answer, tip=TIP):
    rubric, _missing = merges.parse_rubric(answer)
    return _card(review_rubric=merges.rubric_json(rubric, tip, ""))


# --- pure ---------------------------------------------------------------------


def test_fields_for_a_current_ship_with_cleanup_needed():
    fields = merge_cleanup.cleanup_fields(_card(), TIP, merge_tip="b" * 40,
                                          trunk="main")
    assert fields["column_name"] == "prep"
    assert fields["workflow"] == ["bc-planner"]
    assert fields["author"] == "dark-army"
    assert fields["title"] == "Cleanup: the old flag in <path>"
    first = fields["prompt"].splitlines()[0]
    assert first.startswith("Ready when: `")
    assert ORIGIN in fields["prompt"]
    assert "the old flag in <path>" in fields["prompt"]
    assert f"Merge: {'b' * 40} on main" in fields["prompt"]
    assert fields["create_token"] == f"cleanup-{ORIGIN[:16]}-{TIP[:12]}"
    assert fields["root"] == "/r" and fields["project"] == "bob"


def test_fields_for_a_current_stop_with_cleanup_needed():
    fields = merge_cleanup.cleanup_fields(_card(review_verdict="stop"), TIP)
    assert fields["column_name"] == "prep"


def test_no_fields_when_cleanup_is_none():
    assert merge_cleanup.cleanup_fields(_with(_answer("none")), TIP) == {}


def test_no_fields_when_cleanup_is_done():
    assert merge_cleanup.cleanup_fields(_with(_answer("done")), TIP) == {}


def test_no_fields_when_needed_names_nothing_to_delete():
    assert merge_cleanup.cleanup_fields(_with(_answer(delete="")), TIP) == {}


def test_no_fields_when_the_review_is_at_an_older_tip():
    assert merge_cleanup.cleanup_fields(_card(), "c" * 40) == {}


def test_no_fields_when_the_rubric_tip_differs():
    other = merges.rubric_json(merges.parse_rubric(_RUBRIC_ANSWER)[0],
                               "d" * 40, "")
    assert merge_cleanup.cleanup_fields(
        _card(review_rubric=other), TIP) == {}


def test_no_fields_without_a_verdict():
    assert merge_cleanup.cleanup_fields(
        _card(review_verdict="", review_tip="", review_rubric=""), TIP) == {}


def test_private_paths_never_reach_the_card():
    fields = merge_cleanup.cleanup_fields(_card(), TIP, "b" * 40, "main")
    blob = fields["title"] + fields["summary"] + fields["prompt"]
    assert "/Users" not in blob
    assert "<path>" in fields["title"]


def test_title_summary_and_prompt_are_clamped():
    long = "x" * 9000
    fields = merge_cleanup.cleanup_fields(
        _card(title=long), TIP, "b" * 40, "main")
    # The reviewer's delete text is clamped by public_text; a long origin
    # title is what must be clamped in the summary and prompt.
    assert len(fields["title"]) <= board.MAX_TITLE_CHARS
    assert len(fields["summary"]) <= board.MAX_SUMMARY_CHARS
    assert len(fields["prompt"]) <= board.MAX_PROMPT_CHARS
    assert fields["prompt"].splitlines()[0].startswith("Ready when: `")
    assert board_workflow.cleanup_ready_refusal(
        fields["title"], fields["prompt"]) == ""


def test_the_card_passes_the_cleanup_ready_rule():
    for kw in ({}, {"merge_tip": "b" * 40, "trunk": "main"}):
        fields = merge_cleanup.cleanup_fields(_card(), TIP, **kw)
        assert fields
        assert board_workflow.cleanup_ready_refusal(
            fields["title"], fields["prompt"]) == ""


def test_merge_line_differs_only_by_merge_tip():
    with_tip = merge_cleanup.cleanup_fields(_card(), TIP, "b" * 40, "main")
    without = merge_cleanup.cleanup_fields(_card(), TIP, "", "main")
    a, b = with_tip["prompt"].splitlines(), without["prompt"].splitlines()
    assert len(a) == len(b)
    diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
    assert len(diff) == 1 and a[diff[0]].startswith("Merge: ")
    assert b[diff[0]].startswith("The branch was already part of main")


def test_token_is_empty_for_a_bad_id_and_valid_otherwise():
    assert merge_cleanup.cleanup_token("not hex!", TIP) == ""
    token = merge_cleanup.cleanup_token(ORIGIN, TIP)
    assert token and attachments.folder_name_ok(token)
    assert merge_cleanup.cleanup_fields(_card(id="not hex!"), TIP) == {}


def _waiting(**kw):
    card = {"id": "other", "root": "/r", "title": "Cleanup: the old flag",
            "author": "run-1", "column_name": "prep"}
    card.update(kw)
    return card


def test_already_waiting_finds_the_run_filed_card():
    origin = _card()
    assert merge_cleanup.already_waiting(
        origin, [_waiting()], "Cleanup: x") == "run_filed"
    assert merge_cleanup.already_waiting(
        origin, [_waiting(column_name="done")], "Cleanup: x") == "run_filed"
    assert merge_cleanup.already_waiting(
        _card(session_id="", manual_session_id="man-1"),
        [_waiting(author="man-1")], "Cleanup: x") == "run_filed"


def test_already_waiting_ignores_other_roots_authors_and_titles():
    origin = _card()
    for other in (_waiting(root="/elsewhere"), _waiting(author="someone"),
                  _waiting(author=""), _waiting(title="Plan the thing"),
                  _waiting(id=ORIGIN)):
        assert merge_cleanup.already_waiting(
            origin, [other], "Cleanup: x") == ""
    assert merge_cleanup.already_waiting(
        _card(session_id=""), [_waiting(author="")], "Cleanup: x") == ""


def test_already_waiting_finds_the_same_title():
    origin = _card()
    same = _waiting(author="user", title="Cleanup: x")
    assert merge_cleanup.already_waiting(
        origin, [same], "Cleanup: x") == "same_title"
    assert merge_cleanup.already_waiting(
        origin, [_waiting(author="user", title="Cleanup: x",
                          column_name="done")], "Cleanup: x") == ""


# --- through the daemon ---------------------------------------------------------


def _cleanup_cards(store):
    return [c for c in store.cards() if c["author"] == "dark-army"]


async def _reviewed(d, store, repo, answer=_RUBRIC_ANSWER, **kw):
    card = await _done_card(d, store, repo, **kw)
    _record_rubric(store, card, _rev(repo, card["worktree_branch"]), answer)
    return store.get(card["id"])


def _spy(d, monkeypatch):
    seen: list = []
    monkeypatch.setattr(
        d, "_log_card_event",
        lambda c, kind, session_id="", **kw: seen.append((kind, kw)))
    return seen


@pytest.mark.asyncio
async def test_a_landed_merge_files_one_prep_card(daemon, repo):
    d, store = daemon
    card = await _reviewed(d, store, repo)
    ok, detail = await _merge(d, card["id"])
    assert ok, detail
    assert store.get(card["id"])["merge_state"] == "merged"
    made = _cleanup_cards(store)
    assert len(made) == 1
    got = made[0]
    assert got["column_name"] == "prep"
    assert got["root"] == card["root"] and got["project"] == card["project"]
    assert got["link_state"] == "" and got["queue_state"] == ""
    assert got["start_when_planned"] == "" and got["goal_id"] == ""
    assert card["id"] in got["prompt"]
    assert _rev(repo, "main") in got["prompt"]
    assert "the old flag in <path>" in got["prompt"]
    assert got["title"] == "Cleanup: the old flag in <path>"


@pytest.mark.asyncio
async def test_filing_again_on_the_same_daemon_and_a_fresh_daemon_adds_no_second(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    seen = _spy(d, monkeypatch)
    card = await _reviewed(d, store, repo)
    ok, detail = await _merge(d, card["id"])
    assert ok, detail
    filed = [kw for kind, kw in seen if kind == "card_cleanup_filed"]
    assert filed == [{"mode": "merged", "door": "two-way"}]
    origin = store.get(card["id"])
    tip = origin["review_tip"]
    d._schedule_cleanup_card(origin, branch_tip=tip, merge_tip="m" * 40,
                             trunk="main")
    await _settle(d)
    fresh = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    fresh._board = store
    fresh_seen = _spy(fresh, monkeypatch)
    fresh._schedule_cleanup_card(origin, branch_tip=tip, merge_tip="m" * 40,
                                 trunk="main")
    await _settle(fresh)
    assert len(_cleanup_cards(store)) == 1
    assert len([1 for kind, _kw in seen if kind == "card_cleanup_filed"]) == 1
    assert [1 for kind, _kw in fresh_seen if kind == "card_cleanup_filed"] == []


@pytest.mark.asyncio
async def test_a_branch_already_on_main_files_one_card_that_says_so(
        daemon, repo):
    d, store = daemon
    card = await _reviewed(d, store, repo)
    _git(repo, "merge", "-q", "--ff-only", card["worktree_branch"])
    ok, detail = await _merge(d, card["id"])
    assert ok, detail
    assert store.get(card["id"])["merge_state"] == "merged"
    made = _cleanup_cards(store)
    assert len(made) == 1
    assert "already part of main" in made[0]["prompt"]


@pytest.mark.asyncio
async def test_a_merge_with_cleanup_none_files_nothing(daemon, repo):
    d, store = daemon
    card = await _reviewed(d, store, repo, _answer("none"))
    ok, _ = await _merge(d, card["id"])
    assert ok and store.get(card["id"])["merge_state"] == "merged"
    assert _cleanup_cards(store) == []


@pytest.mark.asyncio
async def test_an_unreviewed_merge_files_nothing(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    ok, _ = await _merge(d, card["id"])
    assert ok and store.get(card["id"])["merge_state"] == "merged"
    assert _cleanup_cards(store) == []


@pytest.mark.asyncio
async def test_a_merge_reviewed_at_an_older_tip_files_nothing(daemon, repo):
    d, store = daemon
    card = await _reviewed(d, store, repo)
    with open(os.path.join(card["worktree_path"], "later.txt"), "w") as fh:
        fh.write("later\n")
    _git(card["worktree_path"], "add", ".")
    _git(card["worktree_path"], "commit", "-q", "-m", "later")
    ok, _ = await _merge(d, card["id"])
    assert ok and store.get(card["id"])["merge_state"] == "merged"
    assert _cleanup_cards(store) == []


@pytest.mark.asyncio
async def test_a_merge_stopped_on_a_conflict_files_nothing(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n")
    _record_rubric(store, card, _rev(repo, card["worktree_branch"]))
    with open(os.path.join(repo, "a.txt"), "w") as fh:
        fh.write("main\n")
    _git(repo, "commit", "-q", "-am", "main edits a.txt")
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] != "merged"
    assert _cleanup_cards(store) == []


@pytest.mark.asyncio
async def test_a_merge_stopped_by_failed_checks_files_nothing(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    _check_script(repo, "exit 1\n")
    card = await _reviewed(d, store, repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] != "merged"
    assert _cleanup_cards(store) == []


@pytest.mark.asyncio
async def test_create_card_raises_leaves_the_merge_merged(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _reviewed(d, store, repo)

    async def boom(fields, **kw):
        raise RuntimeError("no")

    monkeypatch.setattr(d, "create_card", boom)
    seen = _spy(d, monkeypatch)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "merged"
    assert got["merge_note"].startswith(
        merges.MERGED_NOTE.format("main", _rev(repo, "main")[:8]))
    assert "cleanup" not in got["merge_note"].lower()
    failed = [kw for kind, kw in seen if kind == "card_cleanup_failed"]
    assert failed == [{"reason": "error"}]


@pytest.mark.asyncio
async def test_a_refused_create_leaves_the_merge_merged(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _reviewed(d, store, repo)

    async def refuse(fields, **kw):
        return None, "refused for the test"

    monkeypatch.setattr(d, "create_card", refuse)
    seen = _spy(d, monkeypatch)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "merged"
    assert got["merge_note"].startswith(
        merges.MERGED_NOTE.format("main", _rev(repo, "main")[:8]))
    failed = [kw for kind, kw in seen if kind == "card_cleanup_failed"]
    assert failed == [{"reason": "refused"}]


@pytest.mark.asyncio
async def test_a_cleanup_card_the_run_filed_suppresses_the_merge_card(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _reviewed(d, store, repo)
    with store._lock:
        store._conn.execute("UPDATE cards SET session_id = ? WHERE id = ?",
                            ("run-xyz", card["id"]))
        store._conn.commit()
    own, detail = store.create({
        "title": "Cleanup: the old flag", "project": card["project"],
        "root": card["root"], "column_name": "prep", "author": "run-xyz",
        "prompt": "Ready when: 2027-01-01\nremove it"})
    assert own is not None, detail
    seen = _spy(d, monkeypatch)
    ok, detail = await _merge(d, card["id"])
    assert ok, detail
    assert store.get(card["id"])["merge_state"] == "merged"
    assert _cleanup_cards(store) == []
    assert [kw for kind, kw in seen if kind == "card_cleanup_skipped"] == [
        {"reason": "run_filed"}]


@pytest.mark.asyncio
async def test_attach_plan_by_session_leaves_the_cleanup_card_alone(
        daemon, repo):
    d, store = daemon
    card = await _reviewed(d, store, repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    made = _cleanup_cards(store)[0]
    assert made["author"] == "dark-army"
    plan = os.path.join(repo, "plan.md")
    with open(plan, "w") as fh:
        fh.write("# plan\n")
    got, _detail = await d.attach_plan_by_session("origin-session", plan)
    if got is not None:
        assert got["id"] != made["id"]
    assert store.get(made["id"]).get("plan_path", "") == ""


@pytest.mark.asyncio
async def test_snapshot_names_dark_army_as_author(daemon, repo):
    d, store = daemon
    card = await _reviewed(d, store, repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    made = store.get(_cleanup_cards(store)[0]["id"])
    out = d._decorate_card_for_snapshot(made, {})
    assert out["source"] == "workflow"
    assert out["author_name"] == "Dark Army"
