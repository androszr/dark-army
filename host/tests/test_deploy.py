# host/tests/test_deploy.py
"""The board's Deploy group (docs/deploy.md): the pure half (`deploys.py`),
the daemon's reading against a real git clone with a bare remote, the deploy
run (a review run in deploy mode), both doors and the menu bar's setting.

Seams are `test_review_run_api`'s: temp paths, a real `BoardStore`, the
enrolment ledger stood in for, `dispatch.spawn_local` stubbed, a fake pty.
"""

import inspect
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from dark_army_daemon import (deploys, dispatch, paths, plain_prompts,
                              review_run)
from dark_army_daemon.api_server import ApiServer

from tests.test_review_run_api import (  # noqa: F401 — fixtures
    FINDINGS, _git, _observe, _write, daemon, project)


# --- the setting ---------------------------------------------------------------


@pytest.mark.parametrize("value", [
    "upstream-2", "team/origin", "git@github.com:me/app.git",
    "https://github.com/me/app.git", "ssh://git@host:22/me/app",
    "/Users/me/remotes/app.git"])
def test_a_usable_remote_is_kept(value):
    assert deploys.clean_remote(value) == value


@pytest.mark.parametrize("value", [
    "", "--upload-pack=evil", "origin main", "a\nb",
    "../escape", "/a/../b", "x" * 600, 7, "ftp://host/x"])
def test_a_remote_git_could_misread_is_dropped(value):
    assert deploys.clean_remote(value) == ""


def test_the_settings_table_keeps_usable_entries_only():
    table = deploys.clean_settings({
        "/a": {"remote": "origin", "public": True},
        "/b": {"remote": "-x"},
        "/c": {"public": False},
        "/d": "nonsense",
        "": {"remote": "origin"},
    })
    assert table == {"/a": {"remote": "origin", "public": True},
                     "/c": {"public": False}}
    assert deploys.visibility(table["/a"]) == "public"
    assert deploys.visibility(table["/c"]) == "private"
    assert deploys.visibility({}) == "unset"


def test_a_credential_in_a_url_is_never_published():
    assert deploys.redact_url("https://me:tok3n@github.com/me/app.git") \
        == "https://github.com/me/app.git"
    assert deploys.redact_url("https://x-access-token:ghp_abc@host/r") \
        == "https://host/r"
    assert deploys.redact_url("git@github.com:me/app.git") \
        == "git@github.com:me/app.git"
    # An unencoded @ in the password, a query token, a token as scp user.
    assert deploys.redact_url("https://u:p@ss@github.com/o/r.git") \
        == "https://github.com/o/r.git"
    assert deploys.redact_url("https://h/r.git?token=abc#x") == "https://h/r.git"
    assert deploys.redact_url("ghp_SECRET@github.com:o/r.git") \
        == "github.com:o/r.git"


def test_remotes_resolve_by_name_url_upstream_and_refuse_a_stranger():
    remotes = deploys.parse_remotes(
        "origin\thttps://github.com/me/app.git (fetch)\n"
        "origin\thttps://github.com/me/app.git (push)\n"
        "mirror\tgit@host:me/app.git (fetch)\n")
    assert remotes == {"origin": "https://github.com/me/app.git",
                       "mirror": "git@host:me/app.git"}
    assert deploys.resolve_remote("mirror", remotes, "") == ("mirror", "")
    assert deploys.resolve_remote("https://github.com/me/app", remotes, "") \
        == ("origin", "")
    assert deploys.resolve_remote("", remotes, "mirror/main") == ("mirror", "")
    # Unset, only the remote the branch already tracks — never a guess.
    assert deploys.resolve_remote("", remotes, "", "main")[1] \
        == deploys.NO_UPSTREAM_REFUSAL.format(branch="main")
    assert deploys.resolve_remote("", {"team/x": "u", "team": "v"},
                                  "team/x/main") == ("team/x", "")
    name, why = deploys.resolve_remote("https://me:pw@else/x", remotes, "")
    assert name == "" and "https://else/x" in why and "pw" not in why
    assert deploys.resolve_remote("", {}, "")[1] == deploys.NO_REMOTE_REFUSAL
    # A GitHub page over a folder with no remote: published from elsewhere.
    assert set(map(deploys.page_name, (
        "https://github.com/me/app", "https://github.com/me/app.git",
        "https://github.com/me/app/", "git@github.com:me/app.git"))) == {"me/app"}
    assert set(map(deploys.page_name, (
        "https://me:tok3n@github.com/me/app", "https://github.com:443/me/app",
        "https://github.com/me/app?x=1", "https://github.com/me/app#x",
        "https://github.com/me/app/tree", "https://github.com/me/..",
        "https://github.com/me/.", "https://gitlab.com/me/app",
        "git@host:me/app", "origin", ""))) == {""}
    assert deploys.resolve_remote("https://github.com/me/app", {}, "") \
        == ("", deploys.SEPARATE_PAGE_REFUSAL.format(page="me/app"))
    assert deploys.resolve_remote("https://host/me/app", {}, "")[1] \
        == deploys.UNKNOWN_REMOTE_REFUSAL.format(remote="https://host/me/app")


@pytest.mark.parametrize("name", ["--receive-pack=evil", "x;cmd", "a b", "a..b"])
def test_a_remote_name_from_git_config_that_could_run_is_refused(name):
    assert deploys.resolve_remote(name, {name: "u"}, "")[1] \
        == deploys.UNSAFE_NAME_REFUSAL
    assert deploys.resolve_remote("", {name: "u"}, f"{name}/main")[1] \
        == deploys.UNSAFE_NAME_REFUSAL


@pytest.mark.parametrize("branch,ok", [
    ("main", True), ("release/2.0", True), ("-x", False), ("a;b", False),
    ("a..b", False), ("x.lock", False), ("a b", False)])
def test_a_branch_name_is_checked_before_it_reaches_a_command(branch, ok):
    assert deploys.safe_branch(branch) is ok


@pytest.mark.slow
def test_a_merge_commit_with_a_rubric_body_still_names_its_card(tmp_path):
    """Dark Army's merge commits carry the review as a body and trailers;
    the unpushed log reads subjects only, so the card is still named."""
    import subprocess
    from dark_army_daemon import merges
    root = tmp_path / "proj"
    root.mkdir()

    def git(*args):
        done = subprocess.run(["git", "-C", str(root), *args],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=merges.merge_env())
        assert done.returncode == 0, done.stderr
        return done.stdout

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    card = {"id": "8469feb3aa", "title": "Show the thing"}
    body = merges.merge_body(card, "")
    assert body == "Card: 8469feb3aa\nReview: none"
    git("commit", "-q", "--allow-empty", "-m", merges.merge_subject(card),
        "-m", "the point\n\nthe board\n\n" + body)
    argv = deploys.argv_unpushed(str(root), "origin", "main", False)
    done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert done.returncode == 0, done.stderr
    rows = deploys.parse_log(done.stdout)
    assert [deploys.card_short_id(r["subject"]) for r in rows] == ["8469feb3"]


