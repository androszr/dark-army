"""A card's folder runs the tests and the code-graph check without a hand link.

`gate.sh venv` links a linked worktree's `host/.venv` to the main checkout's,
and `tools/gitnexus.sh` reaches the main checkout's GitNexus runner. Both are
exercised on throwaway repositories with a real `git worktree add`; no
network, no real GitNexus (a stub `node` records its argv).
"""
from __future__ import annotations

import glob
import os
import site
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / ".claude/skills/buildidea/gate.sh"
WRAPPER = REPO / "tools/gitnexus.sh"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout


def _gate(cwd: Path, *args: str, scratch: Path | None = None, env: dict[str, str] | None = None):
    full = {k: v for k, v in os.environ.items() if k not in ("SCRATCH", "SHIP_PYTEST")}
    if scratch is not None:
        full["SCRATCH"] = str(scratch)
    full.update(env or {})
    return subprocess.run(["bash", str(GATE), *args], cwd=cwd, env=full,
                          capture_output=True, text=True)


def _stub(path: Path, body: str = "#!/bin/sh\nexit 0\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _make(tmp_path: Path, ignore: str = "host/.venv\n", venv: bool = True) -> tuple[Path, Path]:
    main = tmp_path / "main"
    main.mkdir()
    _git(main, "init", "-q", ".")
    (main / ".gitignore").write_text(ignore, encoding="utf-8")
    (main / "host").mkdir()
    (main / "host/README").write_text("x\n", encoding="utf-8")
    _git(main, "add", "-A")
    _git(main, "commit", "-q", "-m", "base")
    if venv:
        _stub(main / "host/.venv/bin/python")
        _stub(main / "host/.venv/bin/pytest")
        (main / "host/.venv/lib/python3.12/site-packages/x-1.dist-info").mkdir(parents=True)
    wt = main / ".worktrees/card-1"
    _git(main, "worktree", "add", "-q", "--detach", str(wt), "HEAD")
    return main, wt


def _real(p: Path) -> str:
    return str(p.resolve())


def test_venv_links_main_venv_and_stays_ignored(tmp_path):
    main, wt = _make(tmp_path)
    done = _gate(wt, "venv")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[0] == f"VENV linked {_real(main)}/host/.venv"
    link = wt / "host/.venv"
    assert link.is_symlink() and os.path.realpath(link) == _real(main / "host/.venv")
    assert _git(wt, "status", "--porcelain") == ""


def test_venv_is_idempotent(tmp_path):
    main, wt = _make(tmp_path)
    _gate(wt, "venv")
    again = _gate(wt, "venv")
    assert again.returncode == 0
    assert again.stdout.startswith("VENV linked ")


def test_own_venv_wins(tmp_path):
    main, wt = _make(tmp_path)
    _stub(wt / "host/.venv/bin/python")
    done = _gate(wt, "venv")
    assert done.returncode == 0
    assert done.stdout.startswith("VENV own ")
    assert not (wt / "host/.venv").is_symlink()


def test_old_slash_pattern_gets_fallback_and_no_link(tmp_path):
    main, wt = _make(tmp_path, ignore="host/.venv/\n")
    done = _gate(wt, "venv")
    assert done.returncode == 0
    assert done.stdout.startswith("VENV fallback ")
    assert "not ignored at this commit" in done.stdout
    assert not (wt / "host/.venv").exists() and not (wt / "host/.venv").is_symlink()
    assert _git(wt, "status", "--porcelain") == ""


def test_dangling_link_and_plain_file_are_left_alone(tmp_path):
    main, wt = _make(tmp_path)
    link = wt / "host/.venv"
    os.symlink(tmp_path / "nowhere", link)
    _gate(wt, "venv")
    assert os.readlink(link) == str(tmp_path / "nowhere")
    link.unlink()
    link.write_bytes(b"keep me")
    _gate(wt, "venv")
    assert link.read_bytes() == b"keep me" and not link.is_symlink()


def test_main_checkout_is_own_and_no_venv_is_absent(tmp_path):
    main, wt = _make(tmp_path)
    done = _gate(main, "venv")
    assert done.returncode == 0 and done.stdout.startswith("VENV own ")
    assert not (main / "host/.venv").is_symlink()
    (tmp_path / "two").mkdir()
    _main2, wt2 = _make(tmp_path / "two", venv=False)
    bare = _gate(wt2, "venv")
    assert bare.returncode == 1
    assert bare.stdout.startswith("VENV absent ")


def test_pytest_line_names_main_and_shell_override_wins(tmp_path):
    main, wt = _make(tmp_path, ignore="host/.venv/\n")
    done = _gate(wt, "venv")
    assert f"PYTEST {_real(main)}/host/.venv/bin/pytest" in done.stdout
    over = _gate(wt, "venv", env={"SHIP_PYTEST": "/elsewhere/pytest"})
    assert "PYTEST /elsewhere/pytest" in over.stdout


def test_fingerprint_reads_the_resolved_venv(tmp_path):
    main, wt = _make(tmp_path, ignore="host/.venv/\n")
    scratch = tmp_path / "scratch"
    before = _gate(wt, "fingerprint", "pytest-full", scratch=scratch).stdout.strip()
    (main / "host/.venv/lib/python3.12/site-packages/y-2.dist-info").mkdir()
    after = _gate(wt, "fingerprint", "pytest-full", scratch=scratch).stdout.strip()
    assert len(before) == 16 and before != after


def test_release_without_force_leaves_main_venv(tmp_path):
    main, wt = _make(tmp_path)
    sentinel = main / "host/.venv/sentinel"
    sentinel.write_text("s", encoding="utf-8")
    _gate(wt, "venv")
    _git(main, "worktree", "remove", str(wt))
    assert sentinel.exists() and not wt.exists()


def test_snapshot_leaves_the_link(tmp_path):
    main, wt = _make(tmp_path)
    scratch = tmp_path / "scratch"
    done = _gate(wt, "snapshot", scratch=scratch)
    assert done.returncode == 0, done.stderr
    assert (wt / "host/.venv").is_symlink()


def _node(tmp_path: Path) -> tuple[dict[str, str], Path]:
    out = tmp_path / "argv.txt"
    bindir = tmp_path / "bin"
    _stub(bindir / "node", f'#!/bin/sh\nprintf "%s\\n" "$@" > "{out}"\n')
    env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}")
    return env, out


