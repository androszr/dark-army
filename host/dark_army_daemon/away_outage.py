"""Has the away link been broken long enough to say so?

Pure: a connector's `health_snapshot` in, an outage or ``None`` out. The
daemon owns what is published and when (`docs/transport-contract.md`,
*Connector health and polling*).
"""

#: How long a non-``ok`` standing lasts before the person is told. Long enough
#: to skip a relay redeploy or a Wi-Fi change.
AWAY_OUTAGE_SECONDS = 300.0

#: How long this Mac must have been back online before the held notice goes
#: out: longer than one mailbox poll and its retry, so a link that was down
#: only because the Mac was offline answers first and nobody is told.
NOTICE_SETTLE_SECONDS = 60.0

_CAUSES = {
    "no_answer": "The relay is not answering",
    "refused": "The relay refuses this Mac's password or clock",
    "error": "The relay is answering with an error",
    "no_pass": "No push password is stored on this Mac",
    "unconfigured": "The relay has no password set up",
    "bad_address": "The saved relay address cannot work",
}
_STANDING_REASONS = {"no-pass": "no_pass", "unconfigured": "unconfigured",
                     "bad-address": "bad_address"}


def _reason(health: dict) -> str | None:
    state = health.get("state")
    if state == "failing":
        status = int(health.get("status") or 0)
        if status == 0:
            return "no_answer"
        return "refused" if status == 401 else "error"
    return _STANDING_REASONS.get(state)


def judge(health: dict, now_wall: float, *, socket_ok: bool = False,
          raised: bool = False) -> dict | None:
    """``{"reason", "line", "since"}`` or ``None``.

    ``raised``: an outage is already shown, so it stays while the link is
    not ``ok``, whatever the current standing's own age (a change of cause
    restarts that clock). ``socket_ok``: the socket lane still works, so only
    the notifications, which travel by the mailbox, are lost.
    """
    reason = _reason(health or {})
    if reason is None:
        return None
    lasted = float(health.get("failing_for") or 0.0)
    if not raised and lasted < AWAY_OUTAGE_SECONDS:
        return None
    consequence = ("so notifications are not reaching your phone"
                   if socket_ok else
                   "so your phone cannot reach this Mac away from home")
    return {"reason": reason, "line": f"{_CAUSES[reason]}, {consequence}.",
            "since": now_wall - lasted}
