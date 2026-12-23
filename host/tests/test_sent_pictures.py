"""The shared rule that finds a picture the person sent inside their message.

`SentPictures` is one Foundation-only enum, byte-pinned Mac/phone from the
`enum SentPictures {` marker down, and run under `swiftc` from **both**
apps' sources rather than read (`test_comm_rules.py`'s idiom). Every path
here is made up.
"""

import json
import subprocess
from pathlib import Path

import pytest

from tests import swift_build
from tests.xcode_project import member_problems

REPO = Path(__file__).resolve().parents[2]
PANEL_FILE = REPO / "panel" / "Sources" / "BobPanel" / "SentPictures.swift"
PHONE_FILE = REPO / "ios" / "BobPhone" / "SentPictures.swift"
MARKER = "enum SentPictures {"

ROOT = "/Users/sam/.dark-army/attachments"
A = ROOT + "/0a1b2c3d-4e5f/shot.png"
B = ROOT + "/9f8e7d6c-5b4a/two.png"
LOOSE = ROOT + "/pasted.png"


def _shared(path: Path) -> str:
    lines = path.read_text().splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.rstrip("\n") == MARKER]
    assert len(starts) == 1, f"expected one {MARKER!r} line in {path}"
    return "".join(lines[starts[0]:])


def test_the_panel_and_phone_share_one_rule():
    panel, phone = _shared(PANEL_FILE), _shared(PHONE_FILE)
    assert len(panel) >= 1500, "parsed too little from the panel copy"
    assert "static func split(" in panel
    assert panel == phone, (
        "ios/BobPhone/SentPictures.swift has drifted from the panel's copy — "
        "mirror the edit onto the other side; never re-baseline one side.")
    for path in (PANEL_FILE, PHONE_FILE):
        assert "import Foundation" in path.read_text()
        assert "SwiftUI" not in _shared(path)


def test_the_phone_project_compiles_the_new_files():
    assert member_problems({
        "BobPhone/SentPictures.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/ChatPicturesTests.swift": frozenset({"BobPhoneTests"}),
    }) == []


HARNESS = r'''
struct In: Decodable { let texts: [String] }
let input = try! JSONDecoder().decode(In.self, from: FileHandle.standardInput.readDataToEndOfFile())
let out: [[String: Any]] = input.texts.map {
    let split = SentPictures.split($0)
    return ["words": split.words, "pictures": split.pictures]
}
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
'''


@pytest.fixture(scope="module", params=[PANEL_FILE, PHONE_FILE], ids=["mac", "phone"])
def split(request, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("sent-probe")
    source = request.param.read_text() + "\n" + HARNESS
    executable = tmp / "SentProbe"
    swift_build.build([], name=executable.name, harness=source,
                      harness_name="SentProbe.swift", timeout=180,
                      missing="skip", into=tmp)

    def run(text: str) -> tuple:
        ran = subprocess.run([str(executable)], input=json.dumps({"texts": [text]}),
                             capture_output=True, text=True, timeout=30)
        assert ran.returncode == 0, ran.stderr
        out = json.loads(ran.stdout)[0]
        return out["words"], out["pictures"]

    return run


CASES = {
    "glued_behind": (A + "when", "when", [A]),
    "glued_capital_word": (A + "When is it?", "When is it?", [A]),
    "spaced": (A + " when is it?", "when is it?", [A]),
    "own_line": ("look\n" + A + "\nnow", "look\nnow", [A]),
    "in_front": (A + " look", "look", [A]),
    "in_the_middle": ("look " + A + " now", "look now", [A]),
    "at_the_end": ("look " + A, "look", [A]),
    "stuck_to_a_word_before": ("see" + A, "see", [A]),
    "two_glued_paths": (A + B, "", [A, B]),
    "two_spaced_with_words": (A + " " + B + " compare these", "compare these", [A, B]),
    "a_repeat": (A + " and " + A, "and", [A]),
    "double_quotes": ('open "' + A + '" please', "open please", [A]),
    "single_quotes": ("open '" + A + "' please", "open please", [A]),
    "backticks": ("open `" + A + "` please", "open please", [A]),
    "brackets": ("open (" + A + ") please", "open please", [A]),
    "square_brackets": ("open [" + A + "] please", "open please", [A]),
    "comma_after": ("look at " + A + ", then tell me", "look at, then tell me", [A]),
    "tail_one": ("what is this? (attached: " + A + ")", "what is this?", [A]),
    "tail_two": ("what? (attached: " + A + ", " + LOOSE + ")", "what?", [A, LOOSE]),
    "tail_mixed_document": (
        "read (attached: " + A + ", " + ROOT + "/0a1b2c3d-4e5f/notes.pdf)",
        "read (attached: " + ROOT + "/0a1b2c3d-4e5f/notes.pdf)", [A]),
    "stock_sentence": ("Look at the attached file (attached: " + A + ")", "", [A]),
    "older_folder": (
        "/Users/sam/.bob-companion/attachments/0a1b2c3d-4e5f/a.jpg hi", "hi",
        ["/Users/sam/.bob-companion/attachments/0a1b2c3d-4e5f/a.jpg"]),
    "double_extension": (ROOT + "/a.png.jpg done", "done", [ROOT + "/a.png.jpg"]),
    "sentence_period": ("See " + A + ".", "See.", [A]),
    "capital_extension": (ROOT + "/IMG_1.JPEG ok", "ok", [ROOT + "/IMG_1.JPEG"]),
    "escaped_home": (
        "/Users/sam\\ lee/.dark-army/attachments/0a1b2c3d-4e5f/a.png hi", "hi",
        ["/Users/sam lee/.dark-army/attachments/0a1b2c3d-4e5f/a.png"]),
    "tilde": ("~/.dark-army/attachments/pasted.png hi", "hi",
              ["~/.dark-army/attachments/pasted.png"]),
    "no_words": (A, "", [A]),
}

LEFT_ALONE = {
    "another_folder": "/Users/sam/Desktop/a.png",
    "another_hidden_folder": "/Users/sam/.dark-army/secret/a.png",
    "dot_dot": ROOT + "/../key.png",
    "dot_dot_folder": "/Users/sam/x/../.dark-army/attachments/a.png",
    "web_address": "https://example.com/.dark-army/attachments/a.png",
    "a_document": ROOT + "/0a1b2c3d-4e5f/notes.pdf",
    "short_folder": ROOT + "/abc/a.png",
    "relative": "assets/.dark-army/attachments/a.png",
    "empty": "",
    "plain_words": "nothing attached here (yet)",
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_a_sent_picture_leaves_the_words(split, name):
    text, words, pictures = CASES[name]
    assert split(text) == (words, pictures), name


@pytest.mark.parametrize("name", sorted(LEFT_ALONE))
def test_everything_else_stays_text(split, name):
    text = LEFT_ALONE[name]
    assert split(text) == (text, []), name


def test_at_most_twelve_pictures_and_the_rest_stay_words(split):
    many = [ROOT + "/p%02d.png" % i for i in range(14)]
    words, pictures = split(" ".join(many))
    assert pictures == many[:12]
    assert words == " ".join(many[12:])
