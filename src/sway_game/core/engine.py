"""Apply legal commands, resolve end-of-turn scoring and own the match clock."""

from __future__ import annotations

import random

from sway_game.content import VILLAGES
from sway_game.core.abilities import Effects
from sway_game.core.models import (
    BASE,
    GOAL,
    PRICE,
    ROUND_LIMIT,
    TURN,
    Board,
    Command,
    GameState,
    IllegalAction,
    validate_side,
)
from sway_game.core.rules import choices


class GameEngine:
    """Drive a single match for local play or a server room.

    Callers supply elapsed seconds and authenticated seat numbers. All accepted commands use
    the same rules as the actions included in a player's snapshot.
    """

    def __init__(
        self, first: int = 0, *, timed: bool = True, limited: bool = True, seed: int | None = None
    ):
        """Create a fresh roster and random source, optionally seeded for repeatable simulations."""
        self.state = GameState(first, timed, limited)
        rng = random.SystemRandom() if seed is None else random.Random(seed)
        self.fx = Effects(self.state, rng)

    def finish(self, winner: int | None, reason: str):
        """Record the first terminal outcome and publish exactly one result event.

        A missing winner represents a draw or an unscored outcome. Later timer and disconnect
        callbacks cannot replace the original reason.
        """
        s = self.state
        if s.reason:
            return
        s.winner = winner
        s.reason = reason
        s.revision += 1
        self.fx.emit("result", "Ничья" if winner is None else f"Победа • {VILLAGES[winner]}")

    def victory(self):
        """Check both rosters before awarding a points victory to the active player."""
        s = self.state
        alive = [bool(s.team(i)) for i in range(2)]
        if not any(alive):
            self.finish(None, "mutual")
        elif not all(alive):
            self.finish(int(alive[1]), "elimination")
        elif s.players[s.active].points >= GOAL:
            self.finish(s.active, "points")

    def end_turn(self, expired=False):
        """Settle the outgoing player's recovery, income and missed-turn count.

        Check victory and the full-round limit before passing control. A timeout counts as a
        missed turn only if the player took no qualifying action.
        """
        s = self.state
        side = s.active
        p = s.players[side]
        p.missed = p.missed + 1 if expired and not s.acted else 0
        p.turns += 1
        for c in s.team(side):
            c.attacked = c.healed = c.blocked = False
            if c.skill == "akito":
                c.used = False
            if c.point == BASE:
                c.hp = min(c.hp + 1, c.spec.health)
                c.chakra = min(c.chakra + 1, c.spec.chakra)
        income = sum(pt.income(side) for pt in Board.points if s.control(pt.index) == side)
        p.points += income
        p.stats["earned"] += income
        self.fx.emit(
            "turn",
            f"{VILLAGES[side]} • {'время вышло' if expired else 'конец хода'}  +{income} ОЗ",
            value=income,
        )
        s.revision += 1
        if p.missed >= 3:
            self.finish(1 - side, "idle")
            return
        self.victory()
        if s.reason:
            return
        if side != s.first:
            if s.limited and s.round >= ROUND_LIMIT:
                left, right = (x.points for x in s.players)
                self.finish(None if left == right else int(right > left), "limit")
                return
            s.round += 1
        s.active = 1 - side
        s.acted = s.extended = False
        s.remaining = TURN
        for c in s.team(s.active):
            c.pace = c.spec.pace
        self.fx.emit("start", f"Раунд {s.round} • {VILLAGES[s.active]}")

    def tick(self, elapsed: float):
        """Deduct nonnegative elapsed seconds from a running timer and expire at most one turn."""
        s = self.state
        if s.timed and not s.reason:
            s.remaining = max(0, s.remaining - max(0, elapsed))
            if s.remaining == 0:
                self.end_turn(True)

    def submit(self, side: int, cmd: Command):
        """Apply one complete command or raise IllegalAction before spending resources.

        Either seat may surrender. Other actions require the active seat and an exact match to
        the current rules. Purchases and card actions count as activity, while council
        extensions leave the inactivity counter unchanged.
        """
        s = self.state
        validate_side(side)
        if s.reason:
            raise IllegalAction("Партия завершена")
        if cmd == Command("surrender"):
            self.finish(1 - side, "surrender")
            return
        if s.active != side:
            raise IllegalAction("Сейчас ход соперника")
        p = s.players[side]
        if cmd == Command("end"):
            self.end_turn()
            return
        if cmd == Command("council"):
            if not s.timed or s.extended or not p.councils:
                raise IllegalAction("Совет недоступен")
            p.councils -= 1
            p.stats["councils"] += 1
            s.extended = True
            s.remaining += 60
            self.fx.emit("council", f"{VILLAGES[side]} • Совет джонинов  +60 с")
            s.revision += 1
            return
        before = [s.control(i) for i in range(9)]
        if cmd == Command("buy"):
            if p.points < PRICE or not p.deck:
                raise IllegalAction("Недостаточно ОЗ или колода пуста")
            p.points -= PRICE
            self.fx.bonus(side)
        else:
            card = s.cards.get(cmd.card)
            if not card or card.owner != side or cmd not in choices(s, card):
                raise IllegalAction("Недопустимое действие")
            self.fx.apply(cmd)
        for i, old in enumerate(before):
            new = s.control(i)
            if new != old:
                self.fx.emit(
                    "control",
                    f"{Board.points[i].title} • {VILLAGES[new] if new is not None else 'нет контроля'}",
                    i,
                )
        s.acted = True
        p.stats["actions"] += 1
        s.revision += 1
        self.victory()
