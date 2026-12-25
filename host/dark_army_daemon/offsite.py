# host/dark_army_daemon/offsite.py
"""The off-machine copy: the board's cards, the plan files and a slim daily
board snapshot, kept in a Postgres database on a server (Neon).

The daily copies in ``backups.py`` live on this Mac and go with it. This
module keeps a second copy somewhere else. The contract, and how to get the
work back, is ``docs/backups.md`` (*The off-machine copy*).

Rules this module keeps (each one is a test in ``tests/test_offsite.py``):

- **Off unless chosen.** Only with ``board_source`` set to ``"remote"`` in
  ``preferences.json`` (onboarding's Local/Remote choice, or Settings) and
  ``~/.dark-army/offsite.env`` holding a ``DATABASE_URL`` does a pass run;
  otherwise it returns ``"off"`` and nothing leaves the Mac.
- **Remote is the source of truth, the local board the working copy.** A
  remote-sourced Mac with no board gets the newest snapshot and every newer
  card back before the board opens, and any file a card names that is gone
  locally is put back from the server.
- **Never raises** out of `sync`: a failed pass is a warning line and the next
  pass tries again; the local state is only advanced for what the server
  acknowledged.
- **Only changes travel.** A card (with its messages) or a plan file is sent
  when its digest differs from the one the server last acknowledged
  (``offsite-state.json``). Every plan-file version is kept on the server, so
  an overwritten plan can still be read.
- **No secrets.** Only files under a project's ``plans/`` folder or named by a
  card's plan, report, manual-check or evidence path are sent, never a key
  file, an ``.env`` or a file over `MAX_FILE_BYTES`.
- **The standard library only** on the wire: Neon's HTTPS SQL endpoint, so
  the app bundle gains no driver.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Iterable, Optional

from filelock import FileLock, Timeout as FileLockTimeout

from . import paths

logger = logging.getLogger(__name__)

OFF = "off"
SYNCED = "synced"
SKIPPED = "skipped"
FAILED = "failed"

#: The newest complete snapshots kept on the server.
SNAPSHOT_KEEP = 14
#: A file larger than this is not sent (plans are text; this is a fence).
MAX_FILE_BYTES = 5 << 20
#: Raw bytes per snapshot chunk, so no request comes near the endpoint's cap.
CHUNK_BYTES = 2 << 20
#: Rows per upsert request.
BATCH = 100
#: The bulky run-timing tables the slim snapshot empties: rebuildable figures,
#: about 95% of the board's size, and not work a person made.
SLIM_TABLES = ("lifecycle_spans", "lifecycle_boundaries",
               "lifecycle_checkpoints", "lifecycle_episodes",
               "lifecycle_attempts")
#: The card columns that name a file worth keeping.
CARD_FILE_COLUMNS = ("plan_path", "report_path", "manual_check_path",
                     "evidence_path")
_SECRET_NAME = re.compile(
    r"(^|/)(\.env[^/]*|[^/]*\.env|key|api-token|[^/]*\.(pem|p8|p12|key))$",
    re.IGNORECASE)
_TIMEOUT = 60
#: Only text travels: pictures in a plans folder are large (hundreds of MB
#: of cast art), generated or in git, and would fill a free database.
TEXT_SUFFIXES = frozenset({
    ".md", ".markdown", ".txt", ".html", ".htm", ".json", ".jsonl", ".csv",
    ".tsv", ".yaml", ".yml", ".toml", ".diff", ".patch", ".svg", ".css",
    ".js", ".ts", ".py", ".sh", ".swift", ".xml", ".log"})

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS da_cards (
        id text PRIMARY KEY, project text, root text, column_name text,
        title text, updated_at double precision, digest text NOT NULL,
        data jsonb NOT NULL, synced_at timestamptz NOT NULL DEFAULT now(),
        deleted_at timestamptz)""",
    """CREATE TABLE IF NOT EXISTS da_files (
        project text NOT NULL, root text NOT NULL, path text NOT NULL,
        sha256 text NOT NULL, size integer NOT NULL, mtime double precision,
        content bytea NOT NULL,
        first_seen timestamptz NOT NULL DEFAULT now(),
        last_seen timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (root, path, sha256))""",
    """CREATE OR REPLACE VIEW da_files_latest AS
        SELECT DISTINCT ON (root, path) * FROM da_files
        ORDER BY root, path, last_seen DESC""",
    """CREATE TABLE IF NOT EXISTS da_snapshots (
        id bigserial PRIMARY KEY, taken_at timestamptz NOT NULL DEFAULT now(),
        day text NOT NULL, host text, schema_version integer,
        raw_size bigint, gz_size bigint, sha256 text, chunks integer,
        complete boolean NOT NULL DEFAULT false)""",
    """CREATE TABLE IF NOT EXISTS da_snapshot_chunks (
        snapshot_id bigint NOT NULL REFERENCES da_snapshots(id)
            ON DELETE CASCADE,
        n integer NOT NULL, data bytea NOT NULL,
        PRIMARY KEY (snapshot_id, n))""",
)


