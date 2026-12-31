# host/tests/test_cpu_trim.py
"""The SSE frame does its expensive part only when what it draws changed.

The trim (`docs/machine-load.md`, *Dark Army's own share*): `_Frame` held the
board's clock-stripped form and both serialisations from one flush to the
next, because the daemon replaces the board section whole rather than
mutating it. Before, a frame cost a `_news` walk and two `json.dumps` of the
board (~700 KB at 324 cards) on every flush, though nearly every flush is an
agents push that leaves the board alone. Pinned here without a window, a
socket or a fleet: the expensive part runs once when the same board repeats,
once more when the board is replaced, and the bytes are those of the
untrimmed path.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import threading

import pytest

from dark_army_daemon import api_server as api_mod
from dark_army_daemon import board as board_mod
from dark_army_daemon import devices, dispatch, enrollment, relay
from dark_army_daemon.daemon import BobDaemon
from dark_army_daemon.held_board import HeldBoard


def _board(title="one"):
    return {"generated_at": 1.0,
            "cards": [{"id": "c1", "title": title, "idle_seconds": 3},
                      {"id": "c2", "title": "two", "received_at": 9}]}


def _state(board, tool="Bash"):
    return {"generated_at": 5.0,
            "counts": {"working": 1},
            "agents": {"running": [{"session_id": "s", "current_tool": tool,
                                    "idle_seconds": 1}]},
            "board": board}


@pytest.fixture
def board_walks(monkeypatch):
    """How many times `_Frame` walked the board's content for its news."""
    walks = []
    real = api_mod._news

    def counting(value, *args, **kwargs):
        if isinstance(value, dict) and "cards" in value:
            walks.append(1)
        return real(value, *args, **kwargs)

    monkeypatch.setattr(api_mod, "_news", counting)
    return walks


def test_the_same_board_is_walked_and_dumped_once(board_walks):
    held: dict = {}
    board = _board()
    first = api_mod._Frame(_state(board, "Bash"), held)
    first.render()
    second = api_mod._Frame(_state(board, "Edit"), held)
    second.render()
    assert len(board_walks) == 1
    assert second.stripped["board"] is first.stripped["board"]
    # the agents section moved, so the frame's news moved with it
    assert first.news != second.news


def test_a_replaced_board_is_walked_again(board_walks):
    held: dict = {}
    api_mod._Frame(_state(_board("one")), held).render()
    changed = api_mod._Frame(_state(_board("two")), held)
    assert len(board_walks) == 2
    assert '"two"' in changed.key_news["board"]
    assert json.loads(changed.render())["board"]["cards"][0]["title"] == "two"


def test_the_trimmed_frame_is_byte_identical_to_the_untrimmed(board_walks):
    held: dict = {}
    board = _board()
    api_mod._Frame(_state(board), held).render()          # fills the memo
    state = _state(board, "Grep")
    trimmed = api_mod._Frame(state, held)
    plain = api_mod._Frame(state)                         # no memo at all
    assert trimmed.render() == plain.render() == json.dumps(state)
    assert trimmed.news == plain.news
    assert trimmed.key_news == plain.key_news
    assert trimmed.section_news == plain.section_news
    assert trimmed.render(omit={"agents"}) == plain.render(omit={"agents"})


def test_the_board_wire_is_dumped_once_across_frames(monkeypatch):
    held: dict = {}
    board = _board()
    dumps = []
    real = json.dumps

    def counting(value, *args, **kwargs):
        if value is board:
            dumps.append(1)
        return real(value, *args, **kwargs)

    monkeypatch.setattr(api_mod.json, "dumps", counting)
    for tool in ("Bash", "Edit", "Grep"):
        api_mod._Frame(_state(board, tool), held).render()
    assert len(dumps) == 1


def test_a_frame_without_a_memo_behaves_as_before(board_walks):
    state = _state(_board())
    api_mod._Frame(state)
    api_mod._Frame(state)
    assert len(board_walks) == 2


