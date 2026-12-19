"""The daily analytics review's pure half (`docs/analytics.md`, *The daily
review*): reading the numbers back, rendering the digest Mission Control
reads, and the review's own memory.

Stdlib plus `paths`. Nothing here talks to the daemon, the board or a
session; `daemon_analytics_review.AnalyticsReviewMixin` decides *when* and
this module decides *what*. The functions that read disk or the network are
**blocking** and run on the review's own one-worker executor.

**The `phx_` key never leaves `load_config` / `run_query`.** The configuration
dict is never logged, rendered or returned from here; the digest holds only
counts and event names that pass `_clean_event`, and a name that does not is
dropped, so a hostile event name another app sent to the shared PostHog
project reaches nobody.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from . import card_source, paths

logger = logging.getLogger("dark-army.analytics-review")

REVIEW_EARLIEST_HOUR = 9
REVIEW_IDLE_SECONDS = 600.0
REVIEW_CHECK_SECONDS = 600.0
REVIEW_WINDOW_SECONDS = 3600.0
#: How long a failed gather or a failed typing waits before the next try.
REVIEW_RETRY_SECONDS = 3600.0
MAX_CARDS_PER_PROJECT_PER_DAY = 3
DEDUPE_DAYS = 30
#: The analytics `reason` enum of the `analytics_review_ran` event.
REASONS = ("mission_off", "mission_busy", "mission_stale", "no_credentials",
           "no_catalogue", "query_failed", "other")

MAX_CATALOGUE_BYTES = 256 * 1024
MAX_EVENTS_PER_APP = 300
MAX_LISTED = 40

_SAFE_APP = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_SAFE_EVENT = re.compile(r"^\$?[a-z0-9_]{1,64}$")
_SAFE_REASON = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_SAFE_STATUS = re.compile(r"^[a-z_]{1,16}$")
_APP_LINE = re.compile(r"\*\*App id:\*\*\s*`?([A-Za-z0-9_.-]+)`?")
_ROW = re.compile(r"^\|\s*`([^`|]{1,80})`\s*\|(.*)\|\s*([A-Za-z_ ]{1,24})\s*\|\s*$")

PULL_RELPATH = Path("template") / ".claude" / "skills" / "analytics" / "analytics_pull.py"


# --- the numbers --------------------------------------------------------------

def pull_module():
    """The pack's `analytics_pull.py` loaded as a module, or None when the
    pack or the file is absent. Blocking (file read); executor only."""
    try:
        from dark_army_menubar import pack_install
        root = pack_install.pack_root()
        if root is None:
            return None
        path = Path(root) / PULL_RELPATH
        if not path.is_file():
            return None
        spec = importlib.util.spec_from_file_location(
            "dark_army_analytics_pull", path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        logger.warning("could not load the analytics read-back", exc_info=True)
        return None


def credentials_ready(pull=None) -> bool:
    """Whether the read-back has the two values it needs. The key itself is
    never returned. Blocking; executor only."""
    pull = pull if pull is not None else pull_module()
    if pull is None:
        return False
    try:
        cfg = pull.load_config()
    except Exception:
        return False
    return bool(isinstance(cfg, dict) and cfg.get("project_id")
                and cfg.get("personal_api_key"))


def _clean_event(value) -> str:
    text = str(value or "")
    return text if _SAFE_EVENT.fullmatch(text) else ""


def _clean_reason(value) -> str:
    text = str(value or "")
    return text if _SAFE_REASON.fullmatch(text) else ""


def _count(value) -> int:
    try:
        return max(0, min(int(float(value)), 10 ** 9))
    except (TypeError, ValueError):
        return 0


def read_catalogue(root) -> tuple:
    """`(app_id, [(event, status), ...])` of `<root>/analytics/events.md`, or
    `("", [])`. A bounded read (256 KB) of a regular file inside the root,
    never through a symlink. Blocking; executor only."""
    try:
        base = Path(str(root)).resolve()
        path = base / "analytics" / "events.md"
        if path.is_symlink() or not path.is_file():
            return "", []
        resolved = path.resolve()
        if base not in resolved.parents:
            return "", []
        fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            with os.fdopen(fd, "rb") as fh:
                raw = fh.read(MAX_CATALOGUE_BYTES + 1)
        except Exception:
            return "", []
        if len(raw) > MAX_CATALOGUE_BYTES:
            return "", []
        text = raw.decode("utf-8", errors="replace")
    except OSError:
        return "", []
    found = _APP_LINE.search(text)
    app = found.group(1).lower() if found else ""
    if not _SAFE_APP.fullmatch(app):
        return "", []
    rows = []
    for line in text.splitlines():
        match = _ROW.match(line.strip())
        if not match:
            continue
        event = match.group(1).strip()
        status = match.group(3).strip().lower()
        if event.lower() == "event" or not _SAFE_EVENT.fullmatch(event):
            continue
        if not _SAFE_STATUS.fullmatch(status):
            continue
        rows.append((event, status))
    return app, rows


def projects_for(roots) -> list:
    """`[(app, root, catalogue_rows)]` for each root whose catalogue names a
    safe App id, de-duplicated by App id (the first root in sorted order
    wins; a duplicate is logged). Blocking; executor only."""
    out, seen = [], {}
    for root in sorted({str(r) for r in roots if r}):
        app, rows = read_catalogue(root)
        if not app:
            continue
        if app in seen:
            logger.info("analytics review: %s names the App id of %s; skipped",
                        os.path.basename(root), os.path.basename(seen[app]))
            continue
        seen[app] = root
        out.append((app, root, rows))
    return out


def _events_query(app: str) -> str:
    return ("select event, "
            "countIf(timestamp > now() - interval 1 day) as d1, "
            "countIf(timestamp > now() - interval 7 day) as d7, "
            "count() as d30, count(distinct person_id) as people "
            "from events where timestamp > now() - interval 30 day "
            "and properties.app = '%s' group by event "
            "order by d30 desc limit %d" % (app, MAX_EVENTS_PER_APP))


def _failures_query(app: str) -> str:
    return ("select event, properties.reason as reason, count() as events "
            "from events where timestamp > now() - interval 7 day "
            "and properties.app = '%s' "
            "and (event like '%%_failed' or event = '$exception') "
            "group by event, reason order by events desc limit 100" % app)


def gather(projects, pull=None) -> dict:
    """Two HogQL queries per app: per-event 1/7/30-day counts and people, and
    seven days of failures by reason. `{app: {"root", "catalogue", "events":
    [(event, d1, d7, d30, people)], "failures": [(event, reason, n)]}}`.
    Raises on a failed query (the caller notes `query_failed`). Blocking;
    executor only."""
    pull = pull if pull is not None else pull_module()
    if pull is None:
        raise RuntimeError("the analytics read-back is not installed")
    cfg = pull.load_config()
    out = {}
    for app, root, rows in projects:
        if not _SAFE_APP.fullmatch(app):
            continue
        events = []
        reply = pull.run_query(cfg, _events_query(app))
        for row in (reply or {}).get("results") or []:
            if not isinstance(row, (list, tuple)) or len(row) < 5:
                continue
            name = _clean_event(row[0])
            if name:
                events.append((name, _count(row[1]), _count(row[2]),
                               _count(row[3]), _count(row[4])))
        failures = []
        reply = pull.run_query(cfg, _failures_query(app))
        for row in (reply or {}).get("results") or []:
            if not isinstance(row, (list, tuple)) or len(row) < 3:
                continue
            name = _clean_event(row[0])
            if name:
                failures.append((name, _clean_reason(row[1]) or "none",
                                 _count(row[2])))
        out[app] = {"root": str(root), "catalogue": list(rows),
                    "events": events, "failures": failures}
    return out


# --- the digest ---------------------------------------------------------------

_HEADER = (
    "# Daily analytics review, %(day)s\n\n"
    "You are Mission Control. Read these numbers like an analyst. For each "
    "app below, file at most three Prep cards with `dark_army_propose_card`, "
    "each a concrete suggestion to **improve** or **rebuild** a feature "
    "behind an event, **add** a feature, or **track** something not "
    "measured yet. Give the app id, the kind, the one event in snake case, a "
    "short title, a summary a non-developer can read, and the numbers as "
    "evidence in the notes. Never read another project's files, never start, "
    "move or merge anything, and stop when you are done. Dark Army refuses a "
    "card about something already on the board or suggested in the last "
    "thirty days, and a fourth card for an app.\n"
)


def _trim(names, limit=MAX_LISTED):
    names = list(names)
    text = ", ".join("`%s`" % n for n in names[:limit])
    if len(names) > limit:
        text += ", and %d more" % (len(names) - limit)
    return text or "none"


def silent_events(data: dict) -> list:
    """The events one app's catalogue lists as `live` or `mapped` that sent
    nothing in the last 30 days, in the catalogue's order. The digest's
    *Listed as live but silent* line and a standing loop's `silent_events`
    reading both come from this one list (`docs/standing-loops.md`)."""
    data = data if isinstance(data, dict) else {}
    seen = {n for (n, _a, _b, _c, _d) in (data.get("events") or [])
            if _clean_event(n)}
    catalogue = [(e, s) for (e, s) in (data.get("catalogue") or [])
                 if _clean_event(e) and _SAFE_STATUS.fullmatch(str(s))]
    return [e for e, s in catalogue
            if s in ("live", "mapped") and e not in seen]


def digest(day: str, gathered: dict) -> str:
    """The markdown Mission Control reads. Counts, validated names and fixed
    words only; every name is re-validated here, so what reaches the model is
    clean however it got in."""
    parts = [_HEADER % {"day": day}]
    for app in sorted(gathered):
        if not _SAFE_APP.fullmatch(app):
            continue
        data = gathered[app]
        events = [(n, a, b, c, d) for (n, a, b, c, d)
                  in (data.get("events") or []) if _clean_event(n)]
        catalogue = [(e, s) for (e, s) in (data.get("catalogue") or [])
                     if _clean_event(e) and _SAFE_STATUS.fullmatch(str(s))]
        failures = [(e, r, n) for (e, r, n) in (data.get("failures") or [])
                    if _clean_event(e)]
        catalogued = {e for e, _s in catalogue}
        parts.append("\n## App `%s`\n" % app)
        parts.append("| Event | 1 day | 7 days | 30 days | People (30 days) |")
        parts.append("|---|---|---|---|---|")
        for name, d1, d7, d30, people in events[:60]:
            parts.append("| `%s` | %d | %d | %d | %d |"
                         % (name, d1, d7, d30, people))
        if not events:
            parts.append("| (no events in the last 30 days) | | | | |")
        uncatalogued = [e[0] for e in events
                        if e[0] not in catalogued and not e[0].startswith("$")]
        silent = silent_events(data)
        planned = [e for e, s in catalogue if s == "planned"]
        parts.append("\nSeen in the data but not in the catalogue "
                     "(candidates to add or track): %s" % _trim(uncatalogued))
        parts.append("Listed as live but silent for 30 days: %s" % _trim(silent))
        parts.append("Planned but not yet sent: %s" % _trim(planned))
        parts.append("\nFailures in the last 7 days:")
        if failures:
            for name, reason, n in failures[:20]:
                parts.append("- `%s` because `%s`: %d" % (name, reason, n))
        else:
            parts.append("- none")
    return "\n".join(parts) + "\n"


def line(day: str, url: str) -> str:
    """The one line typed into Mission Control. No numbers, no names."""
    return ("ANALYTICS REVIEW %s: read %s and follow its instructions — at "
            "most three dark_army_propose_card calls per app, Prep only."
            % (day, url))


# --- the review's memory ------------------------------------------------------

def _parse_day(text):
    try:
        return date.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


def yesterday(day: str) -> str:
    parsed = _parse_day(day)
    return (parsed - timedelta(days=1)).isoformat() if parsed else ""


class Ledger:
    """`analytics-review.json`: the last day a review was sent, the first day
    the review was armed, the day a missed review was last logged, and the
    findings filed in the last 30 days. Forward-compatible: an unknown key is
    ignored, a missing one defaulted, a corrupt file reads as empty."""

    VERSION = 1

    def __init__(self, path=None):
        self.path = Path(path) if path else Path(paths.ANALYTICS_REVIEW_PATH)
        self.last_day = ""
        self.first_day = ""
        self.missed_logged = ""
        self.proposals: list = []

    @classmethod
    def load(cls, path=None) -> "Ledger":
        ledger = cls(path)
        try:
            data = json.loads(ledger.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ledger
        if not isinstance(data, dict):
            return ledger
        for key in ("last_day", "first_day", "missed_logged"):
            value = data.get(key)
            if isinstance(value, str) and (value == "" or _parse_day(value)):
                setattr(ledger, key, value)
        rows = data.get("proposals")
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            root, key = row.get("root"), row.get("key")
            when = row.get("day")
            if (isinstance(root, str) and isinstance(key, str)
                    and card_source.clean_finding_key(key)
                    and _parse_day(when)):
                ledger.proposals.append({
                    "root": root, "key": key, "day": when,
                    "card_id": str(row.get("card_id") or "")[:64]})
        return ledger

    def save(self) -> None:
        """Atomic, 0600. Blocking; executor only."""
        body = json.dumps({
            "version": self.VERSION, "last_day": self.last_day,
            "first_day": self.first_day, "missed_logged": self.missed_logged,
            "proposals": self.proposals}, indent=1)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   prefix=".analytics-review-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(body)
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def prune(self, today: str) -> None:
        now = _parse_day(today)
        if now is None:
            return
        keep = []
        for row in self.proposals:
            when = _parse_day(row["day"])
            if when is not None and (now - when).days <= DEDUPE_DAYS:
                keep.append(row)
        self.proposals = keep

    def count_today(self, root: str, today: str) -> int:
        return sum(1 for r in self.proposals
                   if r["root"] == root and r["day"] == today)

    def has_key(self, root: str, key: str, today: str) -> bool:
        now = _parse_day(today)
        if now is None:
            return False
        for row in self.proposals:
            when = _parse_day(row["day"])
            if (row["root"] == root and row["key"] == key
                    and when is not None and (now - when).days < DEDUPE_DAYS):
                return True
        return False

    def add(self, root: str, key: str, today: str, card_id: str) -> None:
        self.proposals.append({"root": str(root), "key": key, "day": today,
                               "card_id": str(card_id or "")[:64]})
        self.prune(today)


def local_day(now: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%d",
                         time.localtime(time.time() if now is None else now))
