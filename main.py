#!/usr/bin/env python3
"""First Shift, Crooked Heart.

A tiny sleepy owl barista pours steamed milk into an oversized ceramic mug
and produces a hilariously lopsided latte heart.  Pure standard library:
the scene is rasterised by hand at 2x supersampling, downsampled, given a
soft vignette and encoded as a PNG with zlib.  Fully deterministic.
"""

import math
import os
import struct
import zlib

SS = 2                      # supersampling factor
W = H = 1024
SW = SH = W * SS
FB = bytearray(SW * SH * 3)


# --------------------------------------------------------------------------
# small colour helpers
# --------------------------------------------------------------------------
def C(hexstr):
    h = hexstr.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    return (int(a[0] + (b[0] - a[0]) * t),
            int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


def shade(col, f):
    return (max(0, min(255, int(col[0] * f))),
            max(0, min(255, int(col[1] * f))),
            max(0, min(255, int(col[2] * f))))


# --------------------------------------------------------------------------
# raster primitives (coordinates are in final 1024 space)
# --------------------------------------------------------------------------
def _span(sy, x0, x1, col):
    if sy < 0 or sy >= SH:
        return
    x0 = max(0, x0)
    x1 = min(SW, x1)
    if x1 <= x0:
        return
    i = (sy * SW + x0) * 3
    FB[i:i + (x1 - x0) * 3] = bytes(col) * (x1 - x0)


def poly(pts, col):
    """Scanline polygon fill."""
    sp = [(x * SS, y * SS) for x, y in pts]
    ys = [p[1] for p in sp]
    y0 = max(0, int(math.floor(min(ys))))
    y1 = min(SH - 1, int(math.ceil(max(ys))))
    n = len(sp)
    for sy in range(y0, y1 + 1):
        yc = sy + 0.5
        xs = []
        for i in range(n):
            x1, y1e = sp[i]
            x2, y2e = sp[(i + 1) % n]
            if (y1e <= yc < y2e) or (y2e <= yc < y1e):
                xs.append(x1 + (yc - y1e) * (x2 - x1) / (y2e - y1e))
        if len(xs) < 2:
            continue
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _span(sy, int(math.ceil(xs[i])), int(math.floor(xs[i + 1])), col)


def poly_vgrad(pts, top, bottom):
    """Polygon filled with a vertical gradient."""
    ys = [p[1] for p in pts]
    lo, hi = min(ys), max(ys)
    sp = [(x * SS, y * SS) for x, y in pts]
    y0 = max(0, int(math.floor(lo * SS)))
    y1 = min(SH - 1, int(math.ceil(hi * SS)))
    n = len(sp)
    for sy in range(y0, y1 + 1):
        t = (sy / SS - lo) / max(1.0, hi - lo)
        col = mix(top, bottom, max(0.0, min(1.0, t)))
        yc = sy + 0.5
        xs = []
        for i in range(n):
            x1, y1e = sp[i]
            x2, y2e = sp[(i + 1) % n]
            if (y1e <= yc < y2e) or (y2e <= yc < y1e):
                xs.append(x1 + (yc - y1e) * (x2 - x1) / (y2e - y1e))
        if len(xs) < 2:
            continue
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _span(sy, int(math.ceil(xs[i])), int(math.floor(xs[i + 1])), col)


def ellipse(cx, cy, rx, ry, col):
    scx, scy, srx, sry = cx * SS, cy * SS, rx * SS, ry * SS
    y0 = max(0, int(math.floor(scy - sry)))
    y1 = min(SH - 1, int(math.ceil(scy + sry)))
    for sy in range(y0, y1 + 1):
        dy = (sy + 0.5 - scy) / sry
        if dy <= -1.0 or dy >= 1.0:
            continue
        dx = srx * math.sqrt(1.0 - dy * dy)
        _span(sy, int(math.ceil(scx - dx)), int(math.floor(scx + dx)), col)


def circle(cx, cy, r, col):
    ellipse(cx, cy, r, r, col)


def ellipse_pts(cx, cy, rx, ry, rot=0.0, n=64, a0=0.0, a1=2 * math.pi):
    ca, sa = math.cos(rot), math.sin(rot)
    pts = []
    for i in range(n + 1):
        a = a0 + (a1 - a0) * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        pts.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return pts


def rellipse(cx, cy, rx, ry, rot, col):
    poly(ellipse_pts(cx, cy, rx, ry, rot, 72)[:-1], col)


def bez(p0, p1, p2, p3, n=28):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def ribbon(pts, widths, col, cap=True):
    """Thick polyline with per-point half-widths."""
    if isinstance(widths, (int, float)):
        widths = [widths] * len(pts)
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        if i == 0:
            dx, dy = pts[1][0] - x, pts[1][1] - y
        elif i == len(pts) - 1:
            dx, dy = x - pts[i - 1][0], y - pts[i - 1][1]
        else:
            dx, dy = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        w = widths[i]
        left.append((x + nx * w, y + ny * w))
        right.append((x - nx * w, y - ny * w))
    poly(left + right[::-1], col)
    if cap:
        circle(pts[0][0], pts[0][1], widths[0], col)
        circle(pts[-1][0], pts[-1][1], widths[-1], col)


def line(p0, p1, w, col):
    ribbon([p0, p1], w, col)


def arc(cx, cy, rx, ry, a0, a1, w, col, n=40):
    ribbon(ellipse_pts(cx, cy, rx, ry, 0.0, n, a0, a1), w, col)


def rrect(x, y, w, h, r, col):
    pts = []
    for cx, cy, a0 in ((x + w - r, y + r, -math.pi / 2), (x + w - r, y + h - r, 0.0),
                       (x + r, y + h - r, math.pi / 2), (x + r, y + r, math.pi)):
        for i in range(9):
            a = a0 + (math.pi / 2) * i / 8
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    poly(pts, col)


def layered_ellipse(cx, cy, rx, ry, dark, light, steps=26, shift=(-0.16, -0.20)):
    """Concentric ellipses drifting toward the light: cheap soft shading."""
    for i in range(steps):
        t = i / (steps - 1)
        s = 1.0 - 0.55 * t
        ellipse(cx + shift[0] * rx * t, cy + shift[1] * ry * t,
                rx * s, ry * s, mix(dark, light, t * t * 0.9 + t * 0.1))


def glow(cx, cy, r, base, light, steps=30):
    for i in range(steps):
        t = i / (steps - 1)
        rr = r * (1.0 - 0.92 * t)
        ellipse(cx, cy, rr, rr * 0.92, mix(base, light, t * t))


# --------------------------------------------------------------------------
# palette
# --------------------------------------------------------------------------
WALL_T = C("#f9e7c8")
WALL_B = C("#f2cf9f")
WOOD = C("#a9744a")
WOOD_D = C("#7d5233")
WOOD_L = C("#c08d5c")
BROWN = C("#8a5a38")
BROWN_D = C("#5f3c22")
BROWN_L = C("#b07c4e")
CREAM = C("#fdf0d5")
FACE = C("#fbe8c4")
APRON = C("#3e7d72")
APRON_D = C("#2c5c53")
APRON_L = C("#5b9a8d")
TERRA = C("#c65f3d")
TERRA_D = C("#9c4527")
TERRA_L = C("#e0845c")
COFFEE = C("#6b3d20")
COFFEE_D = C("#4c2913")
FOAM = C("#fff4de")
STEEL = C("#c9ccd2")
STEEL_D = C("#8d929c")
STEEL_L = C("#eef0f3")
INK = C("#3a2415")
PINK = C("#f2a18c")
AMBER = C("#e09a2e")


# --------------------------------------------------------------------------
# background: cozy morning cafe
# --------------------------------------------------------------------------
def background():
    # wall, vertical gradient
    for sy in range(SH):
        t = sy / SH
        col = mix(WALL_T, WALL_B, t)
        _span(sy, 0, SW, col)

    # --- arched window, morning light (left) ---
    wx0, wx1, wy0, wy1 = 46, 372, 64, 588
    arch = []
    for i in range(25):
        a = math.pi + math.pi * i / 24
        arch.append(((wx0 + wx1) / 2 + (wx1 - wx0) / 2 * math.cos(a),
                     wy0 + 150 + 150 * math.sin(a)))
    arch += [(wx1, wy1), (wx0, wy1)]
    # frame
    frame = [(x + (14 if x > (wx0 + wx1) / 2 else -14), y - (10 if y < wy1 else 12))
             for x, y in arch]
    poly(frame, C("#8a5f3d"))
    poly_vgrad(arch, C("#bfe0ea"), C("#fdeec9"))
    # sun + soft glow
    glow(150, 235, 82, C("#f7e3b4"), C("#fff6d8"), 22)
    circle(150, 235, 44, C("#fff3c4"))
    circle(150, 235, 36, C("#ffedb0"))
    # distant rooftops
    poly([(wx0, 520), (110, 468), (170, 520), (225, 482), (285, 528),
          (330, 496), (wx1, 532), (wx1, wy1), (wx0, wy1)], C("#d9a877"))
    poly([(wx0, 552), (140, 512), (240, 556), (320, 524), (wx1, 556),
          (wx1, wy1), (wx0, wy1)], C("#c08a5c"))
    # window mullions
    line(((wx0 + wx1) / 2, wy0 + 6), ((wx0 + wx1) / 2, wy1), 7, C("#8a5f3d"))
    line((wx0, 360), (wx1, 360), 7, C("#8a5f3d"))
    # sill
    rrect(wx0 - 22, wy1, wx1 - wx0 + 44, 26, 10, C("#96683f"))
    # tiny plant on the sill
    poly([(74, wy1), (122, wy1), (114, wy1 - 42), (82, wy1 - 42)], TERRA)
    for dx, dy, r in ((-16, -66, 20), (2, -84, 24), (20, -64, 19), (-4, -52, 17)):
        circle(98 + dx, wy1 + dy, r, C("#5d8a52"))
    circle(90, wy1 - 78, 12, C("#77a568"))

    # --- hanging pendant lamps (right) ---
    for lx, ly, s in ((742, 168, 1.0), (918, 118, 0.78)):
        glow(lx, ly + 46 * s, 150 * s, mix(WALL_T, C("#ffdf9e"), 0.35),
             C("#ffe9b0"), 24)
        line((lx, 0), (lx, ly), 4, C("#6b4a2f"))
        poly([(lx - 62 * s, ly + 52 * s), (lx + 62 * s, ly + 52 * s),
               (lx + 26 * s, ly), (lx - 26 * s, ly)], C("#37544e"))
        ellipse(lx, ly + 52 * s, 62 * s, 13 * s, C("#2c443f"))
        ellipse(lx, ly + 56 * s, 34 * s, 10 * s, C("#ffd98a"))
        circle(lx, ly + 62 * s, 15 * s, C("#ffe9ae"))

    # --- little shelf with jars (right wall) ---
    rrect(812, 330, 186, 16, 6, C("#96683f"))
    for jx, jw, jh, jc in ((830, 42, 62, C("#7a4a28")), (886, 38, 50, C("#a8763e")),
                           (936, 44, 68, C("#5f3c22"))):
        rrect(jx, 330 - jh, jw, jh, 8, jc)
        rrect(jx - 3, 330 - jh - 12, jw + 6, 14, 6, C("#c9a15e"))
        for bx in range(jx + 9, jx + jw - 4, 13):
            ellipse(bx, 330 - jh + 22, 5, 7, shade(jc, 1.35))



def heart_polygon(cx, cy, scale, crooked=1.0, squash=0.42, rot=0.30):
    """Latte heart.  crooked=1 warps the right lobe small and droopy and
    drags the point sideways, then the whole thing is tilted and squashed
    to lie on the coffee surface."""
    pts = []
    for i in range(90):
        t = 2 * math.pi * i / 90
        x = 16 * math.sin(t) ** 3
        y = (13 * math.cos(t) - 5 * math.cos(2 * t)
             - 2 * math.cos(3 * t) - math.cos(4 * t))
        if crooked:
            if x > 0:                       # right lobe: smaller, drooping
                x *= 1.0 - 0.38 * crooked
                y -= 3.4 * crooked * (x / 16.0)
            else:                           # left lobe: proudly oversized
                x *= 1.0 + 0.10 * crooked
                y += 1.2 * crooked
            if y < -6:                      # point dragged off-centre
                x += crooked * 3.2 * (-y - 6) / 11.0
        pts.append((x * scale, -y * scale))
    ca, sa = math.cos(rot), math.sin(rot)
    out = []
    for x, y in pts:
        rx = x * ca - y * sa
        ry = (x * sa + y * ca) * squash
        out.append((cx + rx, cy + ry))
    return out


# --------------------------------------------------------------------------
# the owl
# --------------------------------------------------------------------------
def owl():
    cx = 405
    # ear tufts, ruffled: messy spikes behind the body
    for sgn in (-1, 1):
        bx = cx + sgn * 168
        spikes = [(bx, 312), (bx + sgn * 52, 196), (bx + sgn * 26, 282),
                  (bx + sgn * 78, 232), (bx + sgn * 38, 310),
                  (bx + sgn * 66, 292), (bx + sgn * 16, 348)]
        poly(spikes, BROWN_D)
        spikes2 = [(x - sgn * 8, y + 16) for x, y in spikes]
        poly(spikes2, BROWN)
    # stray head feathers
    for dx, ang in ((-38, -0.85), (2, -0.25), (46, 0.45)):
        tip = (cx + dx + 30 * math.sin(ang), 228 - 32 * math.cos(ang))
        ribbon([(cx + dx, 244), (cx + dx + 14 * math.sin(ang), 226), tip],
               [13, 10, 4], BROWN)

    # body: layered shading, light from upper left
    layered_ellipse(cx, 505, 258, 292, shade(BROWN, 0.72), BROWN_L, 30,
                    shift=(-0.13, -0.16))
    # feather scallops low on the body sides
    for row in range(4):
        yy = 640 + row * 44
        for k in range(7):
            xx = cx - 190 + k * 62 + (30 if row % 2 else 0)
            if abs(xx - cx) < 120:
                continue
            arc(xx, yy, 30, 22, 0.15 * math.pi, 0.85 * math.pi, 4.5,
                shade(BROWN, 0.8), 18)

    # face disc: two cream lobes
    layered_ellipse(cx - 84, 402, 118, 128, shade(FACE, 0.88), C("#fff6e0"),
                    18, shift=(-0.10, -0.14))
    layered_ellipse(cx + 84, 402, 118, 128, shade(FACE, 0.88), C("#fff6e0"),
                    18, shift=(-0.10, -0.14))
    ellipse(cx, 478, 92, 74, FACE)

    # blush
    rellipse(cx - 150, 492, 40, 24, -0.25, PINK)
    rellipse(cx + 150, 492, 40, 24, 0.25, PINK)
    rellipse(cx - 150, 492, 27, 15, -0.25, shade(PINK, 1.08))
    rellipse(cx + 150, 492, 27, 15, 0.25, shade(PINK, 1.08))

    # ---- eyes ----
    # right eye (viewer right): wide, focused down-right on the mug
    ex, ey = cx + 88, 402
    circle(ex, ey, 57, C("#fffaf0"))
    circle(ex, ey, 57, C("#fffaf0"))
    arc(ex, ey, 57, 57, 0, 2 * math.pi, 5, shade(BROWN_D, 1.05), 48)
    circle(ex + 14, ey + 16, 38, AMBER)
    circle(ex + 14, ey + 16, 38, AMBER)
    circle(ex + 17, ey + 19, 21, INK)
    circle(ex + 4, ey + 2, 10, C("#ffffff"))
    circle(ex + 28, ey + 30, 5, C("#ffffff"))
    # raised, earnest brow
    ribbon(bez((ex - 52, ey - 74), (ex - 16, ey - 96), (ex + 30, ey - 94),
               (ex + 56, ey - 66), 20), 10, BROWN_D)

    # left eye: half-shut, heavy lid, lashes
    ex, ey = cx - 88, 402
    circle(ex, ey, 57, C("#fffaf0"))
    arc(ex, ey, 57, 57, 0, 2 * math.pi, 5, shade(BROWN_D, 1.05), 48)
    circle(ex + 8, ey + 22, 36, AMBER)
    circle(ex + 11, ey + 26, 19, INK)
    circle(ex - 2, ey + 16, 8, C("#ffffff"))
    # the drooping lid: covers the top ~62% of the eye
    lid = []
    for i in range(25):
        a = math.pi + math.pi * i / 24
        lid.append((ex + 59 * math.cos(a), ey + 59 * math.sin(a)))
    for i in range(25):
        t = i / 24
        x = ex + 59 - 118 * t
        y = ey - 4 + 20 * math.sin(math.pi * t)       # sagging lid line
        lid.append((x, y))
    poly(lid, mix(BROWN, FACE, 0.45))
    # lid crease + lash line
    ribbon([(ex + 59 - 118 * (i / 24),
             ey - 4 + 20 * math.sin(math.pi * i / 24)) for i in range(25)],
           6.5, BROWN_D)
    for lx, ang in ((-44, 0.7), (-16, 0.25), (14, -0.15), (42, -0.55)):
        ly = ey - 4 + 20 * math.sin(math.pi * (lx + 59) / 118)
        line((ex + lx, ly + 4),
             (ex + lx + 20 * math.sin(ang), ly + 24), 5.5, BROWN_D)
    # sleepy brow, slanted down
    ribbon(bez((ex - 56, ey - 58), (ex - 14, ey - 84), (ex + 34, ey - 80),
               (ex + 58, ey - 52), 20), 10, BROWN_D)

    # beak: small, slightly open with concentration
    poly([(cx - 30, 470), (cx + 30, 470), (cx + 6, 512), (cx - 4, 514)],
         C("#e8913a"))
    poly([(cx - 30, 470), (cx + 30, 470), (cx + 2, 492)], C("#f4a94e"))
    ellipse(cx + 1, 510, 10, 6, C("#b95f2a"))     # tiny open mouth shadow

    # ---- apron ----
    # neck strap + shoulder straps
    ribbon(bez((cx - 104, 562), (cx - 70, 540), (cx + 70, 540), (cx + 104, 562), 24),
           8, APRON)
    # bib + skirt as one rounded shape
    apron_pts = (bez((cx - 108, 540), (cx - 150, 640), (cx - 158, 760),
                     (cx - 150, 872), 22)
                 + bez((cx - 150, 872), (cx - 60, 896), (cx + 60, 896),
                       (cx + 150, 872), 18)[1:]
                 + bez((cx + 150, 872), (cx + 158, 760), (cx + 150, 640),
                       (cx + 108, 540), 22)[1:]
                 + bez((cx + 108, 540), (cx + 40, 566), (cx - 40, 566),
                       (cx - 108, 540), 16)[1:])
    poly(apron_pts, APRON_D)
    inner = [(cx + (x - cx) * 0.94, y - 6) for x, y in apron_pts]
    poly(inner, APRON)
    # soft highlight down the left of the apron
    hl = [(cx + (x - cx) * 0.80 - 26, y - 10) for x, y in apron_pts]
    poly(hl, mix(APRON, APRON_L, 0.45))
    poly([(cx + (x - cx) * 0.62 - 34, y - 14) for x, y in apron_pts],
         mix(APRON, APRON_L, 0.8))
    # waist band + bow at the side
    ribbon(bez((cx - 152, 712), (cx - 60, 736), (cx + 60, 736), (cx + 152, 712), 24),
           15, APRON_D)
    pass  # waist bow is drawn after the left wing, below
    # pocket with stitching and a tiny crooked-heart emblem
    rrect(cx - 78, 756, 156, 104, 18, APRON_D)
    rrect(cx - 70, 764, 140, 88, 14, mix(APRON, APRON_D, 0.35))
    for sx in range(cx - 58, cx + 62, 18):
        line((sx, 776), (sx + 9, 776), 3.5, C("#cfe4d8"))
        line((sx, 840), (sx + 9, 840), 3.5, C("#cfe4d8"))
    poly(heart_polygon(cx, 808, 1.55, crooked=0.9, squash=1.0, rot=0.30),
         C("#f6c177"))
    # a spoon peeking from the pocket
    line((cx + 52, 770), (cx + 78, 716), 7, STEEL_D)
    rellipse(cx + 82, 706, 15, 21, 0.5, STEEL)
    rellipse(cx + 80, 704, 9, 14, 0.5, STEEL_L)

    # ---- left wing: droopy, resting toward the counter ----
    wing = (bez((cx - 196, 540), (cx - 292, 610), (cx - 300, 740),
                (cx - 238, 838), 24)
            + bez((cx - 238, 838), (cx - 196, 872), (cx - 158, 850),
                  (cx - 158, 780), 16)[1:]
            + bez((cx - 158, 780), (cx - 166, 660), (cx - 168, 580),
                  (cx - 196, 540), 18)[1:])
    poly(wing, shade(BROWN, 0.78))
    wing2 = [(cx - 196 + (x - (cx - 196)) * 0.82, y - 8) for x, y in wing]
    poly(wing2, BROWN)
    for i in range(4):      # feather separations at the tip
        arc(cx - 238 + i * 8, 696 + i * 34, 42, 34,
            0.15 * math.pi, 0.8 * math.pi, 5, shade(BROWN, 0.8), 20)
    # apron waist bow, tied at the side over the wing
    rellipse(cx - 196, 716, 38, 21, -0.6, APRON_D)
    rellipse(cx - 188, 754, 34, 19, 0.7, APRON_D)
    rellipse(cx - 198, 712, 26, 13, -0.6, APRON)
    circle(cx - 168, 730, 14, APRON_L)


def right_wing_and_pitcher():
    """Wing reaching right, gripping a tilted steel milk pitcher."""
    cx = 405
    # upper arm / wing blob from body to pitcher
    wing = (bez((cx + 170, 560), (cx + 310, 512), (cx + 404, 486),
                (cx + 452, 516), 24)
            + bez((cx + 452, 516), (cx + 440, 584), (cx + 340, 624),
                  (cx + 250, 636), 18)[1:]
            + bez((cx + 250, 636), (cx + 196, 642), (cx + 168, 612),
                  (cx + 170, 560), 16)[1:])
    poly(wing, shade(BROWN, 0.78))
    poly([(cx + 170 + (x - (cx + 170)) * 0.9, y - 7) for x, y in wing], BROWN)
    for i in range(3):
        arc(cx + 268 + i * 44, 566 + i * 6, 40, 30,
            0.05 * math.pi, 0.8 * math.pi, 5, shade(BROWN, 0.72), 18)

    # --- pitcher, tilted toward the mug (spout low-left) ---
    # local frame: origin at pitcher centre, rotated -38 degrees
    px, py, rot = 792, 492, -0.66
    ca, sa = math.cos(rot), math.sin(rot)

    def T(x, y):
        return (px + x * ca - y * sa, py + x * sa + y * ca)

    # handle (behind body): arc on the right side
    handle = [T(58 + 46 * math.cos(a), -6 + 58 * math.sin(a))
              for a in [(-1.15 + 2.3 * i / 24) for i in range(25)]]
    ribbon(handle, 13, STEEL_D)
    ribbon(handle, 8, STEEL)
    # body: tapered jug
    body = [T(-72, -64), T(66, -64), T(52, 78), T(-52, 78)]
    poly(body, STEEL_D)
    poly([T(-72, -64), T(30, -64), T(20, 78), T(-52, 78)], STEEL)
    poly([T(-58, -64), T(-6, -64), T(-12, 78), T(-44, 78)], STEEL_L)
    poly([T(38, -64), T(66, -64), T(52, 78), T(30, 78)], shade(STEEL, 0.82))
    # base rim
    poly([T(-52, 62), T(52, 62), T(52, 78), T(-52, 78)], STEEL_D)
    # spout: pinched lip on the pouring side
    poly([T(-72, -64), T(-112, -34), T(-66, -18)], STEEL)
    poly([T(-72, -64), T(-112, -34), T(-80, -40)], STEEL_L)
    # rim + milk surface inside, sloshing toward the spout
    rim = [T(-72 + 138 * i / 40, -64 - 15 * math.sin(math.pi * i / 40))
           for i in range(41)]
    rim += [T(66 - 138 * i / 40, -64 + 17 * math.sin(math.pi * i / 40))
            for i in range(41)]
    poly(rim, STEEL_D)
    milk = [T(-64 + 122 * i / 40, -63 - 12 * math.sin(math.pi * i / 40))
            for i in range(41)]
    milk += [T(58 - 122 * i / 40, -63 + 14 * math.sin(math.pi * i / 40))
             for i in range(41)]
    poly(milk, FOAM)
    # wing tip wrapping the handle: one connected blob + feather grooves
    rellipse(842, 508, 46, 74, 0.35, shade(BROWN, 0.86))
    rellipse(834, 500, 36, 62, 0.35, BROWN)
    for i in range(3):
        arc(826 + i * 6, 462 + i * 40, 30, 22, -0.4, 1.9, 5,
            shade(BROWN, 0.7), 20)
    # thumb feather hooked over the top of the handle
    rellipse(824, 432, 38, 18, 0.55, BROWN)
    arc(818, 428, 26, 14, 3.4, 5.9, 4.5, shade(BROWN, 0.7), 16)

    # spout tip in world space (for the milk stream)
    return T(-112, -34)


# --------------------------------------------------------------------------
# counter, mug, latte art
# --------------------------------------------------------------------------
def counter():
    # counter top plane + front face
    poly([(0, 884), (1024, 884), (1024, 1024), (0, 1024)], WOOD_D)
    poly([(0, 884), (1024, 884), (1024, 946), (0, 946)], WOOD)
    poly([(0, 884), (1024, 884), (1024, 902), (0, 902)], WOOD_L)
    for gx in range(60, 1024, 150):
        line((gx, 946), (gx - 26, 1024), 4, shade(WOOD_D, 0.82))
    line((0, 946), (1024, 946), 5, shade(WOOD_D, 0.8))
    # wood grain strokes on the top
    for i, (gx, gy, gl) in enumerate(((90, 918, 130), (330, 926, 110),
                                      (880, 920, 120), (180, 936, 90),
                                      (760, 934, 100))):
        ribbon(bez((gx, gy), (gx + gl * 0.4, gy - 5), (gx + gl * 0.7, gy + 5),
                   (gx + gl, gy), 16), 3.5, shade(WOOD, 0.82))


def mug_and_latte(spout):
    mx, top_y = 668, 700
    rx, ry = 228, 66
    # soft shadow + saucer
    ellipse(mx + 16, 962, 262, 40, shade(WOOD, 0.72))
    ellipse(mx, 950, 268, 44, shade(C("#f3e2c2"), 0.86))
    ellipse(mx, 942, 268, 44, C("#f7ead0"))
    ellipse(mx, 942, 196, 30, C("#ecd9b4"))

    # handle (behind body edge, right side)
    arc(mx + rx - 6, 812, 86, 92, -1.25, 1.25, 30, TERRA_D, 40)
    arc(mx + rx - 6, 812, 86, 92, -1.25, 1.25, 20, TERRA, 40)
    arc(mx + rx - 14, 800, 86, 92, -1.1, 0.4, 8, TERRA_L, 24)

    # body: rounded trapezoid, shaded in vertical bands
    body = (bez((mx - rx, top_y), (mx - rx + 6, 830), (mx - rx + 34, 922),
                (mx - 150, 946), 24)
            + bez((mx - 150, 946), (mx - 60, 962), (mx + 60, 962),
                  (mx + 150, 946), 16)[1:]
            + bez((mx + 150, 946), (mx + rx - 34, 922), (mx + rx - 6, 830),
                  (mx + rx, top_y), 24)[1:])
    poly(body, TERRA_D)
    band = [(mx + (x - mx) * 0.93 - 8, y) for x, y in body]
    poly(band, TERRA)
    band = [(mx + (x - mx) * 0.72 - 34, y) for x, y in body]
    poly(band, mix(TERRA, TERRA_L, 0.55))
    band = [(mx + (x - mx) * 0.46 - 52, y) for x, y in body]
    poly(band, mix(TERRA, TERRA_L, 0.85))
    # cream stripe + dots around the mug
    stripe = (bez((mx - rx + 14, 806), (mx - 120, 836), (mx + 120, 836),
                  (mx + rx - 14, 806), 24)
              + bez((mx + rx - 14, 842), (mx + 120, 872), (mx - 120, 872),
                    (mx - rx + 14, 842), 24)[1:])
    poly(stripe, C("#f7ead0"))
    for i in range(7):
        dx = mx - 168 + i * 56
        dy = 824 + 16 * math.cos((dx - mx) / rx * math.pi / 2)
        circle(dx, dy, 9, TERRA)

    # rim + coffee surface
    ellipse(mx, top_y, rx, ry, shade(TERRA_L, 1.05))
    ellipse(mx, top_y, rx - 16, ry - 10, C("#f7ead0"))
    ellipse(mx, top_y, rx - 30, ry - 16, COFFEE_D)
    ellipse(mx - 8, top_y - 3, rx - 44, ry - 21, COFFEE)
    # crema swirls
    arc(mx - 96, top_y + 8, 74, 20, 0.2, 2.6, 7, C("#8a5a30"), 30)
    arc(mx + 118, top_y - 12, 62, 17, 3.4, 5.9, 7, C("#8a5a30"), 30)
    arc(mx + 30, top_y + 26, 92, 18, 0.4, 2.2, 6, C("#7c4c26"), 30)

    # ---- the crooked heart: the punchline, big and unmistakable ----
    hx, hy = mx - 2, top_y - 2
    poly(heart_polygon(hx, hy + 3, 8.6, crooked=1.15, squash=0.42, rot=0.34),
         C("#d9b57e"))
    poly(heart_polygon(hx, hy, 8.15, crooked=1.15, squash=0.42, rot=0.34), FOAM)
    # foam swirl lines so the lobes read as poured milk, not a sticker
    arc(hx - 62, hy - 14, 44, 15, 3.3, 5.9, 5, C("#ecd9b4"), 24)
    arc(hx + 58, hy - 4, 28, 10, 3.5, 5.8, 5, C("#ecd9b4"), 20)
    # foam highlight blob on the big lobe
    rellipse(hx - 74, hy - 22, 34, 11, -0.35, C("#ffffff"))
    # a few stray foam dots trailing from the small lobe
    for dx, dy, r in ((128, -6, 10), (152, 8, 7), (104, 20, 6), (-140, 16, 7)):
        ellipse(hx + dx, hy + dy, r, r * 0.55, FOAM)

    # ---- milk stream from spout to the heart's notch ----
    sx, sy = spout
    tx, ty = hx + 26, hy - 26
    stream = bez((sx, sy), (sx - 26, sy + 74), (tx + 34, ty - 96), (tx, ty), 30)
    widths = [10.5 - 5.5 * (i / 30) for i in range(31)]
    ribbon(stream, [w + 3 for w in widths], C("#e9dcc0"))
    ribbon(stream, widths, C("#fffaf0"))
    # splash ripple where it lands
    arc(tx, ty + 6, 40, 13, 0.15, math.pi - 0.15, 6, FOAM, 24)
    arc(tx, ty + 8, 62, 19, 0.3, math.pi - 0.3, 5, mix(FOAM, COFFEE, 0.35), 24)
    for dx, dy, r in ((-34, -16, 6), (30, -22, 5), (8, -34, 4)):
        circle(tx + dx, ty + dy, r, C("#fffaf0"))

    # steam: two short pale wisps just above the coffee, left of the stream
    for ox, ph in ((-168, 0.0), (-116, 1.6)):
        pts = []
        for i in range(25):
            t = i / 24
            pts.append((mx + ox + 16 * math.sin(ph + t * 3.6),
                        top_y - 30 - 74 * t))
        ribbon(pts, [6.5 * (1 - t * 0.55) for t in
                     [i / 24 for i in range(25)]],
               mix(WALL_B, C("#ffffff"), 0.5))


def foreground_props():
    # croissant on a small plate, bottom left
    ellipse(168, 962, 128, 30, shade(WOOD, 0.72))
    ellipse(168, 950, 130, 32, C("#f7ead0"))
    ellipse(168, 946, 96, 22, C("#ecd9b4"))
    for dx, dy, r, rot in ((-66, 8, 34, 0.5), (-34, -12, 42, 0.25),
                           (4, -20, 46, 0.0), (42, -12, 42, -0.25),
                           (74, 8, 34, -0.5)):
        rellipse(168 + dx, 928 + dy, r, r * 0.72, rot, C("#c98a45"))
        rellipse(164 + dx, 922 + dy, r * 0.72, r * 0.5, rot, C("#e0aa5e"))
    for dx in (-40, -4, 34):
        arc(168 + dx, 906, 20, 26, 0.3, 2.4, 5, C("#a96f33"), 18)

    # scattered coffee beans near the mug
    for bx, by, rot in ((408, 962, 0.5), (452, 982, -0.4), (384, 990, 1.1),
                        (946, 976, 0.3), (902, 994, -0.8)):
        rellipse(bx, by, 17, 12, rot, C("#5a3820"))
        ca, sa = math.cos(rot), math.sin(rot)
        ribbon(bez((bx - 13 * ca, by - 13 * sa), (bx - 4 * sa, by + 4 * ca),
                   (bx + 4 * sa, by - 4 * ca), (bx + 13 * ca, by + 13 * sa), 12),
               3, C("#3c2412"))

    # spoon resting on the saucer
    ribbon(bez((520, 972), (580, 986), (640, 990), (692, 986), 16), 6, STEEL_D)
    rellipse(712, 984, 30, 13, -0.06, STEEL)
    rellipse(710, 982, 20, 8, -0.06, STEEL_L)


def zzz():
    """Three sleepy Z's drifting up from the owl's head."""
    col = C("#7d94b8")
    for zx, zy, s in ((196, 196, 1.0), (258, 132, 1.35), (336, 62, 1.8)):
        w = 30 * s
        h = 34 * s
        ribbon([(zx - w / 2, zy - h / 2), (zx + w / 2, zy - h / 2),
                (zx - w / 2, zy + h / 2), (zx + w / 2, zy + h / 2)],
               7.5 * s, col)


# --------------------------------------------------------------------------
# finish: downsample + vignette, PNG encode
# --------------------------------------------------------------------------
def finish():
    out = bytearray(W * H * 3)
    cx = cy = W / 2
    maxd = math.hypot(cx, cy)
    for y in range(H):
        row0 = (2 * y) * SW * 3
        row1 = (2 * y + 1) * SW * 3
        orow = y * W * 3
        dy = y - cy
        for x in range(W):
            i0 = row0 + 6 * x
            i1 = row1 + 6 * x
            d = math.hypot(x - cx, dy) / maxd
            f = 1.0 - 0.20 * max(0.0, d - 0.55) ** 2 / 0.2025
            o = orow + 3 * x
            out[o] = int((FB[i0] + FB[i0 + 3] + FB[i1] + FB[i1 + 3]) * 0.25 * f)
            out[o + 1] = int((FB[i0 + 1] + FB[i0 + 4] + FB[i1 + 1] + FB[i1 + 4]) * 0.25 * f)
            out[o + 2] = int((FB[i0 + 2] + FB[i0 + 5] + FB[i1 + 2] + FB[i1 + 5]) * 0.25 * f)
    return out


def write_png(path, pixels):
    raw = bytearray()
    stride = W * 3
    for y in range(H):
        raw.append(0)
        raw += pixels[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)


def main():
    background()
    owl()
    spout = right_wing_and_pitcher()
    counter()                    # counter front covers apron/wing bottoms
    mug_and_latte(spout)
    foreground_props()
    zzz()
    pixels = finish()
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    write_png(os.path.join(out_dir, "entry.png"), pixels)


if __name__ == "__main__":
    main()