# ---------------------------------------------------------------- config


def config_path() -> Path:
    return paths.OFFSITE_ENV_PATH


def state_path() -> Path:
    return paths.OFFSITE_STATE_PATH


def load_config(path: Optional[Path] = None) -> dict:
    """``KEY=VALUE`` lines; an absent or unreadable file is ``{}``."""
    path = Path(path or config_path())
    out: dict = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def _db_key(url: str) -> str:
    """Which database a state belongs to: host and name, never the login."""
    parts = urllib.parse.urlparse(url)
    return hashlib.sha256(f"{parts.hostname}{parts.path}".encode("utf-8")
                          ).hexdigest()[:16]


def _load_state() -> dict:
    """What the configured database acknowledged; ``{}`` when the file is
    about another database, so a new one is sent everything."""
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("db") == _db_key(
                load_config().get("DATABASE_URL", "")):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _save_state(state: dict) -> None:
    state["db"] = _db_key(load_config().get("DATABASE_URL", ""))
    target = state_path()
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".offsite-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, sort_keys=True)
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------- wire


class Neon:
    """Neon's HTTPS SQL endpoint: one query, or several in one transaction."""

    def __init__(self, url: str, opener: Optional[Callable] = None):
        host = urllib.parse.urlparse(url).hostname
        if not host:
            raise ValueError("DATABASE_URL has no host")
        self._url = url
        self._endpoint = f"https://{host}/sql"
        self._open = opener or urllib.request.urlopen

    def _post(self, body: dict) -> dict:
        req = urllib.request.Request(
            self._endpoint, data=json.dumps(body).encode("utf-8"),
            headers={"Neon-Connection-String": self._url,
                     "Content-Type": "application/json"})
        try:
            with self._open(req, timeout=_TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"server said {exc.code}: {detail}") from None

    def query(self, sql: str, params: Iterable = ()) -> list:
        return self._post({"query": sql, "params": list(params)}).get(
            "rows", [])

    def transaction(self, statements: list) -> list:
        body = {"queries": [{"query": q, "params": list(p)}
                            for q, p in statements]}
        return [r.get("rows", []) for r in self._post(body).get(
            "results", [])]


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# ---------------------------------------------------------------- reading


def _ro(board_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{board_path}?mode=ro", uri=True,
                           timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def read_cards(board_path: Path) -> dict:
    """Every card as a JSON-ready dict with its messages under
    ``_messages``, keyed by id."""
    conn = _ro(board_path)
    try:
        cards = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM cards")}
        try:
            for m in conn.execute(
                    "SELECT * FROM card_messages ORDER BY card_id, id"):
                card = cards.get(m["card_id"])
                if card is not None:
                    card.setdefault("_messages", []).append(dict(m))
        except sqlite3.OperationalError:
            pass
        return cards
    finally:
        conn.close()


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str)
                          .encode("utf-8")).hexdigest()


