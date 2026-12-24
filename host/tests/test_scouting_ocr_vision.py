"""The real Vision round trip for scouting's slide reader
(`plans/2026-12-20-scouting-video-ocr.md`). Slow: it compiles Swift."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / ".claude/skills/scouting/youtube_read.py"
_spec = importlib.util.spec_from_file_location("youtube_read_vision", _PATH)
yt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(yt)

pytestmark = pytest.mark.skipif(
    subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True).returncode != 0
    or shutil.which("xcrun") is None
    or subprocess.run(["xcrun", "--find", "swiftc"], capture_output=True).returncode != 0,
    reason="no Xcode developer tools")

PROBE_WAIT_S = 30
DRAW_WAIT_S = 120
READ_WAIT_S = 240


# The ceiling holds every wait the test itself allows, so a slow Mac fails on
# the wait that ran out and never on the ceiling around them.
@pytest.mark.timeout(PROBE_WAIT_S + yt.OCR_COMPILE_TIMEOUT + DRAW_WAIT_S
                     + READ_WAIT_S + 60)
def test_a_drawn_slide_is_read_back_with_title_and_columns(tmp_path):
    binary = yt.ocr_binary(str(tmp_path / "cache"), locate=yt.find_tool, runner=yt.default_runner)
    frames = tmp_path / "frames"
    frames.mkdir()
    subprocess.run([binary, "--draw-sample", str(frames)], check=True, timeout=DRAW_WAIT_S)
    proc = subprocess.run([binary, str(frames)], capture_output=True, text=True, timeout=READ_WAIT_S)
    assert proc.returncode == 0
    texts, done = yt.parse_ocr_output(proc.stdout)
    assert done and done["done"] == 1
    if not texts.get("f_0001.jpg"):
        # GitHub's hosted macOS runner reads nothing at all (Release 0.4.0's
        # CI, 14 Dec 2026): the reading is proven on a Mac where Vision works.
        pytest.skip("Vision read no text off a drawn slide: OCR does not work on this machine")
    title, body = yt.slide_text(texts["f_0001.jpg"])
    assert "Agents" in title and "board" in title
    assert body.index("Plan") < body.index("Review")
