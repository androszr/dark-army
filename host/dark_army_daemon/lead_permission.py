"""What a Lead Agents tab may press, card by card (`docs/chief-agent.md`,
*What a hand-off may do*).

A permission is a record on one card, held by one Lead tab together with that
tab's own terminal. It is given when a hand-off listing the card is typed
there, when the tab files a card for the work, or when a press lands in a
hand-off that lists no cards; it lasts until the card is finished, removed,
taken back, moved to another Lead or ended by the start switch. It is not the
record that says the Chief Agent waits for a report.

Pure: the record's tolerant reader, the decision table, card references and
the refusals' words. No clock, no I/O. The daemon half is
`daemon_lead_permission.LeadPermissionMixin`.
"""

from __future__ import annotations

#: The states of one card's record.
HELD = "held"
TAKEN_BACK = "taken_back"
STATES = (HELD, TAKEN_BACK)
#: How a card came to be held.
HOWS = ("listed", "filed", "pressed")
#: The most cards one tab holds, and the most records kept in all.
MAX_HELD_PER_TAB = 24
MAX_GRANTS = 96
#: The most filing windows kept (one per tab).
MAX_WORK = 16
#: The most cards one hand-off lists, and the shortest id prefix it takes.
MAX_HANDED_CARDS = 12
MIN_PREFIX = 8

#: A `takes_back` that cannot be read as one instruction.
TAKE_BACK_ALL_NEEDS_TAB = "name the Lead to take every card back from"
HANDED_AND_TAKEN_REFUSAL = ("one card cannot be handed over and taken back "
                            "in the same call")

# --- the refusals -----------------------------------------------------------

NOT_HANDED_WORDS = (
    "you do not hold \u201c{title}\u201d ({cid}): the Chief Agent has not "
    "handed it to this tab.{asked} End your turn; he answers here. Do not "
    "ask the person.")
ASKED_WORDS = " Dark Army has asked him."
TAKEN_BACK_WORDS = ("the Chief Agent took \u201c{title}\u201d back from this "
                    "tab. Stop working on it.")
FINISHED_WORDS = "\u201c{title}\u201d is finished; nothing is left to press on it."
SWITCHED_OFF_WORDS = (
    "Dark Army may not start work right now, and that ends every hand-off. "
    "End your turn with one plain line.")
NO_LIVE_HANDOFF_WORDS = (
    "this needs a hand-off you are working on now. End your report on "
    "\u201cFor the Chief Agent to settle:\u201d with what you need.")


def refusal(reason: str, title: str, card_id: str, asked: bool = False) -> str:
    """The words for a `decide` answer of no, to a Lead tab."""
    title = " ".join(str(title or "").split())[:90]
    cid = str(card_id or "")[:8]
    if reason == TAKEN_BACK:
        return TAKEN_BACK_WORDS.format(title=title)
    if reason == "finished":
        return FINISHED_WORDS.format(title=title)
    if reason == "switched_off":
        return SWITCHED_OFF_WORDS
    return NOT_HANDED_WORDS.format(title=title, cid=cid,
                                   asked=ASKED_WORDS if asked else "")


# --- the decision -----------------------------------------------------------


def decide(*, lead: bool, switch_on: bool, card_id: str, grant, tab: str,
           terminal: str, live, finished: bool) -> tuple:
    """`(may, reason)` for one press on one card. The first row that fits
    answers (`docs/chief-agent.md`). `grant` is the card's record or `None`;
    `live` is the tab's hand-off that is being worked on (never a revoked
    one) or `None`. A live record with no `kind` reads as a hand-off."""
    if not lead:
        return False, "not_lead"
    if not switch_on:
        return False, "switched_off"
    mine = bool(grant) and bool(terminal) and grant.get("tab") == tab \
        and grant.get("terminal") == terminal
    live = live or {}
    if (mine and grant.get("state") == TAKEN_BACK) \
            or card_id in (live.get("taken") or ()):
        return False, TAKEN_BACK
    if mine and grant.get("state") == HELD and not finished:
        return True, "handed"
    if live:
        kind = live.get("kind") or "handoff"
        if kind == "milestone" and card_id and live.get("card") == card_id:
            return True, "milestone"
        # `[]` on an answer is one whose rights were taken back while it
        # waited; it stays an answer, so a replacing hand-off keeps it.
        if kind in ("handoff", "answer") and live.get("cards") is None:
            return True, "turn"
    if finished:
        return False, "finished"
    return False, "not_handed"


# --- card references --------------------------------------------------------