def _roots(cards: dict) -> dict:
    """root → project label: the enrolled projects and every card's root
    that is still a folder."""
    out: dict = {}
    try:
        data = json.loads(paths.ENROLLMENT_PATH.read_text(encoding="utf-8"))
        for p in data.get("projects", []):
            if p.get("root"):
                out[p["root"]] = p.get("label") or Path(p["root"]).name
    except (OSError, ValueError, AttributeError):
        pass
    for card in cards.values():
        root = card.get("root")
        if root and root not in out and os.path.isdir(root):
            out[root] = card.get("project") or Path(root).name
    return out


def _sendable(path: Path) -> bool:
    if path.suffix.lower() not in TEXT_SUFFIXES:
        return False
    if _SECRET_NAME.search(path.as_posix()) or ".dark-army" in path.parts:
        return False
    try:
        st = path.stat()
    except OSError:
        return False
    return path.is_file() and not path.is_symlink() and \
        st.st_size <= MAX_FILE_BYTES


def collect_files(cards: dict) -> dict:
    """(root, relative path) → absolute Path, for every plan file."""
    roots = _roots(cards)
    found: dict = {}
    for root in roots:
        plans = Path(root) / "plans"
        if plans.is_dir():
            for dirpath, dirnames, filenames in os.walk(plans):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for name in filenames:
                    if name.startswith("."):
                        continue
                    p = Path(dirpath) / name
                    if _sendable(p):
                        found[(root, p.relative_to(root).as_posix())] = p
    for card in cards.values():
        root = card.get("root") or ""
        for col in CARD_FILE_COLUMNS:
            value = card.get(col)
            if not value:
                continue
            p = Path(value)
            if not p.is_absolute():
                if not root:
                    continue
                p = Path(root) / p
            if not _sendable(p):
                continue
            key_root = root if root and _inside(p, root) else str(p.parent)
            found[(key_root, os.path.relpath(p, key_root))] = p
    return {k: (v, roots.get(k[0]) or Path(k[0]).name)
            for k, v in found.items()}


def _inside(path: Path, root: str) -> bool:
    try:
        path.resolve().relative_to(Path(root).resolve())
        return True
    except (ValueError, OSError):
        return False


# ---------------------------------------------------------------- passes


def ensure_schema(db: Neon) -> None:
    db.transaction([(s, ()) for s in SCHEMA])


def sync_cards(db: Neon, cards: dict, state: dict) -> int:
    known: dict = state.setdefault("cards", {})
    changed = []
    for cid, card in cards.items():
        d = _digest(card)
        if known.get(cid) != d:
            changed.append((cid, card, d))
    for i in range(0, len(changed), BATCH):
        part = changed[i:i + BATCH]
        rows = [{"id": cid, "project": c.get("project"), "root": c.get("root"),
                 "column_name": c.get("column_name"), "title": c.get("title"),
                 "updated_at": c.get("updated_at"), "digest": d, "data": c}
                for cid, c, d in part]
        db.query(
            """INSERT INTO da_cards (id, project, root, column_name, title,
                   updated_at, digest, data)
               SELECT id, project, root, column_name, title, updated_at,
                   digest, data
               FROM jsonb_to_recordset($1::jsonb) AS x(id text, project text,
                   root text, column_name text, title text,
                   updated_at double precision, digest text, data jsonb)
               ON CONFLICT (id) DO UPDATE SET project = EXCLUDED.project,
                   root = EXCLUDED.root, column_name = EXCLUDED.column_name,
                   title = EXCLUDED.title, updated_at = EXCLUDED.updated_at,
                   digest = EXCLUDED.digest, data = EXCLUDED.data,
                   synced_at = now(), deleted_at = NULL""",
            [json.dumps(rows, default=str)])
        for cid, _c, d in part:
            known[cid] = d
    # A board that is owed a restore is not evidence that a card was deleted.
    gone = [] if state.get("restore_owed") else [
        cid for cid in known if cid not in cards]
    if gone:
        db.query("""UPDATE da_cards SET deleted_at = now()
                    WHERE deleted_at IS NULL AND id IN
                    (SELECT jsonb_array_elements_text($1::jsonb))""",
                 [json.dumps(gone)])
        for cid in gone:
            known.pop(cid, None)
    return len(changed)


