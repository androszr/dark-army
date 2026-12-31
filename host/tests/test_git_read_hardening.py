"""Dark Army's background git reads ignore a project's program-running local
config (a file-watcher, a signature checker, an outside diff program, a text
converter); the actions a person presses keep the project's own config and
hooks. Argv pins, an AST guard, and marker-file tests against real git."""
from __future__ import annotations

import ast
import inspect
import os
import stat
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import (branch_merges, cpu_watch, deploys, enrollment,
                              feature_flags, merges, project_git, work_record,
                              worktrees)

DAEMON = Path(work_record.__file__).parent
ROOT = "/r"

READS = {
    work_record: ["argv_baseline", "argv_numstat", "argv_untracked",
                  "argv_file_diff", "argv_new_file_diff", "argv_upstream",
                  "argv_ahead", "argv_version_tags", "argv_status",
                  "argv_subjects", "argv_main_since"],
    merges: ["argv_head_branch", "argv_tip", "argv_landed", "argv_merge_base",
             "argv_ahead_behind", "argv_log", "argv_numstat_range",
             "argv_range_file_diff", "argv_unmerged", "argv_status",
             "argv_incoming", "argv_stash_count", "argv_carry_check",
             "argv_trial_merge", "argv_ls_files_tagged", "argv_git_path",
             "argv_status_tracked", "argv_raw_diff", "argv_file_patch",
             "argv_added_paths", "argv_batch_own"],
    worktrees: ["argv_remote_url", "argv_base_ref", "argv_branch_exists",
                "argv_any_commit", "argv_is_ancestor", "argv_setup_status",
                "argv_index_dotfiles", "argv_worktree_list",
                "argv_crew_output", "argv_exclude_path", "argv_pack_status",
                "argv_ls_files", "argv_ls_files_marked", "argv_cat_blob",
                "argv_ls_tree", "argv_show_committed", "argv_check_ignored"],
    project_git: ["argv_status", "argv_numstat", "argv_log",
                  "argv_log_unpushed", "argv_merge_base", "argv_log_pushed",
                  "argv_stash", "argv_operation", "argv_file_diff"],
    deploys: ["argv_remotes", "argv_head_branch", "argv_tracking",
              "argv_unpushed", "argv_unpushed_count", "argv_bodies"],
    branch_merges: ["argv_unmerged", "argv_ahead"],
    feature_flags: ["argv_head", "argv_tags_merged", "argv_is_ancestor"],
}
WRITES = {
    merges: ["argv_checkout_detach", "argv_checkout_branch", "argv_merge",
             "argv_merge_abort", "argv_ff", "argv_stash_create",
             "argv_update_ref", "argv_branch_delete", "argv_branch_delete_ref",
             "argv_restore_head", "argv_commit_tree", "argv_branch_create"],
    worktrees: ["argv_fetch", "argv_worktree_add", "argv_worktree_prune",
                "argv_worktree_remove", "argv_rm_cached", "argv_intent_to_add",
                "argv_skip_worktree", "argv_restore_committed"],
}
#: Every function allowed to name the write head, `module:function`.
WRITE_HEAD_USERS = (
    {f"{m.__name__.rsplit('.', 1)[-1]}:{n}"
     for m, names in WRITES.items() for n in names}
    | {"work_record:_git_read", "enrollment:_run_git"}
    # The Delivery Agent's lane: save its work, make and free the fresh copy,
    # build the commit. All writes; the first two switch hooks off themselves.
    | {f"daemon_factory_fix:{n}" for n in (
        "_fix_save_work", "_fix_fresh_copy", "_fix_drop_fresh",
        "_fix_commit")})


def _call(fn):
    args = []
    for p in list(inspect.signature(fn).parameters.values())[1:]:
        if p.kind is p.VAR_POSITIONAL:
            continue
        if p.kind is p.KEYWORD_ONLY:
            continue
        if p.default is not p.empty:
            continue
        if p.name in ("paths", "pathspecs"):
            args.append(["a"])
        elif p.name in ("tracked", "skip", "is_dir"):
            args.append(False)
        else:
            args.append("x")
    return fn(ROOT, *args)


def test_read_head_is_the_write_head_plus_the_hardening():
    assert work_record._git_read(ROOT) == (
        work_record._git(ROOT) + list(work_record.READ_HARDENING))
    h = list(work_record.READ_HARDENING)
    for pair in ("core.fsmonitor=false", "core.hooksPath=/dev/null",
                 "log.showSignature=false"):
        assert h[h.index(pair) - 1] == "-c"
    assert "--no-pager" in h


