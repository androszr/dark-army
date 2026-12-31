"""A card that is too big never starts whole: it is split when its turn comes
(`daemon_card_size.py`, `docs/card-size.md`).

Seam: `test_card_split`'s world (a real store on a temp file behind the real
daemon, one channel attached as session `s1`), with `dispatch.spawn_local`
replaced by one that keeps each launch's argv."""
import asyncio
import time

import pytest

from dark_army_daemon import card_size, dispatch
from dark_army_daemon.board import MAX_QUEUED_PER_PROJECT

from tests.test_card_size import LONG_REASON, plan
from tests.test_card_split import world  # noqa: F401  (the fixture)

NOTE = ("This card is too big, so it is being split into stages first. The "
        "first stage then starts by itself.")
TURN = ("Too big for one card. It is split into stages when its turn comes.")
GAVE_UP = ("This card is too big, and splitting it did not work twice. Press "
           "Start to try again, or ask a Lead Agent to split it.")


@pytest.fixture
def launches(world, monkeypatch):  # noqa: F811
    """Every launch's `(name, argv)`; `fail` makes the next spawns refuse."""
    seen: list = []
    state = {"fail": 0}

    async def spawn(root, argv, name, **_kw):
        if state["fail"]:
            state["fail"] -= 1
            return False, "the terminal did not open", None
        seen.append((name, list(argv)))
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", spawn)
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: f"/bin/{tool}")
    return _Launches(seen, state)


class _Launches(list):
    def __init__(self, seen, state):
        super().__init__()
        self._seen, self.state = seen, state

    def __len__(self):
        return len(self._seen)

    def __getitem__(self, i):
        return self._seen[i]

    def __iter__(self):
        return iter(self._seen)

    def prompt(self, i=0):
        return self._seen[i][1][-1]

    def exe(self, i=0):
        return next(a for a in self._seen[i][1] if a.startswith("/bin/"))


def is_split(prompt):
    return prompt.startswith("Split one card's plan into stages.")


def big(world, title="The big card", steps=9, name="whole", **fields):
    """A Backlog card whose plan is over the limit, attached by nobody."""
    path = world.write(name, plan(steps))
    card = world.card(title, **fields)
    card, detail = world.store.attach_plan(card["id"], path, "")
    assert card is not None, detail
    return card


async def press(world, card, **kwargs):
    world.d._dispatch_attempts.clear()
    return await world.d.dispatch_card(card["id"], **kwargs)


def bind(world, card_id, sid="s2"):
    """The splitting session appeared and was bound to its card."""
    world.store.update(card_id, {"refine_state": "live",
                                 "refine_session_id": sid})
    world.d._session_states[sid] = {"pid": 77, "last_event": time.time(),
                                    "project": "bob"}


async def pass_once(world):
    """One board pass and the drain behind it."""
    loop = asyncio.get_running_loop()
    world.d._dispatch_attempts.clear()
    await loop.run_in_executor(
        None, world.d._reconcile_board, world.d._agents_snapshot_cache)
    await world.d._flush_queue_dispatches()
    await world.settle()


async def session_ends(world, card_id, sid="s2"):
    """The splitting session has gone: the reconcile's `ended` branch."""
    world.d._session_states.pop(sid, None)
    world.d._refine_missing_since[card_id] = (
        time.time() - world.d.BOARD_SESSION_GRACE - 1)
    await pass_once(world)


def events(world, name):
    return [p for e, p in world.events if e == name]


# --- the press ------------------------------------------------------------

@pytest.mark.asyncio
async def test_end_to_end_one_press_splits_then_stage_one_starts(
        world, launches):
    card = big(world)
    ok, detail = await press(world, card)
    assert (ok, detail) == (False, NOTE)
    assert len(launches) == 1
    assert is_split(launches.prompt())
    assert "/buildidea implement" not in launches.prompt()
    row = world.get(card["id"])
    assert row["refine_state"] == "dispatching"
    assert row["column_name"] == "backlog" and row["queue_state"] == "queued"
    bind(world, card["id"])
    made, words = await world.d.split_card_by_session("s2", world.stages(2))
    assert made, words
    await pass_once(world)
    assert len(launches) == 2
    assert "/buildidea implement" in launches.prompt(1)
    assert "stage1.md" in launches.prompt(1)
    assert events(world, "card_split_run_ended") == [
        {"status": "split", "tries": 1, "minutes": 0.0, "via": "press"}]


