"""A Lead Agents tab that sits idle while Prep ideas wait unplanned reaches
the Chief Agent's briefing once per idle stretch, and Dark Army types, starts,
moves and closes nothing because of it (`docs/chief-agent.md`, *Idle Leads*;
21 Dec 2026)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from dark_army_daemon import board, chief
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

CHARLIE = {"tab": "main", "session_id": "lead-c", "label": "Charlie"}
DELTA = {"tab": "t2", "session_id": "lead-d", "label": "Delta"}
OPEN = {"name": "dark-army", "root": "/p/dark-army"}
P = {"name": "p", "root": "/p/p"}
CLOSED = {"name": "shut", "root": "/p/shut"}


# --- pure policy -------------------------------------------------------------


def test_due_spells_waits_for_the_threshold_then_fires_once():
    spells, due = chief.due_spells({}, {"a": ("A", 0)}, 100.0, 600)
    assert due == []
    spells, due = chief.due_spells(spells, {"a": ("A", 0)}, 699.0, 600)
    assert due == []
    spells, due = chief.due_spells(spells, {"a": ("A", 0)}, 700.0, 600)
    assert [(k, label) for k, label, _ in due] == [("a", "A")]
    assert due[0][2] == pytest.approx(10.0)
    spells["a"]["told"] = True
    _, due = chief.due_spells(spells, {"a": ("A", 0)}, 9000.0, 600)
    assert due == []


def test_due_spells_drops_an_absent_key_and_rearms_after_a_full_threshold():
    spells, _ = chief.due_spells({}, {"a": ("A", 0)}, 100.0, 600)
    spells["a"]["told"] = True
    spells, _ = chief.due_spells(spells, {}, 200.0, 600)
    assert spells == {}
    spells, due = chief.due_spells(spells, {"a": ("A", 0)}, 300.0, 600)
    assert due == []
    _, due = chief.due_spells(spells, {"a": ("A", 0)}, 900.0, 600)
    assert len(due) == 1


def test_due_spells_backdates_with_a_positive_hint_and_never_mutates():
    before = {"a": {"since": 50.0, "told": False, "label": "A"}}
    snapshot = {k: dict(v) for k, v in before.items()}
    chief.due_spells(before, {"a": ("A2", 0), "b": ("B", 0)}, 100.0, 600)
    assert before == snapshot
    _, due = chief.due_spells({}, {"b": ("B", 10.0)}, 700.0, 600)
    assert [k for k, _, _ in due] == ["b"]
    _, due = chief.due_spells({}, {"b": ("B", 0)}, 700.0, 600)
    assert due == []
    _, due = chief.due_spells({}, {"b": ("B", 5000.0)}, 700.0, 600)
    assert due == []


def _prep(cid, priority=0, **kw):
    return {"id": cid, "title": f"Idea {cid}", "column_name": "prep",
            "project": "dark-army", "root": OPEN["root"],
            "plan_path": "", "kind": "",
            "link_state": "", "priority": priority, **kw}


def test_unplanned_prep_skips_what_cannot_be_planned():
    cards = [_prep("a", plan_path="plans/x.md"),
             _prep("b", column_name="backlog"),
             _prep("c", kind="scout"),
             _prep("d", link_state="live"),
             _prep("e", link_state="dispatching"),
             _prep("f"), _prep("g")]
    assert [c[0] for c in chief.unplanned_prep(cards, skip_ids={"g"})] == ["f"]


def test_unplanned_prep_orders_by_priority_and_caps_at_three():
    cards = [_prep("a", 1), _prep("b", "9"), _prep("c", "junk"),
             _prep("d", 5), _prep("e", 5)]
    got = chief.unplanned_prep(cards)
    assert [c[0] for c in got] == ["b", "d", "e"]
    assert got[0] == ("b", "Idea b", "dark-army")


def test_queued_count_counts_queued_cards_in_the_named_project():
    cards = [{"queue_state": "queued", "project": "p"},
             {"queue_state": "queued", "project": "q"},
             {"queue_state": "", "project": "p"}]
    assert chief.queued_count(cards) == 2
    assert chief.queued_count(cards, "p") == 1


def test_idle_lead_line_is_empty_without_leads_or_ideas():
    prep = [("a", "Idea", "p")]
    assert chief.idle_lead_line([], prep, 0) == ""
    assert chief.idle_lead_line([("k", "Charlie", 14.0)], [], 3) == ""


def test_idle_lead_line_names_everything_and_types_nothing_itself():
    line = chief.idle_lead_line(
        [("main", "Charlie", 14.2), ("t2", "Delta", 22.0)],
        [("id1", "Idea one", "dark-army"), ("id2", "Idea two", "p")], 8)
    assert line.startswith("\u23f8 Idle Leads: Charlie 14 min, Delta 22 min")
    for word in ("Idea one", "dark-army", "[id1]", "Idea two", "8 cards wait",
                 "planning only", "never a Start"):
        assert word in line
    assert "8 cards wait" not in chief.idle_lead_line(
        [("main", "Charlie", 14.2)], [("id1", "T", "p")], 0)
    assert "wait in the run queue" not in chief.idle_lead_line(
        [("main", "Charlie", 14.2)], [("id1", "T", "p")], 0)


def test_idle_lead_line_stays_within_its_length():
    big = "x" * 200
    line = chief.idle_lead_line(
        [("a", "Charlie", 14.0), ("b", "Delta", 15.0)],
        [(f"{'i' * 32}", big, "dark-army")] * 3, 12)
    assert len(line) <= 600


def test_the_marks_rank_last_and_survive_a_crowded_briefing():
    assert chief._RANK_MARKS[-2:] == (chief.HELD_SLOT_MARK, chief.IDLE_LEAD_MARK)
    lines = [f"\u2212 Card {i} removed" for i in range(150)]
    lines += ["\u23f8 Idle Leads: Charlie 14 min.", "\u23cf Held run places: x"]
    out = chief.render(lines)
    assert "\u23f8 Idle Leads" in out and "\u23cf Held run places" in out


# --- through the Chief Agent's pass --------------------------------------------


def _queued(cid, project=OPEN):
    return {"id": cid, "title": f"Waits {cid}", "column_name": "backlog",
            "project": project["name"], "root": project["root"],
            "session_id": "", "queue_state": "queued"}


def _full(project=OPEN, short=0):
    return [_queued(f"q-{project['name']}-{i}", project)
            for i in range(board.MAX_QUEUED_PER_PROJECT - short)]


def _board(cards, projects=(OPEN, P)):
    return {"cards": cards, "projects": [dict(p) for p in projects]}


def _idle_lines(pushed):
    return [ln for t in pushed for ln in t.splitlines()
            if ln.startswith(chief.IDLE_LEAD_MARK)]


def _wire(d, monkeypatch, cards, ready=("lead-c", "lead-d"),
          projects=(OPEN, P)):
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob")
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "_mission_session_ids",
                        lambda: {"lead-c", "lead-d"})
    pools: list = []

    def pool(target):
        pools.append(target)
        return [dict(CHARLIE), dict(DELTA)] if target == "mission" else []

    monkeypatch.setattr(d, "_delegate_pool", pool)
    ready_set = set(ready)
    monkeypatch.setattr(d, "_delegate_ready",
                        lambda sid, addressed=False: sid in ready_set)
    monkeypatch.setattr(d, "_log_event", lambda kind, **kw: None)
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    pushed: list = []

    async def push(sid, text, meta=None):
        pushed.append(text)
        return True

    monkeypatch.setattr(d, "push_channel_event", push)
    forbidden = {}
    for name in ("reply_to_session", "_delegate_queue", "dispatch_card",
                 "update_card", "reset_card", "close_session_terminal",
                 "_forget_session"):
        forbidden[name] = MagicMock()
        monkeypatch.setattr(d, name, forbidden[name], raising=False)
    d._board_state = _board(cards, projects)
    d._agents_snapshot_cache = {"waiting": []}
    return ready_set, pools, events, pushed, forbidden


async def _run(d, *times):
    for t in times:
        await d._chief_pass(t)


@pytest.mark.asyncio
async def test_names_lead_and_cards_after_ten_idle_minutes(daemon, monkeypatch):
    d, _ = daemon
    _, pools, events, pushed, _ = _wire(
        d, monkeypatch, [_prep("p1", 3), _prep("p2", 1)])
    await _run(d, 1000.0, 1030.0, 1330.0)
    assert pushed == []
    await _run(d, 1700.0)
    assert pushed == []                 # an offer rides along
    await _run(d, 1700.0 + chief.RIDE_SECONDS)
    assert len(pushed) == 1
    assert "\u23f8 Idle Leads: Charlie" in pushed[0]
    assert "Delta" in pushed[0] and "Idea p1" in pushed[0]
    assert "mission" in pools and "main tab" not in pools
    assert events == [("lead_idle_noted",
                       {"leads": 2, "cards": 2, "queue_full": False})]


@pytest.mark.asyncio
async def test_once_per_spell_and_again_after_working(daemon, monkeypatch):
    d, _ = daemon
    ready, _, events, pushed, _ = _wire(d, monkeypatch, [_prep("p1")])
    await _run(d, 1000.0, 1030.0, 1700.0, 2400.0, 3100.0, 5300.0)
    assert sum("Idle Leads" in t for t in pushed) == 1
    ready.clear()                       # both work for a pass
    await _run(d, 5430.0)
    ready.update({"lead-c", "lead-d"})
    await _run(d, 5460.0, 5800.0)
    assert sum("Idle Leads" in t for t in pushed) == 1
    await _run(d, 6100.0, 6100.0 + chief.RIDE_SECONDS)
    assert sum("Idle Leads" in t for t in pushed) == 2
    assert [e for e, _ in events] == ["lead_idle_noted"] * 2


@pytest.mark.asyncio
async def test_no_line_without_unplanned_prep_and_one_when_it_appears(
        daemon, monkeypatch):
    d, _ = daemon
    _, _, events, pushed, _ = _wire(
        d, monkeypatch, [_prep("p1", plan_path="plans/x.md")])
    await _run(d, 1000.0, 1030.0, 1700.0, 2400.0)
    assert pushed == [] and events == []
    d._board_state = _board([_prep("p1", plan_path="plans/x.md"),
                             _prep("p9", title="Fresh idea")])
    await _run(d, 2430.0, 3100.0, 2430.0 + chief.RIDE_SECONDS)
    assert sum("Idle Leads" in t for t in pushed) == 1
    await _run(d, 6700.0)
    assert sum("Idle Leads" in t for t in pushed) == 1


@pytest.mark.asyncio
async def test_a_lead_looking_after_a_stuck_card_is_not_named_but_a_queued_one_is(
        daemon, monkeypatch):
    d, _ = daemon
    queued_card = {"id": "k1", "title": "Waits", "column_name": "backlog",
                   "project": "p", "root": P["root"], "session_id": "",
                   "queue_state": "queued"}
    stuck = {"id": "k2", "title": "Stuck", "column_name": "in_progress",
             "project": "p", "session_id": "card-s"}
    _, _, _, pushed, _ = _wire(d, monkeypatch, [_prep("p1"), queued_card, stuck])
    # The stuck card's question is handed to its Lead by the coordination pass.
    monkeypatch.setattr(d, "_delegate_queue", lambda *a, **k: (True, "queued"))
    d._chief_state()["coordinating"] = {
        "k1": {"tab": "t2", "label": "Delta", "at": 1.0},
        "k2": {"tab": "main", "label": "Charlie", "at": 1.0}}
    d._agents_snapshot_cache = {"waiting": [{
        "session_id": "card-s", "name": "card agent", "project": "p",
        "question": {"text": "Which colour?"}}]}
    await _run(d, 1000.0, 1030.0, 1700.0, 1700.0 + chief.RIDE_SECONDS)
    text = "\n".join(pushed)
    idle = [ln for ln in text.splitlines() if ln.startswith("\u23f8")]
    assert idle and "Delta" in idle[0] and "Charlie" not in idle[0]


@pytest.mark.asyncio
async def test_a_pending_clear_a_queued_line_or_a_delegation_keeps_a_tab_out(
        daemon, monkeypatch):
    d, _ = daemon
    _, _, _, pushed, _ = _wire(d, monkeypatch, [_prep("p1")])
    state = d._chief_state()
    state["pending"]["main"] = {"text": "x"}
    state.setdefault("queued", {})["t2"] = [{"text": "y"}]
    await _run(d, 1000.0, 1030.0, 1700.0)
    assert not any("Idle Leads" in t for t in pushed)
    state["pending"].clear()
    state["queued"].clear()
    state["delegations"]["lead-c"] = {"target": "mission", "text": "z"}
    await _run(d, 1730.0, 2400.0, 2400.0 + chief.RIDE_SECONDS)
    idle = [ln for t in pushed for ln in t.splitlines()
            if ln.startswith("\u23f8")]
    assert idle and "Delta" in idle[0] and "Charlie" not in idle[0]


@pytest.mark.asyncio
async def test_a_queue_shows_in_the_line_and_the_event(daemon, monkeypatch):
    d, _ = daemon
    queued = {"id": "k1", "title": "Waits", "column_name": "backlog",
              "project": "p", "root": P["root"], "queue_state": "queued"}
    _, _, events, pushed, _ = _wire(d, monkeypatch, [_prep("p1"), queued])
    await _run(d, 1000.0, 1030.0, 1700.0, 1700.0 + chief.RIDE_SECONDS)
    assert "1 cards wait in the run queue" in "\n".join(pushed) or \
        "1 card waits in the run queue" in "\n".join(pushed)
    assert events[0][1]["queue_full"] is True


@pytest.mark.asyncio
async def test_no_chief_gathers_nothing(daemon, monkeypatch):
    d, _ = daemon
    _, _, events, pushed, _ = _wire(d, monkeypatch, [_prep("p1")])
    monkeypatch.setattr(d, "_chief_session_id", lambda: "")
    await _run(d, 1000.0, 1030.0, 1700.0)
    assert pushed == [] and events == []
    assert d._chief_state()["idle_leads"] == {}
    assert d._chief_state()["held_slots"] == {}


@pytest.mark.asyncio
async def test_idle_types_nothing(daemon, monkeypatch):
    d, _ = daemon
    queued = {"id": "k1", "title": "Waits", "column_name": "backlog",
              "project": "p", "root": P["root"], "queue_state": "queued"}
    cards = [_prep("p1"), queued]
    _, _, _, pushed, forbidden = _wire(d, monkeypatch, cards)
    before = [dict(c) for c in cards]
    await _run(d, 1000.0, 1030.0, 1700.0, 2400.0,
               1700.0 + chief.RIDE_SECONDS)
    assert pushed
    for name, mock in forbidden.items():
        assert not mock.called, name
    assert d._board_state["cards"] == before


# --- only open projects, never while a queue is full (22 Dec 2026) -----------


def test_in_open_projects_keeps_only_cards_of_the_listed_roots():
    cards = [_prep("a"), _prep("b", root=CLOSED["root"]), _prep("c", root="")]
    assert chief.in_open_projects(cards, [OPEN, {"name": "x", "root": ""}]) \
        == [cards[0]]
    assert chief.in_open_projects(cards, []) == []
    assert chief.in_open_projects(cards, None) == []
    assert chief.in_open_projects([], [OPEN]) == []
    assert chief.in_open_projects(None, [OPEN]) == []


def test_queue_full_counts_by_name_for_listed_projects_only():
    limit = board.MAX_QUEUED_PER_PROJECT
    assert chief.queue_full(_full(), [P, OPEN], limit)
    assert not chief.queue_full(_full(short=1), [OPEN], limit)
    assert not chief.queue_full(_full(CLOSED), [OPEN], limit)
    assert not chief.queue_full(_full(), [], limit)
    assert not chief.queue_full([], None, limit)
    held = _full()
    held[0] = dict(held[0], dependencies=[{"met": False}])
    assert not chief.queue_full(held, [OPEN], limit)


FIRST = (1000.0, 1030.0, 1700.0, 1700.0 + chief.RIDE_SECONDS)


@pytest.mark.asyncio
async def test_a_closed_projects_higher_idea_is_never_named(
        daemon, monkeypatch):
    d, _ = daemon
    cards = [_prep("shut1", 90, project="shut", root=CLOSED["root"]),
             _prep("open1", 1)]
    before = [dict(c) for c in cards]
    _, _, events, pushed, _ = _wire(d, monkeypatch, cards)
    await _run(d, *FIRST)
    [line] = _idle_lines(pushed)
    assert "Idea open1" in line and "shut1" not in line
    assert events[0][1]["cards"] == 1
    assert d._board_state["cards"] == before


@pytest.mark.asyncio
async def test_only_closed_ideas_say_nothing_until_the_project_opens(
        daemon, monkeypatch):
    d, _ = daemon
    cards = [_prep("shut1", project="shut", root=CLOSED["root"])]
    _, _, events, pushed, _ = _wire(d, monkeypatch, cards)
    await _run(d, *FIRST)
    assert _idle_lines(pushed) == [] and events == []
    d._board_state = _board(cards, (OPEN, CLOSED))
    await _run(d, 6000.0, 6000.0 + chief.RIDE_SECONDS)
    assert "Idea shut1" in _idle_lines(pushed)[0]
    assert [e for e, _ in events] == ["lead_idle_noted"]


@pytest.mark.asyncio
async def test_a_closed_projects_queued_cards_are_not_counted(
        daemon, monkeypatch):
    d, _ = daemon
    cards = [_prep("p1"), _queued("k1", CLOSED), _queued("k2", CLOSED)]
    _, _, events, pushed, _ = _wire(d, monkeypatch, cards)
    await _run(d, *FIRST)
    [line] = _idle_lines(pushed)
    assert "Idea p1" in line and "run queue" not in line
    assert events[0][1]["queue_full"] is False


@pytest.mark.asyncio
async def test_a_full_queue_silences_every_project_and_uses_up_nothing(
        daemon, monkeypatch):
    d, _ = daemon
    cards = [_prep("p1", project="p", root=P["root"])] + _full()
    _, _, events, pushed, _ = _wire(d, monkeypatch, cards)
    await _run(d, *FIRST)
    assert _idle_lines(pushed) == [] and events == []
    spells = d._chief_state()["idle_leads"]
    assert spells and not any(s["told"] for s in spells.values())
    # A place opens with the Leads still idle: one line, once.
    d._board_state = _board(cards[:-1])
    await _run(d, 6000.0, 6000.0 + chief.RIDE_SECONDS, 20000.0, 30000.0)
    [line] = _idle_lines(pushed)
    assert "Idea p1" in line
    assert [e for e, _ in events] == ["lead_idle_noted"]


@pytest.mark.asyncio
async def test_one_under_the_limit_and_a_closed_full_queue_do_not_silence(
        daemon, monkeypatch):
    d, _ = daemon
    cards = [_prep("p1")] + _full(short=1) + _full(CLOSED)
    _, _, events, pushed, _ = _wire(d, monkeypatch, cards)
    await _run(d, *FIRST)
    assert "Idea p1" in _idle_lines(pushed)[0]
    assert len(events) == 1


@pytest.mark.asyncio
async def test_an_undelivered_line_is_taken_back_when_the_queue_fills(
        daemon, monkeypatch):
    d, _ = daemon
    cards = [_prep("p1")]
    _, _, events, pushed, _ = _wire(d, monkeypatch, cards)
    await _run(d, 1000.0, 1030.0, 1700.0)
    state = d._chief_state()
    assert any(ln.startswith(chief.IDLE_LEAD_MARK) for ln in state["lines"])
    other = "\uff0b Another line that stays"
    d._chief_gather(state, [other], 1700.0)
    d._board_state = _board(cards + _full())
    await _run(d, 1730.0)
    assert other in state["lines"] or any(other in t for t in pushed)
    await _run(d, 1700.0 + 2 * chief.RIDE_SECONDS)
    assert _idle_lines(pushed) == []
    assert any(other in t for t in pushed)
    d._board_state = _board(cards)
    await _run(d, 20000.0, 20000.0 + chief.RIDE_SECONDS, 40000.0)
    assert len(_idle_lines(pushed)) == 1


@pytest.mark.asyncio
async def test_a_line_naming_a_card_of_a_project_since_closed_is_taken_back(
        daemon, monkeypatch):
    d, _ = daemon
    cards = [_prep("gone", 9),
             _prep("kept", 1, project="p", root=P["root"])]
    _, _, _, pushed, _ = _wire(d, monkeypatch, cards)
    await _run(d, 1000.0, 1030.0, 1700.0)
    assert pushed == []
    d._board_state = _board(cards, (P,))
    await _run(d, 1730.0, 1700.0 + 2 * chief.RIDE_SECONDS, 20000.0)
    assert not any("Idea gone" in t for t in pushed)
    [line] = _idle_lines(pushed)
    assert "Idea kept" in line


@pytest.mark.asyncio
async def test_no_published_projects_means_no_line(daemon, monkeypatch):
    d, _ = daemon
    _, _, events, pushed, _ = _wire(d, monkeypatch, [_prep("p1")])
    d._board_state = {"cards": [_prep("p1")]}
    await _run(d, *FIRST)
    assert _idle_lines(pushed) == [] and events == []
    assert d._chief_state()["idle_leads"]
    d._board_state = _board([_prep("p1")])
    await _run(d, 6000.0, 6000.0 + chief.RIDE_SECONDS)
    assert len(_idle_lines(pushed)) == 1
