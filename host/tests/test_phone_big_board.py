"""A board too big for one check-in still reaches the iPhone whole.

Before this, every Prep card was dropped to fit and the phone drew "Prep 0"
beside hundreds of them (`docs/transport-contract.md`, *A board too big for
one check-in*).
"""
import asyncio
import json
import re
from pathlib import Path

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import phone_board, relay

from .test_lan_access import (  # noqa: F401  (fixtures are used by name)
    _no_fleet_snapshot,
    ledger,
    machine,
    ports,
    server,
    token_path,
)
from .test_phone_picture_budget import _reply_plain

MODELS = Path(__file__).parents[2] / "ios/BobPhone/Models.swift"
SHORT_ROW = Path(__file__).parents[2] / "ios/BobPhone/ShortRow.swift"


def _card(i, column, **more):
    waits = [{"id": f"w{i}", "title": "t" * 60}] if i % 6 == 0 else []
    return {
        "id": f"{i:032x}", "title": f"{i} " + "t" * 74, "column_name": column,
        "project": f"p{i % 13}", "root": "/Users/person/Code/" + f"p{i % 13}",
        "prompt": "p" * 400, "summary": "s" * 300, "tool": "claude",
        "plan_path": "", "updated_at": float(i), "revision": i % 7,
        "dependencies": waits, "run_active": False, "work_active": False,
        "session_id": "", "queue_state": "", "reviewed_at": None,
        "done_at": float(i) if column == "done" else None, **more}


def _state(prep=560, backlog=200, **board):
    cards = [_card(i, "prep") for i in range(prep)]
    cards += [_card(10_000 + i, "backlog") for i in range(backlog)]
    cards += [_card(20_000 + i, "in_progress", session_id="s", link_state="live")
              for i in range(8)]
    cards += [_card(30_000 + i, "done") for i in range(36)]
    return {"generated_at": 1.0, "agents": {"pad": "a" * 280_000},
            "board": {"available": True, "cards": cards, "counts": {}, **board}}


def _open(cards):
    return {c["id"] for c in cards if c["column_name"] != "done"}


def test_every_open_card_arrives_on_a_board_bigger_than_todays():
    state = _state()
    out = api_mod.phone_picture(state)
    cards = {c["id"]: c for c in out["board"]["cards"]}
    assert _open(cards.values()) == _open(state["board"]["cards"])
    assert _reply_plain(out) < relay.RELAY_FRAME_MAX_BYTES
    assert api_mod.CARDS_LEFT_OUT_KEY not in out["board"]
    for card in state["board"]["cards"]:
        got = cards.get(card["id"])
        if card["column_name"] == "in_progress":
            assert got["prompt"] == card["prompt"]
            assert got["run_active"] is False
        elif card["column_name"] != "done":
            assert "prompt" not in got and got["prompt_truncated"] is True
            assert got["title"] == card["title"]
            # The phone writes a card's waits back from this list.
            assert got.get("dependencies", []) == card["dependencies"]
    # The caller's own state is untouched.
    assert state["board"]["cards"][0]["prompt"] == "p" * 400


@pytest.mark.parametrize("mark", [
    {"queue_state": "queued"}, {"needs_you": True}, {"session_id": "s"},
    {"refine_state": "live"}, {"dispatch_error": "no"}, {"kind": "goal"},
    {"review_running": True},
])
def test_a_card_somebody_waits_on_is_never_shortened_or_left_out(mark):
    state = _state(prep=1500)
    state["board"]["cards"][0].update(mark)
    out = api_mod.phone_picture(state)
    first = next(c for c in out["board"]["cards"] if c["id"] == f"{0:032x}")
    assert first["prompt"] == "p" * 400


def _read(srv, offset=0):
    status, _ctype, raw = srv._open_cards_for({"offset": offset})
    return status, json.loads(raw)


def test_what_does_not_fit_is_counted_and_handed_over(server):  # noqa: F811
    srv, _daemon, _ports = server
    state = _state(prep=1500)
    srv.state = lambda **_kw: state
    board = api_mod.phone_picture(state)["board"]
    left = board[api_mod.CARDS_LEFT_OUT_KEY]
    fetched, offset, pages = [], 0, 0
    while True:
        status, page = _read(srv, offset)
        assert status == 200 and page["token"] == left["token"]
        fetched += page["cards"]
        pages += 1
        if not page["more"]:
            break
        offset = page["next_offset"]
    arrived = [c["id"] for c in board["cards"] if c["column_name"] != "done"]
    ids = arrived + [c["id"] for c in fetched]
    assert len(ids) == len(set(ids))
    assert set(ids) == _open(state["board"]["cards"])
    assert sum(n for one in left["counts"].values()
               for n in one.values()) == len(fetched) > 0
    assert len(fetched) % phone_board.LEAVE_STEP == 0
    # Oldest Prep first; Backlog outlasts it.
    assert {c["column_name"] for c in fetched} == {"prep"}
    # Put back at the places the Mac names, the board is in its own order.
    order = [c["id"] for c in board["cards"]]
    assert len(left["places"]) == len(fetched)
    for card, place in reversed(list(zip(fetched, left["places"]))):
        order.insert(place, card["id"])
    assert [i for i in order if i in ids] == [
        c["id"] for c in state["board"]["cards"] if c["column_name"] != "done"]
    # The token follows a left-out card and nothing else.
    gone = {c["id"] for c in fetched}
    for card in state["board"]["cards"]:
        if card["id"] in gone:
            card["title"] = "u" + card["title"][1:]
            break
    after = api_mod.phone_picture(state)["board"][api_mod.CARDS_LEFT_OUT_KEY]
    assert after["token"] != left["token"]
    assert _read(srv, -1)[0] == 400 and _read(srv, "x")[0] == 400


