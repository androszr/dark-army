"""The daemon half of the account hand-off (`account_handoff.py`).

`BobDaemon` inherits `HandoffMixin` beside `FlagsMixin`. The policy is pure
and lives in `account_handoff.py`; this module is where it meets the daemon:

* **Decides** on the snapshot executor (`_decide_account_handoffs`), beside
  `_decide_limit_resumes`: it reads the rows the buckets already sorted and
  queues verdicts, nothing else.
* **Performs** on the loop (`_flush_account_handoffs`): the ask is typed
  through the steering lane; the launch, the bind and the close run as one
  detached task per episode, the spawn under `_dispatch_lock`.

This is one of the daemon's eight places that acts on a session
(`docs/session-state-contract.md`, *Account handoff*). It starts no card and
moves no column: it continues a session a person already started, under its
own switch (the Chief Agent's and Lead Agents' move before their limit has a
second one), and re-runs `account_handoff.launch_guard` plus
`dispatch.adhoc_guard` under `_dispatch_lock`.

Nothing here reaches `daemon` at import time.
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Optional

from . import account_handoff, agent_models, dispatch, enrollment, goals, launch_accounts
from . import origin
from . import paths, session_io, steering, trust_marks
from . import session_stats as ss

logger = logging.getLogger("dark-army.handoff")

#: Ctrl-U, the kill-line both harnesses honour (`daemon.INPUT_LINE_CLEAR`).
_KILL_LINE = "\x15"
#: Briefs kept, and how long.
KEEP_BRIEFS = 20
KEEP_BRIEF_SECONDS = 7 * 24 * 3600.0
_ACTIVE_LINKS = ("dispatching", "live")


def _recent_assistant_texts(path: str, count: int) -> list:
    """The last `count` assistant text messages of a transcript, oldest
    first. A bounded tail, never raises."""
    if not path:
        return []
    try:
        tail = ss._read_tail_bytes(path, ss.CLOSING_TAIL_BYTES)
    except Exception:
        return []
    if not tail:
        return []
    out: list = []
    for line in reversed(tail.decode("utf-8", errors="replace").splitlines()):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "assistant":
            continue
        msg = obj.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        text = "\n".join(str(i.get("text") or "") for i in content
                         if isinstance(i, dict) and i.get("type") == "text")
        if text.strip():
            out.append(text)
            if len(out) >= count:
                break
    return list(reversed(out))


class HandoffMixin:
    # --- state -------------------------------------------------------------

    def _handoff_policy(self) -> account_handoff.HandoffPolicy:
        return self.__dict__.setdefault(
            "_account_handoff", account_handoff.HandoffPolicy())

    def _handoff_queue_list(self) -> list:
        return self.__dict__.setdefault("_handoff_queue", [])

    def _handoff_manual_set(self) -> set:
        return self.__dict__.setdefault("_handoff_manual", set())

    def _handoff_took(self) -> dict:
        return self.__dict__.setdefault("_handoff_took_lines", {})

    def _handoff_launch_map(self) -> dict:
        return self.__dict__.setdefault("_handoff_launches", {})

    def _handoff_reply(self, sid: str, msg: Optional[dict] = None) -> bool:
        """Whether a Stop on this session answers an open hand-off ask — and
        only when the reply carries the marker, so an unrelated Stop while the
        episode waits still raises its card. Like `_mission_reply` it only
        *withholds* a card; it raises nothing and types nothing."""
        policy = self.__dict__.get("_account_handoff")
        if policy is None or not policy.asked(sid):
            return False
        text = str((msg or {}).get("last_assistant_message") or "")
        if not text:
            path = str((self._session_states.get(sid) or {}).get(
                "transcript_path") or "")
            text = ss.closing_words(path) if path else ""
        return account_handoff.MARKER in text

    def _handoff_submits(self, sid: str) -> int:
        """The lines the person typed to `sid`: every counted submit less the
        ones Dark Army typed as its own (`own_prompt`). The shared count
        still includes them; lead question routing reads such a turn as `own`,
        not the person's (`_lead_note_turn`)."""
        own = (self.__dict__.get("_own_submits") or {}).get(sid, 0)
        return max(0, int(self._prompt_submits.get(sid, 0)) - int(own))

    def _handoff_holds(self, sid: str) -> bool:
        """Whether `sid` is being moved to another account: Dark Army's own
        briefings and hand-offs wait, so they neither read as the person
        typing nor land in the terminal about to close. Read off the
        episode's state alone, so a move that pauses, gives up or ends
        releases them. It types and delivers nothing."""
        policy = self.__dict__.get("_account_handoff")
        ep = policy.episode(sid) if policy is not None else None
        S = account_handoff
        return ep is not None and ep.state in (
            S.ASKED, S.BRIEFED, S.LAUNCHING, S.BOUND)

    def _handoff_is_brief(self, sid: str, words: str) -> bool:
        """Whether `words`, the row's latest message, are the brief a move
        asked `sid` for: no report of its work. A long brief reaches the row
        cut, its marker gone with the start, so a cut message of a session
        with an episode is read again from the transcript (a bounded tail)."""
        policy = self.__dict__.get("_account_handoff")
        if policy is None or policy.episode(sid) is None:
            return False
        if account_handoff.MARKER in words:
            return True
        if not words.startswith(ss._ELLIPSIS):
            return False
        path = str((self._session_states.get(sid) or {}).get(
            "transcript_path") or "")
        return bool(path) and account_handoff.MARKER in ss.closing_words(path)

    def _handoff_carry_face(self, old_sid: str, new_sid: str) -> None:
        """The successor wears the old session's Lead face (`hand_over`).
        It may have been given a free one before the bind, which goes back
        first; the old session's own is never forgotten."""
        identities = self.__dict__.get("_identities")
        if identities is None:
            return
        try:
            if (not identities.hand_over(old_sid, new_sid)
                    and identities.assigned().get(old_sid)):
                identities.forget(new_sid)
                identities.hand_over(old_sid, new_sid)
        except Exception:
            logger.debug("hand-off face carry failed", exc_info=True)

    def _handoff_consent(self, ep) -> str:
        """`""` while the person's consent still holds, else a `FAIL_REASONS`
        word: the switches on, this episode still the policy's, no permission
        prompt or question open on the old session, and nobody typed to it
        since the ask. Checked before the spawn, the bind and the close."""
        policy = self._handoff_policy()
        # A person's press is its own consent: a switch to the local model
        # does not wait on the account switches.
        if ep.mode != "local" and not (
                self.launch_accounts_enabled and account_handoff.switch_on(
                    ep.early_ok, ep.mode,
                    handoff=self.account_handoff_enabled,
                    early=self.account_early_move_enabled)):
            return "switched_off"
        if policy.episode(ep.sid) is not ep:
            return "switched_off"
        if (ep.sid in self._prompts_by_session()
                or (self._pending_questions or {}).get(ep.sid)):
            return "prompt_open"
        # A move before the limit never closes a session that is working
        # again (a background watch counts as working).
        if (ep.mode == account_handoff.APPROACHING
                and self._reconciled_categories().get(ep.sid) == "running"):
            return "turn_running"
        # Nor one with the person's words unsent in its box: closing the
        # terminal would lose them.
        if (ep.mode == account_handoff.APPROACHING
                and self._input_draft(ep.sid)):
            return "person_typed"
        allowed = ep.asked_submits + (1 if ep.asked_at is not None else 0)
        if self._handoff_submits(ep.sid) > allowed:
            return "person_typed"
        return ""

    def _handoff_old_terminal(self, ep):
        """The old session's terminal when it is still the one recorded
        (handle, pid, not exited), else None."""
        handle = self._pty.for_session(ep.sid) or ""
        term = self._pty.get(handle) if handle else None
        if (not handle or handle != ep.handle or term is None
                or term.exited or int(term.pid or 0) != ep.pid):
            return None
        return term

    async def _handoff_journal(self, ep, step: str, payload=None) -> str:
        """One step's intent on the episode's single journal action (`ask`,
        `spawn`, `close`), written before the effect so a restart in between
        is logged as interrupted and never repeated
        (`docs/action-journal.md`)."""
        if not ep.journal:
            ep.journal = await self._journal_begin("account_handoff", ep.sid)
        return await self._journal_intent(
            ep.journal, "account_handoff", ep.sid, step, payload or {})

    # --- is the card still to be worked on ----------------------------------

    def _handoff_card_refusal(self, ep, card) -> str:
        """`""` when this card run may go on, else a `FAIL_REASONS` word:
        `card_done` for a finished card, `bind_refused` for a missing one or
        one bound to another session. Pure; no other kind has a card."""
        if ep.kind != "card":
            return ""
        if not card:
            return "bind_refused"
        if str(card.get("column_name") or card.get("column") or "") == "done":
            return "card_done"
        if str(card.get("session_id") or "") != ep.sid:
            return "bind_refused"
        return ""

    async def _handoff_card_check(self, ep) -> tuple:
        """`(reason, card)` from a fresh store read, for the moments that type
        into a session or start one: the snapshot is too old to trust and
        leaves most Done cards out. A failed read refuses."""
        if ep.kind != "card":
            return "", None
        try:
            card = await self._board_call("get", ep.lineage.split(":", 1)[1])
        except Exception:
            logger.debug("hand-off card read failed", exc_info=True)
            card = None
        return self._handoff_card_refusal(ep, card), card

    def _handoff_snapshot_done(self, ep) -> bool:
        """Whether the board snapshot positively reads a waiting episode's card
        as Done. A missing snapshot or card is no verdict. Pure over memory."""
        S = account_handoff
        if ep.kind != "card" or ep.state not in (S.ARMED, S.ASKED, S.PAUSED):
            return False
        cid = ep.lineage.split(":", 1)[1]
        for card in (getattr(self, "_board_state", None) or {}).get("cards") or []:
            if isinstance(card, dict) and str(card.get("id") or "") == cid:
                return str(card.get("column") or card.get("column_name")
                           or "") == "done"
        return False

    # --- what kind of run a session is -------------------------------------

    def _handoff_kind_of(self, sid: str) -> tuple:
        """`(kind, lineage, card)` for a session this change may move, else
        `("", "", None)`. Pure over in-memory state."""
        record = self._mission or {}
        if str(record.get("session_id") or "") == sid:
            return "mission", "mission", None
        for entry in self._mission_extras():
            if str(entry.get("session_id") or "") == sid:
                # A tab on the local model is never moved to a Claude
                # account, even before its first status line says so.
                if str(entry.get("local_model") or ""):
                    return "", "", None
                return "mission_tab", f"tab:{entry.get('id')}", None
        for card in (getattr(self, "_board_state", None) or {}).get("cards") or []:
            if (isinstance(card, dict)
                    and str(card.get("session_id") or "") == sid
                    and card.get("link_state") in _ACTIVE_LINKS
                    and str(card.get("column") or card.get("column_name")
                            or "") != "done"):
                # A goal's pilot is a card run like any other: a pilot that
                # stops on its account's limit is moved too, or the whole
                # goal stalls until the window resets.
                return "card", f"card:{card.get('id')}", card
        if self._session_origin_by(sid) == "adhoc":
            return "adhoc", f"adhoc:{sid}", None
        return "", "", None

    def _handoff_tab_entry(self, kind: str, lineage: str) -> dict:
        return next((e for e in self._mission_extras()
                     if kind == "mission_tab"
                     and f"tab:{e.get('id')}" == lineage), {})

    def _handoff_is_chief(self, kind: str, lineage: str) -> bool:
        return bool(self._handoff_tab_entry(kind, lineage).get("chief"))

    def _handoff_role(self, kind: str, lineage: str) -> str:
        """`chief`, `lead`, `lead_tab`, `delivery`, `scout` or `""`. Only
        `account_handoff.EARLY_ROLES` move before their limit."""
        if kind == "mission":
            return "lead"
        if kind != "mission_tab":
            return ""
        if self._handoff_is_chief(kind, lineage):
            return "chief"
        entry = self._handoff_tab_entry(kind, lineage)
        for mark in ("delivery", "scout"):
            if entry.get(mark):
                return mark
        return "lead_tab"

    # --- a person's switch to the local model -------------------------------

    def _switch_local_facts(self, sid: str, stub: Optional[dict] = None) -> tuple:
        """`(refusal, tag, kind)`: the one predicate the row's flag and the
        verb share, so they cannot disagree. Pure over memory."""
        S = account_handoff
        stub = stub or {}
        kind, _lineage, card = self._handoff_kind_of(sid)
        handle = self._pty.for_session(sid) or ""
        term = self._pty.get(handle) if handle else None
        policy = self._handoff_policy()
        target = S.choose_switch_target(
            dispatch.local_tag(self.__dict__.get("_helpers_local_choice")),
            self._local_tags(), self._router_choices_if_answering())
        metrics = self._session_metrics.get(sid) or {}
        refusal = S.local_switch_refusal(
            provider=str(self._session_provider(sid) or "claude"),
            background=stub.get("kind") == "background",
            local_model=bool(metrics.get("local_model")
                             or metrics.get("router_model")),
            limit_card=S.limit_resume.is_limit_card(
                self._active_notifications.get(sid)),
            prompt_open=sid in self._prompts_by_session(),
            question_open=bool((self._pending_questions or {}).get(sid)),
            kind=kind,
            goal_pilot=str((card or {}).get("kind") or "") == goals.KIND_GOAL,
            hosted=bool(term is not None and not term.exited),
            dispatch_enabled=bool(self.board_dispatch_enabled),
            target=target,
            busy=policy.owns(sid)
            or policy.in_flight() >= S.MAX_CONCURRENT)
        return refusal, target, kind

    async def switch_to_local(self, session_id: str) -> tuple:
        """A person's press: replace a session stopped on its usage limit by
        one on the local model, carrying the same card on. `(ok, words)`.
        Runs on the loop; the episode opens here, synchronously, so
        `limit_resume` never types `continue` into the old session."""
        S = account_handoff
        sid = str(session_id or "")
        refusal, target, kind = self._switch_local_facts(sid)
        if refusal:
            return False, refusal
        name = dispatch.router_name(target)
        tag = name or dispatch.local_tag(target)
        _kind, lineage, _card = self._handoff_kind_of(sid)
        handle = self._pty.for_session(sid) or ""
        term = self._pty.get(handle)
        now = time.time()
        acct = self._session_account(sid)
        policy = self._handoff_policy()
        ep = S.Episode(
            sid=sid, kind=kind, mode="local", lineage=lineage,
            to_id=target, to_label=tag, from_id=acct,
            from_label=(self._account_label(acct) or launch_accounts.MAIN_LABEL),
            pct=None, opened_at=now, handle=handle, pid=int(term.pid or 0),
            episode_id=secrets.token_hex(6), started_at=now)
        policy.open(ep, self._handoff_submits(sid))
        policy.note_launching(sid)
        tasks = self.__dict__.setdefault("_handoff_tasks", {})
        tasks[sid] = asyncio.ensure_future(self._handoff_run(ep))
        try:
            self._notify_activity()
            self._schedule_agents_push()
        except Exception:
            logger.debug("switch-to-local push failed", exc_info=True)
        if name:
            return True, f"Switching to {tag} through the model router"
        return True, f"Switching to the local model {tag}"

    # --- decide (snapshot executor) ----------------------------------------

    def _decide_account_handoffs(self, snapshot: dict) -> None:
        """Which running sessions are handed to another account this tick.

        Runs on the snapshot executor beside `_decide_limit_resumes` and only
        decides and queues; the typing and the launch are the loop's
        (`_flush_account_handoffs`). Every live row of a session in play is
        stamped `handoff_line`. With the switch off it opens nothing."""
        if self._quiet_hold():
            return
        policy = self._handoff_policy()
        policy.enabled = bool(self.account_handoff_enabled
                              and self.launch_accounts_enabled)
        policy.early_enabled = bool(self.account_early_move_enabled
                                    and self.launch_accounts_enabled)
        either = policy.enabled or policy.early_enabled
        took = self._handoff_took()
        if not either and not took and not policy._episodes:
            return
        now = time.time()
        five = float(self.launch_account_five_hour_percent)
        seven = float(self.launch_account_seven_day_percent)
        readings = None
        queue = self._handoff_queue_list()
        live: set = set()
        for category, entries in snapshot.items():
            if category == "abandoned":
                continue
            for entry in entries:
                sid = entry.get("session_id") or ""
                # A live session resting two minutes is filed under finished
                # with `alive`; a tombstone is not. Read for a move before
                # the limit alone (below).
                if (category == "finished"
                        and entry.get("alive") is not True):
                    continue
                if (not sid or (entry.get("provider") or "claude") != "claude"
                        or entry.get("kind") == "background"
                        # A session on the local model uses none of any
                        # account's window and its argv leads with `env`
                        # (`docs/local-model.md`): never handed off.
                        or entry.get("local_model")
                        or entry.get("router_model")
                        or self._session_provider(sid) not in (None, "", "claude")):
                    continue
                if (category == "finished"
                        and not self._handoff_reads_resting(sid, policy)):
                    continue
                live.add(sid)
                card = self._active_notifications.get(sid)
                ep = policy.episode(sid)
                if (ep is not None and card
                        and account_handoff.limit_resume.is_limit_card(card)):
                    policy.release(sid)
                    ep = policy.episode(sid)
                if (ep is not None and policy.enabled
                        and category == "running"
                        and ep.mode == account_handoff.APPROACHING
                        and ep.state in (account_handoff.ARMED,
                                         account_handoff.PAUSED)):
                    if readings is None:
                        readings = self.launch_account_readings(now)
                    if account_handoff.trigger(readings.get(ep.from_id), card,
                                               five, seven, now):
                        # Past the person's own limits the hand-off switch's
                        # move goes first: it needs no two quiet minutes,
                        # which a busy Lead may never have.
                        policy.drop(sid)
                        ep = None
                if ep is None and either and not policy.seen(sid):
                    if readings is None:
                        readings = self.launch_account_readings(now)
                    ep = self._handoff_open(
                        sid, entry, category, card, readings, five, seven,
                        now, policy)
                elif (ep is not None and policy.early_enabled
                        and ep.mode == account_handoff.APPROACHING
                        and ep.state in (account_handoff.ARMED,
                                         account_handoff.PAUSED)):
                    if readings is None:
                        readings = self.launch_account_readings(now)
                    if not self._handoff_still_early(
                            ep, readings, five, seven, now, policy):
                        policy.drop(sid)
                        continue
                if ep is not None:
                    before = ep.state
                    if self._handoff_snapshot_done(ep):
                        # Frees the one slot without waiting for its turn.
                        policy.fail(sid, "card_done")
                        verdict = account_handoff.PASS
                    else:
                        facts = self._handoff_facts(
                            sid, ep, entry, category, card)
                        verdict = policy.consider(sid, facts, now)
                    if (before in (account_handoff.ARMED, account_handoff.ASKED,
                                   account_handoff.PAUSED)
                            and ep.state == account_handoff.GAVE_UP):
                        self._handoff_log_failed(ep, ep.fail_reason, before)
                    if verdict in (account_handoff.ASK, account_handoff.COMPOSE,
                                   account_handoff.LAUNCH):
                        queue.append((verdict, sid, ep))
                    entry["handoff_line"] = self._handoff_row_line(ep)
                elif took.get(sid):
                    entry["handoff_line"] = took[sid]
        policy.forget(live, now)
        declined = self._handoff_declined_logged()
        declined.intersection_update(
            {key for key in declined if key[0] in live})
        for sid in list(took):
            if sid not in live and len(took) > 64:
                took.pop(sid, None)

    def _handoff_row_line(self, ep) -> str:
        S = account_handoff
        local = ep.mode == "local"
        router = local and str(ep.to_id or "").startswith(
            dispatch.ROUTER_PREFIX)
        if ep.state == S.GAVE_UP:
            return S.line("failed", to_label=ep.to_label,
                          reason=ep.fail_reason, local=local, router=router)
        if ep.state in (S.DONE, S.BOUND):
            return ""
        if ep.state == S.ARMED:
            return S.line("quiet" if ep.mode == S.APPROACHING else "waiting",
                          to_label=ep.to_label)
        if ep.state == S.ASKED:
            return S.line("asking", to_label=ep.to_label)
        if ep.state == S.PAUSED:
            working = (ep.mode == S.APPROACHING
                       and ep.paused_for == "turn_running")
            return S.line("busy" if ep.retry_at
                          else "working" if working else "paused",
                          to_label=ep.to_label)
        phase = ep.phase or ("starting" if ep.own_brief else "composing")
        return S.line(phase, to_label=ep.to_label, local=local, router=router)

    def _handoff_facts(self, sid, ep, entry, category, card):
        S = account_handoff
        limit_card = bool(card) and S.limit_resume.is_limit_card(card)
        question = bool((self._pending_questions or {}).get(sid))
        closing = ""
        if ep.state == S.ASKED:
            path = str((self._session_states.get(sid) or {}).get(
                "transcript_path") or "")
            closing = ss.closing_words(path) if path else ""
        # `finished` here is a live, resting session (the decide pass skips
        # tombstones).
        rested = category in ("sleeping", "finished")
        # A brief that asks something files a staff row under waiting; the
        # turn that wrote it has ended all the same.
        if (ep.state == S.ASKED and ep.mode == S.APPROACHING
                and category == "waiting" and S.extract_brief(closing)):
            rested = True
        return S.Facts(
            prompt_open=sid in self._prompts_by_session(),
            question_open=question,
            other_card=bool(card) and not limit_card,
            limit_card=limit_card,
            idle=(rested and not card and not question
                  and not (self._session_states.get(sid) or {}).get(
                      "with_who")),
            submits=self._handoff_submits(sid),
            closing_words=closing)

    def _handoff_reads_resting(self, sid: str, policy) -> bool:
        """Whether a resting live row is read at all: the Chief Agent's or a
        Lead's, under the early switch, for a move before the limit that is
        open or may open. Every other move leaves it unread, so it is
        forgotten there; so does a "hand off now" press, which waits for the
        session to wake."""
        if not policy.early_enabled:
            return False
        ep = policy.episode(sid)
        if ep is None:
            if sid in self._handoff_manual_set():
                return False
        elif ep.mode != account_handoff.APPROACHING:
            return False
        kind, lineage, _card = self._handoff_kind_of(sid)
        return self._handoff_role(kind, lineage) in account_handoff.EARLY_ROLES

    def _handoff_still_early(self, ep, readings, five, seven, now,
                             policy) -> bool:
        """Whether a resting move before the limit still has its reason: the
        source nearing it, an account with the room and no hand-off of the
        Chief Agent's opened meanwhile. Refreshes the target the row names."""
        S = account_handoff
        if self._chief_has_delegation(ep.sid):
            return False
        marks = S.early_marks(five, seven)
        if not S.early_trigger(readings.get(ep.from_id), *marks, now):
            return False
        account, margin = self._handoff_roomiest(
            ep.from_id, ep.lineage, readings, marks, now, policy)
        if account is None:
            return False
        ep.to_id = str(account.get("id") or "")
        ep.to_label = str(account.get("label") or launch_accounts.MAIN_LABEL)
        ep.margin = margin
        return True

    def _handoff_roomiest(self, source, lineage, readings, marks, now,
                          policy) -> tuple:
        return account_handoff.roomiest(
            source, self._launch_accounts_ready(readings), readings,
            choice=self.launch_account_choice, five_mark=marks[0],
            seven_mark=marks[1], avoid=policy.left_avoid(lineage, now),
            now=now)

    def _handoff_open(self, sid, entry, category, card, readings, five, seven,
                      now, policy):
        """A new episode when this session is on an account at its limit (or
        a person asked for it by hand) and another account has room, or when
        the Chief Agent's or a Lead Agents account is nearing its limit and
        another has much more."""
        S = account_handoff
        acct = self._session_account(sid)
        if acct == launch_accounts.OTHER_ID:
            return None
        manual = policy.enabled and sid in self._handoff_manual_set()
        trig = S.trigger(readings.get(acct), card, five, seven, now)
        if trig and trig != "rate_limit" and category != "running":
            # A threshold is for work in progress; an idle row waits.
            trig = ""
        marks = S.early_marks(five, seven)
        near = (S.early_trigger(readings.get(acct), *marks, now)
                if policy.early_enabled else "")
        if not trig and not manual and not near:
            return None
        kind, lineage, _card = self._handoff_kind_of(sid)
        role_early = self._handoff_role(kind, lineage) in S.EARLY_ROLES
        if trig and not S.switch_on(role_early, trig, handoff=policy.enabled,
                                    early=policy.early_enabled):
            trig = ""
        margin = 0
        ready = self._launch_accounts_ready(readings)
        if trig or manual:
            mode = trig or "manual"
            account, _why = S.target(
                acct, ready, readings, choice=self.launch_account_choice,
                five=five, seven=seven, trigger=mode, now=now)
        elif (near and role_early
                and not self._chief_has_delegation(sid)):
            mode = S.APPROACHING
            account, margin = self._handoff_roomiest(
                acct, lineage, readings, marks, now, policy)
        else:
            return None
        if account is None:
            if trig == "rate_limit":
                self._handoff_log_declined(
                    sid, "no_room", kind, acct, readings, ready)
            return None
        handle = self._pty.for_session(sid) or ""
        term = self._pty.get(handle) if handle else None
        ok, _reason = S.launch_guard(
            dispatch_enabled=bool(self.board_dispatch_enabled),
            hosted=bool(term is not None and not term.exited),
            provider="claude", kind=kind,
            in_flight_handoffs=policy.in_flight(),
            lineage_last=policy.lineage_last(lineage), now=now)
        if not ok:
            if trig == "rate_limit":
                self._handoff_log_declined(sid, _reason, kind, acct)
            return None
        self._handoff_manual_set().discard(sid)
        read = readings.get(acct) or {}
        window = near if mode == S.APPROACHING else mode
        pct = (read.get(f"{window}_pct")
               if window in ("five_hour", "seven_day") else None)
        ep = S.Episode(
            sid=sid, kind=kind, mode=mode, lineage=lineage,
            to_id=str(account.get("id") or ""),
            to_label=str(account.get("label") or launch_accounts.MAIN_LABEL),
            from_id=acct,
            from_label=(self._account_label(acct) or launch_accounts.MAIN_LABEL),
            pct=pct if isinstance(pct, (int, float)) else None,
            opened_at=now, handle=handle, pid=int(term.pid or 0),
            episode_id=secrets.token_hex(6), started_at=now,
            early_ok=role_early,
            window=near if mode == S.APPROACHING else "", margin=margin,
            from_reset_at=float(launch_accounts._num(
                read.get("five_hour_resets_at")) or 0.0))
        return policy.open(ep, self._handoff_submits(sid))

    def _handoff_declined_logged(self) -> set:
        return self.__dict__.setdefault("_handoff_declined", set())

    def _handoff_log_declined(self, sid, reason, kind, acct, readings=None,
                              ready=()) -> None:
        """One log line per (session, reason) when a session stopped on its
        usage limit is not moved, so the log says why without repeating every
        tick."""
        key = (sid, reason)
        seen = self._handoff_declined_logged()
        if key in seen:
            return
        seen.add(key)
        S = account_handoff
        text = (f"Hand-off: {sid[:12]} ({kind or 'not movable'}) stopped on "
                f"its usage limit on {self._account_label(acct) or launch_accounts.MAIN_LABEL}; "
                f"not moved: {S.reason_words(reason)}")
        if reason == "no_room" and readings is not None:
            def pct(reading, key_):
                value = launch_accounts._num((reading or {}).get(key_))
                return "?" if value is None else str(int(round(value)))
            seen_ids: set = set()
            parts = []
            candidates = [launch_accounts.main_account()] + list(ready or [])
            for cand in candidates:
                cid = str(cand.get("id") or "")
                if cid in seen_ids or cid == acct:
                    continue
                seen_ids.add(cid)
                reading = readings.get(cid)
                parts.append(
                    f"{cand.get('label') or launch_accounts.MAIN_LABEL} "
                    f"{pct(reading, 'five_hour_pct')}% of five hours, "
                    f"{pct(reading, 'seven_day_pct')}% of seven days")
            if parts:
                text += " (" + "; ".join(parts) + ")"
        logger.info("%s", text)

    # --- perform (loop) ----------------------------------------------------

    async def _flush_account_handoffs(self) -> None:
        """Act on what the snapshot decided. The ask goes into the session's
        steering lane (kill-line first, journalled); a launch is one detached
        task per episode, tracked so a second flush never doubles it."""
        queue = self._handoff_queue_list()
        if not queue:
            return
        pending, self.__dict__["_handoff_queue"] = list(queue), []
        policy = self._handoff_policy()
        tasks = self.__dict__.setdefault("_handoff_tasks", {})
        for verdict, sid, ep in pending:
            if verdict == account_handoff.ASK:
                future = self._steer_nowait(
                    "account_handoff", sid,
                    lambda sid=sid, ep=ep: self._handoff_ask_now(sid, ep))
                if future is None and not policy.unask(sid):
                    policy.fail(sid, "timed_out")
                    self._handoff_log_failed(ep, "timed_out", "asked")
                continue
            if sid in tasks and not tasks[sid].done():
                continue
            tasks[sid] = asyncio.ensure_future(self._handoff_run(ep))

    async def _handoff_ask_now(self, sid: str, ep) -> tuple:
        """The one line asking the old session for its brief, typed in its
        steering lane at its turn. Re-checks that no permission prompt or
        question owns the input line (`sendText` ends in a newline a dialog
        would read as confirm), journals before the keys. A move before the
        limit whose ask was not typed rests again: composing a brief for it
        later would close a terminal holding the person's unsent words."""
        def untyped(words: str) -> tuple:
            self._handoff_policy().unask(sid)
            return False, words

        st = self._session_states.get(sid) or {}
        pid = self._ensure_session_pid(sid, st) or self._roster_pid(sid)
        if not pid:
            return untyped("no terminal to type into")
        reason, _card = await self._handoff_card_check(ep)
        if reason:
            # A refused ask alone would be composed and launched later, so the
            # episode ends here; one the tick already ended is left alone.
            policy = self._handoff_policy()
            if (policy.episode(sid) is ep
                    and ep.state == account_handoff.ASKED):
                policy.fail(sid, reason)
                self._handoff_log_failed(ep, reason, "asked")
                try:
                    self._schedule_agents_push()
                except Exception:
                    logger.debug("hand-off push failed", exc_info=True)
            return False, ("the card is already finished"
                           if reason == "card_done" else "the card moved")
        if sid in self._prompts_by_session() or self._pending_questions.get(sid):
            return untyped("the session is waiting on a person")
        if not await self._input_line_ready(sid):
            # A refused ask left `ASKED` would be composed and launched later,
            # closing the tab with the draft in it: the episode waits instead.
            # The pause supplies the quiet wait, the tries and the end.
            policy = self._handoff_policy()
            # A move before the limit rests again, no try spent (`unask`).
            if (not policy.unask(sid) and policy.episode(sid) is ep
                    and ep.state == account_handoff.ASKED):
                if not policy.pause(sid, time.time(),
                                    self._handoff_submits(sid)):
                    if ep.state == account_handoff.GAVE_UP:
                        self._handoff_log_failed(ep, ep.fail_reason, "asked")
            return False, session_io.PTY_DRAFT_REFUSAL
        intent = await self._handoff_journal(ep, "ask", {"session_id": sid})
        try:
            self._chief_collect_before_move(sid)
        except Exception:
            logger.warning("could not take a report before the ask",
                           exc_info=True)
        self._lead_own_typed(sid)
        with steering.composing():
            result = await session_io.send_text(
                pid, "", _KILL_LINE + account_handoff.ask_text())
        ok = bool(result and result.get("sent"))
        if not ok:
            self._lead_own_untyped(sid)
        await self._journal_result(intent, "sent" if ok else "not_landed")
        if ok:
            self._chief_allow_own_prompt(sid)
            logger.info("Hand-off: asked %s for a brief", sid[:12])
            return True, ""
        logger.info("Hand-off: the ask to %s did not land", sid[:12])
        return untyped("did not land")

    async def _handoff_run(self, ep) -> None:
        """One episode's launch, bind and close, to its end."""
        policy = self._handoff_policy()
        S = account_handoff
        try:
            ok, reason = await self._handoff_execute(ep)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Hand-off of %s failed", ep.sid[:12], exc_info=True)
            ok, reason = False, "launch_refused"
        finally:
            self._handoff_launch_map().pop(ep.new_sid, None)
        duration = max(0.0, time.time() - (ep.started_at or ep.opened_at))
        if ok:
            policy.note_done(ep.sid)
            self._handoff_took()[ep.new_sid] = S.line(
                "took_over", from_label=ep.from_label,
                trigger=("local" if ep.mode == "local" else ep.mode),
                pct=ep.pct, to_label=ep.to_label, window=ep.window,
                local=(ep.mode == "local"),
                router=(ep.mode == "local" and str(ep.to_id or "").startswith(
                    dispatch.ROUTER_PREFIX)))
            if ep.mode == "local":
                self._log_event(
                    "session_switched_local", session_id=ep.sid,
                    detail={"kind": ep.kind, "status": "composed_brief",
                            "duration_seconds": int(duration),
                            "backend": self._switch_backend(ep)})
            else:
                self._log_event(
                    "session_handed_off", session_id=ep.sid,
                    detail=self._handoff_detail(ep, {
                        "kind": ep.kind, "mode": ep.mode,
                        "status": "own_brief" if ep.own_brief else "composed_brief",
                        "duration_seconds": int(duration),
                        "tries": ep.tries}))
                if ep.mode == S.APPROACHING:
                    self._handoff_log_early(ep, "moved")
        elif (reason in ("person_typed", "turn_running")
              and ep.state == S.LAUNCHING and ep.mode != "local"
              and policy.pause(ep.sid, time.time(),
                               self._handoff_submits(ep.sid), reason=reason)):
            # Before the bind a person typing, or the agent working again, is
            # "not now": the new pane is already closed, so wait for quiet and
            # try again.
            logger.info("Hand-off of %s paused: try %d of %d",
                        ep.sid[:12], ep.tries, S.MAX_TRIES)
        elif (reason == "launch_refused" and ep.refusal
              and ep.mode != "local" and ep.state == S.LAUNCHING
              and dispatch.is_transient(ep.refusal)):
            # Dark Army was busy starting something else: wait and try again.
            tries = ep.tries
            if policy.retry_later(ep.sid, time.time()):
                self._handoff_log_refusal(
                    ep, f"retrying in {int(S.BUSY_RETRY_SECONDS)}s "
                        f"(try {tries + 1} of {S.MAX_TRIES})")
            else:
                self._handoff_log_refusal(
                    ep, f"giving up after try {tries} of {S.MAX_TRIES}")
                self._handoff_log_failed(ep, "launch_refused", "spawn")
        else:
            if reason == "launch_refused" and ep.refusal:
                self._handoff_log_refusal(ep, "not retried")
            policy.fail(ep.sid, reason)
            self._handoff_log_failed(ep, reason, ep.stage or "spawn")
        try:
            self._notify_activity()
            self._schedule_agents_push()
        except Exception:
            logger.debug("hand-off push failed", exc_info=True)

    @staticmethod
    def _switch_backend(ep) -> str:
        return ("router" if str(ep.to_id or "").startswith(
            dispatch.ROUTER_PREFIX) else "ollama")

    @staticmethod
    def _handoff_detail(ep, detail: dict) -> dict:
        """The diary detail, plus how many busy launches it waited out (only
        when there were any)."""
        if ep.busy_retries > 0:
            detail["busy_retries"] = ep.busy_retries
        return detail

    @staticmethod
    def _handoff_log_refusal(ep, outcome: str) -> None:
        """One log line for a refused spawn: Dark Army's own sentence and
        whether the hand-off tries again."""
        logger.info('Hand-off of %s (%s, %s) refused at spawn: "%s"; %s',
                    ep.sid[:12], ep.kind, ep.mode, ep.refusal[:120], outcome)

    def _handoff_log_failed(self, ep, reason: str, step: str) -> None:
        """The one `session_handoff_failed` line: why, after how many tries
        and at which step (`armed|asked|paused|spawn|report|bind|close`)."""
        if ep.mode == "local":
            self._log_event(
                "session_switch_local_failed", session_id=ep.sid,
                detail={"kind": ep.kind, "reason": reason, "step": step,
                        "backend": self._switch_backend(ep)})
            return
        self._log_event(
            "session_handoff_failed", session_id=ep.sid,
            detail=self._handoff_detail(ep, {
                "kind": ep.kind, "mode": ep.mode, "reason": reason,
                "tries": ep.tries, "step": step}))
        if ep.mode == account_handoff.APPROACHING:
            self._handoff_log_early(ep, "failed", reason)

    def _handoff_log_early(self, ep, outcome: str, reason: str = "") -> None:
        """The one `session_moved_early` line: how a move before the limit
        ended."""
        self._log_event(
            "session_moved_early", session_id=ep.sid,
            detail={"kind": self._handoff_role(ep.kind, ep.lineage),
                    "outcome": outcome, "window": ep.window,
                    "margin": int(ep.margin), "tries": ep.tries,
                    **({"reason": reason} if reason else {})})

    async def _handoff_execute(self, ep) -> tuple:
        """`(ok, reason)`. Rebind first, close second: closed first, the
        card's liveness would end it and the new session would bind to
        nothing; closed as a person, the card would be finished."""
        S = account_handoff
        loop = asyncio.get_running_loop()
        policy = self._handoff_policy()
        # Only this try's own refusal may read as busy: a try that raises
        # before its spawn must not inherit the last try's sentence.
        ep.refusal = ""
        reason, card = await self._handoff_card_check(ep)
        if reason:
            ep.stage = "spawn"
            return False, reason
        brief, brief_path = await loop.run_in_executor(
            None, self._handoff_write_brief, ep, card)
        ep.phase = "starting"
        ep.stage = "spawn"
        new_sid = str(uuid.uuid4())
        async with self._dispatch_lock:
            ok, reason, spawned = await self._handoff_launch(
                ep, new_sid, card, brief, brief_path)
            if not ok:
                return False, reason
        new_sid = str(spawned.get("sid") or new_sid)
        ep.new_sid = new_sid
        new_handle = spawned.get("handle", "")
        # c. wait for the new session to report in.
        ep.stage = "report"
        deadline = time.time() + S.NEW_SESSION_TIMEOUT_SECONDS
        while new_sid not in self._session_states:
            if time.time() >= deadline:
                await self._handoff_close_new(new_handle, new_sid)
                return False, "new_session_silent"
            await asyncio.sleep(0.5)
        refused = self._handoff_consent(ep)
        if refused:
            await self._handoff_close_new(new_handle, new_sid)
            return False, refused
        policy.note_bound(ep.sid, time.time())
        # d. bind.
        ep.stage = "bind"
        ok, reason = await self._handoff_bind(ep, card, spawned)
        if not ok:
            await self._handoff_close_new(new_handle, new_sid)
            return False, reason
        # e. close the old terminal, by identity — unless the person has
        # since stepped in; then both stay and the person closes one.
        ep.stage = "close"
        refused = self._handoff_consent(ep)
        if refused:
            return False, refused
        return await self._handoff_close(ep)

    def _handoff_write_brief(self, ep, card) -> tuple:
        """`(brief, path)`: the old session's own brief when it wrote one,
        else one composed from the card, its plan and the end of the
        conversation. Written 0600 under `HANDOFFS_DIR` (executor)."""
        S = account_handoff
        brief = ep.own_brief
        if not brief:
            st = self._session_states.get(ep.sid) or {}
            path = str(st.get("transcript_path") or "")
            closing = ss.closing_words(path) if path else ""
            brief = S.compose_brief(
                card=card, plan_path=str((card or {}).get("plan_path") or ""),
                closing_words=closing,
                recent_texts=_recent_assistant_texts(path, S.RECENT_TEXTS),
                branch=str((card or {}).get("worktree_branch") or ""),
                from_label=ep.from_label, trigger=ep.mode)
        directory = Path(paths.HANDOFFS_DIR)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
        # One file per try: a retry after a refusal must not meet the first
        # try's file under O_EXCL.
        stem = ep.episode_id or secrets.token_hex(6)
        if ep.tries > 1:
            stem = f"{stem}-{ep.tries}"
        target = directory / f"{stem}.md"
        # Never through a link and never over a file that is there.
        fd = os.open(str(target),
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(brief)
        self._prune_handoff_briefs(directory)
        return brief, str(target)

    @staticmethod
    def _prune_handoff_briefs(directory: Path) -> None:
        """Keep the newest `KEEP_BRIEFS`, none older than a week."""
        try:
            files = sorted(
                (p for p in directory.glob("*.md") if p.is_file()),
                key=lambda p: p.stat().st_mtime, reverse=True)
            cutoff = time.time() - KEEP_BRIEF_SECONDS
            for index, file in enumerate(files):
                if index >= KEEP_BRIEFS or file.stat().st_mtime < cutoff:
                    file.unlink()
        except OSError:
            logger.debug("could not prune hand-off briefs", exc_info=True)

    async def _handoff_launch(self, ep, new_sid, card, brief, brief_path):
        """Under `_dispatch_lock`: re-run the guards, build the argv the way
        the original launch was built, and spawn. `(ok, reason, spawned)`."""
        S = account_handoff
        # The instant before the spawn: the card may have been finished while
        # the brief was written or the lock was waited for. Read first, so this
        # read adds no wait after the guards; Done outranks them, because
        # closing a finished card's terminal would read `not_hosted`.
        card_refused, _fresh = await self._handoff_card_check(ep)
        if card_refused == "card_done":
            return False, card_refused, None
        now = time.time()
        policy = self._handoff_policy()
        local = ep.mode == "local"
        ep.refusal = ""
        ok, reason = S.launch_guard(
            dispatch_enabled=bool(self.board_dispatch_enabled),
            hosted=bool(self._pty.get(ep.handle) is not None),
            provider="claude", kind=ep.kind,
            in_flight_handoffs=max(0, policy.in_flight() - 1),
            # The lineage cooldown stops the daemon bouncing a lineage on its
            # own; a person's press is not that.
            lineage_last=(None if local else policy.lineage_last(ep.lineage)),
            now=now)
        if not ok:
            return False, reason, None
        refused = self._handoff_consent(ep)
        if refused:
            return False, refused, None
        if card_refused:
            return False, card_refused, None
        account = None
        router = local and str(ep.to_id or "").startswith(
            dispatch.ROUTER_PREFIX)
        if local:
            if router:
                if ep.to_label not in self._router_choices_if_answering():
                    return False, "local_down", None
            elif ep.to_label not in self._local_tags():
                return False, "local_down", None
            prompt = S.handoff_prompt(
                brief, from_label=ep.from_label, to_label=ep.to_label,
                brief_path=brief_path, local_tag=ep.to_label, router=router)
        else:
            readings = self.launch_account_readings(now)
            five = float(self.launch_account_five_hour_percent)
            seven = float(self.launch_account_seven_day_percent)
            early = ep.mode == S.APPROACHING
            if early:
                marks = S.early_marks(five, seven)
                if not S.early_trigger(readings.get(ep.from_id), *marks, now):
                    return False, "not_needed", None
                account, margin = self._handoff_roomiest(
                    ep.from_id, ep.lineage, readings, marks, now, policy)
                if account is not None:
                    ep.margin = margin
            else:
                account, _why = S.target(
                    ep.from_id, self._launch_accounts_ready(readings),
                    readings, choice=self.launch_account_choice,
                    five=five, seven=seven, trigger=ep.mode, now=now)
            if account is None:
                return False, "no_room", None
            ep.to_id = str(account.get("id") or "")
            ep.to_label = str(account.get("label") or launch_accounts.MAIN_LABEL)
            prompt = S.handoff_prompt(
                brief, from_label=ep.from_label, to_label=ep.to_label,
                brief_path=brief_path, early=early)
        if str((card or {}).get("kind") or "") == goals.KIND_GOAL:
            # A pilot's successor opens on its charter, as START opened the
            # first one, so the autopilot skill loads before the brief.
            prompt = goals.pilot_prompt(card) + "\n\n" + prompt
        old_term = self._pty.get(ep.handle)
        intent = await self._handoff_journal(
            ep, "spawn",
            {"session_id": ep.sid, "kind": ep.kind,
             "to": "local" if local else ep.to_id})
        launches = self._handoff_launch_map()
        launches[new_sid] = ep
        try:
            if ep.kind in ("mission", "mission_tab"):
                spawned = await self._handoff_spawn_mission(
                    ep, new_sid, account, prompt)
            else:
                spawned = await self._handoff_spawn_run(
                    ep, new_sid, card, account, prompt,
                    str(getattr(old_term, "name", "") or "agent"),
                    off_claude=(ep.to_id if local else ""))
        except Exception:
            launches.pop(new_sid, None)
            await self._journal_result(intent, "refused", "raised")
            raise
        if isinstance(spawned, str):
            launches.pop(new_sid, None)
            # The whole sentence is kept for the busy test (`is_transient`
            # compares it exactly); only the journal is clipped.
            ep.refusal = spawned
            await self._journal_result(intent, "refused", spawned[:80])
            return False, "launch_refused", None
        await self._journal_result(intent, "spawned")
        ep.phase = "starting"
        return True, "", spawned

    async def _handoff_spawn_mission(self, ep, new_sid, account, prompt):
        """Lead Agents (main or a tab): `_spawn_mission_terminal` with an
        explicit account and the hand-off prompt. Returns the spawned dict or
        a refusal string."""
        refusal = dispatch.prompt_refusal("claude", prompt)
        if refusal:
            return refusal
        # The Chief Agent's tab is continued as himself: his brief and grant, not Lead
        # Agents' (`chief.py`).
        entry = self._handoff_tab_entry(ep.kind, ep.lineage)
        is_chief = self._handoff_is_chief(ep.kind, ep.lineage)
        is_delivery = bool(entry.get("delivery"))
        is_scout = bool(entry.get("scout"))
        ok, detail, spawned = await self._spawn_mission_terminal(
            account=account, reason="hand-off", prompt=prompt,
            chief=is_chief, **({"delivery": True} if is_delivery else
                               {"scout": True} if is_scout else {}))
        if not ok:
            return str(detail or "refused")
        handle, canonical, _label, digest, minted = spawned
        # The mission id was minted inside; the episode tracks that one.
        self._handoff_launch_map().pop(new_sid, None)
        ep.new_sid = minted
        self._handoff_launch_map()[minted] = ep
        return {"handle": handle, "root": canonical, "sid": minted,
                "brief_digest": digest,
                "rules_digest": self._rules_digest_for(
                    "chief" if is_chief else "delivery" if is_delivery
                    else "scout" if is_scout
                    else "lead", digest, canonical)}

    def _handoff_observed_model(self, sid: str) -> str:
        """The model the old session was last observed on (`stats.model` of its
        row in the agents snapshot), `""` when none is known."""
        snapshot = getattr(self, "_agents_snapshot_cache", None)
        if not isinstance(snapshot, dict):
            return ""
        for rows in snapshot.values():
            for row in rows if isinstance(rows, list) else ():
                if isinstance(row, dict) and row.get("session_id") == sid:
                    stats = row.get("stats")
                    if isinstance(stats, dict):
                        return str(stats.get("model") or "")
        return ""

    async def _handoff_spawn_run(self, ep, new_sid, card, account, prompt,
                                 pane_name, off_claude: str = ""):
        """A card run or an ad-hoc terminal in the old session's own folder."""
        loop = asyncio.get_running_loop()
        refusal = dispatch.prompt_refusal("claude", prompt)
        if refusal:
            return refusal
        state = self._session_states.get(ep.sid) or {}
        cwd = str(state.get("cwd") or "")
        if ep.kind == "card":
            root = str((card or {}).get("root") or "")
            expected = str((card or {}).get("worktree_path") or "") or root
            project = str((card or {}).get("project") or "")
        else:
            root = cwd
            expected = cwd
            project = ""
        if not root or not cwd:
            return "the folder is not known"
        norm_cwd = await loop.run_in_executor(None, dispatch.normalise_root, cwd)
        norm_expected = await loop.run_in_executor(
            None, dispatch.normalise_root, expected)
        if norm_cwd != norm_expected:
            return "the session is not in the card's folder"
        enrolled = await loop.run_in_executor(None, enrollment.enrolled_roots)
        roots = {dispatch.normalise_root(r) for r in enrolled if r}
        roots.discard("")
        canonical_root = await loop.run_in_executor(
            None, dispatch.normalise_root, root)
        if not project:
            project = await loop.run_in_executor(
                None, enrollment.enrolled_label, canonical_root)
        all_cards = await self._board_call("cards") or []
        ok, detail = dispatch.adhoc_guard(
            root=canonical_root, project=project, roots=roots,
            in_flight=self._launch_inflight(all_cards), tool="claude",
            now=time.time())
        if not ok:
            return str(detail)
        executable = await loop.run_in_executor(
            None, dispatch.resolve_executable, "claude")
        if not executable:
            return dispatch.not_installed("claude")
        router_name = dispatch.router_name(off_claude)
        local_tag = dispatch.local_tag(off_claude)
        hand_plan: dict = {}
        if (local_tag or router_name) and card is not None:
            argv = dispatch.argv_for(
                "claude", executable, prompt, model=off_claude)
        elif router_name:
            argv = [executable, "--model", router_name, prompt]
        elif local_tag:
            argv = [executable, "--model", local_tag, prompt]
        elif card is not None:
            # The hand-off continues the role it continues: the old session's
            # own launch plan, else its origin stamp, else the builder.
            old_plan = state.get("launch_plan") or {}
            hand_slot = str(old_plan.get("slot") or "")
            if hand_slot not in agent_models.SLOTS:
                hand_slot = agent_models.role_for_origin(
                    origin.parse(str(state.get("origin") or "")).get("by"),
                    False)
            if hand_slot in ("", "chief", "lead"):
                hand_slot = "main"
            model, effort, fallback, hand_picked = self._role_launch(
                card.get("root"), "claude", hand_slot, card=card)
            if model not in dispatch.MODELS.get("claude", ()):
                model, fallback = "", ""
            argv = dispatch.with_fallback(dispatch.argv_for(
                "claude", executable, prompt, model=model, effort=effort),
                fallback)
            hand_plan = {"slot": hand_slot, "model": model, "effort": effort,
                         "fallback": fallback, "picked": hand_picked}
        else:
            # An ad-hoc terminal has no role: it continues the model the old
            # session was observed on, when that is one Dark Army offers.
            seen = self._handoff_observed_model(ep.sid)
            if seen and seen in dispatch.MODELS.get("claude", ()):
                argv = [executable, "--model", seen, prompt]
            else:
                argv = dispatch.adhoc_argv("claude", executable) + [prompt]
        argv = dispatch.handoff_argv(argv, new_sid)
        # A card's session is named for the Claude app as its tab is
        # (`hand_plan` is set only for a card on a Claude account).
        if hand_plan:
            argv = dispatch.with_session_name("claude", argv, pane_name)
        if router_name:
            argv, _label = await self._account_wrap(
                "claude", argv, router=router_name)
            self._router_launch_started("switch", router_name, sid=new_sid)
        elif local_tag:
            # No account: `_account_wrap` leads the argv with the local env
            # and adds no `CLAUDE_CONFIG_DIR` and no Remote Control.
            argv, _label = await self._account_wrap(
                "claude", argv, local=local_tag)
        else:
            argv, _label = await self._wrap_on_account(
                argv, account, "hand-off")
        account_file = trust_marks.account_config_path(
            dispatch.argv_config_dir(argv))
        folder = norm_cwd
        if enrollment.root_enrolled(folder):
            if account_file is None:
                await loop.run_in_executor(
                    None, trust_marks.trust_enrolled, folder, canonical_root)
            else:
                await loop.run_in_executor(
                    None, functools.partial(
                        trust_marks.trust_enrolled, folder, canonical_root,
                        config_path=account_file))
        stamp = (origin.stamp("card-start", str(card.get("id") or ""), "")
                 if ep.kind == "card" else origin.stamp("adhoc"))
        if ep.kind == "card" and card is not None and hand_plan:
            self._note_launch_plan(
                stamp, slot=hand_plan["slot"], model=hand_plan["model"],
                effort=hand_plan["effort"], fallback=hand_plan["fallback"],
                picked=hand_plan["picked"], launch_name=pane_name)
        where = {"cwd": cwd} if cwd and cwd != root else {}
        spawned, detail, pid = await dispatch.spawn_local(
            root, argv, pane_name, stamp=stamp, **where)
        if not spawned:
            return str(detail or "refused")
        handle = self._pty.owns(pid) or ""
        self._adhoc_launches[secrets.token_hex(4)] = {
            "project": project, "root": canonical_root, "handle": handle,
            "at": time.time()}
        return {"handle": handle, "root": canonical_root, "sid": new_sid}

    async def _handoff_close_new(self, handle: str, sid: str) -> None:
        """Close the pane this episode opened, by its own recorded handle and
        only while it still wears the minted session (or none yet)."""
        term = self._pty.get(handle) if handle else None
        if term is None or term.exited:
            return
        if str(term.session_id or "") not in ("", sid):
            return
        try:
            await self._pty.close(handle)
        except Exception:
            logger.warning("could not close the unused hand-off pane",
                           exc_info=True)

    async def _handoff_bind(self, ep, card, spawned) -> tuple:
        """Move the run to the new session: the card's link, or Lead
        Agents' record. `(ok, reason)`."""
        loop = asyncio.get_running_loop()
        new_sid = ep.new_sid
        if ep.kind == "card":
            result = await self._board_call(
                "hand_over_run", str(card.get("id") or ""), ep.sid, new_sid,
                "" if ep.mode == "local" else ep.to_label)
            if not result or result[0] is None:
                reason, _card = await self._handoff_card_check(ep)
                return False, reason or "bind_refused"
            # The run ledger counts cost and attempts by session: the
            # successor is recorded as an implementation run beside the old
            # session's rows, so the card's figures keep both halves.
            try:
                await loop.run_in_executor(
                    None, functools.partial(
                        self._record_outcome_binding, result[0], new_sid,
                        "implementation", late=False))
            except Exception:
                logger.debug("hand-off outcome binding failed", exc_info=True)
            try:
                await self._publish_board()
            except Exception:
                logger.debug("hand-off board publish failed", exc_info=True)
            return True, ""
        if ep.kind == "mission":
            self._permission_move(
                "main", str((self._mission or {}).get("handle") or ""),
                str(spawned.get("handle") or ""), new_sid, carries=True)
            self._mission = {**dict(self._mission or {}),
                             "handle": spawned.get("handle", ""),
                             "session_id": new_sid,
                             "brief_digest": spawned.get("brief_digest", ""),
                             "rules_digest": spawned.get("rules_digest", "")}
        elif ep.kind == "mission_tab":
            tab_id = ep.lineage.split(":", 1)[1]
            self._permission_move(
                tab_id, self._delegate_tab_handle(tab_id),
                str(spawned.get("handle") or ""), new_sid, carries=True)
            self._set_mission_extras([
                {**e, "handle": spawned.get("handle", ""),
                 "session_id": new_sid,
                 "rules_digest": spawned.get("rules_digest", "")} if e.get("id") == tab_id else e
                for e in self._mission_extras()])
        if ep.kind in ("mission", "mission_tab"):
            # Before any await: a briefing pass must not meet the new session
            # with the old one's state.
            self._chief_follow_successor(ep.sid, new_sid)
            self._handoff_carry_face(ep.sid, new_sid)
            await loop.run_in_executor(None, self._save_mission)
        return True, ""

    async def _handoff_close(self, ep) -> tuple:
        """Close the old terminal, but only if it is still the one this
        episode recorded: same handle, not exited, same pid — checked again
        before every attempt."""
        term = self._handoff_old_terminal(ep)
        if term is None:
            logger.info("Hand-off of %s: the old terminal is no longer the "
                        "one recorded; left open", ep.sid[:12])
            return False, "identity_changed"
        handle = term.handle
        intent = await self._handoff_journal(
            ep, "close", {"session_id": ep.sid})
        if ep.kind in ("mission", "mission_tab"):
            if not self._is_mission_terminal(term):
                await self._journal_result(intent, "refused", "identity")
                return False, "identity_changed"
            closed = await self._pty.close(handle)
            if closed:
                if ep.sid in self._session_states:
                    self._forget_session(ep.sid, reason="closed")
            await self._journal_result(intent, "closed" if closed else "failed")
            return (True, "") if closed else (False, "identity_changed")
        # By identity again, never as a person: no card is finished.
        ok, _detail = await self.close_session_terminal(
            ep.sid, check_stopped=False)
        if not ok:
            # A permission prompt owns it: once more shortly, then leave it,
            # never forcing — and only if nothing changed meanwhile.
            await asyncio.sleep(2.0)
            if (self._handoff_old_terminal(ep) is None
                    or self._handoff_consent(ep)):
                await self._journal_result(intent, "refused")
                return False, "identity_changed"
            ok, _detail = await self.close_session_terminal(
                ep.sid, check_stopped=False)
        await self._journal_result(intent, "closed" if ok else "refused")
        return (True, "") if ok else (False, "identity_changed")

    # --- by hand -----------------------------------------------------------

    async def account_handoff_now(self) -> tuple:
        """"Hand off running sessions now": mark every live, Dark-Army-hosted
        Claude session that has another account with room for a hand-off the
        next tick. `(ok, words)`. Loop."""
        S = account_handoff
        if not (self.account_handoff_enabled and self.launch_accounts_enabled):
            return False, "Turn on hand-off first"
        now = time.time()
        readings = self.launch_account_readings(now)
        ready = self._launch_accounts_ready(readings)
        policy = self._handoff_policy()
        marked = 0
        label = ""
        hosted = 0
        for sid in list(self._session_states):
            if (self._session_provider(sid) or "claude") != "claude":
                continue
            handle = self._pty.for_session(sid)
            term = self._pty.get(handle) if handle else None
            if term is None or term.exited:
                continue
            kind, _lineage, _card = self._handoff_kind_of(sid)
            # A press outranks a move before the limit that has not begun.
            policy.drop(sid)
            if not kind or policy.seen(sid):
                continue
            hosted += 1
            acct = self._session_account(sid)
            if acct == launch_accounts.OTHER_ID:
                continue
            account, _why = S.target(
                acct, ready, readings, choice=self.launch_account_choice,
                five=float(self.launch_account_five_hour_percent),
                seven=float(self.launch_account_seven_day_percent),
                trigger="manual", now=now)
            if account is None:
                continue
            self._handoff_manual_set().add(sid)
            marked += 1
            label = label or str(account.get("label") or "Main")
        if not marked:
            return False, ("No account has room" if hosted
                           else "No running session to hand off")
        return True, (f"Handing off {marked} session"
                      f"{'s' if marked != 1 else ''} to {label}")
