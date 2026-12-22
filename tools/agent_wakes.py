#!/usr/bin/env python3
"""What woke the Chief Agent and the Leads on a day, and what it cost.

    python3 tools/agent_wakes.py --day 2026-12-22 [--against 2026-12-21]

Reads `history.db` read-only; the counting is `dark_army_daemon.agent_wakes`.
"""

from __future__ import annotations

import argparse
import datetime
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

from dark_army_daemon import agent_wakes  # noqa: E402
from dark_army_daemon.paths import HISTORY_PATH  # noqa: E402


def _day(value: str) -> str:
    return datetime.date.fromisoformat(value).isoformat()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", type=_day, required=True)
    parser.add_argument("--against", type=_day,
                        help="a second day, shown as the change in percent")
    parser.add_argument("--db", type=Path, default=HISTORY_PATH)
    args = parser.parse_args(argv)
    conn = None
    try:
        conn = sqlite3.connect(f"{args.db.resolve().as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")

        def fold(day):
            return agent_wakes.fold(*agent_wakes.load_day(conn, day), day=day)

        print(agent_wakes.render(
            args.day, fold(args.day), args.against or "",
            fold(args.against) if args.against else None))
        if not agent_wakes.caught_up(conn):
            print("\nDark Army is still reading older records: these figures "
                  "can rise.")
    except sqlite3.Error as exc:
        print(f"There is no wake-up count in {args.db} yet ({exc}).")
        return 1
    finally:
        if conn is not None:
            conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
