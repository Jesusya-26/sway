"""Check a newly created compose.test.yaml project using disposable profiles."""

import asyncio
import json
import os
import sys

import httpx
from websockets.asyncio.client import connect


async def run(port: int):
    """Verify the isolated Compose service over loopback using fresh test identities.

    Exercise blocked access, both seats of a rated match, result persistence and session
    revocation. This writes test profiles and requires an empty database.
    """
    url = f"http://127.0.0.1:{port}"
    public = url.replace("http", "ws", 1)
    async with httpx.AsyncClient(base_url=url, timeout=8, trust_env=False) as http:
        assert (await http.get("/health")).json()["ok"]

        async def post(path, data, auth=None):
            """Submit JSON to the test service and fail immediately on a non-success status."""
            r = await http.post(path, headers=auth, json=data)
            r.raise_for_status()
            return r.json()

        async def login(uid):
            """Confirm a disposable identity via the bot fixture and return its authorization headers."""
            device = await post("/device", {})
            assert device.pop("link").startswith("https://t.me/SwayIsolatedTest?start=sway_a_")
            await post(
                "/internal/confirm",
                {"payload": "a_" + device["code"], "user_id": uid},
                {"X-Sway-Key": os.environ["SWAY_BOT_SECRET"]},
            )
            r = await http.post("/device/token", json=device)
            if uid == 103:
                assert r.status_code == 403
                return None
            h = {"Authorization": "Bearer " + r.raise_for_status().json()["token"]}
            p = await http.put("/profile", json={"nickname": f"Kage_{uid}", "avatar": "shu"}, headers=h)
            assert p.raise_for_status().json()["rated"] == 0, "Use a fresh test database"
            return h

        await login(103)
        a, b = await login(101), await login(102)
        code = (await post("/rooms", {"side": 0}, a))["code"]
        await post("/rooms/" + code, {}, b)
        route = f"{public}/play/{code}"

        async def wait(ws, check):
            """Read bounded socket updates until the expected state is visible or a timeout occurs."""
            for _ in range(16):
                p = json.loads(await asyncio.wait_for(ws.recv(), 6))
                assert not p.get("error"), p["error"]
                if check(p):
                    return p
            raise TimeoutError("Missing state")

        async def send(ws, **msg):
            """Serialize one test message as a text frame on the selected player's socket."""
            await ws.send(json.dumps(msg))

        async with connect(route, proxy=None) as one, connect(route, proxy=None) as two:
            for ws, h in ((one, a), (two, b)):
                await send(ws, protocol=1, token=h["Authorization"].split()[-1])
                await wait(ws, lambda s: s["code"] == code)
                await send(ws, type="ready", ranked=True)
            await wait(one, lambda s: all(m["ready"] for m in s["members"]))
            await send(one, type="start")
            state = await wait(two, lambda s: "game" in s)
            match = state["match"]
            assert len(state["game"]["cards"]) == 6
            move = {"action": "move", "point": 0, "card": 1}
            await send(one, type="command", revision=0, id="1", match=match, command=move)
            state = await wait(two, lambda s: s["game"]["revision"] == 1)
            assert len(state["game"]["cards"]) == 7
            assert "resist" not in next(c for c in state["game"]["cards"] if c["id"] == 1)
            await send(
                two, type="command", revision=1, id="2", match=match, command={"action": "surrender"}
            )
            state = await wait(one, lambda s: s.get("saved"))
            assert state["receipt"]["delta"] == 4
        for auth, delta in ((a, 4), (b, -4)):
            profile = (await http.get("/profile", headers=auth)).raise_for_status().json()
            assert profile["rating"] == 1000 + delta and profile["rated"] == 1
            assert profile["history"][0]["reason"] == "surrender"
            await post("/logout", {}, auth)
            assert (await http.get("/profile", headers=auth)).status_code == 401
        print(
            "PASS: blocked account, two profiles, lobby, WS movement, hidden fields, result, rating +4/-4, history and logout"
        )


if __name__ == "__main__":
    asyncio.run(run(int(sys.argv[1])))
