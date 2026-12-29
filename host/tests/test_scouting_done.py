"""A finished scouting card leaves Done by itself (docs/scouting.md)."""

import asyncio
import json
import os
import shutil
import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import scouting, scouting_tidy, session_store
from dark_army_daemon.daemon import BobDaemon

from tests.test_scouting import (  # noqa: F401 — fixture
    FOLDER, GOOD, GOOD_REPORT, env)


def _running(store, root, prompt, report="/r/scout/x/report.md"):
    card, _why = store.create({"title": "t", "kind": "scout", "prompt": prompt,
                               "root": root, "project": "proj",
                               "column_name": "in_progress"})
    store._conn.execute(
        "UPDATE cards SET session_id = 's-1', link_state = 'live',"
        " column_name = 'in_progress', report_path = ? WHERE id = ?",
        (report, card["id"]))
    store._conn.commit()
    return card["id"]


PAGE = scouting.page_card_fields("https://github.com/a/b", "2026-12-16")["prompt"]


@pytest.mark.asyncio
async def test_a_page_card_closed_with_its_report_needs_no_review(env):
    d, store, root, _spawns, _tracked = env
    cid = _running(store, root, PAGE)
    card, detail = await d.close_card_by_session("s-1", "8 ideas")
    assert card is not None, detail
    assert card["reviewed_at"] is not None
    assert [c["id"] for c in store.done_awaiting_review()] == []
    # Still on the board, so the Scouting page can still find its folder.
    assert cid in [c["id"] for c in store.cards()]


@pytest.mark.asyncio
@pytest.mark.parametrize("prompt,report", [
    (PAGE, ""), ("Look into the cache", "/r/scout/x/report.md")])
async def test_no_report_or_another_scout_still_waits_for_a_person(
        env, prompt, report):
    d, store, root, _spawns, _tracked = env
    cid = _running(store, root, prompt, report)
    card, detail = await d.close_card_by_session("s-1", "done")
    assert card is not None, detail
    assert store.get(cid)["reviewed_at"] is None
    store._review_merged_closes()
    assert store.get(cid)["reviewed_at"] is None


def test_startup_settles_a_page_card_closed_by_an_older_build(env):
    _d, store, root, _spawns, _tracked = env
    cid = _running(store, root, PAGE)
    assert store.declare_done(cid, "s-1", "8 ideas")[0] is not None
    assert store.get(cid)["reviewed_at"] is None
    store._review_merged_closes()
    assert store.get(cid)["reviewed_at"] is not None


# --- the terminal closes and the card goes ---------------------------------


def _put(root):
    folder = os.path.join(root, "scout", FOLDER)
    os.makedirs(folder, exist_ok=True)
    shutil.copy(GOOD, os.path.join(folder, "findings.json"))
    shutil.copy(GOOD_REPORT, os.path.join(folder, "report.md"))
    return os.path.join(folder, "report.md")


class _Pty:
    """One hosted terminal, `h1`, on session `s-1`."""

    connected = True

    def __init__(self):
        self.term = SimpleNamespace(session_id="s-1", exited=False)

    def for_session(self, sid):
        return "h1" if self.term and sid == "s-1" else None

    def get(self, handle):
        return self.term if handle == "h1" else None


@pytest.fixture
def done(env, monkeypatch):  # noqa: F811
    """A page card in Done, its report in its own folder, its terminal open
    and quiet for longer than the settle time."""
    d, store, root, _spawns, tracked = env
    side = os.path.join(root, ".worktrees", "card-c")
    report = _put(side)
    cid = _running(store, root, PAGE, report)
    ready(d, monkeypatch)

    def sql(words, *values):
        store._conn.execute(f"UPDATE cards SET {words} WHERE id = ?",
                            (*values, cid))
        store._conn.commit()

    sql("column_name = 'done', worktree_path = ?, done_at = ?", side,
        time.time() - 600)
    d._step_session_start("s-1", SimpleNamespace(now=1.0, source="startup"))
    closed: list = []

    async def close(sid, check_stopped=True):
        assert check_stopped is False
        closed.append(sid)
        d._pty.term = None
        d._session_states.pop(sid, None)
        d._cat.clear()
        return True, "closed"

    monkeypatch.setattr(d, "_close_session_terminal", close)
    diary: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **kw: diary.append((kind, kw)))

    def release():
        """What the ordinary release does once the terminal is gone."""
        _put(root)
        shutil.rmtree(side)
        sql("link_state = 'ended', worktree_path = ''")

    return SimpleNamespace(
        d=d, store=store, root=root, side=side, cid=cid, sql=sql,
        closed=closed, diary=diary, release=release, tracked=tracked,
        said=lambda: [(p["step"], p["reason"]) for n, p in tracked
                      if n == "scouting_tidied"],
        there=lambda: store.get(cid) is not None)