def test_a_top_level_clock_never_reaches_the_news():
    held: dict = {}
    frame = api_mod._Frame(_state(_board()), held)
    assert "generated_at" not in frame.stripped
    assert "generated_at" not in frame.key_news
    assert "generated_at" not in frame.news


# --- A changed board prepares only the cards that differ (`held_board`) -----


def _many(n):
    return [{"id": f"c{i}", "title": f"card {i}", "idle_seconds": i,
             "done_preview": i % 3 == 0, "flag": True,
             "steps": [{"at": 1.5, "received_at": 2}]} for i in range(n)]


def _held_frame(state, sections, cards):
    """Every board text a flush can ask for, as `_flush_frame` asks."""
    frame = api_mod._Frame(state, sections, cards)
    board = state["board"]
    review = board_mod.review_only(board)
    return (frame.news, frame.render(), frame.card_news(),
            frame.review_news(review), frame.review_wire(review))


def test_one_changed_card_of_200_is_the_only_one_prepared(monkeypatch):
    sections: dict = {}
    cards = HeldBoard(lambda card: api_mod._news(card))
    before = {"generated_at": 1.0, "cards": _many(200)}
    _held_frame(_state(before), sections, cards)

    walked, dumped = [], []
    real_news, real_dumps = api_mod._news, json.dumps

    def news(value, *args, **kwargs):
        if isinstance(value, dict) and "title" in value:
            walked.append(value["id"])
        return real_news(value, *args, **kwargs)

    def dumps(value, *args, **kwargs):
        if isinstance(value, dict) and "title" in value:
            dumped.append(value["id"])
        return real_dumps(value, *args, **kwargs)

    monkeypatch.setattr(api_mod, "_news", news)
    monkeypatch.setattr(api_mod.json, "dumps", dumps)
    after = {"generated_at": 2.0, "cards": _many(200)}
    after["cards"][7]["title"] = "moved"
    _held_frame(_state(after), sections, cards)
    assert walked == ["c7"]
    assert dumped == ["c7", "c7"]           # its news text and its wire text


def test_the_pieces_give_the_whole_paths_bytes_over_a_run_of_changes():
    rng = random.Random(7)
    sections: dict = {}
    held = HeldBoard(lambda card: api_mod._news(card))
    cards = _many(12)
    for step in range(60):
        cards = [dict(c) for c in cards]
        kind = ("edit", "move", "add", "delete", "swap", "repeat")[step % 6]
        at = rng.randrange(len(cards))
        if kind == "edit":
            cards[at]["title"] = f"step {step} \u00e9 \"q\""
        elif kind == "move":
            cards.insert(rng.randrange(len(cards)), cards.pop(at))
        elif kind == "add":
            cards.insert(at, dict(_many(1)[0], id=f"n{step}"))
        elif kind == "delete" and len(cards) > 3:
            del cards[at]
        elif kind == "swap":              # equal in Python, not in JSON
            was = cards[at]["flag"]
            cards[at]["flag"] = 1 if was is True else 1.0 if type(
                was) is int else True
        shown = cards + [dict(cards[at])] if kind == "repeat" else cards
        board = {"generated_at": float(step), "note": {"b": 1, "a": 2},
                 "cards": shown}
        state = _state(board)
        plain = api_mod._Frame(state)
        stripped = plain.stripped["board"]
        review = board_mod.review_only(board)
        assert _held_frame(state, sections, held) == (
            plain.news, json.dumps(state),
            api_mod.ApiServer._card_news(stripped),
            json.dumps(board_mod.review_only(stripped), sort_keys=True),
            json.dumps(review)), (step, kind)


