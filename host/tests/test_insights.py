"""The insights composer: pure, no I/O (`dark_army_daemon/insights.py`)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from dark_army_daemon import insights as ins
from dark_army_daemon.history import local_day

NOW = datetime(2026, 12, 20, 12, 0, 0).timestamp()
H = 3600.0


def ts(day_offset, hour=10):
    """A local timestamp `day_offset` days before the 20th."""
    return (datetime(2026, 12, 20, hour) - timedelta(days=day_offset)).timestamp()


def sp(a, b, cat, cause=""):
    return {"utc_start": a, "utc_end": b, "category": cat, "cause": cause,
            "coverage": "complete"}


def facts(cards):
    """cards: [(id, finished_ts, work_s, review_s, attempts)]"""
    out = {"finished": [], "attempts": {}, "spans": {}, "started": []}
    for cid, fin, work, review, attempts in cards:
        out["finished"].append({"card_id": cid, "title": f"t-{cid}", "root": "/p",
                                "finished_at": fin, "deleted_at": None})
        out["attempts"][cid] = [
            {"id": i, "card_id": cid, "started_at": fin - work - 60 * i,
             "ended_at": fin, "disposition": "completed", "session_id": f"{cid}-s{i}",
             "sequence": i} for i in range(attempts)]
        out["spans"][cid] = [sp(fin - work, fin, "execution"),
                             sp(fin, fin + review, "review", "review")]
    return out


def compose(f, prior=None, turns=None, board=None, releases=None, days=30,
            root="", **kw):
    return ins.compose(
        facts=f, prior_facts=prior or {"finished": []}, turns=turns,
        board_cards=board or [], releases=releases or [], range_key=f"{days}d",
        days=days, root=root, scope_name="All projects", now=NOW)


def many(n, *, work=16 * 60, review=10 * H, day=1, attempts=1, prefix="c"):
    return [(f"{prefix}{day}-{i}", ts(day, 9 + i % 8), work, review, attempts)
            for i in range(n)]


# ── partition ────────────────────────────────────────────────────────────────

def test_the_120_second_fixture_counts_each_instant_once():
    spans = [
        sp(0, 10, "queue", "queue"), sp(10, 30, "execution"), sp(40, 50, "execution"),
        sp(50, 80, "review", "review"), sp(80, 110, "rework"), sp(80, 90, "queue", "queue"),
        sp(90, 110, "execution"), sp(110, 120, "review", "review"),
    ]
    out = ins.partition(spans)
    assert out["execution"] == 50 and out["queue"] == 20
    assert out["rework"] == 0 and out["review"] == 40
    assert sum(out.values()) == 110


def test_gap_and_incomplete_spans_are_ignored():
    gap = sp(0, 100, "gap")
    partial = dict(sp(0, 100, "execution"), coverage="gap")
    assert sum(ins.partition([gap, partial]).values()) == 0


def test_manual_check_is_its_own_segment_under_review():
    out = ins.partition([sp(0, 10, "review", "review"), sp(5, 20, "review", "manual_check")])
    assert out["review"] == 10 and out["manual_check"] == 10


# ── helpers ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("seconds,text", [
    (16 * 60, "16 min"), (10.4 * H, "10.4 h"), (2.1 * 86400, "2.1 d"),
    (0, "0 min"), (59.9 * 60, "1.0 h"),
])
def test_duration_text(seconds, text):
    assert ins.duration_text(seconds) == text


def test_release_markers_keep_versions_only():
    day = ts(3)
    rows = [{"ts": day, "label": l, "project": "p"} for l in (
        "nightly", "v1.2", "foo-1.2.3", "v0.7.0", "0.8.0", "Release 0.9.0: notes",
        "v1.2.3-rc1")]
    got = [m["label"] for m in ins.release_markers(rows)]
    assert got == ["0.7.0", "0.8.0", "0.9.0"]


def test_release_markers_dedupe_and_cap():
    rows = [{"ts": ts(1), "label": "v0.1.0"}, {"ts": ts(1), "label": "0.1.0"}]
    assert len(ins.release_markers(rows)) == 1
    many_rows = [{"ts": ts(i % 25), "label": f"v0.{i}.0"} for i in range(40)]
    assert len(ins.release_markers(many_rows)) == ins.MAX_MARKERS


# ── finished, medians, the 3-card floor ──────────────────────────────────────

def test_a_card_completed_twice_counts_once_on_its_first_day():
    f = facts([("a", ts(2), 600, 600, 2)])
    out = compose(f)
    assert out["sub"].endswith("1 cards finished their run")
    day = [d for d in out["chart"]["days"] if d["day"] == local_day(ts(2))][0]
    assert day["finished"] == 1


def test_two_cards_a_day_draw_no_line_and_three_do():
    two = compose(facts(many(2)))
    day = [d for d in two["chart"]["days"] if d["finished"]][0]
    assert "review_hours" not in day and "work_hours" not in day
    three = compose(facts(many(3)))
    day = [d for d in three["chart"]["days"] if d["finished"]][0]
    assert day["review_hours"] == 10.0 and day["work_hours"] == pytest.approx(0.27, abs=0.01)


def test_medians_are_nearest_rank():
    cards = [(f"c{i}", ts(1, 8 + i), w, 0, 1) for i, w in enumerate((60, 120, 180, 240))]
    out = compose(facts(cards))
    assert out["figures"][0]["value_text"] == "2 min"  # p50 of 4 values is the 2nd


# ── headlines ────────────────────────────────────────────────────────────────

def test_the_thin_headline_below_three_cards():
    assert compose(facts(many(2)))["headline_kind"] == "thin"
    assert compose(facts(many(3)))["headline_kind"] != "thin"


def test_wait_at_four_times_the_work_and_steady_just_under():
    wait = compose(facts(many(5, work=H, review=4 * H)))
    assert wait["headline_kind"] == "wait"
    assert wait["headline"] == "Agents finish a card in 1.0 h. Then it waits 4.0 h for you."
    steady = compose(facts(many(5, work=H, review=4 * H - 60)))
    assert steady["headline_kind"] == "steady"


def test_rework_headline_at_fifteen_percent():
    cards = many(17, work=H, review=H) + many(3, work=H, review=H, attempts=2, prefix="r")
    out = compose(facts(cards))
    assert out["headline_kind"] == "rework"
    assert out["headline"] == "One card in 7 needs a second run."
    cards = many(18, work=H, review=H) + many(2, work=H, review=H, attempts=2, prefix="r")
    assert compose(facts(cards))["headline_kind"] == "steady"


def test_change_text_needs_three_prior_cards():
    cur = facts(many(5))
    assert compose(cur, prior=facts(many(2, day=40)))["figures"][0]["change_text"] == ""
    out = compose(cur, prior=facts(many(3, work=32 * 60, day=40)))
    assert out["figures"][0]["change_text"] == "Was 32 min the previous 30 days."


# ── findings ─────────────────────────────────────────────────────────────────

def board_card(i, **kw):
    card = {"id": f"b{i}", "title": f"B{i}", "column": "done", "root": "/p",
            "worktree_branch": "card/x", "review_merge_offered": True,
            "review_merge_running": False}
    card.update(kw)
    return card


def kinds(out):
    return [f["kind"] for f in out["findings"]]


def test_unmerged_zero_versus_one():
    f = facts(many(5))
    assert "unmerged" not in kinds(compose(f, board=[board_card(1, review_merge_offered=False)]))
    out = compose(f, board=[board_card(1), board_card(2, review_merge_running=True)])
    finding = [x for x in out["findings"] if x["kind"] == "unmerged"][0]
    assert finding["count"] == 1 and finding["verb"] == "review_merge_all"
    assert finding["cards"] == [{"card_id": "b1", "title": "B1", "on_board": True}]


def test_unmerged_respects_the_project_filter():
    out = compose(facts(many(5)), board=[board_card(1, root="/other")], root="/p")
    assert "unmerged" not in kinds(out)


def waiting_cards(n):
    return [board_card(i, column="prep") for i in range(n)]


def test_backlog_at_twenty_eight_days_and_not_at_twenty_seven():
    # 30 finished in 30 days = 1 a day.
    f = facts([(f"c{i}", ts(1 + i % 20, 9 + i % 8), 600, 600, 1) for i in range(30)])
    assert "backlog" not in kinds(compose(f, board=waiting_cards(27)))
    out = compose(f, board=waiting_cards(28))
    finding = [x for x in out["findings"] if x["kind"] == "backlog"][0]
    assert finding["verb"] == "mission_control"
    assert "4 weeks" in finding["title"]


def test_backlog_needs_seven_finished_cards():
    assert "backlog" not in kinds(compose(facts(many(6)), board=waiting_cards(500)))


def second_run_day(day, n):
    out = many(1, day=day)
    for i in range(n):
        out.append((f"s{day}-{i}", ts(day, 9 + i), 600, 600, 2))
    return out


def with_started(f, spec):
    """spec: {day_offset: second-run count}"""
    for day, n in spec.items():
        for i in range(n):
            f["started"].append({"card_id": f"s{day}-{i}", "title": f"t{day}{i}",
                                 "started_at": ts(day, 9 + i), "sequence": 1,
                                 "is_first": False})
    return f


def test_second_runs_fire_at_three_and_stay_quiet_at_two():
    f = with_started(facts(many(5)), {2: 2})
    assert "second_runs" not in kinds(compose(f))
    f = with_started(facts(many(5)), {2: 3})
    out = compose(f)
    finding = [x for x in out["findings"] if x["kind"] == "second_runs"][0]
    assert finding["count"] == 3 and finding["verb"] == "show_cards"
    assert finding["verb_label"] == "Show the 3 cards"
    assert out["chart"]["spans"][0]["kind"] == "second_runs"


def test_second_runs_scale_with_the_usual_day():
    spec = {d: 2 for d in range(3, 12)}   # usual day is 0, so this is the baseline
    spec[1] = 5
    f = with_started(facts(many(5)), spec)
    assert any(x["kind"] == "second_runs" for x in compose(f)["findings"])
    spec = {d: 4 for d in range(2, 30)}
    spec[1] = 11   # 2.75x the usual 4 — below the 3x line (12)
    assert "second_runs" not in kinds(compose(with_started(facts(many(5)), spec)))


def test_adjacent_days_merge_into_one_finding():
    f = with_started(facts(many(5)), {2: 3, 3: 4})
    found = [x for x in compose(f)["findings"] if x["kind"] == "second_runs"]
    assert len(found) == 1 and found[0]["count"] == 7
    assert found[0]["from_day"] < found[0]["to_day"]
    assert "–" in found[0]["title"]


def test_slow_runs_need_three_times_the_range_median():
    base = many(10, work=600, day=5)
    slow = many(3, work=1800, day=2, prefix="s")
    out = compose(facts(base + slow))
    assert "slow_runs" in kinds(out)
    mild = many(3, work=1700, day=2, prefix="s")
    assert "slow_runs" not in kinds(compose(facts(base + mild)))


def test_slow_runs_ignore_days_under_three_cards():
    out = compose(facts(many(10, work=600, day=5) + many(2, work=9000, day=2, prefix="s")))
    assert "slow_runs" not in kinds(out)


def turns_with(compactions=None, tokens=None, kept="2026-12-01"):
    return {"kept_since": kept, "compactions": compactions or [], "tokens": tokens or []}


def test_compactions_fire_at_five_not_four():
    f = facts(many(5))
    four = turns_with([{"session_id": "c1-0-s0", "day": local_day(ts(2)), "count": 4}])
    assert "compactions" not in kinds(compose(f, turns=four))
    five = turns_with([{"session_id": "c1-0-s0", "day": local_day(ts(2)), "count": 5}])
    out = compose(f, turns=five)
    found = [x for x in out["findings"] if x["kind"] == "compactions"][0]
    assert found["count"] == 5 and found["cards"][0]["card_id"] == "c1-0"


def test_compactions_before_the_kept_days_are_not_read():
    f = facts(many(5))
    old = turns_with([{"session_id": "x", "day": local_day(ts(10)), "count": 50}],
                     kept=local_day(ts(3)))
    assert "compactions" not in kinds(compose(f, turns=old))


def tok(model, n, sid="x"):
    return {"session_id": sid, "day": local_day(ts(1)), "model": model, "output_tokens": n}


def test_model_share_at_sixty_percent_versus_sixty_one():
    f = facts(many(5))
    sixty = turns_with(tokens=[tok("claude-opus-5", 120_000), tok("claude-sonnet-5", 80_000)])
    assert "model_share" not in kinds(compose(f, turns=sixty))
    sixty_one = turns_with(tokens=[tok("claude-opus-5", 122_000), tok("claude-sonnet-5", 78_000)])
    found = [x for x in compose(f, turns=sixty_one)["findings"] if x["kind"] == "model_share"][0]
    assert found["title"] == "Opus wrote 61% of the output tokens"
    assert found["verb"] == "model_router" and found["tone"] == "blue"


def test_model_share_needs_a_hundred_thousand_tokens():
    f = facts(many(5))
    assert "model_share" not in kinds(compose(f, turns=turns_with(tokens=[tok("claude-opus", 99_000)])))


def test_an_unknown_model_reads_one_model():
    f = facts(many(5))
    found = [x for x in compose(f, turns=turns_with(tokens=[tok("mystery-9", 200_000)]))["findings"]
             if x["kind"] == "model_share"][0]
    assert found["title"].startswith("One model wrote")
    assert "mystery" not in found["title"]


def test_findings_are_capped_and_closed():
    f = with_started(facts(many(30, work=600) + many(3, work=3000, day=3, prefix="z")),
                     {2: 3, 5: 3, 8: 3, 11: 3})
    turns = turns_with(
        compactions=[{"session_id": "c1-0-s0", "day": local_day(ts(d)), "count": 6}
                     for d in (2, 5, 8, 11)],
        tokens=[tok("claude-opus", 500_000)])
    out = compose(f, turns=turns, board=[board_card(1)] + waiting_cards(300))
    assert len(out["findings"]) <= ins.MAX_FINDINGS
    for x in out["findings"]:
        assert x["kind"] in ins.FINDING_KINDS and x["verb"] in ins.VERBS
        assert x["tone"] in ins.TONES
    assert len([x for x in out["findings"] if x["kind"] == "second_runs"]) <= 2


# ── breakdown, tokens, chart ─────────────────────────────────────────────────

def test_the_breakdown_uses_the_partition_not_the_raw_sum():
    f = facts([("a", ts(1), 600, 600, 1)] * 1)
    f["spans"]["a"] += [sp(ts(1) - 600, ts(1), "rework")]
    out = compose(f)
    keys = {s["key"]: s for s in out["breakdown"]["segments"]}
    assert keys["rework"]["minutes"] == 0.0
    assert out["breakdown"]["efficiency_pct"] == 50
    assert out["breakdown"]["lead"].startswith("20 min from Start to merged.")


def test_tokens_per_card_are_absent_before_the_kept_day():
    f = facts(many(4, day=2) + many(4, day=10, prefix="o"))
    tokens = [{"session_id": f"{cid}-s0", "day": local_day(ts(2)), "model": "m",
               "output_tokens": 40_000} for cid, *_ in many(4, day=2)]
    out = compose(f, turns=turns_with(tokens=tokens, kept=local_day(ts(5))))
    days = [d["day"] for d in out["tokens"]["days"]]
    assert days == [local_day(ts(2))]
    assert out["tokens"]["days"][0]["tokens_k"] == 40
    assert out["tokens_kept_since"] == local_day(ts(5))


def test_the_chart_has_a_row_per_day_and_marks_releases():
    out = compose(facts(many(5)), releases=[
        {"ts": ts(3), "label": "v0.7.0", "project": "dark-army"},
        {"ts": ts(60), "label": "v0.1.0", "project": "dark-army"}])
    assert len(out["chart"]["days"]) == 30
    assert out["chart"]["markers"] == [
        {"day": local_day(ts(3)), "label": "0.7.0", "project": "dark-army"}]
    assert out["chart"]["ticks"][0] == 0 and out["chart"]["max_hours"] >= 10


def test_success_criterion_a_real_shaped_range():
    """A wait headline, three figures each with a change line, and an unmerged
    finding whose verb is Review & merge all."""
    cur = facts(many(20, work=16 * 60, review=10.4 * H, day=2)
                + many(10, work=16 * 60, review=10.4 * H, day=6, prefix="d"))
    prior = facts(many(8, work=20 * 60, review=19 * H, day=40))
    out = compose(cur, prior=prior, board=[board_card(1), board_card(2)])
    assert out["headline_kind"] == "wait"
    assert out["headline"].startswith("Agents finish a card in 16 min. Then it waits 10.4 h")
    assert len(out["figures"]) == 3
    assert all(f["change_text"] for f in out["figures"])
    first = out["findings"][0]
    assert first["kind"] == "unmerged" and first["verb"] == "review_merge_all"
    assert first["title"] == "2 finished cards are not merged"
    assert out["footnote"].startswith("Review time counts nights and weekends.")


def test_no_card_at_all_is_a_thin_page_not_an_error():
    out = compose({"finished": [], "attempts": {}, "spans": {}, "started": []})
    assert out["available"] and out["headline_kind"] == "thin"
    assert out["figures"][0]["value_text"] == "—" and out["breakdown"]["segments"] == []


def test_a_card_with_no_measured_span_is_never_a_measured_zero():
    # Five measured cards and five whose spans were pruned: the figure is the
    # measured median, never pulled to "0 min", and no day draws a zero point.
    f = facts(many(5, work=20 * 60, review=10 * H) + many(5, prefix="gone", work=20 * 60))
    for cid in [c["card_id"] for c in f["finished"] if c["card_id"].startswith("gone")]:
        f["spans"][cid] = []
    out = compose(f)
    work = next(x for x in out["figures"] if x["key"] == "work")
    assert work["value_text"] != "0 min"
    assert "Agents finish a card in 0" not in out["headline"]
    for day in out["chart"]["days"]:
        assert day.get("work_hours", 1) > 0
