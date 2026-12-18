"""Exercise the desktop while HTTP replies and room snapshots are delayed."""

from queue import SimpleQueue
from unittest.mock import Mock

import pytest

from sway_game.core.engine import GameEngine
from sway_game.protocol import view


@pytest.fixture
def desktop(monkeypatch):
    """Run the real menus with a controllable worker inbox."""
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    monkeypatch.setenv("SDL_AUDIODRIVER", "dummy")
    monkeypatch.delenv("SWAY_ROOM", raising=False)
    from sway_game.client.application import Application

    app = Application(restore_session=False)
    app.opts["animation"] = False
    app.net = Mock(inbox=SimpleQueue())
    app.receive(
        "restore",
        dict(
            nickname="Tester",
            avatar="shu",
            rating=1000,
            peak=1000,
            position=None,
            rated=0,
            mode="all",
            offset=0,
            statistics={},
            villages=[{}, {}],
            history=[],
        ),
    )
    try:
        yield app
    finally:
        app.close()


@pytest.mark.parametrize("signed_in", [True, False])
def test_account_hover(desktop, signed_in):
    """Moving off the menu clears its brush and lights up the whole account row."""
    import pygame as pg

    a = desktop
    if not signed_in:
        a.profile = {}

    def pixels(pos):
        a.pointer(pg.event.Event(pg.MOUSEMOTION), pos)
        a.draw(0.016)
        return tuple(
            pg.image.tobytes(a.ui.surface.subsurface(a.ui.box(box)), "RGB")
            for box in [(100, 316, 400, 43), (190, 695, 240, 56)]
        )

    local, normal = pixels((304, 335))
    neutral, _ = pixels((304, 453))
    assert local != neutral
    first, account = pixels((305, 720))
    assert first == neutral and account != normal
    assert a.ui.action_at((305, 720)) == ("profile" if signed_in else "login")
    assert pixels((800, 400)) == (neutral, normal)


def test_profile_navigation_without_round_trip(desktop):
    """Show known statistics immediately and reuse history that came with the profile."""
    a = desktop
    a.action("profile")
    assert a.scene == "profile"
    a.draw(0.016)
    a.action("history")
    assert a.scene == "history" and not a.net.request.called
    a.back()
    a.action("stats")
    a.draw(0.016)
    assert a.scene == "stats"


def test_preloaded_modes_and_logout(desktop):
    """Both filters are ready from a single profile response and isolated by account."""
    a = desktop
    modes = {
        mode: dict(statistics={"games": count}, history=[], villages=[{}, {}])
        for mode, count in [("ranked", 2), ("friendly", 5)]
    }
    a.receive("restore", dict(a.profile, modes=modes))
    a.action("profile")
    for mode, count in (("friendly", 5), ("ranked", 2)):
        a.action(("filter", mode))
        assert a.profile["statistics"]["games"] == count
        assert not a.network_status()
    assert not a.net.request.called
    captured, profile = a.profiles["friendly"]
    a.profiles["friendly"] = captured - 60, profile
    a.action(("filter", "friendly"))
    assert a.profile["statistics"]["games"] == 5 and a.network_status()
    a.receive("response", dict(ticket=a.ticket, result="Нет связи"))
    assert a.profile["statistics"]["games"] == 5 and a.message
    a.receive("logout", {})
    assert not a.profiles


def test_ranking_prefetch_and_revalidation(desktop):
    """Join an in-flight preload, serve a warm page immediately and refresh stale data."""
    a = desktop
    a.prefetch_ranks()
    a.action("ranking")
    assert a.net.request.call_count == 1 and a.network_status()
    rows = [dict(nickname="Tester", position=1, avatar="shu", rating=1200, rated=10, wins=7)]
    a.receive("response", dict(ticket=0, result={"rows": rows}))
    assert a.ranks == rows and not a.network_status()
    a.back()
    a.action("ranking")
    assert a.ranks == rows and a.net.request.call_count == 1
    a.back()
    a.ranking_time -= 60
    a.action("ranking")
    assert a.ranks == rows and a.net.request.call_count == 2
    a.receive("response", dict(ticket=a.ticket, result="Нет связи"))
    assert a.ranks == rows and a.message
    a.entry.set_text("Different")
    a.action("find")
    assert not a.ranks


def test_failed_prefetch_does_not_delay_open_ranking_again(desktop):
    """Do not make an already waiting player sit through a second full timeout."""
    a = desktop
    a.prefetch_ranks()
    a.action("ranking")
    a.receive("response", dict(ticket=0, result="Нет связи"))
    assert a.message and not a.network_status() and a.net.request.call_count == 1
    a.action("find")
    assert a.network_status() and a.net.request.call_count == 2


