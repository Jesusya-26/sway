"""Load desktop preferences and cache display-specific artwork, lettering and geometry."""

import json
import os
import sys
from functools import lru_cache
from pathlib import Path

import pygame as pg

from sway_game import PHOTO_SIZE, SERVER
from sway_game.content import CARDS

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
ASSETS = ROOT / "resources"
HOME = Path(os.environ.get("APPDATA", Path.home())) / "SWAY Remastered"
DEFAULTS = {
    "music": 0.5,
    "effects": 0.5,
    "voices": 0.5,
    "commentary": True,
    "animation": True,
    "server": SERVER,
    "install_dir": "",
    "auto_check": True,
    "keep_launcher": False,
    "show_online": True,
}


def settings():
    """Merge defaults, packaged settings and per-user choices, then apply the server override.

    Clamp numeric volume controls, preserve the mute setting of older clients and ignore
    unreadable files or values of the wrong type.
    """
    opts = DEFAULTS.copy()
    for path in (Path(sys.executable).parent / "sway.json", HOME / "settings.json"):
        try:
            values = json.loads(path.read_text("utf8"))
            if not isinstance(values, dict):
                continue
            # Old clients persisted the development default even when only volume changed.
            if (
                path == HOME / "settings.json"
                and "install_dir" not in values
                and values.get("server") == "http://127.0.0.1:8123"
            ):
                del values["server"]
            if values.get("effects") == 0 and "voices" not in values:
                opts["voices"] = 0.0
            for k, value in opts.items():
                if k in ("music", "effects", "voices") and type(values.get(k)) in (int, float):
                    opts[k] = float(min(1, max(0, values[k])))
                    continue
                if isinstance(values.get(k), type(value)):
                    opts[k] = values[k]
        except (OSError, ValueError, AttributeError):
            pass
    opts["server"] = os.getenv("SWAY_SERVER", opts["server"])
    return opts


def copy_text(text: str) -> None:
    """Copy a room code or Telegram link to the desktop clipboard."""
    pg.scrap.init()
    pg.scrap.put(pg.SCRAP_TEXT, (text + "\x00").encode())


def save(opts):
    """Write user preferences as UTF-8 JSON, keeping session credentials in the OS keyring."""
    HOME.mkdir(exist_ok=True, parents=True)
    tmp = HOME / f"settings-{os.getpid()}.tmp"
    tmp.write_text(json.dumps(opts, ensure_ascii=False, indent=2), "utf8")
    tmp.replace(HOME / "settings.json")


@lru_cache(maxsize=130)
def image(file: str, w: int = 0, h: int = 0):
    """Load a resource in display format, optionally resizing it to an exact pixel size."""
    src = pg.image.load(str(ASSETS / file))
    src = src.convert_alpha() if src.get_alpha() is not None else src.convert()
    if w and h and src.get_size() != (w, h):
        src = pg.transform.smoothscale(src, (w, h))
    return src


# Sheet cells keep the drawing at source resolution until the final render.
SHEETS = [
    ["shu", "pashke", "akemi", "raik"],
    ["kentaru", "hiruko", "keiko", "akito"],
    ["iketani", "jerry", "kubi", "vashte", "clone"],
    ["ryu", "kitsu", "benkei", "teeru"],
]
SHEETS += [
    ["bar", "himera", "tsunami", "king_mouse"],
    ["ren", "hymn", "turtle", "kin"],
    ["true_medic", "ambitions", "i_leave"],
]
CELLS = {key: (sheet, i) for sheet, keys in enumerate(SHEETS) for i, key in enumerate(keys)}
CELLS["back"] = (2, 5)


@lru_cache(maxsize=4)
def sheet_image(n):
    """Load the full-resolution character or bonus sheet without converting all its pixels."""
    name = f"squad{n}" if n < 4 else f"bonus{n - 4}"
    # Keep the large RGB sheets in their native 24-bit format. Convert only
    # the small, filtered portraits that the client blits on every frame.
    return pg.image.load(str(ASSETS / "landscapes" / f"{name}.png"))


photos: dict[str, pg.Surface] = {}


def register_photo(key, pixels):
    """Keep downloaded RGB portraits in a bounded in-memory cache."""
    if len(photos) >= 128 and key not in photos:
        photos.pop(next(iter(photos)))
    photos[key] = pg.image.frombytes(pixels, (PHOTO_SIZE, PHOTO_SIZE), "RGB")
    portrait.cache_clear()


def portrait_source(key):
    """Resolve a catalogue identifier to a cropped atlas cell or a local portrait.

    Use the back for unknown identifiers so remote values cannot select arbitrary filesystem
    paths. Each crop removes the atlas gutter before scaling.
    """
    if key in photos:
        return photos[key]
    if key not in CARDS:
        key = "back"
    if key in CELLS:
        sheet, idx = CELLS[key]
        source = sheet_image(sheet)
        cols = 3 if sheet == 2 else 2
        w, h = source.get_width() / cols, source.get_height() / 2
        row, col = divmod(idx, cols)
        source = source.subsurface(
            pg.Rect(round(col * w) + 5, round(row * h) + 5, int(w) - 10, int(h) - 10)
        )
    else:
        source = image("cards/" + key + ".jpg")
    return source


