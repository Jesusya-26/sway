"""Exercise event-driven animation, sound privacy and catalogue previews with dummy SDL drivers."""

from unittest.mock import Mock

import pytest

from sway_game.content import CARDS
from sway_game.core.engine import GameEngine
from sway_game.core.models import Command
from sway_game.protocol import view


@pytest.fixture
def app(monkeypatch, tmp_path):
    """Provide a fresh desktop client with default options and release SDL after each test."""
    for k in ("SDL_VIDEODRIVER", "SDL_AUDIODRIVER"):
        monkeypatch.setenv(k, "dummy")
    from sway_game.client import resources
    from sway_game.client.application import Application

    monkeypatch.setattr(resources, "HOME", tmp_path)
    a = Application(restore_session=False)
    a.opts.update(resources.DEFAULTS)
    try:
        yield a
    finally:
        a.close()


def test_defaults_and_explicit_reset(app):
    """Check that resetting volume restores all three persisted defaults after explicit muting."""
    from sway_game.client.resources import settings

    keys = ["music", "effects", "voices"]
    assert [settings()[k] for k in keys] == [0.5] * 3
    for k in keys:
        app.action(("set_volume", k, 0))
    assert [settings()[k] for k in keys] == [0] * 3
    app.go("settings")
    app.draw(0.016)
    app.action(app.ui.action_at((1137, 195)))
    assert [settings()[k] for k in keys] == [0.5] * 3


def test_announcements_across_handoff_and_repeated_states(app):
    """Verify lead thresholds and one-shot announcements across seat changes and rematches."""
    from sway_game.client.audio import clip

    for village in ("iva", "konoha"):
        for suffix in ("", "1", "_lead", "_win"):
            assert clip("announcer", village + suffix).get_length() > 0
    assert clip("announcer", "draw").get_length() > 0
    a = app.audio
    a._say = Mock(return_value=True)
    app.start_local(0)
    assert a._say.call_args.args[0] in ("konoha", "konoha1")
    s = app.engine.state
    s.players[0].points = 35
    app.engine.end_turn()
    app.sync_local()
    assert a._say.call_count == 1
    s.players[0].points = 36
    app.engine.end_turn()
    app.sync_local()
    assert a._say.call_args.args[0] == "konoha_lead"
    app.update_game(view(s, 0))
    assert a._say.call_count == 2
    s.players[1].points = 36
    for _ in range(3):
        s.spawn("clone", 1)
    app.update_game(view(s, 0))
    assert a._say.call_count == 2
    s.spawn("clone", 1)
    app.update_game(view(s, 0))
    assert a._say.call_args.args[0] == "iva_lead"
    app.engine.finish(1, "points")
    app.sync_local()
    app.update_game(view(s, 0))
    assert a._say.call_count == 4 and a._say.call_args.args[0] == "iva_win"
    app.action("rematch")
    assert a._say.call_args.args[0] in ("iva", "iva1")
    assert not a.announced
    app.engine.finish(None, "limit")
    app.sync_local()
    assert a._say.call_args.args[0] == "draw"


@pytest.mark.parametrize("animate", [False, True])
def test_first_appearance_only_and_no_replay_after_reconnect(app, animate):
    """Check that initial deployment is announced once even when reconnecting or disabling animation."""
    a = app.audio
    a._say = Mock(return_value=True)
    app.opts["animation"] = animate
    g = GameEngine()
    s = g.state
    app.await_room = True

    def receive():
        """Present the same match through the opponent's snapshot and desktop packet handler."""
        app.packet({"game": view(s, 1), "match": "one", "members": [], "paused": []})

    receive()
    g.submit(0, Command("move", 1, point=0))
    receive()
    assert a._say.call_count == 2 and a._say.call_args.args[0] in ("shu", "shu1")
    s.players[0].turns = 1
    g.submit(0, Command("return", 1))
    g.submit(0, Command("move", 1, point=1))
    receive()
    receive()
    app.offline = True
    receive()
    assert a._say.call_count == 2
    s.cards[3].point = 1
    g.submit(0, Command("summon", 3))
    receive()
    assert a._say.call_count == 3 and a._say.call_args.args[0] in ("kubi", "kubi1")
    assert sum(e.entry for e in s.log) == 2


