"""One conversation shape for Claude Code, Codex and Grok transcripts.

Grok's journal carries no clock on any record: every Grok turn is emitted
with ``ts`` 0.0, and the phone draws no time for those rows. The path of a
journal is an argument to the reader and never leaves this module — not on
the page, not in an INFO log line.
"""
from __future__ import annotations

import json
import os
import re
import stat
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from . import chief
from .work_mark import split_work

from .ai_title import _SYNTHETIC_PROMPT_PREFIXES, _first_text
from .codex_rollouts import _is_synthetic_prompt, _text, _tool_input
from .grok_chat import _USER_QUERY_RE, _genuine_user_prompt, _user_content
from .grok_usage import DeltaCache
from .session_stats import (
    _ACTIONS_RE,
    _CHANNEL_USER_RE,
    _COMMAND_ECHO_PREFIXES,
    _COMMAND_NAME_RE,
    _TLDR_RE,
    _is_channel_user_message,
    _is_tool_result,
)

KINDS = ("user", "agent", "tool", "result", "note")
PAGE_TURNS = 150
PAGE_BYTES = 200_000
#: Transcripts held folded per provider. A phone reads one session at a
#: time and the Mac's detail pane one more; 256 kept every transcript a
#: browsing thumb had ever opened resident.
CACHE_FILES = 16
TURN_TEXT_CHARS = 12_000
TOOL_BRIEF_CHARS = 120
RESULT_SUMMARY_CHARS = 160
UNKNOWN_SESSION_REFUSAL = "Dark Army is not watching that session"
NO_TRANSCRIPT_REASON = "Dark Army has not found this session's transcript yet"
NO_HELPER_REASON = "Dark Army has not found this helper's transcript yet"
HELPER_PROVIDER_REASON = "Only a Claude Code session's helpers can be read here"
#: A helper id as the wire may carry it: Claude Code's are hex. The shape is
#: the path guard — the id becomes ``agent-<id>.jsonl`` under the session's
#: own ``subagents`` folder and can name nothing else.
AGENT_ID_RE = r"[A-Za-z0-9_-]{1,64}"
#: The reader's cache key for helpers' journals — not a provider.
SIDECHAIN = "claude-sidechain"

_TOOL_BRIEF_KEYS = (
    "command", "file_path", "path", "pattern", "query", "url",
    "description", "prompt",
)
#: The one line a compaction summary folds to.
COMPACTED_NOTE = "context compacted — the agent continues from a summary"
#: The close of the wrapper Dark Army's channel puts around a reply.
CHANNEL_CLOSE_TAG = "</channel>"
#: The note a usage-limit refusal folds to when Claude Code gave no words.
LIMIT_NOTE = "usage limit reached — the agent resumes when it resets"
#: The commands a chat shows as the person's own line. Closed on purpose: the
#: record does not say who typed one and Dark Army types commands too (a card
#: opens with `/buildidea`), so only a command the person alone can send
#: belongs here.
SHOWN_COMMANDS = frozenset({"waiting"})
_COMMAND_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)


def shown_command(lead: str) -> str:
    """A command record as the line that was sent, or `""` to keep it out.
    The record has to *open* with a command tag: a reminder quoting one is
    still the machine's."""
    if not lead.startswith(_COMMAND_ECHO_PREFIXES):
        return ""
    name = _COMMAND_NAME_RE.search(lead)
    if not name or name.group(1) not in SHOWN_COMMANDS:
        return ""
    args = _COMMAND_ARGS_RE.search(lead)
    words = args.group(1).strip() if args else ""
    return f"/{name.group(1)} {words}" if words else f"/{name.group(1)}"


def _is_usage_limit(obj: dict) -> bool:
    """Claude Code's synthetic line for a turn the plan's limit refused:
    `apiError` names it, and older builds said "usage limit reached" or
    "You've hit your … limit" in the text alone."""
    if obj.get("apiError") == "usage_limit_reached":
        return True
    msg = obj.get("message")
    text = _join_text_blocks(msg.get("content")) if isinstance(msg, dict) else ""
    lead = str(text or "").lstrip().lower()
    return lead.startswith("you've hit your") or "usage limit reached" in lead[:80]


def _ts_epoch(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str) or not value:
        return 0.0
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _collapse(text: str) -> str:
    return " ".join(str(text or "").split())


