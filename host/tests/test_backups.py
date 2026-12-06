"""The board's daily copy and its restore (`backups.py`, `docs/backups.md`).

Every case runs on `tmp_path` through the module's path seams against a real
`BoardStore`, so the round trip is the real file format, not a fake."""

import asyncio
import gzip
import inspect
import json
import os
import sqlite3
import threading
import time

import pytest
from filelock import FileLock

from dark_army_daemon import backups, paths
from dark_army_daemon.board import SCHEMA_VERSION, BoardStore


DAY = "2026-12-06"


@pytest.fixture
def where(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    return {
        "board_path": state / "board.db",
        "prefs_path": state / "preferences.json",
        "backups_dir": state / "backups",
        "lock_path": state / "daemon.lock",
    }


@pytest.fixture
def store(where):
    s = BoardStore(where["board_path"])
    s.connect()
    try:
        yield s
    finally:
        s.close()


def _card(store, title):
    card, detail = store.create(
        {"title": title, "project": "bob", "root": "/tmp/bob"})
    assert card is not None, detail
    return card


def _titles(store):
    return {c["title"] for c in store.cards()}


def _take(where, day=DAY, **kw):
    return backups.take_daily(board_path=where["board_path"],
                              prefs_path=where["prefs_path"],
                              backups_dir=where["backups_dir"], today=day, **kw)


def _restore(where, day=DAY, **kw):
    return backups.restore(day, board_path=where["board_path"],
                           prefs_path=where["prefs_path"],
                           backups_dir=where["backups_dir"],
                           lock_path=where["lock_path"], **kw)


def _counts(path):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%'")]
        return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                for t in tables}
    finally:
        conn.close()


def _days(backups_dir):
    return sorted(p.name for p in backups_dir.iterdir()
                  if backups.DAY_NAME.fullmatch(p.name))


def _mode(path):
    return os.stat(path).st_mode & 0o777


# ── the round trip ─────────────────────────────────────────────────────────


def test_a_backup_restores_and_the_board_opens_with_the_cards_it_had(where, store):
    _card(store, "A")
    assert _take(where) == "taken"
    _card(store, "B")
    assert _titles(store) == {"A", "B"}
    store.close()

    outcome = _restore(where)
    assert outcome.ok, outcome.message

    reopened = BoardStore(where["board_path"])
    reopened.connect()
    try:
        assert _titles(reopened) == {"A"}
    finally:
        reopened.close()


def test_every_table_comes_back_with_the_rows_it_had_at_backup_time(where, store):
    _card(store, "A")
    _card(store, "A2")
    store.close()
    before = _counts(where["board_path"])
    assert before["cards"] == 2
    assert _take(where) == "taken"

    reopen = BoardStore(where["board_path"])
    reopen.connect()
    _card(reopen, "later")
    reopen.close()

    assert _restore(where).ok
    assert _counts(where["board_path"]) == before


def test_the_restored_file_is_current_schema_and_passes_integrity_check(where, store):
    _card(store, "A")
    assert _take(where) == "taken"
    store.close()
    assert _restore(where).ok
    conn = sqlite3.connect(where["board_path"])
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        version = conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[0]
        assert int(version) == SCHEMA_VERSION
    finally:
        conn.close()


def test_a_backup_is_taken_while_the_store_is_open_and_in_use(where, store):
    _card(store, "before")
    assert _take(where) == "taken"
    _card(store, "after")
    assert _titles(store) == {"before", "after"}
    manifest = json.loads(
        (where["backups_dir"] / DAY / "manifest.json").read_text())
    assert manifest["check"] == "ok"
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["board_bytes"] > 0
    with gzip.open(where["backups_dir"] / DAY / "board.db.gz") as gz:
        assert gz.read(16) == b"SQLite format 3\x00"


def test_a_second_backup_on_the_same_day_is_a_no_op(where, store):
    _card(store, "A")
    assert _take(where) == "taken"
    day_dir = where["backups_dir"] / DAY
    stamp = {p.name: p.stat().st_mtime_ns for p in day_dir.iterdir()}
    assert _take(where) == "exists"
    assert {p.name: p.stat().st_mtime_ns for p in day_dir.iterdir()} == stamp
    assert _days(where["backups_dir"]) == [DAY]


def test_no_board_file_is_skipped_and_writes_nothing(where):
    assert _take(where) == "skipped"
    assert not where["backups_dir"].exists()


# ── retention ──────────────────────────────────────────────────────────────


def _eight_days():
    return [f"2026-11-{d:02d}" for d in range(20, 28)]


def test_eight_days_taken_leave_the_newest_seven(where, store):
    _card(store, "A")
    for day in _eight_days():
        assert _take(where, day) == "taken"
        backups.prune(where["backups_dir"], backups.BACKUP_KEEP_DAYS)
    assert _days(where["backups_dir"]) == _eight_days()[1:]


