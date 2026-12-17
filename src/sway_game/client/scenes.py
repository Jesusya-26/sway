"""Menu, village selection, collection, rules and personal screens."""

import math
from datetime import datetime

import pygame as pg
import qrcode

from sway_game import VERSION
from sway_game.client.atlas import details as details
from sway_game.client.ui import (
    BRASS,
    FAINT,
    GOLD,
    INK,
    IVORY,
    MUTED,
    NIGHT,
    ROSE,
    RUBY,
    TEAL,
    VILLAGE,
    WINE,
)
from sway_game.content import CARDS, VILLAGES
from sway_game.protocol import REASONS

RULES = [
    (
        "Задача лидера",
        "Выберите деревню. У каждой стороны шесть бойцов и пять бонусов. Первой ходит выбранная деревня.\n\nНаберите 100 очков завоевания (ОЗ) или уничтожьте всех бойцов врага. Если у обеих сторон не осталось карт, объявляется ничья.\n\nВ первый ход можно выставить до трёх разных бойцов из резерва на свои перевалы. На одной точке помещается по три персонажа каждой стороны.",
    ),
    (
        "Перемещение",
        "Перетащите бойца из резерва или с точки на нужный участок поля. Можно выбрать бойца и направление двумя щелчками. Доступные направления подсвечиваются. Двигайтесь по горизонтали или вертикали за 1 скорость. Если на исходной точке есть враг, уход стоит 2. Райк тратит 1.\n\nВернуться в резерв можно со своего перевала. В резерве в конце вашего хода восстанавливается 1 ХП и 1 чакра до максимума. Скорость обновляется в начале вашего хода.",
    ),
    (
        "Контроль и бонусы",
        "В конце вашего хода каждая точка, где ваших бойцов больше, чем чужих, приносит ОЗ. При равенстве дохода нет.\n\nСвой перевал   +1 ОЗ\nЧужой перевал   +2 ОЗ\nМост   +2 ОЗ\nПеревал Хорана   +3 ОЗ\n\nНажмите «Взять бонус» для покупки за 25 ОЗ. Оба игрока видят, кому и какая карта выпала. Карта разыгрывается сразу. Эффект может оказаться опасным и для вас.",
    ),
    (
        "Поединок",
        "На точке выберите своего бойца и цель. Можно атаковать один раз за ход. Выживший противник на той же точке отвечает автоматически. На каждый удар уходит 1 чакра. Без неё ответного урона нет.\n\nУрон до стойкости складывается из оставшейся скорости, чакры и силы техники с учётом синергий. Медики лечат вместо обычной атаки, а в ответ бьют без силы лечебной техники.\n\nНиндзюцу сильнее гендзюцу, гендзюцу сильнее тайдзюцу и кендзюцу, а те сильнее ниндзюцу. Преимущество даёт +1.",
    ),
    (
        "Совет джонинов",
        "В сети на ход даётся 120 секунд. Совет прибавляет минуту. Его можно созвать дважды за матч, до одного раза за ход. После трёх своих ходов подряд без действия до истечения времени засчитывается поражение.\n\nПосле 30 полных раундов побеждает сторона с большим остатком ОЗ. При равенстве — ничья. При обрыве связи на возврат есть суммарно 180 секунд каждому. Локально часы и лимит включаются отдельно.",
    ),
    (
        "Управление",
        "Нажмите «Резерв», чтобы увидеть весь отряд. Перетащите карту из веера на подсвеченную точку или выберите карту и точку по очереди. Для возврата перетащите бойца в резерв.\n\nНажмите на название точки, чтобы начать бой. Правая кнопка мыши открывает вашу карту или отменяет выбор. Пробел завершает ход с подтверждением. Esc возвращает назад.\n\nПосле смены хода в локальной игре передайте устройство сопернику.",
    ),
]


FIELDS = {
    "editor": (150, 270, 400, 56),
    "online": (865, 329, 430, 56),
    "ranking": (815, 127, 392, 46),
    "settings": (176, 590, 766, 56),
}


