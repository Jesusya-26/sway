"""Shared match controls for the map, battle points and combat playback."""

import math
import random
from functools import lru_cache

import pygame as pg

from sway_game.client.resources import ink_tile
from sway_game.client.ui import BRASS, GOLD, INK, IVORY, MUTED, NIGHT, ROSE, WINE
from sway_game.content import VILLAGES


def stamp(u, source, x, y, w, h, color=None):
    """Scale and optionally tint a region from the shared ink atlas for the current canvas."""
    img = ink_tile(source, (u.px(w), u.px(h)), color)
    u.surface.blit(img, img.get_rect(center=u.pos(x, y)))


def brush(u, x, y, w, h, color=INK):
    """Place the ink backing under a label with enough overhang for the dry brush edges."""
    # Allow for the frayed edges around the painted area.
    stamp(u, (500, 164, 440, 88), x, y, w * 1.15, h * 1.47, color)


def clock_text(remaining):
    """Round remaining time up to a nonnegative minute and second display."""
    seconds = math.ceil(max(0, remaining))
    return f"{seconds // 60:02}:{seconds % 60:02}"


def clock(u, g, x, y):
    """Render a compact countdown only for a match with an active turn timer."""
    remaining = g["remaining"]
    if remaining is None:
        u.text("Без таймера", x, y, 18, MUTED, True)
        return
    col = ROSE if remaining <= 10 else GOLD if remaining <= 30 else IVORY
    # Fixed slots keep the colon and all four digits still as the time changes.
    for digit, dx in zip(clock_text(remaining), (-31, -13, 0, 13, 31), strict=True):
        u.text(digit, x + dx, y - 1, 30, col, True)


# The ink stays fixed relative to the dial as the leading edge sweeps over it.
_DIAL_SCALE = 3
_DIAL_CENTER = (65 * _DIAL_SCALE, 58 * _DIAL_SCALE)


def _polar(angle, radius):
    """Convert a clockwise angle from the top of the reference dial into pixel coordinates."""
    cx, cy = _DIAL_CENTER
    r = radius * _DIAL_SCALE
    return round(cx + r * math.sin(angle)), round(cy - r * math.cos(angle))


@lru_cache(maxsize=1)
def _ink_ring():
    """Lay down a single brush stroke, then pick out dry bristles and flecks."""
    rng = random.Random(37)
    paper = pg.Surface(tuple(v * 2 for v in _DIAL_CENTER), pg.SRCALPHA)
    pigment = pg.Surface(paper.get_size(), pg.SRCALPHA)
    pg.draw.circle(paper, NIGHT, _DIAL_CENTER, 52 * _DIAL_SCALE)

    def edge(t, offset):
        """Sample a stroke edge with a varying pressure offset along the circular path."""
        angle = math.tau * t
        pressure = 3.6 + 1.05 * math.cos(angle - 0.6) + 0.46 * math.sin(3 * angle)
        if t > 0.75:
            pressure *= 1 - 0.74 * ((t - 0.75) / 0.25) ** 2
        radius = 50.3 + math.sin(2 * angle) * 0.55 + 0.29 * math.sin(5 * angle)
        return _polar(angle, radius + offset * pressure)

    def stroke(surface, color, start, end, inner, outer):
        """Fill the region between two sampled brush edges over a fraction of the dial."""
        n = max(4, round((end - start) * 360))
        ts = [start + (end - start) * i / n for i in range(n + 1)]
        outside = [edge(t, outer + rng.uniform(-0.035, 0.035)) for t in ts]
        inside = [edge(t, inner + rng.uniform(-0.035, 0.035)) for t in reversed(ts)]
        pg.draw.polygon(surface, color, outside + inside)

    stroke(paper, NIGHT, 0, 1, -1.6, 1.58)
    stroke(pigment, "#FFE0A4", 0.014, 0.997, -0.91, 0.94)
    for i in range(-10, 11):
        # The loaded heel starts at twelve o’clock with a ragged, angled edge.
        t = 0.008 + i * 0.0005 + rng.uniform(-0.003, 0.003)
        stroke(pigment, "#FFE0A4", t, 0.015, i / 11, (i + 1) / 11)
    stroke(pigment, "#F5BC6F", 0.004, 0.88, -0.96, -0.66)
    for _ in range(50):
        t = rng.uniform(0, 0.97)
        offset = rng.choice((-1, 1)) * rng.uniform(0.75, 1.48)
        color = rng.choice(("#FFDC96", "#DE9549", "#FFEBB9", NIGHT))
        stop = min(0.999, t + rng.uniform(0.025, 0.21))
        stroke(pigment, color, t, stop, offset, offset + rng.uniform(0.06, 0.25))
    for angle in (1.34, 3.93, 4.12):
        for _ in range(6):
            pos = _polar(angle + rng.uniform(-0.18, 0.18), rng.uniform(55, 62))
            pg.draw.circle(paper, NIGHT, pos, rng.randint(2, 7))
            if rng.random() < 0.45:
                pg.draw.circle(pigment, "#F6C372", pos, rng.randint(1, 4))
    shadow = pigment.copy()
    shadow.fill("#513E38", special_flags=pg.BLEND_RGB_MULT)
    paper.blit(shadow, (0, 0))
    return paper, pigment


