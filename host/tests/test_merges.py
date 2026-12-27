"""`merges.py` — the pure half of review and merge.

The argv are pinned by shape (every one starts with `work_record._git`'s head,
`-d` never `-D`, `--ff-only`, `--no-ff` with `-m`), the parsers by real output,
and the git behaviour the daemon leans on by a real repository under
`tmp_path`: a detached `merge --no-ff` carries the history's subject and two
parents, `--ff-only` over a modified file the merge changes leaves bytes and
HEAD alone, a stale `update-ref` moves nothing, and `branch -d` refuses an
unmerged branch and succeeds after the fast-forward
(`docs/card-worktrees.md`, *Review and merge*).
"""

from __future__ import annotations

import os
import random
import re
import subprocess
import time

import pytest

from dark_army_daemon import merges, work_record, worktrees

HEAD = work_record._git("/r")


def _run(argv, check=True):
    done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=merges.merge_env())
    if check:
        assert done.returncode == 0, done.stderr
    return done


def _git(root, *args, check=True):
    done = subprocess.run(["git", "-C", str(root), *args],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=merges.merge_env())
    if check:
        assert done.returncode == 0, done.stderr
    return done.stdout.decode()


# --- the argv --------------------------------------------------------------------


def _every_argv():
    r, p = "/r", "/p"
    return {
        "head_branch": merges.argv_head_branch(r),
        "tip": merges.argv_tip(r, "refs/heads/main"),
        "merge_base": merges.argv_merge_base(r, "a", "b"),
        "ahead_behind": merges.argv_ahead_behind(r, "main", "card/x"),
        "log": merges.argv_log(r, "a", "b"),
        "numstat": merges.argv_numstat_range(r, "a", "b"),
        "file_diff": merges.argv_range_file_diff(r, "a", "b", "f.py"),
        "detach": merges.argv_checkout_detach(p, "abc"),
        "branch": merges.argv_checkout_branch(p, "card/x"),
        "merge": merges.argv_merge(p, "card/x", "Merge card/x: t"),
        "abort": merges.argv_merge_abort(p),
        "unmerged": merges.argv_unmerged(p),
        "status": merges.argv_status(p),
        "incoming": merges.argv_incoming(r, "a", "b"),
        "ff": merges.argv_ff(r, "abc"),
        "update_ref": merges.argv_update_ref(r, "main", "new", "old"),
        "delete": merges.argv_branch_delete(r, "card/x"),
        "git_path": merges.argv_git_path(p, "MERGE_HEAD", "rebase-merge"),
    }


def test_every_argv_starts_with_the_shared_git_head():
    for name, argv in _every_argv().items():
        assert argv[:4] == HEAD[:4], name
        assert "-C" in argv[:6], name
        assert argv[0] == "git" and "--no-optional-locks" in argv, name


def test_the_delete_is_the_safe_one_and_nothing_pushes_or_forces():
    argv = merges.argv_branch_delete("/r", "card/x")
    assert "-d" in argv and "-D" not in argv
    for name, argv in _every_argv().items():
        assert "push" not in argv, name
        assert "--force" not in argv and "-f" not in argv, name
        assert "-D" not in argv, name
        assert "reset" not in argv and "rebase" not in argv, name


def test_the_merge_is_always_a_commit_with_the_given_subject():
    argv = merges.argv_merge("/p", "card/x", "Merge card/x: t")
    assert "--no-ff" in argv and "-m" in argv
    assert argv[argv.index("-m") + 1] == "Merge card/x: t"
    assert argv[-1] == "card/x"


def test_the_trunk_moves_only_forward_or_from_its_old_value():
    assert "--ff-only" in merges.argv_ff("/r", "abc")
    argv = merges.argv_update_ref("/r", "main", "new", "old")
    assert argv[-3:] == ["refs/heads/main", "new", "old"]


def test_merge_env_keeps_git_from_opening_an_editor():
    env = merges.merge_env({"PATH": "/usr/bin"})
    assert env["GIT_EDITOR"] == "true"
    assert env["GIT_MERGE_AUTOEDIT"] == "no"
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_merges_py_names_no_subprocess_and_no_forbidden_flag():
    text = open(merges.__file__).read()
    assert "import subprocess" not in text
    assert text.count('"--ff-only"') == 1
    assert text.count('"--no-ff"') == 1
    for needle in ('"-D"', '"--force"', '"push"'):
        assert needle not in text, needle


# --- the names -------------------------------------------------------------------


def test_merge_subject_matches_the_history_and_clamps():
    card = {"id": "d5730b78-aaaa", "title": "  REVIEW   and\nMERGE  "}
    assert merges.merge_subject(card) == "Merge card/d5730b78: REVIEW and MERGE"
    long = merges.merge_subject({"id": "abcdef12", "title": "x" * 300})
    assert long.startswith("Merge card/abcdef12: ")
    assert len(long) <= len("Merge card/abcdef12: ") + merges.MAX_TITLE_CHARS
    assert merges.merge_subject({"id": "abcdef12", "title": ""}) \
        == "Merge card/abcdef12"


def test_merge_log_path_sits_beside_the_setup_log():
    path = merges.merge_log_path("/r", "d5730b78-aaaa")
    assert path == "/r/.worktrees/card-d5730b78.merge.log"
    assert os.path.dirname(path) == os.path.dirname(
        worktrees.setup_log_path("/r", "d5730b78-aaaa"))


def test_the_states_and_the_fix_states():
    assert merges.STATES == ("", "blocked", "conflict", "checks_failed",
                             "merged")
    assert set(merges.FIX_STATES) <= set(merges.STATES)
    assert merges.VERDICTS == ("", "ship", "stop")


# --- the parsers -----------------------------------------------------------------


def test_trunk_from():
    assert merges.trunk_from(b"origin/main\n") == "main"
    assert merges.trunk_from("origin/release/1") == "release/1"
    assert merges.trunk_from("main") == "main"
    assert merges.trunk_from("") == ""
    assert merges.trunk_from("a\nb") == ""


def test_is_tip():
    assert merges.is_tip("a" * 40)
    assert merges.is_tip("a" * 64)
    assert not merges.is_tip("A" * 40)
    assert not merges.is_tip("a" * 8)
    assert not merges.is_tip("")
    assert not merges.is_tip(None)


