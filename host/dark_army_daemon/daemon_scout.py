"""The Scout Agent's day and his one verb: `BobDaemon` inherits `ScoutAgentMixin`
(`docs/scout-agent.md`).

Once a local day, after the person's hour, Dark Army reads his sources on the
executor, leaves what is new in `scout/<day>-scouting-daily/` and types one
line into his conversation. He starts nothing: `brief` checks and lists what
he found, and a must-steal becomes a **planning** run only behind the person's
switch and `scout_agent.order_refusal`. A card he ordered is started by nobody
but the person (`scout_start_refusal`, asked inside the launcher).

Everything runs on the loop but the reads and writes, which hop to the
executor. This module must not import `daemon` at import time.
"""

from __future__ import annotations

import asyncio
import contextvars
import copy
import functools
import json
import logging
import os
import tempfile
import time

from . import card_source, chief, dispatch, paths
from . import scout_agent as sa
from . import scout_sources as src
from . import scout_index, scouting, scouting_findings

logger = logging.getLogger("dark-army.scout")

TICK_SECONDS = 60
#: A source silent this many days in a row is named in the day's line.
TROUBLE_DAYS = 3
#: The cards the person is starting by their own press, in this task alone.
_PERSON_STARTS: contextvars.ContextVar = contextvars.ContextVar(
    "scout_person_starts", default=frozenset())
SET_FIELDS = ("on", "orders", "hour")
SET_REFUSAL = "that is not one of the Scout Agent's settings"


