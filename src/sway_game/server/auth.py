"""Manage ephemeral device challenges and check account status through the bot's internal API."""

import os
import secrets
import time
from dataclasses import dataclass

import httpx
from fastapi import HTTPException


@dataclass
class Login:
    """Hold the private polling secret and monotonic deadline until a confirmed login is redeemed."""

    poll: str
    expires: float
    user: int | None = None


class BotAuth:
    """Keep single-use device challenges local to the server event loop.

    The public Telegram link carries only the challenge code. The polling secret never travels
    through the bot, and account eligibility is checked separately.
    """

    def __init__(self, secret, bot):
        """Bind the shared service secret and Telegram bot name to an empty challenge table."""
        self.secret = secret
        self.bot = bot
        self.pending: dict[str, Login] = {}
        self.client = httpx.AsyncClient(
            timeout=5, trust_env=False, limits=httpx.Limits(keepalive_expiry=40)
        )

    async def close(self):
        """Release the status service connection pool when the server shuts down."""
        await self.client.aclose()

    def link(self, payload):
        """Encode an already generated login or invitation payload as a Telegram start link."""
        return f"https://t.me/{self.bot}?start=sway_{payload}"

    def cleanup(self):
        """Drop expired device codes before issuing, confirming or redeeming a challenge."""
        now = time.monotonic()
        self.pending = {k: v for k, v in self.pending.items() if v.expires > now}

    def begin(self):
        """Create a five-minute challenge or reject new requests when the pending table is full."""
        self.cleanup()
        if len(self.pending) >= 1000:
            raise HTTPException(429, "Повторите позже")
        code = secrets.token_urlsafe(18)
        login = Login(secrets.token_urlsafe(32), time.monotonic() + 300)
        self.pending[code] = login
        return dict(code=code, poll=login.poll, link=self.link("a_" + code))

    def confirm(self, code: str, uid: int) -> None:
        """Bind an unexpired device code once, without exposing the private poll secret."""
        self.cleanup()
        entry = self.pending.get(code)
        if not entry or entry.user:
            raise HTTPException(410)
        entry.user = uid

    def redeem(self, code, poll):
        """Consume a confirmed challenge only when both the code and polling secret match.

        Return None while waiting for the bot. Expired, reused and mismatched credentials share
        the same response.
        """
        self.cleanup()
        entry = self.pending.get(code)
        if not entry or not secrets.compare_digest(entry.poll, poll):
            raise HTTPException(410, "Запрос устарел")
        if not entry.user:
            return None
        return self.pending.pop(code).user

    async def verify(self, uid):
        """Require an explicit active status from the internal bot service.

        Treat transport or decoding failures as temporary unavailability and deny access until
        verification succeeds.
        """
        try:
            response = await self.client.post(
                os.environ["SHBOT_API"].rstrip("/") + "/internal/sway/status",
                json={"user_id": uid},
                headers={"X-Sway-Key": self.secret},
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or data.get("active") is not True:
                raise HTTPException(403, "Аккаунт ШBot недоступен")
        except (httpx.HTTPError, ValueError, KeyError) as e:
            raise HTTPException(503, "ШBot временно недоступен") from e
