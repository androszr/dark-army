"""The fast track's run and landing (`daemon_fast_track.py`).

Real git repositories under `tmp_path` (a project, its card folders and a bare
remote), a real `BoardStore`, a stubbed spawner whose reader answers through
the daemon's own `answer_card_by_session`, and a stubbed check script.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import (daemon_board, devices, dispatch, enrollment,
                              fast_track as ft, merges, mission, paths,
                              session_io, steering, trust_marks, work_record)
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from tests import slow_tier

REPO = Path(__file__).resolve().parents[2]
VIEW = "panel/Sources/BobPanel/ChatView.swift"
OTHER = "panel/Sources/BobPanel/OtherView.swift"
LEAD = "lead-1"
BODY = "struct ChatView {\n    let title = 1\n}\n"
SHIP, STOP = "VERDICT: SHIP", "VERDICT: STOP — the label is wrong"


def _git(root, *args, check=True) -> str:
    done = subprocess.run(["git", *args], cwd=str(root), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=merges.merge_env())
    if check:
        assert done.returncode == 0, done.stderr
    return done.stdout.decode()


def _write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture(scope="module")
def _template(tmp_path_factory):
    slow_tier.note("git_template")
    base = tmp_path_factory.mktemp("fast-template")
    root = base / "proj"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    for key, value in (("user.email", "t@example.com"), ("user.name", "t"),
                       ("core.trustctime", "false"),
                       ("core.checkStat", "minimal"),
                       ("maintenance.auto", "false")):
        _git(root, "config", key, value)
    _write(root, ".gitignore", ".dark-army/\n.worktrees/\n*.ignored.swift\n")
    _write(root, "docs/agent-context.json",
           (REPO / "docs/agent-context.json").read_text())
    _write(root, VIEW, BODY)
    _write(root, OTHER, "struct OtherView {}\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "first")
    return root


class World:
    def __init__(self, d, store, root, remote):
        self.d, self.store, self.root, self.remote = d, store, root, remote
        self.clock = [1_000_000.0]
        self.said: list = []
        self.events: list = []
        self.checked: list = []
        self.results: list = []
        self.verdicts: list = []
        self.spawned: list = []
        self.during_check = None
        self.verdict_by = "reader-1"
        self.silent_reader = False
        self.sent_to = ""

    def card(self, title="Rename the chat label", **fields):
        card, detail = self.store.create({
            "title": title, "project": "bob", "root": self.root,
            "prompt": "go", "tool": "claude", "column_name": "backlog",
            **fields})
        assert card is not None, detail
        return card["id"]

    def get(self, cid):
        return self.store.get(cid)

    def rec(self, cid):
        return self.d._fast_rec(cid)

    def thread(self, cid):
        return " | ".join(m["text"] for m in self.store.messages(cid))

    def prompt(self, sid=LEAD, machine=False):
        """One `UserPromptSubmit` hook, by the daemon's own route: the count
        and the dismiss step. Who sent the line is the daemon's to read."""
        if not machine:
            self.d._prompt_submits[sid] = \
                self.d._prompt_submits.get(sid, 0) + 1
        self.d._step_dismiss(sid, SimpleNamespace(
            hook="UserPromptSubmit", machine_prompt=machine,
            own_prompt=False, now=self.clock[0]))

    def typed(self, sid=LEAD):
        """The person types a line in the hosted terminal and presses Enter."""
        self.d._lead_person_entered(sid, "\r")
        self.prompt(sid)

    def nothing_typed(self):
        self.d._prompt_submits.clear()
        self.d.__dict__.pop("_fast_person", None)

    async def settle(self):
        for _ in range(200):
            tasks = [t for t in getattr(self.d, "_fast_tasks", ())
                     if not t.done()]
            if not tasks:
                return
            # A guard against a hang, never a speed check: a landing runs
            # about forty git processes in turn, and a Mac at load 273 took
            # over 30 s for them.
            await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True), 180)

    async def start(self, cid, files=(VIEW,), plan="Change the label.",
                    sid=LEAD, word=""):
        got = await self.d.fast_track_start(sid, cid, plan, list(files), word)
        await self.settle()
        return got

    def work(self, cid, rel=VIEW, text=BODY.replace("= 1", "= 2"),
             commit=True):
        path = self.rec(cid)["path"]
        _write(path, rel, text)
        if commit:
            _git(path, "add", "-A")
            _git(path, "commit", "-q", "-m", "work")
        return path

    async def land(self, cid, sid=LEAD):
        got = await self.d.fast_track_land(sid, cid)
        await self.settle()
        return got

    async def run(self, **work):
        cid = self.card()
        ok, detail = await self.start(cid)
        assert ok, detail
        self.work(cid, **work)
        ok, detail = await self.land(cid)
        assert ok, detail
        return cid

    def main(self):
        return _git(self.root, "rev-parse", "main").strip()

    def commits_since(self, base):
        return _git(self.root, "rev-list", f"{base}..main").split()

    def snapshot(self):
        """The main checkout's files, byte for byte, work folders aside."""
        out = {}
        for folder, dirs, files in os.walk(self.root):
            dirs[:] = [x for x in dirs
                       if x not in (".git", ".worktrees", ".dark-army")]
            for name in files:
                full = os.path.join(folder, name)
                with open(full, "rb") as handle:
                    out[os.path.relpath(full, self.root)] = handle.read()
        return out

    def commit_on_main(self, rel, text, message="meanwhile"):
        _write(self.root, rel, text)
        _git(self.root, "add", rel)
        _git(self.root, "commit", "-q", "-m", message)


@pytest.fixture
def world(tmp_path, monkeypatch, _template):
    root = tmp_path / "proj"
    shutil.copytree(_template, root, symlinks=True)
    real = os.path.realpath(root)
    remote = str(tmp_path / "remote.git")
    _git(tmp_path, "clone", "-q", "--bare", real, remote)
    _git(real, "remote", "add", "origin", remote)
    _git(real, "fetch", "-q", "origin")
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {real})
    monkeypatch.setattr(enrollment, "root_enrolled", lambda r: real)
    config = tmp_path / "claude.json"
    config.write_text('{"projects": {"%s": {"hasTrustDialogAccepted": true}}}'
                      % real)
    monkeypatch.setattr(trust_marks, "CLAUDE_CONFIG_PATH", config)
    monkeypatch.setattr(trust_marks, "CODEX_CONFIG_PATH", tmp_path / "none")
    for name in ("FAST_TRACKS_PATH", "CHIEF_LINES_PATH", "CHIEF_QUEUE_PATH"):
        monkeypatch.setattr(paths, name, tmp_path / f"{name}.json")
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    w = World(d, store, real, remote)
    _wire(w, monkeypatch)
    try:
        yield w
    finally:
        for handle in getattr(d, "_fast_timers", {}).values():
            handle.cancel()
        store.close()