def test_menu_warmup(desktop):
    """The menu worker prepares the same surfaces used during rendering."""
    from sway_game.client.resources import background

    a = desktop
    a.draw(0.016)
    a.preload_menu()
    a.loader.shutdown()
    misses = background.cache_info().misses
    for scene in ("online", "ranking", "profile", "history", "home"):
        a.go(scene)
        a.draw(0.016)
    assert background.cache_info().misses == misses


def test_latest_filter_wins(desktop):
    """A slow earlier filter cannot replace the selected mode or its cached counters."""
    a = desktop
    a.action("profile")
    base = a.profile
    a.action(("filter", "ranked"))
    first = a.net.request.call_args.kwargs["ticket"]
    a.action(("filter", "friendly"))
    last = a.net.request.call_args.kwargs["ticket"]
    assert a.network_status()
    for ticket, mode in [(last, "friendly"), (first, "ranked")]:
        a.receive("response", dict(ticket=ticket, result={**base, "mode": mode}))
    assert a.profile["mode"] == "friendly" and not a.network_status()
    a.action(("filter", "all"))
    assert a.profile["mode"] == "all"
    a.action(("filter", "friendly"))
    assert a.profile["mode"] == "friendly" and a.net.request.call_count == 2


def test_full_ability_text_fits_folio(desktop, monkeypatch):
    """The last line of a long description must stay above the synergy divider."""
    from sway_game.content import CARDS

    a = desktop
    rows = []
    original = a.ui.text

    def capture(label, x, y, *args, **kwargs):
        rect = original(label, x, y, *args, **kwargs)
        if x == 550 and 535 <= y < 690:
            rows.append((label, rect.bottom))
        return rect

    monkeypatch.setattr(a.ui, "text", capture)
    a.action(("info", "akito"))
    a.draw(0.016)
    assert " ".join(row[0] for row in rows) == CARDS["akito"].description
    assert rows[-1][1] < a.ui.px(641)


def test_owl_stay_button(desktop):
    """Confirm the bonus using the dedicated button without moving the target."""
    a = desktop
    a.start_local(0)
    s = a.engine.state
    s.players[0].turns = 1
    owl = s.spawn("akito", 0, 4)
    ally = s.cards[1]
    ally.point = 4
    pace = ally.pace
    s.revision += 1
    a.sync_local()
    for action in [("point", 4), ("select", owl.id), ("option", "owl"), ("target", 1)]:
        a.action(action)
    a.draw(0.016)
    a.action(a.ui.action_at((200, 746)))
    assert a.modal == "confirm" and a.confirm["point"] == 4
    a.draw(0.016)
    a.action("submit")
    assert ally.point == 4 and ally.pace == pace + 2


def test_auto_join_from_menu(desktop):
    """A bot invitation should enter the room once without stealing an existing seat."""
    a = desktop
    a.next_presence = float("inf")
    a.update(0.016)
    a.net.poll_invitations.assert_called_once()
    a.receive("invitations", dict(active="OLD123", invited="NEW123"))
    assert a.scene == "home"
    a.receive("invitations", dict(active=None, invited="NEW123"))
    assert a.loading == "room" and a.scene == "online"
    a.net.request.assert_called_once_with("room", "/rooms/NEW123?invited=true", {}, ticket=a.ticket)
    a.receive("response", dict(ticket=a.ticket, result=dict(code="NEW123")))
    assert a.scene == "lobby"
    a.net.open.assert_called_once_with("NEW123")
    a.receive("invitations", dict(active=None, invited="OTHER1"))
    assert a.scene == "lobby" and not a.loading


def test_room_expires_in_open_menu(desktop):
    """Restore manual code entry when the previous room expires in the background."""
    a = desktop
    a.action("online")
    a.receive("response", dict(ticket=a.ticket, result=dict(active="OLD123", invited=None)))
    assert a.entry is None
    a.receive("invitations", dict(active=None, invited=None))
    assert a.entry is not None


def test_late_invite_during_local_play(desktop):
    """A late background response must leave a local match alone."""
    a = desktop
    a.start_local(0)
    a.receive("invitations", dict(active=None, invited="NEW123"))
    assert a.scene == "board" and not a.loading


def test_lobby_controls(desktop, monkeypatch):
    """Exercise actual click targets, the clipboard payload and acknowledged settings."""
    import pygame as pg

    a = desktop
    a.go("online")
    a.receive("room", dict(code="ABC123"))
    member = dict(me=True, side=0, nickname="Host", online=True, avatar="shu", rating=1000, ready=None)
    packet = dict(
        code="ABC123", host=True, members=[member], match="", friendly=dict(timed=True, limited=True)
    )
    a.packet(packet)
    a.draw(0.016)
    copied = {}
    monkeypatch.setattr(pg.scrap, "init", lambda: None)
    monkeypatch.setattr(pg.scrap, "put", copied.__setitem__)
    a.action(a.ui.action_at((720, 277)))
    assert copied[pg.SCRAP_TEXT] == b"ABC123\x00"
    a.action(a.ui.action_at((720, 426)))
    settings = dict(timed=False, limited=True)
    a.net.send.assert_called_once_with(dict(type="settings", **settings))
    a.packet(packet)
    assert a.lobby_action
    a.packet({**packet, "friendly": settings})
    assert not a.lobby_action
    a.action(("ready", False))
    a.net.send.assert_called_with(dict(type="ready", ranked=False, friendly=settings))


