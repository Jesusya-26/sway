"""Native pixel drawing in a 16:9 viewport. The same transform drives pointer input."""

from __future__ import annotations

import random
from functools import lru_cache

import pygame as pg

from sway_game.client import resources as art

SIZE = (1440, 810)
INK = "#180F15"
NIGHT = "#100D12"
WINE = "#391923"
RUBY = "#922539"
RED = "#B1303D"
GOLD = "#F3C280"
BRASS = "#B88A5C"
IVORY = "#FFF2D8"
MUTED = "#DECBC0"
FAINT = "#79574E"
PAPER = "#F1DBB5"
BLUE = "#83CCDF"
TEAL = "#99D4AF"
ROSE = "#FE9584"
VILLAGE = (TEAL, ROSE)
FULL = (0, 0, *SIZE)


@lru_cache(maxsize=32)
def swipe(size, color):
    """Dry ends and a single loaded stroke for the primary menu action."""
    w, h = size
    s = pg.Surface(size, pg.SRCALPHA)
    rng = random.Random(222)
    for i in range(h):
        y = i / h
        x1 = int((rng.random() * 0.32 + 0.46 * (1 - y)) * h)
        x2 = w - int((rng.random() * 0.65 + 0.44 * y) * h)
        if i < h * 0.05 or i > h * 0.94:
            x1 += rng.randrange(max(1, w // 4))
            x2 -= rng.randrange(max(1, w // 3))
        pg.draw.line(s, (*pg.Color(color)[:3], rng.randrange(210, 256)), (x1, i), (x2, i))
    return s


def wrapped_lines(text, font, width):
    """Wrap one paragraph using the physical width of each rendered line."""
    line = ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if line and font.size(candidate)[0] > width:
            yield line
            line = word
        else:
            line = candidate
    if line:
        yield line


class Canvas:
    """Draw and hit-test a logical 1440 by 810 layout on a resizable display.

    Draw calls work in logical units. The destination rectangle includes letterbox offsets,
    while the backing surface uses physical pixels relative to its own origin.
    """

    def __init__(self, window):
        """Start with an empty target list and fit the initial window to the design aspect ratio."""
        self.targets = []
        self.mouse = (-1, -1)
        self.resize(window)

    def resize(self, window):
        """Reallocate the backing surface and discard targets and cached artwork at the old scale."""
        self.dest = pg.Rect((0, 0), SIZE).fit(window.get_rect())
        self.dest.size = (max(1, self.dest.w), max(1, self.dest.h))
        self.scale = self.dest.w / SIZE[0]
        self.surface = pg.Surface(self.dest.size).convert()
        self.targets.clear()
        art.reset_scale()
        swipe.cache_clear()

    def px(self, x):
        """Scale a positive length to physical pixels with a minimum visible width of one pixel."""
        return max(1, round(x * self.scale))

    def pos(self, x, y):
        """Convert logical coordinates to pixels relative to the backing surface."""
        return round(x * self.scale), round(y * self.scale)

    def logical(self, p):
        """Remove window padding and scale from a mouse position before hit testing."""
        return ((p[0] - self.dest.x) / self.scale, (p[1] - self.dest.y) / self.scale)

    def box(self, b):
        """Convert a logical position and size into a physical rectangle for SDL drawing."""
        x, y, w, h = b
        return pg.Rect(self.pos(x, y), (self.px(w), self.px(h)))

    def rect(self, b, col, border=None, width=1):
        """Draw an optional fill and outline, then return the physical bounds."""
        r = self.box(b)
        if col:
            pg.draw.rect(self.surface, col, r)
        if border:
            pg.draw.rect(self.surface, border, r, self.px(width))
        return r

    def line(self, x, y, xx, yy, col=FAINT, width=1):
        """Draw a line between two logical points with a scale-aware stroke width."""
        pg.draw.line(self.surface, col, self.pos(x, y), self.pos(xx, yy), self.px(width))

    def shape(self, b, points, fill, border=None, width=1):
        """Composite a cached antialiased glyph defined in normalized box coordinates."""
        r = self.box(b)
        img = art.smooth_shape(r.size, points, fill, border, width * self.scale)
        self.surface.blit(img, r, special_flags=pg.BLEND_PREMULTIPLIED)

    def diamond(self, x, y, r, col, stroke=0):
        """Draw a filled or outlined diamond centered at the given logical coordinates."""
        points = ((0, 0.5), (0.5, 0), (1, 0.5), (0.5, 1))
        self.shape(
            (x - r, y - r, 2 * r, 2 * r), points, None if stroke else col, col if stroke else None, stroke
        )

    def seal(self, x, y, r=17, col=GOLD):
        """Draw two nested diamonds as a centered selection or section marker."""
        self.diamond(x, y, r, col, 2)
        self.diamond(x, y, r * 0.54, col, 2)

    def stroke(self, b, col):
        """Paint a reusable brush texture into the requested logical rectangle."""
        r = self.box(b)
        self.surface.blit(swipe(r.size, col), r)

    def text(
        self,
        label,
        x,
        y,
        size=20,
        color=IVORY,
        bold=False,
        align="center",
        width=1370,
        face="",
        shadow=False,
    ):
        """Render one aligned label with a width limit and return the painted rectangle."""
        label = str(label)
        px = self.px(size)
        limit = self.px(width)
        length = art.text_width(label, px, bold, face)
        if length > limit:
            px = max(1, int(px * limit / length))
        img = art.lettering(label, px, color, bold, face)
        r = img.get_rect()
        setattr(r, {"center": "center", "left": "midleft", "right": "midright"}[align], self.pos(x, y))
        if shadow:
            self.surface.blit(art.lettering(label, px, NIGHT, bold, face), r.move(self.pos(1, 2)))
        self.surface.blit(img, r)
        return r

    def inscription(self, label, x, y, size, color, spacing, face=""):
        """Center by the visible ink bounds, including the brush font's bearings."""
        glyphs = [
            art.lettering(s, self.px(size), color, not face, face)
            for s in (list(label) if spacing else [label])
        ]
        off = 0
        parts = []
        for glyph in glyphs:
            parts.append((glyph, round(off)))
            off += glyph.get_width() + spacing * self.scale
        ink = parts[0][0].get_bounding_rect()
        for glyph, left in parts[1:]:
            if glyph.get_bounding_rect().width:
                ink.union_ip(glyph.get_bounding_rect().move(left, 0))
        cx, cy = self.pos(x, y)
        for glyph, left in parts:
            self.surface.blit(glyph, (cx - ink.centerx + left, cy - ink.centery))
        return ink.move(cx - ink.centerx, cy - ink.centery)

    def title(self, s, x, y, size=38, align="left", width=1100, col=IVORY):
        """Render a bold, shadowed heading in the title face and return its physical bounds."""
        return self.text(s, x, y, size, col, True, align, width, "title", True)

    def label(self, s, x, y, col=GOLD, align="left", width=800):
        """Draw a small uppercase caption using the requested alignment and width."""
        self.text(s.upper(), x, y, 16, col, True, align, width)

    def wrap(self, s, x, y, width, size=20, color=IVORY, leading=None):
        """Break text into lines using measured widths and return the final vertical position."""
        f = art.font(self.px(size))
        for para in s.split("\n"):
            if not para.strip():
                y += size * 0.5
            for line in wrapped_lines(para, f, self.px(width)):
                self.text(line, x, y, size, color, False, "left", width)
                y += leading or size + 8
        return y

    def picture(self, key, b, border=None, thick=2):
        """Fit a portrait and optional border to the requested box and return the pixel bounds."""
        r = self.box(b)
        self.surface.blit(art.portrait(key, r.size), r)
        if border:
            pg.draw.rect(self.surface, border, r, self.px(thick))
        return r

    def scene(self, key, b=FULL, flip=False):
        """Draw a cached landscape inside the requested viewport, optionally flipped vertically."""
        r = self.box(b)
        self.surface.blit(art.background(key, r.size, flip), r)

    def shade(self, b=FULL, alpha=180, col=NIGHT):
        """Overlay a translucent solid color without changing the registered input targets."""
        r = self.box(b)
        self.surface.blit(art.veil(r.size, alpha, col), r)

    def fade(self, b, alpha=240, horizontal=False, reverse=False, col=NIGHT):
        """Draw a directional gradient across a logical rectangle to improve text contrast."""
        r = self.box(b)
        self.surface.blit(art.gradient(r.size, col, alpha, horizontal, reverse), r)

    def dim(self, alpha=180):
        """Disable underlying controls before shading the scene for a modal overlay."""
        self.targets.clear()
        self.shade(FULL, alpha)

    def panel(self, b):
        """Paint the common inset panel backing beneath dialog contents."""
        x, y, w, h = b
        self.rect(b, INK, FAINT)
        self.line(x + 2, y + 1, x + w - 2, y + 1, BRASS)
        self.rect((x + 1, y + 1, 5, min(50, h - 2)), RED)

    def hit(self, b, action):
        """Register a logical hit rectangle and its action in the current frame's draw order."""
        self.targets.append((pg.Rect(b), action))

    def hot(self, b):
        """Test the latest logical cursor position against the supplied control bounds."""
        return pg.Rect(b).collidepoint(self.mouse)

    def action_at(self, pos):
        """Return the topmost action under the pointer, or None outside all active controls."""
        return next((a for r, a in reversed(self.targets) if r.collidepoint(pos)), None)

    def button(self, label, b, action, style="plain", enabled=True, size=20):
        """Paint the requested control style and register an action only when enabled."""
        x, y, w, h = b
        hover = enabled and self.hot(b)
        fg = IVORY if enabled else "#AB9792"
        if style == "ink":
            self.stroke(b, (RED if hover else RUBY) if enabled else WINE)
        elif style == "link":
            fg = GOLD if hover else fg
            if hover:
                self.line(x + 8, y + h - 4, x + w - 8, y + h - 4, GOLD)
        elif style == "tab":
            fg = GOLD if hover or enabled and action is None else fg
            self.line(x, y + h - 2, x + w, y + h - 2, GOLD if fg == GOLD else FAINT, 3 if fg == GOLD else 1)
        else:
            fill, edge = {
                "red": (RED if hover else RUBY, ROSE if hover else "#C75250"),
                "plain": (WINE if hover else "#281B21", GOLD if hover else FAINT),
                "gold": (IVORY if hover else GOLD, GOLD),
            }[style]
            if enabled and style == "gold":
                fg = INK
            if not enabled:
                fill, edge = "#251C22", "#503A38"
            cut = min(11, int(h * 0.2))
            dx, dy = cut / w, cut / h
            pts = ((dx, 0), (1, 0), (1, 1 - dy), (1 - dx, 1), (0, 1), (0, dy))
            self.shape(b, pts, fill, edge)
        self.text(label, x + w / 2, y + h / 2 - 1, size, fg, style != "link", width=w - 20)
        if enabled and action is not None:
            self.hit(b, action)

    def page(self, title, scene="dusk", back="back"):
        """Draw the shared menu backdrop and title with a configurable back action."""
        self.scene(scene)
        self.dim(205)
        self.fade((0, 0, 1440, 210), 195)
        self.button("‹   Назад", (46, 39, 120, 48), back, "plain", size=19)
        self.title(title, 211, 60, 37, width=940)
        self.text("S W A Y", 1378, 61, 23, GOLD, True, "right", 180, "logo")
        self.line(48, 108, 1392, 108, FAINT)
        self.diamond(186, 108, 5, GOLD)

    def meter(self, x, y, w, value, total, color, h=6):
        """Fill a horizontal status bar according to the displayed value and maximum."""
        self.rect((x, y, w, h), "#523841")
        if value > 0:
            self.rect((x, y, w * min(1, value / max(1, total)), h), color)
