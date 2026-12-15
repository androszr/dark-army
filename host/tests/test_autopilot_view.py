# host/tests/test_autopilot_view.py
"""The Autopilot page's composition (`autopilot_view.py`,
`plans/2026-12-13-autopilot-page.md`): list order and states, a chip per card
state, each Needs you kind, trouble from cards and the diary, the rubric's
risk and recap shortened, the charter's outcomes, and tolerance of a missing
or damaged charter, progress file or rubric."""
import json
import time

from dark_army_daemon import autopilot_view as av
from dark_army_daemon import event_log

NOW = 1_800_000_000.0
CHARTER = """# Goal: Trains

- **Goal:** A layout editor
- **Done when:** Free track — branches | Station tool — place and move
- **Deadline:** 2026-12-26
- **Budget:** half
"""
PROGRESS = """# Progress

## Done

- **01 Free track** — merged. **Free track complete.**

## Next

- Milestone 5: bridges
- Then the final report
"""


def goal(**over):
    card = {"id": "g1", "kind": "goal", "title": "Goal: A layout editor",
            "project": "model-trains", "column_name": "in_progress",
            "created_at": NOW - 5000, "updated_at": NOW - 100,
            "plan_path": "/x/goals/a/charter.md"}
    card.update(over)
    return card


def kid(n, **over):
    card = {"id": f"k{n}", "goal_id": "g1", "title": f"Card {n}",
            "column_name": "done", "created_at": NOW - 4000 + n,
            "worktree_branch": f"card/k{n}", "merge_state": "merged",
            "done_at": NOW - 3000, "updated_at": NOW - 2900}
    card.update(over)
    return card


def rubric(tip="t1", **over):
    base = {"tip": tip, "intent": "i", "door": "two-way", "cleanup": "none",
            "delete": "", "recap": "Adds the thing.", "risk": "Low."}
    base.update(over)
    return json.dumps(base)


def detail(kids, events=(), charter=CHARTER, progress=PROGRESS, **extra):
    return av.goal_detail(goal(**extra.pop("goal", {})), kids, events,
                          charter, progress, NOW, **extra)


def test_list_is_newest_first_with_states_and_counts():
    cards = [goal(id="g1", created_at=100.0),
             goal(id="g2", title="Later", created_at=200.0,
                  column_name="backlog"),
             goal(id="g3", created_at=50.0, column_name="done"),
             goal(id="g4", created_at=10.0, column_name="in_progress",
                  decision_question="Which?", decision_answer=""),
             kid(1), {"id": "plain", "title": "not a goal"}]
    rows = av.goal_list(cards, NOW)
    assert [r["id"] for r in rows] == ["g2", "g1", "g3", "g4"]
    states = {r["id"]: r["state"] for r in rows}
    assert states == {"g2": "idle", "g1": "running", "g3": "finished",
                      "g4": "waiting"}
    first = next(r for r in rows if r["id"] == "g1")
    assert first["total"] == 1 and first["done"] == 1
    assert first["state_words"] == "Running"
    assert first["goal_line"].startswith("AUTOPILOT")


def test_list_survives_damaged_cards():
    assert av.goal_list([goal(created_at=None, title=None), "junk", None],
                        NOW)[0]["title"] == ""
    assert av.goal_list(None, NOW) == []


def test_paused_goal_with_cards_says_paused():
    rows = av.goal_list([goal(column_name="backlog"), kid(1)], NOW)
    assert rows[0]["state"] == "paused"


def test_chip_per_card_state():
    def chip(**c):
        return av.card_chip(kid(1, **c), goal_on=True)
    assert chip() == "merged"
    assert chip(merge_state="conflict") == "conflict"
    assert chip(merge_state="checks_failed") == "checks_failed"
    assert chip(merge_state="blocked") == "blocked"
    assert chip(merge_state="", review_verdict="stop") == "stopped"
    assert chip(merge_state="", review_verdict="ship") == "merging"
    assert chip(merge_state="", review_verdict="") == "reviewing"
    assert chip(merge_state="", worktree_branch="") == "done"
    assert av.card_chip(kid(1, merge_state="", review_verdict="ship"),
                        goal_on=True, merging=True) == "merging"
    assert av.card_chip(kid(1, merge_state=""), goal_on=True,
                        reviewing=True) == "reviewing"
    assert av.card_chip(kid(1, merge_state=""), goal_on=False) == "finished"
    live = {"column_name": "in_progress", "link_state": "live",
            "merge_state": ""}
    assert av.card_chip(kid(1, **live)) == "building"
    assert av.card_chip(kid(1, merge_state="", column_name="in_progress",
                            link_state="")) == "stalled"
    assert av.card_chip(kid(1, merge_state="", column_name="in_progress", link_state="",
                            queue_state="queued")) == "queued"
    assert av.card_chip(kid(1, merge_state="", column_name="backlog")) == "planned"
    assert av.card_chip(kid(1, merge_state="", column_name="prep")) == "planning"
    assert av.card_chip(kid(1, merge_state="", column_name="backlog",
                            decision_question="?")) == "decision"