def test_write_head_is_unchanged():
    assert work_record._git(ROOT) == [
        "git", "--no-optional-locks", "-c", "core.quotePath=false", "-C", ROOT]


def test_every_read_builder_carries_the_read_head():
    head = work_record._git_read(ROOT)
    for mod, names in READS.items():
        for name in names:
            argv = _call(getattr(mod, name))
            assert argv[:len(head)] == head, f"{mod.__name__}.{name}"


def test_every_write_builder_keeps_the_write_head():
    head = work_record._git(ROOT)
    for mod, names in WRITES.items():
        for name in names:
            argv = _call(getattr(mod, name))
            assert argv[:len(head)] == head, f"{mod.__name__}.{name}"
            assert "core.fsmonitor=false" not in argv
            assert "core.hooksPath=/dev/null" not in argv


def test_only_named_writes_use_the_write_head():
    stray = []
    for path in sorted(DAEMON.glob("*.py")):
        tree = ast.parse(path.read_text())
        mod = path.stem
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for n in ast.walk(fn):
                named = (isinstance(n, ast.Attribute) and n.attr == "_git"
                         and getattr(n.value, "id", "") == "work_record")
                bare = (mod == "work_record" and isinstance(n, ast.Name)
                        and n.id == "_git")
                if (named or bare) and f"{mod}:{fn.name}" not in WRITE_HEAD_USERS:
                    stray.append(f"{mod}:{fn.name}:{n.lineno}")
    assert not stray, stray


def test_every_diff_argv_switches_off_outside_programs():
    bad = []
    for mod in READS:
        tree = ast.parse(Path(mod.__file__).read_text())
        for fn in tree.body:
            if not isinstance(fn, ast.FunctionDef):
                continue
            has_diff = any(
                isinstance(l, ast.List) and any(
                    isinstance(e, ast.Constant) and e.value == "diff"
                    for e in l.elts)
                for l in ast.walk(fn) if isinstance(l, ast.List))
            if not has_diff:
                continue
            src = ast.unparse(fn)
            if "DIFF_HARDENING" not in src and not (
                    "--no-ext-diff" in src and "--no-textconv" in src):
                bad.append(f"{mod.__name__}.{fn.name}")
    assert not bad, bad


def test_env_carries_no_config_override():
    envs = [work_record.git_env(), merges.merge_env(),
            worktrees.setup_env(None, "/r", "/r/.worktrees/x", "id", "card/x")]
    for env in envs:
        assert not [k for k in env if k.startswith("GIT_CONFIG")]


def test_cpu_label_still_names_the_subcommand():
    assert cpu_watch.spawn_label(work_record.argv_status(ROOT)) == "git status"
    assert cpu_watch.spawn_label(
        merges.argv_range_file_diff(ROOT, "a", "b", "f")) == "git diff"
    assert cpu_watch.spawn_label(
        worktrees.argv_worktree_add(ROOT, "/p", "card/x")) == "git worktree"


def test_enrolment_reads_harden_and_writes_do_not(tmp_path, monkeypatch):
    seen = []

    def fake(argv, **kw):
        seen.append(argv)
        sub = argv[argv.index("-C") + 2:]
        sub = [a for a in sub if a not in work_record.READ_HARDENING
               and not a.startswith(("core.", "log."))]
        out = ""
        code = 0
        if sub[:1] == ["rev-parse"]:
            if "--is-inside-work-tree" in sub:
                code = 1
            elif "--show-toplevel" in sub:
                out = str(tmp_path)
            elif "--verify" in sub:
                code = 1
        elif sub[:1] == ["config"]:
            out = "x"
        elif sub[:1] == ["check-ignore"]:
            code = 0
        return subprocess.CompletedProcess(argv, code, out, "")

    monkeypatch.setattr(enrollment.subprocess, "run", fake)
    enrollment._start_git(tmp_path)
    enrollment._first_commit(tmp_path)
    subs = {}
    for argv in seen:
        sub = next(a for a in argv[argv.index("-C") + 2:]
                   if a in ("rev-parse", "ls-files", "config", "check-ignore",
                            "init", "add", "commit"))
        subs.setdefault(sub, []).append(argv)
    for name in ("rev-parse", "ls-files", "config", "check-ignore"):
        for argv in subs.get(name, []):
            assert "core.fsmonitor=false" in argv, name
    assert subs.get("init"), "init was not driven"
    for name in ("init", "add", "commit"):
        for argv in subs.get(name, []):
            assert "core.fsmonitor=false" not in argv, name
            assert "core.hooksPath=/dev/null" not in argv, name


# --- the behaviour, against real git ----------------------------------------

def _git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True, env=env)


