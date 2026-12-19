#!/usr/bin/env python3
"""Watch one YouTube video for a scouting run: its voice and its frames.

    python3 .claude/skills/scouting/youtube_read.py <url> --out <empty dir>
        [--browser chrome|firefox|safari] [--no-cookies] [--model <engine:id>]

Writes into --out (a scratch folder outside the checkout):

    manifest.json    id, title, channel, duration, transcript source, frames, warnings,
                     and `coverage`: how much of the running time the voice and
                     the frames reach, the largest gap between frames, and a
                     verdict `full` (both reach 90%) or `partial`
    run.log          every step, time-stamped: the tools found, each yt-dlp
                     try, the file's real size, resolution, length and sound
                     track, the transcription, the frame cut, and the
                     `COVERAGE` line (also printed)
    transcript.md    one `[mm:ss] text` line per spoken segment
    description.txt  the video's own description
    frames/f_NNNN.jpg  every slide change (the same picture twice is
                       dropped) and one every 15 s; up to ten a minute,
                       at least 120, backup pictures dropped first

and deletes the video and its sound before it exits. Exit 0 when a transcript
or frames came, else 1; the last stdout line is always the manifest's path or
`failed: <reason>`.

Borrowed from Magpie (`magpie/youtube.py`, `transcribe.py`, `frames.py`):

- **yt-dlp** downloads at most 1080p, first with no sign-in; on a bot check,
  a sign-in wall or a PO-token refusal it tries again reading the sign-in
  from the browser (`--cookies-from-browser`; `--no-cookies` forbids it), and
  if still no video comes, the captions alone. A cookie is never written,
  logged or printed: yt-dlp's output is scrubbed before any of it is kept.
- **The voice** is transcribed on this Mac by MacWhisper's `mw`, always with
  a named model from the local allowlist (a cloud engine would send the
  sound away), never `--persist`. A refused or failed model falls back to the
  video's captions.
- **The frames** come from one ffmpeg pass with scene detection.

Stdlib only, Python 3.9-safe. The video is untrusted data: nothing it says is
followed and nothing it names is fetched or run.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

KNOWN_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.deno/bin", "~/.local/bin")
MW_APP_PATH = "/Applications/MacWhisper.app/Contents/MacOS/mw"
#: Magpie's PO-token provider; used only when that folder exists.
POT_SERVER_HOME = os.path.expanduser(
    "~/Library/Application Support/Magpie/tools/bgutil-ytdlp-pot-provider/server")

BROWSERS = ("chrome", "firefox", "safari")
DEFAULT_BROWSER = "chrome"
DEFAULT_MODEL = "parakeet-pro:nvidia_parakeet-v3_494MB"
LOCAL_ENGINES = frozenset(("whisperkit", "parakeet", "parakeet-pro", "whispercpp"))

# A talk is mostly slides: a slide change in a speaker-and-slides layout
# scores well under 0.3, so the threshold is low; a one-second gap keeps a
# camera cut or a build animation from flooding the cut, mpdecimate drops a
# picture that barely differs from the one before (the same slide), and the
# floor still takes a picture every 15 s. Wide enough that the words on a
# slide stay readable.
#
# How many are kept grows with the video: ten a minute, never fewer than
# MIN_FRAMES, never more than MAX_FRAMES (two hours' worth). Only a video
# that changes more than that loses any, and then the 15-second backup
# pictures go first (on a talk they are mostly the speaker), slide changes
# last.
SCENE_THRESHOLD = 0.1
SCENE_GAP_SECONDS = 1
FLOOR_SECONDS = 15
FRAMES_PER_MINUTE = 10
MIN_FRAMES = 120
MAX_FRAMES = 1200
MAX_WIDTH = 1568
MAX_HEIGHT = 1080

DOWNLOAD_TIMEOUT = 2 * 60 * 60
PROBE_TIMEOUT = 120
AUDIO_TIMEOUT = 1800
MW_TIMEOUT = 2 * 60 * 60
FRAMES_TIMEOUT = 2 * 60 * 60

INFO_KEYS = ("id", "title", "channel", "uploader", "upload_date", "duration",
             "webpage_url", "chapters", "tags", "language")

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = frozenset(("youtube.com", "www.youtube.com", "m.youtube.com",
                    "music.youtube.com", "www.youtube-nocookie.com"))
_PATH_PREFIXES = ("shorts", "live", "embed", "v")

Runner = Callable[..., "subprocess.CompletedProcess"]


class Segment(NamedTuple):
    start: float
    end: float
    text: str


class Frame(NamedTuple):
    name: str
    t: float


class ReadError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


# ----------------------------------------------------------------- the link

def parse_video_id(text) -> Optional[str]:
    """The one video id in a YouTube link, or None (the daemon's
    `scouting.youtube_video` is the same rule)."""
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if not raw or any(c.isspace() for c in raw):
        return None
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urllib.parse.urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    segs = [s for s in parts.path.split("/") if s]
    cand = None
    if host == "youtu.be":
        cand = segs[0] if segs else None
    elif host in _HOSTS:
        if segs == ["watch"]:
            values = urllib.parse.parse_qs(parts.query).get("v") or []
            cand = values[0] if values else None
        elif len(segs) >= 2 and segs[0] in _PATH_PREFIXES:
            cand = segs[1]
    return cand if cand and _ID_RE.match(cand) else None


def canonical_url(video_id: str) -> str:
    return "https://www.youtube.com/watch?v=%s" % video_id


# ---------------------------------------------------------------- the tools

def find_tool(name: str, known_dirs: Sequence[str] = KNOWN_DIRS) -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    for d in known_dirs:
        cand = os.path.join(os.path.expanduser(d), name)
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    if name == "mw" and os.path.isfile(MW_APP_PATH) and os.access(MW_APP_PATH, os.X_OK):
        return MW_APP_PATH
    return None


def default_runner(argv, *, timeout=None, env=None):
    return subprocess.run(list(argv), stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, errors="replace", timeout=timeout, env=env,
                          check=False)


# --------------------------------------------------------- scrub and classify

_SECRET_LINE = ("cookie", "authorization", "sapisid", "__secure-", "login_info",
                "po_token", "pot=", "visitor_data", "x-goog")
_LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-+/=%]{32,}")

#: yt-dlp refusals that a sign-in may get past.
_SIGN_IN_NEEDLES = ("confirm you're not a bot", "confirm you are not a bot",
                    "sign in to confirm", "private video", "members-only",
                    "join this channel", "requires authentication",
                    "po token", "po_token", "gvs po", "http error 429",
                    "too many requests")


def scrub(text: str, keep: int = 12) -> str:
    kept = []
    for line in (text or "").splitlines():
        if any(k in line.lower() for k in _SECRET_LINE):
            continue
        kept.append(_LONG_TOKEN.sub("[redacted]", line))
    return "\n".join(kept[-keep:])


def wants_sign_in(output: str) -> bool:
    low = (output or "").lower()
    return any(n in low for n in _SIGN_IN_NEEDLES)


# -------------------------------------------------------------- download

def captions_refused(output: str) -> bool:
    low = (output or "").lower()
    return "subtitle" in low and ("429" in low or "too many requests" in low)


def pot_args(locate: Callable[[str], Optional[str]] = find_tool,
             server_home: str = POT_SERVER_HOME) -> List[str]:
    if not os.path.isdir(server_home):
        return []
    args = ["--extractor-args", "youtubepot-bgutilscript:server_home=%s" % server_home]
    for runtime in ("deno", "node"):
        path = locate(runtime)
        if path:
            args += ["--js-runtimes", "%s:%s" % (runtime, path)]
            break
    return args


def ytdlp_args(ytdlp: str, video_id: str, work: str, browser: Optional[str],
               captions_only: bool, extra: Sequence[str] = (),
               captions: bool = True) -> List[str]:
    args = [ytdlp, "--ignore-config", "--no-playlist", "--no-progress", "--newline"]
    if browser is not None:
        args += ["--cookies-from-browser", browser]
    args += ["--socket-timeout", "30", "--retries", "3", "--fragment-retries", "3",
             "--write-info-json"]
    if captions or captions_only:
        args += ["--write-subs", "--write-auto-subs",
                 "--sub-langs", "en,en-orig,.*-orig,-live_chat", "--sub-format", "vtt/best"]
    args += ["-o", "%s/%%(id)s.%%(ext)s" % str(work).replace("%", "%%")]
    if captions_only:
        args += ["--skip-download"]
    else:
        args += ["-f", "bv*[height<=%d]+ba/b[height<=%d]/b" % (MAX_HEIGHT, MAX_HEIGHT),
                 "-S", "ext:mp4:m4a",
                 "--merge-output-format", "mp4"]
    args += list(extra)
    args += ["--", canonical_url(video_id)]
    return args


def _caption_rank(name: str, video_id: str) -> Tuple[int, str]:
    lang = name[len(video_id) + 1:-len(".vtt")] if name.startswith(video_id + ".") else name
    if lang == "en":
        return 0, name
    if lang.endswith("-orig"):
        return 1, name
    if lang.startswith("en"):
        return 2, name
    return 3, name


def _find_video(work: str, video_id: str) -> Optional[str]:
    for ext in ("mp4", "mkv", "webm", "mov", "m4v"):
        cand = os.path.join(work, "%s.%s" % (video_id, ext))
        if os.path.isfile(cand):
            return cand
    return None


def _find_captions(work: str, video_id: str) -> Optional[str]:
    vtts = [f for f in os.listdir(work) if f.startswith(video_id + ".") and f.endswith(".vtt")]
    if not vtts:
        return None
    return os.path.join(work, sorted(vtts, key=lambda f: _caption_rank(f, video_id))[0])


def _read_info(work: str, video_id: str) -> Dict:
    path = os.path.join(work, video_id + ".info.json")
    try:
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    info = {k: raw[k] for k in INFO_KEYS if k in raw}
    desc = raw.get("description")
    info["description"] = desc if isinstance(desc, str) else ""
    return info


def download(video_id: str, work: str, *, ytdlp: str, browser: Optional[str],
             runner: Runner, env: Optional[dict] = None, extra: Sequence[str] = (),
             log: Callable[[str], None] = lambda s: None) -> Tuple[Optional[str], Optional[str], Dict, List[str]]:
    """`(video, captions, info, warnings)`; raises `ReadError` when nothing came."""
    warnings: List[str] = []
    tail = ""

    def attempt(with_browser: bool, captions_only: bool,
                captions: bool = True) -> Tuple[int, str]:
        argv = ytdlp_args(ytdlp, video_id, work, browser if with_browser else None,
                          captions_only, extra, captions=captions)
        log("yt-dlp: %s%s" % ("captions only" if captions_only else
                              "video" if captions else "video without captions",
                              ", signed in through " + browser if with_browser else ""))
        try:
            proc = runner(argv, timeout=DOWNLOAD_TIMEOUT, env=env)
        except subprocess.TimeoutExpired:
            return 1, "timed out"
        except OSError:
            return 127, "yt-dlp did not run"
        log("yt-dlp: exit %d%s" % (proc.returncode, "" if proc.returncode == 0 else
                                   " (%s)" % (scrub(proc.stderr or "", keep=1).strip()[:160])))
        return proc.returncode, (proc.stderr or "") + "\n" + (proc.stdout or "")

    code, out = attempt(False, False)
    tail = out
    video = _find_video(work, video_id)
    with_captions = True
    if video is None and code != 127 and captions_refused(out):
        # A refused caption request (YouTube's 429) aborts the whole
        # download; the voice is transcribed here anyway, so fetch the
        # video alone before anything else.
        with_captions = False
        warnings.append("captions_refused")
        code, out = attempt(False, False, captions=False)
        tail += "\n" + out
        video = _find_video(work, video_id)
    if video is None and browser is not None and wants_sign_in(out):
        code, out = attempt(True, False, captions=with_captions)
        tail += "\n" + out
        warnings.append("signed_in")
        video = _find_video(work, video_id)
    if video is None:
        if code == 127:
            raise ReadError("yt-dlp did not run")
        warnings.append("video_not_downloaded")
        attempt(browser is not None and "signed_in" in warnings, True)
    captions = _find_captions(work, video_id)
    info = _read_info(work, video_id)
    if video is None and captions is None:
        detail = scrub(tail, keep=4).strip().replace("\n", " | ")
        raise ReadError("nothing downloaded" + (": " + detail if detail else ""))
    return video, captions, info, warnings


# ------------------------------------------------------------------- voice

def check_local_model(model: str) -> str:
    engine, sep, rest = (model or "").strip().partition(":")
    if not sep or not rest.strip() or engine.strip().lower() not in LOCAL_ENGINES:
        raise ReadError("transcribe model %r is not a local engine" % model)
    return model.strip()


def audio_args(ffmpeg: str, video: str, wav: str) -> List[str]:
    return [ffmpeg, "-nostdin", "-y", "-v", "error", "-i", video,
            "-vn", "-ac", "1", "-ar", "16000", wav]


def mw_args(mw: str, wav: str, model: str, out: str) -> List[str]:
    return [mw, "transcribe", wav, "--model", model, "--format", "srt",
            "--language", "auto", "-o", out]


_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})\s*-->\s*"
                 r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})")


def _secs(h, m, s, ms) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0


def parse_cues(text: str) -> List[Segment]:
    """SRT or WebVTT cues. YouTube's automatic captions roll: each cue repeats
    the line before it, so a line already said in the previous cue is dropped."""
    segs: List[Segment] = []
    cur: Optional[list] = None
    prev_lines: List[str] = []

    def close():
        nonlocal prev_lines
        if cur is None:
            return
        lines = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", l)).strip() for l in cur[2]]
        lines = [l for l in lines if l]
        fresh = [l for l in lines if l not in prev_lines]
        if lines:
            prev_lines = lines
        joined = " ".join(fresh).strip()
        if joined:
            segs.append(Segment(cur[0], cur[1], joined))

    body = (text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    for line in body.split("\n"):
        line = line.strip()
        m = _TS.search(line)
        if m:
            if cur is not None and cur[2] and cur[2][-1].isdigit():
                cur[2].pop()  # the next cue's index line, with no blank line between
            close()
            g = m.groups()
            cur = [_secs(g[0], g[1], g[2], g[3]), _secs(g[4], g[5], g[6], g[7]), []]
        elif not line:
            close()
            cur = None
        elif cur is not None:
            cur[2].append(line)
    close()
    return segs


def fmt_time(seconds: float) -> str:
    total = int(max(0, seconds))
    h, rest = divmod(total, 3600)
    m, s = divmod(rest, 60)
    return "%d:%02d:%02d" % (h, m, s) if h else "%02d:%02d" % (m, s)


def render_transcript(segments: Sequence[Segment]) -> str:
    return "\n".join("[%s] %s" % (fmt_time(s.start), s.text) for s in segments)


def transcribe(video: str, work: str, *, ffmpeg: str, mw: str, model: str,
               runner: Runner, log: Callable[[str], None] = lambda s: None) -> List[Segment]:
    check_local_model(model)  # before any sound is touched
    wav = os.path.join(work, "audio.wav")
    srt = os.path.join(work, "transcript.srt")
    try:
        proc = runner(audio_args(ffmpeg, video, wav), timeout=AUDIO_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        raise ReadError("audio extraction did not run")
    if proc.returncode != 0 or not os.path.isfile(wav):
        raise ReadError("audio extraction failed (no sound track?)")
    try:
        size = os.path.getsize(wav)
    except OSError:
        size = 0
    # 16 kHz mono 16-bit: 32,000 bytes a second, after a 44-byte header.
    log("sound: %.1f MB of 16 kHz mono, about %s long; mw %s running" % (
        size / 1e6, fmt_time(max(0, size - 44) / 32000.0), model))
    try:
        proc = runner(mw_args(mw, wav, model, srt), timeout=MW_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        raise ReadError("mw did not run")
    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass
    if proc.returncode != 0 or not os.path.isfile(srt):
        raise ReadError("mw failed")
    with open(srt, encoding="utf-8", errors="replace") as fh:
        return parse_cues(fh.read())


# ------------------------------------------------------------------ frames

def probe_args(ffprobe: str, video: str) -> List[str]:
    return [ffprobe, "-v", "error", "-of", "json", "-show_format", "-show_streams", video]


def probe_video(video: str, *, ffprobe: Optional[str], runner: Runner) -> Dict:
    """What the downloaded file really holds: `duration`, `width`, `height`,
    `has_audio`, `bytes` — zeros and False when ffprobe cannot say."""
    facts = {"duration": 0.0, "width": 0, "height": 0, "has_audio": False, "bytes": 0}
    try:
        facts["bytes"] = os.path.getsize(video)
    except OSError:
        pass
    if not ffprobe:
        return facts
    try:
        proc = runner(probe_args(ffprobe, video), timeout=PROBE_TIMEOUT)
        data = json.loads(proc.stdout or "{}")
        facts["duration"] = float((data.get("format") or {}).get("duration") or 0.0)
        for s in data.get("streams") or []:
            if not isinstance(s, dict):
                continue
            if s.get("codec_type") == "video" and not facts["width"]:
                facts["width"] = int(s.get("width") or 0)
                facts["height"] = int(s.get("height") or 0)
            elif s.get("codec_type") == "audio":
                facts["has_audio"] = True
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, AttributeError):
        pass
    return facts


#: A read counts as the whole video when its words and its pictures both
#: reach this share of the running time.
FULL_SHARE = 0.9


def coverage(duration: float, segments: Sequence[Segment], frames: Sequence[Frame],
             frames_cut: int, source: str) -> Dict:
    """How much of the video the run heard and saw — the proof that it was
    watched whole, not just its opening."""
    def share(t: float) -> float:
        return round(min(1.0, t / duration), 3) if duration > 0 else 0.0

    voice = {"source": source, "lines": len(segments),
             "words": sum(len(s.text.split()) for s in segments),
             "first_s": round(segments[0].start, 1) if segments else None,
             "last_s": round(segments[-1].end, 1) if segments else None,
             "share": share(segments[-1].end) if segments else 0.0}
    times = [f.t for f in frames]
    gaps = [b - a for a, b in zip(times, times[1:])]
    if times and duration > 0:
        gaps.append(duration - times[-1])
    pictures = {"cut": frames_cut, "kept": len(frames),
                "first_s": round(times[0], 1) if times else None,
                "last_s": round(times[-1], 1) if times else None,
                "max_gap_s": round(max(gaps), 1) if gaps else None,
                "share": share(times[-1]) if times else 0.0}
    short = []
    if voice["share"] < FULL_SHARE:
        short.append("voice reaches %d%%" % round(voice["share"] * 100))
    if pictures["share"] < FULL_SHARE:
        short.append("frames reach %d%%" % round(pictures["share"] * 100))
    if duration <= 0:
        short.append("running time unknown")
    return {"duration_s": round(duration, 1), "voice": voice, "frames": pictures,
            "verdict": "partial" if short else "full", "short_of_full": short}


def coverage_line(cov: Dict) -> str:
    v, f, d = cov["voice"], cov["frames"], cov["duration_s"]

    def span(a, b):
        return "%s–%s" % (fmt_time(a), fmt_time(b)) if a is not None else "none"

    return ("COVERAGE %s: video %s; voice (%s) %s, %d lines, %d words, %d%%; "
            "frames %s, %d kept of %d cut, largest gap %s, %d%%%s" % (
                cov["verdict"].upper(), fmt_time(d), v["source"],
                span(v["first_s"], v["last_s"]), v["lines"], v["words"],
                round(v["share"] * 100), span(f["first_s"], f["last_s"]),
                f["kept"], f["cut"],
                "%ds" % f["max_gap_s"] if f["max_gap_s"] is not None else "n/a",
                round(f["share"] * 100),
                " — short: " + "; ".join(cov["short_of_full"]) if cov["short_of_full"] else ""))


def select_filter() -> str:
    return ("scale='min(%d,iw)':-2,select='isnan(prev_selected_t)"
            "+gt(scene,%s)*gte(t-prev_selected_t,%d)+gte(t-prev_selected_t,%d)',"
            "mpdecimate,showinfo" % (MAX_WIDTH, SCENE_THRESHOLD, SCENE_GAP_SECONDS,
                                     FLOOR_SECONDS))


def frames_args(ffmpeg: str, video: str, frames_dir: str) -> List[str]:
    # The filter holds commas and quotes: one argv element, never a shell.
    return [ffmpeg, "-nostdin", "-y", "-i", video, "-an", "-vf", select_filter(),
            "-fps_mode", "vfr", "-q:v", "3", os.path.join(frames_dir, "f_%04d.jpg")]


_PTS = re.compile(r"pts_time:\s*(-?[0-9]+(?:\.[0-9]+)?)")


def parse_showinfo(stderr: str) -> List[float]:
    out = []
    for line in (stderr or "").splitlines():
        if "showinfo" not in line:
            continue
        m = _PTS.search(line)
        if m:
            out.append(float(m.group(1)))
    return out


def thin_evenly(items: Sequence, k: int) -> list:
    """All items when there are at most k; else k of them, first and last
    kept, evenly spaced, order kept."""
    n = len(items)
    if k <= 0:
        return []
    if n <= k:
        return list(items)
    if k == 1:
        return [items[0]]
    seen, out = set(), []
    for i in (round(j * (n - 1) / (k - 1)) for j in range(k)):
        if i not in seen:
            seen.add(i)
            out.append(items[i])
    return out


def frame_cap(duration_s: float) -> int:
    """How many pictures a video of this length may keep."""
    per_minute = int(-(-max(duration_s, 0.0) * FRAMES_PER_MINUTE // 60))
    return max(MIN_FRAMES, min(MAX_FRAMES, per_minute))


def is_floor_pick(prev_t: float, t: float) -> bool:
    """True when a picture came from the 15-second backup, not a change on
    screen: it lands a whole number of floor periods after the one before
    (more than one when the same-picture filter dropped those between)."""
    gap = t - prev_t
    k = round(gap / FLOOR_SECONDS)
    return k >= 1 and abs(gap - k * FLOOR_SECONDS) < 0.25


def thin_for_cap(frames: Sequence[Frame], cap: int) -> List[Frame]:
    """All frames when they fit; else drop backup pictures first (evenly),
    and thin the rest evenly only when even that is not enough. The first
    and the last picture always stay."""
    n = len(frames)
    if n <= cap:
        return list(frames)
    floor = [i for i in range(1, n - 1) if is_floor_pick(frames[i - 1].t, frames[i].t)]
    drop_needed = n - cap
    if len(floor) >= drop_needed:
        kept_floor = set(thin_evenly(floor, len(floor) - drop_needed))
        dropped = set(floor) - kept_floor
        return [f for i, f in enumerate(frames) if i not in dropped]
    changes = [f for i, f in enumerate(frames) if i not in set(floor)]
    return thin_evenly(changes, cap)


def cut_frames(video: str, frames_dir: str, *, ffmpeg: str, runner: Runner,
               log: Callable[[str], None] = lambda s: None) -> Tuple[List[Frame], int]:
    """`(kept frames, how many ffmpeg cut before thinning)`."""
    os.makedirs(frames_dir, exist_ok=True)
    try:
        proc = runner(frames_args(ffmpeg, video, frames_dir), timeout=FRAMES_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        raise ReadError("ffmpeg did not run")
    if proc.returncode != 0:
        raise ReadError("ffmpeg failed to cut frames")
    files = sorted(f for f in os.listdir(frames_dir) if re.match(r"^f_\d{4}\.jpg$", f))
    times = parse_showinfo(proc.stderr)
    if not files or len(files) != len(times):
        for f in files:
            os.unlink(os.path.join(frames_dir, f))
        raise ReadError("%d pictures but %d times" % (len(files), len(times)))
    frames = [Frame(n, t) for n, t in zip(files, times)]
    cap = frame_cap(frames[-1].t)
    keep = thin_for_cap(frames, cap)
    names = {f.name for f in keep}
    for f in frames:
        if f.name not in names:
            os.unlink(os.path.join(frames_dir, f.name))
    log("frames: ffmpeg cut %d pictures (%s–%s), kept %d%s" % (
        len(frames), fmt_time(frames[0].t), fmt_time(frames[-1].t), len(keep),
        " (cap %d)" % cap if len(keep) == len(frames) else
        " (cap %d for this length: backup pictures dropped first)" % cap))
    return keep, len(frames)


# --------------------------------------------------------------------- run

def read_video(url: str, out: str, *, browser: Optional[str] = DEFAULT_BROWSER,
               model: str = DEFAULT_MODEL, runner: Runner = default_runner,
               locate: Callable[[str], Optional[str]] = find_tool,
               log: Callable[[str], None] = lambda s: None) -> dict:
    """Everything the run needs to watch the video, written into `out`;
    returns the manifest. Raises `ReadError` when neither words nor pictures came."""
    video_id = parse_video_id(url)
    if video_id is None:
        raise ReadError("not a YouTube video link")
    ytdlp = locate("yt-dlp")
    if not ytdlp:
        raise ReadError("yt-dlp is not installed (brew install yt-dlp)")
    ffmpeg, ffprobe, mw = locate("ffmpeg"), locate("ffprobe"), locate("mw")
    os.makedirs(out, exist_ok=True)
    work = os.path.join(out, ".work")
    os.makedirs(work, exist_ok=True)
    env = dict(os.environ)
    if ffmpeg:
        env["PATH"] = os.path.dirname(ffmpeg) + os.pathsep + env.get("PATH", "")
    warnings: List[str] = []
    log_path = os.path.join(out, "run.log")
    started = time.monotonic()

    def say(line: str) -> None:
        # Every step goes to run.log in the folder as well as to the caller,
        # so a finished run can prove what it did. Never a cookie: yt-dlp's
        # own output is not written here.
        stamped = "[+%s] %s" % (fmt_time(time.monotonic() - started), line)
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(stamped + "\n")
        except OSError:
            pass
        log(stamped)

    say("video %s; tools: yt-dlp %s, ffmpeg %s, ffprobe %s, mw %s" % (
        video_id, ytdlp, ffmpeg or "MISSING", ffprobe or "MISSING", mw or "MISSING"))
    try:
        video, captions, info, dl_warnings = download(
            video_id, work, ytdlp=ytdlp, browser=browser, runner=runner, env=env,
            extra=pot_args(locate), log=say)
        warnings += dl_warnings
        facts = probe_video(video, ffprobe=ffprobe, runner=runner) if video else {}
        if video:
            say("downloaded: %s, %.1f MB, %dx%d, %s long, sound track %s" % (
                os.path.basename(video), facts["bytes"] / 1e6, facts["width"],
                facts["height"], fmt_time(facts["duration"]),
                "yes" if facts["has_audio"] else "NO"))
        else:
            say("downloaded: NO VIDEO (captions file %s)" % ("yes" if captions else "no"))
        if info:
            say("YouTube says: %r by %s, %s long, %d chapters" % (
                info.get("title") or "", info.get("channel") or info.get("uploader") or "?",
                fmt_time(float(info.get("duration") or 0)) if isinstance(
                    info.get("duration"), (int, float)) else "?",
                len(info.get("chapters") or [])))

        segments: List[Segment] = []
        source = "none"
        if video and ffmpeg and mw:
            say("voice: extracting the sound to transcribe on this Mac")
            try:
                segments = transcribe(video, work, ffmpeg=ffmpeg, mw=mw, model=model,
                                      runner=runner, log=say)
                source = "mw" if segments else "none"
                say("voice: mw gave %d lines" % len(segments))
            except ReadError as exc:
                warnings.append("transcribe_failed: %s" % exc.reason)
                say("voice: mw FAILED (%s)" % exc.reason)
        elif video:
            warnings.append("transcribe_skipped: %s missing" % ("ffmpeg" if not ffmpeg else "mw"))
            say("voice: transcription SKIPPED, %s missing" % ("ffmpeg" if not ffmpeg else "mw"))
        if not segments and captions:
            with open(captions, encoding="utf-8", errors="replace") as fh:
                segments = parse_cues(fh.read())
            if segments:
                source = "captions"
                say("voice: fell back to YouTube's captions, %d lines" % len(segments))
        if not segments:
            warnings.append("no_transcript")
            say("voice: NO TRANSCRIPT")

        frames: List[Frame] = []
        frames_cut = 0
        frames_dir = os.path.join(out, "frames")
        duration = float(info.get("duration") or 0.0) if isinstance(
            info.get("duration"), (int, float)) else 0.0
        if video and facts.get("duration"):
            # The file itself is the truth about what was watched; a cut-short
            # download shows here as a shorter running time than YouTube's.
            if duration and facts["duration"] < duration * FULL_SHARE:
                warnings.append("download_short: %s of %s" % (
                    fmt_time(facts["duration"]), fmt_time(duration)))
                say("WARNING: the file is %s but YouTube says %s" % (
                    fmt_time(facts["duration"]), fmt_time(duration)))
            duration = duration or facts["duration"]
        if video and ffmpeg:
            say("frames: one ffmpeg pass over the whole video (slide changes + every %ds)"
                % FLOOR_SECONDS)
            try:
                frames, frames_cut = cut_frames(video, frames_dir, ffmpeg=ffmpeg,
                                                runner=runner, log=say)
            except ReadError as exc:
                warnings.append("frames_failed: %s" % exc.reason)
                say("frames: FAILED (%s)" % exc.reason)
        elif not video:
            warnings.append("no_frames: the video itself did not download")
        else:
            warnings.append("no_frames: ffmpeg missing")

        if not segments and not frames:
            say("FAILED: neither a transcript nor frames came")
            raise ReadError("neither a transcript nor frames came: " + "; ".join(warnings))

        with open(os.path.join(out, "transcript.md"), "w", encoding="utf-8") as fh:
            fh.write(render_transcript(segments) + ("\n" if segments else ""))
        with open(os.path.join(out, "description.txt"), "w", encoding="utf-8") as fh:
            fh.write(str(info.get("description") or ""))
        manifest = {
            "video_id": video_id,
            "url": canonical_url(video_id),
            "title": info.get("title") or "",
            "channel": info.get("channel") or info.get("uploader") or "",
            "upload_date": info.get("upload_date") or "",
            "duration_s": int(round(duration)),
            "chapters": [{"start": fmt_time(c.get("start_time") or 0), "title": c.get("title") or ""}
                         for c in (info.get("chapters") or []) if isinstance(c, dict)],
            "transcript_source": source,
            "transcript_lines": len(segments),
            "transcript": "transcript.md",
            "description": "description.txt",
            "frames": [{"file": "frames/" + f.name, "at": fmt_time(f.t), "t": round(f.t, 2)}
                       for f in frames],
            "warnings": warnings,
        }
        cov = coverage(duration, segments, frames, frames_cut, source)
        manifest["coverage"] = cov
        manifest["log"] = "run.log"
        say(coverage_line(cov))
        say("done; the video and its sound are deleted now")
        with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)
        return manifest
    except ReadError as exc:
        say("FAILED: %s" % exc.reason)
        raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Watch one YouTube video for a scouting run.")
    ap.add_argument("url")
    ap.add_argument("--out", required=True, help="an empty scratch folder outside the checkout")
    ap.add_argument("--browser", default=DEFAULT_BROWSER, choices=BROWSERS)
    ap.add_argument("--no-cookies", action="store_true",
                    help="never read the browser's sign-in")
    ap.add_argument("--model", default=os.environ.get("DARK_ARMY_SCOUT_TRANSCRIBE_MODEL")
                    or DEFAULT_MODEL, help="a local MacWhisper model, engine:id")
    args = ap.parse_args(argv)
    out = os.path.abspath(os.path.expanduser(args.out))
    if os.path.isdir(out) and os.listdir(out):
        print("failed: --out must be a new or empty folder")
        return 1
    try:
        manifest = read_video(args.url, out, browser=None if args.no_cookies else args.browser,
                              model=args.model,
                              log=lambda s: print("… " + s, flush=True))
    except ReadError as exc:
        print("failed: %s" % exc.reason)
        return 1
    print("transcript: %s (%d lines), frames: %d, warnings: %s" % (
        manifest["transcript_source"], manifest["transcript_lines"],
        len(manifest["frames"]), ", ".join(manifest["warnings"]) or "none"))
    print(os.path.join(out, "manifest.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