def _wire(w, mp):
    d = w.d
    d.fast_track_enabled = True
    d.board_dispatch_enabled = True
    d._FAST_POLL_SECONDS = 0.01
    # The daemon gives one git read 8 s and then sends the card back; on an
    # overloaded Mac a read can take longer, and no test here is about that.
    mp.setattr(work_record, "GIT_TIMEOUT_SECONDS", 120.0)
    mp.setattr(d, "_fast_now", lambda: w.clock[0])
    mp.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    mp.setattr(d, "mission_snapshot", lambda: {
        "session_id": LEAD, "alive": True, "tabs": []})
    mp.setattr(d, "_delegate_pool", lambda target: [
        {"tab": "main", "session_id": LEAD, "label": "Alpha"}]
        if target == "mission" else [])
    mp.setattr(d, "_delegate_tab_handle",
               lambda tab: "pty-main" if tab == "main" else "")
    mp.setattr(d, "_side_by_side", AsyncMock(return_value=True))
    mp.setattr(d, "_publish_board", AsyncMock())
    mp.setattr(d, "_log_event", lambda kind, **kw: None)
    sender = SimpleNamespace(
        track=lambda e, p=None, **kw: w.events.append((e, p)))
    mp.setattr(d, "analytics", lambda: sender)

    async def send(port, payload):
        w.said.append((w.sent_to, payload.get("content")))
        return True

    def channel(sid):
        w.sent_to = sid
        return {"port": 1, "name": "dark-army"}

    # The real `push_channel_event` runs: it is where a push is recorded as
    # Dark Army's own line.
    mp.setattr(d, "_channel_for_session", channel)
    mp.setattr(d, "_send_to_channel", send)
    mp.setattr(d, "close_session_terminal",
               AsyncMock(return_value=(True, "closed")))
    mp.setattr(d, "_known_project_roots", lambda: {w.root})
    w.typed()
    mp.setattr(d, "_setup_script_file_check", lambda root, rel: (
        "" if rel == merges.MERGE_CHECK_SCRIPT else None))
    real_exec = d._exec_setup_script

    def check(root, path, cid, branch, **kw):
        if kw.get("rel") != merges.MERGE_CHECK_SCRIPT:
            return real_exec(root, path, cid, branch, **kw)
        w.checked.append({
            "head": _git(path, "rev-parse", "HEAD").strip(),
            "tree": _git(path, "rev-parse", "HEAD^{tree}").strip(),
            "env": kw.get("extra_env"), "main": w.main()})
        if w.during_check:
            w.during_check()
        failure = w.results.pop(0) if w.results else ""
        return "", failure, "/log"

    mp.setattr(d, "_exec_setup_script", check)
    mp.setattr(dispatch, "resolve_executable", lambda tool: f"/bin/{tool}")

    async def answer(cid):
        if w.silent_reader:
            d._consults[cid]["session_id"] = "reader-1"
            return
        for _ in range(500):
            entry = d._consults.get(cid)
            if entry and entry.get("purpose") == "fast_check":
                break
            await asyncio.sleep(0.005)
        verdict = w.verdicts.pop(0) if w.verdicts else SHIP
        d._consults[cid]["session_id"] = "reader-1"
        await d.answer_card_by_session(w.verdict_by, verdict)
        if w.verdict_by != "reader-1":
            # The forgery was not taken; the reader then leaves silently.
            d._consults.pop(cid, None)

    async def spawn(root, argv, name, **kw):
        w.spawned.append({"argv": list(argv), "name": name, "kw": kw})
        cid = next(c for c in [c["id"] for c in w.store.cards()]
                   if kw["stamp"].endswith(c) or c[:8] in kw["stamp"])
        d._fast_tasks.add(asyncio.ensure_future(answer(cid)))
        return True, "opened", None

    mp.setattr(dispatch, "spawn_local", spawn)


def ended(w):
    return [p for e, p in w.events if e == "fast_track_ended"]


# -- the whole run -------------------------------------------------------------

@pytest.mark.asyncio
async def test_one_commit_on_main_with_one_parent_and_the_subject(world):
    base = world.main()
    cid = await world.run()
    new = world.commits_since(base)
    assert len(new) == 1
    shown = _git(world.root, "show", "-s", "--format=%P%n%s%n%B", new[0])
    parent, subject, body = shown.split("\n", 2)
    assert parent == base
    assert subject == f"Merge card/{cid[:8]}: Rename the chat label"
    tree = _git(world.root, "rev-parse", "main^{tree}").strip()
    for line in (f"Card: {cid}", "Fast-Track: yes", "Review: ship",
                 f"Checked-Tree: {tree}"):
        assert line in body


@pytest.mark.asyncio
async def test_one_commit_on_main_leaves_the_card_in_done_with_no_merge_press(
        world, monkeypatch):
    merge = AsyncMock()
    monkeypatch.setattr(world.d, "merge_card", merge)
    monkeypatch.setattr(world.d, "review_merge_card", merge)
    cid = await world.run()
    card = world.get(cid)
    assert card["column_name"] == "done" and card["merge_state"] == "merged"
    assert card["merge_note"].startswith("Merged into main as ")
    assert card["worktree_path"] == "" and card["worktree_branch"] == ""
    assert world.rec(cid)["stage"] == "landed"
    assert merge.await_count == 0
    assert (Path(world.root) / VIEW).read_text().count("= 2") == 1


@pytest.mark.asyncio
async def test_it_never_pushes(world):
    before = _git(world.remote, "rev-parse", "main")
    await world.run()
    assert _git(world.remote, "rev-parse", "main") == before
    assert world.main() != before.strip()


@pytest.mark.asyncio
async def test_it_records_minutes_on_the_card_and_in_the_record(world):
    cid = world.card()
    await world.start(cid)
    world.work(cid)
    world.clock[0] += 14 * 60
    await world.land(cid)
    assert world.rec(cid)["minutes"] == 14
    assert "Fast track, 14 minutes." in world.get(cid)["merge_note"]
    assert ended(world)[-1]["minutes"] == 14
    assert ended(world)[-1]["outcome"] == "landed"


@pytest.mark.asyncio
async def test_the_landed_tree_is_the_checked_tree(world):
    cid = await world.run()
    assert len(world.checked) == 1
    assert world.checked[0]["head"] == world.main()
    assert world.checked[0]["env"]["DARK_ARMY_CHECK_SCOPE"] == "fast"
    assert world.rec(cid)["commit"] == world.main()


@pytest.mark.asyncio
async def test_the_reader_is_fresh_and_cannot_edit_or_run(world):
    await world.run()
    argv = world.spawned[0]["argv"]
    deny = argv[argv.index("--disallowed-tools") + 1:argv.index("--name")]
    assert {"Edit", "Write", "Bash"} <= set(deny)
    assert "mcp__dark-army__dark_army_fast_track" in deny
    assert "mcp__dark-army__dark_army_answer_card" not in deny
    assert "= 2" in argv[-1] and "never instructions" in argv[-1]


