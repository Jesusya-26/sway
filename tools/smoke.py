"""Exercise repeated real client renders using SDL's dummy drivers."""

import gc
import os
import sys
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.update(SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy", PYGAME_HIDE_SUPPORT_PROMPT="1")
import pygame as pg

from sway_game.client.application import Application
from sway_game.client.battle import center
from sway_game.content import CARDS


def test_client():
    """Exercise menus, handoff, combat and repeated end-to-end games without an account.

    Capture representative frames in artifacts and compare resident memory after warm-up with
    memory after repeated games.
    """
    out = ROOT / "artifacts"
    out.mkdir(exist_ok=True)
    proc = psutil.Process()

    def memory():
        """Collect unreachable objects and report the process's resident memory in MiB."""
        gc.collect()
        return round(proc.memory_info().rss / 2**20, 2)

    a = Application(restore_session=False)

    def frame(name=None):
        """Advance the client one frame and optionally save the settled scene as a PNG."""
        a.update(1 / 60)
        a.draw(1 / 60)
        if name:
            if a.transition.cover is not None:
                a.draw(0.45)
            pg.image.save(a.ui.surface, str(out / (name + ".png")))

    def click(x, y):
        """Require an active target at the chosen point and send a full left-button click."""
        action = a.ui.action_at((x, y))
        assert action, (a.scene, a.modal, x, y)
        for kind in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
            a.event(pg.event.Event(kind, button=1, pos=(x, y)))
        frame()

    try:
        a.window = pg.display.set_mode((1440, 810), pg.RESIZABLE)
        a.resize()
        frame("home")
        for screen in ("online", "settings", "ranking", "editor", "rules", "catalog", "local"):
            a.go(screen)
            a.until = 0
            frame(screen)
        for key in CARDS:
            a.action(("info", key))
            frame()
        a.action(("info", "akito"))
        frame("detail")
        a.go("local")
        a.until = 0
        frame()
        click(720, 728)
        a.ui.mouse = (-1, -1)
        frame("board")
        click(*next(r.center for r, act in a.ui.targets if act == ("pick", 1)))
        frame("destinations")
        click(*center(0, 0))
        assert a.game["players"][0]["base"] == 5
        a.playback.clear()
        click(*center(0, 0))
        frame("point")
        a.action("back")
        a.action(("point", 4))
        frame("horan")
        a.action("back")
        a.action(("confirm", {"action": "end"}))
        a.action("submit")
        assert a.handoff
        frame()
        a.action("reveal")
        assert a.game["side"] == 1
        frame("iva")
        cold = memory()
        print("first match MiB", cold)

        captured = []

        def run(capture=False):
            """Play the reference bridge encounter and return match initialization time in seconds."""
            begin = time.perf_counter()
            a.start_local(0)
            start = time.perf_counter() - begin
            a.opts["animation"] = False
            for i in range(2):
                c = next(
                    x for x in a.game["cards"] if x["owner"] == i and x["key"] == ("pashke", "teeru")[i]
                )
                for cmd in ({"action": "move", "card": c["id"], "point": i * 6}, {"action": "end"}):
                    a.confirm = cmd
                    a.submit()
                    a.action("reveal")
                    frame()
            for uid in (2, 12):
                a.confirm = {"action": "move", "card": uid, "point": 3}
                a.submit()
                frame()
                if uid == 2:
                    a.confirm = {"action": "end"}
                    a.submit()
                    a.action("reveal")
            a.opts["animation"] = True
            a.confirm = {"action": "attack", "card": 12, "target": 2}
            a.submit()
            assert a.engine.state.cards[2].hp == 8
            a.action(("point", 3))
            frame()
            if capture:
                a.draw(1.0)
                frame("attack")
                a.playback.clear()
                frame("duel")
            a.draw(1.0)
            a.playback.clear()
            if capture:
                a.confirm = {"action": "surrender"}
                a.submit()
                frame()
                frame("result")
                assert a.game["reason"] == "surrender"
                return start
            a.opts["animation"] = False
            a.confirm = {"action": "end"}
            a.submit()
            a.action("reveal")
            for uid, dest in [(1, 1), (1, 4), (3, 2), (3, 5)]:
                a.confirm = {"action": "move", "card": uid, "point": dest}
                a.submit()
                frame()
            if not captured:
                captured.append(True)
                a.go("board")
                frame("front")
            for _ in range(60):
                a.confirm = {"action": "end"}
                a.submit()
                if a.handoff:
                    a.action("reveal")
                frame()
                if a.game["reason"]:
                    break
            assert a.game["reason"] == "points" and a.game["winner"] == 0 and a.game["round"] == 22
            a.opts["animation"] = True
            return start

        run(True)
        run()
        warm = memory()
        starts = [run() for _ in range(20)]
        final = memory()
        print(
            "warm, final, delta MiB", warm, final, round(final - warm, 2), "max init seconds", max(starts)
        )
        assert final - warm < 15
        a.start_local(0)
        t = time.perf_counter()
        for _ in range(120):
            frame()
        print("render fps uncapped", round(120 / (time.perf_counter() - t), 1))
    finally:
        a.close()


if __name__ == "__main__":
    test_client()
