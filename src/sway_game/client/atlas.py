"""Card folio. All portrait links and demonstrations use the public catalogue only."""

import pygame as pg

from sway_game.client import resources
from sway_game.client.audio import samples
from sway_game.client.ui import BRASS, GOLD, INK, IVORY, NIGHT, wrapped_lines
from sway_game.content import CARDS, VILLAGES
from sway_game.core.models import PRICE

PAPER = "#F5E7CF"
STRIP = "#E8D3AF"
LINE = "#C7AC83"
SEPIA = "#704B36"
CARMINE = "#842A31"

# Portrait references on bonus scrolls are explanatory, never checks of a live hand.
RELATED = {
    "bar": ("shu", "hiruko", "akemi"),
    "himera": ("hiruko",),
    "king_mouse": ("jerry", "shu"),
    "tsunami": ("kentaru", "iketani", "akemi", "kubi"),
    "ren": ("shu", "pashke", "kentaru"),
    "hymn": ("keiko", "akito", "teeru"),
    "turtle": ("clone",) * 4,
    "kin": ("benkei",),
    "true_medic": ("akito",),
    "ambitions": ("keiko",),
    "i_leave": ("hiruko",),
}


def icon(u, x, y, kind):
    """Draw the selected attribute emblem relative to its label in the card folio."""

    def poly(pts):
        """Fill one component of the emblem after translating the local outline to canvas pixels."""
        pg.draw.polygon(u.surface, CARMINE, [u.pos(x + a, y + b) for a, b in pts])

    if kind == 0:
        poly(
            [
                (-13, -3),
                (-11, -9),
                (-5, -11),
                (0, -6),
                (5, -11),
                (11, -9),
                (13, -3),
                (10, 3),
                (0, 12),
                (-10, 3),
            ]
        )
    elif kind == 1:
        poly([(0, -15), (-9, -1), (-9, 6), (-4, 11), (4, 11), (9, 6), (9, -1)])
        u.diamond(x, y + 3, 4, STRIP)
    elif kind == 2:
        for i in (-6, 5):
            poly([(i - 6, -10), (i, -10), (i + 7, 0), (i, 10), (i - 6, 10), (i + 1, 0)])
    else:
        poly([(0, -13), (11, -9), (10, 3), (6, 9), (0, 13), (-6, 9), (-10, 3), (-11, -9)])
        poly([(0, -12), (2, -9), (-2, -9)])
        u.line(x, y - 8, x, y + 7, STRIP, 2)


def folio(u, key):
    """Lay out the selected card's illustration and catalogue identity."""
    d = CARDS[key]
    u.scene("mount" if not d.village else "quarry")
    u.dim(176)
    u.button("‹   Назад", (78, 37, 148, 49), "back")
    u.text("КОЛЛЕКЦИЯ    /    " + ("БОНУС" if d.bonus else "ПЕРСОНАЖ"), 256, 61, 17, GOLD, True, "left")
    u.rect((85, 126, 1280, 637), NIGHT)
    u.rect((78, 117, 1284, 637), PAPER, BRASS, 2)
    u.rect((78, 117, 429, 637), INK, GOLD, 2)
    u.picture(key, (81, 120, 423, 631))
    u.fade((81, 581, 423, 170), 246, reverse=True)
    u.rect((93, 132, 399, 607), None, BRASS)
    for x, s in ((93, 1), (492, -1)):
        for y, r in ((132, 1), (739, -1)):
            u.line(x, y, x + s * 32, y, GOLD, 3)
            u.line(x, y, x, y + r * 32, GOLD, 3)
    u.text(VILLAGES[d.village].upper(), 292, 699, 21, IVORY, True, shadow=True)
    for i in (-1, 1):
        u.seal(292 + i * 153, 699, 8)
    u.text("Бонусная карта" if d.bonus else d.role, 550, 162, 20, SEPIA, True, "left", 650)
    u.text(d.name, 548, 210, 41, INK, True, "left", 745)
    u.line(550, 250, 1318, 250, LINE)
    u.diamond(1318, 250, 5, CARMINE)


def portraits(a, keys, y, label):
    """Paint related portraits and register navigation targets for the displayed keys."""
    u = a.ui
    u.text(label, 550, y, 18, CARMINE, True, "left", 205)
    if not keys:
        u.text("Нет", 763, y, 20, SEPIA, False, "left")
    for i, k in enumerate(keys):
        x = 765 + i * (125 if len(keys) > 2 else 247)
        b = (x, y - 32, 59, 65)
        enabled = not a.game
        u.picture(k, b, CARMINE if enabled and u.hot(b) else SEPIA, 2)
        if len(keys) <= 2:
            u.text(CARDS[k].name, x + 72, y, 19, INK, True, "left", 164)
        if enabled:
            u.hit(b, ("related", k))


