"""The front page's pictures, drawn by Dark Army's own screens from one
made-up working day, and never from anybody's real work.

    host/.venv/bin/python tools/demo_shots.py all       # everything, then compose
    host/.venv/bin/python tools/demo_shots.py check     # the privacy guard alone

Subcommands, each usable alone: `check` (the demo day passes the privacy and
capability guard), `strip` (the menu-bar strip, drawn by the real ladder walk
in this short-lived process), `panel` (every Mac screen at three pixels a
point, drawn by `swift test` in the panel's own test harness) and `compose`
(window corners, iPhone frame, shadows, metadata stripped, `shots.json`
written). The iPhone's screens come from the phone's own test
(`docs/images/SHOTS.md`) and are read from `--phone`; without them a marked
stand-in is drawn and `check` refuses the result. `all` runs check, strip,
panel and compose in that order and
proves the running app was left alone: every Dark Army process that was up
before is up after, same pid.

What this never does: start, signal or stop a Dark Army process; open the
installed app or the panel binary (a second panel evicts the person's own);
read the person's state folder (the strip runs under a fresh `HOME`); talk to
the daemon (the panel harness answers every request from the fixture and
logs it). The contract and the manual review are `docs/images/SHOTS.md`.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import math
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOST = REPO / "host"
FIXTURE = REPO / "panel" / "Tests" / "Fixtures" / "readme-day.json"
# The day the behaviour tests of both clients share: guarded, never drawn here.
SHARED_DAY = FIXTURE.with_name("demo-shots.json")
PUBLIC_EXPORT = REPO / "tools" / "public-export.json"
DEFAULT_OUT = REPO / "docs" / "images"

# The one home folder a demo path may name. Built rather than written out so
# this file carries no machine path at all.
HOME_ROOT = "/" + "Users" + "/"
# The shortest machine string the denylist keeps (account, host, git name).
MIN_DENY_CHARS = 4
DEMO_USER = "you"

# The pictures, their descriptions and what each shows. The descriptions are
# the README's alt text verbatim (`shots.json` carries them).
SHOTS = {
    "hero.png": (
        "Dark Army's Dashboard: five agents at work, every card's stage from "
        "idea to main, limits, spend and testing machines in one window, and an "
        "iPhone beside it with the same four builds.",
        "The menu bar with the strip, the Dashboard, the iPhone's Board beside it."),
    "menubar-strip.png": (
        "The menu-bar strip: seven agents working and the usage ring.",
        "The strip alone: the working face with 7 (five agents and two "
        "helpers), the Claude / Grok / Codex ring."),
    "agent-question.png": (
        "An agent waiting on a question, with three suggested answers, the "
        "time left on its card and how far the work has come.",
        "The Agents page with Cipher open: his question, his card's journey."),
    "board.png": (
        "The board: ideas in Prep, planned cards in Backlog, four cards being "
        "built with the time left on each, and finished ones in review or merged.",
        "The Board with its four rows open."),
    "card.png": (
        "A card open on its plan: what it does, the steps to build it and the "
        "files it will change, in plain words.",
        "The widget card's window on its Plan tab."),
    "chief-agent.png": (
        "A chat with the Chief Agent: he lists what reached main since "
        "yesterday and says what comes next.",
        "The Chief Agent page."),
    "limits.png": (
        "The lower half of the Dashboard: agents working, spend today, how "
        "full each limit is, the testing machines and this Mac's last hour.",
        "The Dashboard scrolled down to the limits and this Mac."),
    "testing-machines.png": (
        "The Testing Machines page: two other Macs running tests, with their "
        "load, temperature and progress.",
        "The Testing Machines page with two made-up Macs."),
    "phone.png": (
        "Three iPhone screens: the Dashboard, the board with four cards being "
        "built and the time left on each, and the chat with the Chief Agent.",
        "The phone's Dashboard, Board and Chief Agent tabs."),
    "first-run.png": (
        "The five-step checklist a new user sees first.",
        "The Dashboard on a first launch, two steps done."),
}

# The app's screens arrive at SCALE pixels a point. A picture is scaled down
# once to its own size and never up.
SCALE = 3
DISPLAY_CAP = 880
WIDTH_PX = 2640               # DISPLAY_CAP at 3x: the hero and every wide picture
MIN_SCALE = 2                 # pixels a shown point, the least any picture has
HERO_MAX_BYTES = 2560 * 1024
MAX_BYTES = 1536 * 1024
WINDOW_PT = (1280, 800)       # the pages' window; two are shorter (`DemoPictures`)
WINDOW_PX = 2400              # that window's width inside a wide picture
MARGIN_PX = (WIDTH_PX - WINDOW_PX) // 2
WINDOW_RADIUS_PT = 26         # a macOS 26 window with a toolbar
CARD_RADIUS_PT = 16
CARD_PIXELS = 2.5             # pixels a point of the card's window in its own picture
AGENT_SHOWN_PT = 545          # the agent's page down to the end of its progress box
PHONE_PT = (402, 874)         # iPhone 17 Pro
KEEP_CHUNKS = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"sRGB"}

# The long-lived processes the pid comparison watches: the app bundle, the
# panel's bundle, the pty broker and the host packages run as modules.
# Deliberately not the per-session helpers (the hook handler, each session's
# channel server, the editor bridge, each terminal's carrier): those come and
# go with Claude sessions and would fail the check with nothing wrong.
COMPONENTS = ("Dark Army.app", "BobPanel.app", "pty_broker",
              "dark_army_daemon", "dark_army_menubar")
# Named by a component's package, but one per terminal rather than long-lived.
PER_SESSION = ("dark_army_daemon.terminal_carrier",)
# A process younger than this is somebody's passing command (a grep, a test
# worker), not the running app; it may come and go without meaning anything.
SETTLED_SECONDS = 120


class ShotError(RuntimeError):
    """A refusal in words; `main` prints it and exits 1."""


# --------------------------------------------------------------------------
# The host packages, under whichever name this checkout carries.
# --------------------------------------------------------------------------

def _host_package(kind: str) -> str:
    """`dark_army_<kind>`, the host package this tool draws with."""
    name = f"dark_army_{kind}"
    if (HOST / name / "__init__.py").is_file():
        return name
    raise ShotError(f"no host package {name!r} under host/")


def roster_names() -> tuple[str, ...]:
    """`identity.NAMES`, read from source so the guard needs no import."""
    source = (HOST / _host_package("daemon") / "identity.py").read_text()
    block = re.search(r"^NAMES[^=]*=\s*\((.*?)\)", source, re.S | re.M)
    if not block:
        raise ShotError("could not read identity.NAMES")
    return tuple(re.findall(r'"([^"]+)"', block.group(1)))


def staff_names() -> tuple[str, ...]:
    """The Chief Agent's and the Lead Agents' faces, which only a mission
    tab's own row may wear."""
    source = (HOST / _host_package("daemon") / "identity.py").read_text()
    found = re.findall(r"^(?:CHIEF_FACE|LEAD_FACES)\b[^=]*=\s*(\([^)]*\)|\"[^\"]*\")",
                       source, re.S | re.M)
    if len(found) != 2:
        raise ShotError("could not read the staff's faces")
    return tuple(re.findall(r'"([^"]+)"', " ".join(found)))