def _wrap(cwd: Path, env: dict[str, str], *args: str):
    return subprocess.run(["bash", str(WRAPPER), *args], cwd=cwd, env=env,
                          capture_output=True, text=True)


def test_wrapper_rewrites_repo_dot(tmp_path):
    main, wt = _make(tmp_path)
    (main / ".gitnexus").mkdir()
    (main / ".gitnexus/run.cjs").write_text("", encoding="utf-8")
    env, out = _node(tmp_path)
    m = _real(main)
    assert _wrap(wt, env, "impact", "X", "--repo", ".").returncode == 0
    assert out.read_text().split() == [f"{m}/.gitnexus/run.cjs", "impact", "X", "--repo", m]
    _wrap(wt, env, "impact", "X", "--repo=.")
    assert out.read_text().split()[-1] == f"--repo={m}"
    _wrap(wt, env, "impact", "X", "--repo", "dark-army")
    assert out.read_text().split()[-2:] == ["--repo", "dark-army"]


def test_wrapper_refuses_analyze_in_a_worktree_only(tmp_path):
    main, wt = _make(tmp_path)
    (main / ".gitnexus").mkdir()
    (main / ".gitnexus/run.cjs").write_text("", encoding="utf-8")
    env, out = _node(tmp_path)
    refused = _wrap(wt, env, "analyze")
    assert refused.returncode == 2 and not out.exists()
    assert _real(main) in refused.stderr
    assert _wrap(main, env, "analyze").returncode == 0
    assert out.exists()


def test_wrapper_without_a_runner_names_the_main_checkout(tmp_path):
    main, wt = _make(tmp_path)
    env, out = _node(tmp_path)
    done = _wrap(wt, env, "impact", "X", "--repo", ".")
    assert done.returncode == 2 and not out.exists()
    assert _real(main) in done.stderr


def test_suite_imports_this_checkouts_own_source():
    import dark_army_daemon
    import dark_army_menubar
    host = Path(__file__).resolve().parents[1]
    for mod in (dark_army_daemon, dark_army_menubar):
        assert Path(mod.__file__).resolve().is_relative_to(host)
    for sp in site.getsitepackages():
        for pth in glob.glob(os.path.join(sp, "*.pth")):
            for line in Path(pth).read_text(errors="replace").splitlines():
                if line and not line.startswith(("#", "import")):
                    assert not (Path(line) / "dark_army_daemon").exists(), pth
