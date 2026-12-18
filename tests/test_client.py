"""Exercise the opponent's UI using the same serialized view as the server."""

from sway_game.core.engine import GameEngine
from sway_game.core.models import Command
from sway_game.protocol import view


def test_editable_chapters(tmp_path):
    """Display edited titles and paragraph breaks without changes to the scene."""
    from sway_game import content

    path = tmp_path / "rules.json"
    path.write_text('{"Глава": ["Первый абзац", "Второй абзац"]}', "utf8")
    assert content.load_rules(path) == [("Глава", "Первый абзац\n\nВторой абзац")]


def test_spectator_and_handoff(monkeypatch, tmp_path):
    """Verify spectator controls, interrupted target selection and timer behavior during handoff."""
    for k in ("SDL_VIDEODRIVER", "SDL_AUDIODRIVER"):
        monkeypatch.setenv(k, "dummy")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from sway_game.client.application import Application

    app = Application(restore_session=False)
    try:
        g = GameEngine(1)
        s = g.state
        s.cards[2].point = s.cards[12].point = 3
        s.cards[2].pace = s.cards[12].pace = 2
        app.await_room = True
        app.opts["animation"] = True

        def sync():
            """Deliver a fresh server-style view for seat zero and render one frame."""
            app.packet({"game": view(s, 0), "match": "test", "members": [], "paused": []})
            app.draw(0.016)

        sync()
        app.action(("point", 3))
        app.draw(0.016)
        assert not app.ui.action_at((1102, 489))
        assert app.ui.action_at((338, 489)) == ("select", 2)
        app.action(("select", 2))
        app.draw(0.016)
        assert {cmd for _, cmd in app.ui.targets} == {("option", "info"), ("option", "cancel")}
        app.action(("option", "info"))
        g.submit(1, Command("attack", 12, 2))
        sync()
        assert app.scene == "details" and app.info_key == "pashke"
        assert app.ui.action_at((1032, 720)) == "expand"
        app.action("expand")
        for dt in [0.25, 0.2, 0.3, 0.5, 0.5, 0.7, 0.7]:
            app.draw(dt)
        assert not app.playback.queue and app.scene == "details"
        app.action("back")
        assert app.scene == "point"
        g.submit(1, Command("council"))
        sync()
        assert app.playback.queue
        g.submit(1, Command("end"))
        sync()
        assert not app.playback.queue and app.scene == "board"
        assert app.game["remaining"] == 120 and app.game["active"] == 0
        app.action(("point", 3))
        app.action(("select", 2))
        app.action(("option", "attack"))
        app.draw(0.016)
        assert app.ui.action_at((1102, 489)) == ("target", 12)
        app.action(("target", 12))
        assert app.modal == "confirm"
        g.tick(120)
        sync()
        assert not app.pending and not app.modal
        app.leave()
        app.timed = True
        app.start_local(0)
        app.confirm = {"action": "end"}
        app.submit()
        app.draw(0.016)
        assert app.handoff and [c for _, c in app.ui.targets] == ["reveal"]
        app.last_tick -= 121
        app.update(0.016)
        assert app.engine.state.players[1].missed == 1
    finally:
        app.close()


def test_map_actions_and_resizing(monkeypatch, tmp_path):
    """Go through actual mouse down/motion/up at a letterboxed window size."""
    for k in ("SDL_VIDEODRIVER", "SDL_AUDIODRIVER"):
        monkeypatch.setenv(k, "dummy")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import pygame as pg

    from sway_game.client.application import Application
    from sway_game.client.battle import center
    from sway_game.client.resources import CELLS
    from sway_game.content import CARDS

    a = Application(restore_session=False)
    assert set(CARDS).issubset(CELLS)

    def draw():
        """Rebuild the input targets after the previous mouse event or scene change."""
        a.draw(0.016)

    def send(kind, p, button=1):
        """Map a logical point into the resized window and deliver a real Pygame mouse event."""
        x, y = a.ui.pos(*p)
        pos = (x + a.ui.dest.left, y + a.ui.dest.top)
        a.event(pg.event.Event(kind, button=button, pos=pos))

    def click(p, button=1):
        """Complete a press and release before rebuilding the scene's controls."""
        send(pg.MOUSEBUTTONDOWN, p, button)
        send(pg.MOUSEBUTTONUP, p, button)
        draw()

    def drag(p, q):
        """Cross the drag threshold and verify that releasing the mouse clears the gesture."""
        send(pg.MOUSEBUTTONDOWN, p)
        send(pg.MOUSEMOTION, q)
        draw()
        assert a.dragging
        send(pg.MOUSEBUTTONUP, q)
        draw()
        assert not a.moving and not a.dragging

    try:
        a.go("editor")
        a.entry.set_text("Лидер")
        a.window = pg.display.set_mode((1112, 848), pg.RESIZABLE)
        draw()
        assert a.field_text() == "Лидер" and a.ui.dest.top > 0
        assert a.ui.surface.get_size() == a.ui.dest.size
        for side in (0, 1):
            a.start_local(side)
            draw()
            state = a.engine.state
            uid = a.game["cards"][1]["id"]
            start = next(r.center for r, act in a.ui.targets if act == ("pick", uid))
            p = side * 6
            adjacent = 3
            home = center(p, side)
            bridge = center(adjacent, side)
            click(start, 3)
            assert a.scene == "details" and a.info_id == uid
            a.back()
            draw()
            drag(start, bridge)
            assert state.revision == 0
            click(start)
            assert a.moving == uid and not a.modal
            click(home)
            assert a.scene == "board" and state.cards[uid].point == p and state.revision == 1
            click(home)
            assert a.scene == "point"
            a.back()
            for _ in range(2):
                a.confirm = {"action": "end"}
                a.submit()
                a.action("reveal")
            draw()
            x, y = home
            card = x, y + 48
            click(card)
            assert a.moving == uid
            click(card, 3)
            assert not a.moving
            drag(card, bridge)
            assert state.cards[uid].point == adjacent and a.scene == "board"
            click((bridge[0], bridge[1] + 50))
            click(home)
            assert state.cards[uid].point == p
            drag(card, (543, 728))
            assert state.cards[uid].point == -1
            a.leave()
    finally:
        a.close()


