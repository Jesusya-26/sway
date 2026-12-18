"""Exercise the shared rules through legal commands, deterministic effects and per-seat views."""

from unittest.mock import patch

import pytest

from sway_game.content import CARDS
from sway_game.core.engine import GameEngine
from sway_game.core.models import Board, Command, IllegalAction
from sway_game.core.rules import advantage, choices, cost, potential
from sway_game.protocol import parse_command, view


@pytest.fixture
def game():
    """Start an independent, reproducibly seeded engine for each rules example."""
    return GameEngine(seed=0)


def test_restart(game):
    """Ensure repeated games share neither decks nor mutable player counters."""
    for _ in range(20):
        s = GameEngine().state
        assert len(s.cards) == 12 and len(CARDS) == 28
        for p in s.players:
            assert len(s.team(p.side, -1)) == 6
            assert len(p.deck) == 5 and p.stats == {} and p.councils == 2
            p.deck.clear()
    assert len(game.state.players[0].deck) == 5


@pytest.mark.parametrize("key", [k for k, d in CARDS.items() if not d.bonus])
def test_character(key, game):
    """Verify each character's starting resources and legal opening deployment."""
    s = game.state
    c = s.spawn(key, 0)
    assert c.hp > 0 and c.chakra > 0 and c.pace > 0
    assert len(choices(s, c)) == 3
    game.submit(0, Command("move", c.id, point=1))
    assert c.pace == CARDS[key].pace - 1
    assert not any(cmd.action == "move" for cmd in choices(s, c))


def test_owl_stay(game):
    """Keep the full bonus at the origin even if every adjacent point is full."""
    s = game.state
    owl = s.spawn("akito", 0, 0)
    ally = s.cards[1]
    ally.point = s.cards[7].point = 0
    ally.pace = 0
    for point in (1, 3):
        for _ in range(3):
            s.spawn("shu", 0, point)
    stay = Command("owl", owl.id, ally.id, 0)
    assert stay not in choices(s, owl)
    s.players[0].turns = 1
    assert [x for x in choices(s, owl) if x.action == "owl"] == [stay]
    game.submit(0, stay)
    assert ally.point == 0 and ally.pace == 2 and owl.chakra == 4
    assert s.log[-1].kind == "ability"
    with pytest.raises(IllegalAction):
        game.submit(0, stay)


def test_board(game):
    """Exercise first-turn limits, contested exits, capacity and point control."""
    s = game.state
    assert Board.neighbors(4) == [1, 3, 5, 7]
    assert Board.neighbors(2) == [1, 5]
    for i in [1, 2, 3]:
        game.submit(0, Command("move", i, point=0))
    with pytest.raises(IllegalAction):
        game.submit(0, Command("move", 4, point=1))
    game.submit(0, Command("end"))
    assert s.players[0].points == 1
    game.submit(1, Command("end"))
    assert not any(x.point == 0 for x in choices(s, s.cards[4]))
    s.cards[7].point = 0
    assert cost(s, s.cards[1]) == 2
    game.submit(0, Command("return", 1))
    assert s.cards[1].pace == 3
    game.submit(0, Command("move", 4, point=0))
    assert cost(s, s.cards[4]) == 1
    game.submit(0, Command("move", 4, point=3))
    assert s.control(3) == 0
    s.cards[8].point = 3
    assert s.control(3) is None


def test_counter_and_splash(game):
    """Check one automatic reply and the consequences of secondary damage."""
    s = game.state
    a, b, c = s.cards[2], s.cards[12], s.cards[3]
    a.point = b.point = c.point = 3
    a.pace = b.pace = 2
    s.active = 1
    game.submit(1, Command("attack", 12, 2))
    assert (a.hp, b.hp, a.chakra, b.chakra) == (8, 7, 2, 2)
    with pytest.raises(IllegalAction):
        game.submit(1, Command("attack", 12, 2))
    game.submit(1, Command("end"))
    other = s.spawn("clone", 1, 3)
    game.submit(0, Command("attack", 3, 12))
    assert other.id not in s.cards and s.players[0].stats["kills"] == 1


def test_tech_and_synergy(game):
    """Check the technique cycle, allied damage bonus and exhaustion."""
    s = game.state
    a, b, c = s.cards[1], s.cards[2], s.cards[3]
    assert advantage(a, b) == advantage(b, c) == advantage(c, a) == 1
    b.point = 2
    p = potential(s, b)
    a.point = 2
    assert potential(s, b) == p + 1
    b.chakra = 0
    assert potential(s, b) == 0


