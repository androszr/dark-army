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

import json

import pytest

from dark_army_daemon import api_server as api_mod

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
    state = api_mod.phone_picture(_state([_card(0), _card(1)]))
    whole, sections = api_mod._state_digests(state)
    status, _ctype, raw = srv._state_answer({}, prebuilt=(state, whole, sections))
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
    cards = [dict(_card(i), prompt="p" * 12_000) for i in range(70)]
    for n, c in enumerate(cards[:50]):
        c["column_name"], c["done_at"] = "done", float(n)
    slim = api_mod.phone_picture(_state(cards))
    assert slim["board"].get(api_mod.CARDS_WITHHELD_KEY, 0) > 0
    kept = {c["id"] for c in slim["board"]["cards"]}
    first, quote = _first(srv, _state(cards))
    moved = [dict(c) for c in cards]
    moved[60] = dict(moved[60], run_health={"state": "ok", "beat": 4})
    out = _ask(srv, _state(moved), quote)
    assert out["board"]["cards_delta"] is True
    assert set(out["board"]["card_order"]) == kept
    assert [c["id"] for c in out["board"]["cards"]] == ["card-060"]
