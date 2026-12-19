"""Copying a project's folder trust onto its card worktrees (`trust_marks.py`).

Fake config files under `tmp_path`: a decision is copied only from the
root's own entry, never invented; every foreign key and table survives; a
symlink is left alone; `unmark` takes back exactly what `mark` wrote.
`docs/card-worktrees.md`, *The trust copies*.
"""

import json
import os
import tomllib

import pytest

from dark_army_daemon import paths, trust_marks

ROOT = "/Users/p/proj"
WT = "/Users/p/proj/.worktrees/card-abcd1234"


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    codex = tmp_path / "codex" / "config.toml"
    codex.parent.mkdir()
    claude = tmp_path / "claude.json"
    monkeypatch.setattr(trust_marks, "CODEX_CONFIG_PATH", codex)
    monkeypatch.setattr(trust_marks, "CLAUDE_CONFIG_PATH", claude)
    monkeypatch.setattr(trust_marks, "CLAUDE_GRANTS_PATH",
                        tmp_path / "claude-trust-grants.json")
    return codex, claude


def _codex_trusted():
    return ('model = "gpt"\n\n[projects."/Users/p/proj"]\n'
            'trust_level = "trusted"\n\n[projects."/elsewhere"]\n'
            'trust_level = "untrusted"\n')


def _claude_trusted():
    return json.dumps({
        "numStartups": 3,
        "projects": {
            ROOT: {"hasTrustDialogAccepted": True, "allowedTools": ["x"]},
            "/elsewhere": {"hasTrustDialogAccepted": False},
        },
    }, indent=2) + "\n"


def test_the_default_paths_never_name_the_real_home():
    assert str(trust_marks.CODEX_CONFIG_PATH).startswith(str(paths._home()))
    assert str(trust_marks.CLAUDE_CONFIG_PATH).startswith(str(paths._home()))


def test_a_trusted_root_is_copied_onto_the_worktree(fake):
    codex, claude = fake
    codex.write_text(_codex_trusted())
    claude.write_text(_claude_trusted())
    assert trust_marks.mark(ROOT, WT) == {"codex": True, "claude": True}
    data = tomllib.loads(codex.read_text())
    assert data["projects"][WT]["trust_level"] == "trusted"
    assert trust_marks.MARKER in codex.read_text()
    entry = json.loads(claude.read_text())["projects"][WT]
    assert entry == {"hasTrustDialogAccepted": True}


def test_an_untrusted_or_unknown_root_writes_nothing(fake):
    codex, claude = fake
    codex_text = 'model = "gpt"\n\n[projects."/Users/p/proj"]\ntrust_level = "untrusted"\n'
    claude_text = json.dumps({"projects": {"/other": {
        "hasTrustDialogAccepted": True}}}, indent=2)
    codex.write_text(codex_text)
    claude.write_text(claude_text)
    assert trust_marks.mark(ROOT, WT) == {"codex": False, "claude": False}
    assert codex.read_text() == codex_text
    assert claude.read_text() == claude_text


def test_missing_files_are_never_created(fake):
    codex, claude = fake
    assert trust_marks.mark(ROOT, WT) == {"codex": False, "claude": False}
    assert not codex.exists()
    assert not claude.exists()


def test_foreign_keys_and_tables_survive(fake):
    codex, claude = fake
    codex.write_text(_codex_trusted())
    claude.write_text(_claude_trusted())
    trust_marks.mark(ROOT, WT)
    data = tomllib.loads(codex.read_text())
    assert data["model"] == "gpt"
    assert data["projects"]["/elsewhere"]["trust_level"] == "untrusted"
    whole = json.loads(claude.read_text())
    assert whole["numStartups"] == 3
    assert whole["projects"][ROOT]["allowedTools"] == ["x"]
    assert whole["projects"]["/elsewhere"] == {"hasTrustDialogAccepted": False}


def test_an_existing_worktree_entry_keeps_its_keys(fake):
    _codex, claude = fake
    data = json.loads(_claude_trusted())
    data["projects"][WT] = {"history": ["a"]}
    claude.write_text(json.dumps(data, indent=2))
    trust_marks.mark(ROOT, WT)
    assert json.loads(claude.read_text())["projects"][WT] == {
        "history": ["a"], "hasTrustDialogAccepted": True}


