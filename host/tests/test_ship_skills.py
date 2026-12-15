"""`tools/ship_efficiency.py skills` — what each skill run cost, per version of
its text, read from `history.db` with the daemon's own `skill_costs.fold`.

Hermetic: a `HistoryStore` on a temp file seeded through `add_skill_invocation`
and `add_turn`. The CLI's JSON must equal `HistoryStore.skill_costs`, because
both are the one adding-up.
"""

from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path

from dark_army_daemon import skill_costs
from dark_army_daemon.history import HistoryStore

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("ship_efficiency", ROOT / "tools" / "ship_efficiency.py")
se = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(se)


def seed(path: Path, versions=(("old", 3, 400), ("new", 3, 200))) -> HistoryStore:
    store = HistoryStore(path)
    store.connect()
    t = time.time() - 3 * 86400
    n = 0
    for version, runs, output in versions:
        for _ in range(runs):
            n += 1
            store.add_skill_invocation(invocation_id=f"i{n}", session_id=f"s{n}",
                                       ts=t, skill="alpha", version=version,
                                       origin="typed" if n % 2 else "agent")
            store.add_turn(f"s{n}", t + 5, message_id=f"m{n}", model="claude-sonnet-4-5",
                           output_tokens=output * 1000, attr_skill="alpha")
            t += 60
    return store


def test_two_versions_print_side_by_side_with_the_change(tmp_path, capsys):
    db = tmp_path / "history.db"
    seed(db).close()
    assert se.main(["skills", "--history", str(db), "--days", "30"]) == 0
    out = capsys.readouterr().out
    assert "alpha: 6 runs" in out
    assert "version old:" in out and "version new:" in out
    assert "per run" in out
    assert "change_pct: -50% newest vs before" in out


def test_output_json_equals_the_stores_own_fold(tmp_path, capsys):
    db = tmp_path / "history.db"
    store = seed(db)
    out = tmp_path / "skills.json"
    assert se.main(["skills", "--history", str(db), "--days", "30", "--output", str(out)]) == 0
    assert "CANARY-ARGS-7731" not in out.read_text()
    written = json.loads(out.read_text())
    expected = store.skill_costs(30)
    store.close()
    # `window_start` is read a moment apart; everything else is the same fold.
    written.pop("window_start"); expected.pop("window_start")
    assert written == json.loads(json.dumps(expected))


def test_project_marks_the_version_on_disk(tmp_path, capsys):
    db = tmp_path / "history.db"
    seed(db).close()
    skill_dir = tmp_path / "proj" / ".claude" / "skills" / "alpha"
    skill_dir.mkdir(parents=True)
    # The version digest of this body is what the store's "new" stands in for:
    # seed under the real digest so the marker has something to match.
    body = "# alpha\nbody\n"
    (skill_dir / "SKILL.md").write_text("---\nname: alpha\n---\n" + body)
    digest = skill_costs.file_version(body)
    other = tmp_path / "other.db"
    seed(other, versions=(("old", 3, 400), (digest, 3, 200))).close()
    assert se.main(["skills", "--history", str(other), "--project", str(tmp_path / "proj")]) == 0
    out = capsys.readouterr().out
    assert f"version {digest} (on disk now)" in out
    assert "version old:" in out


def test_a_missing_database_is_error_and_exit_2(tmp_path, capsys):
    missing = tmp_path / "nope.db"
    assert se.main(["skills", "--history", str(missing)]) == 2
    assert "error:" in capsys.readouterr().err
    assert not missing.exists()


def test_days_must_be_positive(tmp_path, capsys):
    db = tmp_path / "history.db"
    seed(db).close()
    assert se.main(["skills", "--history", str(db), "--days", "0"]) == 2
    assert "error:" in capsys.readouterr().err


def test_a_closed_wal_database_without_sidecars_is_read(tmp_path, capsys):
    import sqlite3
    db = tmp_path / "history.db"
    seed(db).close()
    for side in ("-wal", "-shm"):
        (tmp_path / f"history.db{side}").unlink(missing_ok=True)
    real = sqlite3.connect

    def refuse_shm(target, *a, **kw):
        # A read-only open that cannot create -shm fails on first use.
        if "immutable=1" not in str(target):
            raise sqlite3.OperationalError("unable to open database file")
        return real(target, *a, **kw)

    se.sqlite3 = type("S", (), {"connect": staticmethod(refuse_shm),
                                "Row": sqlite3.Row, "Error": sqlite3.Error,
                                "OperationalError": sqlite3.OperationalError})
    try:
        assert se.main(["skills", "--history", str(db)]) == 0
    finally:
        se.sqlite3 = sqlite3
    assert "alpha: 6 runs" in capsys.readouterr().out


def test_an_unupgraded_database_says_so(tmp_path, capsys):
    import sqlite3
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE turns(x)")
    conn.commit(); conn.close()
    assert se.main(["skills", "--history", str(db)]) == 2
    assert "has not been upgraded" in capsys.readouterr().err
