"""Exercise release delivery and the shared Telegram session without a live account."""

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
from queue import SimpleQueue
from unittest.mock import Mock
from zipfile import ZipFile

import httpx
import pytest

from sway_game.client import updates


def _build(folder, version, extra=None):
    archive = folder / f"SWAY-Remastered-{version}-win64.zip"
    with ZipFile(archive, "w") as z:
        z.writestr("SWAY REMASTERED/" + updates.EXE, version)
        z.writestr("SWAY REMASTERED/_internal/data", "data")
        if extra:
            z.writestr(extra, "invalid")
    return updates.Release(
        version, archive.stat().st_size, hashlib.sha256(archive.read_bytes()).hexdigest()
    )


FEED = "https://updates.test/releases"


def test_default_origin(tmp_path, monkeypatch):
    """Migrate the former bundled loopback default without overriding a chosen server."""
    from sway_game.client import resources

    monkeypatch.setattr(resources, "HOME", tmp_path)
    monkeypatch.delenv("SWAY_SERVER", raising=False)
    path = tmp_path / "settings.json"
    local = "http://127.0.0.1:8123"
    path.write_text(json.dumps(dict(server=local, music=0.4)))
    assert resources.settings()["server"] == "https://sway.jesusya.org"
    assert resources.settings()["music"] == 0.4
    path.write_text(json.dumps(dict(server="https://custom.test")))
    assert resources.settings()["server"] == "https://custom.test"
    monkeypatch.setenv("SWAY_SERVER", local)
    assert resources.settings()["server"] == local


@pytest.fixture
def distribution(tmp_path, monkeypatch):
    """Serve the metadata and the archive from one trusted origin."""

    @contextmanager
    def stream(method, url, timeout):
        """Read a fixture only when the client requests its HTTPS URL."""
        assert method == "GET" and url.startswith(FEED + "/")
        yield httpx.Response(
            200,
            content=(tmp_path / url.removeprefix(FEED + "/")).read_bytes(),
            request=httpx.Request(method, url),
        )

    monkeypatch.setattr(httpx, "stream", stream)
    return FEED


def test_install(tmp_path, distribution):
    """Apply a server update and reject a downgrade or local installation."""
    root = tmp_path / "versions"
    first = _build(tmp_path, "1.5.0-beta.7")
    with pytest.raises(ValueError):
        updates.install(first, "", root, lambda n: None)
    updates.install(first, distribution, root, lambda n: None)
    second = _build(tmp_path, "1.5.0-beta.10")
    (tmp_path / "latest.json").write_text(json.dumps(vars(second)))
    release = updates.check(distribution)
    progress = []
    updates.install(release, distribution, root, progress.append)
    assert progress[-1] == release.size
    assert updates.current(root) == second.version
    assert updates.version_key(second.version) < updates.version_key("1.5.0")
    with pytest.raises(ValueError):
        updates.install(first, distribution, root, progress.append)
    assert updates.current(root) == second.version


@pytest.mark.parametrize(
    "extra", [None, "SWAY REMASTERED/../escape", "SWAY REMASTERED/C:/escape", "SWAY REMASTERED/..\\escape"]
)
def test_failed_update(tmp_path, extra, distribution):
    """A bad checksum or unsafe member leaves the old release runnable."""
    root = tmp_path / "versions"
    first = _build(tmp_path, "1.0.0")
    updates.install(first, distribution, root, lambda n: None)
    second = _build(tmp_path, "1.1.0", extra)
    if not extra:
        (tmp_path / second.filename).write_bytes(b"x" * second.size)
    with pytest.raises(ValueError):
        updates.install(second, distribution, root, lambda n: None)
    assert updates.current(root) == first.version
    assert not (root / second.version).exists()


