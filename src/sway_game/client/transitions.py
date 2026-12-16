"""Short non-blocking wipes. One saved frame at most, discarded on a change of side."""

import pygame as pg

from sway_game.client.ui import BRASS, GOLD, NIGHT, RUBY
from sway_game.client.vfx import ease


def reveal(u, cover, progress, focus=None):
    """Open two diagonal ink shutters. The map under the edge zooms towards the point."""
    if progress <= 0:
        u.surface.blit(cover, (0, 0))
        return
    if progress >= 1:
        return
    t = ease(progress)
    if focus and 0 < t < 1:
        x, y = focus
        z = 1 - 0.31 * t
        # Zoom only terrain. The clock and hand stay at their native scale.
        field = u.box((0, 78, 1440, 570)).clip(cover.get_rect())
        if field.width and field.height:
            rect = u.box((x * (1 - z), 78 + (y - 78) * (1 - z), 1440 * z, 570 * z))
            rect.clamp_ip(field)
            enlarged = pg.transform.scale(cover.subsurface(rect.clip(field)), field.size)
            cover = cover.copy()
            cover.blit(enlarged, field)
    # Blit only the two visible sides. The painted edges hide the steps between spans.
    edge = 1002 * t
    w, h = cover.get_size()
    height = max(1, u.px(6))
    spans = []
    for y in range(0, h, height):
        cx = w * (858 - 276 * y / h) / 1440
        left = min(w, round(cx - edge * w / 1440))
        right = max(0, round(cx + edge * w / 1440))
        if left > 0:
            spans.append((cover, (0, y), (0, y, left, height)))
        if right < w:
            spans.append((cover, (right, y), (right, y, w - right, height)))
    if spans:
        u.surface.blits(spans, doreturn=False)
    if t < 0.003:
        return
    for d in (-1, 1):
        x = 720 + d * edge

        def at(offset, y, x=x, d=d):
            """Convert an offset from the moving diagonal edge to a point on the viewport."""
            return u.pos(x + 138 - 276 * y / 810 + d * offset, y)

        for k, col in [(63, NIGHT), (30, RUBY), (9, BRASS)]:
            pg.draw.polygon(u.surface, col, [at(0, 0), at(k, 0 if d > 0 else 810), at(0, 810)])
        pg.draw.line(u.surface, GOLD, at(0, 0), at(0, 810), u.px(2))
        for j in range(9):
            y = (j * 173 + t * 524 * d) % 1020 - 110
            o = 14 + 7 * (j % 4)
            pg.draw.line(u.surface, BRASS, at(o, y), at(o, y + 34 + j * 9), u.px(1))


class Transition:
    """Hold a single previous frame during a nonblocking change of scene."""

    def __init__(self):
        """Start without an active wipe or retained display surface."""
        self.cover = None
        self.elapsed = 0.0

    def begin(self, u, focus=None, *, from_dark=False):
        """Capture the outgoing frame or a dark cover and optionally focus on a map point."""
        self.cover = u.surface.copy()
        if from_dark:
            self.cover.fill(NIGHT)
        self.focus = focus
        self.elapsed = 0.0

    def show(self, u, dt):
        """Advance the wipe by elapsed seconds and release its cover once complete or resized."""
        if self.cover is None:
            return
        self.elapsed += dt
        if self.elapsed >= 0.44 or self.cover.get_size() != u.surface.get_size():
            self.cover = None
            return
        reveal(u, self.cover, self.elapsed / 0.44, self.focus)
