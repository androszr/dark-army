"""The rule behind "a card agent's question goes to its Lead first"
(`docs/chief-agent.md`, *A card's question goes to its Lead first*).

Pure: the record, the stages, what moves a question up, who started a turn
and the round limit. No clock, no I/O; `daemon_lead_route.py` does the work.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import chief, goals, session_stats
from .chief import _PERSONS_RE, CHIEF_ANSWER_SECONDS, LEAD_ANSWER_SECONDS

STAGE_LEAD = "lead"
STAGE_CHIEF = "chief"
STAGE_PERSON = "person"
#: The stages in which the question is quiet: nothing red, nothing buzzing.
QUIET_STAGES = (STAGE_LEAD, STAGE_CHIEF)

#: The closed list of reasons a question moves up.
WHYS = ("asked", "no_action", "timeout", "no_lead", "undelivered", "unmoved",
        "rounds", "chief_gone", "backstop", "restart", "person_only")
#: Reasons that always reach the person, whatever the stage.
_TO_PERSON = ("asked", "chief_gone", "backstop", "restart", "person_only")
#: Reasons that only take a question off the Lead.
_OFF_THE_LEAD = ("no_action", "no_lead", "undelivered", "unmoved", "rounds")

#: Which run of a card a session is: building it, or planning it.
RUN_BUILD = "build"
RUN_PLAN = "plan"
#: The card's review or Review & merge session.
RUN_REVIEW = "review"
#: Which of a card's agents a message is for; absent reads as the first.
TARGETS = ("building", "review")


def card_session(card) -> tuple:
    """`(session id, run)` of the agent on this card, `("", "")` for none:
    the one lookup of the card/session join a Lead's acts go by. A planning
    session counts only on a Prep card whose planning link is live: the id
    stays on the card after the plan is attached, so it alone proves
    nothing."""
    card = card or {}
    planner = str(card.get("refine_session_id") or "")
    if (planner and card.get("column_name") == "prep"
            and card.get("refine_state") == "live"
            and str(card.get("kind") or "") != goals.KIND_GOAL):
        return planner, RUN_PLAN
    builder = str(card.get("session_id") or "")
    return (builder, RUN_BUILD) if builder else ("", "")


#: A Lead's act that moves nothing for this long climbs.
UNMOVED_SECONDS = 60
#: A route nobody handed over within this long is the tick's to raise.
HANDOVER_SECONDS = 20
#: How far past its clock a route may sit before the tick raises it.
BACKSTOP_SECONDS = 60
#: How long the Chief Agent may be gone before every quiet route is the
#: person's (he changes session on a restart or an account move).
CHIEF_GONE_SECONDS = 30
#: A turn starting within this long of a Lead's act is the Lead's.
LEAD_CREDIT_SECONDS = 60
#: The most routes one card session opens at the Lead in `ROUND_WINDOW`; the
#: next opens at the Chief Agent, so two agents cannot talk in circles.
MAX_ROUNDS = 4
ROUND_WINDOW_SECONDS = 3600

#: The turns that route. An absent value reads as `person`.
ROUTABLE_TURNS = ("machine", "launch", "lead", "own")


@dataclass
class Route:
    """One question on its way. Memory only: a restart raises whatever lost
    its record."""

    card_id: str
    session_id: str
    ask: str = ""
    #: The card as parked, read while the board is not yet republished.
    card: dict = field(default_factory=dict)
    msg: dict = field(default_factory=dict)
    raised_at: float = 0.0
    stage: str = STAGE_LEAD
    stage_at: float = 0.0
    tab: str = ""
    lead_sid: str = ""
    label: str = ""
    handed_at: float = 0.0
    acted_at: float = 0.0
    ask_id: str = ""
    why: str = ""
    #: The Chief Agent session his line was gathered for.
    told: str = ""
    #: `decision` for a parked question, `question` for a pop-up, which holds
    #: the dialog's id in `dialog`.
    kind: str = "decision"
    dialog: str = ""
    #: `RUN_BUILD`, or `RUN_PLAN` for a planning session's pop-up.
    run: str = RUN_BUILD


# --- whose question it is ----------------------------------------------------
#
# Only a question its agent marked routine may reach a Lead: a parked one by
# `board_queue.decision_marked`, a pop-up by `dialog_routine`. The words below
# are a second guard over one so marked: money, deleting, publishing and
# security stay the person's.

def _any_of(*patterns: str) -> "re.Pattern":
    return re.compile("|".join(patterns), re.I)


#: The words. One pattern a line, so a wording is added or dropped by itself;
#: every one only tightens. Money, deleting and publishing sit on top of
#: `chief._PERSONS_RE`.
_MORE_PERSONS_RE = _any_of(
    # money
    r"\bbill(?:s|ed|ing)?\b", r"\bcharg(?:e|es|ed|ing)\b", r"\binvoic",
    r"\bsubscri", r"\brefund", r"\bpric(?:e|es|ed|ing)\b", r"\bfees?\b",
    r"\bbudget", r"\bpaid\b", r"\bexpens", r"\blicen[cs]", r"\bupgrad",
    r"\bdowngrad", r"\btiers?\b", r"\bseats?\b", r"\brenew", r"\brent(?:s|ed|ing|al)?\b",
    r"\bquota", r"\bcredits?\b", r"\btop(?:ping)? up\b", r"\bsign(?:ing)? up\b",
    r"\bdonat", r"\bsponsor", r"\bhir(?:e|es|ed|ing)\b",
    r"\border(?:s|ed|ing)? (?:a|an|one|two|three|four|five|six|ten|\d+|some|more|another|new)\b",
    r"\bregister\w* (?:\w+ ){0,3}domain",
    # deleting
    r"\brid of\b", r"\bthrow\w* (?:\w+ ){0,3}(?:away|out)\b", r"\bnuk(?:e|es|ed|ing)\b",
    r"\bscrap(?:s|ped|ping)?\b", r"\bshred", r"\bexpunge", r"\bdispos", r"\bcull",
    r"\bbin (?:it|them|the)\b", r"\bblow\w* (?:\w+ )?away\b", r"\btear\w* (?:\w+ )?down\b",
    r"\btak(?:e|es|ing) (?:\w+ ){0,3}(?:down|offline)\b", r"\bkill", r"\buninstall",
    r"\bdecommission", r"\bretir(?:e|es|ed|ing)\b", r"\bempty(?:ing)? (?:the|it|them|out)\b",
    r"\bformat(?:ting)? (?:the )?(?:\w+ )?(?:disk|drive|volume)\b",
    r"\bpurg", r"\btruncat", r"\bunlink", r"\btrash", r"\bprun(?:e|es|ed|ing)\b",
    r"\brm\b", r"\breset", r"\brevert", r"\bclear(?:s|ed|ing)?\b",
    r"\bclean(?:s|ed|ing)? (?:up|out)\b",
    # publishing
    r"\bship(?:s|ped|ping)?\b", r"\bupload", r"\be-?mail", r"\bannounc",
    r"\bpublic", r"\bgo(?:es|ing)? live\b", r"\bsubmit",
    r"\btag(?:s|ged|ging)?\b", r"\bsend", r"\bsent\b", r"\bnewsletter",
    r"\bbroadcast", r"\btweet", r"\bpost(?:s|ed|ing)? (?:\w+ ){0,3}(?:on|to)\b",
    r"\b(?:every|any)(?:one|body)\b", r"\bthe world\b",
    r"\b(?:all|every) (?:\w+ )?(?:customers?|users?|subscribers?)\b",
    r"\bcustomers\b", r"\bvisib\w* (?:to|for)\b",
    r"\brepo(?:sitory)?\b.{0,40}\bvisib", r"\bopen[- ]?sourc",
    r"\broll(?:s|ed|ing)? (?:\w+ )?out\b", r"\brollout", r"\bdistribut",
    r"\blaunch(?:es|ed|ing)? (?:it|this|the (?:site|app|product|campaign|page))\b",
    r"\bprod\b", r"\bproduction\b", r"\bpull request", r"\bPR\b",
    r"\bmerg\w* (?:\w+ ){0,3}(?:into|to) (?:main|master)\b",
)
_SECURITY_RE = _any_of(
    r"\bsecur", r"\binsecur", r"\bpassword", r"\bpasswd\b", r"\bpassphrase",
    r"\bpasscode", r"\bsecrets?\b", r"\btokens?\b", r"\bcredential",
    r"\bkeys?\b", r"\bapi[-_ ]?keys?\b", r"\bkeychain\b", r"\bauth\b",
    r"\bauthenticat", r"\bauthori[sz]", r"\boauth\b", r"\bpermission", r"\bpermit",
    r"\bgrant(?:s|ed|ing)?\b", r"\baccess", r"\bcertificat", r"\bcodesign",
    r"\bsigning\b", r"\bencrypt", r"\bdecrypt", r"\bvulnerab", r"\bexploit",
    r"\bfirewall", r"\bsudo\b", r"\bchmod\b", r"\bchown\b", r"\bssh\b",
    r"\blog ?in\b", r"\bsign ?in\b", r"\bprivacy\b", r"\bprivate\b", r"\bleak",
    r"\bexpos", r"\bbypass", r"\bsandbox", r"\bunsigned\b", r"\btrust",
    r"\b2fa\b", r"\bmfa\b", r"\btwo[- ]factor", r"\bhttps\b", r"\btls\b",
    r"\bssl\b", r"\bcors\b", r"\badmin", r"\broot\b", r"\bwhitelist",
    r"\ballow[- ]?list", r"\bpersonal data\b", r"\bgdpr\b", r"\bpii\b",
    r"\b(?:turn|switch)\w* off\b.{0,30}\b(?:check|validation|verification|protection)",
    r"\bdisabl\w*.{0,30}\b(?:check|validation|verification|protection)",
    r"\ballow (?:this|the) (?:command|tool)\b",
    r"\.env\b", r"--no-verify",
)

#: What makes a closing message ask something.
_ASKING_RE = _any_of(
    r"\?", r"\b(?:shall|should|may|can|could) (?:i|we)\b", r"\b(?:do|would) you\b",
    r"\bwant me\b", r"\blet me know\b", r"\btell me\b",
    r"\bsay (?:the word|yes|so|if)\b", r"\byour (?:call|decision|choice|word|ok)\b",
    r"\bup to you\b", r"\b(?:if|unless|when) you\b", r"\bawait",
    r"\bwaiting (?:for|on) (?:you|your|the person)\b", r"\bconfirm", r"\bapprov",
    r"\bplease\b", r"\breply\b", r"\bchoose\b", r"\bpick one\b",
    r"\bok(?:ay)? to\b", r"\bgo[- ]ahead\b",
)


def asks_anything(text) -> bool:
    """Whether a message asks its reader for something: a turn that parked a
    routine question and then asks another is the person's."""
    words = text if isinstance(text, str) else ""
    return bool(_ASKING_RE.search(words)) or chief.asks(words)