class ScoutAgentMixin:

    # --- his record ----------------------------------------------------------

    def _scout_state(self) -> dict:
        state = self.__dict__.get("_scout_record")
        if state is None:
            state = self.__dict__["_scout_record"] = sa.read_state(
                self._scout_load_sync())
        return state

    @staticmethod
    def _scout_load_sync():
        try:
            with open(paths.SCOUT_AGENT_PATH, "rb") as handle:
                return json.loads(handle.read(4_000_000).decode("utf-8"))
        except (OSError, ValueError, RecursionError):
            return None

    async def _scout_save(self) -> None:
        # A copy: it is written on another thread while this one goes on.
        data = copy.deepcopy(sa.dump_state(self._scout_state()))
        lock = self.__dict__.setdefault("_scout_save_lock", asyncio.Lock())
        async with lock:
            try:
                await asyncio.get_running_loop().run_in_executor(
                    None, functools.partial(
                        paths.atomic_write_json, paths.SCOUT_AGENT_PATH,
                        data, 0o600))
            except OSError:
                logger.warning("The Scout Agent's record not written", exc_info=True)

    # --- who he is -------------------------------------------------------------

    def _scout_session_ids(self) -> set:
        return self._standing_session_ids("scout")

    def _is_scout_session(self, session_id: str) -> bool:
        return bool(session_id) and session_id in self._scout_session_ids()

    async def scout_open(self) -> tuple:
        """The Scout Agent row: his tab found or opened. The first opening turns the
        daily reading on, which the page then shows and can turn off."""
        ok, detail = await self.open_mission_tab(scout=True)
        state = self._scout_state()
        if ok and state["on"] is None:
            state["on"] = True
            await self._scout_save()
        return ok, detail

    async def scout_set(self, field, value) -> tuple:
        """One of the person's three settings, from the page."""
        state = self._scout_state()
        if field == "hour":
            if not isinstance(value, int) or isinstance(value, bool) \
                    or not 0 <= value <= 23:
                return False, "the hour is 0 to 23"
        elif field not in SET_FIELDS or not isinstance(value, bool):
            return False, SET_REFUSAL
        state[field] = value
        if field == "on" and not value:
            state["lines"] = [x for x in state["lines"] if not sa.is_daily(x)]
        await self._scout_save()
        if field != "hour":
            self.track_event("scout_setting_changed",
                             {"setting": field, "on": value})
        return True, "saved"

    def scout_view(self) -> dict:
        return sa.view(self._scout_state(),
                       bool(self._delegate_pool(sa.TARGET)),
                       time.strftime("%Y-%m-%d"))

    # --- the clock ---------------------------------------------------------------

    async def _scout_watch(self) -> None:
        """One look a minute; a raise is logged and the next look comes."""
        while self._running:
            try:
                await self._scout_look(time.time())
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("The Scout Agent's watch failed", exc_info=True)
            await asyncio.sleep(TICK_SECONDS)

    async def _scout_look(self, now: float) -> None:
        if self._quiet_hold():
            return
        state, local = self._scout_state(), time.localtime(now)
        today = time.strftime("%Y-%m-%d", local)
        if (sa.due(state, today, local.tm_hour) and self.board_dispatch_enabled
                and self._board is not None and not self._scout_usage_holds()):
            await self._scout_round(today, now)
        await self._scout_reads_done()
        await self._scout_flush()

    async def _scout_round(self, today: str, now: float) -> None:
        """Collect once, and hand him what is new."""
        root = await self._scouting_root()
        if not root:
            return
        state = self._scout_state()
        # Written before the first page is read, so a cut-off round is counted.
        cut_off = sa.day_of(state, today)
        if cut_off is not None:
            state["days"].remove(cut_off)
        day = {"date": today, "at": now, "new": 0, "collecting": True,
               "tries": int(sa._num((cut_off or {}).get("tries"))) + 1,
               "line": "Reading the sources now."}
        state["days"].append(day)
        await self._scout_save()
        try:
            await self._scout_collect(root, day, today, now)
        except Exception:
            day["line"] = "Today's reading could not be handed over."
            logger.warning("The Scout Agent's round failed", exc_info=True)
        day.pop("collecting", None)
        await self._scout_save()

    async def _scout_collect(self, root: str, day: dict, today: str,
                             now: float) -> None:
        state = self._scout_state()
        loop = asyncio.get_running_loop()
        new, looked, marked = [], 0, {}
        for source in list(state["sources"]):
            before = state["seen"].get(source["id"])
            health = state["health"].setdefault(source["id"], {})
            try:
                got, marks = await loop.run_in_executor(
                    None, src.look, source, before, now)
            except src.Unreadable as why:
                days = int(sa._num(health.get("days"))) + 1
                health.update(days=days, trouble=str(why))
                self.track_event("scout_source_failed",
                                 {"kind": source["kind"], "days": days})
                continue
            looked += 1
            marked[source["id"]] = marks
            health.update(days=0, trouble="", ok_at=now)
            for item in got:
                stamp = time.strftime("%Y-%m-%d", time.gmtime(item["at"])) \
                    if item["at"] else ""
                new.append(dict(item, source=source["title"],
                                published=stamp))
        new = sorted(new, key=lambda i: i["at"], reverse=True)[:src.MAX_ITEMS]
        day["new"] = len(new)
        quiet = [s["title"] for s in state["sources"] if sa._num((
            state["health"].get(s["id"]) or {}).get("days")) >= TROUBLE_DAYS]
        trouble = (" Not readable for days: " + ", ".join(quiet) + "."
                   if quiet else "")
        if not new:
            state["seen"].update(marked)
            day["line"] = (f"Nothing new on {looked} of "
                           f"{len(state['sources'])} sources.{trouble}")
            return
        folder = "scout/" + sa.folder_name(today)
        cards = [c for c in await self._board_call("cards") or []
                 if dispatch.normalise_root(str(c.get("root") or ""))
                 == dispatch.normalise_root(root)]
        await loop.run_in_executor(
            None, self._scout_write_day, os.path.join(root, folder),
            sa.items_doc(today, new), sa.board_doc(cards))
        # Seen only once it is on disk for him.
        state["seen"].update(marked)
        # Closed by the person while this waits, he stays closed.
        day["open"] = bool(self._delegate_pool(sa.TARGET))
        day["line"] = (f"{len(new)} new pieces from {looked} sources, waiting "
                       f"for the Scout Agent.{trouble}")
        self._scout_say(sa.daily_text(folder, len(new), looked,
                                      state["orders"]) + trouble)

    @staticmethod
    def _scout_write_day(folder: str, items: dict, board: str) -> None:
        if os.path.islink(folder) or os.path.islink(os.path.dirname(folder)):
            raise OSError("the day's folder is a link")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        paths.atomic_write_json(os.path.join(folder, "items.json"), items,
                                0o600, indent=1)
        target = os.path.join(folder, "board.md")
        handle, held = tempfile.mkstemp(dir=folder, prefix=".board-")
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(board)
        os.replace(held, target)

    # --- saying something to him ----------------------------------------------------

    def _scout_say(self, text: str) -> None:
        text = sa.typed_line(text)
        lines = self._scout_state()["lines"]
        if text not in lines:
            lines.append(text)
            del lines[:-8]

    async def _scout_flush(self) -> None:
        """Type the oldest waiting line once he is free, opening him first."""
        state = self._scout_state()
        if not state["lines"] or self.__dict__.get("_scout_saying") \
                or not self.board_dispatch_enabled:
            return
        self._scout_saying = True
        try:
            entry = next(iter(self._delegate_pool(sa.TARGET)), None)
            if entry is None:
                # Only the day's own line opens him, and only while the
                # reading is on and he was not open when it was handed over.
                day = state["days"][-1] if state["days"] else {}
                if (not state["on"] or day.get("open")
                        or not any(sa.is_daily(x) for x in state["lines"])):
                    return
                ok, detail = await self.open_mission_tab(scout=True)
                if not ok:
                    logger.info("The Scout Agent could not be opened (%s)", detail)
                return
            bob = self._chief_session_id()
            if not bob:
                # Nobody is left to take the answer of an older hand-off, and
                # only his pass ends one: it would keep the Scout Agent busy for good.
                self._chief_state()["delegations"].pop(
                    entry["session_id"], None)
            if not self._delegate_free(entry, addressed=True):
                return
            text = state["lines"][0]
            if bob and sa.is_daily(text):
                # The brief travels back to the Chief Agent as any answer.
                ok, detail = await self._delegate_send(
                    bob, entry["session_id"], sa.TARGET, text,
                    entry["label"], kind="handoff", cards=[])
            else:
                ok, detail = await self._lead_line(
                    entry["session_id"], text), "not typed"
            if ok:
                if text in state["lines"]:
                    state["lines"].remove(text)
                await self._scout_save()
            else:
                logger.info("a line for the Scout Agent waits (%s)", detail)
        finally:
            self._scout_saying = False

    def _scout_was_asked(self) -> bool:
        """Whether this turn was asked for: the person wrote last, or a
        hand-off of the Chief Agent's stands there unanswered. Never merely
        "some prompt came": he reads strangers' pages. After a restart
        nothing is known, which is no until somebody writes again."""
        entry = next(iter(self._delegate_pool(sa.TARGET)), None)
        if entry is None:
            return False
        sid = entry["session_id"]
        if self._person_wrote_last(sid):
            return True
        handed = self._chief_state()["delegations"].get(sid) or {}
        return (handed.get("kind") == "handoff"
                and not str(handed.get("text") or "").startswith(sa.HEAD))

    async def _scout_reads_done(self) -> None:
        """Tell him when a page or video he sent to be read is finished."""
        state = self._scout_state()
        open_reads = {cid: r for cid, r in state["reads"].items()
                      if not r.get("told")}
        if not open_reads or self._board is None:
            return
        cards = {str(c.get("id")): c
                 for c in await self._board_call("cards") or []}
        done = [cid for cid in open_reads if str((cards.get(cid) or {}).get(
            "column_name") or "done") == "done"]
        if not done:
            return
        root = await self._scouting_root()
        found = await asyncio.get_running_loop().run_in_executor(
            None, scouting.scan, root, scouting.side_roots_of(cards.values()))
        for cid in done:
            url = str(open_reads[cid].get("url") or "")
            hit = next((s for s in found if s["source"]["url"] == url
                        and sa._num(s.get("written"))
                        >= sa._num(open_reads[cid].get("at"))), None)
            state["reads"][cid]["told"] = True
            self._scout_say(sa.read_done_text(
                url, self._scout_report_words(root, hit)) if hit
                else sa.read_empty_text(url))
        await self._scout_save()

    @staticmethod
    def _scout_report_words(root: str, hit: dict) -> str:
        """The report's path; for one still in its card's own folder also the
        place it moves to when that folder is put away. A run chose the
        folder's name, so one that is not plain is never repeated."""
        path = str(hit["report_path"] or "")
        name = os.path.basename(os.path.dirname(path))
        if path and not scout_index.PLAIN_FOLDER_RE.match(name):
            return (f"report.md in the scout folder dated {name[:10]} (its "
                    "name has unusual characters and is left out here)")
        home = os.path.join(os.path.realpath(root), "scout",
                            name, "report.md")
        return path if not path or path == home \
            else f"{path} (later {home})"

    # --- a card he ordered -------------------------------------------------------------

    async def scout_start_refusal(self, card) -> str:
        """Why nobody but the person may start this card yet, or `""`. The
        stamp is the card's own (`filed_by`), so a lost record holds the card
        rather than letting it go. The person's Start or Approve lets go one
        version of the plan: a plan written or changed since holds again."""
        if not card or card.get("filed_by") != card_source.FILED_BY_SCOUT:
            return ""
        cid = str(card.get("id") or "")
        if cid in _PERSON_STARTS.get():
            return ""
        entry = self._scout_state()["ordered"].get(cid) or {}
        let_go = str(entry.get("plan") or "")
        if let_go and let_go == await self._scout_plan_digest(card):
            return ""
        return sa.START_REFUSAL

    async def _scout_plan_digest(self, card) -> str:
        from .daemon_board import _plan_digest

        path = str(card.get("plan_path") or "")
        return await asyncio.get_running_loop().run_in_executor(
            None, _plan_digest, path) if path else ""

    def _scout_let_go(self, card, digest: str) -> bool:
        """Remember the version of the plan the person started or approved."""
        if digest:
            self._scout_state()["ordered"].setdefault(
                str(card.get("id") or ""), {"at": time.time(), "by": ""})[
                    "plan"] = digest
        return bool(digest)

    async def scout_person_start(self, start, card_ids=(),
                                 epic_id: str = "",
                                 root: str = "") -> tuple:
        """Run `start()` as the person's own press on these cards
        (`api_server`, never the paired bot). Their plans as they stand are
        let go, so a start that has to queue still goes; a card with no plan
        is let go for this press alone."""
        cards = (await self._board_call("cards") or []
                 if self._board is not None else [])
        wanted = {str(c or "") for c in card_ids or ()}
        his = [c for c in cards
               if c.get("filed_by") == card_source.FILED_BY_SCOUT
               and (str(c.get("id") or "") in wanted
                    or (epic_id and c.get("epic_id") == epic_id)
                    or (root and c.get("column_name") == "backlog"
                        and c.get("root") == dispatch.normalise_root(root)))]
        if not his:
            return await start()
        if any([self._scout_let_go(c, await self._scout_plan_digest(c))
                for c in his]):
            await self._scout_save()
        self.track_event("scout_plan_start_pressed", {"count": len(his)})
        token = _PERSON_STARTS.set(
            frozenset(str(c.get("id") or "") for c in his
                      if not c.get("plan_path")))
        try:
            return await start()
        finally:
            _PERSON_STARTS.reset(token)

    async def scout_plan_approved(self, card) -> None:
        """The person approved this card's plan (`api_server`)."""
        if card and card.get("filed_by") == card_source.FILED_BY_SCOUT \
                and self._scout_let_go(
                    card, str(card.get("plan_approved") or "")):
            await self._scout_save()

    async def scout_stamp_for(self, session_id: str) -> str:
        """The Scout Agent's stamp for a card filed by a run he caused, else `""`."""
        if not session_id or self._board is None:
            return ""
        if self._is_scout_session(session_id):
            return card_source.FILED_BY_SCOUT
        reads = self._scout_state()["reads"]
        for card in await self._board_call("cards") or []:
            if session_id in (card.get("session_id"),
                              card.get("refine_session_id")) and (
                    card.get("filed_by") == card_source.FILED_BY_SCOUT
                    or str(card.get("id") or "") in reads):
                return card_source.FILED_BY_SCOUT
        return ""

    async def _scout_order(self, keys: list, by: str) -> tuple:
        """Planning runs for these ideas, each card stamped as his."""
        status, body = await self.scouting_plan(
            ",".join(keys), surface="scout",
            filed_by=card_source.FILED_BY_SCOUT)
        state = self._scout_state()
        for cid in body.get("card_ids") or ():
            state["ordered"][str(cid)] = {"at": time.time(), "by": by}
        await self._scout_save()
        # Filed is not planned: a refused planning run leaves the card in
        # Prep, and is said.
        if status == 200 and not body.get("refine_ok"):
            return False, ("filed in Prep, but its planning did not start: "
                           + str(body.get("detail") or "refused"))
        return status == 200, str(body.get("detail") or "")

    async def _scout_waiting(self) -> int:
        cards = await self._board_call("cards") or []
        return sum(1 for c in cards
                   if c.get("filed_by") == card_source.FILED_BY_SCOUT
                   and str(c.get("column_name") or "") in ("prep", "backlog")
                   and not c.get("session_id"))

    # --- dark_army_scout ----------------------------------------------------------------

    async def _handle_scout_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        sid = (await self._board_request_session_fresh(port) or "") \
            if port else ""
        if not sid or not self._channel_proved(msg):
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        if not self._is_scout_session(sid):
            return {"ok": False, "detail": sa.ONLY_REFUSAL}
        args = msg.get("args") if isinstance(msg.get("args"), dict) else {}
        verb = {"brief": self._scout_brief, "read": self._scout_read,
                "plan": self._scout_plan, "sources": self._scout_sources,
                "add_source": self._scout_add_source,
                "drop_source": self._scout_drop_source}.get(
                    str(msg.get("action") or ""))
        if verb is None:
            return {"ok": False, "detail": "that is not something the Scout Agent does"}
        # One at a time: two calls together never pass one bound twice.
        lock = self.__dict__.setdefault("_scout_verb_lock", asyncio.Lock())
        async with lock:
            ok, detail = await verb(args)
        return {"ok": bool(ok), "detail": detail}

    async def _scout_brief(self, args: dict) -> tuple:
        """The day's findings checked, listed and, for a must-steal, ordered."""
        state, now = self._scout_state(), time.time()
        day = state["days"][-1] if state["days"] else None
        if day is None:
            return False, "no reading has been handed over yet"
        root = await self._scouting_root()
        folder = sa.folder_name(str(day["date"]))
        path = os.path.join(root, "scout", folder, "findings.json")
        loop = asyncio.get_running_loop()
        there = await loop.run_in_executor(None, os.path.lexists, path)
        obj, must, count = None, [], 0
        if there:
            obj = await loop.run_in_executor(
                None, scouting_findings.load, path)
            problems = sa.daily_problems(obj)
            if problems:
                return False, ("findings.json is not right yet: "
                               + "; ".join(problems[:12]))
            must, count = sa.musts(obj), len(obj["ideas"])
        try:
            read = max(0, min(20, int(args.get("read") or 0)))
        except (TypeError, ValueError):
            read = 0
        again = bool(day.get("briefed"))
        day.update(briefed=True, line=sa.clean_line(args.get("summary"))
                   or f"{count} ideas from {read} pieces read.")
        said = [f"listed {count} ideas" if count else "nothing to list today"]
        for ident in must:
            key = scouting.idea_key(folder, ident)
            why = sa.order_refusal(state, now, await self._scout_waiting())
            if why:
                said.append(f"{ident} stays a marked must-steal: {why}")
                continue
            ok, detail = await self._scout_order([key], "scout")
            said.append(f"{ident}: " + ("its plan is being written; the "
                        "person starts it" if ok else detail))
        await self._scout_save()
        if not again:
            self.track_event("scout_brief_written", {
                "items": int(day.get("new") or 0), "read": read,
                "must": len(must), "nice": count - len(must)})
        return True, "; ".join(said)

    async def _scout_read(self, args: dict) -> tuple:
        """One page, repository or video read in depth by its own scouting
        run, as a link on the page is."""
        state, now = self._scout_state(), time.time()
        if sa.recent(state["reads"], now) >= sa.READS_A_DAY:
            return False, "ten readings were started today already"
        url = str(args.get("url") or "").strip()
        _status, body = await self.scouting_add(url, surface="scout")
        if not body.get("ok"):
            return False, str(body.get("detail") or "refused")
        state["reads"][str(body["card_id"])] = {"at": now, "url": url}
        await self._scout_save()
        return True, (("being read now" if body.get("started") else
                       "added, and waiting: " + str(body.get("detail") or ""))
                      + "; Dark Army tells you when it is finished")

    async def _scout_plan(self, args: dict) -> tuple:
        """Plans the person asked him for in his chat."""
        state, now = self._scout_state(), time.time()
        keys = scouting.parse_keys(",".join(
            str(k) for k in args.get("ideas") or () if isinstance(k, str)))
        if not keys:
            return False, ("name each idea as <folder>/<id>, as in the "
                           "findings file's folder and the idea's id")
        if not self._scout_was_asked():
            return False, ("nobody asked for a plan in this conversation: "
                           "the idea stays on the list with its own button. "
                           "Asked before a restart of Dark Army, it has to be "
                           "asked again")
        if sa.recent(state["ordered"], now, "asked") + len(keys) \
                > sa.ASKED_A_DAY:
            return False, "at most five plans a day from this chat"
        ok, detail = await self._scout_order(keys, "asked")
        return ok, ("planning; the cards land in Backlog and the person "
                    "starts them" if ok else detail)

    async def _scout_sources(self, _args: dict) -> tuple:
        rows = []
        for s in self._scout_state()["sources"]:
            trouble = (self._scout_state()["health"].get(s["id"])
                       or {}).get("trouble")
            rows.append(f"{s['id']}: {s['title']} ({s['url']})"
                        + (f" - {trouble}" if trouble else ""))
        return True, "\n".join(rows) or "no sources"

    async def _scout_add_source(self, args: dict) -> tuple:
        state = self._scout_state()
        if len(state["sources"]) >= src.MAX_SOURCES:
            return False, "the list is full: drop one first"
        try:
            found = await asyncio.get_running_loop().run_in_executor(
                None, functools.partial(
                    src.discover, str(args.get("url") or "").strip(),
                    str(args.get("title") or ""),
                    {s["id"] for s in state["sources"]}))
        except src.Unreadable as why:
            return False, f"not added: {why}"
        if any(s["url"] == found["url"] for s in state["sources"]):
            return False, "that is on the list already"
        state["sources"].append(found)
        await self._scout_save()
        self.track_event("scout_source_changed",
                         {"change": "added", "kind": found["kind"]})
        how = ("its feed" if found["kind"] == "feed"
               else "its page, watched for new links")
        return True, f"added {found['title']} ({found['id']}): {how}"

    async def _scout_drop_source(self, args: dict) -> tuple:
        state, ident = self._scout_state(), str(args.get("source") or "")
        gone = next((s for s in state["sources"] if s["id"] == ident), None)
        if gone is None:
            return False, "no source has that id: ask for sources first"
        state["sources"].remove(gone)
        await self._scout_save()
        self.track_event("scout_source_changed",
                         {"change": "dropped", "kind": gone["kind"]})
        return True, f"dropped {gone['title']}"


#: Kept beside the mixin so the hand-off list and this target never part.
assert sa.TARGET in chief.DELEGATES
