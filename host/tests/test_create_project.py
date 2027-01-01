# host/tests/test_create_project.py
"""Lead Agents making a new project (`dark_army_create_project`).

What must hold: only Lead Agents may ask; the folder is made directly
inside the projects folder under a slug name and never over something that
exists or loose in the home folder; the project is enrolled (git and a first
commit come with that); the purpose lands in its notes; the pack is asked of
whoever owns it and nothing else is started.
"""
import os
import subprocess

import pytest

from dark_army_daemon import channel_server as cs
from dark_army_daemon import enrollment
from dark_army_daemon import new_project
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

MISSION = "mission-session"


# ── the pure half ──────────────────────────────────────────────────────


@pytest.mark.parametrize("typed, slug", [
    ("  store_sim  ", "store-sim"),
])
def test_names_normalise_to_a_slug(typed, slug):
    assert new_project.check_name(typed) == (slug, "")


@pytest.mark.parametrize("bad", [
    "", "a", "../escape", "a/b", ".hidden", "1starts-with-digit", "x" * 41,
    "dots.in.name", "~", "a--b-",
])
def test_bad_names_are_refused(bad):
    slug, refusal = new_project.check_name(bad)
    if slug:  # "a--b-" normalises to "a-b", which is a fine name
        assert new_project.NAME_RE.match(slug)
    else:
        assert refusal == new_project.NAME_REFUSAL


def test_the_default_folder_is_the_most_common_parent(tmp_path):
    home = tmp_path / "home"
    play = home / "code" / "play"
    work = home / "code" / "work"
    for p in (play / "a", play / "b", work / "c", home / "loose"):
        p.mkdir(parents=True)
    roots = [str(play / "a"), str(play / "b"), str(work / "c"),
             str(home / "loose")]
    assert new_project.default_projects_folder(roots, str(home)) == \
        os.path.realpath(play)


def test_the_home_folder_is_never_the_default(tmp_path):
    home = tmp_path / "home"
    (home / "loose").mkdir(parents=True)
    assert new_project.default_projects_folder(
        [str(home / "loose")], str(home)) == ""


def test_an_override_wins(tmp_path):
    chosen = tmp_path / "mine"
    chosen.mkdir()
    assert new_project.resolve_projects_folder(
        str(chosen), ["/somewhere/else/a"], str(tmp_path)) == \
        os.path.realpath(chosen)


def test_make_folder_makes_one_folder_directly_inside(tmp_path):
    base = tmp_path / "projects"
    base.mkdir()
    root, refusal = new_project.make_folder(str(base), "Trains", str(tmp_path / "h"))
    assert refusal == ""
    assert root == os.path.join(os.path.realpath(base), "trains")
    assert os.path.isdir(root)


def test_make_folder_refuses_an_existing_path(tmp_path):
    base = tmp_path / "projects"
    (base / "trains").mkdir(parents=True)
    assert new_project.make_folder(str(base), "trains", str(tmp_path / "h")) == \
        ("", new_project.EXISTS_REFUSAL)


