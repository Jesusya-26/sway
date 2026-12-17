"""Play a scored match and a rematch through two independent desktop processes."""

import json
import multiprocessing
import os
import socket
import time
from statistics import median
from threading import Thread

import pytest
import uvicorn
from fastapi import WebSocketDisconnect

from sway_game.core.engine import GameEngine
from sway_game.core.models import Command
from sway_game.protocol import view


def _unreliable_link(api, errors):
    """Lose one accepted move's reply and stall the attack on the way to the room."""
    import asyncio

    dropped = False

    async def link(scope, receive, send):
        if scope["type"] != "websocket":
            return await api(scope, receive, send)

        async def upstream():
            frame = await receive()
            if frame.get("text"):
                command = json.loads(frame["text"]).get("command", {})
                if command.get("action") == "attack":
                    await asyncio.sleep(1.9)
            return frame

        async def downstream(frame):
            nonlocal dropped
            if frame.get("text"):
                game = json.loads(frame["text"]).get("game", {})
                if not dropped and game.get("side") == 0 and game["revision"] == 1:
                    dropped = True
                    await send({"type": "websocket.close", "code": 1011})
                    raise WebSocketDisconnect(1011)
            await send(frame)

        try:
            await api(scope, upstream, downstream)
        except Exception as exc:
            errors.append(exc)
            raise

    return link


