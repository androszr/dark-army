"""Today's spend at API prices — the dashboard's `spend` section.

`spend_today.compose` is tabled on plain rows; the daemon's memo is driven on
a bare object the way `test_machine_vitals` drives `_vitals_refresh`; the
section is pinned omittable and loopback-only, so the phone's picture and
digests never carry it.
"""

from __future__ import annotations

import datetime as dt
import inspect
import types

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import spend_today
from dark_army_daemon.api_server import ApiServer

TODAY = dt.date(2026, 12, 6)


def _row(day: str, cost: float, turns: int = 10, unpriced: int = 0) -> dict:
    return {"day": day, "cost_usd": cost, "turns": turns,
            "unpriced_turns": unpriced}


# --- compose ----------------------------------------------------------------------


def test_last_days_are_five_local_days_oldest_first():
    assert spend_today.last_days(TODAY) == [
        "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06"]


def test_last_days_cross_a_month_and_a_dst_change():
    # 29 Mar 2026 is the EU spring-forward day; date arithmetic is immune.
    assert spend_today.last_days(dt.date(2026, 3, 30), 3) == [
        "2026-03-28", "2026-03-29", "2026-03-30"]


def test_compose_orders_days_oldest_first_and_fills_gaps_with_zero():
    rows = [_row("2026-12-06", 469.234, turns=7302), _row("2026-12-01", 99.0),
            _row("2026-12-03", 34.21)]
    out = spend_today.compose(rows, TODAY)
    assert out["available"] is True
    assert out["priced"] == "api"
    assert out["today_usd"] == 469.23
    assert out["today_turns"] == 7302
    assert [d["day"] for d in out["days"]] == spend_today.last_days(TODAY)
    assert [d["cost_usd"] for d in out["days"]] == [0.0, 34.21, 0.0, 0.0, 469.23]


def test_a_quiet_today_is_zero_not_unmeasured():
    out = spend_today.compose([_row("2026-12-05", 10.0)], TODAY)
    assert out["today_usd"] == 0.0
    assert out["today_turns"] == 0


def test_a_today_that_could_not_be_priced_is_none():
    out = spend_today.compose([_row("2026-12-06", 0.0, turns=4, unpriced=4)],
                              TODAY)
    assert out["today_usd"] is None
    assert out["today_turns"] == 4


# --- the daemon's memo ------------------------------------------------------------


class _Store:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def daily_report(self, days):
        self.calls.append(days)
        return list(self.rows)


def _bare(store=None):
    obj = types.SimpleNamespace()
    if store is not None:
        obj._history = store
    obj._spend_refresh = types.MethodType(daemon_mod.BobDaemon._spend_refresh, obj)
    obj.spend_snapshot = types.MethodType(daemon_mod.BobDaemon.spend_snapshot, obj)
    return obj


def test_no_store_is_unavailable():
    d = _bare()
    assert d.spend_snapshot() == {"available": False}
    assert d._spend_refresh() == {"available": False}
    d = _bare()
    d._history = None
    d._spend_refresh()
    assert d.spend_snapshot() == {"available": False}


def test_the_report_is_memoised_for_a_minute():
    today = dt.date.today().isoformat()
    store = _Store([_row(today, 12.5, turns=40)])
    d = _bare(store)
    d._spend_refresh()
    d._spend_refresh()
    assert len(store.calls) == 1
    assert store.calls[0] > spend_today.SPEND_DAYS   # the oldest day is whole
    assert d.spend_snapshot()["today_usd"] == 12.5
    # Age the memo past the minute: the next pass asks again.
    d._spend_at -= spend_today.SPEND_MEMO_SECONDS + 1
    store.rows = [_row(today, 20.0, turns=50)]
    d._spend_refresh()
    assert len(store.calls) == 2
    assert d.spend_snapshot()["today_usd"] == 20.0


def test_a_new_local_day_does_not_wait_out_the_memo():
    store = _Store([])
    d = _bare(store)
    d._spend_refresh()
    d._spend_day = dt.date(2000, 1, 1)
    d._spend_refresh()
    assert len(store.calls) == 2


def test_a_raising_report_keeps_the_last_section():
    today = dt.date.today().isoformat()
    store = _Store([_row(today, 5.0)])
    d = _bare(store)
    d._spend_refresh()

    def boom(days):
        raise RuntimeError("locked")

    store.daily_report = boom
    d._spend_at -= spend_today.SPEND_MEMO_SECONDS + 1
    d._spend_refresh()
    assert d.spend_snapshot()["today_usd"] == 5.0


def test_the_snapshot_is_a_copy():
    d = _bare(_Store([]))
    d._spend_refresh()
    d.spend_snapshot()["available"] = "mutated"
    assert d.spend_snapshot()["available"] is True


def test_the_refresh_runs_on_the_executor_hop():
    """Beside `_vitals_refresh` in `_enrich_agent_stubs`, never on the loop."""
    src = inspect.getsource(daemon_mod.BobDaemon._enrich_agent_stubs)
    assert "self._spend_refresh()" in src
    assert src.index("self._vitals_refresh()") < src.index("self._spend_refresh()")


# --- the section ------------------------------------------------------------------


class _StubDaemon:
    _agents_poller = None

    def spend_snapshot(self):
        return {"available": True, "today_usd": 1.0, "today_turns": 2,
                "days": [], "priced": "api"}


def test_state_carries_the_section():
    assert ApiServer(_StubDaemon()).state()["spend"]["today_usd"] == 1.0


def test_an_older_daemon_publishes_an_empty_section():
    class _Old:
        _agents_poller = None

    assert ApiServer(_Old()).state()["spend"] == {}


def test_spend_is_omittable_and_loopback_only():
    assert "spend" in api_mod._OMITTABLE_SECTIONS
    assert "spend" in api_mod._LOOPBACK_ONLY_SECTIONS


def test_the_phone_picture_never_carries_spend():
    state = ApiServer(_StubDaemon()).state()
    picture = api_mod.phone_picture(state)
    assert "spend" not in picture
    assert "fleet_figures" in picture
    base = {"counts": {"a": 1}}
    assert (api_mod._state_digests(api_mod.phone_picture(
        dict(base, spend={"available": True})))
        == api_mod._state_digests(base))


def test_a_day_spent_only_on_another_account_has_a_figure(tmp_path):
    from dark_army_daemon import transcript_scan
    from dark_army_daemon.history import HistoryStore

    other = tmp_path / "other" / "projects" / "-repo"
    other.mkdir(parents=True)
    main = tmp_path / "main" / "projects"
    main.mkdir(parents=True)
    now = dt.datetime.now(dt.timezone.utc)
    (other / "s1.jsonl").write_text(
        '{"type": "assistant", "sessionId": "s1", "timestamp": "%s",'
        ' "message": {"id": "m1", "model": "claude-opus-4-8",'
        ' "usage": {"output_tokens": 100000}}}\n' % now.isoformat())
    store = HistoryStore(tmp_path / "history.db")
    store.connect()
    transcript_scan.scan(store, main, extra_dirs=[other.parent])
    out = spend_today.compose(store.daily_report(6), dt.date.today())
    assert out["today_usd"] > 0
    store.close()