def screen_text(text) -> str:
    """Why `text` is the person's alone, `""` when the word screen passes it.
    No readable words is the person's. The second guard behind the agent's
    routine mark: it only ever sends more to the person."""
    words = text if isinstance(text, str) else ""
    if not words.strip():
        return "unreadable"
    if _SECURITY_RE.search(words):
        return "security"
    if _PERSONS_RE.search(words) or _MORE_PERSONS_RE.search(words):
        return "persons"
    return ""


#: A pop-up question's header that marks it routine (trimmed, any case).
DIALOG_MARK = "routine"


def dialog_routine(raw, reading) -> bool:
    """Whether a pop-up is routine: **every** question headed `Routine`, the
    dialog's id known, nothing cut or left unread and the word screen passing
    every question, option and description. `raw` is the hook message,
    `reading` what was kept of it. Any doubt is False."""
    if not isinstance(reading, dict) or not isinstance(raw, dict):
        return False
    items = reading.get("questions")
    if not str(reading.get("id") or "") or not isinstance(items, list):
        return False
    # At the cap one more may have been left unread.
    if not items or len(items) >= session_stats.MAX_QUESTIONS:
        return False
    listed = raw.get("questions")
    if isinstance(listed, list) and len(listed) != len(items):
        return False
    for item in items:
        if not isinstance(item, dict):
            return False
        header = str(item.get("header") or "").strip().lower()
        if header != DIALOG_MARK:
            return False
        options = list(item.get("options") or ())
        details = [d for d in item.get("details") or () if d]
        for text in [item.get("text"), *options, *details]:
            if (not isinstance(text, str) or text.endswith("\u2026")
                    or screen_text(text)):
                return False
    return True


