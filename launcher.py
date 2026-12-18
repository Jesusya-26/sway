"""Windows launcher for SWAY REMASTERED."""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from queue import SimpleQueue

os.environ.setdefault("SDL_WINDOWS_DPI_AWARENESS", "permonitorv2")
import pygame as pg

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from sway_game import LAUNCHER_VERSION, PHOTO_SIZE, SERVER
from sway_game.client import dashboard, resources, scenes, updates
from sway_game.client.network import Network, invitation_code
from sway_game.client.patch import PatchNotes

FROZEN = getattr(sys, "frozen", False)
DIRECTORY = Path(sys.executable).parent if FROZEN else resources.ROOT / "artifacts"

ROOT = Path(os.getenv("LOCALAPPDATA", Path.home())) / "SWAY Remastered" / "versions"


class Launcher:
    """Coordinate downloads separately from the account worker and render on the main thread."""

    def __init__(self, window):
        """Load the game preferences and the distributor's separate update origin."""
        self.ui = dashboard.LauncherCanvas(window)
        self.ui.pressed = None
        self.options = resources.settings()
        self.root = Path(self.options["install_dir"] or ROOT)
        self.launcher_release = None
        self.launcher_status = ""
        self.game = None
        self.focus = ""
        self.caret = 0
        self.field_offsets = {}
        self.section = "game"
        self.fields = {}
        self.saving = False
        self.select_all = False
        self.dirty = True
        self.next_redraw = 0.0
        self.after_login = "home"
        self.custom = None
        self.avatar = "shu"
        self.scene = "home"
        self.device = {}
        self.profile = {}
        self.error = ""
        self.session_status = ""
        self.status = ""
        self.release = None
        self.busy = ""
        self.done = 0
        self.results = SimpleQueue()
        self.version = updates.current(self.root)
        self.notes = PatchNotes(self.root, self.version)
        self.show_patch = bool(self.version and self.notes.unread())
        self.net = None
        defaults = (
            json.loads((resources.ROOT / "launcher-defaults.json").read_text("utf8")) if FROZEN else {}
        )
        self.address = self.options["server"]
        if self.address == resources.DEFAULTS["server"] and not os.getenv("SWAY_SERVER"):
            self.address = defaults.get("server") or SERVER
        try:
            self.feed = json.loads((DIRECTORY / "sway.json").read_text("utf8")).get("updates", "")
        except (ValueError, OSError, AttributeError):
            self.feed = ""
        self.override = os.getenv("SWAY_UPDATES", defaults.get("updates") or str(self.feed)).rstrip("/")
        self.online = None
        self.room = self.invited = ""
        self.copied_until = 0.0
        self.ranks = []
        self.scroll = 0
        self.next_presence = 0.0
        self.last_presence = 0.0
        self.pending_lookup = False
        self.pending_room = False
        self.feed = self.override or SERVER + "/releases"
        if "--smoke-test" not in sys.argv:
            self.connect(self.address)
        else:
            self.status = ""

    def connect(self, address):
        """Clear server-specific state and bind the updater to the selected distributor."""
        try:
            net = Network(address)
        except ValueError as exc:
            self.error = str(exc)
            return
        if self.net:
            self.net.close()
        self.net = net
        self.address = net.url
        self.session_status = ""
        self.profile = {}
        self.online = None
        self.room = self.invited = ""
        self.ranks = []
        self.release = None
        self.next_presence = 0
        self.pending_lookup = self.pending_room = False
        self.feed = self.override or SERVER + "/releases"
        self.net.request("restore", "/profile")
        if self.options["auto_check"] or not self.version:
            self.start("check")

    def start(self, job):
        """Keep blocking file and HTTP work outside the drawing loop."""
        if self.busy:
            return
        if job == "install" and (not self.release or self.game):
            return
        if job == "upgrade" and (not self.launcher_release or self.game):
            self.error = "Закройте игру перед обновлением лаунчера"
            return
        if job == "check":
            self.launcher_status = "Проверяем…"

            def check_launcher():
                """Keep a missing launcher manifest independent from game availability."""
                try:
                    release = updates.check(updates.LAUNCHER_FEED, launcher=True)
                    self.results.put(("launcher", release))
                except Exception:
                    self.results.put(("launcher", None))

            threading.Thread(target=check_launcher, daemon=True).start()
        self.busy = job
        self.done = 0
        self.status = ""

        def worker():
            """Report failures without displaying private paths or network details."""
            try:
                if job == "check":
                    result = updates.check(self.feed)
                elif job == "upgrade":
                    updates.replace_launcher(
                        self.launcher_release, lambda n: self.results.put(("progress", n))
                    )
                    self.results.put(("restart", None))
                    return
                else:
                    updates.install(
                        self.release,
                        self.feed,
                        self.root,
                        lambda n: self.results.put(("progress", n)),
                    )
                    result = updates.current(self.root)
                self.results.put((job, result))
            except Exception:
                if job == "upgrade":
                    self.results.put(("upgrade_error", None))
                    return
                self.results.put(
                    (
                        "failed",
                        "Не удалось проверить обновления"
                        if job == "check"
                        else "Ошибка установки. Проверьте архив, сеть и место на диске.",
                    )
                )

        threading.Thread(target=worker, daemon=job == "check").start()

    def action(self, key):
        """Handle menu commands and invalidate abandoned login challenges."""
        self.error = ""
        self.dirty = True
        if key == "patch":
            self.notes.page = 0
            self.scene = "patch"
            self.show_patch = False
            self.ui.targets.clear()
            self.ui.pressed = None
        elif key in ("patch_prev", "patch_next"):
            self.notes.page += 1 if key == "patch_next" else -1
        elif key == "back" and self.scene == "patch":
            self.notes.dismiss()
            self.scene = "home"
            self.ui.targets.clear()
        elif key.startswith("field:"):
            self.focus = key[6:]
            self.caret = len(self.fields[self.focus])
            self.select_all = False
            pg.key.start_text_input()
        elif key.startswith("toggle:"):
            option = key[7:]
            self.draft[option] = not self.draft[option]
        elif key.startswith("section:"):
            self.section = key[8:]
            self.focus = ""
            pg.key.stop_text_input()
        elif key.startswith("card:"):
            self.avatar = key[5:]
            self.custom = None
        elif key in ("browse", "upload"):
            self.choose(key)
        elif key == "reset_server":
            self.fields["server"] = SERVER
            self.caret = len(SERVER)
        elif key == "default_dir":
            self.fields["install_dir"] = str(ROOT)
            self.caret = len(str(ROOT))
        elif key == "open_dir":
            try:
                os.startfile(str(self.root / self.version))
            except OSError:
                self.error = "Папка игры недоступна"
        elif key in ("home", "back", "profile", "rooms", "login", "ranking", "settings", "edit"):
            if self.scene == "login" and self.net:
                self.net.cancel_login()
            self.device = {}
            self.scroll = 0
            self.focus = ""
            self.select_all = False
            self.fields = {}
            pg.key.stop_text_input()
            if key == "back":
                key = "profile" if self.scene == "edit" and self.profile.get("nickname") else "home"
            if key in ("profile", "rooms", "edit") and not self.profile:
                self.after_login = key
                key = "login"
            elif key == "login":
                self.after_login = "home"
            if key in ("login", "ranking") and not self.net:
                key = "settings"
            if key in ("rooms", "profile") and not self.profile.get("nickname"):
                key = "edit"
            self.scene = key
            if key == "login":
                self.session_status = ""
                self.net.request("device", "/device", {})
            elif key == "ranking":
                self.ranks = []
                self.net.request("ranks", "/ranking")
            elif key == "rooms":
                self.pending_lookup = True
                self.net.request("lookup", "/rooms")
                self.fields = {"code": ""}
                self.action("field:code")
            elif key == "profile":
                self.net.request("refresh", "/profile")
            elif key == "edit":
                self.avatar = self.profile.get("avatar") or "shu"
                self.custom = None
                self.fields = {
                    "nick": self.profile.get("nickname") or "",
                    "bio": self.profile.get("bio") or "",
                }
                self.action("field:nick")
            elif key == "settings":
                self.draft = resources.settings()
                self.fields = {"server": self.address, "install_dir": str(self.root)}
                self.section = "game"
        elif key == "save":
            self.save_settings()
        elif key in ("prev", "next"):
            step = 7 if self.scene == "ranking" else 4
            self.scroll = max(0, self.scroll + (step if key == "next" else -step))
            if self.scene == "ranking" and self.scroll + 7 >= len(self.ranks) and len(self.ranks) % 20 == 0:
                self.net.request("more", f"/ranking?offset={len(self.ranks)}")
        elif key == "nickname" and not self.saving:
            nick = self.fields["nick"].strip()
            if not re.fullmatch(r"[a-zA-Z0-9а-яА-ЯёЁ_]{3,18}", nick):
                self.error = "Ник должен содержать от 3 до 18 букв, цифр или знаков _"
                return
            body = dict(nickname=nick, avatar=self.avatar, bio=self.fields["bio"].strip())
            if self.custom is not None:
                body.update(avatar="upload", photo=base64.b64encode(self.custom).decode("ascii"))
            self.saving = True
            self.net.request("edited", "/profile", body, "PUT")
        elif key in ("side0", "side1"):
            if self.pending_lookup or self.pending_room:
                return
            self.pending_room = True
            self.net.request("room", "/rooms", {"side": int(key[-1])})
        elif key == "copy_code" and self.room:
            try:
                resources.copy_text(self.room)
                self.copied_until = time.monotonic() + 2
            except pg.error:
                self.error = "Буфер обмена недоступен"
        elif key in ("join", "invite"):
            if self.pending_lookup or self.pending_room or self.room:
                return
            code = self.invited if key == "invite" else self.fields["code"].strip().upper()
            if re.fullmatch("[A-Z0-9]{6}", code):
                self.pending_room = True
                self.net.request("room", "/rooms/" + code, {})
            else:
                self.error = "Введите 6 символов кода"
        elif key == "browser" and self.device:
            threading.Thread(target=webbrowser.open, args=(self.device["link"],), daemon=True).start()
        elif key == "logout":
            self.net.request("logout", "/logout", {})
        elif key in ("install", "check", "upgrade"):
            if key == "upgrade":
                self.action("home")
            self.start(key)
        elif key in ("play", "enter") and self.version:
            if self.busy in ("install", "upgrade") or self.game:
                self.error = "Дождитесь завершения установки"
                return
            folder = self.root / self.version
            try:
                process = subprocess.Popen(
                    [str(folder / updates.EXE)],
                    cwd=folder,
                    env={
                        **os.environ,
                        "PYINSTALLER_RESET_ENVIRONMENT": "1",
                        "SWAY_SERVER": self.address,
                        "SWAY_ROOM": self.room if key == "enter" else "",
                    },
                )
            except OSError:
                self.error = "Не удалось запустить игру"
                self.version = updates.current(self.root)
                return
            if self.options["keep_launcher"]:
                self.game = process
                pg.display.iconify()
            else:
                self.scene = "exit"

    def choose(self, key):
        """Use Windows dialogs and send only cropped pixels when the player saves."""
        from tkinter import Tk, filedialog

        root = Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            if key == "browse":
                path = filedialog.askdirectory(
                    parent=root, title="Папка установки SWAY", initialdir=str(self.root.parent)
                )
                if path:
                    self.fields["install_dir"] = str(Path(path))
                    self.caret = len(str(Path(path)))
            else:
                path = filedialog.askopenfilename(
                    parent=root,
                    title="Выберите аватар",
                    filetypes=[("Изображения", "*.png *.jpg *.jpeg *.webp")],
                )
                if path:
                    self.load_photo(Path(path))
        finally:
            root.destroy()

    def load_photo(self, path):
        """Normalize a user-selected image locally; never send the original file."""
        try:
            if path.stat().st_size > 12 * 1024**2:
                raise ValueError
            source = pg.image.load(str(path))
            if source.get_width() * source.get_height() > 32000000:
                raise ValueError
            cropped = resources.cover(source, (PHOTO_SIZE, PHOTO_SIZE))
            self.custom = pg.image.tobytes(cropped, "RGB")
            self.avatar = "preview"
            resources.register_photo(self.avatar, self.custom)
        except (pg.error, OSError, ValueError):
            self.error = "Выберите изображение до 12 МБ и 32 мегапикселей"

    def save_settings(self):
        """Check the destination before switching without deleting an existing installation."""
        if self.busy in ("install", "upgrade") or self.game:
            self.error = "Дождитесь завершения установки или закройте игру"
            return
        address = self.fields["server"].strip().rstrip("/")
        folder = Path(self.fields["install_dir"].strip())
        try:
            updates.validate(address)
            if not folder.is_absolute():
                raise ValueError
            folder.mkdir(exist_ok=True, parents=True)
            with tempfile.TemporaryFile(dir=folder):
                pass
            if address != self.address:
                self.connect(address)
                if self.error:
                    return
            self.draft.update(server=address, install_dir=str(folder))
            resources.save(self.draft)
        except (OSError, ValueError):
            self.error = "Проверьте HTTPS-адрес и доступ на запись в папку установки"
            return
        self.options = self.draft
        self.root = folder
        self.version = updates.current(self.root)
        self.notes = PatchNotes(self.root, self.version)
        self.show_patch = bool(self.version and self.notes.unread())
        self.next_presence = 0
        self.action("home")
        if not self.version and not self.release:
            self.start("check")

    def can_accept_invitation(self) -> bool:
        """Let a running game handle its own links and leave editors undisturbed."""
        return bool(
            self.profile.get("nickname")
            and self.scene in ("home", "patch", "profile", "rooms", "ranking")
            and not self.game
            and self.busy not in ("upgrade", "install")
            and not self.pending_lookup
            and not self.pending_room
        )

    def tick(self):
        """Apply queued events and keep at most one poll in flight."""
        if self.game and self.game.poll() is not None:
            self.game = None
            self.dirty = True
            if self.net:
                self.profile = {}
                self.net.request("restore", "/profile")
                self.action("home")
        while not self.results.empty():
            self.dirty = True
            kind, data = self.results.get()
            if kind == "launcher":
                self.launcher_release = (
                    data
                    if data and updates.version_key(data.version) > updates.version_key(LAUNCHER_VERSION)
                    else None
                )
                self.launcher_status = (
                    "Нет связи с сервером"
                    if not data
                    else (
                        "Доступна версия " + data.version
                        if self.launcher_release
                        else "Установлена последняя версия"
                    )
                )
                continue
            if kind == "restart":
                self.scene = "exit"
                return
            if kind == "upgrade_error":
                self.busy = ""
                self.error = "Не удалось обновить лаунчер. Проверьте сеть и доступ к папке EXE."
                continue
            if kind == "progress":
                self.done = data
                continue
            self.busy = ""
            if kind == "failed":
                self.status = data
            elif kind == "check":
                self.release = data
            else:
                self.version = data
                self.notes = PatchNotes(self.root, self.version)
                self.show_patch = self.notes.unread()
        if self.show_patch and self.scene == "home" and not self.game and not self.error:
            self.action("patch")
        if not self.net:
            return
        while not self.net.inbox.empty():
            self.dirty = True
            name, data = self.net.inbox.get()
            if name == "portrait":
                resources.register_photo(data["key"], data["pixels"])
            elif name in ("restoring", "session_warning"):
                self.session_status = data
            elif name == "error":
                self.saving = False
                self.pending_lookup = self.pending_room = False
                self.error = data
                self.device = {}
            elif name == "logout":
                self.session_status = ""
                self.pending_lookup = self.pending_room = False
                self.profile = {}
                self.online = None
                self.room = self.invited = ""
                self.action("home")
            elif name in ("restore", "profile", "edited", "refresh"):
                if name == "restore":
                    self.session_status = ""
                self.profile = data
                if self.scene == "login":
                    self.action(self.after_login if data.get("nickname") else "edit")
                if name == "edited":
                    self.saving = False
                    if self.scene == "edit":
                        self.action("profile")
                    self.next_presence = 0
                    pg.key.stop_text_input()
            elif name in ("lookup", "invitations"):
                if name == "lookup":
                    self.pending_lookup = False
                if not self.can_accept_invitation():
                    continue
                self.room = data.get("active") or ""
                self.invited = invitation_code(data)
                if self.invited and self.version:
                    self.pending_room = True
                    self.net.request("accepted", f"/rooms/{self.invited}?invited=true", {})
            elif name in ("room", "accepted"):
                self.pending_room = False
                self.room = data["code"]
                self.invited = ""
                if name == "accepted" and self.can_accept_invitation():
                    self.action("enter")
            elif name == "presence":
                self.online = data["rows"]
                self.last_presence = time.monotonic()
                if self.scene == "home" and self.scroll >= len(self.online):
                    self.scroll = 0
            elif name == "ranks":
                self.ranks = data["rows"]
            elif name == "more" and self.scene == "ranking":
                self.ranks.extend(data["rows"])
            elif name == "device" and self.scene == "login":
                code = data.get("code")
                if not (
                    isinstance(code, str)
                    and re.fullmatch(r"[\w-]{24}", code, re.ASCII)
                    and isinstance(data.get("poll"), str)
                    and re.fullmatch(
                        r"https://t\.me/[A-Za-z0-9_]+\?start=sway_a_" + code, str(data.get("link"))
                    )
                ):
                    self.error = "Сервер вернул неверную ссылку ШBot"
                    continue
                self.device = data
                self.qr_image = scenes.qr(data["link"])
                self.deadline = time.monotonic() + 300
                self.poll = time.monotonic() + 2
            elif name == "token" and self.scene == "login":
                if data.get("pending"):
                    self.poll = time.monotonic() + 2
                elif self.net.token:
                    self.device = {}
                    self.net.request("profile", "/profile")
        if self.can_accept_invitation():
            self.net.poll_invitations()
        if time.monotonic() - self.last_presence > 60:
            self.online = None
        if self.profile and time.monotonic() >= self.next_presence:
            self.next_presence = time.monotonic() + 25
            self.net.request(
                "presence", "/presence?roster=true&visible=" + str(self.options["show_online"]).lower(), {}
            )
        if self.device:
            if time.monotonic() >= self.deadline:
                self.net.cancel_login()
                self.device = {}
                self.error = "Срок действия кода истёк"
            elif time.monotonic() >= self.poll:
                self.poll = float("inf")
                self.net.request("token", "/device/token", {k: self.device[k] for k in ("code", "poll")})

    def draw(self):
        """Render the launcher dashboard."""
        dashboard.draw(self)

    def event(self, e):
        """Dispatch pointer controls and edit the active text field."""
        u = self.ui
        self.dirty = True
        if e.type == pg.QUIT:
            if self.busy in ("install", "upgrade"):
                self.error = "Дождитесь завершения установки"
            else:
                self.scene = "exit"
        elif e.type == pg.MOUSEBUTTONDOWN and e.button == 1:
            u.pressed = u.action_at(u.logical(e.pos))
            if u.pressed and u.pressed.startswith("volume:"):
                self.set_volume(e.pos)
        elif e.type == pg.MOUSEMOTION and u.pressed and u.pressed.startswith("volume:"):
            self.set_volume(e.pos)
        elif e.type == pg.MOUSEBUTTONUP and e.button == 1:
            key = u.action_at(u.logical(e.pos))
            pressed, u.pressed = u.pressed, None
            if key and key == pressed and not key.startswith("volume:"):
                self.action(key)
                if key.startswith("field:") and self.focus in self.field_offsets:
                    left, start, font = self.field_offsets[self.focus]
                    offset = e.pos[0] - u.dest.x - left
                    text = self.fields[self.focus]
                    self.caret = min(
                        range(start, len(text) + 1),
                        key=lambda i: abs(font.size(text[start:i])[0] - offset),
                        default=len(text),
                    )
                u.targets.clear()
        elif e.type == pg.WINDOWFOCUSLOST:
            u.pressed = None
        elif e.type == pg.DROPFILE and self.scene == "edit":
            self.load_photo(Path(e.file))
        elif e.type == pg.KEYDOWN and e.key == pg.K_ESCAPE:
            self.action("back")
        elif self.focus:
            field = self.focus
            value = self.fields[field]
            if e.type == pg.TEXTINPUT:
                self.input_text(e.text)
            elif e.type == pg.KEYDOWN:
                if e.key in (pg.K_LEFT, pg.K_RIGHT, pg.K_HOME, pg.K_END):
                    self.caret = {
                        pg.K_LEFT: max(0, self.caret - 1),
                        pg.K_RIGHT: min(len(value), self.caret + 1),
                        pg.K_HOME: 0,
                        pg.K_END: len(value),
                    }[e.key]
                    self.select_all = False
                elif e.key == pg.K_BACKSPACE or e.key == pg.K_DELETE:
                    start = max(0, self.caret - int(e.key == pg.K_BACKSPACE))
                    end = self.caret + int(e.key == pg.K_DELETE)
                    self.fields[field] = "" if self.select_all else value[:start] + value[end:]
                    self.caret = 0 if self.select_all else start
                    self.select_all = False
                elif e.key == pg.K_RETURN:
                    self.action({"settings": "save", "rooms": "join", "edit": "nickname"}[self.scene])
                elif e.key == pg.K_TAB and self.scene == "edit":
                    self.action("field:bio" if field == "nick" else "field:nick")
                elif e.mod & pg.KMOD_CTRL and e.key == pg.K_a:
                    self.select_all = True
                elif e.mod & pg.KMOD_CTRL and e.key == pg.K_v:
                    try:
                        pg.scrap.init()
                        data = pg.scrap.get(pg.SCRAP_TEXT) or b""
                        self.input_text(
                            data.decode("utf-16-le" if b"\x00" in data[:-1] else "utf8")
                            .rstrip("\x00")
                            .strip()
                        )
                    except (pg.error, UnicodeError):
                        self.error = "Не удалось прочитать буфер обмена"

    def set_volume(self, pos):
        """Track the drag even outside the bar until release."""
        self.draft[self.ui.pressed[7:]] = round(min(1, max(0, (self.ui.logical(pos)[0] - 660) / 531)), 2)

    def input_text(self, text):
        """Limit each editable field and replace a selected value in one step."""
        limit = {"nick": 18, "bio": 72, "code": 6, "server": 256, "install_dir": 500}[self.focus]
        value = "" if self.select_all else self.fields[self.focus]
        pos = 0 if self.select_all else min(len(value), self.caret)
        addition = "".join(c for c in text if c.isprintable())[: max(0, limit - len(value))]
        self.fields[self.focus] = value[:pos] + addition + value[pos:]
        self.caret = pos + len(addition)
        self.select_all = False


