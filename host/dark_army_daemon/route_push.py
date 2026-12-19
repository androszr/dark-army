"""The three buzzes that open a page on the phone: a scout report attached to a
card (`scouting`), a card's merge stopped on a conflict (`worktrees`) and a
card parked on a decision (`needs`, one per question).

The leg is `BobDaemon._push_phone_alerts`' rule in a smaller body: gated by
the `phone_push` preference, the away consent (`remote_access`) and a built
connector, read at the moment of use. The payload is a closed set — fixed
title words, the badge, a kind word and one `route` word from `ROUTES`. It
carries no report text, path, card id or card title: a tap opens a page the
phone already holds behind its own Face ID gate, and the page names the rest.
No verb is added to `LAN_ACTIONS` / `REMOTE_ACTIONS`; the push is outbound.
"""
from __future__ import annotations

import asyncio

from . import relay

#: route word -> (banner title, kind word). The words are fixed here, never
#: composed from a card or a report. `kind` only picks the sound.
ROUTES = {
    "scouting": ("Scout report ready", "finished"),
    "worktrees": ("A merge needs you", "attention"),
    "needs": ("A decision is waiting on you", "attention"),
}


def send(daemon, route: str) -> str:
    """Buzz every token-holding phone with `route`. On the loop. One word for
    what became of it: `bad_route`, `push_off`, `remote_off`, `no_connector`,
    `no_loop`, `no_devices` or `sent:<n>`. Never raises."""
    if route not in ROUTES:
        return "bad_route"
    if not getattr(daemon, "phone_push_enabled", True):
        return "push_off"
    if not getattr(daemon, "remote_access_enabled", False):
        return "remote_off"
    connector = getattr(daemon, "_relay_connector", None)
    if connector is None:
        return "no_connector"
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return "no_loop"
    title, kind = ROUTES[route]
    waiting = (getattr(daemon, "_agents_snapshot_cache", None) or {}).get("waiting") or []
    body = {"title": title, "badge": len(waiting), "kind": kind, "route": route}
    sent = 0
    for device_id in relay.channel_ids():
        if relay.push_token(device_id) is None:
            continue
        sent += 1
        loop.create_task(connector.push_alert(device_id, dict(body)))
    return f"sent:{sent}" if sent else "no_devices"
