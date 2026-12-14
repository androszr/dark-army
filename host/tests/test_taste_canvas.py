"""The daemon's half of the taste canvas (`taste_canvas.py`): finding the page,
judging whether a card changes a screen, the one line a Start prompt carries,
and the diary line a work record earns (`docs/agent-pack.md`, *The taste
skill*)."""

import os
import pathlib

import pytest

from dark_army_daemon import board, dispatch, enrollment, goals, taste_canvas
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


def _canvas(root, slug="acme"):
    folder = pathlib.Path(root) / "taste" / slug
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text("<!doctype html>", encoding="utf-8")
    return folder


# --- canvases -----------------------------------------------------------------


def test_two_valid_slugs_are_listed_sorted(tmp_path):
    _canvas(tmp_path, "zed")
    _canvas(tmp_path, "acme")
    assert taste_canvas.canvases(str(tmp_path)) == [
        "taste/acme/index.html", "taste/zed/index.html"]


def test_a_bad_slug_is_never_listed(tmp_path):
    _canvas(tmp_path, "a b")
    _canvas(tmp_path, "-x")
    _canvas(tmp_path, "good")
    assert taste_canvas.canvases(str(tmp_path)) == ["taste/good/index.html"]


def test_a_symlinked_slug_folder_is_ignored(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    _canvas(elsewhere, "real")
    (tmp_path / "taste").mkdir()
    os.symlink(elsewhere / "taste" / "real", tmp_path / "taste" / "linked")
    assert taste_canvas.canvases(str(tmp_path)) == []


def test_a_symlinked_page_is_ignored(tmp_path):
    folder = tmp_path / "taste" / "acme"
    folder.mkdir(parents=True)
    other = tmp_path / "other.html"
    other.write_text("x", encoding="utf-8")
    os.symlink(other, folder / "index.html")
    assert taste_canvas.canvases(str(tmp_path)) == []


def test_a_fifo_at_index_html_is_ignored(tmp_path):
    folder = tmp_path / "taste" / "acme"
    folder.mkdir(parents=True)
    os.mkfifo(folder / "index.html")
    assert taste_canvas.canvases(str(tmp_path)) == []


def test_more_than_three_are_capped(tmp_path):
    for slug in ("a1", "a2", "a3", "a4", "a5"):
        _canvas(tmp_path, slug)
    assert len(taste_canvas.canvases(str(tmp_path))) == taste_canvas.MAX_CANVASES


def test_a_missing_taste_folder_is_nothing(tmp_path):
    assert taste_canvas.canvases(str(tmp_path)) == []
    assert taste_canvas.canvases(str(tmp_path / "nope")) == []


def test_a_slug_or_path_with_a_trailing_newline_is_rejected():
    assert taste_canvas.SLUG_RE.fullmatch("abc\n") is None
    assert taste_canvas.made_in([{"path": "taste/abc/index.html\n", "new": True}]) == (0, "")


# --- touches_ui ---------------------------------------------------------------


@pytest.mark.parametrize("word", ["panel", "screen", "web", "pack | panel"])
def test_a_ui_surface_header_is_a_screen(word):
    assert taste_canvas.touches_ui(f"# T\n\n- **Surfaces:** {word}\n")


def test_a_daemon_plan_with_only_python_files_is_not():
    plan = ("- **Surfaces:** daemon\n\n## Files to change\n\n| File | Change |\n"
            "|---|---|\n| `host/dark_army_daemon/x.py` | thing |\n")
    assert not taste_canvas.touches_ui(plan)


def test_a_tsx_path_in_the_files_table_is_a_screen():
    plan = ("- **Surfaces:** daemon\n\n## Files to change\n\n| File | Change |\n"
            "|---|---|\n| `src/Nav.tsx` | thing |\n")
    assert taste_canvas.touches_ui(plan)


def test_an_unplanned_prompt_naming_a_view_file_is_a_screen():
    assert taste_canvas.touches_ui("", "tidy `src/components/Nav.tsx` up")


def test_nothing_is_not_a_screen():
    assert not taste_canvas.touches_ui("")
    assert not taste_canvas.touches_ui("", "")


# --- for_start ----------------------------------------------------------------


def test_a_plan_outside_the_root_is_not_read(tmp_path):
    root = tmp_path / "proj"
    _canvas(root)
    outside = tmp_path / "plan.md"
    outside.write_text("- **Surfaces:** screen\n", encoding="utf-8")
    assert taste_canvas.for_start(str(root), str(root), str(outside), "") == []


def test_a_non_ui_plan_gets_nothing(tmp_path):
    _canvas(tmp_path)
    plan = tmp_path / "p.md"
    plan.write_text("- **Surfaces:** daemon\n", encoding="utf-8")
    assert taste_canvas.for_start(str(tmp_path), str(tmp_path), str(plan), "") == []


def test_a_ui_plan_gets_the_canvas(tmp_path):
    _canvas(tmp_path)
    plan = tmp_path / "p.md"
    plan.write_text("- **Surfaces:** screen\n", encoding="utf-8")
    assert taste_canvas.for_start(str(tmp_path), str(tmp_path), str(plan), "") == [
        "taste/acme/index.html"]


def test_a_fifo_named_like_a_plan_does_not_wedge(tmp_path):
    _canvas(tmp_path)
    fifo = tmp_path / "p.md"
    os.mkfifo(fifo)
    assert taste_canvas.for_start(str(tmp_path), str(tmp_path), str(fifo), "") == []


# --- the line and the count -----------------------------------------------------


def test_the_handoff_line_is_exact():
    assert taste_canvas.handoff_line([]) == ""
    assert taste_canvas.handoff_line(()) == ""
    line = taste_canvas.handoff_line(["taste/a/index.html", "taste/b/index.html"])
    assert line == (
        "Taste: this project has a taste canvas at taste/a/index.html, "
        "taste/b/index.html. This card changes what people see, so read the "
        "canvas first — its :root values and header, then Palette, Fonts, Type "
        "scale, Signature, the elements this work needs and the Application "
        "piece. Copy the values as they are, reuse the pieces' CSS and keep "
        "every Rule and every Avoid line.")
    assert not line.startswith("-")


def test_made_in_counts_new_updated_and_unrelated_rows():
    new = {"path": "taste/acme/index.html", "new": True}
    old = {"path": "taste/acme/index.html", "added": 3, "removed": 1}
    assert taste_canvas.made_in([new]) == (1, "new")
    assert taste_canvas.made_in([old]) == (1, "updated")
    assert taste_canvas.made_in([old, new]) == (2, "new")
    assert taste_canvas.made_in([{"path": "src/x.py"},
                                 {"path": "taste/acme/source.png"},
                                 {"path": "taste/A B/index.html"}]) == (0, "")
    assert taste_canvas.made_in([]) == (0, "")


# --- the start prompt -----------------------------------------------------------

PATHS = ("taste/acme/index.html",)
LINE = taste_canvas.handoff_line(PATHS)


def test_no_key_is_todays_text():
    card = {"plan_path": "/p/x.md", "prompt": "idea"}
    assert dispatch.start_prompt(card) == (
        "Plan: /p/x.md\n\nRead that plan first, then run: "
        "/buildidea implement /p/x.md\nThe plan carries its own acceptance "
        "criteria — implement it, do not re-plan it.")
    assert dispatch.start_prompt({"prompt": "go"}) == "go"


def test_a_planned_card_ends_with_the_taste_line():
    prompt = dispatch.start_prompt({"plan_path": "/p/x.md",
                                    "taste_canvas": PATHS})
    assert prompt.startswith("Plan: /p/x.md")
    assert prompt.endswith("\n\n" + LINE)


def test_an_unplanned_card_is_its_prompt_then_the_line():
    prompt = dispatch.start_prompt({"prompt": "fix the nav",
                                    "taste_canvas": PATHS})
    assert prompt == "fix the nav\n\n" + LINE


def test_a_scout_and_a_goal_pilot_never_carry_it():
    scout = dispatch.start_prompt({"kind": "scout", "title": "Scout: why x y z",
                                   "summary": "why does x do y", "taste_canvas": PATHS})
    assert "Taste:" not in scout
    pilot = dispatch.start_prompt({"kind": goals.KIND_GOAL, "title": "G",
                                   "taste_canvas": PATHS})
    assert "Taste:" not in pilot


def test_a_goal_child_carries_it_once_inside_the_preamble():
    prompt = dispatch.start_prompt({
        "goal_id": "g1", "goal_title": "G", "plan_path": "/p/x.md",
        "taste_canvas": PATHS})
    assert prompt.count("Taste:") == 1
    assert prompt.index("Taste:") < prompt.index("Plan: /p/x.md")
    assert not prompt.endswith(LINE)


def test_child_preamble_default_is_unchanged_and_taste_ends_it():
    assert goals.child_preamble("G") == goals.CHILD_PREAMBLE.format(goal="G")
    assert goals.child_preamble("G", taste="T").endswith(" T")


# --- Start, through dispatch_card ----------------------------------------------


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        yield d, store
    finally:
        store.close()


async def _start(d, store, monkeypatch, root, surfaces, table, with_canvas=True):
    if with_canvas:
        _canvas(root)
    plan = root / "plan.md"
    plan.write_text(
        f"# P\n\n- **Surfaces:** {surfaces}\n\n## Files to change\n\n"
        f"| File | Change |\n|---|---|\n{table}\n", encoding="utf-8")
    card, detail = store.create({
        "title": "do the thing", "project": "demo", "root": str(root),
        "prompt": "idea", "tool": "claude", "column_name": "prep"})
    assert card is not None, detail
    attached, detail = store.attach_plan(card["id"], str(plan), "")
    assert attached is not None, detail
    seen = {}
    logged = []
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(dispatch, "resolve_executable", lambda tool: "/bin/claude")

    async def accept(spawn_root, argv, name, **_kw):
        seen["argv"] = argv
        return True, "bob", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)
    # No git child: the baseline read is not what these tests are about.
    monkeypatch.setattr(d, "_schedule_work_baseline", lambda *a, **k: None)
    real = d._log_card_event

    def capture(card, kind, session_id="", **detail):
        logged.append((kind, detail))
        return real(card, kind, session_id, **detail)

    monkeypatch.setattr(d, "_log_card_event", capture)
    ok, detail = await d.dispatch_card(card["id"])
    assert ok, detail
    return seen["argv"][-1], logged