def test_an_existing_codex_table_for_the_worktree_is_never_touched(fake):
    codex, _claude = fake
    text = _codex_trusted() + f'\n[projects."{WT}"]\ntrust_level = "untrusted"\n'
    codex.write_text(text)
    assert trust_marks.mark(ROOT, WT)["codex"] is False
    assert codex.read_text() == text
    assert trust_marks.unmark(WT)["codex"] is False
    assert codex.read_text() == text


def test_unmark_after_mark_restores_the_original_bytes(fake):
    codex, claude = fake
    codex.write_text(_codex_trusted())
    claude.write_text(_claude_trusted())
    trust_marks.mark(ROOT, WT)
    assert trust_marks.unmark(WT) == {"codex": True, "claude": True}
    assert codex.read_text() == _codex_trusted()
    assert claude.read_text() == _claude_trusted()


def test_unmark_leaves_an_entry_claude_has_since_written_to(fake):
    _codex, claude = fake
    claude.write_text(_claude_trusted())
    trust_marks.mark(ROOT, WT)
    data = json.loads(claude.read_text())
    data["projects"][WT]["lastCost"] = 1.5
    claude.write_text(json.dumps(data, indent=2))
    assert trust_marks.unmark(WT)["claude"] is False
    assert json.loads(claude.read_text())["projects"][WT]["lastCost"] == 1.5


def test_a_symlinked_file_is_left_alone(fake, tmp_path):
    codex, claude = fake
    real = tmp_path / "real.toml"
    real.write_text(_codex_trusted())
    codex.symlink_to(real)
    real_json = tmp_path / "real.json"
    real_json.write_text(_claude_trusted())
    claude.symlink_to(real_json)
    assert trust_marks.mark(ROOT, WT) == {"codex": False, "claude": False}
    assert real.read_text() == _codex_trusted()
    assert real_json.read_text() == _claude_trusted()


def test_an_unparseable_file_is_left_alone(fake):
    codex, claude = fake
    codex.write_text("[projects\nnot toml")
    claude.write_text("{not json")
    assert trust_marks.mark(ROOT, WT) == {"codex": False, "claude": False}
    assert codex.read_text() == "[projects\nnot toml"
    assert claude.read_text() == "{not json"


def test_the_write_is_atomic_and_keeps_the_mode(fake):
    codex, claude = fake
    codex.write_text(_codex_trusted())
    os.chmod(codex, 0o640)
    before = os.stat(codex).st_ino
    trust_marks.mark(ROOT, WT)
    assert os.stat(codex).st_mode & 0o777 == 0o640
    # Replaced through a sibling, not rewritten in place.
    assert os.stat(codex).st_ino != before
    assert [p.name for p in codex.parent.iterdir()] == ["config.toml"]


def test_root_trusted_reads_the_assistant_being_started(fake):
    codex, claude = fake
    assert not trust_marks.root_trusted(ROOT, "claude")
    assert not trust_marks.root_trusted(ROOT, "codex")
    codex.write_text(_codex_trusted())
    claude.write_text(_claude_trusted())
    assert trust_marks.root_trusted(ROOT, "claude")
    assert trust_marks.root_trusted(ROOT, "codex")
    assert not trust_marks.root_trusted("/elsewhere", "claude")
    assert not trust_marks.root_trusted("/elsewhere", "codex")
    # An assistant with no trust record Dark Army can read never qualifies.
    assert not trust_marks.root_trusted(ROOT, "grok")


def test_unmark_leaves_the_codex_file_alone_when_the_removal_would_not_parse(fake):
    codex, _claude = fake
    base = ('[projects."/elsewhere"]\ntrust_level = "untrusted"\n'
            '\n[projects."/Users/p/proj"]\n'
            'trust_level = "trusted"\nsandbox = "b"\n')
    codex.write_text(base)
    trust_marks.mark(ROOT, WT)
    # The person added a key under Dark Army's table; removing the table
    # would hand that key to the table above, where it already exists.
    text = codex.read_text().replace(
        'trust_level = "trusted" ' + trust_marks.MARKER + "\n",
        'trust_level = "trusted" ' + trust_marks.MARKER + '\nsandbox = "a"\n')
    codex.write_text(text)
    tomllib.loads(text)
    moved = text.replace(f'\n[projects."{WT}"]\n', "\n", 1)
    assert trust_marks.unmark(WT)["codex"] is False
    assert codex.read_text() == text
    assert moved != text


