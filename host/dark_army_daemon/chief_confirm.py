"""The confirming entry, the pure half: its id, its words, its wire form and
its cleaning (`docs/chief-agent.md`, *The confirming entry*).

A clear risky answer the person typed without full proof waits here for one
press. It is kept beside the queue, never in it, and holds ids, digests and
choices only; every word drawn is composed from the live question.
"""

from __future__ import annotations

import hashlib
import json

PREFIX = "confirm-"
MAX_MEMBERS = 8
WHO = "Dark Army"
HEAD = "Do what you typed in the chat?"
YES = "Yes, do this"
NO = "No, leave them open"


def is_confirm(ident) -> bool:
    return str(ident or "").startswith(PREFIX)


def _member(raw):
    """One kept member with every key checked, or None."""
    if not isinstance(raw, dict):
        return None
    ident, number = raw.get("ask_id"), raw.get("number")
    option, text = raw.get("option"), raw.get("text")
    digest, parts = raw.get("digest"), raw.get("parts") or []
    if not (isinstance(ident, str) and 0 < len(ident) <= 64
            and isinstance(digest, str) and 0 < len(digest) <= 32
            and type(number) is int and 0 < number < 10000
            and type(option) is int and 0 <= option <= 4
            and isinstance(text, str) and len(text) <= 1000
            and isinstance(parts, list) and len(parts) <= 4):
        return None
    pairs = []
    for pair in parts:
        if not (isinstance(pair, (list, tuple)) and len(pair) == 2
                and type(pair[0]) is int and 0 <= pair[0] <= 4
                and isinstance(pair[1], str) and len(pair[1]) <= 1000):
            return None
        pairs.append([pair[0], pair[1]])
    return {"ask_id": ident, "number": number, "digest": digest,
            "option": option, "parts": pairs, "text": text,
            "card": raw.get("card") is True}


def clean(raw):
    """`{at, members}` as kept, or None when there is nothing sound in it."""
    if not isinstance(raw, dict) or not isinstance(raw.get("members"), list):
        return None
    at = raw.get("at")
    if isinstance(at, bool) or not isinstance(at, (int, float)) \
            or not 0 <= at < 4e9:
        return None
    members = [m for m in map(_member, raw["members"]) if m]
    return {"at": float(at), "members": members[:MAX_MEMBERS]} \
        if members else None


def entry_id(confirm: dict, members: list) -> str:
    """Any change to what would be pressed is a new id, and so is an entry
    opened again, so an old press's answer is never read for it."""
    body = json.dumps(
        [confirm.get("at"),
         [[m["ask_id"], m["digest"], m["option"], m["parts"], m["text"]]
          for m in members]], sort_keys=True)
    return PREFIX + hashlib.sha256(
        body.encode("utf-8", "replace")).hexdigest()[:16]


def _choice(member: dict, item: dict) -> str:
    # Imported here: `chief` imports this module.
    from . import chief
    if member["parts"]:
        return chief.multi_answer_text(
            item.get("questions") or [], [tuple(p) for p in member["parts"]])
    return chief.answer_words(item, member["option"], member["text"])


def words(rows: list) -> str:
    """The question: each choice first and whole, then what it answers.
    `rows` is `[(member, live item)]`. No agent's words can close a quote or
    start a line."""
    from .daemon_test_limits import plain
    out = [HEAD]
    for member, item in rows:
        asked = item.get("asked") or item.get("question")
        out.append(f"{member['number']}. Your answer: "
                   f"\u201c{plain(_choice(member, item))}\u201d "
                   f"To: {plain(asked)}")
    return "\n".join(out)


def wire(confirm: dict, rows: list) -> dict:
    """The entry as `chief_asks_snapshot` draws it, every key present."""
    return {
        "id": entry_id(confirm, [m for m, _i in rows]), "who": WHO,
        "question": words(rows), "about": "",
        "options": [{"label": YES, "detail": ""}, {"label": NO, "detail": ""}],
        "at": float(confirm.get("at") or 0.0), "lane": "blocking",
        "source": "chief", "group": "confirm", "group_label": WHO,
        "group_bulk": False, "expires_at": 0.0, "card_id": "",
        "snoozed_until": 0.0, "questions": [], "link": "", "ready": ""}
