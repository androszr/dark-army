# host/tests/test_event_log.py
"""The daemon's diary (`event_log.py`): the store and the sentence.

Seam: `EventLog(path=tmp_path / "log.jsonl")`. The sentence is composed in
exactly one place, so every `KINDS` member gets one exact-string case here and
nowhere else needs to spell one.
"""

from __future__ import annotations

import json
import os
import time

import pytest

from dark_army_daemon import event_log
from dark_army_daemon.event_log import (
    EventLog, FORBIDDEN_KEYS, KINDS, MAX_ENTRIES, PRUNE_SLACK, PUBLISHED_KEYS,
    RETENTION_SECONDS, sentence,
)


#: A base every literal `ts` here is offset from; a day-old literal is pruned.
_NOW = time.time() - 60


def _log(tmp_path) -> EventLog:
    log = EventLog(path=tmp_path / "log.jsonl")
    log.open()
    return log


# ── the sentence, one per kind ────────────────────────────────────────────────

def test_every_kind_has_a_sentence_case_here():
    covered = {
        "session_start", "session_end", "session_error", "permission_ask",
        "permission_resolved", "card_dispatched", "card_done", "card_manual",
        "card_manual_outcome", "card_decision", "card_decision_answered", "card_decisions", "card_decision_reopened",
        "card_reopened",
        "card_dispatch_failed", "card_plan_attached", "card_plan_approved",
        "card_no_work", "card_split", "card_work_recorded", "access_burst",
        "card_merged",
        "card_merge_blocked", "card_merge_check", "card_review_verdict",
        "card_cleanup_filed",
        "card_cleanup_skipped", "card_cleanup_failed", "action_interrupted",
        "merge_body_scrubbed",
        "steer_not_delivered", "steer_replayed", "autopilot_pilot_swapped",
        "steer_cancelled", "steer_resent",
        "autopilot_merge_refused", "autopilot_merge_started",
        "autopilot_card_superseded", "autopilot_pilot_woken",
        "card_scouting_cleared",
        "autopilot_route_filed",
        "session_handed_off", "session_handoff_failed", "session_moved_early",
        "session_switched_local", "session_switch_local_failed",
        "analytics_review", "analytics_proposal", "papercut_report",
        "card_diff_notes", "card_seeded", "card_taste_canvas",
        "card_partner_switched", "card_partner_handoffs",
        "merge_trip", "merge_trip_resumed", "merge_trip_healed", "branch_merge_all", "board_tidy",
            "queue_rescored",
        "goal_thread_post", "goal_thread_refused", "goal_thread_wake",
        "loop_renewed", "loop_lapsed", "loop_reading", "loop_card_refused",
        "local_run_ended", "local_launch_refused", "local_speed_tested",
        "model_router_changed", "router_launch_started",
        "router_launch_refused", "local_split_changed",
        "chief_briefing_sent", "chief_card_started", "chief_card_reviewed",
        "chief_card_done", "chief_delegated", "handoff_action",
            "chief_card_cancelled",
            "chief_waits_changed",
        "mission_tab_opened", "app_rebuilt", "fast_track_asked",
        "terminal_host_stopped",
    }
    assert covered == set(KINDS)
    for kind in KINDS:
        assert sentence(kind, nickname="Vex", title="t", project="bob",
                        tool="Bash", outcome="allow") != ""


def test_a_cleared_scouting_says_where_its_ideas_are():
    # Its event is sent by the pass itself, never a second time from here.
    from dark_army_daemon import analytics
    assert analytics.event_from_diary("card_scouting_cleared", {}) is None
    assert sentence("card_scouting_cleared", title="Scout example.com") == (
        "Cleared the finished scouting Scout example.com; its ideas are on "
        "the Scouting page")