def test_a_copy_that_fails_its_check_touches_nothing_older(where, store, monkeypatch):
    _card(store, "A")
    for day in _eight_days()[:7]:
        assert _take(where, day) == "taken"
    before = {d: (where["backups_dir"] / d / "board.db.gz").read_bytes()
              for d in _days(where["backups_dir"])}

    monkeypatch.setattr(backups, "_quick_check", lambda conn: "*** page 2 bad")
    assert _take(where, "2026-11-27") == "failed"

    assert _days(where["backups_dir"]) == sorted(before)
    assert {d: (where["backups_dir"] / d / "board.db.gz").read_bytes()
            for d in before} == before
    assert not list(where["backups_dir"].glob("*.partial"))


def test_prune_never_touches_a_symlink_or_a_foreign_name(where, store, tmp_path):
    _card(store, "A")
    for day in _eight_days():
        assert _take(where, day) == "taken"
    bdir = where["backups_dir"]
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep")
    (bdir / "2026-01-01").symlink_to(victim)
    (bdir / "notes").mkdir()
    (bdir / "2026-01-02-extra").mkdir()
    (bdir / "before-restore-x").mkdir()

    removed = backups.prune(bdir, 7)

    assert removed == ["2026-11-20"]
    assert (bdir / "2026-01-01").is_symlink()
    assert (victim / "keep.txt").read_text() == "keep"
    for name in ("notes", "2026-01-02-extra", "before-restore-x"):
        assert (bdir / name).is_dir()


def test_prune_sweeps_a_stale_partial_and_keeps_two_before_restore_folders(where):
    bdir = where["backups_dir"]
    bdir.mkdir()
    fresh = bdir / "2026-12-06.partial"
    stale = bdir / "2026-12-05.partial"
    fresh.mkdir()
    stale.mkdir()
    old = time.time() - 2 * backups.STALE_PARTIAL_SECONDS
    os.utime(stale, (old, old))
    for stamp in ("20261201T010101", "20261202T010101", "20261203T010101"):
        (bdir / f"before-restore-{stamp}").mkdir()

    removed = backups.prune(bdir, 7)

    assert sorted(removed) == ["2026-12-05.partial",
                               "before-restore-20261201T010101"]
    assert fresh.is_dir()
    assert backups.list_backups(bdir) == []


# ── privacy ────────────────────────────────────────────────────────────────


def test_the_folders_are_0700_and_the_files_0600(where, store):
    _card(store, "A")
    where["prefs_path"].write_text(json.dumps({"notification_sound": False}))
    os.chmod(where["prefs_path"], 0o644)
    assert _take(where) == "taken"
    day_dir = where["backups_dir"] / DAY
    assert _mode(where["backups_dir"]) == 0o700
    assert _mode(day_dir) == 0o700
    for name in ("board.db.gz", "manifest.json", "preferences.json"):
        assert _mode(day_dir / name) == 0o600, name
    assert sorted(p.name for p in day_dir.iterdir()) == [
        "board.db.gz", "manifest.json", "preferences.json"]


def test_the_backups_folder_sits_in_the_state_folder_and_is_not_a_private_file():
    assert paths.BACKUPS_DIR.parent == paths.STATE_DIR
    assert "backups" not in paths._PRIVATE_FILES


def test_ensure_state_dir_narrows_the_backups_folder(monkeypatch):
    paths.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(paths.BACKUPS_DIR, 0o755)
    monkeypatch.setattr(paths, "_restricted_at", 0.0)
    monkeypatch.setattr(paths.time, "monotonic",
                        lambda: paths._RESTRICT_INTERVAL + 1.0)
    paths.ensure_state_dir()
    assert _mode(paths.BACKUPS_DIR) == 0o700


# ── the restore's guards ───────────────────────────────────────────────────


def test_restore_refuses_while_the_daemon_lock_is_held(where, store):
    _card(store, "A")
    assert _take(where) == "taken"
    _card(store, "B")
    store.close()
    live = where["board_path"].read_bytes()

    held = FileLock(str(where["lock_path"]))
    held.acquire()
    try:
        outcome = _restore(where)
    finally:
        held.release()

    assert outcome.ok is False
    assert outcome.message == backups.RESTORE_WHILE_RUNNING_REFUSAL
    assert where["board_path"].read_bytes() == live
    assert not (where["board_path"].parent / backups.RESTORING_NAME).exists()
    assert not list(where["backups_dir"].glob("before-restore-*"))


