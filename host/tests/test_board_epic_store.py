"""Epics in board.db: migration, rings, the person verbs, the helper's writer."""

import sqlite3

import pytest

from dark_army_daemon import board, board_epic_store
from dark_army_daemon.board import BoardStore, SINGLE_WRITER, REVISED_COLUMNS

_WRITABLE = BoardStore._WRITABLE
from dark_army_daemon.api_server import ApiServer


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "proj"
    r.mkdir()
    return str(r)


def _card(store, root, title="t", column="prep", **kw):
    fields = {"title": title, "project": "p", "root": root,
              "column_name": column}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


def _epic(store, root, title="E", by="person", ids=()):
    epic, detail = store.create_epic(root, "p", title, by, list(ids))
    assert epic is not None, detail
    return epic


def test_a_fresh_file_has_the_columns_and_the_table(store):
    cols = {r[1] for r in store._conn.execute("PRAGMA table_info(cards)")}
    assert {"epic_id", "epic_rank", "epic_pinned"} <= cols
    tables = {r[0] for r in store._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "epics" in tables
    assert board.SCHEMA_VERSION == 36


def test_a_v35_file_migrates_and_a_v35_insert_still_lands(tmp_path):
    path = tmp_path / "board.db"
    s = BoardStore(path)
    s.connect()
    s.close()
    conn = sqlite3.connect(path)
    for col in ("epic_id", "epic_rank", "epic_pinned"):
        conn.execute(f"ALTER TABLE cards DROP COLUMN {col}")
    conn.execute("DROP TABLE epics")
    conn.execute("UPDATE schema_meta SET value='35' WHERE key='version'")
    conn.commit()
    conn.close()
    s = BoardStore(path)
    s.connect()
    try:
        cols = {r[1] for r in s._conn.execute("PRAGMA table_info(cards)")}
        assert {"epic_id", "epic_rank", "epic_pinned"} <= cols
        assert s._conn.execute("SELECT COUNT(*) FROM epics").fetchone()[0] == 0
        assert s._conn.execute(
            "SELECT value FROM schema_meta WHERE key='version'"
        ).fetchone()[0] == "36"
        # What a v35 build writes: an INSERT with no epic columns.
        s._conn.execute("INSERT INTO cards(id, project, title, column_name,"
                        " created_at, updated_at)"
                        " VALUES ('old', 'p', 'x', 'prep', 1, 1)")
        assert s.get("old")["epic_id"] == ""
    finally:
        s.close()


def test_create_and_alter_spellings_match():
    for col in ("epic_id", "epic_rank", "epic_pinned"):
        spelled = f"{col} TEXT NOT NULL DEFAULT ''"
        assert board._SCHEMA.count(spelled) == 1
        assert (col, "TEXT NOT NULL DEFAULT ''") in board.BoardStore._ADDED_COLUMNS["cards"]


def test_rings_epic_columns_are_single_writer_only():
    for col in ("epic_id", "epic_rank", "epic_pinned"):
        assert SINGLE_WRITER[col] == "set_card_epic"
        assert col not in _WRITABLE
        assert col not in REVISED_COLUMNS
        assert col not in ApiServer._BOARD_FIELDS
    assert hasattr(BoardStore, "set_card_epic")


def test_create_epic_pins_its_cards_in_order(store, root):
    a, b = _card(store, root, "a"), _card(store, root, "b")
    epic = _epic(store, root, "Login  flow", ids=[b["id"], a["id"]])
    assert epic["title"] == "Login flow" and epic["made_by"] == "person"
    members = store.epic_members(epic["id"])
    assert [m["id"] for m in members] == [b["id"], a["id"]]
    assert all(m["epic_pinned"] == "1" for m in members)


def test_create_epic_refuses_done_other_root_empty_title_and_the_cap(
        store, root, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    done = _card(store, root, "d", column="done")
    elsewhere = _card(store, str(other), "e")
    assert store.create_epic(root, "p", "x", "person", [done["id"]])[0] is None
    assert store.create_epic(root, "p", "x", "person", [elsewhere["id"]])[0] is None
    assert store.create_epic(root, "p", "   ", "person")[0] is None
    for n in range(board_epic_store.MAX_EPICS_PER_ROOT):
        _epic(store, root, f"e{n}")
    epic, detail = store.create_epic(root, "p", "one more", "person")
    assert epic is None and "at most" in detail


def test_rename_marks_it_the_persons(store, root):
    epic = _epic(store, root, "Auto", by="daemon")
    assert epic["made_by"] == "daemon"
    renamed, _ = store.rename_epic(epic["id"], "Mine")
    assert renamed["title"] == "Mine" and renamed["made_by"] == "person"
    assert store.rename_epic("nope", "x")[0] is None


def test_delete_leaves_members_loose_and_pinned(store, root):
    a, b = _card(store, root, "a"), _card(store, root, "b")
    epic = _epic(store, root, ids=[a["id"], b["id"]])
    ok, _ = store.delete_epic(epic["id"])
    assert ok and store.epics(root) == []
    for cid in (a["id"], b["id"]):
        row = store.get(cid)
        assert row["epic_id"] == "" and row["epic_pinned"] == "1"


def test_set_card_epic_renumbers_and_inserts_before(store, root):
    a, b, c = (_card(store, root, n) for n in "abc")
    epic = _epic(store, root, ids=[a["id"], b["id"]])
    store.set_card_epic(c["id"], epic["id"], before=a["id"])
    order = [m["id"] for m in store.epic_members(epic["id"])]
    assert order == [c["id"], a["id"], b["id"]]
    assert [store.get(i)["epic_rank"] for i in order] == ["1", "2", "3"]
    store.set_card_epic(c["id"], "")
    assert store.get(c["id"])["epic_id"] == ""
    assert store.get(c["id"])["epic_pinned"] == "1"
    assert [store.get(i)["epic_rank"] for i in (a["id"], b["id"])] == ["1", "2"]


def test_set_card_epic_refuses_done_other_root_unknown_epic_and_non_person(
        store, root, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    epic = _epic(store, root)
    done = _card(store, root, column="done")
    foreign = _card(store, str(other))
    assert store.set_card_epic(done["id"], epic["id"])[0] is None
    assert store.set_card_epic(foreign["id"], epic["id"])[0] is None
    ok = _card(store, root)
    assert store.set_card_epic(ok["id"], "nope")[0] is None
    assert store.set_card_epic(ok["id"], epic["id"], by="daemon")[0] is None
    assert store.set_card_epic("nope", epic["id"])[0] is None


def _snapshot_of(store, ids):
    return {i: {k: store.get(i)[k] for k in
                ("revision", "column_name", "position", "dispatch_error")}
            for i in ids}


def test_apply_regroup_groups_and_never_touches_other_columns(store, root):
    a, b, c = (_card(store, root, n) for n in "abc")
    before = _snapshot_of(store, [a["id"], b["id"], c["id"]])
    res = store.apply_epic_regroup(root, "p", [
        {"epic": "", "title": "Grouped", "cards": [b["id"], a["id"]]}],
        [a["id"], b["id"], c["id"]])
    assert res["made"] == 1 and res["moved"] == 2
    epics = store.epics(root)
    assert len(epics) == 1 and epics[0]["made_by"] == "daemon"
    assert [m["id"] for m in store.epic_members(epics[0]["id"])] == [b["id"], a["id"]]
    assert _snapshot_of(store, [a["id"], b["id"], c["id"]]) == before
    assert store.get(a["id"])["epic_pinned"] == ""


def test_apply_regroup_leaves_pinned_batch_marked_and_in_progress_cards(store, root):
    pinned = _card(store, root, "pinned")
    epic = _epic(store, root, "Mine")
    store.set_card_epic(pinned["id"], epic["id"])
    pinned_out = _card(store, root, "out")
    store.set_card_epic(pinned_out["id"], epic["id"])
    store.set_card_epic(pinned_out["id"], "")
    waiting = _card(store, root, "waiting", column="backlog")
    store.update(waiting["id"], {"batch_id": "tok", "batch_rank": "2"}, bump=False)
    running = _card(store, root, "running", column="in_progress")
    free = _card(store, root, "free")
    ids = [pinned["id"], pinned_out["id"], waiting["id"], running["id"], free["id"]]
    before = {i: dict(store.get(i)) for i in ids}
    store.apply_epic_regroup(root, "p", [
        {"epic": "", "title": "New", "cards": ids}], ids)
    for i in ids[:4]:
        row = store.get(i)
        assert (row["epic_id"], row["epic_rank"]) == (
            before[i]["epic_id"], before[i]["epic_rank"]), i
    assert store.get(free["id"])["epic_id"] != ""


def test_apply_regroup_frees_unproposed_and_prunes_emptied_daemon_epics_only(
        store, root):
    a, b = _card(store, root, "a"), _card(store, root, "b")
    store.apply_epic_regroup(root, "p", [
        {"epic": "", "title": "Auto", "cards": [a["id"], b["id"]]}],
        [a["id"], b["id"]])
    auto = store.epics(root)[0]
    keep = _epic(store, root, "Person epic")
    store.apply_epic_regroup(root, "p", [], [a["id"], b["id"]])
    assert store.get(a["id"])["epic_id"] == ""
    ids = {e["id"] for e in store.epics(root)}
    assert auto["id"] not in ids and keep["id"] in ids


def test_apply_regroup_renames_only_daemon_epics(store, root):
    a, b, c, d = (_card(store, root, n) for n in "abcd")
    mine = _epic(store, root, "Mine")
    auto = _epic(store, root, "Auto", by="daemon")
    store.apply_epic_regroup(root, "p", [
        {"epic": mine["id"], "title": "Hijack", "cards": [a["id"], b["id"]]},
        {"epic": auto["id"], "title": "Better", "cards": [c["id"], d["id"]]}],
        [a["id"], b["id"], c["id"], d["id"]])
    titles = {e["id"]: e["title"] for e in store.epics(root)}
    assert titles[mine["id"]] == "Mine" and titles[auto["id"]] == "Better"


def test_a_card_pinned_while_the_helper_ran_stays_put(store, root):
    """The guard rides each UPDATE's WHERE, not an earlier read."""
    a, b = _card(store, root, "a"), _card(store, root, "b")
    epic = _epic(store, root, "Held")
    store.set_card_epic(a["id"], epic["id"])      # a person, mid-run
    store.apply_epic_regroup(root, "p", [
        {"epic": "", "title": "Auto", "cards": [a["id"], b["id"]]}],
        [a["id"], b["id"]])
    assert store.get(a["id"])["epic_id"] == epic["id"]
