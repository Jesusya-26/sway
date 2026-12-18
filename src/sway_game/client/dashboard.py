"""Shinobi Way desktop launcher views."""

import time
from functools import lru_cache

import pygame as pg

from sway_game import LAUNCHER_VERSION, SERVER
from sway_game.client import resources
from sway_game.client.ui import Canvas
from sway_game.client.updates import version_key as updates_key
from sway_game.content import CARDS, VILLAGES

BG = "#101116"
PANEL = "#1b1d25"
EDGE = "#32343f"
TEXT = "#f8f6f2"
GRAY = "#b7bac7"
RED = "#f04c3f"
GREEN = "#68dbaf"


@lru_cache(maxsize=1)
def _logo(size):
    return pg.transform.smoothscale(pg.image.load(str(resources.ASSETS / "shinobi-way-logo.svg")), size)


@lru_cache(maxsize=96)
def _font(px, bold):
    file = "Manrope-ExtraBold.ttf" if bold else "GolosText-Regular.ttf"
    return pg.font.Font(str(resources.ASSETS / "launcher" / file), px)


@lru_cache(maxsize=512)
def _label(label, px, bold, color):
    return _font(px, bold).render(label, True, color).convert_alpha()


@lru_cache(maxsize=110)
def _portrait(key, size):
    if (resources.ASSETS / "portraits").is_dir():
        source = resources.image("portraits/" + key + ".png")
    else:
        source = resources.portrait_source(key)
    return resources.cover(source, size, 0.28)


def _rounded(image, radius):
    mask = pg.Surface(image.get_size(), pg.SRCALPHA)
    pg.draw.rect(mask, "white", mask.get_rect(), border_radius=radius)
    mask.blit(image, (0, 0), special_flags=pg.BLEND_RGBA_MULT)
    return mask


class LauncherCanvas(Canvas):
    """Render the desktop UI at physical pixel resolution with bundled Cyrillic fonts."""

    pressed = None

    def text(
        self,
        label,
        x,
        y,
        size=20,
        color=TEXT,
        bold=False,
        align="center",
        width=1370,
        face="",
        shadow=False,
    ):
        """Keep all labels crisp by rasterizing directly at their final point size."""
        px = self.px(size)
        label = str(label)
        w = _font(px, bold).size(label)[0]
        if w > self.px(width):
            px = max(1, int(px * self.px(width) / w))
        surface = _label(label, px, bold, color)
        r = surface.get_rect()
        setattr(r, {"left": "midleft", "right": "midright", "center": "center"}[align], self.pos(x, y))
        self.surface.blit(surface, r)
        return r

    def picture(self, key, b, border=None, thick=2):
        """Render square portraits with rounded corners and a neutral fallback during download."""
        r = self.box(b)
        if key in resources.photos:
            photo = resources.portrait(key, r.size)
        elif key in CARDS:
            photo = _portrait(key, r.size)
        else:
            pg.draw.rect(self.surface, EDGE, r, border_radius=self.px(9))
            return r
        self.surface.blit(_rounded(photo, self.px(10)), r)
        if border:
            pg.draw.rect(self.surface, border, r, self.px(thick), border_radius=self.px(9))
        return r


def _panel(u, b, color=PANEL, r=14):
    pg.draw.rect(u.surface, color, u.box(b), border_radius=u.px(r))


def _button(u, label, b, key, primary=False, active=False):
    x, y, w, h = b
    hover = u.hot(b)
    down = hover and u.pressed == key
    color = (
        ("#bc3029" if down else "#fc5948" if hover else "#dc4035")
        if primary
        else ("#252731" if down else "#414552" if hover else "#353846" if active else "#292c37")
    )
    _panel(u, b, color, 10)
    if not primary:
        pg.draw.rect(
            u.surface, "#535765" if hover else "#373a45", u.box(b), u.px(1), border_radius=u.px(10)
        )
    u.text(label, x + w / 2, y + h / 2 + int(down) * 2, 22 if h >= 64 else 19, TEXT, True, width=w - 24)
    u.hit(b, key)


