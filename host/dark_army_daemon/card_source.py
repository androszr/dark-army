"""Who added a card: the owner, a Dark Army workflow, the analytics review or
an agent's papercut report.

A papercut card (`filed_by == 'papercut'`, an agent's report of friction in its
tools) reads as `papercut`, whatever its author: `filed_by` wins.

Pure and stdlib. The contract is `docs/card-sources.md`. Two stored facts
decide it: `cards.author` (`'user'` for every API write, the filing session's
id for every channel `dark_army_add_card`) and `cards.filed_by` (v40, written
by `BoardStore.create` alone: `'analytics'` for a card the daily analytics
review filed, `''` otherwise). Nothing is backfilled: the source is derived.
"""

from __future__ import annotations

import re

SOURCES = ("owner", "workflow", "analytics", "papercut")

FILED_BY_ANALYTICS = "analytics"

#: The fixed `author` of a card Dark Army filed itself: a tool suggestion
#: (`daemon_repo_economy.py`) and a landed merge's cleanup card
#: (`merge_cleanup.py`). Never a session id, so no session's author rung can
#: claim it; it reads `workflow` by the rule below, and the snapshot names it
#: `AUTHOR_DARK_ARMY_NAME`.
AUTHOR_DARK_ARMY = "dark-army"

AUTHOR_DARK_ARMY_NAME = "Dark Army"

FILED_BY_PAPERCUT = "papercut"

#: A plan the Scout Agent ordered from what he read (`docs/scout-agent.md`). It reads
#: `workflow`, and only the person starts it (`scout_start_refusal`).
FILED_BY_SCOUT = "scout"

FINDING_KINDS = ("improve", "rebuild", "add", "track")

FINDING_KEY_RE = r"^(improve|rebuild|add|track):[a-z0-9_]{1,64}$"

PAPERCUT_KEY_RE = (r"^papercut:(skill|brief|hook|tool|doc|other):"
                   r"[a-z0-9][a-z0-9._-]{0,63}$")

_FINDING_KEY = re.compile(FINDING_KEY_RE)
_PAPERCUT_KEY = re.compile(PAPERCUT_KEY_RE)


def finding_key(kind, event) -> str:
    """`<kind>:<event>` when it passes `FINDING_KEY_RE`, else `''`."""
    key = "%s:%s" % (str(kind or "").strip().lower(),
                     str(event or "").strip().lower())
    return key if _FINDING_KEY.fullmatch(key) else ""


def clean_filed_by(value) -> str:
    """`''`, `'analytics'`, `'papercut'` or `'scout'`; else `''`."""
    if value in (FILED_BY_ANALYTICS, FILED_BY_PAPERCUT, FILED_BY_SCOUT):
        return value
    return ""


def clean_finding_key(value) -> str:
    text = str(value or "")
    if _FINDING_KEY.fullmatch(text) or _PAPERCUT_KEY.fullmatch(text):
        return text
    return ""


def source_of(card) -> str:
    """`analytics`, `papercut`, `workflow` or `owner` for a card dict."""
    if not isinstance(card, dict):
        return "owner"
    if card.get("filed_by") == FILED_BY_ANALYTICS:
        return "analytics"
    if card.get("filed_by") == FILED_BY_PAPERCUT:
        return "papercut"
    if card.get("filed_by") == FILED_BY_SCOUT:
        return "workflow"
    author = card.get("author")
    if isinstance(author, str) and author not in ("", "user"):
        return "workflow"
    return "owner"
