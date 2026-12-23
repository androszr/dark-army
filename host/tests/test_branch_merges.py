# host/tests/test_branch_merges.py
"""The Deploy group's unmerged branches (docs/deploy.md, *Branches not
merged*): the pure half (`branch_merges.py`), the daemon's reading against a
real clone, the merge run (a review run in merge mode) and the door.

Seams are `test_deploy`'s: a real clone with a bare remote, a real
`BoardStore`, the enrolment ledger stood in for, `dispatch.spawn_local`
stubbed, a fake pty."""

import pytest

from dark_army_daemon import merges
from dark_army_daemon import branch_merges, deploys, dispatch, review_run
from dark_army_daemon.api_server import ApiServer

from tests.test_review_run_api import (  # noqa: F401 — fixtures
    FINDINGS, _git, _observe, _write, daemon, project)


def _branch(root, name, filename="side.txt"):
    _git(root, "branch", name)
    _git(root, "worktree", "add", "-q", str(root.parent / name.replace("/", "-")), name)
    wt = root.parent / name.replace("/", "-")
    (wt / filename).write_text(name + "\n")
    _git(wt, "add", "-A")
    _git(wt, "commit", "-q", "-m", f"work on {name}")
    return wt


# --- the pure half ---------------------------------------------------------------


def test_refs_parse_and_an_unsafe_name_is_never_published():
    raw = ("feature/x\x1f" + "a" * 40 + "\x1f1700000000\x1fdo x\x1e\n"
           "-evil\x1f" + "b" * 40 + "\x1f1\x1fbad\x1e")
    refs = branch_merges.parse_refs(raw)
    assert [r["name"] for r in refs] == ["feature/x"]
    assert refs[0]["at"] == 1700000000.0


def test_rows_leave_out_the_trunk_the_checkout_and_a_card_owned_branch():
    refs = [{"name": n, "sha": "c" * 40, "at": 0.0, "subject": n}
            for n in ("main", "card/abcd1234-x", "card/ffff0000-y", "idea",
                      "here")]
    rows, more = branch_merges.build_rows(
        refs, trunk="main", current="here",
        worktrees={"idea": "/tmp/idea"}, ahead_by={"idea": 2},
        owned_shorts={"abcd1234"})
    assert [r["name"] for r in rows] == ["card/ffff0000-y", "idea"]
    assert rows[1]["worktree"] == "/tmp/idea" and rows[1]["ahead"] == 2
    assert more == 0


def test_rows_are_paged():
    refs = [{"name": f"b{i}", "sha": "d" * 40, "at": 0.0, "subject": ""}
            for i in range(branch_merges.MAX_BRANCHES + 3)]
    rows, more = branch_merges.build_rows(
        refs, trunk="main", current="main", worktrees={}, ahead_by={},
        owned_shorts=())
    assert len(rows) == branch_merges.MAX_BRANCHES and more == 3


def test_worktree_porcelain_maps_branches_to_folders():
    text = ("worktree /a\nHEAD 1\nbranch refs/heads/main\n\n"
            "worktree /b\nHEAD 2\nbranch refs/heads/feature/y\n\n"
            "worktree /c\nHEAD 3\ndetached\n")
    assert branch_merges.parse_worktrees(text) == {
        "main": "/a", "feature/y": "/b"}


def test_the_merge_prompt_leads_with_review_never_waits_and_never_pushes():
    run = dict(review_run.RECORD_DEFAULTS, id="abcd", mode="merge",
               branch="feature/x", trunk="main", worktree="",
               steps=branch_merges.steps_for(branch="feature/x", trunk="main"))
    text = review_run.prompt(run)
    assert text.splitlines()[0] == "/review feature/x"
    assert "Dark Army merge run:" in text and "Do not wait" in text
    assert "do not push" in text
    assert "git merge --no-ff --no-edit refs/heads/feature/x" in text
    assert "git worktree add .worktrees/merge-abcd feature/x" in text
    assert dispatch.prompt_refusal("claude", text) in ("", None)


# --- the reading, on a real clone ------------------------------------------------


