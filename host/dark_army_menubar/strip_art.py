"""The menu-bar strip's drawn art: the Cipher figure and the usage ring.

Both are vector, drawn by an `NSImage` drawing handler, so AppKit asks for
them again at whatever scale the screen wants: one image is sharp on a 1x
display and on Retina alike. They replace the 34x36 pixel-art PNGs (scaled
x12, then shrunk to 20pt — about 1.1 device pixels per art pixel, smeared at
every edge) and the two-row usage stack.

Everything drawn here resolves its own ink from `dark`, because an image has
no menu-bar appearance to resolve a dynamic colour against (see
`BobCompanionApp._strip_inks`). The figure is drawn in the bar's own ink, so
it is legible on a dark, light or tinted bar; only the laptop's terminal
lines, the waiting screen and the usage tiers carry colour.

The geometry is pure functions over plain numbers, so a test can pin every
pose and every arc without AppKit; only `cipher_image` and `ring_image` touch
it, and only on the main thread.
"""

from __future__ import annotations

# --- The Cipher figure -------------------------------------------------------
#
# Drawn on a 14 x 18 unit grid, y down (the drawing handler is flipped), and
# scaled so 18 units fill the strip's face height. A hood with the face
# opening and the laptop screen cut out of it, so the bar shows through both:
# the figure is one silhouette in the bar's ink, never a dark shape that
# vanishes on a dark bar.
CIPHER_BOX = (14.0, 18.0)

# Outlines as path commands: ("M", x, y), ("L", x, y), ("C", x1, y1, x2, y2,
# x, y), ("Z",). A peaked hood that narrows at the cheeks and flares into
# shoulders — without the flare the silhouette read as a tombstone.
HOOD = (
    ("M", 7.0, 0.6),
    ("C", 4.6, 1.2, 2.9, 3.6, 2.7, 6.6),
    ("L", 2.5, 8.6),
    ("C", 2.4, 9.6, 1.0, 10.2, 0.6, 11.4),
    ("L", 0.6, 17.4),
    ("L", 13.4, 17.4),
    ("L", 13.4, 11.4),
    ("C", 13.0, 10.2, 11.6, 9.6, 11.5, 8.6),
    ("L", 11.3, 6.6),
    ("C", 11.1, 3.6, 9.4, 1.2, 7.0, 0.6),
    ("Z",),
)
FACE = (
    ("M", 7.0, 3.2),
    ("C", 5.4, 3.2, 4.4, 4.8, 4.4, 6.6),
    ("L", 4.4, 9.4),
    ("L", 9.6, 9.4),
    ("L", 9.6, 6.6),
    ("C", 9.6, 4.8, 8.6, 3.2, 7.0, 3.2),
    ("Z",),
)
SCREEN = (1.8, 10.4, 10.4, 6.2, 0.8)           # x, y, w, h, corner radius
EYES_OPEN = ((5.3, 6.0, 1.1, 1.1), (7.6, 6.0, 1.1, 1.1))
EYES_SHUT = ((5.1, 6.5, 1.5, 0.45), (7.4, 6.5, 1.5, 0.45))
# The three terminal lines on the laptop: x, y, full width; 0.9 units tall.
LINES = ((3.0, 11.8, 6.4), (3.0, 13.4, 8.0), (3.0, 15.0, 4.4))
LINE_H = 0.9
ALERT_DOT = (12.6, 1.8, 1.3)                   # centre x, y, radius
SLEEP_Z = ((11.4, 0.3), (13.6, 0.3), (11.4, 2.5), (13.6, 2.5))
OFF_SLASH = ((0.4, 17.6), (13.6, 0.4))

# The working cycle. The strip ticks every ICON_TICK (0.2s), so one typing
# loop of eight frames is 1.6s, and the cycle is three loops long so the
# blink — one frame of shut eyes in the third loop's hold — comes every 4.8s
# rather than every loop, which read as a tic.
#
# Each loop types the three lines in turn, holds them, then dims them for a
# frame before the screen clears: stepped motion reads as typing, which is
# why this cadence is right for a terminal where it was wrong for a sway.
WORK_LOOP = (
    ((0.35, 0.0, 0.0), 1.0),
    ((0.70, 0.0, 0.0), 1.0),
    ((1.0, 0.30, 0.0), 1.0),
    ((1.0, 0.65, 0.0), 1.0),
    ((1.0, 1.0, 0.5), 1.0),
    ((1.0, 1.0, 1.0), 1.0),
    ((1.0, 1.0, 1.0), 1.0),
    ((1.0, 1.0, 1.0), 0.4),
)
WORK_FRAMES = len(WORK_LOOP) * 3
BLINK_FRAME = 2 * len(WORK_LOOP) + 6