def test_rows_carry_verdict_door_risk_and_recap_shortened():
    long = "word " * 200
    rows = detail([kid(1, review_verdict="ship", review_tip="t1",
                       review_rubric=rubric(risk=long, recap=long,
                                            door="one-way"),
                       run_health={"class": "typical", "attention": False},
                       run_figures={"cost_usd": 1.5,
                                    "active_seconds": 1800})])["cards"]
    row = rows[0]
    assert row["number"] == 1 and row["chip"] == "merged"
    assert row["verdict"] == "SHIP" and row["door"] == "one-way"
    assert len(row["risk"]) <= av.RISK_CHARS
    assert len(row["recap"]) <= av.RECAP_CHARS
    assert row["run_health"] == "typical run"
    assert row["cost_words"] == "$1.50"
    assert row["minutes_words"] == "30 min working"


def test_rubric_for_another_tip_or_damaged_reads_empty():
    for text in ("{not json", rubric(tip="other"), "", "[]"):
        row = detail([kid(1, review_verdict="ship", review_tip="t1",
                          review_rubric=text)])["cards"][0]
        assert row["risk"] == "" and row["recap"] == "" and row["door"] == ""


def test_no_raw_rubric_json_or_paths_reach_the_page():
    out = json.dumps(detail([kid(
        1, review_verdict="ship", review_tip="t1",
        review_rubric=rubric(risk="touches /Users/me/secret/file.py today",
                             recap="see ~/notes/x and ../y"),
        merge_state="conflict",
        merge_note="conflict in /Users/me/proj/a.py")]))
    assert "/Users" not in out and "~/" not in out and '"tip"' not in out
    assert "../" not in out


def kinds(d):
    return [n["kind"] for n in d["needs_you"]]


def test_needs_you_each_kind():
    d = detail([
        kid(1, merge_state="", review_verdict="stop", review_tip="t"),
        kid(2, merge_state="conflict"),
        kid(3, merge_state="checks_failed"),
        kid(4, column_name="backlog", merge_state="",
            decision_question="Which?"),
        kid(5, column_name="in_progress", link_state="", merge_state=""),
        kid(6, manual_steps="look at it"),
        kid(7, manual_steps="look again"),
        kid(8, column_name="in_progress", link_state="live",
            merge_state=""),
    ], permission_ids={"k8"})
    got = kinds(d)
    for want in ("stop", "conflict", "checks_failed", "decision", "stalled",
                 "manual", "permission"):
        assert want in got
    manual = next(n for n in d["needs_you"] if n["kind"] == "manual")
    assert manual["words"].startswith("2 cards wait for a real-screen look")
    assert manual["card_id"] == "k6" and manual["verb"] == "open_card"
    stop = next(n for n in d["needs_you"] if n["kind"] == "stop")
    assert stop["card_id"] == "k1"


def test_needs_you_goal_level_items_and_empty():
    assert detail([kid(1)])["needs_you"] == []
    paused = detail([kid(1)], goal={"column_name": "backlog"})
    assert kinds(paused) == ["paused"]
    assert paused["needs_you"][0]["card_id"] == "g1"
    parked = detail([kid(1)], goal={"decision_question": "Which?"})
    assert kinds(parked) == ["goal_decision"]


def test_trouble_from_cards_and_long_waits():
    d = detail([
        kid(1, done_at=NOW - 4000, updated_at=NOW - 1000),  # 50 min wait
        kid(2, merge_state="", review_verdict="stop", done_at=NOW - 30,
            updated_at=NOW - 20),
        kid(3, merge_state="", review_verdict="", done_at=NOW - 3600,
            updated_at=NOW - 3600),
    ])
    words = [t["words"] for t in d["trouble"]]
    assert any("waited about 50 min" in w for w in words)
    assert any("said STOP" in w for w in words)
    assert any("has waited 1 h" in w for w in words)
    held = [t["held_minutes"] for t in d["trouble"] if t["held_minutes"]]
    assert 50 in held
    ats = [t["at"] for t in d["trouble"]]
    assert ats == sorted(ats, reverse=True)
    assert all(t["when_words"] for t in d["trouble"])


def test_a_short_wait_is_no_trouble():
    d = detail([kid(1, done_at=NOW - 600, updated_at=NOW - 540)])
    assert d["trouble"] == []


def test_trouble_from_the_diary():
    log = []
    for kind, cid, det in (
            ("autopilot_pilot_swapped", "g1", {}),
            ("autopilot_merge_refused", "k1",
             {"reason": "a review is already under way at /Users/me/x"}),
            ("autopilot_merge_started", "k1", {"one_way": True}),
            ("autopilot_merge_started", "k1", {"one_way": False}),
            ("autopilot_merge_refused", "elsewhere", {"reason": "no"})):
        log.append({"kind": kind, "card_id": cid, "ts": NOW - 10,
                    "text": event_log.sentence(kind, title="T", detail=det),
                    "detail": det})
    d = detail([kid(1)], events=log)
    texts = [t["words"] for t in d["trouble"]]
    assert len(texts) == 3
    assert any("swapped the unreachable pilot" in t for t in texts)
    assert any("refused — a review is already under way" in t for t in texts)
    assert any("one-way SHIP" in t for t in texts)
    assert "/Users" not in json.dumps(d)
    notes = [t for t in d["trouble"] if t["severity"] == "note"]
    assert len(notes) == 1


