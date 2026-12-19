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
    assert "youtube_read.py" in fields["prompt"]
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
    assert "every frame" in text.lower()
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
    assert "gte(t-prev_selected_t,15)" in vf
    assert "scale='min(1568,iw)':-2" in vf and vf.endswith("mpdecimate,showinfo")


def test_a_talk_keeps_enough_pictures_to_read_its_slides():
    # A slide deck runs to dozens of slides; 24 pictures lost most of them.
    assert yt.MIN_FRAMES >= 120 and yt.FLOOR_SECONDS <= 15
    assert yt.SCENE_THRESHOLD <= 0.1
    assert "bv*[height<=1080]+ba/b[height<=1080]/b" in yt.ytdlp_args(
        "yt-dlp", VID, "/w", None, False)


def test_the_cap_grows_with_the_video():
    assert yt.frame_cap(0) == yt.MIN_FRAMES
    assert yt.frame_cap(20 * 60) == 200  # a 20-minute talk: ten a minute
    assert yt.frame_cap(23 * 60 + 1) == 231
    assert yt.frame_cap(60 * 60) == 600
    assert yt.frame_cap(10 * 60 * 60) == yt.MAX_FRAMES


def test_a_busy_video_loses_backup_pictures_before_slide_changes():
    F = yt.Frame
    # slide changes at odd times, backup pictures 15 s after each
    frames = [F("f_0001.jpg", 0.0)]
    t = 0.0
    for i in range(10):
        t += 3.3
        frames.append(F("c%d" % i, t))      # a change on screen
        t += 15.0
        frames.append(F("b%d" % i, t))      # the 15-second backup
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
    assert yt.is_floor_pick(10.0, 25.0) and yt.is_floor_pick(10.0, 40.04)
    assert not yt.is_floor_pick(10.0, 13.3) and not yt.is_floor_pick(10.0, 31.0)


def test_the_reference_has_the_run_write_up_every_slide():
    text = REFERENCE.read_text()
    assert "slides.md" in text and "never skip frames" in text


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
                 captions=True, frames=3, captions_429=False):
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
        if tool == "mw":
            if not self.mw_ok:
                return subprocess.CompletedProcess(argv, 1, "", "model not found")
            out = argv[argv.index("-o") + 1]
            Path(out).write_text("1\n00:00:02,000 --> 00:00:04,000\nSpoken words.\n")
            return subprocess.CompletedProcess(argv, 0, "", "")
        raise AssertionError(argv)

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
