"""Answering an agent from its notification: the rules, with no AppKit.

Three things live here. `compose` decides what one alert's notification says
and which category of buttons it gets. `read_reply` reads what was typed into
it. `HeldAnswers` keeps a press for `HOLD_SECONDS` so it can be taken back.
`app.py` owns the timer, the daemon loop and the notifications themselves;
everything here is a function of what it is handed.

A press is never proof that the ask is still open. It is compared when the hold
ends (`still_current`), and the daemon compares again.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Callable, NamedTuple, Optional

from dark_army_daemon import alerts as alerting
from dark_army_daemon import session_io, steering
from dark_army_daemon.daemon import PROMPT_NOT_HOSTED_NOTE
from dark_army_daemon.live_activity import tool_class
from dark_army_daemon.relay_client import PUSH_CHOICES_MAX

from . import notifier

#: How long a press is held: the panel's `BoardUndoOffer.seconds`.
HOLD_SECONDS = 5
#: How long one answer may go unheard before it is called lost.
SEND_TIMEOUT_SECONDS = 30
#: What Quit and Restart may wait for held answers, all of them together.
LEAVING_WAIT_SECONDS = 2
#: The longest command a notification shows whole, so may offer Allow on.
ALLOW_MAX_CHARS = 120
#: A run of spaces this long can push the rest of a command out of sight.
_WIDE_GAP = " " * 4
#: The tools whose `command` is the shell command that will run, by the name
#: each assistant gives it (casefolded, exact). Only these can be allowed from
#: a notification, whose title and body cannot say what any other tool does.
SHELL_TOOLS = frozenset({
    "bash", "shell", "local_shell", "exec_command", "run_shell_command",
    "run_terminal_command",
})

QUESTION_SHOWN_CHARS = 160
OPTION_SHOWN_CHARS = 60

#: The words after "wants to", keyed by `live_activity.tool_class`: the
#: iPhone's six (`ios/Shared/NeedsYouActivity.swift`, `ToolClass.phrase`).
TOOL_PHRASES = {
    "bash": "run a command",
    "edit": "edit a file",
    "write": "write a file",
    "web": "use the web",
    "mcp": "use a connected tool",
    "other": "use a tool",
}

ALREADY_ANSWERED = "This was already answered."
NOT_RUNNING = "Dark Army is not running."
LEAVING = "Dark Army is closing."
TIMED_OUT = "Dark Army heard nothing back."
SEND_BROKE = "Dark Army could not send it."
READ_IT_ALL = "Open it to read it all."

KIND_TOOL_ASK = "permission"
KIND_QUESTION = "question"
KIND_OFFER = "offer"

_WHOLE_NUMBER = re.compile(r"[+-]?[0-9]+")
_RECOMMENDED = re.compile(r"\s*\(recommended\)\s*$", re.IGNORECASE)


def plain(text, cap: int = 0) -> str:
    """An agent's words as one plain line: no control characters, no line
    breaks, no direction overrides; cut with a visible `…` at `cap`."""
    cleaned = "".join(
        " " if unicodedata.category(ch)[0] == "C"
        or unicodedata.category(ch) in ("Zl", "Zp") else ch
        for ch in str(text or ""))
    cleaned = re.sub(r" {2,}", " ", cleaned).strip()
    if cap and len(cleaned) > cap:
        cleaned = cleaned[:cap - 1] + "\u2026"
    return cleaned


def _no_repeated_keys(pairs: list) -> dict:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("a repeated key")
    return value


def _parsed(preview: str) -> Optional[dict]:
    """The preview as a JSON object, or None: not JSON, not an object, or a
    key given twice (which a reader would take for the first value)."""
    try:
        value = json.loads(preview, object_pairs_hook=_no_repeated_keys)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def is_shell_tool(tool) -> bool:
    return str(tool or "").casefold() in SHELL_TOOLS


def shown_command(preview) -> str:
    """The command of a shell tool's preview, or the preview as it is.

    Only a JSON object whose keys are `command`, or `command` and
    `description`, is reduced to the command. Any other key is something the
    person must be able to read, so the whole preview stays.
    """
    text = str(preview or "")
    value = _parsed(text)
    if (value is not None
            and set(value) in ({"command"}, {"command", "description"})
            and isinstance(value.get("command"), str)):
        return value["command"]
    return text


def _drawn_as_it_is(text: str) -> bool:
    """Printable ASCII only. Anything else (a line break, a tab, a blank or
    reordering character, the clip mark `\u2026`) may be drawn as something
    other than what will run, so it is refused."""
    return all(" " <= ch <= "~" for ch in text)


def wholly_shown(tool, preview) -> bool:
    """Whether a notification shows all of what is being allowed: a shell
    tool, a non-empty command, and that command drawn exactly."""
    raw = str(preview or "")
    value = _parsed(raw)
    if not is_shell_tool(tool) or value is None:
        return False
    command = value.get("command")
    if not isinstance(command, str) or not command.strip():
        return False
    drawn = shown_command(raw)
    if (len(drawn) > ALLOW_MAX_CHARS or raw.endswith("\u2026")
            or _WIDE_GAP in command):
        return False
    return _drawn_as_it_is(command) and _drawn_as_it_is(drawn)


def _question_of(row: dict) -> Optional[dict]:
    """The row's one question, or None where it has none or several."""
    listed = row.get("questions")
    if isinstance(listed, list) and listed:
        if len(listed) == 1 and isinstance(listed[0], dict):
            return listed[0]
        return None
    flat = row.get("question")
    return flat if isinstance(flat, dict) and flat else None