@pytest.mark.asyncio
async def test_never_whole_a_press_never_builds_the_implement_prompt(
        world, launches):
    card = big(world)
    await press(world, card)
    assert len(launches) == 1
    assert not any("/buildidea implement" in launches.prompt(i)
                   for i in range(len(launches)))


@pytest.mark.asyncio
async def test_never_whole_with_allow_unplanned(world, launches):
    card = big(world)
    ok, detail = await press(world, card, allow_unplanned=True)
    assert not ok and detail == NOTE
    assert is_split(launches.prompt())


@pytest.mark.asyncio
async def test_never_whole_from_the_queue(world, launches):
    card = big(world)
    world.store.update(card["id"], {"queue_state": "queued", "queued_at": 1.0})
    await pass_once(world)
    assert len(launches) == 1 and is_split(launches.prompt())
    bind(world, card["id"])
    made, words = await world.d.split_card_by_session("s2", world.stages(2))
    assert made, words
    assert events(world, "card_split_run_ended")[0]["via"] == "queue"


@pytest.mark.asyncio
async def test_never_whole_from_the_phones_verb(world, launches):
    card = big(world)
    world.d._dispatch_attempts.clear()
    ok, detail = await world.d.start_project(world.root)
    assert len(launches) == 1 and is_split(launches.prompt())


@pytest.mark.asyncio
async def test_never_whole_from_the_start_when_planned_tick(world, launches):
    card = big(world, start_when_planned="1")
    await world.d._auto_start_after_refine(card["id"])
    assert len(launches) == 1 and is_split(launches.prompt())
    assert world.get(card["id"])["dispatch_error"] == ""


@pytest.mark.asyncio
async def test_a_second_press_opens_no_second_session(world, launches):
    card = big(world)
    await press(world, card)
    ok, detail = await press(world, card)
    assert not ok and detail == NOTE
    bind(world, card["id"])
    ok, detail = await press(world, card)
    assert detail == NOTE and len(launches) == 1


# --- the queue ------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_card_that_waits_for_another_is_not_split_until_it_lands(
        world, launches):
    blocker = world.card("Earlier work", column_name="backlog")
    card = big(world)
    world.store.update(card["id"], {"blocked_by": blocker["id"]})
    ok, _ = await press(world, card)
    assert not ok and len(launches) == 0
    assert world.get(card["id"])["queue_state"] == "queued"
    await pass_once(world)
    assert len(launches) == 0
    world.store.update(blocker["id"], {"column_name": "done"})
    await pass_once(world)
    assert len(launches) == 1 and is_split(launches.prompt())


@pytest.mark.asyncio
async def test_the_queue_goes_on_past_a_card_being_split(world, launches):
    card = big(world)
    other = big(world, "Small one", steps=3, name="small")
    await press(world, card)
    bind(world, card["id"])
    ok, _ = await press(world, other)
    assert ok
    assert len(launches) == 2 and "small.md" in launches.prompt(1)


@pytest.mark.asyncio
async def test_two_big_cards_are_never_split_at_once(world, launches):
    one = big(world)
    two = big(world, "Another big one", name="other")
    await press(world, one)
    bind(world, one["id"])
    ok, detail = await press(world, two)
    assert not ok and detail == TURN
    await pass_once(world)
    assert len(launches) == 1
    assert world.get(two["id"])["queue_state"] == "queued"
    frame = world.frame(two["id"])
    assert frame["queue_reason"] == TURN and frame["queue_ready"] is False
    mine = world.frame(one["id"])
    assert mine["queue_reason"] == "Being split into stages"
    assert mine["queue_wait"] == "Being split into stages"


