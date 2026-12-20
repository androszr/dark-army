"""The Chief Agent — Bob, the one conversation a person delegates through.

Bob is the top of Dark Army's org chart (`plans/2026-12-20-chief-agent.md`):
the person talks to him, and he hands the work down — cards on the board,
starts, Lead Agents and Support Agents — and keeps the person told about
everything that happens below him. He **never writes code**; his brief says
so, and nothing he is pre-approved for edits a file.

He is a Lead Agents tab of a third kind (`open_mission_tab(chief=True)`),
so every guard, the pty broker's adoption and the record are Lead
Agents's own; what differs is the brief, the opening prompt, the display
name, the pre-approved tools and three verbs only he may call:
`dark_army_start_card`, `dark_army_review_merge` and `dark_army_delegate`. This module is pure: the
constants, the tool grant and the briefing's diff and words. The daemon half
is `daemon_chief.ChiefMixin`.

**Bob is a persona name**, and `test_product_name.py` lets the bare word
stand only in the closed list of files that draw him.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import channel_server, mission

#: The person-facing role and the persona.
NAME = "Chief Agent"
PERSONA = "Bob"
#: The tab name on the record, on Comm's strip and on the rail.
TAB_NAME = "Bob"
#: The CLI's `--name` (the terminal title, `/resume`, Remote Control).
DISPLAY_NAME = "Bob \u2014 Chief Agent"
#: The `claude --agent` name.
AGENT_NAME = "chief-agent"
AGENT_DESCRIPTION = (
    "Bob, Dark Army's Chief Agent: the person delegates everything "
    "through him. He files and starts cards, hands work to Lead Agents "
    "and Support Agents, and keeps the person told about everything "
    "happening. He never writes code himself."
)
BRIEF_RELPATH = "docs/chief-agent-brief.md"

#: The last option of every status interview (`NEXT_QUESTION`): the
#: person's way of saying "nothing now" without typing.
STAND_BY = "Stand by for now"

#: What Bob does after every status he gives — the opening briefing, a
#: relayed BRIEFING and any answer to "what is going on": one
#: `AskUserQuestion` interview proposing the next steps, his recommendation
#: first and `STAND_BY` last.
NEXT_QUESTION = (
    "Then ask what next with one AskUserQuestion (header \"Next\"): up to "
    "three concrete next steps you propose — review & merge a finished "
    "card, start a card, hand something to Lead Agents or Support Agents "
    "— your recommendation first, and \"" + STAND_BY + "\" as the last "
    "option.")

#: Said in a briefing that carries a delegate's question: the person is
#: told what the work was about, not only a tab, a commit or a branch.
ABOUT_RULE = (
    "When you put a \u2753 question to the person, open it with one plain "
    "sentence saying what that card or task was about (the line's "
    "\"about:\"), never only a tab id, a commit hash or a branch.")

OPENING_PROMPT = (
    "Introduce yourself as Bob, the Chief Agent, in one line, then give "
    "the person a short briefing of what is happening right now from the "
    "Bearings digest. " + NEXT_QUESTION + " Delegate every piece of work; "
    "never write code yourself."
)

#: The line his chat's **Status & next** button types, Mac and phone
#: (`CommRules.chiefStatus`, pinned word for word by `test_comm_rules.py`).
#: The sealed door counts a phone press by matching it exactly
#: (`api_server._track_phone_comm`); the words themselves are never sent.
STATUS_LINE = (
    "Status and next steps: brief me on what is happening right now from "
    "the Bearings digest, needs-you first, then ask what next with one "
    "AskUserQuestion headed Next: up to three concrete next steps you "
    "propose, your recommendation first, and Stand by for now as the last "
    "option.")

#: The row name before anybody asked him anything, and the prefix after.
READY_NAME = "Bob - Ready"
TITLE_PREFIX = "[Chief]: "

#: Every tool of Dark Army's own channel server, pre-approved for Bob alone:
#: "everything within Dark Army". Each verb still re-checks its caller and
#: its target at the daemon, and the ones a person must press — Start on a
#: card Bob only asks for, Apply on a setting — stay the person's.
CHANNEL_RULE = f"mcp__{channel_server.CURRENT_NAME}"

#: The longest delegation Bob may hand down in one call.
MAX_DELEGATION_CHARS = 2000
#: Who Bob may hand work to.
DELEGATES = ("mission", "support")
#: The most Lead Agents conversations on Claude (the main tab and its
#: extras) Bob keeps busy at once: when every one is working and fewer than
#: this are open, he opens one more rather than queue behind a busy one.
MAX_LEAD_AGENTS = 4
#: How long a hand-off waits for its tab to be ready — a `/clear` to finish,
#: or a tab Bob just opened to finish its opening turn — before it gives up
#: and tells Bob.
DELIVERY_WAIT_SECONDS = 240
#: How long a hand-off to a *named* tab that is busy waits in that tab's
#: line before Dark Army gives up and tells Bob. A busy tab is the main tab
#: building something, so this is hours, not minutes: the line, not Bob's
#: memory, carries the work until the tab finishes (20 Dec 2026: the named
#: tab refused "still busy", and Bob told the person "queued" with nothing
#: queued anywhere).
QUEUED_WAIT_SECONDS = 3 * 3600
#: The most hand-offs one tab's line holds.
MAX_QUEUED_PER_TAB = 6
#: How a delegate asks the person anything: never `AskUserQuestion` (only
#: Bob interviews the person), but a block at the end of its report that
#: starts with this, which Dark Army carries to Bob as an urgent line.
ASK_MARKER = "Question for the Chief Agent:"

#: The briefing's pacing: a person-waiting change goes out after at most
#: `URGENT_SECONDS`, everything else is gathered for `DIGEST_SECONDS`.
TICK_SECONDS = 30
URGENT_SECONDS = 60
DIGEST_SECONDS = 600
#: The most lines one briefing carries; the rest is counted.
MAX_LINES = 24
#: How long a delegation waits for its answer before it is forgotten.
DELEGATION_TTL_SECONDS = 6 * 3600
#: The longest quote of a delegate's last words.
QUOTE_CHARS = 600

BRIEFING_HEAD = "BRIEFING"


def allowed_tools(root, projects=()) -> tuple:
    """Lead Agents' narrowing grant plus Dark Army's whole channel
    server. Never `Edit`, `Write` or a wider `Bash`: Bob delegates code."""
    return (*mission.allowed_tools(root, projects), CHANNEL_RULE)


def brief_path(root) -> Path:
    return Path(str(root)) / BRIEF_RELPATH


def read_brief(root) -> tuple[str, str]:
    """`mission.read_brief`'s contract, for Bob's own brief."""
    return mission.read_brief(root, relpath=BRIEF_RELPATH, who=NAME)


def row_name(request: str, generated: str = "") -> str:
    """Bob's row name: `READY_NAME` until a person asked something, then
    `TITLE_PREFIX` and at most `mission.TITLE_WORDS` words."""
    request = " ".join(str(request or "").split())
    if not request:
        return READY_NAME
    source = " ".join(str(generated or "").split()) or request
    words = source.split()[:mission.TITLE_WORDS]
    return TITLE_PREFIX + " ".join(words).rstrip(" .,:;…")


def delegation_text(target: str, message: str) -> str:
    """The words a delegate receives, as its own person's message: who sent
    it, that the answer travels back on its own, and that a question for the
    person goes to Bob, never to the person."""
    who = "Lead Agents" if target == "mission" else "Support Agents"
    return (f"From Bob, the Chief Agent, on the person's behalf, to "
            f"{who}: {message.strip()} \u2014 When you are done, end with a "
            "short report; Dark Army hands it back to Bob. Never ask the "
            "person anything yourself (no AskUserQuestion): if you need a "
            f"decision, end your report with \"{ASK_MARKER}\" and the "
            "question with up to three options, your recommendation first.")


def who_of(target: str, label: str = "") -> str:
    """`Lead Agents` / `Support Agents`, with the tab when there is one."""
    who = "Lead Agents" if target == "mission" else "Support Agents"
    return f"{who} ({label})" if label else who


# --- the briefing ----------------------------------------------------------


def _one_line(text, limit: int = 90) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"


def needs_plan(card) -> bool:
    """Whether Start would be refused for want of a plan: a Prep card with
    no `plan_path` that is not a scout (a scout starts without one). Pure.

    20 Dec 2026: Bob pressed Start on an unplanned Prep card, was refused,
    and asked the person how to get it going — nothing had told him the
    card had no plan."""
    if not isinstance(card, dict):
        return False
    return (str(card.get("column_name") or "") == "prep"
            and not str(card.get("plan_path") or "").strip()
            and str(card.get("kind") or "") != "scout")


def card_marks(cards) -> dict:
    """`{id: (column, link_state, health, title, project, review_phase,
    merge_state, review_verdict, needs_plan)}` for every card the board
    snapshot carries. Positions 5–7 follow a Review & merge press step by
    step; the last is `needs_plan`."""
    out = {}
    for card in cards or ():
        if not isinstance(card, dict):
            continue
        cid = str(card.get("id") or "")
        if not cid:
            continue
        health = card.get("run_health")
        klass = str(health.get("class") or "") if isinstance(health, dict) else ""
        out[cid] = (str(card.get("column_name") or ""),
                    str(card.get("link_state") or ""), klass,
                    _one_line(card.get("title"), 70),
                    str(card.get("project") or ""),
                    str(card.get("review_merge_phase") or ""),
                    str(card.get("merge_state") or ""),
                    str(card.get("review_verdict") or ""),
                    needs_plan(card))
    return out

#: What a briefing says of a Prep card Start would refuse for want of a
#: plan, and when the plan arrives.
NO_PLAN_WORDS = " \u2014 no plan yet: plan it before Start"
PLAN_ATTACHED_PREFIX = "\U0001f4c4 Plan attached, ready to start: "
#: What `dark_army_start_card` adds to a refusal of an unplanned Prep card.
NO_PLAN_HINT = ("This card has no plan yet, so it cannot start. Plan it "
                "first: hand \"/buildidea\" for this card (title and id) to "
                "Lead Agents with dark_army_delegate; a briefing line saying "
                "\"Plan attached\" tells you when it can start.")


def waiting_marks(agents, skip=()) -> dict:
    """`{session_id: (name, project, question)}` for every session waiting
    on a person, Bob's own (`skip`) left out."""
    out = {}
    rows = (agents or {}).get("waiting") if isinstance(agents, dict) else None
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        sid = str(row.get("session_id") or "")
        if not sid or sid in skip:
            continue
        q = row.get("question") if isinstance(row.get("question"), dict) else {}
        out[sid] = (_one_line(row.get("name") or row.get("nickname"), 50),
                    str(row.get("project") or ""),
                    _one_line(q.get("text") or row.get("ask_note")
                              or row.get("last_summary"), 110))
    return out


