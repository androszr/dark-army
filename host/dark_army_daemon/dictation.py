"""A paired device's voice clip becomes words, on this Mac only.

The contract's names and numbers, the pure checks, and `Desk`, which owns the
one clip in progress (`docs/transport-contract.md`, *A voice clip becomes
words*). The sound and the words live in memory only and are released on every
way out: no file, no event and no log line holds either.
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
import unicodedata
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("dark-army")

#: The sealed frame kind on `POST /api/upload`.
KIND = "dictate"
RATE = 16_000
#: 0.3 s and 60 s of 16-bit mono samples.
MIN_BYTES = 9_600
MAX_BYTES = 1_920_000
#: The body cap a verified `dictate` frame buys: the longest clip, with room
#: for the blob's nonce and tag.
BODY_CAP = MAX_BYTES + 1024
BODY_SECONDS = 20.0
#: From the slot being taken (the body is in) to the words.
TURN_SECONDS = 40.0
MAX_TEXT = 2_000
MAX_LANG = 16

#: Each reason the client may be given: the inner status and one sentence.
REFUSALS: dict[str, tuple[int, str]] = {
    "bad_sound": (400, "That sound was not in a form this Mac can read."),
    "not_opened": (403, "That sound could not be opened."),
    "not_allowed": (403, "This device may not dictate."),
    "nothing_heard": (409, "No words were heard. Try again."),
    "not_on_device": (409, "This Mac cannot turn that language into text by "
                           "itself. Add it in System Settings, Keyboard, "
                           "Dictation, or speak English."),
    "mic_consent": (409, "Speech recognition is not allowed for Dark Army on "
                         "this Mac. Allow it on the Mac first."),
    "not_ready": (409, "This Mac was not ready to listen. Try again."),
    "too_long": (413, "That is over 60 seconds. Say it in less time."),
    "busy": (429, "This Mac is already listening. Try again in a moment."),
    "timed_out": (504, "No words came back in time. Try again."),
}
#: `too_long` when it is the words that ran over, not the sound.
TEXT_TOO_LONG = "That came to more than 2,000 characters. Say it in less."

#: What the panel may say; anything else reads as `not_ready`.
PANEL_REASONS = frozenset(
    {"nothing_heard", "not_on_device", "mic_consent", "not_ready", "busy"})

_LANG = re.compile(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*")


@dataclass(frozen=True)
class Heard:
    """One clip's outcome. `reason` is empty when there are words."""

    reason: str = ""
    text: str = ""
    lang: str = ""
    detail: str = ""
    #: Seconds of sound, `None` where the header never gave a length.
    seconds: Optional[float] = None

    @property
    def outcome(self) -> str:
        return self.reason or "words"


def _is_lang(value) -> bool:
    return (isinstance(value, str) and len(value) <= MAX_LANG
            and _LANG.fullmatch(value) is not None)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def read_header(body):
    """``(bytes, lang)`` for a header this Mac takes, else the reason.
    ``lang`` is ``""`` when the header named none."""
    if not isinstance(body, dict):
        return "bad_sound"
    for key, wanted in (("v", 1), ("rate", RATE), ("channels", 1)):
        if not _is_int(body.get(key)) or body[key] != wanted:
            return "bad_sound"
    if body.get("format") != "pcm_s16le":
        return "bad_sound"
    lang = ""
    if "lang" in body:
        if not _is_lang(body["lang"]):
            return "bad_sound"
        lang = body["lang"]
    length = body.get("bytes")
    if not _is_int(length):
        return "bad_sound"
    if length > MAX_BYTES:
        return "too_long"
    if length < MIN_BYTES or length % 2:
        return "bad_sound"
    return length, lang


def clean_text(raw):
    """``(text, reason)``: one line with no control characters, or why not."""
    if not isinstance(raw, str):
        return "", "nothing_heard"
    kept = "".join(c for c in raw
                   if c.isspace() or unicodedata.category(c) not in ("Cc", "Cs"))
    text = " ".join(kept.split())
    if not text:
        return "", "nothing_heard"
    if len(text) > MAX_TEXT:
        return "", "too_long"
    return text, ""


def reply(heard: Heard) -> tuple[int, dict]:
    """The inner status and JSON body of the sealed answer."""
    if not heard.reason:
        return 200, {"ok": True, "v": 1, "text": heard.text,
                     "lang": heard.lang, "on_device": True}
    status, sentence = REFUSALS[heard.reason]
    return status, {"ok": False, "reason": heard.reason,
                    "detail": heard.detail or sentence}