def _question_text(row: dict) -> str:
    listed = row.get("questions")
    first = listed[0] if isinstance(listed, list) and listed else row.get("question")
    return str(first.get("text") or "") if isinstance(first, dict) else ""


def _options(values) -> list:
    if not isinstance(values, list):
        return []
    return [str(o) for o in values if str(o).strip()]


def _numbered(options: list) -> str:
    return "   ".join(f"{n} {plain(o, OPTION_SHOWN_CHARS)}"
                      for n, o in enumerate(options, 1))


def compose(alert: dict, row: Optional[dict], prompt: Optional[dict],
            takes_reply: bool) -> dict:
    """What one alert's notification says and offers.

    Returns `title`, `subtitle`, `body`, `category` and `user_info`. A kind
    this does not know keeps today's words and gets Open only.
    """
    sid = str(alert.get("session_id") or "")
    kind = str(alert.get("kind") or "")
    who = plain(alert.get("nickname"), 40)
    out = {
        "title": str(alert.get("title") or ""),
        "subtitle": str(alert.get("subtitle") or ""),
        "body": str(alert.get("body") or ""),
        "category": notifier.CATEGORY_ID,
        "user_info": {"session_id": sid},
    }
    if kind:
        out["user_info"]["kind"] = kind
    if not sid:
        return out
    project = plain((row or {}).get("project"), 40)
    if kind == KIND_TOOL_ASK and alert.get("request_id"):
        return _compose_permission(out, alert, prompt, who or project, project)
    if alert.get("rule") == alerting.QUEUE_BLOCKING_RULE:
        # Its own words and Open / Mute: a typed Answer would pass the queue by.
        return out
    if kind == KIND_QUESTION and row is not None:
        return _compose_question(out, alert, row, takes_reply,
                                 who or project, project)
    return out


