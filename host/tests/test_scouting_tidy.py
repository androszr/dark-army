"""When a finished scouting closes its terminal and leaves Done: the rule and
the look at the main checkout (`scouting_tidy.py`, docs/scouting.md)."""

import json
import os

import pytest

from dark_army_daemon import scouting, scouting_tidy as tidy
from tests.test_scouting import FOLDER, GOOD


def _findings():
    return json.loads(GOOD.read_text())


PAGE = scouting.page_card_fields("https://github.com/a/b", "2026-12-16")["prompt"]
CARD = {"id": "c", "kind": "scout", "prompt": PAGE, "column_name": "done",
        "report_path": f"/r/.worktrees/card-c/scout/{FOLDER}/report.md"}
QUIET = {"person_words": False, "dependency": False, "coordinated": False,
         "open": True, "listed": True, "setting": True, "hosted": True,
         "typed": False, "watched": True, "busy": False, "permission": False,
         "question": False, "looking": False, "planning": False,
         "quiet": tidy.SETTLE_SECONDS, "home": None}
GONE = {**QUIET, "open": False, "listed": False, "hosted": False,
        "watched": False}


@pytest.mark.parametrize("card,facts,said", [
    ({}, {}, ("close", "")),
    ({"manual_steps": "look"}, {}, ("keep", "note")),
    ({"decision_question": "A or B?"}, {}, ("keep", "note")),
    ({"decision_question": "A or B?", "decision_answer": "A"}, {}, ("close", "")),
    ({"dispatch_error": "no"}, {}, ("keep", "note")),
    ({}, {"person_words": True}, ("keep", "person_words")),
    ({}, {"dependency": True}, ("keep", "dependency")),
    ({}, {"coordinated": True}, ("keep", "coordinated")),
    ({}, {"listed": False}, ("wait", "busy")),
    ({}, {"setting": False}, ("keep", "setting_off")),
    ({}, {"hosted": False}, ("keep", "not_hosted")),
    ({}, {"typed": True, "busy": True}, ("keep", "typed")),
    ({}, {"watched": False}, ("keep", "unknown_typing")),
    ({}, {"busy": True}, ("wait", "busy")),
    ({}, {"permission": True}, ("wait", "permission")),
    ({}, {"question": True}, ("wait", "question")),
    ({}, {"looking": True}, ("wait", "looking")),
    ({}, {"planning": True}, ("wait", "planning")),
    ({}, {"quiet": 119.0}, ("wait", "settling")),
    # Not about these at all.
    ({"kind": "code"}, {}, ("", "")),
    ({"prompt": "Look into the cache"}, {}, ("", "")),
    ({"column_name": "in_progress"}, {}, ("", "")),
    ({"report_path": ""}, {}, ("", "")),
    ({"goal_id": "g"}, {}, ("", "")),
])
def test_what_an_open_terminal_does(card, facts, said):
    assert tidy.decide({**CARD, **card}, {**QUIET, **facts}) == said


@pytest.mark.parametrize("card,facts,said", [
    ({"worktree_path": "/r/.worktrees/card-c"}, {"home": ""}, ("wait", "folder")),
    ({}, {}, ("wait", "home")),
    ({}, {"home": "report_missing"}, ("keep", "report_missing")),
    ({}, {"home": "findings_invalid"}, ("keep", "findings_invalid")),
    ({}, {"home": "", "person_words": True}, ("keep", "person_words")),
    ({}, {"home": "", "typed": True, "setting": False}, ("clear", "")),
    ({}, {"home": ""}, ("clear", "")),
])
def test_what_a_closed_one_does(card, facts, said):
    assert tidy.decide({**CARD, **card}, {**GONE, **facts}) == said


def test_a_fact_nobody_read_never_closes_or_clears():
    assert tidy.decide(CARD, {})[0] == "keep"
    for key in QUIET:
        if key not in ("home", "open"):
            facts = {k: v for k, v in QUIET.items() if k != key}
            assert tidy.decide(CARD, facts)[0] in ("keep", "wait"), key


def _write(root, findings=None, report="# Report\n"):
    folder = os.path.join(str(root), "scout", FOLDER)
    os.makedirs(folder, exist_ok=True)
    if findings is not None:
        with open(os.path.join(folder, "findings.json"), "w") as f:
            f.write(findings if isinstance(findings, str)
                    else json.dumps(findings))
    if report is not None:
        with open(os.path.join(folder, "report.md"), "w") as f:
            f.write(report)
    return os.path.join(folder, "report.md")


def _dropped():
    bad = json.loads(json.dumps(_findings()))
    bad["ideas"].append({"id": "Not An Id"})
    return bad


@pytest.mark.parametrize("findings,report,why", [
    (_findings(), "# Report\n", ""),
    (_findings(), None, "report_missing"),
    (_findings(), "  \n", "report_missing"),
    (None, "# Report\n", "findings_invalid"),
    ("{not json", "# Report\n", "findings_invalid"),
    ({"source": {}, "ideas": []}, "# Report\n", "findings_invalid"),
    (_dropped(), "# Report\n", "findings_invalid"),
    (None, None, "report_missing"),
])
def test_home_is_judged_in_the_main_checkout(tmp_path, findings, report, why):
    root = tmp_path / "proj"
    root.mkdir()
    if findings is not None or report is not None:
        _write(root, findings, report)
    # The stored path is dead, as after every release.
    stored = f"{root}/.worktrees/card-c/scout/{FOLDER}/report.md"
    assert tidy.home_report(str(root), stored) == why


def test_a_copy_in_the_side_folder_alone_is_not_home(tmp_path):
    root = tmp_path / "proj"
    side = root / ".worktrees" / "card-c"
    stored = _write(side, _findings())
    assert tidy.home_report(str(root), stored) == "report_missing"
    for odd in ("", "/etc/passwd", f"/x/scout/{FOLDER}/other.md",
                "/x/scout/../report.md"):
        assert tidy.home_report(str(root), odd) == "report_missing", odd


def test_a_linked_report_is_not_home(tmp_path):
    root = tmp_path / "proj"
    path = _write(root, _findings(), None)
    outside = tmp_path / "secret.md"
    outside.write_text("words")
    os.symlink(outside, path)
    assert tidy.home_report(str(root), path) == "report_missing"


def test_only_a_dead_side_path_with_a_good_copy_is_mended(tmp_path):
    root = tmp_path / "proj"
    stored = f"{root}/.worktrees/card-c/scout/{FOLDER}/report.md"
    notes = f"From report: {stored}\nScouting idea: x\nmore"
    root.mkdir()
    assert tidy.home_line(str(root), notes) == ""
    home = _write(root, _findings())
    assert tidy.home_line(str(root), notes) == (
        f"From report: {os.path.realpath(home)}\nScouting idea: x\nmore")
    assert tidy.home_line(str(root), f"From report: {home}\nx") == ""
    assert tidy.home_line(str(root), "Look at " + stored) == ""
    _write(root / ".worktrees" / "card-c", _findings())
    assert tidy.home_line(str(root), notes) == "", "the folder still stands"