def test_the_entry_splits_cards_from_other_commits_and_says_how_many_more():
    commits = [{"sha": "a" * 40, "subject": "Merge card/11111111: One"},
               {"sha": "b" * 40, "subject": "Tidy the docs"}]
    entry = deploys.build_entry(
        root="/p", project="p", branch="main", remote="origin",
        remote_url="https://u:p@h/r", vis="private", commits=commits,
        total=45, changed=2,
        cards_by_short={"11111111": {"id": "11111111" + "f" * 24, "title": "One"}})
    assert [c["title"] for c in entry["cards"]] == ["One"]
    assert [o["subject"] for o in entry["other"]] == ["Tidy the docs"]
    assert entry["more"] == 43 and entry["changed"] == 2
    assert entry["remote_url"] == "https://h/r"
    assert entry["offered"] and entry["reason"] == ""
    # An entry with nothing is not offered.
    entry = deploys.build_entry(
        root="/p", project="p", branch="main", remote="origin", remote_url="",
        vis="unset", commits=[], total=0, changed=0, cards_by_short={})
    assert not entry["offered"] and entry["reason"] == deploys.NOTHING_REFUSAL
    assert not deploys.has_news(entry)


# --- the run's words -------------------------------------------------------------


def test_the_security_step_is_first_and_stricter_unless_marked_private():
    private = deploys.steps_for(remote="origin", branch="main", vis="private",
                                card_titles=["One"])
    assert [s["id"] for s in private] == ["security", "commit", "push", "ci"]
    # The watch after the push re-runs only a run no runner picked up,
    # a bounded number of times, and never touches a workflow.
    ci = private[3]["how"]
    assert "only after STEP push is done" in ci
    assert "was not acquired by Runner" in ci
    assert f"at most {deploys.CI_RERUNS} times" in ci
    assert "is not re-run" in ci and "Never edit a workflow" in ci
    assert "PUBLIC" not in private[0]["how"]
    for vis in ("public", "unset"):
        how = deploys.steps_for(remote="origin", branch="main", vis=vis,
                                card_titles=[])[0]["how"]
        assert "PUBLIC" in how and "personal data" in how
    assert "nothing is pushed after a failed security check" in private[0]["how"]
    assert "never --force" in private[2]["how"]
    # Board text never sits inside an authorised step.
    assert "One" not in private[1]["how"]
    assert "never git add -A" in private[1]["how"]
    assert "refs/heads/main:refs/heads/main" in private[2]["how"]
    assert "git log -p origin/main..HEAD" in private[0]["how"]
    untracked = deploys.steps_for(remote="origin", branch="main",
                                  vis="private", tracked=False)
    assert "git log -p HEAD --not --remotes=origin" in untracked[0]["how"]


def test_the_deploy_prompt_leads_with_the_slash_command_and_never_waits():
    run = review_run.new_record(
        run_id="abcd1234", root="/p", project="p", tool="claude",
        scope="remote", scope_line="everything", upstream="origin/main",
        steps=deploys.steps_for(remote="origin", branch="main", vis="public",
                                card_titles=[]), now=1.0)
    run.update(mode=deploys.MODE, remote="origin", visibility="public")
    text = review_run.prompt(run)
    assert text.splitlines()[0] == "/review remote"
    assert "Dark Army deploy run:" in text
    assert "Do not wait" in text and "Continue" not in text
    assert "security step comes first" in text
    assert dispatch.prompt_refusal("claude", text) in ("", None)


def test_the_deploy_runs_every_ci_suite_whole_before_its_first_step():
    # 16 Dec 2026: twice a change green on its covering tests went red on CI
    # through a repository-wide guard (a role's context budget, the tooltip
    # allowlist). The deploy runs the whole suites before anything leaves.
    run = review_run.new_record(
        run_id="abcd1234", root="/p", project="p", tool="claude",
        scope="remote", scope_line="everything", upstream="origin/main",
        steps=deploys.steps_for(remote="origin", branch="main", vis="private"),
        now=1.0)
    run.update(mode=deploys.MODE, remote="origin", visibility="private")
    text = review_run.prompt(run)
    assert deploys.FULL_SUITE in text
    assert text.index(deploys.FULL_SUITE) < text.index("authorised steps")
    for words in (".github/workflows", "python3 tools/deploy_suites.py",
                  "BLOCK", "STEP push: skipped", "whole"):
        assert words in deploys.FULL_SUITE
    skill = (ROOT / ".claude/skills/review/SKILL.md").read_text()
    deploy_section = skill.split("### A deploy run", 1)[1].split("\n## ", 1)[0]
    assert "every suite the project" in deploy_section and "whole" in deploy_section
    assert "Dark Army deploy run:" in skill and "### A deploy run" in skill


def test_the_deploy_runs_its_tests_scan_and_phone_archive_before_the_push():
    words = deploys.FULL_SUITE
    # The one tests command, never one core.
    assert "python3 tools/deploy_suites.py" in words
    assert ".venv/bin/pytest -q," not in words
    assert "a REUSED line counts as run" in words
    assert "WAITED OUT" in words and "after any change to a file" in words
    assert "a second STUCK is a BLOCK" in words
    assert (ROOT / "tools/deploy_suites.py").is_file()
    # The security scan.
    assert "host/.venv/bin/python tools/semgrep_gate.py scan" in words
    assert "exit 4 is a BLOCK" in words
    assert "exit 3 does not stop the push" in words
    assert "NOT SCANNED line is repeated word for word in the STEP push line" in words
    # The phone app's release build.
    assert ("python3 tools/suite_lock.py --timeout 1800 --label phone-archive "
            "-- python3 tools/phone_archive_check.py --since "
            "<remote>/<branch>") in words
    assert "exit 1 or 2 is a BLOCK" in words
    assert "GAP:" in words and "word for word in the STEP push line" in words


@pytest.mark.parametrize("reruns", [0, 2])
def test_a_repository_that_retries_by_itself_is_never_re_run(reruns):
    rule = deploys.rerun_rule(reruns)
    own = rule.split("When the repository has ", 1)[1].split(
        "In every other repository", 1)[0]
    assert own.startswith(".github/workflows/rerun-dropped.yml")
    assert "never start, re-run or dispatch a dropped run there" in own
    assert "whatever the re-run count in Settings says" in own
    assert "tools/ci_rerun_dropped.py --status --commit" in own
    assert "STEP ci: waiting — waiting for a GitHub machine:" in own
    assert "reads RUNNING is followed to that run's end" in own
    assert "PASSED or FAILED is a run that has ended" in own
    assert ("When a followed RUNNING run ends red, read the status lines "
            "again (only then) and apply these same rules") in own
    assert ("STEP ci: waiting only when a line says WAITING FOR A GITHUB "
            "MACHINE") in own
    assert "failed by itself still makes the step failed" in own
    how = deploys.steps_for(remote="origin", branch="main", vis="private",
                            ci_reruns=reruns)[3]["how"]
    assert rule in how and "STEP ci: waiting" in how