def ready(d, monkeypatch):
    d._pty = _Pty()
    d.board_close_terminal_enabled = True
    d._cat = {"s-1": "sleeping"}
    monkeypatch.setattr(d, "_reconciled_categories", lambda: d._cat)
    monkeypatch.setattr(d, "_pty_handle_for", lambda sid: d._pty.for_session(sid))
    monkeypatch.setattr(d, "_panel_focused_sessions", lambda: set())


async def _look(d, quiet=True):
    """One board look and its pass; `quiet`: the settle time has gone by."""
    if quiet:
        for cid in [c["id"] for c in d._board.cards()]:
            d.__dict__.setdefault("_scouting_quiet", {}).setdefault(
                cid, time.time() - scouting_tidy.SETTLE_SECONDS - 1)
    d.__dict__.pop("_scouting_tidied_at", None)
    d._consider_scoutings_done(d._board.cards())
    await d._flush_scoutings_done()
    task = d.__dict__.get("_scouting_tidy_task")
    if task is not None:
        await task


@pytest.mark.asyncio
async def test_a_finished_scouting_clears_itself(done):
    d = done.d
    before = d._scouting_read(done.root, [done.side])[0]
    await _look(d, quiet=False)
    assert done.closed == [] and done.there(), "it has only just gone quiet"
    d._scouting_quiet[done.cid] = time.time() - 121
    await _look(d)
    assert done.closed == ["s-1"] and done.there()
    await _look(d)
    assert done.there(), "its folder is not put away yet"
    done.release()
    await _look(d)
    assert not done.there()
    view = await d.scouting_view()
    ideas = [i for s in view["sources"] for i in s["ideas"]]
    assert len(ideas) == len(before[0]["ideas"]) > 0
    assert os.path.isfile(os.path.join(done.root, "scout", FOLDER, "report.md"))
    assert done.diary == [("card_scouting_cleared",
                           {"project": "proj", "title": "t"})]
    assert done.said() == [("closed", "none"), ("cleared", "none")]


@pytest.mark.asyncio
@pytest.mark.parametrize("again", ["compact", "startup", "resume"])
async def test_a_terminal_typed_into_stays_also_after_a_restart(done, again):
    d = done.d
    d.note_person_typed(handle="h1", data=b"wait, one more thing")
    d._step_session_start("s-1", SimpleNamespace(now=2.0, source=again))
    path = d._sessions_path
    session_store.save_sessions(d._session_states, path)
    d._session_states = session_store.load_sessions(path)
    await _look(d)
    await _look(d)
    assert done.closed == [] and done.there()
    assert done.said() == [("kept", "typed")], "said once"
    # He closes it himself: then the card goes too.
    d._pty.term = None
    d._cat.clear()
    done.release()
    await _look(d)
    assert not done.there()


@pytest.mark.asyncio
async def test_keys_before_the_session_is_known_count(done):
    d = done.d
    d._session_states.clear()
    d._pty.term.session_id = ""
    d.note_person_typed(handle="h1", data=b"x")
    d._pty.term.session_id = "s-1"
    d._step_session_start("s-1", SimpleNamespace(now=1.0, source="startup"))
    await _look(d)
    assert d._session_states["s-1"]["person_typed_at"] and done.closed == []


@pytest.mark.asyncio
async def test_a_session_not_watched_from_its_start_stays(done):
    done.d._session_states["s-1"].pop("typing_watched")
    await _look(done.d)
    assert done.closed == [] and done.said() == [("kept", "unknown_typing")]