@pytest.mark.asyncio
async def test_dispatch_hands_a_screen_card_the_canvas_line(daemon, monkeypatch, tmp_path):
    d, store = daemon
    root = pathlib.Path(tmp_path).resolve() / "proj"
    root.mkdir()
    prompt, logged = await _start(d, store, monkeypatch, root, "screen",
                                  "| `src/Nav.tsx` | x |")
    assert "taste/acme/index.html" in prompt
    assert "read the canvas first" in prompt
    started = [detail for kind, detail in logged if kind == "card_dispatched"]
    assert started and started[0].get("taste") is True


@pytest.mark.asyncio
async def test_dispatch_leaves_a_non_screen_card_alone(daemon, monkeypatch, tmp_path):
    d, store = daemon
    root = pathlib.Path(tmp_path).resolve() / "proj"
    root.mkdir()
    prompt, logged = await _start(d, store, monkeypatch, root, "daemon",
                                  "| `host/x.py` | x |")
    assert "Taste:" not in prompt
    started = [detail for kind, detail in logged if kind == "card_dispatched"]
    assert started and "taste" not in started[0]


@pytest.mark.asyncio
async def test_dispatch_without_a_canvas_adds_nothing(daemon, monkeypatch, tmp_path):
    d, store = daemon
    root = pathlib.Path(tmp_path).resolve() / "proj"
    root.mkdir()
    prompt, logged = await _start(d, store, monkeypatch, root, "screen",
                                  "| `src/Nav.tsx` | x |", with_canvas=False)
    assert "Taste:" not in prompt
    started = [detail for kind, detail in logged if kind == "card_dispatched"]
    assert started and "taste" not in started[0]