# --------------------------------------------------------------------------
# check — the privacy and capability guard
# --------------------------------------------------------------------------

def _run(argv: list[str]) -> str:
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def run_time_denylist() -> list[str]:
    """This machine's own identifying strings, derived now and never stored.

    The account, the home folder's name, the host and computer names, the
    git author's name (whole and each word) and email (whole and the part
    before the @), plus the release scanner's own list where that file
    exists — every entry four characters or more, so a short name cannot
    match inside an ordinary word. A CI runner derives its own."""
    words: set[str] = set()

    def add(value: str, tokens: bool = False) -> None:
        value = (value or "").strip()
        if len(value) >= MIN_DENY_CHARS:
            words.add(value.lower())
        if tokens:
            for token in re.split(r"[\s._@-]+", value):
                if len(token) >= MIN_DENY_CHARS:
                    words.add(token.lower())

    try:
        add(getpass.getuser())
    except (KeyError, OSError):   # no account name is simply no entry
        pass
    add(Path.home().name)
    add(socket.gethostname().split(".")[0])
    add(_run(["scutil", "--get", "ComputerName"]))
    add(_run(["git", "-C", str(REPO), "config", "user.name"]), tokens=True)
    email = _run(["git", "-C", str(REPO), "config", "user.email"])
    add(email)
    add(email.split("@")[0])
    if PUBLIC_EXPORT.is_file():
        try:
            extra = json.loads(PUBLIC_EXPORT.read_text()).get("denylist") or []
        except (OSError, ValueError, AttributeError) as exc:
            raise ShotError(f"could not read {PUBLIC_EXPORT.name}: {exc}") from exc
        for value in extra:
            if isinstance(value, str):
                add(value)
    # Words the demo day is built from can never be a finding on their own.
    words -= {DEMO_USER, "code", "users", "localhost", "main"}
    return sorted(words)


def _strings(value, path="$", keys: bool = True):
    if isinstance(value, dict):
        for key, inner in value.items():
            if keys:
                yield from _strings(key, f"{path}.<key>")
            yield from _strings(inner, f"{path}.{key}", keys)
    elif isinstance(value, list):
        for index, inner in enumerate(value):
            yield from _strings(inner, f"{path}[{index}]", keys)
    elif isinstance(value, str):
        yield path, value


def _rows(frame: dict):
    agents = frame.get("agents") or {}
    for bucket in ("running", "waiting", "sleeping", "finished", "abandoned"):
        for row in agents.get(bucket) or []:
            yield bucket, row


_ALLOWED_TRUE_CAPS = {("waiting", "can_type")}
_FORBIDDEN_FLAGS = ("own_terminal", "hosted", "terminal_stream_supported", "channel")