def test_the_chief_agents_kinds_are_recorded_with_plain_sentences(tmp_path):
    assert sentence("chief_briefing_sent", count=3) == \
        "The Chief Agent was briefed on 3 changes"
    assert sentence("chief_card_done", title="Lamps",
                    detail={"manual_check": True}).endswith(
        "hand-off, with a check left for you")
    assert sentence("chief_delegated", detail={"kind": "support"}) == \
        "The Chief Agent handed work to Support Agents"
    assert "refused" in sentence("handoff_action", title="T",
                                 detail={"action": "remove", "ok": False})
    log = _log(tmp_path)
    for kind in ("chief_briefing_sent", "chief_delegated", "mission_tab_opened"):
        assert log.append(kind, detail={"kind": "mission", "count": 1})
    # The person's quoted word stays in the file and reaches no reader.
    entry = log.append("handoff_action", title="T", detail={
        "action": "deploy", "ok": True, "persons_word": "ship it"})
    assert entry and "persons_word" not in entry["detail"]
    assert all("persons_word" not in r["detail"] for r in log.recent())
    assert "ship it" not in sentence("handoff_action", detail={
        "action": "deploy", "ok": True, "persons_word": "ship it"})
    assert "ship it" in (tmp_path / "log.jsonl").read_text()
    # Its event is sent by the verb itself, never a second time from here.
    from dark_army_daemon import analytics
    assert analytics.event_from_diary("handoff_action", {"detail": {
        "action": "deploy", "ok": True}}) is None


@pytest.mark.parametrize("by,ok,words", [
    ("chief", True, "The Chief Agent's message on T was sent"),
    ("chief", False, "The Chief Agent's message on T was refused"),
    ("lead", True,
     "Lead Agents pressed message on T on the Chief Agent's hand-off"),
    ("lead", False, "Lead Agents' message on T was refused")])
def test_the_message_line_says_who_pressed(by, ok, words):
    assert sentence("handoff_action", title="T", detail={
        "action": "message", "ok": ok, "by": by}) == words


def test_the_loop_sentences_say_what_happened_and_hold_no_path():
    assert sentence("loop_renewed", title="Loop: events") == \
        "You kept Loop: events going for a week"
    assert sentence("loop_lapsed", title="Loop: events", count=2) == \
        "Loop: events paused: its week ran out with 2 open cards"
    assert sentence("loop_lapsed", title="L", count=1).endswith("1 open card")
    assert sentence("loop_reading", title="L", count=4) == \
        "L took today's reading: 4"
    for reason in ("lapsed", "cap", "week_cap", "no_reading", "in_line",
                   "duplicate", "other"):
        text = sentence("loop_card_refused", title="L", reason=reason,
                        path="/Users/someone/proj")
        assert text.startswith("L was refused a card: ")
        assert "/" not in text and "someone" not in text


def test_the_route_sentences_name_the_goal_and_a_count_only():
    assert sentence("autopilot_pilot_woken", title="Goal: X", project="p",
                    detail={"kind": "stopped", "mode": "route"}) \
        == "Autopilot woke the pilot of Goal: X"
    assert sentence("autopilot_route_filed", title="Goal: X",
                    detail={"status": "filed", "count": 5, "removed": 1}) \
        == "The pilot of Goal: X filed a route of 5 steps"
    assert sentence("autopilot_route_filed", title="Goal: X",
                    detail={"status": "refused_cycle", "count": 0}) \
        == "The pilot of Goal: X was refused a route"


def test_merge_trip_sentences_name_the_project_and_counts_only():
    assert sentence("merge_trip", project="demo", title="Secret title",
                    detail={"count": 3, "state": "conflict"}) \
        == "Automatic starts in demo paused: 3 of the last 5 merges stopped"
    assert sentence("merge_trip_resumed", project="demo",
                    detail={"duration_seconds": 90, "count": 2}) \
        == "Automatic starts in demo resumed"
    assert sentence("merge_trip_healed", project="demo",
                    detail={"duration_seconds": 90, "count": 2}) \
        == ("Automatic starts in demo resumed by themselves: the stopped "
            "cards have merged")
    assert "Secret" not in sentence("merge_trip", project="demo",
                                    title="Secret title",
                                    detail={"count": 4})


def test_card_taste_canvas():
    assert sentence("card_taste_canvas", nickname="Vex", project="demo",
                    detail={"status": "new", "count": 1}) \
        == "Vex made a taste canvas in demo"
    assert sentence("card_taste_canvas", nickname="Vex",
                    detail={"status": "updated", "count": 2}) \
        == "Vex updated the taste canvas"


