"""A kit file a project changed stays the project's, and the newer one is named.

23 Dec 2026: every restart put the older `taste_measure.py` back over bob-2's
committed improvement, its own test went red and a night build stopped. The
pack now replaces a file only while it is still what the pack last wrote.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import enrollment, paths, readiness
from dark_army_menubar import pack_install, pack_ledger, pack_render

TASTE = ".claude/skills/taste/taste_measure.py"
TASTE_TWIN = ".agents/skills/taste/taste_measure.py"
GATE = ".claude/skills/buildidea/gate.sh"
GATE_TWIN = ".agents/skills/buildidea/gate.sh"
BRIEF = ".claude/agents/xx-planner.md"
CODEX = ".codex/agents/xx-planner.toml"
GROK = ".grok/agents/xx-planner.md"
AGENTS = "AGENTS.md"
CONTEXT = "docs/context.md"
WORKFLOW = ".github/workflows/ci.yml"
MINE = b"\n# the project's own improvement\n"
NEWER = b"\n# a newer shipped line\n"
_REAL_RENDER = pack_render.render


def _admit(monkeypatch, root: Path) -> str:
    folder = enrollment.normalise(str(root))

    def _enrolled(cwd):
        if not cwd:
            return ""
        try:
            here = enrollment.normalise(cwd)
        except (OSError, ValueError):
            here = str(cwd)
        return folder if here == folder else ""

    monkeypatch.setattr(enrollment, "root_enrolled", _enrolled)
    return folder


@pytest.fixture(autouse=True)
def _no_reporter():
    pack_install.set_kept_reporter(None)
    yield
    pack_install.set_kept_reporter(None)


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.setattr(
        "dark_army_daemon.paths.AGENT_PACK_PATH", tmp_path / "agent-pack.json")
    folder = _admit(monkeypatch, root)
    return root, folder


def _install(folder, **kwargs):
    ok, detail, _owned = pack_install.install_pack(
        folder, "web", "xx", "sample-app", **kwargs)
    assert ok, detail
    return detail


def _newer(monkeypatch, *keys, line=NEWER):
    def render(*args, **kwargs):
        mapping = dict(_REAL_RENDER(*args, **kwargs))
        for key in keys:
            mapping[key] = mapping[key] + line
        return mapping

    monkeypatch.setattr(pack_render, "render", render)


def _edit(root, key, extra=MINE) -> bytes:
    data = (root / key).read_bytes() + extra
    (root / key).write_bytes(data)
    return data


def _row(folder) -> dict:
    return pack_ledger.entry(folder)


def _older_build(folder, **changes):
    """The row as an older build leaves it: it moves `last_sync_at` alone."""
    changes.setdefault("last_result", "ok")
    pack_ledger.update(folder, **changes)


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True,
                   capture_output=True)


def test_a_committed_edit_survives_a_restart(project):
    root, folder = project
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "commit.gpgsign", "false")
    _install(folder)
    mine = {key: _edit(root, key) for key in (TASTE, TASTE_TWIN)}
    _git(root, "commit", "-q", "-am", "Improve the measuring")
    pack_install.resync_all()
    for key, data in mine.items():
        assert (root / key).read_bytes() == data, key


@pytest.mark.parametrize("newer", [False, True])
def test_an_edit_survives_resync_and_reinstall(project, monkeypatch, newer):
    root, folder = project
    _install(folder)
    mine = {key: _edit(root, key) for key in (TASTE, TASTE_TWIN)}
    if newer:
        _newer(monkeypatch, TASTE, TASTE_TWIN)
    pack_install.resync_all()
    _install(folder)
    for key, data in mine.items():
        assert (root / key).read_bytes() == data, key


def test_an_untouched_file_takes_each_newer_version(project, monkeypatch):
    root, folder = project
    _install(folder)
    for line in (b"\n# one\n", b"\n# two\n"):
        _newer(monkeypatch, GATE, line=line)
        pack_install.resync_all()
        assert (root / GATE).read_bytes().endswith(line)


def test_a_newer_version_is_named_in_the_settings_line(project, monkeypatch):
    root, folder = project
    _install(folder)
    _edit(root, TASTE)
    pack_install.resync_all()
    # The kit has not moved: a file adapted on purpose is not a notice.
    assert _row(folder)["last_result"] == "ok"
    assert _row(folder)["pack_behind"] == []
    _newer(monkeypatch, TASTE, TASTE_TWIN)
    pack_install.resync_all()
    row = _row(folder)
    assert TASTE in row["last_result"]
    assert "and its .agents copy" in row["last_result"]
    assert "kept 1 changed file(s), the agent pack has another version" \
        in row["last_result"]
    assert row["pack_behind"] == [TASTE_TWIN, TASTE]
    assert pack_ledger.published()[0]["last_result"] == row["last_result"]


def test_a_kept_file_leaves_the_list_once_the_two_are_the_same(
        project, monkeypatch):
    root, folder = project
    _install(folder)
    _edit(root, TASTE)
    _edit(root, TASTE_TWIN)
    _newer(monkeypatch, TASTE, TASTE_TWIN, line=MINE)
    pack_install.resync_all()
    pack_install.resync_all()
    row = _row(folder)
    assert row["pack_behind"] == []
    assert row["last_result"] == "ok"
    assert row["pack_digests"][TASTE] == pack_render.file_digest(
        (root / TASTE).read_bytes())


def test_an_edited_managed_block_is_kept_and_a_removed_one_returns(
        project, monkeypatch):
    root, folder = project
    _install(folder)
    text = (root / AGENTS).read_bytes().replace(
        pack_render.END_MARK.encode(), b"ours inside\n"
        + pack_render.END_MARK.encode()) + b"ours outside\n"
    (root / AGENTS).write_bytes(text)
    _newer(monkeypatch, AGENTS)
    pack_install.resync_all()
    assert (root / AGENTS).read_bytes() == text
    assert AGENTS in _row(folder)["pack_behind"]
    (root / AGENTS).write_bytes(b"ours outside\n")
    pack_install.resync_all()
    after = (root / AGENTS).read_bytes()
    assert NEWER.strip() in after and after.endswith(b"ours outside\n")


def test_time_rule_updates_old_files_and_keeps_newer_ones(project, monkeypatch):
    root, folder = project
    _install(folder)
    (root / GATE).write_bytes(b"an older pack\n")
    (root / GATE_TWIN).write_bytes(b"an older pack\n")
    _older_build(folder, pack_digests={})
    mine = _edit(root, TASTE)
    pack_install.resync_all()
    today = _REAL_RENDER("web", "xx", "sample-app")
    assert (root / GATE).read_bytes() == today[GATE]
    assert (root / GATE_TWIN).read_bytes() == today[GATE_TWIN]
    assert (root / TASTE).read_bytes() == mine
    assert TASTE in _row(folder)["last_result"]


def test_a_twin_held_on_the_first_pass_still_takes_updates_later(project):
    root, folder = project
    _install(folder)
    (root / TASTE_TWIN).write_bytes(b"an older pack\n")
    _older_build(folder, pack_digests={})
    _edit(root, TASTE)
    pack_install.resync_all()
    assert (root / TASTE_TWIN).read_bytes() == b"an older pack\n"
    (root / TASTE).unlink()
    pack_install.resync_all()
    today = _REAL_RENDER("web", "xx", "sample-app")
    assert (root / TASTE).read_bytes() == today[TASTE]
    assert (root / TASTE_TWIN).read_bytes() == today[TASTE_TWIN]


@pytest.mark.parametrize("key", [WORKFLOW, CONTEXT])
def test_a_file_protected_before_is_never_judged_by_time(project, key):
    root, folder = project
    _install(folder)
    if key == CONTEXT:
        mine = (root / key).read_bytes().replace(
            pack_render.END_MARK.encode(), b"our gates\n"
            + pack_render.END_MARK.encode())
        (root / key).write_bytes(mine)
    else:
        mine = _edit(root, key)
    _older_build(folder)
    pack_install.resync_all()
    assert (root / key).read_bytes() == mine


def test_a_link_and_a_later_skill_are_outside_the_time_rule(
        project, monkeypatch, tmp_path):
    root, folder = project
    _install(folder)
    real = root / "real-gate.sh"
    real.write_bytes(b"ours behind a link\n")
    (root / GATE).unlink()
    (root / GATE).symlink_to(real)
    later = ".claude/skills/later/SKILL.md"
    (root / later).parent.mkdir(parents=True)
    (root / later).write_bytes(b"the project's own skill\n")

    def render(*args, **kwargs):
        mapping = dict(_REAL_RENDER(*args, **kwargs))
        mapping[later] = b"the pack's later skill\n"
        return mapping

    monkeypatch.setattr(pack_render, "render", render)
    _older_build(folder, pack_digests={})
    pack_install.resync_all()
    assert real.read_bytes() == b"ours behind a link\n"
    assert (root / later).read_bytes() == b"the project's own skill\n"


def test_a_failed_older_pass_turns_the_time_rule_off(project):
    root, folder = project
    _install(folder)
    (root / GATE).write_bytes(b"an older pack\n")
    _older_build(folder, pack_digests={}, last_result="resync failed")
    pack_install.resync_all()
    assert (root / GATE).read_bytes() == b"an older pack\n"


def test_downgrade_and_back_freezes_nothing(project, monkeypatch):
    root, folder = project
    _install(folder)
    assert _row(folder)["digests_sync_at"] == _row(folder)["last_sync_at"]
    (root / GATE).write_bytes(b"what the older build wrote\n")
    (root / GATE_TWIN).write_bytes(b"what the older build wrote\n")
    _older_build(folder)
    _newer(monkeypatch, GATE, GATE_TWIN)
    pack_install.resync_all()
    assert (root / GATE).read_bytes().endswith(NEWER)
    row = _row(folder)
    assert row["digests_sync_at"] == row["last_sync_at"]
    assert row["pack_behind"] == []


MODELS = {"claude": {"planner": "opus"}, "codex": {"planner": "gpt-x"},
          "grok": {"planner": "grok-x"}}
EFFORTS = {"claude": {"planner": "high"}, "codex": {"planner": "low"},
           "grok": {"planner": "low"}}


@pytest.mark.parametrize("key", [BRIEF, CODEX, GROK])
def test_a_kept_brief_still_takes_the_models_setting(project, key):
    root, folder = project
    _install(folder)
    original = (root / key).read_bytes()
    mine = _edit(root, key)
    pack_install.resync_all(lambda r: MODELS, lambda r: EFFORTS)
    after = (root / key).read_bytes()
    assert after.endswith(MINE)
    want = _REAL_RENDER("web", "xx", "sample-app", models=MODELS,
                        efforts=EFFORTS)[key]
    # The same lines as the render plus the project's own: only a model or
    # effort line may sit one place differently where the file had none.
    assert sorted(after.splitlines()) == sorted((want + MINE).splitlines())
    pack_install.resync_all()
    assert (root / key).read_bytes() == mine
    assert original + MINE == mine


def test_a_hand_change_of_the_model_line_alone_is_not_an_edit(
        project, monkeypatch):
    root, folder = project
    _install(folder)
    text = (root / BRIEF).read_text(encoding="utf-8")
    (root / BRIEF).write_text(
        pack_render.pin_model(text, "mine"), encoding="utf-8")
    _newer(monkeypatch, BRIEF)
    pack_install.resync_all()
    assert (root / BRIEF).read_bytes().endswith(NEWER)


def test_the_worker_file_follows_settings_and_says_so(project, caplog):
    root, folder = project
    _install(folder)
    key = pack_render.WORKERS_KEY
    shipped = (root / key).read_bytes()
    (root / key).write_bytes(b'{"claude": "mine"}\n')
    with caplog.at_level(logging.INFO, logger="dark-army.menubar"):
        pack_install.resync_all()
    assert (root / key).read_bytes() == shipped
    assert "Settings owns" in caplog.text


@pytest.mark.parametrize("edited,twin", [(TASTE, TASTE_TWIN),
                                         (TASTE_TWIN, TASTE)])
def test_editing_either_copy_holds_both(project, monkeypatch, edited, twin):
    root, folder = project
    _install(folder)
    mine = _edit(root, edited)
    other = (root / twin).read_bytes()
    _newer(monkeypatch, TASTE, TASTE_TWIN)
    pack_install.resync_all()
    assert (root / edited).read_bytes() == mine
    assert (root / twin).read_bytes() == other
    (root / edited).unlink()
    pack_install.resync_all()
    assert (root / edited).read_bytes().endswith(NEWER)
    assert (root / twin).read_bytes().endswith(NEWER)


def test_strays_the_project_changed_or_added_stay(project):
    root, folder = project
    _install(folder)
    own = root / ".agents/skills/mine/SKILL.md"
    own.parent.mkdir(parents=True)
    own.write_bytes(b"ours\n")
    edited = root / ".agents/skills/old/a.md"
    untouched = root / ".agents/skills/old/b.md"
    edited.parent.mkdir(parents=True)
    edited.write_bytes(b"changed\n")
    untouched.write_bytes(b"left over\n")
    digests = pack_ledger.digests_of(_row(folder))
    digests[".agents/skills/old/a.md"] = pack_render.file_digest(b"was\n")
    digests[".agents/skills/old/b.md"] = pack_render.file_digest(b"left over\n")
    pack_ledger.update(folder, pack_digests=digests, stamp_digests=True)
    pack_install.resync_all()
    assert own.read_bytes() == b"ours\n"
    assert edited.read_bytes() == b"changed\n"
    assert not untouched.exists()
    assert ".agents/skills/old/b.md" not in _row(folder)["pack_digests"]


def test_strays_without_a_record_are_left(project):
    root, folder = project
    _install(folder)
    stray = root / ".agents/skills/old/a.md"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"x\n")
    pack_install._unlink_strays(folder, _REAL_RENDER("web", "xx", "s"))
    assert stray.exists()


def test_a_file_changed_between_the_check_and_the_write_is_left(
        project, monkeypatch):
    root, folder = project
    _install(folder)
    _newer(monkeypatch, GATE)
    real = pack_install._read_current
    calls = []

    def read(path):
        if path.name == "gate.sh" and ".claude" in path.parts:
            calls.append(path)
            if len(calls) == 2:
                path.write_bytes(b"written meanwhile\n")
        return real(path)

    monkeypatch.setattr(pack_install, "_read_current", read)
    pack_install.resync_all()
    assert (root / GATE).read_bytes() == b"written meanwhile\n"


def test_a_file_that_appears_between_the_check_and_the_write_is_not_committed(
        project, monkeypatch):
    root, folder = project
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "commit.gpgsign", "false")
    _git(root, "commit", "-q", "--allow-empty", "-m", "start")
    real = pack_install._read_current

    def read(path):
        if path.name == "gate.sh" and ".claude" in path.parts \
                and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"unsaved work of the project's\n")
        return real(path)

    monkeypatch.setattr(pack_install, "_read_current", read)
    _install(folder)
    assert (root / GATE).read_bytes() == b"unsaved work of the project's\n"
    tracked = subprocess.run(
        ["git", "-C", str(root), "ls-files"], check=True,
        capture_output=True, text=True).stdout.split()
    assert GATE not in tracked
    assert GATE_TWIN in tracked


def test_a_deleted_file_stays_gone_when_git_cannot_list_head(
        project, monkeypatch):
    root, folder = project
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "commit.gpgsign", "false")
    _install(folder)
    _git(root, "rm", "-q", GATE)
    _git(root, "commit", "-q", "-m", "Drop it")
    real = enrollment._run_git

    def run(here, args, **kwargs):
        if "ls-tree" in args:
            return None
        return real(here, args, **kwargs)

    monkeypatch.setattr(enrollment, "_run_git", run)
    pack_install.resync_all()
    assert not (root / GATE).exists()


def test_an_invalid_settings_file_still_names_the_kept_files(
        project, monkeypatch):
    root, folder = project
    _install(folder)
    _edit(root, TASTE)
    _newer(monkeypatch, TASTE, TASTE_TWIN)
    (root / pack_render.SETTINGS_KEY).write_bytes(b"{ not json")
    pack_install.resync_all()
    row = _row(folder)
    assert row["last_result"].startswith("the project's .claude/settings.json")
    assert TASTE in row["last_result"]
    state, detail = readiness.pack_item(row)
    assert state == readiness.FAIL
    assert detail.startswith("Last sync: the project's .claude/settings.json")
    ok, said, _owned = pack_install.install_pack(
        folder, "web", "xx", "sample-app")
    assert not ok and "not valid JSON" in said and TASTE in said


def test_a_pass_that_raises_saves_what_it_wrote(project, monkeypatch):
    root, folder = project
    _install(folder)
    before = _row(folder)["digests_sync_at"]
    pack_ledger.update(folder, pack_digests={})
    real = pack_install._write_one
    count = []

    def boom(*args):
        count.append(1)
        if len(count) > 5:
            raise OSError("disk full")
        return real(*args)

    monkeypatch.setattr(pack_install, "_write_one", boom)
    pack_install.resync_all()
    row = _row(folder)
    assert row["pack_digests"]
    assert row["last_result"] == "resync failed"
    assert row["digests_sync_at"] == before


def test_a_context_file_whose_write_raised_still_updates_next_time(
        project, monkeypatch):
    """The record is of what was written: one made before a write that failed
    would freeze an untouched docs/context.md as the project's own."""
    root, folder = project
    _install(folder)
    before = (root / CONTEXT).read_bytes()

    _newer(monkeypatch, CONTEXT)
    real = pack_install._write_one

    def boom(at, key, data, mode):
        if key == CONTEXT:
            raise OSError("disk full")
        return real(at, key, data, mode)

    monkeypatch.setattr(pack_install, "_write_one", boom)
    pack_install.resync_all()
    assert _row(folder)["last_result"] == "resync failed"
    assert (root / CONTEXT).read_bytes() == before
    monkeypatch.setattr(pack_install, "_write_one", real)
    pack_install.resync_all()
    assert NEWER.strip() in (root / CONTEXT).read_bytes()


