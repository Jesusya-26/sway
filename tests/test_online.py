"""Check authentication, room permissions and result transactions against disposable PostgreSQL."""

import base64
import hashlib
import os
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from sway_game import PHOTO_BYTES
from sway_game.core.engine import GameEngine
from sway_game.core.models import Command
from sway_game.protocol import view
from sway_game.server.application import create_app
from sway_game.server.auth import BotAuth
from sway_game.server.database import Store

pytestmark = pytest.mark.skipif(not os.getenv("SWAY_TEST_DSN"), reason="requires disposable PostgreSQL")


@pytest.fixture
def store():
    """Open the isolated database selected by the integration runner and initialize its schema."""
    db = Store(os.environ["SWAY_TEST_DSN"])
    db.init()
    return db


def test_uploaded_avatar(store):
    """Keep uploaded pixels across renames and release them when a card is selected."""
    auth = BotAuth("a" * 40, "test")
    auth.verify = AsyncMock()
    token = store.issue(90211)
    with TestClient(create_app(store, auth)) as http:
        http.headers["Authorization"] = "Bearer " + token
        pixels = b"\x80" * PHOTO_BYTES
        data = dict(nickname="TestPhoto", avatar="upload", bio="Коноха", photo="AAAA")
        assert http.put("/profile", json=data).status_code == 422
        data["photo"] = base64.b64encode(pixels).decode()
        p = http.put("/profile", json=data).json()
        key = "img-" + hashlib.sha256(pixels).hexdigest()
        assert p["avatar"] == key and p["bio"] == "Коноха" and "photo" not in p
        assert http.get("/avatars/" + key).content == pixels
        assert http.put("/profile", json=dict(nickname="TestRename", avatar=key)).json()["bio"] == "Коноха"
        assert http.get("/avatars/" + key).content == pixels
        assert http.put("/profile", json=dict(nickname="TestRename", avatar="hymn")).is_success
        assert http.get("/avatars/" + key).status_code == 404
        assert http.put("/profile", json=dict(nickname="TestRename", avatar=key)).status_code == 422


def test_transaction_and_ranking(store):
    """Verify idempotent writes, opposite rating deltas, rank eligibility and history filters."""
    ids = [10001, 10002]
    for i in ids:
        store.issue(i)
        store.edit(i, f"Игрок{i}", "shu")
    game = GameEngine()
    game.submit(0, Command("council"))
    game.submit(0, Command("move", 1, point=1))
    game.submit(1, Command("surrender"))

    def save(ranked=True):
        """Persist the match twice with one ID and compare the returned rating receipts."""
        mid = str(uuid4())
        receipt = store.finish(mid, ids, ranked, game.state, 110)
        assert store.finish(mid, ids, ranked, game.state, 110) == receipt
        return receipt

    assert save(False) == {}
    assert save()[ids[0]]["delta"] == 4
    for _ in range(3):
        save()
    assert not store.ranks()
    assert sum(x["delta"] for x in save().values()) == 0
    assert store.ranks("игрок10001")[0]["position"] == 1
    assert store.player(ids[1])["position"] == 2
    game.state.reason = "abandoned"
    game.state.winner = None
    assert save() == {}
    store.edit(ids[0], "Каге", "akemi")
    p = store.profile(ids[0], "ranked")
    full = store.profile(ids[0])
    for mode in ("ranked", "friendly"):
        separate = store.profile(ids[0], mode)
        assert full["modes"][mode] == {k: separate[k] for k in ("statistics", "villages", "history")}
    assert "modes" not in p and "modes" not in store.profile(ids[0], offset=20)
    assert len(p["history"]) == p["rated"] == p["statistics"]["record"] == 5
    assert p["villages"][0]["wins"] == p["statistics"]["councils"] == 5
    assert store.profile(ids[0], "friendly")["statistics"]["games"] == 1
    assert store.profile(ids[1])["statistics"]["losses"] == 6
    assert store.profile(ids[1])["history"][0]["rival"] == "Каге"
    with store.connection() as conn:
        pair = conn.execute("SELECT * FROM rating_pair_review WHERE first_id=10001").fetchone()
        assert pair["games"] == pair["early_surrenders"] == 5 and pair["net_first"] > 0


