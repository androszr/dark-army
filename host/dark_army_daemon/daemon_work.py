"""The daemon's half of the "Work in hand" card (`work_in_hand.py`,
`docs/comm-composer.md`, *Work in hand*): which chats may raise it, the facts
read on the loop, and the page's one executor hop that composes it."""

from __future__ import annotations

import logging
import time

from . import bearings, board, work_in_hand

logger = logging.getLogger(__name__)


class WorkMixin:
    def _work_chat(self, session_id: str) -> str:
        """`chief` / `lead` for a chat that may raise the card, else "": never
        Support Agents, a helper or a card session."""
        if not session_id:
            return ""
        if self._is_chief_session(session_id):
            return "chief"
        if any(e["session_id"] == session_id
               for e in self._delegate_pool("mission")):
            return "lead"
        return ""

    def _prune_queue_wanted(self) -> dict:
        """Forget a refused Start once its card queued, started, left Backlog
        or is gone."""
        wanted = self.__dict__.setdefault("_queue_wanted", {})
        state = self.__dict__.get("_board_state") or {}
        if not wanted or "cards" not in state \
                or state.get("available") is False:
            return wanted
        waiting = {
            str(c.get("id") or "") for c in state.get("cards") or ()
            if c.get("column_name") == "backlog"
            and c.get("queue_state") != "queued"
            and str(c.get("link_state") or "") not in board.LIVE_RUN_STATES}
        for card_id in [k for k in wanted if k not in waiting]:
            wanted.pop(card_id, None)
        return wanted

    def _work_facts(self, session_id: str = "") -> dict:
        """What the card is composed from: references and copies of what the
        loop already holds. Reads memory only. A board not read yet, or one
        that cannot be read, is `unreadable`, never an empty board."""
        facts = {"unreadable": True, "chat": "lead"}
        try:
            facts["chat"] = self._work_chat(session_id) or "lead"
            state = self.__dict__.get("_board_state") or {}
            if "cards" not in state or state.get("available") is False:
                return facts
            cards = list(state.get("cards") or ())
            snapshot = self.__dict__.get("_agents_snapshot_cache") or {}
            mission = str((self.mission_snapshot() or {}).get("session_id")
                          or "")
            needs = bearings.call_entries(
                snapshot, self._prompts_by_session(),
                [n["session_id"] for n in self._notification_snapshot()],
                cards, self.inbox_snapshot()["acks"],
                (mission,) if mission else (), self.chief_queue_awake(),
                chief_on=bool(self._chief_session_id()))
            # The board's own reading of who follows a card (`lead_label`):
            # a record of a tab that is gone, or past its time, names nobody.
            coordinating = {cid: {"label": label} for cid, label
                            in self._compose_card_leads().items()}
            diary = self.__dict__.get("_event_log")
            merged = next(
                (e.get("ts") for e in diary.recent(limit=bearings.MAX_EVENTS)
                 if e.get("kind") == "card_merged"), 0.0) if diary else 0.0
            return {"chat": facts["chat"], "cards": cards,
                    "rows": bearings._row_map(snapshot),
                    "needs": needs, "coordinating": coordinating,
                    "wanted": set(self._prune_queue_wanted()),
                    "last_merge": merged}
        except Exception:
            logger.warning("could not read the work card's facts",
                           exc_info=True)
            return facts

    def _work_compose(self, facts: dict) -> dict:
        """**Executor.** The body; `unreadable` where it cannot be made, so a
        mark is never left as it stands."""
        try:
            if not facts.get("unreadable"):
                running = [c.get("id") for c in facts["cards"]
                           if c.get("column_name") == "in_progress"]
                steps = (self._board.latest_run_steps(running)
                         if self._board is not None else {})
                return work_in_hand.compose({**facts, "steps": steps})
        except Exception:
            logger.warning("could not compose the work card", exc_info=True)
        return work_in_hand.compose({"unreadable": True})

    def _work_page(self, read, want: str, facts: dict) -> dict:
        """The page read, with the card composed for the newest mark among the
        turns that read serves. **Executor.** Composed outside the reader's
        lock."""

        def placed(counts: dict) -> None:
            self.track_event("work_card_placed", {
                "chat": facts.get("chat") or "lead",
                **work_in_hand.analytics_counts(counts)})

        def build(newest: int):
            return work_in_hand.PageWork(
                self._work_compose(facts), newest, want,
                self.__dict__.setdefault("_work_noted", {}),
                time.time(), placed)

        return read(work=build)
