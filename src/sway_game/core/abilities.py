"""Card effects use stable instance IDs. All changes happen inside a validated command."""

import random

from sway_game.content import CARDS, VILLAGES
from sway_game.core.models import BASE, Board, CardInstance, Command, GameEvent, GameState
from sway_game.core.rules import advantage, cost, potential


class Effects:
    """Resolve validated actions against the live state and its event log.

    The engine owns turn validation, revision changes and victory checks. All chance outcomes
    here use the same match-specific random source.
    """

    def __init__(self, state: GameState, rng: random.Random):
        """Bind effects to one game and its injected random source without copying the roster."""
        self.s = state
        self.rng = rng

    def emit(self, *args, **kwargs):
        """Append a committed event in the order clients should play its consequences."""
        self.s.log.append(GameEvent(*args, **kwargs))

    def move(self, c: CardInstance, dest: int, forced: bool = False):
        """Spend pace at the origin and relocate the card, tracking its first deployment.

        Forced movement records a push and bypasses the opening deployment count. The caller
        has already checked capacity at the destination.
        """
        origin = c.point
        c.pace = max(0, c.pace - cost(self.s, c))
        entry = origin == BASE and dest != BASE and not c.deployed
        c.deployed |= dest != BASE
        c.point = dest
        if not self.s.players[c.owner].turns and not forced:
            self.s.players[c.owner].deployed += 1
        name = "резерв" if dest == BASE else Board.points[dest].title
        self.emit(
            "push" if forced else "move",
            f"{c.name} → {name}",
            dest,
            c.key,
            origin=origin,
            entry=entry,
            visual="hawk"
            if c.skill == "raik" and not forced and origin != BASE and self.s.team(1 - c.owner, origin)
            else "",
        )

    def remove(self, c: CardInstance, killer: int | None = None, combat: bool = False):
        """Retire an instance, update losses and credit the opposing killer when known.

        Only a combat death can trigger the replacement summon. Its arrival in reserve is
        visible to the owning seat alone.
        """
        del self.s.cards[c.id]
        c.hp = 0
        self.s.players[c.owner].stats["lost"] += 1
        if killer is not None and killer != c.owner:
            self.s.players[killer].stats["kills"] += 1
        if c.point != BASE:
            self.emit("death", f"{c.name} покидает бой", c.point, c.key)
        if combat and c.skill == "pashke":
            self.s.spawn("vashte", c.owner)
            self.emit("summon", "Ваштэ прибыл в резерв", actor="vashte", private=c.owner)

    def hit(self, a: CardInstance, b: CardInstance, raw: int, immune: bool = False):
        """Resolve evasion and resistance, then record actual damage and any lethal effects.

        An unused dodge bonus survives later hits. A lethal strike can summon a replacement or
        destroy a bonus in the defeated player's deck.
        """
        visual = "bind" if immune else {"shu": "invisible", "kitsu": "hydrate"}.get(b.skill, "")
        if b.skill == "shu" and self.rng.randrange(3) == 0:
            b.boost = True
            immune = True
        if b.skill == "kitsu" and a.spec.role == "Боец Ближнего боя":
            immune |= self.rng.randrange(10) != 0
        if immune:
            self.emit("dodge", f"{b.name} избегает удара", b.point, b.key, visual=visual)
            return
        amount = min(b.hp, max(0, raw - b.resist))
        b.hp -= amount
        self.s.players[a.owner].stats["damage"] += amount
        self.emit("hit", f"{a.name} → {b.name}  −{amount} ХП", a.point, a.key, b.key, amount)
        if not b.hp:
            self.remove(b, a.owner, True)
            deck = self.s.players[b.owner].deck
            if a.skill == "teeru" and deck:
                deck.remove(self.rng.choice(deck))
                self.emit("burn", "Шакутон сжигает бонус противника", a.point)

    def strike(self, a: CardInstance, b: CardInstance, action: str = "attack", immune: bool = False):
        """Spend one chakra for the opening strike or the automatic reply.

        Apply the chosen special effect, secondary hits and displacement in order. The caller
        checks whether the target remains in range for a reply.
        """
        if a.chakra <= 0:
            return
        amount = potential(self.s, a) + advantage(a, b)
        a.boost = False
        a.chakra -= 1
        if action == "sacrifice":
            self.hit(a, b, b.hp + b.resist)
            self.remove(a)
            return
        self.hit(a, b, amount, immune)
        if action == "bind":
            a.used = True
            b.blocked = True
        if a.key == "akemi":
            for extra in self.s.team(b.owner, a.point):
                if extra != b:
                    self.hit(a, extra, extra.resist + 1)
        if b.hp and (a.skill == "iketani" or (a.skill == "kentaru" and self.rng.randrange(2))):
            dest = [p for p in Board.neighbors(a.point) if len(self.s.team(b.owner, p)) < 3]
            if dest:
                self.move(b, self.rng.choice(dest), True)

    def apply(self, cmd: Command):
        """Dispatch one legal card command using its live actor and optional target.

        Movement and untargeted abilities return before the target lookup. The enclosing engine
        records activity and any resulting changes in control.
        """
        s = self.s
        a = s.cards[cmd.card]
        act = cmd.action
        player = s.players[a.owner]
        if act in ("move", "return"):
            self.move(a, cmd.point)
            return
        if act not in ("attack", "heal"):
            player.stats["abilities"] += 1
        if act == "trap":
            a.trap = True
            a.chakra -= 1
            s.players[1 - a.owner].deck.append("i_leave")
            self.emit("ability", "Хируко подмешивает ловушку", a.point, a.key)
            return
        if act == "summon":
            a.used = a.attacked = True
            a.chakra -= 1
            s.spawn("kubi", a.owner, a.point)
            self.emit("summon", "Куби Номи вступает в бой", a.point, "kubi", entry=True)
            return
        b = s.cards[cmd.target]
        if act == "copy":
            a.copy = b.key
            a.kin = b.kin
            self.emit(
                "ability", f"Химера копирует способность • {b.name}", a.point, a.key, b.key, visual="copy"
            )
        elif act == "owl":
            a.used = True
            a.chakra -= 1
            b.pace += 2
            self.emit("ability", f"Синамо помогает • {b.name}", a.point, a.key, b.key, visual="owl")
            if cmd.point != b.point:
                self.move(b, cmd.point)
        elif act == "heal":
            self.heal(a, b)
        elif act == "mice":
            b.resist = max(0, b.resist - 2)
            a.chakra -= 1
            a.attacked = True
            self.emit("mice", f"Мыши атакуют • {b.name}", a.point, a.key, b.key)
        else:
            self.battle(a, b, act)

    def heal(self, a: CardInstance, b: CardInstance) -> None:
        """Spend the healer's charge, cap recovery and announce only actual chakra gains."""
        amount = min(a.spec.power, b.spec.health - b.hp)
        b.hp += amount
        before = b.chakra
        if a.key == "ryu":
            b.chakra = min(b.chakra + 1, b.spec.chakra)
        a.healed = True
        a.chakra -= 1
        self.s.players[a.owner].stats["healing"] += amount
        self.emit(
            "heal",
            f"{b.name}  +{amount} ХП",
            a.point,
            a.key,
            b.key,
            amount,
            visual="chakra" if b.chakra > before else "",
        )

    def battle(self, a: CardInstance, b: CardInstance, act: str) -> None:
        """Resolve a single attack and allow a surviving adjacent defender one reply."""
        a.attacked = True
        self.emit("battle", f"{a.name} против {b.name}", a.point, a.key, b.key, visual=act)
        self.strike(a, b, act)
        if a.hp and b.hp and a.point == b.point and b.chakra:
            self.strike(b, a, immune=act == "bind")

    def bonus(self, side: int):
        """Draw and consume one bonus, announcing its identity only to the buyer.

        The opponent receives a generic purchase event. Apply roster changes immediately so
        victory checks see all removals, transfers and summons.
        """
        s = self.s
        player = s.players[side]
        key = self.rng.choice(player.deck)
        player.deck.remove(key)
        player.stats["bonuses"] += 1
        self.emit("bonus", f"{VILLAGES[side]} • {CARDS[key].name}", actor=key)
        if key == "king_mouse":
            s.spawn("jerry", side)
        elif key == "turtle":
            for _ in range(4):
                s.spawn("clone", side)
        elif key == "i_leave":
            if player.deck:
                player.deck.remove(self.rng.choice(player.deck))
        elif key == "ren":
            for c in s.team(side):
                if c.point != BASE and c.point not in Board.home(side):
                    c.owner = 1 - side
                    c.point = BASE
        elif key == "ambitions":
            keiko = next((x for x in s.team(side) if x.key == "keiko"), None)
            if keiko:
                for c in [keiko] if keiko.point == BASE else s.team(side, keiko.point):
                    self.remove(c)
        else:
            self.apply_modifiers(key, side)

    def apply_modifiers(self, key: str, side: int) -> None:
        """Apply a drawn modifier to the current roster, excluding future summons."""
        s = self.s
        for c in list(s.cards.values()):
            if key == "bar" and c.owner == side:
                c.bar = True
            if key == "hymn" and c.owner == side:
                c.resist += 1
            if key == "himera" and c.key == "hiruko":
                c.chimera = True
            if key == "kin" and (c.key == "benkei" or c.copy == "benkei"):
                c.kin = True
            if key == "true_medic" and c.key == "akito":
                c.chains = True
            if key == "tsunami":
                if c.key == "akemi":
                    c.used = True
                if c.key == "kentaru":
                    del s.cards[c.id]
                    s.spawn("iketani", c.owner)
