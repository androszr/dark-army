# host/tests/test_phone_board_delta.py
"""The phone's sealed `state` read sends a per-card delta for the board.

A phone that opts in with `cards: "delta"` and quotes a board digest the Mac
still remembers gets only the cards that moved, `card_order` and the marker
`cards_delta: true`; everyone else gets the whole board. The ring of
remembered board versions is Mac-wide, memory only and keyed on the digest
the phone already quotes (`docs/transport-contract.md`, *The board rides as a
per-card delta*).
"""

from __future__ import annotations

import copy
import json

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import phone_board

from .test_lan_access import (  # noqa: F401  (fixtures are used by name)
    _no_fleet_snapshot,
    fetch,
    ledger,
    machine,
    ports,
    server,
    token_path,
)


def _card(i: int, health: int = 0) -> dict:
    return {
        "id": f"card-{i:03d}", "title": f"card {i}", "column_name": "backlog",
        "prompt": "p" * 1200, "manual_steps": "m" * 800, "close_note": "c" * 600,
        "run_health": {"state": "ok", "beat": health},
    }


def _state(cards: list, **extra) -> dict:
    board = {"available": True, "cards": cards, "counts": {"backlog": len(cards)}}
    board.update(extra)
    return {"generated_at": 1.0, "board": board, "agents": {"running": []}}


def _ask(srv, state: dict, payload: dict) -> dict:
    srv.state = lambda **_kw: state
    status, _ctype, raw = srv._state_answer(payload)
    assert status == 200
    return json.loads(raw)


def _first(srv, state):
    first = _ask(srv, state, {"done": "review"})
    return first, {"done": "review", "digest": first["state_digest"],
                   "sections": first["section_digests"], "cards": "delta"}


def test_one_card_change_is_a_tenth_of_the_board(server):
    """The success criterion: a sixty-card board, one card's run health
    moves, and the answer carries that one card in under a tenth of the
    bytes the whole board costs."""
    srv, _daemon, _ports = server
    cards = [_card(i) for i in range(60)]
    first, quote = _first(srv, _state(cards))
    moved = [dict(c) for c in cards]
    moved[17] = _card(17, health=1)
    state = _state(moved)

    whole = _ask(srv, state, {k: v for k, v in quote.items() if k != "cards"})
    delta = _ask(srv, state, quote)

    assert "cards_delta" not in whole["board"]
    assert len(whole["board"]["cards"]) == 60
    board = delta["board"]
    assert board["cards_delta"] is True
    assert [c["id"] for c in board["cards"]] == ["card-017"]
    assert board["card_order"] == [c["id"] for c in moved]
    assert len(json.dumps(delta)) < len(json.dumps(whole)) / 10
    # The other board keys ride whole, and the digests are unchanged in kind.
    assert board["counts"] == whole["board"]["counts"]
    assert len(delta["state_digest"]) == 64
    assert delta["section_digests"] == whole["section_digests"]


def test_no_cards_key_means_the_whole_board(server):
    """An older phone quotes `sections` too (since 23 Sep 2026) and cannot
    merge a partial board: only the explicit opt-in earns a delta."""
    srv, _daemon, _ports = server
    cards = [_card(i) for i in range(10)]
    _first_answer, quote = _first(srv, _state(cards))
    moved = cards[:3] + [_card(3, health=5)] + cards[4:]
    quote.pop("cards")
    out = _ask(srv, _state(moved), quote)
    assert "cards_delta" not in out["board"] and "card_order" not in out["board"]
    assert len(out["board"]["cards"]) == 10


def test_an_unknown_quoted_board_digest_gets_the_whole_board(server):
    srv, _daemon, _ports = server
    cards = [_card(i) for i in range(10)]
    _first_answer, quote = _first(srv, _state(cards))
    quote["sections"] = dict(quote["sections"], board="f" * 64)
    out = _ask(srv, _state(cards[:4] + [_card(4, health=2)] + cards[5:]), quote)
    assert "cards_delta" not in out["board"]
    assert len(out["board"]["cards"]) == 10