def test_every_other_repository_keeps_the_count_and_waits_for_a_second_try():
    rule = deploys.rerun_rule(2).split("In every other repository", 1)[1]
    assert "at most 2 times per run" in rule
    assert "wait for that second attempt" in rule and "count it" in rule
    assert "uploads twice" in rule
    # Re-runs off: the repository's own try is still looked for.
    off = deploys.rerun_rule(0)
    assert "may still try it once on its own" in off
    assert "check its attempt" in off and "before reporting" in off
    assert "gh run rerun" not in off
    # The re-run workflow's own runs are not checks.
    for reruns in (0, 2):
        how = deploys.ci_how(reruns)
        assert 'Runs of "Re-run dropped runs"' in how
        assert "a skipped or failed one is never a red check" in how
        assert "not watched with --exit-status" in how


def test_own_testflight_reads_the_status_before_it_starts_a_build():
    steps = review_run.steps_for(own=True, after_steps=None,
                                 has_upstream=True)
    how = next(s for s in steps if s["id"] == "testflight")["how"]
    assert how.index("tools/ci_rerun_dropped.py --status") \
        < how.index("gh workflow run testflight.yml")
    assert "start no build beside it" in how
    assert "STEP testflight: waiting" in how
    unknown = how.split("exits 1 or that line says UNKNOWN", 1)[1].split(
        "Otherwise", 1)[0]
    assert "start no build" in unknown
    assert "STEP testflight: failed" in unknown and "reason" in unknown
    assert how.index("says UNKNOWN") < how.index("gh workflow run testflight.yml")
    assert "STEP ci: waiting" not in how


ROOT = Path(__file__).resolve().parents[2]


# --- the daemon's reading, on a real clone ---------------------------------------


def _merge_commit(root, short, title):
    (root / f"{short}.txt").write_text(title + "\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", f"Merge card/{short}: {title}")


def _card(daemon, project, title):
    card, why = daemon._board.create({
        "title": title, "project": project.name, "root": str(project),
        "prompt": "go", "tool": "claude", "column_name": "backlog"})
    assert card is not None, why
    return card


def test_the_reading_lists_the_card_the_other_commit_and_the_loose_file(
        daemon, project):
    card = _card(daemon, project, "Add the haptics")
    _merge_commit(project, card["id"][:8], "Add the haptics")
    (project / "loose.txt").write_text("not committed\n")
    entry = daemon._deploy_reading_sync(dispatch.normalise_root(str(project)))
    assert entry["remote"] == "origin" and entry["branch"] == "main"
    assert [c["id"] for c in entry["cards"]] == [card["id"]]
    assert [o["subject"] for o in entry["other"]] == ["second"]
    assert entry["ahead"] == 2 and entry["changed"] >= 1
    assert entry["offered"] and entry["visibility"] == "unset"


def test_a_remote_the_project_does_not_have_is_refused_in_words(
        daemon, project):
    root = dispatch.normalise_root(str(project))
    daemon.set_deploy_remote(root, {"remote": "nowhere", "public": False})
    entry = daemon._deploy_reading_sync(root)
    assert not entry["offered"]
    assert "nowhere" in entry["reason"] and entry["visibility"] == "private"


def test_everything_pushed_and_clean_leaves_the_group(daemon, project):
    (project / "c.txt").unlink()
    _git(project, "push", "-q", "origin", "HEAD:main")
    _git(project, "fetch", "-q", "origin")
    assert daemon._reconcile_deploy() in (True, False)
    assert daemon.deploy_snapshot()["projects"] == []


def test_the_unpushed_log_carries_when_each_card_landed(daemon, project):
    card = _card(daemon, project, "Add the haptics")
    _merge_commit(project, card["id"][:8], "Add the haptics")
    entry = daemon._deploy_reading_sync(dispatch.normalise_root(str(project)))
    assert abs(entry["cards"][0]["at"] - time.time()) < 300
    old = deploys.parse_log(f"{'a' * 40}\x1fNo time here\x1e")
    assert (old[0]["subject"], old[0]["at"]) == ("No time here", 0)


def test_a_log_that_failed_is_not_an_empty_one(daemon, project, monkeypatch):
    root = dispatch.normalise_root(str(project))
    real = daemon._git_blocking

    def broken(argv, cwd, *args, **kwargs):
        if "--first-parent" in argv:
            return False, b"", "timed out"
        return real(argv, cwd, *args, **kwargs)

    monkeypatch.setattr(daemon, "_git_blocking", broken)
    daemon._reconcile_deploy()
    entry = daemon._deploy_cache[root][1]
    assert entry["read_failed"] is True and entry["cards"] == []
    assert root not in daemon._deploy_prints
    monkeypatch.setattr(daemon._board, "merged_done_since",
                        lambda since: pytest.fail("Live judged a failed reading"))
    assert daemon._live_note([(time.time(), dict(entry, tracked=True))]) is False

    # A remote list that could not be read names no page.
    def blind(argv, cwd, *args, **kwargs):
        if argv[-2:] == ["remote", "-v"]:
            return False, b"", "timed out"
        return real(argv, cwd, *args, **kwargs)

    monkeypatch.setattr(daemon, "_git_blocking", blind)
    daemon.set_deploy_remote(root, {"remote": "https://github.com/me/app"})
    entry = daemon._deploy_reading_sync(root)
    assert entry["read_failed"] and "page" not in entry
    assert (entry["offered"], entry["reason"]) == (False, deploys.REMOTES_UNREAD_REFUSAL)
    assert "news" not in entry


def test_the_map_follows_the_deploy_reading(daemon, project):
    card = _card(daemon, project, "Add the haptics")
    _merge_commit(project, card["id"][:8], "Add the haptics")

    def box():
        daemon._deploy_forget()
        daemon._reconcile_deploy()
        return {r["project"]: r for r in daemon.work_road_snapshot()["projects"]
                }[project.name]["main"]["deploy"]

    daemon._board_state = dict(daemon._build_board_state(), queue_lines=[
        {"project": project.name, "root": str(project), "taken": 0, "places": 3}])
    out = box()
    assert out["known"] and [c["id"] for c in out["cards"]] == [card["id"]]
    assert [c["id"] for c in daemon.deploy_snapshot()["projects"][0]["cards"]] == [card["id"]]
    # What a push leaves behind here: the reading asks no other machine.
    _git(project, "update-ref", "refs/remotes/origin/main", "HEAD")
    out = box()
    assert (out["known"], out["count"]) == (True, 0)


