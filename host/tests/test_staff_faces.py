# host/tests/test_staff_faces.py
"""Every surface that draws a face draws the Lead Agents' and the Chief
Agent's own.

Their pictures live in the brand folder, outside `portraits`, and a loader
that only knew `portraits` drew a letter, nothing, or a stranger. The five are
read from `identity`, so a sixth staff face with no picture turns this red.

Each phone target is judged by **its own** Resources phase (in an app
extension `Bundle.main` is the extension), with the real `FaceFile` run under
`swiftc`.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import types

import pytest

from dark_army_daemon import identity, relay_client
from dark_army_menubar import notifier

from tests import swift_build
from tests.swift_source import block, read
from tests.xcode_project import (IOS, PBXPROJ, ROOT, _field, _id_list, _isa,
                                 parse_objects, sources_by_target)

STAFF = [f.lower() for f in identity.LEAD_FACES] + [identity.CHIEF_FACE.lower()]
FACE_FILE = IOS / "Shared" / "FaceFile.swift"
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PANEL_CAST = PANEL / "Cast.swift"
PHONE_CAST = IOS / "BobPhone" / "Cast.swift"
TARGETS = ("BobPhone", "BobPhoneWidget", "BobPhoneNotification")

HARNESS = r'''
import Foundation

let data = FileHandle.standardInput.readDataToEndOfFile()
for slug in try! JSONDecoder().decode([String].self, from: data) {
    if let place = FaceFile.place(for: slug) {
        print("\(place.folder)/\(place.file)")
    } else {
        print("-")
    }
}
'''


pytestmark = pytest.mark.slow     # compiles FaceFile and the board's rung


@pytest.fixture(scope="module")
def rule(tmp_path_factory):
    folder = tmp_path_factory.mktemp("face-file")
    binary = swift_build.build([FACE_FILE], name="face-file", harness=HARNESS,
                               timeout=180, missing="fail", into=folder)

    def run(slugs: list[str]) -> dict[str, str]:
        proc = subprocess.run([str(binary)], input=json.dumps(slugs),
                              capture_output=True, text=True, timeout=30,
                              check=False)
        assert proc.returncode == 0, proc.stderr or proc.stdout
        return dict(zip(slugs, proc.stdout.splitlines()))

    return run


def _shipped_folders(target: str) -> dict[str, str]:
    """Folder name to ios-relative path, for one target's Resources phase."""
    objects = parse_objects(PBXPROJ.read_text())
    parent = {child: oid for oid, body in objects.items()
              if _isa(body) == "PBXGroup"
              for child in _id_list(body, "children")}

    def path_of(ref: str) -> str:
        parts, current = [], ref
        while current is not None:
            piece = _field(objects[current], "path")
            if piece:
                parts.append(piece)
            current = parent.get(current)
        return "/".join(reversed(parts))

    (body,) = [b for b in objects.values()
               if _isa(b) == "PBXNativeTarget" and _field(b, "name") == target]
    folders = {}
    for phase_id in _id_list(body, "buildPhases"):
        phase = objects[phase_id]
        if _isa(phase) != "PBXResourcesBuildPhase":
            continue
        for build_id in _id_list(phase, "files"):
            ref = _field(objects[build_id], "fileRef")
            if _field(objects[ref], "lastKnownFileType") == "folder":
                path = path_of(ref)
                folders[path.rsplit("/", 1)[-1]] = path
    return folders


def test_the_rule_names_the_brand_file_for_staff_and_a_portrait_otherwise(rule):
    answers = rule(STAFF + ["vex", "mrrobot"])
    for slug in STAFF:
        name = "chief-agent" if slug == "chief" else f"lead-{slug}"
        assert answers[slug] == f"brand/{name}.png", slug
    assert answers["vex"] == "portraits/vex.png"
    assert answers["mrrobot"] == "portraits/mrrobot.png"


def test_a_climbing_or_empty_slug_names_nothing(rule):
    bad = ["", ".", "..", "../ptys", "vex/../x", "a\\b", "vex.png",
           "brand/chief", "123", "-"]
    assert set(rule(bad).values()) == {"-"}


# The app and the widget use `FaceFile` and do not build without it.
@pytest.mark.parametrize("target", ["BobPhoneNotification"])
def test_each_phone_target_compiles_the_rule(target):
    assert "Shared/FaceFile.swift" in sources_by_target(PBXPROJ.read_text())[target]


@pytest.mark.parametrize("target", TARGETS)
def test_each_phone_target_ships_every_staff_face(rule, target):
    shipped = _shipped_folders(target)
    for slug, answer in rule(STAFF).items():
        folder, name = answer.split("/")
        assert folder in shipped, (target, slug, folder)
        assert (IOS / shipped[folder] / name).is_file(), (target, slug, name)
    # And a roster face, so the move did not cost anybody theirs.
    assert "portraits" in shipped


@pytest.mark.parametrize("path", [
    IOS / "BobPhone" / "Cast.swift",
    IOS / "BobPhoneWidget" / "WidgetViews.swift",
    IOS / "BobPhoneNotification" / "NotificationService.swift",
])
def test_each_phone_loader_asks_the_rule(path):
    assert "FaceFile.place(for:" in read(path), path.name