def home(a):
    """Render the main menu with actions appropriate to the current sign-in state."""
    u = a.ui
    u.scene("dusk")
    u.fade((0, 570, 1440, 240), 165, reverse=True)
    # Keep one optical axis through the three lines and the selection brush.
    axis = 304
    u.fade((0, 0, 690, 810), 107, horizontal=True)
    u.inscription("SHINOBI WAY CARD GAME", axis, 79, 16, GOLD, 2.4)
    for sign in (-1, 1):
        u.seal(axis + sign * 181, 79, 10)
        u.line(axis + sign * 123, 260, axis + sign * 181, 260, BRASS, 2)
        u.diamond(axis + sign * 181, 260, 4, GOLD)
    u.inscription("SWAY", axis, 173, 148, IVORY, 0, "logo")
    u.inscription("REMASTERED", axis, 260, 20, GOLD, 6)
    # The ink stroke follows the pointer, without putting a box behind the wordmark.
    menu = [
        ("Локальная игра", "local"),
        ("Сетевая игра", "online"),
        ("Коллекция карт", "catalog"),
        ("Рейтинг", "ranking"),
        ("Правила", "rules"),
        ("Настройки", "settings"),
    ]
    areas = [(axis - 209, 310 + i * 56, 418, 56) for i in range(len(menu))]
    hot = next((i for i, b in enumerate(areas) if u.hot(b)), None)
    for i, ((name, act), b) in enumerate(zip(menu, areas, strict=True)):
        y = b[1] + 28
        if hot == i:
            u.stroke((axis - 238, y - 31, 476, 62), RUBY)
            for sign in (-1, 1):
                u.seal(axis + sign * 177, y, 10, IVORY)
        u.text(name, axis, y - 1, 27 if hot == i else 25, IVORY, hot == i, "center", 314, "title", True)
        u.hit(b, act)
    u.line(axis - 193, 672, axis + 193, 672, FAINT)
    account = (axis - 210, 688, 420, 72)
    if u.hot(account):
        u.stroke((axis - 238, 684, 476, 80), RUBY)
    if a.profile:
        p = a.profile
        u.picture(p["avatar"], (108, 695, 54, 58), GOLD)
        u.text(p.get("nickname") or "Выбрать ник", 183, 708, 23, IVORY, True, "left", 267)
        u.text(
            f"Рейтинг   {p['rating']:.0f}     /     "
            + (f"№ {p['position']}" if p["position"] else "Предварительный"),
            183,
            739,
            16,
            GOLD,
            False,
            "left",
            286,
        )
        u.hit(account, "profile")
    else:
        u.diamond(133, 723, 24, RUBY)
        pg.draw.polygon(
            u.surface,
            IVORY,
            [
                u.pos(x, y)
                for x, y in [(120, 722), (145, 712), (139, 734), (131, 726), (140, 717), (128, 725)]
            ],
        )
        u.text("Войти через Telegram", 177, 721, 22, IVORY, True, "left")
        u.hit(account, "login")
    u.text("›", 484, 720, 34, IVORY if u.hot(account) else GOLD)
    u.text("v" + VERSION, 1392, 769, 16, MUTED, False, "right", 230, shadow=True)
    u.button("Выход", (1256, 31, 128, 45), "quit", "plain", size=17)
    if a.opts["animation"]:
        t = pg.time.get_ticks() / 1000
        for i in range(13):
            x = 535 + (i * 187 + t * (20 + i)) % 895
            y = round((780 + i * 317 - t * (14 + i)) % 850)
            u.diamond(
                x + 8 * math.sin(1.3 * t + i), y, 1.3 + i % 3 * 0.45, "#E7A271" if i % 2 else "#A83332"
            )


def team_strip(u, side, x, y, w):
    """Lay out starting characters for one village, excluding bonuses and later summons."""
    keys = [d.key for d in CARDS.values() if d.starter and not d.bonus and d.village == side]
    step = (w + 5) / 6
    for i, k in enumerate(keys):
        u.picture(k, (x + i * step, y, step - 5, step - 5), BRASS, 1)


