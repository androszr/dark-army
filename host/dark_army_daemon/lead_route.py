"""The rule behind "a card agent's question goes to its Lead first"
(`docs/chief-agent.md`, *A card's question goes to its Lead first*).

Pure: the record, the stages, what moves a question up, who started a turn,
the round limit and what in an agent's closing words leaves a question open.
No clock, no I/O; `daemon_lead_route.py` does the work.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import NamedTuple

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


def only_raises(reading, titles=()) -> bool:
    """Whether a pop-up asks for a higher test limit and nothing else
    (`chief.only_raise_text`, `chief.raise_option`): something raises it, and
    on an unmarked pop-up each description is about the change too. An option
    alone never makes a question one of these."""
    items = (reading or {}).get("questions") if isinstance(
        reading, dict) else None
    if not items:
        return False
    for item in items:
        if not isinstance(item, dict):
            return False
        options = [str(o or "") for o in item.get("options") or ()]
        marked = str(item.get("header") or "").strip().lower() == DIALOG_MARK
        if not (chief.only_raise_text(item.get("text"), titles)
                and chief.raise_question(item.get("text"), options, titles)
                and all(chief.raise_option(o, titles)
                        and not _screen_beside_raise(o) for o in options)
                and (marked or all(chief.context_only(d, titles)
                                   for d in item.get("details") or ()))):
            return False
    return True


def _screen_beside_raise(text) -> str:
    """`screen_text` of what a raise question says besides naming the limit,
    whose "budget" is not money."""
    rest = chief.TEST_LIMIT_NAMES_RE.sub(" ", text)
    return screen_text(rest) if rest.strip(" .?!") else ""


def dialog_routine(raw, reading, titles=()) -> bool:
    """Whether a pop-up may go to a Lead: **every** question headed `Routine`,
    or every one asking only for a higher test limit, whose answer is fixed;
    the dialog's id known, nothing cut or left unread and the word screen
    passing every question, option and description. `raw` is the hook message,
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
    raising = only_raises(reading, titles)
    screen = _screen_beside_raise if raising else screen_text
    for item in items:
        if not isinstance(item, dict):
            return False
        header = str(item.get("header") or "").strip().lower()
        if not raising and header != DIALOG_MARK:
            return False
        options = list(item.get("options") or ())
        details = [d for d in item.get("details") or () if d]
        for text in [item.get("text"), *options, *details]:
            if (not isinstance(text, str) or text.endswith("\u2026")
                    or any(screen(s) for s in (
                        chief.sentences(text) if raising else [text]))):
                return False
    return True


# --- work for a stopped agent ------------------------------------------------

# A finished agent's closing words are read for a sentence that asks the
# person something or says it is held for them, never for a topic word: a
# report mentions merges, keys and clears all the time. Every pattern below
# was measured against real closing messages; change one only with a fixture
# row (`tests/fixtures/closing_messages.json`) that needs it.

_NOUN = (r"(?:questions?|decisions?|choices?|approvals?|permissions?|"
         r"confirmations?|answers?|repl(?:y|ies))")
_FOR = r"(?: (?:for|on|from) (?:you|the person|anyone|anybody))?"
#: "Nothing is waiting on you" asks nothing: blanked before anything is read.
_NOTHING_OPEN_RE = _any_of(
    r"\b(?:nothing|nobody|none)(?: (?:else|here|now|more))? (?:is |are )?"
    r"(?:now |still |currently )?(?:wait(?:s|ing)?|open|needed|pending|"
    r"blocked)\b" + _FOR + r"\b",
    r"\bnothing (?:here )?needs? (?:a |an |your |any )?" + _NOUN + r"\b",
    r"\bno (?:\w+ )?" + _NOUN + r" (?:is |are )?(?:now |still )?(?:wait(?:s|ing)?|"
    r"open|needed|pending|outstanding|required|left|remains?)\b" + _FOR + r"\b",
    r"\bopen questions?\W{1,8}none\b",
    r"\bnothing (?:here |else )?needs? (?:you|your \w+)\b(?! to\b)",
    r"\bno (?:open|outstanding|pending) " + _NOUN + r"\b" + _FOR)