def test_action_interrupted():
    assert sentence("action_interrupted", nickname="Vex",
                    detail={"kind": "stop_session", "step": "terminate"}) \
        == "Vex: stopping a session interrupted by a Dark Army restart"
    assert sentence("action_interrupted",
                    detail={"kind": "autocompact", "step": "type"}) \
        == "Asking a session to compact was interrupted by a Dark Army restart"
    assert sentence("action_interrupted", detail={"kind": "nope"}) \
        == "An action was interrupted by a Dark Army restart"


def test_steer_not_delivered():
    assert sentence("steer_not_delivered", nickname="Vex",
                    detail={"kind": "reply", "source": "phone", "age_s": "180",
                            "why": ""}) \
        == ("Vex: a message from the phone was not delivered \u2014 Dark Army "
            "restarted before typing it")
    assert sentence("steer_not_delivered",
                    detail={"kind": "card_message", "source": "mac",
                            "why": "That session is no longer listening."}) \
        == ("a session: a card message from the Mac was not delivered "
            "\u2014 Dark Army restarted before typing it (That session is "
            "no longer listening.)")


def test_steer_replayed():
    assert sentence("steer_replayed", nickname="Vex",
                    detail={"kind": "wrap_up", "source": "mac"}) \
        == "Vex: Wrap up's clear from the Mac was typed after Dark Army restarted"
    assert sentence("steer_replayed",
                    detail={"kind": "nope", "source": "phone"}) \
        == "a session: a message from the phone was typed after Dark Army restarted"


@pytest.mark.parametrize("kind, did", [
    ("steer_cancelled", "was cancelled before it was typed"),
    ("steer_resent", "was sent again")])
def test_a_message_taken_back_or_sent_again(kind, did):
    assert sentence(kind, nickname="Vex",
                    detail={"kind": "reply", "source": "mac"}) \
        == f"Vex: a message from the Mac {did}"


def test_session_start():
    assert sentence("session_start", nickname="Vex", project="bob") \
        == "Vex started in bob"


def test_session_end_plain_and_decorated():
    assert sentence("session_end", nickname="Vex", project="bob",
                    detail={"end_reason": "ended"}) == "Vex finished in bob"
    assert sentence("session_end", nickname="Vex", project="bob",
                    detail={"end_reason": "no process",
                            "duration_seconds": 252, "cost": 0.4171}) \
        == "Vex finished in bob after 4m 12s, $0.42 — no process"


def test_session_error():
    assert sentence("session_error", nickname="Hex", project="bob") \
        == "Hex hit an API error in bob"


def test_session_error_on_a_usage_limit():
    assert sentence("session_error", nickname="Hex", project="bob",
                    detail={"reason": "usage_limit"}) \
        == "Hex stopped on its usage limit in bob"
    assert sentence("session_error", nickname="Hex", project="bob",
                    detail={"reason": "api_error"}) \
        == "Hex hit an API error in bob"


def test_permission_ask_clips_the_description():
    assert sentence("permission_ask", nickname="Hex",
                    detail={"tool": "Bash", "description": ""}) \
        == "Hex wants to run Bash"
    long = "x" * 200
    text = sentence("permission_ask", nickname="Hex",
                    detail={"tool": "Bash", "description": long})
    assert text.startswith("Hex wants to run Bash: xxx")
    assert text.endswith("…")
    assert len(text) == len("Hex wants to run Bash: ") + event_log.MAX_DESCRIPTION_CHARS


def test_permission_resolved_three_ways():
    base = dict(nickname="Hex", detail={"tool": "Bash"})
    assert sentence("permission_resolved", outcome="allow", **base) \
        == "Hex's Bash was allowed"
    assert sentence("permission_resolved", outcome="deny", **base) \
        == "Hex's Bash was denied"
    assert sentence("permission_resolved", outcome="lapsed",
                    why="the session ended", **base) \
        == "Hex's Bash lapsed — the session ended"


def test_card_dispatched():
    assert sentence("card_dispatched", title="Add the diary", project="bob",
                    detail={"tool": "claude"}) \
        == "Add the diary started with claude in bob"


