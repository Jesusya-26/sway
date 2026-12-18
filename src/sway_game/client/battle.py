"""The local and online screens both consume a filtered PlayerView."""

import math

import pygame as pg

from sway_game.client.hud import brush, clock_text, council, handoff, header, stamp, tools
from sway_game.client.reserve import RESERVE_AREA, drawer, hand
from sway_game.client.resources import fighter
from sway_game.client.ui import (
    BLUE,
    BRASS,
    FAINT,
    GOLD,
    INK,
    IVORY,
    MUTED,
    NIGHT,
    RUBY,
    TEAL,
    VILLAGE,
)
from sway_game.content import CARDS, VILLAGES
from sway_game.core.models import BASE, POINTS, PRICE, Board
from sway_game.protocol import ACTION_NAMES, REASONS

SCENERY = ("cedars", "canopy", "mount", "bridge", "horan", "falls", "canyon", "mesa", "quarry")


def center(point, side):
    """Map a board index or reserve to its center in the viewing village's orientation."""
    if point == BASE:
        return 720, 740
    i = 8 - point if side else point
    return (281 + 439 * (i % 3), 580 - i // 3 * 174)


def card_by_id(g, uid):
    """Resolve a visible instance ID in the current snapshot, returning None if it vanished."""
    return next((c for c in g["cards"] if c["id"] == uid), None)


def moves(c):
    """Index available moves and retreats by destination, including the reserve."""
    return {v["point"]: v for v in c["actions"] if v["action"] in ("move", "return")}


def area(point, side):
    """Return the logical drop rectangle for a point or the player's reserve."""
    if point == BASE:
        return pg.Rect(RESERVE_AREA)
    x, y = center(point, side)
    return pg.Rect(x - 155, y - 85, 310, 170)


def drop_at(a, pos):
    """Return the selected card's legal command under the pointer, if any."""
    c = card_by_id(a.game, a.moving)
    if c and c["owner"] == a.game["side"]:
        for dest, cmd in moves(c).items():
            if area(dest, c["owner"]).collidepoint(pos):
                return cmd
    return None


def token(u, c, b, selected):
    """Draw a field portrait and its selection treatment inside a point's card slot."""
    x, y, w, h = b
    col = GOLD if selected else VILLAGE[c["owner"]]
    u.rect((x - 2, y - 2, w + 4, h + 8), NIGHT)
    u.picture(c["key"], b, col, 3 if selected else 1)
    if selected:
        u.diamond(x + w / 2, y, 7, GOLD)
    if c["blocked"]:
        u.diamond(x + 11, y + 10, 9, RUBY)
        u.text("!", x + 11, y + 10, 16, IVORY, True)
    d = CARDS[c["key"]]
    u.meter(x, y + h, w, c["hp"], d.health, TEAL, 3)
    u.meter(x, y + h + 3, w, c["chakra"], d.chakra, BLUE, 3)


def territory(a, i, allowed):
    """Render one location, its occupants and any legal movement or selection targets."""
    g, u = a.game, a.ui
    me = g["side"]
    x, y = center(i, me)
    box = area(i, me)
    clickable = not a.pending and not a.moving
    hot = (clickable or allowed) and u.hot(box)
    ctrl = g["control"][i]
    if clickable:
        u.hit(box, ("point", i))
    if allowed:
        u.hit(box, ("place", i) if a.moving else ("confirm", allowed))
    w = 248 if i == 4 else 166 if i in (3, 5) else 190
    left = x - w / 2 + 19
    if allowed:
        for sign in (-1, 1):
            u.seal(x + sign * (w / 2 + 24), y, 13 if hot else 10, GOLD)
    if ctrl is not None:
        brush(u, x, y + 18, w - 24, 9, VILLAGE[ctrl])
    bg = IVORY if allowed and hot else GOLD if allowed else "#422028" if hot else INK
    brush(u, x, y, w, 37, bg)
    u.text(POINTS[i], x + 14, y - 1, 20, INK if allowed else GOLD if hot else IVORY, True, width=w - 54)
    seal = ("#235448", "#A0311E")[ctrl] if ctrl is not None else "#A5331B"
    corners = ((0, 0.1), (0.9, 0), (1, 0.9), (0.1, 1))
    u.shape((left - 15, y - 15, 30, 30), corners, seal, VILLAGE[ctrl] if ctrl is not None else GOLD, 1.5)
    u.text(Board.points[i].income(me), left, y - 1, 19, IVORY, True)
    for side in (me, 1 - me):
        crew = [c for c in g["cards"] if c["point"] == i and c["owner"] == side]
        for j, c in enumerate(crew):
            cx = x + (j - (len(crew) - 1) / 2) * 63
            b = cx - 27, y + (23 if side == me else -82), 54, 53
            pick = side == me and not a.pending and not allowed
            token(u, c, b, c["id"] == a.moving or pick and u.hot(b))
            if pick:
                u.hit(b, ("pick", c["id"]))


def routes(u, side, c, allowed):
    """Draw paths from the selected card to its permitted destinations in viewer coordinates."""
    ox, oy = center(c["point"], side)
    for dest in allowed:
        x, y = center(dest, side)
        if c["point"] == BASE:
            ox, oy = x, 676
        if dest == BASE:
            x, y = ox, 676
        n = math.ceil(math.hypot(x - ox, y - oy) / 17)
        for j in range(1, n):
            px, py = ox + (x - ox) * j / n, oy + (y - oy) * j / n
            u.diamond(px, py, 4, NIGHT)
            u.diamond(px, py, 2.7, GOLD)


def board(a):
    """Draw the shared map and expose only public controls during a local handoff.

    Normal play adds private reserve and action targets from the same player snapshot used for
    online play.
    """
    u, g = a.ui, a.game
    me = g["side"]
    u.scene("valley_iva" if me else "valley")
    header(a)
    c = card_by_id(g, a.moving)
    allowed = moves(c) if c else {v["point"]: v for v in a.pending}
    if c or a.pending:
        u.shade((0, 118, 1440, 550), 64)
    if c:
        routes(u, me, c, allowed)
    for i in range(9):
        territory(a, i, allowed.get(i))
    if a.handoff:
        handoff(a)
        return
    tools(a)
    hand(a, c, BASE in allowed)
    if a.dragging and c:
        x, y = u.mouse
        u.picture(c["key"], (x - 38, y - 96, 76, 95), GOLD if drop_at(a, u.mouse) else MUTED)


def combatant(a, c, x, y, right):
    """Draw one combat slot and register only the interactions visible to the viewing seat."""
    u = a.ui
    available = any(v["target"] == c["id"] for v in a.pending)
    selectable = not a.pending and not right
    hot = False
    if available or selectable:
        action = ("target" if available else "select", c["id"])
        # Align the hit area with the slanted portrait. Keep the name and bars
        # directly below it clickable, even while the frame rises on hover.
        for i in range(10):
            offset = (1 - 2 * right) * (18 - i * 3.6)
            strip = (x + offset - 96, y + 29 * i, 192, 29)
            u.hit(strip, action)
            hot |= u.hot(strip)
        footer = x - 96, y + 290, 192, 115
        u.hit(footer, action)
        hot |= u.hot(footer)
    if hot:
        y -= 10
    side = c["owner"]
    active = available or c["id"] == a.selected or hot
    img = fighter(c["key"], (u.px(231), u.px(330)), right, side, active)
    u.surface.blit(img, img.get_rect(midtop=u.pos(x, y)), special_flags=pg.BLEND_PREMULTIPLIED)
    if available:
        u.diamond(x, y + 8, 17, NIGHT)
        u.seal(x, y + 8, 14, GOLD)
    if c["blocked"]:
        brush(u, x, y + 267, 176, 38, RUBY)
        u.text("Обездвижен", x, y + 267, 17, IVORY, True)
    d = CARDS[c["key"]]
    brush(u, x, y + 372, 191, 74)
    brush(u, x, y + 313, 193, 49, "#8E4423" if active else ("#203D34", "#61251C")[side])
    u.text(
        "Клон" if c["key"] == "clone" else d.name.split()[0],
        x,
        y + 311,
        25,
        GOLD if active else IVORY,
        True,
        width=166,
    )
    for i, (name, value, cap, color) in enumerate(
        [("ХП", c["hp"], d.health, TEAL), ("ЧК", c["chakra"], d.chakra, BLUE)]
    ):
        cy = y + 361 + i * 27
        u.text(name, x - 60, cy, 15, MUTED, True)
        u.meter(x - 37, cy - 3, 76, value, cap, color, 7)
        u.text(value, x + 63, cy, 19, IVORY, True)


def point(a):
    """Render both lineups and the current action or target selection at one location."""
    g, u = a.game, a.ui
    p, me = a.point, g["side"]
    u.scene(SCENERY[p])
    u.fade((0, 373, 1440, 437), 246, reverse=True)
    header(a)
    ctrl = g["control"][p]
    brush(u, 720, 161, 350 if p == 4 else 288, 58)
    u.text(POINTS[p], 720, 159, 32, IVORY, True)
    brush(u, 720, 211, 320, 38)
    control = "За контроль" if ctrl is None else VILLAGES[ctrl]
    income = Board.points[p].income(me if ctrl is None else ctrl)
    u.text(f"{control}   +{income} ОЗ", 720, 210, 18, GOLD if ctrl is None else VILLAGE[ctrl], True)
    stamp(u, (623, 13, 194, 150), 720, 428, 194, 150)
    for j, side in enumerate((me, 1 - me)):
        crew = [c for c in g["cards"] if c["point"] == p and c["owner"] == side]
        middle = 338 + j * 764
        if not crew:
            brush(u, middle, 428, 298, 53)
            u.text("Нет бойцов на точке", middle, 427, 21, MUTED)
        for k, c in enumerate(crew):
            offset = k - (len(crew) - 1) / 2
            x = middle + offset * 196
            combatant(a, c, x, 250 + (1 - 2 * j) * offset * 15, bool(j))
    tools(a)
    left = 10, 716, 220, 73
    brush(u, 89, 753, 293, 76, "#482128" if u.hot(left) else INK)
    u.line(36, 751, 62, 751, GOLD, 2)
    u.shape((34, 740, 13, 23), ((0, 0.5), (0.88, 0), (1, 0.075), (0.24, 0.5), (1, 0.925), (0.88, 1)), GOLD)
    u.text("Отмена" if a.pending else "На поле", 140, 750, 23, IVORY, True)
    u.hit(left, "cancel" if a.pending else "back")
    if a.pending:
        brush(u, 720, 750, 640, 67, RUBY)
        u.text(
            ACTION_NAMES[a.pending[0]["action"]] + "   ·   Выберите цель",
            720,
            750,
            22,
            IVORY,
            True,
            width=569,
        )
    else:
        present = any(c["point"] == p and c["owner"] == me for c in g["cards"])
        if not present:
            hint, sub = "Здесь нет ваших бойцов", "Перемещайте бойцов на общем поле"
        elif me != g["active"]:
            hint, sub = "Ход соперника", "Можно изучить свои карты"
        else:
            hint, sub = "Выберите своего бойца", "ЛКМ — действия     /     ПКМ — сведения"
        brush(u, 720, 752, 430, 77)
        u.text(hint, 720, 735, 23, IVORY, True)
        u.text(sub, 720, 769, 17, GOLD)
        council(a, (1160, 710, 254, 83))


def dialog(a):
    """Overlay the active match dialog and restrict input to its available controls."""
    u, g = a.ui, a.game
    modal = a.modal
    if not modal:
        return
    u.targets.clear()
    u.shade((0, 116, 1440, 694), 169)
    if modal == "reserve":
        drawer(a)
        return
    if modal == "card":
        c = card_by_id(g, a.selected)
        if not c or c["owner"] != g["side"]:
            a.cancel()
            return
        opts = list(dict.fromkeys(cmd["action"] for cmd in c["actions"]))
        height = max(475, 248 + len(opts) * 57)
        y = (810 - height) // 2
        u.panel((286, y, 868, height))
        u.picture(c["key"], (327, y + (height - 389) // 2, 268, 389), BRASS)
        u.text(CARDS[c["key"]].name, 646, y + 59, 32, IVORY, True, "left", width=464)
        u.text(
            f"ХП {c['hp']}     Чакра {c['chakra']}     Скорость {c['pace']}",
            646,
            y + 108,
            19,
            GOLD,
            True,
            "left",
        )
        if not opts:
            u.text("Нет доступных действий", 645, y + 209, 21, MUTED, False, "left")
        for j, act in enumerate(opts):
            u.button(
                ACTION_NAMES[act],
                (644, y + 151 + j * 57, 465, 49),
                ("option", act),
                "red" if j == 0 else "plain",
            )
        u.button("Сведения", (644, y + height - 84, 224, 49), ("option", "info"))
        u.button("Отмена", (884, y + height - 84, 225, 49), ("option", "cancel"))
    elif modal == "confirm":
        cmd = a.confirm
        action = cmd["action"]
        if action == "council":
            u.panel((374, 226, 692, 356))
            left = g["players"][g["side"]]["councils"]
            u.text("Созвать Совет джонинов?", 720, 291, 34, IVORY, True, "center", 605)
            t = g["remaining"]
            u.text(f"{clock_text(t)}    →    {clock_text(t + 60)}", 720, 360, 35, GOLD, True)
            u.text(
                f"Осталось созывов: {left} из 2. Продлевать ход можно один раз.",
                720,
                423,
                19,
                IVORY,
                width=603,
            )
            u.button("Отмена", (431, 475, 272, 61), "cancel")
            u.button("Продлить на 60 с", (729, 475, 280, 61), "submit", "red")
            return
        c = card_by_id(g, cmd.get("target"))
        desc = (
            CARDS[c["key"]].name
            if c
            else {
                "buy": f"Стоимость {PRICE} ОЗ   ·   Останется {g['players'][g['side']]['points'] - PRICE} ОЗ",
                "surrender": "Вам будет засчитано поражение",
                "end": "Передать ход сопернику",
            }.get(action, "Подтвердите действие")
        )
        if action == "owl" and c and cmd["point"] == c["point"]:
            desc += "  ·  +2 скорости без перемещения"
        elif cmd.get("point", -1) >= 0:
            desc = (desc + " → " if c else "") + POINTS[cmd["point"]]

        u.panel((374, 250, 692, 303))
        u.text(ACTION_NAMES[action], 720, 315, 34, IVORY, True, "center", 600)
        u.text(desc, 720, 389, 23, GOLD, width=590)
        u.button("Отмена", (431, 447, 272, 61), "cancel")
        u.button("Подтвердить", (729, 447, 280, 61), "submit", "red")
    elif modal == "pause":
        u.panel((446, 156, 548, 504))
        u.text("Меню партии", 720, 231, 36, IVORY, True)
        if g["remaining"] is not None:
            u.text("Время хода идёт", 720, 284, 19, GOLD)
        for j, (label, act) in enumerate(
            [
                ("Продолжить", "cancel"),
                ("Журнал", "journal"),
                ("Настройки", "settings"),
                ("Сдаться", ("confirm", {"action": "surrender"})),
            ]
        ):
            u.button(label, (515, 333 + 70 * j, 410, 54), act, "red" if j == 3 else "plain")


def journal(a):
    """Display the player's visible event history without reading the underlying engine."""
    u = a.ui
    u.page("Журнал партии", "cedars")
    events = a.game["events"][::-1]
    if not events:
        u.text("Первый ход ещё впереди", 720, 412, 25, MUTED)
    for i, e in enumerate(events[a.page * 12 : a.page * 12 + 12]):
        y = 157 + i * 46
        col = GOLD if e["kind"] in ("start", "council") else IVORY
        u.diamond(189, y, 6, BRASS)
        u.text(e["text"], 218, y, 20, col, False, "left", 1030)
        u.line(212, y + 23, 1236, y + 23, FAINT)
    u.button("Новее", (454, 722, 255, 52), ("page", -1), enabled=a.page > 0)
    u.button("Ранее", (731, 722, 255, 52), ("page", 1), enabled=len(events) > (a.page + 1) * 12)


def result(a):
    """Show the outcome and any saved rating receipt, including rematch and exit controls."""
    g, u = a.game, a.ui
    w = g["winner"]
    u.scene("horan" if w is None else ("canopy", "mesa")[w])
    u.shade(alpha=121)
    u.fade((0, 0, 1140, 810), 247, horizontal=True)
    u.seal(136, 117, 20, GOLD)
    u.label("И Т О Г    П А Р Т И И", 185, 116)
    title = "Ничья" if w is None else VILLAGES[w] + " побеждает"
    if g["reason"] in ("abandoned", "error"):
        title = "Без результата"
    u.title(title, 107, 206, 51, width=877)
    u.text(REASONS[g["reason"]], 113, 275, 25, IVORY, False, "left", 700)
    for side in range(2):
        x = 114 + side * 318
        u.label(VILLAGES[side], x, 367, VILLAGE[side])
        u.title(f"{g['players'][side]['points']} ОЗ", x, 425, 42)
    secs = int(a.room.get("duration", a.duration))
    u.text(
        f"Раунд {g['round']}      /      {secs // 60:02}:{secs % 60:02}", 115, 495, 22, MUTED, False, "left"
    )
    receipt = a.room.get("receipt")
    if receipt:
        value = receipt["before"] + receipt["delta"] * min(a.result_age, 1)
        u.text(
            f"Рейтинг   {receipt['before']:.1f}  →  {value:.1f}     {receipt['delta']:+.1f}",
            114,
            562,
            25,
            GOLD,
            True,
            "left",
        )
        reasons = []
        if receipt["factor"] < 0.99999:
            reasons.append("серия встреч")
        if receipt["weight"] < 1:
            reasons.append("ранний выход")
        if reasons:
            u.text("Пониженное начисление • " + " / ".join(reasons), 114, 603, 19, MUTED, False, "left")
    ready = not a.room or a.room.get("saved")
    gone = bool(a.room and len(a.room["members"]) < 2)
    wait = any(m["me"] and m["ready"] is not None for m in a.room.get("members", []))
    title = (
        "Соперник вышел"
        if gone
        else "Ждём соперника"
        if wait
        else "Реванш"
        if ready
        else "Сохраняем результат…"
    )
    u.button(title, (110, 674, 307, 64), "rematch", "red", ready and not wait and not gone, 23)
    u.button("Главное меню", (438, 674, 292, 64), "leave", "plain", bool(ready))
