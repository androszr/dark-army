"""`ChiefWaitingMixin`: the person sees and answers the question queue from
the Chief Agent's chat (`docs/chief-agent.md`, *Typing /waiting*).

The tool carries an action and nothing else. Dark Army draws the list from
`chief_asks_snapshot()`, reads the person's own typed line from his
transcript and answers through `chief_queue_answer`, so no model can put a
choice in the person's mouth. The list is memory only, and so are the notes
of the lines a person's own door carried into his chat, which a test limit
needs (`docs/chief-agent.md`, *A test limit in the chat*).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque

from . import background_watch, chief, chief_waiting, session_stats, steering

logger = logging.getLogger("dark-army.chief")

ACTIONS = ("show", "more", "answer")
#: The largest transcript read whole; a longer one is refused.
TRANSCRIPT_MAX_BYTES = 256 * 1024 * 1024
#: Why a chat answer is refused, and both ways out.
UNTRUSTED_REFUSAL = ("Nothing was answered: {why}. Answer in Dark Army's "
                     "queue instead, or reopen the Chief Agent's tab and type "
                     "/waiting again.")
UNREADABLE_WHY = "Dark Army could not read this chat"
REWRITTEN_WHY = ("this chat's record has been changed since the list was "
                 "shown")
FUTURE_WHY = "the reply is dated in the future"
USED_REFUSAL = "that reply was already used; nothing more was done"
NO_MORE = "There are no more questions on this list."


class ChiefWaitingMixin:
    """The Chief Agent's /waiting. Mixed into `BobDaemon`."""

    # --- the person's own lines ------------------------------------------------

    def _chief_waiting_heard(self, entry: steering.Entry) -> None:
        """Note a line a person's door is about to type into his chat: a
        digest, never the words. Every such line is noted, so a later "wait"
        is the newest one. One sent again, replayed, or saying a choice an
        agent offered is noted and never counts."""
        if (entry.kind not in ("reply", "terminal_line")
                or not self._is_chief_session(entry.session_id)):
            return
        words = chief_waiting.folded_words((entry.payload or {}).get("text"))
        row = self._reply_row(entry.session_id) or {}
        offered = {chief_waiting.folded_words(o).casefold()
                   for o in row.get("reply_options") or []}
        self.__dict__.setdefault(
            "_chief_waiting_notes", deque(maxlen=20)).append(
                chief_waiting.Heard(
                    entry.handle, entry.session_id, entry.created_at,
                    chief_waiting.words_digest(words),
                    counts=not (entry.replayed or entry.resent
                                or words.casefold() in offered)))

    def _chief_waiting_unheard(self, entry: steering.Entry) -> None:
        """The line was refused: it was not typed, so it answers nothing."""
        for note in self.__dict__.get("_chief_waiting_notes") or ():
            if note.handle == entry.handle:
                note.counts = False

    def _chief_waiting_newest(self, session_id: str):
        for note in reversed(
                self.__dict__.get("_chief_waiting_notes") or ()):
            if note.session_id == session_id:
                return note
        return None

    async def _handle_chief_waiting_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        ok, detail = await self.chief_waiting(
            session_id, str(msg.get("action") or ""))
        return {"ok": ok, "detail": detail}

    async def chief_waiting(self, session_id: str, action: str) -> tuple:
        """`(ok, text)`: the next page, or the answer to the person's newest
        line. Only the Chief Agent's session."""
        from .daemon_chief import CHIEF_ONLY_REFUSAL
        if not self._is_chief_session(session_id):
            return False, CHIEF_ONLY_REFUSAL
        if action not in ACTIONS:
            return False, "action is 'show', 'more' or 'answer'"
        listed = self.__dict__.get("_chief_waiting_list")
        if listed and listed["sid"] != session_id:
            listed = None
        if action == "answer":
            return await self._chief_waiting_answer(session_id, listed)
        if action == "more" and not listed:
            return False, chief_waiting.NO_LIST
        seen = await self._chief_waiting_seen(session_id, bool(listed))
        if listed:
            if seen is None:
                return False, UNTRUSTED_REFUSAL.format(why=UNREADABLE_WHY)
            line = seen[0]
            if line is None or line.at <= listed["shown_at"]:
                return False, chief_waiting.NOT_NEWER
        return self._chief_waiting_page(
            session_id, listed, action, None if seen is None else seen[1])

    # --- the list --------------------------------------------------------------

    def _chief_waiting_holds(self, entry: dict) -> str:
        card_id = entry.get("card_id")
        if card_id:
            for card in self._board_cards():
                if card.get("id") != card_id:
                    continue
                # The bare "Unblocks" words: `dependents_line` may open with
                # the plan's size, and then they are kept beside it.
                line = card.get("unblocks_line", card.get("dependents_line"))
                if line:
                    return str(line)
        return f"{entry.get('who') or 'An agent'} waits for this"

    def _chief_waiting_entry(self, entry: dict, stored: dict) -> dict:
        """A listed entry, marked when the chat may never answer it, or only
        by the person's own line (`limit`)."""
        return {**entry, "risky": chief.chat_risky(stored),
                "limit": self._limits_asking(stored.get("id"))}

    def _chief_waiting_page(self, session_id: str, listed, action: str,
                            anchored) -> tuple:
        if self._queue_hold_risky():
            self._queue_save()
            self._notify_board()
        snapshot = self.chief_asks_snapshot()
        awake = [e for e in snapshot if not e["snoozed_until"]]
        snoozed = len(snapshot) - len(awake)
        if action == "show":
            stored = {a.get("id"): a for a in
                      self._chief_state().get("open_asks") or []}
            listed = {"sid": session_id, "made_at": time.time(),
                      "entries": [self._chief_waiting_entry(
                          e, stored.get(e["id"]) or {}) for e in awake],
                      "digests": [chief_waiting.digest(stored.get(e["id"]) or {})
                                  for e in awake],
                      "shown": 0, "used": (listed or {}).get("used") or set()}
        if action == "show" and not awake:
            # Nothing to number, so there is nothing to hold still.
            self.__dict__.pop("_chief_waiting_list", None)
            self._chief_waiting_shown(0, snoozed, "first")
            text = chief.waiting_line((), *self.open_asks_for_person())
            return True, text + (f" {snoozed} snoozed." if snoozed else "")
        start = listed["shown"]
        page = listed["entries"][start:start + chief_waiting.PAGE]
        if not page:
            text = NO_MORE
        else:
            listed["shown"] = start + len(page)
            text = chief_waiting.page_text(
                [(e, self._chief_waiting_holds(e)) for e in page], start + 1,
                len(listed["entries"]) - listed["shown"], snoozed)
        listed["shown_at"] = time.time()
        # Where the chat stood: a reply is written after this, and nothing
        # before it may change. None (unreadable) refuses the answer.
        listed["anchor"] = anchored
        self.__dict__["_chief_waiting_list"] = listed
        if page:
            self._chief_waiting_shown(
                len(listed["entries"]), snoozed,
                "first" if action == "show" else "more")
        return True, text

    # --- the reply -------------------------------------------------------------

    def _chief_waiting_transcript(self, session_id: str) -> str:
        """His transcript, found by session id under the accounts' project
        folders. A path a hook message claimed is never used: the person's
        answer is read from it."""
        return session_stats.resolve_transcript(
            session_id, extra_dirs=self._account_dirs("projects"))

    async def _chief_waiting_seen(self, session_id: str, wants_line: bool):
        """`(person's newest line, anchor)` of the transcript as it stands, or
        None when it cannot be read. Read, parsed and hashed on the
        executor."""
        def look():
            data = self._chief_waiting_bytes(session_id)
            if data is None:
                return None
            line = (chief_waiting.newest_person_line(data.split(b"\n"))
                    if wants_line else None)
            return line, chief_waiting.anchor(data)

        return await asyncio.get_running_loop().run_in_executor(None, look)

    def _chief_waiting_bytes(self, session_id: str):
        path = self._chief_waiting_transcript(session_id)
        data = background_watch._read_tail(
            path, TRANSCRIPT_MAX_BYTES + 1) if path else None
        if data is None or len(data) > TRANSCRIPT_MAX_BYTES:
            return None
        return data

    async def _chief_waiting_check(self, session_id: str, anchored) -> tuple:
        """`(why, lines, line)`: the transcript's lines and the person's newest
        one, or why the chat cannot be believed. All of it on the executor."""
        def check():
            data = self._chief_waiting_bytes(session_id)
            if data is None or anchored is None:
                return UNREADABLE_WHY, None, None
            if (len(data) < anchored[0]
                    or chief_waiting.anchor(data, anchored[0]) != anchored):
                return REWRITTEN_WHY, None, None
            lines = data.split(b"\n")
            line = chief_waiting.newest_person_line(lines)
            if line is not None and line.at > (
                    time.time() + chief_waiting.FUTURE_SLACK_SECONDS):
                return FUTURE_WHY, None, None
            return "", lines, line

        return await asyncio.get_running_loop().run_in_executor(None, check)

    async def _chief_waiting_answer(self, session_id: str, listed) -> tuple:
        if not listed:
            return False, chief_waiting.NO_LIST
        anchored = listed["anchor"]
        why, lines, line = await self._chief_waiting_check(session_id, anchored)
        if why:
            return False, UNTRUSTED_REFUSAL.format(why=why)
        if (line is None or line.at <= listed["shown_at"]
                or line.offset < anchored[0]):
            return False, chief_waiting.NOT_NEWER
        # Checked and marked with no await between, so two calls on one line
        # deliver once.
        if line.ident in listed["used"]:
            return False, USED_REFUSAL
        listed["used"].add(line.ident)
        entries = dict(enumerate(listed["entries"][:listed["shown"]], 1))
        reply = chief_waiting.read_reply(line.text, entries)
        if reply.problem:
            self._chief_waiting_read("unreadable", 0, 0)
            return True, reply.problem
        # On the executor: it parses the whole transcript again.
        # A limit's choice buttons are read from when its question was filed.
        since = min([listed["made_at"]] + [
            float(a.get("at") or 0)
            for a in self._chief_state().get("open_asks") or []
            if self._limits_asking(a.get("id"))])
        records = await asyncio.get_running_loop().run_in_executor(
            None, chief_waiting.said_records, lines, since, line.offset)
        said = chief_waiting.said_text(records, listed["made_at"])
        # Read after the last await before the picks.
        heard = self._chief_waiting_newest(session_id)
        out, answered, gone, changed = [], 0, 0, 0
        risky = list(reply.risky)
        for pick in reply.picks:
            number = pick["number"]
            entry = entries[number]
            head = f"{number}. {entry['question']}"
            if not chief_waiting.shown_in(number, entry, said):
                out.append(f"{head}: this question was not shown to the person "
                           "word for word, so it was not answered; type "
                           "/waiting again")
                continue
            item = next((a for a in self._chief_state().get("open_asks") or []
                         if a.get("id") == entry["id"]), None)
            if item is None:
                gone += 1
                out.append(f"{head}: already answered elsewhere, nothing was "
                           "done")
                continue
            if chief_waiting.digest(item) != listed["digests"][number - 1]:
                changed += 1
                out.append(f"{head}: this question changed, type /waiting "
                           "again")
                continue
            proof = None
            if entry.get("limit"):
                why = chief_waiting.limit_line(
                    line, heard, listed["shown_at"], time.time(),
                    offered=chief_waiting.offered_choices(
                        chief_waiting.said_text(
                            records, float(item.get("at") or 0))))
                # Proof is only what was on screen when they sent it.
                if not why and not chief_waiting.shown_in(
                        number, entry, chief_waiting.said_text(
                            records, listed["made_at"], heard.at)):
                    why = "no_door"
                self._chief_waiting_limit(why or "counted")
                if why:
                    out.append(f"{head}: "
                               + chief_waiting.LIMIT_WHY[why].format(n=number))
                    continue
                heard.ask_id = entry["id"]
                proof = heard
            ok, detail = await self.chief_queue_answer(
                ask_id=entry["id"], option=pick["option"], text=pick["text"],
                parts=pick["parts"], surface="chat", heard=proof)
            if detail == chief.CHAT_RISKY_REFUSAL and not ok:
                risky.append(number)
            elif ok:
                answered += 1
                out.append(f"{head} \u2192 {self._chief_waiting_words(entry, pick)}")
            else:
                out.append(f"{head}: not delivered, still in your queue: "
                           f"{detail}")
        if reply.left:
            out.append("Left for you, they need your own words: "
                       + ", ".join(str(n) for n in reply.left) + ".")
        if risky:
            out.append(f"Risky, {chief_waiting.ON_THE_APPS}: "
                       + ", ".join(str(n) for n in sorted(risky)) + ".")
        if not out:
            out.append("Nothing was answered.")
        outcome = ("answered" if answered == len(reply.picks) and answered
                   else "stale" if not answered and (gone or changed)
                   else "partly")
        self._chief_waiting_read(outcome, answered, gone)
        return True, "\n".join(out)

    @staticmethod
    def _chief_waiting_words(entry: dict, pick: dict) -> str:
        if pick["parts"]:
            return chief.multi_answer_text(entry["questions"], pick["parts"])
        return chief.answer_words(entry, pick["option"], pick["text"])

    def _chief_waiting_shown(self, count: int, snoozed: int,
                             page: str) -> None:
        """Numbers and closed words only, never a question or an answer."""
        try:
            self.track_event("waiting_list_shown", {
                "count": count, "snoozed": snoozed, "page": page})
        except Exception:
            logger.debug("could not count a shown list", exc_info=True)

    def _chief_waiting_read(self, outcome: str, answered: int,
                            gone: int) -> None:
        try:
            self.track_event("waiting_reply_read", {
                "outcome": outcome, "answered": answered, "gone": gone})
        except Exception:
            logger.debug("could not count a read reply", exc_info=True)

    def _chief_waiting_limit(self, outcome: str) -> None:
        """A closed word only, never the line, the branch or a number."""
        try:
            self.track_event("limit_chat_reply_read", {"outcome": outcome})
        except Exception:
            logger.debug("could not count a limit reply", exc_info=True)
