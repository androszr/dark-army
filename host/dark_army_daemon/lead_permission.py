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

#: Where a held card stands, for the order it is let go in (`over_cap`):
#: one that only waits goes before one queued, and that before one being
#: built or waiting for its merge.
WAITING = 0
QUEUED = 1
BUSY = 2
#: The cards a let-go or refusal line names by title, the title's length, and
#: the longest the whole line is.
NAMED_CARDS = 5
NAMED_TITLE_CHARS = 40
LET_GO_CHARS = 640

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


def _let_go_key(rec, finished=False, where=WAITING) -> tuple:
    """The one order records are let go in, for the limit (`over_cap`) and
    for the file (`clean_grants`): a finished card first, then a typed
    take-back, held cards by stage and age, and an untyped take-back last,
    since it still refuses its tab's direct Start. `typed` may be absent."""
    if rec["state"] != TAKEN_BACK:
        kind = 1
    else:
        kind = 0 if rec.get("typed") else 2
    return (not finished, kind, where, rec["at"])


def clean_grants(raw) -> dict:
    """`{card id: {tab, terminal, label, at, how, state, typed}}`, oldest
    first. A bad entry, an empty tab or terminal and an unknown state or
    origin are dropped. Over `MAX_HELD_PER_TAB` a tab's oldest held cards
    go; over `MAX_GRANTS` in all, `_let_go_key` says which."""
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
        kept[cid] = rec
    order = sorted(kept, key=lambda c: _let_go_key(kept[c]))
    for cid in order[:max(0, len(kept) - MAX_GRANTS)]:
        del kept[cid]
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


def stage(card) -> int:
    """`BUSY`, `QUEUED` or `WAITING` for one card row; an unknown card is
    `WAITING`. A finished card is taken out by `finished_ids` first, so a
    Done card here is one with something left to merge."""
    card = card or {}
    if (str(card.get("link_state") or "") in ("dispatching", "live")
            or str(card.get("column_name") or "") in ("in_progress", "done")):
        return BUSY
    if str(card.get("queue_state") or "") == "queued":
        return QUEUED
    return WAITING


def over_cap(grants: dict, tab: str, finished_ids=(), stages=None,
             terminal: str = "") -> list:
    """The card ids to drop so that `tab` holds at most `MAX_HELD_PER_TAB`
    and `MAX_GRANTS` records are kept: a finished card first, then a
    take-back the person has typed after (it holds nothing), then held cards
    by `stages`, oldest first. An untyped take-back still refuses its tab's
    direct Start, so it goes last, when nothing else is left. With
    `terminal`, only records on that terminal count towards the tab's
    limit, as the tab holds them."""
    done = set(finished_ids)
    stages = stages or {}

    def order(ids):
        return sorted(ids, key=lambda c: _let_go_key(
            grants[c], c in done, stages.get(c, WAITING)))

    held = [c for c, g in grants.items()
            if g["tab"] == tab and g["state"] == HELD
            and (not terminal or g["terminal"] == terminal)]
    drop = order(held)[:max(0, len(held) - MAX_HELD_PER_TAB)]
    rest = [c for c in grants if c not in drop]
    drop += order(rest)[:max(0, len(rest) - MAX_GRANTS)]
    return drop


#: Stands for a tab with no terminal yet: it holds nothing but what is given.
_NO_TERMINAL = "\x00new"


def _holds_on(grants: dict, cid: str, tab: str, terminal: str) -> bool:
    g = grants.get(cid)
    return bool(g) and g["state"] == HELD and g["tab"] == tab \
        and g["terminal"] == terminal


def would_drop(grants: dict, tab: str, terminal: str, ids, incoming,
               finished_ids=(), stages=None) -> list:
    """The held, unfinished cards that would be let go if `tab` were given
    `incoming` (hand-offs on their way) and then `ids`. `[]` when `ids`
    brings nothing the tab does not hold or await already. Changes nothing."""
    terminal = terminal or _NO_TERMINAL
    coming = list(dict.fromkeys(incoming or ()))
    new = [c for c in dict.fromkeys(ids or ())
           if c not in coming and not _holds_on(grants, c, tab, terminal)]
    if not new:
        return []
    after = dict(grants)
    at = max((g["at"] for g in grants.values()), default=0.0)
    for cid in coming + new:
        if _holds_on(after, cid, tab, terminal):
            continue
        at += 1.0
        after[cid] = {"tab": tab, "terminal": terminal, "at": at,
                      "state": HELD}
    done = set(finished_ids)
    return [c for c in over_cap(after, tab, done, stages, terminal)
            if after[c]["state"] == HELD and c not in done]