def dial_image(size, seconds, extended):
    """Reveal the remaining portion of the original ink ring at the requested size."""
    paper, pigment = _ink_ring()
    disk = paper.copy()
    if seconds > 0:
        fraction = min(1, seconds / (180 if extended else 120))
        # Clip only the elapsed sector. Fixed bristle positions prevent shimmer.
        elapsed = (1 - fraction) * math.tau
        if elapsed:
            pigment = pigment.copy()
            steps = math.ceil(elapsed / (math.pi / 4))
            sector = [_DIAL_CENTER, _polar(0, 96)]
            sector.extend(_polar(i * math.pi / 4, 96) for i in range(1, steps))
            # Sweep an oblique, slightly split brush tip instead of a radial cut.
            sector.append(_polar(elapsed, 96))
            tip = (
                (57, 0.025),
                (54, 0.018),
                (52, 0.023),
                (50, 0.001),
                (49, 0.006),
                (46, -0.017),
                (42, -0.023),
            )
            softness = min(1.0, elapsed * 10, (math.tau - elapsed) * 10)
            sector.extend(_polar(elapsed + softness * offset, radius) for radius, offset in tip)
            pg.draw.polygon(pigment, (0, 0, 0, 0), sector)
            if seconds <= 30:
                tint = "#FFA6BA" if seconds <= 10 else "#FFCC80"
                pigment.fill(tint, special_flags=pg.BLEND_RGB_MULT)
        disk.blit(pigment, (0, 0))
    return pg.transform.smoothscale(disk, size)


def dial(u, g):
    """Position the turn dial and its remaining-time label over the battlefield."""
    disk = dial_image((u.px(130), u.px(116)), g["remaining"], g["extended"])
    u.surface.blit(disk, disk.get_rect(center=u.pos(720, 58)), special_flags=pg.BLEND_PREMULTIPLIED)
    clock(u, g, 720, 58)