def test_card_done_by_agent_and_by_hand():
    assert sentence("card_done", title="Add the diary", nickname="Vex",
                    detail={"closed_by": "Vex"}) \
        == "Vex finished the card Add the diary"
    assert sentence("card_done", title="Add the diary",
                    detail={"closed_by": "user"}) \
        == "Add the diary was moved to Done by hand"


def test_card_manual_failed_and_plan():
    assert sentence("card_manual", title="Add the diary") \
        == "Add the diary needs a manual check"
    assert sentence("card_dispatch_failed", title="Add the diary",
                    detail={"error": "no session appeared"}) \
        == "Add the diary could not start — no session appeared"
    assert sentence("card_plan_attached", title="Add the diary",
                    nickname="Mira") == "Mira attached a plan to Add the diary"


def test_card_manual_outcome_names_title_and_outcome_and_no_path():
    line = sentence("card_manual_outcome", title="The strip fits",
                    detail={"status": "passed", "note": "looked fine"})
    assert line == "The strip fits: manual check passed — looked fine"
    assert sentence("card_manual_outcome", title="The strip fits",
                    detail={"status": "failed", "note": ""}) \
        == "The strip fits: manual check failed"
    # The file's path is never a detail the sentence reads.
    line = sentence("card_manual_outcome", title="t",
                    detail={"status": "passed",
                            "path": "/Users/x/proj/manual-check/a/check.md"})
    assert "manual-check" not in line and "/" not in line


def test_who_falls_back_title_then_provider_then_an_agent():
    assert sentence("session_start", title="Fix the strip", project="bob") \
        == "Fix the strip started in bob"
    assert sentence("session_start", detail={"provider": "codex"}, project="bob") \
        == "codex started in bob"
    assert sentence("session_start", project="bob") == "an agent started in bob"
    # A card sentence never uses the card's title as its subject.
    assert sentence("card_plan_attached", title="Add the diary") \
        == "an agent attached a plan to Add the diary"


def test_unknown_kind_is_an_empty_sentence():
    assert sentence("nonsense", nickname="x") == ""


# ── append ────────────────────────────────────────────────────────────────────

def test_append_carries_exactly_the_published_keys(tmp_path):
    log = _log(tmp_path)
    entry = log.append("session_start", nickname="Vex", project="bob",
                       session_id="s1", detail={"provider": "claude"})
    assert entry is not None
    assert set(entry) == set(PUBLISHED_KEYS)
    assert entry["text"] == "Vex started in bob"
    assert len(entry["id"]) == 12
    assert entry["detail"] == {"provider": "claude"}


def test_append_refuses_an_unknown_kind(tmp_path):
    log = _log(tmp_path)
    assert log.append("session_begin", nickname="x") is None
    assert log.recent() == []
    assert not (tmp_path / "log.jsonl").exists()


def test_append_refuses_a_forbidden_key_at_any_depth(tmp_path):
    log = _log(tmp_path)
    assert "claim" in FORBIDDEN_KEYS and "port" in FORBIDDEN_KEYS
    assert log.append("permission_ask", nickname="x", claim="secret") is None
    assert log.append("permission_ask", nickname="x",
                      detail={"tool": "Bash", "claim": "secret"}) is None
    assert log.append("permission_ask", nickname="x",
                      detail={"nested": {"port": 4242}}) is None
    assert log.recent() == []


def test_append_writes_one_json_line_per_event(tmp_path):
    log = _log(tmp_path)
    log.append("session_start", nickname="a", project="p")
    log.append("session_error", nickname="a", project="p")
    lines = (tmp_path / "log.jsonl").read_text().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[1])["kind"] == "session_error"
    assert oct(os.stat(tmp_path / "log.jsonl").st_mode & 0o777) == "0o600"


# ── prune ─────────────────────────────────────────────────────────────────────

def test_entries_older_than_a_day_are_pruned(tmp_path, monkeypatch):
    log = _log(tmp_path)
    now = 1_800_000_000.0
    monkeypatch.setattr(event_log.time, "time", lambda: now)
    log.append("session_start", nickname="old", ts=now - RETENTION_SECONDS - 5)
    log.append("session_start", nickname="fresh", ts=now - 10)
    kept = [e["nickname"] for e in log.recent()]
    assert kept == ["fresh"]
    lines = (tmp_path / "log.jsonl").read_text().splitlines()
    assert [json.loads(l)["nickname"] for l in lines] == ["fresh"]