def test_the_reads_answer_on_the_sealed_doors(server):  # noqa: F811
    srv, daemon, _ports = server
    row = _card(1, "prep", dependents_line="2 cards wait on this")
    srv._board = {"available": True, "cards": [row]}
    for actions, lease in ((srv.LAN_ACTIONS, False), (srv.REMOTE_ACTIONS, True)):
        status, _ctype, raw = asyncio.run(srv._sealed_run(
            "open_cards", {}, "d1", actions=actions, check_lease=lease,
            record=False))
        page = json.loads(raw)
        assert status == 200 and page["cards"] == [] and page["token"] == ""
    # The full card carries the board's own row, before any shortening.
    _status, _ctype, raw = asyncio.run(srv._card_report_for("card=" + row["id"]))
    assert json.loads(raw)["listed"]["dependents_line"] == row["dependents_line"]


def test_a_short_row_names_what_it_waits_for_and_when_it_was_made():
    line = "Waits for Build the shed"
    for met, want in ((False, line), (True, None)):
        row = phone_board.short(_card(
            1, "prep", dependency_line=line, created_at=5.0,
            dependencies=[{"id": "w", "title": "Build the shed", "met": met}]))
        assert row.get("dependency_line") == want
        # Search's "This week" reads it.
        assert row["created_at"] == 5.0


def test_the_paired_bot_is_told_which_rows_are_shortened(server):  # noqa: F811
    srv, _daemon, _ports = server
    srv.state = lambda **_kw: _state()
    _status, _ctype, raw = srv._state_answer({}, headless=True)
    board = json.loads(raw)["board"]
    assert board["shortened_note"] == phone_board.SHORTENED_NOTE
    for card in board["cards"]:
        assert card.get("shortened", False) is ("prompt" not in card), card["id"]
    assert _reply_plain(json.loads(raw)) < relay.RELAY_FRAME_MAX_BYTES
    _status, _ctype, raw = srv._state_answer({})
    assert b"shortened" not in raw


def test_how_far_the_board_gave_way_is_counted_once_a_day(server):  # noqa: F811
    srv, daemon, _ports = server
    seen = []
    daemon.track_event = lambda event, props=None, **_kw: seen.append((event, props))
    for prep in (3, 3, 560, 1500):
        srv._note_board_fitted(api_mod.phone_picture(_state(prep=prep))["board"])
    assert [p["step"] for _e, p in seen] == ["whole", "short", "left_out"]
    assert seen[-1][1]["left_out"] > 0


def test_the_tables_match_what_the_phone_reads():
    source = MODELS.read_text()
    source = source[source.index("struct BoardCard: Decodable"):]
    keys = {}
    for line in re.findall(r"^        case (.+)$",
                           source[:source.index("init(from decoder")], re.M):
        named = re.fullmatch(r'(\w+) = "(\w+)"', line)
        if named:
            keys[named[1]] = named[2]
        else:
            keys.update((k.strip(), k.strip()) for k in line.split(","))
    body = source[source.index("init(from decoder"):source.index("init() {}")]
    read = {keys[k]: d for k, d in
            re.findall(r"c\.value\(\.(\w+), (.+?)\)(?:\n| ==)", body)}
    maybe = {keys[k] for k in re.findall(r"c\.maybe\(\.(\w+)\)", body)}
    swift = {"0": 0, "false": False, "true": True, "[]": [], "[:]": {},
             '"unaccepted"': "unaccepted"}
    for key, default in phone_board.DEFAULTS.items():
        assert repr(swift[read[key]]) == repr(default), key
        assert key not in maybe, key
    # An absent key reads "" everywhere an empty string is dropped.
    odd = {k for k, d in read.items() if d.startswith('"') and d != '""'}
    assert odd <= phone_board.ALWAYS
    assert not phone_board.UNREAD & set(keys.values())
    # Every dropped field is filled back from the full card.
    fill = SHORT_ROW.read_text()
    fill = fill[fill.index("static func completed"):]
    fill = fill[:fill.index("\n    }\n")]
    filled = {keys[k] for k in re.findall(r"out\.(\w+) = listed\.", fill)}
    assert filled == phone_board.SHORT_DROPS & set(keys.values())
