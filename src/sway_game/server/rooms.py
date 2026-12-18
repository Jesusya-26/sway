"""One event loop owns every room. No network or DB I/O inside state transitions."""

import asyncio
import secrets
from time import monotonic
from uuid import uuid4

from sway_game.core.engine import GameEngine
from sway_game.core.models import IllegalAction
from sway_game.protocol import parse_command, view


class Room:
    """Represent a two-seat lobby and its successive matches on the owning event loop.

    Membership survives a temporary disconnect. A per-seat notification queue identifies the
    current connection, while the match ID and revision identify the board that a command
    targets.
    """

    def __init__(self, code, host, profile, side):
        """Reserve the host's village and start an empty lobby with a fresh invitation secret."""
        self.code = code
        self.host = host
        self.members = {host: profile}
        self.side = side
        self.ready: dict[int, bool] = {}
        self.queues: dict[int, asyncio.Queue] = {}
        self.invite = secrets.token_urlsafe(18)
        self.created = self.last = monotonic()
        self.absent_since: dict[int, float] = {host: self.created}
        self.engine: GameEngine | None = None
        self.match = ""
        self.results: dict | None = None
        self.persisting = False
        self.ranked = False
        self.friendly = dict(timed=True, limited=True)
        self.ids: list[int] = []
        self.budgets: dict[int, float] = {}
        self.seen: set[tuple[int, str]] = set()
        self.duration = 0.0
        self.since = monotonic()

    def join(self, uid, profile):
        """Admit a second member before play, or refresh notifications for an existing seat."""
        if uid not in self.members:
            if not self.members or len(self.members) >= 2 or self.engine:
                raise IllegalAction("Комната занята")
            self.members[uid] = profile
            self.absent_since[uid] = monotonic()
            self.invite = ""
            self.ready.clear()
        self.notify()

    def leave(self, uid):
        """Remove a seat only outside play or after persistence, transferring host duties if needed."""
        if self.engine and self.results is None:
            raise IllegalAction("Сначала завершите матч")
        if self.host == uid:
            self.side = 1 - self.side
        self.members.pop(uid, None)
        self.absent_since.pop(uid, None)
        self.queues.pop(uid, None)
        self.ready.clear()
        self.invite = ""
        if self.members:
            self.host = next(iter(self.members))
            if not self.engine:
                self.invite = secrets.token_urlsafe(18)
        self.notify()

    def connect(self, uid: int, queue: asyncio.Queue) -> None:
        """Attach a socket after charging the entire offline interval to its seat."""
        if uid not in self.members:
            raise IllegalAction("Комната закрыта")
        self.advance(monotonic())
        if self.engine and not self.engine.state.reason and self.budgets[uid] <= 0:
            raise IllegalAction("Истекло время подключения")
        previous = self.queues.get(uid)
        if previous is not None and previous.empty():
            previous.put_nowait(True)
        self.ready.pop(uid, None)
        self.queues[uid] = queue
        self.absent_since.pop(uid, None)
        self.advance(monotonic())
        self.notify()

    def disconnect(self, uid: int, queue: asyncio.Queue) -> None:
        """Release only this socket's seat and discard any outstanding ready vote."""
        if self.queues.get(uid) is not queue:
            return
        now = monotonic()
        self.advance(now)
        del self.queues[uid]
        self.absent_since[uid] = now
        self.ready.pop(uid, None)
        self.notify()

    def start(self):
        """Require two connected players in the same mode and reset per-match state.

        Seat order follows village order. The host opens the first game and the opening side
        alternates on each agreed rematch.
        """
        if (
            len(self.members) != 2
            or set(self.members) != self.ready.keys()
            or set(self.members) != self.queues.keys()
        ):
            raise IllegalAction("Ожидаем готовности обоих игроков")
        if len(set(self.ready.values())) != 1:
            raise IllegalAction("Выберите одинаковый режим")
        first = self.side
        if self.engine:
            if self.results is None:
                raise IllegalAction("Партия ещё не завершена")
            first = 1 - self.engine.state.first
        self.ids = list(self.members)
        if self.side:
            self.ids.reverse()
        self.ranked = all(self.ready.values())
        self.engine = GameEngine(
            first,
            timed=self.ranked or self.friendly["timed"],
            limited=self.ranked or self.friendly["limited"],
        )
        self.since = self.last = monotonic()
        self.duration = 0.0
        self.budgets = dict.fromkeys(self.ids, 180.0)
        self.match = str(uuid4())
        self.ready.clear()
        self.results = None
        self.seen.clear()

    def advance(self, now):
        """Charge elapsed time to the active turn or to disconnected players' remaining budgets.

        Pause gameplay while either seat is offline. A lone exhausted player loses, while two
        exhausted absent players produce an unscored result.
        """
        elapsed = max(0, now - self.last)
        self.last = now
        if not self.engine or self.engine.state.reason:
            return
        missing = [x for x in self.members if x not in self.queues]
        rev = self.engine.state.revision
        if missing:
            for uid in missing:
                self.budgets[uid] = max(0, self.budgets[uid] - elapsed)
            if len(missing) == 2:
                if not any(self.budgets.values()):
                    self.engine.finish(None, "abandoned")
            elif self.budgets[missing[0]] <= 0:
                self.engine.finish(1 - self.ids.index(missing[0]), "disconnect")
        else:
            self.duration += elapsed
            self.engine.tick(elapsed)
        if self.engine.state.revision != rev:
            self.notify()

    def receive(self, uid, msg):
        """Authorize the sender and advance the clock before dispatching a lobby or game message.

        Repeated successful command IDs are harmless. Invalid or stale actions raise
        IllegalAction and are reported only to their sender.
        """
        if uid not in self.members or uid not in self.queues:
            raise IllegalAction("Нет доступа к комнате")
        self.advance(monotonic())
        kind = msg.get("type")
        if kind == "sync":
            return
        if kind == "settings" and uid == self.host and not self.engine:
            if type(msg.get("timed")) is not bool or type(msg.get("limited")) is not bool:
                raise IllegalAction("Проверьте настройки матча")
            settings = dict(timed=msg["timed"], limited=msg["limited"])
            if settings != self.friendly:
                self.friendly = settings
                self.ready.clear()
        elif kind == "ready" and type(msg.get("ranked")) is bool:
            # Older clients can only agree to the original rules.
            if not msg["ranked"] and msg.get("friendly", dict(timed=True, limited=True)) != self.friendly:
                raise IllegalAction("Настройки изменились. Проверьте их и подтвердите готовность.")
            self._ready(uid, msg["ranked"])
        elif kind == "start" and uid == self.host:
            self.start()
        elif kind == "leave":
            self.leave(uid)
        elif kind == "command" and self.engine:
            self._command(uid, msg)
        else:
            raise IllegalAction("Действие недоступно")
        self.notify()

    def _ready(self, uid: int, ranked: bool) -> None:
        """Record a lobby vote or start a rematch only after compatible votes."""
        if self.engine:
            if self.results is None:
                raise IllegalAction("Идёт партия")
            if len(self.members) != 2:
                raise IllegalAction("Соперник вышел из комнаты")
            if any(other != uid and vote != ranked for other, vote in self.ready.items()):
                raise IllegalAction("Выберите одинаковый режим")
        self.ready[uid] = ranked
        if self.engine and len(self.ready) == 2:
            self.start()

    def _command(self, uid: int, msg: dict) -> None:
        """Bind a command to this seat, match and revision before recording its ID."""
        assert self.engine is not None
        key = msg.get("id")
        if not isinstance(key, str) or not 1 <= len(key) <= 64:
            raise IllegalAction("Нужен номер команды")
        if msg.get("match") != self.match:
            raise IllegalAction("Другая партия")
        if (uid, key) in self.seen:
            return
        if type(msg.get("revision")) is not int or msg.get("revision") != self.engine.state.revision:
            raise IllegalAction("Поле обновлено, повторите действие")
        cmd = parse_command(msg.get("command"))
        if len(self.queues) != 2 and cmd.action != "surrender":
            raise IllegalAction("Партия приостановлена")
        self.engine.submit(self.ids.index(uid), cmd)
        self.seen.add((uid, key))

    def notify(self):
        """Coalesce changes into one wake-up per connected seat and refresh the inactivity time."""
        self.since = monotonic()
        for q in self.queues.values():
            if q.empty():
                q.put_nowait(True)

    def packet(self, uid):
        """Build one member's snapshot with public profiles and only their own game and receipt."""
        if uid not in self.members:
            raise IllegalAction("Нет доступа к комнате")
        members = [
            dict(
                **profile,
                online=k in self.queues,
                ready=self.ready.get(k),
                me=uid == k,
                side=self.side if k == self.host else 1 - self.side,
            )
            for k, profile in self.members.items()
        ]
        data = dict(
            type="state",
            code=self.code,
            host=uid == self.host,
            members=members,
            match=self.match,
            ranked=self.ranked,
            friendly=self.friendly.copy(),
        )
        if self.engine:
            data.update(
                game=view(self.engine.state, self.ids.index(uid)),
                paused=[
                    dict(side=self.ids.index(u), remaining=t)
                    for u, t in self.budgets.items()
                    if u not in self.queues
                ],
                saved=self.results is not None,
                receipt=(self.results or {}).get(uid),
                duration=int(self.duration),
            )
        return data