def test_recent_applies_the_retention_floor_without_a_write(tmp_path, monkeypatch):
    """A quiet day: the age prune runs only on append, so a read after 24h
    of silence must itself refuse to hand back yesterday."""
    log = _log(tmp_path)
    now = 1_800_000_000.0
    monkeypatch.setattr(event_log.time, "time", lambda: now)
    log.append("session_start", nickname="a", ts=now - 100)
    log.append("session_start", nickname="b", ts=now - 10)
    assert [e["nickname"] for e in log.recent()] == ["b", "a"]
    monkeypatch.setattr(event_log.time, "time",
                        lambda: now + RETENTION_SECONDS + 50)
    assert [e["nickname"] for e in log.recent()] == []
    monkeypatch.setattr(event_log.time, "time",
                        lambda: now + RETENTION_SECONDS - 50)
    assert [e["nickname"] for e in log.recent()] == ["b"]
    # No write happened: the file still holds both lines.
    lines = (tmp_path / "log.jsonl").read_text().splitlines()
    assert len(lines) == 2


def test_the_cap_keeps_the_newest(tmp_path):
    log = _log(tmp_path)
    for i in range(MAX_ENTRIES + 7):
        log.append("session_start", nickname=f"n{i}", ts=_NOW + i)
    assert len(log) == MAX_ENTRIES
    rows = log.recent()
    assert rows[0]["nickname"] == f"n{MAX_ENTRIES + 6}"
    assert rows[-1]["nickname"] == "n7"


def _count_replaces(monkeypatch):
    replaces = []
    real = os.replace

    def counting(src, dst):
        replaces.append(dst)
        return real(src, dst)

    monkeypatch.setattr(event_log.os, "replace", counting)
    return replaces


def test_the_file_is_not_rewritten_while_under_the_cap_plus_slack(
        tmp_path, monkeypatch):
    log = _log(tmp_path)
    replaces = _count_replaces(monkeypatch)
    for i in range(5):
        log.append("session_start", nickname=f"n{i}", ts=_NOW + i)
    assert replaces == []
    for i in range(MAX_ENTRIES):
        log.append("session_start", nickname=f"m{i}", ts=_NOW + 100 + i)
    # 505 lines on disk: over the cap, inside the slack — the deque is
    # trimmed, the file is left alone.
    assert replaces == []
    assert len(log) == MAX_ENTRIES
    lines = (tmp_path / "log.jsonl").read_text().splitlines()
    assert len(lines) == MAX_ENTRIES + 5


def test_at_the_cap_the_file_is_rewritten_once_per_slack_not_per_append(
        tmp_path, monkeypatch):
    log = _log(tmp_path)
    replaces = _count_replaces(monkeypatch)
    total = MAX_ENTRIES + PRUNE_SLACK
    for i in range(total - 1):
        log.append("session_start", nickname=f"n{i}", ts=_NOW + i)
        assert len(log) <= MAX_ENTRIES
    assert replaces == []                     # 549 appends, zero rewrites
    log.append("session_start", nickname="tip", ts=_NOW + total)
    assert len(replaces) == 1                 # the 550th compacts the file
    assert len(log) == MAX_ENTRIES
    lines = (tmp_path / "log.jsonl").read_text().splitlines()
    assert len(lines) == MAX_ENTRIES
    assert json.loads(lines[-1])["nickname"] == "tip"
    assert log.recent()[0]["nickname"] == "tip"
    # And the next slack's worth is silent again.
    for i in range(PRUNE_SLACK - 1):
        log.append("session_start", nickname=f"z{i}", ts=_NOW + total + 1 + i)
    assert len(replaces) == 1
    assert len(log) == MAX_ENTRIES