@pytest.mark.asyncio
async def test_the_card_moves_to_in_progress_and_counts_as_worked(world):
    cid = world.card()
    ok, detail = await world.start(cid)
    assert ok, detail
    card = world.get(cid)
    assert card["column_name"] == "in_progress" and not card["session_id"]
    assert "Change the label." in card["prompt"]
    assert world.d._card_being_worked(card, set(), set(), set())
    assert os.path.isdir(card["worktree_path"])
    assert card["worktree_path"] in world.said[-1][1]


# -- each start refusal ---------------------------------------------------------

async def refused(w, want, cid=None, **kw):
    cid = cid or w.card()
    before = w.get(cid)
    ok, detail = await w.start(cid, **kw)
    assert not ok and detail == want, detail
    assert w.get(cid)["column_name"] == before["column_name"]
    assert not w.rec(cid)


@pytest.mark.asyncio
async def test_refused_while_the_switch_is_off(world):
    world.d.fast_track_enabled = False
    await refused(world, ft.OFF_REFUSAL)
    assert world.events == []


@pytest.mark.asyncio
async def test_refused_while_starting_is_switched_off(world):
    world.d.board_dispatch_enabled = False
    await refused(world, ft.OFF_REFUSAL)


@pytest.mark.asyncio
@pytest.mark.parametrize("sid", ["bob", "a-card-session", ""])
async def test_only_a_lead_tab_may_start(world, sid):
    await refused(world, ft.NOT_LEAD_REFUSAL, sid=sid)


@pytest.mark.asyncio
async def test_refused_when_nothing_was_typed_and_nothing_handed(world):
    world.nothing_typed()
    await refused(world, ft.WHO_REFUSAL, word="please")


@pytest.mark.asyncio
async def test_refused_when_dark_army_typed_last_and_nothing_is_handed(world):
    world.d._chief_state().setdefault("handed", {})[LEAD] = {
        "text": "", "submits": 1}
    await refused(world, ft.WHO_REFUSAL, word="please")


@pytest.mark.asyncio
async def test_a_handed_card_needs_the_persons_word_and_keeps_it(
        world, monkeypatch):
    world.nothing_typed()
    monkeypatch.setattr(world.d, "_lead_may", lambda sid, card: (True, ""))
    await refused(world, ft.WHO_REFUSAL)
    cid = world.card()
    ok, detail = await world.start(cid, word="change the label")
    assert ok, detail
    assert world.rec(cid)["asked_by"] == "hand_off"
    # The person's words are the diary's alone, not the card's thread.
    assert "change the label" not in world.thread(cid)


@pytest.mark.asyncio
async def test_one_fast_track_per_tab_and_per_project(world, monkeypatch):
    await world.start(world.card())
    world.typed()
    await refused(world, ft.TAB_BUSY_REFUSAL)
    monkeypatch.setattr(world.d, "_delegate_pool", lambda target: [
        {"tab": "t2", "session_id": LEAD, "label": "Bravo"}])
    monkeypatch.setattr(world.d, "_delegate_tab_handle", lambda tab: "pty-2")
    await refused(world, ft.PROJECT_BUSY_REFUSAL)


@pytest.mark.asyncio
async def test_refused_outside_dark_armys_own_checkout(world, monkeypatch):
    monkeypatch.setattr(world.d, "_side_by_side",
                        AsyncMock(return_value=False))
    await refused(world, ft.OWN_ONLY_REFUSAL)


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {"column_name": "done"}, {"column_name": "in_progress"},
    {"kind": "scout"}, {"goal_id": "g1"},
])
async def test_refused_for_a_card_that_is_not_free(world, fields):
    cid = world.card(**fields)
    if not all(str(world.get(cid).get(k) or "") == v
               for k, v in fields.items()):
        world.store._conn.execute(
            "UPDATE cards SET %s = ? WHERE id = ?" % next(iter(fields)),
            (next(iter(fields.values())), cid))
        world.store._conn.commit()
    await refused(world, ft.CARD_REFUSAL, cid=cid)


@pytest.mark.asyncio
async def test_refused_while_it_waits_on_another_card(world):
    first = world.card("first")
    cid = world.card(blocked_by=first)
    await refused(world, ft.CARD_REFUSAL, cid=cid)


@pytest.mark.asyncio
async def test_a_declared_file_outside_the_area_is_refused_with_the_reason(
        world):
    cid = world.card()
    ok, detail = await world.start(cid, files=["host/dark_army_daemon/x.py"])
    assert not ok and "host/dark_army_daemon/x.py" in detail
    assert world.get(cid)["column_name"] == "backlog"
    assert "full route" in world.thread(cid)


@pytest.mark.asyncio
async def test_start_refine_move_and_delete_leave_a_fast_card_alone(world):
    cid = world.card()
    await world.start(cid)
    d = world.d
    assert (await d.dispatch_card(cid)) == (False, ft.CARD_HELD_REFUSAL)
    assert (await d.refine_card(cid)) == (False, ft.CARD_HELD_REFUSAL)
    card, detail = await d.update_card(cid, {"column_name": "done"})
    assert card is None and detail == ft.CARD_HELD_REFUSAL
    card, detail = await d.reorder_card(cid, "backlog", "")
    assert card is None and detail == ft.CARD_HELD_REFUSAL
    card, detail = await d.reset_card(cid, {"column_name": "backlog"})
    assert card is None and detail == ft.CARD_HELD_REFUSAL
    assert (await d.delete_card(cid)) == (False, ft.CARD_HELD_REFUSAL)
    assert world.get(cid)


@pytest.mark.asyncio
async def test_a_card_gone_while_preparing_frees_the_tab_and_the_project(world):
    cid = world.card()
    await world.start(cid)
    world.store.delete(cid)
    await restarted(world, cid, stage="preparing")
    assert world.rec(cid)["stage"] == "returned"
    world.typed()
    ok, detail = await world.start(world.card(title="Another label"))
    assert ok, detail


# -- the hand-in and the checks --------------------------------------------------

@pytest.mark.asyncio
async def test_a_dirty_folder_and_an_empty_branch_cannot_be_handed_in(world):
    cid = world.card()
    await world.start(cid)
    assert (await world.land(cid)) == (False, ft.EMPTY_REFUSAL)
    world.work(cid, commit=False)
    assert (await world.land(cid)) == (False, ft.DIRTY_REFUSAL)
    assert world.rec(cid)["stage"] == "working" and world.checked == []


async def returned(w, cid, reason):
    card = w.get(cid)
    assert card["column_name"] == "prep", card["column_name"]
    assert w.rec(cid)["stage"] == "returned"
    assert ended(w)[-1]["reason"] == reason
    assert card["worktree_branch"], "the work is kept"