@pytest.mark.asyncio
async def test_a_moved_mouse_is_not_typing(done):
    for report in (b"\x1b[<0;10;5M", b"\x1b[I", b"\x1b[A"):
        done.d.note_person_typed(handle="h1", data=report)
    await _look(done.d)
    assert done.closed == ["s-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    lambda w: w.d._cat.update({"s-1": "running"}),
    lambda w: w.d._cat.update({"s-1": "waiting"}),
    lambda w: w.d._pending_questions.update({"s-1": {"q": 1}}),
    lambda w: setattr(w.d, "_prompts_by_session", lambda: {"s-1": {}}),
    lambda w: setattr(w.d, "_panel_focused_sessions", lambda: {"s-1"}),
    lambda w: w.d.lead_watch("h1", 1),
    lambda w: setattr(w.d, "board_close_terminal_enabled", False),
    lambda w: setattr(w.d._pty, "connected", False),
])
async def test_what_keeps_the_terminal_open(done, change):
    change(done)
    await _look(done.d)
    assert done.closed == [] and done.there()


@pytest.mark.asyncio
async def test_a_refused_close_is_tried_three_times(done, monkeypatch):
    tries: list = []

    async def refuse(sid, check_stopped=True):
        tries.append(sid)
        return False, "no pid"
    monkeypatch.setattr(done.d, "_close_session_terminal", refuse)
    for _ in range(5):
        await _look(done.d)
    assert len(tries) == 3 and done.there()


@pytest.mark.asyncio
async def test_no_card_goes_while_its_report_is_not_home(done):
    d = done.d
    d._pty.term = None
    d._cat.clear()
    # The release kept the folder: its copy differs from the main one.
    done.sql("link_state = 'ended'")
    _put(done.root)
    await _look(d)
    assert done.there() and os.path.isdir(done.side)
    # The folder is gone and nothing came home.
    shutil.rmtree(done.side)
    shutil.rmtree(os.path.join(done.root, "scout"))
    done.sql("worktree_path = ''")
    await _look(d)
    assert done.there() and done.said() == [("kept", "report_missing")]
    # Half a list is not a list.
    _put(done.root)
    path = os.path.join(done.root, "scout", FOLDER, "findings.json")
    with open(path) as f:
        half = json.load(f)
    half["ideas"].append({"id": "Not An Id"})
    with open(path, "w") as f:
        json.dump(half, f)
    await _look(d)
    assert done.there() and done.said()[-1] == ("kept", "findings_invalid")


@pytest.mark.asyncio
async def test_other_finished_cards_are_not_touched(done):
    d, store = done.d, done.store
    done.release()
    d._pty.term = None
    for words in ("report_path = ''", "prompt = 'Look into the cache'",
                  "column_name = 'in_progress'", "root = '/elsewhere'"):
        kept = dict(store._conn.execute(
            "SELECT report_path, prompt, column_name, root FROM cards"
            " WHERE id = ?", (done.cid,)).fetchone())
        done.sql(words)
        await _look(d)
        assert done.there(), words
        done.sql("report_path = ?, prompt = ?, column_name = ?, root = ?",
                 *kept.values())
    await _look(d)
    assert not done.there()


@pytest.mark.asyncio
async def test_a_restart_between_the_close_and_the_clear_finishes_it(
        done, monkeypatch):
    await _look(done.d)
    assert done.closed == ["s-1"]
    done.release()
    d = BobDaemon(sessions_path=done.d._sessions_path)
    ready(d, monkeypatch)
    d._board, d._pty.term, d._cat = done.store, None, {}
    await _look(d)
    assert not done.there()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    "column_name = 'in_progress'", "session_id = 's-2'", "done_at = 1.0",
    "link_state = 'live'", "manual_steps = 'look'", "worktree_path = '/x'",
    "decision_question = 'A or B?'", "dispatch_error = 'no'",
    "report_path = ''", "attachments = 'abc/p.png'",
    # What the person edits between the judgement and the delete.
    {"title": "mine"}, {"prompt": "my notes"},
    {"attachments": "abcd1234/p.png"}])
async def test_a_card_changed_before_the_delete_stays(done, change):
    done.release()
    card = done.store.get(done.cid)
    if isinstance(change, dict):
        assert done.store.update(done.cid, change)[1] == "updated"
    else:
        done.sql(change)
    ok, why = done.store.clear_scouted(
        done.cid, card["session_id"], card["done_at"], card["report_path"],
        card["revision"])
    assert not ok and why and done.there()
    # And the pass hands over the card it judged, never a fresh reading.
    await done.d._clear_scouting(card)
    assert done.there()


@pytest.mark.asyncio
@pytest.mark.parametrize("wrote", [
    lambda s, c: s.add_message(c, "user", "thank you"),
    lambda s, c: s._conn.execute(
        "UPDATE cards SET attachments = 'abc/p.png' WHERE id = ?", (c,)),
])
async def test_what_the_person_put_on_the_card_keeps_it(done, wrote):
    done.release()
    done.d._pty.term = None
    wrote(done.store, done.cid)
    done.store._conn.commit()
    await _look(done.d)
    assert done.there() and done.said() == [("kept", "person_words")]