#: What takes a "nothing is open" back: it is then neither blanked nor passed.
_EXCEPT_RE = re.compile(
    r"\s{0,3}[,;:(\u2014\u2013-]{0,3}\s{0,3}(?:except|but|apart from|aside from|"
    r"besides|other than|beyond|save for|but)\b", re.I)
_WAKES_RE = re.compile(r"\bDark Army (?:will |can |to |does )?wakes? me\b"
                       r"[^.!?\n]*", re.I)
#: A condition the agent states ("if a step fails, ..."). Never "if you ...",
#: which is an offer, nor one that waits on the person or an approval. The
#: look ahead is bounded, or a run of brackets would be quadratic.
_CONDITION_RE = re.compile(
    r"(?m:(?:^|[.!?:;(])[ \t>*-]*)if (?!you\b|so\b)"
    r"(?![^.!?\n,;]{0,300}?\b(?:person|agrees?|agreed|approv\w*|ok(?:ay)?|fine|"
    r"right|good|yes)\b)[^.!?\n,;]*", re.I)
#: That condition with what it leads to: a sentence that only says what would
#: need the person if something went wrong holds nothing for them. A
#: semicolon, a dash or a "but" ends it: what follows is a fact of its own.
_CONSEQUENCE_RE = re.compile(
    "(" + _CONDITION_RE.pattern + r")((?:(?!,? (?:but|however)\b)"
    r"[^.!?\n;\u2014\u2013])*)", re.I)
_PAREN_IF_RE = re.compile(r"\([ \t>*-]*if ", re.I)
#: A report's own line repeating what the person asked for.
_ASKED_LINE_RE = re.compile(r"(?m)^[ \t>*-]*\*\*Asked:\*\*.*$")
_CODE_TOKEN_RE = re.compile(r"`([^`\s]+)`")
#: A mark that ends something: not one inside an address or `a?b`.
_QUESTION_MARK_RE = re.compile(
    "\\?(?=[\\s\"'\u201d\u2019)\\]*_`<>|.,:;!?\u2026\u2014\u2013-]|$)")