def _compose_permission(out: dict, alert: dict, prompt: Optional[dict],
                        who: str, project: str) -> dict:
    who = who or "An agent"
    rid = str(alert.get("request_id") or "")
    prompt = prompt if isinstance(prompt, dict) else {}
    # The open prompt names the tool that will run; the alert's copy is only
    # for the words of a notification whose prompt has gone.
    tool = str(prompt.get("tool_name") or alert.get("tool") or "")
    shell = is_shell_tool(tool)
    phrase = TOOL_PHRASES["bash" if shell else tool_class(tool)]
    preview = str(prompt.get("input_preview") or "")
    answerable = bool(alert.get("answerable", True))
    allow = (bool(prompt) and answerable
             and wholly_shown(prompt.get("tool_name"), preview))
    drawn = shown_command(preview) if shell else preview
    out["title"] = f"{who} wants to {phrase}"
    out["subtitle"] = ""
    if allow:
        line = drawn               # exactly as it is: never through `plain`
        out["category"] = notifier.CATEGORY_ALLOW
    else:
        start = plain(drawn, ALLOW_MAX_CHARS)
        if answerable:
            note = READ_IT_ALL
        elif prompt.get("via") == "codex-hook":
            note = "Answer this in its Codex terminal."
        else:
            note = PROMPT_NOT_HOSTED_NOTE
        line = f"{start} {note}" if start else note
    out["body"] = f"{project} · {line}" if project else line
    out["user_info"].update({"request_id": rid, "who": who, "what": phrase})
    return out


def _compose_question(out: dict, alert: dict, row: dict, takes_reply: bool,
                      who: str, project: str) -> dict:
    who = who or "An agent"
    title = f"{who} asks · {project}" if project and project != who \
        else f"{who} asks"
    question = _question_of(row)
    text = plain(_question_text(row) or alert.get("need") or alert.get("body"),
                 QUESTION_SHOWN_CHARS)
    out["title"] = title
    out["subtitle"] = ""
    out["body"] = text or READ_IT_ALL
    info = out["user_info"]
    info["who"] = who
    # A question relayed through the channel is a permission prompt as well,
    # and the daemon refuses `answer_question` while that is open.
    if alert.get("request_id"):
        return out
    provider = str(row.get("provider") or "claude")
    if question is not None:
        qid = str(question.get("id") or "")
        options = _options(question.get("options"))
        # An empty id passes the daemon's own check, so no id, no Answer.
        # `can_type` is the panel's and the iPhone's gate on the option
        # buttons: without it the answer cannot be typed and would be lost.
        if (row.get("can_type") is not True
                or not qid or not 1 <= len(options) <= 9
                or question.get("multi_select") is True):
            return out
        info.update({
            "kind": KIND_QUESTION, "question_id": qid,
            "choices": len(options),
            "own_words": (provider not in ("grok", "codex")
                          and question.get("has_preview") is not True),
        })
    elif (not row.get("questions") and takes_reply
          and alerting.offered_reply(row)):
        options = _options(row.get("reply_options"))
        stamp = alerting.offer_stamp(row)
        if not stamp or not 1 <= len(options) <= PUSH_CHOICES_MAX:
            return out
        info.update({"kind": KIND_OFFER, "offer": stamp,
                     "choices": len(options), "own_words": True})
    else:
        return out
    info["labels"] = [plain(o, OPTION_SHOWN_CHARS) for o in options]
    out["category"] = notifier.CATEGORY_QUESTION
    out["body"] = f"{out['body']}\n{_numbered(options)}"
    return out


# ── the typed reply ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Reply:
    index: int = 0          # 1-based choice, 0 where none
    words: str = ""
    refusal: str = ""


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def read_reply(text, info: dict) -> Optional[Reply]:
    """What a typed reply means, or None where nothing was typed."""
    words = str(text or "").strip()
    if not words:
        return None
    choices = _int(info.get("choices"))
    if _WHOLE_NUMBER.fullmatch(words):
        number = int(words) if len(words) < 10 else 0
        if 1 <= number <= choices:
            return Reply(index=number)
        return Reply(refusal=f"There is no answer {words[:12]}.")
    if info.get("own_words"):
        return Reply(words=words)
    if choices < 1:
        return Reply(refusal="Open it to answer.")
    return Reply(refusal=f"Type a number from 1 to {choices}.")