def fixture_findings(data: dict, denylist: list[str],
                     names: tuple[str, ...] | None = None) -> list[str]:
    """Everything wrong with a demo day, in words; empty means it may be drawn."""
    findings: list[str] = []
    meta = data.get("metadata") or {}
    if meta.get("synthetic") is not True:
        findings.append("metadata.synthetic is not true")
    projects = set(meta.get("projects") or [])
    if not projects:
        findings.append("metadata.projects is empty")
    names = names if names is not None else roster_names()
    # Whole words only, in values only: "tom" must not flag "tomorrow", and a
    # JSON key is the fixture's shape, never somebody's name.
    patterns = [re.compile(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])",
                           re.IGNORECASE)
                for word in denylist if word]

    for path, text in _strings(data):
        start = 0
        while True:
            at = text.find(HOME_ROOT, start)
            if at < 0:
                break
            user = text[at + len(HOME_ROOT):].split("/")[0]
            if user != DEMO_USER:
                findings.append(f"{path}: a home folder other than {DEMO_USER!r}")
            start = at + 1

    for path, text in _strings(data, keys=False):
        if any(pattern.search(text) for pattern in patterns):
            findings.append(f"{path}: contains a private string of this machine")

    frames = data.get("frames") or {}
    for frame_name, frame in frames.items():
        where = f"frames.{frame_name}"
        mission = frame.get("mission") or {}
        staff = {mission.get("session_id")} | {
            tab.get("session_id") for tab in mission.get("tabs") or []}
        if mission and frame_name != "main":
            findings.append(f"{where}: carries a mission section")
        if mission and Path(mission.get("root") or "").name not in projects:
            findings.append(f"{where}.mission: root outside the demo projects")
        rows = {row.get("session_id") for _, row in _rows(frame)}
        for sid in staff - {None} - rows:
            findings.append(f"{where}.mission: {sid} is no row of the day")
        for bucket, row in _rows(frame):
            label = f"{where}.{bucket}.{row.get('session_id', '?')}"
            allowed = names + staff_names() if row.get("session_id") in staff else names
            if row.get("nickname") not in allowed:
                findings.append(f"{label}: nickname {row.get('nickname')!r} is not in identity.NAMES")
            if row.get("project") not in projects:
                findings.append(f"{label}: project {row.get('project')!r} is not a demo project")
            cwd = row.get("cwd") or ""
            if cwd and Path(cwd).name not in projects:
                findings.append(f"{label}: cwd outside the demo projects")
            if row.get("pid") is not None:
                findings.append(f"{label}: carries a pid")
            if row.get("tty") or row.get("address"):
                findings.append(f"{label}: carries a tty or an address")
            for flag in _FORBIDDEN_FLAGS:
                if row.get(flag):
                    findings.append(f"{label}: {flag} is true")
            for key, value in row.items():
                if key.startswith("can_") and value is True \
                        and (bucket, key) not in _ALLOWED_TRUE_CAPS:
                    findings.append(f"{label}: {key} is true")
        board = frame.get("board") or {}
        for card in board.get("cards") or []:
            label = f"{where}.board.{card.get('id', '?')}"
            if card.get("project") not in projects:
                findings.append(f"{label}: project {card.get('project')!r} is not a demo project")
            if Path(card.get("root") or "").name not in projects:
                findings.append(f"{label}: root outside the demo projects")
        for project in board.get("projects") or []:
            if Path(project.get("root") or "").name not in projects:
                findings.append(f"{where}.board.projects: root outside the demo projects")
        enrollment = frame.get("enrollment") or {}
        for entry in (enrollment.get("enrolled") or []) + (enrollment.get("pending") or []):
            if Path(entry.get("root") or "").name not in projects:
                findings.append(f"{where}.enrollment: root outside the demo projects")

    sessions = {row.get("session_id") for _, row in _rows(frames.get("main") or {})}
    for sid in set(data.get("conversations") or {}) - sessions:
        findings.append(f"conversations.{sid}: no row of the day")
    for mac in (data.get("test_machines_page") or {}).get("machines") or []:
        if not re.fullmatch(r"tests@[a-z-]+\.local", mac.get("address") or ""):
            findings.append(f"test_machines_page.{mac.get('id')}: not a made-up address")

    typing = [row.get("nickname") for _, row in _rows(frames.get("main") or {})
              if row.get("can_type")]
    if len(typing) > 1:
        findings.append(f"frames.main: more than one row can be typed into ({typing})")
    findings.extend(strip_findings(data))
    return findings


def strip_findings(data: dict) -> list[str]:
    """The strip's counts must be the frame's own buckets, as the live strip's
    are `_activity_counts()` — the two pictures cannot disagree."""
    strip = data.get("strip") or {}
    main = (data.get("frames") or {}).get("main") or {}
    agents = main.get("agents") or {}
    expect = {
        "working": len(agents.get("running") or []),
        "attention": len(agents.get("waiting") or []),
        "idle": len(agents.get("sleeping") or []),
        "subagents": sum(int(row.get("subagents") or 0)
                         for row in agents.get("running") or []),
    }
    return [f"strip.{key} is {strip.get(key)!r}, the frame says {value}"
            for key, value in expect.items() if strip.get(key) != value]


def load_fixture() -> dict:
    return json.loads(FIXTURE.read_text())


def fixture_digest() -> str:
    return hashlib.sha256(FIXTURE.read_bytes()).hexdigest()


def cmd_check(args) -> None:
    denylist = run_time_denylist()
    findings = fixture_findings(load_fixture(), denylist)
    findings += [f"{SHARED_DAY.name}: {f}" for f in
                 fixture_findings(json.loads(SHARED_DAY.read_text()), denylist)]
    manifest = Path(args.out) / "shots.json"
    if manifest.is_file():
        shots = json.loads(manifest.read_text())
        rung = (shots.get("menubar-strip.png") or {}).get("rung")
        if rung != 0:
            findings.append(f"shots.json: the strip settled at rung {rung!r}, not 0")
        findings.extend(f"shots.json: {name} still shows the stand-in iPhone"
                        for name, entry in shots.items() if entry.get("stand_in"))
    for line in findings:
        print(f"finding: {line}")
    if findings:
        raise ShotError(f"{len(findings)} finding(s); the demo day may not be drawn")
    print("check: the demo day is synthetic and clean")