def test_the_reconcile_publishes_the_group_on_the_board(daemon, project):
    assert daemon._reconcile_deploy() is True
    group = daemon.deploy_snapshot()
    assert [p["project"] for p in group["projects"]] == [project.name]
    board = daemon._build_board_state()
    assert board["deploy"] == group
    assert board["deploy_writable"] is True
    assert daemon._reconcile_deploy() is False   # nothing moved


# --- the deploy run --------------------------------------------------------------


@pytest.mark.asyncio
async def test_deploy_opens_a_review_run_in_deploy_mode(
        daemon, project, monkeypatch):
    # A deploy spells out its own steps: a project without the pack deploys.
    monkeypatch.setattr(plain_prompts, "has_skill", lambda *a: False)
    ok, run_id = await daemon.start_deploy(str(project))
    assert ok, run_id
    rec = daemon._review_find(run_id)
    assert rec["mode"] == deploys.MODE and rec["remote"] == "origin"
    # The person's own press, with the repair switch off: a red check asks.
    assert rec["pressed_by"] == "person"
    assert deploys.CI_ASK in rec["steps"][-1]["how"]
    # Every deploy is a numbered release: the version step leads, so the
    # security check reads the notes and the commit carries them.
    assert [s["id"] for s in rec["steps"]] == ["version", "security", "commit", "push", "ci"]
    assert rec["release_version"] == "0.1.0"
    assert rec["steps"][0]["label"] == "Version 0.1.0"
    assert "never create a git tag" in rec["steps"][0]["how"]
    prompt = daemon.opened[0]["argv"][-1]
    assert "Dark Army deploy run:" in " ".join(daemon.opened[0]["argv"]) \
        or "Dark Army deploy run:" in prompt
    run = json.loads((review_run.folder_for(run_id) / "run.json").read_text())
    assert run["mode"] == "deploy"
    published = next(r for r in daemon.review_snapshot()["runs"]
                     if r["id"] == run_id)
    assert published["mode"] == "deploy"
    group = daemon.deploy_snapshot()["projects"][0]
    assert group["run"]["id"] == run_id and not group["offered"]
    assert group["reason"] == deploys.BUSY_REFUSAL
    # A second Deploy of a busy project is refused.
    ok, detail = await daemon.start_deploy(str(project))
    assert not ok and detail == deploys.BUSY_REFUSAL
    assert len(daemon.opened) == 1


@pytest.mark.asyncio
async def test_a_deploy_run_goes_from_findings_straight_to_fixing(
        daemon, project, monkeypatch):
    events: list = []
    monkeypatch.setattr(daemon, "analytics", lambda: SimpleNamespace(
        track=lambda e, p=None, **kw: events.append((e, p))))
    ok, run_id = await daemon.start_deploy(str(project))
    assert ok, run_id
    _write(run_id, "findings.md", FINDINGS)
    _observe(daemon)
    rec = daemon._review_find(run_id)
    assert rec["state"] == "fixing"        # never `picks`: nobody is asked
    # A red check asks: the step stays `started`, so the run stays open, is
    # never closed by itself and survives a restart.
    _write(run_id, "steps.md", "STEP push: done \u2014 pushed\n"
           "STEP ci: started \u2014 waiting for an answer: the timing test\n")
    _observe(daemon)
    rec = daemon._review_find(run_id)
    assert rec["state"] == "fixing" and review_run.asking(rec)
    asked_at = rec["asked_at"]
    assert asked_at > 0
    _observe(daemon)
    await daemon._flush_finished_deploys()
    rec = daemon._review_find(run_id)
    assert rec["asked_at"] == asked_at and rec["state"] == "fixing"
    assert not daemon._pty.closed
    daemon._review_save()
    kept = next(r for r in review_run.load_records(paths.REVIEW_RUNS_PATH)
                if r["id"] == run_id)
    assert review_run.asking(kept) and kept["asked_at"] == asked_at
    assert not events
    _write(run_id, "release.md", "# 0.1.0\n- Cards show a progress ring\n"
                                 "- Deploys carry a version\n")
    _write(run_id, "steps.md", "STEP version: done — 0.1.0\n"
                               "STEP security: done — clean\n"
                               "STEP commit: done — one commit\n"
                               "STEP push: done — pushed\n"
                               "STEP ci: done — CI passed\nDONE\n")
    _observe(daemon)
    assert daemon._review_find(run_id)["state"] == "done"
    _observe(daemon)
    assert [e for e in events if e[0] == "deploy_question_ended"] == [(
        "deploy_question_ended",
        {"pressed_by": "person", "outcome": "passed", "waited_minutes": 0})]
    daemon._deploy_forget()
    daemon._reconcile_deploy()
    line = next(p for p in daemon.deploy_snapshot()["projects"]
                if p["run"].get("id") == run_id)["run"]
    assert [s["status"] for s in line["steps"]] == ["done", "done", "done", "done", "done"]
    assert line["version"] == "0.1.0"
    # The pushed run is recorded as a release, once, with its notes.
    rel = daemon._build_board_state()["deploy"]["releases"]
    assert [(r["version"], r["notes"]) for r in rel] == [
        ("0.1.0", ["Cards show a progress ring", "Deploys carry a version"])]
    daemon._reconcile_deploy()
    assert len(daemon.releases_snapshot()["releases"]) == 1


@pytest.mark.asyncio
async def test_nothing_to_deploy_is_refused_and_opens_nothing(daemon, project):
    (project / "c.txt").unlink()
    _git(project, "push", "-q", "origin", "HEAD:main")
    _git(project, "fetch", "-q", "origin")
    ok, detail = await daemon.start_deploy(str(project))
    assert not ok and detail == deploys.NOTHING_REFUSAL
    ok, detail = await daemon.deploy_all()
    assert not ok and detail == "Nothing to deploy."
    assert daemon.opened == []


@pytest.mark.asyncio
async def test_deploy_all_starts_the_offered_project(
        daemon, project, monkeypatch):
    # With the launcher off nothing opens.
    daemon.board_dispatch_enabled = False
    ok, detail = await daemon.start_deploy(str(project))
    assert not ok and "not allowed to start sessions" in detail
    assert daemon.opened == []
    daemon.board_dispatch_enabled = True
    ok, detail = await daemon.deploy_all()
    assert ok and detail.startswith(f"Deploying {project.name}")
    assert len(daemon.opened) == 1
    # A Lead's press is written on the run, and the switch reaches its step.
    rec = daemon._review_runs[-1]
    ok, detail = await daemon.end_review(rec["id"])
    assert ok, detail
    daemon.deploy_repairs_enabled = True
    monkeypatch.setattr(dispatch, "DISPATCH_COOLDOWN", 0.0)
    monkeypatch.setattr(daemon, "_launch_inflight", lambda cards: [])
    ok, run_id = await daemon.start_deploy(str(project), pressed={
        "tab": "main", "terminal": "h-lead", "label": "Alpha"})
    assert ok, run_id
    rec = daemon._review_find(run_id)
    assert [rec["pressed_" + k] for k in ("by", "tab", "terminal", "label")] \
        == ["lead", "main", "h-lead", "Alpha"]
    assert deploys.CI_REPAIR in rec["steps"][-1]["how"]