def test_shared_bonus_reveal_voice_queue_and_mute(app):
    """Both clients reveal each reward once and respect local sound settings."""
    from sway_game.client.animations import Playback
    from sway_game.client.audio import ALIASES, samples, takes
    from sway_game.content import VILLAGES

    for key in ("pashke", "clone", "turtle"):
        assert not samples(key)
    a = app.audio
    a._say = Mock(return_value=True)
    for k, d in CARDS.items():
        if not d.bonus:
            continue
        side = d.village
        g = GameEngine(side)
        g.state.players[side].deck = [k]
        g.state.players[side].points = 25
        g.submit(side, Command("buy"))
        a.announced.update((0, 1))
        app.opts["animation"] = True
        for seat in (side, 1 - side):
            app.game = view(g.state, seat)
            p = Playback()
            p.accept(app, app.game["events"])
            p.accept(app, app.game["events"])
            (reveal,) = [e for e, _ in p.queue if e["kind"] == "bonus"]
            assert reveal["actor"] == k
            assert reveal["text"] == f"{VILLAGES[side]} • {d.name}"
            if k == "turtle":
                assert not a._say.called
            else:
                assert a._say.call_count == 1
                assert a._say.call_args.args[0] in takes(ALIASES.get(k, k))
            a._say.reset_mock()
    app.opts["commentary"] = False
    a.enqueue("bonus", "hymn")
    assert not a._say.called and not a.pending


def test_priority_and_no_overlapping(app):
    """Exercise priority changes without allowing multiple voices on the same channel."""
    a = app.audio
    a.new_match(1)
    assert a.speaking
    a.enqueue("intro", "shu")
    a.enqueue("bonus", "bar")
    a.enqueue("bonus", "ren")
    assert [n for _, n in a.pending] == ["bar", "ren", "shu"]
    a.speech.stop()
    a.update(True, 0.016)
    assert a.line == "bonus" and a.speaking
    a.result(0)
    assert list(a.pending) == [("bonus", "ren"), ("result", "konoha_win")]
    a.speech.stop()
    a.update(True, 0.016)
    assert a.line == "bonus" and a.speaking
    a.speech.stop()
    a.update(True, 0.016)
    assert a.line == "result" and a.speaking
    a.update(False, 0.016)
    assert not a.pending


def test_catalogue_theatre_all_cards_and_synergy(app):
    """Render card demonstrations and follow synergy links outside a live match."""
    import pygame as pg

    from sway_game.client.animations import LENGTH

    signatures = set()
    app.window = pg.display.set_mode((960, 540))
    app.resize()
    for k, d in CARDS.items():
        app.action(("info", k))
        app.draw(0.016)
        if d.synergy:
            app.action(app.ui.action_at((783, 687)))
            assert app.info_key == d.synergy[0]
            app.back()
            assert app.info_key == k
        for mode in ("tech", "ability"):
            if mode == "ability" and (d.bonus or d.ability == "–"):
                continue
            app.draw(0.016)
            assert ("demo", mode) in [m for _, m in app.ui.targets]
            app.action(("demo", mode))
            kind = app.playback.queue[0][0]["kind"]
            for t in (0.03, 0.31, 0.59, 0.78):
                app.playback.age = t * LENGTH[kind]
                app.draw(0.01)
                if mode == "tech" and t == 0.31:
                    signatures.add(hash(pg.image.tostring(app.ui.surface, "RGB")))
            app.action("skip")
            assert not app.game and not app.playback.queue and app.scene == "details"
    assert len(signatures) == 28 and not app.audio.failed


def test_airshow_from_real_event_and_compact_view(app):
    """Drive full and compact playback from a committed mice ability."""
    import pygame as pg

    g = GameEngine()
    s = g.state
    s.cards[1].point = s.cards[7].point = 3
    j = s.spawn("jerry", 0, 3)
    g.submit(0, Command("mice", j.id, 7))
    app.game = view(s, 1)
    app.go("settings")
    app.playback.accept(app, app.game["events"])
    app.draw(0.1)
    assert app.ui.action_at((1032, 720)) == "expand"
    assert "flypast" in app.audio.last_effect
    app.action("expand")
    frames = set()
    backdrop = None
    for t in (0.92, 1.3, 1.58, 2.25, 2.75):
        app.playback.age = t
        app.draw(0.01)
        if backdrop is None:
            backdrop = app.playback.backdrop
        assert backdrop is not None and app.playback.backdrop is backdrop
        frames.add(hash(pg.image.tostring(app.ui.surface, "RGB")))
        assert app.ui.surface.get_clip() == app.ui.surface.get_rect()
    assert len(frames) == 5
    app.draw(1)
    assert app.playback.backdrop is None
    assert not app.playback.queue and app.scene == "settings" and not app.audio.failed


