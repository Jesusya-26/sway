"""Card-specific reactions. All poses are functions of playback time, including in the inset."""

from functools import lru_cache
from math import cos, pi, sin, tau

import pygame as pg

from sway_game.client.resources import portrait
from sway_game.client.vfx import CREAM, SKY, SUN, Stage, clamp, ease

PINK = "#ff94b1"


def heart(s, x, y, r, shade="#ef4064", broken=False):
    """Two lobes with a shared jagged seam for Tsunami's broken heart."""
    if r < 1:
        return
    gap = r * 0.16 if broken else 0
    for d in (-1, 1):
        cx = x + d * gap
        path = []
        for i in range(25):
            a = pi * i / 24
            path.append(
                (
                    cx + d * r * sin(a) ** 3,
                    y - r * (13 * cos(a) - 5 * cos(2 * a) - 2 * cos(3 * a) - cos(4 * a) + 2) / 16,
                )
            )
        if broken:
            path.extend([(cx - r * 0.13, y + r * 0.23), (cx + r * 0.13, y - r * 0.05)])
        s.poly(path, shade if d > 0 else "#fd6382")
        if r > 15:
            pg.draw.lines(s.screen, "#ffd1bd", broken, [s.xy(*p) for p in path], s.px(2))
    s.dot(x - r * 0.6 - gap, y - r * 0.51, r * 0.14, "#fff4cd")
    s.dot(x - r * 0.77 - gap, y - r * 0.27, r * 0.06, "#ffe7c0")


def affection(s, t, side, broken=False):
    """Animate the heart motif on the selected side, optionally showing its broken form."""
    x = side * 317
    h = sin(pi * t)
    for i in range(10):
        p = (t * 1.65 + i / 10) % 1
        dx = x + side * (sin(i * 1.93) * 91 + 24 * sin(9 * p + i))
        dy = 169 - 294 * p
        heart(s, dx, dy, (7 + i % 4 * 3) * sin(pi * p), "#e14564", broken and i % 3 == 0)
    y = -73 - 10 * sin(t * tau)
    r = (43 + 6 * sin(6 * pi * t)) * ease(t * 5)
    s.glow(x, y, 105 * h, "#fc415d")
    heart(s, x, y, r, "#b41f49", broken)
    s.star(x + side * 47, y - 37, 11 * h)


