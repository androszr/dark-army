"""Where the money went: the roles, the steps and the sums.

The fixture is a real `history.db` with one reply per situation, read through
`CostsMixin` the way the daemon reads it, so the parts are checked against the
day's own total (`spend_today.compose`)."""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import time

import pytest

from dark_army_daemon import chief, cost_breakdown, enrollment, spend_today
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.daemon_costs import CostsMixin
from dark_army_daemon.history import HistoryStore

CARD = "abcdef12abcdef12abcdef12abcdef12"
MODEL = "claude-opus-4-8"


@pytest.fixture(autouse=True)
def _enrolled(enforce_enrolment, monkeypatch):
    """One enrolled project, asked through the real `root_enrolled`."""
    monkeypatch.setattr(enrollment, "enrolled_roots",
                        lambda: {enrollment.normalise("/code/app")})


@pytest.fixture
def store(tmp_path):
    s = HistoryStore(tmp_path / "history.db")
    s.connect()
    yield s
    s.close()


def _midnight() -> float:
    return dt.datetime.combine(dt.date.today(), dt.time()).timestamp()


def _turn(store, sid, offset, *, out=1000, cwd="/code/app", project="app",
          title=None, base=None, **fields):
    ts = (_midnight() if base is None else base) + offset
    fields.setdefault("model", MODEL)
    fields.setdefault("provider", "claude")
    store.add_turn(sid, ts, message_id=f"{sid}-{offset}-{fields.get('agent_id', '')}",
                   output_tokens=out, **fields)
    store.upsert_session(sid, cwd=cwd, project=project, title=title)


class _Daemon(CostsMixin):
    def __init__(self, store, board=None, fail=False):
        self._history = store
        self.board = board or {}
        self.fail = fail
        self.reads = 0

    async def _board_call(self, method, *args, **kwargs):
        assert method == "cost_run_facts"
        self.reads += 1
        if self.fail:
            raise RuntimeError("shut")
        await asyncio.sleep(0)
        return self.board


def _board(**extra):
    out = {"sessions": {
        "build": [{"card_id": CARD, "phase": "implementation", "bound_at": 1.0}],
        "plan": [{"card_id": CARD, "phase": "refinement", "bound_at": 1.0}]},
        "titles": {CARD: "Show the costs"},
        "steps": {},
        "cards_by_short": {"abcdef12": CARD}}
    out.update(extra)
    return out


def _fill(store):
    _turn(store, "build", 10, out=4000, title="Build it")
    _turn(store, "build", 11, out=700, agent_id="v1", attr_agent="bc-verifier",
          is_sidechain=True)
    _turn(store, "build", 12, out=900, agent_id="v2", attr_agent="bc-verifier",
          is_sidechain=True)
    _turn(store, "build", 13, out=333, agent_id="g1", attr_agent="general-purpose",
          is_sidechain=True)
    _turn(store, "plan", 14, out=777)
    _turn(store, "review", 15, out=1234,
          cwd="/code/app/.worktrees/card-abcdef12")
    _turn(store, "leadx", 16, out=555, title="LA Cipher: look after cards")
    _turn(store, "chiefx", 17, out=444, title="[Chief]: status")
    _turn(store, "deliv", 18, out=222, title="Delivery Agent - Ready")
    _turn(store, "term", 19, out=2000, title="Fix the sprite")
    _turn(store, "tmp", 20, out=123, project="", cwd="")
    _turn(store, "term", 21, out=100, model="llama-unknown")
    _turn(store, "codex:t", 22, out=100, model="gpt-6-sol", provider="codex")


def _cents(value):
    return int(round(value * 100))


def test_the_parts_add_up_to_the_days_total(store):
    _fill(store)
    # Enough sessions and helpers to fold both levels into `more`.
    for i in range(45):
        _turn(store, f"many{i}", 100 + i, out=17 + i, title=f"T{i}")
    for i in range(15):
        _turn(store, "term", 200 + i, out=31 + i, agent_id=f"a{i}",
              attr_agent=f"helper-{i}")
    daemon = _Daemon(store, _board())
    tree = asyncio.run(daemon.costs_report("today"))
    assert tree["available"] is True
    day = spend_today.compose(store.daily_report(6), dt.date.today())
    assert _cents(tree["total_usd"]) == _cents(day["today_usd"])
    assert sum(_cents(r["usd"]) for r in tree["roles"]) == _cents(tree["total_usd"])
    folded = 0
    for role in tree["roles"]:
        assert sum(_cents(i["usd"]) for i in role["items"]) == _cents(role["usd"])
        for item in role["items"]:
            if item["kind"] == "more":
                folded += 1
                continue
            assert sum(_cents(p["usd"]) for p in item["steps"]) == _cents(item["usd"])
            assert sum(_cents(p["usd"]) for p in item["helpers"]) == _cents(item["usd"])
            folded += sum(1 for h in item["helpers"] if h["name"].endswith("more"))
    assert folded == 2
    # Counted before the fold, so "N more" never shortens a role's words.
    no_card = next(r for r in tree["roles"] if r["key"] == "no_card")
    assert (no_card["count"], no_card["cards_only"]) == (46, False)
    assert no_card["helpers"] == 15
    assert len(no_card["items"]) == cost_breakdown.MAX_ITEMS + 1


