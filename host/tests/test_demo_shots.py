"""The front page's pictures: made-up work only, no hidden metadata, one
command to retake them, and nothing that can reach the running app.

`tools/demo_shots.py` draws them from `panel/Tests/Fixtures/readme-day.json`;
the contract is `docs/images/SHOTS.md`. These are the guards that need no
screen: the demo day's privacy and capability check (shared with the tool's
own `check`), the picture files, the manifest, the tool's hygiene and one
real strip render under a throwaway `HOME`.
"""
from __future__ import annotations

import argparse
import copy
import getpass
import importlib.util
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "demo_shots.py"
FIXTURE = REPO / "panel" / "Tests" / "Fixtures" / "readme-day.json"
IMAGES = REPO / "docs" / "images"
OCR = REPO / "tools" / "ocr_text.swift"

EXPECTED_SHOTS = {"hero.png", "menubar-strip.png", "agent-question.png", "board.png",
                  "card.png", "chief-agent.png", "limits.png", "testing-machines.png",
                  "phone.png", "first-run.png"}
README = REPO / "README.md"
ALLOWED_CHUNKS = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"sRGB"}


def _tool():
    spec = importlib.util.spec_from_file_location("demo_shots_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _tool()


@pytest.fixture()
def day():
    return json.loads(FIXTURE.read_text())


# --- the demo day --------------------------------------------------------------

@pytest.mark.slow
def test_the_demo_day_passes_the_guard(tool, day):
    """Both days are public: the README's, and the one the clients' tests share."""
    denylist = tool.run_time_denylist()
    assert tool.fixture_findings(day, denylist) == []
    shared = json.loads(tool.SHARED_DAY.read_text())
    assert tool.fixture_findings(shared, denylist) == []
    assert shared["frames"]["main"]["agents"]["waiting"], "the shared day has somebody waiting"


def test_a_real_home_folder_is_a_finding(tool, day):
    home = "/" + "Users" + "/somebody-else/Code/pocket-weather"
    day["frames"]["main"]["agents"]["running"][0]["name"] = f"Editing {home}"
    assert any("home folder" in f for f in tool.fixture_findings(day, []))


@pytest.mark.slow
def test_this_machines_account_name_is_a_finding(tool, day):
    me = getpass.getuser()
    if len(me) < tool.MIN_DENY_CHARS:
        pytest.skip("this account name is too short to be on the denylist")
    day["frames"]["main"]["board"]["cards"][0]["summary"] = f"Ask {me} about it"
    findings = tool.fixture_findings(day, tool.run_time_denylist())
    assert any("private string" in f for f in findings), findings


def test_a_short_name_matches_whole_words_only(tool, day):
    """A private word is a whole word in a value: "tom" flags "ask tom", never
    "tomorrow" (in the demo day's own titles), and no JSON key is judged."""
    assert tool.fixture_findings(day, ["tom"]) == []
    assert any("tomorrow" in t.lower() for _, t in tool._strings(day, keys=False))
    day["frames"]["main"]["board"]["cards"][0]["summary"] = "Ask Tom about it"
    assert any("private string" in f for f in tool.fixture_findings(day, ["tom"]))
    day["frames"]["main"]["board"]["cards"][0]["summary"] = "Show it"
    day["frames"]["main"]["board"]["cards"][0]["tom"] = "x"
    assert not any("private string" in f for f in tool.fixture_findings(day, ["tom"]))


@pytest.mark.slow
def test_short_machine_strings_never_reach_the_denylist(tool):
    assert all(len(word) >= tool.MIN_DENY_CHARS for word in tool.run_time_denylist())


def test_the_pid_watch_names_only_long_lived_processes(tool):
    """Per-session helpers come and go with Claude sessions; watching them
    would fail `all` with nothing wrong."""
    watched = set(tool.COMPONENTS)
    assert {"Dark Army.app", "BobPanel.app", "pty_broker"} <= watched
    for helper in ("dark-army-notify", "dark-army-channel", "dark-army-ide"):
        assert not any(helper in name or name in helper for name in watched), helper
    channel = "/usr/bin/python3 /Users/x/.dark-army/dark-army-channel"
    assert not any(name in channel for name in watched)


def test_the_pid_watch_leaves_out_each_terminals_carrier(tool, monkeypatch):
    """A carrier ends with its terminal, so an agent that finishes during
    `all` must not read as the running app being gone."""
    ps = (" 10 01:00:00 /x/python -m dark_army_daemon.pty_broker --port 1\n"
          " 11 01:00:00 /x/python -m dark_army_daemon.terminal_carrier "
          "--sock /y/carrier-ab.sock\n")
    monkeypatch.setattr(tool.subprocess, "run", lambda *a, **kw:
                        tool.subprocess.CompletedProcess(a, 0, stdout=ps))
    assert set(tool.live_components()) == {10}


def test_a_project_outside_the_story_is_a_finding(tool, day):
    day["frames"]["main"]["agents"]["running"][0]["project"] = "payroll"
    assert any("not a demo project" in f for f in tool.fixture_findings(day, []))


def test_a_row_that_could_open_a_terminal_is_a_finding(tool, day):
    day["frames"]["main"]["agents"]["sleeping"][0]["own_terminal"] = True
    assert any("own_terminal" in f for f in tool.fixture_findings(day, []))


def test_a_nickname_off_the_roster_is_a_finding(tool, day):
    day["frames"]["main"]["agents"]["running"][0]["nickname"] = "Elliot"
    assert any("identity.NAMES" in f for f in tool.fixture_findings(day, []))
    # A staff face is the staff's alone: on a card's agent it is a finding.
    day["frames"]["main"]["agents"]["running"][0]["nickname"] = tool.staff_names()[0]
    assert any("identity.NAMES" in f for f in tool.fixture_findings(day, []))


def test_the_staff_and_the_machines_are_the_days_own(tool, day):
    """The mission section, the chats and the other Macs name nothing the day
    does not hold: each planted stranger is a finding."""
    day["frames"]["main"]["mission"]["tabs"][0]["session_id"] = "real-session"
    day["frames"]["main"]["mission"]["root"] = "/" + "Users/you/Code/payroll"
    day["conversations"]["another-session"] = {}
    day["test_machines_page"]["machines"][0]["address"] = "tests@192.168.1.20"
    findings = "\n".join(tool.fixture_findings(day, []))
    for words in ("real-session is no row", "mission: root outside",
                  "another-session: no row", "not a made-up address"):
        assert words in findings, words


def test_the_strip_counts_are_the_frames_own_buckets(tool, day):
    """The live strip reads `_activity_counts()`; the demo strip reads these,
    so they must be the frame's buckets. The board's to-do count is no longer
    on the strip, so it is no longer checked."""
    assert tool.strip_findings(day) == []
    agents = day["frames"]["main"]["agents"]
    strip = day["strip"]
    assert strip["working"] == len(agents["running"])
    assert strip["attention"] == len(agents["waiting"])
    assert strip["idle"] == len(agents["sleeping"])
    bad = copy.deepcopy(day)
    bad["strip"]["working"] = strip["working"] + 4
    assert tool.strip_findings(bad)


# --- the pictures ----------------------------------------------------------------

def _chunks(path: Path) -> list[bytes]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path.name
    kinds, at = [], 8
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        kinds.append(kind)
        at += 12 + length
    return kinds


def _pictures() -> list[Path]:
    pictures = sorted(IMAGES.glob("*.png"))
    if not pictures:
        pytest.skip("docs/images holds no pictures yet (tools/demo_shots.py all)")
    return pictures


def test_every_picture_carries_only_the_chunks_a_picture_needs():
    for path in _pictures():
        extra = set(_chunks(path)) - ALLOWED_CHUNKS
        assert not extra, (path.name, extra)


def test_every_picture_is_sharp_and_not_too_heavy(tool):
    """At least two pixels a shown point (the hero three), full colour, and a
    size a page can load."""
    for path in _pictures():
        hero = path.name == "hero.png"
        data = path.read_bytes()
        assert len(data) <= (2560 if hero else 1536) * 1024, path.name
        width, height, depth, colour = struct.unpack(">IIBB", data[16:26])
        shown = min(tool.DISPLAY_CAP, width // tool.SCALE)
        assert width >= (3 if hero else 2) * shown, (path.name, width)
        assert not hero or width >= 2640
        assert (depth, colour) in ((8, 2), (8, 6)), f"{path.name} is not full colour"
        assert width % 2 == 0 and height % 2 == 0, (path.name, width, height)


def test_the_manifest_and_the_readme_carry_exactly_these_pictures(tool):
    manifest = json.loads((IMAGES / "shots.json").read_text())
    assert set(manifest) == EXPECTED_SHOTS
    assert {p.name for p in IMAGES.rglob("*.png")} == EXPECTED_SHOTS
    text = README.read_text(encoding="utf-8")
    assert "user-data" not in text, "the README points at a private folder"
    embeds = re.findall(r'<img src="docs/images/([^"]+)" alt="([^"]*)" width="(\d+)">', text)
    assert sorted(name for name, _, _ in embeds) == sorted(EXPECTED_SHOTS)
    for name, alt, width in embeds:
        entry = manifest[name]
        assert 20 <= len(alt) <= 200 and alt.endswith("."), name
        assert alt == entry["alt"] == tool.SHOTS[name][0], name
        assert int(width) == entry["display_width"] <= 880, name
        assert not entry.get("stand_in"), f"{name} still shows the stand-in iPhone"
    assert manifest["menubar-strip.png"]["rung"] == 0


def test_compose_writes_every_picture_and_never_enlarges(tool, tmp_path):
    """The assembly step on flat layers: the whole set, a stand-in iPhone that
    says so, and a refusal of a layer too small for its place."""
    Image = pytest.importorskip("PIL.Image")
    layers = tmp_path / "layers"
    layers.mkdir()
    for name in tool.PANEL_LAYERS:
        Image.new("RGBA", (1860, 900) if name == "mac-card.png" else (3840, 1200),
                  (40, 40, 40, 255)).save(layers / name)
    Image.new("RGBA", (300, 66), (40, 40, 40, 255)).save(layers / "strip.png")
    (layers / "strip.json").write_text(json.dumps({"rung": 0, "width_pt": 100, "budget_pt": 300}))
    out = tmp_path / "out"
    tool.cmd_compose(argparse.Namespace(work=str(tmp_path), out=str(out), phone=None))
    assert {p.name for p in out.glob("*.png")} == EXPECTED_SHOTS
    manifest = json.loads((out / "shots.json").read_text())
    assert {n for n, e in manifest.items() if e.get("stand_in")} == {"hero.png", "phone.png"}
    with pytest.raises(tool.ShotError, match="enlarged"):
        tool._window(layers / "mac-card.png", 1861, 620)


def _reads(recognised: str, phrase: str) -> bool:
    """Whether the recognised text holds `phrase`, however Vision split it.

    `tools/ocr_text.swift` joins its separate strings with " | ", and Vision
    splits a footer as it pleases — the old board picture read as
    "Name | it first". Collapse the separators and the whitespace on both
    sides, and ignore case, before matching."""
    def flat(text: str) -> str:
        return " ".join(text.replace("|", " ").split()).casefold()
    return flat(phrase) in flat(recognised)


def test_the_reader_catches_a_phrase_vision_split():
    """The negative control, with no picture and no Xcode: the shape Vision
    read off the old board picture is caught, a clean footer is not."""
    old = "Widget for tomorrow's forecast | Tests/TomorrowWidgetTests.swift | Name | it first | Close | Save"
    clean = "Widget for tomorrow's forecast | Tests/TomorrowWidgetTests.swift | Close | Save"
    assert _reads(old, "Name it first")
    assert _reads("Name it first | Close", "Name it first")
    assert not _reads(clean, "Name it first")
    assert _reads(clean, "Widget for tomorrow")


@pytest.mark.slow
def test_no_name_in_the_pictures_and_the_card_holds_nothing_back(tool):
    """The Mac's own text recognition reads every picture: no word of this
    machine or of the author, and never "Name it first" beside the card's
    Save. Each picture's own page name is the control that it was read."""
    if shutil.which("xcrun") is None:
        pytest.skip("no Xcode toolchain on this machine")
    try:
        probe = subprocess.run(["xcrun", "--find", "swift"], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pytest.skip("no Xcode toolchain on this machine")
    if probe.returncode != 0:
        pytest.skip("no Xcode toolchain on this machine")
    control = {"hero.png": "Dashboard", "agent-question.png": "Which units",
               "board.png": "Backlog", "card.png": "Widget for tomorrow",
               "limits.png": "Spend today", "chief-agent.png": "Chief Agent",
               "testing-machines.png": "Studio mini", "first-run.png": "Set up Dark Army",
               "phone.png": "9:41"}
    result = subprocess.run(["xcrun", "swift", str(OCR), *(str(IMAGES / n) for n in control)],
                            capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = [line for line in result.stdout.splitlines() if "\t" in line]
    assert len(lines) == len(control), result.stdout
    private = [*tool.run_time_denylist(), "Androsz", "Rob", "Robert"]
    for line in lines:
        path, recognised = line.split("\t", 1)
        assert _reads(recognised, control[Path(path).name]), (path, recognised)
        assert not _reads(recognised, "Name it first"), path
        for word in private:
            assert not re.search(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])",
                                 recognised, re.IGNORECASE), f"{path} shows a private word"


# --- the tool --------------------------------------------------------------------

def test_the_tool_cannot_reach_the_running_app():
    text = TOOL.read_text()
    forbidden = [
        r"/Users/", r"1987[345]", r"\bkill\b", r"\bpkill\b", r"\bkillall\b",
        r"\blaunchctl\b", r"open -a", r"BobPanel\"", r"\.build/(release|debug)/BobPanel",
    ]
    for pattern in forbidden:
        assert not re.search(pattern, text), pattern


@pytest.mark.slow
def test_the_strip_draws_a_real_picture_at_the_top_rung(tmp_path):
    """The real ladder walk, in its own process under a throwaway HOME."""
    pytest.importorskip("AppKit")
    # Without pytest's marker, so the tool's own HOME redirect is what keeps
    # the state folder inside the throwaway home — the branch `all` runs.
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    done = subprocess.run([sys.executable, str(TOOL), "strip", "--work", str(tmp_path)],
                          capture_output=True, text=True, timeout=120, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    strip = tmp_path / "layers" / "strip.png"
    assert strip.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    reading = json.loads((tmp_path / "layers" / "strip.json").read_text())
    assert reading["rung"] == 0
    assert reading["width_pt"] <= reading["budget_pt"]
    width, height = struct.unpack(">II", strip.read_bytes()[16:24])
    # One face with its count, the gap and the ring: nobody waits on the calm day.
    assert reading["width_pt"] >= 50
    assert height == 66 and abs(width - 3 * reading["width_pt"]) <= 1
