"""A too-big card is split into ordered stages (`daemon_card_size.py`,
`BoardStore.split_card`, `docs/card-size.md`).

Seam: a `BoardStore` on a temp file behind the real daemon, one channel
attached as session `s1`, `dispatch.spawn_local` stubbed."""
import asyncio
import os

import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon import daemon_board, daemon_card_size, dispatch
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

from tests.test_board_queue import _stub_spawn
from tests.test_card_size import LONG_REASON, plan

PORT = 51000


@pytest.fixture
def world(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    (tmp_path / "proj" / "plans").mkdir(parents=True)
    root = os.path.realpath(str(tmp_path / "proj"))
    d._handle_channel_message({
        "type": "channel_attach", "port": PORT, "pid": 4242, "cwd": root,
        "session_id": "s1", "is_channel": True, "secret": "x",
        "host": cs.HOST_CLAUDE})
    d._session_states["s1"] = {"pid": 4242, "last_event": 0, "project": "bob"}
    d._agents_snapshot_cache = {"running": [], "waiting": [], "sleeping": [],
                                "finished": []}
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    d.board_load_ceiling = 0
    opened: list = []
    _stub_spawn(d, monkeypatch, opened, root)
    monkeypatch.setattr(d, "_scout_usage_holds", lambda card=None: False)
    monkeypatch.setattr(daemon_board, "_find_own_checkout", lambda: "")
    # A start notes where the project stands with git, which is not under test.
    monkeypatch.setattr(d, "_schedule_work_baseline", lambda *a: None)

    async def publish():
        return None

    monkeypatch.setattr(d, "_publish_board", publish)
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    monkeypatch.setattr(d, "_log_card_event",
                        lambda card, kind, session_id="", **detail:
                        events.append((kind, detail)))
    w = World(d, store, root)
    w.events, w.opened = events, opened
    try:
        yield w
    finally:
        store.close()


class World:
    def __init__(self, d, store, root):
        self.d, self.store, self.root = d, store, root

    def write(self, name, text):
        path = os.path.join(self.root, "plans", f"{name}.md")
        with open(path, "w") as handle:
            handle.write(text)
        return path

    def whole(self, steps=9, *, header=()):
        return self.write("whole", plan(steps, header=header))

    def card(self, title, **fields):
        base = {"title": title, "project": "bob", "root": self.root,
                "tool": "claude", "prompt": "go", "column_name": "prep",
                "author": "s1"}
        base.update(fields)
        card, detail = self.store.create(base)
        assert card is not None, detail
        return card

    def planned(self, title="The big card", path=None, session="s1", **fields):
        card = self.card(title, **fields)
        card, detail = self.store.attach_plan(
            card["id"], path or self.whole(), session)
        assert card is not None, detail
        return card

    def stages(self, count=2, *, steps=5, depends=True):
        whole = os.path.join(self.root, "plans", "whole.md")
        out = []
        for place in range(1, count + 1):
            header = [f"- **Stage:** {place} of {count}",
                      f"- **Split from:** {whole}"]
            if depends and place > 1:
                header.append(f"- **Depends on:** Stage card {place - 1}")
            out.append({"title": f"Stage card {place}", "summary": "part",
                        "plan": self.write(f"stage{place}",
                                           plan(steps, header=header))})
        return out

    async def attach(self, path):
        return await self.d._route_channel(
            {"type": "board_attach_request", "port": PORT, "path": path})

    async def split(self, stages, secret="x"):
        msg = {"type": "board_split_request", "port": PORT, "stages": stages}
        if secret is not None:
            msg["secret"] = secret
        return await self.d._route_channel(msg)

    async def settle(self):
        while self.d._auto_start_tasks:
            await asyncio.gather(*list(self.d._auto_start_tasks))
            # A gather of finished tasks returns without yielding, and the
            # set is emptied by their done callbacks.
            await asyncio.sleep(0)

    def get(self, card_id):
        return self.store.get(card_id)

    def dump(self):
        return [tuple(r) for r in self.store._conn.execute(
            "SELECT * FROM cards ORDER BY id").fetchall()]

    def frame(self, card_id):
        return next(c for c in self.d._build_board_state()["cards"]
                    if c["id"] == card_id)


@pytest.mark.asyncio
async def test_end_to_end_a_nine_step_plan_becomes_stages_that_wait(world):
    card = world.card("The big card")
    path = world.whole(9)
    reply = await world.attach(path)
    assert reply["ok"], reply
    assert "too big" in reply["size_note"]
    assert "dark_army_split_card" in reply["size_note"]
    assert world.frame(card["id"])["dependents_line"].startswith(
        "Too big for one card: 9 things to build")

    split = await world.split(world.stages(2))
    assert split == {"ok": True, "detail": "split",
                     "stages": ["Stage card 1", "The big card"]}, split
    first = next(c for c in world.store.cards()
                 if c["title"] == "Stage card 1")
    last = world.get(card["id"])
    assert first["column_name"] == last["column_name"] == "backlog"
    assert first["blocked_by"] == ""
    assert last["blocked_by"] == first["id"]
    assert world.frame(card["id"])["dependents_line"] == "Stage 2 of 2."
    assert world.frame(first["id"])["dependents_line"].startswith(
        "Stage 1 of 2. Unblocks: ")
    assert world.frame(first["id"])["unblocks_line"] == (
        'Unblocks: "The big card"')


@pytest.mark.asyncio
async def test_every_field_the_stages_take_from_the_whole_card(world):
    blocker = world.card("Earlier work")
    waiter = world.card("Later work")
    card = world.planned(priority="3", model="", effort="",
                         with_partner="1", area="conductor",
                         filed_by="magpie", workflow="bc-verifier")
    world.store.update(card["id"], {"blocked_by": blocker["id"]})
    world.store.update(waiter["id"], {"blocked_by": card["id"]})
    with world.store._lock:
        world.store._conn.execute(
            "UPDATE cards SET epic_id='e1', epic_rank=2, epic_pinned='1',"
            " goal_id='g1', attachments='a/1.png', plan_approved='x',"
            " plan_approved_at=1 WHERE id=?", (card["id"],))
        world.store._conn.commit()
    before = world.get(card["id"])
    reply = await world.split(world.stages(3, steps=3))
    assert reply["ok"], reply
    one, two = [next(c for c in world.store.cards() if c["title"] == t)
                for t in ("Stage card 1", "Stage card 2")]
    for made in (one, two):
        for key in BoardStore._SPLIT_COPIED:
            assert made[key] == before[key], key
        assert made["refine_session_id"] == ""
        assert made["plan_path"].endswith(".md")
        assert made["column_name"] == "backlog"
    last = world.get(card["id"])
    assert last["title"] == "The big card"
    assert last["plan_path"].endswith("stage3.md")
    assert last["plan_approved"] == "" and last["plan_approved_at"] is None
    assert one["blocked_by"] == blocker["id"]
    assert two["blocked_by"] == one["id"]
    assert last["blocked_by"] == two["id"]
    assert world.get(waiter["id"])["blocked_by"] == card["id"]
    note = world.store.messages(card["id"])[-1]
    assert note["author"] == "bob" and "whole.md" in note["text"]


@pytest.mark.asyncio
async def test_a_crash_between_the_inserts_and_the_update_rolls_back(
        world, monkeypatch):
    world.planned()
    before = world.dump()
    real = world.store._attach_plan_locked
    calls = []

    def second_one_fails(*args):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("disk gone")
        return real(*args)

    monkeypatch.setattr(world.store, "_attach_plan_locked", second_one_fails)
    stages = world.stages(3, steps=3)
    card = world.store.cards()[0]
    with pytest.raises(RuntimeError):
        world.store.split_card(card["id"], card["plan_path"], stages,
                               "bob", 1.0)
    assert world.dump() == before


@pytest.mark.parametrize("field,value", [
    ("column_name", "prep"), ("batch_id", "b1"),
    ("session_id", "s9"), ("link_state", "dispatching")])
@pytest.mark.asyncio
async def test_a_card_that_moved_on_refuses_and_rollback_leaves_the_board(
        world, field, value):
    card = world.planned()
    whole = card["plan_path"]
    with world.store._lock:
        world.store._conn.execute(
            f"UPDATE cards SET {field}=? WHERE id=?", (value, card["id"]))
        world.store._conn.commit()
    before = world.dump()
    made, words = world.store.split_card(
        card["id"], whole, world.stages(2), "bob", 1.0)
    assert made is None and words == BoardStore.SPLIT_MOVED_REFUSAL
    assert world.dump() == before


@pytest.mark.asyncio
async def test_a_stranger_splits_nothing(world):
    world.planned(session="s2", author="s2")
    before = world.dump()
    reply = await world.split(world.stages(2))
    assert not reply["ok"]
    assert world.dump() == before
    assert ("card_split", {"status": "refused_card", "count": 2,
                           "own_project": False}) in world.events


@pytest.mark.asyncio
async def test_a_lead_splits_only_a_card_it_holds(world, monkeypatch):
    card = world.planned(session="", author="s2")
    filed: list = []
    monkeypatch.setattr(world.d, "_permission_filed",
                        lambda sid, cid: filed.append(cid))
    monkeypatch.setattr(world.d, "_lead_may",
                        lambda sid, row: (False, "no hold"))
    assert not (await world.split(world.stages(2)))["ok"]
    monkeypatch.setattr(world.d, "_lead_may", lambda sid, row: (True, ""))
    reply = await world.split(world.stages(2))
    assert reply["ok"], reply
    assert world.get(card["id"])["plan_path"].endswith("stage2.md")
    assert len(filed) == 1 and filed[0] != card["id"]


@pytest.mark.parametrize("break_it,words", [
    ("same_file", "one plan file"),
    ("whole_file", "whole plan's own file"),
    ("outside", "inside the card's own project"),
    ("title", "already called"),
    ("depends", "neither a card nor an earlier stage"),
    ("split_from", "Split from:"),
    ("one_stage", "stages"),
    ("too_big", "still too big"),
])
@pytest.mark.asyncio
async def test_the_daemon_refuses_in_words_and_changes_nothing(
        world, tmp_path, break_it, words):
    world.planned()
    world.card("Already Here")
    stages = world.stages(2)
    if break_it == "same_file":
        stages[1]["plan"] = stages[0]["plan"]
    elif break_it == "whole_file":
        stages[1]["plan"] = os.path.join(world.root, "plans", "whole.md")
    elif break_it == "outside":
        away = tmp_path / "away.md"
        away.write_text(plan(3))
        stages[1]["plan"] = str(away)
    elif break_it == "title":
        stages[0]["title"] = "already here"
    elif break_it in ("depends", "split_from", "too_big"):
        whole = os.path.join(world.root, "plans", "whole.md")
        header = ["- **Stage:** 2 of 2", f"- **Split from:** {whole}"]
        if break_it == "depends":
            header.append("- **Depends on:** Nobody at all")
        if break_it == "split_from":
            header[1] = "- **Split from:** plans/other.md"
        world.write("stage2", plan(9 if break_it == "too_big" else 5,
                                   header=header))
    elif break_it == "one_stage":
        stages = stages[:1]
    before = world.dump()
    reply = await world.split(stages)
    assert not reply["ok"] and words in reply["detail"], reply
    assert world.dump() == before


@pytest.mark.asyncio
async def test_a_stage_is_never_split_again(world):
    world.planned(path=world.whole(
        9, header=["- **Split from:** plans/older.md"]))
    reply = await world.split(world.stages(2))
    assert not reply["ok"] and "never split again" in reply["detail"]


@pytest.mark.asyncio
async def test_a_small_plan_answers_as_before(world):
    card = world.card("Small")
    reply = await world.attach(world.whole(8))
    assert reply["ok"] and reply["size_note"] == ""
    assert "dependents_line" not in world.frame(card["id"])


@pytest.mark.asyncio
async def test_a_reason_means_no_orders_and_the_card_says_why(world):
    card = world.card("Kept")
    reply = await world.attach(world.whole(
        12, header=[f"- **One card because:** {LONG_REASON}"]))
    assert reply["size_note"] == ""
    assert world.frame(card["id"])["dependents_line"] == (
        f"Kept as one card: {LONG_REASON}.")


@pytest.mark.asyncio
async def test_the_add_card_reply_carries_the_orders(world):
    path = world.whole(9)
    reply = await world.d._route_channel(
        {"type": "board_card_request", "port": PORT, "title": "Filed",
         "plan": path})
    assert reply["ok"] and reply["plan_attached"], reply
    assert "dark_army_split_card" in reply["size_note"]


@pytest.mark.asyncio
async def test_the_leads_attach_detail_carries_the_orders(world):
    card = world.card("Handed", author="s2")
    ok, detail = await world.d._handoff_attach(
        card, {"path": world.whole(9)}, report=False, still=lambda: "")
    assert ok and detail.startswith("plan attached. This plan is too big")


def test_the_channel_reply_names_its_own_tool():
    server = cs.ChannelServer.__new__(cs.ChannelServer)
    server.name = cs.LEGACY_NAME
    assert server._size_note(
        {"size_note": "call dark_army_split_card"}) == "call bob_split_card"
    assert server._size_note({}) == ""


@pytest.mark.asyncio
async def test_a_dragged_card_and_an_edited_plan_are_seen_by_the_next_pass(
        world):
    path = world.whole(3)
    card = world.card("Dragged")
    with world.store._lock:
        world.store._conn.execute(
            "UPDATE cards SET plan_path=?, column_name='backlog' WHERE id=?",
            (path, card["id"]))
        world.store._conn.commit()
    world.d._reconcile_board(world.d._agents_snapshot_cache)
    checked = [p for e, p in world.events if e == "card_size_checked"]
    assert checked == [{"total": 1, "over": 0, "excepted": 0,
                        "unreadable": 0}]
    world.write("whole", plan(11))
    world.d._reconcile_board(world.d._agents_snapshot_cache)
    world.d._reconcile_board(world.d._agents_snapshot_cache)
    seen = [p for e, p in world.events if e == "card_over_size"]
    assert len(seen) == 1
    assert seen[0]["trigger"] == "steps" and seen[0]["steps"] == 11
    assert len([1 for e, _ in world.events if e == "card_size_checked"]) == 1
    assert world.frame(card["id"])["dependents_line"].startswith("Too big")


@pytest.mark.asyncio
async def test_a_ticked_card_waits_thirty_minutes_then_starts_whole(
        world, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(world.d, "_size_now", lambda: clock[0])
    world.d._loop = asyncio.get_running_loop()
    card = world.card("Ticked", start_when_planned="1")
    await world.attach(world.whole(9))
    await world.settle()
    assert world.opened == []
    assert world.get(card["id"])["start_when_planned"] == "1"
    loop = asyncio.get_running_loop()
    clock[0] += daemon_card_size.SIZE_WAIT_SECONDS - 1
    await loop.run_in_executor(
        None, world.d._reconcile_board, world.d._agents_snapshot_cache)
    await world.settle()
    assert world.opened == []
    clock[0] += 1
    await loop.run_in_executor(
        None, world.d._reconcile_board, world.d._agents_snapshot_cache)
    await asyncio.sleep(0)
    await world.settle()
    assert len(world.opened) == 1
    assert world.get(card["id"])["start_when_planned"] == ""


@pytest.mark.asyncio
async def test_a_ticked_cards_stages_start_in_order(world):
    card = world.card("Ticked", start_when_planned="1")
    await world.attach(world.whole(9))
    await world.settle()
    reply = await world.split(world.stages(2))
    assert reply["ok"], reply
    await world.settle()
    assert len(world.opened) == 1
    first = next(c for c in world.store.cards()
                 if c["title"] == "Stage card 1")
    assert first["column_name"] == "in_progress"
    last = world.get(card["id"])
    assert last["queue_state"] == "queued"
    assert last["start_when_planned"] == ""


def test_the_words_never_land_on_a_done_card(world):
    card = world.planned()
    world.store.update(card["id"], {"column_name": "done"})
    assert "dependents_line" not in world.frame(card["id"])


@pytest.mark.parametrize("secret", [None, "", "wrong"])
@pytest.mark.parametrize("kind", ["own", "goal", "lead"])
@pytest.mark.asyncio
async def test_a_split_without_the_channels_secret_is_refused(
        world, monkeypatch, secret, kind):
    card = world.planned(session="" if kind == "lead" else "s1",
                         author="s2" if kind == "lead" else "s1")
    if kind == "goal":
        with world.store._lock:
            world.store._conn.execute(
                "UPDATE cards SET goal_id='g1' WHERE id=?", (card["id"],))
            world.store._conn.commit()
    monkeypatch.setattr(world.d, "_lead_may", lambda sid, row: (True, ""))
    stages = world.stages(2)
    before = world.dump()
    reply = await world.split(stages, secret=secret)
    assert not reply["ok"] and "which session asked" in reply["detail"]
    assert world.dump() == before


def test_the_channel_sends_its_secret_with_a_split():
    server = cs.ChannelServer.__new__(cs.ChannelServer)
    server.name, server.port, server.secret = cs.CURRENT_NAME, 1, "s3cret"
    sent: list = []
    server.call_daemon = lambda msg: sent.append(msg)
    server._call_split_card({"stages": [{"title": "A", "plan": "a.md"}]})
    assert sent[0]["secret"] == "s3cret"


async def _held(world, monkeypatch):
    """A ticked nine-step card waiting for its stages, with a fake clock."""
    clock = [1000.0]
    monkeypatch.setattr(world.d, "_size_now", lambda: clock[0])
    world.d._loop = asyncio.get_running_loop()
    card = world.card("Ticked", start_when_planned="1")
    await world.attach(world.whole(9))
    await world.settle()
    assert world.opened == []

    async def passes(later=0):
        clock[0] += later
        await world.d._loop.run_in_executor(
            None, world.d._reconcile_board, world.d._agents_snapshot_cache)
        await asyncio.sleep(0)
        await world.settle()

    await passes()
    return card["id"], passes


@pytest.mark.asyncio
async def test_a_press_then_a_reset_never_starts_the_card_again(
        world, monkeypatch):
    cid, passes = await _held(world, monkeypatch)
    ok, detail = await world.d.dispatch_card(cid)
    # Too big to build: the press opens the splitting session and queues it.
    assert not ok and detail == dispatch.SPLITTING_NOTE
    assert world.get(cid)["start_when_planned"] == ""
    await world.d.reset_card(cid, {"column_name": "backlog"})
    await world.d.unqueue_card(cid)
    world.d._dispatch_attempts.clear()
    await passes()
    await passes(daemon_card_size.SIZE_WAIT_SECONDS)
    # The attaching session was still splitting it, so nothing ever opened.
    assert world.opened == []
    assert world.get(cid)["column_name"] == "backlog"


@pytest.mark.asyncio
async def test_queued_then_unqueued_never_starts_by_itself(world, monkeypatch):
    cid, passes = await _held(world, monkeypatch)

    async def full(card, queued_replay, *args, **kwargs):
        world.store.update(cid, {"queue_state": "queued", "queued_at": 1.0})
        return False, "queued"

    monkeypatch.setattr(world.d, "_slot_refusal", lambda *a, **k: "full")
    monkeypatch.setattr(world.d, "_enqueue_card", full)
    ok, _ = await world.d.dispatch_card(cid)
    assert not ok and world.get(cid)["queue_state"] == "queued"
    ok, detail = await world.d.unqueue_card(cid)
    assert ok, detail
    await passes()
    await passes(daemon_card_size.SIZE_WAIT_SECONDS)
    assert world.opened == []
    assert world.get(cid)["start_when_planned"] == ""


@pytest.mark.parametrize("gesture", ["unqueue", "reset", "drag"])
@pytest.mark.asyncio
async def test_each_of_a_persons_gestures_spends_the_tick(
        world, monkeypatch, gesture):
    cid, passes = await _held(world, monkeypatch)
    if gesture == "unqueue":
        world.store.update(cid, {"queue_state": "queued", "queued_at": 1.0})
        await world.d.unqueue_card(cid)
    elif gesture == "reset":
        await world.d.reset_card(cid)
    else:
        card, detail = await world.d.update_card(
            cid, {"column_name": "prep"})
        assert card is not None, detail
        await world.d.update_card(cid, {"column_name": "backlog"})
    assert world.get(cid)["start_when_planned"] == ""
    assert world.d._size_held() == {}
    await passes(daemon_card_size.SIZE_WAIT_SECONDS)
    assert world.opened == []


@pytest.mark.parametrize("field,value", [
    ("start_when_planned", ""), ("column_name", "prep")])
@pytest.mark.asyncio
async def test_the_release_reads_the_card_again(
        world, monkeypatch, field, value):
    cid, _passes = await _held(world, monkeypatch)
    stale = world.get(cid)
    world.store.update(cid, {field: value})
    held = world.d._size_held()
    held[cid] = -daemon_card_size.SIZE_WAIT_SECONDS
    # The pass judges the copy it read before the person acted.
    await world.d._loop.run_in_executor(None, world.d._consider_size, stale)
    await asyncio.sleep(0)
    await world.settle()
    assert world.opened == []


@pytest.mark.parametrize("loop_goal", [False, True])
@pytest.mark.asyncio
async def test_a_split_never_passes_a_goals_cap(world, monkeypatch, loop_goal):
    goal = world.card("Goal: X", kind="goal", column_name="in_progress")
    card = world.planned()
    with world.store._lock:
        world.store._conn.execute(
            "UPDATE cards SET goal_id=? WHERE id=?", (goal["id"], card["id"]))
        world.store._conn.commit()
    if loop_goal:
        monkeypatch.setattr(daemon_card_size.loops, "is_loop", lambda c: True)
        monkeypatch.setattr(daemon_card_size.loops, "open_limit", lambda c: 1)
        words = "cards open"
    else:
        monkeypatch.setattr(daemon_card_size.goals, "MAX_GOAL_CARDS", 1)
        words = "may file 1"
    before = world.dump()
    reply = await world.split(world.stages(2))
    assert not reply["ok"] and words in reply["detail"], reply
    assert world.dump() == before
    assert ("card_split", {"status": "refused_card", "count": 2,
                           "own_project": False}) in world.events


@pytest.mark.asyncio
async def test_a_held_batch_member_is_not_started_again_once_the_batch_is_gone(
        world, monkeypatch):
    head = world.planned("Head", path=world.write(
        "small", "## How I'll build it\n\n1. a\n"))
    cid, passes = await _held(world, monkeypatch)
    # A batch leaves a too-big card out, so the plan gains its reason first.
    world.whole(9, header=[f"- **One card because:** {LONG_REASON}"])
    ok, detail = await world.d.start_cards([head["id"], cid])
    assert ok, detail
    member = world.get(cid)
    assert member["batch_id"] and member["start_when_planned"] == ""
    assert cid not in world.d._size_held()
    # The session is gone and the member it never reached leaves the batch.
    world.store.release_batch_waiting(member["batch_id"], "left")
    world.store.update(head["id"], {"column_name": "done", "link_state": "",
                                    "session_id": ""})
    world.d._dispatch_attempts.clear()
    world.d._spawn_shell_pids.clear()
    opened = len(world.opened)
    await passes(daemon_card_size.SIZE_WAIT_SECONDS)
    after = world.get(cid)
    assert len(world.opened) == opened
    assert after["column_name"] == "backlog"
    # Only the batch's own note: no automatic start wrote over it.
    assert after["dispatch_error"] == "left"


@pytest.mark.asyncio
async def test_a_card_in_a_batch_is_not_waiting(world, monkeypatch):
    cid, passes = await _held(world, monkeypatch)
    with world.store._lock:
        world.store._conn.execute(
            "UPDATE cards SET batch_id='b1' WHERE id=?", (cid,))
        world.store._conn.commit()
    await world.d._start_released(cid)
    await passes(daemon_card_size.SIZE_WAIT_SECONDS)
    assert world.opened == [] and world.d._size_held() == {}


@pytest.mark.parametrize("automatic,left", [(True, "1"), (False, "")])
@pytest.mark.asyncio
async def test_only_a_persons_refused_start_spends_the_tick(
        world, monkeypatch, automatic, left):
    cid, _passes = await _held(world, monkeypatch)
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: "")
    if automatic:
        with daemon_board.automatic_start():
            ok, _ = await world.d.dispatch_card(cid)
    else:
        ok, _ = await world.d.dispatch_card(cid)
    assert not ok
    assert world.get(cid)["start_when_planned"] == left


@pytest.mark.asyncio
async def test_an_automatic_start_that_starts_spends_the_tick(
        world, monkeypatch):
    cid, _passes = await _held(world, monkeypatch)
    # The attaching session has had its turn.
    world.d._split_asked.clear()
    with daemon_board.automatic_start():
        ok, detail = await world.d.dispatch_card(cid)
    assert not ok and detail == dispatch.SPLITTING_NOTE
    assert len(world.opened) == 1
    assert world.get(cid)["start_when_planned"] == ""


@pytest.mark.parametrize("stored, filed", [("60", True), ("", False)])
@pytest.mark.asyncio
async def test_card_limit_of_the_goal_admits_a_split(world, stored, filed):
    goal = world.card("Goal: X", kind="goal", column_name="in_progress")
    if stored:
        world.store.set_goal_card_limit(goal["id"], int(stored))
    for n in range(39):
        world.store.create({"title": f"old {n}", "goal_id": goal["id"],
                            "root": world.root})
    card = world.planned()
    with world.store._lock:
        world.store._conn.execute(
            "UPDATE cards SET goal_id=? WHERE id=?", (goal["id"], card["id"]))
        world.store._conn.commit()
    reply = await world.split(world.stages(2))
    assert reply["ok"] is filed, reply
    if not filed:
        assert "may file 40" in reply["detail"]
