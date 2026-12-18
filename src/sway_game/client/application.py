"""Coordinate desktop input, scene transitions and the local or network match on the Pygame thread."""

from __future__ import annotations

import logging
import math
import os
import sys
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote
from uuid import uuid4

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame as pg
import pygame_gui as gui

from sway_game.client import battle, resources, scenes
from sway_game.client.animations import Playback
from sway_game.client.audio import Audio
from sway_game.client.network import SNAPSHOT_TIMEOUT, Network, invitation_code
from sway_game.client.patch import PatchNotes
from sway_game.client.resources import ASSETS, HOME, image, register_photo, release, save, settings
from sway_game.client.transitions import Transition
from sway_game.client.ui import GOLD, SIZE, Canvas
from sway_game.core.engine import GameEngine
from sway_game.core.models import IllegalAction
from sway_game.protocol import parse_command, view

CACHE_SECONDS = 30
REQUEST_LABELS = {
    "filter": "Загружаем статистику…",
    "history": "Загружаем историю…",
    "ranks": "Загружаем рейтинг…",
    "lookup": "Проверяем комнаты…",
    "room": "Входим в комнату…",
    "profile": "Обновляем профиль…",
    "device": "Получаем код…",
    "token": "Проверяем вход…",
}


class Application:
    """Own the window, active scene and user interaction state for one desktop session.

    Local play produces the same player views as the server. Network workers post messages to
    the inbox and only the main loop mutates presentation state.
    """

    def __init__(self, *, restore_session=True):
        """Initialize SDL, the scalable canvas and settings, optionally restoring a saved login."""
        os.environ.setdefault("SDL_WINDOWS_DPI_AWARENESS", "permonitorv2")
        pg.mixer.pre_init(44100, -16, 2, 512)
        pg.init()
        display = pg.display.Info()
        width = max(640, min(SIZE[0], display.current_w - 60, round((display.current_h - 96) * 16 / 9)))
        self.window = pg.display.set_mode((width, round(width * 9 / 16)), pg.RESIZABLE)
        self.window_size = self.window.get_size()
        pg.display.set_caption("SWAY REMASTERED")
        pg.display.set_icon(image("back_and_buttons/icon.jpg"))
        self.clock = pg.time.Clock()
        self.ui = Canvas(self.window)
        self.manager = gui.UIManager(self.ui.dest.size, theme_path=str(ASSETS / "entry.json"))
        self.entry = None
        self.running = True
        self.loader: ThreadPoolExecutor | None = None
        self.opts = settings()
        self.audio = Audio(self.opts)
        self.net = None
        self.device = {}
        self.next_poll = 0.0
        self.next_presence = 0.0
        self.launch_room = os.getenv("SWAY_ROOM", "")
        self.profile = {}
        self.profiles: dict[str, tuple[float, dict]] = {}
        self.ticket = 0
        self.loading = ""
        self.request_started = 0.0
        self.filter_mode = ""
        self.request_page = 0
        self.ranks = []
        self.ranking_cache: list[dict] | None = None
        self.ranking_time = 0.0
        self.prefetching = False
        self.rooms = {}
        self.public = {}
        self.avatar = "shu"
        self.search = ""
        self.timed = self.limited = False
        self.side = 0
        self.tab = 0
        self.page = 0
        self.scene = "home"
        self.message = ""
        self.until = 0.0
        self.reset_match()
        self.notes = PatchNotes()
        if restore_session:
            self.restore()
            if not self.launch_room and self.notes.unread():
                self.go("patch")

    def restore(self):
        """Close the previous worker and load credentials scoped to the configured endpoint."""
        if self.net:
            self.net.close()
        self.net = None
        self.profile = {}
        self.profiles.clear()
        self.ranking_cache = None
        self.prefetching = False
        self.loading = ""
        try:
            self.net = Network(self.opts["server"])
        except ValueError as exc:
            self.notice(str(exc))
        if self.net:
            self.net.request("restore", "/profile")
            if not self.launch_room:
                self.prefetch_ranks()

    def preload_menu(self):
        """Decode menu landscapes and starter portraits after presenting the first frame."""
        self.loader = ThreadPoolExecutor(max_workers=1, thread_name_prefix="menu")
        for key in ("bridge", "canopy", "mesa", "quarry", "mount"):
            self.loader.submit(resources.background, key, self.ui.dest.size, False)
        for sheet in range(4):
            self.loader.submit(resources.sheet_image, sheet)

    def reset_match(self):
        """Drop selections, playback and snapshots while keeping the signed-in profile and settings."""
        self.catalog_page = 0
        self.related: list[str] = []
        self.engine = None
        self.room = {}
        self.game = {}
        self.offline = False
        self.handoff = False
        self.duration = 0.0
        self.hand = 0
        self.reset_pointer()
        self.point = -1
        self.playback = Playback()
        self.transition = Transition()
        self.result_age = 0.0
        self.warning = 121
        self.waiting = False
        self.sent_at = 0.0
        self.lobby_action = ""
        self.origin = "home"
        self.modal = ""
        self.selected = 0
        self.pending = []
        self.confirm = {}
        self.await_room = False
        self.last_sync = 0.0

    def notice(self, msg):
        """Show a transient message using a monotonic expiry independent of the game clock."""
        self.message = msg
        self.until = time.monotonic() + 3.4

    def go(self, scene, *, lookup=True):
        """Switch scenes and rebuild input targets and text fields for the destination.

        Cancel pending login work when leaving its screen. Suppress transitions during handoff
        so the outgoing hand cannot appear in a saved frame.
        """
        if self.scene in ("details", "settings") and self.audio.line == "preview":
            self.audio.stop_voice()
        self.transition.cover = None
        if self.opts["animation"] and not self.handoff:
            if scene == "board" and not self.game:
                self.transition.begin(self.ui, from_dark=True)
            elif scene == "result" and not self.playback.queue:
                self.transition.begin(
                    self.ui, from_dark=self.modal != "" or self.scene not in ("board", "point")
                )
            elif self.game and {scene, self.scene} == {"board", "point"} and not self.playback.queue:
                focus = battle.center(self.point, self.game["side"]) if scene == "point" else None
                self.transition.begin(self.ui, focus)
        if self.scene == "login" and scene != "login":
            self.device = {}
            if self.net:
                self.net.cancel_login()
        self.scene = scene
        self.loading = ""
        self.ui.targets.clear()
        self.page = 0
        if self.entry:
            self.entry.kill()
            self.entry = None
        self.reset_pointer()
        fields = {
            "editor": (self.profile.get("nickname") or "", 18),
            "ranking": (self.search, 18),
            "online": ("", 6),
            "settings": (self.opts["server"], 180),
        }
        if not self.game and scene in fields and not (scene == "online" and self.rooms.get("active")):
            self.make_field(*fields[scene])
        if scene == "online" and lookup:
            self.request("lookup", "/rooms")

    def make_field(self, value, limit):
        """Create and focus the active scene's input field at the current viewport scale."""
        self.entry_limit = limit
        self.entry = gui.elements.UITextEntryLine(
            relative_rect=self.ui.box(scenes.FIELDS[self.scene]), manager=self.manager
        )
        self.entry.set_text_length_limit(limit)
        self.entry.set_text(value)
        self.manager.set_focus_set(self.entry)

    def resize(self):
        """Refit the canvas and text field after resizing, preserving the user's input."""
        if self.window_size == self.window.get_size():
            return
        self.window_size = self.window.get_size()
        self.ui.resize(self.window)
        self.reset_pointer()
        self.manager.set_window_resolution(self.ui.dest.size)
        if self.entry:
            text = self.field_text()
            self.entry.kill()
            self.make_field(text, self.entry_limit)

    @property
    def transport(self) -> Network:
        """Return the active worker or fail immediately if a network-only action has no transport."""
        if self.net is None:
            raise RuntimeError("No active game transport")
        return self.net

    def field_text(self) -> str:
        """Return the active field contents or an empty string on scenes without text input."""
        return self.entry.get_text() if self.entry is not None else ""

    def request(self, name, *args):
        """Keep only the latest foreground request relevant to the current screen."""
        if not self.net:
            self.notice("Укажите адрес сервера в настройках")
            return
        if name not in REQUEST_LABELS:
            self.net.request(name, *args)
            return
        if self.loading == "room" or self.loading == name and name in ("lookup", "profile", "token"):
            return
        self.ticket += 1
        self.loading = name
        self.request_started = time.monotonic()
        self.net.request(name, *args, ticket=self.ticket)

    def network_status(self) -> str:
        """Keep delayed operations visible without interrupting navigation or play."""
        now = time.monotonic()
        if self.await_room:
            if self.offline:
                return "Нет связи. Восстанавливаем соединение…"
            if now - self.last_sync >= 2.5:
                return "Сервер долго не отвечает. Проверьте соединение."
            if not self.room.get("members"):
                return "Подключаемся к комнате…"
            if self.waiting or self.lobby_action:
                if now - self.sent_at >= 1.5:
                    return "Задержка сети. Ждём подтверждения сервера…"
                if self.lobby_action or now - self.sent_at >= 0.25:
                    return "Ждём подтверждения…"
        if self.loading:
            if now - self.request_started >= 2:
                return "Сервер отвечает медленно. Проверьте соединение."
            return REQUEST_LABELS[self.loading]
        return ""

    def leave(self):
        """Exit the room and discard match state. Saved results trigger their own refresh."""
        if self.room and self.net:
            if self.offline or not self.room["members"]:
                self.transport.disconnect()
            else:
                self.transport.send({"type": "leave"})
        self.reset_match()
        self.go("home")

    def reset_pointer(self):
        """Cancel drag tracking and the selected move without changing the game state."""
        self.moving = 0
        self.grab = None
        self.dragging = False

    def pick(self, uid, inspect=False):
        """Select an owned card for movement, inspection or action choice when input is available."""
        if (
            self.scene not in ("board", "point")
            or self.pending
            or self.modal
            or self.waiting
            or self.handoff
        ):
            return
        c = battle.card_by_id(self.game, uid)
        if not c or c["owner"] != self.game["side"]:
            return
        self.reset_pointer()
        if inspect:
            self.selected = uid
            self.choose("info")
        elif battle.moves(c) and self.scene == "board":
            self.moving = uid
        else:
            self.action(("select", uid))

    def place(self, cmd):
        """Submit a legal drop only while connected and unpaused, otherwise discard the gesture."""
        if self.moving and cmd and not self.waiting and not self.offline and not self.room.get("paused"):
            self.confirm = cmd
            self.submit()
        else:
            self.reset_pointer()

    def cancel(self):
        """Unwind a staged command and restore the point screen when selecting a target there."""
        self.reset_pointer()
        if self.pending and self.point >= 0:
            self.go("point")
        self.pending = []
        self.selected = 0
        self.modal = ""

    def back(self):
        """Dismiss the innermost interaction or return to the originating scene and page."""
        if self.modal or self.pending or self.moving:
            self.cancel()
            return
        if self.scene == "patch":
            self.notes.dismiss()
            self.go("home")
            return
        if self.scene == "point":
            self.point = -1
            self.go("board")
        elif self.scene == "board":
            self.modal = "pause"
        elif self.scene == "details":
            if self.related:
                self.audio.stop_voice()
                self.info_key = self.related.pop()
            else:
                self.go(self.origin)
                if self.origin == "catalog":
                    self.page = self.catalog_page
        elif self.game and self.scene in ("journal", "settings"):
            self.go(self.origin)
        elif self.scene in ("lobby", "result"):
            self.leave()
        elif self.scene in ("stats", "history"):
            self.go("profile")
        elif self.scene == "public":
            self.go("ranking")
            self.fetch_ranks()
        elif self.scene == "editor" and not self.profile.get("nickname"):
            self.request("logout", "/logout", {})
            self.go("home")
        elif self.scene != "home":
            self.go("home")

    def start_local(self, first):
        """Create an independent game with the chosen limits and initialize its first player view."""
        self.reset_match()
        self.engine = GameEngine(first, timed=self.timed, limited=self.limited)
        self.last_tick = time.monotonic()
        self.go("board")
        self.sync_local()
        self.audio.new_match(first)

    def sync_local(self):
        """Update just the clock when the revision is unchanged, otherwise rebuild the active view."""
        assert self.engine is not None
        s = self.engine.state
        if self.game and self.game["revision"] == s.revision:
            self.game["remaining"] = s.remaining if s.timed else None
            return
        self.update_game(view(s, s.active))

    def update_game(self, g, silent=False):
        """Install a new player view and reconcile interaction, sound and playback state.

        A turn boundary cancels unfinished input. Local play conceals the next reserve until
        handoff, while an online player keeps their own seat throughout the match.
        """
        changed = self.game and g["active"] != self.game["active"]
        self.waiting = False
        self.ui.targets.clear()
        self.reset_pointer()
        self.game = g
        if changed:
            self.warning = 121
            self.cancel()
            self.go("board")
            self.transition.cover = None
            self.point = -1
            if self.engine:
                self.audio.handoff()
                self.handoff = True
                self.hand = 0
            if self.engine or g["active"] == g["side"]:
                self.audio.stop_action()
                self.playback.clear()
        self.playback.accept(
            self, g["events"], silent, handoff=bool(changed and (self.engine or g["active"] == g["side"]))
        )
        if g["reason"] and self.scene != "result":
            self.handoff = False
            self.cancel()
            self.go("result")
            if g["reason"] in ("error", "abandoned"):
                self.audio.silence()
            else:
                self.audio.result(g["winner"])

        elif self.scene == "details" and self.info_id:
            c = battle.card_by_id(g, self.info_id)
            if not c or c["owner"] != g["side"]:
                self.go("board")

    def packet(self, data):
        """Reconcile an authoritative room snapshot with the current lobby or game.

        A changed match ID starts a fresh playback cursor. On reconnect, accept the latest
        revision without replaying older effects or retrying pending commands.
        """
        if not self.await_room or data.get("code") != self.room.get("code"):
            return
        new = data["match"] != self.room.get("match")
        saved_now = data.get("saved") and not self.room.get("saved")
        if data.get("paused") or data.get("error"):
            self.reset_pointer()
        self.room = data
        if (
            self.offline
            or new
            or data.get("error")
            or self.lobby_action == "settings"
            and data.get("friendly") == self.vote
            or self.lobby_action == "ready"
            and any(m["me"] and m["ready"] == self.vote for m in data["members"])
        ):
            self.lobby_action = ""
        if saved_now:
            self.profiles.clear()
            self.ranking_cache = None
            self.prefetching = False
            self.request("refresh", "/profile")
        if data.get("error"):
            self.waiting = False
            self.notice(data["error"])
        if not data.get("game"):
            if self.scene != "lobby":
                self.cancel()
                self.playback.clear()
                self.go("lobby")
            self.game = {}
        else:
            if new:
                self.game = {}
                g = data["game"]
                self.audio.new_match(g["side"] if g["revision"] == 0 else None)
                self.playback = Playback()
                self.cancel()
                self.point = -1
                self.hand = 0
                self.result_age = 0.0
                self.go("board")
            if new or self.offline or self.game.get("revision") != data["game"]["revision"]:
                self.update_game(data["game"].copy(), new or self.offline)
            else:
                self.game["remaining"] = data["game"]["remaining"]
        self.offline = False
        self.last_sync = time.monotonic()

    def receive(self, name, data):
        """Route one worker result to the active scene without blocking the rendering loop."""
        if name == "response":
            if data["ticket"] == 0:
                if not self.prefetching:
                    return
                self.prefetching = False
                result = data["result"]
                if isinstance(result, dict):
                    self.ranking_cache = result["rows"]
                    self.ranking_time = time.monotonic()
                if self.loading == "ranks" and not self.search and self.page < 2:
                    self.loading = ""
                    if isinstance(result, str):
                        self.notice(result)
                    else:
                        self.fetch_ranks()
                return
            if not self.loading or self.ticket != data["ticket"]:
                return
            name, self.loading = self.loading, ""
            data = data["result"]
            if isinstance(data, str):
                self.notice(data)
                return
        if name == "portrait":
            register_photo(data["key"], data["pixels"])
        elif name in ("error", "session_warning", "restoring") and data:
            self.notice(data)
        elif name == "offline" and self.await_room:
            self.reset_pointer()
            self.offline = True
        elif name == "state":
            self.packet(data)
        elif name == "left":
            if self.await_room:
                self.reset_match()
                self.go("home")
        elif name == "logout":
            self.profile = {}
            self.profiles.clear()
            self.rooms = {}
            if self.await_room:
                self.reset_match()
            if not self.game:
                self.go("home")
        elif name in ("refresh", "restore", "profile", "filter", "history"):
            if name in ("restore", "profile"):
                self.profiles.clear()
            if name == "profile":
                self.ranking_cache = None
            if not data.get("offset"):
                now = time.monotonic()
                modes = data.pop("modes", {})
                self.profiles[data.get("mode", "all")] = now, data
                for mode, summary in modes.items():
                    self.profiles[mode] = now, {**data, **summary, "mode": mode}
            if name == "refresh" and self.scene in ("history", "profile", "stats", "editor"):
                if (
                    self.profile.get("mode") != "all"
                    or self.profile.get("offset")
                    or self.scene == "editor"
                ):
                    return
            self.profile = data
            self.avatar = data["avatar"]
            if name == "history":
                self.page = self.request_page
            if self.game or self.await_room:
                return
            if not data.get("nickname") and self.scene not in ("settings", "catalog", "rules"):
                self.go("editor")
            elif name == "restore" and self.launch_room and self.scene == "home":
                code, self.launch_room = self.launch_room, ""
                self.go("online", lookup=False)
                self.action(("join", code))
            elif name == "profile":
                self.go("profile")
        elif name == "device" and self.scene == "login":
            self.device = data
            self.device["deadline"] = time.monotonic() + 300
            self.qr_image = scenes.qr(data["link"])
            self.next_poll = time.monotonic() + 2
        elif name == "token" and not data.get("pending"):
            self.device = {}
            self.request("profile", "/profile")
        elif name in ("invitations", "lookup"):
            if not self.can_accept_invitation():
                return
            code = invitation_code(data)
            if self.scene == "online" or code:
                self.rooms = data
            if code:
                if self.scene != "online":
                    self.go("online", lookup=False)
                self.request("room", f"/rooms/{code}?invited=true", {})
            elif self.scene == "online" and data.get("active") and self.entry:
                self.entry.kill()
                self.entry = None
            elif self.scene == "online" and not data.get("active") and not self.entry:
                self.make_field("", 6)
        elif name == "room" and self.scene == "online" and not self.await_room:
            self.await_room = True
            self.last_sync = time.monotonic()
            self.go("lobby")
            self.room = {"code": data["code"], "host": False, "members": []}
            self.transport.open(data["code"])
        elif name == "ranks":
            self.ranks = data["rows"]
            if not self.search and self.page < 2:
                self.ranking_cache = self.ranks
                self.ranking_time = time.monotonic()

    def submit(self):
        """Commit the confirmed intent locally or send it once against the last server revision.

        Network play waits for an acknowledgement or a new snapshot before accepting further
        actions. The desktop never predicts damage or assigns a result.
        """
        if self.waiting or self.offline or self.room.get("paused"):
            return
        cmd = self.confirm
        self.cancel()
        if self.engine:
            try:
                self.engine.submit(self.game["side"], parse_command(cmd))
            except IllegalAction as exc:
                self.notice(str(exc))
            self.sync_local()
        else:
            self.waiting = True
            self.sent_at = time.monotonic()
            self.transport.send(
                dict(
                    type="command",
                    id=uuid4().hex,
                    command=cmd,
                    match=self.room["match"],
                    revision=self.game["revision"],
                )
            )

    def choose(self, act):
        """Narrow the selected card's legal actions to a technique and request any missing target."""
        if act == "cancel":
            self.cancel()
            return
        c = battle.card_by_id(self.game, self.selected)
        if not c or c["owner"] != self.game["side"]:
            self.cancel()
            return
        if act == "info":
            self.info_id = c["id"]
            self.info_key = c["key"]
            self.origin = self.scene
            self.cancel()
            self.go("details")
            return
        self.pending = [v for v in c["actions"] if v["action"] == act]
        self.modal = ""
        if act == "move":
            self.go("board")
        elif act == "owl" or any(v["target"] for v in self.pending):
            return
        elif self.pending:
            self.action(("confirm", self.pending[0]))

    def action(self, action):
        """Route a named control or tuple of control arguments to its first matching handler."""
        if not action:
            return
        act, *params = action if isinstance(action, tuple) else (action,)
        val: Any = params[0] if params else None
        if act in (
            "local",
            "catalog",
            "online",
            "ranking",
            "rules",
            "settings",
            "tab",
            "chapter",
            "side",
            "limited",
            "timed",
            "select",
            "info",
            "page",
            "edit",
            "avatar",
            "login",
            "profile",
            "stats",
            "history",
            "filter",
            "point",
            "journal",
            "reserve",
        ):
            self.audio.effect("select")
        for handler in (
            self._navigate,
            self._match_action,
            self._card_action,
            self._preferences,
            self._account,
            self._lobby,
        ):
            if handler(act, val, *params[1:]):
                return

    def _navigate(self, act, val, *_) -> bool:
        """Change scenes, pages or catalogue previews without submitting match commands."""
        if act == "quit":
            self.running = False
        elif act in ("back", "info_back"):
            self.back()
        elif act == "patch":
            self.notes.page = 0
            self.go("patch")
        elif act in ("patch_prev", "patch_next"):
            self.notes.page += 1 if act == "patch_next" else -1
        elif act == "cancel":
            self.cancel()
        elif act == "chapter":
            self.page = val
        elif act == "tab":
            self.tab = val
            self.page = 0
        elif act == "info":
            self.info_key = val
            self.info_id = 0
            self.related = []
            self.catalog_page = self.page
            self.origin = "catalog"
            self.go("details")
        elif act == "page":
            previous = self.page
            page = max(0, previous + val)
            if self.scene == "history" and page // 4 != previous // 4:
                if self.loading != "history":
                    self.request_page = page
                    self.filter(self.profile["mode"], "history", page // 4 * 20)
                return True
            if self.loading == "history":
                self.loading = ""
            self.page = page
            if self.scene == "ranking" and self.page // 2 != previous // 2:
                self.fetch_ranks()
        elif act == "related" and not self.game:
            self.audio.stop_voice()
            self.related.append(self.info_key)
            self.info_key = val
        elif act == "demo" and not self.game:
            self.audio.stop_voice()
            self.playback.demo(self.info_key, val)
        elif act in ("settings", "journal"):
            self.origin = self.scene
            self.cancel()
            self.go(act)
        elif act in ("local", "catalog", "rules", "stats"):
            self.go(act)
        else:
            return False
        return True

    def _match_action(self, act, val, *_) -> bool:
        """Handle match setup, handoff and playback controls for both game modes."""
        if act == "reveal":
            self.handoff = False
            self.last_tick = time.monotonic()
        elif act == "skip":
            self.audio.stop_action()
            self.playback.clear()
            self.transition.cover = None
        elif act == "expand":
            self.playback.expanded = True
        elif act == "pause":
            self.reset_pointer()
            self.modal = "pause"
        elif act == "side":
            self.side = val
        elif act == "timed":
            self.timed = not self.timed
        elif act == "limited":
            self.limited = not self.limited
        elif act == "begin":
            self.start_local(self.side)
        elif act == "leave":
            self.leave()
        elif act == "rematch":
            if self.engine:
                self.start_local(1 - self.game["first"])
            else:
                self.send_lobby("ready", self.room["ranked"])
        elif act == "reserve":
            self.page = 0
            self.modal = "reserve"
        elif act == "hand":
            if not self.modal and not self.pending:
                self.hand += val
        else:
            return False
        return True

    def _card_action(self, act, val, *_) -> bool:
        """Resolve a card interaction against the current selection before confirming it."""
        if act in ("pick", "inspect"):
            if self.modal == "reserve":
                self.modal = ""
            self.pick(val, act == "inspect")
        elif act == "place":
            c = battle.card_by_id(self.game, self.moving)
            if c:
                self.place(battle.moves(c).get(val))
        elif act == "select":
            self.selected = val
            self.modal = "card"
        elif act == "option":
            self.choose(val)
        elif act == "target":
            self.pending = [v for v in self.pending if v["target"] == val]
            if not self.pending:
                self.cancel()
            elif self.pending[0]["action"] == "owl":
                self.go("board")
            else:
                self.action(("confirm", self.pending[0]))
        elif act == "confirm":
            self.confirm = val
            self.modal = "confirm"
        elif act == "submit":
            self.submit()
        elif act == "point":
            self.point = val
            self.go("point")
        else:
            return False
        return True

    def _preferences(self, act, val, *extra) -> bool:
        """Apply sound and display choices immediately and keep the last valid server URL."""
        if act == "preview":
            self.audio.preview(val)
        elif act == "commentary":
            self.opts["commentary"] = not self.opts["commentary"]
            self.audio.silence()
            save(self.opts)
        elif act == "sound_defaults":
            self.opts.update(music=0.5, effects=0.5, voices=0.5)
            self.audio.effect("select")
            save(self.opts)
        elif act in ("volume", "set_volume"):
            level = extra[0] if act == "set_volume" else self.opts[val] + extra[0]
            self.opts[val] = round(max(0, min(1, level)), 1)
            if val == "effects":
                self.audio.effect("select")
            save(self.opts)
        elif act == "animation":
            self.opts["animation"] = not self.opts["animation"]
            self.playback.clear()
            save(self.opts)
        elif act == "save_server":
            previous = self.opts["server"]
            self.opts["server"] = self.field_text().strip().rstrip("/")
            self.restore()
            if self.net:
                save(self.opts)
                self.go("home")
            else:
                self.opts["server"] = previous
                self.restore()
        else:
            return False
        return True

    def _account(self, act, val, *_) -> bool:
        """Dispatch login, profile and leaderboard requests from the current input field."""
        if act == "login":
            self.device = {}
            self.go("login")
            self.request("device", "/device", {})
        elif act == "browser":
            if self.device["link"].startswith("https://t.me/"):
                webbrowser.open(self.device["link"])
        elif act == "logout":
            self.request("logout", "/logout", {})
        elif act == "profile":
            self.go("profile" if self.profile.get("nickname") else "editor")
            if self.scene == "profile":
                self.filter("all")
        elif act == "edit":
            self.go("editor")
        elif act == "avatar":
            self.avatar = val
        elif act == "save_profile":
            self.request(
                "profile",
                "/profile",
                {"nickname": self.field_text().strip(), "avatar": self.avatar},
                "PUT",
            )
        elif act == "filter":
            self.filter(val)
        elif act == "history":
            self.go("history")
            if self.profile.get("offset"):
                self.page = self.profile["offset"] // 5
                self.request_page = 0
                self.filter(self.profile["mode"], "history")
        elif act == "ranking":
            self.go("ranking")
            self.fetch_ranks()
        elif act == "find":
            self.search = self.field_text()
            self.page = 0
            self.fetch_ranks()
        elif act == "public":
            self.public = val
            self.go("public")
        else:
            return False
        return True

    def _lobby(self, act, val, *_) -> bool:
        """Translate room controls into HTTP membership requests or live readiness messages."""
        if act == "online":
            if not self.profile:
                self.action("login")
            elif not self.profile["nickname"]:
                self.go("editor")
            else:
                self.rooms = {}
                self.go("online")
        elif act == "lookup":
            self.request("lookup", "/rooms")
        elif act == "create":
            self.request("room", "/rooms", {"side": val})
        elif act in ("join", "join_code"):
            code = val or self.field_text().strip().upper()
            if len(code) == 6 and code.isalnum():
                self.request("room", "/rooms/" + code, {})
            else:
                self.notice("Введите 6 символов кода")
        elif act in ("invite", "copy_code"):
            try:
                resources.copy_text(self.room["invite" if act == "invite" else "code"])
                self.notice("Приглашение скопировано" if act == "invite" else "Код комнаты скопирован")
            except pg.error:
                self.notice("Буфер обмена недоступен")
        elif act == "friendly_option":
            self.send_lobby("settings", val)
        elif act == "ready":
            self.send_lobby("ready", val)
        elif act == "start":
            self.send_lobby("start")
        else:
            return False
        return True

    def send_lobby(self, action, value=None):
        """Wait for the room to reflect a vote or start before sending another one."""
        if self.offline or self.lobby_action or not self.room.get("members"):
            return
        self.sent_at = time.monotonic()
        self.lobby_action = action
        message = {"type": action}
        self.vote = value
        if action == "ready":
            message["ranked"] = value
            if not value and "friendly" in self.room:
                message["friendly"] = self.room["friendly"]
        elif action == "settings":
            self.vote = self.room["friendly"].copy()
            self.vote[value] = not self.vote[value]
            message.update(self.vote)
        self.transport.send(message)

    def filter(self, mode, name="filter", offset=0):
        """Request a history page and aggregate statistics for the selected match mode."""
        if self.loading == "filter" and self.filter_mode == mode:
            return
        self.filter_mode = mode
        cached = self.profiles.get(mode)
        if not offset and cached:
            self.loading = ""
            self.profile = cached[1]
            if name == "history":
                self.page = self.request_page
            if time.monotonic() - cached[0] < CACHE_SECONDS:
                return
        self.request(name, f"/profile?mode={mode}&offset={offset}")

    def prefetch_ranks(self):
        """Warm the public first page once per server, independently of login."""
        self.prefetching = True
        self.transport.request("preview", "/ranking", ticket=0)

    def fetch_ranks(self):
        """Show the first twenty cached rows while an expired page is refreshed."""
        self.ranks = []
        if not self.search and self.page < 2:
            self.loading = ""
            if self.prefetching:
                self.ticket += 1
                self.loading = "ranks"
                self.request_started = time.monotonic()
                return
            if self.ranking_cache is not None:
                self.ranks = self.ranking_cache
                self.transport.load_portraits(self.ranks)
                if time.monotonic() - self.ranking_time < CACHE_SECONDS:
                    return
        self.request("ranks", f"/ranking?q={quote(self.search)}&offset={self.page // 2 * 20}")

    def can_accept_invitation(self) -> bool:
        """Leave matches, unsaved input and foreground requests undisturbed."""
        return bool(
            self.profile.get("nickname")
            and not self.game
            and not self.await_room
            and not self.loading
            and self.scene in ("home", "patch", "online", "profile", "stats", "history", "catalog", "rules")
        )

    def update(self, dt):
        """Drain worker messages, poll pending sign-in and advance clocks and audio by elapsed seconds.

        Online time is interpolated for display only. In local games the engine decides when a
        turn expires, including during timed device handoff.
        """
        if self.net:
            while not self.net.inbox.empty():
                self.receive(*self.net.inbox.get())
        # A snapshot sets last_sync during receive. Interpolate only after that timestamp.
        now = time.monotonic()
        if self.net:
            if self.can_accept_invitation():
                self.net.poll_invitations()
            if (
                self.await_room
                and not self.offline
                and (self.waiting or self.lobby_action)
                and now - self.sent_at >= SNAPSHOT_TIMEOUT
            ):
                self.receive("offline", {})
                self.net.open(self.room["code"])
            if self.profile and self.opts.get("show_online", True) and now >= self.next_presence:
                self.next_presence = now + 25
                self.net.request("heartbeat", "/presence", {})
        if self.scene == "login" and self.device and now >= self.device["deadline"]:
            self.device = {}
            self.notice("Срок действия кода истёк")
        if self.scene == "login" and self.device and now >= self.next_poll:
            self.next_poll = now + 2
            self.request("token", "/device/token", {k: self.device[k] for k in ("code", "poll")})
        if self.game and not self.game["reason"]:
            if self.engine:
                if not self.handoff or self.timed:
                    self.engine.tick(now - self.last_tick)
                    self.duration += now - self.last_tick
                    self.sync_local()
                self.last_tick = now
            elif not self.offline and not self.room.get("paused") and self.game["remaining"] is not None:
                self.game["remaining"] = (
                    max(0, self.room["game"]["remaining"] - (now - self.last_sync))
                    if self.game is not self.room["game"]
                    else max(0, self.game["remaining"] - dt)
                )
            left = math.ceil(self.game.get("remaining") or 0)
            if left != self.warning and left in (30, 10, 5, 4, 3, 2, 1) and not self.handoff:
                if left in (30, 10, 5):
                    if self.scene not in ("board", "point") and not self.playback.queue:
                        self.notice(f"Осталось {left} с")
                self.audio.effect("tick")
            self.warning = left
        if self.scene == "result" and not self.playback.queue:
            self.result_age += dt
        self.audio.update(bool(self.game), dt)
        self.manager.update(min(dt, 0.1))

    def draw_scene(self):
        """Render the active scene, retaining the battlefield beneath an opening result animation."""
        if self.scene == "details":
            scenes.details(
                self,
                self.info_key,
                battle.card_by_id(self.game, self.info_id) if self.info_id else None,
            )
        elif self.scene == "result" and self.playback.opening:
            # The winning strike opens from the battlefield and closes on the result.
            if self.point >= 0:
                battle.point(self)
            else:
                battle.board(self)
        elif self.scene in ("board", "point", "journal", "result"):
            getattr(battle, self.scene)(self)
        else:
            getattr(scenes, self.scene)(self)

    def draw(self, dt):
        """Compose the scene, playback, modal controls and notices into the letterboxed window."""
        self.resize()
        u = self.ui
        u.targets.clear()
        if self.handoff:
            battle.board(self)
        else:
            covered = self.playback.covers_scene(self, dt)
            if not covered:
                self.draw_scene()
            if not self.game and self.scene == "details":
                self.playback.show(self, dt)
            if self.game:
                if not covered:
                    battle.dialog(self)
                if (
                    self.playback.queue
                    or self.modal
                    or self.offline
                    or self.room.get("paused")
                    or not self.opts["animation"]
                ):
                    self.transition.cover = None
                self.transition.show(u, dt)
                self.playback.show(self, dt)
                if self.waiting and not self.offline:
                    u.targets.clear()
                if not self.game["reason"] and (self.offline or self.room.get("paused")):
                    u.dim(196)
                    u.title(
                        "Восстановление связи" if self.offline else "Соперник потерял связь",
                        720,
                        366,
                        40,
                        "center",
                    )
                    if not self.offline and self.room.get("paused"):
                        u.text(
                            f"Осталось {math.ceil(self.room['paused'][0]['remaining'])} с",
                            720,
                            444,
                            24,
                            GOLD,
                        )
        if self.entry:
            self.manager.draw_ui(u.surface)
        status = self.network_status()
        message = self.message if time.monotonic() < self.until else status
        if message and not self.handoff and (not self.playback.queue or status):
            if self.scene in ("board", "point") and not self.modal:
                # Reserve the space above the portraits for alerts. Keep the clock visible.
                y, height = (131, 44) if self.scene == "board" else (751, 76)
                u.panel((379, y - height // 2, 682, height))
                u.text(message, 720, y, 19, GOLD, True, width=648)
            else:
                u.panel((370, 88, 700, 36))
                u.text(message, 720, 106, 18, GOLD, True, width=672)
        self.window.fill(NIGHT_COLOR)
        self.window.blit(u.surface, u.dest)

    def pointer(self, e, pos):
        """Translate a logical mouse event into selection, inspection, drag or drop actions."""
        u = self.ui
        u.mouse = pos
        if self.grab is not None and math.dist(pos, self.grab) > 6:
            self.dragging = True
        if e.type == pg.MOUSEBUTTONUP and e.button == 1 and self.grab is not None:
            if self.dragging:
                self.place(battle.drop_at(self, pos))
                u.targets.clear()
            self.grab = None
            self.dragging = False
        if e.type != pg.MOUSEBUTTONDOWN:
            return
        act = u.action_at(pos)
        if e.button == 3 and self.game and not self.handoff:
            if self.modal == "reserve" and isinstance(act, tuple) and act[0] == "pick":
                self.action(("inspect", act[1]))
            elif self.moving or self.modal or self.pending:
                self.cancel()
            elif isinstance(act, tuple) and act[0] in ("pick", "select"):
                self.pick(act[1], True)
            u.targets.clear()
        if e.button != 1:
            return
        if act:
            self.action(act)
            if isinstance(act, tuple) and act[0] == "pick" and self.moving:
                self.grab = pos
            u.targets.clear()
        elif self.moving:
            self.place(battle.drop_at(self, pos))
            u.targets.clear()

    def event(self, e):
        """Process a window or input event, giving handoff and active text fields priority."""
        if e.type == pg.QUIT:
            self.running = False
            return
        if e.type in (pg.WINDOWSIZECHANGED, pg.VIDEORESIZE):
            self.resize()
        if e.type == pg.WINDOWFOCUSLOST:
            self.reset_pointer()
        if hasattr(e, "pos"):
            pos = self.ui.logical(e.pos)
            if self.entry:
                relative = (e.pos[0] - self.ui.dest.x, e.pos[1] - self.ui.dest.y)
                self.manager.process_events(pg.event.Event(e.type, {**e.dict, "pos": relative}))
            self.pointer(e, pos)
            return
        if self.entry:
            self.manager.process_events(e)
        if e.type == pg.KEYDOWN:
            if self.game and not self.game["reason"] and (self.offline or self.room.get("paused")):
                return
            if self.handoff:
                if e.key == pg.K_RETURN:
                    self.action("reveal")
                return
            if e.key == pg.K_ESCAPE:
                if self.transition.cover is not None:
                    self.transition.cover = None
                elif self.moving:
                    self.cancel()
                elif self.playback.queue:
                    self.action("skip")
                elif not self.waiting:
                    self.back()
            elif e.key == pg.K_RETURN and self.entry:
                act = {
                    "editor": "save_profile",
                    "online": "join_code",
                    "ranking": "find",
                    "settings": "save_server",
                }.get(self.scene)
                self.action(act)
            elif (
                self.scene == "board"
                and not self.waiting
                and not self.modal
                and not self.pending
                and not self.moving
            ):
                if e.key in (pg.K_LEFT, pg.K_a):
                    self.hand -= 1
                if e.key in (pg.K_RIGHT, pg.K_d):
                    self.hand += 1
                if e.key == pg.K_SPACE and self.game["active"] == self.game["side"]:
                    self.action(("confirm", {"action": "end"}))

    def run(self):
        """Update and present frames until a quit event or menu action stops the loop."""
        while self.running:
            dt = self.clock.tick(60) / 1000
            self.update(dt)
            for e in pg.event.get():
                self.event(e)
            self.draw(dt)
            pg.display.flip()
            if self.loader is None:
                self.preload_menu()

    def close(self):
        """Stop network and audio workers and invalidate display resources before SDL shutdown."""
        if self.loader:
            self.loader.shutdown(cancel_futures=True)
        if self.net:
            self.net.close()
        self.audio.close()
        release()
        pg.quit()


NIGHT_COLOR = "#090E16"


def main():
    """Configure local logging, run the desktop or packaged smoke path and release resources."""
    HOME.mkdir(exist_ok=True, parents=True)
    logging.basicConfig(filename=HOME / "sway.log", level=logging.WARNING, encoding="utf8")
    try:
        smoke = "--smoke-test" in sys.argv
        app = Application(restore_session=not smoke)
        try:
            if smoke:
                app.audio.update(False, 0.016)
                app.audio.effect("move")
                app.audio.preview("teeru")
                app.audio.stop_voice()
                app.draw(0.016)
                app.go("editor")
                app.draw(0.016)
                app.go("catalog")
                app.draw(0.016)
                app.action(("info", "jerry"))
                app.draw(0.016)
                app.action(("demo", "ability"))
                app.draw(0.016)
                app.draw(1.54)
                app.action("skip")
                app.start_local(0)
                app.draw(0.016)
                app.action(("point", 0))
                for _ in range(25):
                    app.audio.update(True, 0.1)
                if app.audio.failed:
                    raise RuntimeError(f"Missing audio assets: {app.audio.failed}")
                app.draw(0.016)
            else:
                app.run()
        finally:
            app.close()
    except Exception:
        logging.getLogger(__name__).exception("SWAY failed")
        raise