def test_teams_and_healing(game):
    """Bound healing and chakra restoration while tracking actual health gained."""
    s = game.state
    s.active = 1
    a, b, c = s.cards[8], s.cards[9], s.cards[12]
    a.point = b.point = c.point = 6
    c.hp = c.chakra = 1
    game.submit(1, Command("heal", 8, 12))
    game.submit(1, Command("heal", 9, 12))
    assert c.hp == 8 and c.chakra == 2
    assert s.players[1].stats["healing"] == 7
    assert not any(x.action == "heal" for x in choices(s, b))
    assert potential(s, a) == a.pace + a.chakra + 1


def test_trap_and_hidden_data(game):
    """Check the one-time trap and the exact opponent-visible card fields."""
    s = game.state
    s.cards[6].point = 4
    game.submit(0, Command("trap", 6))
    with pytest.raises(IllegalAction):
        game.submit(0, Command("trap", 6))
    assert s.players[1].deck[-1] == "i_leave"
    rows = view(s, 1)["cards"]
    enemy = [x for x in rows if x["owner"] == 0]
    assert len(enemy) == 1
    assert set(enemy[0]) == {"id", "owner", "key", "point", "hp", "chakra", "blocked"}
    assert view(s, 1)["players"][0]["bonuses"] is None


@pytest.mark.parametrize("key", [k for k, d in CARDS.items() if d.bonus])
def test_bonus(key, game):
    """Force each bonus draw and verify payment, privacy and the resulting roster or deck."""
    s = game.state
    side = s.active = CARDS[key].village
    p = s.players[side]
    p.points = 25
    p.deck = [key]
    s.cards[1].point = 3
    with patch.object(game.fx.rng, "choice", side_effect=lambda xs: xs[0]):
        if key == "i_leave":
            p.deck.append("hymn")
        game.submit(side, Command("buy"))
    assert p.points == 0 and not p.deck
    rewards = []
    for seat in (side, 1 - side):
        events = view(s, seat)["events"]
        (reward,) = [e for e in events if e["kind"] in ("bonus", "purchase")]
        assert reward["kind"] == "bonus" and reward["actor"] == key
        rewards.append(reward)
    assert rewards[0] == rewards[1]
    assert view(s, 1 - side)["players"][side]["bonuses"] is None
    checks = {
        "himera": s.cards[6].chimera,
        "tsunami": 5 not in s.cards and s.cards[3].used and s.cards[13].key == "iketani",
        "king_mouse": any(c.key == "jerry" for c in s.team(0, -1)),
        "bar": all(c.bar for c in s.team(0)),
        "ren": s.cards[1].owner == 1 and s.cards[1].point == -1 and s.cards[2].owner == 0,
        "kin": s.cards[11].kin,
        "turtle": len({c.id for c in s.team(1) if c.key == "clone"}) == 4,
        "hymn": s.cards[12].resist == 4,
        "true_medic": s.cards[8].chains,
        "ambitions": 7 not in s.cards,
        "i_leave": not p.deck,
    }
    assert checks[key]


@pytest.mark.parametrize("key", [k for k, d in CARDS.items() if not d.bonus and k != "hiruko"])
def test_chimera(game, key):
    """Exercise each copied ability while retaining the original identity and independent trap."""
    s = game.state
    a = s.cards[6]
    a.chimera = True
    a.point = 4
    b = s.spawn(key, 1, 4)
    game.submit(0, Command("copy", a.id, b.id))
    assert a.skill == key and a.key == "hiruko" and b.key == key
    with pytest.raises(IllegalAction):
        game.submit(0, Command("copy", a.id, b.id))
    assert any(x.action == "trap" for x in choices(s, a))
    ally = s.cards[1]
    ally.point = 4
    s.players[0].turns = 1
    if key in ("kentaru", "iketani"):
        with patch.object(game.fx.rng, "randrange", return_value=1):
            game.submit(0, Command("attack", 6, b.id))
        assert b.point in Board.neighbors(4) and a.hp == 12
    elif key == "pashke":
        game.fx.hit(b, a, 50)
        assert any(c.key == "vashte" for c in s.team(0, -1))
    elif key == "shu":
        with patch.object(game.fx.rng, "randrange", return_value=0):
            game.fx.hit(b, a, 10)
        assert a.hp == 12 and a.boost
    elif key == "keiko":
        game.submit(0, Command("sacrifice", 6, b.id))
        assert not a.hp and not b.hp
    elif key == "benkei":
        assert potential(s, ally) == ally.pace + ally.chakra + ally.spec.power + 1 - 2
    elif key == "jerry":
        game.submit(0, Command("mice", 6, b.id))
        assert b.resist == 0
    elif key == "akito":
        game.submit(0, Command("owl", 6, 1, 3))
        assert ally.point == 3 and a.used
    elif key == "akemi":
        game.submit(0, Command("summon", 6))
        assert s.cards[s.serial].key == "kubi" and a.attacked
    elif key == "raik":
        assert cost(s, a) == 1
    elif key == "kitsu":
        with patch.object(game.fx.rng, "randrange", return_value=1):
            game.fx.hit(b, a, 12)
        assert a.hp == 12
    elif key == "teeru":
        b.hp = 1
        game.submit(0, Command("attack", 6, b.id))
        assert len(s.players[1].deck) == 4
    elif key == "ryu":
        game.submit(0, Command("bind", 6, b.id))
        assert b.blocked and a.hp == 12
    else:
        assert key in ("kubi", "clone", "vashte")
        assert not a.used and "attack" in [x.action for x in choices(s, a)]


