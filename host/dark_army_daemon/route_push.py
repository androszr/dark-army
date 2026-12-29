"""The three buzzes that open a page on the phone (and, apart from them, the
one for an answer that did not arrive, `answer_not_arrived`): a scout report attached to a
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
    body = {"title": title, "badge": daemon._needs_you_count(), "kind": kind, "route": route}
    sent = 0
    for device_id in relay.channel_ids():
        if relay.push_token(device_id) is None:
            continue
        sent += 1
        loop.create_task(connector.push_alert(device_id, dict(body)))
    return f"sent:{sent}" if sent else "no_devices"


#: The buzz for a card's answer that did not reach its agent. Fixed words and
#: the card's own name: never the question or the answer, and no `route`.
ANSWER_TITLE = "Your answer did not arrive"
ANSWER_NEED = "Open the card to see why, then press Send now"
ANSWER_NEED_AGAIN = "Open the card to see why, then press Send again"
ANSWER_NEED_WINDOW = "Close the window in its terminal, then press Send now"


#: The same buzz for an answer no card holds: it names the session only.
SESSION_ANSWER_NEED = "Open it to see what is waiting"


def session_answer_not_arrived(daemon, session_id: str, device: str) -> str:
    """Buzz the one phone that sent an answer which was refused after a wait,
    behind `answer_not_arrived`'s gates. Fixed words, the session id and the
    work's name: never the question, the answer or the reason."""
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
    if device not in relay.channel_ids() or relay.push_token(device) is None:
        return "no_devices"
    body = {"title": ANSWER_TITLE, "badge": daemon._needs_you_count(),
            "kind": "attention", "session_id": str(session_id),
            "need": SESSION_ANSWER_NEED}
    work = str(daemon._compose_push_work([{"session_id": session_id}]) or "")
    if work:
        body["work"] = work
    loop.create_task(connector.push_alert(device, body))
    return "sent:1"


def answer_not_arrived(daemon, card: dict, window: bool) -> str:
    """Buzz every token-holding phone once for `card`, behind `send`'s gates
    and answering with its words. A receipt, where the decision diary can
    write one, lets the tap open the card. On the loop; never raises."""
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
    card_id = str(card.get("id") or "")
    body = {"title": ANSWER_TITLE, "badge": daemon._needs_you_count(),
            "kind": "attention", "card_id": card_id,
            "need": (ANSWER_NEED_WINDOW if window else
                     ANSWER_NEED_AGAIN
                     if card.get("decision_delivery") == "unconfirmed"
                     else ANSWER_NEED)}
    work = str(card.get("title") or "")
    if work:
        body["work"] = work
    capture = getattr(daemon, "_decisions", None)

    async def post(device_id: str) -> None:
        facts = dict(body)
        if capture is not None:
            identities = await capture.call("targets", card_ids=[card_id])
            receipt = (await capture.call("receipt", device_id, identities)
                       if identities else None)
            if receipt:
                facts.update(destination_version=1, receipt_id=receipt)
        await connector.push_alert(device_id, facts)

    sent = 0
    for device_id in relay.channel_ids():
        if relay.push_token(device_id) is None:
            continue
        sent += 1
        loop.create_task(post(device_id))
    return f"sent:{sent}" if sent else "no_devices"