@pytest.mark.asyncio
async def test_deploy_all_reaches_only_the_projects_shown(daemon, project, tmp_path):
    # The panel's project rail narrows the press: a project not shown is
    # never deployed, and the one shown is.
    ok, detail = await daemon.deploy_all(roots=[str(tmp_path / "elsewhere")])
    assert not ok and detail == "Nothing to deploy."
    assert daemon.opened == []
    ok, detail = await daemon.deploy_all(roots=[str(project)])
    assert ok and detail.startswith(f"Deploying {project.name}")
    assert len(daemon.opened) == 1


def test_a_branch_off_an_unknown_trunk_is_refused_not_offered(
        daemon, project, monkeypatch):
    monkeypatch.setattr(daemon, "_merge_trunk_sync", lambda root: "")
    root = dispatch.normalise_root(str(project))
    assert daemon._deploy_reading_sync(root)["offered"]      # on main
    _git(project, "checkout", "-q", "-b", "feature")
    _git(project, "branch", "-q", "--set-upstream-to=origin/main")
    entry = daemon._deploy_reading_sync(root)
    assert not entry["offered"]
    assert entry["reason"] == deploys.TRUNK_UNKNOWN_REFUSAL.format(
        branch="feature")


def test_with_no_upstream_and_no_setting_nothing_is_guessed(daemon, project):
    _git(project, "branch", "-q", "--unset-upstream")
    root = dispatch.normalise_root(str(project))
    entry = daemon._deploy_reading_sync(root)
    assert not entry["offered"]
    assert entry["reason"] == deploys.NO_UPSTREAM_REFUSAL.format(branch="main")
    # Named on the Mac, the same remote is used, measured without a ref.
    daemon.set_deploy_remote(root, {"remote": "origin"})
    assert daemon._deploy_reading_sync(root)["offered"]

    # No remote at all: unsaved edits are not a deploy to offer until a card
    # has been merged, and the advice names a way to get a remote.
    daemon.set_deploy_remote(root, {})
    _git(project, "remote", "remove", "origin")
    (project / "unsaved.txt").write_text("x", encoding="utf-8")
    entry = daemon._deploy_reading_sync(root)
    assert entry["changed"] and not deploys.has_news(entry)
    assert "Make a private GitHub repository" in entry["reason"]
    _git(project, "commit", "-q", "--allow-empty", "-m", "Merge card/ab12: x")
    assert deploys.has_news(daemon._deploy_reading_sync(root))

    # Published from a separate copy: the page is named, nothing is pushed,
    # and nobody is advised to send this folder's history there.
    daemon.set_deploy_remote(root, {"remote": "https://github.com/me/app"})
    entry = daemon._deploy_reading_sync(root)
    assert not entry["offered"] and entry["page"] == "me/app"
    assert "git remote add" not in entry["reason"]
    assert "repository" not in entry["reason"]
    # The address added as a remote opens nothing: not while the page's work
    # was never read here, nor while this folder does not hold it.
    _git(project, "remote", "add", "pub", "https://github.com/me/app.git")
    refused = deploys.ADDRESS_ONLY_REFUSAL.format(remote="pub")
    entry = daemon._deploy_reading_sync(root)
    assert (entry["offered"], entry["reason"]) == (False, refused)
    assert entry["address_only"]
    _git(project, "checkout", "-q", "--orphan", "elsewhere")
    _git(project, "commit", "-q", "--allow-empty", "-m", "another history")
    _git(project, "update-ref", "refs/remotes/pub/main", "HEAD")
    _git(project, "checkout", "-q", "-f", "main")
    entry = daemon._deploy_reading_sync(root)
    assert (entry["offered"], entry["reason"]) == (False, refused)
    # Part of this folder's work: offered, though main tracks nothing.
    _git(project, "update-ref", "refs/remotes/pub/main", "HEAD~1")
    entry = daemon._deploy_reading_sync(root)
    assert entry["offered"] and entry["remote"] == "pub" and "page" not in entry
    assert "address_only" not in entry


@pytest.mark.asyncio
async def test_a_project_whose_review_steps_leave_push_out_is_never_pushed(
        daemon, project, monkeypatch):
    monkeypatch.setattr(daemon, "_pack_after_steps", lambda canonical: [
        {"id": "commit", "label": "Commit", "how": "commit it"}])
    ok, detail = await daemon.start_deploy(str(project))
    assert not ok and detail == deploys.NO_PUSH_STEP_REFUSAL
    assert daemon.opened == []