def _player(side, url, token, barrier, codes, report, directory):
    os.environ.update(SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy", APPDATA=str(directory))
    import pygame as pg

    from sway_game.client.application import Application
    from sway_game.client.network import Network

    app = Application(restore_session=False)
    app.opts["animation"] = False
    app.net = Network(url)
    app.net.token = token
    app.net.credential = lambda _: None
    app.net.request("refresh", "/profile")
    timings = []
    frames = {}
    updated = 0.0

    def frame():
        nonlocal updated
        dt = app.clock.tick(60) / 1000
        app.update(dt)
        updated = time.perf_counter()
        for event in pg.event.get():
            app.event(event)
        app.draw(dt)
        pg.display.flip()
        if app.loader is None:
            app.preload_menu()

    def wait(condition):
        until = time.monotonic() + 15
        while True:
            frame()
            if condition():
                return
            assert time.monotonic() < until, (
                side,
                app.scene,
                app.modal,
                app.message,
                app.network_status(),
                app.game.get("revision"),
            )

    def screenshot(name):
        # PNG encoding and disk writes can take longer than the animation itself.
        frames[name] = app.ui.surface.copy()

    def click(*actions):
        for action in actions:
            frame()
            pos = next(
                (
                    r.center
                    for r, act in app.ui.targets
                    if act == action and app.ui.action_at(r.center) == action
                ),
                None,
            )
            assert pos, (side, action, app.scene, app.modal, app.message, app.ui.targets)
            x, y = app.ui.pos(*pos)
            started = time.perf_counter()
            for event in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
                app.event(pg.event.Event(event, button=1, pos=(x + app.ui.dest.x, y + app.ui.dest.y)))
        return started

    def execute(cmd):
        if cmd.action == "move":
            return click(("pick", cmd.card), ("place", cmd.point))
        if cmd.action == "attack":
            return click(("point", 3), ("select", 12), ("option", "attack"), ("target", 2), "submit")
        if cmd.action == "surrender":
            click("pause")
        return click(("confirm", {"action": cmd.action}), "submit")

    def compare(state):
        expected = view(state, side)
        observed = app.game.copy()
        remaining = observed.pop("remaining")
        assert 0 < remaining <= expected.pop("remaining"), (remaining, state.remaining)
        assert observed == expected
        assert not app.handoff and not app.waiting and app.engine is None

    try:
        wait(lambda: app.profile)
        click("online")
        wait(lambda: not app.loading)
        if side == 0:
            click(("create", 0))
            wait(lambda: app.room.get("members"))
            codes.put(app.room["code"])
        else:
            app.entry.set_text(codes.get(timeout=20))
            click("join_code")
        wait(
            lambda: len(app.room.get("members", [])) == 2 and all(m["online"] for m in app.room["members"])
        )
        click(("ready", True))
        wait(lambda: all(m["ready"] for m in app.room["members"]) and not app.lobby_action)
        barrier.wait()
        if side == 0:
            click("start")
        wait(lambda: app.scene == "board")
        match = app.room["match"]
        reference = GameEngine()
        compare(reference.state)
        moves = [
            Command("move", 2, point=0),
            Command("end"),
            Command("move", 12, point=6),
            Command("end"),
            Command("move", 2, point=3),
            Command("end"),
            Command("move", 12, point=3),
            Command("attack", 12, 2),
            Command("end"),
            Command("move", 1, point=1),
            Command("move", 1, point=4),
            Command("move", 3, point=2),
            Command("move", 3, point=5),
            Command("council"),
        ]
        for step, cmd in enumerate(moves + [Command("end")] * 60):
            actor = reference.state.active
            reference.submit(actor, cmd)
            app.opts["animation"] = cmd.action == "attack"
            barrier.wait()
            if side == actor:
                sent = execute(cmd)
                assert app.waiting
            if step == 0:
                wait(lambda: app.offline if side == 0 else app.room.get("paused"))
                assert not app.ui.targets
                screenshot("disconnect")
            if cmd.action == "attack" and side == actor:
                wait(lambda sent=sent: app.waiting and time.perf_counter() - sent >= 1.55)
                assert app.network_status() and not app.ui.targets
                screenshot("delay")
            wait(
                lambda: (
                    not app.offline
                    and not app.room.get("paused")
                    and app.game["revision"] == reference.state.revision
                )
            )
            if side == actor:
                elapsed = 1000 * (time.perf_counter() - sent)
                if step == 0 or cmd.action == "attack":
                    print(f"{cmd.action} with network fault: {elapsed:.0f} ms", flush=True)
                else:
                    timings.append((elapsed, 1000 * (updated - sent), step + 1, cmd.action))
            assert app.room["match"] == match
            compare(reference.state)
            if cmd.action == "attack":
                assert app.playback.queue
                wait(lambda: app.playback.age > 0.6)
                screenshot("battle")
                wait(lambda: not app.playback.queue)
                if app.scene == "point":
                    click("back")
            if reference.state.reason:
                break
        wait(lambda: app.scene == "result" and app.room.get("saved"))
        assert (app.game["round"], app.game["reason"], app.game["winner"]) == (22, "points", 0)
        assert app.room["receipt"]["delta"] == (16 if side == 0 else -16)
        wait(lambda: app.result_age >= 1)
        screenshot("result")
        barrier.wait()
        click("rematch")
        wait(lambda: app.scene == "board" and app.room["match"] != match)
        compare(GameEngine(first=1).state)
        barrier.wait()
        if side == 1:
            execute(Command("move", 12, point=6))
        wait(lambda: app.game["revision"] == 1)
        barrier.wait()
        if side == 0:
            execute(Command("surrender"))
        wait(lambda: app.scene == "result" and app.room["saved"])
        assert app.game["winner"] == 1 and app.game["reason"] == "surrender"
        wait(lambda: app.profile["statistics"].get("games") == 2)
        barrier.wait()
        click("leave", "profile", "history")
        wait(lambda: app.scene == "history" and app.net.socket_task.done())
        assert [row["reason"] for row in app.profile["history"]] == ["surrender", "points"]
        assert app.profile["statistics"]["wins"] == app.profile["statistics"]["losses"] == 1
        screenshot("history")
        report.put((side, step + 1, timings))
        for name, surface in frames.items():
            pg.image.save(surface, str(directory / f"{name}-{side}.png"))
    except BaseException:
        barrier.abort()
        raise
    finally:
        app.close()


@pytest.mark.skipif(not os.getenv("SWAY_TEST_DSN"), reason="requires disposable PostgreSQL")
def test_network_match(tmp_path, monkeypatch):
    """Check each seat's full view after every UI command, recovery, scoring and rematch."""
    import bot_fixture

    from sway_game.server.application import create_app
    from sway_game.server.auth import BotAuth
    from sway_game.server.database import Store

    store = Store(os.environ["SWAY_TEST_DSN"])
    secret = "x" * 40
    monkeypatch.setenv("SWAY_BOT_SECRET", secret)
    api = create_app(store, BotAuth(secret, "test"))
    api.mount("/bot", bot_fixture.app)
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(2, timeout=25)
    codes, report = context.Queue(), context.Queue()
    players = []
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        monkeypatch.setenv("SHBOT_API", url + "/bot")
        errors = []
        server = uvicorn.Server(
            uvicorn.Config(_unreliable_link(api, errors), log_level="error", ws="websockets-sansio")
        )
        host = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        host.start()
        try:
            until = time.monotonic() + 15
            while not server.started:
                assert host.is_alive() and time.monotonic() < until
                time.sleep(0.05)
            for side in (0, 1):
                uid = 101 + side
                token = store.issue(uid)
                store.edit(uid, f"Player_{uid}", ("pashke", "teeru")[side])
                player = context.Process(
                    target=_player, args=(side, url, token, barrier, codes, report, tmp_path)
                )
                player.start()
                players.append(player)
            for player in players:
                player.join(120)
                assert player.exitcode == 0
            for _ in players:
                side, steps, samples = report.get(timeout=5)
                times = [elapsed for elapsed, *_ in samples]
                peak, applied, number, action = max(samples)
                print(
                    f"Seat {side}: {steps} commands checked, {len(times)} normal commands, "
                    f"median {median(times):.1f} ms, max {peak:.1f} ms "
                    f"(#{number} {action}, {applied:.1f} to update + {peak - applied:.1f} to display)"
                )
            print("Frames", tmp_path)
            assert not errors
        finally:
            for player in players:
                if player.is_alive():
                    player.terminate()
                    player.join(5)
            server.should_exit = True
            host.join(10)