def test_the_reading_lists_a_branch_in_a_worktree_with_its_folder(
        daemon, project):
    wt = _branch(project, "idea/one")
    entry = daemon._deploy_reading_sync(dispatch.normalise_root(str(project)))
    assert entry["trunk"] == "main" and entry["merge_offered"]
    [row] = entry["branches"]
    assert row["name"] == "idea/one" and row["ahead"] == 1
    assert dispatch.normalise_root(row["worktree"]) == \
        dispatch.normalise_root(str(wt))


def test_a_card_on_the_board_keeps_its_own_branch(daemon, project):
    card, why = daemon._board.create({
        "title": "T", "project": project.name, "root": str(project),
        "prompt": "go", "tool": "claude", "column_name": "backlog"})
    assert card is not None, why
    _branch(project, f"card/{card['id'][:8]}-t")
    _branch(project, "loose", filename="loose.txt")
    entry = daemon._deploy_reading_sync(dispatch.normalise_root(str(project)))
    assert [b["name"] for b in entry["branches"]] == ["loose"]


def test_a_checkout_off_the_trunk_lists_but_does_not_offer(daemon, project):
    _branch(project, "other")
    (project / "c.txt").unlink()
    _git(project, "checkout", "-q", "-b", "elsewhere")
    entry = daemon._deploy_reading_sync(dispatch.normalise_root(str(project)))
    assert [b["name"] for b in entry["branches"]] == ["other"]
    assert not entry["merge_offered"]
    assert "elsewhere" in entry["merge_reason"]


def test_a_project_with_only_branches_is_listed_without_a_deploy_refusal(
        daemon, project):
    (project / "c.txt").unlink()
    _git(project, "push", "-q", "origin", "HEAD:main")
    _git(project, "fetch", "-q", "origin")
    _branch(project, "only")
    daemon._reconcile_deploy()
    [p] = daemon.deploy_snapshot()["projects"]
    assert not p["offered"] and p["reason"] == ""
    assert [b["name"] for b in p["branches"]] == ["only"]
    assert p["merge_run"] == {}


# --- the merge run ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_review_and_merge_opens_a_merge_mode_run_that_never_waits(
        daemon, project):
    _branch(project, "idea/two")
    ok, run_id = await daemon.start_branch_merge(str(project), "idea/two")
    assert ok, run_id
    rec = daemon._review_find(run_id)
    assert rec["mode"] == branch_merges.MODE and rec["branch"] == "idea/two"
    assert [s["id"] for s in rec["steps"]] == ["merge"]
    assert "Dark Army merge run:" in daemon.opened[0]["argv"][-1]
    p = daemon.deploy_snapshot()["projects"][0]
    assert p["merge_run"]["id"] == run_id
    assert p["merge_run"]["branch"] == "idea/two"
    assert not p["merge_offered"] and not p["offered"]
    _write(run_id, "findings.md", FINDINGS)
    _observe(daemon)
    assert daemon._review_find(run_id)["state"] == "fixing"   # never picks
    ok, detail = await daemon.start_deploy(str(project))
    assert not ok and detail == deploys.BUSY_REFUSAL


@pytest.mark.asyncio
async def test_a_branch_not_listed_is_refused_and_opens_nothing(
        daemon, project):
    ok, detail = await daemon.start_branch_merge(str(project), "main")
    assert not ok and detail == branch_merges.NOT_LISTED_REFUSAL
    ok, detail = await daemon.start_branch_merge(str(project), "-rf")
    assert not ok and detail == deploys.UNSAFE_NAME_REFUSAL
    assert daemon.opened == []


# --- the door -----------------------------------------------------------------------


def test_the_press_is_loopback_only():
    assert "branch_merge_start" not in ApiServer.LAN_ACTIONS
    assert "branch_merge_start" not in ApiServer.REMOTE_ACTIONS
    assert "branch_merge_start" in ApiServer.BRANCH_MERGE_ACTIONS


# --- Review & merge all -----------------------------------------------------------


