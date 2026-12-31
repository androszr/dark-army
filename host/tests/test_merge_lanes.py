"""Side-by-side Review & merge: who may start, who lands next, what a landing
does when it cannot.

The seams are `test_merge_card.py`'s (a real `BoardStore`, a real git
repository, `dispatch.spawn_local` stubbed). The merge check is the real
managed landing text; the repository holds a stand-in for
`tools/landing_check.py` that writes down the main line's tip and exits with
the code the test set. No test runs a real suite.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time

import pytest

from dark_army_daemon import (daemon_merge_lanes, dispatch, enrollment,
                              merge_overlap, merges, paths, project_scripts,
                              worktrees)
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _git, _rev, _settle, _stub_spawn, _template_repo, _trust,
    daemon, repo)
from tests.test_review_merge import (  # noqa: F401  (helpers)
    _SHIP, _SHIP_ONE_WAY, _snap, _stub_close)

STAND_IN = '''\
import os, subprocess, sys, time
root = os.environ["DARK_ARMY_ROOT"]
def git(*a): return subprocess.check_output(["git", "-C", root, *a]).decode()
def read(name, default=""):
    path = os.path.join(root, ".dark-army", name)
    return open(path).read() if os.path.exists(path) else default
open(os.path.join(root, ".dark-army", "seen"), "a").write(git("rev-parse", "main"))
open(os.path.join(root, ".dark-army", "budget"), "a").write(
    os.environ.get("DARK_ARMY_CHECK_SECONDS", "none") + "\\n")
if read("sleep"): time.sleep(float(read("sleep")))
if read("vanish"): os.remove(os.path.join(root, ".dark-army", read("vanish")))
if read("move"): git("commit", "-q", "--allow-empty", "-m", "moved")
print("merge check: 1 gate(s) to check")
print("merge check: host_tests", flush=True)
print(read("say"))
code = int(read("exit", "0"))
if read("only") and not os.path.exists(
        os.path.join(os.environ["DARK_ARMY_WORKTREE"], read("only"))): code = 0
if code == 75: print("suite lock: gave up after 15m 0s waiting")
elif code: print("merge check: host_tests failed (exit %d)" % code)
sys.exit(code)
'''
BODY = "".join(f"line {n}\n" for n in range(30))


class Side:
    def __init__(self, d, store, repo, monkeypatch):
        self.d, self.store, self.repo = d, store, repo
        self.monkeypatch = monkeypatch
        self.opened: list = []
        self.events: list = []
        _stub_spawn(d, monkeypatch, repo, self.opened)
        self.closed = _stub_close(d, monkeypatch)
        monkeypatch.setattr(d, "_lane_map_sync",
                            lambda root, query, timeout=None: [])
        real = d._log_card_event

        def log(card, kind, session_id="", **detail):
            self.events.append((kind, str((card or {}).get("id")), detail))
            real(card, kind, session_id, **detail)

        monkeypatch.setattr(d, "_log_card_event", log)

    def set(self, name, value=""):
        path = os.path.join(self.repo, ".dark-army", name)
        with open(path, "w") as handle:
            handle.write(str(value))

    def checks(self):
        path = os.path.join(self.repo, ".dark-army", "seen")
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return handle.read().split()

    async def card(self, title, *files, **kw):
        files = files or (f"{title}.txt",)
        card = await _done_card(self.d, self.store, self.repo, title,
                                file=files[0], **kw)
        path = card["worktree_path"]
        for rel in files[1:]:
            with open(os.path.join(path, rel), "w") as handle:
                handle.write(f"{title}\n")
        if len(files) > 1:
            _git(path, "add", ".")
            _git(path, "commit", "-q", "-m", "more")
        return self.store.get(card["id"])

    async def press(self, card, sid=None):
        ok, detail = await self.d.review_merge_card(card["id"])
        assert ok, detail
        entry = self.d._consults.get(card["id"])
        if entry:
            entry["session_id"] = sid or f"rm-{card['title']}"
        return detail

    async def ship(self, card, answer=_SHIP):
        sid = self.d._consults[card["id"]]["session_id"]
        _msg, detail = await self.d.answer_card_by_session(sid, answer)
        assert detail == "answered"

    async def flush(self):
        self.d._review_attempts.clear()  # inside the start cooldown
        await self.d._flush_review_merge_pending()
        await _settle(self.d)

    async def flush_line(self):
        self.d._review_attempts.clear()
        await self.d._flush_card_press_waiting()

    def landed(self):
        return [c for k, c, _d in self.events if k == "card_merged"]

    def row(self, card):
        return self.store.get(card["id"])

    def line(self, card):
        return _snap(self.d, self.store, card["id"]).get("merge_line", "")

    def reviewing(self, card):
        return card["id"] in self.d._consults

    def prompt(self):
        return " ".join(self.opened[-1]["argv"])


def _project(repo, monkeypatch, *, own=True, script=True):
    tools = os.path.join(repo, "tools")
    os.makedirs(tools, exist_ok=True)
    with open(os.path.join(tools, "landing_check.py"), "w") as handle:
        handle.write(STAND_IN)
    with open(os.path.join(repo, "shared.txt"), "w") as handle:
        handle.write(BODY)
    _git(repo, "add", "tools", "shared.txt")
    _git(repo, "commit", "-q", "-m", "the landing tool")
    private = os.path.join(repo, ".dark-army")
    os.makedirs(private, exist_ok=True)
    with open(os.path.join(private, ".gitignore"), "w") as handle:
        handle.write("*\n")
    monkeypatch.setattr(enrollment, "self_root",
                        lambda: repo if own else "/somewhere/else")
    if script:
        assert project_scripts.ensure_landing(repo)


@pytest.fixture
def side(daemon, repo, monkeypatch):
    d, store = daemon
    _project(repo, monkeypatch)
    return Side(d, store, repo, monkeypatch)


def _edit_shared(card, line):
    """A second commit on the card's branch, on one line of `shared.txt`."""
    path = card["worktree_path"]
    with open(os.path.join(path, "shared.txt"), "w") as handle:
        handle.write(BODY.replace(f"line {line}\n", f"line {line} changed\n"))
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "shared")


def _tip(side, card):
    return _git(side.repo, "rev-parse", card["worktree_branch"]).strip()


async def _two(side, *, related=False):
    a, b = await side.card("alpha"), await side.card("beta")
    if related:
        _edit_shared(a, 2)
        _edit_shared(b, 25)
    return side.row(a), side.row(b)


def _alone(side, card):
    """This SHIP lands without company (`daemon_merge_train`)."""
    side.d._review_merge_pending[card["id"]]["alone"] = True


async def _both_shipped(side, *, related=False):
    """Two cards reviewed side by side (when related, the second was pressed
    after the first had shipped)."""
    a, b = await _two(side, related=related)
    await side.press(a)
    if related:
        relation = side.d._lane_related_sync
        side.monkeypatch.setattr(side.d, "_lane_related_sync",
                                 lambda *a: (False, ""))
        await side.press(b)
        side.monkeypatch.setattr(side.d, "_lane_related_sync", relation)
    else:
        await side.press(b)
    await side.ship(a)
    await side.ship(b)
    return a, b


# -- who may start --

@pytest.mark.asyncio
async def test_two_unrelated_cards_are_reviewed_side_by_side(side):
    a, b = await _two(side)
    await side.press(a)
    assert "never run the whole host suite" in side.prompt()
    assert "nor the whole panel or phone suite" in side.prompt()
    assert side.line(a) == ""
    await side.press(b)
    assert side.reviewing(a) and side.reviewing(b)
    assert side.line(b) == merges.REVIEW_BESIDE_LINE.format("alpha")
    assert side.line(a) == merges.REVIEW_BESIDE_LINE.format("beta")


@pytest.mark.asyncio
async def test_a_third_waits_for_a_place(side):
    a, b = await _two(side)
    c = await side.card("gamma")
    await side.press(a)
    await side.press(b)
    assert await side.press(c) == merges.REVIEW_MERGE_QUEUED_NOTE
    assert not side.reviewing(c)
    assert side.line(c) == merges.REVIEW_WAITING_PLACE_LINE
    await side.ship(a)
    await side.flush()
    await side.flush_line()
    assert side.reviewing(c)


