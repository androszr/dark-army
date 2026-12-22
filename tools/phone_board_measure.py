#!/usr/bin/env python3
"""Is a per-card delta on the phone's `state` read worth building?

The phone downloads the whole board again whenever any one card changes. A
per-card delta (the panel's `?cards=delta`, extended to the sealed `state`
read) would send only the changed cards. This tool answers *how much it
would save* before anything is built: it listens to the Mac's own live feed,
or replays a recorded one, and for every board change it measures

* the whole board, as the phone receives it (`phone_picture`'s board,
  counted the way the sealed envelope carries it, `_embedded_bytes`);
* the delta the panel's rule would send instead (the changed cards,
  `card_order`, `cards_delta: true`, the other board keys whole);
* which card keys moved (`run_health`, `run_figures`, `link_state`, ...).

and prints one JSON summary line last, so a test and the card note can quote
it:

    cd host && .venv/bin/python ../tools/phone_board_measure.py \\
        --live 600 --record /path/to/board-frames.jsonl
    cd host && .venv/bin/python ../tools/phone_board_measure.py \\
        --frames /path/to/board-frames.jsonl

``projected_saving_pct`` is the share of the board's hourly download a delta
saves, given that the phone still asks for one whole picture a minute
(`PhoneClient.fullStateFloor`, 60 s) at the 4 s home cadence:

    100 * C * (W - D) / (W * (C + 60))        per hour

with ``C`` the board changes per hour and ``W`` / ``D`` the median whole and
delta sizes. The plan's gate: stage 2 is built only at 30 or more.

Reads only: ``--live`` GETs the loopback event stream (an ungated read), and
nothing here writes to the Mac or touches a real state directory.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOST = REPO / "host"

# Importing the daemon package must never reach the real home folder.
sys.path.insert(0, str(HOST))
sys.path.insert(0, str(HOST / "tests"))

import state_fence  # noqa: E402

# A test loads this tool into its own process, which conftest has fenced.
if "dark_army_daemon" not in sys.modules:
    state_fence.isolate("phone-board-measure")

from dark_army_daemon import api_server  # noqa: E402

FULL_STATE_FLOOR_PER_HOUR = 60  # one whole picture a minute


def _stripped_cards(board: dict):
    """card id -> clock-stripped card, or None when any id is missing or
    repeats (the panel's rule: such a board always rides whole)."""
    cards = board.get("cards") if isinstance(board, dict) else None
    if not isinstance(cards, list):
        return None
    out: dict = {}
    for card in cards:
        cid = card.get("id") if isinstance(card, dict) else None
        if not isinstance(cid, str) or not cid or cid in out:
            return None
        out[cid] = api_server._news(
            card, api_server._CLOCK_FIELDS | api_server._POLL_ECHO_FIELDS)
    return out


def measure_change(prev: dict, board: dict) -> dict:
    """What one board change costs whole and as a delta, and what moved."""
    whole_board = api_server.phone_picture({"board": board}).get("board", board)
    whole = api_server._embedded_bytes(whole_board)
    before, after = _stripped_cards(prev), _stripped_cards(whole_board)
    if before is None or after is None:
        # Unkeyable: the panel path sends the whole board, so no saving.
        return {"whole": whole, "delta": whole, "keys": [], "whole_only": True,
                "in_progress": False}
    cards = whole_board["cards"]
    changed = [c for c in cards if after[c["id"]] != before.get(c["id"])]
    delta_board = dict(whole_board, cards=changed)
    delta_board[api_server.CARD_ORDER_KEY] = [c["id"] for c in cards]
    delta_board[api_server.CARDS_DELTA_KEY] = True
    delta = min(api_server._embedded_bytes(delta_board), whole)
    keys: set = set()
    for c in changed:
        old, new = before.get(c["id"]) or {}, after[c["id"]]
        keys |= {k for k in set(old) | set(new) if old.get(k) != new.get(k)}
    return {
        "whole": whole, "delta": delta, "keys": sorted(keys),
        "whole_only": False,
        "in_progress": any(c.get("column_name") == "in_progress"
                           for c in changed),
    }


def summarise(frames: list) -> dict:
    """`frames` is [(seconds, board)] in arrival order; the first is the
    attach frame, the baseline, never a change."""
    changes = []
    prev = None
    for _, board in frames:
        if prev is not None and board != prev:
            changes.append(measure_change(prev, board))
        prev = board
    minutes = (frames[-1][0] - frames[0][0]) / 60.0 if len(frames) > 1 else 0.0
    keys: dict = {}
    for c in changes:
        for k in c["keys"]:
            keys[k] = keys.get(k, 0) + 1
    out = {
        "minutes": round(minutes, 2),
        "board_changes": len(changes),
        "changes_per_minute": round(len(changes) / minutes, 3) if minutes else 0.0,
        "live_card_seen": any(c["in_progress"] for c in changes),
        "median_whole_bytes": 0, "median_delta_bytes": 0,
        "median_saving_pct": 0.0, "projected_saving_pct": 0.0,
        "changed_keys": dict(sorted(keys.items(), key=lambda kv: -kv[1])),
    }
    if not changes or not minutes:
        return out
    whole = statistics.median(c["whole"] for c in changes)
    delta = statistics.median(c["delta"] for c in changes)
    per_hour = len(changes) / minutes * 60
    out["median_whole_bytes"] = int(whole)
    out["median_delta_bytes"] = int(delta)
    out["median_saving_pct"] = round(statistics.median(
        100 * (c["whole"] - c["delta"]) / c["whole"] for c in changes), 1)
    out["projected_saving_pct"] = round(
        100 * per_hour * (whole - delta)
        / (whole * (per_hour + FULL_STATE_FLOOR_PER_HOUR)), 1)
    return out


def read_frames(path: Path) -> list:
    """A recorded JSONL: one `{"t": seconds, "board": {...}}` per line."""
    frames = []
    for line in path.read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            frames.append((float(row["t"]), row["board"]))
    return frames


def capture_live(seconds: float, record: Path | None) -> list:
    """The loopback event stream for `seconds`, every frame carrying `board`.

    The one place a URL is built. `?sections=changed&done=review` is the
    phone's own variant of the board, and a slim frame carries the board only
    when it changed."""
    url = ("http://127.0.0.1:%d/api/events?sections=changed&done=review"
           % api_server.API_PORT)
    frames: list = []
    started = time.monotonic()
    sink = record.open("w") if record else None
    try:
        with urllib.request.urlopen(url, timeout=30) as stream:
            for raw in stream:
                now = time.monotonic() - started
                if now >= seconds:
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data: "):
                    continue
                board = json.loads(line[6:]).get("board")
                if isinstance(board, dict):
                    frames.append((now, board))
                    if sink:
                        sink.write(json.dumps({"t": now, "board": board}) + "\n")
                        sink.flush()
    except (TimeoutError, OSError):
        pass  # the window closed on a quiet stream; what arrived is the sample
    finally:
        if sink:
            sink.close()
    if frames:
        # The window is the wall-clock one, not the last frame's.
        frames.append((min(seconds, time.monotonic() - started), frames[-1][1]))
    return frames


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", type=float, metavar="SECONDS")
    mode.add_argument("--frames", type=Path, metavar="PATH")
    ap.add_argument("--record", type=Path, metavar="PATH")
    args = ap.parse_args(argv)
    frames = capture_live(args.live, args.record) if args.live \
        else read_frames(args.frames)
    summary = summarise(frames)
    print("frames with a board: %d over %.1f minutes" % (len(frames), summary["minutes"]))
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
