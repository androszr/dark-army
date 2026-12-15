#!/usr/bin/env python3
"""Read a project's real usage back from PostHog, for a plan to start from.

Standard library only; runs under any python3 (3.9 included). Reads the query
credentials from ``~/.dark-army/analytics.json`` or the environment, sends one
HogQL query and prints a small table. Exit 0 with results, 2 when no
credentials are configured (an ordinary state: "no data yet"), 1 on an error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

CONFIG = Path.home() / ".dark-army" / "analytics.json"
_SAFE_APP = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_SAFE_EVENT = re.compile(r"^\$?[a-z0-9_]{1,64}$")
_SAFE_PROP = re.compile(r"^\$?[a-z0-9_]{1,64}$")


def load_config() -> dict:
    cfg: dict = {}
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            cfg = {}
    except (OSError, ValueError):
        cfg = {}
    env = {
        "api_host": os.environ.get("POSTHOG_API_HOST"),
        "project_id": os.environ.get("POSTHOG_PROJECT_ID"),
        "personal_api_key": os.environ.get("POSTHOG_PERSONAL_API_KEY"),
    }
    for key, value in env.items():
        if value:
            cfg[key] = value
    cfg.setdefault("api_host", "https://eu.posthog.com")
    return cfg


def catalogue_app_id(root: Path) -> str | None:
    """The `App id` line of analytics/events.md, walking up from ``root``."""
    for folder in [root, *root.parents]:
        if folder == Path.home():
            break
        path = folder / "analytics" / "events.md"
        if path.is_file():
            m = re.search(r"\*\*App id:\*\*\s*`?([A-Za-z0-9_.-]+)`?", path.read_text(encoding="utf-8"))
            return m.group(1).lower() if m else None
    return None


def run_query(cfg: dict, hogql: str) -> dict:
    url = "%s/api/projects/%s/query/" % (str(cfg["api_host"]).rstrip("/"), cfg["project_id"])
    body = json.dumps({"query": {"kind": "HogQLQuery", "query": hogql},
                       "refresh": "force_blocking"}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": "Bearer %s" % cfg["personal_api_key"],
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed https host from config
        return json.loads(resp.read().decode("utf-8"))


def build_query(args: argparse.Namespace, app: str | None) -> str:
    days = max(1, min(int(args.days), 365))
    where = ["timestamp > now() - interval %d day" % days]
    if app:
        where.append("properties.app = '%s'" % app)
    cond = " and ".join(where)
    if args.cmd == "summary":
        return ("select event, count() as events, count(distinct person_id) as people "
                "from events where %s group by event order by events desc limit 200" % cond)
    if args.cmd == "trend":
        return ("select toDate(timestamp) as day, count() as events from events "
                "where %s and event = '%s' group by day order by day" % (cond, args.event))
    if args.cmd == "props":
        return ("select properties.%s as value, count() as events from events "
                "where %s and event = '%s' group by value order by events desc limit 100"
                % (args.prop, cond, args.event))
    if args.cmd == "failures":
        return ("select event, properties.reason as reason, count() as events from events "
                "where %s and (event like '%%_failed' or event = '$exception') "
                "group by event, reason order by events desc limit 100" % cond)
    return args.hogql


def render(result: dict) -> str:
    cols = result.get("columns") or []
    rows = result.get("results") or []
    if not rows:
        return "(no rows)"
    table = [[str(c) for c in cols]] + [["" if v is None else str(v) for v in r] for r in rows]
    widths = [max(len(r[i]) for r in table) for i in range(len(table[0]))]
    lines = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(r)) for r in table]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app", help="filter on the `app` property (default: the catalogue's App id; 'all' for none)")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--json", action="store_true", help="print the raw JSON reply")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("summary")
    t = sub.add_parser("trend")
    t.add_argument("event")
    pr = sub.add_parser("props")
    pr.add_argument("event")
    pr.add_argument("--prop", required=True)
    sub.add_parser("failures")
    q = sub.add_parser("query")
    q.add_argument("hogql")
    args = p.parse_args(argv)

    app = args.app if args.app else catalogue_app_id(Path.cwd())
    if app == "all":
        app = None
    if app is not None and not _SAFE_APP.match(app):
        print("analytics: app id %r is not a plain slug" % app, file=sys.stderr)
        return 1
    for name in ("event", "prop"):
        value = getattr(args, name, None)
        pattern = _SAFE_EVENT if name == "event" else _SAFE_PROP
        if value is not None and not pattern.match(value):
            print("analytics: %s %r is not a plain snake_case name" % (name, value), file=sys.stderr)
            return 1

    cfg = load_config()
    if not cfg.get("project_id") or not cfg.get("personal_api_key"):
        print("analytics: no query credentials (set project_id and personal_api_key in "
              "~/.dark-army/analytics.json) — no data yet", file=sys.stderr)
        return 2
    try:
        result = run_query(cfg, build_query(args, app))
    except urllib.error.HTTPError as exc:
        print("analytics: PostHog answered %s" % exc.code, file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError, ValueError) as exc:
        print("analytics: query failed: %s" % exc, file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2) if args.json else render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