def clamp_text(text: str) -> tuple[str, bool]:
    raw = str(text or "")
    if len(raw) <= TURN_TEXT_CHARS:
        return raw, False
    return raw[:TURN_TEXT_CHARS], True


def tool_brief(name: str, payload) -> str:
    data = payload if isinstance(payload, dict) else {}
    picked = ""
    # A command that says what it is for is read as that, not as its text.
    command, said = data.get("command"), data.get("description")
    if (isinstance(command, str) and command.strip()
            and isinstance(said, str) and said.strip()):
        picked = said
    for key in () if picked else _TOOL_BRIEF_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            picked = value
            break
    if not picked:
        for value in data.values():
            if isinstance(value, str) and value.strip():
                picked = value
                break
    return _collapse(picked)[:TOOL_BRIEF_CHARS]


#: The tools that put an interview in front of the person
#: (`session_stats._QUESTION_TOOLS`).
QUESTION_TOOLS = ("AskUserQuestion", "ask_user_question")


def question_text(payload) -> str:
    """An `AskUserQuestion` call, as the words the person is being asked:
    each question with its header in bold, then one line per option with its
    description. The chat folds every tool call into a steps line it does not
    draw, so without this the interview never appeared in the conversation
    and a chat whose answer card was empty showed the lead-in and nothing
    after it (19 Dec 2026). Empty when the input names no question."""
    data = payload if isinstance(payload, dict) else {}
    raw = data.get("questions")
    items = raw if isinstance(raw, list) else [data]
    blocks = []
    for item in items:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        if not question:
            continue
        header = str(item.get("header") or "").strip()
        lines = [f"**{header}** · {question}" if header else f"**{question}**"]
        options = item.get("options")
        for option in options if isinstance(options, list) else []:
            if isinstance(option, dict):
                label = str(option.get("label") or "").strip()
                note = str(option.get("description") or "").strip()
            else:
                label, note = str(option or "").strip(), ""
            if label:
                lines.append(f"- {label} — {note}" if note else f"- {label}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


#: The tools that hand the person a file: a screenshot, a report, a build.
FILE_TOOLS = ("SendUserFile",)
#: Files one sent-file turn carries; a longer list is cut, not refused.
SENT_FILES_MAX = 12


def sent_files(payload) -> tuple[str, list[str]]:
    """A `SendUserFile` call, as the words the chat draws and the files it
    carries. The chat folds every tool call into a steps line it does not
    draw, so four screenshots sent to the person showed as nothing at all in
    Dark Army's chat (19 Dec 2026). The words are the caption, or the
    files' names when there is none; the files are the paths as given, which
    the Mac draws as pictures and every other client may ignore."""
    data = payload if isinstance(payload, dict) else {}
    raw = data.get("files")
    items = raw if isinstance(raw, list) else [raw]
    files = [str(f).strip() for f in items if isinstance(f, str) and f.strip()]
    files = files[:SENT_FILES_MAX]
    caption = str(data.get("caption") or "").strip()
    if not caption and files:
        names = ", ".join(os.path.basename(f) or f for f in files)
        caption = f"📎 {names}"
    return caption, files


#: Pictures one of the person's messages carries; more are cut, not refused.
PASTED_PICTURES_MAX = SENT_FILES_MAX
#: A pasted picture larger than this (decoded) is not written out.
PASTED_PICTURE_BYTES_MAX = 20 * 1024 * 1024
_PICTURE_EXTENSIONS = {
    "image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg",
    "image/gif": "gif", "image/webp": "webp",
}


def _pictures_dir() -> str:
    from . import paths
    return str(paths.PASTED_PICTURES_DIR)


def pasted_pictures(content, folder: str | None = None) -> list[str]:
    """The pictures the person pasted into a Claude Code message, as files on
    this Mac. Claude Code keeps a pasted picture only as base64 inside the
    journal line (an ``image`` block beside the ``[Image #1]`` text), so the
    chat drew the words and never the picture (20 Dec 2026). Each is written
    once, 0600 inside a 0700 folder, named by a digest of its bytes, so a
    re-read of the journal finds the file already there; the paths ride the
    turn's ``files`` exactly as a sent file's do. Unreadable or oversized
    blocks are skipped, never raised."""
    if not isinstance(content, list):
        return []
    import base64
    import hashlib
    out: list[str] = []
    for item in content:
        if len(out) >= PASTED_PICTURES_MAX:
            break
        if not isinstance(item, dict) or item.get("type") != "image":
            continue
        source = item.get("source")
        if not isinstance(source, dict) or source.get("type") != "base64":
            continue
        ext = _PICTURE_EXTENSIONS.get(str(source.get("media_type") or "").lower())
        data = source.get("data")
        if ext is None or not isinstance(data, str) or not data:
            continue
        if len(data) > PASTED_PICTURE_BYTES_MAX * 4 // 3 + 4:
            continue
        try:
            raw = base64.b64decode(data, validate=False)
        except (ValueError, TypeError):
            continue
        if not raw:
            continue
        base = folder or _pictures_dir()
        path = os.path.join(base, f"{hashlib.sha256(raw).hexdigest()[:24]}.{ext}")
        if not os.path.exists(path):
            try:
                os.makedirs(base, mode=0o700, exist_ok=True)
                tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(raw)
                os.replace(tmp, path)
            except OSError:
                continue
        out.append(path)
    return out


def result_summary(text: str) -> str:
    for line in str(text or "").splitlines():
        collapsed = _collapse(line)
        if collapsed:
            return collapsed[:RESULT_SUMMARY_CHARS]
    return _collapse(text)[:RESULT_SUMMARY_CHARS]


def file_key(path: str, first_ts: float) -> str:
    try:
        st = os.stat(path)
    except OSError:
        return ""
    return f"{st.st_ino}:{int(first_ts)}"


def _strip_markers(text: str) -> str:
    return _ACTIONS_RE.sub(" ", _TLDR_RE.sub(" ", text or ""))


def channel_reply_text(lead: str) -> str:
    """The person's words inside a channel `kind="user"` record: the opening
    tag and the trailing close removed, the ends trimmed. ``""`` when ``lead``
    does not open with the tag. Only the trailing close goes; an inner
    ``</channel>`` is the person's own text."""
    m = _CHANNEL_USER_RE.match(lead or "")
    if m is None:
        return ""
    body = lead[m.end():].strip()
    if body.endswith(CHANNEL_CLOSE_TAG):
        body = body[: -len(CHANNEL_CLOSE_TAG)].strip()
    # A card's question pushed straight to the session carries Dark Army's
    # own direction after it (`daemon_board.ask_direct_tail`): the person
    # never typed that, so it is not drawn as their turn.
    tail = _ASK_DIRECT_TAIL_RE.search(body)
    if tail is not None:
        body = body[: tail.start()].rstrip()
    return body


#: `daemon_board.ask_direct_tail`, either tool name; matched only at the end.
_ASK_DIRECT_TAIL_RE = re.compile(
    r"\s*Answer this question about your card through "
    r"\w+_answer_card\. Write one answer; change nothing else\.\Z")


def _join_text_blocks(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for item in content:
        if isinstance(item, dict) and item.get("type") == "text":
            value = item.get("text")
            if isinstance(value, str) and value:
                parts.append(value)
    return "\n".join(parts)


def _result_text(output) -> str:
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        joined = _text(output)
        if joined:
            return joined
        parts = []
        for item in output:
            if isinstance(item, dict):
                value = item.get("text")
                if isinstance(value, str) and value:
                    parts.append(value)
            elif isinstance(item, str) and item:
                parts.append(item)
        return "\n".join(parts)
    return ""


def _tool_input_from(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


@dataclass
class Turn:
    seq: int
    kind: str
    ts: float
    text: str = ""
    tool: str = ""
    brief: str = ""
    call_id: str = ""
    result_bytes: int = 0
    truncated: bool = False
    #: Files the agent handed the person (`sent_files`); empty otherwise.
    files: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "files": list(self.files),
            "seq": self.seq,
            "kind": self.kind,
            "ts": self.ts,
            "text": self.text,
            "tool": self.tool,
            "brief": self.brief,
            "call_id": self.call_id,
            "result_bytes": self.result_bytes,
            "truncated": self.truncated,
        }


#: The label ahead of an agent's reasoning shown in place of reply text
#: (byte-equal with `CommAskStub.thinkingLead` in `MissionChatPane.swift`).
THINKING_LEAD = "*From its thinking (no reply text came with this question):*"


@dataclass
class _Accum:
    turns: list = field(default_factory=list)
    offset: int = 0
    folded: int = 0
    key: str = ""
    first_ts: float = 0.0
    #: The assistant message being folded: Claude Code writes one journal
    #: record per content block, all sharing `message.id`, so a thinking
    #: record and the question record after it link through these.
    msg_id: str = ""
    msg_spoke: bool = False
    msg_thought: list = field(default_factory=list)


def _finalize(acc: _Accum) -> _Accum:
    return acc


def _push(acc: _Accum, kind: str, ts: float, **fields: Any) -> None:
    text = str(fields.pop("text", "") or "")
    truncated = bool(fields.pop("truncated", False))
    if text:
        text, clamped = clamp_text(text)
        truncated = truncated or clamped
    if acc.first_ts == 0.0 and ts:
        acc.first_ts = float(ts)
    acc.turns.append(Turn(
        seq=len(acc.turns),
        kind=kind,
        ts=float(ts),
        text=text,
        truncated=truncated,
        **fields,
    ))


def _own_words_answer(tur) -> str:
    """The words of a one-question, pick-one `AskUserQuestion` answered in the
    person's own words — an answer that is none of the offered labels — else
    "". Claude Code's `toolUseResult` is `{questions, answers, annotations}`;
    anything shaped otherwise draws nothing."""
    if not isinstance(tur, dict):
        return ""
    questions, answers = tur.get("questions"), tur.get("answers")
    if (not isinstance(questions, list) or len(questions) != 1
            or not isinstance(questions[0], dict)
            or questions[0].get("multiSelect") is True
            or not isinstance(answers, dict) or len(answers) != 1):
        return ""
    answer = next(iter(answers.values()))
    if not isinstance(answer, str) or not answer.strip():
        return ""
    answer = answer.strip()
    options = questions[0].get("options")
    labels = {str(o.get("label")) for o in (options if isinstance(options, list) else [])
              if isinstance(o, dict)}
    return "" if answer in labels else answer


def fold_claude(obj: dict, acc: _Accum, *, sidechain: bool = False) -> None:
    """One Claude Code journal line. ``sidechain`` is a helper's own
    journal (``subagents/agent-<id>.jsonl``), where **every** line carries
    ``isSidechain`` — the brief the helper was handed included — so the
    session reader's skip would hide the one prompt that says what the
    helper is doing."""
    otype = obj.get("type")
    ts = _ts_epoch(obj.get("timestamp"))
    msg = obj.get("message")
    msg = msg if isinstance(msg, dict) else {}
    content = msg.get("content")
    if otype == "attachment":
        # A message the person typed while the agent was mid-turn is not a
        # `user` record: Claude Code writes it as a `queued_command`
        # attachment, placed where the agent took it in. Skipped, the chat
        # had no turn for it, so the panel's "sent" echo never landed and
        # stayed drawn below the answer it had prompted. Only the person's
        # own words count: task notifications and helpers' hand-backs are
        # queued the same way, under another origin.
        if obj.get("isSidechain") is True and not sidechain:
            return
        att = obj.get("attachment")
        if not isinstance(att, dict) or att.get("type") != "queued_command":
            return
        origin = att.get("origin")
        if not isinstance(origin, dict) or origin.get("kind") != "human":
            return
        if att.get("commandMode", "prompt") != "prompt":
            return
        prompt = att.get("prompt")
        text = prompt if isinstance(prompt, str) else _join_text_blocks(prompt)
        pictures = pasted_pictures(prompt)
        if (isinstance(text, str) and text.strip()) or pictures:
            _push(acc, "user", ts or _ts_epoch(att.get("timestamp")),
                  text=text if isinstance(text, str) else "", files=pictures)
        return
    if otype == "user":
        if _is_tool_result(content):
            blocks = content if isinstance(content, list) else []
            for block in blocks:
                if not isinstance(block, dict) or block.get("type") != "tool_result":
                    continue
                raw = _join_text_blocks(block.get("content"))
                if not raw and isinstance(block.get("content"), str):
                    raw = block.get("content") or ""
                _push(
                    acc, "result", ts,
                    text=result_summary(raw),
                    call_id=str(block.get("tool_use_id") or ""),
                    result_bytes=len(raw),
                )
            own = _own_words_answer(obj.get("toolUseResult"))
            if own:
                # An answer typed into the question's free-text row is the
                # person's own line; a pick (a label) draws nothing.
                _push(acc, "user", ts, text=own)
            return
        if obj.get("isSidechain") is True and not sidechain:
            return
        text = _join_text_blocks(content) if not isinstance(content, str) else content
        if not isinstance(text, str):
            text = ""
        lead = text.lstrip()
        if obj.get("isMeta") is True:
            # A reply typed in Dark Army's panel or on the phone:
            # `reply_to_session`'s `kind="user"` channel event, written as an
            # `isMeta` record with `origin.kind == "channel"`. It is the
            # person's turn, drawn without the wrapper. `kind="fleet"` and
            # every other meta record stay out.
            if _is_channel_user_message(obj, lead):
                body = channel_reply_text(lead)
                if body:
                    _push(acc, "user", ts, text=body)
            return
        # The summary `/compact` (or an automatic compaction) hands the agent
        # is a `user` record Claude Code wrote, not the person's words: drawn
        # as one it read "You said:" over pages of raw markdown. The turns it
        # summarises are still earlier in this same journal, so one line
        # saying where the break is covers it.
        if obj.get("isCompactSummary") is True:
            _push(acc, "note", ts, text=COMPACTED_NOTE)
            return
        if lead.startswith(_SYNTHETIC_PROMPT_PREFIXES):
            sent = shown_command(lead)
            if sent:
                _push(acc, "user", ts, text=sent)
            return
        pictures = pasted_pictures(content)
        if text.strip() or pictures:
            _push(acc, "user", ts, text=text, files=pictures)
        return
    if otype != "assistant":
        return
    model = msg.get("model")
    if model == "<synthetic>" and _is_usage_limit(obj):
        # "You've hit your 5-hour limit · resets 2:20pm": Claude Code's own
        # line when the plan's limit refuses a turn. Dropped with every other
        # synthetic line, the chat sat on the person's message with no answer
        # while the terminal said why (6 Dec 2026). One note, Claude Code's
        # words verbatim.
        text = _collapse(_join_text_blocks(content)) or LIMIT_NOTE
        _push(acc, "note", ts, text=f"⚠ {text}")
        return
    if not isinstance(model, str) or model == "<synthetic>":
        return
    parts = []
    tools = []
    mid = str(msg.get("id") or "")
    if not mid or mid != acc.msg_id:
        acc.msg_id = mid
        acc.msg_spoke = False
        acc.msg_thought = []
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            kind = item.get("type")
            if kind == "text":
                raw = str(item.get("text") or "")
                parts.append(_strip_markers(raw))
            elif kind == "thinking":
                thought = item.get("thinking")
                if isinstance(thought, str) and thought.strip():
                    acc.msg_thought.append(thought)
            elif kind == "tool_use":
                tools.append(item)
    spoken = "\n".join(p for p in parts if p).strip()
    if spoken:
        _push(acc, "agent", ts, text=spoken)
        acc.msg_spoke = True
    for item in tools:
        tin = item.get("input") if isinstance(item.get("input"), dict) else {}
        if str(item.get("name") or "") in QUESTION_TOOLS:
            asked = question_text(tin)
            if asked:
                # A question that came with no reply text, only reasoning:
                # show the reasoning, labelled, so the person is never
                # asked to decide blind (21 Dec 2026).
                if not acc.msg_spoke and acc.msg_thought:
                    body = "\n\n".join(t.strip() for t in acc.msg_thought)
                    _push(acc, "agent", ts, text=THINKING_LEAD + "\n\n" + body)
                    acc.msg_spoke = True
                _push(acc, "agent", ts, text=asked)
        elif str(item.get("name") or "") in FILE_TOOLS:
            words, files = sent_files(tin)
            if files:
                _push(acc, "agent", ts, text=words, files=files)
        _push(
            acc, "tool", ts,
            tool=str(item.get("name") or ""),
            brief=tool_brief(str(item.get("name") or ""), tin),
            call_id=str(item.get("id") or ""),
        )


def fold_codex(obj: dict, acc: _Accum) -> None:
    if obj.get("type") != "response_item":
        return
    payload = obj.get("payload")
    payload = payload if isinstance(payload, dict) else {}
    ts = _ts_epoch(obj.get("timestamp"))
    ptype = payload.get("type")
    if ptype == "message":
        role = payload.get("role")
        text = _text(payload.get("content"))
        if role == "user":
            if _is_synthetic_prompt(text):
                return
            if text.strip():
                _push(acc, "user", ts, text=text)
        elif role == "assistant":
            spoken = _strip_markers(text).strip()
            if spoken:
                _push(acc, "agent", ts, text=spoken)
        return
    if ptype in ("function_call", "custom_tool_call"):
        name = str(payload.get("name") or "")
        _push(
            acc, "tool", ts,
            tool=name,
            brief=tool_brief(name, _tool_input(payload)),
            call_id=str(payload.get("call_id") or payload.get("id") or ""),
        )
        return
    if ptype in ("function_call_output", "custom_tool_call_output"):
        raw = _result_text(payload.get("output"))
        _push(
            acc, "result", ts,
            text=result_summary(raw),
            call_id=str(payload.get("call_id") or payload.get("id") or ""),
            result_bytes=len(raw),
        )
        return
    if ptype == "agent_message":
        author = str(payload.get("author") or "")
        recipient = str(payload.get("recipient") or "")
        body = _text(payload.get("content")) or str(payload.get("text") or "")
        _push(acc, "note", ts, text=f"{author} → {recipient}: {body}")


def fold_grok(obj: dict, acc: _Accum) -> None:
    kind = obj.get("type")
    ts = 0.0
    if kind == "user":
        if not _genuine_user_prompt(obj):
            return
        text = _first_text(_user_content(obj))
        match = _USER_QUERY_RE.search(text)
        if match:
            text = match.group(1)
        if text.strip():
            _push(acc, "user", ts, text=text.strip())
        return
    if kind == "assistant":
        content = obj.get("content")
        spoken = ""
        if isinstance(content, str) and content:
            spoken = _strip_markers(content).strip()
        if spoken:
            _push(acc, "agent", ts, text=spoken)
        calls = obj.get("tool_calls")
        if isinstance(calls, list):
            for call in calls:
                if not isinstance(call, dict):
                    continue
                name = str(call.get("name") or "")
                _push(
                    acc, "tool", ts,
                    tool=name,
                    brief=tool_brief(name, _tool_input_from(call.get("arguments"))),
                    call_id=str(call.get("id") or ""),
                )
        return
    if kind == "tool_result":
        raw = obj.get("content")
        if not isinstance(raw, str):
            raw = _first_text(raw)
        raw = raw if isinstance(raw, str) else ""
        _push(
            acc, "result", ts,
            text=result_summary(raw),
            call_id=str(obj.get("tool_call_id") or obj.get("toolCallId") or ""),
            result_bytes=len(raw),
        )


def _fold_line(folder: Callable[[dict, _Accum], None], line: str, acc: _Accum) -> None:
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return
    if not isinstance(obj, dict):
        return
    acc.folded += 1
    folder(obj, acc)


def _fold_claude_line(line: str, acc: _Accum) -> None:
    _fold_line(fold_claude, line, acc)


def _fold_claude_sidechain_line(line: str, acc: _Accum) -> None:
    _fold_line(lambda obj, a: fold_claude(obj, a, sidechain=True), line, acc)


def _fold_codex_line(line: str, acc: _Accum) -> None:
    _fold_line(fold_codex, line, acc)


def _fold_grok_line(line: str, acc: _Accum) -> None:
    _fold_line(fold_grok, line, acc)


#: The least a quote with its head cut must hold to be searched for.
_HEAD_CUT_CHARS = 200


def _strip_comments(text: str) -> str:
    """``text`` without its HTML comments, which are no part of what was said.
    One pass that stops at the first unclosed ``<!--``: a pattern search is
    quadratic on many of them, and this runs under the reader's lock."""
    if "-->" not in text:
        return text
    out, pos = [], 0
    while True:
        start = text.find("<!--", pos)
        end = text.find("-->", start + 4) if start >= 0 else -1
        if end < 0:
            break
        out.append(text[pos:start])
        pos = end + 3
    out.append(text[pos:])
    return " ".join(out)


def _fit_shape(turn: dict, envelope: int) -> None:
    """A page always carries one turn, so a first turn whose shape takes it
    past ``PAGE_BYTES`` loses its rows' whole messages, and then the shape."""
    def over() -> bool:
        return envelope + len(json.dumps(turn)) + 2 > PAGE_BYTES

    if not over():
        return
    for row in turn["shape"].get("rows") or []:
        row["full"] = ""
    if over():
        del turn["shape"]


class ConversationReader:
    """Paged turns from a journal, one ``DeltaCache`` per provider.

    ``page`` serialises on a lock: ``DeltaCache`` is not itself thread-safe,
    and two phones can ask for the same file on concurrent executor hops.
    ``since`` is a slice index into the list this reader owns; it never
    rewinds the cache.
    """

    def __init__(self) -> None:
        self._caches = {
            "claude": DeltaCache(_Accum, _fold_claude_line, _finalize, CACHE_FILES),
            "codex": DeltaCache(_Accum, _fold_codex_line, _finalize, CACHE_FILES),
            "grok": DeltaCache(_Accum, _fold_grok_line, _finalize, CACHE_FILES),
            # A helper's own journal: Claude's shape, sidechain lines kept.
            SIDECHAIN: DeltaCache(_Accum, _fold_claude_sidechain_line,
                                  _finalize, CACHE_FILES),
        }
        # Re-entrant: a page's shape reader searches another journal through
        # `reply_containing` while the page holds it.
        self._lock = threading.RLock()
        #: `{path: (turns scanned, newest work mark's seq, journal key)}`.
        self._work_marks: dict = {}

    def _newest_mark(self, path: str, key: str, turns: list) -> int:
        """The `seq` of the newest agent turn that raises the work card, -1
        where there is none. Only turns not seen before are scanned. The
        caller holds the lock and passes the turns its page serves."""
        seen, found, scanned = self._work_marks.get(path, (0, -1, ""))
        if seen > len(turns) or scanned != key:
            seen, found = 0, -1
        for turn in turns[seen:]:
            if (turn.kind == "agent" and not turn.truncated
                    and split_work(turn.text) is not None
                    and chief.ask_block(turn.text.strip()) is None):
                found = turn.seq
        self._work_marks[path] = (len(turns), found, key)
        while len(self._work_marks) > CACHE_FILES:
            self._work_marks.pop(next(iter(self._work_marks)))
        return found

    def reply_containing(self, provider: str, path: str, quote: str) -> str:
        """The newest agent message in ``path`` that ``quote`` is, verbatim,
        else ``""``. The quote is one folded line (`chief.answer_line`): an
        ellipsis at its end says it was clipped, so it must open the message;
        one at its start says the head was cut (`_tail_prose`), so it must
        close it; with neither it must be the whole message. A quote with
        its head cut must also be long enough not to match by chance. In
        doubt the answer is ``""`` and the quote stands alone."""
        said = " ".join(_strip_comments(str(quote or "")).split())
        # Cut inside a comment: what is left must be the whole message.
        said, opened, _ = said.partition("<!--")
        said = said.strip()
        head = said.startswith("\u2026")
        tail = not opened and said.endswith("\u2026")
        core = said.strip("\u2026").strip()
        if not core or not path or (head and len(core) < _HEAD_CUT_CHARS):
            return ""
        try:
            if not stat.S_ISREG(os.stat(path).st_mode):
                return ""
        except OSError:
            return ""
        cache = self._caches.get(provider) or self._caches["claude"]
        with self._lock:
            acc = cache.get(path)
            for turn in reversed(acc.turns):
                if turn.kind != "agent":
                    continue
                words = " ".join(_strip_comments(turn.text).split())
                if head and tail:
                    hit = core in words
                elif tail:
                    hit = words.startswith(core)
                elif head:
                    hit = words.endswith(core)
                else:
                    hit = words == core
                if hit:
                    return turn.text
        return ""

    def page(self, provider: str, path: str, since: int, key: str,
             *, sidechain: bool = False, shape: Callable | None = None,
             namer=None, work=None) -> dict:
        """``sidechain`` reads a Claude Code helper's own journal; the page
        still says ``provider: "claude"``.

        ``shape(kind, text, truncated)`` (`chat_cards.shape_of`) is applied to
        each turn before its JSON is measured; a result is the turn's
        ``shape`` and None adds no key. A helper's journal gets none.

        ``namer`` puts what a turn's codes stand for beside it, as ``names``
        (`chat_names`): ``namer.prepare(values)`` once for the window's
        words and its card shapes, then ``namer(turn)``. Counted in the byte
        bound, and dropped before a message is.

        ``work(newest)`` is called where the journal holds a mark, with the
        newest one's `seq` among the turns this page was cut from, and answers
        a `work_in_hand.PageWork`: it rewrites the marked turns and adds the
        page's ``work`` key, both inside the byte bound."""
        provider = provider or "claude"
        if not path:
            return {
                "available": False,
                "reason": NO_TRANSCRIPT_REASON,
                "provider": provider,
            }
        try:
            st = os.stat(path)
        except OSError:
            st = None
        if st is not None and not stat.S_ISREG(st.st_mode):
            return {
                "available": False,
                "reason": NO_TRANSCRIPT_REASON,
                "provider": provider,
            }
        cache = (self._caches[SIDECHAIN] if sidechain
                 else self._caches.get(provider) or self._caches["claude"])
        with self._lock:
            acc = cache.get(path)
            acc.key = file_key(path, acc.first_ts)
            reset = bool(key) and key != acc.key
            if since > len(acc.turns):
                reset = True
            start = 0 if reset else max(int(since or 0), 0)
            window = [turn.to_dict()
                      for turn in acc.turns[start:start + PAGE_TURNS]]
            key, total_turns = acc.key, len(acc.turns)
            newest = (self._newest_mark(path, key, acc.turns)
                      if work is not None else -1)
        # Outside the lock, so composing the card never holds up a reader.
        marked = work(newest) if newest >= 0 else None
        # The byte bound is met in one pass: each turn is serialised
        # once for its length, the envelope once with the turns out,
        # and the page is the longest prefix that fits. Dropping a turn
        # and re-serialising the whole page cost 0.65 s per page on a
        # transcript of long turns. The envelope is measured with the
        # full window's `next_seq` and `more`, which is never shorter
        # than a prefix's, so the bound errs by a byte, never over.
        envelope = len(json.dumps(
            self._page_body(provider, key, total_turns, reset, start, [],
                            len(window)),
            allow_nan=False))
        extra = getattr(marked, "extra", None)
        if extra is not None:
            envelope += len(json.dumps({"work": extra}, allow_nan=False))
        keep = 0
        total = envelope
        if sidechain:
            namer = None
        # The window's shapes come first: a card draws words the turn's
        # own text does not hold, and the namer reads them all at once.
        shapes = [None] * len(window)
        if shape is not None and not sidechain:
            shapes = [shape(turn["kind"], turn["text"], turn["truncated"])
                      for turn in window]
        if namer is not None:
            namer.prepare([turn.get("text") or "" for turn in window]
                          + [turn.get("brief") or "" for turn in window]
                          + [got for got in shapes if got])
        for index, turn in enumerate(window):
            if shapes[index]:
                turn["shape"] = shapes[index]
                if marked is not None:
                    marked.apply(key, turn)
                if index == 0:
                    _fit_shape(turn, total)
            if namer is not None:
                got = namer(turn)
                if got:
                    turn["names"] = got
                    if total + len(json.dumps(turn, allow_nan=False)) + 2 \
                            > PAGE_BYTES:
                        del turn["names"]
            # `json.dumps` joins list items with ", ": two bytes each.
            total += len(json.dumps(turn, allow_nan=False)) + (2 if keep else 0)
            if total > PAGE_BYTES:
                break
            keep += 1
        # One turn always goes, however large: a page that never
        # advances would pin the cursor for good.
        kept = window[:max(keep, 1)]
        body = self._page_body(provider, key, total_turns, reset, start, kept,
                               len(kept))
        if extra is not None:
            body["work"] = extra
        return body

    @staticmethod
    def _page_body(provider: str, key: str, total: int, reset: bool,
                   start: int, turns: list, shown: int) -> dict:
        """``shown`` is how far the cursor moves — the turns on the page,
        except when the envelope is being measured with none on it."""
        return {
            "available": True,
            "provider": provider,
            "key": key,
            "reset": reset,
            "turns": turns,
            "next_seq": start + shown,
            "total": total,
            "more": start + shown < total,
            "generated_at": time.time(),
        }