@pytest.mark.asyncio
async def test_merge_all_starts_the_first_and_queues_the_rest(
        daemon, project, monkeypatch):
    from dark_army_daemon import daemon_deploy
    monkeypatch.setattr(daemon_deploy, "MERGE_ALL_POLL_SECONDS", 3600.0)
    _branch(project, "one", filename="one.txt")
    _branch(project, "two", filename="two.txt")
    ok, detail = await daemon.merge_all_branches(str(project))
    assert ok, detail
    assert "1 more" in detail
    root = dispatch.normalise_root(str(project))
    [first] = daemon._merge_all_queues()[root]
    rec = next(r for r in daemon._review_runs if r.get("mode") == branch_merges.MODE)
    assert rec["branch"] != first
    p = daemon.deploy_snapshot()["projects"][0]
    assert p["merge_queue"] == [first]
    ok, detail = await daemon.merge_all_branches(str(project))
    assert not ok and "already" in detail
    ok, _ = daemon.merge_all_stop(str(project))
    assert ok and not daemon._merge_all_queues().get(root)


@pytest.mark.asyncio
async def test_merge_all_waits_out_a_busy_project_then_starts_the_next(
        daemon, project, monkeypatch):
    from dark_army_daemon import daemon_deploy
    monkeypatch.setattr(daemon_deploy, "MERGE_ALL_POLL_SECONDS", 0.0)
    root = dispatch.normalise_root(str(project))
    calls = []
    answers = [(False, deploys.BUSY_REFUSAL), (True, "run-2"),
               (False, branch_merges.NOT_LISTED_REFUSAL)]

    async def fake_start(r, name):
        calls.append(name)
        return answers.pop(0)
    monkeypatch.setattr(daemon, "start_branch_merge", fake_start)
    daemon._merge_all_queues()[root] = ["b", "c"]
    await daemon._merge_all_rest(root)
    assert calls == ["b", "b", "c"]
    assert root not in daemon._merge_all_queues()
    assert not daemon._merge_all_notes().get(root)


@pytest.mark.asyncio
async def test_merge_all_stops_on_a_lasting_refusal_and_says_why(
        daemon, project, monkeypatch):
    from dark_army_daemon import daemon_deploy
    monkeypatch.setattr(daemon_deploy, "MERGE_ALL_POLL_SECONDS", 0.0)
    root = dispatch.normalise_root(str(project))
    calls = []

    async def fake_start(r, name):
        calls.append(name)
        return False, "the checkout is on elsewhere"
    monkeypatch.setattr(daemon, "start_branch_merge", fake_start)
    daemon._merge_all_queues()[root] = ["b", "c"]
    await daemon._merge_all_rest(root)
    assert calls == ["b"]
    assert "stopped at b" in daemon._merge_all_notes()[root]


@pytest.mark.asyncio
async def test_merge_all_with_nothing_listed_opens_nothing(daemon, project):
    ok, detail = await daemon.merge_all_branches(str(project))
    assert not ok and detail == "No branch is waiting to be merged."
    assert daemon.opened == []


def test_merge_all_is_loopback_only():
    for name in ("branch_merge_all", "branch_merge_all_stop"):
        assert name not in ApiServer.LAN_ACTIONS
        assert name not in ApiServer.REMOTE_ACTIONS
        assert name in ApiServer.BRANCH_MERGE_ACTIONS


# -- held for a Rebuild & restart ----------------------------------------------------


@pytest.mark.parametrize("press", ["start_branch_merge", "merge_all_branches"])
@pytest.mark.asyncio
async def test_no_branch_merge_starts_while_dark_army_is_rebuilt(
        daemon, project, press):
    _branch(project, "one", filename="one.txt")
    daemon._rb_phase = "building"
    args = (str(project), "one") if press == "start_branch_merge" \
        else (str(project),)
    ok, detail = await getattr(daemon, press)(*args)
    assert not ok and detail == merges.BATCH_HELD_REFUSAL
    assert daemon.opened == [] and daemon._rb_starting == 0


@pytest.mark.asyncio
async def test_merge_all_waits_the_rebuild_out(daemon, project, monkeypatch):
    from dark_army_daemon import daemon_deploy
    monkeypatch.setattr(daemon_deploy, "MERGE_ALL_POLL_SECONDS", 0.0)
    answers = [(False, merges.BATCH_HELD_REFUSAL), (True, "run")]
    asked = []

    async def start(root, branch):
        asked.append(branch)
        return answers.pop(0)

    monkeypatch.setattr(daemon, "start_branch_merge", start)
    root = dispatch.normalise_root(str(project))
    daemon._merge_all_queues()[root] = ["two"]
    await daemon._merge_all_rest(root)
    assert asked == ["two", "two"]
    assert not daemon._merge_all_notes().get(root)
