"""The only representation of a match available to a client."""

from dataclasses import asdict
from typing import Any

from sway_game.core.models import BASE, Command, GameState, IllegalAction, validate_side
from sway_game.core.rules import choices, potential

ACTION_NAMES = {
    "move": "Переместить",
    "return": "В резерв",
    "attack": "Атаковать",
    "heal": "Лечить",
    "copy": "Химера",
    "trap": "Я ухожу!",
    "owl": "Синамо",
    "summon": "Призвать Куби",
    "sacrifice": "Жертва",
    "bind": "Обездвижить",
    "mice": "Мыши",
    "buy": "Купить бонус",
    "end": "Конец хода",
    "surrender": "Сдаться",
    "council": "Совет джонинов",
}
REASONS = {
    "surrender": "Сдача",
    "idle": "Три пропуска",
    "disconnect": "Обрыв связи",
    "abandoned": "Нет связи у обоих",
    "points": "100 ОЗ",
    "limit": "Лимит раундов",
    "mutual": "Обе стороны выбыли",
    "elimination": "Победа на поле",
    "error": "Сбой сервера",
}


def parse_command(data: object) -> Command:
    """Decode a command object without coercing booleans, strings or unknown fields.

    Raise IllegalAction for malformed input. Membership, revision and board legality belong to
    the room and engine.
    """
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("action"), str)
        or any(type(v) is not int for k, v in data.items() if k != "action")
    ):
        raise IllegalAction("Некорректная команда")
    try:
        return Command(**data)
    except TypeError as e:
        raise IllegalAction("Некорректная команда") from e


type PlayerView = dict[str, Any]


def visible_events(s: GameState, side: int) -> list[dict]:
    """Read backwards until 100 visible entries are found, retaining stable log indices."""
    events = []
    for index in reversed(range(len(s.log))):
        event = s.log[index]
        if event.private in (side, None):
            events.append(dict(index=index, **event.public()))
            if len(events) == 100:
                break
    return events[::-1]


def view(s: GameState, side: int) -> PlayerView:
    """Project a match into the fields visible to one validated seat.

    Omit enemy reserves, private statistics and action lists. Preserve public instance IDs for
    targeting and original event indices for reconnect deduplication.
    """
    validate_side(side)
    cards = []
    for c in s.cards.values():
        if side != c.owner and c.point == BASE:
            continue
        row = dict(
            id=c.id, key=c.key, owner=c.owner, point=c.point, hp=c.hp, chakra=c.chakra, blocked=c.blocked
        )
        if side == c.owner:
            row.update(
                pace=c.pace,
                resist=c.resist,
                damage=potential(s, c),
                copy=c.copy,
                bar=c.bar,
                chains=c.chains,
                kin=c.kin,
                used=c.used,
                attacked=c.attacked,
                healed=c.healed,
                trap=c.trap,
                chimera=c.chimera,
                boost=c.boost,
                actions=[asdict(x) for x in choices(s, c)],
            )
        cards.append(row)
    return dict(
        side=side,
        active=s.active,
        first=s.first,
        revision=s.revision,
        round=s.round,
        remaining=s.remaining if s.timed else None,
        limited=s.limited,
        extended=s.extended,
        winner=s.winner,
        reason=s.reason,
        cards=cards,
        control=[s.control(i) for i in range(9)],
        events=visible_events(s, side),
        players=[
            dict(
                points=p.points,
                base=len(s.team(p.side, BASE)),
                bonuses=len(p.deck) if p.side == side else None,
                councils=p.councils,
                missed=p.missed,
            )
            for p in s.players
        ],
    )
