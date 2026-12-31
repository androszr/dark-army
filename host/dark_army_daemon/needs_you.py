"""What needs the person, counted once (`docs/session-state-contract.md`,
*The need-you number*).

The daemon's copy of the rule both apps list by (`Inbox.items` on the Mac,
`PhoneInbox.items` on the phone). The three are held equal by one table,
`tests/fixtures/needs_you_cases.json`; a new kind starts there. Pure and
stdlib-only: it sorts no session (`session_stats.categorize` did) and reads
no file, so the loop may call it on every push.
"""

from __future__ import annotations

from . import inbox_ack, live_activity

#: Wire kind -> (group, rank): Swift's `InboxWireKind`. Groups: 0 answer,
#: 1 look, 2 stopped.
RANKS = {
    "permission": (0, 0), "question": (0, 1), "ended_work": (1, 2),
    "manual_check": (1, 3), "waiting": (2, 4), "start_asked": (0, 5),
    "review_picks": (0, 6), "merge_trip": (1, 7), "setting_proposed": (0, 8),
    "decision": (0, 9),
}
#: Review run states whose own entry stands for the run's stopped terminal
#: (`ReviewRules.coveredStates`).
COVERED_REVIEW_STATES = frozenset({"picks", "done"})


def admits(*, waiting: bool, notified: bool, prompted: bool, asked: bool,
           staff: bool) -> bool:
    """Whether a live row is an entry — `Inbox.admits`, term for term. A
    staff chat that has only finished talking blocks nobody, so it needs a
    prompt or something it asked."""
    if prompted:
        return True
    return (waiting or notified) and (asked or not staff)


def _dicts(rows) -> list:
    return [r for r in rows if isinstance(r, dict)] \
        if isinstance(rows, (list, tuple)) else []