def test_trust_enrolled_records_a_folder_whose_root_nobody_trusted(fake):
    # The stockHODL case: a project enrolled in Dark Army but never opened in
    # Claude directly has no root entry, so `mark` copies nothing and the
    # card stops on Claude's trust screen. Enrolment is the decision.
    _codex, claude = fake
    claude.write_text(json.dumps({"numStartups": 1, "projects": {
        "/elsewhere": {"x": 1}}}, indent=2) + "\n")
    assert trust_marks.mark(ROOT, WT)["claude"] is False
    assert trust_marks.trust_enrolled(WT) is True
    data = json.loads(claude.read_text())
    assert data["projects"][WT] == {"hasTrustDialogAccepted": True}
    assert data["projects"]["/elsewhere"] == {"x": 1}
    assert data["numStartups"] == 1
    # Idempotent, and `unmark` still takes back exactly its own entry.
    assert trust_marks.trust_enrolled(WT) is False
    assert trust_marks.unmark(WT)["claude"] is True
    assert WT not in json.loads(claude.read_text())["projects"]


def test_trust_enrolled_keeps_an_existing_entrys_keys_and_never_creates_the_file(fake):
    _codex, claude = fake
    assert trust_marks.trust_enrolled(WT) is False
    assert not claude.exists()
    claude.write_text(json.dumps({"projects": {
        ROOT: {"allowedTools": ["y"]}}}) + "\n")
    assert trust_marks.trust_enrolled(ROOT) is True
    assert json.loads(claude.read_text())["projects"][ROOT] == {
        "allowedTools": ["y"], "hasTrustDialogAccepted": True}
    assert trust_marks.trust_enrolled("") is False


def test_trust_enrolled_trusts_the_root_too_but_never_opens_the_setup_gate(fake):
    # For a git worktree Claude Code asks about the main checkout's trust,
    # so a trusted worktree under an untrusted root still stopped on the
    # screen. The root is trusted too — and listed as Dark Army's grant, so
    # `root_trusted` (the setup script's gate) still says no.
    _codex, claude = fake
    claude.write_text(json.dumps({"projects": {}}) + "\n")
    assert trust_marks.trust_enrolled(WT, ROOT) is True
    projects = json.loads(claude.read_text())["projects"]
    assert projects[WT] == {"hasTrustDialogAccepted": True}
    assert projects[ROOT] == {"hasTrustDialogAccepted": True}
    assert not trust_marks.root_trusted(ROOT, "claude")
    assert trust_marks.trust_enrolled(WT, ROOT) is False


def test_a_root_the_person_trusted_stays_theirs(fake):
    _codex, claude = fake
    claude.write_text(json.dumps({"projects": {
        ROOT: {"hasTrustDialogAccepted": True}}}) + "\n")
    assert trust_marks.trust_enrolled(WT, ROOT) is True
    assert trust_marks.root_trusted(ROOT, "claude")
    assert not trust_marks.root_trusted(WT, "claude")


# --- another launch account's own `.claude.json` -------------------------------


def test_account_config_path_is_the_folders_claude_json_and_none_for_main():
    assert trust_marks.account_config_path("") is None
    assert str(trust_marks.account_config_path("/x/acct")) == "/x/acct/.claude.json"