def header(a):
    """Show village ownership, score and turn indicators from the current snapshot."""
    g, u = a.game, a.ui
    me = g["side"]
    names = {m["side"]: m["nickname"] for m in a.room.get("members", [])}
    u.fade((0, 0, 1440, 156), 230, col="#210F14")
    timed = g["remaining"] is not None
    for slot, side in enumerate((me, 1 - me)):
        p = g["players"][side]
        x = slot * 940
        stamp(u, (x, me * 130, 500, 130), x + 250, 65, 500, 130)
        u.text(p["points"], 1062 if slot else 360, 38, 38, "#FFE1AE", True, width=70)
        u.text("ОЗ", 1106 if slot else 405, 45, 16, IVORY, True)
        cx = 1208 if slot else 232
        label = f"Резерв   {p['base']}"
        if side in names:
            label = f"{names[side]}   ·   {label}"
            brush(u, cx, 92, 286, 30)
        u.text(
            label,
            cx - 21 if timed else cx,
            91,
            17,
            IVORY,
            True,
            width=(195 if timed else 246) if side in names else 116,
        )
        if timed:
            dx = 95 if side in names else 48
            for i in range(2):
                u.diamond(cx + dx + 18 * i, 92, 6, GOLD, 0 if i < p["councils"] else 1)
    turn = "Ваш ход" if g["active"] == me else "Ход соперника"
    brush(u, 720, 52, 420 if timed else 334, 54)
    dx = 133 if timed else 80
    u.text(f"Раунд {g['round']}", 720 - dx, 51, 21, IVORY, True)
    u.text(turn, 720 + dx, 51, 21, GOLD, True, width=143)
    if timed:
        dial(u, g)
    else:
        u.diamond(720, 52, 5, BRASS)


def tools(a):
    """Register shared match controls that remain available in the active scene."""
    u = a.ui
    if a.pending:
        return
    for i, (name, action) in enumerate((("Меню", "pause"), ("Журнал", "journal"))):
        x, y = 1396, 146 + i * 58
        b = x - 26, y - 26, 52, 52
        hot = u.hot(b)
        if hot:
            brush(u, x - 64, y, 135, 44)
            u.text(name, x - 80, y, 17, GOLD, True)
        u.shape((x - 25, y - 25, 50, 50), None, WINE if hot else INK)
        if i:
            u.rect((x - 9, y - 11, 18, 22), None, IVORY, 2)
            for dy in (-5, 0, 5):
                u.line(x - 5, y + dy, x + 5, y + dy, IVORY, 1.5)
        else:
            for dy in (-7, 0, 7):
                u.line(x - 10, y + dy, x + 10, y + dy, IVORY, 2)
        u.hit(b, action)


def council(a, b):
    """Show remaining council uses and enable the extension only during an eligible turn."""
    g, u = a.game, a.ui
    x, y, w, h = b
    remaining = g["players"][g["side"]]["councils"]
    if g["remaining"] is None:
        reason = "Таймер выключен"
    elif g["active"] != g["side"]:
        reason = "Ход соперника"
    elif g["extended"]:
        reason = "Ход уже продлён"
    elif not remaining:
        reason = "Созывы исчерпаны"
    else:
        reason = ""
    hot = not reason and u.hot(b)
    cx, cy = x + w / 2, y + h / 2
    brush(u, cx, cy, w, h, WINE if hot else INK)
    stamp(u, (846 if reason else 526, 20, 68, 60), x + 31, cy, 43, 40)
    u.text("Совет джонинов", cx + 23, cy - 14, 19, MUTED if reason else IVORY, True, width=w - 86)
    if reason:
        u.text(reason, cx + 23, cy + 14, 16, MUTED, width=w - 83)
    else:
        u.text("+60 с", cx - 10, cy + 14, 19, GOLD, True)
        for i in range(2):
            u.diamond(cx + 39 + i * 23, cy + 15, 7, GOLD, 0 if remaining > i else 1)
        u.hit(b, ("confirm", {"action": "council"}))


def handoff(a):
    """Prompt the next local player to reveal their hand while the public map stays visible."""
    u, g = a.ui, a.game
    u.dim(147)
    u.panel((475, 289, 490, 232))
    u.label("Передайте ход", 720, 327, GOLD, "center")
    side = g["side"]
    stamp(u, (7, side * 130 + 19, 143, 78), 579, 383, 94, 52)
    u.text(VILLAGES[side], 763, 382, 28, IVORY, True, width=256)
    label = "Принять ход"
    if g["remaining"] is not None:
        label += "    ·    " + clock_text(g["remaining"])
    u.button(label, (559, 436, 322, 54), "reveal", "red", size=21)
