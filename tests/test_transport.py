"""Exercise the actual desktop transport against Uvicorn over loopback."""

import os
import socket
import time
from threading import Thread
from unittest.mock import AsyncMock

import pytest
import uvicorn

from sway_game.server.application import create_app
from sway_game.server.auth import BotAuth
from sway_game.server.database import Store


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
            assert k not in ("error", "offline"), str(d)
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
                    id="test",
                    revision=0,
                    command=dict(action="surrender"),
                )
            )
            result = get(b, "state", lambda p: p.get("saved"))
            assert result["game"]["winner"] == 0 and result["receipt"] is None
            b.request("profile", "/profile?mode=friendly")
            assert get(b, "profile")["statistics"]["wins"] == 1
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