def sync_files(db: Neon, files: dict, state: dict) -> int:
    known: dict = state.setdefault("files", {})
    sent = 0
    batch: list = []
    batch_bytes = 0

    def flush() -> None:
        nonlocal batch, batch_bytes
        if not batch:
            return
        db.query(
            """INSERT INTO da_files (project, root, path, sha256, size, mtime,
                   content)
               SELECT project, root, path, sha256, size, mtime,
                   decode(content, 'base64')
               FROM jsonb_to_recordset($1::jsonb) AS x(project text,
                   root text, path text, sha256 text, size integer,
                   mtime double precision, content text)
               ON CONFLICT (root, path, sha256) DO UPDATE
                   SET last_seen = now()""",
            [json.dumps([r for r, _k in batch])])
        for r, k in batch:
            known[k] = r["sha256"]
        batch, batch_bytes = [], 0

    for (root, rel), (abspath, project) in sorted(files.items()):
        try:
            data = abspath.read_bytes()
            mtime = abspath.stat().st_mtime
        except OSError:
            continue
        sha = hashlib.sha256(data).hexdigest()
        key = f"{root}\0{rel}"
        if known.get(key) == sha:
            continue
        batch.append(({"project": project, "root": root, "path": rel,
                       "sha256": sha, "size": len(data), "mtime": mtime,
                       "content": _b64(data)}, key))
        batch_bytes += len(data)
        sent += 1
        if len(batch) >= BATCH or batch_bytes >= CHUNK_BYTES:
            flush()
    flush()
    return sent


def make_slim(board_path: Path, work: Path) -> tuple:
    """A checked, slim, gzipped copy of the board: (gz bytes, raw size,
    schema version)."""
    raw = work / "slim.db"
    src = sqlite3.connect(f"file:{board_path}?mode=ro", uri=True, timeout=30)
    try:
        src.execute("VACUUM INTO ?", (str(raw),))
    finally:
        src.close()
    conn = sqlite3.connect(str(raw))
    try:
        have = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for table in SLIM_TABLES:
            if table in have:
                conn.execute(f'DELETE FROM "{table}"')
        conn.commit()
        conn.execute("VACUUM")
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("the slim copy failed its check")
        try:
            version = conn.execute(
                "SELECT value FROM schema_meta WHERE key='version'"
            ).fetchone()
            version = int(version[0]) if version else None
        except (sqlite3.Error, ValueError, TypeError):
            version = None
    finally:
        conn.close()
    data = raw.read_bytes()
    return gzip.compress(data, 6), len(data), version


def sync_snapshot(db: Neon, board_path: Path, state: dict, *,
                  today: str, force: bool = False) -> bool:
    if not force and state.get("snapshot_day") == today:
        return False
    if state.get("restore_owed"):
        logger.warning("off-machine snapshot skipped: this board was not put "
                       "back from the server yet, so the server's copy is kept")
        return False
    need = board_path.stat().st_size * 2
    if shutil.disk_usage(paths.STATE_DIR).free < need:
        logger.warning("off-machine snapshot skipped: not enough free disk")
        return False
    with tempfile.TemporaryDirectory(dir=str(paths.STATE_DIR),
                                     prefix="offsite-") as work:
        os.chmod(work, 0o700)
        gz, raw_size, version = make_slim(board_path, Path(work))
    sha = hashlib.sha256(gz).hexdigest()
    chunks = [gz[i:i + CHUNK_BYTES] for i in range(0, len(gz), CHUNK_BYTES)]
    sid = db.query(
        """INSERT INTO da_snapshots (day, host, schema_version, raw_size,
               gz_size, sha256, chunks) VALUES ($1, $2, $3, $4, $5, $6, $7)
           RETURNING id""",
        [today, os.uname().nodename, version, raw_size, len(gz), sha,
         len(chunks)])[0]["id"]
    for n, chunk in enumerate(chunks):
        db.query("""INSERT INTO da_snapshot_chunks (snapshot_id, n, data)
                    VALUES ($1, $2, decode($3, 'base64'))""",
                 [sid, n, _b64(chunk)])
    db.query("UPDATE da_snapshots SET complete = true WHERE id = $1", [sid])
    # Prune only after a complete copy is on the server.
    db.query("""DELETE FROM da_snapshots WHERE id IN (
                    SELECT id FROM da_snapshots WHERE complete
                    ORDER BY id DESC OFFSET $1)
                OR (NOT complete AND taken_at < now() - interval '1 day')""",
             [SNAPSHOT_KEEP])
    state["snapshot_day"] = today
    logger.info("off-machine snapshot %s sent: %d KB in %d chunk(s)",
                sid, len(gz) >> 10, len(chunks))
    return True