def resolve_refs(refs, cards, finished=None) -> tuple:
    """`(ids, error)` for the cards a call names: each a full id, or a prefix
    of at least `MIN_PREFIX` characters naming exactly one. An unknown,
    ambiguous or (with `finished`) finished card refuses the whole list."""
    if not isinstance(refs, (list, tuple)):
        return [], "cards is a list of card ids"
    if len(refs) > MAX_HANDED_CARDS:
        return [], (f"name at most {MAX_HANDED_CARDS} cards in one hand-off; "
                    "nothing was done")
    by_id = {str(c.get("id") or ""): c for c in cards or ()
             if isinstance(c, dict) and c.get("id")}
    out: list = []
    for raw in refs:
        ref = str(raw or "").strip()
        if not ref:
            return [], "an empty card id; nothing was done"
        hits = [ref] if ref in by_id else (
            [cid for cid in by_id if cid.startswith(ref)]
            if len(ref) >= MIN_PREFIX else [])
        if not hits:
            return [], (f"no card has the id {ref[:40]} (give the full id, or "
                        f"at least {MIN_PREFIX} characters); nothing was done")
        if len(hits) > 1:
            return [], (f"{ref[:40]} names {len(hits)} cards; give more of "
                        "the id; nothing was done")
        if finished is not None and finished(by_id[hits[0]]):
            title = " ".join(str(by_id[hits[0]].get("title") or "").split())
            return [], (f"\u201c{title[:90]}\u201d is finished; there is "
                        "nothing to hand over; nothing was done")
        if hits[0] not in out:
            out.append(hits[0])
    return out, ""


def mentioned_only(message: str, cards, listed, finished) -> list:
    """The open cards whose short id the message names and the list does
    not."""
    text = str(message or "")
    out = []
    for c in cards or ():
        if not isinstance(c, dict):
            continue
        cid = str(c.get("id") or "")
        if (len(cid) >= MIN_PREFIX and cid not in listed
                and cid[:MIN_PREFIX] in text and not finished(c)):
            out.append(c)
    return out


def card_words(card: dict) -> str:
    """`"Title" (id8)`."""
    title = " ".join(str((card or {}).get("title") or "").split())[:70]
    return f"\u201c{title}\u201d ({str((card or {}).get('id') or '')[:8]})"


# --- the file ---------------------------------------------------------------


def _number(value) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError, OverflowError):
        return 0.0


def clean_grants(raw) -> dict:
    """`{card id: {tab, terminal, label, at, how, state, typed}}`, oldest
    first. A bad entry, an empty tab or terminal and an unknown state or
    origin are dropped; over the caps the oldest go."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for cid, rec in raw.items():
        if not isinstance(cid, str) or not cid or not isinstance(rec, dict):
            continue
        tab = rec.get("tab")
        terminal = rec.get("terminal")
        if not (isinstance(tab, str) and tab
                and isinstance(terminal, str) and terminal):
            continue
        state = rec.get("state")
        how = rec.get("how")
        if state not in STATES or how not in HOWS:
            continue
        out[cid[:64]] = {
            "tab": tab[:32], "terminal": terminal[:64],
            "label": str(rec.get("label") or "")[:40],
            "at": _number(rec.get("at")), "how": how, "state": state,
            "typed": rec.get("typed") is True}
    kept: dict = {}
    held: dict = {}
    for cid in sorted(out, key=lambda c: -out[c]["at"]):       # newest first
        rec = out[cid]
        if rec["state"] == HELD:
            if held.get(rec["tab"], 0) >= MAX_HELD_PER_TAB:
                continue
            held[rec["tab"]] = held.get(rec["tab"], 0) + 1
        if len(kept) >= MAX_GRANTS:
            break
        kept[cid] = rec
    return {cid: kept[cid]
            for cid in sorted(kept, key=lambda c: kept[c]["at"])}


def clean_work(raw) -> dict:
    """`{tab: {terminal, at, open}}`; an entry with no terminal is dropped."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for tab, rec in raw.items():
        if not isinstance(tab, str) or not tab or not isinstance(rec, dict):
            continue
        terminal = rec.get("terminal")
        if not isinstance(terminal, str) or not terminal:
            continue
        out[tab[:32]] = {"terminal": terminal[:64],
                         "at": _number(rec.get("at")),
                         "open": rec.get("open") is True}
    newest = sorted(out, key=lambda t: out[t]["at"])[-MAX_WORK:]
    return {t: out[t] for t in newest}


def over_cap(grants: dict, tab: str, finished_ids=()) -> list:
    """The card ids to drop so that `tab` holds at most `MAX_HELD_PER_TAB`
    and `MAX_GRANTS` records are kept: a finished card first, then the
    oldest."""
    done = set(finished_ids)

    def order(ids):
        return sorted(ids, key=lambda c: (c not in done, grants[c]["at"]))

    held = [c for c, g in grants.items()
            if g["tab"] == tab and g["state"] == HELD]
    drop = order(held)[:max(0, len(held) - MAX_HELD_PER_TAB)]
    rest = [c for c in grants if c not in drop]
    drop += order(rest)[:max(0, len(rest) - MAX_GRANTS)]
    return drop
