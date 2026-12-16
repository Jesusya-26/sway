"""Rendering invariants that remain true across window sizes and fonts."""

import math

import pytest


def test_fan_is_centered_and_never_touches_field_or_neighbours():
    """Check reserve geometry against card overlap and intrusion into the playing area."""
    from sway_game.client.reserve import FAN_SIZE, fan_layout

    for n in range(1, FAN_SIZE + 1):
        slots = list(fan_layout(n))
        assert len(slots) == n
        for (x, y, width, angle), opposite in zip(slots, reversed(slots), strict=True):
            ox, oy, ow, oa = opposite
            assert (x + ox, y, width, angle) == pytest.approx((1440, oy, ow, -oa))
        for v in (-57, 57):
            last = 440
            for x, y, width, angle in slots:
                left = x - width / 2 * math.cos(angle) - v * math.sin(angle)
                assert left > last
                last = left + width * math.cos(angle)
                for side in (-1, 1):
                    edge = y + side * width / 2 * math.sin(angle) + v * math.cos(angle)
                    assert 663 <= edge - 11 and edge < 810
            assert last < 1000


def test_ink_recedes_without_repainting_surviving_strokes():
    """Compare remaining dial pixels across countdown phases to detect flickering brushwork."""
    from sway_game.client.hud import dial_image

    size = 130, 116
    full = dial_image(size, 120, False)
    half = dial_image(size, 60, False)
    empty = dial_image(size, 0, False)
    extended = dial_image(size, 90, True)
    # The left half keeps its texture and the right half reveals the track.
    for y in range(10, 106):
        for x in range(4, 126):
            if abs(x - 65) > 5:
                ref = full if x < 65 else empty
                assert half.get_at((x, y)) == ref.get_at((x, y))
            assert extended.get_at((x, y)) == half.get_at((x, y))
    assert full.get_at((115, 58)).r > empty.get_at((115, 58)).r + 80
    assert half.get_at((15, 58)).r > empty.get_at((15, 58)).r + 80
    assert dial_image(size, 120, False).get_at((115, 58)) == full.get_at((115, 58))


def test_frame_has_filtered_edges_and_follows_resizes():
    """Check that scaled portrait frames keep antialiased edges and requested dimensions."""
    from sway_game.client.resources import frame_layers, reset_scale

    for width in (960, 1280, 1440, 1920):
        size = round(231 * width / 1440), round(330 * width / 1440)
        for right in (False, True):
            mask, trim = frame_layers(size, right, int(right), False)
            assert mask.get_size() == trim.get_size() == size
            # A flat, aliased diagonal would have only 0 and 255 alpha.
            samples = [
                trim.get_at((x, y)).a
                for x in range(size[0] // 4, size[0] * 3 // 4)
                for y in range(size[1] // 12)
            ]
            assert sum(0 < alpha < 255 for alpha in samples) > size[0] // 5
    reset_scale()
    assert frame_layers.cache_info().currsize == 0