def test_each_session_lands_in_its_role(store, tmp_path):
    _fill(store)
    daemon = _Daemon(store, _board())
    tree = asyncio.run(daemon.costs_report("today"))
    by = {r["key"]: r for r in tree["roles"]}
    assert [r["key"] for r in tree["roles"]] == [
        "build", "checks", "merge_review", "lead", "chief", "delivery",
        "no_card", "rest"]
    assert [i["title"] for i in by["build"]["items"]] == ["Show the costs"]
    assert by["build"]["items"][0]["card_id"] == CARD
    assert by["checks"]["items"][0]["helpers"][0]["name"] == "bc-verifier"
    assert by["checks"]["items"][0]["helpers"][0]["count"] == 2
    assert by["merge_review"]["items"][0]["title"] == "Show the costs"
    assert [i["title"] for i in by["no_card"]["items"]] == ["Fix the sprite"]
    assert by["lead"]["items"][0]["kind"] == "session"
    # A noted role wins over every title and run.
    store.note_session_roles({"build": "lead", "term": "scout"}, now=time.time())
    noted = asyncio.run(_Daemon(store, _board()).costs_report("today"))
    keys = {r["key"]: [i["title"] for i in r["items"]] for r in noted["roles"]}
    assert "Build it" in keys["lead"]
    assert "Fix the sprite" in keys["rest"]
    # A standing role outlives its tab and a reopen; a weaker note never
    # overwrites a stronger one.
    path = tmp_path / "standing.db"
    first = HistoryStore(path)
    first.connect()
    now = time.time()
    first.note_session_roles({"s1": "chief", "s2": "lead"}, now=now)
    first.note_session_roles({"s1": "lead", "s2": "delivery"}, now=now)
    first.close()
    second = HistoryStore(path)
    second.connect()
    assert second.session_roles() == {"s1": "chief", "s2": "delivery"}
    second.note_session_roles({"old": "lead"}, now=now - 400 * 86400)
    second.prune(90)
    assert set(second.session_roles()) == {"s1", "s2"}
    second.close()

    # A chat older than the role note is found by the names it wore.
    _turn(store, "old-chief", 30, title=chief.DISPLAY_NAME)
    _turn(store, "old-tab", 31, title=chief.TAB_NAME)
    _turn(store, "old-lead", 32, title="Mission Control")
    # A title leaves only from an enrolled project, card folders included.
    planted = "PLANTED prompt " * 200
    _turn(store, "away", 33, cwd="/elsewhere/secret", project="secret",
          title=planted)
    _turn(store, "kept", 34, title="Long words " * 40,
          cwd="/code/app/.worktrees/card-ffffffff")
    _turn(store, "twin-a", 35, out=60, title="Same name")
    _turn(store, "twin-b", 36, out=50, title="Same name")
    daemon = _Daemon(store, _board())
    daemon._costs_live_titles = lambda: {"away": "PLANTED live name"}
    tree = asyncio.run(daemon.costs_report("today"))
    by = {r["key"]: r["items"] for r in tree["roles"]}
    titles = [i["title"] for items in by.values() for i in items]
    assert "PLANTED" not in str(tree) and cost_breakdown.OUTSIDE in titles
    assert max(map(len, titles)) == cost_breakdown.TITLE_MAX
    assert any(t.startswith("Long words") for t in titles)
    assert chief.DISPLAY_NAME not in [i["title"] for i in by["no_card"]]
    assert {chief.DISPLAY_NAME, chief.TAB_NAME} <= {i["title"] for i in by["chief"]}
    assert "Mission Control" in [i["title"] for i in by["lead"]]
    # Same-titled terminals keep their own key, the same on the next read,
    # and it names no session.
    twins = [i["key"] for i in by["no_card"] if i["title"] == "Same name"]
    assert len(set(twins)) == 2 and not any("twin" in k for k in twins)
    daemon.__dict__.pop("_costs_cache")
    again = asyncio.run(daemon.costs_report("today"))
    assert [i["key"] for r in again["roles"] for i in r["items"]] == \
        [i["key"] for items in by.values() for i in items]

    # Noting the standing roles leaves the rebuild's clock a method, and
    # builds no `mission` snapshot, which unbinds and saves.
    real = BobDaemon()
    real.mission_snapshot = None
    real._collect_agent_stubs()
    assert isinstance(real._standing_now(), float)
    assert real._standing_role_ids == {}



