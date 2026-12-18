"""The player's private reserve and the two public turn actions."""

import math

import pygame as pg

from sway_game.client import resources as art
from sway_game.client.hud import brush, council
from sway_game.client.ui import BLUE, BRASS, GOLD, INK, IVORY, MUTED, TEAL, WINE
from sway_game.content import CARDS
from sway_game.core.models import BASE, PRICE

RESERVE_AREA = (355, 670, 730, 140)
FAN_SIZE = 7
PAGE_SIZE = 12


def home_cards(g):
    """Return only the viewing seat's characters currently in reserve."""
    return [card for card in g["cards"] if card["owner"] == g["side"] and card["point"] == BASE]


def fan_layout(count):
    """Space the centres and tangents on the same shallow circle."""
    step = min(87, 453 / max(1, count - 1))
    width = min(79, step - 8)
    radius = 1960
    for i in range(count):
        arc = (i - (count - 1) / 2) * step / radius
        x = 720 + radius * math.sin(arc)
        y = 732 + radius * (1 - math.cos(arc))
        yield x, y, width, arc


def fan(u, cards, moving):
    """Arrange a visible slice of the reserve and register selectable portrait regions."""
    layout = list(fan_layout(len(cards)))
    draws = []
    for i, (c, (x, y, width, arc)) in enumerate(zip(cards, layout, strict=True)):
        # The hit area stays fixed while the painted card lifts. Adjacent
        # regions meet on the bisector even for an even number of cards.
        left = round((layout[i - 1][0] + x) / 2 if i else x - width / 2 - 5)
        right = round((layout[i + 1][0] + x) / 2 if i + 1 < len(cards) else x + width / 2 + 5)
        b = left, max(666, round(y - 68)), right - left, 126
        u.hit(b, ("pick", c["id"]))
        hot = u.hot(b) or moving == c["id"]
        draws.append((hot, c, x, y, width, arc))

    for hot, c, x, y, width, arc in sorted(draws, key=lambda row: row[0]):
        if hot:
            y -= 11
        img = art.fan_card(c["key"], (u.px(width), u.px(114)), -math.degrees(arc), hot)
        u.surface.blit(img, img.get_rect(center=u.pos(x, y)), special_flags=pg.BLEND_PREMULTIPLIED)
        u.text(
            "Клон" if c["key"] == "clone" else CARDS[c["key"]].name.split()[0],
            x - 39 * math.sin(arc),
            y + 39 * math.cos(arc),
            16,
            GOLD if hot else IVORY,
            True,
            width=width - 7,
            shadow=True,
        )


def deck(a):
    """Draw the bonus supply and its purchase control using the current player's balance."""
    g, u = a.game, a.ui
    p = g["players"][g["side"]]
    amount = p["bonuses"]
    b = 12, 694, 254, 100
    ready = g["side"] == g["active"] and p["points"] >= PRICE and bool(amount)
    hot = ready and u.hot(b)
    brush(u, 121, 750, 308, 83, WINE if hot else INK)
    for i in range(min(3, amount) - 1, -1, -1):
        u.picture("back", (24 + 6 * i, 708 - 4 * i - 6 * hot, 58, 83), GOLD if hot else BRASS, 1.5)
    if amount:
        u.text("Взять бонус", 177, 733, 21, IVORY if ready else MUTED, True)
        u.text(f"{PRICE} ОЗ", 177, 765, 19, GOLD if ready else MUTED, True)
        u.diamond(81, 779, 17, INK)
        u.diamond(81, 779, 16, BRASS, 1)
        u.text(amount, 81, 778, 16, IVORY, True)
    else:
        u.text("Колода пуста", 139, 748, 21, MUTED, True)
    if ready:
        u.hit(b, ("confirm", {"action": "buy"}))
    elif amount and u.hot(b):
        brush(u, 135, 677, 231, 35)
        msg = f"Не хватает {PRICE - p['points']} ОЗ" if g["side"] == g["active"] else "Ход соперника"
        u.text(msg, 135, 677, 16, GOLD, True)