def details(a, key, c=None):
    """Render static catalogue information or an owned instance's current statistics.

    Preview controls and related-card navigation are restricted to the collection.
    """
    d = CARDS[key]
    u = a.ui
    folio(u, key)
    if not a.game:
        if samples(key):
            u.button(
                "Остановить" if a.audio.speaking else "Послушать голос",
                (901, 37, 230, 49),
                ("preview", key),
                enabled=bool(a.opts["voices"]) and a.audio.enabled,
                size=18,
            )
        u.button(
            "Показать эффект" if d.bonus else "Техника в бою",
            (1148, 37, 214, 49),
            ("demo", "tech"),
            "red",
            size=18,
        )
    if d.bonus:
        u.rect((550, 272, 768, 80), STRIP)
        u.seal(585, 312, 17, CARMINE)
        u.text(f"{PRICE} ОЗ", 623, 312, 27, INK, True, "left")
        u.text("Срабатывает при покупке", 1289, 312, 20, SEPIA, True, "right")
        u.text("ДЕЙСТВИЕ БОНУСА", 550, 410, 18, CARMINE, True, "left")
        u.wrap(d.description, 550, 463, 749, 24, INK, 34)
        u.line(550, 598, 1318, 598, LINE)
        title = "Примеры бойцов" if key in ("bar", "ren", "hymn") else "Связанные карты"
        portraits(a, RELATED[key], 664, title)
        return
    stats = (
        (c["hp"], c["chakra"], c["pace"], c["resist"]) if c else (d.health, d.chakra, d.pace, d.resistance)
    )
    u.rect((550, 268, 768, 78), STRIP)
    for i, (name, value) in enumerate(
        zip(("Здоровье", "Чакра", "Скорость", "Стойкость"), stats, strict=True)
    ):
        x = 550 + 192 * i
        if i:
            u.line(x, 282, x, 332, LINE)
        icon(u, x + 33, 307, i)
        u.text(name, x + 62, 290, 16, SEPIA, True, "left")
        u.text(value, x + 62, 318, 25, INK, True, "left")
    u.text("ТЕХНИКА", 550, 379, 17, CARMINE, True, "left")
    tech = f"{d.tech}    /    Сила {d.power}"
    if c:
        tech += f"    /    Урон до защиты {c['damage']}"
    u.text(tech, 1317, 379, 18, SEPIA, True, "right", 580)
    u.text(d.technique, 550, 415, 24, INK, True, "left", 764)
    u.line(550, 449, 1318, 449, LINE)
    u.text("УНИКАЛЬНАЯ СПОСОБНОСТЬ", 550, 477, 17, CARMINE, True, "left")
    if not a.game and d.ability != "–":
        u.button("Показать", (1179, 459, 139, 38), ("demo", "ability"), "plain", size=17)
    u.text(d.ability if d.ability != "–" else "Нет", 550, 511, 24, INK, True, "left", 740)
    for size in (20, 19, 18, 17, 16):
        lines = list(wrapped_lines(d.description, resources.font(u.px(size)), u.px(765)))
        if len(lines) <= 4 or size <= 18 and len(lines) <= 5:
            break
    leading = min(25, 80 / max(1, len(lines) - 1))
    for i, line in enumerate(lines):
        u.text(line, 550, 547 + leading * i, size, INK, False, "left", 765)
    u.line(550, 641, 1318, 641, LINE)
    if c and c["bar"]:
        u.text("СИНЕРГИЯ", 550, 690, 18, CARMINE, True, "left")
        u.text("Любой союзник на точке", 763, 690, 20, INK, True, "left")
    else:
        portraits(a, d.synergy, 690, "СИНЕРГИЯ")
    if c:
        flags = [
            msg
            for k, msg in (
                ("kin", "Признание +1"),
                ("chains", "Цепи +4"),
                ("blocked", "Обездвижен"),
                ("boost", "Усиление +4"),
                ("attacked", "Уже атаковал"),
                ("healed", "Лечил"),
                ("used", "Умение применено"),
                ("trap", "Ловушка сыграна"),
            )
            if c[k]
        ]
        if c["copy"]:
            flags.append("Копия • " + CARDS[c["copy"]].name)
        u.text("   /   ".join(flags), 1360, 61, 18, IVORY, True, "right", 731)