def test_launcher_download(distribution, tmp_path):
    """Pin the installer name and reject a tampered executable."""
    from sway_game import SERVER

    assert updates.LAUNCHER_FEED == SERVER + "/releases/launcher"
    payload = b"fake executable"
    (tmp_path / "latest.json").write_text(
        json.dumps(dict(version="1.2.0", size=len(payload), sha256=hashlib.sha256(payload).hexdigest()))
    )
    release = updates.check(distribution, launcher=True)
    assert release.filename == "SWAY-Launcher-1.2.0-win64.exe"
    source = tmp_path / release.filename
    source.write_bytes(payload)
    updates.download(release, distribution, tmp_path / "ok", lambda n: None)
    source.write_bytes(payload[::-1])
    with pytest.raises(ValueError):
        updates.download(release, distribution, tmp_path / "failed", lambda n: None)


def test_device_flow(monkeypatch, tmp_path):
    """Check QR display, private polling, profile restoration and game handoff."""
    import pygame as pg

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    import launcher

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SWAY_SERVER", "https://sway.test")
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher.resources, "HOME", tmp_path / "user")
    monkeypatch.setattr(launcher.Launcher, "start", Mock())
    net = Mock(url=os.environ["SWAY_SERVER"], inbox=SimpleQueue())
    monkeypatch.setattr(launcher, "Network", lambda address: net)
    pg.display.init()
    pg.font.init()
    try:
        app = launcher.Launcher(pg.display.set_mode((960, 540)))
        net.request.assert_called_once_with("restore", "/profile")
        app.action("login")
        net.request.assert_called_with("device", "/device", {})
        code = "a" * 24
        net.inbox.put(
            ("device", dict(code=code, poll="private", link="https://t.me/TestBot?start=sway_a_" + code))
        )
        app.tick()
        app.draw()
        app.poll = 0
        app.tick()
        net.request.assert_called_with("token", "/device/token", dict(code=code, poll="private"))
        net.inbox.put(("token", {}))
        app.tick()
        net.request.assert_called_with("profile", "/profile")
        net.inbox.put(("profile", {"nickname": "test"}))
        app.tick()
        assert app.scene == "home" and app.profile["nickname"] == "test"
        app.draw()
        point = app.ui.pos(921, 48)
        app.event(pg.event.Event(pg.MOUSEBUTTONUP, button=1, pos=point))
        assert app.scene == "home"
        app.event(pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=point))
        app.event(pg.event.Event(pg.MOUSEBUTTONUP, button=1, pos=point))
        assert app.scene == "settings"
        app.draw()
        app.action("section:media")
        app.draw()
        app.action("toggle:animation")
        app.action("section:options")
        app.action("toggle:show_online")
        app.draw()
        app.action("section:server")
        app.draw()
        app.fields["install_dir"] = str(tmp_path / "Игры")
        app.action("save")
        assert app.root == tmp_path / "Игры" and not app.options["animation"]
        assert not launcher.resources.settings()["show_online"]
        app.action("edit")
        app.draw()
        app.event(pg.event.Event(pg.KEYDOWN, key=pg.K_HOME, mod=0))
        app.input_text("A")
        assert app.fields["nick"] == "Atest"
        app.event(pg.event.Event(pg.KEYDOWN, key=pg.K_DELETE, mod=0))
        assert app.fields["nick"] == "Aest"
        app.event(pg.event.Event(pg.KEYDOWN, key=pg.K_a, mod=pg.KMOD_CTRL))
        app.input_text("Alfa")
        assert app.fields["nick"] == "Alfa"
        app.action("card:hymn")
        app.fields.update(nick="Alfa", bio="Ученик")
        app.action("nickname")
        net.request.assert_called_with(
            "edited", "/profile", dict(nickname="Alfa", bio="Ученик", avatar="hymn"), "PUT"
        )
        net.inbox.put(("edited", dict(nickname="Alfa", bio="Ученик", avatar="hymn")))
        app.tick()
        app.action("edit")
        pg.image.save(app.ui.surface, str(tmp_path / "avatar.png"))
        app.load_photo(tmp_path / "avatar.png")
        app.action("nickname")
        assert len(net.request.call_args.args[2]["photo"]) == 262144
        app.version = "1.0.0"
        run = Mock()
        monkeypatch.setattr(launcher.subprocess, "Popen", run)
        app.action("rooms")
        net.request.assert_called_with("lookup", "/rooms")
        net.inbox.put(("lookup", {"active": None, "invited": None}))
        app.tick()
        app.draw()
        app.action("side1")
        net.request.assert_called_with("room", "/rooms", {"side": 1})
        net.inbox.put(("room", {"code": "ABC123"}))
        app.tick()
        app.draw()
        app.action("enter")
        assert run.call_args.kwargs["env"]["SWAY_ROOM"] == "ABC123"
        assert run.call_args.kwargs["env"]["SWAY_SERVER"] == net.url
        assert run.call_args.args[0] == [str(app.root / app.version / updates.EXE)]
    finally:
        pg.display.quit()


