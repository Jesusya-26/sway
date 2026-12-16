"""Jerry's flypast. Three staggered paths, propeller blur and expanding smoke."""

from functools import lru_cache
from math import atan2, cos, degrees, pi, sin, tau

import pygame as pg

from sway_game.client.vfx import CREAM, SUN, Stage


@lru_cache(maxsize=24)
def aeroplane(bank, phase, colour):
    """Assemble a reusable aircraft sprite for a bank angle, propeller phase and color."""
    surf = pg.Surface((252, 208), pg.SRCALPHA)
    dark = "#261d2c"
    trim = ("#d63536", "#277588", "#d88923")[colour]

    def shape(points, c, edge=3):
        """Paint a component of the aircraft silhouette with its contrasting outline."""
        pg.draw.polygon(surf, c, points)
        if edge:
            pg.draw.polygon(surf, dark, points, edge)

    def circle(x, y, r, c, width=3):
        """Add a circular detail to the sprite using the specified edge thickness."""
        pg.draw.circle(surf, c, (x, y), r)
        if width:
            pg.draw.circle(surf, dark, (x, y), r, width)

    # Rudder, distant wing and scarf.
    shape([(28, 127), (12, 70), (33, 73), (72, 124)], trim)
    shape([(118, 125), (114, 28 + bank), (139, 24 + bank), (176, 117)], "#d29a56")
    shape(
        [(107, 101), (70, 86), (28, 91 + phase * 3), (51, 82), (24, 75 + phase * 3), (76, 77), (115, 93)],
        "#bd3136",
    )
    # Pilot with leather cap, round ears, brass goggles, whiskers and nose.
    circle(129, 76, 30, "#835231")
    circle(138, 84, 29, "#c0a08a")
    circle(109, 55, 23, "#9d806e")
    circle(109, 55, 14, "#eeae97", 2)
    circle(155, 87, 17, "#ffe4b2", 2)
    circle(171, 81, 6, dark, 0)
    circle(148, 68, 16, "#edb75d")
    circle(148, 68, 10, "#214267", 2)
    circle(151, 65, 4, "#fff8d7", 0)
    pg.draw.line(surf, dark, (124, 69), (134, 71), 5)
    for dy in (-6, 3, 10):
        pg.draw.line(surf, dark, (146, 87), (125, 88 + dy), 2)
    # Painted fuselage and wing insignia.
    shape(
        [
            (18, 119),
            (105, 103),
            (160, 107),
            (185, 102),
            (206, 108),
            (209, 150),
            (184, 158),
            (139, 160),
            (83, 146),
            (21, 132),
        ],
        trim,
    )
    shape([(23, 126), (188, 121), (202, 127), (92, 137)], "#ffdf8a", 0)
    shape([(171, 105), (199, 101), (214, 109), (214, 145), (196, 155), (176, 155)], "#393246")
    for x in (183, 192, 201):
        pg.draw.line(surf, "#f0bc6c", (x, 112), (x + 3, 142), 3)
    shape([(134, 128), (176, 129), (131, 193 - bank), (71, 195 - bank)], "#ffdb89")
    circle(122, 161 - bank // 2, 13, trim, 2)
    circle(122, 161 - bank // 2, 6, CREAM, 0)
    # Rotating propeller, mirrored foreshortening.
    q = phase * pi / 4
    dx = round(13 * sin(q))
    dy = round(66 * cos(q))
    pg.draw.ellipse(surf, (230, 243, 255, 90), (205, 63, 29, 130), 5)
    pg.draw.line(surf, "#5b4135", (219 - dx, 128 - dy), (219 + dx, 128 + dy), 8)
    circle(220, 128, 10, SUN)
    return surf


def fly(s, x, y, t, bank, angle, scale, i):
    """Position and rotate one aircraft for the current phase of its flight path."""
    plane = aeroplane(bank, int(t * 27) % 4, i)
    img = pg.transform.rotozoom(plane, angle, scale * s.scale * s.u.scale)
    s.screen.blit(img, img.get_rect(center=s.xy(x, y)))


def explosion(s, x, y, t, strength=1):
    """Draw a short local impact with intensity scaled by the supplied strength."""
    if not 0 < t < 1:
        return
    # Smoke rises behind the hot core as the sparks cool and fall.
    for i in range(14):
        angle = i * 2.399
        r = strength * (36 + i % 4 * 11)
        xx = x + cos(angle) * r * (0.3 + t * 1.6)
        yy = y + sin(angle) * r * (0.6 + t) - 115 * t * t
        radius = (24 + 9 * (i % 4)) * sin(pi * t) ** 0.7 * strength
        s.dot(xx, yy, radius, ("#43303a", "#603e40", "#322938")[i % 3])
        s.dot(xx, yy - radius * 0.16, radius * 0.73, ("#79504c", "#594353")[i % 2])
    if t < 0.69:
        heat = 1 - t / 0.69
        for k, c in enumerate(("#c5381f", "#ff7420", "#ffdf56", CREAM)):
            for i in range(13):
                r = (115 - 19 * k) * strength * sin(i * 7.91) * sin(pi * t)
                xx = x + r * cos(i * 2.4)
                yy = y + r * sin(i * 2.4) - 28 * t
                s.dot(xx, yy, (52 - 10 * k) * strength * heat, c)
        s.glow(x, y, 235 * strength * heat, "#ff8914")
        s.star(x, y, 147 * heat**2)
    s.sparks(x, y, t, SUN, 209 * strength, 53, 128)
    if t < 0.36:
        s.dot(x, y, 34 + t * 366, SUN, 7 * (1 - t / 0.36))


def airshow(s: Stage, age):
    """Stagger three flights and impacts against elapsed seconds of the confirmed event."""
    for i, (arrival, ox, oy, arc) in enumerate(
        ((1.41, -52, 54, 104), (1.78, 28, -34, 116), (2.14, 56, 47, 94))
    ):
        life = age - arrival
        t = 1 + life / 1.26
        tx, ty = 256 + ox, oy

        def at(p, tx=tx, ty=ty, i=i, arc=arc):
            """Evaluate the current aircraft's curved path at normalized progress p."""
            return (
                -705 + (tx + 705) * p,
                ty - arc * sin(pi * p) + (i - 1) * 104 * (1 - p) + 33 * sin(p * tau),
            )

        if 0 < t < 1.27:
            for n in range(1, 30):
                p = t - n * 0.011
                if not 0 < p < 1:
                    continue
                xx, yy = at(p)
                s.dot(
                    xx,
                    yy + sin(n * 9 + i) * n * 0.47,
                    12 * (1 - n / 30),
                    ("#d9b795", "#a9887d", "#f0d7b4")[n % 3],
                )
            if t < 1:
                x, y = at(t)
                x2, y2 = at(t + 0.02)
                bank = 18 if t < 0.42 else 0
                fly(s, x, y, age, bank, -degrees(atan2(y2 - y, x2 - x)), 0.52 + 0.22 * sin(t * pi), i)
    for i, (arrival, x, y) in enumerate(((1.41, 204, 54), (1.78, 284, -34), (2.14, 312, 47))):
        explosion(s, x, y, (age - arrival) / 0.79, 1.15 if i == 2 else 0.88)