@pytest.mark.asyncio
async def test_a_card_that_waits_on_it_or_a_lead_keeps_it(done):
    d = done.d
    done.release()
    d._pty.term = None
    other, _ = done.store.create({"title": "o", "prompt": "p",
                                  "root": done.root, "project": "proj",
                                  "blocked_by": done.cid})
    await _look(d)
    assert done.said() == [("kept", "dependency")]
    done.store._conn.execute("DELETE FROM cards WHERE id = ?", (other["id"],))
    done.store._conn.commit()
    d._chief_state().setdefault("coordinating", {})[done.cid] = {
        "tab": "main", "at": time.time()}
    await _look(d)
    assert done.said()[-1] == ("kept", "coordinated") and done.there()
    d._chief_state()["coordinating"][done.cid]["at"] = 1.0
    await _look(d)
    assert not done.there(), "an old record holds nothing"


@pytest.mark.asyncio
async def test_an_ideas_dead_report_link_is_mended_without_a_revision(done):
    d, store = done.d, done.store
    notes = f"From report: {done.side}/scout/{FOLDER}/report.md\nidea"
    made = [store.create({"title": n, "prompt": notes, "root": done.root,
                          "project": "proj"})[0]["id"] for n in ("a", "b")]
    store._conn.execute("UPDATE cards SET column_name = 'done' WHERE id = ?",
                        (made[1],))
    store._conn.commit()
    was = store.get(made[0])
    done.release()
    d._pty.term = None
    await _look(d)
    home = os.path.realpath(os.path.join(done.root, "scout", FOLDER, "report.md"))
    now = store.get(made[0])
    assert now["prompt"] == f"From report: {home}\nidea"
    assert (now["revision"], now["updated_at"]) == (
        was["revision"], was["updated_at"])
    assert store.get(made[1])["prompt"] == notes
    assert not done.there()


@pytest.mark.asyncio
async def test_an_idea_being_planned_from_the_folder_holds_it(done):
    notes = f"From report: {done.side}/scout/{FOLDER}/report.md\nidea"
    cid = done.store.create({"title": "a", "prompt": notes, "root": done.root,
                             "project": "proj"})[0]["id"]
    done.store._conn.execute(
        "UPDATE cards SET refine_state = 'live' WHERE id = ?", (cid,))
    done.store._conn.commit()
    await _look(done.d)
    assert done.closed == []


@pytest.mark.asyncio
async def test_the_scout_agent_still_hears_of_a_reading_whose_card_is_gone(
        done, monkeypatch):
    d = done.d
    said: list = []
    monkeypatch.setattr(d, "_scout_say", said.append)

    async def kept():
        return None
    monkeypatch.setattr(d, "_scout_save", kept)
    with open(GOOD) as f:
        url = json.load(f)["source"]["url"]
    reads = d._scout_state()["reads"]
    reads[done.cid] = {"url": url, "at": 1.0}
    await d._scout_reads_done()
    home = os.path.join(os.path.realpath(done.root), "scout", FOLDER, "report.md")
    assert f"(later {home})" in said[0], "where it is, and where it goes"
    for name in ("2026-12-27-a b", "2026-12-27-\x1b[2J", "2026-12-27-x\rrun"):
        words = d._scout_report_words(done.root, {
            "report_path": f"{done.root}/scout/{name}/report.md"})
        assert name[10:] not in words and "2026-12-27" in words
    done.release()
    d._pty.term = None
    await _look(d)
    assert not done.there()
    reads[done.cid] = {"url": url, "at": 1.0}
    await d._scout_reads_done()
    assert home in said[1] and "later" not in said[1]


@pytest.mark.asyncio
async def test_a_pass_is_one_at_a_time_and_not_on_every_push(done):
    d = done.d
    gate = asyncio.Event()
    runs: list = []

    async def slow(ids):
        runs.append(ids)
        await gate.wait()
    d._tidy_scoutings = slow
    d._consider_scoutings_done(d._board.cards())
    await d._flush_scoutings_done()
    await d._flush_scoutings_done()
    gate.set()
    await d._scouting_tidy_task
    await d._flush_scoutings_done()
    assert runs == [[done.cid]]