# --- work for a stopped agent ------------------------------------------------

#: What a closing message's last lines may not speak of.
_HELD_RE = _any_of(
    r"\bdecid", r"\bdecision", r"\bchoos", r"\bchoice", r"\boption",
    r"\bpermission", r"\bpermit", r"\bheld\b", r"\bhold(?:s|ing)?\b",
    r"\bblock(?:s|ed|er|ers|ing)?\b",
)
#: How much of a closing message's end those words are read in.
CLOSING_TAIL_CHARS = 900


def closing_asks(words) -> bool:
    """Whether a stop's closing words leave anything open for the person.
    Markers are read before comments are stripped; unreadable counts."""
    if not isinstance(words, str) or not words.strip():
        return True
    if session_stats._TLDR_RE.search(words) or session_stats._ACTIONS_RE.search(words):
        return True
    if asks_anything(words):
        return True
    if session_stats.quiet_report(words):
        return False
    tail = words[-CLOSING_TAIL_CHARS:]
    return bool(_HELD_RE.search(tail)) or bool(screen_text(tail))


#: What asks the person something, for a turn that ended only to wait for its
#: own background work: no topic words, and nothing a progress line says.
_PERSON_ASKED_RE = _any_of(
    r"\?", r"\b(?:shall|should|may|can|could) (?:i|we)\b",
    r"\b(?:do|would) you\b",
    r"\bwant me\b", r"\blet me know\b", r"\btell me\b",
    r"\bsay (?:yes|so|if|the word)\b",
    r"\byour (?:call|decision|choice|word|ok|approval|answer|go[- ]ahead)\b",
    r"\bup to you\b", r"\bwaiting (?:for|on) (?:you|your|the person)\b",
    r"\bplease (?:confirm|choose|decide|reply|answer|approve|say|pick|tell)\b",
    r"\bpick one\b", r"\bok(?:ay)? to\b",
    r"\bneed your (?:permission|approval|input|ok|decision|answer|word|choice|"
    r"confirmation|go[- ]ahead)\b",
    r"\bneed you to\b", r"\bawait(?:s|ing)? (?:your|the person's)\b",
    r"\b(?:until|before|unless|once) you "
    r"(?:decide|choose|confirm|approve|answer|reply|say|pick|tell)\b",
    # `when you pick` describes a screen; only these ask something of him.
    r"\bwhen you (?:decide|confirm|approve|answer|reply)\b",
    r"\b(?:you|the person) (?:(?:has|have|needs?) to|must) "
    r"(?:decide|choose|confirm|approve|answer|reply|say|pick|tell)\b",
    # An order to the reader: a line or sentence opening with it and naming
    # what to send ("Reply box fixed" names nothing). Never across lines,
    # which would be quadratic on blank ones.
    r"(?m:(?:^[ \t>*-]*|[.!:] +)(?:choose|reply)[ \t]+"
    r"(?=\d|(?:with|between|one|yes)\b|(?-i:[A-Z])\b))",
)