def test_restore_refuses_a_tampered_copy_and_a_path_for_a_day(where, store):
    _card(store, "A")
    assert _take(where) == "taken"
    store.close()
    live = where["board_path"].read_bytes()
    gz = where["backups_dir"] / DAY / "board.db.gz"
    gz.write_bytes(gz.read_bytes() + b"x")

    tampered = _restore(where)
    assert tampered.ok is False and "does not match" in tampered.message
    for bad in ("../x", "2026-12-06/../../state", "", "2026-12-6"):
        outcome = _restore(where, bad)
        assert outcome.ok is False and "is not a day" in outcome.message, bad
    assert where["board_path"].read_bytes() == live


def test_restore_moves_a_leftover_wal_aside_with_the_board(where, store):
    _card(store, "A")
    assert _take(where) == "taken"
    store.close()
    wal = where["board_path"].with_name("board.db-wal")
    shm = where["board_path"].with_name("board.db-shm")
    wal.write_bytes(b"stale wal from the replaced file")
    shm.write_bytes(b"stale shm")

    outcome = _restore(where)

    assert outcome.ok, outcome.message
    assert not wal.exists() and not shm.exists()
    assert (outcome.aside / "board.db-wal").read_bytes() == \
        b"stale wal from the replaced file"
    assert (outcome.aside / "board.db").exists()
    assert backups.BEFORE_RESTORE_NAME.fullmatch(outcome.aside.name)
    assert _mode(outcome.aside) == 0o700
    assert _mode(where["board_path"]) == 0o600


def test_preferences_come_back_only_when_asked(where, store):
    _card(store, "A")
    where["prefs_path"].write_text(json.dumps({"notification_sound": True}))
    assert _take(where) == "taken"
    store.close()
    where["prefs_path"].write_text(json.dumps({"notification_sound": False}))

    first = _restore(where, now=1_700_000_000)
    assert first.ok, first.message
    assert json.loads(where["prefs_path"].read_text()) == \
        {"notification_sound": False}

    second = _restore(where, with_preferences=True, now=1_700_000_100)
    assert second.ok, second.message
    assert json.loads(where["prefs_path"].read_text()) == \
        {"notification_sound": True}
    assert _mode(where["prefs_path"]) == 0o600
    assert _mode(second.aside / "preferences.json") == 0o600
    assert json.loads((second.aside / "preferences.json").read_text()) == \
        {"notification_sound": False}


def test_a_restore_keeps_the_live_consent_switches(where, store):
    _card(store, "A")
    where["prefs_path"].write_text(json.dumps(
        {"lan_access": True, "relay_ws": True, "notification_sound": False,
         "board_dispatch": True}))
    assert _take(where) == "taken"
    store.close()
    where["prefs_path"].write_text(json.dumps(
        {"lan_access": False, "notification_sound": True,
         "board_dispatch": True}))

    outcome = _restore(where, with_preferences=True)

    assert outcome.ok, outcome.message
    assert json.loads(where["prefs_path"].read_text()) == {
        "lan_access": False, "notification_sound": False,
        "board_dispatch": True}
    assert "lan_access" in outcome.message
    assert "relay_ws" in outcome.message
    assert "board_dispatch" not in outcome.message
    assert "notification_sound" not in outcome.message


def test_the_consent_keys_are_real_preference_keys():
    from dark_army_menubar.preferences import DEFAULTS
    for key in backups.CONSENT_PREFERENCE_KEYS:
        assert key in DEFAULTS, key


@pytest.mark.parametrize("fails_on, error", [
    (backups.RESTORING_NAME, KeyboardInterrupt),
    ("board.db-shm", OSError),
])
def test_a_failure_mid_swap_puts_the_board_and_its_wal_back(
        where, store, monkeypatch, fails_on, error):
    _card(store, "A")
    assert _take(where) == "taken"
    _card(store, "B")
    store.close()
    board = where["board_path"]
    wal = board.with_name("board.db-wal")
    shm = board.with_name("board.db-shm")
    wal.write_bytes(b"the live board's own wal")
    shm.write_bytes(b"the live board's own shm")
    before = {p.name: p.read_bytes() for p in (board, wal, shm)}

    real_replace = os.replace
    fired = []

    def replace(src, dst, *a, **kw):
        if os.path.basename(str(src)) == fails_on and not fired:
            fired.append(src)
            raise error("killed mid-swap")
        return real_replace(src, dst, *a, **kw)

    monkeypatch.setattr(backups.os, "replace", replace)
    if error is KeyboardInterrupt:
        with pytest.raises(KeyboardInterrupt):
            _restore(where)
    else:
        outcome = _restore(where)
        assert outcome.ok is False and "Nothing was changed" in outcome.message
    monkeypatch.setattr(backups.os, "replace", real_replace)

    assert fired
    assert {p.name: p.read_bytes() for p in (board, wal, shm)} == before
    assert not (board.parent / backups.RESTORING_NAME).exists()
    assert not list(where["backups_dir"].glob("before-restore-*"))
    lock = FileLock(str(where["lock_path"]))
    lock.acquire(blocking=False)
    lock.release()