def vanish(s, key, x, y, t, direction):
    """Scatter the portrait in irregular strips and leave only a drifting afterimage."""
    v = ease(t * 3.8) * ease((1 - t) * 3.3)
    w, h = s.px(219), s.px(318)
    pic = portrait(key, (w, h)).copy()
    center = s.xy(x, y)
    pic.fill(tuple(round(c * v) for c in (98, 133, 173)), special_flags=pg.BLEND_RGB_ADD)
    for i in (2, 1, 0):
        pic.set_alpha(round(255 * (1 - v) + v * 31) if i == 0 else round(52 * v / i))
        base = pic.get_rect(center=center).move(
            round(direction * v * i * s.px(72)), round(-i * v * s.px(17))
        )
        for j in range(37):
            shift = round((sin(43 * j) * 24 + sin(25 * t + 7 * j) * 15) * v)
            y0 = j * h // 37
            if v > 0.78 and j % 4 == 0:
                continue
            s.screen.blit(
                pic,
                (base.x + round(shift * s.scale * s.u.scale), base.y + y0),
                (0, y0, w, (j + 1) * h // 37 - y0),
            )
    for j in range(31):
        p = (j / 31 + 1.25 * t) % 1
        cx = x + direction * (p * 368 - 123)
        cy = y + sin(j * 27) * 151 - p * 42
        r = v * sin(pi * p) * (5 + j % 6)
        s.line((cx - r * direction * 4, cy + 1), (cx + r * direction * 4, cy - 1), "#b5cef9", 1.3)
        if j % 2 == 0:
            s.star(cx, cy, r, CREAM)
    if v < 0.24:
        pg.draw.rect(s.screen, "#b9ccff", pic.get_rect(center=center), s.px(2))


def hydrate(s: Stage, key, x, y, t):
    """Liquid columns drain into a pool at the feet, then draw the portrait back up."""
    v = ease(t * 2.7) * ease((1 - t) * 2.8)
    w, h = s.px(219), s.px(318)
    pic = portrait(key, (w, h))
    rect = pic.get_rect(center=s.xy(x, y))
    tint = pic.copy()
    tint.fill((0, 100, 161), special_flags=pg.BLEND_RGB_ADD)
    tint.set_alpha(round(v * 140))
    for j in range(46):
        k = clamp(v * 1.22 - (0.1 + 0.07 * sin(8 * t + j * 0.6) + 0.03 * cos(7 * j)) * sin(pi * v))
        offset = round(h * k)
        x0 = j * w // 46
        width = (j + 1) * w // 46 - x0
        if offset < h:
            pos = rect.x + x0, rect.y + offset
            s.screen.blit(pic, pos, (x0, 0, width, h - offset))
            s.screen.blit(tint, pos, (x0, 0, width, h - offset))
        if 0.02 < k < 1:
            dx = x - 109 + j * 219 / 46
            dy = y - 159 + 318 * k
            s.line((dx, dy), (dx, dy - (10 + 7 * sin(j * 13)) * sin(pi * k)), SKY, 4.8)
    for j in range(4):
        p = (t * 1.65 + j * 0.25) % 1
        r = (55 + 143 * p) * v
        b = pg.Rect(0, 0, s.px(2 * r), s.px(0.35 * r))
        b.center = s.xy(x, y + 143)
        pg.draw.ellipse(s.screen, SKY if j % 2 else "#278fcd", b, s.px(3 * (1 - p)))
    s.glow(x, y + 126, v * 144, "#008ede")
    for j in range(50):
        p = (j * 0.31 + t * 1.76) % 1
        d = 1 - 2 * (j % 2)
        dx = x + d * (25 + 173 * p + 24 * cos(j * 22))
        dy = y + 142 - (96 + 68 * sin(j * 23)) * 4 * p * (1 - p) * v
        r = (3 + j % 6) * v * sin(pi * p)
        if r < 0.9:
            continue
        s.line((dx, dy), (dx - d * r, dy + r * (2 - 4 * p)), "#389fda", r)
        s.dot(dx, dy, r, "#66dafa")
        s.dot(dx - 1, dy - 1, r * 0.48, "#efffff")


@lru_cache(maxsize=3)
def puff(index):
    """Build a reusable translucent smoke particle for one cloud variation."""
    cloud = pg.Surface((112, 112), pg.SRCALPHA)
    for i in range(55, 0, -1):
        k = i / 55
        tone = round(120 + index * 32 + 29 * k)
        pg.draw.circle(
            cloud, (tone - 6, tone, min(tone + 19, 255), round(170 * (1 - k * k) ** 2)), (56, 56), i
        )
    return cloud


def fog(s, side, t, many, source):
    """Smoke rises from a single ember, curls along the lane and spreads across the defenders."""
    if not 0 < t < 1:
        return
    opacity = ease((1 - t) * 3.1)
    ox, oy = source
    s.glow(ox, oy, 18 * opacity, "#fc6c3e")
    s.dot(ox, oy, 2 * opacity, SUN)
    # Resolve the soft layer at low resolution, keeping the bright wisps and portraits sharp.
    scale = min(s.scale * s.u.scale, 1 / 3)
    layer = pg.Surface((round(1240 * scale), round(500 * scale)), pg.SRCALPHA)
    for j in range(89):
        trail = j / 88
        p = t * 2.6 - trail * 1.68
        if p < 0:
            continue
        f = ease(p * 1.22)
        spread = clamp(p * 1.23)
        x = ox * (1 - f) + side * (266 * f + spread * (71 * sin(j * 9) + 31 * sin(t * 9 + j)))
        if many and j % 3 == 0:
            x += side * 193 * ease((p - 0.58) * 2.5)
        y = oy - 68 * sin(f * pi) - p * 34 + spread * (121 * sin(37 * j) + 22 * sin(t * 12 + j))
        r = 6 + spread * (74 + 27 * cos(j * 12)) + 11 * p
        size = max(1, round(2 * r * scale))
        cloud = pg.transform.scale(puff(j % 3), (size, size))
        cloud.set_alpha(round(opacity * (156 - 71 * f)))
        center = round((x + 620) * scale), round((y + 250) * scale)
        layer.blit(cloud, cloud.get_rect(center=center))
    scaled = pg.transform.scale(layer, (s.px(1240), s.px(500)))
    s.screen.blit(scaled, s.xy(-620, -250))
    for i in range(3):
        points = []
        for j in range(32):
            k = j / 31
            x = ox + side * (198 * k**2 + sin(k * 11 + t * 11 + i * 0.5) * k * 26)
            points.append(s.xy(x, oy - 118 * k + 36 * k**3))
        if 0.06 * i < t < 0.44 + 0.12 * i:
            pg.draw.aalines(s.screen, "#d4d1de", False, points)


def earth(s, x, y, t):
    """Raise the ground effect beneath the selected character as the bind progresses."""
    h = ease(t * 4)
    for i in range(12):
        dx = x - 119 + i * 21
        top = y + 161 - (34 + 21 * cos(i * 31) + 15 * sin(7 * i)) * h
        s.poly([(dx - 21, y + 161), (dx - 13, top + 17), (dx + 5, top), (dx + 26, y + 161)], "#794438")
        s.line((dx - 13, top + 17), (dx + 5, top), SUN, 2)
        s.poly([(dx + 5, top), (dx + 26, y + 161), (dx + 9, y + 161)], "#482b29")
        s.dot(dx, top - 54 * sin(pi * h) * (1 + sin(i)), 5 * sin(pi * h), SUN)
