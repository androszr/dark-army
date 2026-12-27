"""The strip's drawn art (`strip_art`): the Cipher figure's poses and the
usage ring's geometry, pinned as plain numbers, then sampled from the real
drawings so each pose is proven to reach the pixels."""
import pytest

from dark_army_menubar import strip_art as art


# --- pure geometry -------------------------------------------------------------

def test_the_working_cycle_types_each_loop_and_blinks_once():
    loop = len(art.WORK_LOOP)
    assert art.WORK_FRAMES == 3 * loop
    blinks = [f for f in range(art.WORK_FRAMES) if not art.work_pose(f)[2]]
    assert blinks == [art.BLINK_FRAME]
    # Within a loop the lines only ever grow, then the last frame dims them.
    for line in range(3):
        typed = [art.work_pose(f)[0][line] for f in range(loop)]
        assert typed == sorted(typed), (line, typed)
    assert art.work_pose(0)[0][0] > 0           # something is on screen at once
    assert art.work_pose(loop - 1)[1] < 1.0     # the dim before the clear
    assert art.work_pose(art.WORK_FRAMES) == art.work_pose(0)


@pytest.mark.parametrize("pose,frame", [("work", 0), ("work", 23), ("attn", 0),
                                        ("idle", 0), ("off", 0)])
@pytest.mark.parametrize("dark", [True, False])
def test_frame_names_round_trip(pose, frame, dark):
    name = art.frame_name(pose, frame, dark)
    assert art.parse_frame_name(name) == (pose, frame, dark)


@pytest.mark.parametrize("name", ["dark-army-work-0", "cipher-work-x-dark",
                                  "cipher-nope-dark", "cipher-attn-0-dark",
                                  "cipher-work-3", ""])
def test_a_foreign_name_does_not_parse(name):
    assert art.parse_frame_name(name) is None


def test_every_drawn_point_sits_inside_the_box():
    """A point outside the 14 x 18 grid is clipped off the attachment."""
    w, h = art.CIPHER_BOX
    points = []
    for commands in (art.HOOD, art.FACE):
        for _op, *xy in commands:
            points += list(zip(xy[0::2], xy[1::2]))
    sx, sy, sw, sh, _r = art.SCREEN
    points += [(sx, sy), (sx + sw, sy + sh)]
    points += [(x + lw, y + art.LINE_H) for x, y, lw in art.LINES]
    cx, cy, r = art.ALERT_DOT
    points += [(cx + r, cy - r), *art.SLEEP_Z, *art.OFF_SLASH]
    for x, y in points:
        assert 0 <= x <= w and 0 <= y <= h, (x, y)
    # The lines stay on the screen.
    for x, y, lw in art.LINES:
        assert sx < x and x + lw < sx + sw and sy < y and y + art.LINE_H < sy + sh


def test_the_face_is_twenty_points_tall_and_narrower():
    w, h = art.cipher_size(20.0)
    assert h == 20.0 and 15.0 < w < 16.0


@pytest.mark.parametrize("pct,want", [(None, 0.0), (0, 0.0), (-3, 0.0),
                                      (0.5, art.RING_MIN_DEGREES),
                                      (50, 180.0), (100, 360.0), (140, 360.0)])
def test_ring_sweep(pct, want):
    assert art.ring_sweep(pct) == want


def test_the_ring_and_its_dot_stay_inside_the_circle():
    half = art.RING_PT / 2
    assert art.RING_RADIUS + art.RING_STROKE / 2 <= half
    assert art.RING_RADIUS + art.RING_DOT / 2 <= half + 0.3
    # Clockwise from twelve o'clock.
    assert art.dot_centre(0.0) == pytest.approx((half, half + art.RING_RADIUS))
    assert art.dot_centre(0.25) == pytest.approx((half + art.RING_RADIUS, half))


# --- the drawings ----------------------------------------------------------------

