# host/tests/test_offsite.py
"""The off-machine copy (`offsite.py`, docs/backups.md, *The off-machine
copy*), against a fake server."""

import base64
import gzip
import json
import re
import sqlite3

import pytest

from dark_army_daemon import offsite, paths
from dark_army_daemon.board import BoardStore


class FakeServer:
    """Just enough of the SQL the module sends, kept in dicts."""

    def __init__(self):
        self.cards = {}
        self.files = {}
        self.snapshots = {}
        self.chunks = {}
        self.calls = []

    def query(self, sql, params=()):
        self.calls.append(sql)
        s = " ".join(sql.split())
        if s.startswith(("CREATE", "VACUUM")):
            return []
        if s.startswith("SELECT 1"):
            return [{"ok": 1}]
        if s.startswith("INSERT INTO da_cards"):
            for r in json.loads(params[0]):
                self.cards[r["id"]] = dict(r, deleted=False)
            return []
        if s.startswith("UPDATE da_cards SET deleted_at"):
            for cid in json.loads(params[0]):
                self.cards[cid]["deleted"] = True
            return []
        if s.startswith("INSERT INTO da_files"):
            for r in json.loads(params[0]):
                self.files[(r["root"], r["path"], r["sha256"])] = r
            return []
        if s.startswith("INSERT INTO da_snapshots"):
            sid = len(self.snapshots) + 1
            self.snapshots[sid] = {"id": sid, "day": params[0],
                                   "sha256": params[5], "chunks": params[6],
                                   "complete": False}
            return [{"id": sid}]
        if s.startswith("INSERT INTO da_snapshot_chunks"):
            self.chunks[(params[0], params[1])] = params[2]
            return []
        if s.startswith("UPDATE da_snapshots SET complete"):
            self.snapshots[params[0]]["complete"] = True
            return []
        if s.startswith("DELETE FROM da_snapshots"):
            return []
        if s.startswith("SELECT * FROM da_snapshots"):
            done = [v for v in self.snapshots.values() if v["complete"]]
            return done[-1:] if done else []
        if s.startswith("SELECT encode(data"):
            return [{"b": self.chunks[(params[0], params[1])]}]
        if s.startswith("SELECT id, data FROM da_cards"):
            return [{"id": k, "data": v["data"]}
                    for k, v in self.cards.items() if not v["deleted"]]
        if s.startswith("SELECT encode(content"):
            hits = [r for (root, path, _), r in self.files.items()
                    if root == params[0] and path == params[1]]
            return [{"b": hits[-1]["content"]}] if hits else []
        raise AssertionError("unexpected SQL: " + s[:80])

    def transaction(self, statements):
        return [self.query(q, p) for q, p in statements]


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setattr(paths, "STATE_DIR", state)
    monkeypatch.setattr(paths, "BOARD_PATH", state / "board.db")
    monkeypatch.setattr(paths, "PREFS_PATH", state / "preferences.json")
    monkeypatch.setattr(paths, "ENROLLMENT_PATH", state / "enrollment.json")
    monkeypatch.setattr(paths, "OFFSITE_ENV_PATH", state / "offsite.env")
    monkeypatch.setattr(paths, "OFFSITE_STATE_PATH",
                        state / "offsite-state.json")
    server = FakeServer()
    monkeypatch.setattr(offsite.Neon, "query",
                        lambda self, sql, params=(): server.query(sql, params))
    monkeypatch.setattr(offsite.Neon, "transaction",
                        lambda self, st: server.transaction(st))
    project = tmp_path / "proj"
    (project / "plans").mkdir(parents=True)
    (project / "plans" / "a.md").write_text("# plan a\n")
    (project / "plans" / "art.png").write_bytes(b"\x89PNG" + b"0" * 100)
    (project / "plans" / ".env").write_text("SECRET=1\n")
    store = BoardStore(state / "board.db")
    store.connect()
    card, detail = store.create({"title": "first", "project": "proj",
                                 "root": str(project)})
    assert card is not None, detail
    store.close()
    return {"state": state, "server": server, "project": project,
            "card": card}