def test_a_board_that_did_not_move_is_left_out_as_before(server):
    srv, _daemon, _ports = server
    cards = [_card(i) for i in range(5)]
    state = _state(cards)
    first, quote = _first(srv, state)
    state2 = dict(state, agents={"running": [{"session_id": "s1", "title": "one"}]})
    out = _ask(srv, state2, quote)
    assert "board" not in out and "board" in out["sections_unchanged"]


def test_the_ring_is_bounded_and_fed_by_every_full_board(server):
    srv, _daemon, _ports = server
    digests = []
    for n in range(api_mod.PHONE_BOARD_VERSIONS + 4):
        out = _ask(srv, _state([_card(0, health=n), _card(1)]), {})
        digests.append(out["section_digests"]["board"])
    assert len(srv._phone_boards) == api_mod.PHONE_BOARD_VERSIONS
    assert list(srv._phone_boards) == digests[-api_mod.PHONE_BOARD_VERSIONS:]


def test_the_prebuilt_path_feeds_the_ring(server):
    """The relay socket push is always whole but still remembered, so a
    phone that got its board by push can quote it on the next check-in."""
    srv, _daemon, _ports = server
    srv.state = lambda **_kw: _state([_card(0), _card(1)])
    built = srv.phone_state(done_review=False)
    whole, sections = built.digest, built.section_digests
    status, _ctype, raw = srv._state_answer({}, prebuilt=built)
    assert status == 200
    assert sections["board"] in srv._phone_boards
    moved = api_mod.phone_picture(_state([_card(0, health=3), _card(1)]))
    srv.state = lambda **_kw: _state([_card(0, health=3), _card(1)])
    out = json.loads(srv._state_answer(
        {"digest": whole, "sections": sections, "cards": "delta"})[2])
    assert out["board"]["cards_delta"] is True
    assert [c["id"] for c in out["board"]["cards"]] == ["card-000"]
    assert moved["board"]["cards"][0]["id"] == "card-000"


def test_an_unkeyable_board_is_never_a_delta(server):
    srv, _daemon, _ports = server
    first, quote = _first(srv, _state([_card(0), _card(0, health=1)]))
    out = _ask(srv, _state([_card(0), _card(0, health=2)]), quote)
    assert "cards_delta" not in out["board"]
    assert not srv._phone_boards


def test_the_answer_adds_no_key_beyond_the_two_marker_keys(server):
    """Snapshot secrecy: ids already on the wire and a bool, nothing else."""
    srv, _daemon, _ports = server
    cards = [_card(i) for i in range(6)]
    _first_answer, quote = _first(srv, _state(cards))
    whole = _ask(srv, _state([_card(0, health=9)] + cards[1:]),
                 {k: v for k, v in quote.items() if k != "cards"})
    delta = _ask(srv, _state([_card(0, health=9)] + cards[1:]), quote)
    assert set(delta) == set(whole)
    assert set(delta["board"]) - set(whole["board"]) == {"card_order", "cards_delta"}
    assert set(delta["board"]["cards"][0]) == set(whole["board"]["cards"][0])


def test_the_budget_runs_first_so_a_withheld_card_is_not_in_the_order(server):
    srv, _daemon, _ports = server
    cards = [dict(_card(i), prompt="p" * 12_000) for i in range(110)]
    for n, c in enumerate(cards[:90]):
        c["column_name"], c["done_at"] = "done", float(n)
    slim = api_mod.phone_picture(_state(cards))
    assert slim["board"].get(api_mod.CARDS_WITHHELD_KEY, 0) > 0
    kept = {c["id"] for c in slim["board"]["cards"]}
    first, quote = _first(srv, _state(cards))
    moved = [dict(c) for c in cards]
    moved[100] = dict(moved[100], title="renamed")
    out = _ask(srv, _state(moved), quote)
    assert out["board"]["cards_delta"] is True
    assert set(out["board"]["card_order"]) == kept
    assert [c["id"] for c in out["board"]["cards"]] == ["card-100"]


# --- what a check-in may cost -------------------------------------------------
#
# A made-up picture in the proportions of the live one (30 Dec 2026): 890
# cards, 626 of them in Prep and 206 in Backlog, 25 agents carrying every
# field the daemon sends, 115 epics.