# --------------------------------------------------------------------------
# strip — the menu-bar strip, in this process alone
# --------------------------------------------------------------------------

def cmd_strip(args) -> None:
    work = Path(args.work)
    home = work / "home"
    home.mkdir(parents=True, exist_ok=True)
    # Before any host import: every path the app derives follows HOME.
    os.environ["HOME"] = str(home)
    sys.path.insert(0, str(HOST))
    import importlib
    paths = importlib.import_module(f"{_host_package('daemon')}.paths")
    state = Path(paths.STATE_DIR).resolve()
    if home.resolve() not in state.parents:
        print(f"strip: the state folder is not inside {home}", file=sys.stderr)
        raise SystemExit(2)

    from AppKit import (NSApplication, NSAppearance, NSAppearanceNameDarkAqua,
                        NSApplicationActivationPolicyProhibited, NSBitmapImageRep,
                        NSButton, NSDeviceRGBColorSpace, NSGraphicsContext,
                        NSMakeRect, NSPNGFileType)

    app_module = importlib.import_module(f"{_host_package('menubar')}.app")
    nsapp = NSApplication.sharedApplication()
    nsapp.setActivationPolicy_(NSApplicationActivationPolicyProhibited)
    dark = NSAppearance.appearanceNamed_(NSAppearanceNameDarkAqua)
    button = NSButton.alloc().initWithFrame_(NSMakeRect(0, 0, 400, 22))
    button.setAppearance_(dark)

    day = load_fixture()["strip"]

    class _Alive:
        @staticmethod
        def is_alive() -> bool:
            return True

    app = object.__new__(app_module.BobCompanionApp)
    for attr, value in (("_usage_cache", {}), ("_frame_cache", {}),
                        ("_fonts", None),
                        ("_strip_sig", None), ("_strip_width", None),
                        ("_strip_key", None), ("_strip_level", 0),
                        ("_anim_i", -1), ("_daemon_thread", _Alive())):
        setattr(app, attr, value)
    app._working_count = day["working"]
    app._idle_count = day["idle"]
    app._attention_count = day["attention"]
    app._subagent_count = day["subagents"]
    app._limits = day["limits"]
    app._grok_limits = day["grok_limits"]
    app._codex_limits = day["codex_limits"]
    faces = {key: list(value) for key, value in day["faces"].items()}
    app._status_button = lambda: button
    app._strip_faces = lambda: faces

    # The real ladder walk, once: frame 0 of the working cycle.
    app_module.BobCompanionApp._animate_icon(app, None)
    title = button.attributedTitle()
    width = float(title.size().width)
    height = float(title.size().height)
    rung = int(app._strip_level)
    budget = float(app_module.STRIP_BUDGET_PT)
    if rung != 0 or width > budget:
        raise ShotError(f"the strip settled at rung {rung}, {width:.1f} pt of "
                        f"{budget:.0f}: a picture of a strip nobody sees")

    bar = 22.0
    pixels_w, pixels_h = int(math.ceil(width * SCALE)), int(bar * SCALE)
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, pixels_w, pixels_h, 8, 4, True, False, NSDeviceRGBColorSpace, 0, 32)
    rep.setSize_((width, bar))
    context = NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(context)
    try:
        NSAppearance.setCurrentAppearance_(dark)
        title.drawAtPoint_((0.0, (bar - height) / 2.0))
    finally:
        NSGraphicsContext.restoreGraphicsState()
    layers = work / "layers"
    layers.mkdir(parents=True, exist_ok=True)
    data = rep.representationUsingType_properties_(NSPNGFileType, None)
    data.writeToFile_atomically_(str(layers / "strip.png"), True)
    (layers / "strip.json").write_text(json.dumps(
        {"rung": rung, "width_pt": round(width, 2), "budget_pt": budget}))
    print(f"strip: rung {rung}, {width:.1f} pt of {budget:.0f}")


# --------------------------------------------------------------------------
# panel — the Mac layers, drawn by `swift test`
# --------------------------------------------------------------------------

PANEL_LAYERS = ("mac-dashboard.png", "mac-limits.png", "mac-board.png", "mac-card.png",
                "mac-agent.png", "mac-chief.png", "mac-machines.png", "mac-first-run.png")
PHONE_LAYERS = ("phone-dashboard-end.png", "phone-board.png", "phone-chief.png")
HERO_PHONE = "phone-board.png"


def cmd_panel(args) -> None:
    layers = Path(args.work) / "layers"
    layers.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, BOB_DEMO_SHOTS_OUT=str(layers))
    argv = ["swift", "test", "--package-path", str(REPO / "panel"),
            "--filter", "DemoShotsTests"]
    print("panel: " + " ".join(argv[:2] + argv[4:]))
    done = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=1800)
    if done.returncode != 0:
        tail = "\n".join((done.stdout + done.stderr).splitlines()[-30:])
        raise ShotError(f"the panel render failed:\n{tail}")
    missing = [name for name in PANEL_LAYERS if not (layers / name).is_file()]
    if missing:
        raise ShotError(f"the panel render wrote no {', '.join(missing)} "
                        "(was it skipped?)")
    log = (layers / "requests.txt").read_text().splitlines()
    if any("/api/events" in line or not line.startswith("GET ") for line in log if line):
        raise ShotError("the panel render asked for the event stream or wrote")
    print(f"panel: {len(PANEL_LAYERS)} layers, {len([l for l in log if l])} "
          "fixture requests, none live")