def entries(*, agents, notified=(), prompts=(), cards=(), trips=(),
            proposals=(), review_runs=(), staff=(), acks=()) -> list[dict]:
    """The ranked list, one entry per subject, and one per open permission
    question. Every argument is the published wire shape; ``staff`` is the
    staff session ids."""
    agents = agents if isinstance(agents, dict) else {}
    notified = {str(s) for s in notified or () if s}
    asks: dict[str, list] = {}
    for prompt in _dicts(prompts):
        asks.setdefault(str(prompt.get("session_id") or ""), []).append(prompt)
    asks.pop("", None)
    prompted = set(asks)
    staff = set(staff or ())
    runs = _dicts(review_runs)
    covered = {str(r.get("session_id") or "") for r in runs
               if r.get("state") in COVERED_REVIEW_STATES} - {""}
    out: list[dict] = []

    def add(kind, key, title, *, project="", session_id="", material="",
            fp=None, prompt=None):
        prompt = prompt or {}
        asked = prompt.get("asked_at")
        out.append({
            "request_id": str(prompt.get("request_id") or ""),
            "asked_at": asked if isinstance(asked, (int, float)) else 0,
            "kind": kind, "key": key, "session_id": session_id,
            "project": str(project or ""), "title": title,
            "mac_only": kind == "setting_proposed",
            "fp": inbox_ack.fingerprint(kind, material) if fp is None else fp})

    seen: set[str] = set()
    present: set[str] = set()
    for bucket in live_activity.LIVE_BUCKETS:
        for row in _dicts(agents.get(bucket)):
            sid = str(row.get("session_id") or "")
            if not sid or sid in seen:
                continue
            seen.add(sid)
            ours = live_activity.is_staff(row, staff)
            if not admits(waiting=bucket == "waiting", notified=sid in notified,
                          prompted=sid in prompted, asked=live_activity.asked(row),
                          staff=ours):
                continue
            title = str(row.get("nickname") or row.get("name") or sid)
            project = "" if ours else row.get("project")
            question = inbox_ack.question_material(inbox_ack.question_list(row))
            if sid in prompted:
                for prompt in asks[sid]:
                    add("permission", "s:" + sid, title, project=project,
                        session_id=sid, material="", prompt=prompt)
                continue
            elif question:
                kind, material = "question", question
            elif sid in covered:
                continue        # the run's own entry carries it
            else:
                kind, material = "waiting", ""
            add(kind, "s:" + sid, title, project=project, session_id=sid,
                material=material)
    for rows in agents.values():
        present.update(str(r.get("session_id") or "") for r in _dicts(rows))
    for sid in sorted(prompted - present):
        for prompt in asks[sid]:
            add("permission", "s:" + sid, sid, session_id=sid, prompt=prompt)

    seen_cards: set[str] = set()
    for card in _dicts(cards):
        cid = str(card.get("id") or "")
        if not cid or cid in seen_cards:
            continue
        seen_cards.add(cid)
        found = inbox_ack.card_kind_and_fp(card)
        if found is None:
            continue
        kind, fp = found
        # An asked start is a card nobody has started: it stands for no
        # session.
        add(kind, "c:" + cid, str(card.get("title") or "") or "Untitled card",
            project=card.get("project"), fp=fp,
            session_id="" if kind == "start_asked"
            else str(card.get("session_id") or ""))
    for run in runs:
        rid = str(run.get("id") or "")
        if run.get("state") != "picks" or not rid:
            continue
        add("review_picks", "r:" + rid,
            "Review · " + str(run.get("project") or run.get("root") or ""),
            project=run.get("project"),
            session_id=str(run.get("session_id") or ""),
            material=inbox_ack.review_picks_material(
                rid, run.get("findings_at")))
    for trip in _dicts(trips):
        root = str(trip.get("root") or "")
        if root:
            add("merge_trip", "p:" + root, "Automatic starts paused",
                project=trip.get("project"),
                material=inbox_ack.merge_trip_material(
                    root, trip.get("tripped_at")))
    for proposal in _dicts(proposals):
        setting = str(proposal.get("setting") or "")
        sentence = str(proposal.get("sentence") or "")
        if setting and sentence:
            add("setting_proposed", "g:" + setting, sentence,
                material=inbox_ack.setting_proposed_material(
                    proposal.get("id")))

    # Dismissals first, so a dismissed card lets its session back in; a
    # permission is never dismissed, whatever a file on disk says.
    hidden = inbox_ack.ack_set(acks)
    out = [e for e in out if e["kind"] in inbox_ack.NEVER_KINDS
           or (e["key"], e["kind"], e["fp"]) not in hidden]
    out.sort(key=lambda e: (RANKS[e["kind"]],
                            live_activity.title_key(e["title"]),
                            e["key"], e["asked_at"], e["request_id"]))
    kept: list[dict] = []
    taken: set[str] = set()
    for entry in out:
        sid = entry["session_id"]
        # Every open question stands; a session's other entries give way.
        if sid and sid in taken and entry["kind"] != "permission":
            continue
        taken.add(sid)
        kept.append(entry)
    return kept


def compose(listed) -> dict:
    """The published `needs_you` section: numbers and project names, never a
    title, a question, a session id or a key."""
    listed = list(listed or ())
    counts: dict[str, int] = {}
    for entry in listed:
        counts[entry["project"]] = counts.get(entry["project"], 0) + 1
    return {
        "available": True,
        "count": len(listed),
        "mac_only": sum(1 for e in listed if e["mac_only"]),
        "projects": [{"name": name, "count": counts[name]}
                     for name in sorted(counts, key=lambda n: (n == "", n))],
    }


def held_by(listed) -> str:
    """What the number is made of, for `needs_you_cleared`: a session's own
    entry is `agents`, anything else `cards`."""
    kinds = {"agents" if e["key"].startswith("s:") else "cards"
             for e in listed or ()}
    return "both" if len(kinds) > 1 else (kinds.pop() if kinds else "")