_COLUMN_WORDS = {"prep": "Prep", "backlog": "Backlog",
                 "in_progress": "In progress", "done": "Done"}

#: A Review & merge press, step by step (`review_merge_phase`).
_REVIEW_PHASE_LINES = {
    "waiting": "\u22ef Review & merge waiting its turn",
    "reviewing": "\U0001f50d Review & merge reviewing",
    "approved": "\u2714 Review said SHIP, merging",
}
#: How a merge ended (`merge_state`); every one but `merged` is the
#: person's call, so it is urgent.
_MERGE_STOP_WORDS = {"conflict": "a conflict", "checks_failed": "a failed check",
                     "blocked": "blocked"}


def _review_lines(before: tuple, mark: tuple, label: str) -> tuple[list, bool]:
    """What a Review & merge press did since the last look. Pure."""
    lines: list = []
    urgent = False
    phase, merge, verdict = mark[5:8]
    was = before[5:8] if len(before) >= 8 else ("", "", "")
    if phase and phase != was[0] and phase in _REVIEW_PHASE_LINES:
        lines.append(f"{_REVIEW_PHASE_LINES[phase]}: {label}")
    if merge != was[1]:
        if merge == "merged":
            lines.append(f"\u2934 Merged: {label}")
        elif merge in _MERGE_STOP_WORDS:
            urgent = True
            lines.append(f"\u26d4 Merge stopped on {_MERGE_STOP_WORDS[merge]}: "
                         f"{label} \u2014 the person's call")
    if verdict == "stop" and was[2] != "stop":
        urgent = True
        lines.append(f"\u26d4 Review said STOP: {label} \u2014 the person's call")
    return lines, urgent