@pytest.mark.asyncio
async def test_a_card_over_the_limit_that_waits_says_it_will_be_split(
        world, launches):
    running = world.card("Running", column_name="backlog")
    world.store.update(running["id"], {
        "link_state": "live", "session_id": "s1",
        "column_name": "in_progress"})
    world.d._session_states["s1"]["state"] = "working"
    card = big(world)
    world.d._claiming_session_ids = lambda: {"s1"}
    ok, _ = await press(world, card)
    assert not ok and len(launches) == 0
    assert world.frame(card["id"])["queue_reason"] == TURN


@pytest.mark.asyncio
async def test_the_stages_inherit_the_place_and_stage_one_is_next(
        world, launches):
    card = big(world)
    await press(world, card)
    bind(world, card["id"])
    before = world.get(card["id"])
    with world.store._lock:
        world.store._conn.execute(
            "UPDATE cards SET queue_rank=3.5 WHERE id=?", (card["id"],))
        world.store._conn.commit()
    made, words = await world.d.split_card_by_session(
        "s2", world.stages(3, steps=3))
    assert made, words
    for row in (world.get(c["id"]) for c in made):
        assert row["queue_state"] == "queued"
        assert row["queued_at"] == before["queued_at"]
        assert row["queue_rank"] == 3.5
    last = world.get(card["id"])
    assert last["refine_state"] == "" and last["refine_session_id"] == "s2"
    await pass_once(world)
    assert len(launches) == 2 and "stage1.md" in launches.prompt(1)
    assert [world.get(c["id"])["queue_state"] for c in made[1:]] == [
        "queued", "queued"]


@pytest.mark.asyncio
async def test_the_stages_may_pass_a_full_queue(world, launches):
    card = big(world)
    await press(world, card)
    bind(world, card["id"])
    for n in range(MAX_QUEUED_PER_PROJECT - 1):
        other = world.card(f"Waiting {n}")
        world.store.update(other["id"], {"queue_state": "queued",
                                         "queued_at": 9e9})
    made, words = await world.d.split_card_by_session(
        "s2", world.stages(3, steps=3))
    assert made, words
    assert world.store.queued_counts("bob") == (MAX_QUEUED_PER_PROJECT + 2, 0)


@pytest.mark.asyncio
async def test_a_full_queue_refuses_and_opens_nothing(world, launches):
    for n in range(MAX_QUEUED_PER_PROJECT):
        other = world.card(f"Waiting {n}")
        world.store.update(other["id"], {"queue_state": "queued",
                                         "queued_at": 1.0})
    card = big(world)
    world.d._slot_refusal = lambda *a, **k: False
    ok, detail = await press(world, card)
    assert not ok and "no free place in its queue" in detail
    assert len(launches) == 0
    assert world.get(card["id"])["refine_state"] == ""


@pytest.mark.asyncio
async def test_unqueued_during_the_run_the_stages_land_unqueued(
        world, launches):
    card = big(world)
    await press(world, card)
    bind(world, card["id"])
    ok, detail = await world.d.unqueue_card(card["id"])
    assert ok, detail
    made, words = await world.d.split_card_by_session("s2", world.stages(2))
    assert made, words
    assert all(world.get(c["id"])["queue_state"] == "" for c in made)


# --- the attaching session ------------------------------------------------

@pytest.mark.asyncio
async def test_the_open_attaching_session_is_waited_for(world, launches):
    card = world.card("The big card")
    await world.attach(world.whole(9))
    ok, detail = await press(world, card)
    assert not ok and detail == NOTE
    assert len(launches) == 0
    assert world.get(card["id"])["queue_state"] == "queued"
    await pass_once(world)
    assert len(launches) == 0
    assert world.frame(card["id"])["queue_reason"] == "Being split into stages"
    reply = await world.split(world.stages(2))
    assert reply["ok"], reply
    await pass_once(world)
    assert len(launches) == 1 and "stage1.md" in launches.prompt()


@pytest.mark.parametrize("why", ["too_long", "gone"])
@pytest.mark.asyncio
async def test_a_silent_or_closed_attaching_session_is_not_waited_for(
        world, launches, monkeypatch, why):
    clock = [1000.0]
    monkeypatch.setattr(world.d, "_size_now", lambda: clock[0])
    card = world.card("The big card")
    await world.attach(world.whole(9))
    await press(world, card)
    assert len(launches) == 0
    if why == "too_long":
        clock[0] += 30 * 60
    else:
        world.d._session_states.pop("s1")
    await pass_once(world)
    assert len(launches) == 1 and is_split(launches.prompt())


