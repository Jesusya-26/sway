"""Card definitions shared by the rules, client and manual."""

import json
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

RULES_PATH = Path(__file__).with_name("rules.json")


@dataclass(frozen=True, slots=True)
class CardDefinition:
    """Store immutable catalogue data shared by every instance of a card.

    The key selects artwork and behavior. Character statistics describe a fresh instance, while
    bonus entries only need identity, village and descriptive fields.
    """

    key: str
    name: str
    village: int
    starter: bool
    description: str
    bonus: bool = False
    role: str = ""
    pace: int = 0
    chakra: int = 0
    health: int = 0
    resistance: int = 0
    power: int = 0
    tech: str = ""
    technique: str = ""
    synergy: tuple[str, ...] = ()
    ability: str = ""


def load_rules(path: Path = RULES_PATH) -> list[tuple[str, str]]:
    """Keep chapter order and separate paragraphs in the game manual."""
    chapters = json.loads(path.read_text("utf8"))
    return [(title, "\n\n".join(paragraphs)) for title, paragraphs in chapters.items()]


def _load():
    """Decode the bundled catalogue once and freeze synergy lists as tuples."""
    raw = json.loads(Path(__file__).with_name("cards.json").read_text("utf8"))
    return {k: CardDefinition(k, synergy=tuple(v.pop("synergy", ())), **v) for k, v in raw.items()}


CARDS = MappingProxyType(_load())
VILLAGES = ("Конохагакуре", "Ивагакуре")