def diff(prev_cards: dict, cur_cards: dict, prev_wait: dict,
         cur_wait: dict) -> tuple[list, bool]:
    """`(lines, urgent)`: what changed between two looks, in the person's
    words, and whether any of it waits on the person. Pure."""
    lines: list = []
    urgent = False
    for sid, (name, project, ask) in cur_wait.items():
        if sid in prev_wait:
            continue
        urgent = True
        where = f" ({project})" if project else ""
        tail = f" \u2014 {ask}" if ask else ""
        lines.append(f"\u23f3 NEEDS YOU: {name or 'a session'}{where}{tail}")
    for cid, mark in cur_cards.items():
        column, link, health, title, project = mark[:5]
        where = f" ({project})" if project else ""
        before = prev_cards.get(cid)
        unplanned = len(mark) > 8 and bool(mark[8])
        if before is None:
            lines.append(f"\uff0b New card in {_COLUMN_WORDS.get(column, column)}: "
                         f"{title}{where}{NO_PLAN_WORDS if unplanned else ''}")
            continue
        if (len(before) > 8 and before[8] and not unplanned
                and column in ("prep", "backlog")):
            lines.append(f"{PLAN_ATTACHED_PREFIX}{title}{where}")
        if before[0] != column:
            if column == "done":
                lines.append(f"\u2713 Done: {title}{where}")
            elif column == "in_progress":
                lines.append(f"\u25b8 Started: {title}{where}")
            else:
                lines.append(f"\u21c4 Moved to {_COLUMN_WORDS.get(column, column)}: "
                             f"{title}{where}")
        if health == "worrying" and before[2] != "worrying":
            urgent = True
            lines.append(f"\u26a0 Worrying run: {title}{where}")
        review, review_urgent = _review_lines(before, mark, f"{title}{where}")
        lines.extend(review)
        urgent = urgent or review_urgent
    for cid, mark in prev_cards.items():
        if cid not in cur_cards and mark[0] != "done":
            lines.append(f"\u2212 Removed: {mark[3]}")
    return lines, urgent