def local(a):
    """Present starting village, turn timer and round-limit choices for shared-device play."""
    u = a.ui
    u.page("Выбор деревни", "cedars")
    u.text("Выбранная сторона ходит первой", 720, 150, 22, MUTED)
    for i, k in enumerate(("canopy", "mesa")):
        x = 86 + i * 652
        b = (x, 191, 616, 369)
        selected = a.side == i
        u.scene(k, b)
        u.fade((x, 205, 616, 355), 255, reverse=True)
        if not selected and not u.hot(b):
            u.shade(b, 82)
        u.rect(b, None, GOLD if selected else BRASS if u.hot(b) else FAINT, 3 if selected else 1)
        if selected:
            u.stroke((x + 10, 208, 169, 38), RUBY)
            u.label("Выбрано", x + 94, 227, IVORY, "center")
        u.title(VILLAGES[i], x + 34, 385, 36)
        team_strip(u, i, x + 34, 433, 553)
        u.hit(b, ("side", i))
    for j, (label, flag, act) in enumerate(
        [("Таймер хода  ·  02:00", a.timed, "timed"), ("Лимит в 30 раундов", a.limited, "limited")]
    ):
        x = 392 + j * 380
        toggle(u, x, 620, label, flag, act, 330)
    u.button("Начать партию", (479, 688, 482, 70), "begin", "ink", size=26)


def toggle(u, x, y, label, flag, act, w):
    """Display a labeled Boolean option and bind its control to the supplied action."""
    b = x, y - 28, w, 56
    u.diamond(x + 20, y, 15, GOLD if flag or u.hot(b) else MUTED, 2)
    if flag:
        u.diamond(x + 20, y, 8, GOLD)
    u.text(label, x + 55, y, 22, IVORY if flag or u.hot(b) else MUTED, flag, "left", w - 60)
    u.hit(b, act)