def _agent_row(i: int, bucket: str) -> dict:
    sid = f"{i:08x}-0000-4000-8000-{i:012x}"
    return {
        "session_id": sid, "nickname": f"Nick{i}", "name": "n" * 40,
        "project": "dark-army", "provider": "claude", "branch": "b" * 40,
        "cwd": "/Users/person/Code/dark-army", "pid": 1000 + i, "state": "working",
        "idle_seconds": 3.0, "quiet_since": 100.0 + i, "started_at": 50.0 + i,
        "current_tool": "Read", "last_text": "t" * 300,
        "last_summary": "s" * 120, "last_report": "", "subagents": 0,
        "subagent_rows": [], "question": {}, "questions": [],
        "marker_at": 1.0, "prompt_at": 2.0, "unnamed": False, "channel": True,
        "can_stop": True, "can_close": False, "signals": [{"rule": "x"}],
        "sent_to": {}, "sent_to_partial": False, "permission_asks": 0,
        "stats": {"duration_seconds": 30.0, "model": "claude-x",
                  "tool_counts": {f"Tool{n}": n for n in range(20)},
                  "models": ["claude-x"], "spawns": ["s" * 60] * 6,
                  "input_tokens": 1, "output_tokens": 2,
                  "failure_kinds": {}},
        "metrics": {"cost_usd": 1.234567, "ctx_used_pct": 41.6,
                    "exceeds_200k": False, "model_id": "claude-x" * 4,
                    "five_hour_pct": 12.0, "workspace_dir": "w" * 80},
        "trend": {"samples": 9, "span_seconds": 80.0,
                  "ctx_pct_per_min": 0.4321, "cost_usd_per_hour": 2.5,
                  "output_tokens_per_min": 100.0, "ctx_runway_seconds": 812.3},
    }


def _fleet_agents() -> dict:
    out = {b: [] for b in ("running", "waiting", "sleeping", "finished",
                           "abandoned")}
    counts = {"running": 10, "waiting": 5, "sleeping": 5, "finished": 5}
    i = 0
    for bucket, n in counts.items():
        for _ in range(n):
            i += 1
            out[bucket].append(_agent_row(i, bucket))
    out["project_facts"] = []
    return out


def _real_card(i: int, column: str, **more) -> dict:
    return {
        "id": f"{i:032x}", "title": f"{i} " + "t" * 60, "column_name": column,
        "project": f"p{i % 13}", "root": f"/Users/person/Code/p{i % 13}",
        "prompt": "p" * 400, "summary": "s" * 200, "tool": "claude",
        "created_at": float(i), "updated_at": float(i), "revision": i % 7,
        "area": "pocket", "lead_face": "mira", **more}


def _fleet_picture() -> dict:
    cards = [_real_card(i, "prep") for i in range(626)]
    cards += [_real_card(10_000 + i, "backlog") for i in range(206)]
    cards[626]["queue_state"] = "queued"
    cards += [_real_card(20_000 + i, "in_progress", session_id="s",
                         link_state="live",
                         run_figures={"cost_usd": 1.0, "active_seconds": 60})
              for i in range(8)]
    cards += [_real_card(30_000 + i, "done", done_at=float(i))
              for i in range(50)]
    epics = [{"id": f"e{i}", "title": "e" * 60, "project": "p1",
              "made_by": "m" * 60} for i in range(115)]
    return {
        "generated_at": 1.0,
        "fleet_figures": {"working": 10, "cost_usd": 4.0},
        "agents": _fleet_agents(),
        "board": {"available": True, "cards": cards, "epics": epics,
                  "counts": {},
                  "speed_up": [{"root": "/p", "running": 1, "limit": 4,
                                "line": "Sped up · 1 of 4 running"}]},
        "collaboration": {"version": 1, "available": True, "edges": []},
        "mesh": [], "work_road": {"available": True, "stations": []},
        "vitals": {"available": True, "cpu_pct": 12.0},
    }


@pytest.fixture(scope="module")
def fleet_picture():
    return _fleet_picture()