@pytest.mark.asyncio
async def test_a_finished_run_with_its_terminal_open_is_not_offered(
        daemon, project, monkeypatch):
    ok, run_id = await daemon.start_deploy(str(project))
    assert ok
    _write(run_id, "findings.md", FINDINGS)
    _write(run_id, "steps.md", "STEP security: failed — a key\n"
                               "STEP commit: skipped\nSTEP push: skipped\nDONE\n")
    _observe(daemon)
    _observe(daemon)
    assert daemon._review_find(run_id)["state"] == "done"
    monkeypatch.setattr(daemon, "_review_terminal_open", lambda rec: True)
    # Active holder: its session is working or waiting on a person.
    for kind in ("running", "waiting"):
        monkeypatch.setattr(daemon, "_review_hold_state", lambda rec, k=kind: k)
        daemon._deploy_note_terminals()
        daemon._deploy_forget()
        daemon._reconcile_deploy()
        entry = daemon.deploy_snapshot()["projects"][0]
        assert not entry["offered"]
        assert entry["reason"] == deploys.TERMINAL_OPEN_REFUSAL
        # The refusal is never a dead end: the row names the run to End.
        assert entry["held_run"] == run_id
        assert entry["held_stale"] is False
        assert entry["held_note"] == deploys.HELD_NOTES[kind]
    # Stale holder: idle or gone. Still named (End closes it), but it holds
    # nothing: DEPLOY stays offered and the note says what the press does.
    monkeypatch.setattr(daemon, "_review_hold_state", lambda rec: "")
    daemon._deploy_note_terminals()
    daemon._deploy_forget()
    daemon._reconcile_deploy()
    entry = daemon.deploy_snapshot()["projects"][0]
    assert entry["offered"]
    assert entry["reason"] != deploys.TERMINAL_OPEN_REFUSAL
    assert entry["held_run"] == run_id
    assert entry["held_stale"] is True
    assert entry["held_note"] == deploys.HELD_NOTES["stale"]
    assert entry["held_note"] == (
        "The last review/deploy finished and its terminal is still open. "
        "Deploy closes it first, then starts a new one.")
    # Idle holder on a row that offers no Deploy: the note must not name it.
    root = dispatch.normalise_root(str(project))
    reading = dict(daemon._deploy_cache[root][1], offered=False, reason="no")
    with monkeypatch.context() as m:
        m.setattr(daemon, "_deploy_reading_sync", lambda r: dict(reading))
        daemon._deploy_forget()
        daemon._reconcile_deploy()
    entry = daemon.deploy_snapshot()["projects"][0]
    assert not entry["offered"] and entry["held_stale"] is True
    assert entry["held_note"] == (
        "The last review/deploy finished and its terminal is still open. "
        "End that run closes it.")
    for kind in ("running", "waiting"):
        assert "End it to deploy again." in deploys.HELD_NOTES[kind]
    monkeypatch.setattr(daemon, "_review_hold_state", lambda rec: "running")
    daemon._deploy_note_terminals()
    # Once that terminal is gone, the next pass offers DEPLOY again and
    # names no held run.
    monkeypatch.setattr(daemon, "_review_terminal_open", lambda rec: False)
    daemon._deploy_note_terminals()
    daemon._deploy_forget()
    daemon._reconcile_deploy()
    entry = daemon.deploy_snapshot()["projects"][0]
    assert entry["held_run"] == ""
    assert entry["held_note"] == "" and entry["held_stale"] is False
    assert entry["reason"] != deploys.TERMINAL_OPEN_REFUSAL


@pytest.mark.asyncio
async def test_deploy_all_keeps_a_lasting_refusal_on_the_row(
        daemon, project, monkeypatch):
    from dark_army_daemon import daemon_deploy
    root = dispatch.normalise_root(str(project))
    calls = []

    async def refuse(r):
        calls.append(r)
        return False, "the tool is not installed"
    monkeypatch.setattr(daemon, "start_deploy", refuse)
    monkeypatch.setattr(dispatch, "DISPATCH_COOLDOWN", -1.0)
    await daemon._deploy_rest([root])
    assert calls == [root]                 # a lasting refusal is not retried
    daemon._reconcile_deploy()
    entry = daemon.deploy_snapshot()["projects"][0]
    assert entry["reason"] == "the tool is not installed"
    calls.clear()

    async def busy(r):
        calls.append(r)
        return False, dispatch.COOLDOWN_REFUSAL
    monkeypatch.setattr(daemon, "start_deploy", busy)
    await daemon._deploy_rest([root])
    assert len(calls) == daemon_deploy.DEPLOY_RETRIES


def test_a_dirty_project_keeps_its_row_until_it_is_read_again(
        daemon, project, monkeypatch):
    from dark_army_daemon import daemon_deploy
    root = dispatch.normalise_root(str(project))
    daemon._reconcile_deploy()
    assert daemon.deploy_snapshot()["projects"]
    monkeypatch.setattr(daemon_deploy, "MAX_REFRESH_PER_PASS", 0)
    daemon._deploy_forget(root)
    daemon._reconcile_deploy()
    assert [p["root"] for p in daemon.deploy_snapshot()["projects"]] == [root]
    assert root in daemon._deploy_dirty     # still owed a fresh reading


# --- the doors --------------------------------------------------------------------


def test_both_presses_are_on_both_phone_tuples():
    for name in ("deploy_start", "deploy_all"):
        assert name in ApiServer.LAN_ACTIONS
        assert name in ApiServer.REMOTE_ACTIONS
        assert name in ApiServer.DEPLOY_ACTIONS


@pytest.mark.asyncio
async def test_a_phone_deploy_reaches_the_verb_through_the_lan_door(
        daemon, project):
    server = ApiServer(daemon)
    status, _c, body = await server._lan_run(
        "deploy_start", {"root": str(project)})
    assert status == 200, body
    status, _c, body = await server._lan_run(
        "deploy_start", {"root": str(project)})
    assert status == 409 and deploys.BUSY_REFUSAL.encode() in body


def test_an_unauthenticated_deploy_press_never_reaches_the_daemon():
    from dark_army_daemon.api_server import _Request
    server = ApiServer(object())
    server.token = "the-secret"
    body = b'{"action": "deploy_all"}'
    bad = _Request("POST", "/api/action", {},
                   {"content-type": "application/json"}, body)
    assert server._review_request(bad) is None
    good = _Request("POST", "/api/action", {},
                    {"content-type": "application/json",
                     "x-bob-token": "the-secret"}, body)
    assert server._review_request(good)[0] == "deploy_all"


# --- the menu bar's setting -------------------------------------------------------


class _DeployDaemon:
    def __init__(self):
        self.set = []
        self.fed = []

    def set_deploy_remote(self, root, entry):
        self.set.append((root, entry))

    def set_deploy_remotes(self, mapping):
        self.fed.append(dict(mapping))


def _app(monkeypatch, saved):
    from dark_army_menubar import app as A
    from tests.test_menubar import _action_app
    monkeypatch.setattr(A, "save_preferences",
                        lambda updates: saved.append(updates))
    return _action_app(_daemon=_DeployDaemon(), _loop=None)


def test_the_setting_stores_the_remote_and_the_chip_strings(monkeypatch):
    saved = []
    app = _app(monkeypatch, saved)
    app._set_deploy_remote_root({"root": "/x", "remote": "origin"})
    app._set_deploy_remote_root({"root": "/x", "public": "true"})
    assert app._settings["deploy_remote_by_root"] == {
        "/x": {"remote": "origin", "public": True}}
    app._set_deploy_remote_root({"root": "/x", "public": ""})
    app._set_deploy_remote_root({"root": "/x", "remote": ""})
    assert app._settings["deploy_remote_by_root"] == {}
    assert app._daemon.set[-1] == ("/x", None)
    assert saved[-1] == {"deploy_remote_by_root": {}}
    # And the startup feed hands the stored table to the daemon.
    from dark_army_menubar import app as A
    feed = inspect.getsource(A.BobCompanionApp._start_daemon_thread)
    assert 'set_deploy_remotes(\n            self._settings.get("deploy_remote_by_root", {}))' in feed
    assert A.BobCompanionApp.PANEL_ACTIONS["set_deploy_remote_root"]


def test_a_remote_git_would_read_as_an_option_is_never_stored(monkeypatch):
    saved = []
    app = _app(monkeypatch, saved)
    app._set_deploy_remote_root({"root": "/x", "remote": "--upload-pack=x"})
    app._set_deploy_remote_root(
        {"root": "/x", "remote": "https://me:made-up@example.com/a.git"})
    app._set_deploy_remote_root("/x")
    app._set_deploy_remote_root({"remote": "origin"})
    assert saved == [] and app._daemon.set == []


