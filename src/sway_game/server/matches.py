"""Coordinate lobby membership, server time and durable results on one event loop."""

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager, suppress
from time import monotonic

from fastapi import HTTPException

from sway_game.core.models import IllegalAction
from sway_game.server.database import Store
from sway_game.server.rooms import Room

log = logging.getLogger("sway")


class MatchService:
    """Own the live room directory and the tasks that save completed games."""

    def __init__(self, store: Store):
        """Start with no in-memory invitations or pending database writes."""
        self.store = store
        self.rooms: dict[str, Room] = {}
        self.saved_tasks: set[asyncio.Task] = set()
        self.invitations: dict[int, tuple[Room, float]] = {}
        self.waiters: dict[int, set[asyncio.Event]] = {}

    def occupied(self, uid: int) -> Room | None:
        """Find the user's only active lobby, including a match awaiting persistence."""
        return next((room for room in self.rooms.values() if uid in room.members), None)

    def invite(self, uid: int, code: str) -> None:
        """Consume a one-time bot link and bind the invitation to this room instance."""
        room = next((r for r in self.rooms.values() if r.invite == code and r.host != uid), None)
        if not room:
            raise HTTPException(410)
        self.invitations[uid] = (room, monotonic() + 600)
        for event in self.waiters.get(uid, ()):
            event.set()
        room.invite = secrets.token_urlsafe(18)
        room.notify()

    def lookup(self, uid: int) -> dict:
        """Return the player's seat and any unexpired invitation to a vacant room."""
        active = self.occupied(uid)
        invite = self.invitations.get(uid)
        invited = None
        if invite:
            room, expires = invite
            if expires > monotonic() and self.rooms.get(room.code) is room and room.invite:
                invited = room.code
        return dict(active=active.code if active else None, invited=invited)

    async def watch(self, uid: int) -> dict:
        """Wake open menus on bot confirmation, bounding the lifetime of each request."""
        current = self.lookup(uid)
        if current["active"] or current["invited"]:
            return current
        event = asyncio.Event()
        waiting = self.waiters.setdefault(uid, set())
        waiting.add(event)
        try:
            with suppress(TimeoutError):
                await asyncio.wait_for(event.wait(), 6)
        finally:
            waiting.remove(event)
            if not waiting:
                del self.waiters[uid]
        return self.lookup(uid)

    async def member(self, uid: int) -> dict:
        """Expose only the named player's public lobby fields to the opponent."""
        player = await asyncio.to_thread(self.store.player, uid)
        if not player["nickname"]:
            raise HTTPException(409, "Выберите ник")
        return {k: player[k] for k in ("nickname", "rating", "avatar")}

    async def create(self, uid: int, side: int) -> str:
        """Allocate a fresh six-character code after the last blocking profile lookup."""
        player = await self.member(uid)
        if self.occupied(uid):
            raise HTTPException(409, "Вы уже в комнате")
        while True:
            code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
            if code not in self.rooms:
                self.rooms[code] = Room(code, uid, player, side)
                return code

    async def join(self, uid: int, code: str, *, invited: bool = False) -> str:
        """Join by room code or restore an existing seat without creating a second one."""
        player = await self.member(uid)
        if invited and self.lookup(uid)["invited"] != code.upper():
            raise HTTPException(410, "Приглашение больше не действует")
        room = self.rooms.get(code.upper())
        if not room:
            raise HTTPException(404, "Комната закрыта")
        if self.occupied(uid) not in (None, room):
            raise HTTPException(409, "Вы уже в другой комнате")
        try:
            room.join(uid, player)
        except IllegalAction as exc:
            raise HTTPException(409, str(exc)) from exc
        self.invitations.pop(uid, None)
        return room.code

    async def persist(self, room: Room):
        """Save a terminal match outside the event loop and publish ratings only after commit.

        A failed write leaves the result pending. Delay the next attempt and always release the
        in-flight marker so the clock can retry.
        """
        try:
            assert room.engine is not None
            receipts = await asyncio.to_thread(
                self.store.finish, room.match, room.ids, room.ranked, room.engine.state, room.duration
            )
            for uid, receipt in receipts.items():
                room.members[uid]["rating"] = receipt["before"] + receipt["delta"]
            room.results = receipts
            room.notify()
        except Exception:
            log.exception("Failed to save match %s; retrying", room.match)
            await asyncio.sleep(5)
        finally:
            room.persisting = False

    async def clock(self):
        """Advance rooms, expire absent lobby seats and schedule at most one save per match."""
        while True:
            now = monotonic()
            self.invitations = {
                uid: (room, expires)
                for uid, (room, expires) in self.invitations.items()
                if expires > now and self.rooms.get(room.code) is room and room.invite
            }
            for code, room in list(self.rooms.items()):
                room.advance(now)
                if not room.engine:
                    for member in list(room.members):
                        if (
                            member not in room.queues
                            and now - room.absent_since.get(member, room.created) > 600
                        ):
                            room.leave(member)
                if room.engine and room.engine.state.reason and room.results is None:
                    if not room.persisting:
                        room.persisting = True
                        task = asyncio.create_task(self.persist(room))
                        self.saved_tasks.add(task)
                        task.add_done_callback(self.saved_tasks.discard)
                elif not room.members or (
                    not room.queues
                    and (not room.engine or room.results is not None)
                    and now - room.since > 600
                ):
                    self.rooms.pop(code, None)
            await asyncio.sleep(0.2)

    @asynccontextmanager
    async def lifespan(self, app):
        """Initialize storage, run the shared room clock and drain outstanding saves on shutdown."""
        await asyncio.to_thread(self.store.init)
        task = asyncio.create_task(self.clock())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            if self.saved_tasks:
                await asyncio.gather(*self.saved_tasks)
