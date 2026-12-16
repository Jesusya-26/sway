"""Define mutable match state and the immutable commands and events that cross its boundary."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from sway_game.content import CARDS

POINTS = (
    "Перевал 1",
    "Перевал 2",
    "Перевал 3",
    "Мост 1",
    "Перевал Хорана",
    "Мост 2",
    "Перевал 4",
    "Перевал 5",
    "Перевал 6",
)
BASE = -1
TURN = 120
ROUND_LIMIT = 30
PRICE = 25
GOAL = 100


class IllegalAction(ValueError):
    """The submitted command is not legal for this state."""


def validate_side(side: int) -> None:
    """Require a real seat number before reading or mutating player-specific data."""
    if type(side) is not int or side not in (0, 1):
        raise IllegalAction("Неизвестная сторона")


@dataclass(frozen=True)
class Command:
    """Describe one intent using instance IDs rather than character names.

    Zero denotes an unused card or target. BASE is both the reserve location and the default
    for actions without a destination. Equality with a generated option checks every field.
    """

    action: str
    card: int = 0
    target: int = 0
    point: int = BASE


@dataclass(frozen=True)
class GameEvent:
    """Describe a committed action for playback and the match journal.

    The private seat limits delivery of the whole event. Actor and target identify artwork, so
    multiple copies of a character may share the same visual identity.
    """

    kind: str
    text: str
    point: int = BASE
    actor: str = ""
    target: str = ""
    value: int = 0
    origin: int = BASE
    private: int | None = None
    entry: bool = False
    visual: str = ""

    def public(self):
        """Serialize a visible event without its internal audience marker.

        The caller must filter by seat before calling this method.
        """
        return {k: v for k, v in vars(self).items() if k != "private"}


@dataclass(slots=True)
class CardInstance:
    """Track one living character, including per-turn actions and persistent effects.

    The numeric ID stays stable when ownership or location changes. The catalogue key supplies
    the original statistics even when Chimera overrides the active ability.
    """

    id: int
    key: str
    owner: int
    hp: int
    chakra: int
    pace: int
    resist: int
    point: int = BASE
    attacked: bool = False
    healed: bool = False
    blocked: bool = False
    used: bool = False
    trap: bool = False
    copy: str = ""
    chimera: bool = False
    boost: bool = False
    kin: bool = False
    chains: bool = False
    bar: bool = False
    deployed: bool = False

    @property
    def spec(self):
        """Read the immutable definition for this instance's original character."""
        return CARDS[self.key]

    @property
    def name(self):
        """Return the original display name for journal entries and notifications."""
        return self.spec.name

    @property
    def skill(self):
        """Select the copied ability when present, preserving the original card identity."""
        return self.copy or self.key


@dataclass
class PlayerState:
    """Keep a seat's remaining bonuses, turn counters, points and match statistics.

    Each player receives an independent deck and counter. The server persists the statistics
    only when it records a completed match.
    """

    side: int
    deck: list[str] = field(default_factory=list)
    points: int = 0
    turns: int = 0
    deployed: int = 0
    councils: int = 2
    missed: int = 0
    stats: Counter[str] = field(default_factory=Counter)


@dataclass(frozen=True)
class BattlePoint:
    """Identify a scoring location by its orientation-independent board index."""

    index: int

    @property
    def title(self):
        """Look up the localized label for this point in board order."""
        return POINTS[self.index]

    def income(self, side: int) -> int:
        """Return points earned for controlling this location at the end of the given seat's turn."""
        if self.index == 4:
            return 3
        return 1 if self.index in Board.home(side) else 2


class Board:
    """Describe the nine fixed points independently of either player's screen orientation."""

    points = tuple(BattlePoint(i) for i in range(9))

    @staticmethod
    def home(side: int) -> range:
        """Return the three entry points adjacent to the specified player's reserve."""
        return range(side * 6, side * 6 + 3)

    @staticmethod
    def neighbors(point: int) -> list[int]:
        """List orthogonally adjacent points in board order without wrapping across rows."""
        return [n for n in range(9) if abs(n // 3 - point // 3) + abs(n % 3 - point % 3) == 1]


@dataclass
class GameState:
    """Own one match's live roster, clocks, scores and ordered event history.

    Only committed state transitions advance the revision. The first player determines round
    boundaries, while the active player determines which commands are legal.
    """

    first: int = 0
    timed: bool = True
    limited: bool = True
    active: int = field(init=False)
    cards: dict[int, CardInstance] = field(default_factory=dict)
    players: list[PlayerState] = field(default_factory=list)
    serial: int = 0
    round: int = 1
    revision: int = 0
    acted: bool = False
    extended: bool = False
    remaining: float = TURN
    winner: int | None = None
    reason: str = ""
    log: list[GameEvent] = field(default_factory=list)

    def __post_init__(self):
        """Populate each seat from the starter catalogue and give the opening turn to first."""
        validate_side(self.first)
        self.active = self.first
        for side in range(2):
            player = PlayerState(side)
            self.players.append(player)
            for key, d in CARDS.items():
                if d.starter and d.village == side:
                    if d.bonus:
                        player.deck.append(key)
                    else:
                        self.spawn(key, side)

    def spawn(self, key: str, side: int, point: int = BASE) -> CardInstance:
        """Create an independent character at a point or in reserve and return the live instance.

        Allocate IDs monotonically within this game so a removed card can never be targeted
        through a later summon.
        """
        d = CARDS[key]
        self.serial += 1
        card = CardInstance(self.serial, key, side, d.health, d.chakra, d.pace, d.resistance, point)
        card.deployed = point != BASE
        self.cards[card.id] = card
        return card

    def team(self, side: int, point: int | None = None) -> list[CardInstance]:
        """Return live references for one side, optionally limited to a point or the reserve."""
        return [c for c in self.cards.values() if c.owner == side and (point is None or c.point == point)]

    def control(self, point: int) -> int | None:
        """Return the seat with more characters at the point, or None for a tie or empty point."""
        diff = len(self.team(0, point)) - len(self.team(1, point))
        return None if not diff else int(diff < 0)
