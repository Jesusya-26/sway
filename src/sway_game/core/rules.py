"""Generate concrete legal actions. Validate against these again on the server."""

from sway_game.core.models import BASE, Board, CardInstance, Command, GameState


def cost(s: GameState, c: CardInstance) -> int:
    """Return the pace needed to leave the current point, including contested retreats."""
    return 1 + int(c.point != BASE and c.skill != "raik" and bool(s.team(1 - c.owner, c.point)))


def potential(s: GameState, c: CardInstance) -> int:
    """Compute raw strike strength before technique advantage and target resistance.

    Use current pace and chakra, then apply role restrictions, pending bonuses and allies at
    the same location. An exhausted card cannot strike.
    """
    if c.chakra <= 0:
        return 0
    base = c.pace + c.chakra
    if c.spec.role != "Медик" or c.chains:
        base += c.spec.power
    if c.boost:
        base += 4
    if c.point != BASE:
        allies = s.team(c.owner, c.point)
        base += int(len(allies) > 1) if c.bar else sum(x.key in c.spec.synergy for x in allies)
        for friend in allies:
            if friend.skill == "benkei":
                if friend.kin:
                    return base + 1
                if friend != c:
                    return max(0, base - 2)
    return base


def advantage(c: CardInstance, other: CardInstance) -> int:
    """Return the extra damage for a favorable matchup in the three-way technique cycle."""
    types = {"Ниндзюцу": 0, "Гендзюцу": 1, "Кендзюцу": 2, "Тайдзюцу": 2}
    a = types.get(c.spec.tech)
    return int(a is not None and (a + 1) % 3 == types.get(other.spec.tech))


class ActionOptions:
    """Enumerate legal destinations and targets for one card in the current revision.

    Rebuild the options for every submission. A previously displayed move can
    become illegal after a timeout, a change of ownership or a forced move.
    """

    def __init__(self, state: GameState, card: CardInstance):
        """Keep references only for this calculation, including allies at the origin."""
        self.state = state
        self.card = card
        self.player = state.players[card.owner]
        self.allies = state.team(card.owner, card.point)
        self.enemies = state.team(1 - card.owner, card.point) if card.point != BASE else []

    def destinations(self, card: CardInstance) -> list[int]:
        """Limit deployment to home points and movement to adjacent points with space."""
        points = Board.home(card.owner) if card.point == BASE else Board.neighbors(card.point)
        return [point for point in points if len(self.state.team(card.owner, point)) < 3]

    def movement(self) -> list[Command]:
        """Charge contested exits and limit the opening turn to three deployments."""
        card = self.card
        if card.blocked or card.pace < cost(self.state, card):
            return []
        if not self.player.turns and (card.point != BASE or self.player.deployed >= 3):
            return []
        moves = [Command("move", card.id, point=point) for point in self.destinations(card)]
        if card.point in Board.home(card.owner):
            moves.append(Command("return", card.id))
        return moves

    def support(self) -> list[Command]:
        """Offer the speed bonus in place, with an optional legal step."""
        if self.card.used or not self.player.turns:
            return []
        commands = []
        for ally in self.allies:
            if ally is self.card:
                continue
            commands.append(Command("owl", self.card.id, ally.id, ally.point))
            if not ally.blocked and ally.pace + 2 >= cost(self.state, ally):
                commands.extend(
                    Command("owl", self.card.id, ally.id, point) for point in self.destinations(ally)
                )
        return commands

    def techniques(self) -> list[Command]:
        """Resolve healing, attacks and character-specific alternatives with positive chakra."""
        card = self.card
        commands: list[Command] = []
        medic = card.spec.role == "Медик"
        if not card.attacked and (not medic or card.chains):
            commands.extend(Command("attack", card.id, enemy.id) for enemy in self.enemies)
        if medic and not card.healed:
            commands.extend(
                Command("heal", card.id, ally.id) for ally in self.allies if ally.hp < ally.spec.health
            )
        if card.key == "hiruko" and not card.trap:
            commands.append(Command("trap", card.id))
        shu = any(ally.key == "shu" for ally in self.allies)
        if card.skill == "akemi" and not card.used and shu and len(self.allies) == 2:
            commands.append(Command("summon", card.id))
        if card.skill == "akito":
            commands.extend(self.support())
        if not card.attacked:
            commands.extend(self.special_attacks(shu))
        return commands

    def special_attacks(self, shu: bool) -> list[Command]:
        """Return attack replacements using the effective skill, including Chimera copies."""
        match self.card.skill:
            case "keiko":
                action = "sacrifice"
            case "ryu" if not self.card.used:
                action = "bind"
            case "jerry" if shu:
                action = "mice"
            case _:
                return []
        return [Command(action, self.card.id, enemy.id) for enemy in self.enemies]

    def available(self) -> list[Command]:
        """Collect movement first, then field-only effects in the order shown by the client."""
        card = self.card
        commands = self.movement()
        if card.point == BASE:
            return commands
        if card.chimera and not card.copy:
            commands.extend(Command("copy", card.id, enemy.id) for enemy in self.enemies)
        if card.chakra > 0:
            commands.extend(self.techniques())
        return commands


def choices(s: GameState, c: CardInstance) -> list[Command]:
    """List commands for a live card on the active side, without changing match state."""
    if s.reason or s.active != c.owner or s.cards.get(c.id) is not c:
        return []
    return ActionOptions(s, c).available()