@lru_cache(maxsize=114)
def portrait(key, size):
    """Produce a display-ready portrait with the crop biased toward the character's face."""
    return cover(portrait_source(key), size, 0.36).convert()


def cover(src, size, focus=0.5):
    """Fill a render slot from the full-size source, filtering only once."""
    w, h = size
    factor = min(src.get_width() / w, src.get_height() / h)
    box = pg.Rect(0, 0, max(1, round(w * factor)), max(1, round(h * factor)))
    box.centerx = src.get_width() // 2
    box.y = round((src.get_height() - box.h) * focus)
    return pg.transform.smoothscale(src.subsurface(box), size)


@lru_cache(maxsize=8)
def background(key, size, flip=False):
    """Fill the viewport with scenery and preserve both HUD margins on village maps."""
    # Menu preloading uses private software surfaces without accessing the window.
    src = pg.image.load(str(ASSETS / "landscapes" / (key + ".png"))).convert(32)
    if key in ("valley", "valley_iva"):
        # Keep the villages just inside the two HUD margins. Extend the edges
        # behind the controls so the field stays continuous at every scale.
        w, h = size
        top, bottom = round(h * 68 / 810), round(h * 725 / 810)
        layer = pg.Surface(size)
        map_image = pg.transform.smoothscale(src, (w, max(1, bottom - top)))
        layer.fill("#160E14")
        layer.blit(map_image, (0, top))
        edge = max(1, round(h * 0.075))
        layer.blit(gradient((w, edge), "#160E14", 255, False, False), (0, top))
        layer.blit(gradient((w, edge), "#160E14", 255, False, True), (0, bottom - edge))
        return layer
    scaled = cover(src, size)
    return pg.transform.flip(scaled, False, True) if flip else scaled


@lru_cache(maxsize=66)
def font(size, bold=False, display=""):
    """Choose the logo, title or body typeface with a bundled fallback for missing system fonts."""
    if display == "logo":
        return pg.font.Font(str(ASSETS / "fonts/Gang of Three.ttf"), size)
    families = (
        "georgia,cambria,dejavuserif,timesnewroman" if display == "title" else "segoeui,dejavusans,arial"
    )
    path = pg.font.match_font(families, bold=bold)
    if path and Path(path).name.lower() == "segoeuil.ttf":
        regular = Path(path).with_name("segoeui.ttf")
        if regular.is_file():
            path = str(regular)
    return pg.font.Font(path or str(ASSETS / "fonts/HanZi.ttf"), size)


@lru_cache(maxsize=512)
def text_width(label, size, bold, display):
    """Measure a label in physical pixels using the same cached font as the renderer."""
    return font(size, bold, display).size(label)[0]


@lru_cache(maxsize=390)
def lettering(label, size, color, bold, display):
    """Rasterize a label to a reusable alpha surface at the selected display size."""
    return font(size, bold, display).render(label, True, color).convert_alpha()


@lru_cache(maxsize=5)
def veil(size, alpha, col):
    """Cache a uniform translucent layer for shading part or all of a screen."""
    layer = pg.Surface(size)
    layer.fill(col)
    layer.set_alpha(alpha)
    return layer


@lru_cache(maxsize=8)
def shade(length, color, alpha, horizontal, reverse):
    """Build a one-pixel-wide opacity ramp along the requested axis using a smooth falloff."""
    # A thin ramp is stretched by the renderer along the constant axis.
    layer = pg.Surface((length, 1) if horizontal else (1, length), pg.SRCALPHA)
    for i in range(length):
        f = i / length if reverse else (1 - i / length)
        layer.set_at(
            (i, 0) if horizontal else (0, i), (*pg.Color(color)[:3], int(alpha * f * f * (3 - 2 * f)))
        )
    return layer


@lru_cache(maxsize=4)
def gradient(size, col, alpha, horizontal, reverse):
    """Stretch a cached opacity ramp across the constant dimension of a panel."""
    return pg.transform.scale(shade(size[0 if horizontal else 1], col, alpha, horizontal, reverse), size)


@lru_cache(maxsize=40)
def smooth_shape(size, points, fill, border, weight):
    """Render a small flat glyph once per size. Coordinates are fractions of its box."""
    scale = 4
    w, h = (s * scale for s in size)
    layer = pg.Surface((w, h), pg.SRCALPHA)
    if points is None:
        pg.draw.ellipse(layer, fill, layer.get_rect())
    else:
        inset = max(0, round(weight * scale / 2)) if border else 0
        path = [
            (round(inset + x * (w - inset * 2 - 1)), round(inset + y * (h - inset * 2 - 1)))
            for x, y in points
        ]
        if fill:
            pg.draw.polygon(layer, fill, path)
        if border:
            pg.draw.lines(layer, border, True, path, max(1, round(weight * scale)))
    return pg.transform.smoothscale(layer, size)


