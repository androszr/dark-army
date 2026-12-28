"""The papercut mirror (`docs/agent-issues.md`, *Mirrored to Dark Army's own
board*): a report about something the pack ships also files or folds on Dark
Army's own root. A real `BoardStore` over a temp `board.db`, the real vendored
pack tree, and `_find_own_checkout` / `pack_ledger.entry` stubbed."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from dark_army_daemon import analytics
from dark_army_daemon import channel_server as cs
from dark_army_daemon import daemon_board
from dark_army_daemon import enrollment
from dark_army_daemon import papercut as pc
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar import pack_install, pack_ledger, pack_render

PORT = 51000
PORT2 = 51001


def _attach(d, port, pid, sid, root):
    d._handle_channel_message({
        "type": "channel_attach", "port": port, "pid": pid, "cwd": str(root),
        "session_id": sid, "is_channel": True,
        "secret": "chan-secret-0123456789", "host": cs.HOST_CLAUDE})
    d._session_states[sid] = {"pid": pid, "last_event": 0, "project": root.name}


@pytest.fixture
def world(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    roots = {}
    for name in ("proj", "proj2", "own"):
        (tmp_path / name).mkdir()
        roots[name] = os.path.realpath(str(tmp_path / name))
    _attach(d, PORT, 4242, "s1", tmp_path / "proj")
    _attach(d, PORT2, 4243, "s2", tmp_path / "proj2")
    d._agents_snapshot_cache = {"running": [
        {"session_id": "s1", "cwd": str(tmp_path / "proj"), "project": "proj"},
        {"session_id": "s2", "cwd": str(tmp_path / "proj2"), "project": "proj2"}]}
    state = {"own": roots["own"], "known": set(roots.values())}
    monkeypatch.setattr(d, "_known_project_roots", lambda: set(state["known"]))
    monkeypatch.setattr(d, "_board_projects", lambda: [
        {"name": n, "root": r} for n, r in roots.items()])
    by_cwd = {str(tmp_path / n): r for n, r in roots.items()}
    monkeypatch.setattr(enrollment, "root_enrolled",
                        lambda cwd: by_cwd.get(str(cwd), roots["proj"]) if cwd else "")
    monkeypatch.setattr(daemon_board, "_find_own_checkout",
                        lambda: state["own"])
    prefixes = {roots["proj"]: {"prefix": "xy"},
                roots["proj2"]: {"prefix": "pq"}}
    monkeypatch.setattr(pack_ledger, "entry", lambda r: prefixes.get(r))
    monkeypatch.setattr(pack_install, "pack_root",
                        lambda *a, **k: pack_render.vendor_dir())
    published = []

    async def publish():
        published.append(1)
    monkeypatch.setattr(d, "_publish_board", publish)
    pushes = []
    monkeypatch.setattr(d, "_push_phone_alerts",
                        lambda *a, **k: pushes.append(a), raising=False)
    d._test = {"roots": roots, "state": state, "prefixes": prefixes,
               "pushes": pushes, "published": published}
    try:
        yield d, store, roots
    finally:
        store.close()


def _args(**over):
    base = {"type": "board_papercut_request", "port": PORT, "pid": 4242,
            "subject_kind": "skill", "subject": "buildidea",
            "tried": "Ran close-out.sh", "expected": "It frees the worktree",
            "happened": "It exited 2 with no output. Nothing was freed.",
            "fix": "Print the reason", "excerpt": "exit 2"}
    base.update(over)
    return base


def _at(store, root):
    return [c for c in store.cards() if c["title"].startswith("Papercut: ")
            and c["root"] == root]


async def _file(d, **over):
    return await d._handle_board_papercut_request(_args(**over))


def _notes(store, card):
    return [m for m in store.messages(card["id"])
            if "Papercut seen again" in str(m.get("body") or m.get("text") or "")]


@pytest.mark.asyncio
async def test_a_pack_skill_report_files_on_both_boards(world):
    d, store, roots = world
    reply = await _file(d)
    assert reply["ok"], reply
    [mine] = _at(store, roots["proj"])
    [theirs] = _at(store, roots["own"])
    for card in (mine, theirs):
        assert card["filed_by"] == "papercut"
        assert card["finding_key"] == "papercut:skill:buildidea"
        assert card["column_name"] == "prep"
    assert pc.MIRROR_NOTE in theirs["prompt"]
    assert theirs["author"] != "s1" and mine["author"] == "s1"
    assert "Reported from proj" in theirs["prompt"]
    assert theirs["project"] == "own"
    assert pc.MIRROR_NOTE not in mine["prompt"]
    assert reply["card_id"] == mine["id"]
    assert reply["detail"].endswith(pc.MIRROR_FILED_WORDS)


@pytest.mark.asyncio
async def test_a_second_project_folds_into_the_one_mirror_card(world):
    d, store, roots = world
    await _file(d)
    reply = await _file(d, port=PORT2, pid=4243)
    assert reply["ok"], reply
    assert len(_at(store, roots["proj2"])) == 1
    [theirs] = _at(store, roots["own"])
    [note] = _notes(store, theirs)
    assert "a session in proj2" in str(note.get("body") or note.get("text"))
    assert reply["detail"].endswith(pc.MIRROR_FOLDED_WORDS)


@pytest.mark.asyncio
async def test_a_prefixed_brief_normalises_to_dark_armys_name(world):
    d, store, roots = world
    await _file(d, subject_kind="brief", subject="xy-planner")
    [mine] = _at(store, roots["proj"])
    [theirs] = _at(store, roots["own"])
    assert mine["finding_key"] == "papercut:brief:xy-planner"
    assert theirs["finding_key"] == "papercut:brief:bc-planner"
    await _file(d, port=PORT2, pid=4243, subject_kind="brief",
                subject="pq-planner")
    assert len(_at(store, roots["own"])) == 1
    assert len(_notes(store, theirs)) == 1


@pytest.mark.asyncio
async def test_a_helper_script_mirrors_as_a_tool(world):
    d, store, roots = world
    await _file(d, subject_kind="tool", subject="close-out.sh")
    await _file(d, subject_kind="skill", subject="gate.sh")
    keys = {c["finding_key"] for c in _at(store, roots["own"])}
    assert keys == {"papercut:tool:close-out.sh", "papercut:tool:gate.sh"}


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [
    {"subject_kind": "hook", "subject": "dark-army-notify"},
    {"subject_kind": "tool", "subject": "dark_army_add_card"},
    {"subject_kind": "skill", "subject": "deploy-prod"},
    {"subject_kind": "brief", "subject": "zz-planner"},
])
async def test_hooks_board_tools_and_project_skills_stay_home(world, over):
    d, store, roots = world
    seen = []
    d._log_event = lambda kind, **kw: seen.append(kw.get("detail"))
    await _file(d, **over)
    assert len(_at(store, roots["proj"])) == 1
    assert _at(store, roots["own"]) == []
    assert seen[0]["mirror"] == "none"


@pytest.mark.asyncio
async def test_a_root_without_a_pack_ledger_row_stays_home(world, monkeypatch):
    d, store, roots = world
    d._test["prefixes"].pop(roots["proj"])
    await _file(d, subject="review")
    assert len(_at(store, roots["proj"])) == 1
    assert _at(store, roots["own"]) == []


@pytest.mark.asyncio
async def test_no_mirror_from_dark_armys_own_checkout_or_without_one(world, tmp_path):
    d, store, roots = world
    _attach(d, 51002, 4244, "s3", tmp_path / "own")
    d._test["prefixes"][roots["own"]] = {"prefix": "bc"}
    await _file(d, port=51002, pid=4244)
    assert len(_at(store, roots["own"])) == 1
    d._test["state"]["own"] = ""
    await _file(d, subject="shunt")
    assert [c["finding_key"] for c in _at(store, roots["own"])] == [
        "papercut:skill:buildidea"]
    d._test["state"]["own"] = roots["own"]
    d._test["state"]["known"].discard(roots["own"])
    await _file(d, subject="taste")
    assert len(_at(store, roots["own"])) == 1


@pytest.mark.asyncio
async def test_the_session_cap_is_spent_once_per_call(world):
    d, store, roots = world
    for subject in ("buildidea", "shunt", "taste"):
        await _file(d, subject=subject)
    assert len(_at(store, roots["proj"])) == 3
    assert len(_at(store, roots["own"])) == 3
    assert d._papercut_ledger.session_used("s1") == 3
    reply = await _file(d, subject="review")
    assert not reply["ok"] and reply["detail"] == pc.SESSION_CAP_REFUSAL
    assert len(_at(store, roots["proj"])) == 3
    assert len(_at(store, roots["own"])) == 3


async def _seed_cards(d, store, root, n):
    for i in range(n):
        card, _ = await d.create_card({
            "title": "Papercut: seed%d — x" % i, "summary": "x", "prompt": "x",
            "project": "x", "root": root, "column_name": "prep",
            "author": "seed", "filed_by": "papercut",
            "finding_key": "papercut:skill:seed%d" % i})
        assert card is not None


@pytest.mark.asyncio
async def test_a_day_capped_project_with_a_filed_mirror_spends_once(world):
    d, store, roots = world
    await _seed_cards(d, store, roots["proj"], 5)
    reply = await _file(d)
    assert not reply["ok"] and reply["detail"].startswith(pc.DAY_CAP_REFUSAL)
    assert len(_at(store, roots["own"])) == 1
    assert d._papercut_ledger.session_used("s1") == 1


@pytest.mark.asyncio
async def test_dark_armys_caps_never_change_the_reply(world):
    d, store, roots = world
    baseline = await _file(d, subject="shunt")
    await _seed_cards(d, store, roots["own"], 5)
    seen = []
    d._log_event = lambda kind, **kw: seen.append(kw.get("detail"))
    reply = await _file(d)
    assert reply["ok"] and reply["detail"].startswith("filed as")
    assert pc.MIRROR_FILED_WORDS not in reply["detail"]
    assert "card_id" in reply and reply["detail"].count("; also") == 0
    assert seen[-1]["mirror"] == "capped"
    assert baseline["ok"]
    # ten notes already spent on the own card today
    [own_card] = [c for c in _at(store, roots["own"])
                  if c["finding_key"] == "papercut:skill:shunt"]
    from dark_army_daemon import analytics_review
    day = analytics_review.local_day()
    for _ in range(pc.MAX_NOTES_PER_CARD_PER_DAY):
        d._papercut_ledger.spend_note(own_card["id"], day)
    d._papercut_ledger = d._papercut_ledger
    d._papercut_ledger._sessions.clear()
    reply = await _file(d, port=PORT2, pid=4243, subject="shunt")
    assert reply["ok"] and "also" not in reply["detail"]
    assert seen[-1]["mirror"] == "capped"


@pytest.mark.asyncio
async def test_a_failed_mirror_create_leaves_the_project_card(world, monkeypatch):
    d, store, roots = world
    real = d.create_card

    async def create(fields, *a, **k):
        if fields.get("root") == roots["own"]:
            return None, "full"
        return await real(fields, *a, **k)
    monkeypatch.setattr(d, "create_card", create)
    seen = []
    d._log_event = lambda kind, **kw: seen.append(kw.get("detail"))
    reply = await _file(d)
    assert reply["ok"] and reply["detail"].startswith("filed as")
    assert "also" not in reply["detail"]
    assert len(_at(store, roots["proj"])) == 1
    assert _at(store, roots["own"]) == []
    assert seen[-1]["mirror"] == "failed"
    assert d._papercut_ledger.session_used("s1") == 1


@pytest.mark.asyncio
async def test_the_mirror_card_is_redacted_against_both_roots(world, monkeypatch):
    d, store, roots = world
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    key = "fake-enrolment-key-mirror-0001"
    path = Path(roots["proj"]) / enrollment.KEY_RELATIVE
    path.parent.mkdir()
    path.write_text(key)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {roots["proj"]})
    await _file(d, happened="Failed at %s and %s with %s and %s. Bad." % (
        roots["proj"] + "/x", roots["own"] + "/y", token, key),
        excerpt="%s %s %s %s" % (roots["proj"], roots["own"], token, key))
    [theirs] = _at(store, roots["own"])
    [ours] = _at(store, roots["proj"])
    assert key not in ours["title"] + ours["prompt"]
    assert key not in theirs["title"] + theirs["prompt"]
    for secret in (roots["proj"], roots["own"], token):
        assert secret not in theirs["title"]
        assert secret not in theirs["prompt"]


@pytest.mark.asyncio
async def test_no_interruption_on_either_board(world, monkeypatch):
    d, store, roots = world
    creates = []
    real = d.create_card

    async def create(*a, **k):
        creates.append(1)
        return await real(*a, **k)
    monkeypatch.setattr(d, "create_card", create)
    before = list(d._active_notifications) \
        if not isinstance(d._active_notifications, dict) else dict(d._active_notifications)
    await _file(d)
    after = list(d._active_notifications) \
        if not isinstance(d._active_notifications, dict) else dict(d._active_notifications)
    assert before == after
    assert d._test["pushes"] == []
    assert _at(store, roots["proj"])[0]["column_name"] == "prep"
    assert _at(store, roots["own"])[0]["column_name"] == "prep"
    # create_card publishes itself; the handler adds exactly one, not one a leg
    assert len(creates) == 2
    assert len(d._test["published"]) == len(creates) + 1


@pytest.mark.asyncio
async def test_the_diary_names_the_mirror_as_an_enum(world):
    d, store, roots = world
    seen = []
    d._log_event = lambda kind, **kw: seen.append((kind, kw.get("detail")))
    await _file(d)
    detail = {"status": "filed", "kind": "skill", "mirror": "filed"}
    assert seen[0] == ("papercut_report", detail)
    ev = analytics.event_from_diary("papercut_report", {"detail": detail})
    assert "mirror" in str(ev)
    await _file(d, subject_kind="nope")
    assert "mirror" not in seen[1][1]


def test_mirror_key_table():
    m = {"skills": frozenset({"buildidea"}),
         "scripts": frozenset({"close-out.sh"}),
         "roles": frozenset({"planner"})}
    k = pc.mirror_key
    assert k("brief", "xy-planner", m, "xy") == "papercut:brief:bc-planner"
    assert k("brief", "planner", m, "xy") == "papercut:brief:bc-planner"
    assert k("brief", "bc-planner", m, "") == "papercut:brief:bc-planner"
    assert k("brief", "zz-planner", m, "xy") == ""
    assert k("brief", "xy-planner", m, "") == ""
    assert k("skill", "buildidea", m, "") == "papercut:skill:buildidea"
    assert k("skill", "close-out.sh", m, "xy") == "papercut:tool:close-out.sh"
    assert k("tool", "close-out.sh", m, "xy") == "papercut:tool:close-out.sh"
    assert k("tool", "buildidea", m, "xy") == ""
    for kind in ("hook", "doc", "other"):
        assert k(kind, "buildidea", m, "xy") == ""


def test_own_brief_prefix_matches_the_renderer():
    assert pc.OWN_BRIEF_PREFIX == pack_render.OWN_PREFIX
    src = Path(pc.__file__).read_text()
    assert not [l for l in src.splitlines()
                if l.startswith("from .") or "import dark_army" in l
                or l.startswith("from dark_army")]


@pytest.mark.asyncio
async def test_no_session_can_attach_a_plan_to_the_mirror_card(world, tmp_path):
    d, store, roots = world
    # the project leg folds (an open card already there), the mirror files
    card, _ = await d.create_card({
        "title": "Papercut: buildidea — old", "summary": "x", "prompt": "x",
        "project": "proj", "root": roots["proj"], "column_name": "prep",
        "author": "someone", "filed_by": "papercut",
        "finding_key": "papercut:skill:buildidea"})
    assert card is not None
    await _file(d)
    [theirs] = _at(store, roots["own"])
    plan = Path(roots["own"]) / "plans" / "x.md"
    plan.parent.mkdir()
    plan.write_text("# x\n")
    got, detail = await d.attach_plan_by_session("s1", str(plan))
    assert got is None, detail
    fresh = [c for c in store.cards() if c["id"] == theirs["id"]][0]
    assert fresh["column_name"] == "prep" and not fresh.get("plan_path")
    assert fresh["author"] != "s1"


@pytest.mark.asyncio
async def test_the_mirror_counts_what_was_removed_from_the_card_title(world):
    """The session's card title is redacted against the reporting root before
    either card is written; the mirror's count includes that removal too."""
    d, store, roots = world
    token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
    bound, _ = store.create({"title": "Fix it with %s" % token,
                             "root": roots["proj"], "project": "proj"})
    store.bind_session(bound["id"], "s1")
    await _file(d)
    [mine] = _at(store, roots["proj"])
    [theirs] = _at(store, roots["own"])
    assert token not in mine["prompt"] and token not in theirs["prompt"]
    assert "1 thing was removed" in mine["prompt"]
    assert "1 thing was removed" in theirs["prompt"]
