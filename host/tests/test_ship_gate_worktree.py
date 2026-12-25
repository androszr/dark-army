"""`gate.sh` from a linked card worktree: it borrows the main checkout's
`host/.venv` and `.gitnexus/run.cjs`, read-only, and leaves the folder clean
(`docs/card-worktrees.md`, *What a card run borrows from the main checkout*).
Every case runs on a throwaway repository with fake runners, under /bin/bash,
which is bash 3.2 on this Mac."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / ".claude/skills/buildidea/gate.sh"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd, check=True, capture_output=True, text=True).stdout


def _script(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)


@pytest.fixture
def world(tmp_path: Path):
    main = tmp_path / "main"
    (main / "host/tests").mkdir(parents=True)
    (main / "host/tests/test_x.py").write_text("x\n", encoding="utf-8")
    (main / "host/requirements-dev.txt").write_text("pytest\n", encoding="utf-8")
    (main / ".gitignore").write_text(".gitnexus/\nhost/.venv/\n", encoding="utf-8")
    _git(main, "init", "-q", ".")
    _git(main, "add", "-A")
    _git(main, "commit", "-qm", "init")
    _script(main / "host/.venv/bin/pytest", 'echo "PASSED $*"\n')
    _script(main / "host/.venv/bin/python", 'echo "fake python"\n')
    _script(main / ".gitnexus/run.cjs", "")
    wt = tmp_path / "wt"
    _git(main, "worktree", "add", "-q", "--detach", str(wt))
    scratch = tmp_path / "scratch"
    marker = tmp_path / "node.out"
    node = tmp_path / "fakenode"
    _script(node, f'echo "$@" >> "{marker}"\n')
    return main, wt, scratch, marker, node


def _gate(cwd: Path, scratch: Path, node: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items()
           if k not in ("SHIP_PYTEST", "DARK_ARMY_SUITE_LOCK_HELD")}
    env.update(SCRATCH=str(scratch), SHIP_NODE=str(node),
               DARK_ARMY_SUITE_LOCK=str(scratch / "suite.lock"))
    return subprocess.run(["/bin/bash", str(GATE), *args], cwd=cwd, env=env,
                          capture_output=True, text=True)


def test_worktree_venv_is_the_main_checkouts(world):
    main, wt, scratch, _, node = world
    done = _gate(wt, scratch, node, "venv")
    assert done.returncode == 0
    assert done.stdout == f"{main / 'host/.venv'}\n"
    assert done.stderr.startswith("borrowed:")


def test_a_link_to_mains_venv_still_counts_as_borrowed(world):
    """The snapshot links main's venv into a card folder; the requirements
    warning must still fire through that link."""
    main, wt, scratch, _, node = world
    (wt / "host/.venv").symlink_to(main / "host/.venv")
    (wt / "host/requirements-dev.txt").write_text("pytest\nnew-dep\n", encoding="utf-8")
    done = _gate(wt, scratch, node, "venv")
    notes = done.stderr.splitlines()
    assert done.returncode == 0
    assert done.stdout == f"{wt / 'host/.venv'}\n"
    assert notes[0].startswith("borrowed:") and "is a link" in notes[0]
    assert notes[1].startswith("warning: host/requirements*.txt differ")


def test_main_checkout_venv_is_its_own(world):
    main, _, scratch, _, node = world
    done = _gate(main, scratch, node, "venv")
    assert done.returncode == 0
    assert done.stdout == f"{main / 'host/.venv'}\n"
    assert done.stderr == ""


def test_no_venv_anywhere_exits_2(world):
    main, wt, scratch, _, node = world
    (main / "host/.venv/bin/pytest").unlink()
    done = _gate(wt, scratch, node, "venv")
    assert done.returncode == 2
    assert done.stdout == ""


def test_differing_requirements_warn(world):
    main, wt, scratch, _, node = world
    (wt / "host/requirements-dev.txt").write_text("pytest\nnew-dep\n", encoding="utf-8")
    done = _gate(wt, scratch, node, "venv")
    assert done.stdout == f"{main / 'host/.venv'}\n"
    assert "warning: host/requirements*.txt differ" in done.stderr


@pytest.mark.parametrize("link", [False, True], ids=["no-link", "link"])
def test_the_venv_answer_pastes_into_a_command(world, link):
    """What agents do: take the answer and run the tests with it."""
    main, wt, scratch, _, _ = world
    if link:
        (wt / "host/.venv").symlink_to(main / "host/.venv")
    env = dict(os.environ, SCRATCH=str(scratch))
    done = subprocess.run(
        ["/bin/bash", "-c", f'"$(bash "{GATE}" venv)/bin/pytest" tests/test_x.py'],
        cwd=wt, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert "PASSED tests/test_x.py" in done.stdout


def test_run_borrows_and_logs_the_command_as_given(world):
    main, wt, scratch, _, node = world
    done = _gate(wt, scratch, node, "run", "pytest-targeted", "1", "--",
                 ".venv/bin/pytest", "tests/test_x.py")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "PASSED tests/test_x.py" in done.stdout
    log = (scratch / "gate-pytest-targeted-d1-a0.log").read_text()
    assert "argv: .venv/bin/pytest tests/test_x.py\n" in log
    assert f"venv: {main}/host/.venv (borrowed" in log


def test_fingerprint_works_on_a_borrowed_venv(world):
    _, wt, scratch, _, node = world
    done = _gate(wt, scratch, node, "fingerprint", "pytest-full")
    assert done.returncode == 0
    assert len(done.stdout.strip()) == 16


def test_gitnexus_points_the_runner_at_main(world):
    main, wt, scratch, marker, node = world
    done = _gate(wt, scratch, node, "gitnexus", "context", "Foo", "--repo", ".")
    assert done.returncode == 0, done.stderr
    assert marker.read_text().split() == [str(main / ".gitnexus/run.cjs"), "context", "Foo",
                                          "--repo", str(main)]
    assert "using the main checkout's index" in done.stderr


def test_gitnexus_refuses_analyze_from_a_worktree(world):
    _, wt, scratch, marker, node = world
    done = _gate(wt, scratch, node, "gitnexus", "analyze")
    assert done.returncode == 2
    assert not marker.exists()


def test_gitnexus_needs_no_scratch(world):
    main, wt, _, marker, node = world
    env = {k: v for k, v in os.environ.items() if k != "SCRATCH"}
    env["SHIP_NODE"] = str(node)
    done = subprocess.run(["/bin/bash", str(GATE), "gitnexus", "context", "Foo", "--repo", "."],
                          cwd=wt, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert marker.read_text().split() == [str(main / ".gitnexus/run.cjs"), "context", "Foo",
                                          "--repo", str(main)]


def test_gitnexus_list_takes_no_repo(world):
    main, wt, scratch, marker, node = world
    assert _gate(wt, scratch, node, "gitnexus", "list").returncode == 0
    assert marker.read_text().split() == [str(main / ".gitnexus/run.cjs"), "list"]


def test_gitnexus_refuses_cypher_from_a_worktree(world):
    _, wt, scratch, marker, node = world
    done = _gate(wt, scratch, node, "gitnexus", "cypher", "MATCH (n) RETURN n")
    assert done.returncode == 2 and "refused" in done.stderr
    assert not marker.exists()


def test_gitnexus_in_main_passes_through(world):
    main, _, scratch, marker, node = world
    done = _gate(main, scratch, node, "gitnexus", "context", "Foo", "--repo", ".")
    assert done.returncode == 0
    assert marker.read_text().split() == [str(main / ".gitnexus/run.cjs"), "context", "Foo",
                                          "--repo", "."]


def test_gitnexus_with_no_runner_exits_2(world):
    main, wt, scratch, _, node = world
    (main / ".gitnexus/run.cjs").unlink()
    assert _gate(wt, scratch, node, "gitnexus", "status").returncode == 2


def test_the_worktree_stays_clean(world):
    _, wt, scratch, _, node = world
    _gate(wt, scratch, node, "venv")
    _gate(wt, scratch, node, "run", "pytest-targeted", "1", "--", ".venv/bin/pytest", "tests/test_x.py")
    _gate(wt, scratch, node, "gitnexus", "context", "Foo")
    _gate(wt, scratch, node, "gitnexus", "analyze")
    assert _git(wt, "status", "--porcelain", "--untracked-files=all") == ""
    assert not (wt / "host/.venv").exists()