# Terminal green, per bar: the art's own #5FD37A on a dark bar, a darker
# #1E9E4A on a light one so it holds contrast against white.
GREEN = {True: (0.373, 0.827, 0.478), False: (0.118, 0.620, 0.290)}

POSES = ("work", "attn", "idle", "off")


def work_pose(frame: int) -> tuple[tuple[float, float, float], float, bool]:
    """(how much of each line is typed, the lines' alpha, eyes open) for
    working frame `frame` (taken modulo the cycle)."""
    frame %= WORK_FRAMES
    typed, alpha = WORK_LOOP[frame % len(WORK_LOOP)]
    return typed, alpha, frame != BLINK_FRAME


def frame_name(pose: str, frame: int, dark: bool) -> str:
    """The cache key and strip-signature name of one drawn face."""
    variant = "dark" if dark else "light"
    if pose == "work":
        return f"cipher-work-{frame % WORK_FRAMES}-{variant}"
    return f"cipher-{pose}-{variant}"


def parse_frame_name(name: str) -> tuple[str, int, bool] | None:
    """`frame_name`'s inverse: (pose, frame, dark), or None for a name this
    module did not make."""
    parts = name.split("-")
    if len(parts) < 3 or parts[0] != "cipher" or parts[-1] not in ("dark", "light"):
        return None
    pose, dark = parts[1], parts[-1] == "dark"
    if pose not in POSES:
        return None
    if pose == "work":
        if len(parts) != 4 or not parts[2].isdigit():
            return None
        return pose, int(parts[2]), dark
    return (pose, 0, dark) if len(parts) == 3 else None


def cipher_size(height_pt: float) -> tuple[float, float]:
    """The face's size in points at a given height."""
    w, h = CIPHER_BOX
    return height_pt * w / h, height_pt


def _outline(commands, NSBezierPath, NSMakePoint):
    """An `NSBezierPath` from one of the outline command tuples above."""
    path = NSBezierPath.bezierPath()
    for op, *xy in commands:
        if op == "M":
            path.moveToPoint_(NSMakePoint(*xy))
        elif op == "L":
            path.lineToPoint_(NSMakePoint(*xy))
        elif op == "C":
            path.curveToPoint_controlPoint1_controlPoint2_(
                NSMakePoint(xy[4], xy[5]), NSMakePoint(xy[0], xy[1]),
                NSMakePoint(xy[2], xy[3]))
        else:
            path.closePath()
    return path


def cipher_image(pose: str, frame: int, dark: bool, height_pt: float, inks: dict):
    """One face of the figure as a resolution-independent `NSImage`.

    `inks` is `BobCompanionApp._strip_inks(dark)`; the figure takes `base`
    at 90% (a peer of the counts' `labelColor`), `crit` for the waiting
    screen and dot, and its own terminal green. Main thread only."""
    from AppKit import (
        NSImage, NSBezierPath, NSColor, NSMakeRect, NSAffineTransform,
        NSGraphicsContext, NSEvenOddWindingRule,
    )
    from Foundation import NSMakeSize, NSMakePoint

    w, h = cipher_size(height_pt)
    scale = h / CIPHER_BOX[1]
    ink = inks["base"].colorWithAlphaComponent_(0.9)
    green = NSColor.colorWithSRGBRed_green_blue_alpha_(*GREEN[bool(dark)], 1.0)

    def draw(_rect):
        NSGraphicsContext.saveGraphicsState()
        transform = NSAffineTransform.transform()
        transform.scaleBy_(scale)
        transform.concat()
        sx, sy, sw, sh, sr = SCREEN
        screen = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            NSMakeRect(sx, sy, sw, sh), sr, sr)

        if pose == "off":
            # Offline: the hood's outline, faint, struck through.
            outline = _outline(HOOD, NSBezierPath, NSMakePoint)
            outline.setLineWidth_(0.9)
            inks["base"].colorWithAlphaComponent_(0.4).setStroke()
            outline.stroke()
            slash = NSBezierPath.bezierPath()
            slash.moveToPoint_(NSMakePoint(*OFF_SLASH[0]))
            slash.lineToPoint_(NSMakePoint(*OFF_SLASH[1]))
            slash.setLineWidth_(1.0)
            inks["base"].colorWithAlphaComponent_(0.55).setStroke()
            slash.stroke()
            NSGraphicsContext.restoreGraphicsState()
            return True

        body = _outline(HOOD, NSBezierPath, NSMakePoint)
        body.appendBezierPath_(_outline(FACE, NSBezierPath, NSMakePoint))
        body.appendBezierPath_(screen)
        body.setWindingRule_(NSEvenOddWindingRule)
        ink.setFill()
        body.fill()

        if pose == "work":
            typed, alpha, eyes_open = work_pose(frame)
        else:
            typed, alpha, eyes_open = (0.0, 0.0, 0.0), 0.0, pose != "idle"
        ink.setFill()
        for x, y, ew, eh in (EYES_OPEN if eyes_open else EYES_SHUT):
            NSBezierPath.fillRect_(NSMakeRect(x, y, ew, eh))

        if pose == "work":
            green.colorWithAlphaComponent_(alpha).setFill()
            for (x, y, full), part in zip(LINES, typed):
                if part <= 0:
                    continue
                lw = max(LINE_H, full * part)
                NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                    NSMakeRect(x, y, lw, LINE_H), LINE_H / 2, LINE_H / 2).fill()
        elif pose == "attn":
            # Waiting: the screen lit red and a dot over the shoulder. Never
            # colour alone — the count beside it is the strip's red number.
            inks["crit"].setFill()
            screen.fill()
            cx, cy, r = ALERT_DOT
            NSBezierPath.bezierPathWithOvalInRect_(
                NSMakeRect(cx - r, cy - r, 2 * r, 2 * r)).fill()
        elif pose == "idle":
            z = NSBezierPath.bezierPath()
            z.moveToPoint_(NSMakePoint(*SLEEP_Z[0]))
            for point in SLEEP_Z[1:]:
                z.lineToPoint_(NSMakePoint(*point))
            z.setLineWidth_(0.6)
            inks["base"].colorWithAlphaComponent_(0.55).setStroke()
            z.stroke()
        NSGraphicsContext.restoreGraphicsState()
        return True

    return NSImage.imageWithSize_flipped_drawingHandler_(
        NSMakeSize(w, h), True, draw)