def sync(*, board_path: Optional[Path] = None, force_snapshot: bool = False,
         full: bool = False, opener: Optional[Callable] = None,
         today: Optional[str] = None) -> str:
    """One pass. Returns `"off"`, `"synced"`, `"skipped"` (another pass is
    running) or `"failed"`. Never raises."""
    url = remote_url()
    if not url:
        return OFF
    board_path = Path(board_path or paths.BOARD_PATH)
    if not board_path.exists():
        return SKIPPED
    lock = FileLock(str(paths.STATE_DIR / ".offsite.lock"), mode=0o600)
    try:
        lock.acquire(blocking=False)
    except FileLockTimeout:
        return SKIPPED
    state = {} if full else _load_state()
    try:
        db = Neon(url, opener)
        if not state.get("schema_ok") or full:
            ensure_schema(db)
            state["schema_ok"] = True
        cards = read_cards(board_path)
        n_cards = sync_cards(db, cards, state)
        _save_state(state)
        n_files = sync_files(db, collect_files(cards), state)
        _save_state(state)
        restore_missing_files(db, cards)
        snap = sync_snapshot(db, board_path, state,
                             today=today or time.strftime("%Y-%m-%d"),
                             force=force_snapshot)
        state["last_ok"] = time.time()
        state["last_error"] = ""
        _save_state(state)
        if n_cards or n_files or snap:
            logger.info("off-machine copy: %d card(s), %d file(s)%s sent",
                        n_cards, n_files, ", snapshot" if snap else "")
        return SYNCED
    except Exception as exc:
        state["last_error"] = str(exc)[:300]
        try:
            _save_state(state)
        except Exception:
            pass
        logger.warning("off-machine copy failed: %s", exc)
        return FAILED
    finally:
        lock.release()


# ---------------------------------------------------------------- the source


LOCAL = "local"
REMOTE = "remote"
#: Once a day: the copy is due when none succeeded since the last
#: `NIGHT_HOUR` (local) — taken at night if the Mac is awake, else at the
#: first look after it starts or wakes. The daemon looks every
#: `CHECK_SECONDS` (a local comparison, nothing sent) because a sleeping
#: Mac's timers do not count the night.
NIGHT_HOUR = 3
CHECK_SECONDS = 300
FIRST_PASS_SECONDS = 60
_URL_SHAPE = re.compile(r"^postgres(ql)?://[^\s@/]+(:[^\s@/]*)?@[^\s/:]+"
                        r"(:\d+)?/[^\s?]+(\?\S*)?$")


def board_source(prefs_path: Optional[Path] = None) -> str:
    """``"remote"`` or ``"local"`` (the default, and anything unreadable),
    from ``preferences.json``'s ``board_source``."""
    try:
        data = json.loads(Path(prefs_path or paths.PREFS_PATH).read_text(
            encoding="utf-8"))
        if isinstance(data, dict) and data.get("board_source") == REMOTE:
            return REMOTE
    except (OSError, ValueError):
        pass
    return LOCAL


def last_night(now: Optional[float] = None) -> float:
    """The most recent `NIGHT_HOUR` o'clock, local time, as epoch seconds."""
    now = time.time() if now is None else now
    lt = time.localtime(now)
    mark = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, NIGHT_HOUR, 0, 0,
                        0, 0, -1))
    if mark > now:
        mark = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - 1,
                            NIGHT_HOUR, 0, 0, 0, 0, -1))
    return mark


