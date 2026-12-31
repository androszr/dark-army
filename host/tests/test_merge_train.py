"""The merge train: SHIPs that wait together land together, on one run of the
landing check; only the card that breaks it is left behind.

The harness is `test_merge_lanes.py`'s: a real board, a real git repository and
the real managed landing script over a stand-in for `tools/landing_check.py`.
"""
from __future__ import annotations

import asyncio
import os
import re
import sys

import pytest

from dark_army_daemon import feature_flags, merges
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _git, _rev, _template_repo, daemon, repo)
from tests.test_merge_lanes import (  # noqa: F401  (fixtures and helpers)
    _edit_shared, side)
from tests.test_review_merge import _SHIP, _SHIP_ONE_WAY, _snap

#: Red while `poison.txt` is in what is tested; traced unless told not to.
STAND_IN = '''\
import os, subprocess, sys, time
root, tree = os.environ["DARK_ARMY_ROOT"], os.environ["DARK_ARMY_WORKTREE"]
base = os.environ.get("DARK_ARMY_LANDS_ON", "")
def git(*a): return subprocess.check_output(["git", "-C", *a]).decode().split()
def told(name): return os.path.exists(os.path.join(root, ".dark-army", name))
open(os.path.join(root, ".dark-army", "seen"), "a").write(
    " ".join(git(root, "rev-parse", "main")) + "\\n")
while told("slow"): time.sleep(0.05)
if told("move"): git(root, "commit", "-q", "--allow-empty", "-m", "moved")
if told("red") or os.path.exists(os.path.join(tree, "poison.txt")):
    for c in base and git(tree, "rev-list", "--first-parent", base + "..HEAD"):
        print("merge check: at fault: " + c)  # a test's own words: no say
    print("merge check: host_tests failed (exit 1)")
    if base and not told("red"):
        for c in git(tree, "rev-list", "--first-parent", base + "..HEAD"):
            if git(tree, "diff", "--name-only", c + "^1", c, "--", "poison.txt"):
                print("merge check: at fault: " + c)
    sys.exit(1)
'''


@pytest.fixture
def train(side):
    with open(os.path.join(side.repo, "tools", "landing_check.py"), "w") as out:
        out.write(STAND_IN)
    _git(side.repo, "commit", "-q", "-am", "the train's stand-in")
    side.monkeypatch.setattr(merges, "REVIEW_LANES", 9)
    return side


async def _shipped(side, *names, files=None, answers=None):
    """Cards reviewed side by side, all waiting to land, in this order."""
    cards = [await side.card(n, *(files or {}).get(n, ())) for n in names]
    for card in cards:
        await side.press(card)
    for card in cards:
        await side.ship(card, (answers or {}).get(card["title"], _SHIP))
    return cards


def _waits(side):
    return {side.store.get(c)["title"] for c in side.d._review_merge_pending}


def _main(side):
    return [s for s in _git(side.repo, "log", "--first-parent", "--reverse",
                            "--format=%s", "main").splitlines()
            if s.startswith("Merge card/")]


@pytest.mark.asyncio
async def test_what_waits_together_lands_on_one_check(train):
    before = _rev(train.repo)
    cards = await _shipped(train, "alpha", "beta", "gamma")
    lines: list = []
    publish = train.d._publish_board
    # Each card, a rider too, keeps its own press's clock (the Flow view).
    pressed = {cid: e["review_since"]
               for cid, e in train.d._review_merge_pending.items()}
    clocks: list = []

    async def spy():
        clocks.append({cid: e.get("review_since")
                       for cid, e in train.d._merging.items()})
        lines.append([_snap(train.d, train.store, c["id"]).get(
            "merge_line", "") for c in cards])
        await publish()

    train.monkeypatch.setattr(train.d, "_publish_board", spy)
    await train.flush()
    assert train.checks() == [before]
    assert len(set(pressed.values())) == 3 and pressed in clocks
    assert [s.split(": ")[1] for s in _main(train)] == ["alpha", "beta", "gamma"]
    assert [merges.MERGING_NOTE + merges.TRAIN_SUFFIX.format(2, "s")] * 3 in lines
    for card in cards:
        row = train.row(card)
        assert (row["merge_state"], row["worktree_branch"]) == ("merged", "")
        assert not os.path.exists(card["worktree_path"])
        # Each card is recorded on its own commit, which brought only its file.
        own = re.search(r"[0-9a-f]{8}", row["merge_note"]).group(0)
        assert own in _git(train.repo, "log", "--first-parent",
                               "--format=%h", "--abbrev=8", "main")
    assert [d["train"] for k, _c, d in train.events
            if k == "card_merged"] == [3, 3, 3]
    assert train.d._merging == {} == train.d._review_merge_landing


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", ["alpha", "beta"])  # the first card, a rider
async def test_the_red_card_is_dropped_and_the_rest_land(train, bad):
    cards = await _shipped(train, "alpha", "beta", "gamma",
                           files={bad: (bad + ".txt", "poison.txt")})
    before = _rev(train.repo)
    await train.flush()
    red = next(c for c in cards if c["title"] == bad)
    rest = [c for c in cards if c is not red]
    assert _rev(train.repo) == before
    assert train.reviewing(red)  # its own repair round, by itself
    assert train.d._consults[red["id"]]["round"] == 1
    assert "host tests" in train.prompt() or "failed" in train.prompt()
    assert _waits(train) == {c["title"] for c in rest}
    await train.flush()
    assert len(train.checks()) == 2
    assert [train.row(c)["merge_state"] for c in rest] == ["merged"] * 2
    assert not os.path.exists(os.path.join(train.repo, "poison.txt"))