def test_a_raising_install_saves_what_it_wrote(project, monkeypatch):
    root, folder = project
    _install(folder)
    before = _row(folder)["digests_sync_at"]
    pack_ledger.update(folder, pack_digests={})
    real = pack_install._write_one
    count = []

    def boom(*args):
        count.append(1)
        if len(count) > 5:
            raise OSError("disk full")
        return real(*args)

    monkeypatch.setattr(pack_install, "_write_one", boom)
    ok, _detail, _owned = pack_install.install_pack(
        folder, "web", "xx", "sample-app")
    assert not ok
    row = _row(folder)
    assert row["pack_digests"]
    assert row["last_result"] == "install failed"
    assert row["digests_sync_at"] == before


def test_the_note_names_three_and_counts_the_rest(project, monkeypatch):
    root, folder = project
    _install(folder)
    keys = (TASTE, TASTE_TWIN, GATE, GATE_TWIN, BRIEF, CODEX, GROK, AGENTS)
    for key in keys:
        if key == AGENTS:
            (root / key).write_bytes((root / key).read_bytes().replace(
                pack_render.END_MARK.encode(),
                b"ours\n" + pack_render.END_MARK.encode()))
        else:
            _edit(root, key)
    _newer(monkeypatch, *keys)
    pack_install.resync_all()
    row = _row(folder)
    assert "kept 6 changed file(s)" in row["last_result"]
    assert "and 3 more (delete and re-sync to take it; in AGENTS.md" \
        in row["last_result"]
    state, detail = readiness.pack_item(row)
    assert state == readiness.PASS
    assert detail.startswith("Synced; kept 6 changed file(s)")
    assert detail.endswith("in AGENTS.md delete only the Dark Army block)")