def answer_line(target: str, words: str, label: str = "") -> str:
    return (f"\u21a9 {who_of(target, label)} answered: "
            f"{_one_line(words, QUOTE_CHARS)}")


def asks(words: str) -> bool:
    """Whether a delegate's last words end on a question for Bob."""
    return ASK_MARKER.lower() in str(words or "").lower()


#: The longest gist of what a delegate's work was about.
GIST_CHARS = 200
_ASKED_RE = re.compile(r"\*\*Asked:\*\*\s*(.+)")
_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s")


def gist(words) -> str:
    """One plain sentence saying what a delegate's work was about, from the
    report above its question: the `**Asked:**` line of a `## Work done`
    report, else the report's first prose line, cut at its first sentence.
    Empty when the report has nothing above the question. Pure.

    20 Dec 2026: the quote started at the marker, so Bob asked the person
    about "61c7b82 on main" with no word of what the work was."""
    text = str(words or "")
    at = text.lower().find(ASK_MARKER.lower())
    report = text[:at] if at >= 0 else text
    m = _ASKED_RE.search(report)
    if m:
        line = m.group(1)
    else:
        line = next((row.strip() for row in report.splitlines()
                     if row.strip() and not row.strip().startswith(
                         ("#", "|", "```", "---", "<!--"))), "")
    line = line.replace("**", "").replace("`", "").strip()
    line = _SENTENCE_END_RE.split(line, 1)[0]
    return _clip(line, GIST_CHARS)


def ask_line(target: str, words: str, label: str = "") -> str:
    """A delegate the person spoke to directly ends on a question: carried to
    Bob, who alone asks the person. The quote starts at the marker, after one
    sentence of what the work was about (`gist`), so his question can say it."""
    text = str(words or "")
    about = gist(text)
    at = text.lower().find(ASK_MARKER.lower())
    if at > 0:
        text = text[at:]
    head = f"\u2753 {who_of(target, label)} asks"
    if about:
        head += f" (about: {about})"
    return f"{head}: {_one_line(text, QUOTE_CHARS)}"


#: The queue of questions waiting on the person (`state["open_asks"]`).
MAX_OPEN_ASKS = 12
MAX_ASK_OPTIONS = 4
_OPTION_RE = re.compile(r"^\s*\d+[.)]\s+(.+)$")


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"


def parse_ask(words) -> dict:
    """`{question, options:[{label, detail}]}` from the block that starts at
    `ASK_MARKER`. The question is the first line after the marker; options are
    the numbered lines after it (at most `MAX_ASK_OPTIONS`), each split on the
    first ` \u2014 ` or ` - ` into a label and its detail. Pure; garbage gives
    `{question: "", options: []}`, never a raise."""
    empty = {"question": "", "options": []}
    try:
        text = str(words or "")
        at = text.lower().find(ASK_MARKER.lower())
        if at < 0:
            return empty
        body = text[at + len(ASK_MARKER):]
        rows = body.splitlines()
        inline = rows[0].strip() if rows else ""
        rest = rows[1:]
        if not inline:
            while rest and not rest[0].strip():
                rest.pop(0)
            inline = rest.pop(0).strip() if rest else ""
        options = []
        for row in rest:
            m = _OPTION_RE.match(row)
            if not m:
                continue
            label, detail = m.group(1).strip(), ""
            for sep in (" \u2014 ", " - "):
                if sep in label:
                    label, detail = label.split(sep, 1)
                    break
            options.append({"label": _clip(label, 80),
                            "detail": _clip(detail, 160)})
            if len(options) >= MAX_ASK_OPTIONS:
                break
        return {"question": _clip(inline, QUOTE_CHARS), "options": options}
    except Exception:
        return empty


def render(lines: list) -> str:
    """One briefing, as Bob receives it. Dark Army's own words, never the
    person's: Bob turns it into a well-formatted update."""
    shown = list(lines[:MAX_LINES])
    more = len(lines) - len(shown)
    if more > 0:
        shown.append(f"\u2026 and {more} more")
    about = (" " + ABOUT_RULE) if any(
        str(line).startswith("\u2753") for line in shown) else ""
    return (f"{BRIEFING_HEAD} from Dark Army \u2014 tell the person what "
            "changed, formatted for reading, needs-you first. "
            + NEXT_QUESTION + about + "\n"
            + "\n".join(shown))
