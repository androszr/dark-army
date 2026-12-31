"""`ChiefWaitingMixin`: the person sees and answers the question queue from
the Chief Agent's chat (`docs/chief-agent.md`, *Typing /waiting*).

The tool carries an action and nothing else. Dark Army draws the list from
`chief_asks_snapshot()`, reads the person's own typed line from his
transcript and answers through `chief_queue_answer`, so no model can put a
choice in the person's mouth. The list is memory only, and so are the notes
of the lines a person's own door carried into his chat, which a risky question
needs (`docs/chief-agent.md`, *Risky ones*). Each question's number lasts
until it is answered and is kept in `waiting-numbers.json`
(`waiting_numbers.py`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import deque

from . import (background_watch, chief, chief_confirm, chief_reply,
               chief_waiting, paths, session_stats, steering, waiting_numbers)
from .daemon_test_limits import plain

logger = logging.getLogger("dark-army.chief")

ACTIONS = ("show", "more", "answer")
#: The largest transcript read whole; a longer one is refused.
TRANSCRIPT_MAX_BYTES = 256 * 1024 * 1024
#: How many texts handed to him are remembered. One forgotten (a restart too)
#: only sends a risky answer to the press.
TEXTS_KEPT = 200
#: How many lists are kept, and how many read lines are remembered.
LISTS_KEPT = 10
USED_KEPT = 500
#: The longest line whose send starts a read of the record.
STOOD_CHARS = 400
#: How much of a choice the reply repeats.
CHOICE_CHARS = 160
#: Why a chat answer is refused, and both ways out.
UNTRUSTED_REFUSAL = ("Nothing was answered: {why}. Answer in Dark Army's "
                     "queue instead, or reopen the Chief Agent's tab and type "
                     "/waiting again.")
UNREADABLE_WHY = "Dark Army could not read this chat"
USED_REFUSAL = "that reply was already used; nothing more was done"
NO_MORE = "There are no more questions on this list."
STAYS_OPEN = ("{what} open; one press on the Mac or iPhone answers it.")
PRESS_LINE = ("One press on the Mac or iPhone does the rest: {choices}. It is "
              "the first of your questions there.")
OVER_LINE = ("That press is full, so it does not cover {numbers}: still open, "
             "type them again after it.")
DROPPED_LINE = "No press waits for {numbers} now: still open."
STILL_LINE = "The press on the Mac or iPhone still waits for {numbers}."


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
                                or words.casefold() in offered),
                    stood=self._chief_waiting_stood(entry.session_id, words)))

    def _chief_waiting_stood(self, session_id: str, words: str):
        """Start reading what stands in his chat as a line is sent, while a
        list with a risky question is out: the record a risky answer is proved
        by. A future of the transcript's anchor; typing never waits for it."""
        lists = self._chief_waiting_lists(session_id)
        if (not lists or len(words) > STOOD_CHARS
                or not any(map(chief_waiting.is_risky,
                               lists[-1]["entries"].values()))):
            return None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None

        def look():
            try:
                data = self._chief_waiting_bytes(session_id)
            except Exception:
                logger.debug("could not read the chat at a send",
                             exc_info=True)
                return None
            return None if data is None else chief_waiting.anchor(data)

        return loop.run_in_executor(None, look)

    async def _chief_waiting_sent(self, heard, lines: list, since: float,
                                  before: int):
        """What the Chief Agent wrote from `since`, `[(at, text)]`, that
        already stood when the noted line was sent and is unchanged, or
        None."""
        if heard is None or heard.stood is None:
            return None
        anchored = await heard.stood
        if anchored is None:
            return None

        def look():
            data = b"\n".join(lines)
            if (len(data) < anchored[0]
                    or chief_waiting.anchor(data, anchored[0]) != anchored):
                return None
            return chief_waiting.said_records(
                data[:anchored[0]].split(b"\n"), since, before)

        return await asyncio.get_running_loop().run_in_executor(None, look)

    # --- the numbers -----------------------------------------------------------

    def _waiting_numbers(self) -> dict:
        """The number record, read once."""
        rec = self.__dict__.get("_waiting_numbers_rec")
        if rec is None:
            try:
                with open(paths.WAITING_NUMBERS_PATH, "rb") as handle:
                    raw = json.loads(handle.read(1_000_000))
            except (OSError, ValueError, RecursionError):
                raw = None
            rec = self.__dict__["_waiting_numbers_rec"] = (
                waiting_numbers.clean(raw))
        return rec

    def _waiting_numbers_change(self, verb, ids):
        """Run one `waiting_numbers` verb and save what changed."""
        rec = self._waiting_numbers()
        before = json.dumps(rec, sort_keys=True)
        out = verb(rec, ids, waiting_numbers.month_of(time.time()))
        if json.dumps(rec, sort_keys=True) != before:
            self._waiting_numbers_save()
        return out

    def _waiting_numbers_save(self) -> None:
        """Write a copy on the executor, the latest winning; at once where no
        loop runs."""
        rec = json.loads(json.dumps(self._waiting_numbers()))
        path = paths.WAITING_NUMBERS_PATH
        seq = self.__dict__["_waiting_numbers_seq"] = (
            self.__dict__.get("_waiting_numbers_seq", 0) + 1)
        lock = self.__dict__.setdefault("_waiting_numbers_lock",
                                        threading.Lock())

        def write() -> None:
            with lock:
                if seq < self.__dict__.get("_waiting_numbers_saved", 0):
                    return
                try:
                    paths.atomic_write_json(path, rec)
                except OSError:
                    logger.warning("could not save the waiting numbers",
                                   exc_info=True)
                    return
                self.__dict__["_waiting_numbers_saved"] = seq

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            write()
            return
        fut = loop.run_in_executor(None, write)
        self.__dict__["_waiting_numbers_write"] = fut
        saves = self.__dict__.setdefault("_chief_saves", set())
        saves.add(fut)
        fut.add_done_callback(saves.discard)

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
        lists = self._chief_waiting_lists(session_id)
        listed = lists[-1] if lists else None
        if action == "answer":
            return await self._chief_waiting_answer(session_id, lists)
        if action == "more" and not listed:
            return False, chief_waiting.NO_LIST
        seen = await self._chief_waiting_seen(session_id, bool(listed))
        if listed:
            if seen is None:
                return False, UNTRUSTED_REFUSAL.format(why=UNREADABLE_WHY)
            line = seen[0]
            if line is None or line.at <= listed["shown_at"]:
                return False, chief_waiting.NOT_NEWER
        page = self._chief_waiting_page(
            session_id, listed, action, None if seen is None else seen[1])
        # A number that was printed is on disk.
        write = self.__dict__.get("_waiting_numbers_write")
        if write is not None:
            await write
        return page

    # --- the list --------------------------------------------------------------

    def _chief_waiting_lists(self, session_id: str) -> list:
        """The kept lists of this chat, oldest first; memory only."""
        return [r for r in self.__dict__.get("_chief_waiting_list") or ()
                if r["sid"] == session_id]

    def _chief_waiting_keep(self, record: dict) -> None:
        self.__dict__.setdefault(
            "_chief_waiting_list", deque(maxlen=LISTS_KEPT)).append(record)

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
        """A listed entry, marked risky when the chat may answer it at once
        only with the person's proved line, `limit` when it is a test limit
        and `closed` when only one of its options may answer it."""
        ident = stored.get("id")
        limit = self._limits_asking(ident)
        fix = bool(ident) and any(
            r.get("ask_id") == ident and r.get("stage") == "asking"
            for r in self._factory_state()["fixes"].values())
        return {**entry, "risky": chief.chat_risky(stored), "limit": limit,
                "closed": limit or fix}

    def _chief_waiting_page(self, session_id: str, listed, action: str,
                            anchored) -> tuple:
        if self._queue_hold_risky():
            self._queue_save()
            self._notify_board()
        snapshot = [e for e in self.chief_asks_snapshot()
                    if not chief_confirm.is_confirm(e["id"])]
        press = chief.PRESS_WAITS if self._confirm_rows() else ""
        awake = [e for e in snapshot if not e["snoozed_until"]]
        snoozed = len(snapshot) - len(awake)
        if action == "show":
            # A question asked back is for the next line only.
            self.__dict__.pop("_chief_waiting_pending", None)
            stored = {a.get("id"): a for a in
                      self._chief_state().get("open_asks") or []}
            numbers = self._waiting_numbers_change(
                waiting_numbers.give, [e["id"] for e in awake])
            listed = {"sid": session_id, "made_at": time.time(),
                      "entries": {numbers[e["id"]]: self._chief_waiting_entry(
                          e, stored.get(e["id"]) or {}) for e in awake},
                      "digests": {numbers[e["id"]]: chief_waiting.digest(
                          stored.get(e["id"]) or {}) for e in awake},
                      "shown": 0,
                      # Every text returned for this list.
                      "texts": []}
        if action == "show" and not awake:
            # Nothing to number, so there is nothing to hold still.
            self.__dict__.pop("_chief_waiting_list", None)
            self._chief_waiting_shown(0, snoozed, "first")
            text = chief.waiting_line((), *self.open_asks_for_person(),
                                      press=bool(press))
            return True, text + (f" {snoozed} snoozed." if snoozed else "")
        if action == "more":
            # Each printed page is a list of its own to judge a line against.
            listed = {**listed, "texts": list(listed["texts"])}
        start = listed["shown"]
        page = list(listed["entries"].items())[
            start:start + chief_waiting.PAGE]
        if not page:
            text = NO_MORE
        else:
            listed["shown"] = start + len(page)
            words = self.__dict__.setdefault("_chief_waiting_words_shown", {})
            for _number, entry in page:
                entry["holds"] = self._chief_waiting_holds(entry)
                # Kept after the question is gone; never dropped, as one
                # forgotten would let a suggested code count.
                words[chief_waiting.filed_words(entry)] = time.time()
            text = chief_waiting.page_text(
                page,
                len(listed["entries"]) - listed["shown"], snoozed, press)
        self._chief_waiting_returned(listed, text)
        listed["shown_at"] = time.time()
        # Where the chat stood: a reply is written after this, and nothing
        # before it may change. None (unreadable) refuses the answer.
        listed["anchor"] = anchored
        self._chief_waiting_keep(listed)
        if page:
            self._chief_waiting_shown(
                len(listed["entries"]), snoozed,
                "first" if action == "show" else "more")
        return True, text

    def _chief_waiting_returned(self, listed: dict, text: str) -> None:
        """Keep a text Dark Army hands him: for this list, and for the lists
        after it, whose risky questions are read back to their filing."""
        listed["texts"].append(text)
        self.__dict__.setdefault(
            "_chief_waiting_texts", deque(maxlen=TEXTS_KEPT)).append(text)

    def _chief_waiting_named(self, number: int, filed_at: float, records: list,
                             listed: dict, words: str) -> bool:
        """Whether an agent named this risky question's code since it was
        filed: in his own words, or in the words of a question on this list or
        shown since then. Also whether his own words hold the reply's words
        after its number."""
        letters = len(listed["entries"][number].get("questions") or ())
        texts = self.__dict__.get("_chief_waiting_texts") or ()
        own = chief_waiting.said_text(records, filed_at)
        if chief_waiting.named_words(words, own, texts, number):
            return True
        return any(chief_waiting.named_code(number, said, ours, letters)
                   for said, ours in (
            (own, texts),
            ("\n".join([
                *map(chief_waiting.filed_words, listed["entries"].values()),
                *(words for words, at in (self.__dict__.get(
                    "_chief_waiting_words_shown") or {}).items()
                  if at >= filed_at)]), ())))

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

    async def _chief_waiting_check(self, session_id: str,
                                   anchors: list) -> tuple:
        """`(lines, person, changed, anchor)` of the transcript as it stands,
        or None when it cannot be read: its lines, the person's replies in
        them, whether each kept list's part of the record was changed, and
        where it stands now. All of it on the executor."""
        def check():
            data = self._chief_waiting_bytes(session_id)
            if data is None:
                return None
            lines = data.split(b"\n")
            person = [line for line in chief_waiting.person_lines(lines)
                      if not chief_waiting.is_command(line.text)]
            changed = [
                a is None or len(data) < a[0]
                or chief_waiting.anchor(data, a[0]) != a for a in anchors]
            return lines, person, changed, chief_waiting.anchor(data)

        return await asyncio.get_running_loop().run_in_executor(None, check)

    def _chief_waiting_used(self) -> deque:
        return self.__dict__.setdefault(
            "_chief_waiting_read_lines", deque(maxlen=USED_KEPT))

    def _chief_waiting_open(self) -> dict:
        """The list that stands in for one lost at a restart: the open
        questions that still hold a number."""
        stored = {a.get("id"): a
                  for a in self._chief_state().get("open_asks") or []}
        numbers = self._waiting_numbers()["open"]
        rows = sorted(
            (numbers[e["id"]], e) for e in self.chief_asks_snapshot()
            if e["id"] in numbers and e["id"] in stored)
        return {
            "made_at": 0.0, "shown_at": 0.0, "anchor": None, "texts": [],
            "shown": len(rows),
            "entries": {n: self._chief_waiting_entry(e, stored[e["id"]])
                        for n, e in rows},
            "digests": {n: chief_waiting.digest(stored[e["id"]])
                        for n, e in rows}}

    async def _chief_waiting_answer(self, session_id: str,
                                    lists: list) -> tuple:
        got = await self._chief_waiting_check(
            session_id, [r["anchor"] for r in lists])
        if got is None:
            return False, UNTRUSTED_REFUSAL.format(why=UNREADABLE_WHY)
        lines, person, changed, anchored = got
        # Chosen and marked with no await between, so two calls on one line
        # deliver once.
        used = self._chief_waiting_used()
        newest = person[-1] if person else None
        repeat = newest is not None and newest.ident in used
        # Only lines a kept list could judge are remembered, so an old one
        # never falls out of memory and reads as new.
        since = lists[0]["shown_at"] if lists else None
        fresh = [line for line in (person if lists else person[-1:])
                 if line.ident not in used
                 and (since is None or line.at > since)]
        used.extend(line.ident for line in fresh)
        if not lists:
            if not fresh or fresh[-1] is not newest:
                if repeat:
                    return False, USED_REFUSAL
                return False, chief_waiting.NO_LIST
            return await self._chief_waiting_restarted(
                session_id, lines, newest, anchored)
        # Each line against the newest list printed before it.
        judged = []
        for line in fresh:
            for record, rewritten in zip(reversed(lists), reversed(changed)):
                if record["shown_at"] < line.at and (
                        rewritten or line.offset >= record["anchor"][0]):
                    judged.append((line, record, rewritten))
                    break
        if not judged:
            return False, USED_REFUSAL if repeat else chief_waiting.NOT_NEWER
        return await self._chief_waiting_apply(
            session_id, lines, judged, anchored)

    async def _chief_waiting_restarted(self, session_id: str, lines: list,
                                       line, anchored) -> tuple:
        """A reply with no list left (a restart): a number still open names
        its question and takes the press. Else the list is printed again."""
        record = self._chief_waiting_open()
        reading = chief_reply.read(line.text, record["entries"])
        if reading.takeback:
            self._confirm_drop()
        if not (reading.numbered and reading.picks):
            page = self._chief_waiting_page(session_id, None, "show",
                                            anchored)
            write = self.__dict__.get("_waiting_numbers_write")
            if write is not None:
                await write
            return page
        return await self._chief_waiting_apply(
            session_id, lines, [(line, record, True)], anchored)

    async def _chief_waiting_apply(self, session_id: str, lines: list,
                                   judged: list, anchored) -> tuple:
        """Read the replies and do each pick: at once, on the person's one
        press, or not at all with the reason said."""
        pending = self.__dict__.pop("_chief_waiting_pending", None)
        if pending and pending["sid"] != session_id:
            pending = None
        asked_before = pending is not None
        picks: dict = {}
        asks, asked_of, newest_read = [], None, None
        dropped: list = []
        doubt = denied = False
        for index, (line, record, rewritten) in enumerate(judged):
            entries = dict(list(record["entries"].items())[:record["shown"]])
            newest = index == len(judged) - 1
            reading = chief_reply.read(
                line.text, entries, pending if index == 0 else None)
            # Taken back, denied or unreadable: what stood before is void.
            doubt = doubt or reading.doubt
            denied = denied or reading.voids
            if reading.takeback:
                picks.clear()
                asks = []
                dropped += self._confirm_drop()
            elif picks and reading.courtesy:
                doubt = True
                continue
            elif picks and reading.voids:
                # What was read and not yet done is asked, never just lost.
                asks = [{"kind": "choice", "words": "",
                         "numbers": [row[0]["number"]]}
                        for row in picks.values()]
                picks.clear()
                doubt = True
                continue
            if newest:
                asked_of, newest_read = entries, record
            asks += reading.asks
            for number in (n for a in reading.asks for n in a["numbers"]):
                if number in entries:
                    picks.pop(entries[number]["id"], None)
                    if reading.numbered:
                        dropped += self._confirm_drop({entries[number]["id"]})
            for pick in reading.picks:
                # An older line counts only for what it states itself.
                if not newest and not pick["stated"]:
                    continue
                entry = entries[pick["number"]]
                asks = [a for a in asks
                        if a["numbers"] != [pick["number"]]]
                picks.pop(entry["id"], None)
                picks[entry["id"]] = (pick, entry, record, line, rewritten,
                                      newest)
        newest_line = judged[-1][0]
        if asked_of is None:
            # The newest line only took back.
            newest_read = judged[-1][1]
            asked_of = dict(list(newest_read["entries"].items())[
                :newest_read["shown"]])
        asks = [a for a in asks if a["kind"] == "unknown"
                or all(n in asked_of for n in a["numbers"])]
        # On the executor: it parses the whole transcript again.
        # A risky one's choice buttons are read from when it was filed.
        risky_ids = {ident for ident, row in picks.items()
                     if chief_waiting.is_risky(row[1])}
        since = min(
            [row[2]["made_at"] for row in picks.values()]
            + [float(a.get("at") or 0)
               for a in self._chief_state().get("open_asks") or []
               if a.get("id") in risky_ids] + [newest_line.at])
        offsets = {row[3].offset for row in picks.values()}
        said, began = await asyncio.get_running_loop().run_in_executor(
            None, lambda: (
                {o: chief_waiting.said_records(lines, since, o)
                 for o in offsets},
                chief_waiting.began_at(lines)))
        noted = self._chief_waiting_newest(session_id)
        sent = None
        newest_risky = [row for row in picks.values()
                        if row[5] and chief_waiting.is_risky(row[1])]
        if newest_risky:
            sent = await self._chief_waiting_sent(
                noted, lines, newest_risky[0][2]["made_at"],
                newest_line.offset)
        # Read after the last await before the picks; another line noted
        # meanwhile takes this one's proof away.
        heard = self._chief_waiting_newest(session_id)
        if heard is not noted:
            heard = None
        if self._queue_hold_risky():
            self._queue_save()
            self._notify_board()
        out, held, moved = [], [], []
        answered, gone = 0, 0
        for pick, entry, record, line, rewritten, newest in picks.values():
            number = pick["number"]
            head = f"{number}. {entry['question']}"
            item = next((a for a in self._chief_state().get("open_asks") or []
                         if a.get("id") == entry["id"]), None)
            if item is None:
                gone += 1
                out.append(f"{head}: already answered elsewhere, nothing was "
                           "done")
                continue
            # A number dropped at an answer no longer names this question,
            # though a card may ask the same words again.
            if (chief_waiting.digest(item) != record["digests"][number]
                    or self._waiting_numbers()["open"].get(
                        str(item.get("id"))) != number):
                moved.append((number, entry["id"], record))
                continue
            if len(pick["text"]) > chief.MAX_ANSWER_CHARS:
                out.append(f"{head}: not delivered, still in your queue: keep "
                           f"the answer under {chief.MAX_ANSWER_CHARS} "
                           "characters")
                continue
            records = said[line.offset]
            rewritten = rewritten or line.at > (
                time.time() + chief_waiting.FUTURE_SLACK_SECONDS)
            proof = None
            if chief_waiting.is_risky(entry) or chief.chat_risky(item):
                proof = heard if newest else None
                if doubt:
                    # Something in this batch was not read: the press.
                    pick = {**pick, "stated": False}
                why = self._chief_waiting_proof(
                    pick, entry, item, record, line, proof,
                    sent if newest else None, records, began, rewritten)
                if entry.get("limit"):
                    self._chief_waiting_limit(why or "counted")
                else:
                    self._chief_waiting_risky(why or "counted")
                if why:
                    held.append((pick, item))
                    continue
                proof.line = line.ident
                proof.allowed[entry["id"]] = (
                    pick["option"], pick["text"],
                    tuple(pick["parts"] or ()))
            elif (rewritten or (pick["bulk"] and item.get("source") == "card")
                  or not chief_waiting.shown_in(
                      number, entry, chief_waiting.said_text(
                          records, record["made_at"]))):
                held.append((pick, item))
                continue
            ok, detail = await self.chief_queue_answer(
                ask_id=entry["id"], option=pick["option"], text=pick["text"],
                parts=pick["parts"], surface="chat", heard=proof)
            if detail == chief.CHAT_RISKY_REFUSAL and not ok:
                held.append((pick, item))
            elif ok:
                answered += 1
                waiting = (detail == steering.STEER_QUEUED_NOTE
                           or chief.HANDS_OVER in str(detail or ""))
                out.append(
                    f"{head}: \u201c{self._chief_waiting_choice(item, pick)}"
                    f"\u201d. {'Sent, not typed yet.' if waiting else 'Done.'}")
            else:
                out.append(f"{head}: not delivered, still in your queue: "
                           f"{detail}")
        left = self._confirm_hold([
            {"ask_id": item["id"], "number": pick["number"],
             "digest": chief_waiting.digest(item), "option": pick["option"],
             "parts": [list(p) for p in pick["parts"] or []],
             "text": pick["text"], "card": item.get("source") == "card"}
            for pick, item in held])
        over = [pick["number"] for pick, item in held if item["id"] in left]
        held = [row for row in held if row[1]["id"] not in left]
        if held:
            out.append(PRESS_LINE.format(choices=", ".join(
                f"{pick['number']} \u2192 "
                f"\u201c{self._chief_waiting_choice(item, pick)}\u201d"
                for pick, item in held)))
        if over:
            out.append(OVER_LINE.format(
                numbers=", ".join(map(str, over))))
        lost = sorted(set(dropped) - {pick["number"] for pick, _item in held})
        if lost:
            out.append(DROPPED_LINE.format(numbers=", ".join(map(str, lost))))
        waiting = self._confirm_rows() if denied else []
        if waiting:
            out.append(STILL_LINE.format(numbers=", ".join(
                str(member["number"]) for member, _item in waiting)))
        if moved:
            out += self._chief_waiting_moved(session_id, moved, anchored)
        second = asked_before and bool(asks) and not (picks or held)
        if second:
            numbers = sorted({n for a in asks for n in a["numbers"]})
            out.append(STAYS_OPEN.format(
                what=(f"Question {', '.join(map(str, numbers))} stays"
                      if numbers else "That question stays")))
        elif asks:
            out.append(chief_reply.question_for(asks, asked_of))
            first = asks[0]
            if first["kind"] != "unknown":
                self.__dict__["_chief_waiting_pending"] = {
                    "sid": session_id, "kind": first["kind"],
                    "numbers": (first["numbers"] if first["kind"] == "which"
                                else first["numbers"][:1]),
                    "words": first["words"]}
        if not out:
            out.append("Nothing was answered.")
        if held:
            outcome = "needs_press"
        elif asks:
            outcome = "unreadable" if second else "asked_back"
        elif answered and answered == len(picks):
            outcome = "answered"
        else:
            outcome = ("stale" if not answered and (gone or moved)
                       else "partly")
        self._chief_waiting_read(outcome, answered, gone)
        text = "\n".join(out)
        if newest_read is not None:
            self._chief_waiting_returned(newest_read, text)
        write = self.__dict__.get("_waiting_numbers_write")
        if write is not None:
            await write
        return True, text

    def _chief_waiting_proof(self, pick: dict, entry: dict, item: dict,
                             record: dict, line, heard, sent, records: list,
                             began: float, rewritten: bool) -> str:
        """Why this risky pick may not count at once, `""` when it may."""
        number = pick["number"]
        filed = float(item.get("at") or 0)
        shown = False
        if heard is not None and heard.stood is not None:
            # Proof is only what was on screen when they sent it.
            if sent is None:
                rewritten = True
            else:
                shown = (chief_waiting.shown_in(
                    number, entry, chief_waiting.said_text(
                        sent, record["made_at"], heard.at))
                    and chief_waiting.shown_alone(
                        number, entry, [r for r in sent if r[0] < heard.at],
                        record["texts"]))
        return chief_waiting.missing_proof(
            pick, line, heard, record["shown_at"], time.time(),
            offered=chief_waiting.offered_choices(
                chief_waiting.said_text(records, filed)),
            rewritten=rewritten, shown=shown,
            named=self._chief_waiting_named(
                number, filed, records, record, pick["words"])
            if record["shown_at"] else False,
            # What he wrote in the chat before this one is not read.
            older=filed < began)

    def _chief_waiting_moved(self, session_id: str, moved: list,
                             anchored) -> list:
        """Each question that changed, as it reads now, asked about once; the
        next reply is judged against this."""
        snapshot = {e["id"]: e for e in self.chief_asks_snapshot()}
        stored = {a.get("id"): a
                  for a in self._chief_state().get("open_asks") or []}
        base = moved[-1][2]
        record = {**base, "sid": session_id, "anchor": anchored,
                  "shown_at": time.time(), "entries": dict(base["entries"]),
                  "digests": dict(base["digests"]),
                  "texts": list(base["texts"])}
        out = []
        for number, ident, _was in moved:
            entry = snapshot.get(ident)
            if entry is None or ident not in stored:
                out.append(f"{number}. This question changed, type /waiting "
                           "again.")
                continue
            now = self._waiting_numbers_change(
                waiting_numbers.give, [ident])[ident]
            fresh = self._chief_waiting_entry(entry, stored[ident])
            fresh["holds"] = self._chief_waiting_holds(fresh)
            record["entries"][now] = fresh
            record["digests"][now] = chief_waiting.digest(stored[ident])
            out.append(f"{number}. This question changed; it reads now:\n"
                       + chief_waiting.entry_text(now, fresh))
        if record.get("made_at"):
            self._chief_waiting_keep(record)
        return out

    def _chief_waiting_spend(self, item: dict, option: int, picks,
                             text: str, heard) -> bool:
        """Whether this chat pick may answer a risky question: the exact pick
        a line Dark Army carried in itself was allowed for it, spent here. A
        question on the test-limit record answers by `_limits_chat`'s own
        rule."""
        ident = item.get("id")
        if any(r["id"] == ident for r in self._limits()):
            return self._limits_chat(item, option, picks, text, heard)
        if not (isinstance(heard, chief_waiting.Heard) and heard.counts
                and heard.allowed.get(ident) == (
                    option, text, tuple(picks or ()))):
            return False
        del heard.allowed[ident]
        return True

    @staticmethod
    def _chief_waiting_choice(item: dict, pick: dict) -> str:
        """The choice in words, short enough to read in one line."""
        if pick["parts"]:
            words = chief.multi_answer_text(
                item.get("questions") or [], pick["parts"])
        elif pick["text"]:
            words = pick["text"]
        else:
            words = (item.get("options") or [])[pick["option"] - 1]["label"]
        words = plain(words)
        if len(words) > CHOICE_CHARS:
            words = words[:CHOICE_CHARS].rstrip() + "\u2026"
        return words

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

    def _chief_waiting_risky(self, outcome: str) -> None:
        """A closed word only, never the line, a number or an answer."""
        try:
            self.track_event("risky_chat_reply_read", {"outcome": outcome})
        except Exception:
            logger.debug("could not count a risky reply", exc_info=True)

    def _chief_waiting_limit(self, outcome: str) -> None:
        """A closed word only, never the line, the branch or a number."""
        try:
            self.track_event("limit_chat_reply_read", {"outcome": outcome})
        except Exception:
            logger.debug("could not count a limit reply", exc_info=True)