# --- the timed refresh reuses an unmoved repository's reading -------------------


def _age(daemon, root, status=True):
    at, reading = daemon._deploy_cache[root]
    daemon._deploy_cache[root] = (at - deploys.REFRESH_SECONDS - 1, reading)
    if status and root in getattr(daemon, "_deploy_status_at", {}):
        daemon._deploy_status_at[root] -= deploys.STATUS_RECHECK_SECONDS + 1


def _spy_git(daemon, monkeypatch):
    from dark_army_daemon import cpu_watch
    asked = []
    real = daemon._git_blocking

    def spy(argv, root, **kw):
        asked.append(cpu_watch.spawn_label(argv))
        return real(argv, root, **kw)
    monkeypatch.setattr(daemon, "_git_blocking", spy)
    return asked


def test_a_timed_refresh_of_an_unmoved_repo_asks_git_status_only(
        daemon, project, monkeypatch):
    root = dispatch.normalise_root(str(project))
    daemon._reconcile_deploy()
    first = daemon.deploy_snapshot()["projects"]
    _age(daemon, root)
    asked = _spy_git(daemon, monkeypatch)
    daemon._reconcile_deploy()
    assert asked == ["git status"]
    assert daemon.deploy_snapshot()["projects"] == first


def test_inside_the_status_window_an_unmoved_repo_asks_no_git(
        daemon, project, monkeypatch):
    root = dispatch.normalise_root(str(project))
    daemon._reconcile_deploy()
    first = daemon.deploy_snapshot()["projects"]
    _age(daemon, root, status=False)
    asked = _spy_git(daemon, monkeypatch)
    daemon._reconcile_deploy()
    assert asked == []
    assert daemon.deploy_snapshot()["projects"] == first
    # A commit still shows at the next pass: `.git` moved.
    (project / "b3.txt").write_text("x\n")
    _git(project, "add", "b3.txt")
    _git(project, "commit", "-q", "-m", "more")
    _age(daemon, root, status=False)
    daemon._reconcile_deploy()
    assert len(asked) > 2
    # A status-confirmed reuse restarts the window.
    _age(daemon, root)
    asked.clear()
    daemon._reconcile_deploy()
    assert asked == ["git status"]
    _age(daemon, root, status=False)
    asked.clear()
    daemon._reconcile_deploy()
    assert asked == []


def test_a_commit_or_an_edit_makes_the_timed_refresh_read_in_full(
        daemon, project, monkeypatch):
    root = dispatch.normalise_root(str(project))
    daemon._reconcile_deploy()
    asked = _spy_git(daemon, monkeypatch)
    # A new commit moves `.git`: the fingerprint differs, read in full.
    (project / "b2.txt").write_text("x\n")
    _git(project, "add", "b2.txt")
    _git(project, "commit", "-q", "-m", "more")
    _age(daemon, root)
    daemon._reconcile_deploy()
    assert len(asked) > 2 and "git status" in asked
    # An uncommitted edit leaves `.git` alone but moves the dirty count.
    asked.clear()
    (project / "loose-2.txt").write_text("y\n")
    _age(daemon, root)
    daemon._reconcile_deploy()
    assert len(asked) > 2
    # A forced reading never reuses.
    asked.clear()
    daemon._deploy_forget(root)
    daemon._reconcile_deploy()
    assert len(asked) > 2


def test_a_reading_past_the_reuse_ceiling_is_read_in_full(
        daemon, project, monkeypatch):
    root = dispatch.normalise_root(str(project))
    daemon._reconcile_deploy()
    printed, changed, at = daemon._deploy_prints[root]
    daemon._deploy_prints[root] = (printed, changed,
                                   at - deploys.REUSE_MAX_SECONDS - 1)
    _age(daemon, root)
    asked = _spy_git(daemon, monkeypatch)
    daemon._reconcile_deploy()
    assert len(asked) > 2


def test_the_re_run_count_is_a_clamped_setting_shared_with_own_testflight():
    assert deploys.clamp_ci_reruns(9) == deploys.CI_RERUNS_MAX
    assert deploys.clamp_ci_reruns(-1) == 0
    assert deploys.clamp_ci_reruns("x") == deploys.CI_RERUNS
    assert deploys.clamp_ci_reruns(True) == deploys.CI_RERUNS
    three = deploys.steps_for(remote="origin", branch="main", vis="private",
                              ci_reruns=3)[3]["how"]
    assert "at most 3 times per run" in three
    # A fresh run when the workflow allows it: a re-run may be refused.
    assert "gh workflow run <its file> --ref <branch>" in three
    assert "run_attempt above 1" in three
    off = deploys.steps_for(remote="origin", branch="main", vis="private",
                            ci_reruns=0)[3]["how"]
    assert "gh run rerun" not in off and "re-runs are off" in off
    own = review_run.steps_for(own=True, after_steps=None, has_upstream=True,
                               ci_reruns=1)
    tf = next(s for s in own if s["id"] == "testflight")["how"]
    assert "gh workflow run testflight.yml" in tf
    assert "at most 1 times per run" in tf and "gh run watch" in tf
    # The daemon's setter clamps, and the deploy reads it.
    from dark_army_daemon.daemon_deploy import DeployVerbsMixin

    class D(DeployVerbsMixin):
        pass
    d = D()
    assert d._ci_reruns() == deploys.CI_RERUNS
    d.set_deploy_ci_reruns(7)
    assert d._ci_reruns() == deploys.CI_RERUNS_MAX
    d.set_deploy_ci_reruns(0)
    assert d._ci_reruns() == 0