def test_parse_status_paths_modification_untracked_and_rename():
    data = (b" M a.txt\0?? new.txt\0R  moved.txt\0old.txt\0!! ignored\0"
            b"A  added.txt\0")
    assert merges.parse_status_paths(data) == [
        "a.txt", "new.txt", "moved.txt", "old.txt", "added.txt"]
    assert merges.parse_status_paths(b"") == []


def test_overlap_is_sorted_and_names_folders_that_meet_files():
    assert merges.overlap(["b", "a", "c"], ["a", "b", "z"]) == ["a", "b"]
    assert merges.overlap(["x"], ["y"]) == []
    assert merges.overlap(["dir"], ["dir/inner.txt"]) == ["dir"]
    assert merges.overlap(["dir/inner.txt"], ["dir"]) == ["dir/inner.txt"]
    assert merges.overlap([], ["a"]) == []


def test_listed_says_and_n_more():
    names = [f"f{i}" for i in range(merges.MAX_LISTED_PATHS + 3)]
    words = merges.listed(names)
    assert words.endswith("and 3 more")
    assert words.count(",") == merges.MAX_LISTED_PATHS - 1
    assert merges.listed(["a", "b"]) == "a, b"


def test_parse_worktree_branches_reads_names_not_counts():
    text = ("worktree /r\nHEAD abc\nbranch refs/heads/main\n\n"
            "worktree /private/tmp/baseline\nHEAD def\ndetached\n\n"
            "worktree /r/.worktrees/card-x\nHEAD 123\n"
            "branch refs/heads/card/x-y\n")
    got = merges.parse_worktree_branches(text)
    assert got[os.path.realpath("/r")] == "main"
    assert got[os.path.realpath("/private/tmp/baseline")] == ""
    assert got[os.path.realpath("/r/.worktrees/card-x")] == "card/x-y"


def test_parse_log_ahead_behind_and_caps():
    one = "a" * 40 + "\x1fAda\x1f1700000000\x1fFirst\x1e\n"
    two = "b" * 40 + "\x1fBob\x1f1700000100\x1fSecond\x1e\n"
    commits, cut = merges.parse_log(one + two)
    assert [c["subject"] for c in commits] == ["First", "Second"]
    assert commits[0] == {"sha8": "aaaaaaaa", "author": "Ada",
                          "at": 1700000000, "subject": "First"}
    assert cut is False
    many = one * (merges.MAX_COMMITS + 1)
    commits, cut = merges.parse_log(many)
    assert len(commits) == merges.MAX_COMMITS and cut is True
    assert merges.parse_ahead_behind("3\t2\n") == (3, 2)
    assert merges.parse_ahead_behind("garbage") == (0, 0)


def test_parse_numstat_z_counts_binaries_and_caps():
    data = b"3\t1\ta.py\0-\t-\timg.png\0notnumbers\tx\tz\0"
    rows, truncated, total = merges.parse_numstat_z(data)
    assert rows == [
        {"path": "a.py", "added": 3, "removed": 1, "binary": False,
         "is_test": False},
        {"path": "img.png", "added": 0, "removed": 0, "binary": True,
         "is_test": False}]
    assert truncated is False and total == 2
    big = b"".join(b"1\t0\tf%d\0" % i for i in range(work_record.MAX_FILES + 5))
    rows, truncated, total = merges.parse_numstat_z(big)
    assert len(rows) == work_record.MAX_FILES
    assert truncated is True and total == work_record.MAX_FILES + 5


def test_parse_numstat_z_lists_tests_first_and_stays_stable():
    data = (b"1\t0\tsrc/a.py\0" b"2\t0\ttests/test_b.py\0"
            b"1\t0\tsrc/c.py\0" b"-\t-\ttests/fixtures/x.png\0"
            b"3\t0\ttests/test_a.py\0")
    rows, truncated, total = merges.parse_numstat_z(data)
    assert [r["path"] for r in rows] == [
        "tests/test_b.py", "tests/fixtures/x.png", "tests/test_a.py",
        "src/a.py", "src/c.py"]
    assert [r["is_test"] for r in rows] == [True, True, True, False, False]
    assert rows[1]["binary"] is True
    assert all(set(r) == set(merges.FILE_ROW_KEYS) for r in rows)


def test_the_clamp_keeps_tests_that_came_last():
    data = b"".join(b"1\t0\tsrc/f%d.py\0" % i for i in range(250))
    data += b"".join(b"1\t0\ttests/test_%d.py\0" % i for i in range(3))
    rows, truncated, total = merges.parse_numstat_z(data)
    assert truncated is True and total == 253
    assert [r["path"] for r in rows[:3]] == [
        "tests/test_0.py", "tests/test_1.py", "tests/test_2.py"]


@pytest.mark.parametrize("path,want", [
    ("host/tests/test_a.py", True), ("host/dark_army_daemon/a.py", False),
    ("panel/Tests/BobPanelTests/XTests.swift", True),
    ("web/a.spec.ts", True), ("README.md", False)])
def test_is_test_path_through_merges(path, want):
    rows, _t, _n = merges.parse_numstat_z(("1\t0\t%s\0" % path).encode())
    assert rows[0]["is_test"] is want


@pytest.mark.parametrize("text,want", [
    ("VERDICT: SHIP\n\nlooks good", "ship"),
    ("VERDICT: STOP — it deletes the data", "stop"),
    ("verdict: stop", "stop"),
    ("\n\n  VERDICT:   Ship", "ship"),
    ("Looks fine.\nVERDICT: SHIP", ""),
    ("VERDICT: MAYBE", ""),
    ("VERDICTS: SHIP", ""),
    ("", ""),
])
def test_parse_verdict_reads_the_first_non_empty_line_only(text, want):
    assert merges.parse_verdict(text) == want


@pytest.mark.parametrize("text,verdict,wait", [
    ("VERDICT: SHIP\n\nfine", "ship", False),
    ("VERDICT: STOP — red", "stop", False),
    ("VERDICT: WAIT — the test queue is slow", "", True),
    ("\n  verdict: wait", "", True),
    ("VERDICT: WAITING", "", False),
    ("Looks fine.\nVERDICT: WAIT", "", False),
    ("", "", False),
])
def test_asked_to_wait_is_read_off_the_first_line_and_is_no_verdict(text, verdict,
                                                                    wait):
    assert merges.parse_verdict(text) == verdict
    assert merges.asked_to_wait(text) is wait
    if wait:
        assert merges.answer_unusable(text) == ""


