#!/usr/bin/env python3
"""One Image: The Fridge at 3 A.M.

Pure Python standard library, zero dependencies. Draws one 1024x1024 PNG
with a hand-rolled rasterizer (2x supersampling for anti-aliasing) and a
zlib/struct PNG encoder.

The scene: inside a dark fridge at 3 a.m. (wall clock reads 3:00), four
pickles are mid-poker-game around a cheese-wheel table under the fridge
bulb. The player nearest the viewer holds up a pair of aces; the milk
carton on guard duty freezes and shushes the viewer as the door light
spills in from the right.

Writes /output/entry.png, with a local output/entry.png fallback when
/output is unavailable.
"""

import math
import os
import struct
import zlib

SIZE = 1024
SS = 2  # supersampling factor
W = SIZE * SS

# ---------------------------------------------------------------- canvas


class Canvas:
    def __init__(self):
        self.buf = bytearray(W * W * 3)
        self._blend_tables = {}

    def _span(self, y, x0, x1, color):
        if y < 0 or y >= W:
            return
        x0 = max(0, int(x0))
        x1 = min(W, int(x1))
        if x1 <= x0:
            return
        i = (y * W + x0) * 3
        self.buf[i:i + (x1 - x0) * 3] = bytes(color) * (x1 - x0)

    def _blend_span(self, y, x0, x1, color, alpha):
        if y < 0 or y >= W:
            return
        x0 = max(0, int(x0))
        x1 = min(W, int(x1))
        if x1 <= x0:
            return
        key = (color, alpha)
        tables = self._blend_tables.get(key)
        if tables is None:
            a = alpha / 255.0
            tables = tuple(
                bytes(int(color[c] * a + v * (1.0 - a)) for v in range(256))
                for c in range(3)
            )
            self._blend_tables[key] = tables
        i = (y * W + x0) * 3
        seg = self.buf[i:i + (x1 - x0) * 3]
        seg[0::3] = seg[0::3].translate(tables[0])
        seg[1::3] = seg[1::3].translate(tables[1])
        seg[2::3] = seg[2::3].translate(tables[2])
        self.buf[i:i + (x1 - x0) * 3] = seg

    # -- shapes (coordinates in 1024-space) --

    def rect(self, x, y, w, h, color, alpha=None):
        for yy in range(int(y * SS), int((y + h) * SS)):
            if alpha is None:
                self._span(yy, x * SS, (x + w) * SS, color)
            else:
                self._blend_span(yy, x * SS, (x + w) * SS, color, alpha)

    def rrect(self, x, y, w, h, r, color, alpha=None):
        r = min(r, w / 2, h / 2)
        for yy in range(int(y * SS), int((y + h) * SS)):
            cy = yy / SS
            if cy < y + r:
                dy = (y + r) - cy
            elif cy > y + h - r:
                dy = cy - (y + h - r)
            else:
                dy = 0
            inset = r - math.sqrt(max(0.0, r * r - dy * dy)) if dy else 0
            if alpha is None:
                self._span(yy, (x + inset) * SS, (x + w - inset) * SS, color)
            else:
                self._blend_span(yy, (x + inset) * SS, (x + w - inset) * SS,
                                 color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=None):
        for yy in range(int((cy - ry) * SS), int((cy + ry) * SS) + 1):
            t = (yy / SS - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            if alpha is None:
                self._span(yy, (cx - dx) * SS, (cx + dx) * SS, color)
            else:
                self._blend_span(yy, (cx - dx) * SS, (cx + dx) * SS, color, alpha)

    def circle(self, cx, cy, r, color, alpha=None):
        self.ellipse(cx, cy, r, r, color, alpha)

    def polygon(self, points, color, alpha=None):
        ys = [p[1] for p in points]
        for yy in range(int(min(ys) * SS), int(max(ys) * SS) + 1):
            cy = yy / SS
            xs = []
            n = len(points)
            for i in range(n):
                x1, y1 = points[i]
                x2, y2 = points[(i + 1) % n]
                if (y1 <= cy < y2) or (y2 <= cy < y1):
                    xs.append(x1 + (cy - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                if alpha is None:
                    self._span(yy, xs[i] * SS, xs[i + 1] * SS, color)
                else:
                    self._blend_span(yy, xs[i] * SS, xs[i + 1] * SS, color, alpha)

    def line(self, x1, y1, x2, y2, width, color):
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(dist / (width / 3)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, width / 2, color)

    def arc(self, cx, cy, r, a0, a1, width, color):
        steps = max(8, int(abs(a1 - a0) * r / (width / 3)))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            self.circle(cx + r * math.cos(a), cy + r * math.sin(a), width / 2, color)

    def gradient(self, x, y, w, h, top, bottom):
        for yy in range(int(y * SS), int((y + h) * SS)):
            t = (yy / SS - y) / h
            color = tuple(int(top[c] + (bottom[c] - top[c]) * t) for c in range(3))
            self._span(yy, x * SS, (x + w) * SS, color)

    def downsample(self):
        out = bytearray(SIZE * SIZE * 3)
        buf = self.buf
        row = W * 3
        for y in range(SIZE):
            base0 = (2 * y) * row
            base1 = base0 + row
            o = y * SIZE * 3
            for x in range(SIZE):
                i = base0 + x * 6
                j = base1 + x * 6
                out[o] = (buf[i] + buf[i + 3] + buf[j] + buf[j + 3]) >> 2
                out[o + 1] = (buf[i + 1] + buf[i + 4] + buf[j + 1] + buf[j + 4]) >> 2
                out[o + 2] = (buf[i + 2] + buf[i + 5] + buf[j + 2] + buf[j + 5]) >> 2
                o += 3
        return bytes(out)


def write_png(path, rgb):
    raw = bytearray()
    stride = SIZE * 3
    for y in range(SIZE):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


# ---------------------------------------------------------------- palette

INK = (24, 32, 48)
WALL_TOP = (205, 232, 242)
WALL_BOT = (128, 172, 198)
PICKLE = (74, 160, 62)
PICKLE_DARK = (38, 102, 40)
PICKLE_LIGHT = (128, 205, 96)
CHEESE = (250, 196, 64)
CHEESE_DARK = (224, 148, 38)
CARD = (252, 250, 244)
RED = (214, 48, 56)
BLUE = (52, 96, 196)
WARM = (255, 214, 120)


# ---------------------------------------------------------------- helpers


def rotated_card(cv, cx, cy, w, h, angle_deg, suit=None, suit_color=RED):
    a = math.radians(angle_deg)
    ca, sa = math.cos(a), math.sin(a)
    corners = []
    for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)):
        corners.append((cx + dx * ca - dy * sa, cy + dx * sa + dy * ca))
    # soft shadow, then outline, then face
    cv.polygon([(x + 4, y + 6) for x, y in corners], (30, 50, 70), alpha=90)
    cv.polygon(corners, INK)
    inner = []
    for dx, dy in ((-w / 2 + 3, -h / 2 + 3), (w / 2 - 3, -h / 2 + 3),
                   (w / 2 - 3, h / 2 - 3), (-w / 2 + 3, h / 2 - 3)):
        inner.append((cx + dx * ca - dy * sa, cy + dx * sa + dy * ca))
    cv.polygon(inner, CARD)
    if suit == "heart":
        hx, hy = cx, cy - h * 0.06
        r = w * 0.20
        cv.circle(hx - r * 0.72, hy - r * 0.35, r * 0.78, suit_color)
        cv.circle(hx + r * 0.72, hy - r * 0.35, r * 0.78, suit_color)
        cv.polygon([(hx - r * 1.42, hy - r * 0.1), (hx + r * 1.42, hy - r * 0.1),
                    (hx, hy + r * 1.7)], suit_color)
    elif suit == "diamond":
        r = w * 0.26
        cv.polygon([(cx, cy - r * 1.5), (cx + r, cy), (cx, cy + r * 1.5),
                    (cx - r, cy)], suit_color)
    elif suit == "dot":
        cv.circle(cx, cy, w * 0.16, suit_color)


def card_fan(cv, px, py, angles, w=64, h=92, suits=None):
    for i, ang in enumerate(angles):
        a = math.radians(ang)
        cx = px + math.sin(a) * h * 0.42
        cy = py - math.cos(a) * h * 0.42
        suit = suits[i] if suits else None
        rotated_card(cv, cx, cy, w, h, ang, suit,
                     RED if i % 2 == 0 else INK)


def chip_stack(cv, cx, cy, colors, n=4, r=26):
    for i in range(n):
        y = cy - i * 9
        cv.ellipse(cx, y, r, r * 0.38, INK)
        cv.ellipse(cx, y - 3, r - 3, (r - 3) * 0.38, colors[i % len(colors)])
        cv.ellipse(cx, y - 3, r * 0.45, r * 0.17, CARD)


def eyes(cv, cx, cy, gap, r, look_x=0, look_y=0, wide=False):
    for s in (-1, 1):
        ex = cx + s * gap
        cv.ellipse(ex, cy, r * (1.15 if wide else 1.0), r * (1.3 if wide else 1.15), CARD)
        cv.circle(ex + look_x, cy + look_y, r * 0.42, INK)
        cv.circle(ex + look_x + r * 0.14, cy + look_y - r * 0.16, r * 0.13, CARD)


def pickle_body(cv, cx, top, bottom, half_w, tone=PICKLE):
    cv.rrect(cx - half_w - 5, top - 5, (half_w + 5) * 2, bottom - top + 10,
             half_w + 5, PICKLE_DARK)
    cv.rrect(cx - half_w, top, half_w * 2, bottom - top, half_w, tone)
    cv.ellipse(cx, (top + bottom) / 2 + (bottom - top) * 0.16,
               half_w * 0.58, (bottom - top) * 0.30, PICKLE_LIGHT, alpha=110)
    bumps = [(-0.55, 0.18), (0.5, 0.30), (-0.62, 0.48), (0.6, 0.62),
             (-0.45, 0.78), (0.42, 0.86), (0.05, 0.08)]
    for fx, fy in bumps:
        cv.circle(cx + fx * half_w, top + fy * (bottom - top), 6, PICKLE_DARK, alpha=130)


# ---------------------------------------------------------------- scene


def draw():
    cv = Canvas()

    # kitchen darkness around the fridge
    cv.gradient(0, 0, SIZE, SIZE, (16, 24, 52), (5, 8, 22))
    for x, y, r in ((40, 120, 3), (70, 300, 2), (960, 180, 3), (940, 420, 2),
                    (36, 620, 2), (978, 700, 3)):
        cv.circle(x, y, r, (150, 170, 220), alpha=120)

    # fridge shell + cavity
    cv.rrect(78, 30, 868, 964, 40, (34, 48, 70))
    cv.rrect(92, 44, 840, 936, 34, (58, 78, 104))
    cv.rrect(116, 68, 792, 888, 28, WALL_TOP)
    cv.gradient(124, 76, 776, 872, WALL_TOP, WALL_BOT)
    # side-wall shading for depth
    cv.polygon([(116, 68), (176, 120), (176, 900), (116, 956)], (70, 110, 140), alpha=110)
    cv.polygon([(908, 68), (848, 120), (848, 900), (908, 956)], (70, 110, 140), alpha=80)
    cv.polygon([(116, 68), (908, 68), (848, 120), (176, 120)], (90, 130, 160), alpha=90)

    # bulb + glow
    for i in range(14, 0, -1):
        cv.ellipse(512, 170, 30 * i, 21 * i, WARM, alpha=11)
    cv.rrect(468, 66, 88, 30, 8, (90, 104, 124))
    cv.circle(512, 122, 34, (255, 226, 140))
    cv.circle(512, 122, 34, WARM, alpha=70)
    cv.circle(500, 110, 11, (255, 248, 220))

    # wall clock reading 3:00
    cv.circle(228, 196, 58, INK)
    cv.circle(228, 196, 50, CARD)
    for k in range(12):
        a = k * math.pi / 6
        cv.line(228 + 40 * math.sin(a), 196 - 40 * math.cos(a),
                228 + 46 * math.sin(a), 196 - 46 * math.cos(a), 4, INK)
    cv.line(228, 196, 228, 162, 8, INK)          # minute hand up
    cv.line(228, 196, 258, 196, 10, INK)         # hour hand at 3
    cv.circle(228, 196, 7, RED)

    # ---- top shelf: sleeping jam + guilty cake
    shelf_y = 336
    cv.rect(140, shelf_y, 744, 14, (226, 242, 248))
    cv.rect(140, shelf_y + 14, 744, 8, (110, 150, 178))

    # jam jar, asleep
    cv.rrect(300, 238, 92, 98, 16, INK)
    cv.rrect(306, 244, 80, 86, 13, (196, 44, 72))
    cv.rrect(296, 222, 100, 26, 8, (240, 180, 60))
    cv.arc(330, 282, 11, math.radians(15), math.radians(165), 5, CARD)
    cv.arc(362, 282, 11, math.radians(15), math.radians(165), 5, CARD)
    cv.arc(346, 306, 8, math.radians(200), math.radians(340), 5, CARD)
    for i, (zx, zy, s) in enumerate(((408, 226, 13), (432, 198, 17), (462, 164, 22))):
        cv.line(zx - s / 2, zy - s / 2, zx + s / 2, zy - s / 2, 5, (90, 130, 180))
        cv.line(zx + s / 2, zy - s / 2, zx - s / 2, zy + s / 2, 5, (90, 130, 180))
        cv.line(zx - s / 2, zy + s / 2, zx + s / 2, zy + s / 2, 5, (90, 130, 180))

    # cake pretending it was never touched (wedge missing, crumbs, sweat)
    cv.rrect(648, 252, 196, 84, 14, INK)
    cv.rrect(654, 258, 184, 72, 11, (250, 214, 170))
    cv.rrect(654, 258, 184, 30, 11, (244, 130, 170))
    for dx in (676, 716, 756, 796):
        cv.circle(dx, 292, 13, (244, 130, 170))
    cv.polygon([(838, 258), (838, 330), (768, 330)], (238, 196, 148))  # cut face
    cv.polygon([(838, 258), (838, 288), (806, 288)], (244, 130, 170))
    for x, y in ((812, 306), (826, 320), (798, 322)):
        cv.circle(x, y, 4, (200, 150, 90))
    cv.line(838, 258, 768, 330, 4, INK)                      # the cut
    cv.circle(700, 244, 17, RED)
    cv.arc(700, 232, 16, math.radians(-70), math.radians(40), 5, PICKLE_DARK)
    eyes(cv, 716, 300, 22, 11, look_x=6, look_y=-2)
    cv.arc(716, 326, 10, math.radians(200), math.radians(340), 5, INK)
    for x, y, r in ((800, 344, 5), (824, 348, 4), (776, 350, 4)):
        cv.circle(x, y, r, (200, 150, 90))

    # ---- main shelf surface + crisper drawer
    cv.rect(140, 812, 744, 14, (226, 242, 248))
    cv.rect(140, 826, 744, 8, (110, 150, 178))
    cv.rrect(196, 852, 632, 92, 16, (150, 196, 216))
    cv.rrect(196, 852, 632, 92, 16, (90, 130, 160), alpha=50)
    for x in (300, 420, 620, 720):
        for dx, dy, r in ((-34, 6, 26), (0, -4, 32), (34, 6, 26)):
            cv.circle(x + dx, 912 + dy, r, (96, 180, 110), alpha=130)
    cv.rrect(452, 866, 120, 14, 7, (90, 120, 148))

    # ---- back pickle (dealer, red visor), behind the table
    pickle_body(cv, 512, 384, 668, 66)
    cv.ellipse(512, 428, 74, 30, RED)                       # visor dome
    cv.ellipse(512, 446, 92, 20, (176, 34, 44))             # visor brim
    eyes(cv, 512, 486, 26, 15, look_x=0, look_y=6)
    cv.line(478, 456, 500, 464, 7, PICKLE_DARK)              # focused brows
    cv.line(546, 456, 524, 464, 7, PICKLE_DARK)
    cv.arc(512, 540, 16, math.radians(25), math.radians(155), 6, INK)  # smirk
    cv.line(452, 580, 478, 640, 26, PICKLE_DARK)             # arms to cards
    cv.line(572, 580, 546, 640, 26, PICKLE_DARK)

    # ---- cheese-wheel poker table
    cv.ellipse(512, 726, 308, 104, CHEESE_DARK)
    cv.rect(204, 678, 616, 48, CHEESE_DARK)
    cv.ellipse(512, 678, 308, 104, CHEESE)
    cv.ellipse(512, 678, 308, 104, INK, alpha=0)
    for x, y, rx, ry in ((330, 664, 34, 15), (690, 700, 40, 17),
                         (512, 724, 30, 12), (420, 706, 22, 10), (610, 648, 24, 10)):
        cv.ellipse(x, y, rx, ry, CHEESE_DARK, alpha=150)
    for x, y, r in ((280, 716, 17), (740, 724, 20), (512, 756, 15)):
        cv.circle(x, y, r, (196, 116, 26))

    # dealer's card fan on the table
    card_fan(cv, 512, 668, (-32, -16, 0, 16, 32), w=58, h=84,
             suits=("dot", "diamond", "heart", "dot", "diamond"))
    cv.circle(478, 646, 17, PICKLE)
    cv.circle(546, 646, 17, PICKLE)

    # chips + olive-slice pot in the middle
    chip_stack(cv, 428, 716, (RED, CARD), n=5)
    chip_stack(cv, 596, 716, (BLUE, CARD), n=4)
    chip_stack(cv, 512, 742, ((64, 170, 90), CARD, RED), n=6, r=30)
    for x, y in ((468, 690), (556, 688), (512, 700)):
        cv.ellipse(x, y, 17, 10, (96, 160, 70))
        cv.ellipse(x, y, 8, 5, RED)
    # (side cards omitted: the chip stacks already sell the pot)

    # ---- left pickle (sunglasses, cool)
    cv.line(356, 652, 414, 694, 20, PICKLE_DARK)             # arm to chips
    pickle_body(cv, 300, 472, 812, 70)
    cv.rrect(238, 528, 56, 42, 14, INK)
    cv.rrect(306, 528, 56, 42, 14, INK)
    cv.line(294, 540, 306, 540, 8, INK)
    cv.line(248, 560, 272, 536, 7, (170, 220, 240))
    cv.line(316, 560, 340, 536, 7, (170, 220, 240))
    cv.arc(300, 612, 20, math.radians(20), math.radians(120), 6, INK)
    cv.line(258, 656, 292, 700, 22, PICKLE_DARK)
    card_fan(cv, 300, 716, (-34, -12, 12), w=54, h=78,
             suits=("dot", "heart", "diamond"))
    cv.circle(300, 714, 15, PICKLE)

    # ---- right pickle (bowtie, sweating, all-in)
    cv.line(668, 652, 610, 694, 20, PICKLE_DARK)
    pickle_body(cv, 724, 472, 812, 70)
    eyes(cv, 724, 548, 27, 16, look_x=-7, look_y=4, wide=True)
    cv.line(686, 512, 708, 502, 7, PICKLE_DARK)              # worried brows
    cv.line(762, 512, 740, 502, 7, PICKLE_DARK)
    cv.ellipse(724, 606, 13, 17, INK)                        # open mouth
    cv.polygon([(724, 648), (682, 628), (682, 668)], RED)    # bowtie
    cv.polygon([(724, 648), (766, 628), (766, 668)], RED)
    cv.circle(724, 648, 11, (176, 34, 44))
    cv.polygon([(812, 500), (796, 540), (828, 540)], (110, 190, 240))  # sweat
    cv.circle(812, 540, 16, (110, 190, 240))
    cv.line(766, 656, 742, 700, 22, PICKLE_DARK)
    card_fan(cv, 736, 716, (-12, 12, 34), w=54, h=78,
             suits=("diamond", "dot", "heart"))
    cv.circle(736, 714, 15, PICKLE)

    # ---- milk carton on guard duty, shushing the viewer
    cv.polygon([(152, 596), (196, 548), (240, 596)], INK)
    cv.polygon([(158, 594), (196, 556), (234, 594)], (240, 246, 250))
    cv.rrect(150, 592, 92, 220, 10, INK)
    cv.rrect(156, 598, 80, 208, 8, (240, 246, 250))
    cv.rect(156, 700, 80, 52, BLUE)
    cv.circle(196, 726, 17, CARD)
    eyes(cv, 196, 646, 21, 15, look_x=0, look_y=0, wide=True)
    cv.ellipse(196, 694, 9, 12, INK)
    cv.line(242, 726, 214, 706, 18, (200, 214, 226))         # arm up
    cv.line(196, 664, 196, 702, 17, INK)                     # finger outline
    cv.line(196, 664, 196, 702, 11, (240, 246, 250))         # finger to lips

    # ---- front pickle (back of head), holding a pair of aces to the viewer
    rotated_card(cv, 402, 842, 96, 138, -14, "heart", RED)
    rotated_card(cv, 622, 842, 96, 138, 14, "diamond", RED)
    pickle_body(cv, 512, 826, 1010, 88, tone=(58, 138, 54))
    cv.ellipse(512, 952, 52, 62, (58, 138, 54))
    for x, y in ((478, 892), (548, 906), (512, 862), (466, 952), (556, 962)):
        cv.circle(x, y, 6, PICKLE_DARK, alpha=130)
    cv.line(440, 930, 408, 892, 30, PICKLE_DARK)
    cv.line(584, 930, 616, 892, 30, PICKLE_DARK)
    cv.circle(406, 890, 19, PICKLE)
    cv.circle(618, 890, 19, PICKLE)

    # door light spilling in from the right + bright door edge
    cv.polygon([(908, 90), (908, 940), (640, 800), (780, 220)], WARM, alpha=34)
    cv.polygon([(908, 90), (908, 940), (830, 880), (872, 200)], (255, 240, 200), alpha=52)
    cv.rect(900, 84, 8, 864, (255, 244, 210))

    # inner frame shadow
    cv.rrect(116, 68, 792, 20, 10, (40, 70, 100), alpha=70)
    cv.rrect(116, 936, 792, 20, 10, (40, 70, 100), alpha=70)

    return cv


def main() -> int:
    rgb = draw().downsample()
    try:
        os.makedirs("/output", exist_ok=True)
        path = "/output/entry.png"
        write_png(path, rgb)
    except OSError:
        os.makedirs("output", exist_ok=True)
        path = os.path.join("output", "entry.png")
        write_png(path, rgb)
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