def due(now: Optional[float] = None) -> bool:
    """True when the source is remote and no copy succeeded since last
    night's mark."""
    if not remote_url():
        return False
    last = _load_state().get("last_ok") or 0
    return last < last_night(now)


def remote_url() -> str:
    """The database to use, or ``""`` when the board's source is local or
    nothing is configured."""
    if board_source() != REMOTE:
        return ""
    return load_config().get("DATABASE_URL", "")


def status() -> dict:
    """The panel's readout: no URL, no key, no figure from the server."""
    state = _load_state()
    return {"source": board_source(),
            "configured": bool(load_config().get("DATABASE_URL")),
            "last_ok": state.get("last_ok"),
            "last_error": state.get("last_error") or "",
            "snapshot_day": state.get("snapshot_day") or ""}


def _write_config(url: str) -> None:
    cfg = load_config()
    cfg["DATABASE_URL"] = url
    target = config_path()
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".offsite-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for k, v in cfg.items():
                fh.write(f'{k}="{v}"\n')
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def configure(source: str, database_url: str = "", *,
              save_pref: Optional[Callable] = None,
              opener: Optional[Callable] = None) -> tuple:
    """A person's choice from onboarding or Settings: ``(ok, words)``.

    Remote needs a database: a typed URL is checked by connecting to it
    before anything is saved; with none typed, the stored one is used. The
    URL is written only to ``offsite.env`` (0600), never to the preferences
    file or any snapshot."""
    if source not in (LOCAL, REMOTE):
        return False, "Choose Local or Remote."
    database_url = (database_url or "").strip()
    if source == REMOTE:
        url = database_url or load_config().get("DATABASE_URL", "")
        if not url:
            return False, "Paste the database's connection string first."
        if not _URL_SHAPE.match(url):
            return False, ("That is not a Postgres connection string "
                           "(postgresql://user:password@host/database).")
        try:
            Neon(url, opener).query("SELECT 1 AS ok")
        except Exception as exc:
            return False, f"Could not reach that database: {exc}"[:300]
        if database_url:
            _write_config(database_url)
    save = save_pref or _save_source_pref
    if not save(source):
        return False, "Could not save the choice."
    if source == REMOTE:
        return True, "The board is kept in the remote database."
    return True, "The board is kept on this Mac only."


def _save_source_pref(source: str) -> bool:
    from dark_army_menubar.preferences import save_preferences
    return bool(save_preferences(updates={"board_source": source}))


def restore_board_if_missing(board_path: Optional[Path] = None, *,
                             opener: Optional[Callable] = None) -> bool:
    """At start, before the board opens: a remote-sourced Mac with no board
    (a new or wiped Mac) gets the newest snapshot, then every card the
    server holds that is newer than it. True when a board was put back.

    A restore that fails with a copy on the server is remembered as
    ``restore_owed``: until it succeeds no pass marks a card deleted there or
    sends a snapshot, and the next start tries again. A board that has cards
    of its own by then keeps them and gets the server's beside them."""
    board_path = Path(board_path or paths.BOARD_PATH)
    url = remote_url()
    if not url:
        return False
    exists = board_path.exists()
    if exists and not _load_state().get("restore_owed"):
        return False
    try:
        db = Neon(url, opener)
        if exists and read_cards(board_path):
            n = _apply_remote_cards(db, board_path)
            _set_restore_owed(False)
            logger.info("%d card(s) put back from the remote database", n)
            return True
        tmp = board_path.with_name(board_path.name + ".remote")
        tmp.unlink(missing_ok=True)
        meta = fetch_snapshot(db, tmp)
        n = _apply_remote_cards(db, tmp)
        for side in ("-wal", "-shm"):
            board_path.with_name(board_path.name + side).unlink(missing_ok=True)
        os.replace(tmp, board_path)
        _set_restore_owed(False)
        logger.info("board restored from the remote database: snapshot %s "
                    "(%s) and %d newer card(s)", meta["id"], meta["day"], n)
        return True
    except Exception as exc:
        # A database that never held a board owes nothing.
        _set_restore_owed(not (isinstance(exc, NoSnapshot)
                               or "does not exist" in str(exc)))
        logger.warning("could not restore the board from the remote "
                       "database: %s", exc)
        return False


