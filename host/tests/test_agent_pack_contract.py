"""Grep contract: one writer, a pure renderer, the resource is declared."""

from __future__ import annotations

from pathlib import Path

from dark_army_menubar import shunt_hook
from tests.test_destructive_git_rows import DESTRUCTIVE_GIT_ROWS

REPO = Path(__file__).resolve().parents[2]
HOST = REPO / "host"
RENDER = HOST / "dark_army_menubar" / "pack_render.py"
INSTALL = HOST / "dark_army_menubar" / "pack_install.py"
LEDGER = HOST / "dark_army_menubar" / "pack_ledger.py"
SETUP = HOST / "setup.py"
RUFF = REPO / "ruff.toml"


_SKIP_PARTS = {".venv", "dist", "build", "__pycache__", ".eggs"}


def _py_files():
    return [
        p for p in HOST.rglob("*.py")
        if p.is_file() and not _SKIP_PARTS & set(p.parts)
    ]


def test_pack_destinations_named_in_exactly_two_files():
    hits = [
        p.relative_to(REPO).as_posix()
        for p in _py_files()
        if "PACK_DESTINATIONS" in p.read_text(encoding="utf-8")
    ]
    assert sorted(hits) == [
        "host/dark_army_menubar/pack_install.py",
        "host/tests/test_agent_pack_contract.py",
    ]


def test_renderer_is_pure():
    text = RENDER.read_text(encoding="utf-8")
    for needle in (
        "write_text", "write_bytes", "os.replace", "shutil.copy",
        "subprocess", "open(",
    ):
        assert needle not in text, needle


def test_setup_declares_the_resource():
    text = SETUP.read_text(encoding="utf-8")
    assert text.count("dark_army_menubar/agent_pack") == 1


def test_ruff_excludes_the_vendored_tree():
    text = RUFF.read_text(encoding="utf-8")
    assert "agent_pack" in text


def test_upstream_is_not_a_runtime_path():
    for path in (INSTALL, RENDER, LEDGER):
        text = path.read_text(encoding="utf-8")
        assert "starter-pack" not in text, path.name
        assert "/Users/" not in text, path.name
        assert "/home/" not in text, path.name


def test_vendored_tree_has_no_home_paths():
    root = HOST / "dark_army_menubar" / "agent_pack"
    assert (root / "PORTED-FROM.md").is_file()
    assert (root / "template" / ".claude" / "skills" / "buildidea").is_dir()
    for name in ("common", "plan", "implement"):
        assert (root / "template" / ".claude" / "skills" / "buildidea" / "references" / f"{name}.md").is_file()
    hits = []
    for path in root.rglob("*"):
        # Mirrors `pack_render._read_tree`, which never delivers caches.
        if not path.is_file() or "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
            continue
        try:
            blob = path.read_bytes()
        except OSError:
            continue
        if b"/Users/" in blob or b"/home/" in blob:
            hits.append(path.relative_to(REPO).as_posix())
    assert hits == []


def test_home_path_skip_mirrors_the_renderer():
    text = RENDER.read_text(encoding="utf-8")
    assert 'if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:' in text


def test_ported_from_names_the_commit():
    text = (HOST / "dark_army_menubar" / "agent_pack" / "PORTED-FROM.md").read_text(
        encoding="utf-8")
    assert "b114f221ba8d1adfa51dbb2a4cbe507d9531fc06" in text
    assert "/Users/" not in text
    assert "/home/" not in text


def test_the_read_only_templates_delegate_no_read_and_no_write():
    """The pack's verifier and bug-auditor briefs are read-only roles: they
    edit no file and read nothing through a summary, so neither may tell the
    role to Bulk-read or Code-write through the shunt helpers. The exemption
    (`exempt.py on`, read the file whole) is the one shunt script they name;
    the writer templates keep the full section."""
    agents = HOST / "dark_army_menubar" / "agent_pack" / "template" / ".claude" / "agents"
    for name in ("{{P}}-verifier.md", "{{P}}-bug-auditor.md"):
        text = (agents / name).read_text(encoding="utf-8")
        assert "exempt.py on" in text, name
        for word in ("Bulk-read", "Code-write", "bulk_read.py", "code_write.py"):
            assert word not in text, (name, word)
    for name in ("{{P}}-planner.md", "{{P}}-implementer.md"):
        text = (agents / name).read_text(encoding="utf-8")
        assert "bulk_read.py" in text and "code_write.py" in text, name


def test_starter_gitignore_ships_beside_the_template():
    """The base ignore list is `agent_pack/gitignore.txt`. A `.gitignore`
    under `template/` would be rendered as a pack file and would act on this
    repository's own template tree."""
    root = HOST / "dark_army_menubar" / "agent_pack"
    assert (root / "gitignore.txt").is_file()


