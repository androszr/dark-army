"""`dark_army_menubar.build_check` and the gates `host/build.sh` builds on it.

Three layers, each on its own seam:

* the pure decisions (`panel_freshness`, the release gate, the home-folder
  scan) over `tmp_path` trees with `os.utime` and real `zipfile` archives;
* the repository invariants;
* the real `build.sh`, copied into a fake tree and run with `--check-only`
  against a stub `swift` executable on `PATH`, the way
  `test_ship_close_out.py` runs `close-out.sh` against a stub server. No
  compiler, no py2app, no fixed port, no real `.build`.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from dark_army_menubar import build_check
from dark_army_menubar.build_check import (
    Verdict,
    build_manifest,
    main,
    panel_freshness,
    write_manifest,
)

ROOT = Path(__file__).resolve().parents[2]
BUILD_SH = ROOT / "host" / "build.sh"

OLD = 1_700_000_000.0
NEW = OLD + 100.0


_PACKAGE_SWIFT = (
    b'// swift-tools-version:5.9\n'
    b'.target(name: "BobPanel", resources: [.copy("Resources/cast"), '
    b'.copy("Resources/brand")])\n'
)


def _touch(path: Path, mtime: float, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (mtime, mtime))
    return path


# --- panel -----------------------------------------------------------------


def _panel_tree(root: Path, binary_mtime: float = NEW, source_mtime: float = OLD) -> dict:
    """A fake checkout: sources at `source_mtime`, a binary and a bundle copy
    of every resource at `binary_mtime` (bundle copies keep the source
    mtime, as SwiftPM does)."""
    src = root / "panel" / "Sources" / "BobPanel"
    paths = {
        "swift": _touch(src / "PanelView.swift", source_mtime),
        "package": _touch(root / "panel" / "Package.swift", source_mtime, _PACKAGE_SWIFT),
        "plist": _touch(src / "Info.plist", source_mtime),
        "resource": _touch(src / "Resources" / "cast" / "a.png", source_mtime, b"png1"),
        "binary": _touch(root / "panel" / ".build" / "release" / "BobPanel", binary_mtime),
    }
    bundle = root / "panel" / ".build" / "release" / "BobPanel_BobPanel.bundle"
    paths["bundle"] = bundle
    paths["bundle_resource"] = _touch(bundle / "cast" / "a.png", source_mtime, b"png1")
    return paths


def test_fresh_panel_passes(tmp_path):
    _panel_tree(tmp_path)
    verdict = panel_freshness(tmp_path)
    assert verdict == Verdict(True, "panel is fresh",
                              str(tmp_path / "panel" / ".build" / "release" / "BobPanel"))


@pytest.mark.parametrize("key", ["swift", "package", "plist"])
def test_newer_linked_source_refuses_and_names_it(tmp_path, key):
    paths = _panel_tree(tmp_path)
    os.utime(paths[key], (NEW + 1, NEW + 1))
    verdict = panel_freshness(tmp_path)
    assert not verdict.ok
    assert str(paths[key]) in verdict.reason
    assert verdict.path == str(paths[key])
    assert "older than its source" in verdict.reason
    assert "rm -rf panel/.build" in verdict.reason


def test_swift_source_in_a_subfolder_counts(tmp_path):
    _panel_tree(tmp_path)
    nested = _touch(tmp_path / "panel" / "Sources" / "BobPanel" / "Board" / "Lanes.swift", NEW + 5)
    verdict = panel_freshness(tmp_path)
    assert not verdict.ok
    assert str(nested) in verdict.reason


def test_missing_binary_refuses(tmp_path):
    paths = _panel_tree(tmp_path)
    paths["binary"].unlink()
    verdict = panel_freshness(tmp_path)
    assert not verdict.ok
    assert "binary missing" in verdict.reason
    assert str(paths["binary"]) in verdict.reason


def test_missing_bundle_refuses(tmp_path):
    paths = _panel_tree(tmp_path)
    shutil.rmtree(paths["bundle"])
    verdict = panel_freshness(tmp_path)
    assert not verdict.ok
    assert "resource bundle missing" in verdict.reason


def test_resource_absent_from_bundle_refuses(tmp_path):
    paths = _panel_tree(tmp_path)
    paths["bundle_resource"].unlink()
    verdict = panel_freshness(tmp_path)
    assert not verdict.ok
    assert "absent from the bundle" in verdict.reason
    assert "cast/a.png" in verdict.reason


def test_resource_size_mismatch_refuses(tmp_path):
    paths = _panel_tree(tmp_path)
    _touch(paths["bundle_resource"], OLD, b"png1-longer")
    verdict = panel_freshness(tmp_path)
    assert not verdict.ok
    assert "differs in size" in verdict.reason


def test_resource_newer_than_bundle_copy_refuses(tmp_path):
    paths = _panel_tree(tmp_path)
    os.utime(paths["resource"], (OLD + 1, OLD + 1))
    verdict = panel_freshness(tmp_path)
    assert not verdict.ok
    assert "newer than its bundle copy" in verdict.reason


def test_a_stray_file_beside_the_declared_resources_is_ignored(tmp_path):
    """`Package.swift` copies `Resources/cast` and `Resources/brand`, not
    `Resources/` itself, so a file dropped directly in there reaches no bundle.
    Demanding it would refuse every build for ever, and `rm -rf panel/.build`
    would not help — which is the one refusal a person cannot act on."""
    paths = _panel_tree(tmp_path)
    _touch(tmp_path / "panel" / "Sources" / "BobPanel" / "Resources" / ".DS_Store",
           NEW, b"finder litter")
    assert build_check.panel_freshness(tmp_path).ok
    assert paths["bundle"].is_dir()


def test_a_dotfile_inside_a_declared_resource_is_ignored(tmp_path):
    _panel_tree(tmp_path)
    _touch(tmp_path / "panel" / "Sources" / "BobPanel" / "Resources" / "cast" / ".DS_Store",
           NEW, b"finder litter")
    assert build_check.panel_freshness(tmp_path).ok


def test_declared_resource_dirs_come_from_the_manifest(tmp_path):
    _panel_tree(tmp_path)
    brand = tmp_path / "panel" / "Sources" / "BobPanel" / "Resources" / "brand"
    _touch(brand / "logo.png", OLD, b"brand")
    names = [p.name for p in build_check.panel_resource_dirs(tmp_path)]
    assert names == ["cast", "brand"]
    # brand is declared but absent from the bundle -> refused
    verdict = build_check.panel_freshness(tmp_path)
    assert not verdict.ok and "brand" in verdict.reason


def test_an_undeclared_resource_dir_is_not_demanded(tmp_path):
    _panel_tree(tmp_path)
    _touch(tmp_path / "panel" / "Sources" / "BobPanel" / "Resources" / "scratch" / "n.png",
           NEW, b"nope")
    assert build_check.panel_freshness(tmp_path).ok


def test_a_repo_root_with_a_dot_component_still_checks_resources(tmp_path):
    """`build.sh` calls the helper with `$SCRIPT_DIR/..`, so the root it passes
    carries a literal `..`. A per-component dotfile test on the absolute path
    reads that as hidden and skips every resource — the gate then reports
    success having looked at nothing, which is the one failure shape a green
    suite cannot see."""
    paths = _panel_tree(tmp_path)
    via_dots = tmp_path / "panel" / ".."
    assert len(list(build_check._resource_files(via_dots))) == 1
    assert build_check.panel_freshness(via_dots).ok

    paths["bundle_resource"].unlink()
    verdict = build_check.panel_freshness(via_dots)
    assert not verdict.ok and "absent from the bundle" in verdict.reason


def test_equal_mtimes_pass(tmp_path):
    """SwiftPM preserves resource mtimes and a link inside the same second as
    a save is legal: `==` is fresh on both halves."""
    paths = _panel_tree(tmp_path, binary_mtime=OLD, source_mtime=OLD)
    assert panel_freshness(tmp_path).ok
    os.utime(paths["bundle_resource"], (OLD, OLD))
    assert panel_freshness(tmp_path).ok


def test_explicit_binary_and_bundle_paths(tmp_path):
    _panel_tree(tmp_path)
    other_bin = _touch(tmp_path / "elsewhere" / "BobPanel", NEW)
    other_bundle = tmp_path / "elsewhere" / "bundle"
    _touch(other_bundle / "cast" / "a.png", OLD, b"png1")
    assert panel_freshness(tmp_path, binary=other_bin, bundle=other_bundle).ok
    assert not panel_freshness(tmp_path, binary=tmp_path / "nope").ok


# --- build manifest --------------------------------------------------------


@pytest.mark.slow
def test_build_manifest_has_every_key_with_the_documented_shape(tmp_path):
    manifest = build_manifest(tmp_path, mode="dev")
    assert set(manifest) == {"schema", "built_at", "mode", "app_version", "tools",
                             "security_scan"}
    assert manifest["security_scan"] == ""
    assert manifest["schema"] == 1
    assert manifest["mode"] == "dev"
    assert set(manifest["tools"]) == {"swift", "python"}
    assert all(isinstance(v, str) for v in manifest["tools"].values())
    assert manifest["tools"]["python"] == sys.version.split()[0]
    # A fake tree carries no baked version file: stated as empty, never absent.
    assert manifest["app_version"] == ""
    stamped = datetime.strptime(manifest["built_at"], "%Y-%m-%dT%H:%M:%SZ")
    assert stamped.year >= 2024


def test_build_manifest_states_an_unresolvable_tool_as_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(build_check, "_tool_version", lambda argv: "")
    manifest = build_manifest(tmp_path)
    assert manifest["tools"]["swift"] == "" and "swift" in manifest["tools"]


@pytest.mark.slow
def test_build_manifest_reads_the_baked_version_without_importing_it(tmp_path):
    version_file = tmp_path / "host" / "dark_army_menubar" / "_version_info.py"
    version_file.parent.mkdir(parents=True)
    version_file.write_text('raise RuntimeError("never imported")\nVERSION = "v1.2.3"\n')
    manifest = build_manifest(tmp_path)
    assert manifest["app_version"] == "v1.2.3"


@pytest.mark.slow
def test_write_manifest_round_trips_through_json(tmp_path):
    manifest = build_manifest(tmp_path)
    out = tmp_path / "nested" / "build-manifest.json"
    write_manifest(out, manifest)
    text = out.read_text()
    assert text.endswith("\n")
    assert json.loads(text) == manifest


@pytest.mark.slow
def test_main_manifest_writes_the_file_and_prints_it(tmp_path, capsys):
    out_path = tmp_path / "build-manifest.json"
    assert main(["manifest", "--out", str(out_path), "--repo-root", str(tmp_path),
                 "--mode", "strict"]) == 0
    out, err = capsys.readouterr()
    assert out.strip() == str(out_path.resolve())
    assert err == ""
    written = json.loads(out_path.read_text())
    assert written["schema"] == 1 and "extension" not in written


@pytest.mark.slow
def test_main_manifest_records_the_scan(tmp_path):
    out_path = tmp_path / "build-manifest.json"
    assert main(["manifest", "--out", str(out_path), "--repo-root", str(tmp_path),
                 "--scan", "not_installed"]) == 0
    assert json.loads(out_path.read_text())["security_scan"] == "not_installed"


@pytest.mark.slow
def test_main_manifest_refuses_a_path_it_cannot_write(tmp_path, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory")
    assert main(["manifest", "--out", str(blocker / "build-manifest.json"),
                 "--repo-root", str(tmp_path)]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("build-check: build manifest not written")

# --- CLI -------------------------------------------------------------------


def test_main_panel_exit_codes(tmp_path, capsys):
    paths = _panel_tree(tmp_path)
    assert main(["panel", "--repo-root", str(tmp_path)]) == 0
    assert capsys.readouterr() == ("", "")
    paths["binary"].unlink()
    assert main(["panel", "--repo-root", str(tmp_path)]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("build-check: panel binary missing")


def test_helper_is_stdlib_only_and_never_imported_by_the_runtime():
    text = (ROOT / "host" / "dark_army_menubar" / "build_check.py").read_text()
    # `_version_info` is read with a regex, never imported: importing it would
    # tie this helper to a file py2app writes, and the baked module is exactly
    # what a fake tree does not have.
    for name in ("rumps", "objc", "Foundation", "dev_build", "_version_info"):
        assert f"import {name}" not in text and f"from {name}" not in text, name
    assert "build_check" not in (ROOT / "host" / "dark_army_menubar" / "app.py").read_text()


# --- repository invariant -------------------------------------------------


def test_the_real_manifests_resource_dirs_are_the_ones_we_expect():
    """The resource half of the panel gate is a regex over `Package.swift`. If
    somebody reformats that file the parse can come back empty and the gate
    goes quiet — this is the tripwire for exactly that."""
    names = sorted(p.name for p in build_check.panel_resource_dirs(ROOT))
    assert names == ["brand", "portraits", "workshop"]
    assert build_check.manifest_declares_resources(ROOT)


def test_an_unparseable_manifest_refuses_rather_than_skipping_the_check(tmp_path):
    _panel_tree(tmp_path)
    # A manifest that declares resources in a form the regex cannot read.
    _touch(tmp_path / "panel" / "Package.swift", OLD,
           b'let art = "Resources/cast"\n.target(name: "BobPanel", resources: [.copy(art)])\n')
    verdict = build_check.panel_freshness(tmp_path)
    assert not verdict.ok
    assert "could not be read" in verdict.reason


def test_a_manifest_with_no_resources_at_all_still_passes(tmp_path):
    _panel_tree(tmp_path)
    _touch(tmp_path / "panel" / "Package.swift", OLD, b'.target(name: "BobPanel")\n')
    assert build_check.panel_freshness(tmp_path).ok


def test_build_sh_greps():
    text = BUILD_SH.read_text()
    assert "sort -V" not in text
    assert text.count("--dev") >= 4
    assert text.count("--check-only") >= 2
    assert "REFUSED" in text
    assert '"${1:-}" = "--install"' not in text
    assert "dark_army_menubar.build_check" in text
    # The editor extension is gone: no package step, no node toolchain.
    assert "vsce" not in text and "npm" not in text and ".vsix" not in text
    assert "vscode-extension" not in text
    # The version is decided once, above everything that writes in the tree,
    # and handed to setup.py rather than recomputed after the build dirtied it.
    assert "BOB_BUILD_VERSION" in text
    assert text.index("BOB_BUILD_VERSION") < text.index("assets/portraits")
    assert text.count("release-manifest.json") == 1
    # The developer path ships only into the copy installed on this machine.
    stamp = text.index('Resources/repo-root"')
    assert text.index("codesign --force") > stamp, "stamp written after signing"
    assert "INSTALL" in text[text.rindex("if ", 0, stamp):stamp], \
        "the repo-root stamp is not behind --install"
    # The version gate has an escape that is not --dev, and it is in the
    # argument loop and the usage line rather than silently accepted.
    assert "--allow-untagged)" in text
    assert "[--allow-untagged]" in text
    # The parsed version never carries stderr with it.
    assert "2>&1)\"" not in text.split("read -r RELEASE_VERSION")[0]
    # The manifest reports the panel stamp that happened, not the one intended.
    assert "--panel-version" in text
    assert text.index("PANEL_STAMPED=\"$PLIST_VERSION\"") < text.index("--panel-version")
    # The version refusal is the one a developer meets on an ordinary day, so
    # its footer must name the escape that keeps every staleness gate strict
    # rather than the one that reinstates the warn-and-continue fallbacks.
    assert "${DIE_HINT:---dev}" in text
    # ...and the refusal says the source builder's option before the reason.
    branch = text[text.index('*"tag"*|*"work tree"*'):]
    assert branch.index("Building from source?") < branch.index("(version:")
    assert "./build.sh --allow-untagged" in branch
    assert "never pass --allow-untagged for a release" in branch
    assert "build_check strip-notes" in text
    # The security scan: after the py2app check, above everything that writes
    # in the tree and the long compile; its stdout parsed without stderr; its
    # result handed to the manifest and repeated after "Built" and an install.
    scan = text.index('"$SCAN_TOOL" scan')
    assert text.index('-c "import py2app"') < scan < text.index("rsync -a --delete \"$SCRIPT_DIR/../assets/portraits")
    assert "2>&1" not in text[scan:text.index("\n", scan)]
    assert '--scan "$SCAN_STATE"' in text
    built = text.index('echo "==> Built: $APP"')
    assert text.rindex("\nnot_scanned_again\n") > text.rindex("install_app") > built


# --- build.sh under --check-only -------------------------------------------

_SWIFT_STUB = r'''#!/bin/bash
# Fake `swift build`: behaves like the real one for the freshness gate.
if [ "${1:-}" = --version ]; then echo "Apple Swift version 6.4"; exit 0; fi
if [ "${FAKE_SWIFT_FAIL:-0}" = 1 ]; then
    echo "error: compile failed (fake)" >&2
    exit 1
fi
if [ "${FAKE_SWIFT_NOOP:-0}" = 1 ]; then
    exit 0
fi
# The first build links nothing (a manifest edit SwiftPM ignores); a build
# with the old binary gone links it, as the real one does.
if [ "${FAKE_SWIFT_NOOP_WHILE_BINARY:-0}" = 1 ] && [ -f .build/release/BobPanel ]; then
    exit 0
fi
mkdir -p .build/release/BobPanel_BobPanel.bundle
printf 'binary' > .build/release/BobPanel
chmod +x .build/release/BobPanel
# SwiftPM's resource copy preserves the source mtime: cp -p.
cp -Rp Sources/BobPanel/Resources/. .build/release/BobPanel_BobPanel.bundle/
exit 0
'''

# Stands in for tools/semgrep_gate.py: a token, a headline, an exit code.
_SCAN_STUB = b'''import os, sys
if os.environ.get("FAKE_SCAN_EXIT") == "3":  # the real gate says it too
    print("NOT SCANNED for security: from the gate", file=sys.stderr)
print(os.environ.get("FAKE_SCAN_TOKEN", "clean"))
print(os.environ.get("FAKE_SCAN_HEADLINE", "no new serious findings in 1 files"))
sys.exit(int(os.environ.get("FAKE_SCAN_EXIT", "0")))
'''

# A `git init` in a test must not read the developer's own configuration: a
# machine with `commit.gpgsign` on would hang the suite waiting for a key.
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
    "GIT_AUTHOR_NAME": "Dark Army Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Dark Army Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def _git(tree: Path, *args):
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(
        ["git", "-c", "user.name=Dark Army Test", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        cwd=str(tree), env=env, capture_output=True, text=True, timeout=30)


def _git_checkout(tree: Path, tag: str = "v9.9.9") -> None:
    """Make the fake tree a real, clean, tagged checkout.

    `build.sh` now runs the release gate before anything else, and a strict run
    refuses a tree that is not a checkout, is untagged, or is dirty. The
    `.gitignore` covers exactly what the run itself writes, so a tree dirtied
    by the fixture does not refuse at the version gate before reaching the one
    under test. The real dirty-tree refusal has its own case."""
    (tree / ".gitignore").write_text(".venv/\n.build/\ndist/\nbuild/\n")
    assert _git(tree, "init", "-q", ".").returncode == 0
    assert _git(tree, "add", "-A").returncode == 0
    assert _git(tree, "commit", "-qm", "fake tree").returncode == 0
    if tag:
        assert _git(tree, "tag", tag).returncode == 0


def _stub(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@pytest.fixture
def fake_repo(tmp_path):
    tree = tmp_path / "tree"
    host = tree / "host"
    host.mkdir(parents=True)
    shutil.copy(BUILD_SH, host / "build.sh")
    (host / "build.sh").chmod(0o755)
    (host / ".venv" / "bin").mkdir(parents=True)
    os.symlink(sys.executable, host / ".venv" / "bin" / "python")
    _touch(tree / "assets" / "cast" / "x.png", OLD, b"cast")
    _touch(tree / "panel" / "Package.swift", OLD, _PACKAGE_SWIFT)
    _touch(tree / "panel" / "Sources" / "BobPanel" / "main.swift", OLD)
    _touch(tree / "panel" / "Sources" / "BobPanel" / "Info.plist", OLD)
    _touch(tree / "panel" / "Sources" / "BobPanel" / "Resources" / "cast" / "x.png", OLD, b"cast")
    _touch(tree / "tools" / "semgrep_gate.py", OLD, _SCAN_STUB)
    _git_checkout(tree)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _stub(bin_dir / "swift", _SWIFT_STUB)
    _stub(bin_dir / "xcodebuild", '#!/bin/bash\necho "Xcode ${FAKE_XCODE:-27.3}"\n')
    home = tmp_path / "home"
    home.mkdir()
    # macOS ships a `/usr/bin/swift` shim, so `/usr/bin` cannot be on PATH for
    # a "no toolchain" case: link only the tools build.sh itself needs.
    usrbin = tmp_path / "usrbin"
    usrbin.mkdir()
    # `git` because the release gate asks the tree for its version; the rest
    # are what build.sh itself shells out to.
    # mktemp: build.sh's version gate captures stderr to a temp file rather than
    # a $$-predictable name, so the fixture's PATH has to carry it too.
    for tool in ("basename", "dirname", "rsync", "sed", "env", "git", "mktemp"):
        real = Path("/usr/bin") / tool
        if real.exists():
            os.symlink(real, usrbin / tool)
    return {"tree": tree, "host": host, "bin": bin_dir, "usrbin": usrbin, "home": home}


def _run(repo, *args, env=None, without=()):
    bin_dir = repo["bin"]
    if without:
        bin_dir = repo["bin"].parent / ("bin-without-" + "-".join(without))
        bin_dir.mkdir(exist_ok=True)
        for tool in ("swift", "xcodebuild"):
            if tool not in without:
                shutil.copy(repo["bin"] / tool, bin_dir / tool)
    full_env = {
        "PATH": f"{bin_dir}:{repo['usrbin']}:/bin",
        # The Homebrew probe would otherwise reach this machine's real swift and
        # defeat every "tool is missing" case. Tests that want the probe set it.
        "BOB_BUILD_PATH_DIRS": str(repo["home"] / "no-such-prefix"),
        "PYTHONPATH": str(ROOT / "host"),
        "FAKE_PY": sys.executable,
        "HOME": str(repo["home"]),
        "TMPDIR": str(repo["home"]),
        **GIT_ENV,
    }
    full_env.update(env or {})
    return subprocess.run([str(repo["host"] / "build.sh"), *args], cwd=repo["host"],
                          env=full_env, capture_output=True, text=True, timeout=60)


def _stale_binary(repo):
    """An old binary and bundle left in .build from a previous run."""
    build = repo["tree"] / "panel" / ".build" / "release"
    _touch(build / "BobPanel", OLD - 10)
    _touch(build / "BobPanel_BobPanel.bundle" / "cast" / "x.png", OLD, b"cast")


def test_strict_all_good_passes(fake_repo):
    result = _run(fake_repo, "--check-only")
    assert result.returncode == 0, result.stderr
    assert "Checks passed" in result.stdout
    assert "REFUSED" not in result.stderr
    assert "WARNING" not in result.stderr
    # The version is decided before anything else and named out loud.
    assert "==> Version: v9.9.9 (bundle 9.9.9)" in result.stdout


def test_strict_refuses_an_untagged_tree(fake_repo):
    """The release gate, from the script. An untagged HEAD is every ordinary
    day of development, so the refusal has to name the escape hatch."""
    assert _git(fake_repo["tree"], "tag", "-d", "v9.9.9").returncode == 0
    result = _run(fake_repo, "--check-only")
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "tag" in result.stderr
    # The footer names --allow-untagged, not --dev: the version refusal fires on
    # every ordinary day, and --dev would also switch off the staleness gates.
    assert "--allow-untagged" in result.stderr
    assert "Checks passed" not in result.stdout
    # The option a source builder needs comes before the reason, and the
    # warning against using it for a release stays.
    assert result.stderr.index("--allow-untagged") < result.stderr.index("tag the release first")
    assert "never" in result.stderr


def test_strict_refuses_a_dirty_tree_and_names_a_path(fake_repo):
    (fake_repo["tree"] / "panel" / "Sources" / "BobPanel" / "extra.swift").write_text("//")
    result = _run(fake_repo, "--check-only")
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "uncommitted changes" in result.stderr
    assert "extra.swift" in result.stderr


def test_strict_refuses_a_tree_that_is_not_a_checkout(fake_repo):
    shutil.rmtree(fake_repo["tree"] / ".git")
    result = _run(fake_repo, "--check-only")
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "not a git checkout" in result.stderr


def test_allow_untagged_passes_the_version_gate_and_nothing_else(fake_repo):
    """The in-app Rebuild verb's escape. It gets past an untagged tree — every
    ordinary day of development — while the panel gate stays
    strict, which is the whole reason it is not `--dev`."""
    assert _git(fake_repo["tree"], "tag", "-d", "v9.9.9").returncode == 0
    result = _run(fake_repo, "--allow-untagged", "--check-only")
    assert result.returncode == 0, result.stderr
    assert "REFUSED" not in result.stderr
    assert "(bundle 0.0.0)" in result.stdout
    assert "Checks passed" in result.stdout


def test_allow_untagged_keeps_the_panel_gate_strict(fake_repo):
    """`--dev` would warn and carry on here. This flag must not."""
    assert _git(fake_repo["tree"], "tag", "-d", "v9.9.9").returncode == 0
    _stale_binary(fake_repo)
    os.utime(fake_repo["tree"] / "panel" / "Sources" / "BobPanel" / "main.swift",
             (OLD + 50,) * 2)
    result = _run(fake_repo, "--allow-untagged", "--check-only",
                  env={"FAKE_SWIFT_NOOP": "1"})
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "stale" in result.stderr


def test_dev_builds_an_unnumbered_tree_and_says_so(fake_repo):
    assert _git(fake_repo["tree"], "tag", "-d", "v9.9.9").returncode == 0
    result = _run(fake_repo, "--dev", "--check-only")
    assert result.returncode == 0, result.stderr
    assert "REFUSED" not in result.stderr
    assert "==> Version: " in result.stdout
    # The descriptive string, and a plist form that borrows no number.
    assert "(bundle 0.0.0)" in result.stdout
    assert "Checks passed" in result.stdout


def test_strict_refuses_a_failed_panel_compile_with_a_stale_binary_present(fake_repo):
    _stale_binary(fake_repo)
    result = _run(fake_repo, "--check-only", env={"FAKE_SWIFT_FAIL": "1"})
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "panel" in result.stderr
    assert "--dev" in result.stderr
    assert "Checks passed" not in result.stdout


def test_strict_refuses_a_compile_that_left_an_old_binary(fake_repo):
    _stale_binary(fake_repo)
    source = fake_repo["tree"] / "panel" / "Sources" / "BobPanel" / "main.swift"
    os.utime(source, (OLD + 50, OLD + 50))
    result = _run(fake_repo, "--check-only", env={"FAKE_SWIFT_NOOP": "1"})
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "stale" in result.stderr
    assert "main.swift" in result.stderr


def test_a_manifest_edit_that_links_nothing_is_relinked_once(fake_repo):
    """22 Sep 2026: a rename inside Package.swift left the old binary in
    place and every Rebuild was refused as stale. The build sets the old
    binary aside, links once more, and passes on the fresh one."""
    _stale_binary(fake_repo)
    os.utime(fake_repo["tree"] / "panel" / "Package.swift", (OLD + 50,) * 2)
    result = _run(fake_repo, "--check-only", env={"FAKE_SWIFT_NOOP_WHILE_BINARY": "1"})
    assert result.returncode == 0, result.stderr
    assert "relinking it" in result.stdout
    assert "Checks passed" in result.stdout
    release = fake_repo["tree"] / "panel" / ".build" / "release"
    assert (release / "BobPanel").read_bytes() == b"binary"
    assert not (release / "BobPanel.stale").exists()


def test_strict_refuses_without_swift(fake_repo):
    result = _run(fake_repo, "--check-only", without=("swift",))
    assert result.returncode == 1
    assert "REFUSED" in result.stderr and "Swift" in result.stderr
    # A stranger gets the three real steps, never the developer's escape.
    assert "xcode-select -s" in result.stderr and "--dev" not in result.stderr
    old = _run(fake_repo, "--check-only", env={"FAKE_XCODE": "26.6"})
    assert old.returncode == 1 and "version 26" in old.stderr
    assert not (fake_repo["tree"] / "panel" / ".build").exists()


def test_dev_warns_on_a_stale_panel_and_continues(fake_repo):
    _stale_binary(fake_repo)
    os.utime(fake_repo["tree"] / "panel" / "Sources" / "BobPanel" / "main.swift", (OLD + 50,) * 2)
    result = _run(fake_repo, "--dev", "--check-only",
                  env={"FAKE_SWIFT_NOOP": "1"})
    assert result.returncode == 0, result.stderr
    assert "WARNING: panel is stale" in result.stderr
    assert "REFUSED" not in result.stderr


def test_flags_combine_in_any_order(fake_repo):
    for args in (("--check-only", "--install", "--dev"), ("--dev", "--install", "--check-only")):
        result = _run(fake_repo, *args)
        assert result.returncode == 0, result.stderr
        assert "Checks passed" in result.stdout


def test_unknown_flag_is_refused_with_usage(fake_repo):
    result = _run(fake_repo, "--bogus")
    assert result.returncode == 2
    assert result.stderr.strip().startswith("usage: ./build.sh")
    assert "Checks passed" not in result.stdout


def test_check_only_stops_before_py2app(fake_repo):
    """The gates run and the script exits before `import py2app`; the fake
    venv is the test interpreter, which may well lack it."""
    result = _run(fake_repo, "--check-only")
    assert result.returncode == 0, result.stderr
    assert "Building .app bundle" not in result.stdout
    assert not (fake_repo["host"] / "dist").exists()
    # No bundle, so no provenance note anywhere either.
    assert not list(fake_repo["tree"].rglob("build-manifest.json"))


def test_the_path_probe_finds_tools_outside_path(fake_repo):
    """A menu-bar app started at login inherits launchd's PATH — /usr/bin:/bin
    and no Homebrew — so `Rebuild & Deploy` runs this script with swift
    installed but invisible. The probe is what keeps that from reading as a
    stale-component refusal."""
    prefix = fake_repo["home"] / "brewbin"
    prefix.mkdir()
    shutil.copy(fake_repo["bin"] / "swift", prefix / "swift")
    result = _run(fake_repo, "--check-only", env={"BOB_BUILD_PATH_DIRS": str(prefix)},
                  without=("swift",))
    assert result.returncode == 0, result.stderr + result.stdout
    assert "Checks passed" in result.stdout


def test_the_path_probe_skips_a_prefix_that_is_not_there(fake_repo):
    missing = fake_repo["home"] / "nope"
    result = _run(fake_repo, "--check-only", env={"BOB_BUILD_PATH_DIRS": str(missing)})
    assert result.returncode == 0, result.stderr
    assert str(missing) not in result.stdout
def test_the_manifest_can_be_written_without_py2app(fake_repo, tmp_path):
    """The seam that keeps the provenance work off the manual list: the note
    is written by the same helper the build calls, against the same tree, with
    no bundle and no packager in sight."""
    out = tmp_path / "out" / "build-manifest.json"
    assert build_check.main([
        "manifest", "--out", str(out),
        "--repo-root", str(fake_repo["tree"]),
        "--mode", "strict",
    ]) == 0
    written = json.loads(out.read_text())
    assert written["schema"] == 1
    assert written["mode"] == "strict"
    assert "extension" not in written
    assert set(written["tools"]) == {"swift", "python"}


# --- the release artifact names no builder -----------------------------------


def _bundle(tmp_path, home="/Users/someone"):
    app = tmp_path / "Dark Army.app" / "Contents"
    (app / "Resources" / "lib").mkdir(parents=True)
    (app / "Info.plist").write_text(f"<string>{home}/dev/host/.venv/bin/python</string>")
    (app / "Resources" / "BobPanel").write_bytes(
        b"\x00" + f"{home}/dev/panel/a.swift\x00{home}/dev/panel/b.swift".encode())
    with zipfile.ZipFile(app / "Resources" / "lib" / "python312.zip", "w",
                         compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("site.pyc", f"{home}/dev/site.py" * 3)
        archive.writestr("clean.pyc", "/Users/runner/work/wheel.py")
    (app / "Resources" / "neighbour").write_text(f"{home}by/elsewhere")
    os.symlink("/etc/hosts", app / "Resources" / "link")
    return tmp_path / "Dark Army.app"


def test_home_path_hits_reads_plain_files_and_zip_members(tmp_path):
    hits = build_check.home_path_hits(_bundle(tmp_path), "/Users/someone/")
    assert hits == {
        "Contents/Info.plist": 1,
        "Contents/Resources/BobPanel": 2,
        "Contents/Resources/lib/python312.zip!site.pyc": 3,
    }


def test_home_path_verdict_refuses_names_the_worst_and_the_route_out(tmp_path):
    verdict = build_check.home_path_verdict(_bundle(tmp_path), "/Users/someone")
    assert not verdict.ok
    assert "3 file(s)" in verdict.reason
    assert "python312.zip!site.pyc (3)" in verdict.reason
    assert build_check.NEUTRAL_CHECKOUT in verdict.reason
    # Another person's home, or a longer name sharing the prefix, is not ours.
    assert build_check.home_path_verdict(_bundle(tmp_path / "b"), "/Users/nobody").ok
    assert build_check.home_path_verdict(_bundle(tmp_path / "c", "/Users/someoneelse"),
                                         "/Users/someone").ok


def test_main_home_exit_codes(tmp_path, capsys):
    app = _bundle(tmp_path)
    assert main(["home", "--app", str(app), "--home", "/Users/nobody"]) == 0
    assert main(["home", "--app", str(app), "--home", "/Users/someone/"]) == 2
    assert "carries your home folder /Users/someone" in capsys.readouterr().err
    # A build that died before the bundle existed is not a clean scan.
    assert main(["home", "--app", str(tmp_path / "missing.app"),
                 "--home", "/Users/nobody"]) == 2
    assert "no bundle to scan" in capsys.readouterr().err


def test_build_sh_scans_only_the_release_artifact_and_before_signing():
    text = BUILD_SH.read_text()
    gate = ('if [ "$DEV" = 0 ] && [ "$ALLOW_UNTAGGED" = 0 ] && [ "$INSTALL" = 0 ]; then\n'
            '    RELEASE_ARTIFACT=1')
    assert gate in text
    scan = text.index('"${BUILD_CHECK[@]}" home')
    assert text.index(gate) < scan < text.index('codesign --force ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} --sign "$SIGN_ID" "$APP"\n')
    assert 'if [ "$RELEASE_ARTIFACT" = 1 ]; then' in text[scan - 200:scan]


def test_strict_refuses_a_checkout_inside_home(fake_repo):
    """The fake tree lives in tmp_path; HOME set to tmp_path puts it inside."""
    home = str(fake_repo["tree"].parent)
    result = _run(fake_repo, "--check-only", env={"HOME": home})
    assert result.returncode == 1
    assert "is inside your home folder" in result.stderr
    assert "/Users/Shared/dark-army-release" in result.stderr
    # This machine's own builds are never zipped, so neither is refused.
    for flag in ("--allow-untagged", "--install"):
        other = _run(fake_repo, "--check-only", flag, env={"HOME": home})
        assert "inside your home folder" not in other.stderr, flag


def test_a_bundle_in_the_xcode_27_nested_layout_passes_and_is_still_checked(tmp_path):
    """Xcode 27 puts a SwiftPM resource bundle's files under
    `Contents/Resources`; the check reads them there, and a missing one is
    still refused."""
    paths = _panel_tree(tmp_path)
    bundle = paths["bundle"]
    nested = bundle / "Contents" / "Resources" / "cast" / "a.png"
    nested.parent.mkdir(parents=True)
    paths["bundle_resource"].rename(nested)
    assert panel_freshness(tmp_path).ok
    nested.unlink()
    verdict = panel_freshness(tmp_path)
    assert not verdict.ok
    assert "absent from the bundle" in verdict.reason


# --- the first build on a fresh clone -------------------------------------


def _venv_stub(repo, version="3.11", py2app=True):
    """Replace the venv's python with a stub that answers the version query
    (and optionally refuses `import py2app`), and runs everything else for real."""
    link = repo["host"] / ".venv" / "bin" / "python"
    link.unlink()
    refuse = "" if py2app else '*"import py2app"*) exit 1 ;;\n'
    _stub(link, "#!/bin/bash\ncase \"$*\" in\n"
                f'*version_info*) echo {version} ;;\n{refuse}'
                '*) exec "$FAKE_PY" "$@" ;;\nesac\n')


def test_an_old_venv_python_is_refused_before_anything_runs(fake_repo):
    _venv_stub(fake_repo, "3.9")
    result = _run(fake_repo, "--allow-untagged")
    assert result.returncode == 1
    assert "3.9" in result.stderr and "3.11" in result.stderr
    assert "brew install python" in result.stderr
    assert "Building the panel" not in result.stdout
    assert not (fake_repo["tree"] / "panel" / ".build").exists()


def test_a_missing_venv_names_the_python_it_needs(fake_repo):
    shutil.rmtree(fake_repo["host"] / ".venv")
    result = _run(fake_repo, "--allow-untagged")
    assert result.returncode == 1
    assert "3.11" in result.stderr and "brew install python" in result.stderr


def test_a_venv_without_py2app_is_refused_before_the_panel_compile(fake_repo):
    _venv_stub(fake_repo, "3.12", py2app=False)
    marker = fake_repo["tree"] / "swift-ran"
    _stub(fake_repo["bin"] / "swift", f"#!/bin/bash\ntouch {marker}\nexit 0\n")
    result = _run(fake_repo, "--allow-untagged")
    assert result.returncode == 1
    assert "py2app is not installed" in result.stderr
    assert not marker.exists()


def test_a_first_panel_build_says_how_long_it_takes(fake_repo):
    first = _run(fake_repo, "--check-only")
    assert first.returncode == 0, first.stderr
    assert "up to 20 minutes" in first.stdout
    second = _run(fake_repo, "--check-only")
    assert second.returncode == 0, second.stderr
    assert "up to 20 minutes" not in second.stdout


def test_strip_warnings_fold_into_one_line(capsys):
    import io

    from dark_army_menubar import build_check
    warning = ("/x/strip: warning: changes being made to the file will "
               "invalidate the code signature in: /x/lib-dynload/a%d.so")
    others = ["Copying files", "error: a real problem", "Done"]
    lines = []
    for i in range(62):
        lines.append(warning % i)
        if i in (10, 30, 50):
            lines.append(others[(i - 10) // 20])
    out = io.StringIO()
    assert build_check.fold_strip_warnings(lines, out) == 62
    assert out.getvalue().splitlines() == others

    stream = "\n".join(lines) + "\n"
    import sys
    saved = sys.stdin
    sys.stdin = io.StringIO(stream)
    try:
        assert build_check.main(["strip-notes"]) == 0
    finally:
        sys.stdin = saved
    err = capsys.readouterr().err
    assert err.count("warned 62 times") == 1 and "strip: warning" not in err
    sys.stdin = io.StringIO("quiet\n")
    try:
        assert build_check.main(["strip-notes"]) == 0
    finally:
        sys.stdin = saved
    assert capsys.readouterr().err == "quiet\n"


def test_strip_notes_survives_output_that_is_not_utf8(capsys, monkeypatch):
    """A stray non-UTF-8 byte from py2app must pass through, not crash the
    filter: build.sh runs it under pipefail, so a crash fails the build."""
    import io

    from dark_army_menubar import build_check
    raw = io.BytesIO(b"before\n\xff\xfe odd\nafter\n")
    monkeypatch.setattr(sys, "stdin",
                        io.TextIOWrapper(raw, encoding="utf-8", errors="strict"))
    assert build_check.main(["strip-notes"]) == 0
    err = capsys.readouterr().err
    assert "before" in err and "odd" in err and "after" in err


# -- the held install ----------------------------------------------------------

def _dist_app(repo, commit):
    res = repo["host"] / "dist" / "Dark Army.app" / "Contents" / "Resources"
    res.mkdir(parents=True)
    (res / "release-manifest.json").write_text('{"commit": "%s"}' % commit)


@pytest.mark.parametrize("args", [("--install-built",),
                                  ("--install-built", "")])
def test_install_built_needs_a_commit(fake_repo, args):
    result = _run(fake_repo, *args)
    assert result.returncode == 2 and "usage:" in result.stderr


def test_install_built_refuses_without_a_built_app(fake_repo):
    result = _run(fake_repo, "--install-built", "abc1234")
    assert result.returncode == 1 and "no built app" in result.stderr


def test_install_built_refuses_another_commit(fake_repo):
    _dist_app(fake_repo, "abc1234")
    result = _run(fake_repo, "--install-built", "fff9999" + "0" * 33)
    assert result.returncode == 1
    assert "dist was built from abc1234" in result.stderr
    assert "Installing" not in result.stdout


def test_hold_install_is_a_flag_the_script_knows(fake_repo):
    result = _run(fake_repo, "--check-only", "--hold-install")
    assert result.returncode == 0, result.stderr
    assert 'HOLD_INSTALL" = 0 ]; then\n    install_app' in BUILD_SH.read_text()


# --- the security scan gate ---------------------------------------------------

_FINDING = ("host/dark_army_daemon/api_server.py:987 This opens a port to every "
            "network the Mac is on, so anyone nearby can try it (+1 more)")
_REASONS = ("not_installed", "wrong_version", "timed_out", "failed", "incomplete")
_STRICT = ("--check-only",)
_LOCAL = ("--allow-untagged", "--check-only")


def _swift_ran(repo):
    return (repo["tree"] / "panel" / ".build").exists()


def test_a_clean_scan_goes_on_and_prints_its_headline(fake_repo):
    result = _run(fake_repo, "--check-only")
    assert result.returncode == 0, result.stderr
    assert "no new serious findings in 1 files" in result.stdout
    assert "NOT SCANNED" not in result.stdout + result.stderr
    assert _swift_ran(fake_repo)


@pytest.mark.parametrize("flags", [_STRICT, _LOCAL, ("--dev", "--check-only")],
                         ids=["strict", "allow-untagged", "dev"])
def test_a_scan_finding_refuses_before_the_long_build(fake_repo, flags):
    result = _run(fake_repo, *flags, env={"FAKE_SCAN_TOKEN": "findings",
                                          "FAKE_SCAN_EXIT": "4",
                                          "FAKE_SCAN_HEADLINE": _FINDING})
    assert result.returncode == 1
    assert not _swift_ran(fake_repo)
    tail = result.stderr[-300:]
    assert "host/dark_army_daemon/api_server.py:987" in tail
    assert "every network" in tail
    # The sentence is the last line, and no flag is offered as a way past.
    assert result.stderr.rstrip().splitlines()[-1].startswith("==> REFUSED: security scan:")
    assert "to build anyway" not in result.stderr
    assert "Checks passed" not in result.stdout


@pytest.mark.parametrize("reason", _REASONS)
def test_not_scanned_refuses_a_strict_build(fake_repo, reason):
    result = _run(fake_repo, *_STRICT, env={"FAKE_SCAN_TOKEN": reason,
                                            "FAKE_SCAN_EXIT": "3",
                                            "FAKE_SCAN_HEADLINE": "why it did not run"})
    assert result.returncode == 1
    assert not _swift_ran(fake_repo)
    tail = result.stderr[-300:]
    assert f"not scanned ({reason})" in tail
    if reason in ("not_installed", "wrong_version"):
        assert "semgrep_gate.py install" in tail
    else:
        assert "semgrep_gate.py scan" in tail
        assert "semgrep_gate.py install" not in result.stdout + result.stderr
    assert "to build anyway" not in result.stderr
    assert "clean" not in result.stdout.lower()


@pytest.mark.parametrize("reason", _REASONS)
def test_not_scanned_lets_a_local_build_through_and_says_so_once(fake_repo, reason):
    result = _run(fake_repo, *_LOCAL, env={"FAKE_SCAN_TOKEN": reason,
                                           "FAKE_SCAN_EXIT": "3",
                                           "FAKE_SCAN_HEADLINE": "why it did not run"})
    assert result.returncode == 0, result.stderr
    assert _swift_ran(fake_repo)
    assert (result.stdout + result.stderr).count("NOT SCANNED") == 1
    advised = "install" if reason in ("not_installed", "wrong_version") else "scan"
    assert "a release would refuse." in result.stdout
    assert f"semgrep_gate.py {advised}" in result.stdout
    last = result.stdout.rstrip().splitlines()[-1]
    assert "Checks passed" in last and f"NOT SCANNED for security: {reason}" in last


@pytest.mark.parametrize("token,code", [("", 1), ("surprise", 3), ("clean", 1),
                                        ("findings", 0)])
def test_an_unknown_answer_is_not_scanned_and_reads_as_failed(fake_repo, token, code):
    env = {"FAKE_SCAN_TOKEN": token, "FAKE_SCAN_EXIT": str(code)}
    assert _run(fake_repo, *_STRICT, env=env).returncode == 1
    result = _run(fake_repo, *_LOCAL, env=env)
    assert result.returncode == 0, result.stderr
    assert "NOT SCANNED for security: failed" in result.stdout


def test_a_missing_scan_tool_is_not_scanned(fake_repo):
    (fake_repo["tree"] / "tools" / "semgrep_gate.py").unlink()
    result = _run(fake_repo, *_LOCAL)
    assert result.returncode == 0, result.stderr
    assert "NOT SCANNED for security: failed" in result.stdout
    assert _git(fake_repo["tree"], "commit", "-qam", "no tool").returncode == 0
    assert _git(fake_repo["tree"], "tag", "-f", "v9.9.9").returncode == 0
    refused = _run(fake_repo, *_STRICT)
    assert refused.returncode == 1
    assert "not scanned (failed)" in refused.stderr


# -- the notarised release -----------------------------------------------------

_MACHO = bytes.fromhex("cffaedfe0c000001000000000600000000000000000000000000000000000000")
_ONE_ID = f'  1) {"A" * 40} "Developer ID Application: Someone (TEAM)"'
_TOOL_STUB = r'''#!/bin/bash
name="${0##*/}"
echo "$name $*" >> "$CALLS"
case "$name $*" in
    security*) printf '%s\n' "$FAKE_IDENTITIES" ;;
    *"notarytool history"*) exit "${FAKE_PROFILE_EXIT:-0}" ;;
    *"notarytool submit"*) echo "{\"id\": \"ab-12\", \"status\": \"${FAKE_STATUS:-Accepted}\"}" ;;
    *"notarytool log"*) echo "apple says: the binary is not signed" ;;
    ditto*) : > "${@: -1}" ;;
esac
exit 0
'''


def _notary(tmp_path, *args, **env):
    fake = tmp_path / "apple-tools"   # not `bin`: `fake_repo` owns that one
    if not fake.exists():
        fake.mkdir()
        for tool in ("security", "codesign", "xcrun", "spctl", "ditto"):
            _stub(fake / tool, _TOOL_STUB)
    full = {"PATH": f"{fake}:/usr/bin:/bin", "CALLS": str(tmp_path / "calls"),
            "HOME": str(tmp_path), "TMPDIR": str(tmp_path),
            "FAKE_IDENTITIES": _ONE_ID, **env}
    (tmp_path / "calls").write_text("")
    result = subprocess.run([str(BUILD_SH.with_name("notarize.sh")), *args], env=full,
                            cwd=tmp_path, capture_output=True, text=True, timeout=60)
    return result, (tmp_path / "calls").read_text().splitlines()


@pytest.mark.slow
def test_a_notarised_release_signs_inside_out_refuses_plainly_and_stays_apart(
        tmp_path, fake_repo):
    app = tmp_path / "Dark Army.app"
    res = "Contents/Resources"
    for rel in ("Contents/MacOS/Dark Army", "Contents/MacOS/python",
                f"{res}/BobPanel", f"{res}/Dark Army.app/Contents/MacOS/Dark Army",
                f"{res}/lib/python3.12/lib-dynload/a.so",
                "Contents/Frameworks/libx.dylib",
                "Contents/Frameworks/Python.framework/Versions/3.12/Python"):
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_bytes(_MACHO)
        (app / rel).chmod(0o755)
    signed, calls = _notary(tmp_path, "sign", str(app), "A" * 40)
    assert signed.returncode == 0, signed.stderr
    signing = [c for c in calls if " --sign " in c]
    assert all("--options runtime --timestamp" in c and "--deep" not in c for c in signing)
    order = [c.split(f"{app}", 1)[1] for c in signing]
    assert order[-5:] == ["/Contents/Frameworks/Python.framework", f"/{res}/BobPanel",
                          f"/{res}/Dark Army.app", "/Contents/MacOS/python", ""]
    assert sorted(order[:-5]) == sorted([f"/{res}/lib/python3.12/lib-dynload/a.so",
                                         "/Contents/Frameworks/libx.dylib"])
    assert [("--entitlements" in c) for c in signing] == [False] * 3 + [True] * 4

    sent, calls = _notary(tmp_path, "submit", str(app), str(tmp_path / "out.zip"))
    assert sent.returncode == 0, sent.stderr
    steps = [" ".join(c.split()[:3]) if c.startswith("xcrun") else c.split()[0] for c in calls]
    assert steps == ["ditto", "xcrun notarytool submit", "xcrun stapler staple",
                     "xcrun stapler validate", "spctl", "ditto"]
    assert "--keychain-profile dark-army-notary --wait" in calls[1]
    rejected, calls = _notary(tmp_path, "submit", str(app), "out.zip", FAKE_STATUS="Invalid")
    assert rejected.returncode == 1 and "apple says" in rejected.stderr
    assert not any("stapler" in c for c in calls) and len([c for c in calls if "ditto" in c]) == 1

    none, _ = _notary(tmp_path, "preflight", FAKE_IDENTITIES='  1) AB "Apple Distribution: x"')
    assert none.returncode == 1 and "no valid" in none.stderr and not none.stdout
    two, _ = _notary(tmp_path, "preflight",
                     FAKE_IDENTITIES=_ONE_ID + "\n" + _ONE_ID.replace("A" * 40, "B" * 40))
    assert two.returncode == 1 and "2 valid" in two.stderr and not two.stdout
    unsigned_in, _ = _notary(tmp_path, "preflight", FAKE_PROFILE_EXIT="1")
    assert unsigned_in.returncode == 1 and "store-credentials" in unsigned_in.stderr
    assert _notary(tmp_path, "preflight")[0].stdout.strip() == "A" * 40

    # The build: only --notarize reaches the script, and it takes no local flag.
    marker = fake_repo["tree"].parent / "notary-ran"
    _stub(fake_repo["host"] / "notarize.sh", f"#!/bin/bash\ntouch {marker}\nexit 1\n")
    assert _git(fake_repo["tree"], "add", "-A").returncode == 0
    assert _git(fake_repo["tree"], "commit", "-qm", "stand-in").returncode == 0
    assert _git(fake_repo["tree"], "tag", "-f", "v9.9.9").returncode == 0
    assert _run(fake_repo, "--check-only", "--install").returncode == 0
    both = _run(fake_repo, "--check-only", "--notarize", "--install")
    assert both.returncode == 1 and "release only" in both.stderr
    assert not marker.exists()
    text = BUILD_SH.read_text()
    assert text.count('"$SCRIPT_DIR/notarize.sh"') == 3
    before_preflight = text[:text.index('"$SCRIPT_DIR/notarize.sh" preflight')]
    assert before_preflight.endswith('if [ "$NOTARIZE" = 1 ]; then\n    NOTARY_IDENTITY="$(')
