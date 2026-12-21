#!/usr/bin/env python3
"""Bake the staff portraits — the Chief Agent's and Lead Agents' four — from
the cast's own portraits.

The Chief Agent and the Lead Agents tabs are staff, not cast members: their
faces never rotate onto another session, so they live outside the cast roster
(`identity.NAMES` / `ART_ONLY`) in the brand folders, which both clients
already bundle as folder references:

    assets/brand/chief-agent.png                        the masters
    assets/brand/lead-{alpha,bravo,charlie,delta}.png
    panel/Sources/BobPanel/Resources/brand/…            byte copies
    ios/BobPhone/Resources/brand/…                      byte copies

How each is made, so it reads as one of the cast and yet as nobody in it:

* **The face** is two cast photographs blended half and half, then mirrored,
  so it is a new person and never the same picture as either source tile
  (`STAFF` names the pair for each). Androll is never a source: his face is
  the person's own, drawn on the map's You node.
* **The light** is the family's low key: the mids pulled down and a soft
  oval of light on the face, fading to black at the edges, as every cast
  portrait is lit.
* **The glitch streaks** are the sources' own, carried through the blend.
* **The colour** is the cast's green-on-black.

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
BRAND = ROOT / "assets" / "brand"
COPY_DIRS = (
    ROOT / "panel" / "Sources" / "BobPanel" / "Resources" / "brand",
    ROOT / "ios" / "BobPhone" / "Resources" / "brand",
)
# File name -> the two cast portraits blended into that face. Lead Agents'
# four follow `identity.LEAD_FACES` in order (Alpha, Bravo, Charlie, Delta).
STAFF: dict[str, tuple[str, str]] = {
    "chief-agent.png": ("cipher", "quiet"),
    "lead-alpha.png": ("hex", "quiet"),
    "lead-bravo.png": ("vex", "mira"),
    "lead-charlie.png": ("canon", "ledger"),
    "lead-delta.png": ("mira", "watch"),
}
SIZE = 512


def _luma(name: str) -> Image.Image:
    img = Image.open(SOURCES / f"{name}.png").convert("RGB").resize((SIZE, SIZE))
    # The portraits are green on black: the green channel is the picture.
    return img.split()[1]


def bake(pair: tuple[str, str]) -> bytes:
    face = ImageOps.mirror(Image.blend(_luma(pair[0]), _luma(pair[1]), 0.5))
    # The sources are already low key; stretch the blend back to the cast's
    # range (a half-and-half blend flattens the contrast), lift the mids a
    # little so the face reads at a 36pt tile.
    face = ImageOps.autocontrast(face, cutoff=1)
    face = face.point(lambda p: int(255 * ((p / 255) ** 0.85)))
    # Light falls on the face and fades to black at the edges.
    light = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(light).ellipse((50, 10, 462, 510), fill=255)
    light = light.filter(ImageFilter.GaussianBlur(70))
    lum = ImageChops.multiply(face, light.point(lambda p: int(110 + 145 * p / 255)))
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
        bad: list[str] = []
        for name in STAFF:
            master = BRAND / name
            if not master.exists():
                bad.append(f"missing {master}")
                continue
            want = hashlib.sha256(master.read_bytes()).hexdigest()
            bad += [f"drift: {d / name}" for d in COPY_DIRS
                    if not (d / name).exists()
                    or hashlib.sha256((d / name).read_bytes()).hexdigest() != want]
        for line in bad:
            print(line, file=sys.stderr)
        return 1 if bad else 0
    for name, pair in STAFF.items():
        data = bake(pair)
        for path in (BRAND / name, *(d / name for d in COPY_DIRS)):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            print(f"wrote {path.relative_to(ROOT)} ({len(data)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