def main():
    """Run the standalone launcher, or render one offline frame for packaging checks."""
    smoke = "--smoke-test" in sys.argv
    if smoke:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
    pg.display.init()
    pg.font.init()
    pg.display.set_caption("SWAY REMASTERED  •  Лаунчер")
    w, h = pg.display.get_desktop_sizes()[0]
    width = 1440 if smoke else int(min(w * 0.9, h * 1.48, 1920)) // 16 * 16
    window = pg.display.set_mode((width, width * 9 // 16), pg.RESIZABLE)
    pg.key.set_repeat(400, 38)
    app = Launcher(window)
    if "--update-failed" in sys.argv:
        app.error = "Не удалось заменить лаунчер. Проверьте права записи в его папку."
    clock = pg.time.Clock()
    cursor = None
    try:
        while app.scene != "exit":
            for event in pg.event.get():
                if event.type == pg.WINDOWSIZECHANGED:
                    app.ui.resize(window)
                app.event(event)
                if app.scene == "exit":
                    break
            app.tick()
            if app.scene == "exit":
                break
            if app.dirty or time.monotonic() >= app.next_redraw:
                app.ui.mouse = app.ui.logical(pg.mouse.get_pos())
                app.draw()
                window.fill(dashboard.BG)
                window.blit(app.ui.surface, app.ui.dest)
                pg.display.flip()
                app.dirty = False
                app.next_redraw = time.monotonic() + 1
                key = app.ui.action_at(app.ui.mouse)
                target = (
                    pg.SYSTEM_CURSOR_IBEAM
                    if key and key.startswith("field:")
                    else (pg.SYSTEM_CURSOR_HAND if key else pg.SYSTEM_CURSOR_ARROW)
                )
                if target != cursor and pg.display.get_driver() == "windows":
                    pg.mouse.set_cursor(target)
                    cursor = target
            if smoke:
                if "--preview" in sys.argv:
                    pg.image.save(window, "artifacts/launcher.png")
                break
            clock.tick(120)
    finally:
        if app.net:
            app.net.close()
        pg.quit()


if __name__ == "__main__":
    main()