# ── one press, held ─────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Answer:
    kind: str                 # KIND_TOOL_ASK | KIND_QUESTION | KIND_OFFER
    session_id: str
    request_id: str = ""
    behavior: str = ""
    question_id: str = ""
    offer: str = ""
    choices: int = 0
    index: int = 0            # 1-based
    words: str = ""
    who: str = ""
    label: str = ""           # what the Undo says was chosen

    @property
    def own_words(self) -> bool:
        return bool(self.words)

    @property
    def key(self) -> str:
        """The ask itself, so a second press on it replaces the first."""
        if self.kind == KIND_TOOL_ASK:
            return self.request_id
        if self.kind == KIND_QUESTION:
            return self.question_id
        return f"{self.session_id}:{self.offer}"

    @property
    def ident(self) -> str:
        """The Undo notification's identifier."""
        return f"{notifier.CATEGORY_UNDO}:{self.key}"

    @property
    def undo_title(self) -> str:
        if self.kind == KIND_TOOL_ASK:
            verb = "allowed" if self.behavior == "allow" else "denied"
            return f"You {verb}: {self.label}"
        return f"You answered {self.who or 'the agent'}: {self.label}"


def answer_from(action: str, info: dict,
                reply: Optional[Reply]) -> Optional[Answer]:
    """The answer a button press means, or None where the notification does
    not carry enough to aim it (an old one carries only `session_id`)."""
    sid = str(info.get("session_id") or "")
    who = str(info.get("who") or "")
    if not sid:
        return None
    if action in (notifier.ACTION_ALLOW, notifier.ACTION_DENY):
        rid = str(info.get("request_id") or "")
        if not rid:
            return None
        return Answer(KIND_TOOL_ASK, sid, request_id=rid,
                      behavior=action, who=who,
                      label=str(info.get("what") or "use a tool"))
    if action != notifier.ACTION_ANSWER or reply is None or reply.refusal:
        return None
    kind = str(info.get("kind") or "")
    labels = [str(x) for x in (info.get("labels") or [])]
    if reply.words:
        label = plain(reply.words, 80)
    elif 1 <= reply.index <= len(labels):
        label = _RECOMMENDED.sub("", labels[reply.index - 1])
    else:
        label = str(reply.index)
    common = dict(choices=_int(info.get("choices")), index=reply.index,
                  words=reply.words, who=who, label=label)
    if kind == KIND_QUESTION and info.get("question_id"):
        return Answer(kind, sid, question_id=str(info["question_id"]), **common)
    if kind == KIND_OFFER and info.get("offer"):
        return Answer(kind, sid, offer=str(info["offer"]), **common)
    return None


