#!/usr/bin/env python3
"""Print the live board as a goal's pilot needs it: the goal's own cards, then
the project's other open cards (to reuse or supersede, never duplicate).

`GET /api/board` with no `card=` is the Done archive, not the live board, so a
pilot that reads it sees only finished cards. The live cards are in
`GET /api/state` under `board.cards`; this reads that.

Usage: python3 goal_board.py [goal-card-id]
The id defaults to the one in BOB_COMPANION_ORIGIN (`card-start|<id>|...`),
which Dark Army sets in the session a goal card's START opens. Standard
library only.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request

OPEN = ("in_progress", "backlog", "prep")


def goal_id_from_env(origin: str) -> str:
    parts = origin.split("|")
    return parts[1] if len(parts) > 1 and parts[0] == "card-start" else ""


def fetch_cards(port: str) -> list[dict]:
    url = f"http://127.0.0.1:{port}/api/state"
    with urllib.request.urlopen(url, timeout=10) as resp:
        state = json.load(resp)
    board = state.get("board") or {}
    return list(board.get("cards") or [])


def render(cards: list[dict], goal_id: str) -> str:
    goal = next((c for c in cards if c.get("id") == goal_id), None)
    if goal is None:
        return f"No card with id {goal_id!r} on the live board."
    project = goal.get("project", "")
    lines = [f"# {goal.get('title', '')} ({goal.get('column_name', '')}) — {project}", ""]
    # The goal card's own line: for a standing loop it carries the number, its
    # limit, the open cards against the cap and the week's end.
    if goal.get("goal_line"):
        lines += [str(goal["goal_line"]), ""]

    mine = [c for c in cards if c.get("goal_id") == goal_id]
    lines.append("## This goal's cards")
    if not mine:
        lines.append("(none)")
    for c in mine:
        step = str(c.get("route_step") or "")
        mark = (f"step {step} " if step.isdigit()
                else "replaced " if step == "replaced" else "")
        lines.append(f"- {mark}[{c.get('column_name', '')}] {c.get('title', '')}  id={c.get('id', '')}")
        for key in ("dependency_line", "dispatch_error", "close_note"):
            if c.get(key):
                lines.append(f"    {key}: {c[key]}")
    lines.append("")

    others = [
        c for c in cards
        if c.get("project") == project and c.get("id") != goal_id
        and c.get("goal_id") != goal_id and c.get("column_name") in OPEN
    ]
    lines.append(f"## Other open cards in {project} (reuse or supersede; do not duplicate)")
    if not others:
        lines.append("(none)")
    for column in OPEN:
        for c in others:
            if c.get("column_name") == column:
                lines.append(f"- [{column}] {c.get('title', '')}  id={c.get('id', '')}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    goal_id = argv[1] if len(argv) > 1 else goal_id_from_env(os.environ.get("BOB_COMPANION_ORIGIN", ""))
    if not goal_id:
        print("Give the goal card's id: python3 goal_board.py <id>", file=sys.stderr)
        return 2
    port = os.environ.get("BOB_COMPANION_API_PORT", "19874")
    try:
        cards = fetch_cards(port)
    except OSError as exc:
        print(f"Dark Army's board could not be read on port {port}: {exc}", file=sys.stderr)
        return 1
    print(render(cards, goal_id))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