@pytest.mark.parametrize(
    ("attacker", "target", "visual"), [(11, 1, "invisible"), (1, 10, "hydrate"), (9, 2, "bind")]
)
def test_reactions_agree_for_both_sides(attacker, target, visual):
    """Compare reaction visuals for both seats after the same resolved encounter."""
    from sway_game.client.cinema import reaction

    side = int(attacker > 6)
    engine = GameEngine(side, seed=1)
    s = engine.state
    s.players[side].turns = 1
    s.cards[attacker].point = s.cards[target].point = 3
    engine.submit(side, Command("bind" if visual == "bind" else "attack", attacker, target))
    for peer in (0, 1):
        events = view(s, peer)["events"]
        assert reaction(events, "ryu" if visual == "bind" else s.cards[target].key) == visual
        assert all("copy" not in e and "resist" not in e for e in events)


def test_hiruko_uses_the_copied_reaction_and_ryu_only_reports_real_chakra():
    """Preserve copied dodge visuals and suppress chakra cues when no chakra was restored."""
    from sway_game.client.cinema import reaction

    for skill, visual in (("shu", "invisible"), ("kitsu", "hydrate")):
        engine = GameEngine(1, seed=1)
        s = engine.state
        s.cards[6].copy = skill
        s.cards[6].point = s.cards[11].point = 4
        engine.fx.hit(s.cards[11], s.cards[6], 4)
        assert reaction(view(s, 1)["events"], "hiruko") == visual
    for missing in (0, 1):
        engine = GameEngine(1)
        s = engine.state
        s.players[1].turns = 1
        s.cards[9].point = s.cards[12].point = 3
        s.cards[12].hp -= 3
        s.cards[12].chakra -= missing
        engine.submit(1, Command("heal", 9, 12))
        assert s.log[-1].visual == ("chakra" if missing else "")


def test_timed_dock_and_handoff_render_only_public_cards(app, monkeypatch):
    """Check that local handoff hides reserve portraits and their interactive targets."""
    from sway_game.client import resources
    from sway_game.client.hud import clock_text

    assert [clock_text(t) for t in (120, 59.7, 0.2, 0)] == ["02:00", "01:00", "00:01", "00:00"]
    app.timed = True
    app.start_local(0)
    app.draw(0.5)
    assert app.ui.action_at((1120, 750)) == ("confirm", {"action": "council"})
    app.action(app.ui.action_at((1120, 750)))
    app.draw(0.02)
    assert app.ui.action_at((840, 499)) == "submit"
    app.action("submit")
    app.playback.clear()
    app.action(("point", 3))
    app.draw(0.12)
    assert app.transition.cover is not None
    assert not app.ui.action_at((1240, 754))
    assert app.game["remaining"] == 180 and app.game["players"][0]["councils"] == 1
    app.engine.submit(0, Command("end"))
    app.sync_local()
    masked = Mock(wraps=app.ui.picture)
    monkeypatch.setattr(app.ui, "picture", masked)
    fan = Mock(wraps=resources.fan_card)
    monkeypatch.setattr(resources, "fan_card", fan)
    app.draw(0.01)
    assert app.handoff and app.transition.cover is None and not masked.called and not fan.called
    assert [c for _, c in app.ui.targets] == ["reveal"]
    app.action("reveal")
    app.draw(0.01)
    assert [call.args[0] for call in fan.call_args_list] == [c.key for c in app.engine.state.team(1)]
    assert all(call.args[0] == "back" for call in masked.call_args_list)
    app.opts["animation"] = False
    app.action(("point", 3))
    assert app.transition.cover is None
    app.draw(0.01)
    assert app.ui.action_at((1240, 754)) == ("confirm", {"action": "council"})


def test_scene_wipes_on_entry_exit_and_last_hit(app):
    """Exercise scene transitions around a final strike, including the result screen."""
    import pygame as pg

    app.start_local(0)
    s = app.engine.state
    s.cards[2].point = s.cards[12].point = 3
    s.players[0].turns = 1
    app.update_game(view(s, 0))
    app.draw(0.5)
    app.action(("point", 3))
    app.draw(0.21)
    assert app.transition.cover
    app.draw(0.24)
    assert app.transition.cover is None
    app.back()
    app.draw(0.15)
    assert app.transition.cover
    app.window = pg.display.set_mode((960, 540))
    app.draw(0.02)
    assert app.transition.cover is None
    s.cards[12].hp = 1
    for c in list(s.team(1)):
        if c.id != 12:
            del s.cards[c.id]
    app.engine.submit(0, Command("attack", 2, 12))
    app.sync_local()
    assert app.scene == "result" and app.playback.opening
    frames = set()
    for dt in (0.05, 0.21, 0.8, 1.77, 0.36):
        app.draw(dt)
        frames.add(hash(pg.image.tostring(app.ui.surface, "RGB")))
    assert len(frames) == 5 and not app.playback.queue


