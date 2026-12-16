"""Exercise the actual SDL mixer without depending on an audio device."""

from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def client(monkeypatch, tmp_path):
    """Run the real mixer and display with dummy drivers and isolated user preferences."""
    for k in ("SDL_VIDEODRIVER", "SDL_AUDIODRIVER"):
        monkeypatch.setenv(k, "dummy")
    from sway_game.client import resources
    from sway_game.client.application import Application

    monkeypatch.setattr(resources, "HOME", tmp_path)
    app = Application(restore_session=False)
    app.opts.update(resources.DEFAULTS)
    try:
        assert app.audio.enabled
        yield app
    finally:
        app.close()


def test_music_continues_through_subscreens_and_rematch(client, monkeypatch):
    """Check that scene changes and rematches preserve the current music stream."""
    from pygame.mixer import music

    load = Mock(wraps=music.load)
    monkeypatch.setattr(music, "load", load)
    play = Mock(wraps=music.play)
    monkeypatch.setattr(music, "play", play)
    for _ in range(16):
        client.update(0.1)
    assert music.get_busy() and client.audio.current == "dusk"
    client.start_local(0)
    levels = []
    for _ in range(8):
        client.update(0.1)
        levels.append(music.get_volume())
    assert levels[0] > levels[-1] and levels == sorted(levels, reverse=True)
    for _ in range(20):
        client.update(0.1)
    for i in range(9):
        client.action(("point", i))
        client.update(0.1)
        client.action("journal")
        client.update(0.1)
        client.back()
        client.back()
        client.update(0.1)
        assert client.scene == "board"
        assert client.audio.current == "crossing" and client.audio.envelope == 1
    client.action("rematch")
    client.update(0.1)
    assert load.call_count == play.call_count == 2
    client.leave()
    for _ in range(25):
        client.update(0.1)
    assert [Path(c.args[0]).stem for c in load.call_args_list] == ["dusk", "crossing", "dusk"]
    assert client.audio.current == "dusk" and not client.audio.failed


def test_conversation_spacing_and_ducking(client):
    """Verify actor cooldowns and quieter action audio during active speech."""
    from sway_game.client.audio import ACTOR_GAP, VOICE_GAP

    a = client.audio
    a.new_match()
    a.update(True, 3)
    for event in ("move", "push", "bonus", "summon", "control"):
        a.cue({"kind": event, "actor": "teeru"}, [], 0, 0.2)
    a.cue({"kind": "battle", "actor": "teeru", "target": "shu"}, [], 0, 0.2, fast=True)
    a.dialogue("battle", "keiko")  # both attack takes are long
    a.dialogue("battle", "shu")  # only idle takes
    assert not a.speaking
    a.dialogue("battle", "teeru")
    assert a.speaking and a.actor_ready == {"teeru": 3 + ACTOR_GAP}
    a.update(True, 0.1)
    assert a.duck < 0.7 and a.action.get_volume() < a.interface.get_volume()
    a.speech.stop()
    a.update(True, VOICE_GAP - 0.2)
    assert a.duck > 0.99
    a.dialogue("heal", "akito")
    assert not a.speaking
    a.update(True, 0.2)
    a.dialogue("battle", "teeru")
    assert not a.speaking
    a.dialogue("heal", "akito")
    assert a.speaking
    a.speech.stop()
    a.update(True, ACTOR_GAP)
    a.dialogue("battle", "teeru")
    assert a.speaking and not a.failed


def test_audio_controls_and_legacy_settings(client):
    """Preserve separate volume controls when loading preferences from earlier releases."""
    from sway_game.client import resources

    client.go("settings")
    client.draw(0.016)
    client.action(client.ui.action_at((649, 189)))
    assert client.opts["music"] == 0.5
    client.action("commentary")
    client.audio.dialogue("battle", "teeru")
    assert not client.audio.speaking
    client.action(("preview", "shu"))
    assert client.audio.speaking
    client.action(("set_volume", "voices", 0.0))
    client.update(0.016)
    client.audio.preview("teeru")
    assert not client.audio.speaking
    assert resources.settings()["voices"] == 0 and not resources.settings()["commentary"]
    (resources.HOME / "settings.json").write_text('{"effects":0, "music":0.2}', encoding="utf-8")
    legacy = resources.settings()
    assert legacy["voices"] == 0 and legacy["music"] == 0.2


def test_all_takes_and_effects_are_playable(client):
    """Decode the packaged voice takes and effects with the same mixer used by the game."""
    from sway_game.client.audio import SCORE, clip, samples
    from sway_game.content import CARDS

    catalog = {take for key in CARDS for take in samples(key)}
    assert len(catalog) == 51
    assert {p.stem for p in (SCORE / "voices").glob("*.ogg")} == catalog
    for name in catalog:
        assert clip("voices", name).get_length() > 0
    for name in (
        "tick",
        "select",
        "sweep",
        "dodge",
        "reply",
        "move",
        "start",
        "end",
        "reveal",
        "heal",
        "council",
    ):
        assert clip("fx", name).get_length() > 0
    assert clip.cache_info().currsize <= 24


def test_no_device_and_disabled_animation(client, monkeypatch):
    """Exercise event handling without an audio device or an active animation queue."""
    import pygame as pg

    from sway_game.client.audio import Audio

    client.opts["animation"] = False
    client.playback.accept(client, [{"index": 1, "kind": "battle", "actor": "teeru", "target": "shu"}])
    assert not client.playback.queue
    assert "sweep" in client.audio.last_effect and client.audio.speaking
    monkeypatch.setattr(pg.mixer, "get_init", lambda: None)
    silent = Audio(client.opts)
    silent.new_match()
    silent.preview("teeru")
    silent.update(True, 0.1)
    assert not silent.speaking
    silent.close()


def test_title_is_centered_by_ink_at_multiple_scales(client, monkeypatch):
    """Measure visible title pixels to catch alignment drift after changing display scale."""
    import pygame as pg

    u = client.ui
    for size in ((960, 540), (1024, 768), (1440, 810), (1920, 1080)):
        u.resize(pg.Surface(size))
        with monkeypatch.context() as patch:
            ink = {}
            render = u.inscription

            def measure(label, *args, render=render, ink=ink, **kwargs):
                """Record rendered glyph bounds while forwarding the real font-rendering arguments."""
                ink[label] = render(label, *args, **kwargs)
                return ink[label]

            patch.setattr(u, "inscription", measure)
            from sway_game.client.scenes import home

            home(client)
            top, logo, subtitle = (ink[k] for k in ("SHINOBI WAY CARD GAME", "SWAY", "REMASTERED"))
            assert top.centerx == logo.centerx == subtitle.centerx == u.pos(304, 0)[0]
            assert top.bottom < logo.top < logo.bottom < subtitle.top
            assert subtitle.bottom < u.pos(0, 307)[1]