def test_room_wait_and_cancel(desktop):
    """Debounce room creation, warn on delay and ignore replies after exit."""
    a = desktop
    a.action("online")
    a.action(("create", 0))
    a.action(("create", 1))
    assert a.net.request.call_count == 2
    ticket = a.net.request.call_args.kwargs["ticket"]
    initial = a.network_status()
    assert initial
    a.request_started -= 3
    assert a.network_status() and a.network_status() != initial
    a.draw(0.016)
    a.back()
    a.action("online")
    a.receive("response", dict(ticket=ticket, result={"code": "OLD123"}))
    assert a.scene == "online" and not a.await_room


def test_unconfirmed_move_and_recovery(desktop):
    """Unrelated HTTP errors and stale snapshots must not release a pending command."""
    a = desktop
    a.await_room = True
    g = view(GameEngine(0).state, 0)
    a.room = {"code": "ABC123"}
    members = [dict(me=True, side=0, nickname="Tester"), dict(me=False, side=1, nickname="Rival")]
    packet = dict(code="ABC123", game=g, match="test", members=members, paused=[])
    a.packet(packet)
    a.confirm = {"action": "end"}
    a.submit()
    a.receive("error", "Ошибка обновления профиля")
    a.packet(packet)
    assert a.waiting
    assert not a.network_status()
    a.sent_at -= 3
    assert a.network_status()
    a.sent_at -= 6
    a.update(0.016)
    assert a.offline and a.net.open.call_count == 1
    a.draw(0.016)
    assert not a.ui.targets
    a.packet(packet)
    assert not a.offline and not a.waiting and a.net.send.call_count == 1
    a.packet({**packet, "paused": [{"side": 1, "remaining": 160}]})
    a.draw(0.016)
    assert not a.ui.targets
    a.submit()
    assert a.net.send.call_count == 1


def test_snapshot_does_not_add_processing_time(desktop):
    """The first frame may shorten a server clock but must never extend it."""
    a = desktop
    a.await_room = True
    g = view(GameEngine(0).state, 0)
    a.net.inbox.put(("state", dict(game=g, match="test", members=[], paused=[])))
    a.update(0.016)
    assert 0 < a.game["remaining"] <= 120


def test_lobby_waits_for_own_vote(desktop):
    """Only the matching vote, an error or reconnect should release the lobby controls."""
    a = desktop
    a.action("online")
    a.action(("join", "ABC123"))
    a.receive("response", dict(ticket=a.ticket, result={"code": "ABC123"}))
    a.draw(0.016)
    assert not a.ui.action_at((500, 605))
    me = dict(nickname="Tester", avatar="shu", rating=1000, me=True, ready=None, online=True, side=0)
    packet = dict(code="ABC123", host=True, members=[me], match="")
    a.packet(packet)
    a.action(("ready", False))
    a.packet(packet)
    a.action(("ready", True))
    assert a.net.send.call_count == 1 and a.network_status()
    a.packet({**packet, "members": [{**me, "ready": False}]})
    assert not a.network_status()
    a.action("start")
    a.packet({**packet, "error": "Ожидаем готовности обоих игроков"})
    assert not a.network_status() and a.message
    a.receive("offline", {})
    a.draw(0.016)
    assert a.network_status() and not a.ui.action_at((500, 605))
    assert a.ui.action_at((100, 60)) == "leave"


def test_history_paging_during_network_failure(desktop):
    """Keep the previously loaded page usable if a page request fails or is superseded."""
    a = desktop
    a.action("profile")
    a.action("history")
    a.page = 3
    a.action(("page", 1))
    assert a.page == 3 and a.network_status()
    a.receive("response", dict(ticket=a.ticket, result="Нет связи"))
    assert a.page == 3 and not a.network_status() and a.message
    a.action(("page", 1))
    ticket = a.ticket
    a.action(("page", -1))
    a.receive("response", dict(ticket=ticket, result={**a.profile, "offset": 20}))
    assert a.page == 2 and a.profile["offset"] == 0
    a.action(("page", 1))
    a.action(("page", 1))
    a.receive("response", dict(ticket=a.ticket, result={**a.profile, "offset": 20}))
    assert a.page == 4 and a.profile["offset"] == 20
    a.back()
    a.action("history")
    assert a.page == 0 and a.profile["offset"] == 0
