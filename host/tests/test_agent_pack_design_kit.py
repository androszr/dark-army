"""The design kit (19 Dec 2026): a new Apple or web project with no look of
its own is seeded with Dark Army's Signal tokens and glass helper, once.

Seed-once: a file the project has is never overwritten; the kit's token
values are the ones in design-system/tokens.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from dark_army_daemon import enrollment
from dark_army_menubar import pack_install, pack_ledger, pack_render

REPO = Path(__file__).resolve().parents[2]
TOKENS = json.loads((REPO / "design-system/tokens.json").read_text())
APPLE = ("design/apple/README.md", "design/apple/SignalTokens.swift",
         "design/apple/Theme.swift", "design/apple/Glass.swift")
WEB = ("design/web/README.md", "design/web/signal.css")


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
    monkeypatch.setattr("dark_army_daemon.paths.AGENT_PACK_PATH",
                        tmp_path / "agent-pack.json")
    return root, _admit(monkeypatch, root)


def _install(folder: str, profile: str = "ios"):
    ok, detail, owned = pack_install.install_pack(folder, profile, "xx", "sample-app")
    assert ok, detail
    pack_ledger.remember(
        folder, profile=profile, prefix="xx", project="sample-app",
        settings_allow_owned=owned, last_result="ok")


@pytest.mark.parametrize("profile,present,absent", [
    ("ios", APPLE, WEB), ("web", WEB, APPLE), ("both", APPLE + WEB, ())])
def test_kit_renders_for_the_right_profiles(profile, present, absent):
    mapping = pack_render.render(profile, "xx", "sample-app")
    assert all(k in mapping for k in present)
    assert not any(k in mapping for k in absent)


def test_agents_are_told_to_use_the_kit_unless_the_project_has_its_own_look():
    ios = pack_render.render("ios", "xx", "sample-app")
    brief = ios[".claude/agents/xx-implementer.md"].decode()
    assert "design/apple/" in brief and "keeps it" in brief
    web = pack_render.render("web", "xx", "sample-app")
    assert "design/web/" in web[".claude/agents/xx-implementer.md"].decode()


def test_swift_kit_has_stand_alone_symbols_only():
    mapping = pack_render.render("ios", "xx", "sample-app")
    text = "\n".join(mapping[k].decode() for k in APPLE if k.endswith(".swift"))
    for banned in ("CardActionWeight", "client.context", "DaemonClient", "BobPanel"):
        assert banned not in text
    assert "macOS 26, iOS 26" in text and "signalGlassAllowed" in text


def test_kit_tokens_match_tokens_json():
    mapping = pack_render.render("both", "xx", "sample-app")
    swift = mapping["design/apple/SignalTokens.swift"].decode()
    css = mapping["design/web/signal.css"].decode()
    for name, hexcode in TOKENS["colors"].items():
        rgb = [int(hexcode[i:i + 2], 16) for i in (1, 3, 5)]
        assert (f"static let {name} = Color(red: {rgb[0]} / 255, green: {rgb[1]} / 255, "
                f"blue: {rgb[2]} / 255)") in swift
        assert f"--signal-{name}: {hexcode};" in css
    for name, value in TOKENS["glass"].items():
        assert f"static let {name}: CGFloat = {value}" in swift
        unit = "%" if name.startswith("tint") else "px"
        assert f"--signal-glass-{name}: {value}{unit};" in css
    assert "prefers-reduced-transparency" in css and ".glass-capsule" in css
    assert re.search(r"\.glass--accent", css)


def test_install_seeds_the_kit_once_and_never_overwrites(project):
    root, folder = project
    (root / "design/apple").mkdir(parents=True)
    (root / "design/apple/Theme.swift").write_text("// ours\n")
    _install(folder)
    assert (root / "design/apple/Theme.swift").read_text() == "// ours\n"
    assert (root / "design/apple/Glass.swift").is_file()
    (root / "design/apple/Glass.swift").write_text("// edited\n")
    (root / "design/apple/README.md").unlink()
    _install(folder)
    assert (root / "design/apple/Glass.swift").read_text() == "// edited\n"
    # Written once per project: a deleted file is not put back.
    assert not (root / "design/apple/README.md").exists()


def test_a_project_that_deletes_the_kit_never_gets_it_back(project):
    root, folder = project
    _install(folder)
    import shutil
    shutil.rmtree(root / "design")
    _install(folder)
    assert not (root / "design").exists()


def test_tinted_glass_layers_over_the_smoke_and_tints_are_percentages():
    css = pack_render.render("web", "xx", "sample-app")["design/web/signal.css"].decode()
    assert "linear-gradient(color-mix(in srgb, var(--signal-accent)" in css
    assert "rgba(11, 16, 15, 0.55)" in css
    assert "--signal-glass-tintAccent: 22%;" in css and "tintAccent: 22px" not in css


@pytest.mark.parametrize("make,kit", [
    (lambda r: (r / "App").mkdir() or (r / "App/Theme.swift").write_text("//"), "apple"),
    (lambda r: (r / "DesignTokens.swift").write_text("//"), "apple"),
    (lambda r: (r / "tailwind.config.ts").write_text("export default { theme: {} }"), "web"),
    (lambda r: (r / "styles").mkdir() or (r / "styles/tokens.css").write_text(":root{}"), "web"),
])
def test_a_project_with_its_own_look_is_not_seeded(project, make, kit):
    root, folder = project
    make(root)
    _install(folder, "both")
    other = "web" if kit == "apple" else "apple"
    assert not (root / "design" / kit).exists()
    assert (root / "design" / other).is_dir()


def test_build_folders_do_not_count_as_a_look(project):
    root, folder = project
    (root / "node_modules/x").mkdir(parents=True)
    (root / "node_modules/x/theme.css").write_text("")
    (root / ".build").mkdir()
    (root / ".build/Theme.swift").write_text("//")
    _install(folder, "both")
    assert (root / "design/apple/Glass.swift").is_file()
    assert (root / "design/web/signal.css").is_file()


def test_kit_is_the_projects_in_a_card_worktree():
    assert pack_install.is_pack_path("design/apple/Glass.swift")
    assert not pack_install.is_carried_pack_path("design/apple/Glass.swift")