def test_a_second_take_while_one_is_running_changes_nothing(where, store):
    _card(store, "A")
    bdir = where["backups_dir"]
    bdir.mkdir(mode=0o700)
    in_progress = bdir / f"{DAY}.partial"
    in_progress.mkdir()
    (in_progress / "board.db").write_bytes(b"the other taker's copy")

    held = FileLock(str(bdir / backups.TAKE_LOCK))
    held.acquire()
    try:
        assert _take(where) == "skipped"
        assert backups.prune(bdir, 7) == []
    finally:
        held.release()

    assert (in_progress / "board.db").read_bytes() == b"the other taker's copy"
    assert not (bdir / DAY).exists()
    assert sorted(p.name for p in bdir.iterdir()
                  if p.name != backups.TAKE_LOCK) == [in_progress.name]


def test_list_shows_complete_days_newest_first(where, store):
    _card(store, "A")
    for day in ("2026-12-04", "2026-12-05"):
        assert _take(where, day) == "taken"
    (where["backups_dir"] / "2026-12-06.partial").mkdir()
    listed = backups.list_backups(where["backups_dir"])
    assert [e["day"] for e in listed] == ["2026-12-05", "2026-12-04"]
    assert all(e["check"] == "ok" and e["gz_bytes"] > 0 for e in listed)


def test_the_command_line_names_its_three_commands(capsys):
    with pytest.raises(SystemExit) as exit_:
        backups.main(["--help"])
    assert exit_.value.code == 0
    out = capsys.readouterr().out
    for word in ("list", "backup", "restore"):
        assert word in out


# ── the daemon's keeper ────────────────────────────────────────────────────


def test_the_keeper_is_a_background_task_the_shutdown_stops():
    from dark_army_daemon.daemon import BobDaemon
    assert "_backup_task" in BobDaemon._BACKGROUND_TASKS


def test_the_keeper_starts_only_when_the_board_opened(monkeypatch):
    from dark_army_daemon.daemon import BobDaemon
    daemon = BobDaemon()
    ran = []

    async def keeper():
        ran.append(True)

    monkeypatch.setattr(daemon, "_backup_keeper", keeper)

    async def drive():
        daemon._board = None
        daemon._start_backup_keeper()
        assert daemon._backup_task is None
        daemon._board = object()
        daemon._start_backup_keeper()
        assert daemon._backup_task is not None
        await daemon._backup_task

    asyncio.run(drive())
    assert ran == [True]


def test_run_starts_the_keeper_once_and_after_the_board_block():
    """Driving `run()` would open every door and store, so the order is read
    off its source: the one start comes after the board block's fallback
    (`self._board = None` in its `except`), so a failed board starts none."""
    from dark_army_daemon.daemon import BobDaemon
    source = inspect.getsource(BobDaemon.run)
    assert source.count("_start_backup_keeper()") == 1
    assert "create_task(self._backup_keeper" not in source
    board_opened = source.index("self._board = board.BoardStore()")
    board_fallback = source.index("self._board = None")
    start = source.index("self._start_backup_keeper()")
    assert board_opened < board_fallback < start


def test_the_keeper_copies_on_its_own_backup_worker(monkeypatch):
    from dark_army_daemon import daemon as daemon_mod
    monkeypatch.setattr(daemon_mod, "BACKUP_FIRST_DELAY_SECONDS", 0)
    monkeypatch.setattr(daemon_mod, "BACKUP_CHECK_SECONDS", 0)
    seen = {}
    daemon = daemon_mod.BobDaemon()

    def take_daily(**kw):
        seen["thread"] = threading.current_thread().name
        seen["stop"] = kw.get("stop")
        daemon._running = False
        return "taken"

    def prune(*a, **kw):
        seen["prune_thread"] = threading.current_thread().name
        return []

    monkeypatch.setattr(daemon_mod.backups, "take_daily", take_daily)
    monkeypatch.setattr(daemon_mod.backups, "prune", prune)
    daemon._running = True
    try:
        asyncio.run(asyncio.wait_for(daemon._backup_keeper(), timeout=10))
    finally:
        if daemon._backup_executor is not None:
            daemon._backup_executor.shutdown(wait=True)
    assert seen["thread"].startswith("backup")
    assert seen["prune_thread"].startswith("backup")
    assert seen["stop"] is daemon._backup_stop


def test_a_set_stop_abandons_the_copy_and_leaves_no_partial(where, store):
    _card(store, "A")
    stop = threading.Event()
    stop.set()
    assert _take(where, stop=stop) == "stopped"
    assert [p.name for p in where["backups_dir"].iterdir()
            if p.name != backups.TAKE_LOCK] == []
