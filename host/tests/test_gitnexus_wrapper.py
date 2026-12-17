"""`tools/gitnexus.sh`: the code-graph wrapper that finds the main checkout's
GitNexus runner from a card folder (docs/card-worktrees.md, *What a card
folder borrows from the main checkout*). A throwaway main repository, a linked
worktree and a fake `node` first on PATH that prints its argv and cwd."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "tools/gitnexus.sh"
FAKE_NODE = '#!/bin/sh\nfor a; do echo "ARG $a"; done\necho "PWD $(pwd -P)"\n'


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture
def world(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    (main / "f.txt").write_text("x", encoding="utf-8")
    (main / ".gitignore").write_text(".gitnexus/\n", encoding="utf-8")
    _git(main, "init", "-q", ".")
    _git(main, "add", "-A")
    _git(main, "commit", "-qm", "init")
    (main / ".gitnexus").mkdir()
    (main / ".gitnexus/run.cjs").write_text("// runner\n", encoding="utf-8")
    worktree = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "--detach", str(worktree))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "node").write_text(FAKE_NODE, encoding="utf-8")
    (bin_dir / "node").chmod(0o755)
    return main, worktree, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def _run(cwd: Path, env: dict, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), *args], cwd=cwd,
                          env={**os.environ, **env}, capture_output=True, text=True)


def _args(done) -> list[str]:
    return [l[4:] for l in done.stdout.splitlines() if l.startswith("ARG ")]


def test_main_uses_its_own_runner_with_the_arguments_untouched(world):
    main, _, env = world
    done = _run(main, env, "impact", "x", "--repo", ".")
    assert done.returncode == 0, done.stderr
    assert _args(done) == [str(main / ".gitnexus/run.cjs"), "impact", "x", "--repo", "."]


def test_a_worktree_borrows_the_main_runner_and_renames_dot(world):
    main, worktree, env = world
    for given in (["--repo", "."], ["--repo", "./"], ["--repo=."]):
        done = _run(worktree, env, "detect-changes", *given)
        assert done.returncode == 0, done.stderr
        got = _args(done)
        assert got[0] == str(main / ".gitnexus/run.cjs")
        want = ["--repo", str(main)] if len(given) == 2 else [f"--repo={main}"]
        assert got[2:] == want, got
        assert f"PWD {worktree.resolve()}" in done.stdout
    done = _run(worktree, env, "impact", "x", "--repo", "dark-army")
    assert _args(done)[-2:] == ["--repo", "dark-army"]


def test_a_worktree_with_its_own_runner_keeps_it(world):
    main, worktree, env = world
    (worktree / ".gitnexus").mkdir()
    (worktree / ".gitnexus/run.cjs").write_text("// own\n", encoding="utf-8")
    done = _run(worktree, env, "impact", "x", "--repo", ".")
    assert _args(done) == [str(worktree / ".gitnexus/run.cjs"), "impact", "x", "--repo", "."]


@pytest.mark.parametrize("verb", ["analyze", "clean"])
def test_a_borrowing_worktree_refuses_to_rebuild_the_map(world, verb):
    main, worktree, env = world
    done = _run(worktree, env, verb, "--force")
    assert done.returncode == 2
    assert "main checkout" in done.stderr and str(main) in done.stderr
    assert done.stdout == ""


def test_no_runner_anywhere_exits_127_with_the_analyze_hint(world):
    main, worktree, env = world
    (main / ".gitnexus/run.cjs").unlink()
    done = _run(worktree, env, "impact", "x")
    assert done.returncode == 127 and "analyze" in done.stderr
    assert _run(main, env, "impact", "x").returncode == 127


def test_the_script_parses_and_is_executable():
    assert subprocess.run(["bash", "-n", str(SCRIPT)]).returncode == 0
    assert os.access(SCRIPT, os.X_OK)