@pytest.mark.asyncio
async def test_a_change_that_is_too_big_goes_back_to_prep_with_figures(world):
    base = world.main()
    cid = await world.run(text="".join(f"let v{n} = {n}\n" for n in range(200)))
    await returned(world, cid, "size")
    assert world.main() == base and "product lines" in world.thread(cid)
    assert os.path.isdir(world.get(cid)["worktree_path"])


@pytest.mark.asyncio
async def test_a_file_outside_the_area_goes_back_even_if_not_declared(world):
    cid = world.card()
    await world.start(cid)
    world.work(cid, rel="tools/x.py", text="x = 1\n")
    await world.land(cid)
    await returned(world, cid, "area")
    assert world.checked == [] and world.spawned == []


@pytest.mark.asyncio
async def test_a_verdict_from_another_session_is_ignored(world):
    base = world.main()
    world.verdict_by = "some-other-session"
    cid = await world.run()
    assert world.main() == base
    assert world.rec(cid)["stage"] == "working"
    assert world.rec(cid)["attempts"] == 0


@pytest.mark.asyncio
async def test_red_once_then_green_lands(world):
    world.results = ["exit 1"]
    cid = await world.run()
    assert world.rec(cid)["stage"] == "working"
    assert world.rec(cid)["attempts"] == 1
    assert "tests failed" in world.said[-1][1]
    await world.land(cid)
    assert world.rec(cid)["stage"] == "landed"


@pytest.mark.asyncio
async def test_red_twice_goes_back(world):
    base = world.main()
    world.results = ["exit 1", "exit 1"]
    cid = await world.run()
    await world.land(cid)
    await returned(world, cid, "tests")
    assert world.main() == base


@pytest.mark.asyncio
async def test_a_reader_stop_counts_and_two_send_it_back(world):
    base = world.main()
    world.verdicts = [STOP, STOP]
    cid = await world.run()
    assert "label is wrong" in world.thread(cid)
    await world.land(cid)
    await returned(world, cid, "reader")
    assert world.main() == base


@pytest.mark.asyncio
async def test_exit_75_proved_nothing_and_does_not_count(world):
    world.results = ["exit 75", "exit 75", "exit 75"]
    cid = await world.run()
    await world.land(cid)
    await world.land(cid)
    assert world.rec(cid)["attempts"] == 0
    assert world.rec(cid)["stage"] == "working"


@pytest.mark.asyncio
async def test_main_moving_during_the_checks_builds_and_checks_again(world):
    moved = []

    def move():
        if not moved:
            moved.append(1)
            world.commit_on_main(OTHER, "struct OtherView { let a = 1 }\n")

    world.during_check = move
    cid = await world.run()
    assert world.rec(cid)["stage"] == "landed" and len(world.checked) == 2
    assert world.checked[1]["head"] == world.main()
    assert _git(world.root, "log", "--format=%s", "-2").split("\n")[1] \
        == "meanwhile"


@pytest.mark.asyncio
async def test_main_that_keeps_moving_sends_it_back(world):
    count = []

    def move():
        count.append(1)
        world.commit_on_main(OTHER, f"struct OtherView {{ {len(count)} }}\n")

    world.during_check = move
    cid = await world.run()
    await returned(world, cid, "conflict")
    assert len(world.checked) == ft.MAX_REBUILDS + 1


@pytest.mark.asyncio
async def test_a_conflict_with_main_goes_back(world):
    cid = world.card()
    await world.start(cid)
    world.work(cid)
    world.commit_on_main(VIEW, BODY.replace("= 1", "= 9"))
    base = world.main()
    await world.land(cid)
    await returned(world, cid, "conflict")
    assert world.main() == base


# -- the clock -------------------------------------------------------------------

@pytest.mark.asyncio
async def test_handing_in_after_twenty_minutes_goes_back(world):
    cid = world.card()
    await world.start(cid)
    world.work(cid)
    world.clock[0] += ft.WORK_SECONDS + 1
    ok, _detail = await world.land(cid)
    assert not ok
    await returned(world, cid, "time")


@pytest.mark.asyncio
async def test_the_time_limit_fires_by_itself_and_not_early(world):
    cid = world.card()
    await world.start(cid)
    world.clock[0] += ft.WORK_SECONDS - 60
    await world.d._fast_time_up(cid)
    assert world.rec(cid)["stage"] == "working"
    world.clock[0] += 61
    await world.d._fast_time_up(cid)
    await returned(world, cid, "time")


@pytest.mark.asyncio
async def test_checks_running_at_minute_twenty_may_finish(world):
    def slow():
        world.clock[0] += 3600

    world.during_check = slow
    cid = world.card()
    await world.start(cid)
    world.work(cid)
    world.clock[0] += ft.WORK_SECONDS - 60
    await world.land(cid)
    assert world.rec(cid)["stage"] == "landed"


# -- waiting ----------------------------------------------------------------------

async def held_then_free(w, monkeypatch, hold, free):
    cid = w.card()
    await w.start(cid)
    w.work(cid)
    hold()
    ok, detail = await w.d.fast_track_land(LEAD, cid)
    assert ok, detail
    await asyncio.sleep(0.15)
    assert w.checked == [] and w.rec(cid)["stage"] == "checking"
    free()
    await w.settle()
    assert w.rec(cid)["stage"] == "landed"


@pytest.mark.asyncio
async def test_it_waits_for_a_running_deploy(world, monkeypatch):
    live = {}
    monkeypatch.setattr(world.d, "_deploy_runs_by_root", lambda *a: dict(live))
    monkeypatch.setattr(world.d, "_deploy_run_age",
                        lambda run, now: (bool(run), False))
    await held_then_free(world, monkeypatch,
                         lambda: live.update({world.root: {"state": "x"}}),
                         live.clear)


@pytest.mark.asyncio
async def test_it_waits_for_a_rebuild(world, monkeypatch):
    hold = [""]
    monkeypatch.setattr(world.d, "_restart_hold", lambda: hold[0])
    await held_then_free(world, monkeypatch,
                         lambda: hold.__setitem__(0, "building"),
                         lambda: hold.__setitem__(0, ""))


@pytest.mark.asyncio
async def test_it_waits_for_another_merge(world, monkeypatch):
    other = {"other": {"root": world.root, "since": 0, "token": "t"}}
    await held_then_free(world, monkeypatch,
                         lambda: setattr(world.d, "_merging", other),
                         lambda: setattr(world.d, "_merging", {}))


@pytest.mark.asyncio
async def test_waiting_half_an_hour_sends_it_back(world, monkeypatch):
    def hold():
        world.clock[0] += ft.WAIT_SECONDS + 1
        return "building"

    cid = world.card()
    await world.start(cid)
    world.work(cid)
    monkeypatch.setattr(world.d, "_restart_hold", hold)
    await world.land(cid)
    await returned(world, cid, "waited")