# --------------------------------------------------------------------------
# compose — frames, metadata, sizes, the manifest
# --------------------------------------------------------------------------

def _pil():
    try:
        from PIL import Image, ImageChops, ImageCms, ImageDraw, ImageFilter
    except ImportError as exc:  # the venv carries Pillow (requirements-dev.txt)
        raise ShotError("Pillow is missing: run this with host/.venv/bin/python") from exc
    return Image, ImageCms, ImageDraw, ImageFilter, ImageChops


def _to_srgb(img):
    Image, ImageCms, _, _, _ = _pil()
    profile = img.info.get("icc_profile")
    img = img.convert("RGBA")
    if profile:
        import io
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            target = ImageCms.createProfile("sRGB")
            img = ImageCms.profileToProfile(img, source, target, outputMode="RGBA")
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass
    img.info.pop("icc_profile", None)
    return img


def _open(path: Path):
    Image, *_ = _pil()
    with Image.open(path) as img:
        img.load()
        return _to_srgb(img)


def _tokens(mode: str = "dark") -> dict[str, tuple[int, int, int]]:
    """The app's own colours, read from its generated design tokens."""
    source = (REPO / "panel/Sources/BobPanel/MacLook.generated.swift").read_text()
    found = re.findall(r"static let (\w+) = LookColor\(dark: LookRGBA\(0x([0-9A-F]{6})\)"
                       r", light: LookRGBA\(0x([0-9A-F]{6})\)", source)
    return {name: tuple(bytes.fromhex(dark if mode == "dark" else light))
            for name, dark, light in found}