def test_an_unreadable_answer_is_offered_all_three_forms():
    said = merges.answer_unusable("The queue is slow.\n**VERDICT: WAIT**")
    assert said == merges.REVIEW_NO_VERDICT_REFUSAL
    for words in ("`VERDICT: SHIP`", "`VERDICT: STOP`", "`VERDICT: WAIT`",
                  "only when a run never had its turn"):
        assert words in said


def test_a_slow_line_stop_has_its_own_cause():
    assert merges.unjudged_cause(merges.REVIEW_SLOW_LINE_NOTE) == "slow test line"


def test_review_current_and_notes():
    tip = "c" * 40
    assert merges.review_current(tip, tip)
    assert not merges.review_current(tip, "d" * 40)
    assert not merges.review_current("", "")
    assert "conflicts in a.py, b.py" in merges.conflict_note("main", ["a.py", "b.py"])
    note = merges.merged_note("main", "e" * 40, unchecked=True, folder_kept=True)
    assert note.startswith("Merged into main as eeeeeeee")
    assert merges.MERGED_UNCHECKED_NOTE in note
    assert merges.FOLDER_KEPT_SUFFIX in note and merges.BRANCH_KEPT_SUFFIX in note


def test_the_closed_key_sets_are_tuples_of_strings():
    for keys in (merges.CHANGES_KEYS, merges.COMMIT_KEYS, merges.FILE_ROW_KEYS,
                 merges.DIFF_KEYS, merges.REVIEW_KEYS):
        assert keys and all(isinstance(k, str) for k in keys)
    for key in ("branch_tip", "merge_offered", "merge_refusal", "review"):
        assert key in merges.CHANGES_KEYS