def test_a_red_run_after_the_push_gets_one_repair_round():
    # 0.3.0 and 0.4.0 both went red on CI with tests that held on the Mac.
    # Off (the default) the deploy says what failed and asks; on, it reads
    # the failure, fixes it once and pushes again.
    kw = dict(remote="origin", branch="main", vis="private")
    asks = deploys.steps_for(**kw)[3]["how"]
    repairs = deploys.steps_for(repairs=True, **kw)[3]["how"]
    assert deploys.CI_ASK in asks and deploys.CI_REPAIR not in asks
    assert deploys.CI_REPAIR in repairs and deploys.CI_ASK not in repairs
    both = asks + repairs
    assert both.count(deploys.NO_CANCEL) == 2
    assert both.count(deploys.TEST_RULE) == 2
    assert both.count("gh run view <id> --log-failed") == 2
    assert "never --force" in asks and "never --force" in repairs
    assert "One repair round only" in repairs
    assert "Reduce Motion" in repairs and "OCR" in repairs
    # These words are the whole guard: nothing else stops the run's push.
    assert "change, commit and push nothing" in deploys.CI_ASK
    assert f"bob-actions: {deploys.CI_YES} | {deploys.CI_NO}" in deploys.CI_ASK
    assert "STEP ci: started \u2014 waiting for an answer:" in deploys.CI_ASK
    assert "is not a yes" in deploys.CI_ASK
    # A second security pass that blocks leaves the repair unpushed and the
    # first push's lines as they were.
    assert "do not push the repair" in deploys.CI_ASK
    assert "STEP ci: failed \u2014 <the BLOCK>, repair not pushed" in deploys.CI_ASK
    assert ("never rewrite the first push's security, commit or push lines"
            in deploys.CI_ASK)
    assert "add to findings.md" in deploys.CI_ASK
    # The prompt allows that one question, and only when the step asks.
    for repairing in (False, True):
        run = review_run.new_record(
            run_id="abcd1234", root="/p", project="p", tool="claude",
            scope="remote", scope_line="x", upstream="origin/main",
            steps=deploys.steps_for(repairs=repairing, **kw), now=1.0)
        run.update(mode=deploys.MODE, remote="origin", visibility="private")
        text = deploys.prompt(run)
        assert deploys.TEST_RULE in text
        assert ("except the one question the `ci` step describes"
                in text) is (not repairing)
    # Dark Army's own TestFlight step keeps the plain re-run rule.
    own = review_run.steps_for(own=True, after_steps=None, has_upstream=True,
                               ci_reruns=1)
    tf = next(s for s in own if s["id"] == "testflight")["how"]
    assert deploys.CI_REPAIR not in tf and deploys.CI_ASK not in tf


def test_the_review_skill_checks_tests_that_hold_only_on_this_mac():
    text = (Path(__file__).resolve().parents[2]
            / ".claude/skills/review/SKILL.md").read_text(encoding="utf-8")
    assert "### A test that holds only on this Mac" in text
    assert "graded **FIX**" in text.split("### A test that holds only on this Mac")[1]


# --- a batch's one commit (several cards merged together) ------------------------


def test_a_batch_commit_names_every_card_it_carries():
    a, b, c = "1" * 32, "2" * 32, "3" * 32
    commits = deploys.parse_log(
        f"{'a' * 40}\x1fMerge batch/01234567: 3 cards\x1e\n".encode())
    assert deploys.batch_shas(commits) == ["a" * 40]
    deploys.add_batch_cards(commits, (
        f"{'a' * 40}\x00Card: {a}\nReview: SHIP\n\nCard: {b}\n\n"
        f"Card: {c}\n\x00").encode())
    assert commits[0]["cards"] == [a, b, c]
    cards = {x[:8]: {"id": x, "title": x[:1]} for x in (a, b, c)}
    entry = deploys.build_entry(
        root="/p", project="p", branch="main", remote="origin", remote_url="",
        vis="private", commits=commits, total=1, changed=0,
        cards_by_short=cards)
    assert [r["id"] for r in entry["cards"]] == [a, b, c]
    assert {r["sha"] for r in entry["cards"]} == {"a" * 12}
    assert entry["other"] == []
    # Only under the batch subject.
    commits = deploys.parse_log(
        f"{'a' * 40}\x1fTidy the docs\x1e".encode())
    assert deploys.batch_shas(commits) == []
    deploys.add_batch_cards(
        commits, f"{'a' * 40}\x00Card: {'1' * 32}\x00".encode())
    assert commits[0].get("cards", []) == []
    entry = deploys.build_entry(
        root="/p", project="p", branch="main", remote="origin", remote_url="",
        vis="private", commits=commits, total=1, changed=0,
        cards_by_short={"11111111": {"id": "1" * 32, "title": "one"}})
    assert entry["cards"] == [] and len(entry["other"]) == 1
    # Bodies are read apart from the subjects.
    argv = deploys.argv_unpushed("/r", "origin", "main", True)
    assert not any("%b" in part for part in argv)
    bodies = deploys.argv_bodies("/r", ["a" * 40])
    assert "-z" in bodies and "--format=%H%x00%b" in bodies
    how = deploys.steps_for(remote="origin", branch="main",
                            vis="private")[1]["how"]
    assert "Merge batch/" in how


def _entry(commits, cards):
    return deploys.build_entry(
        root="/p", project="p", branch="main", remote="origin", remote_url="",
        vis="private", commits=commits, total=len(commits), changed=0,
        cards_by_short={c["id"][:8]: c for c in cards})


def test_a_joint_landing_names_every_card_it_carries():
    a, b = ({"id": x * 32, "title": x} for x in "12")
    commit = {"sha": "a" * 40,
              "subject": "Land three finished cards together: 11111111, 22222222, 33333333"}
    assert deploys.commit_short_ids(commit) == ["1" * 8, "2" * 8, "3" * 8]
    entry = _entry([commit], [a, b])     # the third is no card the board knows
    assert [c["id"] for c in entry["cards"]] == [a["id"], b["id"]]
    assert entry["other"] == []
    assert deploys.commit_short_ids({"subject": "Land the plane: 11111111"}) == []
    # A single card's merge subject.
    assert deploys.card_short_id("Merge card/8469feb3: Show the thing") == "8469feb3"
    assert deploys.card_short_id(
        "Merge card/4c7814f0-stop-the-mac-board: Mac board") == "4c7814f0"
    assert deploys.card_short_id("Merge branch 'card/abcd1234-x'") == "abcd1234"
    assert deploys.card_short_id("Fix the build") == ""
    assert deploys.card_short_id("Merge branch 'main'") == ""
    # A card named by two commits is listed once.
    card = {"id": "1" * 32, "title": "One", "done_at": 5}
    entry = _entry([{"sha": "b" * 40, "subject": "Merge card/11111111: again", "at": 9},
                    {"sha": "a" * 40, "subject": "Merge card/11111111: One", "at": 7}], [card])
    assert [(c["sha"], c["at"]) for c in entry["cards"]] == [("b" * 12, 9)]
    assert entry["other"] == [] and entry["ahead"] == 2


def test_a_web_address_with_a_password_is_refused_and_an_old_one_still_works():
    for bad in ("https://me:made-up@example.com/a.git", "HTTP://token@example.com/a",
                "https://me@example.com", "ssh://me:made-up@example.com/a.git",
                "SSH://git:p@ss@example.com:22/a"):
        assert deploys.holds_secret(bad), bad
        assert deploys.clean_entry({"remote": bad}) == {"remote": bad}
    for fine in ("https://example.com/@scope/a.git", "git@example.com:me/a.git",
                 "ssh://git@example.com/a.git", "ssh://git@example.com:22/a",
                 "origin", "", None):
        assert not deploys.holds_secret(fine), fine