def test_the_panel_ships_and_loads_every_staff_face():
    package = read(ROOT / "panel" / "Package.swift")
    assert '.copy("Resources/brand")' in package
    cast = read(PANEL_CAST)
    leads = re.search(r"static let leadFaces = \[(.*?)\]", cast).group(1)
    assert re.findall(r'"([^"]+)"', leads) == [s for s in STAFF if s != "chief"]
    assert 'file: "chief-agent.png"' in cast
    assert 'file: "lead-\\(key).png"' in cast
    for slug in STAFF:
        name = "chief-agent" if slug == "chief" else f"lead-{slug}"
        assert (PANEL / "Resources" / "brand" / f"{name}.png").is_file(), slug


@pytest.mark.parametrize("slug", ["alpha", "chief"])
def test_the_mac_banner_finds_every_staff_face_in_a_checkout(slug):
    path = notifier._portrait_path(slug.capitalize())
    assert path is not None and path.is_file(), slug
    assert path.parent.name == "brand"


#: Inside `Contents/Resources`, where the frozen app holds the panel's SwiftPM
#: bundle: nested as `build.sh` ships it, and flat as a second case.
BUNDLE_LAYOUTS = {
    "nested": ("BobPanel_BobPanel.bundle", "Contents", "Resources"),
    "flat": ("BobPanel_BobPanel.bundle",),
}


@pytest.mark.parametrize("layout", BUNDLE_LAYOUTS)
def test_the_mac_banner_finds_them_in_the_bundle_layout(tmp_path, monkeypatch,
                                                        layout):
    """The main bundle's path is faked, so `_portrait_dir` itself is what
    finds the folder: an installed app has no checkout to fall back on."""
    app = tmp_path / "Dark Army.app"
    root = app.joinpath("Contents", "Resources", *BUNDLE_LAYOUTS[layout])
    for folder in ("portraits", "brand"):
        (root / folder).mkdir(parents=True)
    for slug in STAFF:
        name = "chief-agent" if slug == "chief" else f"lead-{slug}"
        (root / "brand" / f"{name}.png").write_bytes(b"x")
    (root / "portraits" / "vex.png").write_bytes(b"x")
    (root / "secret.png").write_bytes(b"x")

    class Bundle:
        @staticmethod
        def mainBundle():
            return Bundle()

        def bundlePath(self):
            return str(app)

    foundation = types.ModuleType("Foundation")
    foundation.NSBundle = Bundle
    monkeypatch.setitem(sys.modules, "Foundation", foundation)
    for slug in STAFF:
        found = notifier._portrait_path(slug)
        assert found is not None and found.parent == root / "brand", slug
    assert notifier._portrait_path("vex") == root / "portraits" / "vex.png"
    for bad in ("mrrobot", "", "..", "../secret", "a/b", "vex.png"):
        assert notifier._portrait_path(bad) is None, bad


def test_the_mac_banner_restates_the_staff_list():
    assert list(notifier.STAFF_FACE_FILES) == STAFF


def test_the_wire_lets_every_staff_face_through():
    assert set(STAFF) <= set(relay_client.PUSH_FACE_SLUGS)
    text = (ROOT / "relay" / "api" / "push.js").read_text()
    block_ = re.search(r"const FACE_SLUGS = \[(.*?)\];", text, re.S).group(1)
    assert set(STAFF) <= set(re.findall(r'"([^"]+)"', block_))


NICKNAMES = [f.capitalize() for f in STAFF] + STAFF + [
    "Vex", "Cipher-ab12", "mrrobot", "Alpha-team", "Chiefs"]


@pytest.mark.parametrize("cast_path", [PANEL_CAST, PHONE_CAST],
                         ids=["panel", "phone"])
def test_a_staff_nickname_is_never_a_strangers_face(tmp_path, cast_path):
    """The board's rung (`character(forNickname:)`), run as written. A name
    that is not staff keeps the face it had."""
    text = read(cast_path)
    names = re.search(r"static let names = \[.*?\]", text, re.S).group(0)
    leads = re.search(r"static let leadFaces = \[.*?\]", text).group(0)
    rung = block(text, "static func character(forNickname")
    harness = (
        "import Foundation\n"
        f"enum Cast {{\n{names}\n{leads}\n{rung}\n}}\n"
        "let data = FileHandle.standardInput.readDataToEndOfFile()\n"
        "for n in try! JSONDecoder().decode([String].self, from: data) {\n"
        "    print(Cast.character(forNickname: n))\n"
        "}\n")
    empty = tmp_path / "Empty.swift"
    empty.write_text("import Foundation\n")
    binary = swift_build.build([empty], name="nickname", harness=harness,
                               timeout=180, missing="fail", into=tmp_path)
    out = subprocess.run([str(binary)], input=json.dumps(NICKNAMES),
                         capture_output=True, text=True, timeout=30,
                         check=True).stdout.splitlines()
    answers = dict(zip(NICKNAMES, out))
    for slug in STAFF:
        assert answers[slug] == slug
        assert answers[slug.capitalize()] == slug
    assert answers["Vex"] == "vex"
    assert answers["Cipher-ab12"] == "cipher"
    for other in ("mrrobot", "Alpha-team", "Chiefs"):
        assert answers[other] == _hashed(other), other


def _hashed(nickname: str) -> str:
    value = 5381
    for byte in nickname.encode():
        value = (value * 33 + byte) & 0xFFFFFFFFFFFFFFFF
    if value >= 1 << 63:
        value -= 1 << 64
    return identity.NAMES[abs(value) % len(identity.NAMES)].lower()
