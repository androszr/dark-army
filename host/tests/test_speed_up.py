"""Speed up: more agents on one project for a while, on the person's word to
the Chief Agent (`docs/speed-up.md`).

The seams are the ones the load-ceiling and start-project tests use: a real
`BoardStore` on a temp file, `dispatch_card` / `refine_card` / `start_project`
stubbed to record calls, the load and window readings stubbed, and `time.time`
left alone because every record carries its own instants.
"""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import analytics, chief, dispatch, goals, speed_up
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.daemon_chief import CHIEF_ONLY_REFUSAL

ROOT = dispatch.normalise_root("/tmp/alpha")
WORD = "yes, speed up alpha for the next hour please"


# --- the pure module --------------------------------------------------------


def test_parse_request_defaults_and_the_persons_word():
    got, refusal = speed_up.parse_request({"project": "alpha",
                                           "persons_word": WORD})
    assert refusal == ""
    assert got["minutes"] == 120 and got["runs"] == 4
    assert got["budget"] == "half" and got["persons_word"] == WORD


def test_parse_request_clamps_minutes_and_runs():
    def parse(**kw):
        return speed_up.parse_request(
            dict(project="a", persons_word=WORD, **kw))[0]
    assert parse(minutes=5)["minutes"] == 30
    assert parse(minutes=900)["minutes"] == 480
    assert parse(runs=9)["runs"] == 6
    assert parse(runs=1)["runs"] == 2
    assert parse(minutes="lots", runs=True)["minutes"] == 120
    assert parse(runs=True)["runs"] == 4


def test_parse_request_refuses_a_bad_budget_and_a_missing_or_long_word():
    assert speed_up.parse_request(
        {"project": "a", "persons_word": WORD, "budget": "all"})[1]
    assert speed_up.parse_request({"project": "a"})[1] == (
        speed_up.NO_WORD_REFUSAL)
    assert speed_up.parse_request(
        {"project": "a", "persons_word": "x" * 401})[1] == (
        speed_up.LONG_WORD_REFUSAL)
    assert speed_up.parse_request({"persons_word": WORD})[1] == (
        speed_up.NO_PROJECT_REFUSAL)
    # A stop needs none of it.
    got, refusal = speed_up.parse_request({}, "stop")
    assert refusal == "" and got is not None
    assert speed_up.parse_request({}, "dance")[0] is None


def test_the_strip_line_and_the_chief_lines_read_plainly():
    now = 1000.0
    record = speed_up.new_record(ROOT, "alpha", {
        "minutes": 72, "runs": 6, "budget": "half",
        "persons_word": WORD}, now)
    wire = speed_up.wire(record, 4, 0, now)
    assert wire["line"] == "Sped up · 4 of 6 running · 1h12 left · budget Half"
    assert speed_up.wire(record, 4, 1, now)["line"].endswith(
        "budget Half · planning 1")
    start = speed_up.chief_start_line(record, 2)
    end = speed_up.chief_end_line(record, "expired")
    assert start.startswith("⏩") and end.startswith("⏹")
    assert "the time ran out" in end
    for line in (start, end, wire["line"]):
        assert chief.PERSONA not in line and WORD not in line


