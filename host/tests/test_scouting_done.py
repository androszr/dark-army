"""A finished scouting card leaves Done by itself (docs/scouting.md)."""

import pytest

from dark_army_daemon import scouting

from tests.test_scouting import env  # noqa: F401 — fixture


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
