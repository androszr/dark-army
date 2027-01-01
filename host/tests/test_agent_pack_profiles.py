"""The pack's crew, its profiles and its area briefs (22 Sep 2026).

Every rendered project gets the generic integration and security reviewers;
a profile is any folder holding a `profile.json`, the person's own under
`~/.dark-army/profiles/` included; a profile picks which area briefs ship,
and a resync removes only a brief whose bytes the pack itself once wrote.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

import pytest

from dark_army_daemon import enrollment, review_run
from dark_army_menubar import pack_install, pack_ledger, pack_render

REPO = Path(__file__).resolve().parents[2]


def _admit(monkeypatch, root: Path) -> str:
    folder = enrollment.normalise(str(root))
    monkeypatch.setattr(
        enrollment, "root_enrolled",
        lambda cwd: folder if cwd and enrollment.normalise(cwd) == folder else "")
    return folder


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    mine = tmp_path / "my-profiles"
    mine.mkdir()
    monkeypatch.setattr("dark_army_daemon.paths.AGENT_PACK_PATH",
                        tmp_path / "agent-pack.json")
    monkeypatch.setattr("dark_army_daemon.paths.USER_PROFILES_PATH", mine)
    return root, _admit(monkeypatch, root), mine


def _profile(folder: Path, name: str, data) -> Path:
    home = folder / name
    home.mkdir(parents=True)
    text = data if isinstance(data, str) else json.dumps(data)
    (home / "profile.json").write_text(text, encoding="utf-8")
    return home


def _reviewer_rows(mapping) -> str:
    return mapping["docs/context.md"].decode("utf-8")


# --- 1. the crew: seven briefs on every profile --------------------------

@pytest.mark.parametrize("profile", ["web", "ios", "both"])
def test_every_profile_ships_both_generic_checkers(profile):
    mapping = pack_render.render(profile, "xx", "sample-app")
    for role in ("integration-reviewer", "security-reviewer"):
        assert f".claude/agents/xx-{role}.md" in mapping
        assert f".codex/agents/xx-{role}.toml" in mapping
        assert f".grok/agents/xx-{role}.md" in mapping
        assert f"`xx-{role}`" in _reviewer_rows(mapping), (profile, role)
    for role in ("planner", "implementer", "verifier", "bug-auditor",
                 "card-preparer"):
        assert f".claude/agents/xx-{role}.md" in mapping


def test_the_generic_checkers_are_read_only_and_name_no_other_project():
    mapping = pack_render.render("ios", "xx", "sample-app")
    for role in ("integration-reviewer", "security-reviewer"):
        text = mapping[f".claude/agents/xx-{role}.md"].decode("utf-8")
        fm = pack_render._frontmatter(text)
        assert pack_render.sandbox_for(fm) == "read-only"
        assert "sample-app" in fm["description"]
        assert "Dark Army" not in text and "bc-" not in text
        assert 'sandbox_mode = "read-only"' in mapping[
            f".codex/agents/xx-{role}.toml"].decode("utf-8")


def test_the_web_profile_keeps_its_own_security_reviewer():
    web = pack_render.render("web", "xx", "sample-app")
    ios = pack_render.render("ios", "xx", "sample-app")
    assert "NEXT_PUBLIC" in web[".claude/agents/xx-security-reviewer.md"].decode()
    assert "NEXT_PUBLIC" not in ios[".claude/agents/xx-security-reviewer.md"].decode()


# --- 2. profiles are folders, the person's own included ------------------

def test_valid_profile_id_touches_nothing_and_refuses_paths():
    for good in ("web", "ios", "both", "python-cli", "web-next-vercel",
                 "web+mac"):
        assert pack_render.valid_profile_id(good)
    for bad in ("", "a", "../x", "Web", "x/y", "-x", "a" * 41, None, "web+",
                "web+../x", "+".join("k%d" % n for n in range(9))):
        assert not pack_render.valid_profile_id(bad), bad
    for typed, saved in (("ios+web", "both"), ("mac+web", "web+mac")):
        assert pack_render.profile_id(pack_render.profile_ids(typed)) == saved
    # An older build reads a saved mix with this pattern and leaves it alone.
    assert not pack_render.PROFILE_ID_RE.match("web+mac")


def test_a_one_line_profile_of_your_own_renders_with_defaults(tmp_path):
    mine = tmp_path / "mine"
    _profile(mine, "python-cli", {"summary": "A Python command-line tool."})
    listed = pack_render.available_profiles(user_dir=mine)
    assert [row["id"] for row in listed][:2] == ["web", "ios"]
    assert "both" not in [row["id"] for row in listed]
    row = next(r for r in listed if r["id"] == "python-cli")
    assert row == {"id": "python-cli", "label": "python-cli",
                   "summary": "A Python command-line tool.", "origin": "yours"}
    mapping = pack_render.render("python-cli", "pc", "tool", user_dir=mine)
    rows = _reviewer_rows(mapping)
    assert "`pc-security-reviewer`" in rows and "`pc-integration-reviewer`" in rows
    assert "reviewer_agent: pc-security-reviewer" in mapping[
        ".claude/review.md"].decode()
    leads = {Path(k).stem for k in mapping if k.startswith(".claude/leads/")}
    assert len(leads) == 8  # no `areas`: every brief ships
    json.loads(mapping[".claude/settings.json"])


def test_your_profile_needs_the_user_dir_to_render(tmp_path):
    mine = tmp_path / "mine"
    _profile(mine, "python-cli", {})
    with pytest.raises(pack_render.PackRenderError, match="unknown profile"):
        pack_render.render("python-cli", "pc", "tool")


def test_an_allow_row_with_a_quote_cannot_break_settings(tmp_path):
    mine = tmp_path / "mine"
    row = 'Bash(echo "hi"), "extra": true'
    _profile(mine, "quoted", {"settings_allow": [row]})
    mapping = pack_render.render("quoted", "qq", "tool", user_dir=mine)
    settings = json.loads(mapping[".claude/settings.json"])
    assert row in settings["permissions"]["allow"]
    assert "extra" not in settings


def test_shipped_allow_rows_render_byte_identical_to_before():
    text = pack_render.render("web", "xx", "sample-app")[
        ".claude/settings.json"].decode()
    assert '      "Bash(pnpm test:*)"' in text


def test_a_shipped_name_is_never_read_from_your_folder(tmp_path):
    mine = tmp_path / "mine"
    _profile(mine, "web-next-vercel", {"summary": "impostor"})
    _profile(mine, "web", {"summary": "impostor"})
    listed = pack_render.available_profiles(user_dir=mine)
    assert all(row["summary"] != "impostor" for row in listed)
    mapping = pack_render.render("web", "xx", "app", user_dir=mine)
    assert "pnpm lint" in mapping["docs/context.md"].decode()


def test_a_broken_or_linked_profile_is_left_out(tmp_path):
    mine = tmp_path / "mine"
    _profile(mine, "broken", "{not json")
    _profile(mine, "wrongshape", {"gates": "pnpm test"})
    real = _profile(tmp_path / "elsewhere", "real", {})
    os.symlink(real, mine / "linked")
    ids = {row["id"] for row in pack_render.available_profiles(user_dir=mine)}
    assert not ids & {"broken", "wrongshape", "linked"}
    with pytest.raises(pack_render.PackRenderError, match="could not be read"):
        pack_render.render("broken", "xx", "app", user_dir=mine)
    with pytest.raises(pack_render.PackRenderError, match="gates"):
        pack_render.render("wrongshape", "xx", "app", user_dir=mine)
    with pytest.raises(pack_render.PackRenderError, match="unknown profile"):
        pack_render.render("linked", "xx", "app", user_dir=mine)


def test_a_symlink_inside_your_profile_is_not_copied(tmp_path):
    mine = tmp_path / "mine"
    home = _profile(mine, "linky", {})
    secret = tmp_path / "secret.txt"
    secret.write_text("do not copy", encoding="utf-8")
    (home / "scripts").mkdir()
    os.symlink(secret, home / "scripts" / "leak.py")
    (home / "scripts" / "ok.py").write_text("print('ok')\n", encoding="utf-8")
    mapping = pack_render.render("linky", "xx", "app", user_dir=mine)
    assert "scripts/ok.py" in mapping
    assert "scripts/leak.py" not in mapping


def test_a_linked_folder_or_preflight_in_your_profile_is_not_copied(tmp_path):
    mine = tmp_path / "mine"
    home = _profile(mine, "linked", {})
    outside = tmp_path / "outside"
    (outside / "sub").mkdir(parents=True)
    (outside / "sub" / "x.md").write_text("do not copy", encoding="utf-8")
    (outside / "gate.md").write_text("do not copy", encoding="utf-8")
    (outside / "hunt.md").write_text("do not copy", encoding="utf-8")
    os.symlink(outside, home / "scripts")
    os.symlink(outside, home / "fragments")
    os.symlink(outside / "gate.md", home / "PREFLIGHT-x.md")
    (home / "PREFLIGHT-ok.md").write_text("own gate\n", encoding="utf-8")
    mapping = pack_render.render("linked", "xx", "app", user_dir=mine)
    assert not any(k.startswith("scripts/sub/") for k in mapping)
    assert not any(k.endswith("PREFLIGHT-x.md") for k in mapping)
    assert any(k.endswith("PREFLIGHT-ok.md") for k in mapping)
    assert all(b"do not copy" not in body for body in mapping.values())


def test_the_listing_follows_an_edited_profile(tmp_path):
    mine = tmp_path / "mine"
    home = _profile(mine, "mine-one", {"summary": "first"})
    assert any(r["summary"] == "first"
               for r in pack_render.available_profiles(user_dir=mine))
    manifest = home / "profile.json"
    manifest.write_text(json.dumps({"summary": "second"}), encoding="utf-8")
    stamp = manifest.stat().st_mtime_ns + 1_000_000_000
    os.utime(manifest, ns=(stamp, stamp))
    assert any(r["summary"] == "second"
               for r in pack_render.available_profiles(user_dir=mine))


def test_install_and_resync_reach_your_profile(project):
    root, folder, mine = project
    _profile(mine, "python-cli", {"gates": [["test_gate", "pytest -q"]],
                                  "areas": ["backbone"]})
    ok, detail, _ = pack_install.install_pack(folder, "python-cli", "pc", "tool")
    assert ok, detail
    context = root / "docs/context.md"
    assert "pytest -q" in context.read_text()
    # An untouched context follows the profile: your edit to the profile
    # reaches it on the next resync.
    manifest = mine / "python-cli" / "profile.json"
    manifest.write_text(json.dumps({"gates": [["test_gate", "pytest -q -x"]],
                                    "areas": ["backbone"]}), encoding="utf-8")
    stamp = manifest.stat().st_mtime_ns + 1_000_000_000
    os.utime(manifest, ns=(stamp, stamp))
    pack_install.resync_all()
    assert "pytest -q -x" in context.read_text()
    # A context the project filled in is the project's: a resync keeps it.
    context.write_text(context.read_text().replace("pytest -q -x", "make test"))
    pack_install.resync_all()
    assert "make test" in context.read_text()
    assert "pytest -q -x" not in context.read_text()


# --- 3. area briefs: project-neutral, chosen by the profile ---------------

def test_shipped_leads_name_nothing_of_dark_army():
    for path in (REPO / "host/dark_army_menubar/agent_pack/template/.claude/leads"
                 ).glob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert "Dark Army" not in text, path.name
        assert "docs/phone-contract.md" not in text, path.name


def test_a_profile_can_overlay_its_own_lead(tmp_path):
    mine = tmp_path / "mine"
    home = _profile(mine, "gamey", {"areas": ["play"]})
    (home / "leads").mkdir()
    (home / "leads" / "play.md").write_text(
        "# Play — this game's feel\n", encoding="utf-8")
    mapping = pack_render.render("gamey", "gg", "game", user_dir=mine)
    leads = {Path(k).stem for k in mapping if k.startswith(".claude/leads/")}
    assert leads == {"play", "universal"}
    assert mapping[".claude/leads/play.md"] == b"# Play \xe2\x80\x94 this game's feel\n"


def test_dark_armys_own_leads_are_in_the_legacy_digests():
    """The checkout's own briefs are byte-for-byte what earlier packs
    shipped, so a project still holding one is recognised as untouched."""
    for path in (REPO / ".claude/leads").glob("*.md"):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest in pack_render.LEGACY_LEAD_DIGESTS, path.name


def test_resync_removes_an_untouched_old_lead_and_keeps_yours(project):
    root, folder, _mine = project
    leads = root / ".claude" / "leads"
    leads.mkdir(parents=True)
    # What the pack wrote before: Dark Army's own copy, byte for byte.
    (leads / "desk.md").write_bytes((REPO / ".claude/leads/desk.md").read_bytes())
    (leads / "play.md").write_text("# Play — my own notes\n", encoding="utf-8")
    (leads / "notes.md").write_text("mine\n", encoding="utf-8")
    ok, detail, _ = pack_install.install_pack(folder, "ios", "xx", "app")
    assert ok, detail
    assert not (leads / "desk.md").exists()
    assert (leads / "play.md").read_text(encoding="utf-8") == "# Play — my own notes\n"
    assert (leads / "notes.md").is_file()
    assert (leads / "pocket.md").is_file()
    assert "Dark Army" not in (leads / "pocket.md").read_text(encoding="utf-8")


def test_a_profile_switch_drops_the_briefs_it_no_longer_ships(project):
    root, folder, _mine = project
    ok, detail, _ = pack_install.install_pack(folder, "ios", "xx", "app")
    assert ok, detail
    assert (root / ".claude/leads/pocket.md").is_file()
    page = root / "docs/context.md"
    filled = page.read_text(encoding="utf-8").replace(
        pack_render.END_MARK, "Our own notes.\n" + pack_render.END_MARK)
    page.write_text(filled, encoding="utf-8")
    ok, detail, _ = pack_install.install_pack(folder, "web+mac", "xx", "app")
    assert ok, detail
    assert not (root / ".claude/leads/pocket.md").exists()
    assert (root / ".claude/leads/ledger.md").is_file()
    assert page.read_text(encoding="utf-8") == filled
    agents = root / "AGENTS.md"
    assert "app_test_gate" in agents.read_text(encoding="utf-8")
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    pack_install.resync_all()
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    ok, detail, _ = pack_install.install_pack(folder, "web", "xx", "app")
    assert ok, detail
    assert "Each kind's checks" not in agents.read_text(encoding="utf-8")


def test_a_joined_lead_goes_with_its_mix_unless_somebody_edited_it(project):
    root, folder, mine = project
    for name, areas in (("crab", ["ledger", "gate"]), ("newt", ["ledger"])):
        home = _profile(mine, name, {"areas": areas})
        (home / "leads").mkdir()
        for lead in ("ledger", "gate"):
            (home / "leads" / f"{lead}.md").write_text(
                f"{name} {lead}\n", encoding="utf-8")
    _profile(mine, "plain", {"areas": []})
    ledger = root / ".claude/leads/ledger.md"
    for edited in (False, True):
        ok, detail, _ = pack_install.install_pack(
            folder, "crab+newt", "xx", "app")
        assert ok, detail
        text = ledger.read_text(encoding="utf-8")
        assert "crab ledger" in text and "newt ledger" in text
        # Only the kind whose areas ship a lead has a say in it.
        assert (root / ".claude/leads/gate.md").read_text(
            encoding="utf-8") == "crab gate\n"
        if edited:
            ledger.write_text(text + "Ours.\n", encoding="utf-8")
        ok, detail, _ = pack_install.install_pack(folder, "plain", "xx", "app")
        assert ok, detail
        assert ledger.exists() is edited


def test_a_linked_leads_folder_is_never_pruned(project, tmp_path):
    root, folder, _mine = project
    outside = tmp_path / "outside-leads"
    outside.mkdir()
    (outside / "desk.md").write_bytes((REPO / ".claude/leads/desk.md").read_bytes())
    (root / ".claude").mkdir()
    os.symlink(outside, root / ".claude" / "leads")
    pack_install._unlink_stale_leads(folder, {}, pack_install.pack_root())
    assert (outside / "desk.md").is_file()


# --- after_steps: what the Review section offers a project (docs/review-runs.md)

def test_both_shipped_profiles_declare_unique_lowercase_after_steps():
    for name in ("ios-swift-testflight", "web-next-vercel"):
        data = json.loads((REPO / "host/dark_army_menubar/agent_pack/profiles"
                           / name / "profile.json").read_text(encoding="utf-8"))
        steps = data["after_steps"]
        ids = [row[0] for row in steps]
        assert ids and len(ids) == len(set(ids)), name
        assert all(i == i.lower() and i.isascii() for i in ids), name
        assert all(len(row) == 3 and row[2].strip() for row in steps), name
        assert {"commit", "push"} <= set(ids), name
    ios = json.loads((REPO / "host/dark_army_menubar/agent_pack/profiles/"
                      "ios-swift-testflight/profile.json").read_text())
    assert "testflight" in [row[0] for row in ios["after_steps"]]


def test_the_ios_test_gate_is_a_command_xcodebuild_understands():
    ios = json.loads((REPO / "host/dark_army_menubar/agent_pack/profiles/"
                      "ios-swift-testflight/profile.json").read_text())
    row = dict(ios["gates"])["ios_test_gate"]
    assert " && xcodebuild test -project ios/" in row


def test_a_profile_with_no_after_steps_gets_the_generic_commit_and_push():
    from dark_army_menubar import review_steps
    profile = pack_render.normalise_profile({}, "bare")
    assert [row[0] for row in profile["after_steps"]] == ["commit", "push"]
    assert profile["after_steps"] == review_steps.generic_steps()


def test_a_malformed_after_step_is_a_render_error():
    with pytest.raises(pack_render.PackRenderError):
        pack_render.normalise_profile({"after_steps": [["Up", "A", "x"]]}, "bad")
    with pytest.raises(pack_render.PackRenderError):
        pack_render.normalise_profile({"after_steps": "commit"}, "bad")


# --- a mix of kinds: joined, never replaced ----------------------------------

_GATE_ROW = re.compile(r"^\| `([a-z_]+_gate)` \| `(.*)` \|$", re.M)
_REVIEWER_ROW = re.compile(r"^\| `(xx-[a-z-]+reviewer)` \| `.*` \|$", re.M)


def _crab(mine: Path) -> None:
    """A made-up kind whose test command clashes with Web's by name and whose
    allow row is one the template denies."""
    denied = json.loads(pack_render.render("web", "xx", "app")[
        ".claude/settings.json"])["permissions"]["deny"][0]
    home = _profile(mine, "crab", {
        "gates": [["test_gate", "crab test"]],
        "settings_allow": [denied],
        "after_steps": [["test", "Test", "run crab test"],
                        ["commit", "Commit", "make one commit"],
                        ["push", "Push", "git push to the upstream branch"]]})
    (home / "gitignore.txt").write_text("crab-junk/\n", encoding="utf-8")


def _permissions(mapping, key):
    return json.loads(mapping[".claude/settings.json"])["permissions"][key]


def _hows(profile, mine):
    return [s["how"] for s in review_run.steps_for(
        own=False, has_upstream=True,
        after_steps=pack_render.after_steps_for(profile, user_dir=mine))]


@pytest.mark.parametrize("mix", ["web+mac", "both", "web+ios+mac+crab"])
def test_a_mix_loses_nothing_of_either_kind(tmp_path, mix):
    mine = tmp_path / "mine"
    _crab(mine)
    joined = pack_render.render(mix, "xx", "app", user_dir=mine)
    kinds = pack_render.profile_ids(mix)
    assert joined == pack_render.render(
        "+".join(reversed(kinds)), "xx", "app", user_dir=mine)
    for kind in kinds:
        alone = pack_render.render(kind, "xx", "app", user_dir=mine)
        loaded = pack_render.load_profile(kind, pack_render.vendor_dir(), mine)
        assert set(alone) <= set(joined)
        assert _permissions(alone, "deny") == _permissions(joined, "deny")
        assert set(_permissions(alone, "allow")) <= set(
            _permissions(joined, "allow"))
        assert set(pack_render.gitignore_lines(kind, user_dir=mine)) <= set(
            pack_render.gitignore_lines(mix, user_dir=mine))
        page = joined["docs/context.md"].decode()
        for _name, command in _GATE_ROW.findall(
                alone["docs/context.md"].decode()):
            assert f"| `{command}` |" in page, (kind, command)
        for row in _REVIEWER_ROW.finditer(alone["docs/context.md"].decode()):
            assert row.group(0) in page, (kind, row.group(0))
        for how in _hows(kind, mine):
            assert any(how in other for other in _hows(mix, mine)), (kind, how)
        main = loaded["primary_reviewer"].replace("{{P}}", "xx")
        assert main in joined[".claude/review.md"].decode()
        assert loaded["src_dir"] in page
        for key, data in alone.items():
            if not key.endswith(".md"):
                continue
            text = data.decode()
            if "/agents/" in key:
                text = pack_render._FRONTMATTER.sub("", text, count=1)
            have = set(joined[key].decode().splitlines())
            for line in text.splitlines():
                if (not line.strip() or line.startswith(
                        ("#", "reviewer_agent:", "| `src_dir` |"))
                        or _GATE_ROW.match(line)
                        or (loaded["src_dir"] and loaded["src_dir"] in line)):
                    continue
                assert line in have, (kind, key, line)


def test_a_clash_that_cannot_be_joined_writes_nothing(project):
    root, folder, mine = project
    for name in ("crab", "newt"):
        home = _profile(mine, name, {})
        (home / "scripts").mkdir()
        (home / "scripts" / "check.py").write_text(
            f"print({name!r})\n", encoding="utf-8")
    told = []
    pack_install.set_install_reporter(lambda *a: told.append(a))
    try:
        ok, detail, _ = pack_install.install_pack(
            folder, "newt+crab", "xx", "app")
    finally:
        pack_install.set_install_reporter(None)
    assert not ok
    for word in ("scripts/check.py", "crab", "newt"):
        assert word in detail
    assert list(root.iterdir()) == []
    assert pack_ledger.entry(folder) is None
    assert told == [("crab+newt", "clash")]
    # Installed while the two agreed; one is edited since. The next launch
    # keeps every file and says why.
    same = (mine / "crab/scripts/check.py").read_bytes()
    (mine / "newt/scripts/check.py").write_bytes(same)
    ok, detail, _ = pack_install.install_pack(folder, "newt+crab", "xx", "app")
    assert ok, detail
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    (mine / "newt/scripts/check.py").write_text("print(2)\n", encoding="utf-8")
    pack_install.resync_all()
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    row = pack_ledger.entry(folder)
    assert "scripts/check.py is different" in row["last_result"]
    assert row["profile"] == "crab+newt"
    # A brief is joined only when both parts grant and deny the same tools.
    def brief(*lines):
        front = "".join(f"{line}\n" for line in ("name: x",) + lines)
        return f"---\n{front}---\nBody {len(front)} {lines}\n".encode()

    def join(one, two):
        return pack_render._join_parts(
            ".claude/agents/x.md",
            [(one, ["A"], False), (two, ["B"], False)], "xx")

    listed = ("tools:", "- Read")
    for one, two in (
            (brief(*listed), brief("tools:", "- Read", "- Write")),
            (brief(*listed), brief(*listed, "color: red")),
            (brief(), brief(*listed)),
            (brief("tools: Read", "disallowedTools: Bash"),
             brief("tools: Read")),
            (brief("permissionMode: plan"), brief("permissionMode: default"))):
        with pytest.raises(pack_render.PackClashError):
            join(one, two)
    assert b"# B" in join(brief("tools: Read"), brief("tools: Read", "a: b"))


def test_a_mix_keeps_every_after_step_in_a_safe_order(tmp_path):
    steps = pack_render.after_steps_for("web+mac")
    ids = [row[0] for row in steps]
    assert len(ids) == len(set(ids))
    labels = [row[1] for row in steps]
    assert ids.count("push") == 1
    assert labels.index("Test (Web)") < ids.index("push")
    assert labels.index("Test (Mac app)") < ids.index("push")
    assert "deploys" in steps[ids.index("push")][2]
    # An id at its full length still gets one of its own: no endless search.
    long_id = "s" * 24
    for name in ("crab", "newt"):
        _profile(tmp_path, name, {"after_steps": [[long_id, "Check", name]]})
    ids = [row[0] for row in pack_render.after_steps_for(
        "crab+newt", user_dir=tmp_path)]
    assert len(set(ids)) == 2 and max(map(len, ids)) == 24
    # A renamed test command changes where it is named, never a path pattern
    # or a word of a real command.
    for name in ("ant", "bee"):
        _profile(tmp_path, name, {
            "gates": [["test", f"{name} run"]],
            "reviewers": [["{{P}}-security-reviewer", "test|auth"]],
            "after_steps": [[f"{name}-check", "Check",
                             "run the test command (`test`), not cargo test"]]})
    hows = [row[2] for row in pack_render.after_steps_for(
        "ant+bee", user_dir=tmp_path)]
    assert hows[1] == "run the bee_test command (`bee_test`), not cargo test"
    page = pack_render.render(
        "ant+bee", "xx", "app", user_dir=tmp_path)["docs/context.md"].decode()
    assert "`test|auth`" in page and "bee_test|" not in page


# --- the self-check fragment: each profile's drivers (docs/agent-checks.md) ---

_IMPLEMENTER = ".claude/agents/xx-implementer.md"
_VERIFIER = ".claude/agents/xx-verifier.md"


def test_the_web_profile_names_playwright_and_allows_it():
    mapping = pack_render.render("web", "xx", "app")
    for brief in (_IMPLEMENTER, _VERIFIER):
        text = mapping[brief].decode()
        assert "pnpm exec playwright" in text
        assert "Never install anything and never `pnpm dlx`" in text
    allow = json.loads(mapping[".claude/settings.json"])["permissions"]["allow"]
    assert "Bash(pnpm exec playwright test:*)" in allow
    assert "Bash(pnpm exec playwright screenshot:*)" in allow
    assert not any("dlx" in row for row in allow)


def test_no_rendered_allow_row_admits_playwright_install():
    for profile in ("web", "both"):
        mapping = pack_render.render(profile, "xx", "app")
        allow = json.loads(mapping[".claude/settings.json"])[
            "permissions"]["allow"]
        for row in allow:
            assert row != "Bash(pnpm exec playwright:*)", row
            if "playwright" in row:
                assert row.startswith(("Bash(pnpm exec playwright test",
                                       "Bash(pnpm exec playwright screenshot"))


def test_the_ios_profile_names_the_simulator_and_never_erases_it():
    mapping = pack_render.render("ios", "xx", "app")
    assert "xcrun simctl io" in mapping[_IMPLEMENTER].decode()
    settings = mapping[".claude/settings.json"].decode()
    assert "xcrun simctl io" in settings
    assert "erase" not in settings and "delete" not in settings


def test_a_profile_without_the_fragment_renders_no_leftover_placeholder(
        tmp_path):
    mine = tmp_path / "mine"
    _profile(mine, "python-cli", {"summary": "A Python command-line tool."})
    mapping = pack_render.render("python-cli", "pc", "tool", user_dir=mine)
    for value in mapping.values():
        assert b"{{SELF_CHECK}}" not in value
    assert "playwright" not in mapping[
        ".claude/agents/pc-implementer.md"].decode()


def test_the_briefs_carry_the_try_first_rule_in_every_profile():
    for profile in ("web", "ios", "both"):
        mapping = pack_render.render(profile, "xx", "app")
        text = mapping[_IMPLEMENTER].decode()
        assert "Drive it first" in text and "no-driver:" in text
        assert "feel:" in text and "evidence.md" in text


# --- standing checks apply only where the tree they inspect exists ---

_HEADER = "| Check | Command | Pass condition |"
_IOS_NA = "N/A — no ios/ folder"
_WEB_NA = "N/A — no package.json or src/ folder"
_WEB_TEST = "test -f package.json && test -d src"


def _verifier(profile):
    return pack_render.render(profile, "xx", "app")[_VERIFIER].decode()


def test_ios_standing_checks_apply_only_with_an_ios_folder():
    text = _verifier("ios")
    assert "test -d ios" in text and _IOS_NA in text
    start = text.index("test -d ios")
    assert start < text.index(_HEADER, start) < text.index("No Double near money")


def test_web_standing_checks_apply_only_with_a_web_app():
    text = _verifier("web")
    assert _WEB_TEST in text and _WEB_NA in text
    start = text.index(_WEB_TEST)
    assert (start < text.index(_HEADER, start)
            < text.index("No raw hex outside the tokens file"))


def test_self_check_does_not_apply_without_the_app():
    for profile, phrase in (("ios", "has no phone to drive"),
                            ("web", "is not a web app")):
        mapping = pack_render.render(profile, "xx", "app")
        for key in (_IMPLEMENTER, _VERIFIER):
            assert phrase in mapping[key].decode()
    assert "pnpm exec playwright" in _verifier("web")


def test_verifier_output_names_na_and_keeps_it_out_of_the_verdict():
    for profile in ("web", "ios", "both"):
        text = _verifier(profile)
        assert "PASS/FAIL/MANUAL/N/A" in text
        assert "never moves\n`VERIFY VERDICT`" in text


# --- a Chrome started by hand carries the keychain flags ------------------------


@pytest.mark.parametrize("profile", ["web", "both"])
def test_web_briefs_carry_the_keychain_sentence(profile):
    mapping = pack_render.render(profile, "xx", "app")
    for key in (_IMPLEMENTER, _VERIFIER):
        text = " ".join(mapping[key].decode().split())
        assert "`--use-mock-keychain --password-store=basic`" in text, key
        assert "Never change the person's keychain" in text, key


def test_ios_briefs_carry_no_keychain_paragraph():
    mapping = pack_render.render("ios", "xx", "app")
    for key in (_IMPLEMENTER, _VERIFIER):
        assert "Never change the person's keychain" not in mapping[key].decode()