def _header(a):
    u = a.ui
    u.surface.fill(BG)
    u.surface.blit(_logo((u.px(102), u.px(61))), u.pos(46, 19))
    u.hit((20, 0, 158, 98), "home")
    u.line(0, 98, 1440, 98, EDGE)
    for i, (name, label) in enumerate(
        [
            ("home", "Игра"),
            ("rooms", "Комнаты"),
            ("profile", "Профиль"),
            ("ranking", "Рейтинг"),
            ("settings", "Настройки"),
        ]
    ):
        x = 249 + i * 168
        b = (x - 80, 0, 160, 97)
        active = a.scene == name or a.scene == "edit" and name == "profile"
        if u.hot(b):
            _panel(u, (x - 78, 21, 156, 56), "#242630" if u.pressed != name else EDGE, 9)
        u.text(label, x, 48, 21, TEXT if active or u.hot(b) else GRAY, True)
        if active:
            u.rect((x - 42, 94, 84, 4), RED)
        u.hit(b, name)
    if a.profile:
        b = (1080, 17, 316, 64)
        if u.hot(b):
            _panel(u, b)
        u.picture(a.profile.get("avatar", "shu"), (1090, 23, 52, 52))
        u.text(a.profile.get("nickname") or "Выбрать ник", 1158, 48, 20, TEXT, True, "left", 220)
        u.hit(b, "profile")
    else:
        _button(u, "Войти через Telegram", (1105, 21, 289, 56), "login")