def test_an_age_prune_rewrites_at_once_whatever_the_line_count(
        tmp_path, monkeypatch):
    log = _log(tmp_path)
    replaces = _count_replaces(monkeypatch)
    now = 1_800_000_000.0
    monkeypatch.setattr(event_log.time, "time", lambda: now)
    log.append("session_start", nickname="old", ts=now - RETENTION_SECONDS + 1)
    assert replaces == []
    monkeypatch.setattr(event_log.time, "time", lambda: now + 5)
    log.append("session_start", nickname="fresh", ts=now + 5)
    assert len(replaces) == 1
    assert [e["nickname"] for e in log.recent()] == ["fresh"]


def test_open_compacts_a_file_that_ran_over_the_cap(tmp_path, monkeypatch):
    log = _log(tmp_path)
    for i in range(MAX_ENTRIES + 20):
        log.append("session_start", nickname=f"n{i}", ts=_NOW + i)
    assert len((tmp_path / "log.jsonl").read_text().splitlines()) == MAX_ENTRIES + 20
    log.close()
    replaces = _count_replaces(monkeypatch)
    again = EventLog(path=tmp_path / "log.jsonl")
    again.open()
    assert len(replaces) == 1
    assert len(again) == MAX_ENTRIES
    assert len((tmp_path / "log.jsonl").read_text().splitlines()) == MAX_ENTRIES


def test_last_ts_is_the_newest_of_that_kind_for_that_session(tmp_path):
    log = _log(tmp_path)
    log.append("session_start", session_id="a", ts=_NOW + 1)
    log.append("session_end", session_id="a", ts=_NOW + 2)
    log.append("session_start", session_id="a", ts=_NOW + 3)
    log.append("session_end", session_id="b", ts=_NOW + 4)
    assert log.last_ts("a", "session_end") == _NOW + 2
    assert log.last_ts("a", "session_start") == _NOW + 3
    assert log.last_ts("b", "session_start") is None
    assert log.last_ts("", "session_end") is None


# ── reopen ────────────────────────────────────────────────────────────────────

def test_write_close_reopen_returns_the_same_entries_in_order(tmp_path):
    log = _log(tmp_path)
    a = log.append("session_start", nickname="a", ts=_NOW + 1)
    b = log.append("session_end", nickname="a", ts=_NOW + 2,
                   detail={"end_reason": "ended"})
    log.close()
    assert log.append("session_start", nickname="late") is None
    again = EventLog(path=tmp_path / "log.jsonl")
    again.open()
    assert again.recent() == [b, a]


def test_a_truncated_last_line_is_tolerated(tmp_path):
    log = _log(tmp_path)
    log.append("session_start", nickname="a", ts=_NOW + 1)
    log.append("session_start", nickname="b", ts=_NOW + 2)
    path = tmp_path / "log.jsonl"
    with open(path, "a") as fh:
        fh.write('{"id": "abc", "ts": 1000003, "kind": "session_st')
    again = EventLog(path=path)
    again.open()
    assert [e["nickname"] for e in again.recent()] == ["b", "a"]


def test_unknown_keys_on_disk_are_dropped_on_open(tmp_path):
    path = tmp_path / "log.jsonl"
    path.write_text(json.dumps({"id": "abc", "ts": _NOW, "kind": "session_start",
                                "text": "x started", "future_field": 1}) + "\n")
    log = EventLog(path=path)
    log.open()
    rows = log.recent()
    assert len(rows) == 1
    assert "future_field" not in rows[0]
    assert rows[0]["detail"] == {}


# ── recent ────────────────────────────────────────────────────────────────────

def test_recent_is_newest_first_strictly_after_since_and_capped(tmp_path):
    log = _log(tmp_path)
    for i in range(5):
        log.append("session_start", nickname=f"n{i}", ts=_NOW + i)
    rows = log.recent()
    assert [r["nickname"] for r in rows] == ["n4", "n3", "n2", "n1", "n0"]
    assert [r["nickname"] for r in log.recent(since=_NOW + 2)] == ["n4", "n3"]
    assert [r["nickname"] for r in log.recent(limit=2)] == ["n4", "n3"]
    assert log.recent(since=_NOW + 4) == []