# --- the work record ------------------------------------------------------------


async def _record(tmp_path, monkeypatch, untracked):
    from unittest.mock import AsyncMock
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        async def git(argv, root, *, truncate=False):
            if "ls-files" in argv:
                return True, untracked, ""
            return True, b"", ""

        d._run_git = git
        d._publish_board = AsyncMock()
        logged = []
        monkeypatch.setattr(d, "_log_card_event",
                            lambda card, kind, session_id="", **detail:
                            logged.append((kind, detail)))
        monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: "/tmp")
        card, _ = store.create({"title": "t", "project": "p", "root": "/tmp",
                                "tool": "claude"})
        store.open_run(card["id"], 100.0, "/tmp", "abc")
        await d._collect_work_record(card["id"], "s1", "/tmp", 100.0, "quiet", "", "")
        return logged
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_new_canvas_in_the_record_is_logged(tmp_path, monkeypatch):
    logged = await _record(tmp_path, monkeypatch, b"taste/acme/index.html\0")
    taste = [detail for kind, detail in logged if kind == "card_taste_canvas"]
    assert taste == [{"status": "new", "count": 1}]


@pytest.mark.asyncio
async def test_a_record_with_no_canvas_logs_nothing(tmp_path, monkeypatch):
    logged = await _record(tmp_path, monkeypatch, b"src/x.py\0")
    assert [k for k, _ in logged if k == "card_taste_canvas"] == []
    assert any(k == "card_work_recorded" for k, _ in logged)
