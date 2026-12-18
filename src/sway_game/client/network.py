"""Keep HTTP, credential storage and WebSocket traffic off the Pygame thread."""

import asyncio
import hashlib
import json
import logging
import re
import threading
from queue import SimpleQueue
from time import monotonic
from urllib.parse import urlparse

import httpx
import keyring
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, ConnectionClosedOK, WebSocketException

from sway_game import PHOTO_BYTES, PROTOCOL

log = logging.getLogger(__name__)

# A healthy room sends a snapshot at least once per second, even in the lobby.
SNAPSHOT_TIMEOUT = 8
RESTORE_DELAY = 3


def invitation_code(data: dict) -> str:
    """Accept only a six-character invitation for a player without another seat."""
    code = data.get("invited")
    if not data.get("active") and isinstance(code, str) and re.fullmatch("[A-Z0-9]{6}", code):
        return code
    return ""


class Network:
    """Bridge the desktop and an asyncio worker dedicated to one server origin.

    Only the worker performs HTTP, socket and credential operations. Consumers drain named
    results from the inbox without running network code in the render loop.
    """

    def __init__(self, url):
        """Validate the server URL before deriving its credential namespace or starting a thread.

        Require HTTPS outside loopback and reject embedded credentials, ambiguous separators
        and unsupported URL suffixes.
        """
        if not isinstance(url, str) or re.search(r"[\s\\\x00-\x1f\x7f]", url):
            raise ValueError("Проверьте адрес сервера")
        self.url = url.rstrip("/")
        parsed = urlparse(self.url)
        if not parsed.hostname or parsed.query or parsed.fragment or parsed.username is not None:
            raise ValueError("Проверьте адрес сервера")
        if parsed.scheme != "https" and not (
            parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")
        ):
            raise ValueError("Укажите HTTPS-адрес игрового сервера")
        if parsed.port == 0:
            raise ValueError("Проверьте порт сервера")
        self.host = parsed.hostname
        self.generation = 0
        self.next_invitation = 0.0
        self.invitation_job = None
        self.inbox: SimpleQueue[tuple[str, dict | str]] = SimpleQueue()
        self.loop = asyncio.new_event_loop()
        self._client: httpx.AsyncClient | None = None
        self.ws: ClientConnection | None = None
        self.socket_task = None
        self.leaving = False
        self.token = ""
        self.portraits: dict[str, bool] = {}
        self.fetches: set[asyncio.Task] = set()
        self.portrait_slots = asyncio.Semaphore(4)
        self.service = "SWAY REMASTERED " + self.url
        self.thread = threading.Thread(target=self.worker, daemon=True)
        self.thread.start()

    def worker(self):
        """Run the network loop until shutdown, cancelling tasks and draining async generators."""
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()
        tasks = asyncio.all_tasks(self.loop)
        for t in tasks:
            t.cancel()
        self.loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
        if self._client is not None:
            self.loop.run_until_complete(self._client.aclose())
        self.loop.run_until_complete(self.loop.shutdown_asyncgens())
        self.loop.close()

    @property
    def client(self) -> httpx.AsyncClient:
        """Share connections and TLS setup between requests on this worker only."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=10, trust_env=False, limits=httpx.Limits(keepalive_expiry=40)
            )
        return self._client

    def close(self):
        """Request a thread-safe loop stop and bound the time the desktop waits for shutdown."""
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=2)

    def credential(self, action):
        """Load, save or remove the current endpoint's session using the OS credential service.

        A storage failure must never cause a token to be written to the preferences file.
        """
        try:
            if action == "load":
                self.token = keyring.get_password(self.service, "session") or ""
            if action == "save":
                keyring.set_password(self.service, "session", self.token)
            # The other desktop process may already have saved a newer session.
            if (
                action == "clear"
                and self.token
                and keyring.get_password(self.service, "session") == self.token
            ):
                keyring.delete_password(self.service, "session")
        except Exception as exc:
            # WinVault can raise a native pywintypes.error outside the keyring hierarchy.
            log.warning("Session storage %s failed: %s", action, type(exc).__name__)
            if action == "load":
                return False
            if action == "save":
                self.inbox.put(
                    (
                        "session_warning",
                        "Не удалось сохранить вход в системе. Сессия действует до закрытия приложения.",
                    )
                )
        return True

    def put(self, task, ticket=None):
        """Schedule a coroutine from the UI thread and report background failures without secrets."""
        fut = asyncio.run_coroutine_threadsafe(task, self.loop)

        def done(f):
            """Forward unexpected failures to the inbox while ignoring intentional task cancellation."""
            if not f.cancelled() and f.exception():
                log.error("Network job failed: %s", type(f.exception()).__name__)
                self.reply("error", "Не удалось выполнить запрос", ticket)

        fut.add_done_callback(done)
        return fut

    def poll_invitations(self):
        """Keep one long poll in flight while a menu can accept a bot invitation."""
        now = monotonic()
        if now < self.next_invitation or self.invitation_job and not self.invitation_job.done():
            return
        self.next_invitation = now + 6
        self.invitation_job = self.put(
            self.http("invitations", "/rooms?wait=true", None, None, self.generation, None)
        )

    def reply(self, name, data, ticket):
        """Route scoped desktop replies separately from background and launcher events."""
        if ticket is None:
            self.inbox.put((name, data))
        else:
            self.inbox.put(("response", dict(ticket=ticket, result=data)))

    def request(self, name, path, body=None, method=None, *, ticket=None):
        """Queue a named HTTP operation bound to the current account generation."""
        if name in ("logout", "device"):
            self.generation += 1
        self.put(self.http(name, path, body, method, self.generation, ticket), ticket)

    def cancel_login(self) -> None:
        """Discard device and poll responses still in flight when leaving the login screen."""
        self.generation += 1

    def forget(self, *, clear=True) -> None:
        """Clear local credentials before waiting for a potentially unreachable server."""
        self.generation += 1
        if clear:
            self.credential("clear")
        self.token = ""
        if self.socket_task:
            self.socket_task.cancel()
        self.inbox.put(("logout", {}))

    async def http(self, name, path, body, method, generation, ticket):
        """Retry only startup reads. A new login or logout supersedes delayed responses."""
        delay = RESTORE_DELAY
        while True:
            retry = await self._request_once(name, path, body, method, generation, ticket)
            if not retry or generation != self.generation:
                return
            self.inbox.put(("restoring", retry))
            await asyncio.sleep(delay)
            delay = min(30, 2 * delay)

    async def _request_once(self, name, path, body, method, generation, ticket):
        """Send a request, reconcile authentication changes and post a sanitized result.

        Ignore stale responses after login cancellation or logout. A failed remote logout is
        reported separately because the local session has already been cleared.
        """
        try:
            if generation != self.generation and name not in ("logout", "preview"):
                return
            if name == "restore":
                if self.credential("load") is False:
                    return "Хранилище учётных данных недоступно. Повторяем вход…"
                if not self.token:
                    self.inbox.put(("restoring", ""))
                    return
            headers = {"Authorization": "Bearer " + self.token} if self.token and name != "preview" else {}
            if name == "logout":
                self.forget()
            async with asyncio.timeout(12):
                resp = await self.client.request(
                    method or ("GET" if body is None else "POST"),
                    self.url + path,
                    json=body,
                    headers=headers,
                )
            if name == "logout":
                resp.raise_for_status()
                return
            if (generation != self.generation and name != "preview") or name == "heartbeat":
                return
            if name == "invitations" and not resp.is_success:
                return
            if resp.status_code in (401, 403) and headers:
                # Only 401 invalidates the session. A bot access denial can be temporary.
                self.forget(clear=resp.status_code == 401)
                ticket = None
            elif name == "restore" and (resp.status_code >= 500 or resp.status_code in (408, 429)):
                return "Сервер временно недоступен. Повторяем вход…"
            data = resp.json()
            if not isinstance(data, dict):
                raise ValueError("Invalid response")
            if not resp.is_success:
                msg = data.get("detail")
                self.reply("error", msg if isinstance(msg, str) else "Проверьте введённые данные", ticket)
                return
            if name in ("preview", "ranks") and not isinstance(data.get("rows"), list):
                raise ValueError("Invalid ranking")
            if name == "token" and data.get("token"):
                token = data.pop("token")
                if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
                    raise ValueError("Invalid session")
                self.token = token
                self.credential("save")
            self.reply(name, data, ticket)
            if name != "preview":
                self.fetch_portraits(data)
        except (httpx.HTTPError, ValueError, TimeoutError):
            if name == "restore" and generation == self.generation:
                return "Нет связи с сервером. Повторяем вход…"
            if name in ("heartbeat", "invitations"):
                return
            if name == "logout":
                self.inbox.put(("error", "Выполнен локальный выход. Сервер не подтвердил отзыв сессии."))
            elif generation == self.generation or name == "preview":
                self.reply("error", "Сервер SWAY недоступен. Проверьте адрес и сеть.", ticket)

    def load_portraits(self, rows):
        """Defer downloading the leaderboard's images until its rows are visible."""
        self.loop.call_soon_threadsafe(self.fetch_portraits, {"rows": rows})

    def fetch_portraits(self, data):
        """Fetch public images asynchronously, without delaying profile or lobby updates."""
        for item in [data, *data.get("rows", []), *data.get("members", [])]:
            key = item.get("avatar") if isinstance(item, dict) else None
            if (
                not isinstance(key, str)
                or not re.fullmatch("img-[a-f0-9]{64}", key)
                or key in self.portraits
            ):
                continue
            if len(self.fetches) >= 32:
                break
            if len(self.portraits) >= 96:
                self.portraits.pop(next(iter(self.portraits)))
            self.portraits[key] = True
            task = self.loop.create_task(self._portrait(key))
            self.fetches.add(task)
            task.add_done_callback(self.fetches.discard)

    async def _portrait(self, key):
        try:
            async with (
                self.portrait_slots,
                self.client.stream("GET", self.url + "/avatars/" + key) as response,
            ):
                response.raise_for_status()
                pixels = bytearray()
                async for block in response.aiter_raw(16384):
                    pixels.extend(block)
                    if len(pixels) > PHOTO_BYTES:
                        raise ValueError
            if len(pixels) != PHOTO_BYTES or hashlib.sha256(pixels).hexdigest() != key[4:]:
                raise ValueError
            self.inbox.put(("portrait", dict(key=key, pixels=bytes(pixels))))
        except (ValueError, httpx.HTTPError):
            self.portraits.pop(key, None)

    def open(self, code):
        """Replace the current room listener on the worker loop."""

        def start():
            """Cancel any previous listener before assigning ownership of the new connection."""
            if self.socket_task:
                self.socket_task.cancel()
            self.ws = None
            self.leaving = False
            self.socket_task = asyncio.create_task(self.listen(code))

        self.loop.call_soon_threadsafe(start)

    def disconnect(self):
        """Schedule cancellation of the active socket while keeping HTTP available."""

        def stop():
            if self.socket_task:
                self.socket_task.cancel()
            self.ws = None

        self.loop.call_soon_threadsafe(stop)

    def send(self, data):
        """Schedule one socket message without retaining it for automatic replay."""
        conn = self.ws
        owner = self.socket_task

        async def submit():
            """Never send a queued action on a replacement connection."""
            if owner is not self.socket_task:
                return
            if conn is None or self.ws is not conn:
                if data["type"] == "leave" and owner:
                    owner.cancel()
                return
            # The server closes normally after releasing the seat. Don't race
            # its close frame or reconnect to a room we just left.
            if data["type"] == "leave":
                self.leaving = True
            try:
                await conn.send(json.dumps(data))
            except ConnectionClosed:
                # The listener owns reconnection and will publish the new snapshot.
                return

        self.put(submit())

    async def listen(self, code):
        """Authenticate with the first frame and reconnect only after recoverable failures.

        A normal leave or explicit session rejection ends the listener. Only the current
        listener may clear the shared connection reference during teardown.
        """
        uri = self.url.replace("http", "ws", 1) + "/play/" + code
        retry_delay = 0.5
        while True:
            try:
                async with connect(
                    # Pin the handshake host so a redirect cannot move the login to another origin.
                    uri,
                    host=self.host,
                    open_timeout=6,
                    ping_interval=10,
                    ping_timeout=10,
                    close_timeout=2,
                    proxy=None,
                ) as conn:
                    await conn.send(json.dumps(dict(token=self.token, protocol=PROTOCOL)))
                    while True:
                        async with asyncio.timeout(SNAPSHOT_TIMEOUT):
                            msg = await conn.recv()
                        packet = json.loads(msg)
                        if (
                            not isinstance(packet, dict)
                            or packet.get("code") != code
                            or packet.get("type") != "state"
                        ):
                            raise ValueError("Invalid room snapshot")
                        self.ws = conn
                        retry_delay = 0.5
                        self.inbox.put(("state", packet))
                        self.fetch_portraits(packet)
            except ConnectionClosedOK:
                self.inbox.put(("left", {}))
                return
            except ConnectionClosed as e:
                if e.rcvd and e.rcvd.code in (4003, 4004):
                    self.inbox.put(("left", {}))
                    self.inbox.put(("error", "Сессия или комната недоступна"))
                    return
            except (TimeoutError, WebSocketException, OSError, ValueError):
                pass
            finally:
                if self.socket_task == asyncio.current_task():
                    self.ws = None
            if self.leaving:
                self.inbox.put(("left", {}))
                return
            self.inbox.put(("offline", {}))
            await asyncio.sleep(retry_delay)
            retry_delay = 2