@pytest.mark.asyncio
async def test_a_red_nobody_explains_is_tried_once_more_then_alone(train):
    cards = await _shipped(train, "alpha", "beta")
    train.set("red")
    await train.flush()
    await train.flush()
    assert _waits(train) == {"alpha", "beta"}
    assert [train.row(c)["merge_state"] for c in cards] == ["", ""]
    os.remove(os.path.join(train.repo, ".dark-army", "red"))
    await train.flush()
    assert _waits(train) == {"beta"}
    await train.flush()
    assert train.landed() == [c["id"] for c in cards]
    assert len(train.checks()) == 4


@pytest.mark.asyncio
async def test_a_card_kept_out_of_company_never_rides(train):
    kept = ("one-way", "held", "decision", "waits", "unsettled")
    alpha, *out, omega = await _shipped(
        train, "alpha", *kept, "omega", answers={"one-way": _SHIP_ONE_WAY})
    by = dict(zip(kept, out))
    d, store = train.d, train.store
    train.monkeypatch.setattr(d, "_batch_holds",
                              lambda: frozenset([by["held"]["id"]]))
    store._conn.execute(
        "UPDATE cards SET decision_question = 'which?' WHERE id = ?",
        (by["decision"]["id"],))
    other = store.create({"title": "later", "project": "bob",
                          "root": train.repo, "prompt": "go",
                          "column_name": "backlog"})[0]
    store.update(by["waits"]["id"], {"blocked_by": other["id"]}, bump=False)
    refusal = d._merge_manual_refusal
    train.monkeypatch.setattr(
        d, "_merge_manual_refusal", lambda card, **kw:
        merges.MANUAL_OPEN_REFUSAL if card["id"] == by["unsettled"]["id"]
        else refusal(card, **kw))
    await train.flush()
    assert train.landed() == [alpha["id"], omega["id"]]
    assert all(train.row(c)["merge_state"] != "merged" for c in out)


@pytest.mark.asyncio
async def test_the_flag_switches_trains_off(train):
    alpha, _beta = await _shipped(train, "alpha", "beta")
    train.monkeypatch.setattr(feature_flags, "enabled",
                              lambda name: name == "merge-one-by-one")
    await train.flush()
    assert train.landed() == [alpha["id"]] and _waits(train) == {"beta"}


@pytest.mark.asyncio
async def test_a_clash_leaves_the_later_card_in_the_line(train):
    train.monkeypatch.setattr(train.d, "_lane_related_sync",
                              lambda *a: (False, ""))
    alpha, beta, gamma = await _shipped(
        train, "alpha", "beta", "gamma",
        files={n: (n + ".txt", "one.txt") for n in ("alpha", "beta")})
    await train.flush()
    assert train.landed() == [alpha["id"], gamma["id"]]
    assert len(train.checks()) == 1
    assert _waits(train) == {"beta"} and train.row(beta)["merge_state"] == ""


@pytest.mark.asyncio
async def test_related_to_a_card_aboard_waits_and_then_has_its_second_look(train):
    relation = train.d._lane_related_sync
    train.monkeypatch.setattr(train.d, "_lane_related_sync",
                              lambda *a: (False, ""))
    alpha, beta = await train.card("alpha"), await train.card("beta")
    _edit_shared(alpha, 2)
    _edit_shared(beta, 25)
    for card in (alpha, beta):
        await train.press(card)
    for card in (alpha, beta):
        await train.ship(card)
    train.monkeypatch.setattr(train.d, "_lane_related_sync", relation)
    await train.flush()
    assert train.landed() == [alpha["id"]] and _waits(train) == {"beta"}
    # Another train passes: beta's look starts then, not after it.
    gamma = await train.card("gamma")
    await train.press(gamma)
    await train.ship(gamma)
    train.d._review_merge_pending = dict(
        reversed(list(train.d._review_merge_pending.items())))
    train.monkeypatch.setattr(
        train.d, "_lane_landing_order", lambda pending: _first(
            pending, gamma["id"]))
    await train.flush()
    assert train.landed() == [alpha["id"], gamma["id"]]
    assert train.reviewing(beta) and "alpha" in train.prompt()