def test_plan_candidates_skip_what_is_not_a_plain_unplanned_build_card(
        tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()

    def make(title, **kw):
        fields = {"title": title, "project": "alpha", "root": "/tmp/alpha",
                  "prompt": "go", "tool": "claude", "column_name": "prep"}
        fields.update(kw)
        card, detail = store.create(fields)
        assert card is not None, detail
        return card
    plain = make("plain")
    refining = make("refining")
    store.update(refining["id"], {"refine_session_id": "s", "refine_state": "live"})
    flagged = make("flagged")
    store.update(flagged["id"], {"refine_session_id": "s2"})
    store.flag_no_work(flagged["id"], "s2", "nothing to do")
    scout = make("scout", kind="scout")
    child = make("child", goal_id="g1")
    member = make("member")
    store.update(member["id"], {"batch_id": "b1"})
    other = make("other", root="/tmp/beta", project="beta")
    mine = make("mine")
    got = speed_up.plan_candidates(store.cards(), ROOT, {mine["id"]})
    assert got == [plain["id"]]
    for skipped in (refining, flagged, scout, child, member, other):
        assert skipped["id"] not in got
    store.close()


# --- the daemon -------------------------------------------------------------


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    d.board_dispatch_enabled = True
    d.board_autostart_enabled = True
    d.board_load_ceiling = 0          # the speed-up's own 50 % then applies
    d.board_parallel_limit = 2
    d._fleet_load_meter = SimpleNamespace(
        reading={"cpu_pct": 10, "ram_pct": 10, "processes": 3})
    d._goal_window_reading = lambda snapshot=None, share=None: (10.0, None)
    d._scout_usage_holds = lambda card=None: False
    d.events = []
    d.notes = []
    d.track_event = lambda event, props=None, **kw: d.events.append(
        (event, dict(props or {}))) or True
    d._chief_note = d.notes.append
    d._chief_session_ids = lambda: {"bob"}
    try:
        yield d, store
    finally:
        store.close()


def _card(store, title, **kw):
    fields = {"title": title, "project": "alpha", "root": "/tmp/alpha",
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _plan(tmp_path, name):
    path = tmp_path / f"{name}.md"
    path.write_text(f"# {name}\n\n- **Stages:** bc-implementer\n")
    return str(path)


def _queue(store, card):
    store.update(card["id"], {"queue_state": "queued",
                              "queued_at": time.time()})


def _run(d, store, card, sid):
    store.update(card["id"], {"link_state": "live", "session_id": sid,
                              "column_name": "in_progress",
                              "queue_state": ""})
    d._session_states[sid] = {"state": "working", "last_event": time.time()}


def _running(d, store, n, prefix="r"):
    for i in range(n):
        _run(d, store, _card(store, f"running {prefix}{i}"), f"{prefix}{i}")


def _sped(d, runs=4, budget="half", minutes=120, now=None, **extra):
    now = time.time() if now is None else now
    record = speed_up.new_record(ROOT, "alpha", {
        "minutes": minutes, "runs": runs, "budget": budget,
        "persons_word": WORD}, now)
    record.update(extra)
    d._speed_up = {ROOT: record}
    return record


def _cards_before(store):
    return {c["id"]: (c["column_name"], c.get("queue_state"),
                      c.get("link_state"), c.get("session_id"))
            for c in store.cards()}


def test_lift_raises_the_limit_only_while_live(daemon):
    d, _store = daemon
    assert d._parallel_limit_for(ROOT) == 2
    now = time.time()
    _sped(d, runs=4, now=now)
    assert d._parallel_limit_for(ROOT) == 4
    assert d._base_parallel_limit_for(ROOT) == 2
    assert d._parallel_limit_for("/tmp/elsewhere") == 2
    _sped(d, runs=4, now=now - 7300)           # ran out two hours ago
    assert d._parallel_limit_for(ROOT) == 2
    _sped(d, runs=8, now=now)
    assert d._parallel_limit_for(ROOT) == 6    # the hard ceiling
    d.set_board_parallel_override(ROOT, 4)
    _sped(d, runs=3, now=now)
    assert d._parallel_limit_for(ROOT) == 4    # never below the project's own


def test_base_places_unchanged_by_holds(daemon):
    d, store = daemon
    _sped(d, runs=4)
    d._fleet_load_meter = SimpleNamespace(
        reading={"cpu_pct": None, "ram_pct": None, "processes": 0})
    _running(d, store, 1)
    waiting = _card(store, "waiting")
    # One running of a base two: a base place, not held by the speed-up.
    assert d._slot_refusal(store.get(waiting["id"]), store.cards()) is False


def test_extra_place_holds_on_load(daemon):
    d, store = daemon
    _sped(d, runs=4)
    _running(d, store, 2)
    waiting = _card(store, "waiting")
    card = store.get(waiting["id"])
    assert d._slot_refusal(card, store.cards()) is False
    d._fleet_load_meter = SimpleNamespace(
        reading={"cpu_pct": 80, "ram_pct": 10, "processes": 3})
    assert d._slot_refusal(card, store.cards()) is True
    assert "load limit" in d._speed_up_holds(ROOT)
    # The person's ceiling off: the speed-up's own 50 % still holds it.
    assert d.board_load_ceiling == 0
    d._fleet_load_meter = SimpleNamespace(
        reading={"cpu_pct": 49, "ram_pct": 10, "processes": 3})
    assert d._slot_refusal(card, store.cards()) is False
    # An unknown reading fails closed.
    d._fleet_load_meter = SimpleNamespace(
        reading={"cpu_pct": None, "ram_pct": None, "processes": 0})
    assert d._slot_refusal(card, store.cards()) is True


def test_extra_place_holds_on_budget(daemon):
    d, store = daemon
    _sped(d, runs=4, budget="half")
    _running(d, store, 2)
    waiting = _card(store, "waiting")
    card = store.get(waiting["id"])
    d._goal_window_reading = lambda snapshot=None, share=None: (55.0, None)
    assert d._slot_refusal(card, store.cards()) is True
    assert "five-hour" in d._speed_up_holds(ROOT)
    d._goal_window_reading = lambda snapshot=None, share=None: (None, None)
    assert d._slot_refusal(card, store.cards()) is True      # unknown holds
    d._goal_window_reading = lambda snapshot=None, share=None: (40.0, None)
    assert d._slot_refusal(card, store.cards()) is False
    # The waiting card says why, in the daemon's words.
    d._goal_window_reading = lambda snapshot=None, share=None: (55.0, None)
    _queue(store, waiting)
    drawn = d._decorate_card_for_snapshot(
        store.get(waiting["id"]), {}, running_by_project={"alpha": 2})
    assert drawn["queue_reason"].startswith("Queued — the speed-up")


def test_queue_decision_starts_up_to_lifted_limit(daemon):
    d, store = daemon
    _sped(d, runs=4)
    queued = [_card(store, f"q{i}", plan_path="") for i in range(4)]
    for i, card in enumerate(queued):
        _queue(store, card)
        time.sleep(0.002)
    started = []
    for _ in range(5):
        d._decide_queue_dispatches(store.cards())
        picks = list(d._queue_candidates)
        assert len(picks) <= 1                  # one card per project per pass
        if not picks:
            break
        started.append(picks[0])
        _run(d, store, store.get(picks[0]), f"s{len(started)}")
    assert started == [c["id"] for c in queued]   # four, in queue order
    # With the speed-up gone the same board starts only two.
    d._speed_up = {}
    for cid in started:
        store.update(cid, {"link_state": "", "session_id": "",
                           "column_name": "backlog", "queue_state": "queued",
                           "queued_at": time.time()})
    _run(d, store, store.get(started[0]), "t0")
    _run(d, store, store.get(started[1]), "t1")
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == []


@pytest.mark.asyncio
async def test_only_the_chief_may_start(daemon, monkeypatch):
    d, store = daemon
    _card(store, "one")
    monkeypatch.setattr(d, "_known_project_roots", lambda: {ROOT})
    calls = []

    async def start_project(root):
        calls.append(root)
        return True, "started"
    monkeypatch.setattr(d, "start_project", start_project)
    args = {"project": "alpha", "persons_word": WORD, "runs": 4}
    d._is_chief_session = lambda sid: sid == "bob"
    for sid in ("lead", "ordinary", ""):
        record, detail = await d.speed_up_start(sid, args)
        assert record is None and detail == CHIEF_ONLY_REFUSAL
    # An unresolvable port answers in the resolver's words.
    async def nobody(port):
        return None
    monkeypatch.setattr(d, "_board_request_session_fresh", nobody)
    reply = await d._handle_speed_up_request(
        {"port": 9, "action": "start", "args": args})
    assert reply["ok"] is False and "could not tell" in reply["detail"]
    # Kill switch: refused.
    d.board_dispatch_enabled = False
    assert (await d.speed_up_start("bob", args))[0] is None
    d.board_dispatch_enabled = True
    # Runs at or under the project's own limit: refused.
    record, detail = await d.speed_up_start("bob", dict(args, runs=2))
    assert record is None and "already runs 2" in detail
    # The persons word is required.
    assert (await d.speed_up_start("bob", {"project": "alpha"}))[0] is None
    # The first goes; a second is refused.
    record, _detail = await d.speed_up_start("bob", args)
    assert record is not None and d._parallel_limit_for(ROOT) == 4
    again, detail = await d.speed_up_start("bob", args)
    assert again is None and "already on" in detail
    assert calls == [ROOT]


@pytest.mark.asyncio
@pytest.mark.parametrize("base", [6, 8])
async def test_a_project_already_at_six_or_eight_is_refused_in_plain_words(
        daemon, monkeypatch, base):
    d, store = daemon
    _card(store, "one")
    monkeypatch.setattr(d, "_known_project_roots", lambda: {ROOT})
    d._is_chief_session = lambda sid: sid == "bob"
    d.set_board_parallel_override(ROOT, base)
    record, detail = await d.speed_up_start(
        "bob", {"project": "alpha", "persons_word": WORD, "runs": 6})
    assert record is None and not d._speed_up
    assert detail == (f"that project already runs up to {base} at once, "
                      f"and a speed-up goes no higher than 6")


@pytest.mark.asyncio
async def test_start_presses_start_project_once_and_tells_the_chief(
        daemon, monkeypatch):
    d, store = daemon
    _card(store, "one")
    monkeypatch.setattr(d, "_known_project_roots", lambda: {ROOT})
    d._is_chief_session = lambda sid: sid == "bob"
    calls = []

    async def start_project(root):
        calls.append(root)
        return True, "1 started"
    monkeypatch.setattr(d, "start_project", start_project)
    record, detail = await d.speed_up_start("bob", {
        "project": "ALPHA", "persons_word": WORD, "runs": 4,
        "minutes": 60, "budget": "light"})
    assert record is not None and detail == "1 started"
    assert calls == [ROOT]
    assert len(d.notes) == 1 and d.notes[0].startswith("⏩")
    assert chief.PERSONA not in d.notes[0] and WORD not in d.notes[0]
    started = [p for e, p in d.events if e == "speed_up_started"]
    assert started == [{"minutes": 60, "runs": 4, "base": 2,
                        "budget": "light", "queued": 0}]
    # A project with nothing to start and nothing to plan is refused.
    d._speed_up = {}
    async def nothing(root):
        return False, "nothing to start"
    monkeypatch.setattr(d, "start_project", nothing)
    for card in store.cards():
        store.delete(card["id"])
    _card(store, "done already", column_name="done")
    record, detail = await d.speed_up_start("bob", {
        "project": "alpha", "persons_word": WORD, "runs": 4})
    assert record is None and d._speed_up == {}


@pytest.mark.asyncio
async def test_plans_ahead_within_bounds(daemon, monkeypatch):
    d, store = daemon
    _sped(d, runs=6)
    prep = [_card(store, f"idea {i}", column_name="prep") for i in range(3)]
    _card(store, "scout", column_name="prep", kind="scout")
    _card(store, "child", column_name="prep", goal_id="g1")
    refined = []

    async def refine(card_id):
        refined.append(card_id)
        store.update(card_id, {"refine_session_id": f"p{len(refined)}",
                               "refine_state": "live"})
        return True, "planning"
    monkeypatch.setattr(d, "refine_card", refine)
    published = []

    async def publish():
        published.append(1)
    monkeypatch.setattr(d, "_publish_board", publish)
    for _ in range(4):
        d._decide_speed_up(store.cards())
        await d._flush_speed_up()
    # Two at once, in board order, never the scout or the goal's child.
    assert refined == [prep[0]["id"], prep[1]["id"]]
    assert d._speed_up[ROOT]["planned"] == 2
    assert len(d._speed_up[ROOT]["refining"]) == 2
    # Five running plus one planning at the ceiling of six: no further plan.
    d._speed_up = {}
    _sped(d, runs=6, refining=frozenset({prep[0]["id"]}))
    _running(d, store, 5)
    d._decide_speed_up(store.cards())
    assert d._speed_up_decision["refine"] == ""
    # And a hold (an unknown reading) plans nothing either.
    d._speed_up = {}
    for card in store.cards():
        if card["column_name"] == "in_progress":
            store.delete(card["id"])
    _sped(d, runs=6)
    d._fleet_load_meter = SimpleNamespace(
        reading={"cpu_pct": None, "ram_pct": None, "processes": 0})
    d._decide_speed_up(store.cards())
    assert d._speed_up_decision["refine"] == ""


@pytest.mark.asyncio
async def test_a_stop_during_a_planning_launch_stays_stopped(
        daemon, monkeypatch):
    d, store = daemon
    _sped(d, runs=6)
    _card(store, "idea", column_name="prep")

    async def refine(_card_id):
        await d.speed_up_stop(ROOT, by="person")
        return True, "planning"
    monkeypatch.setattr(d, "refine_card", refine)
    d._decide_speed_up(store.cards())
    assert d._speed_up_decision["refine"]
    await d._flush_speed_up()
    assert not d._speed_up


@pytest.mark.asyncio
async def test_planned_card_is_started_once(daemon, monkeypatch, tmp_path):
    d, store = daemon
    idea = _card(store, "idea", column_name="prep")
    _sped(d, runs=4, refining=frozenset({idea["id"]}),
          refine_at={idea["id"]: time.time()})
    store.update(idea["id"], {"refine_session_id": "p1", "refine_state": "live"})
    card, detail = store.attach_plan(idea["id"], _plan(tmp_path, "p"), "")
    assert card is not None, detail
    calls = []

    async def dispatch_card(card_id, *args, **kwargs):
        calls.append((card_id, args, kwargs))
        return True, "started"
    monkeypatch.setattr(d, "dispatch_card", dispatch_card)

    async def publish():
        return None
    monkeypatch.setattr(d, "_publish_board", publish)
    d._decide_speed_up(store.cards())
    assert d._speed_up_decision["start"] == [idea["id"]]
    await d._flush_speed_up()
    assert calls == [(idea["id"], (), {})]       # nothing else, no flags
    d._decide_speed_up(store.cards())
    await d._flush_speed_up()
    assert len(calls) == 1


@pytest.mark.parametrize("why", ["expired", "stopped", "empty", "budget",
                                 "switched_off"])
@pytest.mark.asyncio
async def test_ends_for_each_reason(daemon, monkeypatch, why):
    d, store = daemon
    now = time.time()
    _running(d, store, 3)
    waiting = _card(store, "waiting")
    _queue(store, waiting)
    before = _cards_before(store)
    closed = []
    for name in ("close_card", "stop_session", "unqueue_card",
                 "delete_abandoned_agent"):
        monkeypatch.setattr(d, name, lambda *a, _n=name, **k: closed.append(_n),
                            raising=False)

    async def publish():
        return None
    monkeypatch.setattr(d, "_publish_board", publish)
    if why == "expired":
        _sped(d, runs=4, now=now - 8000)
    elif why == "empty":
        # Nothing queued, nothing to plan: only after the grace period.
        store.update(waiting["id"], {"queue_state": ""})
        store.update(waiting["id"], {"column_name": "done"})
        before = _cards_before(store)
        _sped(d, runs=4)
        d._decide_speed_up(store.cards())
        await d._flush_speed_up()
        assert ROOT in d._speed_up                # not yet: grace period
        _sped(d, runs=4, empty_since=now - speed_up.EMPTY_GRACE_SECONDS - 5)
    else:
        _sped(d, runs=4)
    if why == "budget":
        d._goal_window_reading = lambda snapshot=None, share=None: (60.0, None)
    if why == "switched_off":
        d.board_dispatch_enabled = False
    if why == "stopped":
        ok, detail = await d.speed_up_stop(ROOT, by="mac")
        assert ok is True and "keeps working" in detail
        # Idempotent: a second Stop refuses in words.
        ok, detail = await d.speed_up_stop(ROOT, by="mac")
        assert ok is False and detail == speed_up.NOT_LIVE_REFUSAL
    else:
        d._decide_speed_up(store.cards())
        assert d._speed_up_decision["end"] == why
        await d._flush_speed_up()
    assert d._speed_up == {}
    assert d._parallel_limit_for(ROOT) == 2       # the project's own again
    assert closed == []
    assert _cards_before(store) == before         # nothing running stopped
    ended = [p for e, p in d.events if e == "speed_up_ended"]
    assert len(ended) == 1 and ended[0]["why"] == why
    assert any(n.startswith("⏹") for n in d.notes)


def test_wire_shape_and_privacy(daemon):
    d, store = daemon
    _sped(d, runs=4, refining=frozenset({"x"}))
    _running(d, store, 3)
    wire = d.speed_up_snapshot(store.cards())
    assert len(wire) == 1
    assert set(wire[0]) == {"project", "root", "running", "limit", "planning",
                            "ends_at", "budget", "line"}
    assert wire[0]["running"] == 3 and wire[0]["limit"] == 4
    assert wire[0]["planning"] == 1 and wire[0]["line"].endswith("planning 1")
    state = d._build_board_state_unmemoised()
    assert state["speed_up"] == wire or state["speed_up"][0]["root"] == ROOT
    assert state["speed_up_stop_writable"] is True
    assert WORD not in json.dumps(state, default=str)
    d._speed_up = {}
    assert d._build_board_state_unmemoised()["speed_up"] == []


def test_start_prompt_carries_the_line(tmp_path):
    plan = str(tmp_path / "plan.md")
    card = {"tool": "claude", "plan_path": plan, "prompt": "idea"}
    today = dispatch.start_prompt(card)
    sped = dispatch.start_prompt(dict(card, speed_up=True))
    assert sped == today + "\n\n" + dispatch.SPEED_UP_LINE
    assert sped.endswith(dispatch.SPEED_UP_LINE)
    for other in (dict(card, tool="codex"), dict(card, kind="scout"),
                  dict(card, kind="goal"), dict(card, goal_id="g"),
                  dict(card, plan_path="")):
        assert dispatch.start_prompt(dict(other, speed_up=True)) == (
            dispatch.start_prompt(other))
    assert dispatch.start_prompt(dict(card, speed_up=False)) == today
    assert dispatch.SPEED_UP_LINE.startswith("Speed-up: on.")


@pytest.mark.asyncio
async def test_a_card_started_while_sped_up_is_counted_as_an_extra_run(daemon):
    d, store = daemon
    _sped(d, runs=4)
    card = _card(store, "extra")
    d._speed_up_note_start(card, 1)                 # a base place
    assert d._speed_up[ROOT]["extra_runs"] == 0
    d._speed_up_note_start(card, 2)                 # above the project's own
    assert d._speed_up[ROOT]["extra_runs"] == 1
    assert [p for e, p in d.events if e == "speed_up_extra_run_started"] == [
        {"planned_ahead": False, "running": 2}]


def _server(daemon, token="desk"):
    srv = object.__new__(ApiServer)
    srv._daemon = daemon
    srv.token = token
    srv._host, srv._port = "127.0.0.1", 0
    return srv


def test_stop_verb_over_http(daemon):
    d, store = daemon
    verb = "board_speed_up_stop"
    srv = _server(d)
    _sped(d, runs=4)
    _running(d, store, 2)
    before = _cards_before(store)
    status, _, body = asyncio.run(srv._board_action(verb, {}))
    assert status == 400 and json.loads(body)["error"] == "no root"
    status, _, body = asyncio.run(srv._board_action(verb, {"root": ROOT}))
    got = json.loads(body)
    assert status == 200 and got["ok"] is True
    assert d._speed_up == {} and d._parallel_limit_for(ROOT) == 2
    assert _cards_before(store) == before
    status, _, body = asyncio.run(srv._board_action(verb, {"root": ROOT}))
    got = json.loads(body)
    assert status == 409 and got["detail"] == speed_up.NOT_LIVE_REFUSAL
    # Counted by the door it came through.
    asyncio.run(_restart_and_stop_from_the_phone(d, srv, verb))
    ended = [p for e, p in d.events if e == "speed_up_ended"]
    assert [p["by"] for p in ended] == ["mac", "phone"]


async def _restart_and_stop_from_the_phone(d, srv, verb):
    _sped(d, runs=4)
    status, _, _ = await srv._lan_run(verb, {"root": ROOT})
    assert status == 200


def test_the_stop_verb_sits_on_every_table_once():
    verb = "board_speed_up_stop"
    assert ApiServer.BOARD_ACTIONS.count(verb) == 1
    assert ApiServer.LAN_ACTIONS.count(verb) == 1
    assert ApiServer.REMOTE_ACTIONS.count(verb) == 1
    assert verb in ApiServer._LAN_BOARD
    assert verb in ApiServer.BOT_NEVER_ACTIONS
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


@pytest.mark.asyncio
async def test_analytics_events(daemon, monkeypatch):
    d, store = daemon
    _card(store, "one")
    monkeypatch.setattr(d, "_known_project_roots", lambda: {ROOT})
    d._is_chief_session = lambda sid: sid == "bob"

    async def start_project(root):
        return True, "ok"
    monkeypatch.setattr(d, "start_project", start_project)
    await d.speed_up_start("bob", {"project": "alpha", "persons_word": WORD})
    d._speed_up_note_start(_card(store, "extra"), 2)
    await d.speed_up_stop(ROOT, by="phone")
    names = [e for e, _p in d.events]
    assert names == ["speed_up_started", "speed_up_extra_run_started",
                     "speed_up_ended"]
    allowed = {
        "speed_up_started": {"minutes", "runs", "base", "budget", "queued"},
        "speed_up_extra_run_started": {"planned_ahead", "running"},
        "speed_up_ended": {"why", "by", "minutes_used", "extra_runs",
                           "planned", "load_holds"}}
    for event, props in d.events:
        assert set(props) == allowed[event]
        assert analytics.clean_props(props) == props   # enums and numbers only
        assert WORD not in json.dumps(props)
    assert goals.BUDGET_SHARES["half"] == speed_up.share_for(
        {"budget": "half"})


@pytest.mark.asyncio
async def test_a_planning_session_that_ended_frees_its_place(daemon, monkeypatch):
    d, store = daemon
    idea = _card(store, "idea", column_name="prep")
    store.update(idea["id"], {"refine_session_id": "p1", "refine_state": "ended"})
    now = time.time()
    _sped(d, runs=4, refining=frozenset({idea["id"]}),
          refine_at={idea["id"]: now})

    async def publish():
        return None
    monkeypatch.setattr(d, "_publish_board", publish)
    d._decide_speed_up(store.cards())
    decision = d._speed_up_decision
    assert idea["id"] not in decision["refining"]
    assert idea["id"] in decision["skipped"]
    assert decision["refine"] == ""
    await d._flush_speed_up()
    d._decide_speed_up(store.cards())
    assert d._speed_up_decision["refine"] == ""
    # Nothing left to start or plan: it can reach empty after the grace.
    _sped(d, runs=4, skipped=frozenset({idea["id"]}),
          empty_since=now - speed_up.EMPTY_GRACE_SECONDS - 5)
    d._decide_speed_up(store.cards())
    assert d._speed_up_decision["end"] == "empty"