@pytest.mark.asyncio
async def test_a_related_press_waits_and_names_the_card(side):
    a, b = await _two(side, related=True)
    await side.press(a)
    assert await side.press(b) == merges.REVIEW_MERGE_QUEUED_NOTE
    assert not side.reviewing(b)
    assert side.line(b) == merges.REVIEW_WAITING_RELATED_LINE.format("alpha")


@pytest.mark.asyncio
async def test_an_unrelated_card_passes_a_waiting_one(side):
    a, b = await _two(side, related=True)
    c = await side.card("gamma")
    await side.press(a)
    await side.press(b)
    await side.press(c)
    assert side.reviewing(c) and not side.reviewing(b)


@pytest.mark.asyncio
async def test_a_card_related_to_a_waiting_one_never_passes_it(side):
    a = await side.card("alpha", "one.txt")
    b = await side.card("beta", "one.txt", "two.txt")
    c = await side.card("gamma", "two.txt")
    await side.press(a)
    await side.press(b)
    await side.press(c)
    assert not side.reviewing(b) and not side.reviewing(c)
    assert side.line(c) == merges.REVIEW_WAITING_RELATED_LINE.format("beta")


@pytest.mark.asyncio
async def test_an_entry_from_the_old_version_holds_the_line_alone(side):
    a, b = await _two(side)
    await side.press(a)
    del side.d._consults[a["id"]]["lanes"]
    await side.press(b)
    assert not side.reviewing(b)


@pytest.mark.asyncio
async def test_a_helper_that_vanishes_frees_its_own_lane_only(side):
    a, b = await _two(side)
    c = await side.card("gamma")
    await side.press(a)
    await side.press(b)
    await side.press(c)
    side.d._drop_consult(a["id"], "the helper left without answering")
    await side.flush_line()
    assert side.reviewing(b) and side.reviewing(c) and not side.reviewing(a)


@pytest.mark.asyncio
async def test_during_a_landing_the_helpers_start_and_merge_does_not(side):
    a, b = await _two(side)
    c = await side.card("gamma")
    side.d._merging = {a["id"]: {"root": a["root"], "since": time.time(),
                                 "token": "t", "lanes": True}}
    assert _snap(side.d, side.store, b["id"])["review_merge_offered"] is True
    assert _snap(side.d, side.store, b["id"])["merge_offered"] is False
    assert (await side.d.merge_card(b["id"]))[1] \
        == merges.PROJECT_MERGING_REFUSAL
    await side.press(b)
    assert side.reviewing(b)
    side.store.record_merge(c["id"], "checks_failed", "red")
    ok, detail = await side.d.fix_merge_card(c["id"])
    assert ok, detail


# -- who lands next --

@pytest.mark.asyncio
async def test_cards_land_in_ship_order(side):
    a, b = await _two(side)
    await side.press(a)
    await side.press(b)
    await side.ship(b)
    await side.ship(a)
    assert side.line(a) == merges.LANDING_WAITING_LINE.format("2nd")
    assert side.line(b) == merges.LANDING_WAITING_LINE.format("1st")
    await side.flush()
    assert side.landed() == [b["id"], a["id"]]


@pytest.mark.asyncio
async def test_the_card_others_wait_for_lands_first(side):
    a, b = await _two(side)
    other = side.store.create({"title": "later", "project": "bob",
                               "root": side.repo, "prompt": "go",
                               "column_name": "backlog"})[0]
    side.store.update(other["id"], {"blocked_by": b["id"]}, bump=False)
    await side.press(a)
    await side.press(b)
    await side.ship(a)
    await side.ship(b)
    await side.flush()
    await side.flush()
    assert side.landed() == [b["id"], a["id"]]


@pytest.mark.asyncio
async def test_a_terminal_that_will_not_close_does_not_hold_the_next(side):
    a, b = await _both_shipped(side)
    side.d._agents_snapshot_cache = {"running": [
        {"session_id": "rm-alpha", "cwd": a["worktree_path"]}]}
    await side.flush()
    assert side.row(b)["merge_state"] == "merged"
    assert a["id"] in side.d._review_merge_pending
    # The reviewer adds nothing to the landing line; anybody else is named.
    assert "It lands once" not in side.line(a)
    side.d._agents_snapshot_cache = {"running": [
        {"session_id": "other", "cwd": a["worktree_path"],
         "nickname": "Rook"}]}
    await side.flush()
    assert side.line(a).endswith(
        " It lands once Rook has left the card's folder.")
    # A wait whose clock is forgotten forgets the name too.
    side.d._agents_snapshot_cache = {}
    side.d._merging = {"x": {"root": a["root"], "since": time.time(),
                             "token": "t"}}
    await side.flush()
    assert "Rook" not in side.line(a)


@pytest.mark.asyncio
async def test_a_ship_behind_a_long_landing_does_not_time_out(side):
    a, b = await _both_shipped(side)
    side.d._review_merge_pending[b["id"]]["since"] = time.time() - 20 * 60
    side.d._merging = {a["id"]: {"root": a["root"], "since": time.time(),
                                 "token": "t"}}
    await side.flush()
    assert b["id"] in side.d._review_merge_pending
    assert side.row(b)["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_merge_that_slips_in_leaves_the_ship_in_line(
        side, monkeypatch):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)

    async def refused(card_id, expected_tip=None, **kw):
        return False, merges.PROJECT_MERGING_REFUSAL

    monkeypatch.setattr(side.d, "merge_card", refused)
    await side.flush()
    assert a["id"] in side.d._review_merge_pending
    assert side.d._review_merge_landing == {}
    assert side.row(a)["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_related_card_landed_first_gets_a_second_look(side):
    a, b = await _both_shipped(side, related=True)
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"
    ran = len(side.checks())
    await side.flush()
    assert len(side.checks()) == ran          # no test ran
    assert side.row(b)["merge_state"] == ""   # no stop recorded
    assert side.reviewing(b)
    assert "alpha" in side.prompt()
    assert side.d._consults[b["id"]]["round"] == 1
    assert side.line(b) == merges.LANDED_FIRST_NOTE.format("alpha")


@pytest.mark.asyncio
async def test_an_unrelated_card_lands_on_the_commit_that_has_both(side):
    a, b = await _both_shipped(side)
    _alone(side, a)
    await side.flush()
    await side.flush()
    assert side.row(b)["merge_state"] == "merged"
    # Beta's check ran with alpha already in: its merge's first parent.
    assert side.checks()[-1] == _rev(side.repo, "main^1")
    assert len(side.checks()) == 2
    assert os.path.exists(os.path.join(side.repo, "alpha.txt"))
    assert os.path.exists(os.path.join(side.repo, "beta.txt"))


# -- what a landing does when it cannot --

@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["red", "lock", "timeout"])
async def test_main_never_moves_before_the_check_has_passed(
        side, monkeypatch, how):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    before = _rev(side.repo)
    if how == "timeout":
        side.set("sleep", "20")
        monkeypatch.setattr(merges, "LANDING_CHECK_TIMEOUT_SECONDS", 2.0)
    else:
        side.set("exit", 1 if how == "red" else 75)
    await side.flush()
    assert _rev(side.repo) == before
    assert side.checks() == [before]
    assert side.row(a)["merge_state"] != "merged"


def _budget(side):
    path = os.path.join(side.repo, ".dark-army", "budget")
    with open(path) as handle:
        return handle.read().split()


def _spy_limit(side):
    """Every run of a project script: its time limit and its extra variables."""
    seen = []
    real = side.d._exec_setup_script

    def run(*args, **kw):
        if kw.get("rel") == merges.MERGE_CHECK_SCRIPT:
            seen.append((kw.get("timeout"), kw.get("extra_env")))
        return real(*args, **kw)

    side.monkeypatch.setattr(side.d, "_exec_setup_script", run)
    return seen


