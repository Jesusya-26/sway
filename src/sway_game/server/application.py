"""SWAY online. Run one worker per deployment."""

import asyncio
import base64
import hashlib
import os
import re
import secrets
from contextlib import asynccontextmanager
from time import monotonic
from typing import Literal

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, WebSocket
from pydantic import BaseModel, Field

from sway_game import PHOTO_BYTES, PROTOCOL
from sway_game.content import CARDS
from sway_game.server.auth import BotAuth
from sway_game.server.database import Store
from sway_game.server.matches import MatchService
from sway_game.server.transport import PlaySocket, Sessions


class Profile(BaseModel):
    """Accept a bounded nickname and a catalogue key, with ownership derived from the session."""

    nickname: str = Field(pattern=r"^[a-zA-Z0-9а-яА-ЯёЁ_]{3,18}$")
    avatar: str = Field(max_length=68)
    photo: str | None = Field(default=None, max_length=PHOTO_BYTES * 4 // 3)
    bio: str | None = Field(default=None, max_length=72, pattern=r"^[^\x00-\x1f\x7f]*$")


class Confirm(BaseModel):
    """Validate the bot's one-time payload and positive 64-bit user identifier."""

    payload: str = Field(pattern=r"^[ai]_[a-zA-Z0-9_-]{24}$")
    user_id: int = Field(strict=True, gt=0, lt=2**63)


class Device(BaseModel):
    """Pair a shareable login code with the separate secret held by the requesting device."""

    code: str = Field(pattern=r"^[a-zA-Z0-9_-]{24}$")
    poll: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")


class Create(BaseModel):
    """Require an integer seat so JSON booleans cannot select a village."""

    side: int = Field(strict=True, ge=0, le=1)


def create_app(store=None, auth=None):
    """Assemble the single-worker HTTP and WebSocket application.

    Tests may inject a store and bot adapter. In production the application reads configuration
    from the environment and owns a fresh in-memory room directory for its lifespan.
    """
    store = store or Store(os.environ["DATABASE_URL"])
    if auth is None:
        secret = os.environ["SWAY_BOT_SECRET"]
        if len(secret) < 32 or not re.fullmatch("[a-zA-Z0-9_]+", os.environ["SHBOT_NAME"]):
            raise RuntimeError("Проверьте параметры подключения к ШBot")
        auth = BotAuth(secret, os.environ["SHBOT_NAME"])
    matches = MatchService(store)
    sessions = Sessions(store, auth)

    @asynccontextmanager
    async def lifespan(app):
        try:
            async with matches.lifespan(app):
                yield
        finally:
            await auth.close()

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    app.state.rooms = matches.rooms
    online: dict[int, tuple[float, dict]] = {}

    async def identity(authorization: str = Header("")):
        """Extract the bearer token and verify both the database session and the bot account."""
        return await sessions.identify(authorization[7:] if authorization.startswith("Bearer ") else "")

    @app.get("/health")
    def health():
        """Probe the database and report the protocol and room count without exposing players."""
        with store.connection() as db:
            db.execute("SELECT 1")
        return {"ok": True, "protocol": PROTOCOL, "rooms": len(matches.rooms)}

    @app.post("/device")
    async def device(response: Response):
        """Start a short-lived sign-in challenge and prohibit caching the polling secret."""
        response.headers["Cache-Control"] = "no-store"
        return auth.begin()

    @app.post("/device/token")
    async def poll(data: Device, response: Response):
        """Return pending until confirmation, then consume the challenge and issue one session."""
        response.headers["Cache-Control"] = "no-store"
        uid = auth.redeem(data.code, data.poll)
        if not uid:
            return {"pending": True}
        await auth.verify(uid)
        return {"token": await asyncio.to_thread(store.issue, uid)}

    @app.post("/internal/confirm")
    async def confirm(data: Confirm, x_sway_key: str = Header("")):
        """Authenticate the internal bot callback before accepting a login or invitation."""
        if not secrets.compare_digest(x_sway_key.encode(), auth.secret.encode()):
            raise HTTPException(403)
        if data.payload.startswith("a_"):
            auth.confirm(data.payload[2:], data.user_id)
        else:
            matches.invite(data.user_id, data.payload[2:])
        return {"ok": True}

    @app.post("/logout")
    async def logout(authorization: str = Header("")):
        """Revoke the supplied session even if the linked bot account is no longer active."""
        if authorization.startswith("Bearer "):
            await sessions.revoke(authorization[7:])
        return {"ok": True}

    @app.put("/profile")
    def edit(data: Profile, uid=Depends(identity)):
        """Update the authenticated profile and translate a nickname conflict into HTTP 409."""
        try:
            photo = None
            avatar = data.avatar
            if data.photo is not None:
                photo = base64.b64decode(data.photo, validate=True)
                if len(photo) != PHOTO_BYTES or avatar != "upload":
                    raise ValueError
                avatar = "img-" + hashlib.sha256(photo).hexdigest()
            elif avatar not in CARDS and not re.fullmatch(r"img-[0-9a-f]{64}", avatar):
                raise ValueError
            store.edit(uid, data.nickname, avatar, photo, data.bio)
        except ValueError as exc:
            raise HTTPException(422, "Некорректный аватар") from exc
        except psycopg.errors.UniqueViolation as e:
            raise HTTPException(409, "Ник уже занят") from e
        return store.profile(uid)

    @app.get("/avatars/{key}")
    def avatar_image(key: str):
        """Serve public portraits by digest, without original filenames or metadata."""
        if not re.fullmatch(r"img-[0-9a-f]{64}", key) or not (photo := store.photo(key)):
            raise HTTPException(404)
        return Response(
            content=photo,
            media_type="application/octet-stream",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.get("/profile")
    def profile(
        uid=Depends(identity),
        mode: Literal["all", "ranked", "friendly"] = "all",
        offset: int = Query(0, ge=0, le=2**63 - 1),
    ):
        """Return a filtered page of the caller's history and totals for the whole filter."""
        return store.profile(uid, mode, offset)

    @app.get("/ranking")
    def ranking(q: str = Query("", max_length=18), offset: int = Query(0, ge=0, le=2**63 - 1)):
        """Return a public leaderboard page without account identifiers or session data."""
        return {"rows": store.ranks(q, offset)}

    @app.post("/presence")
    async def presence(
        response: Response, uid=Depends(identity), roster: bool = False, visible: bool = True
    ):
        """Renew a named player's presence for one minute and optionally list public names."""
        response.headers["Cache-Control"] = "no-store"
        player = await asyncio.to_thread(store.player, uid)
        now = monotonic()
        for key, (expires, _) in list(online.items()):
            if expires <= now:
                del online[key]
        if not visible:
            online.pop(uid, None)
        elif player["nickname"]:
            online[uid] = (now + 60, {k: player[k] for k in ("nickname", "avatar")})
        return {"rows": [row for _, row in online.values()] if roster else []}

    @app.get("/rooms")
    async def lookup(response: Response, uid=Depends(identity), wait: bool = False):
        """List active and invited room codes visible to the authenticated user."""
        response.headers["Cache-Control"] = "no-store"
        return await matches.watch(uid) if wait else matches.lookup(uid)

    @app.post("/rooms")
    async def create(req: Create, uid=Depends(identity)):
        """Reserve a named player's seat and return the new room's short join code."""
        return {"code": await matches.create(uid, req.side)}

    @app.post("/rooms/{code}")
    async def join(code: str, uid=Depends(identity), invited: bool = False):
        """Admit the caller to a vacant seat or restore their existing membership."""
        return {"code": await matches.join(uid, code, invited=invited)}

    @app.websocket("/play/{code}")
    async def play(ws: WebSocket, code: str):
        """Hand this WebSocket to a dedicated connection handler for its entire lifetime."""
        await PlaySocket(ws, sessions).run(matches.rooms, code)

    return app