def test_centered_reserve_and_bonus(monkeypatch, tmp_path):
    """Exercise both villages' reserve layouts, overflow drawer and bonus purchase confirmation."""
    for key in ("SDL_VIDEODRIVER", "SDL_AUDIODRIVER"):
        monkeypatch.setenv(key, "dummy")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    import pygame as pg

    from sway_game.client.application import Application
    from sway_game.client.battle import area, center
    from sway_game.core.models import BASE, PRICE

    a = Application(restore_session=False)
    a.opts["animation"] = False
    a.timed = True

    def draw():
        """Render the reserve and index the visible portrait targets by instance ID."""
        a.draw(0.016)
        return {action[1]: rect for rect, action in a.ui.targets if action[0] == "pick"}

    def click(action, button=1):
        """Activate a registered control at its center and return the updated reserve targets."""
        region = next(r for r, act in a.ui.targets if act == action)
        assert a.ui.action_at(region.center) == action
        for event in (pg.MOUSEBUTTONDOWN, pg.MOUSEBUTTONUP):
            a.pointer(pg.event.Event(event, button=button), region.center)
        return draw()

    try:
        for side in (0, 1):
            a.start_local(side)
            state = a.engine.state
            home = state.team(side, BASE)
            picks = draw()
            assert list(picks) == [c.id for c in home]
            assert len([act for _, act in a.ui.targets if act[0] == "pick"]) == 6
            assert (
                abs(
                    (min(r.centerx for r in picks.values()) + max(r.centerx for r in picks.values())) / 2
                    - 720
                )
                <= 1
            )
            for r in picks.values():
                assert not any(r.colliderect(area(i, side)) for i in range(9))
            assert not a.ui.action_at((145, 755))
            for _ in range(4):
                state.spawn("clone", side)
            state.players[side].points = PRICE
            state.revision += 1
            a.sync_local()
            assert len(draw()) == 7
            shifted = click(("hand", 1))
            assert list(shifted)[0] == home[1].id
            all_cards = click("reserve")
            assert set(all_cards) == {c.id for c in state.team(side, BASE)}
            assert len(all_cards) == 10 and not a.ui.action_at((1380, 750))
            uid = list(all_cards)[-1]
            click(("pick", uid), 3)
            assert a.info_id == uid and a.scene == "details"
            a.back()
            draw()
            click("reserve")
            visible = click(("pick", uid))
            assert not a.modal and a.moving == uid and uid in visible
            click(("place", side * 6))
            assert state.cards[uid].point == side * 6
            assert a.ui.action_at(center(side * 6, side)) == ("point", side * 6)
            click(("confirm", {"action": "council"}))
            click("submit")
            assert state.extended and state.remaining == 180
            assert not a.ui.action_at((1120, 750))
            click(("confirm", {"action": "buy"}))
            assert a.modal == "confirm" and state.players[side].points == PRICE
            click("submit")
            assert state.players[side].points == 0
            assert not a.ui.action_at((145, 755))
            a.leave()
    finally:
        a.close()


def test_server_move_only_sent_on_drop(monkeypatch, tmp_path):
    """Keep dragging local until release and discard the gesture if the server changes turns."""
    for k in ("SDL_VIDEODRIVER", "SDL_AUDIODRIVER"):
        monkeypatch.setenv(k, "dummy")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from unittest.mock import Mock

    import pygame as pg

    from sway_game.client.application import Application

    a = Application(restore_session=False)
    try:
        a.net = Mock()
        a.await_room = True
        g = GameEngine(0)
        s = g.state
        s.cards[1].point = 0
        s.cards[7].point = 3
        s.players[0].turns = 1
        a.packet({"game": view(s, 0), "match": "network", "members": [], "paused": []})
        a.draw(0.016)

        def send(kind, x, y):
            """Deliver a pointer event through the desktop's physical-coordinate input path."""
            px, py = a.ui.pos(x, y)
            pos = px + a.ui.dest.left, py + a.ui.dest.top
            a.event(pg.event.Event(kind, pos=pos, button=1))

        send(pg.MOUSEBUTTONDOWN, 281, 633)
        send(pg.MOUSEMOTION, 281, 406)
        assert not a.net.send.called
        send(pg.MOUSEBUTTONUP, 281, 406)
        a.net.send.assert_called_once()
        p = a.net.send.call_args.args[0]
        assert p["command"] == dict(action="move", card=1, target=0, point=3)
        assert p["match"] == "network" and p["revision"] == 0 and a.waiting
        assert a.game["cards"][0]["point"] == 0
        g.submit(0, Command("move", 1, point=3))
        a.packet({"game": view(s, 0), "match": "network", "members": [], "paused": []})
        a.draw(0.016)
        assert not a.waiting and a.game["cards"][0]["point"] == 3
        assert a.ui.action_at((281, 356)) == ("point", 3)
        a.pick(7, True)
        assert a.scene == "board"
        send(pg.MOUSEBUTTONDOWN, 281, 456)
        assert a.moving
        g.tick(120)
        a.packet({"game": view(s, 0), "match": "network", "members": [], "paused": []})
        send(pg.MOUSEBUTTONUP, 720, 406)
        assert not a.moving
        a.net.send.assert_called_once()
    finally:
        a.close()