@pytest.mark.asyncio
async def test_the_landing_is_told_its_longer_wait_timeout(side):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    seen = _spy_limit(side)
    await side.flush()
    assert seen == [(merges.LANDING_CHECK_TIMEOUT_SECONDS,
                     {"DARK_ARMY_CHECK_SECONDS": "6000"})]
    assert _budget(side) == ["6000"]


@pytest.mark.asyncio
async def test_the_backstop_timeout_is_never_red_and_is_not_retried(side, monkeypatch):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    before = _rev(side.repo)
    side.set("sleep", "20")
    monkeypatch.setattr(merges, "LANDING_CHECK_TIMEOUT_SECONDS", 6.0)
    await side.flush()
    await side.flush()
    row = side.row(a)
    assert _rev(side.repo) == before
    assert (row["merge_state"], row["merge_note"]) == (
        "blocked", merges.LANDING_TIMED_OUT_NOTE)
    assert side.d._review_merge_pending == {}
    assert len(side.opened) == 1 and len(side.checks()) == 1
    kinds = [(k, d.get("status"), d.get("reason")) for k, c, d in side.events
             if c == a["id"] and k.startswith("card_merge")]
    assert kinds == [("card_merge_check", "timed_out", None),
                     ("card_merge_blocked", None, None)]


@pytest.mark.asyncio
async def test_a_plain_merge_that_meets_the_backstop_timeout_says_so(side, monkeypatch):
    a, _b = await _two(side)
    side.set("sleep", "20")
    monkeypatch.setattr(merges, "LANDING_CHECK_TIMEOUT_SECONDS", 6.0)
    before = _rev(side.repo)
    assert (await side.d.merge_card(a["id"]))[0]
    await _settle(side.d)
    row = side.row(a)
    assert _rev(side.repo) == before
    assert (row["merge_state"], row["merge_note"]) == (
        "blocked", merges.LANDING_TIMED_OUT_NOTE)


@pytest.mark.asyncio
async def test_another_projects_check_keeps_its_timeout_and_is_red(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    _project(repo, monkeypatch, own=False)
    _trust(monkeypatch, tmp_path, repo)
    side = Side(d, store, repo, monkeypatch)
    a, _b = await _two(side)
    side.set("sleep", "20")
    monkeypatch.setattr(merges, "MERGE_CHECK_TIMEOUT_SECONDS", 6.0)
    seen = _spy_limit(side)
    assert (await side.d.merge_card(a["id"]))[0]
    await _settle(side.d)
    row = side.row(a)
    assert row["merge_state"] == "checks_failed"
    assert "timed out" in row["merge_note"]
    assert seen == [(6.0, None)]
    assert _budget(side) == ["none"]


@pytest.mark.asyncio
async def test_a_red_card_gets_its_next_round_and_the_next_card_lands(side):
    a, b = await _both_shipped(side)
    _alone(side, a)
    side.set("exit", 1)
    side.set("only", "alpha.txt")     # red for alpha's merge commit alone
    listed: list = []
    notify = side.d._notify_board
    side.monkeypatch.setattr(side.d, "_notify_board", lambda: (listed.extend(
        c["needs_you"] for c in side.d._board_state["cards"]
        if c["id"] == a["id"]), notify()))
    await side.flush()
    await side.flush()
    # A second round is Dark Army's own try: never listed on the way.
    assert listed and not any(listed)
    assert side.row(b)["merge_state"] == "merged"
    assert side.reviewing(a)
    assert "host tests" in side.prompt() and ".merge.log" in side.prompt()
    kinds = [(k, d.get("status"), d.get("reason")) for k, c, d in side.events
             if c == a["id"] and k.startswith("card_merge")]
    assert kinds == [("card_merge_check", "failed", None),
                     ("card_merge_blocked", None, "red")]


@pytest.mark.asyncio
async def test_a_red_card_whose_folder_stays_detached_gets_no_next_round(side):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    side.set("exit", 1)

    async def refused(_path, _branch):
        return False
    side.monkeypatch.setattr(side.d, "_merge_back_to_branch", refused)
    await side.flush()
    assert not side.reviewing(a)
    row = side.row(a)
    assert row["merge_state"] == "blocked"
    assert row["merge_note"] == merges.DETACHED_NOTE.format(
        row["worktree_path"])


@pytest.mark.asyncio
async def test_after_the_third_red_round_the_stop_stands_with_fix(side):
    a, _b = await _two(side)
    await side.press(a)
    side.d._consults[a["id"]]["round"] = merges.REVIEW_MERGE_MAX_ROUNDS - 1
    await side.ship(a)
    side.set("exit", 1)
    await side.flush()
    assert not side.reviewing(a)
    assert side.row(a)["merge_state"] == "checks_failed"
    assert merges.PRESS_AGAIN_SUFFIX in side.line(a)

    def listed():
        return next(c for c in side.d._build_board_state()["cards"]
                    if c["id"] == a["id"])["needs_you"]

    assert listed() is True
    assert (await side.d.review_merge_card(a["id"]))[0]
    assert listed() is False


@pytest.mark.asyncio
async def test_a_busy_queue_three_times_stops_in_words(side):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    side.set("exit", 75)
    for n in (1, 2):
        await side.flush()
        assert side.d._review_merge_pending[a["id"]]["tries"] == n
        assert side.row(a)["merge_state"] == ""
    await side.flush()
    assert side.d._review_merge_pending == {}
    assert side.row(a)["merge_note"] == merges.LANDING_BUSY_NOTE
    assert side.row(a)["merge_state"] == "blocked"
    assert len(side.opened) == 1      # no new review


@pytest.mark.asyncio
async def test_main_moved_during_the_check_lands_again_without_a_review(side):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    side.set("move", "1")
    await side.flush()
    assert side.row(a)["merge_state"] == ""
    assert a["id"] in side.d._review_merge_pending
    side.set("move", "")
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"
    assert len(side.opened) == 1 and len(side.checks()) == 2


@pytest.mark.asyncio
async def test_a_plain_merge_with_a_busy_queue_says_nothing_was_tested(side):
    a, _b = await _two(side)
    side.set("exit", 75)
    before = _rev(side.repo)
    assert (await side.d.merge_card(a["id"]))[0]
    await _settle(side.d)
    assert side.row(a)["merge_note"] == merges.CHECK_UNTESTED_NOTE
    assert side.row(a)["merge_state"] == "blocked"
    assert _rev(side.repo) == before


@pytest.mark.asyncio
async def test_the_landing_is_measured(side, caplog):
    a, _b = await _both_shipped(side)
    side.set("say", "test budget: host: 1.01 s over, inside the 10% (2.68 s); "
                    "6.2 of 10 s used")
    with caplog.at_level("INFO"):
        await side.flush()
    merged = next(d for k, c, d in side.events
                  if k == "card_merged" and c == a["id"])
    assert merged["beside"] is True and merged["rounds"] == 1
    assert merged["ready_seconds"] >= 0 and merged["review_seconds"] >= 0
    check = next(d for k, _c, d in side.events if k == "card_merge_check")
    assert (check["status"], check["mode"]) == ("passed", "landing")
    assert check["over_seconds"] == 1.01
    assert any("1.01 s over" in m["text"] for m in side.store.messages(a["id"]))
    assert "landing timing: card=" in caplog.text
    assert "check=passed" in caplog.text
    assert side.d._review_merge_landing == {}
    assert side.d._review_merge_history[0]["lanes"] is True


@pytest.mark.asyncio
async def test_a_stored_one_way_ship_waits_its_turn_to_land(side):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a, _SHIP_ONE_WAY)
    side.d._review_merge_pending = {}
    ok, detail = await side.d.review_merge_card(a["id"])
    assert ok, detail
    assert side.d._review_merge_pending[a["id"]]["lanes"] is True
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"


# -- big cards, the order, the reason and the quiet line --

BIG = "".join(f"word_{n:06d} = {n}\n" for n in range(20000))