def test_steps_and_repairs(store):
    base = _midnight()
    _turn(store, "build", 100, out=1000)
    _turn(store, "build", 1900, out=3000)
    _turn(store, "build", 1901, out=500, agent_id="i", attr_agent="bc-implementer")
    _turn(store, "build", 1902, out=200, agent_id="s", attr_agent="bc-security-reviewer")
    _turn(store, "plan", 110, out=900)
    steps = {CARD: [{"session_id": "build", "ts": base + 1250, "step": "verify",
                     "verdict": "block"}]}
    tree = asyncio.run(_Daemon(store, _board(steps=steps)).costs_report("today"))
    by = {r["key"]: r for r in tree["roles"]}
    build = by["build"]["items"][0]
    names = {s["key"]: s["usd"] for s in build["steps"]}
    assert set(names) == {"planning", "building", "repairs"}
    assert names["repairs"] > names["building"] > 0
    assert [s["key"] for s in by["checks"]["items"][0]["steps"]] == ["security"]


def test_the_three_ranges_and_what_is_not_counted(store, monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Warsaw")
    time.tzset()
    try:
        # 25 Oct 2026: the clocks went back, so the day is 25 hours long.
        now = dt.datetime(2026, 10, 25, 23, 30).timestamp()
        midnight = dt.datetime(2026, 10, 25).timestamp()
        assert now - midnight > 23.6 * 3600
        since = {k: cost_breakdown.range_start(k, now)
                 for k in ("today", "24h", "7d")}
        assert since["today"] == midnight
        assert since["24h"] == now - 86400
        assert since["7d"] == dt.datetime(2026, 10, 19).timestamp()
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
    _turn(store, "term", 30, out=100)
    _turn(store, "term", -30, out=100)          # yesterday, inside 24 hours
    _turn(store, "term", -3 * 86400, out=100)   # in 7 days only
    _turn(store, "term", 31, model="llama-unknown")
    _turn(store, "codex:t", 32, model="gpt-6-sol", provider="codex")
    daemon = _Daemon(store, _board())
    today = asyncio.run(daemon.costs_report("today"))
    week = asyncio.run(daemon.costs_report("7d"))
    assert (today["turns"], week["turns"]) == (2, 4)
    assert today["unpriced_turns"] == 1
    assert today["codex_turns"] == 1
    assert asyncio.run(daemon.costs_report("year")) == {
        "available": False, "reason": "unknown range", "range": "year"}


def test_a_cards_cost_by_hour_and_step(store):
    _fill(store)
    daemon = _Daemon(store, _board())
    now = time.time()
    out = asyncio.run(daemon.cost_facts(_midnight(), _midnight() + 3600))
    rows = [r for r in out["rows"] if r["card_id"] == CARD]
    assert out["as_of"] >= now and out["counting"] is False
    assert {r["role"] for r in rows} == {"build", "checks", "merge_review"}
    assert {r["step"] for r in rows} == {
        "building", "verify", "planning", "review", "other"}
    assert all(set(r) == {"slot", "session_id", "role", "card_id", "step",
                          "helper", "helper_id", "usd", "turns"}
               for r in out["rows"])
    hours = {}
    for row in rows:
        hours[row["slot"] // 3600] = hours.get(row["slot"] // 3600, 0) + row["usd"]
    assert hours and all(v > 0 for v in hours.values())
    assert [r["usd"] for r in out["rows"] if r["session_id"] == "term"
            and r["usd"] is None] == [None]
    over = asyncio.run(daemon.cost_facts(0, 8 * 86400))
    assert over["rows"] == []


def test_one_answer_is_shared_and_a_failure_is_not_held(store):
    _fill(store)

    async def run():
        daemon = _Daemon(store, _board())
        first, second = await asyncio.gather(
            daemon.costs_report("today"), daemon.costs_report("today"))
        third = await daemon.costs_report("today")
        assert first == second == third and daemon.reads == 1
        bad = _Daemon(store, _board(), fail=True)
        assert (await bad.costs_report("today"))["available"] is False
        bad.fail = False
        assert (await bad.costs_report("today"))["available"] is True
        assert bad.reads == 2

    asyncio.run(run())
