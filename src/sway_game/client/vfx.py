"""Short analytic effects in a common stage, downscaled for spectator view."""

from functools import lru_cache
from math import cos, pi, sin, tau

import pygame as pg

CREAM = "#fff7d7"
SUN = "#ffbd56"
SKY = "#78eeff"
MINT = "#97ffc5"
LILAC = "#e49cff"


def clamp(v):
    """Limit a scalar animation phase to the closed interval from zero to one."""
    return min(1.0, max(0.0, v))


def ease(v):
    """Smooth the clamped phase with a cubic curve that stops at both ends."""
    s = clamp(v)
    return s * s * (3 - 2 * s)


def polar(x, y, r, angle) -> tuple[float, float]:
    """Offset a stage position by the specified radius and angle in radians."""
    return x + r * cos(angle), y + r * sin(angle)


@lru_cache(maxsize=24)
def halo(color):
    """Cache the radial light texture for a given color before scaling it for individual cues."""
    diameter = 128
    buffer = pg.Surface((diameter, diameter))
    c = pg.Color(color)
    r = diameter // 2
    for i in range(r, 0, -1):
        pg.draw.circle(buffer, tuple(round(k * (1 - i / r) ** 2 * 0.81) for k in c[:3]), (r, r), i)
    return buffer


class Stage:
    """Draw timed effects in coordinates relative to a shared scene origin.

    The stage scale lets the same trajectories render in a floating preview or across the
    entire battlefield. Canvas scaling is applied after the local transform.
    """

    def __init__(self, u, x, y, scale=1):
        """Bind the canvas surface, logical origin and relative scale for this effect."""
        self.u = u
        self.x = x
        self.y = y
        self.scale = scale
        self.screen = u.surface

    def xy(self, x, y):
        """Map a local stage point to physical coordinates on the current drawing surface."""
        return self.u.pos(self.x + x * self.scale, self.y + y * self.scale)

    def px(self, x):
        """Scale a local length through both the stage and the outer viewport."""
        return self.u.px(x * self.scale)

    def dot(self, x, y, r, color, width=0):
        """Draw a filled or outlined circle when its radius is positive."""
        if r > 0:
            pg.draw.circle(self.screen, color, self.xy(x, y), self.px(r), self.px(width) if width else 0)

    def line(self, a, b, color, width=2):
        """Connect two points in stage coordinates with a scaled stroke."""
        pg.draw.line(self.screen, color, self.xy(*a), self.xy(*b), self.px(width))

    def poly(self, points, color, width=0):
        """Draw a closed local polygon, optionally restricting the fill to its outline."""
        pg.draw.polygon(self.screen, color, [self.xy(*p) for p in points], self.px(width) if width else 0)

    def glow(self, x, y, r, color):
        """Composite a colored radial texture at the requested size and local center."""
        if r < 2:
            return
        d = max(8, round(self.px(r) / 8) * 16)
        glow = pg.transform.scale(halo(color), (d, d))
        self.screen.blit(glow, glow.get_rect(center=self.xy(x, y)), special_flags=pg.BLEND_RGB_ADD)

    def star(self, x, y, r, col=CREAM):
        """Draw a four-point glint with alternating long and short vertices."""
        self.poly(
            [
                (
                    x + cos(i * pi / 4) * r * (0.15 if i % 2 else 1),
                    y + sin(i * pi / 4) * r * (0.15 if i % 2 else 1),
                )
                for i in range(8)
            ],
            col,
        )

    def ring(self, x, y, r, t, color, n=8):
        """Arrange repeated accents around a circle using the current angular phase."""
        if r < 2:
            return
        self.dot(x, y, r, color, 2)
        self.dot(x, y, r * 0.84, color, 1)
        for i in range(n):
            angle = t + i * tau / n
            self.poly(
                [
                    polar(x, y, rad, angle + off)
                    for rad, off in ((r * 0.91, 0), (r, 0.047), (r * 1.14, 0), (r, -0.047))
                ],
                color,
            )
            self.dot(*polar(x, y, 0.72 * r, angle), 2.7, CREAM)

    def sparks(self, x, y, t, color, span=125, count=27, fall=36):
        """Project a timed spray from its origin with controllable spread and vertical fall."""
        if not 0 < t < 1:
            return
        for i in range(count):
            angle = i * 2.39996
            speed = span * (0.6 + 0.5 * sin(i * 31.12))
            dist = speed * (1 - (1 - t) ** 2)
            a = polar(x, y + t * t * fall, dist, angle)
            b = polar(x, y + t * t * fall, dist * (0.72 + 0.28 * t), angle)
            self.line(a, b, CREAM if i % 3 == 0 else color, (4 if i % 5 == 1 else 2) * (1 - t))
            if i % 7 == 0:
                self.star(*a, 6 * (1 - t))

    def burst(self, x, y, t, color):
        """Draw a brief radial impact during the active portion of the effect."""
        if not 0 < t < 1:
            return
        self.glow(x, y, 180 * (1 - t), color)
        if t < 0.58:
            self.dot(x, y, 32 + 151 * t, CREAM if t < 0.21 else color, 6 * (1 - t))
            self.star(x, y, 83 * (1 - t / 0.58))
        self.sparks(x, y, t, color, 175)

    def wing(self, x, y, r, t, color, owl=False):
        """Animate mirrored feather groups for the hawk or owl movement cue."""
        for side in (-1, 1):
            wing = sin(t * 12) * 0.34
            for i in range(7):
                reach = (1 - i * 0.085) * r
                self.poly(
                    [
                        (x, y),
                        (x + side * reach * 0.52, y - r * 0.27 + i * 3),
                        (x + side * reach, y + reach * (wing - 0.55 + i * 0.136)),
                        (x + side * reach * 0.4, y + r * 0.08 + i * 3),
                    ],
                    color if i % 2 == 0 else CREAM,
                )
        self.poly([(x - r * 0.18, y - r * 0.13), (x + r * 0.18, y - r * 0.13), (x, y + r * 0.49)], color)
        if owl:
            for i in (-1, 1):
                self.dot(x + i * r * 0.12, y - r * 0.03, r * 0.12, "#3d2137")
                self.dot(x + i * r * 0.12, y - r * 0.03, r * 0.06, SUN)

    def ribbon(self, start, end, bend, width, col, phase=0):
        """Trace a curved energy band between two stage points with a controllable bend."""
        x, y = start
        ex, ey = end
        pts = []
        for i in range(25):
            t = i / 24
            pts.append((x + (ex - x) * t, y + (ey - y) * t + sin(pi * t) * bend + phase * sin(t * 12)))
        self.poly(
            pts + [(a, b + width * sin(pi * i / 24)) for i, (a, b) in reversed(list(enumerate(pts)))], col
        )
        pg.draw.lines(self.screen, CREAM, False, [self.xy(*p) for p in pts], self.px(1.8))

    def water(self, x, y, t, side, style):
        """Draw the selected water technique in the direction of the receiving side."""
        origin = -183 * side
        streams = {"pashke": 3, "keiko": 2, "vashte": 4, "clone": 1, "ryu": 2}[style]
        for j in range(streams):
            wave = 48 * sin(t * 9 + j * 2)
            self.ribbon(
                (origin, y + (j - 1) * 32),
                (x, y + j * 6),
                wave,
                17 + j * 4,
                ("#288ce3", "#55d9e8", "#116f98", "#95efff")[j],
                7,
            )
        for j in range(1 + streams):
            f = (j + 2 * t) % 4
            self.ribbon((origin, y + j * 17 - 35), (x, y + 21 - 9 * j), cos(t * 7 + j) * 55, 5 + f, SKY, 9)
        for i in range(22):
            p = (i / 22 + t * 1.6) % 1
            r = (1 - p) * 45 + 7
            self.dot(
                x - p * side * 152,
                y + sin(i * 11 + t * 6) * r * 1.72,
                2 + (i % 6) * (1 - p),
                CREAM if i % 4 == 0 else SKY,
            )
        for j in range(streams):
            self.dot(x, y, 15 + 13 * j, SKY, 3)
        self.glow(x, y, 83, SKY)
        self.star(x, y, 34)

    def fire(self, x, y, t, side, steam=False):
        """Paint the moving flame or steam trail from overlapping particles."""
        for i in reversed(range(26)):
            p = i / 26
            xx = x - side * p * 191
            yy = y + sin(p * 14 + t * 13) * 26 * p - 70 * p * p
            r = 41 * (1 - p) + 6
            self.dot(xx, yy, r, "#fff4d1" if steam else "#bb3021")
            self.dot(xx + 9 * side, yy, r * 0.78, "#f5a488" if steam else "#ff7518")
            self.dot(xx + 15 * side, yy, r * 0.58, CREAM if steam else "#ffd348")
            self.dot(xx, yy + sin(i * 57 + t * 20) * 67, 2 + i % 4, SUN)
        for i in range(8):
            k = (i + t * 9) % 8
            offset = sin(i * 4.2 + t * 7) * 34
            self.ribbon(
                (x - side * (137 + 10 * k), y + offset * 1.9 - 32),
                (x + side * 13, y + offset * 0.57),
                offset,
                9 + 1.5 * k,
                "#ffd390" if steam else "#ff9415",
                6,
            )
        self.glow(x, y, 116, "#ff5313")
        self.dot(x + side * 12, y, 24, CREAM)
        if steam:
            for i in range(9):
                k = sin(i * 4.8)
                self.dot(x - i * side * 24, y + cos(i * 4) * 45, 18 + 8 * k, "#ffd9c6", 2)

    def slash(self, x, y, side, t, count, col):
        """Stagger the requested number of mirrored slash marks over the strike interval."""
        for i in range(count):
            k = clamp((t - i * 0.08) * 1.45)
            if not 0 < k < 1:
                continue
            angle = (0.66 if i % 2 == 0 else -0.78) + 0.17 * i

            def point(r, off, angle=angle) -> tuple[float, float]:
                """Rotate and mirror one local point into the current slash's coordinate frame."""
                return (
                    x + side * (r * cos(angle) - off * sin(angle)),
                    y + r * sin(angle) + off * cos(angle),
                )

            p = 21 * (i - 1)
            pts = [
                point(-183 + k * 82, p),
                point(-12, p - 26 * sin(pi * k)),
                point(185 * k + 50, p),
                point(-25, p + 7),
            ]
            self.poly(pts, col)
            self.line(pts[0], pts[2], CREAM, 3)
            self.glow(*pts[2], 49, col)
            self.star(*pts[2], 19)
            if count > 1 and k < 0.81:
                # The leading edge follows the same arc as its afterimage.
                tip = 140 * k + 29
                base = tip - 110
                self.line(point(base - 37, p), point(base, p), "#5d3940", 10)
                self.line(point(base, p - 13), point(base, p + 13), SUN, 5)
                blade = [point(base, p - 6), point(tip, p - 7), point(tip + 12, p), point(base, p + 6)]
                if count == 2:
                    blade[2:3] = [point(tip + 18, p + 4), point(tip + 8, p + 30), point(tip + 4, p + 8)]
                self.poly(blade, CREAM)
                self.poly(blade, "#416781", 2)
                if count == 3:
                    for tick in range(10):
                        self.line(
                            point(base + 6 + tick * 10, p - 4),
                            point(base + 11 + tick * 10, p + 4),
                            "#899caf",
                            2,
                        )

    def spiral(self, x, y, t, col, count=4):
        """Rotate several curved arms around a shared center at the current phase."""
        for j in range(count):
            angle = t * 5 + j * tau / count
            a = [polar(x, y, 9 + 4 * i, angle + i * 0.095) for i in range(28)]
            b = [
                polar(x, y, 9 + 4 * i - 16 * sin(i * pi / 28), angle + i * 0.095)
                for i in reversed(range(28))
            ]
            self.poly(a + b, col)
            self.star(*a[-1], 11)
        self.glow(x, y, 100, col)

    def chains(self, x, y, t, side):
        """Project paired strands toward the target to show the empowered medic's strike."""
        for s in (-1, 1):
            for i in range(17):
                xx = x - side * i * 22
                yy = y + s * (8 + sin(i * 0.28 + t * 7) * 35)
                r = pg.Rect(0, 0, self.px(31), self.px(9 if i % 2 else 20))
                r.center = self.xy(xx, yy)
                pg.draw.ellipse(self.screen, SUN, r, self.px(4))
                self.line((xx - 6, yy - 3), (xx + 4, yy - 3), CREAM, 1)

    def strike(self, key, side, t, visual="", evaded=False):
        """Select the card-specific effect and account for the recorded evasion visual.

        Only phases inside the strike window produce artwork. This method consumes presentation
        data and never applies damage or spends resources.
        """
        if not 0 < t < 1:
            return
        fly = ease(t / 0.53)
        x = side * (-165 + 419 * fly)
        y = -74 * sin(pi * fly)
        col = COLORS[key]
        if t < 0.4:
            self.glow(-side * 226, 0, 180 * sin(pi * t / 0.4), col)
        if t < 0.78:
            if visual == "sacrifice":
                self.ring(0, 0, 148 * sin(t * 3.4), t * 4, "#fe6160", 12)
                for j in range(3):
                    self.line(
                        polar(0, 0, 112, t * 4 + j * tau / 3),
                        polar(0, 0, 112, t * 4 + (j + 1) * tau / 3),
                        "#ff7574",
                        4,
                    )
                self.ribbon((-256 * side, 0), (x, 0), -48, 36, "#bd243a")
            elif visual == "bind":
                for i in range(11):
                    h = clamp((t - i * 0.032) * 4)
                    dx = side * (-165 + i * 44)
                    self.poly([(dx - 25, 153), (dx, 153 - h * (72 + i * 15)), (dx + 21, 153)], "#753b31")
                    self.line((dx - 25, 153), (dx, 153 - h * (72 + i * 15)), SUN, 3)
            elif key in ("pashke", "vashte", "keiko", "clone", "ryu"):
                self.water(x, y, t, side, key)
            elif key in ("teeru", "kentaru"):
                self.fire(x, y, t, side, key == "teeru")
            elif key in ("shu", "kitsu", "jerry"):
                self.slash(x, y, side, t, {"shu": 3, "kitsu": 2, "jerry": 1}[key], col)
                if key == "jerry":
                    angle = t * 14
                    self.line(polar(x, y, 110, angle), polar(x, y, -110, angle), SUN, 9)
                    self.star(*polar(x, y, 111, angle), 25)
                elif key == "kitsu":
                    self.ring(x, y, 77, t * 6, SKY, 4)
            elif key == "akito":
                self.chains(x, y, t, side)
                self.ring(x, y, 45, t * 4, SUN)
            elif key == "hiruko":
                self.spiral(x, y, t, "#d98cff", 3)
                self.ring(x, y, 93, -t * 3, CREAM, 3)
            elif key == "kubi":
                for i in range(3):
                    self.poly([polar(x, y, 50 + 22 * i, t * 3 + j * tau / 6) for j in range(6)], MINT, 4)
                self.glow(x, y, 124, SKY)
            else:
                for j in range(7):
                    k = (t * 2 + j / 7) % 1
                    xx = x - side * k * 272
                    self.dot(xx, y, (1 - k) * 67 + 12, col, 4)
                    self.line((xx - side * 131, y + sin(j * 3) * 49), (xx, y + sin(j * 3) * 49), col, 3)
                if key == "iketani":
                    self.ring(x, y, 93, t * 6, SKY, 16)
                else:
                    self.star(x, y, 91, SUN)
        if not evaded:
            self.burst(side * 251, 0, (t - 0.48) / 0.52, col)
            if key == "teeru" and t > 0.55:
                self.sparks(side * 247, 0, (t - 0.55) / 0.45, SUN, 151, 35, -106)


COLORS = {
    "shu": "#b9ccff",
    "pashke": SKY,
    "akemi": LILAC,
    "raik": SUN,
    "kentaru": "#ff762c",
    "hiruko": "#ca7dff",
    "keiko": "#52adeb",
    "akito": MINT,
    "ryu": "#73efcf",
    "kitsu": "#52edff",
    "benkei": "#ff9748",
    "teeru": "#ffad78",
    "iketani": "#89ddfa",
    "jerry": "#eec257",
    "kubi": MINT,
    "vashte": "#7bafff",
    "clone": "#54dafa",
}