def asks_person(words) -> bool:
    """Whether a parked turn's closing words ask the person something.
    Unreadable counts, and so does either marker."""
    if not isinstance(words, str) or not words.strip():
        return True
    if session_stats._TLDR_RE.search(words) or session_stats._ACTIONS_RE.search(words):
        return True
    return chief.asks(words) or bool(_PERSON_ASKED_RE.search(words))


def question_open(closing, facts: dict, parked: bool = False) -> str:
    """`""` only when it can be told that nothing is open on a stopped agent,
    else why a Lead's words are refused. `closing` is the standing stop's
    closing message, `None` when it cannot be read; `parked` reads it as a
    turn that only waits on its own background work."""
    if facts.get("permission"):
        return "permission"
    if facts.get("dialog") or facts.get("pending"):
        return "question_open"
    if facts.get("failed"):
        return "failed"
    if not isinstance(closing, str) or not closing.strip():
        return "unreadable"
    if (asks_person if parked else closing_asks)(closing):
        return "question_open"
    if facts.get("open_ask") is not False:
        return "asked_earlier"
    return ""


#: The fixed lines Dark Army puts before a Lead's words.
FACT_LINE = ("A note from {lead}, not an answer. Anything you have asked the "
             "person is still unanswered.")
WORK_LINE = ("Work from {lead}, not an answer. If you are waiting for the "
             "person's decision, do not act on it; ask again.")
PERSONS_LINE = "The person's answer, handed on by {lead}:"
#: Added to any line sent to a card's review.
REVIEW_NOTE = ("You are reviewing: your review's rules stand, and this note "
               "skips no check and decides no verdict.")