@lru_cache(maxsize=8)
def frame_layers(size, right, side, highlighted):
    """Build the frame from concentric insets of one parallelogram.

    The native-size cut is hidden under the opaque part of the border. Only
    the linework needs supersampling, so all fighters can share these layers.
    """
    w, h = size
    scale = 4
    trim = pg.Surface((w * scale, h * scale), pg.SRCALPHA)
    mask = pg.Surface(size, pg.SRCALPHA)

    def contour(inset, top=0, factor=scale):
        """Return inset frame corners with optional top clearance for the village stripe."""

        # Both opposite edges keep their slopes at every inset, including
        # the village stripe. Mirror the geometry, never the character art.
        def at(x, y):
            """Map reference coordinates to a scaled, optionally mirrored parallelogram."""
            a, b = x / 192, y / 320
            u, v = 39 + 192 * a - 39 * b, 10 * a + 320 * b
            return round(w * factor * (1 - u / 231 if right else u / 231)), round(h * factor * v / 330)

        return (
            at(inset, inset + top),
            at(192 - inset, inset + top),
            at(192 - inset, 320 - inset),
            at(inset, 320 - inset),
        )

    pg.draw.polygon(mask, "white", contour(3, factor=1))
    thickness = 3.6 if highlighted else 1.6
    gold = "#FFCA65" if highlighted else "#F5D29C"
    stripe = gold if highlighted else ("#A6CEA5", "#EA8966")[side]
    pg.draw.polygon(trim, "#140F13", contour(0))
    pg.draw.polygon(trim, gold, contour(2.4))
    pg.draw.polygon(trim, "#22171B", contour(2.4 + thickness))
    edge = 3.6 + thickness
    pg.draw.polygon(trim, stripe, contour(edge))
    pg.draw.polygon(trim, (0, 0, 0, 0), contour(edge, top=5))
    return mask, pg.transform.smoothscale(trim, size)


@lru_cache(maxsize=20)
def fighter(key, size, right, side, highlighted):
    """Combine portrait, transparency mask and shared border without mutating cached artwork."""
    mask, trim = frame_layers(size, right, side, highlighted)
    tile = portrait(key, size).convert_alpha()
    tile.blit(mask, (0, 0), special_flags=pg.BLEND_RGBA_MULT)
    tile.blit(trim, (0, 0), special_flags=pg.BLEND_PREMULTIPLIED)
    return tile


@lru_cache(maxsize=48)
def fan_card(key, size, angle, raised):
    """Rotate the large original and downsample once, including the painted edge."""
    w, h = size
    scale = 4
    card = cover(portrait_source(key), (w * scale, h * scale), 0.36).convert_alpha()
    shade_size = (w * scale, h * scale // 2)
    card.blit(gradient(shade_size, "#100D12", 247, False, True), (0, shade_size[1]))
    pg.draw.rect(card, "#251117", card.get_rect(), max(2, round(w * scale * 0.039)))
    inset = max(1, round(w * scale * 0.011))
    pg.draw.rect(
        card,
        "#FFDF8C" if raised else "#DBB57E",
        card.get_rect().inflate(-2 * inset, -2 * inset),
        max(2, round(w * scale * (0.036 if raised else 0.019))),
    )
    # A transparent gutter lets the rotation filter sample past all four edges.
    padded = pg.Surface((w * scale + 8, h * scale + 8), pg.SRCALPHA)
    padded.blit(card, (4, 4))
    tilted = pg.transform.rotozoom(padded, angle, 1)
    return pg.transform.smoothscale(tilted, tuple(round(d / scale) for d in tilted.get_size()))


@lru_cache(maxsize=60)
def ink_tile(source, size, tint=None):
    """Match HUD artwork. Source rectangles use half the atlas resolution."""
    sheet = image("landscapes/match-ink.png")
    part = sheet.subsurface(tuple(v * 2 for v in source))
    tile = pg.transform.smoothscale(part, size)
    if tint:
        tile.fill(tint, special_flags=pg.BLEND_RGB_ADD)
    return tile


def release():
    """Drop display and font caches before SDL invalidates their underlying handles."""
    # Font and mixer handles are invalid after pygame.quit().
    reset_scale()
    for item in (font, sheet_image, image, shade):
        item.cache_clear()


def reset_scale():
    """Invalidate size-dependent surfaces and text measurements when the viewport changes."""
    for item in (
        background,
        portrait,
        smooth_shape,
        frame_layers,
        fighter,
        fan_card,
        ink_tile,
        veil,
        gradient,
        lettering,
        text_width,
    ):
        item.cache_clear()
