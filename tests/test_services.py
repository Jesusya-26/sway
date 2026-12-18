"""Check rating policy, seat permissions, command replay and cumulative disconnect time."""

import asyncio
from math import sqrt

import pytest
from fastapi import HTTPException

from sway_game.core.models import IllegalAction
from sway_game.server.auth import BotAuth
from sway_game.server.rating import change, match_weight, pair_factor
from sway_game.server.rooms import Room


def test_series():
    """Compare a repeated series against reference Elo changes and decayed opponent weights."""
    rows = []
    r = 1000.0
    for expected in [16, 14.53, 9.35, 7.15, 5.89, 5.04, 4.43, 3.96, 3.60, 3.29]:
        f = pair_factor(rows, 1, 2, 0)
        diff = change(r, 2000 - r, 1, f, 1)
        assert diff == pytest.approx(expected, abs=0.006)
        assert diff == pytest.approx(-change(2000 - r, r, 0, f, 1))
        r += diff
        rows.append(dict(a=1, b=2, winner=1, weight=1, finished=0))
    assert pair_factor(rows, 2, 1, 604800) == pytest.approx(1 / sqrt(5))
    assert pair_factor(rows, 1, 2, 0) < pair_factor(rows + [dict(a=3, b=1, finished=0)] * 10, 1, 2, 0)
    assert pair_factor(rows + [dict(a=2, b=1, winner=2, weight=1, finished=0)] * 10, 1, 2, 0) == 1
    assert change(1000, 1000, 0.5, 1, 1) == 0
    assert change(1000, 1200, 1, 1, 1) == pytest.approx(24.31, abs=0.01)


@pytest.mark.parametrize(
    ("reason", "n", "actions", "value"),
    [
        ("surrender", 2, 3, 0.25),
        ("surrender", 3, 0, 1),
        ("idle", 3, 0, 0.25),
        ("disconnect", 10, 8, 1),
        ("abandoned", 2, 0, 0),
        ("error", 3, 0, 0),
        ("points", 7, 8, 1),
        ("limit", 30, 0, 1),
    ],
)
def test_weight(reason, n, actions, value):
    """Apply result discounts only to qualifying outcomes and early rounds."""
    assert match_weight(reason, n, actions) == value


@pytest.fixture
def room():
    """Start a two-seat friendly game after confirming that mismatched readiness blocks play."""
    r = Room("TEST12", 4, {}, 1)
    r.join(6, {})
    r.queues = {4: asyncio.Queue(), 6: asyncio.Queue()}
    r.ready = {4: True, 6: False}
    with pytest.raises(IllegalAction):
        r.start()
    r.ready[4] = False
    r.start()
    assert r.engine.state.first == 1 and not r.ranked
    return r


@pytest.mark.parametrize(("timed", "limited"), [(False, False), (True, False), (False, True)])
def test_friendly_options(timed, limited):
    """Require fresh consent to the host's settings and preserve them for rematches."""
    r = Room("ABC123", 1, {}, 0)
    r.join(2, {})
    r.queues = {1: asyncio.Queue(), 2: asyncio.Queue()}
    r.receive(2, dict(type="ready", ranked=False))
    options = dict(timed=timed, limited=limited)
    change = dict(type="settings", **options)
    with pytest.raises(IllegalAction):
        r.receive(2, change)
    with pytest.raises(IllegalAction):
        r.receive(1, {**change, "limited": 0})
    r.receive(1, change)
    assert not r.ready and r.packet(2)["friendly"] == options
    with pytest.raises(IllegalAction):
        r.receive(2, dict(type="ready", ranked=False))
    for uid in (1, 2):
        r.receive(uid, dict(type="ready", ranked=False, friendly=options))
    r.receive(1, dict(type="start"))
    with pytest.raises(IllegalAction):
        r.receive(1, change)
    r.advance(r.last + 121)
    assert (r.packet(2)["game"]["remaining"] is not None) == timed
    assert r.engine.state.active == int(timed)
    while not r.engine.state.reason and r.engine.state.round <= 30:
        r.engine.end_turn()
    assert (r.engine.state.reason == "limit") == limited
    if not limited:
        r.engine.finish(1, "surrender")
    r.results = {}
    for uid in (1, 2):
        r.receive(uid, dict(type="ready", ranked=False, friendly=options))
    assert (r.engine.state.timed, r.engine.state.limited) == (timed, limited)
    r.engine.finish(1, "surrender")
    r.results = {}
    for uid in (1, 2):
        r.receive(uid, dict(type="ready", ranked=True, friendly=options))
    assert r.ranked and r.engine.state.timed and r.engine.state.limited


def test_invite_wakes_waiter_and_expires():
    """Revalidate an invitation after the client receives the code."""
    from unittest.mock import Mock

    from sway_game.server.matches import MatchService

    async def scenario():
        store = Mock()
        store.player.return_value = dict(nickname="Tester", avatar="shu", rating=1000)
        service = MatchService(store)
        code = await service.create(4, 0)
        waiting = asyncio.create_task(service.watch(6))
        await asyncio.sleep(0)
        assert not waiting.done()
        service.invite(6, service.rooms[code].invite)
        assert await asyncio.wait_for(waiting, 1) == dict(active=None, invited=code)
        service.invitations.clear()
        with pytest.raises(HTTPException) as exc:
            await service.join(6, code, invited=True)
        assert exc.value.status_code == 410 and service.occupied(6) is None
        service.invite(6, service.rooms[code].invite)
        assert await service.join(6, code, invited=True) == code
        assert service.lookup(6) == dict(active=code, invited=None)

    asyncio.run(scenario())


