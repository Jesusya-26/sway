"""Authenticate each play socket and serialize its reads, sends and session checks."""

import asyncio
import json
import re
from collections import deque
from contextlib import suppress
from time import monotonic

from fastapi import HTTPException, WebSocket, WebSocketDisconnect

from sway_game import PROTOCOL
from sway_game.core.models import IllegalAction
from sway_game.server.auth import BotAuth
from sway_game.server.database import Store, digest
from sway_game.server.rooms import Room

TOKEN = re.compile(r"[a-zA-Z0-9_-]{43}")
MAX_MESSAGE_BYTES = 8192
MAX_MESSAGES_PER_SECOND = 30


class Sessions:
    """Share session validation between HTTP requests and live room connections.

    Track sockets during their initial lookup as well as during play. Revocation
    can then invalidate a handshake that is still waiting for the bot's reply.
    """

    def __init__(self, store: Store, auth: BotAuth):
        """Keep socket ownership local to one event loop, indexed by session digest."""
        self.store = store
        self.auth = auth
        self.live: dict[str, set[PlaySocket]] = {}

    async def identify(self, token: str) -> int:
        """Resolve a well-formed session and require the bot account to remain active."""
        uid = await asyncio.to_thread(self.store.session, token) if TOKEN.fullmatch(token) else None
        if not uid:
            raise HTTPException(401, "Войдите через Telegram")
        await self.auth.verify(uid)
        return uid

    async def revoke(self, token: str) -> None:
        """Invalidate exactly one session and wake all sockets still using it."""
        if not TOKEN.fullmatch(token):
            return
        await asyncio.to_thread(self.store.revoke, token)
        for connection in self.live.get(digest(token), set()):
            connection.revoke()


class PlaySocket:
    """Own one connection's short-lived tasks and its exclusive claim on a room seat."""

    def __init__(self, ws: WebSocket, sessions: Sessions):
        """Use a single pending notification even if several game events arrive together."""
        self.ws = ws
        self.sessions = sessions
        self.queue: asyncio.Queue[bool] = asyncio.Queue(maxsize=1)
        self.revoked = False
        self.arrivals: deque[float] = deque()

    def revoke(self) -> None:
        """Block further commands synchronously, including any queued during a send."""
        self.revoked = True
        if self.queue.empty():
            self.queue.put_nowait(True)

    async def read(self) -> dict:
        """Accept bounded JSON objects in text frames and reject sustained bursts."""
        frame = await self.ws.receive()
        if frame["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(frame["code"])
        text = frame.get("text")
        if not isinstance(text, str) or len(text.encode()) > MAX_MESSAGE_BYTES:
            raise ValueError("Invalid frame")
        now = monotonic()
        while self.arrivals and self.arrivals[0] <= now - 1:
            self.arrivals.popleft()
        if len(self.arrivals) >= MAX_MESSAGES_PER_SECOND:
            raise ValueError("Message rate exceeded")
        self.arrivals.append(now)
        message = json.loads(text)
        if not isinstance(message, dict):
            raise ValueError("Expected a JSON object")
        return message

    async def run(self, rooms: dict[str, Room], code: str) -> None:
        """Authenticate before looking up the room and translate failures to close codes."""
        await self.ws.accept()
        try:
            hello = await asyncio.wait_for(self.read(), 8)
            token = hello.get("token")
            version = hello.get("protocol")
            if type(version) is not int or version != PROTOCOL or not isinstance(token, str):
                raise HTTPException(401)
            status = await self._join(rooms, code, token)
        except HTTPException as exc:
            status = 1013 if exc.status_code == 503 else 4003
        except IllegalAction:
            status = 4004
        except (ValueError, RecursionError):
            status = 1008
        except TimeoutError:
            status = 1013
        except (WebSocketDisconnect, OSError):
            return
        with suppress(WebSocketDisconnect, OSError):
            await self.ws.close(status)

    async def _join(self, rooms: dict[str, Room], code: str, token: str) -> int:
        """Release both the session registration and the seat on every exit path."""
        key = digest(token)
        connections = self.sessions.live.setdefault(key, set())
        connections.add(self)
        try:
            uid = await self.sessions.identify(token)
            if self.revoked:
                return 4003
            room = rooms.get(code)
            if room is None:
                return 4004
            room.connect(uid, self.queue)
            try:
                return await self._play(room, uid, token)
            finally:
                room.disconnect(uid, self.queue)
        finally:
            connections.remove(self)
            if not connections:
                del self.sessions.live[key]

    async def _play(self, room: Room, uid: int, token: str) -> int:
        """Race input against room notifications, refreshing the clock at least once a second.

        Only this coroutine mutates the room. Recheck ownership after awaiting
        I/O so a replacement socket cannot race an old command or receive a stale vote.
        """
        checked = monotonic()
        incoming = asyncio.create_task(self.read())
        changed = asyncio.create_task(self.queue.get())
        try:
            while True:
                await asyncio.wait((incoming, changed), timeout=1, return_when=asyncio.FIRST_COMPLETED)
                if monotonic() - checked >= 30:
                    if await self.sessions.identify(token) != uid:
                        return 4003
                    checked = monotonic()
                if self.revoked:
                    return 4003
                if room.queues.get(uid) is not self.queue:
                    return 4004
                if changed.done():
                    changed = asyncio.create_task(self.queue.get())
                error = ""
                if incoming.done():
                    message = incoming.result()
                    incoming = asyncio.create_task(self.read())
                    try:
                        room.receive(uid, message)
                    except IllegalAction as exc:
                        error = str(exc)
                    if uid not in room.members:
                        return 1000
                packet = room.packet(uid)
                if uid == room.host:
                    packet["invite"] = self.sessions.auth.link("i_" + room.invite) if room.invite else None
                packet["error"] = error
                await asyncio.wait_for(self.ws.send_json(packet), 5)
        finally:
            incoming.cancel()
            changed.cancel()
            await asyncio.gather(incoming, changed, return_exceptions=True)
