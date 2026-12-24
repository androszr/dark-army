#!/usr/bin/env python3
"""Pictures of the phone's new look, beside the drawings they came from.

Boots one simulator that is shut down, builds the phone's tests once, runs
one pictures entry for each variant (`--test`: `LookPicturesTests`, the
New look page, unless `TabsPicturesTests`, the tabs, the Menu and Search, or
`OutsidePictures`, the pages before the app and the tiles, is named) and writes `index.html` with each picture beside its drawing. The `contrast` and `text` variants are set on the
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

#: The same for the pages before the app, the tiles and the Lock Screen card.
OUTSIDE_DRAWINGS = {
    "lock": ("setup-lock",),
    "connecting": ("setup-connecting",),
    "pairing": ("setup-pairing",),
    "camera-off": ("setup-pairing-camera-off",),
    "bad-code": ("setup-pairing-error",),
    "notification-page": ("setup-permissions",),
    "un-paired": ("setup-unpaired",),
    "small-asking": ("out-widget-small",),
    "medium-asking": ("out-widget-medium",),
    "large-asking": ("out-widget-large",),
    "small-quiet": ("out-widget-small",),
    "medium-quiet": ("out-widget-medium",),
    "old-numbers": ("out-widget-states",),
    "not-connected": ("out-widget-states",),
    "circle": ("out-widget-circular",),
    "wide": ("out-widget-circular",),
    "chief": ("out-chief-widget",),
    "card-asking": ("out-live-lock-ask",),
    "card-quiet": ("out-live-lock-fleet",),
    "island-expanded": ("out-island-expanded",),
}

#: What no test can draw: named in the index beside its drawing.
DRAWN_BY_IOS = {
    "OutsidePictures": ("out-notification", "out-notification-actions", "out-controls",
                        "out-island-compact", "out-lease-reminder", "out-siri"),
}

#: entry -> its shots and the index's heading.
TESTS = {
    "LookPicturesTests": (DRAWINGS, "New look, step 1"),
    "TabsPicturesTests": (TABS_DRAWINGS, "Tabs, Menu and search, step 2"),
    "OutsidePictures": (OUTSIDE_DRAWINGS, "Lock, widgets and notifications, step 11"),
}

#: An entry whose classes stand in more than one target; every other entry is
#: one class of its own name in the app's tests.
TARGETS = {
    "OutsidePictures": ("BobPhoneTests/OutsidePicturesTests",
                        "BobPhoneWidgetTests/OutsideTilePicturesTests"),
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
                   *(f"-only-testing:{name}"
                     for name in TARGETS.get(test, (f"BobPhoneTests/{test}",))),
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
    for drawing in DRAWN_BY_IOS.get(test, ()):
        source = drawings / f"{drawing}.webp"
        body.append(f"<h2>{drawing}</h2><div><p>drawn by iOS, see the hand check</p>")
        if source.is_file():
            body.append(figure(os.path.relpath(source, out), f"drawn: {drawing}"))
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
