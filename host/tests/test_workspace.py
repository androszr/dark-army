import json
import os

from dark_army_daemon import enrollment
from dark_army_daemon import paths
from dark_army_daemon import workspace as ws


REPO = "/Users/bob/Code/work/dark-army"


def enrol(*roots):
    """Seed the tmp ledger with these roots and drop the memoised parse."""
    paths.ENROLLMENT_PATH.parent.mkdir(parents=True, exist_ok=True)
    paths.ENROLLMENT_PATH.write_text(json.dumps({
        "version": 1,
        "projects": [{"root": r, "digest": "x", "label": "IGNORED"}
                     for r in roots],
    }))
    enrollment.invalidate()


def real_dir(tmp_path, name):
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    return os.path.realpath(str(d))


# ---- the rungs below enrolment ---------------------------------------------


def test_statusline_project_dir_is_the_next_rung():
    metrics = {"project_dir": REPO}
    assert ws.project_label("/private/tmp/somewhere/else", metrics) == "dark-army"


def test_git_worktree_backs_up_project_dir():
    metrics = {"project_dir": "", "git_worktree": REPO}
    assert ws.project_label("/private/tmp/somewhere/else", metrics) == "dark-army"


def test_no_enrolment_and_no_metrics_is_the_basename():
    assert ws.project_label(REPO + "/host") == "host"


def test_no_cwd_keeps_whatever_the_row_had():
    """A background agent the reconciler knows only by name must not come out of
    this less labelled than it went in."""
    assert ws.project_label("", None, "some-project") == "some-project"
    assert ws.project_label(None, None, "some-project") == "some-project"


# ---- the enrolment rungs ---------------------------------------------------


def test_a_cwd_deep_inside_an_enrolled_root_takes_the_folders_name(tmp_path):
    root = real_dir(tmp_path, "finance-demo")
    os.makedirs(os.path.join(root, "a/b/c"), exist_ok=True)
    enrol(root)
    assert ws.project_label(root) == "finance-demo"
    assert ws.project_label(os.path.join(root, "a/b/c")) == "finance-demo"


def test_a_card_worktree_resolves_to_its_checkout(tmp_path):
    root = real_dir(tmp_path, "finance-demo")
    wt = os.path.join(root, ".worktrees", "card-abcd1234")
    os.makedirs(wt, exist_ok=True)
    enrol(root)
    assert ws.project_label(wt) == "finance-demo"


def test_the_ledgers_stored_label_is_ignored(tmp_path):
    """A hand-edited ledger label must not become a renaming affordance."""
    root = real_dir(tmp_path, "finance-demo")
    enrol(root)
    assert ws.project_label(root) == "finance-demo"


def test_a_scratchpad_path_matches_an_enrolled_root(tmp_path):
    root = real_dir(tmp_path, "finance-demo")
    enrol(root)
    scratch = "/private/tmp/claude-501/" + root.replace(os.sep, "-") + "/abc"
    assert ws.project_label(scratch) == "finance-demo"


def test_a_scratchpad_of_an_unenrolled_project_falls_through():
    mangled = REPO.replace("/", "-")
    cwd = f"/private/tmp/claude-501/{mangled}/b942c2a8-e7c8/scratchpad"
    assert ws.project_label(cwd) == "scratchpad"


def test_nested_enrolled_roots_resolve_to_the_inner_one(tmp_path):
    outer = real_dir(tmp_path, "dark-army")
    inner = real_dir(tmp_path, "dark-army/host")
    enrol(outer, inner)
    assert ws.project_label(inner + "/tests") == "host"
    assert ws.project_label(outer + "/panel") == "dark-army"


def test_a_cwd_outside_every_enrolled_root_is_its_basename(tmp_path):
    enrol(real_dir(tmp_path, "finance-demo"))
    assert ws.project_label("/somewhere/else/entirely") == "entirely"


def test_an_empty_cwd_still_returns_the_callers_fallback(tmp_path):
    enrol(real_dir(tmp_path, "finance-demo"))
    assert ws.project_label("", None, "some-project") == "some-project"