def _ground(width: int, height: int, mode: str = "dark"):
    """The page behind the screens: the canvas colour with one wide, soft glow
    above the middle. The ramp is worked out in fractions and rounded through
    a fixed 8 by 8 pattern, so it shows no bands and draws the same each time."""
    Image, _, ImageDraw, ImageFilter, _ = _pil()
    from PIL import ImageMath
    colours = _tokens(mode)
    lift = tuple(min(255, int(c * 1.9)) for c in colours["glow"]) if mode == "dark" \
        else colours["glow"]
    small = Image.new("L", (width // 8, height // 8), 0)
    ImageDraw.Draw(small).ellipse((small.width * 0.08, -small.height * 0.55,
                                   small.width * 0.92, small.height * 0.75), fill=255)
    glow = small.convert("F").resize((width // 40, height // 40), Image.Resampling.BOX)
    spread = glow.convert("L").filter(ImageFilter.GaussianBlur(glow.width / 7)).convert("F")
    glow = spread.resize((width, height), Image.Resampling.BICUBIC)

    order = [[0]]
    for _ in range(3):
        order = [[4 * v + add for v in row for add in pair]
                 for row in order for pair in ((0, 2), (3, 1))]
    tile = Image.new("F", (8, 8))
    for y, row in enumerate(order):
        for x, value in enumerate(row):
            tile.putpixel((x, y), (value + 0.5) / 64)
    pattern = Image.new("F", (width, height))
    pattern.paste(tile, (0, 0))
    size = 8
    while size < max(width, height):
        block = pattern.crop((0, 0, min(size, width), min(size, height)))
        for at in ((size, 0), (0, size), (size, size)):
            pattern.paste(block, at)
        size *= 2

    channels = []
    for low, high in zip(colours["canvas"], lift):
        channels.append(ImageMath.lambda_eval(
            lambda a, low=low, high=high: a["convert"](
                low + (high - low) * a["glow"] / 255 + a["pattern"], "L"),
            glow=glow, pattern=pattern))
    return Image.merge("RGB", channels).convert("RGBA")


def _mask(size: tuple[int, int], radius: float):
    """A rounded rectangle, drawn four times larger so its edge is smooth."""
    Image, _, ImageDraw, _, _ = _pil()
    big = Image.new("L", (size[0] * 4, size[1] * 4), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, big.width - 1, big.height - 1),
                                          radius=radius * 4, fill=255)
    return big.resize(size, Image.Resampling.LANCZOS)


def _to_width(img, width: int):
    Image, *_ = _pil()
    if width > img.width:
        raise ShotError(f"a layer {img.width} px wide would be enlarged to {width}")
    return img if width == img.width else img.resize(
        (width, round(img.height * width / img.width)), Image.Resampling.LANCZOS)


def _window(path: Path, width: int, points: float, radius_pt: float = WINDOW_RADIUS_PT):
    """One app window, `points` wide in life, at `width` pixels: the system's
    corners and a hairline round it."""
    Image, *_, ImageChops = _pil()
    img = _to_width(_open(path), width)
    radius = radius_pt * width / points
    outer = _mask(img.size, radius)
    line = max(1, round(width / points))
    inner = Image.new("L", img.size, 0)
    inner.paste(_mask((img.width - 2 * line, img.height - 2 * line), radius - line), (line, line))
    rim = ImageChops.subtract(outer, inner).point(lambda a: a * 20 // 100)
    img.paste(Image.new("RGBA", img.size, (255, 255, 255, 255)), (0, 0), rim)
    img.putalpha(outer)
    return img


def _place(canvas, layer, x: int, y: int, depth: float = 1.0) -> None:
    """The layer with a wide soft shadow and a tight one under it."""
    Image, _, _, ImageFilter, _ = _pil()
    alpha = layer.getchannel("A")
    for blur, drop, strength, small in ((70 * depth, 44 * depth, 0.50, 8),
                                        (14 * depth, 8 * depth, 0.35, 2)):
        # Blurred small and stretched: the same shadow in a fraction of the time.
        pad = int(blur * 3) // small * small
        shade = Image.new("L", (-(-layer.width // small) + 2 * pad // small,
                                -(-layer.height // small) + 2 * pad // small), 0)
        shade.paste(alpha.resize((layer.width // small, layer.height // small),
                                 Image.Resampling.BOX), (pad // small, pad // small))
        shade = shade.filter(ImageFilter.GaussianBlur(blur / small)).resize(
            (layer.width + 2 * pad, layer.height + 2 * pad), Image.Resampling.BICUBIC)
        shade = shade.point(lambda a, part=strength: int(a * part))
        canvas.paste((0, 4, 2, 255), (x - pad, int(y - pad + drop)), shade)
    canvas.alpha_composite(layer, (x, y))


def _sheet(canvas):
    """Round the picture's own corners, so it sits on a white page and on a
    dark one alike."""
    canvas.putalpha(_mask(canvas.size, 48))
    return canvas


def _font(size: int, weight: str = "Semibold"):
    from PIL import ImageFont
    font = ImageFont.truetype("/System/Library/Fonts/SFNS.ttf", size)
    font.set_variation_by_name(weight)
    return font


def _stand_in(name: str):
    """What stands where an iPhone screen will be, and says so."""
    Image, _, ImageDraw, _, _ = _pil()
    colours = _tokens()
    size = (PHONE_PT[0] * SCALE, PHONE_PT[1] * SCALE)
    img = Image.new("RGBA", size, colours["canvas"] + (255,))
    draw = ImageDraw.Draw(img)
    for top, height in ((420, 560), (1030, 300), (1380, 300), (1730, 420)):
        draw.rounded_rectangle((48, top, size[0] - 48, top + height), 60, fill=colours["card"])
    draw.text((size[0] / 2, 300), "Stand-in", font=_font(84, "Bold"),
              fill=colours["text"], anchor="mm")
    draw.text((size[0] / 2, 2300), name.removesuffix(".png"), font=_font(54),
              fill=colours["accent"], anchor="mm")
    return img


def _phone(folder: Path, name: str, width: int):
    """An iPhone with one of the phone's own screens; (picture, is_stand_in).

    The simulator's own status bar tells the time of the run and has no
    signal, so its band is painted over in the page's colour and the day's
    time, the battery and the camera's island are drawn here."""
    Image, _, ImageDraw, _, _ = _pil()
    path = folder / name
    stand_in = not path.is_file()
    screen = _stand_in(name) if stand_in else _open(path)
    if screen.width < PHONE_PT[0] * SCALE:
        raise ShotError(f"{name} is {screen.width} px wide, less than {SCALE} a point")
    draw = ImageDraw.Draw(screen)
    unit = screen.width / PHONE_PT[0]

    def box(x, y, w, h):
        return tuple(v * unit for v in (x, y, x + w, y + h))

    for row in range(round(54 * unit)):
        draw.line((0, row, screen.width, row), fill=screen.getpixel((4, row)))
    ink = (255, 255, 255, 255)
    draw.rounded_rectangle(box(138.5, 14, 125, 37), 18.5 * unit, fill=(0, 0, 0, 255))
    draw.text((72 * unit, 33 * unit), "9:41", font=_font(round(17 * unit)), fill=ink, anchor="mm")
    for index in range(4):
        tall = 4 + index * 2.7
        draw.rounded_rectangle(box(302 + index * 5, 39 - tall, 3.2, tall), 1 * unit, fill=ink)
    for reach in (11, 7, 3):
        draw.pieslice(box(336 - reach, 38 - reach, 2 * reach, 2 * reach), 225, 315, fill=ink)
        if reach > 3:
            inner = reach - 2
            draw.pieslice(box(336 - inner, 38 - inner, 2 * inner, 2 * inner), 225, 315,
                          fill=screen.getpixel((int(300 * unit), int(20 * unit))))
    draw.rounded_rectangle(box(353, 27.5, 25, 12), 3.8 * unit, outline=(255, 255, 255, 140),
                           width=round(unit))
    draw.rounded_rectangle(box(355, 29.5, 18, 8), 2.2 * unit, fill=ink)
    draw.rounded_rectangle(box(379.3, 31.5, 1.5, 4), 0.7 * unit, fill=(255, 255, 255, 140))

    bezel = round(width * 0.028)
    screen = _to_width(screen, width - 2 * bezel)
    corner = 55 * screen.width / PHONE_PT[0]
    screen.putalpha(_mask(screen.size, corner))
    size = (width, screen.height + 2 * bezel)
    body = Image.new("RGBA", size, (0x4A, 0x52, 0x4E, 255))
    body.putalpha(_mask(size, corner + bezel))
    rim = max(2, round(width * 0.006))
    black = Image.new("RGBA", (size[0] - 2 * rim, size[1] - 2 * rim), (4, 6, 5, 255))
    black.putalpha(_mask(black.size, corner + bezel - rim))
    body.alpha_composite(black, (rim, rim))
    body.alpha_composite(screen, (bezel, bezel))
    return body, stand_in


def _even(img):
    """Even pixel dimensions, so the point size is a whole number."""
    width, height = img.width - img.width % 2, img.height - img.height % 2
    return img.crop((0, 0, width, height)) if (width, height) != img.size else img


def _strip_chunks(path: Path) -> None:
    """Rewrite a PNG keeping only the chunks a picture needs — no text, no
    time, no profile, no EXIF, no physical size."""
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ShotError(f"{path.name} is not a PNG")
    out = [data[:8]]
    at = 8
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        chunk = data[at:at + 12 + length]
        if kind in KEEP_CHUNKS:
            out.append(chunk)
        at += 12 + length
    path.write_bytes(b"".join(out))


def png_chunks(path: Path) -> list[bytes]:
    data = path.read_bytes()
    kinds, at = [], 8
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        kinds.append(kind)
        at += 12 + length
    return kinds


def _save(img, path: Path) -> None:
    Image, *_ = _pil()
    img = _even(img.convert("RGBA"))
    # An opaque picture needs no alpha channel; dropping it is free bytes.
    if img.split()[-1].getextrema() == (255, 255):
        img = img.convert("RGB")
    img.save(path, format="PNG", optimize=True)
    _strip_chunks(path)
    limit = HERO_MAX_BYTES if path.name.startswith("hero") else MAX_BYTES
    if path.stat().st_size > limit:
        raise ShotError(f"{path.name} is {path.stat().st_size // 1024} KiB, over "
                        f"{limit // 1024}; show less in it, never fewer colours")


def _strip_pill(layers: Path, height: int):
    """The strip on a rounded piece of menu bar, `height` pixels tall."""
    Image, *_ = _pil()
    strip = _open(layers / "strip.png")
    strip = _to_width(strip, round(strip.width * height * 0.68 / strip.height))
    pad = round(height * 0.5)
    pill = Image.new("RGBA", (strip.width + 2 * pad, height), _tokens()["bar"] + (255,))
    pill.putalpha(_mask(pill.size, height / 2))
    pill.alpha_composite(strip, (pad, (height - strip.height) // 2))
    return pill


def _menu_bar(canvas, layers: Path) -> None:
    """A Mac's menu bar across the top, with the strip in it."""
    Image, _, ImageDraw, _, _ = _pil()
    bar = Image.new("RGBA", (canvas.width, 72), (0, 0, 0, 110))
    ImageDraw.Draw(bar).text((canvas.width - 72, 36), "9:41", font=_font(40),
                             fill=(255, 255, 255, 240), anchor="rm")
    strip = _open(layers / "strip.png")
    strip = _to_width(strip, round(strip.width * 0.9))
    bar.alpha_composite(strip, (canvas.width - 220 - strip.width, (72 - strip.height) // 2))
    canvas.alpha_composite(bar)


def _headline(canvas, words: str, y: int) -> None:
    _, _, ImageDraw, _, _ = _pil()
    ImageDraw.Draw(canvas).text((canvas.width / 2, y), words, font=_font(116, "Bold"),
                                fill=_tokens()["text"], anchor="mm")


def _hero(layers: Path, phones: Path):
    """The Dashboard from above and the iPhone beside it: nothing covers
    anything."""
    window = _window(layers / "mac-dashboard.png", 1840, 1080)
    phone, stand_in = _phone(phones, HERO_PHONE, 600)
    side = (WIDTH_PX - window.width - phone.width) // 3
    canvas = _ground(WIDTH_PX, 320 + window.height + 90)
    _menu_bar(canvas, layers)
    _headline(canvas, "Every agent, at a glance.", 200)
    _place(canvas, window, side, 320)
    _place(canvas, phone, 2 * side + window.width, 320 + window.height - phone.height, 0.8)
    return canvas, stand_in


def _page(path: Path, points: float = WINDOW_PT[0], shown_pt: float | None = None,
          radius_pt: float = WINDOW_RADIUS_PT, pixels: float = WINDOW_PX / WINDOW_PT[0]):
    """One window on the ground, every page at the same scale and margin.
    With `shown_pt` the window runs off the bottom at that height."""
    width = round(points * pixels)
    window = _window(path, width, points, radius_pt)
    tall = MARGIN_PX + window.height if shown_pt is None \
        else round(shown_pt * pixels)
    canvas = _ground(width + 2 * MARGIN_PX, tall + MARGIN_PX)
    _place(canvas, window, MARGIN_PX, MARGIN_PX)
    return canvas


def compose_images(layers: Path, out: Path, phones: Path) -> dict:
    """Write every picture; return {file: extra manifest fields}."""
    out.mkdir(parents=True, exist_ok=True)
    extra: dict[str, dict] = {name: {} for name in SHOTS}

    def points(name: str) -> int:
        return _open(layers / name).width // SCALE

    hero, stand_in = _hero(layers, phones)
    _save(_sheet(hero), out / "hero.png")
    if stand_in:
        extra["hero.png"]["stand_in"] = True

    Image, *_ = _pil()
    pill = _strip_pill(layers, 28 * SCALE)
    strip = Image.new("RGBA", (pill.width, pill.height), (0, 0, 0, 0))
    strip.alpha_composite(pill)
    _save(strip, out / "menubar-strip.png")

    for name, layer, shown in (
            ("agent-question.png", "mac-agent.png", AGENT_SHOWN_PT),
            ("board.png", "mac-board.png", None),
            ("chief-agent.png", "mac-chief.png", None),
            ("limits.png", "mac-limits.png", None),
            ("testing-machines.png", "mac-machines.png", None),
            ("first-run.png", "mac-first-run.png", None)):
        _save(_sheet(_page(layers / layer, points(layer), shown)), out / name)
    # The card's window is small and full of words, so it is drawn larger.
    _save(_sheet(_page(layers / "mac-card.png", points("mac-card.png"), None, CARD_RADIUS_PT,
                       CARD_PIXELS)), out / "card.png")

    canvas = _ground(WIDTH_PX, 1780)
    for index, name in enumerate(PHONE_LAYERS):
        phone, stand_in = _phone(phones, name, 720)
        gap = (WIDTH_PX - 3 * 720) // 4
        _place(canvas, phone, gap + index * (720 + gap), (1780 - phone.height) // 2, 0.8)
        if stand_in:
            extra["phone.png"]["stand_in"] = True
    _save(_sheet(canvas), out / "phone.png")
    return extra


def _phones(args) -> Path:
    return Path(args.phone) if args.phone else Path(args.work) / "layers"


def cmd_compose(args) -> None:
    layers = Path(args.work) / "layers"
    out = Path(args.out)
    manifest_path = out / "shots.json"
    extra = compose_images(layers, out, _phones(args))
    strip = json.loads((layers / "strip.json").read_text())
    digest = fixture_digest()
    manifest: dict[str, dict] = {}
    Image, *_ = _pil()
    for name, (alt, shows) in SHOTS.items():
        path = out / name
        with Image.open(path) as img:
            w, h = img.size
        entry = {"alt": alt, "shows": shows, "width_px": w, "height_px": h,
                 "display_width": min(DISPLAY_CAP, w // SCALE),
                 "bytes": path.stat().st_size, "fixture_sha256": digest}
        if name == "menubar-strip.png":
            entry["rung"] = strip["rung"]
        entry.update(extra.get(name) or {})
        manifest[name] = entry
    manifest_path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n")
    print(f"compose: {len(manifest)} pictures in {out}")


# --------------------------------------------------------------------------
# all — everything, with the running app watched throughout
# --------------------------------------------------------------------------

def _etime_seconds(text: str) -> int:
    days, _, rest = text.strip().rpartition("-")
    parts = [int(p) for p in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return int(days or 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def live_components() -> dict[int, str]:
    """Dark Army's settled processes by pid — a read-only `ps`, nothing else."""
    done = subprocess.run(["/bin/ps", "-axo", "pid=,etime=,command="],
                          capture_output=True, text=True, timeout=10, check=True)
    found = {}
    for line in done.stdout.splitlines():
        fields = line.strip().split(None, 2)
        if len(fields) < 3:
            continue
        pid, etime, command = fields
        if str(os.getpid()) == pid:
            continue
        if any(name in command for name in COMPONENTS) \
                and not any(name in command for name in PER_SESSION) \
                and _etime_seconds(etime) >= SETTLED_SECONDS:
            found[int(pid)] = command[:120]
    return found


def cmd_all(args) -> None:
    before = live_components()
    work = Path(args.work)
    tool = [sys.executable, str(Path(__file__).resolve())]
    common = ["--work", str(work), "--out", str(args.out)]
    # The day alone: the pictures already there are the ones being replaced.
    findings = fixture_findings(load_fixture(), run_time_denylist())
    if findings:
        raise ShotError("the demo day may not be drawn: " + "; ".join(findings))
    # The strip changes HOME and loads AppKit: its own process, always.
    done = subprocess.run(tool + ["strip"] + common)
    if done.returncode != 0:
        raise ShotError("the strip render failed")
    cmd_panel(args)
    cmd_compose(args)
    cmd_check(args)
    after = live_components()
    gone = sorted(set(before) - set(after))
    if gone:
        raise ShotError("a Dark Army process that was running before is gone: "
                        + ", ".join(f"{pid} {before[pid]}" for pid in gone))
    print(f"live app untouched: {len(before)} processes, same pids")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("check", "strip", "panel", "compose", "all"))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--work", default=None)
    parser.add_argument("--phone", default=None,
                        help="the folder holding the iPhone's own screens")
    args = parser.parse_args(argv)
    if args.work is None:
        args.work = tempfile.mkdtemp(prefix="dark-army-shots-")
    commands = {"check": cmd_check, "strip": cmd_strip, "panel": cmd_panel,
                "compose": cmd_compose, "all": cmd_all}
    started = time.monotonic()
    try:
        commands[args.command](args)
    except ShotError as exc:
        print(f"demo_shots: {exc}", file=sys.stderr)
        return 1
    if args.command == "all":
        print(f"done in {time.monotonic() - started:.0f}s (work files in {args.work})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