# --- failures -------------------------------------------------------------

@pytest.mark.asyncio
async def test_first_failure_retries_and_the_second_leaves_the_queue(
        world, launches):
    card = big(world)
    other = big(world, "Small one", steps=3, name="small")
    await press(world, card)
    bind(world, card["id"])
    await session_ends(world, card["id"])
    row = world.get(card["id"])
    assert row["queue_state"] == "queued" and row["dispatch_error"] == ""
    await pass_once(world)
    assert len(launches) == 2 and is_split(launches.prompt(1))
    bind(world, card["id"], "s3")
    await session_ends(world, card["id"], "s3")
    row = world.get(card["id"])
    assert row["queue_state"] == "" and row["dispatch_error"] == GAVE_UP
    assert [e["status"] for e in events(world, "card_split_run_ended")] == [
        "retry", "gave_up"]
    assert [e["tries"] for e in events(world, "card_split_run_ended")] == [1, 2]
    ok, _ = await press(world, other)
    assert ok, "the cards behind it go on"


@pytest.mark.asyncio
async def test_a_persons_press_starts_the_count_again(world, launches):
    card = big(world)
    for sid in ("s2", "s3"):
        if sid == "s2":
            await press(world, card)
        else:
            await pass_once(world)
        bind(world, card["id"], sid)
        await session_ends(world, card["id"], sid)
    assert world.get(card["id"])["dispatch_error"] == GAVE_UP
    ok, detail = await press(world, card)
    assert detail == NOTE
    bind(world, card["id"], "s4")
    await session_ends(world, card["id"], "s4")
    assert world.get(card["id"])["queue_state"] == "queued"


@pytest.mark.asyncio
async def test_a_session_that_never_appears_counts_as_a_try(world, launches):
    card = big(world)
    await press(world, card)
    world.store.update(card["id"], {"dispatched_at": 1.0})
    await pass_once(world)
    row = world.get(card["id"])
    assert row["queue_state"] == "queued" and row["dispatch_error"] == ""
    assert events(world, "card_split_run_ended")[0]["status"] == "retry"


@pytest.mark.asyncio
async def test_a_failed_spawn_counts_as_a_try(world, launches):
    card = big(world)
    launches.state["fail"] = 2
    ok, detail = await press(world, card)
    assert not ok and detail == "the terminal did not open"
    assert world.get(card["id"])["queue_state"] == "queued"
    await pass_once(world)
    row = world.get(card["id"])
    assert row["queue_state"] == "" and row["dispatch_error"] == GAVE_UP
    assert len(launches) == 0


@pytest.mark.asyncio
async def test_a_reason_written_during_the_run_starts_it_whole(
        world, launches):
    card = big(world)
    await press(world, card)
    bind(world, card["id"])
    world.write("whole", plan(
        9, header=[f"- **One card because:** {LONG_REASON}"]))
    await session_ends(world, card["id"])
    await pass_once(world)
    assert len(launches) == 2
    assert "/buildidea implement" in launches.prompt(1)
    assert events(world, "card_split_run_ended") == []


# --- exemptions -----------------------------------------------------------

def _set(world, card_id, **fields):
    with world.store._lock:
        for key, value in fields.items():
            world.store._conn.execute(
                f"UPDATE cards SET {key}=? WHERE id=?", (value, card_id))
        world.store._conn.commit()


@pytest.mark.parametrize("why", [
    "reason", "stage", "unreadable", "route_step", "scout", "goal", "session",
    "branch_with_work", "unsaved_edit", "small"])
