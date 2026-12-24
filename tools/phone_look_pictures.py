#!/usr/bin/env python3
"""Pictures of the phone's new look, beside the drawings they came from.

Boots one simulator that is shut down, builds the phone's tests once, runs
one pictures test class for each variant (`--test`: `LookPicturesTests`, the
New look page, unless `TabsPicturesTests`, the tabs, the Menu and Search, is
named) and writes `index.html` with each picture beside its drawing. The `contrast` and `text` variants are set on the
simulator itself and put back afterwards. A simulator that is already booted
belongs to somebody else: it is refused, and only the one this run started is
shut down.

    python3 tools/suite_lock.py -- python3 tools/phone_look_pictures.py \\
        --device 'iPhone 17' --derived-data <dir> --drawings <dir> --out <dir>
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "ios/BobPhone.xcodeproj"
VARIANTS = ("glass", "solid", "contrast", "text")
LARGEST_TEXT = "accessibility-extra-extra-extra-large"

#: shot -> the drawings it was built from (the plan's table).
DRAWINGS = {
    "ask": ("agents-dashboard", "agents-agent-main"),
    "ask-undo": ("undo-rule", "agents-needs-you-verdict-hold"),
    "act": ("agents-brand-bar", "board-card-summary"),
    "act-question": ("agents-confirmations",),
    "lists": ("agents-dashboard",),
    "empty": ("shared-empty",),
    "look": (),
}
#: The same for `TabsPicturesTests`; a name with no drawing is marked.
TABS_DRAWINGS = {
    "dashboard": ("agents-dashboard", "agents-brand-bar"),
    "chief": ("chat-chief-tab",),
    "board": ("board-tab",),
    "agents": ("agents-fleet",),
    "search-empty": ("board-search",),
    "search-results": ("board-search",),
    "search-nothing": ("shared-empty",),
    "menu": ("menu-grid",),
    "link-panel": ("agents-link-details",),
    "not-sent": ("agents-queued-presses",),
    "label-clear": ("agents-brand-bar",),
    "label-not-sent": ("agents-brand-bar",),
    "label-away": ("agents-brand-bar",),
    "label-not-answering": ("agents-dashboard-offline",),
    "confirm": ("agents-confirmations",),
}

#: The same for `ChiefPicturesTests` (the chat drawings, and the message
#: field's own from `field-round-2`, handed in one folder).
CHIEF_DRAWINGS = {
    "chief-tab": ("chat-chief-tab",),
    "draft-keyboard-down": ("fz-a-rest",),
    "field-short": ("fz-a-short",),
    "field-long": ("fz-a-long",),
    "field-past-eight": ("fz-a-typing",),
    "field-full": ("fz-a-full",),
    "refused": ("fz-a-photo",),
    "field-long-375": ("fz-a-375",),
    "slash-list": ("chat-composer-more",),
    "voice": ("chat-voice",),
    "mic-off": ("chat-voice-refused",),
    "photos": ("chat-photos",),
    "off": ("chat-chief-off",),
    "starting": ("chat-chief-starting",),
    "empty": ("chat-empty",),
    "offline": ("chat-offline",),
    "questions": ("chat-chief-queue",),
    "questions-parts": ("chat-queue-parts",),
    "questions-sending": ("chat-queue-sending",),
    "questions-empty": ("chat-queue-empty",),
    "ask-question": ("chat-question-dock", "fz-a-ax"),
    "ask-permission": ("chat-permission-card",),
    "card-question": ("chat-question-card",),
    "card-briefing": ("chat-briefing-card",),
    "card-report": ("chat-report-card",),
    "folded-lines": ("chat-system-folds",),
    "reply": ("chat-reply",),
    "sent-message": ("chat-sent-message",),
    "working": ("chat-working",),
    "what-he-is-doing": ("chat-helper",),
    "history": ("chat-history",),
    "loading": ("chat-loading",),
    "failed": ("chat-loading-failed",),
    "lead-chat": ("chat-lead-agents",),
    "lead-picker": ("chat-lead-pages",),
    "no-lead": ("chat-lead-closed",),
    "scrolled-up": (),
    "scrolled-up-keyboard": (),
}

#: test class -> its shots and the index's heading.
TESTS = {
    "LookPicturesTests": (DRAWINGS, "New look, step 1"),
    "TabsPicturesTests": (TABS_DRAWINGS, "Tabs, Menu and search, step 2"),
    "ChiefPicturesTests": (CHIEF_DRAWINGS, "Chief Agent and leads, step 7. The keyboard "
                           "is a plain block: a test cannot draw it. The plus menu, "
                           "Snooze and the long-press menus are the system's and are "
                           "not drawn; their rows are checked by test"),
}

#: variant -> the drawing of the whole look it stands beside.
VARIANT_DRAWINGS = {"solid": "acc-solid", "contrast": "acc-contrast", "text": "acc-text"}

_NAME = re.compile(r"^(?P<shot>.+?)--(?P<scheme>dark|light)--(?P<variant>[a-z]+)"
                   r"(?:-(?P<page>\d+))?\.png$")


def run(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(list(args), check=True, **kwargs)


def read(*args: str) -> str:
    return run(*args, capture_output=True, text=True).stdout.strip()


def find_device(name: str) -> dict:
    listing = json.loads(read("xcrun", "simctl", "list", "devices", "available", "-j"))
    found = [d for devices in listing["devices"].values() for d in devices
             if name in (d["name"], d["udid"])]
    if not found:
        raise SystemExit(f"no simulator named {name!r}")
    idle = [d for d in found if d["state"] == "Shutdown"]
    if not idle:
        raise SystemExit(f"{name!r} is already booted; it is somebody's. "
                         "Name a simulator that is shut down.")
    return idle[0]


def xcodebuild(action: str, udid: str, derived: Path, *extra: str,
               env: dict | None = None) -> None:
    run("xcodebuild", action, "-project", str(PROJECT), "-scheme", "BobPhone",
        "-destination", f"platform=iOS Simulator,id={udid}",
        "-derivedDataPath", str(derived), "-skipPackagePluginValidation",
        "-quiet", *extra, env={**os.environ, **(env or {})})


def take(udid: str, derived: Path, out: Path, variant: str,
         test: str = "LookPicturesTests") -> None:
    contrast = read("xcrun", "simctl", "ui", udid, "increase_contrast")
    size = read("xcrun", "simctl", "ui", udid, "content_size")
    try:
        if variant == "contrast":
            run("xcrun", "simctl", "ui", udid, "increase_contrast", "enabled")
        if variant == "text":
            run("xcrun", "simctl", "ui", udid, "content_size", LARGEST_TEXT)
        xcodebuild("test-without-building", udid, derived,
                   f"-only-testing:BobPhoneTests/{test}",
                   env={"TEST_RUNNER_DARK_ARMY_LOOK_OUT": str(out),
                        "TEST_RUNNER_DARK_ARMY_LOOK_VARIANT": variant})
    finally:
        if variant == "contrast":
            run("xcrun", "simctl", "ui", udid, "increase_contrast",
                contrast if contrast in ("enabled", "disabled") else "disabled")
        if variant == "text":
            run("xcrun", "simctl", "ui", udid, "content_size",
                size if size and size != "unknown" else "large")


def write_index(out: Path, drawings: Path,
                test: str = "LookPicturesTests") -> None:
    shots, title = TESTS[test]
    pictures: dict = {}
    for path in sorted(out.glob("*.png")):
        match = _NAME.match(path.name)
        if match:
            key = (match["shot"], match["variant"], match["scheme"])
            pictures.setdefault(key, []).append((int(match["page"] or 1), path.name))

    def figure(src: str, caption: str) -> str:
        return (f'<figure><img loading="lazy" src="{html.escape(src)}">'
                f"<figcaption>{html.escape(caption)}</figcaption></figure>")

    body = [f"<!doctype html><meta charset=utf-8><title>{title}</title>",
            "<style>body{font:14px system-ui;background:#777;margin:16px}"
            "div{display:flex;gap:12px;flex-wrap:wrap;align-items:flex-start}"
            "figure{margin:0;width:268px}img{width:100%;border-radius:20px}"
            "h2{margin:28px 0 8px}</style>",
            "<h1>Built beside drawn</h1>"]
    for shot, names in shots.items():
        for variant in VARIANTS:
            for scheme in ("dark", "light"):
                pages = pictures.get((shot, variant, scheme))
                if not pages:
                    continue
                body.append(f"<h2>{shot} · {variant} · {scheme}</h2><div>")
                body += [figure(name, f"built, page {page}") for page, name in sorted(pages)]
                suffix = "--light.webp" if scheme == "light" else ".webp"
                extra = VARIANT_DRAWINGS.get(variant)
                for drawing in (*names, *((extra,) if extra else ())):
                    source = drawings / f"{drawing}{suffix}"
                    if source.is_file():
                        body.append(figure(os.path.relpath(source, out), f"drawn: {drawing}"))
                if not any((drawings / f"{d}{suffix}").is_file() for d in names):
                    body.append("<p>No exact drawing.</p>")
                body.append("</div>")
    (out / "index.html").write_text("\n".join(body) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--device", required=True, help="a shut-down simulator's name")
    parser.add_argument("--derived-data", required=True, type=Path)
    parser.add_argument("--drawings", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--test", choices=sorted(TESTS), default="LookPicturesTests")
    args = parser.parse_args()
    device = find_device(args.device)
    udid = device["udid"]
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.png"):
        if _NAME.match(old.name):
            old.unlink()
    derived = args.derived_data.resolve()
    run("xcrun", "simctl", "boot", udid)
    try:
        run("xcrun", "simctl", "bootstatus", udid, "-b")
        xcodebuild("build-for-testing", udid, derived)
        for variant in VARIANTS:
            print(f"pictures: {variant}", flush=True)
            take(udid, derived, out, variant, args.test)
    finally:
        run("xcrun", "simctl", "shutdown", udid)
    write_index(out, args.drawings.resolve(), args.test)
    print(f"{len(list(out.glob('*.png')))} pictures and index.html in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