@lru_cache(maxsize=2)
def _banner(size):
    w, h = size
    area = resources.background("bridge", size).copy()
    area.blit(resources.gradient(size, "#0a0b10", 209, True, False), (0, 0))
    area.blit(resources.gradient((w, h // 2), "#080a10", 180, False, True), (0, h - h // 2))
    return _rounded(area, round(w / 58))


def _home(a):
    u = a.ui
    b = u.box((44, 134, 935, 479))
    u.surface.blit(_banner(b.size), b)
    u.rect((99, 209, 5, 21), RED)
    u.text("SHINOBI WAY", 120, 219, 19, TEXT, True, "left")
    u.inscription("SWAY", 282, 316, 137, TEXT, 0, "logo")
    u.inscription("REMASTERED", 282, 405, 23, TEXT, 7)
    if a.notes.text:
        _button(u, "Что нового", (738, 165, 205, 52), "patch")
    if a.game:
        u.text("Игра запущена", 100, 523, 24, TEXT, True, "left")
    elif a.busy in ("install", "upgrade"):
        game = a.busy == "install"
        size = (a.release if game else a.launcher_release).size
        label = "Установка игры" if game else "Обновление лаунчера"
        u.text(label, 100, 493, 23, TEXT, True, "left")
        u.text(f"{a.done / size:.0%}", 857, 493, 22, TEXT, True, "right")
        u.meter(100, 530, 757, a.done, size, RED, 8)
        u.text(f"{a.done / 1048576:.1f} из {size / 1048576:.1f} МБ", 100, 565, 18, GRAY, False, "left")
    elif a.version:
        _button(u, "Играть", (100, 483, 301, 78), "play", True)
        pg.draw.polygon(u.surface, TEXT, [u.pos(169, 511), u.pos(169, 533), u.pos(186, 522)])
        if not a.busy and a.release and updates_key(a.release.version) > updates_key(a.version):
            _button(u, "Обновить игру", (425, 483, 255, 78), "install")
    elif a.busy:
        u.text("Проверяем версию…", 100, 522, 23, TEXT, True, "left")
    elif a.release:
        _button(u, "Установить игру", (100, 483, 301, 78), "install", True)
        u.text(f"{a.release.size / 1048576:.0f} МБ", 430, 522, 21, TEXT, True, "left")
    else:
        _button(u, "Повторить проверку", (100, 483, 316, 78), "check", True)
    _panel(u, (1009, 134, 387, 479))
    pg.draw.circle(u.surface, GREEN, u.pos(1052, 188), u.px(6))
    u.text("В сети", 1074, 186, 25, TEXT, True, "left")
    if a.online is not None:
        u.text(len(a.online), 1358, 186, 23, GREEN, True, "right")
    u.line(1045, 232, 1360, 232, EDGE)
    if not a.profile:
        for i, k in enumerate(("akemi", "kentaru", "shu")):
            u.picture(k, (1084 + i * 84, 281, 70, 70))
        u.text("Кто сейчас играет?", 1203, 400, 23, TEXT, True)
        u.text("Войдите через ШBot, чтобы", 1203, 444, 20, GRAY)
        u.text("увидеть игроков в сети", 1203, 474, 20, GRAY)
        _button(u, "Войти в аккаунт", (1047, 519, 311, 58), "login")
    elif not a.online:
        u.text("Список недоступен" if a.online is None else "Пока никого нет", 1203, 409, 21, GRAY)
    else:
        for i, p in enumerate(a.online[a.scroll : a.scroll + 4]):
            y = 282 + i * 73
            u.picture(p["avatar"], (1046, y - 25, 50, 50))
            u.text(p["nickname"], 1113, y, 21, TEXT, True, "left", 215)
            pg.draw.circle(u.surface, GREEN, u.pos(1354, y), u.px(5))
        if len(a.online) > 4:
            _button(u, "‹", (1046, 548, 70, 45), "prev")
            _button(u, "›", (1288, 548, 70, 45), "next")
            u.text(f"{a.scroll // 4 + 1} / {(len(a.online) + 3) // 4}", 1203, 570, 19, GRAY)
    _panel(u, (44, 645, 1352, 130))
    status = a.status or ("Версия " + a.version if a.version else "Игра не установлена")
    if a.busy == "check":
        status = "Проверяем обновления…"
    elif a.release and not a.status:
        status = ("Версия " if a.version == a.release.version else "Доступна версия ") + a.release.version
    for x, label, value in [
        (81, "SWAY Remastered", status),
        (560, "Лаунчер " + LAUNCHER_VERSION, a.launcher_status or "Проверка по запросу"),
    ]:
        u.text(label, x, 687, 21, TEXT, True, "left")
        u.text(value, x, 732, 19, GRAY, False, "left", 450)
    u.line(516, 676, 516, 744, EDGE)
    if not a.busy:
        if a.launcher_release:
            _button(u, "Обновить лаунчер", (1045, 678, 314, 63), "upgrade", True)
        elif not a.version and not a.release:
            _button(u, "Папка установки", (1045, 678, 314, 63), "settings")
        else:
            _button(u, "Проверить обновления", (1045, 678, 314, 63), "check")


def _patch(a):
    u = a.ui
    u.dim(185)
    _panel(u, (132, 62, 1176, 686), PANEL, 22)
    u.rect((191, 95, 5, 36), RED)
    u.text("Что нового", 216, 112, 36, TEXT, True, "left")
    u.text("SWAY   /   " + a.notes.version, 1245, 115, 21, GRAY, True, "right")
    u.line(191, 153, 1245, 153, EDGE)
    count = a.notes.draw(u, _font(u.px(20), False), "#ff897e", TEXT)
    if a.notes.page > 0:
        _button(u, "Назад", (191, 666, 140, 52), "patch_prev")
    if a.notes.page + 1 < count:
        _button(u, "Далее", (453, 666, 140, 52), "patch_next")
    _button(u, "Закрыть", (1002, 663, 243, 58), "back", True)


def _field(a, x, y, w, label, key="code"):
    u = a.ui
    b = (x, y + 27, w, 61)
    u.text(label, x, y, 19, GRAY, False, "left")
    _panel(u, b, "#20232c", 9)
    active = a.focus == key
    pg.draw.rect(
        u.surface,
        RED if active else "#545867" if u.hot(b) else EDGE,
        u.box(b),
        u.px(2 if active else 1),
        border_radius=u.px(9),
    )
    value = a.fields.get(key, "")
    font = _font(u.px(21), False)
    caret = min(a.caret, len(value)) if active else 0
    start = 0
    while start < caret and font.size(value[start:caret])[0] > u.px(w - 43):
        start += 1
    value = value[start:]
    while value and font.size(value)[0] > u.px(w - 43):
        value = value[:-1]
    if active and a.select_all:
        u.rect((x + 15, y + 40, font.size(value)[0] / u.scale, 34), "#70434c")
    r = u.text(value, x + 17, y + 57, 21, TEXT, False, "left", w - 36)
    a.field_offsets[key] = (r.left, start, font)
    if active:
        cx = r.left + font.size(value[: caret - start])[0] + 1
        pg.draw.line(
            u.surface,
            TEXT,
            (cx, r.centery - u.px(12)),
            (cx, r.centery + u.px(12)),
            u.px(2),
        )
    u.hit(b, "field:" + key)


def _profile(a):
    u, p = a.ui, a.profile
    _panel(u, (44, 135, 392, 636))
    u.picture(p.get("avatar", "shu"), (117, 178, 246, 246))
    u.text(p.get("nickname") or "Новый игрок", 240, 481, 31, TEXT, True, width=340)
    if p.get("bio"):
        u.wrap(p["bio"], 78, 538, 324, 18, GRAY, 24)
    _button(u, "Изменить профиль", (77, 641, 326, 58), "edit", True)
    _button(u, "Выйти", (77, 710, 326, 43), "logout")
    u.text("Статистика", 491, 182, 38, TEXT, True, "left")
    d = p.get("statistics", {})
    for i, (label, value) in enumerate(
        [
            ("Рейтинг", round(p.get("rating", 0))),
            ("Место", p.get("position") or "—"),
            ("Матчи", d.get("games", 0)),
            ("Победы", d.get("wins", 0)),
            ("Поражения", d.get("losses", 0)),
            ("Ничьи", d.get("draws", 0)),
        ]
    ):
        x, y = 490 + i % 3 * 309, 245 + i // 3 * 150
        _panel(u, (x, y, 286, 128))
        u.text(label, x + 24, y + 34, 19, GRAY, False, "left")
        u.text(value, x + 24, y + 82, 36, TEXT, True, "left")
    for i, v in enumerate(p.get("villages", [])[:2]):
        y = 603 + i * 88
        u.line(490, y - 41, 1395, y - 41, EDGE)
        u.text(VILLAGES[i], 490, y, 23, TEXT, True, "left")
        u.text(f"Матчи   {v.get('games', 0)}", 876, y, 21, GRAY, False, "left")
        u.text(f"Победы   {v.get('wins', 0)}", 1140, y, 21, GRAY, False, "left")


def _editor(a):
    u = a.ui
    u.text("Редактирование профиля", 58, 156, 34, TEXT, True, "left")
    u.picture(a.avatar, (58, 222, 141, 141))
    _field(a, 231, 236, 338, "Ник игрока", "nick")
    _field(a, 58, 420, 511, "О себе   ·   до 72 символов", "bio")
    u.text("Ник и аватар видны другим игрокам.", 58, 556, 19, GRAY, False, "left")
    _button(u, "Сохранить" if not a.saving else "Сохраняем…", (58, 661, 245, 65), "nickname", True)
    _button(u, "Отмена", (326, 661, 198, 65), "back")
    u.line(617, 216, 617, 741, EDGE)
    u.text("Аватар", 672, 234, 25, TEXT, True, "left")
    for i, k in enumerate(CARDS):
        b = (672 + i % 7 * 103, 286 + i // 7 * 100, 87, 87)
        u.picture(k, b, RED if a.avatar == k else TEXT if u.hot(b) else None, 4)
        u.hit(b, "card:" + k)
    _button(u, "Загрузить с компьютера", (672, 704, 337, 58), "upload")
    u.text("PNG, JPG, WebP  ·  до 12 МБ", 1036, 733, 18, GRAY, False, "left")


def _settings(a):
    u = a.ui
    u.text("Настройки", 58, 161, 39, TEXT, True, "left")
    for i, (key, name) in enumerate(
        [("game", "Установка"), ("options", "Лаунчер"), ("media", "Звук и эффекты"), ("server", "Сервер")]
    ):
        _button(u, name, (58, 235 + i * 78, 264, 62), "section:" + key, active=a.section == key)
    u.line(375, 221, 375, 747, EDGE)
    if a.section == "game":
        _field(a, 435, 249, 922, "Папка установки игры", "install_dir")
        _button(u, "Выбрать папку", (435, 368, 232, 55), "browse")
        _button(u, "По умолчанию", (690, 368, 227, 55), "default_dir")
        if a.version:
            _button(u, "Открыть игру в папке", (945, 368, 301, 55), "open_dir")
        u.wrap(
            "Если выбрать другую папку, прежняя копия останется на диске. Для пустой папки лаунчер предложит скачать игру с сервера.",
            435,
            490,
            865,
            21,
            GRAY,
            34,
        )
    elif a.section in ("options", "media"):
        options = [
            ("auto_check", "Проверять обновления при запуске"),
            ("keep_launcher", "Сворачивать лаунчер при запуске игры"),
            ("show_online", "Показывать меня в списке игроков в сети"),
        ]
        if a.section == "media":
            options = [("commentary", "Комментарии в игре"), ("animation", "Анимации в игре")]
            for i, (key, label) in enumerate(
                [("music", "Музыка"), ("effects", "Эффекты"), ("voices", "Голоса")]
            ):
                y = 247 + i * 81
                u.text(label, 435, y, 22, TEXT, False, "left")
                u.meter(660, y - 4, 531, a.draft[key], 1, RED, 8)
                pg.draw.circle(u.surface, TEXT, u.pos(660 + 531 * a.draft[key], y), u.px(10))
                u.hit((646, y - 27, 559, 54), "volume:" + key)
                u.text(f"{a.draft[key]:.0%}", 1343, y, 21, TEXT, True, "right")
        for i, (key, label) in enumerate(options):
            y = (503 if a.section == "media" else 261) + i * 89
            b = (433, y - 37, 916, 74)
            u.text(label, 435, y, 22, TEXT if not u.hot(b) else "#ff8c78", False, "left")
            active = a.draft[key]
            _panel(u, (1276, y - 17, 68, 34), RED if active else "#484c59", 17)
            pg.draw.circle(u.surface, TEXT, u.pos(1326 if active else 1294, y), u.px(13))
            u.hit(b, "toggle:" + key)
        if a.section == "media":
            return _settings_actions(u)
        u.text("Лаунчер " + LAUNCHER_VERSION, 435, 546, 22, TEXT, True, "left")
        u.text(a.launcher_status or "Проверка по запросу", 435, 585, 19, GRAY, False, "left")
        if not a.busy:
            _button(
                u,
                "Обновить лаунчер" if a.launcher_release else "Проверить обновления",
                (1024, 537, 320, 58),
                "upgrade" if a.launcher_release else "check",
            )
    else:
        _field(a, 435, 249, 922, "Игровой сервер и вход через ШBot", "server")
        _button(u, "По умолчанию", (435, 368, 235, 55), "reset_server")
        u.text("Сервер обновлений", 435, 498, 20, GRAY, False, "left")
        u.text(a.feed or SERVER + "/releases", 435, 547, 23, TEXT, True, "left", 875)
    _settings_actions(u)


def _settings_actions(u):
    _button(u, "Сохранить", (435, 683, 234, 63), "save", True)
    _button(u, "Отмена", (693, 683, 188, 63), "back")


def _rooms(a):
    u = a.ui
    u.text("Комнаты", 65, 180, 43, TEXT, True, "left")
    if a.pending_lookup or a.pending_room:
        u.text("Ждём ответ сервера…", 720, 404, 26, GRAY)
        return
    _button(u, "Обновить", (1140, 153, 220, 58), "rooms")
    if a.room:
        u.text("Код вашей комнаты", 720, 310, 26, GRAY)
        u.inscription(a.room, 720, 408, 78, TEXT, 11)
        u.hit((490, 347, 460, 110), "copy_code")
        copied = time.monotonic() < a.copied_until
        _button(u, "Код скопирован" if copied else "Скопировать код", (578, 461, 284, 52), "copy_code")
        _button(
            u,
            "Запустить игру" if a.version else "К установке",
            (490, 532, 460, 80),
            "enter" if a.version else "home",
            True,
        )
        return
    u.line(720, 273, 720, 716, EDGE)
    u.text("Создать комнату", 70, 307, 32, TEXT, True, "left")
    u.text("Выберите деревню для первого хода", 70, 383, 23, GRAY, False, "left")
    for i, name in enumerate(VILLAGES):
        _button(u, name, (70, 451 + i * 100, 525, 74), "side" + str(i), True)
    u.text("Присоединиться", 810, 307, 32, TEXT, True, "left")
    _field(a, 810, 383, 518, "Код комнаты")
    _button(u, "Войти по коду", (810, 536, 518, 74), "join")
    if a.invited:
        _button(u, "Принять приглашение", (810, 643, 518, 65), "invite")


def _ranking(a):
    u = a.ui
    u.text("Рейтинг игроков", 67, 166, 38, TEXT, True, "left")
    for x, label in zip(
        (95, 310, 814, 1028, 1240), ("Место", "Игрок", "Рейтинг", "Матчи", "Победы"), strict=True
    ):
        u.text(label, x, 241, 21, GRAY, False, "left")
    for i, p in enumerate(a.ranks[a.scroll : a.scroll + 7]):
        y = 302 + i * 59
        u.line(68, y - 30, 1368, y - 30, EDGE)
        u.picture(p["avatar"], (237, y - 22, 44, 44))
        for x, value in zip(
            (97, 310, 814, 1028, 1240),
            (p["position"], p["nickname"], round(p["rating"]), p["rated"], p["wins"]),
            strict=True,
        ):
            u.text(value, x, y, 23, TEXT, True, "left", 415)
    if not a.ranks:
        u.text("Нет данных рейтинга", 720, 441, 25, GRAY)
    if a.scroll:
        _button(u, "Назад", (70, 724, 178, 55), "prev")
    if len(a.ranks) > a.scroll + 7:
        _button(u, "Далее", (1189, 724, 178, 55), "next")


def draw(a):
    """Render one complete page with only its own hit targets."""
    u = a.ui
    u.targets.clear()
    _header(a)
    if a.scene == "settings":
        _settings(a)
    elif a.scene == "edit":
        _editor(a)
    elif a.scene == "login":
        u.text("Вход через Telegram", 119, 227, 45, TEXT, True, "left")
        if a.device:
            u.wrap(
                "Отсканируйте QR-код или откройте Telegram. Сверьте код в чате с ШBot и подтвердите вход.",
                119,
                321,
                586,
                25,
                GRAY,
            )
            u.inscription(a.device["code"][-6:], 311, 501, 61, TEXT, 8)
            _button(u, "Открыть Telegram", (119, 600, 322, 70), "browser", True)
            r = u.box((867, 220, 420, 420))
            w = a.qr_image.get_width()
            n = w * max(1, r.w // w)
            u.surface.blit(pg.transform.scale(a.qr_image, (n, n)), (r.centerx - n // 2, r.centery - n // 2))
        elif not a.error:
            u.text("Ждём ответ сервера…", 119, 350, 25, GRAY, False, "left")
        _button(u, "Новый код", (477, 600, 205, 70), "login")
    elif a.scene == "rooms":
        _rooms(a)
    elif a.scene == "ranking":
        _ranking(a)
    elif a.scene == "profile" and a.profile:
        _profile(a)
    else:
        _home(a)
    if a.scene == "patch":
        _patch(a)
        return
    if a.error or a.session_status:
        u.rect((220, 596 if a.scene == "home" else 753, 1000, 48), "#40232c")
        u.text(
            a.error or a.session_status, 720, 620 if a.scene == "home" else 777, 22, "#ffcdc9", width=970
        )