def hand(a, selected, returning):
    """Render the scrollable reserve, selection state and legal return area for a moving card."""
    u, g = a.ui, a.game
    u.fade((0, 695, 1440, 115), 190, reverse=True)
    if a.pending:
        stay = next((cmd for cmd in a.pending if cmd["action"] == "owl" and cmd["point"] == a.point), None)
        if stay:
            u.button("Остаться  ·  +2 скорости", (62, 719, 330, 54), ("confirm", stay), "gold")
        brush(u, 720, 746, 428, 68)
        u.text("Выберите подсвеченную точку", 720, 746, 23, IVORY, True)
        u.button("Отмена", (1126, 719, 255, 54), "cancel")
        return
    home = home_cards(g)
    n = len(home)
    if selected:
        brush(u, 159, 748, 377, 86)
        u.text(CARDS[selected["key"]].name, 157, 732, 22, IVORY, True, width=274)
        u.text(
            f"ХП {selected['hp']}   ·   ЧК {selected['chakra']}   ·   Скорость {selected['pace']}",
            157,
            765,
            17,
            GOLD,
            True,
            width=276,
        )
        u.button("Сведения", (1100, 718, 158, 55), ("inspect", selected["id"]), size=18)
        u.button("Отмена", (1273, 718, 143, 55), "cancel", size=18)
        if returning:
            brush(u, 720, 745, 737, 99, "#804028" if u.hot(RESERVE_AREA) else WINE)
            u.text("Вернуть в резерв", 720, 735, 25, IVORY, True)
            u.text("Нажмите или перетащите карту сюда", 720, 769, 17, GOLD)
            u.hit(RESERVE_AREA, ("place", BASE))
            return
    else:
        deck(a)
        council(a, (1004, 707, 225, 83))
        turn = g["active"] == g["side"]
        b = 1238, 705, 202, 86
        hot = turn and u.hot(b)
        brush(u, 1361, 749, 255, 83, "#CF4224" if hot else "#AC301C" if turn else INK)
        u.text("Завершить ход", 1335, 746, 21, IVORY if turn else MUTED, True, width=173)
        if turn:
            brush(u, 1337, 776, 156, 5, GOLD if hot else "#EA9145")
            u.hit(b, ("confirm", {"action": "end"}))
    if not n:
        brush(u, 720, 750, 332, 60)
        u.text("Резерв пуст", 720, 749, 21, MUTED, True)
        return
    a.hand = a.hand % n if n > FAN_SIZE else 0
    if selected and selected["point"] == BASE:
        index = home.index(selected)
        if (index - a.hand) % n >= FAN_SIZE:
            a.hand = index - FAN_SIZE // 2
    shown = (home[a.hand :] + home[: a.hand])[:FAN_SIZE]
    fan(u, shown, a.moving)
    hover = u.action_at(u.mouse)
    if not selected and not a.modal and isinstance(hover, tuple) and hover[0] == "pick":
        c = next(card for card in g["cards"] if card["id"] == hover[1])
        brush(u, 150, 677, 301, 36)
        u.text(f"ХП {c['hp']}   ·   ЧК {c['chakra']}   ·   Скорость {c['pace']}", 148, 677, 17, GOLD, True)
    if selected:
        return
    b = 301, 708, 140, 82
    brush(u, 371, 748, 146, 76, WINE if u.hot(b) else INK)
    u.text("РЕЗЕРВ", 371, 733, 18, GOLD if u.hot(b) else IVORY, True)
    u.text(n, 355, 764, 20, GOLD, True)
    u.shape((375, 758, 20, 11), ((0, 0.8), (0.5, 0), (1, 0.8), (0.92, 1), (0.5, 0.28), (0.08, 1)), GOLD)
    u.hit(b, "reserve")
    if n > FAN_SIZE:
        for x, direction in ((331, -1), (411, 1)):
            u.button("‹" if direction < 0 else "›", (x - 19, 669, 38, 35), ("hand", direction), size=22)


def drawer(a):
    """Expand all reserve slots. Extra summons and converted units may span pages."""
    u = a.ui
    home = home_cards(a.game)
    last = max(0, (len(home) - 1) // PAGE_SIZE)
    a.page = min(a.page, last)
    cards = home[a.page * PAGE_SIZE : (a.page + 1) * PAGE_SIZE]
    two_rows = len(cards) > 6
    top = 124 if two_rows else 232
    u.panel((136, top, 1168, 665 if two_rows else 396))
    u.text(f"РЕЗЕРВ   ·   {len(home)}", 190, top + 44, 25, IVORY, True, "left")
    u.text("Выберите бойца или нажмите ПКМ для сведений", 720, top + 44, 18, GOLD)
    u.button("Свернуть", (1100, top + 21, 166, 46), "cancel", size=18)
    for i, card in enumerate(cards):
        row, col = divmod(i, 6)
        count = min(6, len(cards) - row * 6)
        x = 720 + 181 * (col - (count - 1) / 2)
        y = top + 91 + row * 264
        b = (x - 80, y, 160, 240)
        hot = u.hot(b)
        u.picture(card["key"], (x - 78, y, 156, 181), GOLD if hot else BRASS, 3 if hot else 1)
        u.text(CARDS[card["key"]].name, x, y + 198, 18, GOLD if hot else IVORY, True, width=166)
        u.text(f"ХП {card['hp']}", x - 53, y + 225, 16, TEAL, True)
        u.text(f"ЧК {card['chakra']}", x + 10, y + 225, 16, BLUE, True)
        u.text(f"Ск {card['pace']}", x + 63, y + 225, 15, MUTED, True)
        u.hit(b, ("pick", card["id"]))
    if last:
        for d in (-1, 1):
            u.button(
                "‹" if d == -1 else "›",
                (700 + d * 87, top + 601, 40, 42),
                ("page", d),
                enabled=0 <= a.page + d <= last,
            )
        u.text(f"{a.page + 1} / {last + 1}", 720, top + 622, 17, IVORY, True)