# --- The usage ring ----------------------------------------------------------
#
# Up to three concentric arcs in one 16pt circle, one per provider, each in a
# fixed lane so the lane is the legend: Claude outside, Grok in the middle,
# Codex inside. 16pt where the stack it replaces was 36.5pt.
RING_PT = 16.0
RING_STROKE = 1.75
RING_RADII = {"claude": 7.0, "grok": 4.75, "codex": 2.5}
# The shortest arc drawn for any non-zero reading, in degrees: at 1% the arc
# is a dot, but "some" and "none" must not render alike.
RING_MIN_DEGREES = 8.0


def ring_sweep(percent) -> float:
    """Degrees of arc for a reading; 0 for none or stale, 360 at or past
    100%."""
    if not isinstance(percent, (int, float)) or percent <= 0:
        return 0.0
    if percent >= 100:
        return 360.0
    return max(RING_MIN_DEGREES, 360.0 * float(percent) / 100.0)


def ring_image(rows, dark: bool, inks: dict, tier_of):
    """The usage ring as a resolution-independent `NSImage`.

    `rows` is `((brand, percent_or_None), ...)`, only providers with a
    reading; None is stale and draws a dashed lane with no arc. `tier_of`
    is `menu_format.usage_tier`: neutral ink below 75%, amber to 90%, red
    above — colour as an exception signal, abrupt on purpose. Each arc
    starts at twelve o'clock and runs clockwise. Main thread only."""
    from AppKit import NSImage, NSBezierPath
    from Foundation import NSMakeSize, NSMakePoint

    neutral = inks["base"].colorWithAlphaComponent_(0.7 if dark else 0.6)
    lanes = [(RING_RADII[brand], pct) for brand, pct in rows if brand in RING_RADII]
    centre = RING_PT / 2.0

    def draw(_rect):
        for radius, pct in lanes:
            track = NSBezierPath.bezierPath()
            track.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_(
                NSMakePoint(centre, centre), radius, 0.0, 360.0)
            track.setLineWidth_(RING_STROKE)
            if pct is None:
                track.setLineDash_count_phase_([1.2, 1.4], 2, 0.0)
                inks["ink3"].setStroke()
            else:
                inks["track"].setStroke()
            track.stroke()
            sweep = ring_sweep(pct)
            if not sweep:
                continue
            tier = tier_of(pct)
            (inks["crit"] if tier == "crit"
             else inks["warn"] if tier == "warn" else neutral).setStroke()
            arc = NSBezierPath.bezierPath()
            if sweep >= 360.0:
                arc.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_(
                    NSMakePoint(centre, centre), radius, 0.0, 360.0)
            else:
                arc.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
                    NSMakePoint(centre, centre), radius, 90.0, 90.0 - sweep, True)
            arc.setLineWidth_(RING_STROKE)
            arc.setLineCapStyle_(1)                # round
            arc.stroke()
        return True

    return NSImage.imageWithSize_flipped_drawingHandler_(
        NSMakeSize(RING_PT, RING_PT), False, draw)