def test_keiko_and_shu(game):
    """Confirm that a successful dodge saves the target but still consumes the sacrifice."""
    s = game.state
    s.cards[7].point = s.cards[1].point = 3
    s.active = 1
    with patch.object(game.fx.rng, "randrange", return_value=0):
        game.submit(1, Command("sacrifice", 7, 1))
    assert 7 not in s.cards and s.cards[1].boost


@pytest.mark.parametrize(
    "bad", [{"action": True}, {"action": "end", "unknown": 0}, {"action": "move", "card": True}, None]
)
def test_invalid(bad):
    """Reject invalid command types and unknown fields before reaching the engine."""
    with pytest.raises(IllegalAction):
        parse_command(bad)


def test_council(game):
    """Check extension limits and ensure councils do not interrupt the inactivity streak."""
    s = game.state
    for _ in range(4):
        game.tick(96)
        game.submit(s.active, Command("council"))
        assert s.remaining == 84
        with pytest.raises(IllegalAction):
            game.submit(s.active, Command("council"))
        game.tick(84)
    with pytest.raises(IllegalAction):
        game.submit(0, Command("council"))
    game.tick(120)
    assert (s.reason, s.winner) == ("idle", 1)


@pytest.mark.parametrize(
    ("points", "reason", "winner"), [(0, "limit", None), (3, "limit", 1), (100, "points", 1)]
)
def test_full_round(points, reason, winner, game):
    """Verify round-limit scoring and points victory at the last full-round boundary."""
    s = game.state
    for _ in range(59):
        game.submit(s.active, Command("end"))
    assert s.round == 30 and not s.reason
    s.players[1].points = points
    game.submit(1, Command("end"))
    assert (s.reason, s.winner) == (reason, winner)


def test_recovery_and_win(game):
    """Check reserve regeneration and elimination when no characters remain."""
    s = game.state
    s.cards[2].hp = s.cards[2].chakra = 1
    game.submit(0, Command("move", 1, point=2))
    game.tick(120)
    assert not s.players[0].missed and s.players[0].points == 1
    assert s.cards[2].hp == s.cards[2].chakra == 2
    for c in s.team(0):
        game.fx.remove(c)
    game.victory()
    assert (s.reason, s.winner) == ("elimination", 1)


def test_shu_keeps_unused_boost_until_next_strike(game):
    """An intervening hit cannot spend the bonus earned by a previous dodge."""
    shu, enemy = game.state.cards[1], game.state.cards[12]
    shu.point = enemy.point = 3
    with patch.object(game.fx.rng, "randrange", side_effect=[0, 1]):
        game.fx.hit(enemy, shu, 1)
        game.fx.hit(enemy, shu, 1)
    assert shu.hp == 9 and shu.boost
    game.fx.strike(shu, enemy)
    assert not shu.boost


def test_view_counts_only_visible_events(game):
    """Private entries must not truncate the other player's hundred latest public events."""
    for i in range(100):
        game.fx.emit("turn", str(i))
        game.fx.emit("bonus", "secret", private=0)
    events = view(game.state, 1)["events"]
    assert [e["text"] for e in events] == [str(i) for i in range(100)]


@pytest.mark.parametrize("side", [True, 1.0, -1, 2])
def test_invalid_seat_cannot_obtain_a_view_or_submit(game, side):
    """Reject seat aliases before matching them against player numbers."""
    with pytest.raises(IllegalAction):
        view(game.state, side)
    with pytest.raises(IllegalAction):
        game.submit(side, Command("surrender"))
    assert not game.state.reason