#: What asks the person something, beyond the mark itself: no topic words, and
#: nothing a progress line says.
_PERSON_ASKED_RE = _any_of(
    r"\b(?:shall|should|may|can|could) (?:i|we)\b",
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
#: Read on an ended turn only, where an offer or a "please" counts as asking.
_MORE_ASKED_RE = _any_of(
    r"\bplease\b",
    r"\bif you(?:['\u2019]d| would|['\u2019]re| are)? "
    r"(?:want|like|prefer|rather|happy|ok(?:ay)?|say)\b",
    r"\b(?:until|before|unless|once) you(?:['\u2019]ve| have)? (?:decided?|"
    r"cho(?:o)?sen?|confirm(?:ed)?|approved?|answer(?:ed)?|repl(?:y|ied)|"
    r"sa(?:y|id)|pick(?:ed)?|t(?:ell|old)|object|agreed?|send|give)\b",
    r"\b(?:when|if) you(?:['\u2019]ve| have)? (?:decided?|cho(?:o)?sen|"
    r"confirm(?:ed)?|approved?|answer(?:ed)?|repl(?:y|ied)|object|agreed?)\b",
    r"\bwaits? (?:for|on) (?:you|your|the person)\b",
    r"\bthe person['\u2019]s (?:call|decision|choice|word|ok|answer|approval|"
    r"press|go[- ]ahead|step|job)\b",
    r"\bfor the person to\b",
    r"(?m:(?:^[ \t>*-]*|[.!:] +)(?:confirm|decide|pick|say)[ \t]+"
    r"(?:whether|which|if|one|that|the|what|yes)\b)")
#: The agent offering to act.
_OFFER = r"\b(?:I|we)(?:['\u2019]ll| will| can)\b"
#: Says something is held for the person, read at the message's end.
_HELD_RE = _any_of(
    r"(?<!of )\byours\b",
    r"\bleft (?:it|this|that|them|the \w+) (?:for|to|with) "
    r"(?:you|the person)\b",
    r"\((?:my recommendation|recommended|i recommend)\b",
    r"\bneeds? (?:a|an|the|his|their|one|some) (?:\w+ )?" + _NOUN + r"\b",
    r"\b" + _NOUN + r" (?:is |are )?(?:still |now )?(?:open|needed|pending|"
    r"outstanding|required|remains?|waits?|waiting)\b",
    r"\b(?:open|outstanding|pending) " + _NOUN + r"\b",
    r"\b(?:two|three|four|five|both|several|\d+) (?:\w+ )?(?:options|choices|"
    r"ways|versions) (?:forward|remain|are (?:open|left|possible)|wait)\b",
    r"\bup to the person\b", r"\bonly you can\b",
    r"\bneeds? (?:you|your)\b",
    r"\bleft (?:for|to|with) (?:you|the person)\b",
    r"\byou(?:['\u2019]ll| will| still| would|['\u2019]d)? (?:need|have) to\b",
    r"\byou must\b",
    r"(?:[.,;:!\u2014\u2013]|(?m:^))[ \t>*-]*you (?:pick|choose|decide)\b",
    r"\bI(?:['\u2019]d| would)? recommend\b",
    r"\bunless (?:i(?:['\u2019]m| am) )?(?:told|asked)\b",
    r"\bunless (?:you|someone|somebody|anyone) (?:says?|tells?|objects?)\b",
    r"\bwait(?:s|ing)? (?:for|on) (?:a |an )?(?:yes|ok(?:ay)?|go[- ]ahead|nod|"
    r"word|green light)\b",
    r"\bwhenever you\b", r"\bwhen you (?:like|want|wish|are ready|say)\b",
    # "if so" holds something only beside an offer to act on it, or at the
    # end of a line that names what is left.
    r"\bif (?:so|approved|agreed|yes)\b[^.!?\n]{0,80}?" + _OFFER,
    _OFFER + r"[^.!?\n]{0,80}?\bif (?:so|approved|agreed|yes)\b",
    r"(?m:\bif (?:approved|agreed)(?=[ \t]*(?:[.!]|$)))",
    r"\bif (?:that|this|it)(?:['\u2019]s| is| sounds| looks| seems| works)?"
    r"(?: all)? (?:ok(?:ay)?|fine|right|good|acceptable)\b",
    r"\bif the person\b[^.!?\n]{0,30}?\b(?:agrees?|approves?|says|wants|oks?|"
    r"is (?:ok(?:ay)?|fine|happy))\b[^.!?\n]{0,80}?" + _OFFER,
    _OFFER + r"[^.!?\n]{0,80}?\bif the person\b[^.!?\n]{0,30}?"
    r"\b(?:agrees?|approves?|says|wants|oks?|is (?:ok(?:ay)?|fine|happy))\b",
    r"\b(?:is|are) for the person\b",
    r"\bneeds? (?:confirmation|approval|sign-?off|permission)\b",
    r"\bnot (?:yet )?(?:decided|agreed|settled|approved|answered|chosen)\b",
    r"\b(?:undecided|unsettled|unanswered|unresolved)\b",
    # The choice itself, named and left standing.
    r"\b(?:decisions?|choices?) between\b[^.!?\n]{1,80}? (?:is|are) "
    r"(?:still )?(?:open|needed|pending|left)\b",
    r"(?m:(?:^[ \t>*-]*|[.!;:] +)(?:(?:pick|choose) [^.!?\n]{1,60}? or |"
    r"approve or (?:reject|deny|decline)\b|option \w+ or option ))",
    r"\b(?:standing by|on standby|held|holding) for (?:a |an |the |your )?"
    r"(?:decision|approval|confirmation|permission|answer|reply|sign-?off|"
    r"go[- ]ahead|instructions?)\b",
    r"\bawait(?:s|ing)? (?:your |further |the person['\u2019]s )?"
    r"instructions?\b",
    r"\b(?:held|on hold|blocked|parked|paused|waiting) (?:until|till) "
    r"(?:someone|somebody|anyone|the person|a person)\b",
    r"\bno " + _NOUN + r" (?:yet|so far)\b",
    r"\b(?:hold(?:s|ing)?|held|block(?:s|ed)?|stuck|paused?|stopp?(?:ed|ing)?|"
    r"wait(?:s|ing)?|parked|await(?:s|ing)?)\b[^.!?\n]{0,60}\b(?:decisions?|"
    r"decide[sd]?|choices?|chosen|approv(?:al|ed)|permission|"
    r"confirm(?:ation|ed)|agreed|settled|sign-?off|go[- ]ahead)\b")
#: The agent stopped; risky only when the words around it say money, deleting,
#: publishing or security.
_STOPPED_RE = _any_of(
    r"\b(?:stopp(?:ed|ing)|paus(?:ed|ing)|held|holding)(?: (?:off|back|it|this|"
    r"that|work|here|there))?(?=\s*(?:$|[.,;:!)\n]|\b(?:before|short|there|"
    r"here|at|rather|instead|because|since|until|as|and|with|on)\b))",
    r"\bwait(?:ed|ing)? (?:before|until|with|here)\b")
#: The agent names a step left to do, or what it waits on; risky when that
#: sentence is.
_STEP_RE = _any_of(
    r"\b(?:is|are|remains?|still)(?: still| now)? (?:blocked|held|stuck|"
    r"pending)\b",
    r"\b(?:is|are)(?: still)? missing\b",
    r"(?<!no longer )(?<!now )\b(?:requires?|needs) (?:a|an|the|your)\b",
    r"\bholding\b",
    r"\bwait(?:s|ing)\b(?![^.!?\n]{0,60}?\b(?:verifier|review|scan|tests?|"
    r"queue|builder|run)\b)",
    r"\b(?:has|have) to\b(?! wait\b)",
    r"\b(?:denied|forbidden|not allowed)\b",
    r"\b(?:do not|don['\u2019]t) have\b",
    r"\bblocked (?:on|by)\b",
    r"\b(?:i|we)(?:['\u2019]m|['\u2019]re| am| are) (?:still |now )?(?:blocked|stuck)\b",
    r"\b(?:requires?|needs) (?:\w+ )?(?:access|credentials)\b",
    r"\bmust be (?:published|released|deployed|pushed|deleted|removed)\b",
    r"\bno permission\b",
    # What the agent chose not to do, or was not let do.
    r"\b(?:i|we) (?:have not|haven['\u2019]t|did not|didn['\u2019]t|will not|"
    r"won['\u2019]t|would not|wouldn['\u2019]t|would rather not) (?:yet )?"
    r"(?=pa(?:y|id)|publish|releas|deploy|push|delet|remov|spen[dt]|buy|"
    r"bought|sen[dt]|wip|drop|rotat|revok|turn)"
    r"(?![^.!?\n]{0,60}?\banything\b)",
    r"\bnot (?:published|released|deployed|pushed|paid|deleted)\b",
    r"\bcan(?:no|['\u2019])t be undone\b", r"\bonly way (?:forward|on)\b",
    r"\b(?:was|were|got) (?:refused|rejected)\b",
    r"(?m:^[ \t>*-]*(?:rotate|revoke|delete|publish|pay|buy) "
    r"(?:the|your|my|our|a|an|this|that|all|old)\b)",
    r"\bcan (?:now be (?:deleted|removed)|be (?:deleted|removed) now)\b",
    r"\bon hold\b", r"\bnext step (?:is|are|would|will|needs?)\b",
    r"\b(?:i|we) (?:still |will |would |do )?need\b",
    r"\b(?:can(?:no|['\u2019])t|can not|could(?:n['\u2019]t| not)) "
    r"(?:continue|go (?:on|further)|proceed|carry on|finish)\b",
    r"\b(?:can(?:no|['\u2019])t|can not) (?:publish|releas|deploy|push|delet|"
    r"remov|send|merg)\w*[^.!?\n]{0,60}? without\b",
    r"\bwould (?:now |then |next |also )?"
    r"(?=publish|releas|deploy|push|delet|remov|spend|cost|buy|send)",
    r"\b(?:ready|left|still) to (?:be )?(?=publish|releas|deploy|push|delet|"
    r"remov|send|sent|submit|upload|merged? into)")
#: A step still to take or a thing still wanted: risky when its sentence is,
#: a finished report's included.
_LEFT_STEP_RE = _any_of(
    r"\b(?:is|are)(?: still)? needed\b",
    r"\b(?:remaining|next|last|final|only) step\b",
    r"\b(?:is|are|comes?) next\b",
    r"(?m:^[ \t>*-]*(?:next(?: up)?|remaining|left(?: to do)?|to ?do|"
    r"outstanding)\b[ \t*]*:)",
    r"\bnot (?:been )?(?:yet )?(?:paid|published|released|deployed|pushed|"
    r"deleted|removed|bought|sent|rotated)\b[^.!?\n]{0,30}? yet\b",
    r"\bnot yet (?:been )?(?:paid|published|released|deployed|pushed|"
    r"deleted|removed|bought|sent|rotated)\b",
    r"\bready to go\b",
    r"\bI(?:['\u2019]ll| will| can| could| would|['\u2019]d)(?: now| then| next| also)? "
    r"(?=publish|releas|deploy|push|delet|remov|spend|cost|buy|pay|wipe|drop|"
    r"upload|send(?! (?:you )?(?:the |a |my )?(?:verdict|report|result|"
    r"summary)\b))")
_SENTENCE_RE = re.compile(
    r"[^.!?\n]+(?:[.!?](?=[^\s.!?])[^.!?\n]*)*[.!?]*")

#: How much of a closing message's end the held and risky words are read in.
CLOSING_TAIL_CHARS = 900
#: The longest quote of a match.
MATCH_CHARS = 120


class Match(NamedTuple):
    """What made closing words ask: `rule` is `mark`, `asks`, `held` or
    `risky`, `words` the sentence, clipped. Both empty for nothing."""

    rule: str = ""
    words: str = ""


def _plain(text) -> str:
    """One line: unprintable characters to spaces, spaces collapsed, curly
    double quotes made straight so a quote cannot be closed from inside."""
    line = "".join(c if c.isprintable() else " " for c in str(text or ""))
    return squash(line.replace("\u201c", '"').replace("\u201d", '"'))


_NO_TAGS = str.maketrans("<>", "\u2039\u203a")


def clip_match(sentence, matched="") -> str:
    """The matched sentence as one quotable line of at most `MATCH_CHARS`,
    kept around the matched words. It goes into a channel line, so no angle
    bracket survives to open or close a tag."""
    marks = " *_`#>|-"
    line = _plain(sentence).strip(marks)
    if len(line) <= MATCH_CHARS:
        return line.translate(_NO_TAGS)
    found = _plain(matched).strip(marks)
    at = max(line.find(found), 0) if found else 0
    room = MATCH_CHARS - 2
    begin = max(0, min(at - max(0, room - len(found)) // 2, len(line) - room))
    head = "\u2026" if begin else ""
    tail = "\u2026" if begin + room < len(line) else ""
    return (head + line[begin:begin + room].strip() + tail).translate(_NO_TAGS)


def _sentences(text: str) -> list:
    return [m for m in _SENTENCE_RE.finditer(text) if m.group().strip()]


def _found(rule: str, text: str, hit) -> Match:
    """The `Match` for `hit` in `text`: the sentence its last character is
    in (a pattern may open on the stop before it)."""
    at = max(hit.start(), hit.end() - 1)
    for sentence in _sentences(text):
        if sentence.start() <= at < sentence.end():
            return Match(rule, clip_match(sentence.group(), hit.group()))
    return Match(rule, clip_match(hit.group()))


def _takes_back(text: str, end: int) -> bool:
    """Whether what follows a "nothing is open" at `end` takes it back. A
    bare "but" does only when the rest of its sentence is about money,
    deleting, publishing or security."""
    hit = _EXCEPT_RE.match(text, end)
    if not hit:
        return False
    if not hit.group().lower().endswith("but"):
        return True
    rest = re.match(r"[^.!?\n]{0,200}", text[hit.end():]).group()
    return bool(rest.strip()) and bool(screen_text(rest))


def _cleaned(words: str) -> str:
    text = _ASKED_LINE_RE.sub("", words)
    text = _NOTHING_OPEN_RE.sub(
        lambda m: m.group() if _takes_back(m.string, m.end()) else " ",
        text)
    return _CODE_TOKEN_RE.sub(lambda m: m.group(1).replace("?", ""), text)


def _marked(words: str) -> Match:
    """A marker or a closing question block, read before anything is
    cleaned."""
    for pattern in (session_stats._TLDR_RE, session_stats._ACTIONS_RE):
        hit = pattern.search(words)
        if hit:
            return Match("mark", clip_match(hit.group(1) or hit.group()))
    block = chief.ask_block(words)
    if block is not None:
        return Match("mark", clip_match(words[block.after:block.end]))
    return Match()


def _asked(words: str, patterns: tuple) -> Match:
    for pattern in patterns:
        hit = pattern.search(words)
        if hit:
            return _found("asks", words, hit)
    return Match()


def person_match(words) -> Match:
    """What in a parked turn's closing words asks the person something."""
    if not isinstance(words, str) or not words.strip():
        return Match()
    marked = _marked(words)
    if marked.rule:
        return marked
    return _asked(_cleaned(words), (_QUESTION_MARK_RE, _PERSON_ASKED_RE))


def _drop_condition(hit) -> str:
    """What is left of one condition and what follows it. An "if anything"
    is an idiom and a bracketed "if" ends at its bracket: what comes after
    either states a fact and is still read."""
    condition, after = hit.group(1), hit.group(2)
    if re.search(r"\bif anything\s*$", condition, re.I):
        return ". " + after
    if _PAREN_IF_RE.search(condition) and ")" in hit.group():
        return ". " + hit.group().split(")", 1)[1]
    return ". "


#: "None has failed or is waiting for your decision": read so for a goal's
#: pilot alone, and only where the sentence ends right there. The bounded
#: gap keeps a long run of these words quick to read.
_PILOT_NOTHING_RE = re.compile(
    r"\b(?:none|nothing|nobody)\b[^.!?,;:\n]{0,40}?\b(?:or|nor) "
    r"(?:(?:is|are) )?waiting (?:for|on) "
    r"(?:you|the person|(?:your|the person['\u2019]s) " + _NOUN + r")"
    r"(?=[.!]|[ \t]*$)", re.I | re.M)

#: A goal pilot's summary that opens as an order to the reader.
_PILOT_ORDER_RE = re.compile(
    r"[ \t*_`>-]{0,8}(?:approve|pick|choose|decide|sign[- ]off|give me|"
    r"authori[sz]e|permission to|answer|select|allow|grant|provide|send me|"
    r"go ahead|ok(?:ay)? (?:the|this|that|it))\b", re.I)


def _pilot_words(words: str) -> str:
    """A goal pilot's closing words as they are judged: each summary comment
    is its own text on a line of its own, not a sign that somebody is needed,
    and its "nothing is waiting" sentence is blanked, unless an exception
    follows it, on the next line or past its full stop too."""
    text = session_stats._TLDR_RE.sub(
        lambda m: "\n" + m.group(1) + "\n", words)

    def blank(m) -> str:
        end = m.end() + m.string.startswith((".", "!"), m.end())
        return m.group() if _EXCEPT_RE.match(m.string, end) else " "

    return _PILOT_NOTHING_RE.sub(blank, text)


def closing_match(words, pilot: bool = False) -> Match:
    """What in an ended turn's closing words leaves something open. `pilot`
    reads a running goal's pilot, which is told never to ask in words: a
    summary comment is words like any other, unless it opens as an order, and
    a step it only reports as risky leaves nothing open."""
    if not isinstance(words, str) or not words.strip():
        return Match()
    if pilot:
        for summary in session_stats._TLDR_RE.findall(words):
            if _PILOT_ORDER_RE.match(summary):
                return Match("mark", clip_match(summary))
        words = _pilot_words(words)
    marked = _marked(words)
    if marked.rule:
        return marked
    text = _cleaned(words)
    asked = _asked(text, (_QUESTION_MARK_RE, _PERSON_ASKED_RE,
                          _MORE_ASKED_RE))
    if asked.rule:
        return asked
    tail = _CONSEQUENCE_RE.sub(_drop_condition, _WAKES_RE.sub("", text))
    tail = tail[-CLOSING_TAIL_CHARS:]
    held = next((m for m in _NOTHING_OPEN_RE.finditer(tail)
                 if _takes_back(tail, m.end())), None)
    held = held or _HELD_RE.search(tail)
    if held:
        return _found("held", tail, held)
    if pilot:
        return Match()
    # A finished report is read for what it says is left, not for how the
    # work went.
    looks = ((_LEFT_STEP_RE, 0),)
    if not session_stats.quiet_report(words):
        looks = ((_STOPPED_RE, 1), (_STEP_RE, 0)) + looks
    sentences = [m.group() for m in _sentences(tail)]
    for n, sentence in enumerate(sentences):
        for pattern, around in looks:
            hit = pattern.search(sentence)
            if hit and screen_text(" ".join(
                    sentences[max(0, n - around):n + around + 1])):
                return Match("risky", clip_match(sentence, hit.group()))
    return Match()


def closing_asks(words, pilot: bool = False) -> bool:
    """Whether a stop's closing words leave anything open for the person.
    Unreadable counts."""
    if not isinstance(words, str) or not words.strip():
        return True
    return bool(closing_match(words, pilot).rule)


def asks_person(words) -> bool:
    """Whether a parked turn's closing words ask the person something.
    Unreadable counts, and so does either marker."""
    if not isinstance(words, str) or not words.strip():
        return True
    return bool(person_match(words).rule)


_FENCE_RE = re.compile(r"(?ms)^[ \t]*```.*?^[ \t]*```[ \t]*$")
#: Words too common to tie one question to another.
_COMMON_WORDS = frozenset(
    "about after also another answer because been before being both card "
    "could does each from have here into just made make more most need needs "
    "okay only other over please question same should some such than that "
    "their them then there they this those under very want were what when "
    "where which will with would your yours".split())


def _distinctive(text) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", str(text).lower())
            if (len(w) >= 4 or any(c.isdigit() for c in w))
            and not w.isdigit() and w not in _COMMON_WORDS}


#: After the question, a summary may only say where to answer it.
_WHERE_TO_ANSWER_RE = re.compile(
    r"\s*(?:(?:answer|reply|choose|pick)(?: it)? on [^.!?,;:]{0,60}?card\.?\s*)?",
    re.I)
#: A second thing asked, joined onto the question or onto an option.
_JOINED_ASK_RE = re.compile(
    r"(?:\b(?:and|plus|then|also|but|or)\b|[,;:(\u2014\u2013])\s*"
    r"(?:(?:also|please|you|then|to|i|we|an?)\s+)*"
    r"(?:approv\w*|confirm\w*|decide|pick|choose|say|tell|reply|answer|allow|"
    r"ok(?:ay)?|check|review|sign|press|let|give|send|set|name|need\w*|"
    r"permission|should|shall|may|can|could|do|does|is|are|will|would|"
    r"whether|which|what|who|how|where|when|your)\b", re.I)


#: A second thing named after the question, with no verb of its own.
_ADDED_RE = re.compile(r"\b(?:and|plus|along with|as well as)\b(.*)", re.I | re.S)
#: An option's own label ("A:", "Yes,"), which joins nothing on.
_OPTION_LABEL_RE = re.compile(
    r"^\s*(?:[a-z]|\d{1,2}|yes|no|ok(?:ay)?)(?:\s*\([^)]*\))?"
    r"\s*[:,.)\u2014\u2013-]\s+", re.I)


def _asks_more(part: str, question: str) -> bool:
    """Whether `part` of a summary or an option holds more than `question`:
    another ask joined on, or a word about money, deleting, publishing or
    security that the question never used."""
    if "?" in part or re.search(r"[.!;]\s", part) or _JOINED_ASK_RE.search(part):
        return True
    added = _ADDED_RE.search(part)
    if added and _distinctive(added.group(1)) - _distinctive(question):
        return True
    known = question.lower()
    return any(hit.group().lower() not in known
               for pattern in (_PERSONS_RE, _MORE_PERSONS_RE, _SECURITY_RE)
               for hit in pattern.finditer(part))


def step_asked(words, steps, own=()):
    """The one `(card id, title, question)` whose parked question a pilot's
    closing `words` only repeat, else `None`. `steps` are the goal's steps
    with a pending decision, `own` the goal card's. The card is named by its
    quoted or bold title or its short id (the goal's own needs no name when it
    is alone), the summary is that one question and shares three words with
    it, and nothing else in the summary, the options or the message asks or
    holds anything."""
    if not isinstance(words, str):
        return None
    text = words.replace("\u201c", '"').replace("\u201d", '"')
    cards = list(steps) + list(own)
    named = []
    for card in cards:
        cid, title, _question = card
        marks = [f'"{title}"', f"**{title}**"] if title else []
        if len(cid) >= 8:
            marks.append(cid[:8])
        found = [m for m in marks if m in text]
        if found:
            named.append((card, found))
    if not named and not steps and len(own) == 1:
        named = [(own[0], [])]
    if len(named) != 1:
        return None
    card, marks = named[0]
    question = card[2].replace("\u201c", '"').replace("\u201d", '"')
    summary = " ".join(session_stats._TLDR_RE.findall(text))
    asked, mark, after = summary.partition("?")
    options = [_OPTION_LABEL_RE.sub("", o.strip())
               for line in session_stats._ACTIONS_RE.findall(text)
               for o in line.split("|")]
    # One question, and nothing beside it in the summary or the options.
    if (not mark or not _WHERE_TO_ANSWER_RE.fullmatch(after)
            or any(_asks_more(part, question) for part in [asked, *options])
            or len(_distinctive(summary) & _distinctive(question)) < 3):
        return None
    if any("?" in block for block in _FENCE_RE.findall(text)):
        return None
    rest = _FENCE_RE.sub(" ", session_stats._ACTIONS_RE.sub(
        " ", session_stats._TLDR_RE.sub(" ", text))).replace(question, " ")
    drop = []
    for sentence in _sentences(rest):
        line = sentence.group()
        if any(m in line for m in marks):
            for mark in marks:
                line = line.replace(mark, " ")
            if "?" in line:
                return None
            drop.append(sentence.span())
    for start, end in reversed(drop):
        rest = rest[:start] + " " + rest[end:]
    return None if closing_match(rest).rule else card


def question_open(closing, facts: dict, parked: bool = False) -> str:
    """`""` only when it can be told that nothing is open on a stopped agent,
    else why a Lead's words are refused. `closing` is the standing stop's
    closing message, `None` when it cannot be read; `parked` reads it as a
    turn that only waits on its own background work. The fact `pilot` reads
    an ended turn as a running goal's pilot's (`closing_match`); a parked one
    is read the same whoever it is."""
    if facts.get("permission"):
        return "permission"
    if facts.get("dialog") or facts.get("pending"):
        return "question_open"
    if facts.get("failed"):
        return "failed"
    if not isinstance(closing, str) or not closing.strip():
        return "unreadable"
    # What it asked was a step's question, answered on that card since.
    if facts.get("answered"):
        return ""
    if (asks_person(closing) if parked
            else closing_asks(closing, bool(facts.get("pilot")))):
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
    "answer_unsent": ("The person's question on this card is answered, but "
                      "the answer has not reached that agent yet. Send the "
                      "note once it has."),
    "asked_earlier": ("An earlier message of that agent may still wait for "
                      "the person's answer, so nothing was sent. It opens "
                      "again when the person writes to that agent."),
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


def refusal_words(why: str, matched: str = "") -> str:
    """The sentence for `why`; an unknown one reads as unreadable. `matched`
    is quoted after it, for the one reading the refusal: never stored."""
    sentence = REFUSAL_WORDS.get(why, REFUSAL_WORDS["unreadable"])
    if matched:
        sentence += f" It matched: \u201c{matched}\u201d."
    return sentence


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
