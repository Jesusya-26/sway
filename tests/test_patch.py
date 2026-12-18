"""Check release notes across the two desktop entry points."""

from pathlib import Path
from queue import SimpleQueue
from unittest.mock import Mock

import pytest


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    """Isolate the shared read marker, installation and network."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.delenv("SWAY_ROOM", raising=False)
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    import launcher
    import pygame as pg

    from sway_game.client import application, resources

    monkeypatch.setattr(resources, "HOME", tmp_path / "user")
    monkeypatch.setattr(launcher, "ROOT", tmp_path / "versions")
    monkeypatch.setattr(launcher.Launcher, "start", Mock())
    monkeypatch.setattr(launcher, "Network", lambda url: Mock(url=url, inbox=SimpleQueue()))
    monkeypatch.setattr(application.Application, "restore", lambda self: None)
    pg.display.init()
    pg.font.init()
    launcher.dashboard._font.cache_clear()
    try:
        yield launcher.Launcher(pg.display.set_mode((960, 540)))
    finally:
        launcher.dashboard._font.cache_clear()
        resources.release()
        pg.quit()


def test_install_and_reopen(desktop):
    """An older launcher must show the installed game's own copy and remember dismissal."""
    import pygame as pg

    a = desktop
    path = a.root / "9.3.1/_internal/sway_game/content/patch.md"
    path.parent.mkdir(parents=True)
    path.write_text("## Новая глава\n\n" + "- Текст обновления\n" * 35, "utf8")
    a.results.put(("install", "9.3.1"))
    a.tick()
    assert a.scene == "patch"
    a.draw()
    assert a.notes.text == path.read_text("utf8").strip()
    assert "play" not in [key for _, key in a.ui.targets]
    assert "patch_next" in [key for _, key in a.ui.targets]
    a.action("patch_next")
    a.draw()
    assert "patch_prev" in [key for _, key in a.ui.targets]
    a.event(pg.event.Event(pg.KEYDOWN, key=pg.K_ESCAPE))
    assert a.scene == "home"
    a.results.put(("install", "9.3.1"))
    a.tick()
    assert a.scene == "home"
    a.draw()
    assert "patch" in [key for _, key in a.ui.targets]
    a.action("patch")
    assert a.scene == "patch" and a.notes.page == 0


def test_shared_read_marker(desktop):
    """Dismissing the bundled post-update window in the game also dismisses it in the launcher."""
    from sway_game import VERSION
    from sway_game.client.application import Application

    game = Application()
    try:
        assert game.scene == "patch"
        game.draw(0.016)
        assert "local" not in [key for _, key in game.ui.targets]
        game.back()
        game.draw(0.016)
        assert "patch" in [key for _, key in game.ui.targets]
        game.action("patch")
        assert game.scene == "patch"
        desktop.results.put(("install", VERSION))
        desktop.tick()
        assert desktop.scene == "home"
    finally:
        game.close()


def test_invited_game_skips_patch(desktop, monkeypatch):
    """A first launch with a reserved seat should go directly into the room."""
    from sway_game.client.application import Application

    monkeypatch.setenv("SWAY_ROOM", "ABC123")
    game = Application()
    try:
        game.net = Mock(inbox=SimpleQueue())
        game.receive("restore", dict(nickname="Player", avatar="shu"))
        assert game.loading == "room"
        game.receive("room", dict(code="ABC123"))
        assert game.scene == "lobby"
    finally:
        game.close()