def _set_restore_owed(owed: bool) -> None:
    state = _load_state()
    if bool(state.get("restore_owed")) == owed:
        return
    state["restore_owed"] = owed
    try:
        _save_state(state)
    except OSError as exc:
        logger.warning("could not note the owed restore: %s", exc)


def _apply_remote_cards(db: Neon, board_file: Path) -> int:
    """Write the server's live cards (and their messages) into a board file
    no store has open, where they differ from it."""
    rows = db.query("SELECT id, data FROM da_cards WHERE deleted_at IS NULL")
    conn = sqlite3.connect(str(board_file))
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(cards)")]
        mcols = [r[1] for r in conn.execute("PRAGMA table_info(card_messages)")]
        local = {r[0]: r[1] for r in conn.execute(
            "SELECT id, updated_at FROM cards")}
        n = 0
        for row in rows:
            data = row["data"]
            if isinstance(data, str):
                data = json.loads(data)
            cid = row["id"]
            if cid in local and (local[cid] or 0) >= (data.get("updated_at")
                                                      or 0):
                continue
            keep = [c for c in cols if c in data]
            conn.execute(
                f'INSERT OR REPLACE INTO cards ({",".join(keep)}) VALUES '
                f'({",".join("?" * len(keep))})', [data[c] for c in keep])
            msgs = data.get("_messages") or []
            if mcols and msgs:
                conn.execute("DELETE FROM card_messages WHERE card_id = ?",
                             (cid,))
                for m in msgs:
                    mk = [c for c in mcols if c in m]
                    conn.execute(
                        f'INSERT OR REPLACE INTO card_messages ({",".join(mk)})'
                        f' VALUES ({",".join("?" * len(mk))})',
                        [m[c] for c in mk])
            n += 1
        conn.commit()
        return n
    finally:
        conn.close()


def restore_missing_files(db: Neon, cards: dict) -> int:
    """Put back, from the server, any file a card names (plan, report,
    manual check, evidence) that is gone from this Mac while its project
    folder is still here. Never overwrites a file that exists."""
    wanted = []
    for card in cards.values():
        root = card.get("root") or ""
        for col in CARD_FILE_COLUMNS:
            value = card.get(col)
            if not value:
                continue
            p = Path(value)
            if not p.is_absolute():
                if not root:
                    continue
                p = Path(root) / p
            if p.suffix.lower() not in TEXT_SUFFIXES or p.exists():
                continue
            key_root = root if root and _inside(p, root) else str(p.parent)
            if not os.path.isdir(key_root):
                continue
            wanted.append((key_root, os.path.relpath(p, key_root), p))
    n = 0
    for root, rel, target in wanted:
        if ".." in Path(rel).parts:
            continue
        body = db.query("""SELECT encode(content, 'base64') AS b FROM
                           da_files_latest WHERE root = $1 AND path = $2""",
                        [root, rel])
        if not body:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            continue
        target.write_bytes(base64.b64decode(body[0]["b"]))
        n += 1
    if n:
        logger.info("put back %d card file(s) from the remote database", n)
    return n


# ---------------------------------------------------------------- getting it back


class NoSnapshot(RuntimeError):
    """The server holds no such complete snapshot."""


