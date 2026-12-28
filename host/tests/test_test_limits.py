"""The person's yes to more tests (`daemon_test_limits.py`,
`docs/test-budget.md`): one question in Dark Army's words, one press, one
landing."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import daemon_test_limits as tl, paths
from tests.test_chief_queue import _as_bob
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures

BRANCH = "card/1-x"
WISH = "host +3 tests +0.42 s on %s as %s because it \u201dguards\u2066 the merge\u00ab" % (
    BRANCH, "a" * 64)


@pytest.fixture
def asked(daemon, monkeypatch, tmp_path):  # noqa: F811
    d, _store = daemon
    _as_bob(d, monkeypatch)
    monkeypatch.setattr(paths, "TEST_LIMITS_PATH", tmp_path / "limits.json")

    async def cards(*_args, **_kw):
        return [{"id": "c1", "worktree_branch": BRANCH,
                 "title": "A \u201dcard\"\u202e"}]

    async def typed(*_args, **_kw):
        return True, ""

    monkeypatch.setattr(d, "_board_call", cards)
    monkeypatch.setattr(d, "reply_to_session", typed)
    return d


def _told(d, card="c1", branch=BRANCH):
    return json.loads(d._limits_env(card, branch)[tl.RAISES_ENV])


@pytest.mark.asyncio
async def test_a_press_lets_exactly_that_change_land_once(asked):
    d = asked
    assert not (await d._limits_file("l1", WISH))[0]      # a Lead
    assert not (await d._limits_file("bob", "may I?"))[0]  # his own words
    ok, ident = await d._limits_file("bob", WISH)
    assert ok
    item = d._chief_state()["open_asks"][-1]
    assert item["lane"] == "risky" and item["question"].startswith(
        "Raise the test limit for the main part by 3 tests and 0.42 seconds, "
        "for \u201cA card\u201d?")
    assert item["about"] == "The agent's reason: it guards the merge"
    assert not (await d._limits_file("bob", WISH))[0]     # it waits already
    assert _told(d) == []
    assert (await d.chief_queue_answer(ident, option=1))[0]
    yes = [{"suite": "host", "cases": 3, "seconds": 0.42, "tests": "a" * 64}]
    assert _told(d) == yes
    assert "alone" in d._train_refusal_sync({"id": "c1"}, {}, ())
    assert _told(d, card="c2") == _told(d, branch="card/2") == []
    # A file written meanwhile is not the person's press; a restart keeps his.
    await d._limits_load()
    assert _told(d) == yes
    paths.TEST_LIMITS_PATH.write_text("{")
    assert _told(d) == yes
    await d._limits_used(BRANCH)
    assert _told(d) == []
    await d._limits_load()
    assert _told(d) == []


@pytest.mark.asyncio
async def test_nothing_but_a_press_on_yes_counts(asked):
    d = asked
    for answer in ({"option": 2}, {"text": tl.YES}):
        _ok, ident = await d._limits_file("bob", WISH)
        assert (await d.chief_queue_answer(ident, **answer))[0]
        assert _told(d) == []
    _ok, ident = await d._limits_file("bob", WISH)
    item = d._chief_state()["open_asks"][-1]
    assert not (await d.chief_queue_answer(ident, option=1, surface="chat"))[0]
    assert (await d._queue_answer_item(item, 1, "", "mac", bulk=True))[0]
    assert _told(d) == []
    rows = [{"stage": "allowed"}, "x", {"suite": [], "stage": "allowed"}]
    assert tl.read_raises({"raises": rows}) == tl.read_raises([]) == []


@pytest.mark.asyncio
async def test_a_branch_with_no_card_is_asked_for_by_its_name(
        asked, checkout, monkeypatch):  # noqa: F811
    d, name = asked, "direct/x"

    def git(*args):
        subprocess.run(["git", "-C", str(checkout), "-c", "user.name=t",
                        "-c", "user.email=t@example.com", *args],
                       check=True, capture_output=True)

    async def ask(branch=name):
        return await d._limits_file("bob", WISH.replace(BRANCH, branch))

    refused = (False, tl.NO_BRANCH_REFUSAL)
    assert await ask() == refused                   # no repository
    git("init", "-q", "-b", "main")
    git("commit", "-qm", "a", "--allow-empty")
    git("branch", name)
    assert await ask() == refused                   # level with main
    git("switch", "-q", name)
    git("commit", "-qm", "b", "--allow-empty")
    git("branch", "card/2-y")
    for other in ("direct/y", "Direct/x", "direct/x~0", "--all", "main",
                  "card/2-y"):
        assert await ask(other) == refused, other
    ok, ident = await ask()
    assert ok
    item = d._chief_state()["open_asks"][-1]
    assert item["lane"] == "risky" and item["question"].endswith(
        "for the branch \u201cdirect/x\u201d, which has no card?")
    assert item["options"][1]["detail"] == "The branch takes other tests out."
    assert (await d.chief_queue_answer(ident, option=1))[0]
    [row] = json.loads(paths.TEST_LIMITS_PATH.read_text())["raises"]
    assert (row["stage"], row["card"]) == ("allowed", tl.NO_CARD)
    assert _told(d, branch=name) == _told(d, card="", branch=name) == []
    assert not d._limits_yes("")

    # The landing tool finds the yes on the branch, not in a detached folder.
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "tools"))
    import suite_budget
    monkeypatch.setattr(suite_budget, "RAISES_FILE",
                        str(paths.TEST_LIMITS_PATH))
    monkeypatch.delenv(tl.RAISES_ENV, raising=False)
    assert suite_budget.approvals(checkout) == [row]
    git("switch", "-q", "--detach")
    assert suite_budget.approvals(checkout) == []

    await d._limits_used(BRANCH)                    # another card lands
    await d._limits_load()
    assert d._limits() == [row]
    git("branch", "-f", "main", name)

    async def unread(*_args, **_kw):
        return False, b"", "git failed"

    with monkeypatch.context() as broken:
        broken.setattr(d, "_run_git", unread)
        await d._limits_used(BRANCH)
    assert d._limits() == [row]
    await d._limits_used(BRANCH)
    await d._limits_load()
    assert d._limits() == []