def _remote(env, url="postgresql://u:p@ep-x.neon.tech/db?sslmode=require"):
    (env["state"] / "offsite.env").write_text(f'DATABASE_URL="{url}"\n')
    (env["state"] / "preferences.json").write_text(
        json.dumps({"board_source": "remote"}))


def test_off_unless_remote_is_chosen(env):
    assert offsite.sync() == offsite.OFF
    (env["state"] / "offsite.env").write_text('DATABASE_URL="postgresql://u:p@h/d"\n')
    assert offsite.sync() == offsite.OFF  # configured, but the source is local
    assert env["server"].calls == []


def test_sync_sends_cards_and_text_plans_only(env):
    _remote(env)
    assert offsite.sync(today="2026-12-24") == offsite.SYNCED
    server = env["server"]
    assert env["card"]["id"] in server.cards
    sent = {path for (_r, path, _s) in server.files}
    assert sent == {"plans/a.md"}  # no picture, no .env
    assert [s["complete"] for s in server.snapshots.values()] == [True]
    assert oct((env["state"] / "offsite-state.json").stat().st_mode & 0o777) \
        == "0o600"


def test_second_pass_sends_only_changes(env):
    _remote(env)
    offsite.sync(today="2026-12-24")
    env["server"].calls.clear()
    assert offsite.sync(today="2026-12-24") == offsite.SYNCED
    assert not any("INSERT" in c for c in env["server"].calls)
    (env["project"] / "plans" / "a.md").write_text("# plan a, changed\n")
    offsite.sync(today="2026-12-24")
    versions = [k for k in env["server"].files if k[1] == "plans/a.md"]
    assert len(versions) == 2  # every version kept


def test_restore_board_and_missing_plan(env):
    _remote(env)
    offsite.sync(today="2026-12-24")
    (env["state"] / "board.db").unlink()
    (env["project"] / "plans" / "a.md").unlink()
    assert offsite.restore_board_if_missing() is True
    conn = sqlite3.connect(str(env["state"] / "board.db"))
    titles = [r[0] for r in conn.execute("SELECT title FROM cards")]
    conn.close()
    assert titles == ["first"]


def test_restore_missing_card_file_never_overwrites(env):
    _remote(env)
    plan = env["project"] / "plans" / "a.md"
    conn = sqlite3.connect(str(env["state"] / "board.db"))
    conn.execute("UPDATE cards SET plan_path = ?", (str(plan),))
    conn.commit()
    conn.close()
    offsite.sync(today="2026-12-24")
    plan.unlink()
    db = offsite.Neon("postgresql://u:p@ep-x.neon.tech/db")
    cards = offsite.read_cards(env["state"] / "board.db")
    assert offsite.restore_missing_files(db, cards) == 1
    assert plan.read_text() == "# plan a\n"
    plan.write_text("local edit\n")
    assert offsite.restore_missing_files(db, cards) == 0
    assert plan.read_text() == "local edit\n"


def test_configure_checks_and_keeps_url_out_of_preferences(env):
    saved = {}
    ok, words = offsite.configure("remote", "not a url",
                                  save_pref=lambda s: saved.update(s=s) or True)
    assert not ok and "Postgres" in words and not saved
    url = "postgresql://u:p@ep-x.neon.tech/db?sslmode=require"
    ok, _ = offsite.configure("remote", url,
                              save_pref=lambda s: saved.update(s=s) or True)
    assert ok and saved == {"s": "remote"}
    cfg = env["state"] / "offsite.env"
    assert url in cfg.read_text()
    assert oct(cfg.stat().st_mode & 0o777) == "0o600"
    assert "DATABASE_URL" not in json.dumps(offsite.status())


def test_status_never_carries_the_url(env):
    _remote(env)
    st = offsite.status()
    assert st["source"] == "remote" and st["configured"] is True
    assert "neon.tech" not in json.dumps(st)