def test_the_daemons_own_board_is_taken_apart_card_by_card(tmp_path):
    """`marshal` refuses a `dict` or `str` subclass, and one in the builder's
    board would send every flush down the whole-board path unnoticed."""
    daemon = BobDaemon(headless=True)
    store = board_mod.BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        daemon._board = store
        fields = {"title": "a card", "project": "bob", "root": str(tmp_path),
                  "prompt": "go", "tool": "claude"}
        store.create(dict(fields, column_name="prep"))
        card, _detail = store.create(dict(fields, column_name="backlog"))
        store.bind_session(card["id"], "sess-1")
        built = daemon._build_board_state()
    finally:
        store.close()
    parts = HeldBoard(api_mod._news).parts(built)
    assert parts is not None and len(parts) == 2


# --- The picture asks the disk for nothing (`docs/machine-load.md`) ----------


def _enrolled_machine(tmp_path, roots):
    """Those folders enrolled, a phone and the bot paired, a daemon that has
    a readiness row for each folder."""
    enrollment.save({"version": 1, "projects": [
        {"root": r, "label": os.path.basename(r), "digest": "x"}
        for r in roots]})
    devices.save({"version": 1, "devices": [
        {"id": "phone1", "name": "iPhone", "digest": "y",
         "home_key_b64": "A" * 43 + "="},
        {"id": "bot1", "name": "bot", "digest": "z", "headless": True}]})
    relay.create_channel("phone1")
    relay.create_channel("bot1")
    daemon = BobDaemon(sessions_path=tmp_path / "s.json")
    return daemon, api_mod.ApiServer(daemon)


def _readiness_at(daemon, root):
    daemon._readiness_by_root = {
        **daemon._readiness_by_root,
        root: {"summary": {"root": root}, "stale": False}}


def _file_calls(fn):
    """What `fn` asked the file system on this thread, and what it returned."""
    calls: list = []

    def profile(_frame, event, arg):
        if (event == "c_call"
                and getattr(arg, "__module__", "") in ("posix", "_io")
                and arg.__name__ not in ("fspath", "_path_normpath")):
            calls.append(arg.__name__)

    sys.setprofile(profile)
    try:
        out = fn()
    finally:
        sys.setprofile(None)
    return calls, out


def test_one_picture_asks_the_disk_for_nothing(tmp_path, enforce_enrolment):
    roots = [os.path.realpath(tmp_path / f"p{i}") for i in range(3)]
    for root in roots:
        os.makedirs(root)
    daemon, api = _enrolled_machine(tmp_path, roots)
    for root in roots:
        _readiness_at(daemon, dispatch.normalise_root(root))
    daemon._observe_checklist({})
    api.state()

    calls, state = _file_calls(api.state)

    assert calls == []
    assert len(state["enrollment"]["readiness"]["roots"]) == 3
    assert {row["id"] for row in state["devices"]["devices"]} == {
        "phone1", "bot1"}


def test_a_moved_folder_is_drawn_after_the_next_pass(tmp_path):
    here, there = tmp_path / "a", tmp_path / "b"
    (here / "p").mkdir(parents=True)
    root = os.path.realpath(here / "p")
    daemon, api = _enrolled_machine(tmp_path, [root])
    daemon._observe_checklist({})
    here.rename(there)
    here.symlink_to(there)
    _readiness_at(daemon, os.path.realpath(there / "p"))
    assert api.state()["enrollment"]["readiness"]["roots"] == []

    daemon._observe_checklist({})

    assert len(api.state()["enrollment"]["readiness"]["roots"]) == 1


def test_the_loop_runs_while_the_readable_copy_is_written(tmp_path,
                                                          monkeypatch):
    daemon = BobDaemon(sessions_path=tmp_path / "s.json")
    api = api_mod.ApiServer(daemon)
    daemon._board_state = _board("readable")
    ran = threading.Event()
    seen: list = []
    write = api_mod._indented

    def held(*args):
        seen.append(ran.wait(5))
        return write(*args)

    monkeypatch.setattr(api_mod, "_indented", held)

    async def ask():
        asyncio.get_running_loop().call_soon(ran.set)
        return await api._state_pretty()

    status, ctype, body = asyncio.run(ask())
    assert seen == [True]
    assert (status, ctype) == (200, "application/json")
    assert json.loads(body)["board"] == _board("readable")