def test_launcher_invitation(monkeypatch, tmp_path):
    """Start the game after a confirmed join and suppress a duplicate while it runs."""
    import pygame as pg

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    import launcher

    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setattr(launcher.resources, "HOME", tmp_path)
    monkeypatch.setattr(launcher.Launcher, "start", Mock())
    net = Mock(url="https://game.test", inbox=SimpleQueue())
    monkeypatch.setattr(launcher, "Network", lambda address: net)
    run = Mock()
    run.return_value.poll.return_value = None
    monkeypatch.setattr(launcher.subprocess, "Popen", run)
    pg.display.init()
    pg.font.init()
    try:
        app = launcher.Launcher(pg.display.set_mode((960, 540)))
        app.version = "1.5.1"
        app.options["keep_launcher"] = True
        net.inbox.put(("restore", dict(nickname="Player")))
        app.tick()
        net.poll_invitations.assert_called_once()
        invitation = ("invitations", dict(invited="NEW123", active=None))
        net.inbox.put(invitation)
        app.tick()
        net.request.assert_called_with("accepted", "/rooms/NEW123?invited=true", {})
        assert not run.called
        net.inbox.put(("accepted", {"code": "NEW123"}))
        app.tick()
        assert run.call_args.kwargs["env"]["SWAY_ROOM"] == "NEW123"
        net.inbox.put(invitation)
        app.tick()
        assert run.call_count == 1 and not app.pending_room
    finally:
        pg.display.quit()


def test_game_handoff(monkeypatch):
    """Reconnect to the launcher's reserved seat once the game restores its session."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.setenv("SWAY_ROOM", "ABC123")
    from sway_game.client.application import Application

    app = Application(restore_session=False)
    app.net = Mock()
    try:
        app.receive("restore", {"avatar": "shu", "nickname": "Test"})
        app.net.request.assert_called_with("room", "/rooms/ABC123", {}, ticket=app.ticket)
        app.receive("room", {"code": "ABC123"})
        app.net.open.assert_called_once_with("ABC123")
        assert app.scene == "lobby"
    finally:
        app.close()


def test_presence(monkeypatch):
    """Keep only authenticated, recently active, public profiles in the roster."""
    from unittest.mock import AsyncMock

    from fastapi.testclient import TestClient

    from sway_game.server import application
    from sway_game.server.auth import BotAuth

    store = Mock()
    store.session.side_effect = lambda token: 1 if token.startswith("a") else 2
    store.player.side_effect = lambda uid: dict(nickname="player" + str(uid), avatar="shu", private=uid)
    auth = BotAuth("a" * 40, "test")
    auth.verify = AsyncMock()
    now = Mock(return_value=100)
    monkeypatch.setattr(application, "monotonic", now)
    with TestClient(application.create_app(store, auth)) as client:
        url = "/presence?roster=true"
        assert client.post(url).status_code == 401
        client.headers["Authorization"] = "Bearer " + "a" * 43
        assert client.post("/presence").json() == {"rows": []}
        client.headers["Authorization"] = "Bearer " + "b" * 43
        assert len(client.post(url).json()["rows"]) == 2
        now.return_value = 161
        assert client.post(url).json() == {"rows": [{"nickname": "player2", "avatar": "shu"}]}