def test_disconnect(room):
    """Charge separate absences against one shared per-player reconnect allowance."""
    s = room.engine.state
    q = room.queues.pop(4)
    room.advance(room.last + 90)
    room.queues[4] = q
    room.advance(room.last + 7)
    assert s.remaining == 113
    room.queues.pop(4)
    room.advance(room.last + 90)
    assert s.reason == "disconnect" and s.winner == 0


def test_abandon(room):
    """End a match without a winner when both reconnect allowances expire."""
    room.queues.clear()
    room.advance(room.last + 181)
    assert room.engine.state.reason == "abandoned" and room.engine.state.winner is None


def test_duplicate(room):
    """Treat a repeated command as idempotent but reject stale revisions and match IDs."""
    event = dict(type="command", revision=0, id="1", match=room.match, command={"action": "council"})
    room.receive(4, event)
    room.receive(4, event)
    with pytest.raises(IllegalAction):
        room.receive(4, {**event, "id": "2"})
    with pytest.raises(IllegalAction):
        room.receive(4, {**event, "match": "another"})
    assert room.engine.state.players[1].councils == 1 and room.engine.state.revision == 1


def test_result_survives_other_player_leaving(room):
    """Preserve the original seat and receipt after an opponent exits a completed match."""
    room.engine.finish(0, "points")
    room.results = {}
    room.leave(4)
    assert room.packet(6)["game"]["winner"] == 0
    assert room.packet(6)["members"][0]["side"] == 0
    with pytest.raises(IllegalAction):
        room.receive(6, dict(type="ready", ranked=False))


def test_auth_expiry():
    """Keep the polling secret out of the public link and reject stale device challenges."""
    a = BotAuth("a" * 32, "TestBot")
    device = a.begin()
    code = device["code"]
    assert device["poll"] not in device["link"]
    with pytest.raises(HTTPException):
        a.redeem(code, "other")
    a.pending[code].expires = 0
    with pytest.raises(HTTPException):
        a.redeem(code, device["poll"])


@pytest.mark.parametrize(
    "message", [{"type": "sync"}, {"type": "leave"}, {"type": "ready", "ranked": True}]
)
def test_room_rejects_nonmembers(room, message):
    """Keep absent identities out of lobby mutations and private snapshots."""
    room.engine.finish(0, "points")
    room.results = {}
    with pytest.raises(IllegalAction):
        room.receive(999, message)
    with pytest.raises(IllegalAction):
        room.packet(999)
    assert not room.ready and set(room.members) == {4, 6}


def test_only_connected_players_can_ready(room):
    """Never start a rematch on behalf of someone who lost their connection."""
    room.engine.finish(0, "points")
    room.results = {}
    room.queues.pop(6)
    with pytest.raises(IllegalAction):
        room.receive(6, {"type": "ready", "ranked": True})
    assert not room.ready


def test_rejected_rematch_does_not_change_consent(room):
    """A conflicting reply must not silently count as consent to a future match."""
    room.engine.finish(0, "points")
    room.results = {}
    room.receive(6, {"type": "ready", "ranked": True})
    with pytest.raises(IllegalAction):
        room.receive(4, {"type": "ready", "ranked": False})
    assert room.ready == {6: True}


def test_command_after_timeout_is_stale(room):
    """Charge elapsed time before applying a packet carrying the previous turn's revision."""
    room.last -= 121
    with pytest.raises(IllegalAction):
        room.receive(
            4, dict(type="command", match=room.match, revision=0, id="1", command={"action": "surrender"})
        )
    assert room.engine.state.active == 0 and not room.engine.state.reason


def test_vacated_lobby_cannot_be_reused():
    """Reject joins during the short interval before the registry drops an empty lobby."""
    room = Room("ROOM01", 4, {}, 0)
    room.leave(4)
    with pytest.raises(IllegalAction):
        room.join(6, {})
    assert not room.members


def test_replacement_drops_previous_consent(room):
    """A new socket must explicitly agree before a pending rated rematch can begin."""
    room.engine.finish(0, "points")
    room.results = {}
    room.receive(6, {"type": "ready", "ranked": True})
    original = room.queues[6]
    replacement = asyncio.Queue()
    room.connect(6, replacement)
    room.disconnect(6, original)
    assert room.queues[6] is replacement and not room.ready


@pytest.mark.parametrize(
    ("uid", "command"),
    [
        (6, {"action": "end"}),
        (4, {"action": "move", "card": 1, "point": 6}),
        (4, {"action": "move", "card": 12, "point": 0}),
        (4, {"action": "buy"}),
        (4, {"action": "surrender", "target": 1}),
    ],
)
def test_illegal_command_never_spends_a_revision(room, uid, command):
    """Reject the wrong seat, foreign card, illegal destination or unsupported action parameters."""
    with pytest.raises(IllegalAction):
        room.receive(uid, dict(type="command", match=room.match, revision=0, id="a", command=command))
    state = room.engine.state
    assert state.revision == 0 and not state.reason
    assert not room.seen and state.players[1].points == 0
    assert all(c.point == -1 for c in state.cards.values())