def test_fog_keeps_identical_clone_portraits_separate():
    """Preserve one secondary hit per clone even when portrait identifiers are identical."""
    from sway_game.client.cinema import fog_targets

    engine = GameEngine(0)
    state = engine.state
    state.players[0].turns = 1
    state.cards[3].point = 3
    first, second, third = (state.spawn("clone", 1, 3) for _ in range(3))
    second.hp = 1
    engine.submit(0, Command("attack", 3, first.id))
    dead, extras = fog_targets(view(state, 1)["events"], "clone")
    assert dead == (first.id not in state.cards)
    assert [(name, v["value"], removed) for name, v, removed in extras] == [
        ("clone", 1, True),
        ("clone", 1, third.id not in state.cards),
    ]


def test_demo_cast_rotates_and_never_uses_an_invalid_partner():
    """Verify that previews vary supporting characters while respecting team and ability constraints."""
    from sway_game.client.animations import Playback

    for key, card in CARDS.items():
        for mode in ("tech", "ability"):
            if card.bonus or mode == "ability" and card.ability == "–":
                continue
            playback = Playback()
            guests = []
            groups = []
            for _ in range(24):
                playback.demo(key, mode)
                event, effects = playback.queue[0]
                if not event["target"]:
                    break
                guest = event["actor"] if event["target"] == key else event["target"]
                assert guest != key and not CARDS[guest].bonus
                friendly = event["kind"] in ("heal", "ability")
                assert (CARDS[guest].village == card.village) == friendly
                if key == "kitsu" and mode == "ability":
                    assert CARDS[guest].role == "Боец Ближнего боя"
                if key == "akemi" and mode == "tech":
                    group = {guest, *(e["target"] for e in effects)}
                    assert len(group) == 3 and all(CARDS[k].village == 1 for k in group)
                    if groups:
                        assert not group.intersection(groups[-1])
                    groups.append(group)
                if guests:
                    assert guests[-1] != guest
                guests.append(guest)
                playback.clear()
            if guests:
                assert len(set(guests)) >= 3
                assert len(set(guests[: len(set(guests))])) == len(set(guests))


def test_demo_lineups_differ_across_cards_without_altering_real_events():
    """Keep catalogue casting independent of the participants in real combat events."""
    from sway_game.client.animations import Playback

    playback = Playback()
    guests = []
    for key in ("shu", "pashke", "akemi", "raik", "kentaru", "hiruko"):
        playback.demo(key, "tech")
        event, _ = playback.queue[0]
        guests.append(event["target"])
    assert len(set(guests)) >= 4
    assert all(a != b for a, b in zip(guests, guests[1:], strict=False))
    playback.demo("kitsu", "ability")
    first = playback.queue[0][0]["actor"]
    playback.clear()
    playback.demo("kitsu", "ability")
    assert playback.queue[0][0]["actor"] != first
    assert playback.last == -1


def test_handoff_discards_bonus_voice(app):
    """Stop queued rewards at local handoff."""
    app.start_local(0)
    audio = app.audio
    audio.speech.stop()
    audio.enqueue("bonus", "bar")
    audio.enqueue("bonus", "hymn")
    assert audio.speaking and audio.pending
    app.engine.end_turn()
    app.sync_local()
    assert app.handoff and not audio.speaking
    assert all(category != "bonus" for category, _ in audio.pending)


def test_stale_selection_is_cancelled(app):
    """A target disappearing between selection and click must not cause an index error."""
    app.start_local(0)
    app.pending = [{"action": "attack", "target": 10}]
    app.action(("target", 11))
    assert not app.modal and not app.pending
    app.selected = 9999
    app.choose("attack")
    assert not app.modal and not app.pending


def test_untrusted_portrait_is_not_a_path(app):
    """Unknown server-provided portrait keys must fall back to the card back."""
    from sway_game.client.resources import portrait_source

    assert portrait_source("../unknown").get_size() == portrait_source("back").get_size()


def test_duel_does_not_shift_shared_stage(app):
    """Impact shake is local to the current frame and must not move later overlays."""
    from sway_game.client.cinema import duel
    from sway_game.client.vfx import Stage

    stage = Stage(app.ui, 720, 410)
    event = {"kind": "battle", "actor": "teeru", "target": "pashke"}
    effects = [{"kind": "hit", "actor": "teeru", "target": "pashke", "value": 6}]
    duel(stage, event, effects, 1.03)
    assert (stage.x, stage.y) == (720, 410)