def wait(ws, predicate):
    """Read bounded snapshot updates until the supplied game-state condition holds."""
    for _ in range(10):
        packet = ws.receive_json()
        if predicate(packet):
            return packet
    raise AssertionError(packet.get("error"))


def test_api_and_two_players(store):
    """Follow two device logins through invitation, play, reconnect, rating and rematch."""
    auth = BotAuth("a" * 40, "test")
    auth.verify = AsyncMock()
    api = create_app(store, auth)
    key = {"X-Sway-Key": auth.secret}
    with TestClient(api) as http:
        assert http.get("/health").json()["ok"]

        def login(uid):
            """Complete the one-time bot confirmation and return a named player's bearer headers."""
            device = http.post("/device").json()
            payload = device.pop("link").split("start=sway_")[1]
            assert http.post("/device/token", json=device).json() == {"pending": True}
            event = {"payload": payload, "user_id": uid}
            assert http.post("/internal/confirm", json=event).status_code == 403
            assert http.post("/internal/confirm", json=event, headers=key).is_success
            assert http.post("/internal/confirm", json=event, headers=key).status_code == 410
            token = http.post("/device/token", json=device).json()["token"]
            assert http.post("/device/token", json=device).status_code == 410
            h = {"Authorization": "Bearer " + token}
            assert http.put(
                "/profile", json={"nickname": "Shinobi" + str(uid), "avatar": "shu"}, headers=h
            ).is_success
            return h

        a, b = login(70), login(80)
        assert (
            http.put("/profile", json={"nickname": "shinobi70", "avatar": "teeru"}, headers=b).status_code
            == 409
        )
        code = http.post("/rooms", json={"side": 0}, headers=a).json()["code"]

        def hello(ws, h):
            """Authenticate a play socket and read its first seat-specific snapshot."""
            ws.send_json({"protocol": 1, "token": h["Authorization"].split()[1]})
            return ws.receive_json()

        url = "/play/" + code
        with http.websocket_connect(url) as x:
            payload = hello(x, a)["invite"].split("start=sway_")[1]
            assert http.post(
                "/internal/confirm", json={"payload": payload, "user_id": 80}, headers=key
            ).is_success
            assert http.get("/rooms", headers=b).json()["invited"] == code
            assert http.post("/rooms/" + code, headers=b).is_success
            with http.websocket_connect(url) as y:
                hello(y, b)
                for w in (x, y):
                    w.send_json({"type": "ready", "ranked": True})
                wait(x, lambda p: all(m["ready"] for m in p["members"]) and len(p["members"]) == 2)
                x.send_json({"type": "start"})
                match = wait(x, lambda p: "game" in p)["match"]

                def action(n, **cmd):
                    """Bind an intent to the current match and the expected step's revision."""
                    return {"type": "command", "id": str(n), "match": match, "revision": n, "command": cmd}

                local = GameEngine()
                for n, c in enumerate(
                    [
                        Command("move", 2, point=0),
                        Command("end"),
                        Command("move", 12, point=6),
                        Command("end"),
                        Command("move", 2, point=3),
                        Command("end"),
                        Command("move", 12, point=3),
                        Command("attack", 12, 2),
                    ]
                ):
                    side = local.state.active
                    ws = (x, y)[side]
                    ws.send_json(action(n, **vars(c)))
                    if n == 0:
                        ws.send_json(action(n, **vars(c)))
                    local.submit(side, c)
                    for i, w in enumerate((x, y)):
                        received = wait(w, lambda p, rev=n + 1: p.get("game", {}).get("revision") == rev)[
                            "game"
                        ]
                        expected = view(local.state, i)
                        assert 0 < received.pop("remaining") <= expected.pop("remaining")
                        assert received == expected
            wait(x, lambda p: p["paused"])
            with http.websocket_connect(url) as y:
                assert hello(y, b)["game"]["revision"] == 8
                y.send_json(action(8, action="surrender"))
                res = wait(x, lambda p: p.get("saved"))
                assert res["receipt"]["delta"] == 4
                for ws in (x, y):
                    ws.send_json({"type": "ready", "ranked": True})
                assert wait(y, lambda p: p["match"] != match)["game"]["first"] == 1
        assert http.get("/profile", headers=a).json()["statistics"]["wins"] == 1
        assert http.post("/logout", headers=a).is_success
        assert http.get("/profile", headers=a).status_code == 401
        auth.verify.side_effect = HTTPException(403)
        assert http.get("/profile", headers=b).status_code == 403