# --- a real repository through the argv ---------------------------------------


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "a.txt").write_text("one\n")
    (root / "b.txt").write_text("keep\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "first")
    return str(root)


def _branch_with_commit(repo, name="card/x-t", file="a.txt", text="two\n"):
    _git(repo, "branch", name)
    wt = os.path.join(repo, ".worktrees", "card-x")
    _git(repo, "worktree", "add", "-q", wt, name)
    with open(os.path.join(wt, file), "w") as fh:
        fh.write(text)
    _git(wt, "add", ".")
    _git(wt, "commit", "-q", "-m", "work")
    return wt


def test_a_detached_merge_has_the_subject_and_both_parents(repo):
    wt = _branch_with_commit(repo, file="new.txt", text="n\n")
    base = _git(repo, "rev-parse", "main").strip()
    tip = _git(repo, "rev-parse", "card/x-t").strip()
    # The trunk moves meanwhile.
    (open(os.path.join(repo, "b.txt"), "w")).write("moved\n")
    _git(repo, "commit", "-q", "-am", "main moved")
    base = _git(repo, "rev-parse", "main").strip()
    _git(wt, "checkout", "-q", "--detach", base)
    subject = merges.merge_subject({"id": "d5730b78-x", "title": "do it"})
    _run(merges.argv_merge(wt, tip, subject))
    assert _git(wt, "log", "-1", "--format=%s").strip() == subject
    parents = _git(wt, "rev-list", "--parents", "-1", "HEAD").split()
    assert parents[1:] == [base, tip]
    # The main checkout never held it until the move.
    assert _git(repo, "rev-parse", "main").strip() == base


def test_a_conflict_is_listed_and_the_abort_leaves_the_folder_clean(repo):
    wt = _branch_with_commit(repo, text="branch\n")
    (open(os.path.join(repo, "a.txt"), "w")).write("main\n")
    _git(repo, "commit", "-q", "-am", "main edit")
    base = _git(repo, "rev-parse", "main").strip()
    tip = _git(repo, "rev-parse", "card/x-t").strip()
    _git(wt, "checkout", "-q", "--detach", base)
    done = subprocess.run(merges.argv_merge(wt, tip, "Merge card/x: t"),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=merges.merge_env())
    assert done.returncode != 0
    listed = _run(merges.argv_unmerged(wt)).stdout
    assert merges.parse_paths_z(listed) == ["a.txt"]
    _run(merges.argv_merge_abort(wt))
    assert _run(merges.argv_status(wt)).stdout == b""
    _run(merges.argv_checkout_branch(wt, "card/x-t"))
    assert _git(wt, "rev-parse", "--abbrev-ref", "HEAD").strip() == "card/x-t"


def test_ff_only_over_a_modified_file_the_merge_changes_leaves_bytes_and_head(repo):
    wt = _branch_with_commit(repo)
    base = _git(repo, "rev-parse", "main").strip()
    tip = _git(repo, "rev-parse", "card/x-t").strip()
    _git(wt, "checkout", "-q", "--detach", base)
    _run(merges.argv_merge(wt, tip, "Merge card/x: t"))
    merge_tip = _git(wt, "rev-parse", "HEAD").strip()
    (open(os.path.join(repo, "a.txt"), "w")).write("unsaved\n")
    incoming = merges.parse_paths_z(
        _run(merges.argv_incoming(repo, base, merge_tip)).stdout)
    dirty = merges.parse_status_paths(_run(merges.argv_status(repo)).stdout)
    assert merges.overlap(dirty, incoming) == ["a.txt"]
    done = subprocess.run(merges.argv_ff(repo, merge_tip),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=merges.merge_env())
    assert done.returncode != 0
    assert open(os.path.join(repo, "a.txt")).read() == "unsaved\n"
    assert _git(repo, "rev-parse", "main").strip() == base


def test_ff_only_moves_main_and_leaves_an_untouched_dirty_file_alone(repo):
    wt = _branch_with_commit(repo)
    base = _git(repo, "rev-parse", "main").strip()
    tip = _git(repo, "rev-parse", "card/x-t").strip()
    _git(wt, "checkout", "-q", "--detach", base)
    _run(merges.argv_merge(wt, tip, "Merge card/x: t"))
    merge_tip = _git(wt, "rev-parse", "HEAD").strip()
    (open(os.path.join(repo, "b.txt"), "w")).write("unsaved b\n")
    (open(os.path.join(repo, "loose.txt"), "w")).write("untracked\n")
    _run(merges.argv_ff(repo, merge_tip))
    assert _git(repo, "rev-parse", "main").strip() == merge_tip
    assert open(os.path.join(repo, "b.txt")).read() == "unsaved b\n"
    assert open(os.path.join(repo, "loose.txt")).read() == "untracked\n"
    assert open(os.path.join(repo, "a.txt")).read() == "two\n"


def test_a_stale_update_ref_moves_nothing_and_a_fresh_one_moves(repo):
    wt = _branch_with_commit(repo)
    base = _git(repo, "rev-parse", "main").strip()
    tip = _git(repo, "rev-parse", "card/x-t").strip()
    stale = subprocess.run(
        merges.argv_update_ref(repo, "main", tip, "0" * 40),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=merges.merge_env())
    assert stale.returncode != 0
    assert _git(repo, "rev-parse", "main").strip() == base
    _run(merges.argv_update_ref(repo, "main", tip, base))
    assert _git(repo, "rev-parse", "main").strip() == tip
    assert wt  # the folder is untouched by the pointer move


def test_branch_d_refuses_unmerged_and_succeeds_after_the_ff(repo):
    wt = _branch_with_commit(repo)
    _git(wt, "checkout", "-q", "--detach")
    refused = subprocess.run(merges.argv_branch_delete(repo, "card/x-t"),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=merges.merge_env())
    assert refused.returncode != 0
    tip = _git(repo, "rev-parse", "card/x-t").strip()
    _run(merges.argv_ff(repo, tip))
    _run(merges.argv_branch_delete(repo, "card/x-t"))
    assert "card/x-t" not in _git(repo, "branch", "--list")


def test_log_numstat_and_ahead_behind_read_a_real_branch(repo):
    _branch_with_commit(repo, file="a.txt", text="two\nthree\n")
    base = _run(merges.argv_tip(repo, "refs/heads/main")).stdout.decode().strip()
    tip = _run(merges.argv_tip(repo, "refs/heads/card/x-t")).stdout.decode().strip()
    mb = _run(merges.argv_merge_base(repo, base, tip)).stdout.decode().strip()
    assert mb == base
    assert merges.parse_ahead_behind(
        _run(merges.argv_ahead_behind(repo, base, tip)).stdout) == (0, 1)
    commits, cut = merges.parse_log(_run(merges.argv_log(repo, mb, tip)).stdout)
    assert [c["subject"] for c in commits] == ["work"] and cut is False
    rows, _t, total = merges.parse_numstat_z(
        _run(merges.argv_numstat_range(repo, mb, tip)).stdout)
    assert rows == [{"path": "a.txt", "added": 2, "removed": 1, "binary": False,
                     "is_test": False}]
    assert total == 1
    text = _run(merges.argv_range_file_diff(repo, mb, tip, "a.txt")).stdout
    assert b"+three" in text


def test_git_path_names_the_marker_places(repo):
    out = _run(merges.argv_git_path(repo, "MERGE_HEAD", "rebase-merge")).stdout
    lines = out.decode().splitlines()
    assert len(lines) == 2
    assert lines[0].endswith("MERGE_HEAD") and lines[1].endswith("rebase-merge")


# --- the pull-request rubric ---------------------------------------------------

_TIP_A = "a" * 40
_BLOCK = ("VERDICT: SHIP\n"
          "Intent: the merge carries the review\n"
          "Door: two-way\n"
          "Cleanup: none\n"
          "System recap: daemon, board\n"
          "Risk: low\n"
          "\n"
          "The review itself.")


def test_parse_rubric_reads_a_complete_two_way_block():
    rubric, missing = merges.parse_rubric(_BLOCK)
    assert missing == ()
    assert rubric == {"intent": "the merge carries the review",
                      "door": "two-way", "cleanup": "none", "delete": "",
                      "recap": "daemon, board", "risk": "low"}
    assert set(rubric) == set(merges.RUBRIC_KEYS)


def test_parse_rubric_skips_blank_lines_and_tolerates_bullets_and_bold():
    text = ("\nVERDICT: SHIP\n\n\n"
            "- **Intent:** a thing\n"
            "* **Door:** One way — a stored shape\n"
            "**Cleanup:** needed\n"
            "- What-To-Delete: the old flag\n"
            "- Recap: board\n"
            "- RISK: medium\n")
    rubric, missing = merges.parse_rubric(text)
    assert missing == ()
    assert rubric["door"] == "one-way"
    assert rubric["cleanup"] == "needed"
    assert rubric["delete"] == "the old flag"
    assert rubric["recap"] == "board" and rubric["risk"] == "medium"


@pytest.mark.parametrize("drop,want", [
    ("Door: two-way\n", ("Door",)),
    ("Risk: low\n", ("Risk",)),
    ("Intent: the merge carries the review\n", ("Intent",)),
])
def test_parse_rubric_names_each_missing_field(drop, want):
    rubric, missing = merges.parse_rubric(_BLOCK.replace(drop, ""))
    assert missing == want


def test_parse_rubric_refuses_a_door_outside_the_closed_set():
    _r, missing = merges.parse_rubric(_BLOCK.replace("two-way", "maybe"))
    assert missing == ("Door",)


def test_parse_rubric_needed_cleanup_wants_what_to_delete():
    _r, missing = merges.parse_rubric(
        _BLOCK.replace("Cleanup: none", "Cleanup: needed"))
    assert missing == ("What to delete",)
    _r, missing = merges.parse_rubric(_BLOCK.replace(
        "Cleanup: none", "Cleanup: needed\nWhat to delete: none"))
    assert missing == ("What to delete",)


def test_parse_rubric_wants_the_verdict_first_and_the_block_under_it():
    assert merges.parse_rubric("Looks fine.\nVERDICT: SHIP\nDoor: two-way") \
        == ({}, ("verdict",))
    assert merges.parse_rubric("") == ({}, ("verdict",))
    # A block separated from the verdict by prose is not the block.
    _r, missing = merges.parse_rubric(
        "VERDICT: SHIP\nAll good.\n\nIntent: x\nDoor: two-way")
    assert "Door" in missing


def test_parse_rubric_clamps_each_field():
    rubric, _m = merges.parse_rubric(
        _BLOCK.replace("daemon, board", "x" * 1000))
    assert len(rubric["recap"]) == merges.RUBRIC_FIELD_MAX_CHARS
    assert rubric["recap"].endswith("…")


def test_settle_door_raises_and_never_lowers_the_rubric():
    two = {"door": "two-way"}
    assert merges.settle_door(two, "one-way")["door"] == "one-way"
    assert merges.settle_door(two, "one-way")["answered_door"] == "two-way"
    assert merges.settle_door({"door": "one-way"}, "two-way")["door"] \
        == "one-way"
    assert merges.settle_door(two, "")["door"] == "two-way"
    assert merges.settle_door(two, "<two-way | one-way>")["door"] == "two-way"


def test_rubric_json_round_trips_and_load_rubric_guards_the_tip():
    rubric, _m = merges.parse_rubric(_BLOCK)
    text = merges.rubric_json(merges.settle_door(rubric, "one-way"),
                              _TIP_A, "one-way")
    assert len(text) <= merges.MAX_RUBRIC_JSON_CHARS
    loaded = merges.load_rubric(text, _TIP_A)
    assert loaded["door"] == "one-way" and loaded["intent"] == rubric["intent"]
    assert loaded["plan_door"] == "one-way"
    # Another tip, bad JSON, a non-object, an out-of-set door: nothing.
    assert merges.load_rubric(text, "b" * 40) == {}
    assert merges.load_rubric("{nope", _TIP_A) == {}
    assert merges.load_rubric("[1]", _TIP_A) == {}
    assert merges.load_rubric(text.replace('"one-way"', '"sideways"'),
                              _TIP_A) == {}
    assert merges.load_rubric("", _TIP_A) == {}


def test_rubric_lines_say_the_door_and_the_plan_kept_it():
    rubric, _m = merges.parse_rubric(_BLOCK)
    text = merges.rubric_json(merges.settle_door(rubric, "one-way"),
                              _TIP_A, "one-way")
    lines = merges.rubric_lines(merges.load_rubric(text, _TIP_A))
    assert lines[0] == "Intent: the merge carries the review"
    assert lines[1].startswith("Door: one-way")
    assert "Cleanup: none" in lines
    assert lines[-1] == merges.PLAN_ONE_WAY_KEPT_LINE
    plain = merges.rubric_lines(merges.load_rubric(
        merges.rubric_json(rubric, _TIP_A, ""), _TIP_A))
    assert plain[1] == "Door: two-way — cheap to reverse"
    assert merges.PLAN_ONE_WAY_KEPT_LINE not in plain
    assert merges.rubric_lines({}) == []


def test_public_text_replaces_paths_and_the_subjects_words():
    got = merges.public_text(
        "see /Users/x/a.py and ~/k plus /private/tmp/y,\nthen Merge card/ab12:"
        " and Merge branch 'card/x'\x1b[31m‮")
    assert "/Users" not in got and "~/k" not in got and "/private" not in got
    assert got.count("<path>") == 3
    assert "Merge card/" not in got and "merge of card/ab12:" in got
    assert "Merge branch '" not in got
    assert "\n" not in got and "\x1b" not in got and "‮" not in got
    assert len(merges.public_text("y" * 999)) == merges.RUBRIC_FIELD_MAX_CHARS


def _reviewed_card(verdict="ship", door="two-way", tip=_TIP_A, rubric=True):
    card = {"id": "d5730b78aa", "title": "do it", "review_verdict": verdict,
            "review_tip": tip}
    if rubric:
        parsed, _m = merges.parse_rubric(
            _BLOCK.replace("two-way", door).replace(
                "Cleanup: none", "Cleanup: needed\nWhat to delete: flag"))
        card["review_rubric"] = merges.rubric_json(parsed, tip, "")
    return card


def test_merge_body_carries_paragraphs_and_trailers_for_a_current_ship():
    body = merges.merge_body(_reviewed_card(door="one-way"), _TIP_A)
    paragraphs = body.split("\n\n")
    assert paragraphs[0] == "the merge carries the review"
    assert paragraphs[1] == "daemon, board"
    assert paragraphs[2].splitlines() == [
        "Card: d5730b78aa", "Review: SHIP", f"Reviewed-Tip: {_TIP_A}",
        "Door: one-way", "Cleanup: needed", "What-To-Delete: flag",
        "Risk: low"]
    assert "Merge card/" not in body


def test_merge_body_says_review_none_unless_the_verdict_is_current():
    stale = merges.merge_body(_reviewed_card(), "b" * 40)
    assert stale == "Card: d5730b78aa\nReview: none"
    never = merges.merge_body({"id": "d5730b78aa"}, _TIP_A)
    assert never == "Card: d5730b78aa\nReview: none"


def test_merge_body_for_a_current_stop_and_a_verdict_without_a_rubric():
    stop = merges.merge_body(_reviewed_card(verdict="stop"), _TIP_A)
    assert "Review: STOP" in stop.splitlines()
    bare = merges.merge_body(_reviewed_card(rubric=False), _TIP_A)
    assert bare.splitlines() == ["Card: d5730b78aa", "Review: SHIP",
                                 f"Reviewed-Tip: {_TIP_A}"]


def test_merge_body_clamp_keeps_the_trailers_whole():
    card = _reviewed_card()
    parsed, _m = merges.parse_rubric(_BLOCK)
    parsed["intent"] = "i" * merges.RUBRIC_FIELD_MAX_CHARS
    parsed["recap"] = "r" * merges.RUBRIC_FIELD_MAX_CHARS
    card["review_rubric"] = merges.rubric_json(parsed, _TIP_A, "")
    saved = merges.MAX_BODY_CHARS
    try:
        merges.MAX_BODY_CHARS = 400
        body = merges.merge_body(card, _TIP_A)
    finally:
        merges.MAX_BODY_CHARS = saved
    assert len(body) <= 400
    assert body.endswith("Risk: low")
    assert "Review: SHIP" in body and "Door: two-way" in body


def test_public_text_drops_url_userinfo_and_replaces_emails():
    assert merges.public_text("https://rob:pw@example.com/x") \
        == "https://example.com/x"
    assert merges.public_text("https://a@b@localhost/x") \
        == "https://localhost/x"
    assert merges.public_text("mail rob@example.com.") == "mail <email>."
    assert merges.public_text("a.b+c@sub.example.co.uk") == "<email>"
    for spared in ("bunx gitnexus@latest", "pkg@1.2.3", "@types/node",
                   "icon@2x.png"):
        assert merges.public_text(spared) == spared


def test_public_text_replaces_ipv4_and_home_network_names():
    for raw, want in (
            ("at 192.168.1.20.", "at <address>."),
            ("10.0.0.1:8080/x", "<address>/x"),
            ("robs-mbp.local", "<host>"),
            ("nas.lan:5000", "<host>"),
            ("x.home.arpa", "<host>"),
            ("printer.internal,", "<host>,"),
            ("ssh://git@host.lan/x", "ssh://<host>/x"),
            ("17.0.1.2", "<address>")):
        assert merges.public_text(raw) == want, raw
    for spared in ("version 1.2.3", "1.2.3.4.5", "999.1.1.1", "v10.0.0.1",
                   "settings.local.json", "go home."):
        assert merges.public_text(spared) == spared


def test_public_text_rewrites_every_issue_reference():
    cases = (
        ("Fixes #12", "Fixes issue 12"),
        ("closes: #3 and GH-4", "closes: issue 3 and issue 4"),
        ("o/r#12", "o/r issue 12"),
        ("see https://github.com/o/r/issues/12#c1", "see o/r issue 12"),
        ("https://github.com/o/r/pull/12, then", "o/r issue 12, then"),
        ("see https://github.com/o/r/issues/12.", "see o/r issue 12."),
        ("#1 priority", "issue 1 priority"))
    for raw, want in cases:
        got = merges.public_text(raw)
        assert got == want, raw
        assert not re.search(r"(^|\s)#\d", got)
    for spared in ("C# code", "&#123;", "#12abc",
                   "https://example.com/page#12"):
        assert merges.public_text(spared) == spared


def test_public_text_is_idempotent():
    mixed = ("see /Users/x/a.py, mail rob@example.com via "
             "https://rob:pw@example.com/x at 10.0.0.1:22 on nas.local; "
             "Fixes #12, o/r#3, GH-4, https://github.com/o/r/issues/5 "
             "after Merge card/ab12:")
    once = merges.public_text(mixed)
    assert merges.public_text(once) == once


#: CPU time, never the wall clock: a loaded CI runner stalls a test, and only
#: a quadratic pattern (minutes on these inputs) spends this much work.
_SCRUB_CPU_SECONDS = 3.0


def test_public_text_stays_fast_on_long_runs():
    for raw in ("a." * 50000, "a-" * 50000 + "@x", "a@" * 50000,
                "1." * 50000, "x://" * 30000, "a/" * 50000,
                "a.b/" * 25000, "#1" * 50000,
                "github.com/o/r/issues/1/" + "." * 50000 + " x"):
        began = time.process_time()
        got = merges.public_text(raw)
        assert time.process_time() - began < _SCRUB_CPU_SECONDS, raw[:20]
        assert len(got) <= merges.RUBRIC_FIELD_MAX_CHARS


def test_public_text_rewrites_every_slash_joined_number():
    for raw, want in (
            ("#12/#13", "issue 12/issue 13"),
            ("fixes #12/#13/#14", "fixes issue 12/issue 13/issue 14"),
            ("o/r#12/#14", "o/r issue 12/issue 14"),
            ("GH-4/#5", "issue 4/issue 5")):
        assert merges.public_text(raw) == want, raw
    answer = _BLOCK.replace("Risk: low", "Risk: #12/#13")
    assert merges.scrub_tally(answer) == (2, "issue_ref")


def test_public_text_reaches_a_repository_after_a_colon_or_a_dot_name():
    for raw, want in (
            ("x:o/r#12", "x:o/r issue 12"),
            ("Fixes:o/r#12", "Fixes:o/r issue 12"),
            ("o/.github#12", "o/.github issue 12"),
            ("o/_repo#12", "o/_repo issue 12"),
            ("_o/r#12_", "_o/r issue 12_")):
        assert merges.public_text(raw) == want, raw
    for spared in ("https://example.com/page#12",
                   "https://example.com:8080/a/b#12",
                   "example.com:8080/x#1"):
        assert merges.public_text(spared) == spared


def test_public_text_scrubs_through_underscores_and_hyphens():
    for raw, want in (
            ("_rob@example.com_", "<email>_"),
            ("__rob@example.com__", "<email>__"),
            ("rob@example.com-based", "<email>-based"),
            ("_192.168.1.20_", "_<address>_"),
            ("_nas.local_", "_<host>_"),
            ("nas.local-only", "<host>-only"),
            ("_#12_", "_issue 12_"),
            ("_GH-12", "_issue 12")):
        assert merges.public_text(raw) == want, raw
    for spared in ("settings.local.json", "v10.0.0.1", "icon@2x.png",
                   "#12abc", "my.home-assistant.io"):
        assert merges.public_text(spared) == spared


def test_public_text_leaves_a_name_a_bracket_follows():
    for spared in ("Path.home()", "threading.local()", "see x.internal()."):
        assert merges.public_text(spared) == spared


def test_public_text_scrubs_a_path_written_against_a_replacement():
    for raw, want in (
            ("see 10.0.0.1~/x", "see <address><path>"),
            ("nas.lan~/x", "<host><path>"),
            ("a@b.com~/x", "<email><path>")):
        once = merges.public_text(raw)
        assert once == want, raw
        assert merges.public_text(once) == once
    once = merges.public_text("#12~/x")
    assert once == "issue 12~/x" or merges.public_text(once) == once


def test_public_text_is_idempotent_on_glued_pieces():
    pieces = ("10.0.0.1", "nas.local", "a@b.com", "#12", "GH-3", "o/r", "/",
              "~/x", "_", "-", ".", ":", " ", "(", "https://", "u:p@",
              "github.com/o/r/issues/4", "/tmp/a", "$HOME/y", "8080")
    chooser = random.Random(7)
    for _ in range(20000):
        raw = "".join(chooser.choice(pieces)
                      for _n in range(chooser.randint(1, 6)))
        once = merges.public_text(raw)
        assert merges.public_text(once) == once, raw


def test_public_text_is_idempotent_on_glued_names_and_addresses():
    for raw in ("x.home_x.home", "@host.lan_x.home", "a@b.com_10.0.0.1a@b.com",
                "u:p@1.#12", "x.home-a_x.home",
                ".GH-3-nas.local$HOME/y", ".GH-3.nas.local)>"):
        once = merges.public_text(raw)
        assert merges.public_text(once) == once, raw


def test_public_text_leaves_identifiers_that_start_like_a_home_name():
    for spared in ("self.local_port", "paths.local_model", "card.home_path",
                   "self.internal_state", "self.local__port"):
        assert merges.public_text(spared) == spared
    for raw, want in (("_nas.local_", "_<host>_"),
                      ("__nas.local__", "__<host>__"),
                      ("a.lan_b.lan_c.lan", "<host>_<host>_<host>")):
        assert merges.public_text(raw) == want, raw


def test_public_text_keeps_a_fragment_on_a_path_with_underscores():
    for spared in ("https://example.com/user_guide/setup#2",
                   "https://docs.python.org/3/library/asyncio_task/index#3",
                   "https://example.com/_private/x#1",
                   "https://example.com/a__b/c#1",
                   "https://my_host.com/page#12",
                   "https://example.com/page_#12",
                   "https://example.com/page__#12"):
        assert merges.public_text(spared) == spared
    for raw, want in (("_o/r#12_", "_o/r issue 12_"),
                      ("__o/r#12", "__o/r issue 12"),
                      ("_#12_", "_issue 12_")):
        assert merges.public_text(raw) == want, raw


def test_public_text_spares_only_an_empty_call():
    for spared in ("Path.home()", "threading.local()"):
        assert merges.public_text(spared) == spared
    assert merges.public_text("nas.local(the NAS)") == "<host>(the NAS)"


def test_public_text_stays_fast_on_underscore_and_chain_runs():
    for raw in ("a_" * 50000, "_" * 50000, "#1/" * 30000, "a-" * 50000,
                "_a." * 30000, "a_a@" * 30000, "a_o/" * 30000,
                "x.home-" * 20000, "_1.1.1.1" * 15000, "_#1" * 30000):
        began = time.process_time()
        merges.public_text(raw)
        assert time.process_time() - began < _SCRUB_CPU_SECONDS, raw[:20]


def _leaky_answer():
    return (_BLOCK
            .replace("the merge carries the review",
                     "mail rob@example.com, Fixes #12")
            .replace("Risk: low", "Risk: 192.168.1.20 is exposed")
            .replace("Cleanup: none",
                     "Cleanup: needed\nWhat to delete: the nas.local entry"))


def test_merge_body_scrubs_reviewer_text_end_to_end():
    parsed, missing = merges.parse_rubric(_leaky_answer())
    assert not missing
    card = {"id": "d5730b78aa", "review_verdict": "ship",
            "review_tip": _TIP_A,
            "review_rubric": merges.rubric_json(parsed, _TIP_A, "")}
    body = merges.merge_body(card, _TIP_A)
    for wanted in ("<email>", "issue 12", "<address>", "<host>"):
        assert wanted in body
    assert "@" not in body and "#1" not in body
    for trailer in ("Card: d5730b78aa", "Review: SHIP",
                    f"Reviewed-Tip: {_TIP_A}"):
        assert trailer in body.splitlines()


def test_scrub_tally_counts_what_the_merge_body_will_have_replaced():
    assert merges.scrub_tally(_leaky_answer()) == (4, "mixed")
    one = _BLOCK.replace("Risk: low", "Risk: #3 and #4")
    assert merges.scrub_tally(one) == (2, "issue_ref")
    for word, kind in (("https://a:b@example.com", "credential"),
                       ("a@example.com", "email"), ("10.1.1.1", "address"),
                       ("nas.lan", "host")):
        text = _BLOCK.replace("Risk: low", f"Risk: {word}")
        assert merges.scrub_tally(text) == (1, kind)
    # Paths and prose outside the form are not counted.
    clean = _BLOCK.replace("Risk: low", "Risk: /Users/x/a") + "\n\nsee #9"
    assert merges.scrub_tally(clean) == (0, "")
    assert merges.scrub_tally("no verdict here #1") == (0, "")


def test_argv_merge_with_and_without_a_body():
    subject = merges.merge_subject({"id": "d5730b78aa", "title": "do it"})
    bare = merges.argv_merge("/p", "b", subject)
    assert bare.count("-m") == 1 and bare[-1] == "b"
    full = merges.argv_merge("/p", "b", subject, body="x")
    assert full[full.index("-m") + 1] == subject
    assert full.count("-m") == 2 and full[-1] == "b"
    assert full[-3:] == ["-m", "x", "b"]
    # A person's `merge.log` never appends a summary after the trailers.
    assert "--no-log" in bare and "--no-log" in full
    assert full.index("--no-log") < full.index("-m")


def test_a_real_merge_with_the_rubric_body_keeps_the_subject_and_trailers(repo):
    wt = _branch_with_commit(repo, file="new.txt", text="n\n")
    tip = _git(repo, "rev-parse", "card/x-t").strip()
    base = _git(repo, "rev-parse", "main").strip()
    _git(wt, "checkout", "-q", "--detach", base)
    card = _reviewed_card(door="one-way", tip=tip)
    subject = merges.merge_subject(card)
    _run(merges.argv_merge(wt, tip, subject,
                           body=merges.merge_body(card, tip)))
    assert _git(wt, "log", "-1", "--format=%s").strip() == subject
    door = _git(wt, "log", "-1",
                "--format=%(trailers:key=Door,valueonly)").strip()
    assert door == "one-way"
    assert _git(wt, "log", "-1",
                "--format=%(trailers:key=Review,valueonly)").strip() == "SHIP"
    # `argv_landed` still finds it by the subject alone.
    head = _git(wt, "rev-parse", "HEAD").strip()
    found = _run(merges.argv_landed(wt, "HEAD", "card/d5730b78-do-it"))
    assert found.stdout.decode().strip() == head


def test_a_real_merge_under_merge_log_still_reads_the_trailers(repo):
    """`merge.log=true` in the person's config would append a commit summary
    after the trailers; `--no-log` keeps them the message's last paragraph."""
    _git(repo, "config", "merge.log", "true")
    wt = _branch_with_commit(repo, file="new.txt", text="n\n")
    tip = _git(repo, "rev-parse", "card/x-t").strip()
    base = _git(repo, "rev-parse", "main").strip()
    _git(wt, "checkout", "-q", "--detach", base)
    card = _reviewed_card(door="one-way", tip=tip)
    _run(merges.argv_merge(wt, tip, merges.merge_subject(card),
                           body=merges.merge_body(card, tip)))
    assert "* " not in _git(wt, "log", "-1", "--format=%b")
    assert _git(wt, "log", "-1",
                "--format=%(trailers:key=Door,valueonly)").strip() == "one-way"


def test_parse_rubric_takes_backticks_and_numbered_lines():
    text = ("VERDICT: SHIP\n"
            "1. `Intent:` the point\n"
            "2. `Door: two-way`\n"
            "3. Cleanup: `none`\n"
            "4. `System recap:` the board\n"
            "5. **`Risk:`** low\n")
    rubric, missing = merges.parse_rubric(text)
    assert missing == ()
    assert rubric["intent"] == "the point" and rubric["door"] == "two-way"
    assert rubric["cleanup"] == "none" and rubric["recap"] == "the board"
    assert rubric["risk"] == "low"


def test_parse_rubric_reads_across_single_blank_lines_and_stops_at_prose():
    text = ("VERDICT: SHIP\n\n"
            "Intent: the point\n\n"
            "Door: two-way\n\n"
            "Cleanup: none\n"
            "System recap: the board\n\n"
            "Risk: low\n\n"
            "The account begins here.\n"
            "Door: one-way\n")
    rubric, missing = merges.parse_rubric(text)
    assert missing == ()
    assert rubric["door"] == "two-way"
    # Two blank lines end the block.
    _r, missing = merges.parse_rubric(
        "VERDICT: SHIP\nIntent: x\n\n\nDoor: two-way")
    assert "Door" in missing


@pytest.mark.parametrize("indent", ["  ", ""])
def test_parse_rubric_joins_a_hard_wrapped_value(indent):
    text = ("VERDICT: SHIP\n"
            "Intent: stamp the review's form on the merge commit so the\n"
            f"{indent}outcome travels with the push\n"
            "Door: two-way\nCleanup: none\nSystem recap: daemon\nRisk: low")
    rubric, missing = merges.parse_rubric(text)
    assert missing == ()
    assert rubric["intent"] == ("stamp the review's form on the merge commit "
                                "so the outcome travels with the push")
    assert rubric["door"] == "two-way" and rubric["risk"] == "low"
    # A wrap still answers to the field's cap.
    _r, _m = merges.parse_rubric("VERDICT: SHIP\nIntent: a\n" + "b " * 999)
    assert len(_r["intent"]) == merges.RUBRIC_FIELD_MAX_CHARS


@pytest.mark.parametrize("after", [
    "## Findings\n| # | Grade |\n|---|---|",
    "---\nThe review found nothing.",
    "**Account**\nI merged main.",
    "> quoted\n- a bullet",
    "1. first item",
    "```\ncode\n```",
])
def test_parse_rubric_markdown_after_a_field_ends_the_block(after):
    text = ("VERDICT: SHIP\nIntent: the point\nDoor: two-way\n"
            "Cleanup: none\nSystem recap: the board\nRisk: low\n" + after)
    rubric, missing = merges.parse_rubric(text)
    assert missing == ()
    assert rubric["risk"] == "low"
    assert rubric["intent"] == "the point" and rubric["door"] == "two-way"
    assert rubric["cleanup"] == "none" and rubric["recap"] == "the board"


def test_parse_rubric_wrapped_lines_do_not_count_against_the_line_cap():
    wrapped = "".join(f"  wrapped line {n}\n" for n in range(10))
    text = ("VERDICT: SHIP\nIntent: a long intent\n" + wrapped +
            "Door: two-way\nCleanup: none\nSystem recap: daemon\n"
            "Risk: low")
    rubric, missing = merges.parse_rubric(text)
    assert missing == ()
    assert rubric["risk"] == "low"
    assert rubric["intent"].startswith("a long intent wrapped line 0")


def test_public_text_keeps_relative_paths_urls_and_tildes_in_words():
    for text in ("delete host/tmp/cache and panel/var/x", "build/Tmp/x",
                 "about ~5/10 tests", "https://example.com/home/docs"):
        assert merges.public_text(text) == text
    assert merges.public_text("/Users/x/y") == "<path>"
    assert merges.public_text("~/x") == "<path>"
    assert merges.public_text("(/private/tmp/x)") == "(<path>)"


def test_public_text_scrub_reaches_every_spelling_of_a_private_path():
    got = merges.public_text(
        "a/Users/r/x and /USERS/q and $HOME/k and ${HOME}/z and ~bob/y")
    assert got == "a<path> and <path> and <path> and <path> and <path>"
    # `/Users/` and `/Volumes/` in any case, wherever they start.
    for text in ("file:///users/rob/x", "a:/users/rob", "x/USERS/rob",
                 "api/users/list", "v/volumes/disk/x"):
        assert "<path>" in merges.public_text(text), text
        assert "rob" not in merges.public_text(text)
    # Every invisible format character goes, not only direction overrides.
    assert merges.public_text("a\u200db\u2066c\ufeffd") == "abcd"


def test_the_branch_of_a_group_is_made_at_a_tip():
    argv = merges.argv_branch_create("/r", "review-batch/01234567", "a" * 40)
    assert argv[-3:] == ["branch", "review-batch/01234567", "a" * 40]


def test_only_repairs_lines_for_members_are_named():
    log = b"fix\n\nRepairs: 0a1b2c3d\n\x1eother\n\nRepairs: ffffffff\n\x1e"
    assert merges.parse_repairs(log) == {"0a1b2c3d", "ffffffff"}


# --- a passed review kept over a stop that was the machine's -----------------

_KEPT_TIP = "a" * 40
_KEPT_CARD = {"review_verdict": "ship", "review_tip": _KEPT_TIP,
              "merge_state": "blocked", "merge_note": "Busy."}
_KEPT_RECORD = {"cause": "lock", "tip": _KEPT_TIP, "note": "Busy."}


@pytest.mark.parametrize("cause", ["lock", "timed_out", "moved"])
def test_kept_review_holds_for_the_three_causes(cause):
    assert merges.kept_review(_KEPT_CARD,
                              {**_KEPT_RECORD, "cause": cause}) == cause


@pytest.mark.parametrize("card, record", [
    ({}, {"cause": "red"}), ({}, {"cause": ""}), ({}, {"cause": ["lock"]}),
    ({"review_verdict": "stop"}, {}), ({"review_verdict": ""}, {}),
    ({"merge_state": ""}, {}), ({"merge_state": "conflict"}, {}),
    ({"merge_state": "checks_failed"}, {}), ({"merge_state": "merged"}, {}),
    ({"review_tip": "b" * 40}, {}), ({}, {"tip": "b" * 40}),
    ({"review_tip": "a" * 8}, {"tip": "a" * 8}),
    ({"review_tip": ""}, {"tip": ""}),
    ({"merge_note": "Another stop."}, {}), ({"merge_note": ""}, {"note": ""}),
])
def test_kept_review_needs_every_condition(card, record):
    assert merges.kept_review({**_KEPT_CARD, **card},
                              {**_KEPT_RECORD, **record}) == ""


@pytest.mark.parametrize("card, record", [
    (None, _KEPT_RECORD), (_KEPT_CARD, None), (_KEPT_CARD, []),
    (_KEPT_CARD, {})])
def test_kept_review_reads_nothing_as_no(card, record):
    assert merges.kept_review(card, record) == ""