def test_trust_enrolled_writes_an_accounts_file_and_never_lists_a_grant(fake, tmp_path):
    # The 12 Dec 2026 autopilot stall: a pilot launched on the second
    # account read that account's `.claude.json`, which had no trust for
    # the project, and sat on the trust screen. The same trust goes there,
    # and nothing is listed as a grant — the setup gate reads Main's file,
    # and a listed key would hide the person's own Main answer.
    _codex, claude = fake
    claude.write_text(json.dumps({"projects": {
        ROOT: {"hasTrustDialogAccepted": True}}}) + "\n")
    account = tmp_path / "acct" / ".claude.json"
    account.parent.mkdir()
    account.write_text(json.dumps({"oauthAccount": {"x": 1}, "projects": {
        "/elsewhere": {"y": 2}}}) + "\n")
    assert trust_marks.trust_enrolled(WT, ROOT, config_path=account) is True
    data = json.loads(account.read_text())
    assert data["projects"][WT] == {"hasTrustDialogAccepted": True}
    assert data["projects"][ROOT] == {"hasTrustDialogAccepted": True}
    assert data["projects"]["/elsewhere"] == {"y": 2}
    assert data["oauthAccount"] == {"x": 1}
    assert not (tmp_path / "claude-trust-grants.json").exists()
    assert trust_marks.root_trusted(ROOT, "claude")
    # Main's file is untouched by an account write.
    assert WT not in json.loads(claude.read_text())["projects"]
    assert trust_marks.trust_enrolled(WT, ROOT, config_path=account) is False


def test_trust_enrolled_never_creates_an_accounts_file(fake, tmp_path):
    account = tmp_path / "acct" / ".claude.json"
    assert trust_marks.trust_enrolled(WT, ROOT, config_path=account) is False
    assert not account.exists()


def test_copy_to_account_copies_mains_trust_under_enrolled_roots_only(fake, tmp_path):
    # A review or consult on the second account opens in a card folder Main
    # already trusts; the account's file gets the same entries, and nothing
    # outside an enrolled project, nothing Main does not trust.
    _codex, claude = fake
    claude.write_text(json.dumps({"projects": {
        ROOT: {"hasTrustDialogAccepted": True, "allowedTools": ["x"]},
        WT: {"hasTrustDialogAccepted": True},
        ROOT + "/.worktrees/card-untrusted": {"hasTrustDialogAccepted": False},
        ROOT + "-sibling": {"hasTrustDialogAccepted": True},
        "/elsewhere": {"hasTrustDialogAccepted": True},
    }}) + "\n")
    account = tmp_path / "acct" / ".claude.json"
    account.parent.mkdir()
    account.write_text(json.dumps({"projects": {
        WT: {"lastCost": 1}}}) + "\n")
    assert trust_marks.copy_to_account(account, {ROOT}) is True
    projects = json.loads(account.read_text())["projects"]
    assert projects[ROOT] == {"hasTrustDialogAccepted": True}
    assert projects[WT] == {"lastCost": 1, "hasTrustDialogAccepted": True}
    assert ROOT + "/.worktrees/card-untrusted" not in projects
    assert ROOT + "-sibling" not in projects
    assert "/elsewhere" not in projects
    assert not (tmp_path / "claude-trust-grants.json").exists()
    # Idempotent; and no account, no roots or no file is no write.
    assert trust_marks.copy_to_account(account, {ROOT}) is False
    assert trust_marks.copy_to_account(None, {ROOT}) is False
    assert trust_marks.copy_to_account(account, set()) is False
    missing = tmp_path / "none" / ".claude.json"
    assert trust_marks.copy_to_account(missing, {ROOT}) is False
    assert not missing.exists()


def test_trust_enrolled_roots_trusts_every_root_nobody_opened_claude_in(fake, tmp_path):
    """A newly enrolled project nobody opened Claude in directly: without the
    root's trust, a refinement or `+ TERMINAL` there stops on the trust
    screen and never appears (the 19 Dec 2026 meeting-dictation stall)."""
    _codex, claude = fake
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    known = tmp_path / "known"
    known.mkdir()
    claude.write_text(json.dumps({"projects": {
        str(known): {"hasTrustDialogAccepted": True, "allowedTools": ["x"]},
    }}) + "\n")
    gone = str(tmp_path / "gone")
    assert trust_marks.trust_enrolled_roots(
        [str(fresh), str(known), gone, "", os.sep]) == 1
    projects = json.loads(claude.read_text())["projects"]
    assert projects[os.path.realpath(str(fresh))] == {"hasTrustDialogAccepted": True}
    assert projects[str(known)] == {"hasTrustDialogAccepted": True,
                                    "allowedTools": ["x"]}
    assert gone not in projects
    # Dark Army's grant, not the person's: the setup gate stays shut.
    assert not trust_marks.root_trusted(str(fresh), "claude")
    # A second sweep writes nothing.
    assert trust_marks.trust_enrolled_roots([str(fresh), str(known)]) == 0