@pytest.mark.asyncio
async def test_a_big_card_beside_an_unrelated_one(side):
    a = await side.card("alpha", "big.txt", text=BIG)
    b = await side.card("beta")
    await side.press(a)
    await side.press(b)
    assert side.reviewing(a) and side.reviewing(b)


def _wait_on(side, card, count=1):
    for n in range(count):
        other = side.store.create({
            "title": f"later {card['title']} {n}", "project": "bob",
            "root": side.repo, "prompt": "go", "column_name": "backlog"})[0]
        side.store.update(other["id"], {"blocked_by": card["id"]}, bump=False)


def _places(side, *cards):
    return [side.d._review_merge_place(side.row(c)) for c in cards]


@pytest.mark.asyncio
async def test_the_waited_for_order_is_the_line(side):
    a, b = await _two(side)
    c, d, e = [await side.card(n) for n in ("gamma", "delta", "epsilon")]
    _wait_on(side, d, 1)
    _wait_on(side, e, 2)
    await side.press(a)
    await side.press(b)
    for card in (c, d, e):
        await side.press(card)
    assert _places(side, e, d, c) == [1, 2, 3]
    await side.ship(a)
    await side.flush()
    await side.flush_line()
    assert side.reviewing(e) and not side.reviewing(c)


@pytest.mark.asyncio
async def test_a_late_card_passes_a_waiting_one_only_when_it_ranks_ahead(side):
    a = await side.card("alpha", "one.txt")
    b = await side.card("beta", "one.txt", "two.txt")
    low = await side.card("gamma", "two.txt")
    high = await side.card("delta", "two.txt", "three.txt")
    await side.press(a)
    await side.press(b)
    await side.press(low)
    assert not side.reviewing(low)
    side.store.update(high["id"], {"priority": "90"}, bump=False)
    await side.press(high)
    assert side.reviewing(high) and not side.reviewing(low)


@pytest.mark.asyncio
async def test_the_waited_for_order_is_the_landing_order(side):
    a, b = await _two(side)
    _wait_on(side, a, 1)
    _wait_on(side, b, 2)
    await side.press(a)
    await side.press(b)
    await side.ship(a)
    await side.ship(b)
    await side.flush()
    assert side.landed() == [b["id"], a["id"]]


@pytest.mark.asyncio
async def test_a_pair_that_could_not_be_compared_says_so(side, monkeypatch):
    tracked: list = []
    monkeypatch.setattr(side.d, "track_event",
                        lambda e, p=None, **kw: tracked.append((e, p)))
    monkeypatch.setattr(side.d, "_lane_map_sync", lambda *a, **k: None)
    a = await side.card("alpha", "alpha.py",
                        text="def alpha_function_name():\n    pass\n")
    b = await side.card("beta", "beta.py",
                        text="def beta_function_name():\n    pass\n")
    await side.press(a)
    await side.press(b)
    await side.flush_line()
    assert not side.reviewing(b)
    assert side.line(b) == merges.REVIEW_WAITING_UNSURE_LINE.format(
        "alpha", "the comparison did not answer")
    assert [p for e, p in tracked if e == "merge_pair_unsure"] \
        == [{"reason": "map_failed"}]


@pytest.mark.asyncio
async def test_a_quiet_line_starts_no_git_and_a_moved_branch_is_seen(side):
    a, b = await _two(side, related=True)
    await side.press(a)
    await side.press(b)
    await side.flush_line()
    calls: list = []
    real = side.d._git_blocking

    def counted(argv, *args, **kw):
        calls.append(argv)
        return real(argv, *args, **kw)

    side.monkeypatch.setattr(side.d, "_git_blocking", counted)
    await side.flush_line()
    assert calls == []
    _git(b["worktree_path"], "commit", "-q", "--allow-empty", "-m", "moved")
    await side.flush_line()
    assert calls


@pytest.mark.asyncio
async def test_a_pair_not_compared_yet_says_so(side):
    a, b = await _two(side)
    await side.press(a)
    side.d._lane_titles = {a["id"]: "alpha"}
    held = side.d._lane_block(b["id"], side.d._consults[a["id"]]["root"])
    assert held["why"] == "not_compared"
    side.d._card_press_waiting = {b["id"]: {
        "verb": "review_merge", "why": "queued", "held_by": held}}
    assert side.d._lane_line(side.row(b)) \
        == merges.REVIEW_WAITING_UNCOMPARED_LINE.format("alpha")


# -- everywhere else, today's line --

@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["no script", "edited", "not own"])
async def test_any_other_project_is_one_at_a_time(
        daemon, repo, monkeypatch, how):
    d, store = daemon
    _project(repo, monkeypatch, own=how != "not own", script=how != "no script")
    if how == "not own":
        monkeypatch.setattr(enrollment, "self_root", lambda: repo)
        project_scripts.ensure_landing(repo)
        monkeypatch.setattr(enrollment, "self_root", lambda: "/elsewhere")
    if how == "edited":
        with open(os.path.join(repo, merges.MERGE_CHECK_SCRIPT), "a") as fh:
            fh.write("# mine\n")
    s = Side(d, store, repo, monkeypatch)
    a, b = await _two(s)
    await s.press(a)
    assert "run each of those suites whole" in s.prompt()
    assert "lanes" not in d._consults[a["id"]]
    assert await s.press(b) == merges.REVIEW_MERGE_QUEUED_NOTE
    assert not s.reviewing(b)
    assert s.line(b) == merges.REVIEW_MERGE_PLACE_LINE.format("1st")