def test_snapshot_drops_bulky_timing_tables(env, tmp_path):
    gz, raw, _v = offsite.make_slim(env["state"] / "board.db", tmp_path)
    out = tmp_path / "check.db"
    out.write_bytes(gzip.decompress(gz))
    conn = sqlite3.connect(str(out))
    assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    conn.close()


def test_once_a_day_after_the_night_mark(env, monkeypatch):
    import time as _t
    assert offsite.due() is False  # local: never due
    _remote(env)
    assert offsite.due() is True   # never copied
    offsite.sync(today="2026-12-24")
    assert offsite.due() is False  # copied since last night
    st = json.loads((env["state"] / "offsite-state.json").read_text())
    st["last_ok"] = offsite.last_night() - 60  # before last night's mark
    (env["state"] / "offsite-state.json").write_text(json.dumps(st))
    assert offsite.due() is True
    mark = offsite.last_night()
    assert _t.localtime(mark).tm_hour == offsite.NIGHT_HOUR
    assert mark <= _t.time() < mark + 86400 + 3600


def test_another_database_is_sent_everything(env, monkeypatch):
    _remote(env)
    assert offsite.sync(today="2026-12-24") == offsite.SYNCED
    first, second = env["server"], FakeServer()
    monkeypatch.setattr(offsite.Neon, "query",
                        lambda self, sql, params=(): second.query(sql, params))
    monkeypatch.setattr(offsite.Neon, "transaction",
                        lambda self, st: second.transaction(st))
    _remote(env, "postgresql://u:p@ep-y.neon.tech/db")
    assert offsite.due() is True
    assert offsite.sync(today="2026-12-24") == offsite.SYNCED
    assert any("CREATE TABLE" in c for c in second.calls)
    assert set(second.cards) == set(first.cards)
    assert set(second.files) == set(first.files)
    assert second.snapshots[1]["complete"]


def test_a_new_password_is_still_the_same_database(env):
    _remote(env)
    offsite.sync(today="2026-12-24")
    _remote(env, "postgresql://u:other@ep-x.neon.tech/db?sslmode=require")
    assert offsite.due() is False


def test_a_failed_restore_spoils_nothing_and_is_tried_again(env, monkeypatch):
    _remote(env)
    offsite.sync(today="2026-12-24")
    server, board = env["server"], env["state"] / "board.db"
    for name in ("board.db", "board.db-wal", "board.db-shm"):
        (env["state"] / name).unlink(missing_ok=True)

    def offline(self, sql, params=()):
        raise OSError("offline")
    with monkeypatch.context() as m:
        m.setattr(offsite.Neon, "query", offline)
        assert offsite.restore_board_if_missing() is False
    # The daemon opens an empty board, and the next pass is online.
    store = BoardStore(board)
    store.connect()
    store.close()
    assert offsite.sync(today="2026-12-25") == offsite.SYNCED
    assert not any(c["deleted"] for c in server.cards.values())
    assert len(server.snapshots) == 1
    # The next start puts the board back, and passes are ordinary again.
    assert offsite.restore_board_if_missing() is True
    assert env["card"]["id"] in offsite.read_cards(board)
    assert offsite.sync(today="2026-12-26") == offsite.SYNCED
    assert len(server.snapshots) == 2


def test_an_owed_restore_keeps_cards_made_since(env):
    _remote(env)
    offsite.sync(today="2026-12-24")
    offsite._set_restore_owed(True)
    board = env["state"] / "board.db"
    board.unlink()
    store = BoardStore(board)
    store.connect()
    new, detail = store.create({"title": "made since", "project": "proj",
                                "root": str(env["project"])})
    assert new is not None, detail
    store.close()
    assert offsite.restore_board_if_missing() is True
    assert set(offsite.read_cards(board)) == {env["card"]["id"], new["id"]}
    assert not offsite._load_state().get("restore_owed")


def test_an_empty_database_owes_no_restore(env):
    _remote(env)
    (env["state"] / "board.db").unlink()
    assert offsite.restore_board_if_missing() is False
    assert not offsite._load_state().get("restore_owed")
