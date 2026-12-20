#!/usr/bin/env python3
"""Bake the Chief Agent's portrait from the cast's own portraits.

The Chief Agent is a persona, not a cast member: his face never rotates
onto another session, so it lives outside the cast roster
(`identity.NAMES` / `ART_ONLY`) in the brand folders, which both clients
already bundle as folder references:

    assets/brand/chief-agent.png                         the master
    panel/Sources/BobPanel/Resources/brand/chief-agent.png   byte copy
    ios/BobPhone/Resources/brand/chief-agent.png             byte copy

How it is made, so it reads as one of the cast and yet as nobody in it:

* **The face** is the Androll photograph, mirrored, so it is never the
  same picture as Androll's own tile.
* **The light** is the family's low key: the mids pulled down and a soft
  oval of light on the face, fading to black at the edges, as every cast
  portrait is lit.
* **The glitch streaks** are Overwatch's — his right half, thresholded —
  laid into the dark around the face: Overwatch, Cipher's alter ego,
  leaves its mark.
* **The colour** is the cast's green-on-black. No headset, no rank and no
  halftone: he is drawn as staff, like everybody else.

Pillow only, deterministic (no randomness), 512 x 512 RGB like every
portrait. Rerun after any source portrait changes:

    python tools/chief_portrait_bake.py
    python tools/chief_portrait_bake.py --check
"""

from __future__ import annotations

import argparse
import hashlib
import io
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "assets" / "portraits"
MASTER = ROOT / "assets" / "brand" / "chief-agent.png"
COPIES = (
    ROOT / "panel" / "Sources" / "BobPanel" / "Resources" / "brand" / "chief-agent.png",
    ROOT / "ios" / "BobPhone" / "Resources" / "brand" / "chief-agent.png",
)
SIZE = 512


def _luma(name: str) -> Image.Image:
    img = Image.open(SOURCES / f"{name}.png").convert("RGB").resize((SIZE, SIZE))
    # The portraits are green on black: the green channel is the picture.
    return img.split()[1]


def _streaks(over: Image.Image) -> Image.Image:
    """Overwatch's glitch streaks: his bright, thin horizontal marks, right
    half only."""
    mask = over.point(lambda p: 255 if p > 150 else 0)
    half = Image.new("L", (SIZE, SIZE), 0)
    half.paste(mask.crop((SIZE // 2, 0, SIZE, SIZE)), (SIZE // 2, 0))
    return half


def bake() -> bytes:
    face = ImageOps.mirror(_luma("androll"))
    # The family's low key: darker mids, crushed blacks.
    face = face.point(lambda p: int(255 * ((p / 255) ** 1.7)))
    # Light falls on the face and fades to black at the edges.
    light = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(light).ellipse((60, 20, 452, 500), fill=255)
    light = light.filter(ImageFilter.GaussianBlur(70))
    face = ImageChops.multiply(face, light.point(lambda p: int(70 + 185 * p / 255)))
    # Overwatch's streaks, only in the dark around the face.
    streaks = ImageChops.multiply(_streaks(_luma("overwatch")),
                                  ImageChops.invert(light))
    lum = ImageChops.lighter(face, streaks.point(lambda p: int(p * 0.6)))
    # Green on black, the cast's colour.
    img = Image.merge("RGB", (lum.point(lambda p: int(p * 0.18)), lum,
                              lum.point(lambda p: int(p * 0.12))))
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="verify the master and both copies agree")
    args = parser.parse_args(argv)
    if args.check:
        if not MASTER.exists():
            print(f"missing {MASTER}", file=sys.stderr)
            return 1
        want = hashlib.sha256(MASTER.read_bytes()).hexdigest()
        bad = [str(p) for p in COPIES
               if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != want]
        for p in bad:
            print(f"drift: {p}", file=sys.stderr)
        return 1 if bad else 0
    data = bake()
    for path in (MASTER, *COPIES):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"wrote {path.relative_to(ROOT)} ({len(data)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