def sound_bucket(seconds: Optional[float]) -> str:
    if seconds is None:
        return "unknown"
    if seconds < 5:
        return "under_5"
    return "5_15" if seconds < 15 else "15_60"


def log_clip(heard: Heard, taken: float) -> None:
    """The one log line per clip: never words, a language or an error's text."""
    sound = "unknown" if heard.seconds is None else f"{heard.seconds:.1f}s"
    logger.info("dictation %s: %s of sound, %.1fs",
                heard.outcome, sound, taken)


class Desk:
    """The one clip in progress. Every method runs on the daemon's loop."""

    def __init__(self, daemon) -> None:
        self._daemon = daemon
        self._busy = False
        self._ident = ""
        self._answer: Optional[asyncio.Future] = None

    async def turn(self, header, open_clip) -> Heard:
        """One clip, from the verified header to its words or its reason.
        ``open_clip`` returns the samples, or ``None`` for a blob that does
        not open; it and the hand-over run on the executor."""
        asked = read_header(header)
        if isinstance(asked, str):
            return Heard(asked)
        length, lang = asked
        seconds = length / (RATE * 2)
        if self._busy:
            return Heard("busy", seconds=seconds)
        self._busy = True
        loop = asyncio.get_running_loop()
        deadline = loop.time() + TURN_SECONDS
        ident = secrets.token_hex(16)
        answer = loop.create_future()
        self._ident, self._answer = ident, answer
        observer = pcm = None
        try:
            try:
                pcm = await loop.run_in_executor(None, open_clip)
                open_clip = None
                if pcm is None:
                    return Heard("not_opened", seconds=seconds)
                if len(pcm) != length:
                    return Heard("bad_sound", seconds=seconds)
                able = self._daemon._observers_implementing("on_dictation_clip")
                if not able:
                    return Heard("not_ready", seconds=seconds)
                observer = able[0]
                took = await loop.run_in_executor(
                    None, observer.on_dictation_clip, ident, pcm, lang)
                pcm = None
            except Exception:  # noqa: BLE001 - an error's text stays unlogged
                return Heard("not_ready", seconds=seconds)
            if took is not True:
                return Heard("not_ready", seconds=seconds)
            await asyncio.wait({answer}, timeout=max(0.0, deadline - loop.time()))
            if not answer.done():
                return Heard("timed_out", seconds=seconds)
            return self._read_answer(answer.result(), lang, seconds)
        finally:
            said = (answer.done() and not answer.cancelled()
                    and answer.result() is not None)
            pcm = open_clip = answer = None
            self._ident, self._answer = "", None
            self._busy = False
            if observer is not None and not said:
                self._drop(observer, ident)

    @staticmethod
    def _read_answer(value, asked: str, seconds: float) -> Heard:
        if value is None:  # the panel went away
            return Heard("not_ready", seconds=seconds)
        reason = value.get("reason")
        if reason:
            if not isinstance(reason, str) or reason not in PANEL_REASONS:
                reason = "not_ready"
            return Heard(reason, seconds=seconds)
        text, reason = clean_text(value.get("words"))
        if reason:
            detail = TEXT_TOO_LONG if reason == "too_long" else ""
            return Heard(reason, detail=detail, seconds=seconds)
        used = value.get("lang")
        return Heard(text=text, lang=used if _is_lang(used) else asked,
                     seconds=seconds)

    @staticmethod
    def _drop(observer, ident: str) -> None:
        drop = getattr(observer, "on_dictation_drop", None)
        if drop is None:
            return
        try:
            drop(ident)
        except Exception:  # noqa: BLE001 - letting go never breaks the reply
            logger.debug("dictation: the panel could not be told to let go")

    def answered(self, value) -> None:
        """The panel's ``{id, words, lang}`` or ``{id, reason}``. Another id,
        or nothing waiting, is ignored."""
        waiting = self._answer
        if waiting is None or waiting.done() or not isinstance(value, dict):
            return
        if not self._ident or value.get("id") != self._ident:
            return
        waiting.set_result(value)

    def lost(self) -> None:
        """The panel is gone: a waiting clip ends at once."""
        waiting = self._answer
        if waiting is not None and not waiting.done():
            waiting.set_result(None)