@pytest.fixture
def lobby(store):
    """Provide one occupied seat backed by a real session and a disposable database."""
    auth = BotAuth("b" * 40, "test")
    auth.verify = AsyncMock()
    token = store.issue(90210)
    store.edit(90210, "GameHost", "shu")
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(create_app(store, auth)) as client:
        code = client.post("/rooms", headers=headers, json={"side": 0}).json()["code"]
        yield client, headers, "/play/" + code, {"token": token, "protocol": 1}


def test_logout_ends_live_socket(lobby):
    """A revoked session must not receive another response on its existing connection."""
    client, headers, path, hello = lobby
    with client.websocket_connect(path) as ws:
        ws.send_json(hello)
        assert ws.receive_json()["host"]
        assert client.post("/logout", headers=headers).is_success
        ws.send_json({"type": "sync"})
        event = ws.receive()
        assert event["type"] == "websocket.close" and event["code"] == 4003


def test_bad_frames_release_seat(lobby):
    """Invalid frames close the socket without leaving a phantom online player."""
    client, _, path, hello = lobby
    for frame in (b"{}", "{", "[]", " " * 8193):
        with client.websocket_connect(path) as ws:
            ws.send_json(hello)
            assert ws.receive_json()["host"]
            if isinstance(frame, bytes):
                ws.send_bytes(frame)
            else:
                ws.send_text(frame)
            assert ws.receive()["type"] == "websocket.close"
        assert not next(iter(client.app.state.rooms.values())).queues


def test_strict_seats_and_protocol(lobby):
    """Do not accept JSON booleans as side numbers or protocol versions."""
    client, headers, path, hello = lobby
    assert client.post("/rooms", headers=headers, json={"side": True}).status_code == 422
    with client.websocket_connect(path) as ws:
        ws.send_json({**hello, "protocol": True})
        assert ws.receive()["type"] == "websocket.close"


def test_duplicate_connection_owns_seat(lobby):
    """Closing a replaced socket must not remove the replacement's membership."""
    client, _, path, hello = lobby
    with client.websocket_connect(path) as old:
        old.send_json(hello)
        assert old.receive_json()["host"]
        with client.websocket_connect(path) as current:
            current.send_json(hello)
            assert current.receive_json()["host"]
            assert old.receive()["type"] == "websocket.close"
            current.send_json({"type": "ready", "ranked": True})
            assert wait(current, lambda p: p["members"][0]["ready"])["members"][0]["online"]


def test_only_final_results_are_persisted(store):
    """Reject an unfinished engine state before it can count as a rated draw."""
    ids = [9201, 9202]
    for uid in ids:
        store.issue(uid)
    with pytest.raises(ValueError):
        store.finish(str(uuid4()), ids, True, GameEngine().state, 0)
    assert store.player(ids[0])["rated"] == 0


def test_reused_match_id_cannot_cross_seats(store):
    """A retry with different seats must never return another pair's rating receipts."""
    ids = [9203, 9204, 9205]
    for uid in ids:
        store.issue(uid)
    game = GameEngine()
    game.submit(1, Command("surrender"))
    match = str(uuid4())
    store.finish(match, ids[:2], True, game.state, 10)
    with pytest.raises(ValueError):
        store.finish(match, ids[1:], True, game.state, 10)
    assert store.player(ids[2])["rated"] == 0


def test_socket_requires_membership(lobby, store):
    """Signing in to a different account does not grant access to an occupied seat."""
    client, _, path, hello = lobby
    with client.websocket_connect(path) as ws:
        ws.send_json({**hello, "token": store.issue(9206)})
        assert ws.receive()["code"] == 4004


def test_live_logout_is_scoped_to_one_token(lobby, store):
    """Revoking a second session must leave the current socket connected."""
    client, _, path, hello = lobby
    second = store.issue(90210)
    with client.websocket_connect(path) as ws:
        ws.send_json(hello)
        assert ws.receive_json()["host"]
        assert client.post("/logout", headers={"Authorization": "Bearer " + second}).is_success
        ws.send_json({"type": "sync"})
        assert ws.receive_json()["host"]