class HeldAnswers:
    """Presses waiting out their five seconds, keyed by the Undo's identifier.
    Main thread only; the clock is injected."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._held: dict = {}

    def __len__(self) -> int:
        return len(self._held)

    def hold(self, ident: str, answer) -> Optional[object]:
        """Hold `answer`; returns the one it replaced."""
        previous = self._held.pop(ident, None)
        self._held[ident] = (self._clock() + HOLD_SECONDS, answer)
        return previous[1] if previous else None

    def undo(self, ident: str):
        entry = self._held.pop(ident, None)
        return entry[1] if entry else None

    def due(self, now: Optional[float] = None) -> list:
        now = self._clock() if now is None else now
        ripe = [(k, v[1]) for k, v in self._held.items() if now >= v[0]]
        for ident, _ in ripe:
            del self._held[ident]
        return ripe

    def take_all(self) -> list:
        taken = [(k, v[1]) for k, v in self._held.items()]
        self._held.clear()
        return taken

    def drop_all(self) -> list:
        """Forget everything; returns the identifiers dropped."""
        dropped = list(self._held)
        self._held.clear()
        return dropped


# ── an answer the panel holds ───────────────────────────────────────────────

#: Announced at once; more than a person can press in five seconds.
PANEL_HELD_MAX = 20
ALREADY_SENT = "That answer was already sent."
MAYBE_SENT = "Your answer may not have been sent"
PANEL_WENT = "Dark Army's window stopped while it was waiting."
PANEL_WENT_SENDING = "Dark Army's window stopped while it was being sent."
_PANEL_ID = re.compile(r"[A-Za-z0-9-]{1,64}")


class PanelHeld(NamedTuple):
    ident: str
    words: str
    session_id: str
    sending: bool


class PanelHeldEnded(NamedTuple):
    ident: str
    outcome: str
    sentence: str


def _panel_id(value) -> str:
    ident = value.get("id") if isinstance(value, dict) else None
    return ident if isinstance(ident, str) and _PANEL_ID.fullmatch(ident) else ""


def panel_held(value) -> Optional[PanelHeld]:
    """A `held_press` line from the panel, or None where it is not one."""
    ident = _panel_id(value)
    if not ident:
        return None
    words, sid = value.get("words"), value.get("session_id")
    if not (isinstance(words, str) and isinstance(sid, str)):
        return None
    words = plain(words, 200)
    # "" is a parked question on a card nobody works on.
    if not words or len(sid) > 200:
        return None
    return PanelHeld(ident, words, sid, value.get("sending") is True)


def panel_held_ended(value) -> Optional[PanelHeldEnded]:
    """A `held_press_ended` line, or None."""
    ident = _panel_id(value)
    outcome = value.get("outcome") if ident else None
    if outcome not in ("sent", "undone", "refused", "shown"):
        return None
    sentence = value.get("sentence")
    return PanelHeldEnded(ident, outcome,
                          plain(sentence, 300) if isinstance(sentence, str) else "")


# ── the send ────────────────────────────────────────────────────────────────

def still_current(answer: Answer, row: Optional[dict]) -> bool:
    """Whether the newest row still asks what was answered. A permission is
    checked in `send`, against the open prompt itself."""
    if answer.kind == KIND_TOOL_ASK:
        return True
    if row is None:
        return False
    if answer.kind == KIND_QUESTION:
        question = _question_of(row)
        return bool(question) and str(question.get("id") or "") == answer.question_id
    return alerting.offer_stamp(row) == answer.offer


#: Refusals after which the words may sit unsent on the input line.
_LEFT_ON_THE_LINE = (session_io.PTY_BUSY_REFUSAL,
                     session_io.PTY_TYPED_NOT_SENT_REFUSAL)


async def send(daemon, answer: Answer) -> tuple:
    """The one daemon call for this answer, on the daemon's loop."""
    if answer.kind == KIND_TOOL_ASK:
        # Checked here, on the daemon's loop, with no await before the call:
        # a verdict staged elsewhere (not yet collected by the hook) would
        # otherwise be overwritten by this one.
        prompt = daemon._permission_requests.get(answer.request_id)
        if not isinstance(prompt, dict) or prompt.get("verdict"):
            return False, "That prompt has already been answered."
        return await daemon.answer_permission(answer.request_id,
                                              answer.behavior)
    if answer.kind == KIND_QUESTION:
        if answer.words:
            return await daemon.answer_question(
                answer.session_id, answer.question_id, 0,
                other_text=answer.words)
        return await daemon.answer_question(
            answer.session_id, answer.question_id, answer.index - 1)
    text = answer.words
    if not text:
        text, refusal = daemon.reply_option_text(
            answer.session_id, answer.index, answer.choices, answer.offer)
        if not text:
            return False, refusal
    # A person's own door, as the panel's reply box is (`api_server._reply`):
    # unmarked, the words would be booked as a line Dark Army wrote itself.
    with steering.from_door():
        ok, detail = await daemon.reply_to_session(answer.session_id, text)
    if ok or detail in _LEFT_ON_THE_LINE:
        daemon.note_person_typed(answer.session_id, f"{text}\r")
    return ok, detail


def ending(ok, detail) -> tuple:
    """`(outcome, sentence)` for what the daemon answered."""
    if ok and detail == steering.STEER_QUEUED_NOTE:
        return "queued", ""           # not typed yet: not called sent
    if ok:
        return "sent", ""
    sentence = plain(detail, 300)
    if "already been answered" in sentence:
        return "stale", ALREADY_ANSWERED
    return "refused", sentence or SEND_BROKE