def _check_in(srv, state, quote):
    srv.state = lambda **_kw: state
    status, _ctype, raw = srv._state_answer(quote)
    assert status == 200
    out = json.loads(raw)
    # A short line names no sections: the phone keeps the ones it holds.
    quote.update(digest=out["state_digest"], cards="delta",
                 sections=out.get("section_digests", quote.get("sections", {})))
    return out, api_mod._embedded_bytes(out)


def test_what_a_check_in_may_cost(server, fleet_picture):
    """A quiet check-in is one short line, moving figures travel together
    twice a minute, news travels at once, and a waiting card's face is no
    news at all."""
    srv, _daemon, _ports = server
    clock = [1_000.0]
    srv._phone_clock = lambda: clock[0]
    quote: dict = {}
    state = copy.deepcopy(fleet_picture)
    first, _size = _check_in(srv, state, quote)
    sections = dict(quote["sections"])

    def again(change):
        new = copy.deepcopy(state)
        change(new)
        return new

    def figures(s):
        for bucket in ("running", "waiting"):
            for row in s["agents"][bucket]:
                row["metrics"]["cost_usd"] += 1.0
                row["current_tool"] = "Edit"
        for row in s["agents"]["running"]:
            row["last_text"] = "u" * 300
        s["agents"]["running"].reverse()
        s["fleet_figures"]["cost_usd"] += 1.0
        s["vitals"]["cpu_pct"] += 5.0
        s["board"]["speed_up"][0].update(running=2, line="2 of 4 running")
        for card in s["board"]["cards"]:
            if card["column_name"] == "in_progress":
                card["run_figures"]["cost_usd"] += 1.0

    def keep_quote():
        saved = dict(quote)
        return lambda: (quote.clear(), quote.update(saved))

    restore = keep_quote()
    state = again(figures)
    clock[0] += 5.0
    out, size = _check_in(srv, state, quote)
    assert out.get("unchanged") is True and size < 300, (size, list(out))
    restore()
    clock[0] += 31.0
    out, size = _check_in(srv, state, quote)
    assert out["agents"]["running"][0]["metrics"]["cost_usd"] > 2.0

    def stop(s):
        row = s["agents"]["running"].pop(0)
        s["agents"]["waiting"].append(row)

    state = again(stop)
    out, size = _check_in(srv, state, quote)
    assert len(out["agents"]["waiting"]) == 6
    assert "board" in out["sections_unchanged"]
    assert size < 70_000, size
    assert sections != quote["sections"]

    def faces(s):
        for card in s["board"]["cards"]:
            if card["column_name"] in ("prep", "backlog") \
                    and not card.get("queue_state"):
                card["lead_face"] = "nyx"

    clock[0] += 31.0
    state = again(faces)
    out, size = _check_in(srv, state, quote)
    assert out.get("unchanged") is True or "board" not in out, list(out)

    def queued_face(s):
        s["board"]["cards"][626]["lead_face"] = "watch"

    state = again(queued_face)
    out, size = _check_in(srv, state, quote)
    assert [c["id"] for c in out["board"]["cards"]] == [
        state["board"]["cards"][626]["id"]]
    assert out["board"]["cards"][0]["lead_face"] == "watch"

    # A speed-up that ended is news: the phone must lose its Stop at once.
    state = again(lambda s: s["board"].update(speed_up=[]))
    out, size = _check_in(srv, state, quote)
    assert out["board"]["speed_up"] == []


def test_a_board_is_prepared_once(server, fleet_picture, monkeypatch):
    srv, _daemon, _ports = server
    seen = []
    real = phone_board.prepare

    def counted(card, *a, **kw):
        seen.append(card["id"])
        return real(card, *a, **kw)

    monkeypatch.setattr(phone_board, "prepare", counted)
    state = copy.deepcopy(fleet_picture)
    quote: dict = {}
    _check_in(srv, state, quote)
    assert len(seen) == len(state["board"]["cards"])
    seen.clear()
    _check_in(srv, state, quote)
    assert seen == []
    cards = list(state["board"]["cards"])
    cards[3] = dict(cards[3], title="renamed")
    _check_in(srv, dict(state, board=dict(state["board"], cards=cards)), quote)
    assert seen == [cards[3]["id"]]