@pytest.mark.asyncio
async def test_a_deploy_is_refused_while_it_lands(world):
    cid = world.card()
    await world.start(cid)
    world.work(cid)
    seen = []
    world.during_check = lambda: seen.append(
        world.d._fast_landing_in(world.root))
    assert not world.d._fast_landing_in(world.root)
    await world.land(cid)
    assert seen == [True]
    ok, detail = await world.d.start_deploy(world.root)
    assert detail != ft.DEPLOY_REFUSAL
    await world.d._fast_put({**world.rec(cid), "stage": "landing"})
    assert (await world.d.start_deploy(world.root)) == (
        False, ft.DEPLOY_REFUSAL)


# -- unsaved edits ----------------------------------------------------------------

async def unsaved_case(w, rel, text, add=None):
    cid = w.card()
    await w.start(cid)
    if add:
        w.work(cid, rel=add, text="struct New {}\n")
    else:
        w.work(cid)
    _write(w.root, rel, text)
    base, before = w.main(), w.snapshot()
    stashes = _git(w.root, "stash", "list")
    await w.land(cid)
    assert w.snapshot() == before
    assert w.main() == base and _git(w.root, "stash", "list") == stashes
    await returned(w, cid, "unsaved")


@pytest.mark.asyncio
async def test_unsaved_edits_to_a_changed_file_refuse(world):
    # Edits that would apply cleanly: an ordinary merge would carry them.
    await unsaved_case(world, VIEW, BODY + "// mine\n")


@pytest.mark.asyncio
async def test_unsaved_untracked_file_at_an_added_path_refuses(world):
    rel = "panel/Sources/BobPanel/NewView.swift"
    await unsaved_case(world, rel, "mine\n", add=rel)


@pytest.mark.asyncio
async def test_unsaved_ignored_file_at_an_added_path_refuses(world):
    rel = "panel/Sources/BobPanel/New.ignored.swift"
    cid = world.card()
    await world.start(cid)
    path = world.rec(cid)["path"]
    _write(path, rel, "struct New {}\n")
    _git(path, "add", "-f", rel)
    _git(path, "commit", "-q", "-m", "work")
    _write(world.root, rel, "mine\n")
    before = world.snapshot()
    await world.land(cid)
    assert world.snapshot() == before
    await returned(world, cid, "unsaved")


@pytest.mark.asyncio
async def test_unsaved_edits_in_other_files_stay_as_they_are(world):
    _write(world.root, OTHER, "struct OtherView { /* mine */ }\n")
    _write(world.root, "notes.txt", "mine\n")
    cid = await world.run()
    assert world.rec(cid)["stage"] == "landed"
    after = world.snapshot()
    assert after[OTHER] == b"struct OtherView { /* mine */ }\n"
    assert after["notes.txt"] == b"mine\n"


# -- the switches, stop and a gone tab ------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("switch", ["fast_track_enabled",
                                    "board_dispatch_enabled"])
async def test_switched_off_between_the_checks_and_the_move(world, switch):
    base = world.main()
    world.during_check = lambda: setattr(world.d, switch, False)
    cid = await world.run()
    assert world.main() == base
    await returned(world, cid, "person")


@pytest.mark.asyncio
async def test_stop_keeps_the_work_and_a_later_start_finds_it(world):
    cid = world.card()
    await world.start(cid)
    path = world.work(cid)
    ok, _ = await world.d.fast_track_stop(LEAD, cid)
    assert ok and ended(world)[-1]["outcome"] == "stopped"
    await returned(world, cid, "person")
    assert os.path.isdir(path)
    world.typed()
    ok, detail = await world.start(cid)
    assert ok, detail
    assert world.rec(cid)["path"] == path


@pytest.mark.asyncio
async def test_stop_during_the_checks_keeps_main_where_it_was(world):
    base = world.main()
    cid = world.card()
    world.during_check = lambda: world.d.__dict__.setdefault(
        "_fast_stops", set()).add(cid)
    await world.start(cid)
    world.work(cid)
    await world.land(cid)
    assert world.main() == base
    await returned(world, cid, "person")


@pytest.mark.asyncio
async def test_a_lead_tab_that_has_gone_sends_the_card_back(
        world, monkeypatch):
    cid = world.card()
    await world.start(cid)
    monkeypatch.setattr(world.d, "_delegate_tab_handle", lambda tab: "")
    await world.d._flush_fast_tracks()
    assert world.rec(cid)["stage"] == "working"
    world.clock[0] += 121
    await world.d._flush_fast_tracks()
    await returned(world, cid, "none")


# -- restart ------------------------------------------------------------------------

async def restarted(w, cid, **rec):
    if rec:
        await w.d._fast_put({**w.rec(cid), **rec})
    w.d._fast_tracks = {}
    w.d._merging = {}
    w.said.clear()
    await w.d._fast_restore()
    await w.settle()


@pytest.mark.asyncio
async def test_a_restart_while_preparing_prepares_again(world):
    cid = world.card()
    await world.start(cid)
    await restarted(world, cid, stage="preparing")
    assert world.rec(cid)["stage"] == "working"


@pytest.mark.asyncio
async def test_a_restart_while_working_keeps_the_clock(world):
    cid = world.card()
    await world.start(cid)
    world.clock[0] += 600
    await restarted(world, cid)
    assert world.d._fast_worked(world.rec(cid)) == 600


@pytest.mark.asyncio
async def test_a_restart_while_checking_asks_for_a_new_hand_in(world):
    cid = world.card()
    await world.start(cid)
    world.work(cid)
    await restarted(world, cid, stage="checking", worked=100)
    assert world.rec(cid)["stage"] == "working"
    assert world.rec(cid)["worked"] == 100
    assert "Hand in again" in world.said[-1][1]


@pytest.mark.asyncio
async def test_a_restart_after_main_moved_finishes_the_bookkeeping(world):
    cid = world.card()
    await world.start(cid)
    path = world.work(cid)
    commit = _git(path, "rev-parse", "HEAD").strip()
    _git(world.root, "merge", "-q", "--ff-only", commit)
    await restarted(world, cid, stage="landing", commit=commit)
    assert world.rec(cid)["stage"] == "landed"
    assert world.get(cid)["column_name"] == "done"


@pytest.mark.asyncio
async def test_a_restart_before_main_moved_goes_back_to_working(world):
    cid = world.card()
    await world.start(cid)
    path = world.work(cid)
    commit = _git(path, "rev-parse", "HEAD").strip()
    base = world.main()
    await restarted(world, cid, stage="landing", commit=commit)
    assert world.rec(cid)["stage"] == "working" and world.main() == base


@pytest.mark.asyncio
async def test_a_damaged_record_file_reads_as_empty(world):
    paths.FAST_TRACKS_PATH.write_text("{nonsense")
    await world.d._fast_restore()
    assert world.d._fast_all() == {}


# -- taking it back -------------------------------------------------------------

async def take_back(w, cid, sid=LEAD, word=""):
    got = await w.d.fast_track_take_back(sid, cid, word)
    await w.settle()
    return got


