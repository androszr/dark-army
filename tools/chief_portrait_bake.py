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

* **The face** is the Androll portrait turned into a phosphor dot-matrix
  halftone: one dot per 7-pixel cell, its radius following the cell's
  brightness. No other portrait is drawn this way, so the face reads as the
  family's and the treatment as his alone.
* **The hood's shadow** is Captcha's, multiplied in under the dots, so the
  silhouette is the cast's.
* **The glitch streaks** are Overwatch's — his right half, thresholded —
  laid over the dots: Overwatch, Cipher's alter ego, leaves its mark.
* **The headset** is drawn on top: a band over the head and a boom to the
  mouth, because he is the one who talks to the person.
* **The rank**: three chevrons in the lower-right corner.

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

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "assets" / "portraits"
MASTER = ROOT / "assets" / "brand" / "chief-agent.png"
COPIES = (
    ROOT / "panel" / "Sources" / "BobPanel" / "Resources" / "brand" / "chief-agent.png",
    ROOT / "ios" / "BobPhone" / "Resources" / "brand" / "chief-agent.png",
)
SIZE = 512
CELL = 7
#: Dark Army's phosphor, the panel's `Theme.phosphor` / `phosphorBright`.
PHOSPHOR = (40, 255, 90)
BRIGHT = (170, 255, 190)
GROUND = (2, 8, 3)


def _luma(name: str) -> Image.Image:
    img = Image.open(SOURCES / f"{name}.png").convert("RGB").resize((SIZE, SIZE))
    # The portraits are green on black: the green channel is the picture.
    return img.split()[1]


def _halftone(face: Image.Image) -> Image.Image:
    out = Image.new("L", (SIZE, SIZE), 0)
    draw = ImageDraw.Draw(out)
    small = face.resize((SIZE // CELL + 1, SIZE // CELL + 1), Image.BILINEAR)
    for gy in range(small.height):
        for gx in range(small.width):
            v = small.getpixel((gx, gy)) / 255.0
            r = (CELL * 0.62) * (v ** 0.8)
            if r < 0.6:
                continue
            cx, cy = gx * CELL + CELL / 2, gy * CELL + CELL / 2
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=int(120 + 135 * v))
    return out


def _streaks(over: Image.Image) -> Image.Image:
    """Overwatch's glitch streaks: his bright, thin horizontal marks, right
    half only."""
    mask = over.point(lambda p: 255 if p > 150 else 0)
    mask = mask.filter(ImageFilter.MinFilter(1))
    half = Image.new("L", (SIZE, SIZE), 0)
    half.paste(mask.crop((SIZE // 2, 0, SIZE, SIZE)), (SIZE // 2, 0))
    return half


def _tint(gray: Image.Image, colour) -> Image.Image:
    solid = Image.new("RGB", (SIZE, SIZE), colour)
    black = Image.new("RGB", (SIZE, SIZE), (0, 0, 0))
    return Image.composite(solid, black, gray)


def bake() -> bytes:
    face = _luma("androll")
    hood = _luma("captcha").filter(ImageFilter.GaussianBlur(6))
    streaks = _streaks(_luma("overwatch"))

    dots = _halftone(face)
    # Captcha's hood as a soft vignette: the dots fade where her hood is dark.
    shade = hood.point(lambda p: int(90 + 165 * min(1.0, p / 120.0)))
    dots = ImageChops.multiply(dots, shade)

    img = Image.new("RGB", (SIZE, SIZE), GROUND)
    img = ImageChops.add(img, _tint(dots, PHOSPHOR))
    img = ImageChops.lighter(img, _tint(streaks.point(lambda p: p * 0.55), PHOSPHOR))

    # The headset: a band over the head and a boom to the mouth, with glow.
    layer = Image.new("L", (SIZE, SIZE), 0)
    d = ImageDraw.Draw(layer)
    d.arc((104, 58, 412, 420), start=192, end=348, fill=255, width=9)
    d.rounded_rectangle((88, 222, 128, 300), radius=12, fill=255)
    d.rounded_rectangle((388, 222, 428, 300), radius=12, fill=255)
    d.line((402, 296, 372, 360, 318, 380), fill=255, width=6, joint="curve")
    d.ellipse((300, 368, 326, 392), fill=255)
    glow = layer.filter(ImageFilter.GaussianBlur(7))
    img = ImageChops.add(img, _tint(glow.point(lambda p: p * 0.7), PHOSPHOR))
    img = ImageChops.lighter(img, _tint(layer, BRIGHT))

    # The rank: three chevrons, lower right.
    rank = Image.new("L", (SIZE, SIZE), 0)
    r = ImageDraw.Draw(rank)
    for i in range(3):
        y = 440 + i * 18
        r.line((424, y, 450, y - 14, 476, y), fill=255, width=6, joint="curve")
    img = ImageChops.add(img, _tint(rank.filter(ImageFilter.GaussianBlur(4)), PHOSPHOR))
    img = ImageChops.lighter(img, _tint(rank, BRIGHT))

    # Scanlines, as every portrait in the family has them.
    lines = Image.new("L", (SIZE, SIZE), 255)
    ld = ImageDraw.Draw(lines)
    for y in range(0, SIZE, 3):
        ld.line((0, y, SIZE, y), fill=205)
    img = ImageChops.multiply(img, Image.merge("RGB", (lines, lines, lines)))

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
