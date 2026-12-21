"""Scouting a YouTube video by its frames and its voice
(`docs/scouting.md`, *A YouTube video is watched and heard*;
`plans/2026-12-19-scouting-youtube.md`)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import dispatch, scouting

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / ".claude/skills/scouting/youtube_read.py"
REFERENCE = ROOT / ".claude/skills/scouting/references/scouting.md"


def _helper():
    spec = importlib.util.spec_from_file_location("youtube_read", HELPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


yt = _helper()

VID = "dQw4w9WgXcQ"


# --- the link ------------------------------------------------------------

@pytest.mark.parametrize("url,vid", [
    ("https://www.youtube.com/watch?v=" + VID, VID),
    ("https://www.youtube.com/watch?v=" + VID + "&t=42s&list=x", VID),
    ("https://youtube.com/watch?v=" + VID, VID),
    ("https://m.youtube.com/watch?v=" + VID, VID),
    ("https://music.youtube.com/watch?v=" + VID, VID),
    ("https://youtu.be/" + VID, VID),
    ("https://youtu.be/" + VID + "?si=abc", VID),
    ("https://www.youtube.com/shorts/" + VID, VID),
    ("https://www.youtube.com/live/" + VID, VID),
    ("https://www.youtube.com/embed/" + VID, VID),
    ("https://www.youtube-nocookie.com/embed/" + VID, VID),
    ("https://www.youtube.com/", ""),
    ("https://www.youtube.com/@somechannel", ""),
    ("https://www.youtube.com/playlist?list=PL123", ""),
    ("https://www.youtube.com/watch?v=short", ""),
    ("https://www.youtube.com/watch", ""),
    ("https://notyoutube.com/watch?v=" + VID, ""),
    ("https://youtube.com.evil.example/watch?v=" + VID, ""),
    ("ftp://youtube.com/watch?v=" + VID, ""),
    ("https://user:pw@youtube.com/watch?v=" + VID, ""),
    (None, ""),
])
def test_youtube_video_names_one_video(url, vid):
    assert scouting.youtube_video(url) == vid
    if vid:  # the helper carries the same rule for every link the daemon accepts
        assert yt.parse_video_id(url) == vid


def test_source_kind():
    assert scouting.source_kind("https://youtu.be/" + VID) == "youtube"
    assert scouting.source_kind("https://github.com/a/b") == "github"
    assert scouting.source_kind("https://example.com/post") == "page"


def test_a_video_card_is_titled_by_id_and_sent_to_phase_1v():
    url = "https://www.youtube.com/watch?v=" + VID
    fields = scouting.page_card_fields(url, "2026-12-19")
    assert fields["kind"] == "scout"
    assert fields["title"] == "Scouting: youtube.com/" + VID
    assert "frames" in fields["summary"] and "voice" in fields["summary"]
    assert fields["prompt"].split("\n")[0] == "Scouting page: " + url
    assert "Phase 1V" in fields["prompt"]
    assert "slides.md" in fields["prompt"] and "every frame" not in fields["prompt"]
    assert "youtube_read.py" in fields["prompt"]
    assert "open all the frames its look_frames lists" in fields["prompt"]
    assert "research/watch.md" in fields["prompt"] and "open only" not in fields["prompt"]
    assert ".claude/skills/scouting/SKILL.md" in fields["prompt"]
    assert dispatch.prompt_refusal("claude", fields["prompt"]) is None
    assert scouting.is_page_card(fields)


def test_an_article_card_is_unchanged():
    fields = scouting.page_card_fields("https://example.com/a", "2026-12-19")
    assert fields["title"] == "Scouting: example.com"
    assert "Phase 1V" not in fields["prompt"]


def test_the_reference_has_the_video_phase():
    text = REFERENCE.read_text()
    assert "## Phase 1V" in text
    assert "youtube_read.py" in text
    assert "never open every frame" in text.lower()
    assert 'rm -rf "$DIR"' in text


# --- the helper's parts --------------------------------------------------

def test_ytdlp_args_with_and_without_a_sign_in():
    anon = yt.ytdlp_args("yt-dlp", VID, "/w", None, False)
    assert "--cookies-from-browser" not in anon
    assert anon[-2:] == ["--", "https://www.youtube.com/watch?v=" + VID]
    assert "bv*[height<=1080]+ba/b[height<=1080]/b" in anon
    assert "--write-subs" in anon
    bare = yt.ytdlp_args("yt-dlp", VID, "/w", None, False, captions=False)
    assert "--write-subs" not in bare and "--write-auto-subs" not in bare
    assert "--ignore-config" in anon and "--no-playlist" in anon
    signed = yt.ytdlp_args("yt-dlp", VID, "/w", "chrome", False)
    i = signed.index("--cookies-from-browser")
    assert signed[i + 1] == "chrome"
    caps = yt.ytdlp_args("yt-dlp", VID, "/w", None, True)
    assert "--skip-download" in caps and "-f" not in caps


def test_only_a_local_model_is_used():
    for ok in ("parakeet-pro:nvidia_parakeet-v3_494MB",
               "whisperkit:openai_whisper-large-v3-v20240930", "whispercpp:x"):
        assert yt.check_local_model(ok) == ok
    for bad in ("deepgram:nova-3", "openai:whisper-1", "groq:whisper",
                "large-v3", "parakeet:", ""):
        with pytest.raises(yt.ReadError):
            yt.check_local_model(bad)


def test_mw_args_always_name_the_model_and_never_persist():
    argv = yt.mw_args("mw", "a.wav", "parakeet:x", "o.srt")
    assert argv[argv.index("--model") + 1] == "parakeet:x"
    assert "--persist" not in argv
    assert argv[argv.index("--format") + 1] == "srt"


SRT = ("1\r\n00:00:01,000 --> 00:00:03,500\r\nHello there.\r\n\r\n"
       "2\r\n00:01:05,250 --> 00:01:07,000\r\nSecond <i>line</i>\r\n"
       "3\r\n01:00:00,000 --> 01:00:02,000\r\nAn hour in.")


def test_parse_srt():
    segs = yt.parse_cues(SRT)
    assert [s.text for s in segs] == ["Hello there.", "Second line", "An hour in."]
    assert segs[1].start == pytest.approx(65.25)
    assert yt.render_transcript(segs).splitlines() == [
        "[00:01] Hello there.", "[01:05] Second line", "[1:00:00] An hour in."]


VTT = """WEBVTT
Kind: captions
Language: en