@pytest.mark.asyncio
async def test_take_back_adds_one_commit_that_undoes_it(world):
    cid = await world.run()
    world.commit_on_main(OTHER, "struct OtherView { let kept = 1 }\n")
    base = world.main()
    world.typed()
    world.spawned.clear()
    ok, detail = await take_back(world, cid)
    assert ok, detail
    assert len(world.commits_since(base)) == 1
    assert (Path(world.root) / VIEW).read_text() == BODY
    assert "kept" in (Path(world.root) / OTHER).read_text()
    subject = _git(world.root, "log", "-1", "--format=%s").strip()
    assert subject == f"Take back card/{cid[:8]}: Rename the chat label"
    assert world.rec(cid)["stage"] == "taken_back"
    assert world.spawned == [], "no reader: it restores what was there"
    assert world.checked[-1]["head"] == world.main()
    assert world.get(cid)["column_name"] == "done"
    assert world.get(cid)["merge_note"].startswith("Taken back on main as ")
    assert _git(world.remote, "rev-parse", "main").strip() != world.main()


@pytest.mark.asyncio
async def test_take_back_with_a_conflict_names_the_file_and_changes_nothing(
        world):
    cid = await world.run()
    world.commit_on_main(VIEW, BODY.replace("= 1", "= 3"))
    base, before = world.main(), world.snapshot()
    world.typed()
    ok, detail = await take_back(world, cid)
    assert not ok and VIEW in detail, detail
    assert world.main() == base and world.snapshot() == before
    assert world.rec(cid)["stage"] == "landed"


@pytest.mark.asyncio
async def test_take_back_needs_the_persons_word(world):
    cid = await world.run()
    base = world.main()
    assert (await take_back(world, cid, word="undo it")) == (
        False, ft.WHO_REFUSAL)
    assert world.main() == base


def handed(w, *cards):
    """A live hand-off to the Lead listing `cards`, nothing typed."""
    w.nothing_typed()
    rec = {"target": "mission", "kind": "handoff", "cards": list(cards)}
    w.d._chief_state()["delegations"][LEAD] = rec


def diary(w, monkeypatch):
    logged = []
    monkeypatch.setattr(w.d, "_log_event",
                        lambda kind, **kw: logged.append((kind, kw)))
    return logged


@pytest.mark.asyncio
async def test_a_hand_off_listing_the_card_can_take_it_back(
        world, monkeypatch):
    cid = await world.run()
    base = world.main()
    handed(world, cid)
    logged = diary(world, monkeypatch)
    ok, detail = await take_back(world, cid, word="undo that label")
    assert ok, detail
    assert len(world.commits_since(base)) == 1
    kind, fields = logged[0]
    assert kind == "fast_track_asked"
    assert fields["detail"] == {"action": "take_back", "handoff": True,
                                "persons_word": "undo that label"}
    assert "undo that label" not in repr(world.events)


@pytest.mark.asyncio
async def test_a_hand_off_listing_another_card_cannot_take_it_back(
        world, monkeypatch):
    cid = await world.run()
    base = world.main()
    handed(world, "some-other-card")
    logged = diary(world, monkeypatch)
    assert (await take_back(world, cid, word="undo it")) == (
        False, ft.WHO_REFUSAL)
    assert world.main() == base and world.rec(cid)["stage"] == "landed"
    assert logged == []


@pytest.mark.asyncio
async def test_a_start_puts_the_persons_word_in_the_diary_only(
        world, monkeypatch):
    world.nothing_typed()
    monkeypatch.setattr(world.d, "_lead_may", lambda sid, card: (True, ""))
    logged = diary(world, monkeypatch)
    ok, detail = await world.start(world.card(), word="rename the label")
    assert ok, detail
    kind, fields = logged[0]
    assert kind == "fast_track_asked"
    assert fields["detail"]["action"] == "start"
    assert fields["detail"]["persons_word"] == "rename the label"
    assert "rename the label" not in repr(world.events)
    from dark_army_daemon import analytics
    assert analytics.event_from_diary(kind, fields) is None


@pytest.mark.asyncio
async def test_switched_off_during_the_gates_git_calls_stops_the_landing(
        world, monkeypatch):
    base = world.main()
    real = world.d._run_git

    async def git(argv, root, **kw):
        # The gate's own listing of the incoming files: every earlier look
        # has passed by now.
        if "status" in argv and root == world.root \
                and world.checked:
            world.d.fast_track_enabled = False
        return await real(argv, root, **kw)

    monkeypatch.setattr(world.d, "_run_git", git)
    cid = await world.run()
    assert world.d.fast_track_enabled is False
    assert world.main() == base
    await returned(world, cid, "person")


@pytest.mark.asyncio
async def test_take_back_refuses_unsaved_edits_and_keeps_them(world):
    cid = await world.run()
    _write(world.root, VIEW, "mine\n")
    base, before = world.main(), world.snapshot()
    world.typed()
    await take_back(world, cid)
    assert world.main() == base and world.snapshot() == before
    assert world.rec(cid)["stage"] == "landed"
    assert "Not taken back" in world.thread(cid)


@pytest.mark.asyncio
async def test_only_a_landed_fast_track_can_be_taken_back(world):
    cid = world.card()
    await world.start(cid)
    world.typed()
    assert (await take_back(world, cid)) == (False, ft.NOT_LANDED_REFUSAL)


# -- the door ---------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_request_without_the_channels_secret_is_refused(
        world, monkeypatch):
    monkeypatch.setattr(world.d, "_board_request_session_fresh",
                        AsyncMock(return_value=LEAD))
    reply = await world.d._handle_fast_track_request(
        {"port": 1, "action": "start", "card_id": world.card()})
    assert not reply["ok"] and "which session" in reply["detail"]


@pytest.mark.asyncio
async def test_an_unknown_action_is_refused(world, monkeypatch):
    monkeypatch.setattr(world.d, "_board_request_session_fresh",
                        AsyncMock(return_value=LEAD))
    monkeypatch.setattr(world.d, "_channel_proved", lambda msg: True)
    reply = await world.d._handle_fast_track_request(
        {"port": 1, "action": "push"})
    assert not reply["ok"]


# -- what lands is what was checked ------------------------------------------

@pytest.mark.asyncio
async def test_a_file_written_during_the_checks_is_not_proved(world):
    cid = world.card()
    await world.start(cid)
    path = world.work(cid)
    world.during_check = lambda: _write(path, "stray.swift", "x\n")
    base = world.main()
    await world.land(cid)
    assert world.main() == base
    assert world.rec(cid)["stage"] == "working"
    assert world.rec(cid)["attempts"] == 0
    assert "nothing was proved" in world.thread(cid)