def _face(pose, frame=0, dark=False):
    pytest.importorskip("AppKit", reason="PyObjC not installed")
    from dark_army_menubar.app import BobCompanionApp
    return art.cipher_image(pose, frame, dark, 20.0, BobCompanionApp._strip_inks(dark))


def _at(img, x_art, y_art, scale=8):
    """(r, g, b, a) at an art-grid point (y down), sampled from the drawing
    rendered at `scale` device pixels per point — the image is vector, so it
    is asked to draw itself at that resolution rather than scaled up."""
    from AppKit import (NSBitmapImageRep, NSGraphicsContext, NSMakeRect,
                        NSCalibratedRGBColorSpace, NSCompositingOperationSourceOver)
    from Foundation import NSMakeSize
    size = img.size()
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, int(size.width * scale), int(size.height * scale), 8, 4, True, False,
        NSCalibratedRGBColorSpace, 0, 0)
    rep.setSize_(size)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(
        NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    img.drawInRect_fromRect_operation_fraction_(
        NSMakeRect(0, 0, size.width, size.height), NSMakeRect(0, 0, 0, 0),
        NSCompositingOperationSourceOver, 1.0)
    NSGraphicsContext.restoreGraphicsState()
    per_unit = rep.pixelsHigh() / art.CIPHER_BOX[1]
    c = rep.colorAtX_y_(int(x_art * per_unit), int(y_art * per_unit))
    return c.redComponent(), c.greenComponent(), c.blueComponent(), c.alphaComponent()


HOOD_POINT = (1.4, 16.5)        # the left shoulder, beside the laptop
SCREEN_MIDDLE = (7.0, 12.6)     # between the first two lines


@pytest.mark.parametrize("dark", [True, False])
def test_the_figure_is_drawn_in_the_bars_own_ink(dark):
    """Light on a dark bar, dark on a light one — the pixel-art hood was
    #3E434C on both and vanished on a dark bar."""
    r, g, b, a = _at(_face("work", 5, dark), *HOOD_POINT)
    assert a > 0.8
    assert (r > 0.8) is dark and abs(r - g) < 0.02 and abs(g - b) < 0.02


def test_the_working_screen_shows_green_lines():
    x, y, _w = art.LINES[0]
    r, g, b, a = _at(_face("work", 5, True), x + 1.0, y + art.LINE_H / 2)
    assert a > 0.8 and g > 0.6 and g > r + 0.2 and g > b + 0.2, (r, g, b)


def test_the_waiting_screen_is_lit_red():
    r, g, b, a = _at(_face("attn", 0, False), *SCREEN_MIDDLE)
    assert a > 0.8 and r > 0.8 and g < 0.4, (r, g, b)
    cx, cy, _r = art.ALERT_DOT
    r, g, b, a = _at(_face("attn", 0, False), cx, cy)
    assert a > 0.8 and r > 0.8 and g < 0.4, (r, g, b)


@pytest.mark.parametrize("pose", ["idle", "off"])
def test_a_resting_screen_lets_the_bar_through(pose):
    """The screen is cut out of the hood, so a resting figure shows the bar
    there rather than a dark slab."""
    assert _at(_face(pose, 0, True), *SCREEN_MIDDLE)[3] < 0.05


def test_the_offline_figure_is_an_outline():
    off = _face("off", 0, False)
    assert _at(off, 0.6, 14.0)[3] > 0.2          # on the outline
    assert _at(off, 2.0, 14.5)[3] < 0.05         # inside it, clear of the slash
    assert _at(_face("work", 0, False), 3.2, 9.0)[3] > 0.8   # filled when live


def test_the_blink_frame_shuts_the_eyes():
    ex, ey, ew, eh = art.EYES_OPEN[0]
    top = (ex + ew / 2, ey + 0.15)        # above the shut slit, inside an open eye
    assert _at(_face("work", 0, True), *top)[3] > 0.8
    assert _at(_face("work", art.BLINK_FRAME, True), *top)[3] < 0.05