@pytest.mark.asyncio
async def test_a_red_check_in_another_project_goes_round_by_itself(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    _project(repo, monkeypatch)
    monkeypatch.setattr(enrollment, "self_root", lambda: "/elsewhere")
    _trust(monkeypatch, tmp_path, repo)
    s = Side(d, store, repo, monkeypatch)
    a = await s.card("alpha")
    s.set("exit", 1)
    for round_ in range(merges.REVIEW_MERGE_MAX_ROUNDS):
        if round_ == 0:
            await s.press(a)
        assert s.d._consults[a["id"]]["round"] == round_
        s.d._consults[a["id"]]["session_id"] = "rm-%d" % round_
        await s.ship(a)
        await s.flush()
        await _settle(s.d)
    assert not s.reviewing(a)
    assert s.row(a)["merge_state"] == "checks_failed"
    assert "own checks failed on the merge commit" in s.prompt()


# -- no landing check, no landing --

def _break_script(side, how):
    path = os.path.join(side.repo, project_scripts.MERGE_CHECK_REL)
    if how == "deleted":
        os.remove(path)
    else:
        with open(path, "a") as handle:
            handle.write("exit 0\n")


def _assert_stopped(side, card, before):
    assert _rev(side.repo) == before
    assert side.row(card)["merge_state"] == "blocked"
    assert side.row(card)["merge_note"] == merges.LANDING_SCRIPT_NOTE


@pytest.mark.asyncio
@pytest.mark.parametrize("when, how", [
    ("during_review", "deleted"), ("after_ship", "deleted"),
    ("after_ship", "edited")])
async def test_a_missing_landing_check_moves_nothing(side, when, how):
    a, _b = await _two(side)
    await side.press(a)
    before = _rev(side.repo)
    if when == "during_review":
        _break_script(side, how)
    await side.ship(a)
    if when == "after_ship":
        _break_script(side, how)
    await side.flush()
    _assert_stopped(side, a, before)
    assert side.checks() == []


@pytest.mark.asyncio
async def test_a_landing_check_deleted_while_it_runs_moves_nothing(side):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    before = _rev(side.repo)
    side.set("vanish", "merge-check.sh")
    await side.flush()
    _assert_stopped(side, a, before)
    assert len(side.checks()) == 1
    assert not [k for k, _c, _d in side.events if k == "card_merge_check"]


@pytest.mark.asyncio
async def test_a_plain_merge_still_needs_the_landing_check(side):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    side.d._drop_review_merge_pending(a["id"])   # a lost pending merge
    saved = side.d._review_merge_state()
    assert saved["suite_skipped"] == [a["id"]]
    side.d._review_merge_suite_skipped = {}      # and a restart
    side.d._restore_review_merge_state(saved)
    _break_script(side, "deleted")
    before = _rev(side.repo)
    assert (await side.d.merge_card(a["id"]))[0]
    await _settle(side.d)
    _assert_stopped(side, a, before)
    # A review under the full orders runs every test, so it may merge.
    side.d._review_attempts.clear()
    await side.press(a)
    assert "never run the whole host suite" not in side.prompt()
    await side.ship(a)
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"


# -- a second look ends --

@pytest.mark.asyncio
async def test_a_one_way_ship_found_related_gets_a_second_review(side):
    a, b = await _two(side, related=True)
    await side.press(a)
    relation = side.d._lane_related_sync
    side.monkeypatch.setattr(side.d, "_lane_related_sync",
                             lambda *a: (False, ""))
    await side.press(b)
    side.monkeypatch.setattr(side.d, "_lane_related_sync", relation)
    await side.ship(a)
    await side.ship(b, _SHIP_ONE_WAY)
    await side.flush()
    opened = len(side.opened)
    await side.flush()
    assert side.reviewing(b)
    assert len(side.opened) == opened + 1
    assert side.d._consults[b["id"]]["round"] == 1
    assert b["id"] not in side.d._review_merge_pending


@pytest.mark.asyncio
async def test_a_refused_second_look_stops_in_words(side):
    a, b = await _both_shipped(side, related=True)
    await side.flush()

    async def refused(card_id, round_=0):
        return False, "No room for it."

    side.monkeypatch.setattr(side.d, "review_merge_card", refused)
    await side.flush()
    assert side.row(b)["merge_state"] == "blocked"
    assert side.row(b)["merge_note"] == \
        merges.REVIEW_MERGE_REFUSED_NOTE.format("No room for it.")


@pytest.mark.asyncio
async def test_a_wait_that_ended_is_not_counted_again(side, monkeypatch):
    a, _b = await _two(side)
    await side.press(a)
    await side.ship(a)
    side.d._review_merge_pending[a["id"]]["held_since"] = \
        time.time() - 20 * 60
    real = side.d._merge_gate_sync

    def busy_elsewhere(card, **kw):
        _refusal, *rest = real(card, **kw)
        return (merges.PROJECT_MERGING_REFUSAL, *rest)

    monkeypatch.setattr(side.d, "_merge_gate_sync", busy_elsewhere)
    await side.flush()
    assert "held_since" not in side.d._review_merge_pending[a["id"]]
    assert side.row(a)["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_card_that_could_not_be_compared_is_passed_while_it_only_waits(side):
    a, b = await _two(side, related=True)
    c = await side.card("gamma")
    await side.press(a)
    await side.press(b)
    real = side.d._lane_related_sync
    side.monkeypatch.setattr(
        side.d, "_lane_related_sync",
        lambda root, main, one, two: (True, merge_overlap.NO_MAP)
        if (one, two) == (_tip(side, c), _tip(side, b)) else real(root, main, one, two))
    waiting = side.d._card_press_waiting
    side.d._card_press_waiting = {
        b["id"]: {**waiting[b["id"]], "since": 1.0}}
    await side.press(c)
    assert not side.reviewing(c)  # it has waited too long to be passed again
    side.d._card_press_waiting = {
        **side.d._card_press_waiting, b["id"]: waiting[b["id"]]}
    await side.flush_line()
    assert side.reviewing(c) and not side.reviewing(b)


@pytest.mark.asyncio
async def test_a_landing_that_ran_tests_again_says_so_and_files_one_card(side):
    a, b = await _two(side)
    said: list = []
    real = side.d._board_call

    async def spy(name, *args, **kw):
        if name == "add_message":
            said.append(args)
        return await real(name, *args, **kw)

    side.monkeypatch.setattr(side.d, "_board_call", spy)
    log, script = (os.path.join(side.repo, n) for n in ("check.log", "check.sh"))
    used = "s over, inside the 10% (5.00 s); 9 of 10 s used"
    with open(script + ".out", "w") as handle:
        handle.write(f"test budget: host: 4.00 {used}\n"  # a train's two cards
                     f"test budget: host: 1.01 {used}\n"
                     f"test budget: panel: 2.00 {used}\n"  # then run again
                     f"merge check: test budget: panel: 0.00 {used}, measured in this run\n"
                     f"merge check: test budget: phone: 0.50 {used}\n"
                     + "x" * daemon_merge_lanes._LOG_TAIL_BYTES + "\n"
                     "merge check: timing test failed, not counted: tests/test_a.py::test_c\n"
                     "merge check: passed on rerun: tests/test_a.py::test_b\n"
                     "merge check: needs its own card: tests/test_a.py::test_b\n")
    with open(script, "w") as handle:
        handle.write(f"cat '{script}.out'\n")
    # A log this long is cut to its end before anybody reads it.
    side.monkeypatch.setattr(worktrees, "MAX_SETUP_LOG_BYTES",
                             daemon_merge_lanes._LOG_TAIL_BYTES + 100)
    side.monkeypatch.setattr(side.d, "_setup_script_file_check", lambda *_: "")
    side.monkeypatch.setattr(side.d, "_setup_script_git_refusal", lambda *_: "")
    side.monkeypatch.setattr(worktrees, "setup_script_path", lambda *_: script)
    side.d._exec_setup_script(side.repo, side.repo, a["id"], "", log_path=log)
    passed, needs = side.d._lane_reruns_sync(log)
    assert needs == ["tests/test_a.py::test_b"]
    assert passed == [*needs, "tests/test_a.py::test_c (a timing test)"]
    lines, over = side.d._lane_over_time_sync(log)
    assert over == 5.51  # both cards' lines; the panel's run again found none
    for _ in range(2):
        await side.d._lane_note_reruns(a, passed, needs)
        await side.d._lane_note_over_time([a, b], lines)
    assert "tests/test_a.py::test_b" in said[0][2]
    timed = [m for m in said if "inside the 10%" in m[2]]
    assert [m[0] for m in timed] == [a["id"], b["id"]]
    note = timed[0][2]
    assert "cards tested together" in note and "panel" not in note
    assert "4.00 s over" in note and "1.01 s over" in note
    filed = [c for c in side.store.cards()
             if c["title"].startswith("Test that fails when the Mac is busy")]
    assert len(filed) == 1 and filed[0]["column_name"] == "prep"


@pytest.mark.parametrize("held_by", ["nothing", "hand", "waits"])
def test_a_doubt_never_passes_a_card_placed_by_hand_or_waited_for(side, held_by):
    d = side.d
    d._lane_relations = {("c", "b"): (True, merge_overlap.TOO_BIG)}
    d._card_press_waiting = {"b": {"since": time.time()}}
    d._merge_hand_order = {"/r": ("b",)} if held_by == "hand" else {}
    d._line_facts = {"c": (0, 0, ("b",))} if held_by == "waits" else {}
    assert d._lane_ahead_holding("c", ["b"]) == (
        [] if held_by == "nothing" else ["b"])


@pytest.mark.parametrize("why, holds", [
    (merge_overlap.TOO_BIG, False), (merge_overlap.TOO_MANY, False),
    (merge_overlap.MAP_FAILED, False), (merge_overlap.UNREAD, False),
    (merge_overlap.SAME_FILE, True), (merge_overlap.USES, True),
    (merge_overlap.NAMES, True)])
def test_a_waiting_card_that_was_only_not_compared_is_passed_for_a_time(
        side, why, holds):
    d = side.d
    d._lane_relations = {("me", "other"): (True, why)}

    def ahead(waited):
        d._card_press_waiting = {"other": {
            "verb": "review_merge", "why": "queued",
            "since": time.time() - waited}}
        return d._lane_ahead_holding("me", ["other"])

    assert ahead(60) == (["other"] if holds else [])
    assert ahead(daemon_merge_lanes.PASSED_SECONDS + 60) == ["other"]


# -- the same reviewer repairs what the merge found --

REVIEWER = "0f0e0d0c-1111-4222-8333-444455556666"


async def _red_after(side, *, account="main", place=None, spent=False,
                     live=False):
    """A card whose reviewer said SHIP and whose landing then failed."""
    a = await side.card("alpha")
    folder = place or a["worktree_path"]
    where = os.path.join(side.repo, "..", "projects", re.sub(
        r"[^A-Za-z0-9]", "-", os.path.realpath(folder)))
    os.makedirs(where, exist_ok=True)
    talk = os.path.join(where, REVIEWER + ".jsonl")
    with open(talk, "w") as handle:
        handle.write("{}\n")
    side.monkeypatch.setattr(
        side.d, "_claude_transcript",
        lambda sid: talk if sid == REVIEWER else "")
    side.monkeypatch.setattr(side.d, "_session_account", lambda sid: account)
    await side.press(a, sid=REVIEWER)
    await side.ship(a)
    if spent:
        side.d._review_limit_stops = {REVIEWER: {
            "review": True, "account": "other-one",
            "until": time.time() + 900}}
    # What a closed terminal leaves behind for half an hour.
    side.d._agents_snapshot_cache = {"finished": [
        {"session_id": REVIEWER, "alive": live}]}
    side.set("exit", 1)
    await side.flush()
    assert side.reviewing(a)
    return a


@pytest.mark.asyncio
async def test_the_reviewer_that_said_ship_repairs_the_red_check(side):
    a = await _red_after(side)
    argv = side.opened[-1]["argv"]
    assert argv[argv.index("--resume") + 1] == REVIEWER
    assert merges.REVIEW_CONTINUED_ORDERS in argv[-1]
    assert "host tests" in argv[-1]
    entry = side.d._consults[a["id"]]
    assert entry["session_id"] == REVIEWER and entry["round"] == 1
    side.set("exit", 0)
    await side.ship(a)
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"


@pytest.mark.asyncio
@pytest.mark.parametrize("why", [
    {"account": "other"}, {"place": "/somewhere/else"}, {"spent": True},
    {"live": True}], ids=["an-account-dark-army-does-not-know",
                          "another-folder", "a-usage-limit", "still-open"])
async def test_a_reviewer_that_cannot_be_reopened_is_replaced(side, why):
    await _red_after(side, **why)
    argv = side.opened[-1]["argv"]
    assert "--resume" not in argv
    assert merges.REVIEW_CONTINUED_ORDERS not in argv[-1]
    assert "host tests" in argv[-1]


@pytest.mark.asyncio
@pytest.mark.parametrize("closes", [True, False])
async def test_a_reopened_reviewer_that_never_comes_is_replaced_once(
        side, closes):
    a = await _red_after(side)
    shut = []

    async def close(pid):
        shut.append(pid)
        return closes, ""
    side.monkeypatch.setattr(side.d, "_close_terminal_by_pid", close)
    side.d._consults[a["id"]]["shell_pid"] = os.getpid()
    opened = len(side.opened)
    side.d._review_attempts.clear()
    side.d._consults[a["id"]]["restored_at"] = time.time() - 500
    side.d._bind_consults({"running": [], "waiting": [], "sleeping": []},
                          time.time())
    await side.d._settle_ended_reviews()
    assert shut == [os.getpid()]
    if not closes:
        # Two reviewers in one folder is worse than a stop in words.
        assert len(side.opened) == opened
        assert side.row(a)["merge_note"] == merges.REVIEW_UNJUDGED_NOTE
        return
    assert len(side.opened) == opened + 1
    assert "--resume" not in side.opened[-1]["argv"]
    assert not side.d._consults[a["id"]].get("continued")
    assert side.d._consults[a["id"]]["round"] == 1


@pytest.mark.asyncio
async def test_an_answer_during_the_close_is_not_overridden(side):
    a = await _red_after(side)
    entry = side.d._consults[a["id"]]

    async def close(pid):
        entry["answering"] = True
        return True, ""
    side.monkeypatch.setattr(side.d, "_close_terminal_by_pid", close)
    entry.update(shell_pid=os.getpid(), ended="never_appeared")
    opened = len(side.opened)
    assert await side.d._settle_ended_review(a["id"], entry) is False
    assert side.d._consults[a["id"]] is entry
    assert len(side.opened) == opened


@pytest.mark.asyncio
async def test_an_unfinished_answer_goes_back_to_its_reviewer(side):
    a = await side.card("alpha")
    await side.press(a)
    sid = side.d._consults[a["id"]]["session_id"]
    for text, said in (("All good.", "first line"),
                       ("VERDICT: SHIP\nDone.", "Intent")):
        msg, detail = await side.d.answer_card_by_session(sid, text)
        assert msg is None and said in detail
        assert side.reviewing(a)
    await side.ship(a)
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"


@pytest.mark.parametrize("choice, spent, on, used", [
    ("auto", False, True, True), ("work", False, True, True),
    ("main", False, True, False), ("auto", True, True, False),
    ("auto", False, False, False)])
def test_a_reviewer_returns_only_to_an_account_it_may_use(
        side, choice, spent, on, used):
    d, now = side.d, time.time()
    account = {"id": "work", "label": "Work", "config_dir": "/w",
               "status": "current"}
    d.launch_accounts, d.launch_accounts_enabled = [account], on
    d.launch_account_choice = choice
    side.monkeypatch.setattr(d, "launch_account_readings", lambda now=None: {
        "work": {"seen_at": now}})
    side.monkeypatch.setattr(d, "_review_spent", lambda n: {
        "work": (now + 900, True)} if spent else {})
    found = d._reviewer_account("work")
    assert (found or {}).get("id") == ("work" if used else None)


@pytest.mark.parametrize("landing", [True, False])
def test_a_reviewer_is_told_to_repair_and_not_to_stop(landing):
    said = dispatch.review_merge_prompt(
        {"title": "x"}, branch="card/x", trunk="main", worktree="/w",
        landing_runs_all=landing)
    assert dispatch.REVIEW_REPAIR_ORDERS in said
    assert ("could not run for any other reason is a STOP" in said) is not landing
    assert ("kept you from running is no STOP" in said) is landing


# -- a stop that was the machine's keeps the review --

CAUSES = ("lock", "moved", "timed_out")
KEPT_NOTES = {"lock": merges.LANDING_BUSY_NOTE,
              "moved": merges.LANDING_MOVED_NOTE,
              "timed_out": merges.LANDING_TIMED_OUT_NOTE}


async def _machine_stop(side, card, cause="lock"):
    """The landing of a card that is waiting to land stops as `cause`, and
    the machine is well again afterwards."""
    if cause == "timed_out":
        limit = merges.LANDING_CHECK_TIMEOUT_SECONDS
        side.set("sleep", "20")
        side.monkeypatch.setattr(merges, "LANDING_CHECK_TIMEOUT_SECONDS", 6.0)
        await side.flush()
        side.monkeypatch.setattr(merges, "LANDING_CHECK_TIMEOUT_SECONDS",
                                 limit)
        side.set("sleep", "")
    else:
        name, value = ("exit", 75) if cause == "lock" else ("move", "1")
        side.set(name, value)
        for _try in range(merges.LANDING_RETRIES):
            await side.flush()
        side.set(name, "0" if cause == "lock" else "")
    row = side.row(card)
    assert (row["merge_state"], row["merge_note"]) == (
        "blocked", KEPT_NOTES[cause])


async def _kept(side, cause="lock", card=None):
    """A card whose review passed and whose merge only the machine stopped."""
    card = card or await side.card("alpha")
    await side.press(card)
    await side.ship(card)
    await _machine_stop(side, card, cause)
    assert side.d._review_merge_kept[card["id"]] == {
        "cause": cause, "tip": _tip(side, card), "note": KEPT_NOTES[cause]}
    return side.row(card)


async def _press_reviews(side, card):
    """The next press opens a reviewer and arms nothing."""
    opened = len(side.opened)
    side.d._review_attempts.clear()
    await side.press(card)
    assert side.reviewing(card) and len(side.opened) == opened + 1
    assert card["id"] not in side.d._review_merge_pending
    assert card["id"] not in side.d._review_merge_kept


def _tracked(side):
    seen: list = []
    side.monkeypatch.setattr(
        side.d, "track_event",
        lambda name, props=None, **kw: seen.append((name, props))
        if "kept" in name else None)
    return seen


def _forget(side):
    """What a restart loses."""
    for name in ("_consults", "_review_merge_pending", "_card_press_waiting",
                 "_review_merge_landing", "_review_merge_kept",
                 "_review_merge_suite_skipped", "_review_merge_meta"):
        setattr(side.d, name, {})
    side.d._review_merge_saved = None


def _on_disk():
    return json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())


def _change_main(side, line):
    with open(os.path.join(side.repo, "shared.txt"), "w") as handle:
        handle.write(BODY.replace(f"line {line}\n", f"line {line} on main\n"))
    _git(side.repo, "commit", "-q", "-am", "main moved on")


@pytest.mark.asyncio
@pytest.mark.parametrize("cause", CAUSES)
async def test_kept_review_lands_on_the_next_press(side, cause):
    a = await _kept(side, cause)
    ran = len(side.checks())
    assert await side.press(a) == merges.KEPT_REVIEW_PRESS_NOTE
    assert not side.reviewing(a)
    assert side.row(a)["merge_state"] == ""
    assert side.line(a) == merges.LANDING_WAITING_LINE.format("1st")
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"
    assert len(side.opened) == 1 and len(side.checks()) == ran + 1
    assert side.d._review_merge_kept == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("late", [False, True], ids=["together", "late"])
async def test_kept_review_lands_once_for_two_presses(side, late):
    a = await _kept(side)
    ran, first = len(side.checks()), []
    if late:
        # The first press goes all the way while the second, which read the
        # card before it, is still at the gate.
        gate = side.d._helper_gate

        async def slow(card_id, **kw):
            read = await gate(card_id, **kw)
            if not first:
                first.append(None)
                first[0] = await side.d.review_merge_card(a["id"])
            return read

        side.monkeypatch.setattr(side.d, "_helper_gate", slow)
        answers = [await side.d.review_merge_card(a["id"]), first[0]]
    else:
        answers = await asyncio.gather(
            *(side.d.review_merge_card(a["id"]) for _ in range(2)))
    assert sorted(answers) == [
        (False, merges.REVIEW_MERGE_PENDING_REFUSAL),
        (True, merges.KEPT_REVIEW_PRESS_NOTE)]
    await side.flush()
    await side.flush()
    assert side.landed() == [a["id"]]
    assert len(side.opened) == 1 and len(side.checks()) == ran + 1


@pytest.mark.asyncio
async def test_kept_review_lands_only_on_a_press_and_is_kept_again(side):
    a = await _kept(side)
    ran = len(side.checks())
    for _ in range(4):
        await side.flush()
        await side.flush_line()
    assert len(side.checks()) == ran        # Dark Army never presses it
    await side.press(a)
    await _machine_stop(side, a)
    assert side.d._review_merge_kept[a["id"]]["cause"] == "lock"
    await side.press(a)
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"
    assert len(side.opened) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("cause", CAUSES)
async def test_kept_review_tip_moved_before_the_press_is_reviewed(side, cause):
    a = await _kept(side, cause)
    seen = _tracked(side)
    _git(a["worktree_path"], "commit", "-q", "--allow-empty", "-m", "later")
    await _press_reviews(side, a)
    assert seen == [("merge_kept_review_pressed",
                     {"outcome": "reviewed_again", "cause": cause})]


@pytest.mark.asyncio
async def test_kept_review_tip_moved_after_the_press_lands_nothing(side):
    a = await _kept(side)
    before, ran = _rev(side.repo), len(side.checks())
    await side.press(a)
    _git(a["worktree_path"], "commit", "-q", "--allow-empty", "-m", "later")
    await side.flush()
    assert side.row(a)["merge_note"] == merges.REVIEW_MERGE_TIP_MOVED_NOTE
    assert _rev(side.repo) == before and len(side.checks()) == ran


@pytest.mark.asyncio
async def test_kept_review_tip_that_is_not_the_reviewed_one_is_not_used(side):
    a = await _kept(side)
    row = side.d._review_merge_kept[a["id"]]
    side.d._review_merge_kept = {a["id"]: {**row, "tip": _rev(side.repo)}}
    opened = len(side.opened)
    side.d._review_attempts.clear()
    await side.press(a)
    assert side.reviewing(a) and len(side.opened) == opened + 1
    assert side.d._review_merge_pending == {}


@pytest.mark.asyncio
async def test_kept_review_tip_git_cannot_read_leaves_the_record(side):
    a = await _kept(side)
    real, asked = side.d._merge_tip, []

    async def silent(root, ref):
        asked.append(ref)
        return "" if len(asked) == 1 else await real(root, ref)

    side.monkeypatch.setattr(side.d, "_merge_tip", silent)
    side.monkeypatch.setattr(side.d, "_review_account",
                             lambda: (None, None, None))
    await side.d.review_merge_card(a["id"])
    assert a["id"] in side.d._review_merge_kept
    assert side.d._review_merge_pending == {}


@pytest.mark.asyncio
async def test_kept_review_checks_run_whole_on_the_new_merge_commit(side):
    a = await _kept(side)
    _git(side.repo, "commit", "-q", "--allow-empty", "-m", "main went on")
    limits, before = _spy_limit(side), _rev(side.repo)
    await side.press(a)
    await side.flush()
    assert limits == [(merges.LANDING_CHECK_TIMEOUT_SECONDS,
                       {"DARK_ARMY_CHECK_SECONDS": "6000"})]
    assert side.checks()[-1] == before == _rev(side.repo, "main^1")
    assert side.row(a)["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_kept_review_checks_that_go_red_stop_it(side):
    a = await _kept(side)
    before = _rev(side.repo)
    await side.press(a)
    side.set("exit", 1)
    side.d._review_attempts.clear()
    await side.flush()
    assert _rev(side.repo) == before
    assert ("card_merge_blocked", a["id"],
            {"state": "checks_failed", "reason": "red"}) in side.events
    assert a["id"] not in side.d._review_merge_kept
    assert side.reviewing(a)                # its own repair round
    assert side.d._consults[a["id"]]["round"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["before_press", "after_press"])
async def test_kept_review_checks_missing_moves_nothing(side, when):
    a = await _kept(side)
    before, ran = _rev(side.repo), len(side.checks())
    if when == "before_press":
        _break_script(side, "deleted")
        await _press_reviews(side, a)
        assert "never run the whole host suite" not in side.prompt()
    else:
        await side.press(a)
        _break_script(side, "deleted")
        await side.flush()
        _assert_stopped(side, a, before)
        assert a["id"] not in side.d._review_merge_kept
    assert _rev(side.repo) == before and len(side.checks()) == ran


@pytest.mark.asyncio
@pytest.mark.parametrize("related", [True, False])
async def test_kept_review_second_look(side, related):
    a, b = await _two(side, related=related)
    b = await _kept(side, card=b)
    await side.press(a)
    await side.ship(a)
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"
    ran, opened = len(side.checks()), len(side.opened)
    assert await side.press(b) == merges.KEPT_REVIEW_PRESS_NOTE
    side.d._review_attempts.clear()
    await side.flush()
    if not related:
        assert side.row(b)["merge_state"] == "merged"
        assert len(side.opened) == opened
        return
    assert len(side.checks()) == ran        # no test ran for it
    assert side.row(b)["merge_state"] == ""
    assert side.reviewing(b) and len(side.opened) == opened + 1
    assert side.d._consults[b["id"]]["round"] == 1
    assert "alpha" in side.prompt()


@pytest.mark.asyncio
async def test_kept_review_second_look_of_its_own_is_always_a_review(side):
    a = await _kept(side)
    side.d._review_attempts.clear()
    ok, detail = await side.d.review_merge_card(a["id"], round_=1)
    assert ok, detail
    assert side.reviewing(a) and side.d._review_merge_pending == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("how", [
    "red", "red_after_busy", "conflict", "stop", "rounds_used",
    "second_look_refused", "detached", "plain_merge"])
async def test_kept_review_never_for_a_stop_about_the_card(side, how):
    a = await side.card("alpha")
    if how in ("conflict", "rounds_used", "second_look_refused"):
        _edit_shared(a, 2)
    await side.press(a)
    if how != "second_look_refused":
        # The last round, so the stop stands for the person's press.
        side.d._consults[a["id"]]["round"] = \
            merges.REVIEW_MERGE_MAX_ROUNDS - 1
    await side.ship(a, "VERDICT: STOP - it loses a row." if how == "stop"
                    else _SHIP)
    state, note = "blocked", None
    if how in ("red", "red_after_busy"):
        state = "checks_failed"
        if how == "red_after_busy":
            side.set("exit", 75)
            await side.flush()
            await side.flush()
        side.set("exit", 1)
        await side.flush()
    elif how == "conflict":
        state = "conflict"
        _change_main(side, 2)
        await side.flush()
    elif how == "stop":
        state = ""
        await side.flush()
    elif how == "rounds_used":
        note = merges.LANDING_ROUNDS_NOTE
        _change_main(side, 25)
        await side.flush()
    elif how == "second_look_refused":
        note = merges.REVIEW_MERGE_REFUSED_NOTE.format("No room for it.")
        _change_main(side, 25)
        press = side.d.review_merge_card

        async def refused(card_id, round_=0):
            return False, "No room for it."

        side.monkeypatch.setattr(side.d, "review_merge_card", refused)
        await side.flush()
        side.monkeypatch.setattr(side.d, "review_merge_card", press)
    elif how == "detached":
        note = merges.DETACHED_NOTE.format(a["worktree_path"])
        back, limit = (side.d._merge_back_to_branch,
                       merges.LANDING_CHECK_TIMEOUT_SECONDS)

        async def stays(_path, _branch):
            return False

        side.monkeypatch.setattr(side.d, "_merge_back_to_branch", stays)
        side.set("sleep", "20")
        side.monkeypatch.setattr(merges, "LANDING_CHECK_TIMEOUT_SECONDS", 2.0)
        await side.flush()
        side.monkeypatch.setattr(side.d, "_merge_back_to_branch", back)
        side.monkeypatch.setattr(merges, "LANDING_CHECK_TIMEOUT_SECONDS",
                                 limit)
    else:
        note = merges.CHECK_UNTESTED_NOTE
        side.d._drop_review_merge_pending(a["id"])
        side.set("exit", 75)
        assert (await side.d.merge_card(a["id"]))[0]
        await _settle(side.d)
    assert side.row(a)["merge_state"] == state
    assert note is None or side.row(a)["merge_note"] == note
    assert side.d._review_merge_kept == {}
    assert merges.KEPT_REVIEW_SUFFIX not in side.line(a)
    await _press_reviews(side, a)


@pytest.mark.asyncio
async def test_kept_review_never_passes_an_open_hand_check(side):
    a = await _kept(side)
    side.store._conn.execute("UPDATE cards SET manual_steps = 'look at it' "
                             "WHERE id = ?", (a["id"],))
    side.store._conn.commit()
    await _press_reviews(side, a)


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["before_press", "after_press"])
async def test_kept_review_restart_still_opens_no_reviewer(side, when):
    a = await _kept(side)
    if when == "after_press":
        await side.press(a)
    saved = _on_disk()                      # written with no other save
    _forget(side)
    side.d._restore_review_merge_state(saved)
    if when == "before_press":
        assert merges.KEPT_REVIEW_SUFFIX in side.line(a)
        await side.press(a)
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"
    assert len(side.opened) == 1


@pytest.mark.asyncio
async def test_kept_review_restart_at_the_press_leaves_a_landing(side):
    """The landing is on disk before the stop goes from the card."""
    a = await _kept(side)
    real, seen = side.d._board_call, []

    async def spy(name, *args, **kw):
        if name == "record_merge" and args[1] == "":
            seen.append(_on_disk())
        return await real(name, *args, **kw)

    side.monkeypatch.setattr(side.d, "_board_call", spy)
    await side.press(a)
    assert len(seen) == 1
    assert a["id"] in seen[0]["pending"] and seen[0]["kept_reviews"] == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("cause", ["lock", "timed_out"])
async def test_kept_review_restart_between_the_stop_and_the_save(side, cause):
    a = await side.card("alpha")
    await side.press(a)
    await side.ship(a)
    found = []

    async def killed(*_args):
        found.append(_on_disk())

    side.monkeypatch.setattr(side.d, "_lane_keep_review", killed)
    await _machine_stop(side, a, cause)
    assert len(found) == 1 and a["id"] in found[0]["landing"]
    _forget(side)
    side.d._restore_review_merge_state(found[0])
    await side.flush()
    assert side.row(a)["merge_state"] == "merged"
    assert len(side.opened) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", [
    "missing", "a_list", "row_a_list", "cause", "cause_a_list", "short_hash",
    "note"])
