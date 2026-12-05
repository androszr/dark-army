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

import json

import pytest

from dark_army_daemon import api_server as api_mod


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
    groups = [("work", "2", "")]
    for _ in range(4):                    # four ticks, two frame names
        _tick(app, groups)
    assert len(builds) == 2
    # Every tick still repainted: the frame changed, so the pixels must.
    assert button.setAttributedTitle_.call_count == 4


def test_a_changed_count_builds_one_more_title():
    app, button, builds = _strip_app()
    for _ in range(4):
        _tick(app, [("work", "2", "")])
    assert len(builds) == 2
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