def test_the_guard_rows_still_arrive_beside_kept_files(project):
    root, folder = project
    _install(folder)
    _edit(root, TASTE)
    settings = root / pack_render.SETTINGS_KEY
    data = json.loads(settings.read_text(encoding="utf-8"))
    deny = data["permissions"].pop("deny")
    settings.write_text(json.dumps(data), encoding="utf-8")
    pack_ledger.update(folder, settings_deny_owned=[])
    pack_install.resync_all()
    after = json.loads(settings.read_text(encoding="utf-8"))
    assert set(deny) <= set(after["permissions"]["deny"])


def test_the_reporter_fires_on_a_change_and_on_zero_only(project, monkeypatch):
    root, folder = project
    seen = []
    pack_install.set_kept_reporter(seen.append)
    _install(folder)
    pack_install.resync_all()
    assert seen == []
    _edit(root, TASTE)
    _newer(monkeypatch, TASTE, TASTE_TWIN)
    pack_install.resync_all()
    pack_install.resync_all()
    assert seen == [2]
    (root / TASTE).unlink()
    pack_install.resync_all()
    assert seen == [2, 0]


def test_a_reporter_that_raises_is_swallowed(project, monkeypatch):
    root, folder = project

    def bad(count):
        raise RuntimeError("no")

    pack_install.set_kept_reporter(bad)
    _install(folder)
    _edit(root, TASTE)
    _newer(monkeypatch, TASTE, TASTE_TWIN)
    pack_install.resync_all()
    assert _row(folder)["last_result"].startswith("ok; kept")