async def _first(pending, cid):
    return sorted(pending, key=lambda row: row[0] != cid)


@pytest.mark.asyncio
async def test_main_moved_under_the_train_lands_it_again(train):
    cards = await _shipped(train, "alpha", "beta")
    train.set("move")
    await train.flush()
    assert train.landed() == [] and _waits(train) == {"alpha", "beta"}
    tries = {train.store.get(c)["title"]: e.get("tries")
             for c, e in train.d._review_merge_pending.items()}
    assert tries == {"alpha": 1, "beta": None}  # one try, not one each
    os.remove(os.path.join(train.repo, ".dark-army", "move"))
    await train.flush()
    assert train.landed() == [c["id"] for c in cards]
    assert len(train.checks()) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("moved", [False, True])
async def test_a_restart_in_the_middle_takes_every_card_back(train, moved):
    """`moved`: main moved, and nothing was written down yet."""
    cards = await _shipped(train, "alpha", "beta")
    d, land = train.d, train.d._merge_land

    async def cut(*_a, **_kw):
        raise asyncio.CancelledError

    if moved:
        d._merge_land = cut
    else:
        train.set("slow")
    d._review_attempts.clear()
    await d._flush_review_merge_pending()
    for _ in range(500):
        if train.checks():
            break
        await asyncio.sleep(0.02)
    for task in list(d._merge_tasks):
        if not moved:
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    saved = d._review_merge_state()
    assert set(saved["landing"]) == {c["id"] for c in cards}
    assert d._merging == {} and train.landed() == []
    d._merge_land = land
    d._review_merge_landing, d._review_merge_auto = {}, {}
    d._restore_review_merge_state(saved)
    assert _waits(train) == {"alpha", "beta"}
    if not moved:
        os.remove(os.path.join(train.repo, ".dark-army", "slow"))
    await train.flush()
    await train.flush()
    assert [train.row(c)["merge_state"] for c in cards] == ["merged"] * 2
    assert len(train.checks()) == (1 if moved else 2)
    assert len(_main(train)) == 2


# -- which card broke it: the real tools --

def test_the_guilty_commit_is_found_by_its_failing_tests(tmp_path, monkeypatch,
                                                         capsys):
    from tests.test_landing_check import _commit, lc
    root = tmp_path / "card"
    root.mkdir()
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(tmp_path / "queue" / "l"))
    (tmp_path / "queue").mkdir()
    for args in (("init", "-q", "-b", "main"),
                 ("config", "user.email", "t@example.com"),
                 ("config", "user.name", "t")):
        _git(root, *args)
    _commit(root, "a.txt")
    base = _git(root, "rev-parse", "HEAD").strip()
    # A "pytest" whose test t::<name> fails while host/<name> is there.
    fake = root / "host/.venv/bin/pytest"
    fake.parent.mkdir(parents=True)
    fake.write_text('#!/bin/sh\nfor n; do :; done\n[ ! -e "${n#t::}" ]\n')
    fake.chmod(0o755)
    commits = {}
    for name in ("one", "two", "three", "four"):
        _git(root, "checkout", "-q", "-b", name, base)
        _commit(root, f"host/{name}")
        _git(root, "checkout", "-q", "main")
        _git(root, "merge", "-q", "--no-ff", "-m", name, name)
        commits[name] = _git(root, "rev-parse", "HEAD").strip()
    ran: list = []

    def runner(argv, cwd, env):
        if any("train_blame" in a for a in argv):
            assert "--front" in argv
            return lc.run(argv[argv.index("--") + 1:], cwd, env)
        ran.append(argv)
        proof = lc.Proof()
        for line in (b"FAILED t::two - x", b"FAILED t::four - x",
                     b"FAILED t::gone - x", b"3 failed, 9 passed in 1s"):
            proof.hear(line)
        return 1, False, 0.0, 0.0, proof

    monkeypatch.setattr(lc, "queued", lambda _r, _l, command, _left:
                        ["--front", "--", *command])
    env = {"PATH": os.environ["PATH"], "DARK_ARMY_BRANCH": "four",
           "DARK_ARMY_WORKTREE": str(root), "DARK_ARMY_LANDS_ON": base}
    tools = os.path.dirname(lc.__file__)
    os.makedirs(root / "tools")
    os.symlink(os.path.join(tools, "train_blame.py"),
               root / "tools/train_blame.py")
    assert lc.main(root, env, runner) == 1
    assert len(ran) == 1
    said = capsys.readouterr().out.splitlines()
    assert [x for x in said if "fault" in x][-2:] == [
        "merge check: at fault: " + commits[n] for n in ("two", "four")]
    assert _git(root, "rev-parse", "HEAD").strip() == commits["four"]
    assert sys.modules["train_blame"].touching(
        base, str(root), "host/one", "host/three") \
        == [commits["one"], commits["three"]]