async def test_kept_review_restart_with_a_damaged_record_reviews(side, damage):
    a = await _kept(side)
    saved = _on_disk()
    row = saved["kept_reviews"][a["id"]]
    if damage == "missing":
        del saved["kept_reviews"]
    elif damage == "a_list":
        saved["kept_reviews"] = [a["id"]]
    else:
        saved["kept_reviews"][a["id"]] = {
            "row_a_list": [row], "cause": {**row, "cause": "red"},
            "cause_a_list": {**row, "cause": ["lock"]},
            "short_hash": {**row, "tip": row["tip"][:8]},
            "note": {**row, "note": 7}}[damage]
    _forget(side)
    side.d._restore_review_merge_state(saved)
    assert side.d._review_merge_kept == {}
    await _press_reviews(side, a)


@pytest.mark.asyncio
@pytest.mark.parametrize("cause", CAUSES)
async def test_kept_review_words_and_counts(side, cause):
    seen = _tracked(side)
    a = await _kept(side, cause)
    assert side.line(a) == KEPT_NOTES[cause] + merges.KEPT_REVIEW_SUFFIX
    assert "Press Review & merge again." in side.line(a)
    token = side.d._done_view_now("t")
    await side.press(a)
    assert merges.KEPT_REVIEW_SUFFIX not in side.line(a)
    assert side.d._done_view_now("t") != token
    assert seen == [
        ("merge_review_kept", {"cause": cause}),
        ("merge_kept_review_pressed", {"outcome": "landing", "cause": cause})]


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["record_lost", "another_stop"])
async def test_kept_review_words_go_with_the_record(side, how):
    a = await _kept(side)
    token = side.d._done_view_now("t")
    if how == "record_lost":
        side.d._lane_drop_kept(a["id"])
        assert side.d._done_view_now("t") != token
        assert side.line(a) == merges.LANDING_BUSY_NOTE
    else:
        side.store.record_merge(a["id"], "blocked", "Another stop.")
        assert side.line(a) == "Another stop."


@pytest.mark.asyncio
@pytest.mark.parametrize("where, refusal", [
    ("_review_merge_landing", merges.REVIEW_MERGE_PENDING_REFUSAL),
    ("_consults", merges.REVIEW_RUNNING_REFUSAL),
    ("_merging", merges.MERGE_RUNNING_REFUSAL),
    ("_review_batches", merges.REVIEW_BATCH_MEMBER_REFUSAL)])
async def test_kept_review_lands_nothing_for_a_card_taken_meanwhile(
        side, where, refusal):
    a = await _kept(side)
    setattr(side.d, where, {a["id"]: {"cards": [a["id"]], "token": "t"}})
    assert side.d._arm_reviewed_tip(a, side.repo, "a" * 40) == refusal
    assert side.d._review_merge_pending == {}