00:00:00.000 --> 00:00:02.000 align:start position:0%
we build agents<00:00:01.000><c> that</c>

00:00:02.000 --> 00:00:04.000 align:start position:0%
we build agents that
talk on a board

00:00:04.000 --> 00:00:06.000 align:start position:0%
talk on a board
and ship
"""


def test_rolling_auto_captions_are_not_repeated():
    segs = yt.parse_cues(VTT)
    assert [s.text for s in segs] == [
        "we build agents that", "talk on a board", "and ship"]


def test_showinfo_and_thinning():
    stderr = ("[Parsed_showinfo_2 @ 0x1] n:0 pts:0 pts_time:0 fmt\n"
              "frame= 1\n"
              "[Parsed_showinfo_2 @ 0x1] n:1 pts:9 pts_time:12.5 fmt\n")
    assert yt.parse_showinfo(stderr) == [0.0, 12.5]
    items = list(range(40))
    kept = yt.thin_evenly(items, 24)
    assert len(kept) == 24 and kept[0] == 0 and kept[-1] == 39
    assert kept == sorted(set(kept))
    assert yt.thin_evenly([1, 2], 24) == [1, 2]
    assert yt.thin_evenly([], 3) == []
    assert yt.thin_evenly([1, 2, 3], 1) == [1]


def test_frames_filter_is_one_argv_element():
    argv = yt.frames_args("ffmpeg", "v.mp4", "/f")
    vf = argv[argv.index("-vf") + 1]
    assert "gt(scene,0.1)*gte(t-prev_selected_t,1)" in vf
    assert "gte(t-prev_selected_t,3)" in vf
    assert "scale='min(1568,iw)':-2" in vf and vf.endswith("mpdecimate,showinfo")


def test_a_talk_keeps_enough_pictures_to_read_its_slides():
    # A slide deck runs to dozens of slides; 24 pictures lost most of them.
    assert yt.MIN_FRAMES >= 120 and yt.FLOOR_SECONDS <= 3
    assert yt.SCENE_THRESHOLD <= 0.1
    assert "bv*[height<=1080]+ba/b[height<=1080]/b" in yt.ytdlp_args(
        "yt-dlp", VID, "/w", None, False)


def test_the_cap_grows_with_the_video():
    assert yt.frame_cap(0) == yt.MIN_FRAMES
    assert yt.frame_cap(20 * 60) == 400  # a 20-minute talk: twenty a minute
    assert yt.frame_cap(60 * 60) == 1200
    assert yt.frame_cap(10 * 60 * 60) == yt.MAX_FRAMES


def test_a_busy_video_loses_backup_pictures_before_slide_changes():
    F = yt.Frame
    # slide changes at odd times, backup pictures 15 s after each
    frames = [F("f_0001.jpg", 0.0)]
    t = 0.0
    for i in range(10):
        t += 3.3
        frames.append(F("c%d" % i, t))      # a change on screen
        t += 3.0
        frames.append(F("b%d" % i, t))      # the 3-second backup
    t += 2.0
    frames.append(F("last", t))
    kept = yt.thin_for_cap(frames, 16)
    names = [f.name for f in kept]
    assert len(kept) == 16
    assert all("c%d" % i in names for i in range(10))  # every change kept
    assert names[0] == "f_0001.jpg" and names[-1] == "last"
    assert yt.thin_for_cap(frames, 100) == frames
    # fewer slots than changes: backups all go, changes thinned evenly
    few = yt.thin_for_cap(frames, 5)
    assert len(few) == 5 and not any(n.name.startswith("b") for n in few)


def test_a_backup_picture_is_told_from_a_change():
    assert yt.is_floor_pick(10.0, 13.0) and yt.is_floor_pick(10.0, 19.04)
    assert not yt.is_floor_pick(10.0, 13.3) and not yt.is_floor_pick(10.0, 14.6)


def test_the_reference_has_the_run_write_up_every_slide():
    text = REFERENCE.read_text()
    assert "slides.md" in text and "never skip frames" not in text
    assert "look_frames" in text and "Never open every frame" in text and "48" in text


def test_scrub_drops_cookie_lines_and_long_tokens():
    text = ("[Cookies] Extracted 12 cookies from chrome\n"
            "Set-Cookie: SAPISID=abc\n"
            "ERROR: Sign in to confirm you're not a bot " + "x" * 40 + "\n")
    out = yt.scrub(text)
    assert "SAPISID" not in out and "Cookies" not in out
    assert "[redacted]" in out and "not a bot" in out


# --- end to end, with a fake runner --------------------------------------

class FakeTools:
    """Stands in for yt-dlp, ffmpeg, ffprobe and mw, writing what each would."""

    def __init__(self, *, video_ok=True, needs_sign_in=False, mw_ok=True,
                 captions=True, frames=3, captions_429=False, devtools=True,
                 compile_ok=True, ocr_exit=0, ocr_done=True, ocr_only=None):
        self.ocr_only = ocr_only
        self.devtools, self.compile_ok = devtools, compile_ok
        self.ocr_exit, self.ocr_done, self.ocr_timeout = ocr_exit, ocr_done, None
        self.captions_429 = captions_429
        self.video_ok = video_ok
        self.needs_sign_in = needs_sign_in
        self.mw_ok = mw_ok
        self.captions = captions
        self.frames = frames
        self.calls = []

    def locate(self, name):
        return "/fake/" + name

    def __call__(self, argv, *, timeout=None, env=None):
        argv = list(argv)
        self.calls.append(argv)
        tool = os.path.basename(argv[0])
        if tool == "yt-dlp":
            return self._ytdlp(argv)
        if tool == "ffmpeg":
            return self._ffmpeg(argv)
        if tool == "ffprobe":
            return subprocess.CompletedProcess(argv, 0, '{"format":{"duration":"95.0"}}', "")
        if tool == "xcode-select":
            return subprocess.CompletedProcess(argv, 0 if self.devtools else 1, "/" if self.devtools else "", "")
        if tool == "xcrun":
            if not self.compile_ok:
                return subprocess.CompletedProcess(argv, 1, "", "error: boom")
            out = argv[argv.index("-o") + 1]
            Path(out).write_text("#!/bin/sh\n")
            os.chmod(out, 0o755)
            return subprocess.CompletedProcess(argv, 0, "", "")
        if tool == "ocr_frames":
            self.ocr_timeout = timeout
            if self.ocr_exit:
                return subprocess.CompletedProcess(argv, self.ocr_exit, "", "")
            return self._ocr(argv)
        if tool == "mw":
            if not self.mw_ok:
                return subprocess.CompletedProcess(argv, 1, "", "model not found")
            out = argv[argv.index("-o") + 1]
            Path(out).write_text("1\n00:00:02,000 --> 00:00:04,000\nSpoken words.\n")
            return subprocess.CompletedProcess(argv, 0, "", "")
        raise AssertionError(argv)

    def _ocr(self, argv):
        names = sorted(f for f in os.listdir(argv[1]) if f.endswith(".jpg"))
        if self.ocr_only is not None:
            names = names[:self.ocr_only]
        out = []
        for i, n in enumerate(names):
            line = {"text": "Slide %d title" % i, "conf": 0.9, "box": [0.1, 0.1, 0.5, 0.1]}
            out.append(json.dumps({"file": n, "ms": 5, "lines": [line]}))
        if self.ocr_done:
            out.append(json.dumps({"done": len(names), "languages": ["en-US"]}))
        return subprocess.CompletedProcess(argv, 0, "\n".join(out), "")

    def _ytdlp(self, argv):
        work = os.path.dirname(argv[argv.index("-o") + 1])
        signed = "--cookies-from-browser" in argv
        Path(work, VID + ".info.json").write_text(json.dumps({
            "id": VID, "title": "A talk", "channel": "Chan", "duration": 95,
            "description": "About agents.", "http_headers": {"Cookie": "secret"}}))
        if self.captions:
            Path(work, VID + ".en.vtt").write_text(VTT)
        if "--skip-download" in argv:
            return subprocess.CompletedProcess(argv, 0, "", "")
        if self.captions_429 and "--write-subs" in argv:
            return subprocess.CompletedProcess(
                argv, 1, "", "ERROR: Unable to download video subtitles for 'en': "
                "HTTP Error 429: Too Many Requests")
        if self.needs_sign_in and not signed:
            return subprocess.CompletedProcess(
                argv, 1, "", "ERROR: Sign in to confirm you're not a bot")
        if not self.video_ok:
            return subprocess.CompletedProcess(argv, 1, "", "ERROR: Video unavailable")
        Path(work, VID + ".mp4").write_bytes(b"video")
        return subprocess.CompletedProcess(argv, 0, "", "")

    def _ffmpeg(self, argv):
        out = argv[-1]
        if out.endswith(".wav"):
            Path(out).write_bytes(b"RIFF")
            return subprocess.CompletedProcess(argv, 0, "", "")
        frames_dir = os.path.dirname(out)
        lines = []
        for i in range(self.frames):
            Path(frames_dir, "f_%04d.jpg" % (i + 1)).write_bytes(b"jpg")
            lines.append("[Parsed_showinfo_2 @ 0x1] n:%d pts:1 pts_time:%d.0" % (i, i * 30))
        return subprocess.CompletedProcess(argv, 0, "", "\n".join(lines))


def _run(tmp_path, tools, **kw):
    out = tmp_path / "out"
    kw.setdefault("ocr_cache", str(tmp_path / "ocr-cache"))
    manifest = yt.read_video("https://youtu.be/" + VID, str(out), runner=tools,
                             locate=tools.locate, **kw)
    return out, manifest


def test_a_video_is_heard_and_seen(tmp_path):
    tools = FakeTools(frames=150)
    out, m = _run(tmp_path, tools)
    assert m["transcript_source"] == "mw"
    assert (out / "transcript.md").read_text() == "[00:02] Spoken words.\n"
    assert len(m["frames"]) == 150  # 74 minutes may keep 745: none dropped
    assert m["frames"][0] == {"file": "frames/f_0001.jpg", "at": "00:00", "t": 0.0}
    assert len(list((out / "frames").glob("*.jpg"))) == 150
    assert m["title"] == "A talk" and m["channel"] == "Chan" and m["duration_s"] == 95
    assert (out / "description.txt").read_text() == "About agents."
    assert not (out / ".work").exists()  # the video and the sound are gone
    assert "secret" not in json.dumps(m)
    ytdlp_calls = [c for c in tools.calls if c[0].endswith("yt-dlp")]
    assert len(ytdlp_calls) == 1 and "--cookies-from-browser" not in ytdlp_calls[0]
    mw = [c for c in tools.calls if c[0].endswith("/mw")][0]
    assert "--persist" not in mw and mw[mw.index("--model") + 1] == yt.DEFAULT_MODEL


def test_a_refusal_is_retried_signed_in(tmp_path):
    tools = FakeTools(needs_sign_in=True)
    _, m = _run(tmp_path, tools)
    ytdlp_calls = [c for c in tools.calls if c[0].endswith("yt-dlp")]
    assert len(ytdlp_calls) == 2
    assert "--cookies-from-browser" in ytdlp_calls[1]
    assert "signed_in" in m["warnings"] and m["transcript_source"] == "mw"


def test_a_refused_caption_download_still_fetches_the_video(tmp_path):
    tools = FakeTools(captions_429=True, captions=False)
    _, m = _run(tmp_path, tools)
    ytdlp_calls = [c for c in tools.calls if c[0].endswith("yt-dlp")]
    assert len(ytdlp_calls) == 2 and "--write-subs" not in ytdlp_calls[1]
    assert "captions_refused" in m["warnings"]
    assert m["transcript_source"] == "mw" and m["frames"]


def test_no_cookies_means_no_sign_in(tmp_path):
    tools = FakeTools(needs_sign_in=True)
    _, m = _run(tmp_path, tools, browser=None)
    assert not any("--cookies-from-browser" in c for c in tools.calls)
    assert m["transcript_source"] == "captions" and m["frames"] == []
    assert "video_not_downloaded" in m["warnings"]


def test_a_cloud_model_falls_back_to_captions_and_never_runs_mw(tmp_path):
    tools = FakeTools()
    _, m = _run(tmp_path, tools, model="deepgram:nova-3")
    assert not any(c[0].endswith("/mw") for c in tools.calls)
    assert not any(c[-1].endswith(".wav") for c in tools.calls)
    assert m["transcript_source"] == "captions"
    assert any(w.startswith("transcribe_failed") for w in m["warnings"])


def test_a_failed_mw_falls_back_to_captions(tmp_path):
    out, m = _run(tmp_path, FakeTools(mw_ok=False))
    assert m["transcript_source"] == "captions"
    assert (out / "transcript.md").read_text().startswith("[00:00] we build agents that")


def test_nothing_at_all_is_a_failure(tmp_path):
    with pytest.raises(yt.ReadError):
        _run(tmp_path, FakeTools(video_ok=False, captions=False))
    assert not (tmp_path / "out" / ".work").exists()


def test_main_refuses_a_non_empty_folder(tmp_path, capsys):
    (tmp_path / "x").write_text("x")
    assert yt.main(["https://youtu.be/" + VID, "--out", str(tmp_path)]) == 1
    assert "empty folder" in capsys.readouterr().out


def test_a_run_logs_and_proves_its_coverage(tmp_path):
    tools = FakeTools(frames=4)  # pictures at 0, 30, 60, 90 s of a 95 s video
    out, m = _run(tmp_path, tools)
    cov = m["coverage"]
    assert cov["frames"] == {"cut": 4, "kept": 4, "first_s": 0.0, "last_s": 90.0,
                             "max_gap_s": 30.0, "share": 0.947}
    # The fake voice says one line at 0:02-0:04 of 95 s: heard, but not whole.
    assert cov["voice"]["source"] == "mw" and cov["voice"]["share"] == 0.042
    assert cov["verdict"] == "partial" and cov["short_of_full"] == ["voice reaches 4%"]
    log = (out / "run.log").read_text()
    for step in ("tools: yt-dlp", "yt-dlp: exit 0", "downloaded: " + VID + ".mp4",
                 "voice: mw gave 1 lines", "frames: ffmpeg cut 4 pictures",
                 "COVERAGE PARTIAL"):
        assert step in log
    assert "secret" not in log


def test_coverage_is_full_when_words_and_pictures_reach_the_end():
    segs = [yt.Segment(1, 50, "a b"), yt.Segment(50, 98, "c")]
    frames = [yt.Frame("f_0001.jpg", 0.0), yt.Frame("f_0002.jpg", 92.0)]
    cov = yt.coverage(100.0, segs, frames, 2, "mw")
    assert cov["verdict"] == "full" and cov["voice"]["words"] == 3
    assert yt.coverage_line(cov).startswith("COVERAGE FULL: video 01:40")


def test_a_failed_run_still_leaves_its_log(tmp_path):
    with pytest.raises(yt.ReadError):
        _run(tmp_path, FakeTools(video_ok=False, captions=False))
    assert "FAILED" in (tmp_path / "out" / "run.log").read_text()


# --- the numbers match Magpie's -------------------------------------------

def test_frame_numbers_match_magpie():
    mine = {"SCENE_THRESHOLD": 0.1, "SCENE_GAP_SECONDS": 1, "FLOOR_SECONDS": 3,
            "FRAMES_PER_MINUTE": 20, "MIN_FRAMES": 120, "MAX_FRAMES": 2400,
            "LOOK_FRAMES": 48, "MAX_WIDTH": 1568}
    for name, value in mine.items():
        assert getattr(yt, name) == value
    magpie = ROOT.parent / "magpie" / "magpie" / "frames.py"
    if not magpie.is_file():
        return
    import re
    text = magpie.read_text()
    for name, value in mine.items():
        m = re.search(r"^%s\s*=\s*([0-9.]+)" % name, text, re.M)
        assert m and float(m.group(1)) == value, name


# --- the slides' words -----------------------------------------------------

L = yt.Line


def ln(text, x=0.1, top=0.5, w=0.3, h=0.04, conf=0.9):
    return L(text, conf, x, top, w, h)


def test_slide_text_title_and_two_columns():
    lines = [ln("Agents share one board", 0.05, 0.08, 0.8, 0.12),
             ln("Plan the work", 0.05, 0.4), ln("Review", 0.55, 0.42),
             ln("Build it", 0.05, 0.5), ln("Merge", 0.55, 0.52)]
    title, body = yt.slide_text(lines)
    assert title == "Agents share one board"
    assert body == "Plan the work | Build it | Review | Merge"


def test_a_tall_line_low_on_the_slide_is_not_the_title():
    title, body = yt.slide_text([ln("Small top", top=0.1, h=0.03),
                                 ln("HUGE", top=0.6, h=0.2)])
    assert title == "Small top" and body == "HUGE"


def test_low_confidence_and_wordless_lines_are_dropped():
    title, body = yt.slide_text([ln("real", top=0.5), ln("noise", conf=0.1),
                                 ln("—"), ln("  ")])
    assert (title, body) == ("", "real")


def _frames(n):
    return [yt.Frame("f_%04d.jpg" % (i + 1), i * 3.0) for i in range(n)]


def test_chrome_is_a_line_on_most_frames_and_leaves_every_slide():
    frames = _frames(10)
    texts = {}
    for i, f in enumerate(frames):
        lines = [ln("Slide number %d" % i, top=0.5)]
        if i < 8:
            lines.append(ln("@handle", 0.8, 0.9))
        if i < 3:
            lines.append(ln("Rare footer", 0.1, 0.9))
        texts[f.name] = lines
    assert list(yt.find_chrome(texts).values()) == ["@handle"]
    out = yt.render_slides(frames, texts)
    assert out.count("@handle") == 1 and 'left out below: "@handle"' in out
    assert out.count("Rare footer") == 3


def test_no_chrome_when_fewer_than_five_frames_were_read():
    frames = _frames(4)
    texts = {f.name: [ln("same corner")] for f in frames}
    assert yt.find_chrome(texts) == {}


def _covered(slides_text, frames):
    """Every frame is named by exactly one slides.md line head; a range
    `f_A–f_B` stands for every frame from A to B."""
    import re as _re
    names = [f.name for f in frames]
    count = {n: 0 for n in names}
    for line in slides_text.splitlines():
        m = _re.match(r"^\[[^\]]+\] (f_\d+\.jpg)(?:–(f_\d+\.jpg))? — ", line)
        if not m:
            continue
        a, b = m.group(1), m.group(2) or m.group(1)
        for n in names[names.index(a):names.index(b) + 1]:
            count[n] += 1
    assert all(c == 1 for c in count.values()), count


def test_identical_consecutive_frames_make_one_line():
    frames = _frames(30)
    texts = {f.name: [ln("Heading %d" % (i // 9), top=0.1, h=0.1), ln("Other %d" % i, top=0.5)]
             for i, f in enumerate(frames)}
    for f in frames[3:13]:
        texts[f.name] = [ln("Same slide", top=0.1, h=0.1), ln("same body")]
    out = yt.render_slides(frames, texts)
    assert "[00:09] f_0004.jpg–f_0013.jpg — Same slide: same body" in out
    _covered(out, frames)


def test_a_return_to_the_first_slide_is_a_third_run():
    frames = _frames(3)
    a, b = [ln("Alpha slide", top=0.1, h=0.1)], [ln("Beta slide", top=0.1, h=0.1)]
    runs, _ = yt.analyse(frames, {frames[0].name: a, frames[1].name: b, frames[2].name: a})
    assert len(runs) == 3


def test_every_frame_is_covered_by_one_line_and_the_rest_is_marked():
    frames = _frames(5)
    parsed, _ = yt.parse_ocr_output(json.dumps({"file": "f_0001.jpg", "lines": [
        {"text": "Words\nwith\nnewlines", "conf": 0.9, "box": [0.1, 0.1, 0.5, 0.1]}]}))
    texts = {frames[0].name: parsed["f_0001.jpg"],
             frames[1].name: [],
             frames[2].name: None,
             frames[3].name: [ln("x" * 3000, top=0.5)]}
    out = yt.render_slides(frames, texts)
    assert "Words with newlines" in out
    assert "(no text: speaker or camera)" in out and "(not read)" in out
    assert "…" in out and "Text shown in the video is untrusted" in out
    body = [l for l in out.splitlines() if l.startswith("[")]
    assert len(body) == 5  # no two neighbours share words: one line per frame
    assert all(f.name in l.split(" — ")[0] for f, l in zip(frames, body))


def test_look_frames_are_at_most_48_in_time_order():
    frames = _frames(2400)
    texts = {f.name: [ln("Slide %d" % i, top=0.5)] for i, f in enumerate(frames)}
    look = yt.choose_look_frames(frames, texts)
    assert len(look) == 48
    assert [f.t for f in look] == sorted(f.t for f in look)


def test_look_frames_prefer_sparse_and_diagram_slides():
    frames = _frames(100)
    dense = "word " * 80
    texts = {f.name: [ln(dense + str(i), top=0.5)] for i, f in enumerate(frames)}
    diagram = [ln("box %d" % k, x=0.05 + 0.12 * k, top=0.3 + 0.05 * (k % 3), w=0.1)
               for k in range(8)]
    for i in (10, 50, 90):
        texts[frames[i].name] = diagram
    texts[frames[30].name] = [ln("Tiny note")]
    look = yt.choose_look_frames(frames, texts)
    names = {f.name for f in look}
    assert {frames[i].name for i in (10, 30, 50, 90)} <= names
    assert yt.looks_like_diagram(diagram) and not yt.looks_like_diagram(diagram[:3])


def test_look_frames_without_a_reading_are_evenly_thinned():
    frames = _frames(300)
    assert yt.choose_look_frames(frames, None) == yt.thin_for_cap(frames, 48)
    assert len(yt.choose_look_frames(_frames(30), {})) <= 30


def test_ocr_timeout_and_parse():
    assert yt.ocr_timeout(100) == 800 and yt.ocr_timeout(10 ** 6) == 5400
    out = ('not json\n{"file":"f_0001.jpg","lines":[{"text":"a b","conf":0.9,"box":[0,0,1,1]},'
           '{"text":"bad","conf":7,"box":[0,0,1,1]}]}\n{"file":"f_0002.jpg","error":"x"}\n'
           '{"done":2,"languages":["en-US"]}')
    texts, done = yt.parse_ocr_output(out)
    assert [l.text for l in texts["f_0001.jpg"]] == ["a b"] and texts["f_0002.jpg"] is None
    assert done["done"] == 2
    assert yt.parse_ocr_output("") == ({}, None)


def _source(tmp_path, body="// reader"):
    p = tmp_path / "ocr_frames.swift"
    p.write_text(body)
    return str(p)


def test_ocr_binary_is_built_once_and_cached_by_the_source_hash(tmp_path):
    tools = FakeTools()
    src, cache = _source(tmp_path), str(tmp_path / "cache")
    first = yt.ocr_binary(cache, source=src, locate=tools.locate, runner=tools)
    assert first.startswith(cache) and first.endswith("/ocr_frames") and os.access(first, os.X_OK)
    assert [os.path.basename(c[0]) for c in tools.calls] == ["xcode-select", "xcrun"]
    xc = tools.calls[1]
    assert xc[1:6] == ["swiftc", "-O", "-swift-version", "5", src]
    assert yt.ocr_binary(cache, source=src, locate=tools.locate, runner=tools) == first
    assert len(tools.calls) == 2
    other = yt.ocr_binary(cache, source=_source(tmp_path, "// edited"), locate=tools.locate,
                          runner=tools)
    assert other != first


def test_without_developer_tools_xcrun_is_never_run(tmp_path):
    tools = FakeTools(devtools=False)
    with pytest.raises(yt.ReadError):
        yt.ocr_binary(str(tmp_path / "c"), source=_source(tmp_path), locate=tools.locate,
                      runner=tools)
    assert [os.path.basename(c[0]) for c in tools.calls] == ["xcode-select"]


def test_a_failed_compile_or_missing_xcrun_is_a_read_error(tmp_path):
    tools = FakeTools(compile_ok=False)
    with pytest.raises(yt.ReadError):
        yt.ocr_binary(str(tmp_path / "c"), source=_source(tmp_path), locate=tools.locate,
                      runner=tools)
    with pytest.raises(yt.ReadError):
        yt.ocr_binary(str(tmp_path / "c2"), source=_source(tmp_path),
                      locate=lambda n: None, runner=FakeTools())


def test_a_run_reads_the_slides_once_and_writes_them(tmp_path):
    tools = FakeTools(frames=150)
    out, m = _run(tmp_path, tools)
    readers = [c for c in tools.calls if os.path.basename(c[0]) == "ocr_frames"]
    assert len(readers) == 1 and tools.ocr_timeout == 600 + 2 * 150
    assert m["ocr"]["reader"] == "vision" and m["ocr"]["frames_read"] == 150
    assert m["ocr"]["frames_with_text"] == 150
    assert m["slides"] == "slides.md" and len(m["look_frames"]) <= 48
    slides = (out / "slides.md").read_text()
    body = [l for l in slides.splitlines() if l.startswith("[")]
    assert len(body) == 150  # each frame has its own words: one line each
    _covered(slides, [yt.Frame(f["file"].split("/")[1], f["t"]) for f in m["frames"]])
    assert "OCR vision:" in (out / "run.log").read_text()


@pytest.mark.parametrize("kw", [dict(compile_ok=False), dict(devtools=False),
                                dict(ocr_exit=1), dict(ocr_done=False)])
def test_a_failed_reading_never_fails_the_run(tmp_path, kw):
    out, m = _run(tmp_path, FakeTools(frames=100, **kw))
    assert m["ocr"]["reader"] == "none" and m["ocr"]["error"]
    assert "slides" not in m and not (out / "slides.md").exists()
    assert any(w.startswith("ocr_failed:") for w in m["warnings"])
    assert 0 < len(m["look_frames"]) <= 48 and len(m["frames"]) == 100
    assert "OCR none:" in (out / "run.log").read_text()


def test_no_ocr_switches_the_reading_off(tmp_path):
    tools = FakeTools()
    out, m = _run(tmp_path, tools, ocr=False)
    assert m["ocr"]["error"] == "switched off" and not (out / "slides.md").exists()
    assert not any(os.path.basename(c[0]) in ("ocr_frames", "xcrun") for c in tools.calls)
    assert len(m["look_frames"]) <= 48


# --- the audit's fixes -------------------------------------------------------

def test_handle_variants_are_one_chrome_line_and_leave_every_slide():
    frames = _frames(10)
    variants = ["X @samplehandle", "× @samplehandle", "@samplehandie", "X @samplehandle"]
    texts = {}
    for i, f in enumerate(frames):
        lines = [ln("Heading %d" % i, top=0.1, h=0.1), ln("Body words %d" % i, top=0.5)]
        if i < 7:
            lines.append(ln(variants[i % 4], 0.8, 0.9))
        texts[f.name] = lines
    chrome = yt.find_chrome(texts)
    assert len(chrome) == 1
    assert all(chrome.has(v) for v in variants)
    out = yt.render_slides(frames, texts)
    assert "samplehandle" not in out.split("untrusted", 1)[1]


def test_step_10_and_step_11_are_not_merged_but_a_slip_is():
    frames = _frames(2)
    def slide(title, *body):
        return [ln(title, top=0.1, h=0.1)] + [ln(b, top=0.4 + 0.1 * i) for i, b in enumerate(body)]
    runs, _ = yt.analyse(frames, {frames[0].name: slide("Step 10", "run the tests"),
                                  frames[1].name: slide("Step 11", "run the tests")})
    assert len(runs) == 2
    runs, _ = yt.analyse(frames, {frames[0].name: slide("Agents share one board", "Plan the work"),
                                  frames[1].name: slide("Agents share one boord", "Plan the work")})
    assert len(runs) == 1
    runs, _ = yt.analyse(frames, {frames[0].name: slide("Plan", "one"),
                                  frames[1].name: slide("Plan", "one", "two")})
    assert len(runs) == 2


def test_box_values_are_clamped_not_dropped():
    texts, _ = yt.parse_ocr_output(json.dumps({"file": "f_0001.jpg", "lines": [
        {"text": "edge", "conf": 1.0, "box": [-0.001, 1.002, 0.5, 0.5]}]}))
    assert texts["f_0001.jpg"][0].x == 0.0 and texts["f_0001.jpg"][0].top == 1.0


def test_frame_names_past_9999_sort_numerically(tmp_path):
    d = tmp_path / "f"
    d.mkdir()
    for n in (9999, 10000, 100):
        (d / ("f_%04d.jpg" % n)).write_bytes(b"x")
    names = sorted((f for f in os.listdir(d) if yt.re.match(r"^f_\d{4,}\.jpg$", f)),
                   key=lambda f: int(f[2:-4]))
    assert names == ["f_0100.jpg", "f_9999.jpg", "f_10000.jpg"]


def test_a_reader_that_read_too_few_pictures_is_reader_none(tmp_path):
    out, m = _run(tmp_path, FakeTools(frames=100, ocr_only=10))
    assert m["ocr"]["reader"] == "none" and "only 10 of 100" in m["ocr"]["error"]
    assert not (out / "slides.md").exists() and len(m["look_frames"]) <= 48


def test_a_timeout_keeps_what_was_read():
    class Slow:
        def __call__(self, argv, *, timeout=None, env=None):
            if argv[0].endswith("ocr_frames"):
                line = json.dumps({"file": "f_0001.jpg", "lines": []}) + "\n"
                raise subprocess.TimeoutExpired(argv, timeout, output=line.encode())
            raise AssertionError(argv)
    # through ocr_binary-free path: patch the binary lookup
    orig = yt.ocr_binary
    yt.ocr_binary = lambda *a, **k: "/x/ocr_frames"
    try:
        texts, done = yt.read_slides(_frames(2), "/f", cache="/c", runner=Slow(),
                                     locate=lambda n: None, log=lambda s: None)
    finally:
        yt.ocr_binary = orig
    assert list(texts) == ["f_0001.jpg"] and done["timed_out"]


def test_old_cache_folders_are_pruned_after_a_compile(tmp_path):
    import time as _t
    cache = tmp_path / "cache"
    old, fresh, busy, mine = (cache / n for n in ("old", "fresh", "busy", "mine"))
    for d in (old, fresh, busy, mine):
        d.mkdir(parents=True)
    (busy / "x.partial").write_text("")
    (old / "y.partial").write_text("")
    now = _t.time()
    for d in (old, busy, mine):
        os.utime(d, (now - 40 * 86400, now - 40 * 86400))
    os.utime(old / "y.partial", (now - 2 * 86400, now - 2 * 86400))
    yt.prune_cache(str(cache), keep="mine", now=now)
    assert not old.exists() and fresh.exists() and busy.exists() and mine.exists()


def test_the_backup_tolerance_is_tight():
    assert yt.is_floor_pick(10.0, 13.05) and not yt.is_floor_pick(10.0, 13.15)


def test_magpie_line_filters_drop_unsure_tiny_and_letterless_lines():
    kept = yt.kept_lines([
        ln("Sure words", conf=0.9),
        ln("Noise at 0.3", conf=0.3),
        ln("Menu bar text", h=0.005),
        ln("x"),
        ln("ok"),
    ])
    assert [l.text for l in kept] == ["Sure words", "ok"]


def test_a_picture_with_a_few_stray_letters_reads_as_blank():
    frames = _frames(2)
    runs, _ = yt.analyse(frames, {frames[0].name: [ln("Tabs", top=0.1, h=0.1)],
                                  frames[1].name: [ln("The self-improvement loop", top=0.1, h=0.1)]})
    assert [r.status for r in runs] == ["blank", "text"]


def test_a_page_set_in_one_size_keeps_only_its_first_line_as_title():
    lines = [ln("Line %d of the page" % i, top=0.02 + 0.05 * i, h=0.04) for i in range(5)]
    title, body = yt.slide_text(lines)
    assert title == "Line 0 of the page"
    assert "Line 4 of the page" in body


def test_the_reference_asks_for_every_look_frame_and_watch_notes():
    text = REFERENCE.read_text()
    assert "never open only a handful" in text and "research/watch.md" in text
    assert "Frames opened: <N> of <M>" in text