@pytest.mark.asyncio
async def test_exempt_cards_are_not_split(world, launches, monkeypatch, why):
    header = []
    steps = 9
    if why == "reason":
        header = [f"- **One card because:** {LONG_REASON}"]
    elif why == "stage":
        header = ["- **Split from:** plans/older.md"]
    elif why == "small":
        steps = 8
    text = (plan(9, listed=["no list here"]) if why == "unreadable"
            else plan(steps, header=header))
    path = world.write("whole", text)
    card = world.card("Card")
    card, detail = world.store.attach_plan(card["id"], path, "")
    assert card, detail
    if why == "route_step":
        _set(world, card["id"], route_step="1")
    elif why in ("scout", "goal"):
        _set(world, card["id"], kind=why)
    elif why == "session":
        _set(world, card["id"], session_id="s9", link_state="ended")
    elif why in ("branch_with_work", "unsaved_edit"):
        _set(world, card["id"], worktree_branch="card/x")
        monkeypatch.setattr(world.d, "_card_built_nothing_sync",
                            lambda row: False)
    row = world.get(card["id"])
    assert not world.d._needs_split_sync(row), why
    if why not in ("goal", "session"):
        ok, detail = await press(world, card)
        assert detail != NOTE
        assert not any(is_split(launches.prompt(i))
                       for i in range(len(launches)))


@pytest.mark.asyncio
async def test_a_branch_that_holds_nothing_is_never_started(
        world, launches, monkeypatch):
    card = big(world)
    _set(world, card["id"], worktree_branch="card/x")
    monkeypatch.setattr(world.d, "_card_built_nothing_sync", lambda row: True)
    assert world.d._needs_split_sync(world.get(card["id"]))


@pytest.mark.asyncio
async def test_exempt_a_queued_card_that_ran_before_goes_on_whole(
        world, launches):
    card = big(world)
    _set(world, card["id"], session_id="old", link_state="ended",
         queue_state="queued")
    assert not world.d._needs_split_sync(world.get(card["id"]))
    assert "queue_reason" not in (world.frame(card["id"]) or {}) or \
        world.frame(card["id"])["queue_reason"] != TURN


@pytest.mark.asyncio
async def test_a_text_over_the_limit_is_split_too(world, launches):
    path = world.write("whole", plan(3, chars=card_size.MAX_STEP_CHARS + 1))
    card = world.card("Long words")
    card, _ = world.store.attach_plan(card["id"], path, "")
    await press(world, card)
    assert is_split(launches.prompt())


# --- batches, assistants, goals ------------------------------------------

@pytest.mark.asyncio
async def test_a_batch_leaves_out_the_big_card_and_says_why(world, launches):
    a = big(world, "Small A", steps=3, name="a")
    b = big(world, "Small B", steps=3, name="b")
    c = big(world)
    world.d.board_parallel_limit = 3
    ok, detail = await world.d.start_cards([a["id"], b["id"], c["id"]])
    assert ok, detail
    assert "The big card" in detail and "too big for one card" in detail
    assert world.get(c["id"])["batch_id"] == ""
    assert len(launches) == 1 and not is_split(launches.prompt())


@pytest.mark.asyncio
async def test_an_epic_press_leaves_the_big_card_out_too(world, launches):
    a = big(world, "Small A", steps=3, name="a")
    b = big(world, "Small B", steps=3, name="b")
    c = big(world)
    epic, detail = world.store.create_epic(
        world.root, "bob", "Redesign", card_ids=[a["id"], b["id"], c["id"]])
    assert epic, detail
    world.d.board_parallel_limit = 3
    ok, detail = await world.d.start_epic(epic["id"])
    assert ok, detail
    assert "too big for one card" in detail


@pytest.mark.asyncio
async def test_a_codex_card_is_split_by_codex(world, launches):
    card = big(world, tool="codex")
    await press(world, card)
    assert launches.exe() == "/bin/codex"
    assert launches[0][1][-2] == "--"


@pytest.mark.asyncio
async def test_a_grok_card_is_split_by_claude_and_binds(world, launches):
    card = big(world, tool="grok")
    await press(world, card)
    assert launches.exe() == "/bin/claude"
    assert world.d._split_tool_of(world.get(card["id"])) == "claude"
    bind(world, card["id"])
    made, words = await world.d.split_card_by_session("s2", world.stages(2))
    assert made, words
    assert {world.get(c["id"])["tool"] for c in made} == {"grok"}