def stopping(grants: dict) -> set:
    """The untyped take-backs: each still takes a place among `MAX_GRANTS`."""
    return {c for c, g in grants.items()
            if g["state"] == TAKEN_BACK and not g.get("typed")}


def room(grants: dict, tab: str, terminal: str, incoming,
         finished_ids=()) -> int:
    """How many more cards `tab` can be given with nothing let go."""
    terminal = terminal or _NO_TERMINAL
    done = set(finished_ids)
    everyone = {c for c, g in grants.items() if g["state"] == HELD}
    mine = {c for c in everyone if _holds_on(grants, c, tab, terminal)}
    coming = set(incoming or ())
    kept = everyone | stopping(grants)
    return max(0, min(MAX_HELD_PER_TAB - len((mine | coming) - done),
                      MAX_GRANTS - len((kept | coming) - done)))


def names(cards) -> str:
    """The cards a line names: the first `NAMED_CARDS` with their titles, the
    rest by short id, so all of them can be handed over from the line. A card
    another Lead held says whose it was (`held_by`)."""
    out = []
    rest = []
    for n, card in enumerate(cards or ()):
        cid = str(card.get("id") or "")[:8]
        whose = str(card.get("held_by") or "")
        whose = f", {whose}\u2019s" if whose else ""
        title = " ".join(str(card.get("title") or "").split())
        if len(title) > NAMED_TITLE_CHARS:
            title = title[:NAMED_TITLE_CHARS - 1].rstrip() + "\u2026"
        if n >= NAMED_CARDS:
            rest.append(cid + whose)
        elif title:
            out.append(f"\u201c{title}\u201d ({cid}{whose})")
        else:
            out.append(f"a card ({cid}{whose})")
    if rest:
        out.append(f"and {len(rest)} more ({', '.join(rest)})")
    return ", ".join(out)


def _room_words(rooms) -> str:
    return ", ".join(f"{label} {n}" for label, n in rooms or () if n > 0)


def let_go_words(who: str, cards, rooms) -> str:
    """The one line for cards already let go, without its opening mark. Past
    `LET_GO_CHARS` (mark included) the rooms go, never a name."""
    cards = list(cards)
    one = len(cards) == 1
    head = (f"{who} was full, so "
            f"{'1 card was' if one else f'{len(cards)} cards were'} let go: "
            f"{names(cards)}. No Lead holds {'it' if one else 'them'} now.")
    tail = " Hand over again what is still wanted."
    free = _room_words(rooms)
    with_rooms = f"{head} Room: {free}.{tail}" if free else head + tail
    return with_rooms if len(with_rooms) + 2 <= LET_GO_CHARS else head + tail


def full_refusal(label: str, holds: int, cards, rooms, *, new_lead: int = 0,
                 waiting: int = 0, overall: int = 0,
                 taken: int = 0) -> str:
    """The answer to a hand-off a full Lead cannot take. `label` empty: no
    Lead was named and none has room. `overall`: the cards all Leads hold,
    when that limit is what stops it, and `taken` the take-backs still
    taking a place in it."""
    cards = list(cards)
    free = _room_words(rooms)
    if new_lead > 0:
        more = f"a new Lead {new_lead} (name no tab)"
        free = f"{free}, {more}" if free else more
    free = f"Room now: {free}" if free else "No Lead has room now"
    go = f"this would let {len(cards)} go: {names(cards)}"
    coming = (f" and {waiting} more {'is' if waiting == 1 else 'are'} on "
              f"{'its' if waiting == 1 else 'their'} way to it"
              if waiting else "")
    if overall or taken:
        still = (f" and {taken} taken back still take a place until the "
                 "person types into that tab" if taken else "")
        why = (f"the Leads hold {overall} of the {MAX_GRANTS} cards they can "
               f"between them{still}, so {go}")
    elif label:
        why = (f"{label} holds {holds} of the {MAX_HELD_PER_TAB} cards it "
               f"can{coming}, so {go}")
    else:
        why = ("no Lead has room for these cards and no other can be opened; "
               f"at best {go}")
    if taken:
        how = "Hand over fewer, or wait for a held card to finish"
    elif label and not overall:
        how = ("Hand them to a Lead with room, split them, or take cards back "
               "first")
    else:
        how = "Split them or take cards back first"
    return f"nothing was handed over: {why}. {free}. {how}"