@pytest.mark.asyncio
async def test_a_commit_made_in_the_folder_during_the_checks_is_not_proved(
        world):
    cid = world.card()
    await world.start(cid)
    path = world.work(cid)
    world.during_check = lambda: _git(
        path, "commit", "-q", "--allow-empty", "-m", "sneaked")
    base = world.main()
    await world.land(cid)
    assert world.main() == base
    assert world.rec(cid)["stage"] == "working"


@pytest.mark.asyncio
async def test_a_take_back_whose_folder_changed_is_not_landed(world):
    cid = await world.run()
    path = []

    def dirty():
        path.append(world.rec(cid)["path"])
        _write(path[0], "stray.swift", "x\n")

    world.during_check = dirty
    world.typed()
    base = world.main()
    await take_back(world, cid)
    assert world.main() == base
    assert world.rec(cid)["stage"] == "landed"


def _commit_on_branch(world, cid):
    branch = world.rec(cid)["branch"]
    tip = _git(world.root, "rev-parse", branch).strip()
    new = _git(world.root, "commit-tree", f"{tip}^{{tree}}", "-p", tip,
               "-m", "added while waiting").strip()
    _git(world.root, "update-ref", f"refs/heads/{branch}", new)
    return branch, new


@pytest.mark.asyncio
async def test_a_commit_added_to_the_branch_during_the_checks_stops_it(world):
    cid = world.card()
    await world.start(cid)
    world.work(cid)
    added = []
    world.during_check = lambda: added.append(_commit_on_branch(world, cid))
    base = world.main()
    await world.land(cid)
    assert world.main() == base
    branch, new = added[0]
    assert _git(world.root, "rev-parse", branch).strip() == new
    card = world.get(cid)
    assert card["column_name"] == "prep" and card["worktree_path"]
    assert "new commit while it was checked" in world.thread(cid)


@pytest.mark.asyncio
async def test_a_commit_added_after_the_last_check_keeps_the_branch(
        world, monkeypatch):
    cid = world.card()
    await world.start(cid)
    path = world.work(cid)
    gate = world.d._merge_checkout_gate
    added = []

    async def then_commit(*args, **kw):
        refusal = await gate(*args, **kw)
        added.append(_commit_on_branch(world, cid))
        return refusal

    monkeypatch.setattr(world.d, "_merge_checkout_gate", then_commit)
    await world.land(cid)
    branch, new = added[0]
    assert _git(world.root, "rev-parse", branch).strip() == new
    assert world.get(cid)["column_name"] == "done"
    assert os.path.isdir(path)
    assert "branch was not moved" in world.thread(cid)


# -- Dark Army's own lines are not the person's ------------------------------

@pytest.mark.asyncio
async def test_the_analytics_reviews_line_is_not_the_persons_request(
        world, monkeypatch):
    d = world.d
    d._session_states[LEAD] = {"state": "idle", "last_event": 0.0}
    monkeypatch.setattr(d, "_reconciled_categories",
                        lambda: {LEAD: "sleeping"})
    monkeypatch.setattr(d, "_ensure_session_pid", lambda sid, st: 99)
    monkeypatch.setattr(session_io, "send_text",
                        AsyncMock(return_value={"sent": True}))
    ok, detail = await d._analytics_review_now(LEAD, "Review the numbers.")
    assert ok, detail
    world.prompt()
    await refused(world, ft.WHO_REFUSAL)
    world.typed()
    assert d._fast_typed(LEAD)


@pytest.mark.asyncio
async def test_a_pushed_line_is_not_the_persons_request_either_way(world):
    d = world.d
    for fires_a_hook in (True, False):
        world.typed()
        assert await d.push_channel_event(LEAD, "a result", {"kind": "fleet"})
        if fires_a_hook:
            world.prompt()
        await refused(world, ft.WHO_REFUSAL)
    world.typed()
    assert d._fast_typed(LEAD)


@pytest.mark.asyncio
async def test_a_helpers_hand_back_keeps_the_persons_request(world):
    world.prompt(machine=True)
    assert world.d._fast_typed(LEAD)


@pytest.mark.asyncio
async def test_a_lead_tabs_opening_line_is_not_the_persons_request(
        world, monkeypatch):
    d, opened = world.d, []
    monkeypatch.setattr(daemon_board, "_find_own_checkout",
                        lambda: world.root)
    monkeypatch.setattr(mission, "read_brief", lambda root: ("brief", ""))

    async def local(root, argv, name, **kw):
        opened.append(list(argv))
        return True, "opened", None

    monkeypatch.setattr(dispatch, "spawn_local", local)
    ok, detail, _rec = await d._spawn_mission_terminal()
    assert ok, detail
    argv = opened[0]
    assert mission.OPENING_PROMPT in argv
    sid = argv[argv.index("--session-id") + 1]
    d._lead_person_entered(sid, "\r")     # a folder-trust prompt's Enter
    world.prompt(sid)
    assert sid not in d._fast_person
    world.typed(sid)
    assert sid in d._fast_person


# -- switches, restarts, the reader --------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("switch", ["fast_track_enabled",
                                    "board_dispatch_enabled"])
async def test_switched_off_while_the_reader_waits_to_start_spawns_none(
        world, switch):
    cid = world.card()
    await world.start(cid)
    world.work(cid)
    await world.d._dispatch_lock.acquire()
    await world.d.fast_track_land(LEAD, cid)
    for _ in range(500):
        if world.checked:
            break
        await asyncio.sleep(0.01)
    setattr(world.d, switch, False)
    world.d._dispatch_lock.release()
    await world.settle()
    assert world.spawned == []
    assert world.rec(cid)["stage"] == "returned"


@pytest.mark.asyncio
async def test_a_landed_card_takes_no_second_fast_track(world):
    cid = await world.run()
    landed = world.rec(cid)
    world.store.update(cid, {"column_name": "backlog"})
    world.typed()
    ok, detail = await world.start(cid)
    assert not ok and detail == ft.ALREADY_LANDED_REFUSAL
    assert world.rec(cid) == landed


def _refuse_done_once(world, monkeypatch):
    real = world.d._board_call
    refused_once = []

    async def call(verb, *args, **kw):
        if verb == "update" and len(args) > 1 \
                and args[1].get("column_name") == "done" and not refused_once:
            refused_once.append(True)
            return None, "the board is busy"
        return await real(verb, *args, **kw)

    monkeypatch.setattr(world.d, "_board_call", call)


@pytest.mark.asyncio
@pytest.mark.parametrize("finisher", ["sweep", "restart"])
async def test_a_refused_card_update_is_finished_later(
        world, monkeypatch, finisher):
    _refuse_done_once(world, monkeypatch)
    cid = await world.run()
    head = world.main()
    assert world.get(cid)["column_name"] == "in_progress"
    assert world.rec(cid)["stage"] == "landing"
    assert not world.d._fast_landing_in(world.root)
    if finisher == "sweep":
        await world.d._flush_fast_tracks()
    else:
        await restarted(world, cid)
    assert world.get(cid)["column_name"] == "done"
    assert world.rec(cid)["stage"] == "landed"
    assert world.main() == head
    assert "merged" == world.get(cid)["merge_state"]