def test_recent_returns_copies(tmp_path):
    log = _log(tmp_path)
    log.append("session_start", nickname="a", detail={"provider": "claude"})
    rows = log.recent()
    rows[0]["detail"]["provider"] = "tampered"
    rows[0]["nickname"] = "tampered"
    assert log.recent()[0]["detail"] == {"provider": "claude"}
    assert log.recent()[0]["nickname"] == "a"


def test_access_burst_names_the_count_the_source_and_the_door():
    """The diary's one line about a burst at the phone doors. `door` is the
    label (`access_log.door_label`) and the sentence supplies the noun; the
    peer is an address or a paired device id, never a key."""
    assert sentence("access_burst", detail={
        "door": "Wi-Fi", "peer": "10.0.0.9", "count": 5,
        "window_seconds": 600,
    }) == ("Dark Army refused 5 connection attempts from 10.0.0.9 "
           "at the Wi-Fi door in 10 minutes")
    assert sentence("access_burst", detail={"window_seconds": 30}) \
        == ("Dark Army refused 0 connection attempts from an unknown source "
            "at the phone door in 1 minute")


def test_the_review_and_merge_lines_read_plainly_and_carry_no_path():
    assert sentence("card_merged", title="Add it", project="bob") \
        == "Add it was merged into the main line in bob"
    assert sentence("card_merge_blocked", title="Add it", state="conflict") \
        == "The merge of Add it stopped on a conflict"
    assert sentence("card_merge_blocked", title="Add it", state="checks_failed") \
        == "The merge of Add it stopped on failed checks"
    assert sentence("card_merge_blocked", title="Add it", state="blocked") \
        == "The merge of Add it was turned away"
    assert sentence("card_review_verdict", title="Add it", verdict="ship") \
        == "The review of Add it says ship it"
    assert sentence("card_review_verdict", title="Add it", verdict="stop") \
        == "The review of Add it says stop"
    # A one-way SHIP says it merges as pressed; a two-way one reads as before.
    assert sentence("card_review_verdict", title="Add it", verdict="ship",
                    door="one-way") == ("The review of Add it says ship it — "
                                        "a one-way change, merging as you "
                                        "pressed")
    assert sentence("card_review_verdict", title="Add it", verdict="ship",
                    detail={"door": "two-way"}) \
        == "The review of Add it says ship it"
    assert sentence("card_review_verdict", title="Add it", verdict="stop",
                    door="one-way") == "The review of Add it says stop"
    # A SHIP stopped for a missing field says nothing merged.
    assert sentence("card_review_verdict", title="Add it", verdict="ship",
                    detail={"missing": "Door, Risk"}) \
        == ("The review of Add it says ship it but left out Door, Risk, so "
            "nothing merged")
    for kind in ("card_merged", "card_merge_blocked", "card_review_verdict"):
        assert "/" not in sentence(kind, title="Add it", state="conflict",
                                   verdict="ship", project="bob")


def test_the_cleanup_card_kinds_have_exact_sentences():
    assert sentence("card_cleanup_filed", title="Add it", project="bob") == \
        "Dark Army filed a cleanup card after Add it was merged in bob"
    assert sentence("card_cleanup_skipped", title="Add it", project="bob") == (
        "Dark Army filed no cleanup card after Add it was merged: one "
        "already waits in bob")
    assert sentence("card_cleanup_failed", title="Add it") == \
        "Dark Army could not file the cleanup card after Add it was merged"
    for kind in ("card_cleanup_filed", "card_cleanup_skipped",
                 "card_cleanup_failed"):
        assert "/" not in sentence(kind, title="Add it", project="bob")
    assert sentence("merge_body_scrubbed", title="Add it", project="bob") == (
        "Dark Army cleaned private text out of the review of Add it in bob")


def test_papercut_report_sentences():
    assert sentence("papercut_report", detail={"status": "filed", "kind": "skill"}) \
        == "An agent filed a papercut about a skill"
    assert sentence("papercut_report", detail={"status": "filed", "kind": "other"}) \
        == "An agent filed a papercut about something else"
    assert "already on the board" in sentence(
        "papercut_report", detail={"status": "folded"})
    assert "over its limit" in sentence(
        "papercut_report", detail={"status": "capped"})
    assert "turned down" in sentence(
        "papercut_report", detail={"status": "refused"})
    for mirror in ("filed", "folded"):
        assert sentence("papercut_report", detail={
            "status": "filed", "kind": "skill", "mirror": mirror}).endswith(
            "also sent to Dark Army's own board")
    for mirror in ("capped", "failed", "none"):
        assert "also sent" not in sentence("papercut_report", detail={
            "status": "filed", "kind": "skill", "mirror": mirror})