#: Why a Lead's words are refused, one plain sentence a reason.
REFUSAL_WORDS = {
    "question_open": ("That agent has asked the person something that is "
                      "still unanswered. Only the person's own answer settles "
                      "it."),
    "asked_earlier": ("An earlier message of that agent may still wait for "
                      "the person's answer, so nothing was sent."),
    "permission": ("That agent is stopped on a permission prompt. Only the "
                   "person can answer it."),
    "unmarked": ("That agent's question is not marked routine, so it is the "
                 "person's to answer."),
    "person_turn": ("The person is talking to that agent now, so the answer "
                    "is theirs."),
    "persons": ("That question is about money, deleting, publishing or "
                "security, so it is the person's to answer."),
    "security": ("That question is about money, deleting, publishing or "
                 "security, so it is the person's to answer."),
    "stopped": ("That agent's turn has ended, so nothing was sent. Read its "
                "last message first."),
    "failed": ("That agent stopped on an error or a usage limit, so it cannot "
               "read a message now."),
    "changed": ("Something changed on that agent while this was on its way. "
                "Read it again, and send again if it still holds."),
    "quote": ("The question or answer you quoted does not match what that "
              "agent is asking now."),
    "provider": "Dark Army cannot pass a message to a Codex or Grok agent.",
    "unreadable": ("Dark Army could not read that agent's last message, so it "
                   "cannot tell whether a question is open. Nothing was "
                   "sent."),
}


def refusal_words(why: str) -> str:
    """The sentence for `why`; an unknown one reads as unreadable."""
    return REFUSAL_WORDS.get(why, REFUSAL_WORDS["unreadable"])
#: The shortest quote of a question that ties a handed-on answer to it.
MIN_QUESTION_CHARS = 12


#: How long a typed line of Dark Army's own may wait for its prompt hook, and
#: how long past the turn's end.
OWN_TYPED_SECONDS = 3600
OWN_AFTER_STOP_SECONDS = 20
#: A quoted question holds every question of the longest pop-up.
MAX_QUOTED_CHARS = (session_stats.MAX_QUESTIONS
                    * (session_stats.MAX_QUESTION_CHARS + 1))


def has_control(text) -> bool:
    """A character that would edit or submit a terminal's input line."""
    return any(ord(c) < 32 or ord(c) == 127 for c in str(text or ""))


def squash(text) -> str:
    """Spaces collapsed."""
    return " ".join(str(text or "").split())


def screen_decision(text, cap: int) -> str:
    """A parked decision: at the board's cap it may have been cut."""
    if not isinstance(text, str) or len(text) >= cap:
        return "unreadable"
    return screen_text(text)


def climb(stage: str, why: str) -> str:
    """The stage a question at `stage` moves to for `why`, `""` for none.
    Nothing moves one that is already the person's."""
    if stage == STAGE_LEAD:
        if why in _TO_PERSON:
            return STAGE_PERSON
        if why in _OFF_THE_LEAD or why == "timeout":
            return STAGE_CHIEF
    elif stage == STAGE_CHIEF:
        if why in _TO_PERSON or why == "timeout":
            return STAGE_PERSON
    return ""


def limit_for(stage: str) -> float:
    return LEAD_ANSWER_SECONDS if stage == STAGE_LEAD else CHIEF_ANSWER_SECONDS


def due(stage: str, stage_at: float, acted_at: float, now: float) -> str:
    """Why the clocks move this question now, `""` for not yet."""
    if stage not in QUIET_STAGES:
        return ""
    if stage == STAGE_LEAD and acted_at:
        return "unmoved" if now - acted_at >= UNMOVED_SECONDS else ""
    return "timeout" if now - stage_at >= limit_for(stage) else ""


def backstop(stage: str, stage_at: float, handed_at: float,
             now: float) -> bool:
    """Whether the tick, which runs apart from the briefing, must raise this
    one: never handed over, or well past its clock."""
    if stage not in QUIET_STAGES:
        return False
    if not handed_at and now - stage_at > HANDOVER_SECONDS:
        return True
    return now - stage_at > limit_for(stage) + BACKSTOP_SECONDS


def over_rounds(stamps, now: float) -> bool:
    """Whether the next route on this session is past the hourly limit."""
    return sum(1 for at in stamps
               if now - at < ROUND_WINDOW_SECONDS) >= MAX_ROUNDS


def turn_by(*, machine: bool, first_card_prompt: bool, lead_acted_at: float,
            own_prompt: bool, now: float) -> str:
    """Who started a turn."""
    if machine:
        return "machine"
    if first_card_prompt:
        return "launch"
    if lead_acted_at and now - lead_acted_at <= LEAD_CREDIT_SECONDS:
        return "lead"
    if own_prompt:
        return "own"
    return "person"


def routable(who) -> bool:
    return who in ROUTABLE_TURNS