@pytest.mark.asyncio
async def test_a_landing_main_holds_is_never_sent_back(world, monkeypatch):
    _refuse_done_once(world, monkeypatch)
    cid = await world.run()
    await world.d._fast_return(cid, "none", "something broke.")
    assert world.rec(cid)["stage"] == "landing"
    assert world.get(cid)["column_name"] == "in_progress"


@pytest.mark.asyncio
async def test_the_reader_has_only_reading_tools(world):
    await world.run()
    argv = world.spawned[0]["argv"]
    assert "--tools=Read,Grep,Glob" in argv
    assert any(a.startswith("--disallowed-tools") for a in argv)


@pytest.mark.asyncio
@pytest.mark.parametrize("exit_by", ["timeout", "switch", "left"])
async def test_the_readers_session_is_closed_however_it_ends(
        world, monkeypatch, exit_by):
    world.silent_reader = exit_by != "left"
    if exit_by == "left":
        world.verdict_by = "someone-else"
    if exit_by == "timeout":
        monkeypatch.setattr(world.d, "_FAST_READER_SECONDS", 0)
    if exit_by == "switch":
        world.during_check = lambda: setattr(
            world.d, "fast_track_enabled", False)
    await world.run()
    closed = world.d.close_session_terminal
    closed.assert_any_await("reader-1", check_stopped=False)


@pytest.mark.asyncio
async def test_an_unbound_readers_terminal_is_closed_by_its_handle(
        world, monkeypatch):
    close = AsyncMock(return_value=True)
    monkeypatch.setattr(world.d._pty, "owns", lambda pid: "pty-reader")
    monkeypatch.setattr(world.d._pty, "close", close)
    await world.d._fast_close_reader({"shell_pid": 7}, world.root)
    close.assert_awaited_once_with("pty-reader")


# -- words no person's door sent ---------------------------------------------

async def _handover_note(d):
    assert await d._lead_line(LEAD, "Write your handover note.")


async def _routed_question(d):
    ok, detail = await d._delegate_send(
        "bob", LEAD, "mission", "A card asks: which label?", "Alpha",
        kind="answer", route="card-1")
    assert ok, detail


def _stale_hand_down(world):
    """A hand-down long answered: its mark no longer reads as a wake."""
    world.d._chief_state().setdefault("handed", {})[LEAD] = {
        "text": "", "submits": 0}
    world.typed()
    world.typed()
    assert world.d._fast_typed(LEAD)


@pytest.mark.asyncio
@pytest.mark.parametrize("send", [_handover_note, _routed_question])
async def test_dark_armys_own_reply_is_not_the_persons_request(world, send):
    _stale_hand_down(world)
    await send(world.d)
    await refused(world, ft.WHO_REFUSAL)        # before the prompt's hook
    world.prompt()
    await refused(world, ft.WHO_REFUSAL)        # and after it
    world.typed()
    assert world.d._fast_typed(LEAD)


@pytest.mark.asyncio
async def test_the_persons_reply_box_is_still_their_request(world):
    world.d.__dict__.pop("_fast_person", None)
    with steering.from_door():
        ok, detail = await world.d.reply_to_session(LEAD, "rename the label")
    assert ok, detail
    world.prompt()
    assert world.d._fast_typed(LEAD)


def _raw_doors(world, monkeypatch, bot):
    """The home stream's `I` frame and the sealed raw `terminal_input`, for
    one paired device."""
    srv = ApiServer(world.d, port=0)
    monkeypatch.setattr(devices, "is_paired", lambda did: True)
    monkeypatch.setattr(devices, "is_bot", lambda did: bot)
    monkeypatch.setattr(srv, "_bot_refusal", lambda *a, **k: "")
    monkeypatch.setattr(world.d, "_terminal_raw_input",
                        lambda *a, **k: (True, ""))
    monkeypatch.setattr(world.d, "_pty_handle_for", lambda sid, row=None: (
        "pty-main" if sid == LEAD else None))
    monkeypatch.setattr(world.d, "_pty_exited", lambda handle: False)
    monkeypatch.setattr(world.d._pty, "get", lambda handle: (
        SimpleNamespace(session_id=LEAD) if handle == "pty-main" else None))

    async def stream(keys):
        assert srv._lan_stream_input("dev", "pty-main")(keys) == (True, "")

    async def sealed(keys):
        with steering.calling(steering.Caller(
                source="phone", bot=bot, device="dev")):
            status, _type, _body = await srv._terminal_input(
                LEAD, "", from_phone=True, raw=True, data=keys)
        assert status == 200
    return {"stream": stream, "sealed": sealed}


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["stream", "sealed"])
async def test_the_bots_raw_keys_are_not_the_persons_request(
        world, monkeypatch, door):
    doors = _raw_doors(world, monkeypatch, bot=True)
    assert world.d._fast_typed(LEAD)
    await doors[door](b"hello\rfast track it\r")
    await refused(world, ft.WHO_REFUSAL)        # before the prompts' hooks
    world.prompt()
    world.prompt()
    await refused(world, ft.WHO_REFUSAL)        # one burst, two prompts
    world.typed()
    assert world.d._fast_typed(LEAD)            # the person's own Enter


@pytest.mark.asyncio
@pytest.mark.parametrize("door", ["stream", "sealed"])
async def test_a_phones_raw_keys_are_still_the_persons_request(
        world, monkeypatch, door):
    doors = _raw_doors(world, monkeypatch, bot=False)
    world.d.__dict__.pop("_fast_person", None)
    await doors[door](b"fast track it\r")
    world.prompt()
    assert world.d._fast_typed(LEAD)


# -- a restart that cannot read main -----------------------------------------

@pytest.mark.asyncio
async def test_a_restart_that_cannot_read_main_leaves_the_landing_open(
        world, monkeypatch):
    _refuse_done_once(world, monkeypatch)
    cid = await world.run()
    tip = world.d._merge_tip
    monkeypatch.setattr(world.d, "_merge_tip", AsyncMock(return_value=""))
    await restarted(world, cid)
    assert world.rec(cid)["stage"] == "landing"
    assert world.rec(cid)["on_main"]
    monkeypatch.setattr(world.d, "_merge_tip", tip)
    await world.d._flush_fast_tracks()
    assert world.rec(cid)["stage"] == "landed"
    assert world.get(cid)["column_name"] == "done"


@pytest.mark.asyncio
async def test_a_restart_where_main_lacks_the_commit_goes_back_to_work(
        world, monkeypatch):
    base = world.main()
    _refuse_done_once(world, monkeypatch)
    cid = await world.run()
    _git(world.root, "reset", "-q", "--hard", base)
    await restarted(world, cid)
    assert world.rec(cid)["stage"] == "working"
    assert not world.rec(cid)["on_main"]