def test_no_gitignore_inside_the_template():
    root = HOST / "dark_army_menubar" / "agent_pack"
    assert not (root / "template" / ".gitignore").exists()


GUARD_ROWS = (
    "Read(~/.dark-army/api-token)",
    "Read(~/.dark-army/relay.json)",
    "Read(~/.dark-army/devices.json)",
    "Read(~/.dark-army/grok-bot.json)",
    "Read(~/.dark-army/grok-bot.secrets)",
    "Read(~/.dark-army/grok-bot-mcp-token)",
    "Read(~/.dark-army/offsite.env)",
    "Read(~/.dark-army/router-settings.json)",
    "Read(~/.dark-army/analytics.json)",
    "Read(~/.bob-companion/api-token)",
    "Read(~/.bob-companion/relay.json)",
    "Read(~/.bob-companion/devices.json)",
    "Read(~/.bob-companion/grok-bot.json)",
    "Read(~/.bob-companion/grok-bot.secrets)",
    "Read(~/.bob-companion/grok-bot-mcp-token)",
    "Read(~/.bob-companion/offsite.env)",
    "Read(~/.bob-companion/router-settings.json)",
    "Read(~/.bob-companion/analytics.json)",
    "Read(**/.dark-army/key)",
    "Read(**/.bob-companion/key)",
    "Bash(cat ~/.dark-army/relay.json*)",
    "Bash(cat ~/.dark-army/devices.json*)",
    "Bash(cat ~/.dark-army/grok-bot*)",
    "Bash(cat .dark-army/key*)",
    # The script Dark Army runs, unsandboxed, when a card worktree is made.
    "Edit(**/.dark-army/worktree-setup.sh)",
    # The list Dark Army clones into a card worktree from.
    "Edit(**/.dark-army/worktree-copy.txt)",
)


def test_the_guard_rows_are_pinned_in_the_template_and_this_checkout():
    """The same deny rows in the pack template and this checkout's own
    settings (never rendered by the pack); a Bash row uses the CLI's `*`
    wildcard, never `:*` after a path, which would match nothing."""
    import json
    template = HOST / "dark_army_menubar" / "agent_pack" / "template" / ".claude" / "settings.json"
    template_deny = json.loads(template.read_text(encoding="utf-8").replace(
        "{{ALLOW_ROWS}}", ""))["permissions"]["deny"]
    own_deny = json.loads((REPO / ".claude" / "settings.json").read_text(
        encoding="utf-8"))["permissions"]["deny"]
    for row in GUARD_ROWS + DESTRUCTIVE_GIT_ROWS:
        assert row in template_deny
        assert row in own_deny


def test_every_secret_the_guard_protects_has_a_read_row():
    """A file the shell guard refuses to print is one the built-in reader is
    told never to open: in both settings files, under both folder names."""
    import json
    expected = {f"Read(~/{folder}/{name})"
                for folder in shunt_hook.KEY_DIR_NAMES
                for name in shunt_hook.STATE_SECRETS}
    template = HOST / "dark_army_menubar" / "agent_pack" / "template" / ".claude" / "settings.json"
    for path in (template, REPO / ".claude" / "settings.json"):
        deny = json.loads(path.read_text(encoding="utf-8").replace(
            "{{ALLOW_ROWS}}", ""))["permissions"]["deny"]
        assert {row for row in deny if row.startswith("Read(~/")} == expected, path


def test_no_template_file_names_this_checkouts_own_roles():
    """Every role the pack ships is `{{P}}-<role>`; a project's prefix is its
    own (`sf-planner` in one, `bc-planner` here), so a literal `bc-` role in
    the template sends another project's pilot to a helper it does not have."""
    import re
    template = HOST / "dark_army_menubar" / "agent_pack" / "template"
    # The card preparer's brief is byte-pinned to the daemon's and the phone's
    # copies (card_preparer_brief.py, PreparerBrief.swift), and its role is a
    # hint bounded by "chosen only from the helpers named in the request".
    pinned = {template / ".claude" / "agents" / "{{P}}-card-preparer.md"}
    roles = re.compile(r"\bbc-(planner|implementer|verifier|bug-auditor|"
                       r"[a-z-]*reviewer)\b")
    hits = [f"{p.relative_to(template)}:{n}"
            for p in template.rglob("*") if p.is_file() and p not in pinned
            and p.suffix in (".md", ".json", ".toml", ".txt", ".sh", ".py")
            for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if roles.search(line)]
    assert not hits, hits