# --- The strip's title (branch M1, `docs/machine-load.md`, *The second trim*) -
#
# `_render_strip` assembled a dozen ObjC objects on every `sig` miss, and a
# working strip misses every tick as its frame name changes. The assembled
# title is now kept per full `sig`, so one frame cycle builds each distinct
# title once. Pinned without a status item: a stand-in button and counted
# `_assemble_strip` / `setAttributedTitle_` calls.

def _strip_app(frames=("a.png", "b.png")):
    from unittest.mock import MagicMock
    from dark_army_menubar.app import BobCompanionApp

    app = object.__new__(BobCompanionApp)
    app._anim_i = 0
    app._limits = None
    app._strip_sig = None
    app._strip_width = None
    from AppKit import NSFont, NSImage
    from Foundation import NSMakeSize
    font = NSFont.systemFontOfSize_(12.0)
    app._fonts = (font, font, font)
    button = MagicMock()
    button.image.return_value = None
    app._status_button = MagicMock(return_value=button)
    app._frames_for = MagicMock(return_value=list(frames))
    image = NSImage.alloc().initWithSize_(NSMakeSize(20.0, 20.0))
    app._frame_image = MagicMock(return_value=image)
    builds: list = []
    real = type(app)._assemble_strip

    def counting(runs, count_font):
        builds.append(1)
        return real(app, runs, count_font)

    app._assemble_strip = counting
    return app, button, builds


def _tick(app, groups):
    from dark_army_menubar.app import BobCompanionApp
    BobCompanionApp._render_strip(app, groups, measure=False)
    app._anim_i += 1


def test_a_cycling_strip_builds_each_distinct_title_once():
    app, button, builds = _strip_app()
    for _ in range(4):
        _tick(app, [("work", "2", "")])
    assert len(builds) == 2               # four ticks, two frame names
    # Every tick still repainted: the frame changed, so the pixels must.
    assert button.setAttributedTitle_.call_count == 4
    _tick(app, [("work", "3", "")])
    assert len(builds) == 3
    _tick(app, [("work", "2", "")])       # a count that was seen is still kept
    assert len(builds) == 3


def test_the_cached_title_equals_the_one_a_fresh_instance_builds():
    app, button, _builds = _strip_app()
    groups = [("work", "2", "")]
    for _ in range(3):
        _tick(app, groups)
    shown = button.setAttributedTitle_.call_args_list
    # Tick 0 and tick 2 name the same frame: the second is the cached object.
    assert shown[0].args[0] is shown[2].args[0]

    fresh, fresh_button, _ = _strip_app()
    _tick(fresh, groups)
    built = fresh_button.setAttributedTitle_.call_args.args[0]
    cached = shown[0].args[0]
    assert cached.length() == built.length() > 1

    def drawn(title):
        # Everything a viewer sees except an attachment's identity.
        out = []
        for i in range(title.length()):
            attrs = title.attributesAtIndex_effectiveRange_(i, None)[0]
            att = attrs.get("NSAttachment")
            out.append((title.string()[i], attrs.get("NSKern"),
                        str(attrs.get("NSFont")),
                        tuple(att.bounds()) if att is not None else None))
        return out

    assert drawn(cached) == drawn(built)


def test_the_title_cache_is_bounded():
    from dark_army_menubar.app import STRIP_TITLE_CACHE_MAX
    app, _button, _builds = _strip_app(frames=("a.png",))
    for n in range(STRIP_TITLE_CACHE_MAX + 5):
        _tick(app, [("work", str(n), "")])
    assert len(app._strip_title_cache) <= STRIP_TITLE_CACHE_MAX