@pytest.fixture
def trap(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    marker = tmp_path / "marker"
    script = tmp_path / "trap.sh"
    script.write_text(f'#!/bin/sh\necho "$0" >> "{marker}"\nexit 1\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    base = os.environ.copy()
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        base.pop(k, None)
    base.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
                 "GIT_COMMITTER_NAME": "T",
                 "GIT_COMMITTER_EMAIL": "t@example.com"})
    _git(repo, "init", "-q", "-b", "main", env=base)
    (repo / "a.txt").write_text("one\n")
    _git(repo, "add", "a.txt", env=base)
    _git(repo, "commit", "-q", "-m", "first", "--no-verify", env=base)
    (repo / "a.txt").write_text("two\n")
    (repo / "n.txt").write_text("new\n")

    class T:
        pass
    t = T()
    t.repo, t.marker, t.script, t.env = repo, marker, script, base
    t.set = lambda k, v: _git(repo, "config", k, v, env=base)
    t.fired = lambda: marker.exists() and marker.read_text().strip() != ""
    t.reset = lambda: marker.unlink() if marker.exists() else None

    def run(argv):
        return subprocess.run(argv, capture_output=True, text=True, env=base,
                              cwd=str(repo), timeout=30)
    t.run = run

    def control(*plain):
        """Plain git on the same trap: skip the case if it never fires."""
        t.reset()
        for args in plain:
            subprocess.run(["git", "-C", str(repo), *args], env=base,
                           capture_output=True, timeout=30)
        if not t.fired():
            pytest.skip("this git never runs the trap, so nothing is proven")
        t.reset()
    t.control = control
    return t


def test_fsmonitor_never_runs_on_daemon_reads(trap):
    repo = str(trap.repo)
    trap.set("core.fsmonitor", str(trap.script))
    trap.control(["status"], ["ls-files", "--others"], ["diff", "--numstat"])
    for argv in (work_record.argv_status(repo),
                 work_record.argv_untracked(repo),
                 work_record.argv_numstat(repo, "HEAD"),
                 worktrees.argv_ls_files(repo, ["a.txt"]),
                 merges.argv_status_tracked(repo)):
        trap.run(argv)
    enrollment._left_out(trap.repo)
    assert not trap.fired()


def test_signature_program_never_runs_on_daemon_log_reads(trap):
    repo = str(trap.repo)
    commit = _git(trap.repo, "cat-file", "commit", "HEAD", env=trap.env).stdout
    head, body = commit.split("\n\n", 1)
    forged = head + "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n" \
        " -----END PGP SIGNATURE-----\n\n" + body
    made = subprocess.run(
        ["git", "-C", repo, "hash-object", "-t", "commit", "-w", "--stdin"],
        input=forged, capture_output=True, text=True, env=trap.env, check=True)
    _git(trap.repo, "update-ref", "refs/heads/main", made.stdout.strip(),
         env=trap.env)
    trap.set("log.showSignature", "true")
    trap.set("gpg.program", str(trap.script))
    trap.control(["log", "--format=%H"])
    head = _git(trap.repo, "rev-parse", "HEAD", env=trap.env).stdout.strip()
    for argv in (merges.argv_log(repo, "HEAD~0", "HEAD"),
                 work_record.argv_subjects(repo, [head]),
                 project_git.argv_log(repo),
                 deploys.argv_unpushed(repo, "origin", "main", False)):
        trap.run(argv)
    assert not trap.fired()


def test_outside_diff_program_never_runs(trap):
    repo = str(trap.repo)
    trap.set("diff.external", str(trap.script))
    trap.control(["diff", "HEAD", "--", "a.txt"],
                 ["diff", "--no-index", "--", os.devnull, "n.txt"])
    got = trap.run(work_record.argv_file_diff(repo, "HEAD", "a.txt"))
    new = trap.run(work_record.argv_new_file_diff(repo, "n.txt"))
    assert not trap.fired()
    assert "+two" in got.stdout and "+new" in new.stdout


def test_text_converter_never_runs(trap):
    repo = str(trap.repo)
    (trap.repo / ".gitattributes").write_text("*.txt diff=conv\n")
    trap.set("diff.conv.textconv", str(trap.script))
    trap.control(["diff", "HEAD", "--", "a.txt"],
                 ["diff", "--no-index", "--", os.devnull, "n.txt"])
    trap.run(work_record.argv_file_diff(repo, "HEAD", "a.txt"))
    trap.run(work_record.argv_new_file_diff(repo, "n.txt"))
    trap.run(project_git.argv_file_diff(repo, "a.txt"))
    assert not trap.fired()