def test_goal_thread_sentences_hold_counts_and_words_only():
    assert sentence("goal_thread_post", title="Goal: X",
                    detail={"poster": "card", "woken": 1, "told": 2}) \
        == "A card posted on the thread of Goal: X, woke 1 and told 2"
    assert sentence("goal_thread_post", title="Goal: X",
                    detail={"poster": "person", "told": 1}) \
        == "A person posted on the thread of Goal: X, woke 0 and told 1"
    assert "gave up" in sentence("goal_thread_wake", title="Goal: X",
                                 detail={"outcome": "gave_up"})


def test_goal_thread_refused_sentence_names_the_goal_and_holds_no_text():
    assert sentence("goal_thread_refused", title="Goal: X",
                    detail={"poster": "card"}) \
        == ("A card's post on the thread of Goal: X was refused: it was "
            "over its hourly limit")
    assert sentence("goal_thread_refused", title="Goal: X",
                    detail={"poster": "pilot"}).startswith("The pilot's post")


@pytest.mark.parametrize("by,words", [
    ("chief", "the Chief Agent's decision"), ("person_word", "on your word"),
    ("person", "you pressed it")])
def test_the_rebuild_line_says_whose_decision_it_was(by, words):
    assert sentence("app_rebuilt", detail={"decided_by": by, "cards": 1}) \
        == f"Dark Army was rebuilt and restarted: {words}"


@pytest.mark.parametrize("detail,expected", [
    ({"reason": "force_quit", "count": 10, "app_name": "Google Chrome",
      "when": "00:24"},
     "At 00:24 Google Chrome was force-quit, and macOS closed everything "
     "started alongside it: 10 agent terminals ended"),
    ({"reason": "signal", "count": 10, "signal": 9, "when": "00:24"},
     "At 00:24 something outside Dark Army ended its terminal host "
     "(signal 9): 10 agent terminals ended"),
    ({"reason": "idle", "count": 0},
     "Dark Army's terminal host closed by itself: nothing was using it"),
    ({"reason": "unknown", "count": 10, "via": "startup"},
     "Dark Army's terminal host stopped while Dark Army was not running, and "
     "left no reason: 10 agent terminals ended"),
    ({"reason": "unknown", "count": 1, "via": "live"},
     "Dark Army's terminal host stopped and left no reason: "
     "1 agent terminal ended"),
    ({"reason": "stranded", "count": 2},
     "Dark Army's terminal host closed by itself: nothing could reach it any "
     "more: 2 agent terminals ended"),
    ({"reason": "shutdown", "count": 0},
     "Dark Army's terminal host was told to stop: no agent terminal was open"),
    ({"reason": "kill_switch", "count": 3},
     "You pressed the kill switch, which ended Dark Army's terminal host: "
     "3 agent terminals ended"),
    ({"reason": "crashed", "count": 3, "when": "about 09:00"},
     "At about 09:00 Dark Army's terminal host crashed: "
     "3 agent terminals ended"),
    ({"reason": "exited", "count": 3, "exit_code": 1},
     "Dark Army's terminal host ended with exit status 1: "
     "3 agent terminals ended"),
    ({"reason": "mac_restart", "count": 3},
     "Dark Army's terminal host stopped when the Mac restarted: "
     "3 agent terminals ended"),
])
def test_the_terminal_keepers_stop_is_said_in_plain_words(detail, expected):
    assert sentence("terminal_host_stopped", detail=detail) == expected


@pytest.mark.parametrize("reason", [
    "idle", "stranded", "shutdown", "kill_switch", "crashed", "force_quit",
    "signal", "exited", "mac_restart", "unknown"])
def test_every_cause_has_words_with_nothing_else_known(reason):
    assert sentence("terminal_host_stopped", reason=reason)