def fetch_snapshot(db: Neon, out: Path, snapshot_id: Optional[int] = None
                   ) -> dict:
    """Write a snapshot's board file (decompressed) to ``out``."""
    if snapshot_id is None:
        rows = db.query("SELECT * FROM da_snapshots WHERE complete "
                        "ORDER BY id DESC LIMIT 1")
    else:
        rows = db.query("SELECT * FROM da_snapshots WHERE id = $1 AND "
                        "complete", [snapshot_id])
    if not rows:
        raise NoSnapshot("no such complete snapshot")
    meta = rows[0]
    parts = []
    for n in range(int(meta["chunks"])):
        row = db.query("""SELECT encode(data, 'base64') AS b FROM
                          da_snapshot_chunks WHERE snapshot_id = $1 AND n = $2""",
                       [meta["id"], n])
        parts.append(base64.b64decode(row[0]["b"]))
    gz = b"".join(parts)
    if hashlib.sha256(gz).hexdigest() != meta["sha256"]:
        raise RuntimeError("the snapshot does not match its checksum")
    out.write_bytes(gzip.decompress(gz))
    os.chmod(out, 0o600)
    return meta


def fetch_files(db: Neon, out_dir: Path) -> int:
    """Write the newest version of every kept file under
    ``out_dir/<project>/<path>``."""
    rows = db.query("SELECT project, root, path FROM da_files_latest")
    n = 0
    for r in rows:
        body = db.query("""SELECT encode(content, 'base64') AS b FROM
                           da_files_latest WHERE root = $1 AND path = $2""",
                        [r["root"], r["path"]])
        rel = Path(r["path"])
        if rel.is_absolute() or ".." in rel.parts:
            continue
        target = out_dir / (r["project"] or "unknown") / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(body[0]["b"]))
        n += 1
    return n


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dark_army_daemon.offsite",
        description="Dark Army's off-machine copy (docs/backups.md).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync", help="send what changed now")
    s.add_argument("--snapshot", action="store_true",
                   help="also send a board snapshot even if today has one")
    s.add_argument("--full", action="store_true",
                   help="resend everything, ignoring what was sent before")
    sub.add_parser("status", help="what the server holds")
    f = sub.add_parser("fetch-board", help="download a board snapshot")
    f.add_argument("out")
    f.add_argument("--id", type=int)
    p = sub.add_parser("fetch-plans", help="download every kept plan file")
    p.add_argument("out_dir")
    u = sub.add_parser("use", help="keep the board locally or remotely")
    u.add_argument("source", choices=(LOCAL, REMOTE))
    u.add_argument("--database-url", help="a Postgres connection string "
                   "(read from offsite.env when left out)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    if args.cmd == "sync":
        result = sync(force_snapshot=args.snapshot, full=args.full)
        print(result)
        return 0 if result == SYNCED else 1
    if args.cmd == "use":
        ok, words = configure(args.source, args.database_url or "")
        print(words)
        return 0 if ok else 1
    url = load_config().get("DATABASE_URL")
    if not url:
        print(f"Not configured: {config_path()} has no DATABASE_URL.")
        return 1
    db = Neon(url)
    if args.cmd == "status":
        cards = db.query("""SELECT count(*) FILTER (WHERE deleted_at IS NULL)
                                AS live, count(*) AS total,
                                max(synced_at)::text AS last FROM da_cards""")
        files = db.query("""SELECT count(DISTINCT (root, path)) AS files,
                                count(*) AS versions,
                                max(last_seen)::text AS last FROM da_files""")
        snaps = db.query("""SELECT id, day, taken_at::text AS taken_at,
                                gz_size FROM da_snapshots WHERE complete
                                ORDER BY id DESC""")
        print(f"cards: {cards[0]['live']} live ({cards[0]['total']} kept), "
              f"last sent {cards[0]['last']}")
        print(f"files: {files[0]['files']} ({files[0]['versions']} versions),"
              f" last seen {files[0]['last']}")
        for sn in snaps:
            print(f"snapshot {sn['id']}: {sn['day']} {sn['taken_at']} "
                  f"{int(sn['gz_size']) >> 10} KB")
        return 0
    if args.cmd == "fetch-board":
        out = Path(args.out)
        if out.exists():
            print(f"{out} exists; choose a new file name.")
            return 1
        meta = fetch_snapshot(db, out, args.id)
        print(f"snapshot {meta['id']} ({meta['day']}) written to {out}")
        return 0
    if args.cmd == "fetch-plans":
        n = fetch_files(db, Path(args.out_dir))
        print(f"{n} file(s) written under {args.out_dir}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