def pages(u, index, total, per):
    """Expose previous and next actions only for pages inside the available range."""
    count = max(1, (total + per - 1) // per)
    if count == 1:
        return
    u.button("‹", (554, 722, 78, 50), ("page", -1), enabled=index > 0, size=29)
    u.text(f"{index + 1}   /   {count}", 720, 747, 20, GOLD, True)
    u.button("›", (808, 722, 78, 50), ("page", 1), enabled=index + 1 < count, size=29)


def tabs(u, items, current, x, y, step, act):
    """Place a row of named category controls and highlight the current selection."""
    for i, (k, name) in enumerate(items):
        u.button(name, (x + step * i, y, step - 10, 52), None if current == k else (act, k), "tab")


def catalog(a):
    """Draw the selected catalogue page and bind portraits to their detailed entries."""
    u = a.ui
    u.page("Коллекция карт", "mount")
    tabs(u, enumerate(["Конохагакуре", "Ивагакуре", "Призывы", "Бонусы"]), a.tab, 245, 134, 240, "tab")
    cards = [c for c in CARDS.values() if (3 if c.bonus else c.village if c.starter else 2) == a.tab]
    group = cards[a.page * 6 : a.page * 6 + 6]
    for i, c in enumerate(group):
        x = 720 + (i - len(group) / 2) * 224 + 10
        b = (x, 252, 205, 391)
        hover = u.hot(b)
        y = 234 if hover else 252
        u.picture(c.key, (x, y, 205, 299))
        u.rect((x, y + 299, 205, 92), WINE if hover else INK)
        u.line(x, y + 299, x + 205, y + 299, BRASS)
        u.rect((x, y, 205, 391), None, GOLD if hover else FAINT, 3 if hover else 1)
        u.diamond(x + 102, y + 299, 6, GOLD)
        u.title(c.name, x + 102, y + 334, 21, "center", 186)
        u.text(
            "Бонус" if c.bonus else f"{c.health} ХП    /    Чакра {c.chakra}",
            x + 102,
            y + 367,
            17,
            VILLAGE[c.village],
        )
        u.hit((x, y, 205, 410), ("info", c.key))
    pages(u, a.page, len(cards), 6)


def rules(a):
    """Present the chosen chapter and navigation for the in-game rules."""
    u = a.ui
    u.page("Правила игры", "cedars")
    for i, (label, _) in enumerate(RULES):
        b = 70, 184 + i * 82, 409, 65
        if i == a.page:
            u.stroke(b, RUBY)
        u.label(f"{i + 1:02d}", 105, b[1] + 32)
        u.text(label, 153, b[1] + 31, 21, GOLD if u.hot(b) else IVORY, True, "left", 293)
        u.hit(b, ("chapter", i))
    title, body = RULES[a.page]
    u.line(515, 163, 515, 691, FAINT)
    u.title(title, 583, 210, 39)
    u.wrap(body, 587, 295, 752, 23, IVORY, 33)
    pages(u, a.page, len(RULES), 1)


def settings(a):
    """Draw volume, commentary and animation controls and the server field when available."""
    u = a.ui
    u.page("Настройки")
    for i, (k, name) in enumerate([("music", "Музыка"), ("effects", "Эффекты"), ("voices", "Голоса")]):
        y = 189 + i * 83
        u.text(name, 176, y, 23, IVORY, True, "left")
        u.button("−", (359, y - 24, 53, 48), ("volume", k, -0.1))
        x, w = 445, 408
        track = x, y - 23, w, 46
        u.meter(x, y - 3, w, a.opts[k], 1, GOLD, 6)
        marker = x + round(a.opts[k] * w)
        u.diamond(marker, y, 13, NIGHT)
        u.diamond(marker, y, 10, IVORY if u.hot(track) else GOLD)
        for step in range(11):
            left = max(x, round(x + (step - 0.5) * w / 10))
            right = min(x + w, round(x + (step + 0.5) * w / 10))
            u.hit((left, y - 23, right - left, 46), ("set_volume", k, step / 10))
        u.button("+", (886, y - 24, 53, 48), ("volume", k, 0.1))
        u.text(f"{a.opts[k]:.0%}", 1006, y, 22, GOLD, True)
    u.button(
        "Остановить" if a.audio.speaking else "Проба голоса",
        (1088, 331, 195, 48),
        ("preview", "teeru"),
        "plain",
        bool(a.opts["voices"]) and a.audio.enabled,
        18,
    )
    u.button("Сбросить до 50%", (1088, 165, 195, 48), "sound_defaults", size=17)
    toggle(u, 170, 452, "Реплики в партии", a.opts["commentary"], "commentary", 340)
    toggle(u, 636, 452, "Анимации действий", a.opts["animation"], "animation", 420)
    u.line(177, 513, 1283, 513)
    if a.game:
        u.wrap(
            "Реплики звучат при первом выходе бойцов, покупке бонусов и в бою. Диктор объявляет начало матча, перевес и результат.",
            176,
            581,
            851,
            21,
            IVORY,
        )
        return
    u.label("Игровой сервер", 176, 562)
    u.button("Сохранить адрес", (970, 590, 313, 56), "save_server", "red")
    u.wrap(
        "Для удалённого сервера используйте HTTPS. Локальная игра работает без подключения.",
        176,
        693,
        1106,
        19,
        MUTED,
    )


def qr(link):
    """Encode a Telegram login link as a Pygame surface with a visible quiet zone."""
    code = qrcode.QRCode(border=3)
    code.add_data(link)
    grid = code.get_matrix()
    surf = pg.Surface((len(grid), len(grid)))
    surf.fill("white")
    for i, row in enumerate(grid):
        for j, v in enumerate(row):
            if v:
                surf.set_at((j, i), "black")
    return surf


def login(a):
    """Display the active device challenge and ways to open it while polling continues."""
    u = a.ui
    u.page("Вход через Telegram")
    u.title("Подтверждение в ШBot", 181, 206, 40)
    if not a.device:
        u.text("Ожидаем ответ сервера", 184, 306, 23, MUTED, False, "left")
        u.button("Повторить", (174, 420, 310, 64), "login", "red")
        u.button("Настройки", (500, 420, 261, 64), "settings")
        return
    u.wrap(
        "Откройте ссылку на этом устройстве или отсканируйте QR-код телефоном. В личном чате с ботом сверьте код и подтвердите вход.",
        184,
        305,
        562,
        23,
    )
    u.label("Код подтверждения", 185, 485)
    u.title(a.device["code"][-6:], 184, 540, 46)
    u.button("Открыть Telegram", (182, 647, 287, 60), "browser", "red")
    u.button("Новый код", (492, 647, 222, 60), "login")
    rect = u.box((878, 233, 355, 355))
    ratio = max(1, rect.w // a.qr_image.get_width())
    w = a.qr_image.get_width() * ratio
    u.rect((862, 217, 387, 387), "white")
    u.surface.blit(pg.transform.scale(a.qr_image, (w, w)), (rect.centerx - w // 2, rect.centery - w // 2))


def editor(a):
    """Show nickname input and selectable character avatars for the signed-in profile."""
    u = a.ui
    u.page("Профиль SWAY", "canopy")
    u.label("Ник в игре", 150, 230)
    u.text("3–18 символов, буквы, цифры и _", 150, 368, 19, MUTED, False, "left")
    u.button("Сохранить профиль", (143, 530, 409, 63), "save_profile", "ink")
    u.label("Выберите портрет", 650, 164)
    for i, d in enumerate(x for x in CARDS.values() if not x.bonus):
        b = (650 + i % 6 * 114, 209 + i // 6 * 171, 102, 150)
        u.picture(d.key, b, GOLD if a.avatar == d.key or u.hot(b) else FAINT, 4 if a.avatar == d.key else 1)
        u.hit(b, ("avatar", d.key))


def online(a):
    """Present room creation, code entry and any existing seat or bot invitation."""
    u = a.ui
    u.page("Сетевая игра", "bridge")
    available = a.loading != "room"
    if a.rooms.get("active"):
        u.title("У вас есть комната", 720, 312, 43, "center")
        u.button(
            "Вернуться в " + a.rooms["active"],
            (484, 433, 472, 70),
            ("join", a.rooms["active"]),
            "red",
            enabled=available,
            size=24,
        )
        return
    u.title("Создать комнату", 145, 218, 36)
    u.wrap(
        "Выберите свою деревню. Вы ходите первым. При реванше первый ход перейдёт к сопернику.",
        145,
        307,
        430,
        22,
    )
    for i, v in enumerate(VILLAGES):
        u.button(
            v, (145, 465 + i * 79, 430, 62), ("create", i), "red" if i == 0 else "plain", available, size=23
        )
    u.line(720, 185, 720, 649, FAINT)
    u.title("Присоединиться", 865, 218, 36)
    u.label("Код комнаты", 865, 294)
    u.button("Войти по коду", (865, 414, 430, 58), "join_code", "red", available)
    if a.rooms.get("invited"):
        u.button(
            "Принять приглашение", (865, 524, 430, 58), ("join", a.rooms["invited"]), "gold", available
        )
    u.button("Обновить приглашения", (865, 606, 430, 49), "lookup", "link", not a.loading)


def lobby(a):
    """Show both players' connection and mode choices and the host's start controls."""
    u, r = a.ui, a.room
    u.page("Комната   " + r["code"], "bridge", "leave")
    available = bool(r["members"]) and not a.offline and not a.lobby_action
    if r.get("invite"):
        u.button("Скопировать приглашение", (882, 38, 353, 50), "invite")
    for i in range(2):
        x = 387 + i * 666
        m = next((v for v in r["members"] if v["side"] == i), None)
        u.label(VILLAGES[i], x, 157, VILLAGE[i], "center")
        if m:
            u.picture(m["avatar"], (x - 88, 192, 176, 248), BRASS)
            u.title(m["nickname"], x, 476, 29, "center", 400)
            status = (
                "Нет связи"
                if not m["online"]
                else "Выбирает режим"
                if m["ready"] is None
                else "Готов  /  " + ("рейтинг" if m["ready"] else "товарищеская")
            )
            u.text(f"{m['rating']:.0f}    •    {status}", x, 520, 19, GOLD)
        else:
            u.picture("back", (x - 88, 192, 176, 248), BRASS)
            u.text("Ожидание соперника", x, 487, 24, MUTED)
    u.seal(720, 291, 30)
    u.text("120 с на ход", 720, 366, 20, IVORY, True)
    u.text("2 совета    /    30 раундов", 720, 405, 18, MUTED)
    for i, label in enumerate(["Товарищеская", "Рейтинговая"]):
        u.button(
            label, (400 + i * 329, 581, 311, 56), ("ready", bool(i)), "red" if i else "plain", available
        )
    if r["host"]:
        u.button("Начать сражение", (484, 680, 472, 68), "start", "ink", available, size=25)
    else:
        u.text("Матч запустит создатель комнаты", 720, 713, 22)


def profile(a):
    """Present the caller's rating summary and navigation to private statistics and history."""
    p = a.profile
    u = a.ui
    u.page("Личный кабинет", "canopy")
    u.picture(p["avatar"], (165, 165, 280, 392), BRASS)
    u.title(p["nickname"], 305, 595, 33, "center", 392)
    u.text(f"Рейтинг   {p['rating']:.1f}     /     Рекорд   {p['peak']:.0f}", 305, 645, 20, GOLD, True)
    u.text(
        f"Место  {p['position']}" if p["position"] else f"До рейтинга ещё матчей • {5 - p['rated']}",
        305,
        690,
        19,
        MUTED,
    )
    tabs(
        u,
        [("all", "Все"), ("ranked", "Рейтинг"), ("friendly", "С друзьями")],
        a.filter_mode if a.loading == "filter" else p["mode"],
        558,
        153,
        254,
        "filter",
    )
    pending = a.loading == "filter" and a.filter_mode != p["mode"]
    if not pending:
        profile_totals(u, p)
    for i, (name, act) in enumerate(
        [
            ("История", "history"),
            ("Статистика", "stats"),
            ("Изменить профиль", "edit"),
            ("Выйти из аккаунта", "logout"),
        ]
    ):
        u.button(
            name,
            (560 + i % 2 * 380, 620 + i // 2 * 66, 363, 54),
            act,
            "red" if i == 0 else "plain",
            enabled=not pending or i >= 2,
        )


def profile_totals(u, p):
    """Show only totals belonging to the selected mode."""
    d = CounterView(p["statistics"])
    g = max(1, d["games"])
    lines = [
        ("Матчи", d["games"]),
        ("Победы / поражения / ничьи", f"{d['wins']} / {d['losses']} / {d['draws']}"),
        ("Доля побед", f"{d['wins'] / g:.1%}"),
        ("Серия / рекорд", f"{d['streak']} / {d['record']}"),
        ("Технические поражения", d["technical"]),
    ]
    for i, v in enumerate(p["villages"]):
        t = CounterView(v)
        n = max(1, t["games"])
        lines.append((VILLAGES[i], f"{t['games']} игр   {t['wins'] / n:.0%}   {t['earned'] / n:.1f} ОЗ"))
    rows(u, lines, 254, 53)


class CounterView(dict):
    """Supply zero for statistics omitted from sparse server counters."""

    def __missing__(self, key):
        """Read an absent statistic as zero without inserting a key into the profile."""
        return 0


def rows(u, lines, start, step):
    """Align a sequence of statistic labels and values at the requested vertical intervals."""
    for i, (title, value) in enumerate(lines):
        y = start + step * i
        u.text(title, 560, y, 21, IVORY, False, "left", 381)
        u.text(value, 1300, y, 20, GOLD, True, "right", 353)
        u.line(560, y + step // 2, 1300, y + step // 2)


def stats(a):
    """Display overall and village totals for the current history filter."""
    d = CounterView(a.profile["statistics"])
    g = max(1, d["games"])
    a.ui.page("Статистика")
    lines = [
        (title, d[key])
        for key, title in [
            ("kills", "Уничтожено"),
            ("lost", "Потеряно"),
            ("damage", "Нанесено урона"),
            ("healing", "Восстановлено ХП"),
            ("bonuses", "Куплено бонусов"),
            ("abilities", "Активаций"),
            ("points", "Победы по ОЗ"),
            ("elimination", "Победы на поле"),
            ("councils", "Советы джонинов"),
        ]
    ]
    lines.extend(
        [
            ("В среднем раундов", f"{d['rounds'] / g:.1f}"),
            ("Среднее время", f"{d['seconds'] / g / 60:.1f} мин"),
        ]
    )
    a.ui.picture(a.profile["avatar"], (119, 168, 336, 488), BRASS)
    a.ui.title(a.profile["nickname"], 287, 703, 29, "center", 385)
    rows(a.ui, lines, 163, 53)


def history(a):
    """Show the visible slice of recent matches with opponent, result and rating information."""
    p, u = a.profile, a.ui
    u.page("История матчей", "quarry")
    if not p["history"]:
        u.text("Завершённых матчей пока нет", 720, 402, 26)
    for i, m in enumerate(p["history"][a.page % 4 * 5 : a.page % 4 * 5 + 5]):
        y = 150 + i * 109
        u.shade((90, y, 1260, 99), 199)
        stamp = datetime.fromtimestamp(m["finished"]).strftime("%d.%m.%y    %H:%M")
        outcome, col = {"win": ("Победа", TEAL), "loss": ("Поражение", ROSE), "draw": ("Ничья", MUTED)}[
            m["result"]
        ]
        u.diamond(120, y + 49, 8, col)
        u.text(outcome, 143, y + 30, 22, col, True, "left")
        u.text(stamp, 143, y + 66, 17, MUTED, False, "left")
        u.text(m["rival"], 395, y + 30, 22, IVORY, True, "left", 338)
        u.text(VILLAGES[m["village"]], 395, y + 66, 17, MUTED, False, "left")
        u.text(f"{m['points']} : {m['rival_points']}", 784, y + 30, 23, GOLD, True)
        u.text(REASONS[m["reason"]], 784, y + 66, 17, MUTED, width=325)
        change = f"Рейтинг   {m['delta']:+.1f}" if m["ranked"] else "Товарищеская"
        u.text(change, 1300, y + 30, 21, IVORY, True, "right")
        u.text(
            f"{m['rounds']} раундов    {m['duration'] // 60} мин", 1300, y + 66, 17, MUTED, False, "right"
        )
    pages(u, a.page, p["statistics"].get("games", 0), 5)


def ranking(a):
    """Show ten rows from a fetched leaderboard page and expose search and navigation."""
    u = a.ui
    u.page("Глобальный рейтинг", "mesa")
    u.button("Найти", (1220, 127, 148, 46), "find", "red")
    if a.profile:
        u.text(
            "Моё место    " + str(a.profile["position"] or "предварительный рейтинг"),
            110,
            151,
            20,
            GOLD,
            True,
            "left",
        )
    for x, label in [(155, "Место"), (426, "Игрок"), (815, "Рейтинг"), (1032, "Игры"), (1233, "Победы")]:
        u.label(label, x, 208, MUTED, "center")
    for i, p in enumerate(a.ranks[a.page % 2 * 10 : a.page % 2 * 10 + 10]):
        y = 251 + i * 47
        r = (95, y - 22, 1250, 45)
        u.shade(r, 202 if i % 2 == 0 else 144, WINE if u.hot(r) else NIGHT)
        u.text(p["position"], 155, y, 20, GOLD, True)
        u.picture(p["avatar"], (274, y - 19, 38, 38), BRASS, 1)
        u.text(p["nickname"], 333, y, 20, IVORY, True, "left", 343)
        u.text(round(p["rating"]), 815, y, 21, GOLD, True)
        u.text(p["rated"], 1032, y, 20)
        u.text(f"{p['wins'] / p['rated']:.0%}", 1233, y, 20)
        u.hit(r, ("public", p))
    if not a.ranks and a.loading != "ranks":
        u.text("Здесь появятся игроки с 5 рейтинговыми матчами", 720, 422, 24)
    u.button("‹", (554, 722, 78, 50), ("page", -1), enabled=a.page > 0, size=29)
    u.text(a.page + 1, 720, 747, 22, GOLD, True)
    u.button(
        "›",
        (808, 722, 78, 50),
        ("page", 1),
        enabled=len(a.ranks) > (a.page % 2 + 1) * 10 or len(a.ranks) == 20,
        size=29,
    )


def public(a):
    """Draw a selected leaderboard entry using public ranking fields alone."""
    u = a.ui
    p = a.public
    u.page(p["nickname"])
    u.picture(p["avatar"], (113, 169, 352, 489), BRASS)
    rows(
        u,
        [
            ("Рейтинг", round(p["rating"])),
            ("Место", p["position"]),
            ("Изменение места", f"{p['movement'] or 0:+}"),
            ("Матчи", p["rated"]),
            ("Победы", p["wins"]),
            ("Доля побед", f"{p['wins'] / p['rated']:.1%}"),
        ],
        214,
        79,
    )
