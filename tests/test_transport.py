"""Exercise the actual desktop transport against Uvicorn over loopback."""

import asyncio
import os
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import AsyncMock

import pytest
import uvicorn

from sway_game.server.application import create_app
from sway_game.server.auth import BotAuth
from sway_game.server.database import Store


def test_keep_alive(monkeypatch):
    """Repeated profile and account checks should each reuse their first TCP connection."""
    from sway_game.client.network import Network

    peers = []

    class Handler(BaseHTTPRequestHandler):
        """Serve both sides of the status check on one loopback port."""

        protocol_version = "HTTP/1.1"

        def do_GET(self):
            """Record the peer port and return a JSON object over a persistent connection."""
            peers.append(self.client_address)
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            body = b'{"active":true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_POST = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        Thread(target=http.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{http.server_port}"
        monkeypatch.setenv("SHBOT_API", url)
        n = Network(url)
        try:
            for _ in range(2):
                n.request("profile", "/profile")
                assert n.inbox.get(timeout=8) == ("profile", {"active": True})
            assert peers[0] == peers[1]
            auth = BotAuth("a" * 40, "bot")

            async def check():
                for uid in (1, 2):
                    await auth.verify(uid)
                await auth.close()

            asyncio.run(check())
            assert peers[2] == peers[3]
        finally:
            n.close()
            http.shutdown()


def test_silent_socket_reconnects(monkeypatch):
    """A socket that still answers pings but stops sending snapshots must be replaced."""
    from fastapi import FastAPI, WebSocket

    from sway_game.client import network

    monkeypatch.setattr(network, "SNAPSHOT_TIMEOUT", 0.3, raising=False)
    api = FastAPI()
    attempts = []

    @api.websocket("/play/ABC123")
    async def play(ws: WebSocket):
        await ws.accept()
        attempts.append(await ws.receive_json())
        if len(attempts) > 1:
            await ws.send_json({"type": "state", "code": "ABC123", "members": [], "match": ""})
        await ws.receive()

    server = uvicorn.Server(uvicorn.Config(api, log_level="error", ws="websockets-sansio"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        host.start()
        n = network.Network(f"http://127.0.0.1:{sock.getsockname()[1]}")
        try:
            end = time.monotonic() + 8
            while not server.started:
                assert time.monotonic() < end
                time.sleep(0.02)
            n.open("ABC123")
            assert n.inbox.get(timeout=5)[0] == "offline"
            assert n.inbox.get(timeout=6)[0] == "state"
            assert len(attempts) == 2
        finally:
            n.close()
            server.should_exit = True
            host.join(10)


@pytest.mark.skipif(not os.getenv("SWAY_TEST_DSN"), reason="requires disposable PostgreSQL")
def test_desktop_transport():
    """Run two actual desktop workers through a friendly loopback game and history lookup."""
    from sway_game.client.network import Network

    auth = BotAuth("a" * 40, "test")
    auth.verify = AsyncMock()
    app = create_app(Store(os.environ["SWAY_TEST_DSN"]), auth)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", ws="websockets-sansio"))

    def get(n, kind, ready=lambda p: True):
        """Read a bounded number of worker events until the named result satisfies the predicate."""
        for _ in range(25):
            k, d = n.inbox.get(timeout=8)
            assert k != "error" and (k != "offline" or kind == "offline"), str(d)
            if k == kind and ready(d):
                return d
        raise AssertionError(kind)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        host = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        host.start()
        players = []
        try:
            until = time.monotonic() + 10
            while not server.started:
                assert time.monotonic() < until and host.is_alive()
                time.sleep(0.05)
            for i in [31, 32]:
                n = Network(f"http://127.0.0.1:{port}")
                n.credential = lambda _: None
                players.append(n)
                n.request("device", "/device", {})
                device = get(n, "device")
                auth.pending[device["code"]].user = i
                n.request("token", "/device/token", device)
                get(n, "token")
                n.request("profile", "/profile", {"nickname": f"Kage_{i}", "avatar": "teeru"}, "PUT")
                assert get(n, "profile")["rating"] == 1000
            a, b = players
            a.request("room", "/rooms", {"side": 1})
            code = get(a, "room")["code"]
            b.request("room", "/rooms/" + code, {})
            get(b, "room")
            for n in players:
                n.open(code)
                get(n, "state")
                n.send({"type": "ready", "ranked": False})
            get(a, "state", lambda p: all(m["ready"] is False for m in p["members"]))
            a.send({"type": "start"})
            packet = get(b, "state", lambda p: "game" in p)
            assert packet["game"]["active"] == 1 and packet["game"]["side"] == 0
            a.send(
                dict(
                    type="command",
                    match=packet["match"],
                    id="move",
                    revision=0,
                    command=dict(action="move", card=12, point=6),
                )
            )
            for player in players:
                get(player, "state", lambda p: p.get("game", {}).get("revision") == 1)
            asyncio.run_coroutine_threadsafe(a.ws.close(code=1011), a.loop).result(timeout=5)
            get(b, "state", lambda p: p.get("paused"))
            get(a, "offline")
            resumed = get(a, "state")
            assert resumed["match"] == packet["match"] and resumed["game"]["revision"] == 1
            assert next(c for c in resumed["game"]["cards"] if c["id"] == 12)["point"] == 6
            get(b, "state", lambda p: not p["paused"])
            a.send(
                dict(
                    type="command",
                    match=packet["match"],
                    id="test",
                    revision=1,
                    command=dict(action="surrender"),
                )
            )
            result = get(b, "state", lambda p: p.get("saved"))
            assert result["game"]["winner"] == 0 and result["receipt"] is None
            b.request("profile", "/profile?mode=friendly")
            assert get(b, "profile")["statistics"]["wins"] == 1
            a.send({"type": "leave"})
            get(b, "state", lambda p: len(p["members"]) == 1)
            get(a, "left")
            a.request("lookup", "/rooms", ticket=77)
            assert get(a, "response") == {"ticket": 77, "result": {"active": None, "invited": None}}
        finally:
            for n in players:
                n.close()
            server.should_exit = True
            host.join(10)


@pytest.mark.parametrize(
    "address",
    [
        "https://host:0",
        "https://host\\folder",
        "https://host\n/path",
        "http://remote.test",
        "https://name@host",
    ],
)
def test_reject_ambiguous_endpoint(address):
    """Reject ambiguous addresses before starting a worker or accessing the keyring."""
    from sway_game.client.network import Network

    with pytest.raises(ValueError):
        transport = Network(address)
        transport.close()


def test_offline_logout_forgets_session(monkeypatch):
    """A failed remote revocation must still clear the local session and notify the UI."""
    from sway_game.client.network import Network

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        net = Network(f"http://127.0.0.1:{sock.getsockname()[1]}")
        try:
            net.token = "local-session"
            monkeypatch.setattr(net, "credential", lambda _: None)
            net.request("logout", "/logout", {})
            assert net.inbox.get(timeout=12)[0] == "logout"
            assert not net.token
            assert net.inbox.get(timeout=12)[0] == "error"
        finally:
            net.close()