@pytest.mark.asyncio
async def test_an_assistant_that_is_not_installed_refuses(
        world, launches, monkeypatch):
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: None)
    card = big(world)
    ok, detail = await press(world, card)
    assert not ok and "is not installed" in detail
    assert world.get(card["id"])["queue_state"] == ""
    assert len(launches) == 0


@pytest.mark.asyncio
async def test_a_goals_big_card_is_split_under_its_gesture(
        world, launches, monkeypatch):
    goal = world.card("The goal")
    _set(world, goal["id"], kind="goal", column_name="in_progress",
         session_id="s1", link_state="live")
    card = big(world)
    other = big(world, "Next goal card", steps=3, name="next")
    _set(world, card["id"], goal_id=goal["id"])
    _set(world, other["id"], goal_id=goal["id"])
    monkeypatch.setattr(world.d, "_goal_allows", lambda *a, **k: True)
    monkeypatch.setattr(world.d, "_goal_share", lambda goal: 100)
    monkeypatch.setattr(world.d, "_goal_window_reading",
                        lambda *a, **k: (0.0, None))
    world.d.launch_accounts_enabled = False
    world.d._goal_candidates = [card["id"]]
    await world.d._flush_goal_starts()
    assert len(launches) == 1 and is_split(launches.prompt())
    row = world.get(card["id"])
    assert row["dispatch_error"] == "" and row["queue_state"] == ""
    bind(world, card["id"])
    starts, _ = world.d._goal_decision(world.store.cards())
    assert starts == [], "nothing else of the goal starts beside the split"


def test_the_split_prompt_is_complete_and_is_no_slash_command():
    size = card_size.measure(plan(9))
    orders = card_size.split_orders(size, "/p/plans/whole.md")
    prompt = dispatch.split_prompt(
        {"title": "The big card", "plan_path": "/p/plans/whole.md"}, orders)
    assert not prompt.startswith(("/", "-"))
    for part in ("Title: The big card", "/p/plans/whole.md", orders,
                 "Ask the person nothing", "Change no product code",
                 "dark-army-close-out --plan"):
        assert part in prompt
    assert dispatch.prompt_refusal("claude", prompt) is None


def test_the_words_of_the_split():
    assert dispatch.SPLITTING_NOTE == NOTE
    assert dispatch.SPLIT_TURN_REASON == TURN
    assert dispatch.SPLIT_GAVE_UP_REFUSAL == GAVE_UP


# --- a card that ran, automatic starting off, delegated starts -------------

@pytest.mark.asyncio
@pytest.mark.parametrize("phase,split", [("implementation", False),
                                         ("refinement", True)])
async def test_exempt_a_reset_card_that_was_built_is_not_split(
        world, launches, phase, split):
    card = big(world)
    world.store.record_outcome_run(card["id"], "claude", "old", phase)
    _set(world, card["id"], session_id="old", link_state="ended",
         column_name="in_progress")
    await world.d.reset_card(card["id"], {"column_name": "backlog"})
    assert world.get(card["id"])["session_id"] == ""
    await press(world, card)
    assert is_split(launches.prompt()) is split


def test_the_split_prompt_repeats_a_refused_call_a_bounded_number_of_times(
        world):
    text = dispatch.split_prompt(big(world), "orders")
    assert "at most two more times" in text
    assert "Only after a yes, or after you have given up" in text


@pytest.mark.asyncio
async def test_with_automatic_starting_off_the_words_promise_nothing(
        world, launches):
    world.d.board_autostart_enabled = False
    world.d.board_parallel_limit = 3
    first = big(world)
    second = big(world, "Second big", name="second")
    ok, detail = await press(world, first)
    assert (ok, detail) == (False, dispatch.SPLITTING_NOTE_BY_HAND)
    bind(world, first["id"])
    ok, detail = await press(world, second)
    assert (ok, detail) == (False, dispatch.SPLIT_TURN_BY_HAND)
    assert world.frame(second["id"])["queue_reason"] == \
        dispatch.SPLIT_TURN_BY_HAND