def test_make_folder_refuses_home_and_root(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    assert new_project.make_folder(str(home), "trains", str(home)) == \
        ("", new_project.UNSAFE_FOLDER_REFUSAL)
    assert new_project.make_folder("/", "trains", str(home)) == \
        ("", new_project.UNSAFE_FOLDER_REFUSAL)
    assert not (home / "trains").exists()


def test_make_folder_with_no_folder_says_so(tmp_path):
    assert new_project.make_folder("", "trains", str(tmp_path)) == \
        ("", new_project.NO_FOLDER_REFUSAL)


# ── the daemon verb ────────────────────────────────────────────────────


@pytest.fixture
def ledger(enforce_enrolment, monkeypatch, tmp_path):
    """The real enrolment gate over conftest's private ledger, and a git
    identity and config of the test's own so the first commit can be made in
    the sandbox. CI's runner has no git identity and enrolment checks
    `git config` for one; this Mac's global and system config (signing,
    `useConfigOnly`, templates) must not reach the run either."""
    for key, value in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                       ("GIT_COMMITTER_NAME", "t"),
                       ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(key, value)
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("[user]\n\tname = Dark Army Test\n"
                         "\temail = test@example.invalid\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return enforce_enrolment


def _daemon(tmp_path, monkeypatch, caller=MISSION):
    daemon = BobDaemon(headless=True)
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    daemon._board = store
    monkeypatch.setattr(daemon, "mission_snapshot",
                        lambda: {"session_id": MISSION})

    async def fresh(port):
        return caller

    monkeypatch.setattr(daemon, "_board_request_session_fresh", fresh)
    base = tmp_path / "projects"
    base.mkdir()
    daemon.projects_folder_override = str(base)
    return daemon, store, base


def _ask(daemon, **fields):
    msg = {"type": "project_create_request", "port": 51000}
    msg.update(fields)
    return daemon._handle_project_create_request(msg)


class _PackOwner:
    def __init__(self):
        self.asked = []

    def on_pack_request(self, root, profile):
        self.asked.append((root, profile))


@pytest.mark.asyncio
async def test_mission_control_makes_an_enrolled_git_project(
        tmp_path, monkeypatch, ledger):
    daemon, store, base = _daemon(tmp_path, monkeypatch)
    owner = _PackOwner()
    daemon.add_observer(owner)
    try:
        started = []
        monkeypatch.setattr(daemon, "_dispatch_card_locked",
                            lambda *a, **k: started.append(a))
        reply = await _ask(daemon, name="Model Trains 2", profile="web+mac",
                           purpose="A model-trains game that keeps players coming back.")
        assert reply["ok"] is True, reply
        root = reply["root"]
        assert root == os.path.join(os.path.realpath(base), "model-trains-2")
        assert root in enrollment.enrolled_roots()
        head = subprocess.run(["git", "-C", root, "rev-parse", "--verify", "HEAD"],
                              capture_output=True)
        assert head.returncode == 0, ("enrolment makes the first commit", reply["detail"])
        notes = store.knowledge_for(root)
        assert [n["key"] for n in notes] == ["purpose"]
        assert "model-trains" in notes[0]["answer"]
        assert owner.asked == [(root, "web+mac")]
        assert "asked for the web+mac agent pack" in reply["detail"]
        assert started == [], "making a project starts nothing"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_new_project_lands_on_the_boards_list(
        tmp_path, monkeypatch, ledger):
    """A project made with no session in it yet is on the rail at once, not
    only under + (19 Dec 2026: `meeting-dictation` was missing)."""
    from dark_army_daemon import paths
    monkeypatch.setattr(paths, "BOARD_PROJECTS_PATH",
                        tmp_path / "board-projects.json")
    daemon, store, base = _daemon(tmp_path, monkeypatch)
    try:
        reply = await _ask(daemon, name="trains")
        assert reply["ok"] is True, reply
        root = reply["root"]
        projects = daemon._board_projects()
        assert root in [p["root"] for p in projects]
        assert root not in [p["root"] for p in daemon._addable_projects(projects)]
        assert "not added to the board" not in reply["detail"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_only_mission_control_may_make_a_project(
        tmp_path, monkeypatch, ledger):
    daemon, store, base = _daemon(tmp_path, monkeypatch, caller="some-worker")
    try:
        reply = await _ask(daemon, name="trains", profile="web")
        assert reply == {"ok": False,
                         "detail": "only Lead Agents can create a project"}
        assert list(base.iterdir()) == []
    finally:
        store.close()


@pytest.mark.asyncio
async def test_an_unknown_caller_is_refused(tmp_path, monkeypatch, ledger):
    daemon, store, base = _daemon(tmp_path, monkeypatch, caller="")
    try:
        reply = await _ask(daemon, name="trains")
        assert reply["ok"] is False
        assert list(base.iterdir()) == []
    finally:
        store.close()


@pytest.mark.asyncio
async def test_an_existing_folder_is_never_reused(tmp_path, monkeypatch, ledger):
    daemon, store, base = _daemon(tmp_path, monkeypatch)
    (base / "trains").mkdir()
    (base / "trains" / "mine.txt").write_text("keep")
    try:
        reply = await _ask(daemon, name="trains")
        assert reply == {"ok": False, "detail": new_project.EXISTS_REFUSAL}
        assert enrollment.enrolled_roots() == set()
    finally:
        store.close()


@pytest.mark.asyncio
async def test_no_pack_owner_says_so_and_still_makes_the_project(
        tmp_path, monkeypatch, ledger):
    daemon, store, base = _daemon(tmp_path, monkeypatch)
    try:
        reply = await _ask(daemon, name="trains", profile="ios")
        assert reply["ok"] is True
        assert "could not be installed from here" in reply["detail"]
    finally:
        store.close()


@pytest.mark.asyncio
async def test_a_bad_profile_is_refused_before_anything_is_made(
        tmp_path, monkeypatch, ledger):
    daemon, store, base = _daemon(tmp_path, monkeypatch)
    try:
        reply = await _ask(daemon, name="trains", profile="../../etc")
        assert reply == {"ok": False, "detail": new_project.PROFILE_REFUSAL}
        long_mix = "+".join(["k" + "a" * 39] * 9)
        reply = await _ask(daemon, name="trains", profile=long_mix)
        assert reply == {"ok": False, "detail": new_project.PROFILE_REFUSAL}
        assert list(base.iterdir()) == []
        assert new_project.check_profile("+".join("abcdefghi")) == (
            "", new_project.PROFILE_REFUSAL)
        assert new_project.check_profile("web\n+mac") == (
            "", new_project.PROFILE_REFUSAL)
    finally:
        store.close()


# ── the channel tool ───────────────────────────────────────────────────


def test_the_tool_is_claude_only():
    claude = [t["name"] for t in cs.tools_for_host(cs.HOST_CLAUDE)]
    codex = [t["name"] for t in cs.tools_for_host(cs.HOST_CODEX)]
    assert "dark_army_create_project" in claude
    assert "dark_army_create_project" not in codex


def test_the_tool_takes_a_name_and_never_a_path():
    tool = next(t for t in cs.tools_for_host(cs.HOST_CLAUDE)
                if t["name"] == "dark_army_create_project")
    assert set(tool["inputSchema"]["properties"]) == {"name", "profile", "purpose", "github"}
    # A bool, never an address or an owner: the repository is always private
    # and named after the folder.
    assert tool["inputSchema"]["properties"]["github"]["type"] == "boolean"


def test_the_message_type_is_answered_and_refused_with_a_reply():
    from dark_army_daemon import daemon as daemon_mod
    assert "project_create_request" in daemon_mod.CHANNEL_MESSAGE_TYPES