def test_trouble_is_capped_and_newest_first():
    kids = [kid(n, merge_state="conflict", updated_at=NOW - n)
            for n in range(1, 50)]
    d = detail(kids)
    assert len(d["trouble"]) == av.MAX_TROUBLE
    assert d["trouble"][0]["at"] >= d["trouble"][-1]["at"]
    assert len(d["needs_you"]) <= av.MAX_NEEDS
    assert len(d["cards"]) == 49
    many = detail([kid(n) for n in range(1, 80)])
    assert len(many["cards"]) == av.MAX_CARDS and many["cards_hidden"] == 19


def test_charter_outcomes_and_next():
    c = detail([kid(1)])["charter"]
    assert [o["met"] for o in c["outcomes"]] == [True, None]
    assert c["outcomes"][0]["words"].startswith("Free track")
    assert c["next"] == ["Milestone 5: bridges", "Then the final report"]


def test_missing_or_damaged_files_leave_only_their_part_empty():
    d = detail([kid(1)], charter="", progress="")
    assert d["charter"] == {"outcomes": [], "next": []}
    assert d["header"]["charter_ok"] is False
    assert d["cards"] and d["header"]["total"] == 1
    d = detail([kid(1)], charter="\x00\xff garbage", progress="## Next\n")
    assert d["charter"]["outcomes"] == []


def test_header_words():
    d = detail([kid(1), kid(2, merge_state="", review_verdict="ship"),
                kid(3, column_name="in_progress", link_state="live",
                    merge_state="")])
    h = d["header"]
    assert h["done"] == 1 and h["total"] == 3 and h["running"] == 1
    assert h["budget_words"] == "Budget: half of each five-hour window"
    assert h["deadline_words"] == "Deadline 26 Dec 2026"
    assert h["state_words"] == "Running"


def test_read_text_is_contained_and_bounded(tmp_path):
    root = tmp_path / "proj"
    (root / "goals").mkdir(parents=True)
    f = root / "goals" / "progress.md"
    f.write_text("x" * (av.MAX_FILE_BYTES + 100))
    outside = tmp_path / "secret.md"
    outside.write_text("secret")
    (root / "goals" / "link.md").symlink_to(outside)
    assert len(av.read_text(str(f), str(root))) == av.MAX_FILE_BYTES
    assert av.read_text(str(outside), str(root)) == ""
    assert av.read_text(str(root / "goals" / "link.md"), str(root)) == ""
    assert av.read_text(str(root / "goals"), str(root)) == ""
    assert av.read_text("", str(root)) == ""
    assert av.read_text(str(f), "") == "", "no root: fails closed"
    assert av.progress_path("/a/b/charter.md") == "/a/b/progress.md"
    assert av.progress_path("") == ""


def test_scrub():
    assert av.scrub("see /a/b/c and ~/x ok") == "see … and … ok"
    assert av.scrub("and/or") == "and/or"
    assert len(av.scrub("y" * 500, 50)) == 50
    assert av.scrub(None) == ""


# --- fix_prompt (Fix with an agent) ----------------------------------------


def _detail(trouble, title="Goal: A layout editor", project="model-trains"):
    return {"header": {"title": title, "project": project},
            "trouble": trouble}


def test_fix_prompt_is_empty_without_trouble():
    assert av.fix_prompt(_detail([])) == ""
    assert av.fix_prompt({}) == ""
    assert av.fix_prompt(None) == ""
    assert av.fix_prompt(_detail([{"words": "  "}, "junk"])) == ""


def test_fix_prompt_names_goal_project_and_each_trouble_line():
    text = av.fix_prompt(_detail([
        {"words": "#2 Stations stopped on failed checks",
         "when_words": "today 10:00", "severity": "trouble"},
        {"words": "Merge started one-way", "severity": "note"}]))
    assert "A layout editor" in text and "model-trains" in text
    assert "#2 Stations stopped on failed checks" in text
    assert "(a note, not a failure)" in text
    for needle in ("root cause", "CLAUDE.md", "Dark Army's own autopilot"):
        assert needle in text


def test_fix_prompt_is_bounded_scrubbed_and_never_starts_with_a_dash():
    from dark_army_daemon import dispatch
    many = [{"words": f"/Users/me/secret/path {n} " + "y" * 500}
            for n in range(40)]
    text = av.fix_prompt(_detail(many, title="- sneaky"))
    assert len(text) <= av.FIX_PROMPT_CHARS
    assert "/Users/me" not in text
    assert text.count("\n- ") <= av.FIX_PROMPT_LINES
    assert not text.startswith("-")
    assert dispatch.prompt_refusal("claude", text) is None