@pytest.mark.asyncio
async def test_with_automatic_starting_off_a_failed_split_says_so(
        world, launches):
    world.d.board_autostart_enabled = False
    card = big(world)
    await press(world, card)
    bind(world, card["id"])
    await session_ends(world, card["id"])
    after = world.get(card["id"])
    assert after["queue_state"] == ""
    assert after["dispatch_error"] == dispatch.SPLIT_FAILED_BY_HAND
    assert [e["status"] for e in events(world, "card_split_run_ended")] == \
        ["gave_up"]


@pytest.mark.asyncio
async def test_a_chief_start_that_opens_a_split_is_accepted(
        world, launches, monkeypatch):
    card = big(world)
    monkeypatch.setattr(world.d, "_is_chief_session", lambda sid: True)
    started, detail = await world.d.chief_start_card("chief", card["id"])
    assert started is not None, detail
    assert detail == NOTE and len(launches) == 1


def test_stages_that_landed_during_the_pass_are_not_ended(world):
    card = big(world)
    _set(world, card["id"], refine_state="live", refine_session_id="s2")
    stale = world.get(card["id"])
    assert not world.store.end_split_run(card["id"], "other.md", "s2")
    _set(world, card["id"], refine_state="")
    assert not world.store.end_split_run(card["id"], stale["plan_path"], "s2")
    assert world.get(card["id"])["refine_state"] == ""


@pytest.mark.asyncio
async def test_a_root_edited_during_the_press_is_never_opened(
        world, launches, monkeypatch, tmp_path):
    roots = []

    async def spawn(root, argv, name, **_kw):
        roots.append(root)
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", spawn)
    card = big(world)
    other = tmp_path / "unjudged"
    other.mkdir()
    real = world.d._needs_split

    async def edited_meanwhile(seen):
        needs = await real(seen)
        moved, detail = await world.d.update_card(
            seen["id"], {"root": str(other)})
        assert moved is not None, detail
        return needs

    monkeypatch.setattr(world.d, "_needs_split", edited_meanwhile)
    await press(world, card)
    assert roots == [card["root"]]


@pytest.mark.asyncio
async def test_a_chief_start_that_only_queues_by_hand_is_not_accepted(
        world, launches, monkeypatch):
    world.d.board_autostart_enabled = False
    world.d.board_parallel_limit = 3
    first = big(world)
    second = big(world, "Second big", name="second")
    await press(world, first)
    bind(world, first["id"])
    monkeypatch.setattr(world.d, "_is_chief_session", lambda sid: True)
    started, detail = await world.d.chief_start_card("chief", second["id"])
    assert started is None
    assert detail == dispatch.SPLIT_TURN_BY_HAND


@pytest.mark.asyncio
async def test_a_refining_card_dragged_to_backlog_is_not_called_a_split(
        world, launches):
    card = world.card("No plan yet")
    world.store.update(card["id"], {"refine_state": "live",
                                    "refine_session_id": "s2"})
    assert not world.d._split_running(world.get(card["id"]))
    ok, detail = await press(world, card, allow_unplanned=True)
    assert not ok and "being refined" in detail
    assert len(launches) == 0


@pytest.mark.parametrize("since", ["sent_back", "stages_landed"])
@pytest.mark.asyncio
async def test_a_card_that_moved_on_after_its_run_ended_counts_no_try(
        world, launches, since):
    """The board pass saw the run end; before the loop counts it, a person
    sent the card back or its stages landed. With automatic starting off a
    counted try would dequeue the card and write a failure on it."""
    world.d.board_autostart_enabled = False
    card = big(world)
    await press(world, card)
    bind(world, card["id"])
    stages = world.stages(2)
    world.d._split_ended = [(card["id"], None)]
    if since == "sent_back":
        await world.d.reset_card(card["id"], {"column_name": "prep"})
    else:
        made, words = await world.d.split_card_by_session("s2", stages)
        assert made, words
    before = world.get(card["id"])
    world.events.clear()
    await world.d._flush_split_ends()
    assert world.get(card["id"]) == before
    assert before["dispatch_error"] == ""
    assert events(world, "card_split_run_ended") == []
