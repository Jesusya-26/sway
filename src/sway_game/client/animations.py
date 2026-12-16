"""Committed animation queue and isolated catalogue previews."""

import random
from collections import defaultdict, deque
from math import pi, sin

from sway_game.client import cinema
from sway_game.client.battle import SCENERY, center
from sway_game.client.hud import clock
from sway_game.client.transitions import reveal
from sway_game.client.ui import BRASS, GOLD, INK, IVORY
from sway_game.client.vfx import COLORS, Stage, ease
from sway_game.content import CARDS
from sway_game.core.models import POINTS

LENGTH = {
    "battle": 3.1,
    "mice": 3.1,
    "heal": 1.8,
    "ability": 1.5,
    "move": 0.43,
    "push": 0.65,
    "summon": 1.6,
    "council": 1.1,
    "bonus": 1.85,
    "control": 0.22,
}
COMBAT = ("battle", "mice", "heal")
FEATURES = (*COMBAT, "bonus", "ability", "summon")


class DemoCast:
    """Rotate supporting roles locally, without touching a match's random generator."""

    def __init__(self):
        """Shuffle a private cast order and initialize per-card preview history."""
        self.order = [key for key, card in CARDS.items() if not card.bonus]
        random.Random().shuffle(self.order)
        self.seen: dict[tuple[str, str], set[str]] = defaultdict(set)
        self.previous: dict[str, str] = {}

    def choose(self, key, mode):
        """Pick a compatible partner and optional secondary targets, rotating through valid choices."""
        d = CARDS[key]
        ability = mode == "ability"
        if d.bonus or ability and key in ("akemi", "pashke", "hiruko", "raik"):
            return "", []
        ally = key in ("akito", "benkei") if ability else d.role == "Медик"
        candidates = []
        for other in self.order:
            guest = CARDS[other]
            if other == key or (guest.village == d.village) != ally:
                continue
            if ability and key == "kitsu" and guest.role != "Боец Ближнего боя":
                continue
            if ability and key == "shu" and guest.role == "Медик":
                continue
            # A one-HP clone cannot survive a shove or be wounded for a healing example.
            if other == "clone" and (ally or key in ("akemi", "iketani", "kentaru", "jerry")):
                continue
            if other == "pashke" and ability and key in ("keiko", "teeru"):
                continue
            candidates.append(other)
        seen = self.seen[key, mode]
        if seen.issuperset(candidates):
            seen.clear()
        available = [c for c in candidates if c not in seen]
        target = next((c for c in available if c != self.previous.get(key)), available[0])
        seen.add(target)
        self.previous[key] = target
        extra = []
        if key == "akemi" and not ability:
            extra = [c for c in candidates if c != target][:2]
        for c in [*extra, target]:
            self.order.remove(c)
            self.order.append(c)
        return target, extra


def demonstration(key, mode, cast):
    """Build a visual illustration. No command, match state or hidden data is involved."""
    d = CARDS[key]
    target, extra = cast.choose(key, mode)
    event = dict(kind="battle", actor=key, target=target, point=3, text=d.technique, visual="attack")
    effects = []
    if d.bonus:
        event.update(kind="bonus", text=d.name, target="")
    elif mode == "ability":
        event.update(text=d.ability)
        if key in ("shu", "kitsu"):
            event.update(actor=target, target=key)
            effects.append(dict(kind="dodge", actor=key, visual="invisible" if key == "shu" else "hydrate"))
        elif key in ("akemi", "pashke"):
            event.update(kind="summon", actor="kubi" if key == "akemi" else "vashte", target="")
        elif key == "jerry":
            event.update(kind="mice")
        elif key in ("hiruko", "raik", "akito", "benkei"):
            event.update(
                kind="ability",
                visual={"akito": "owl", "raik": "hawk"}.get(key, key),
                target=target,
            )
        elif key in ("ryu", "keiko"):
            event.update(visual="bind" if key == "ryu" else "sacrifice")
            if key == "keiko":
                effects.extend([dict(kind="death", actor=key), dict(kind="death", actor=target)])
        elif key == "teeru":
            effects.extend([dict(kind="death", actor=target), dict(kind="burn")])
        elif key in ("kentaru", "iketani"):
            effects.append(dict(kind="push", actor=target))
    elif d.role == "Медик":
        event.update(kind="heal", target=target, value=d.power, visual="chakra" if key == "ryu" else "")
    elif key == "akemi":
        effects.extend(dict(kind="hit", actor=key, target=k, value=1) for k in extra)
    if event["kind"] in COMBAT:
        event["text"] = (
            CARDS[event["actor"]].name
            + (" лечит " if event["kind"] == "heal" else "  /  ")
            + CARDS[event["target"]].name
        )
        event["caption"] = d.ability if mode == "ability" else d.technique
    return event, effects


class Playback:
    """Convert fresh journal events into ordered visual cues and catalogue previews.

    A stable cursor prevents duplicate playback after repeated snapshots. The same queue can
    render an inset over a different screen or temporarily cover the field.
    """

    def __init__(self):
        """Initialize an empty sequence, an unseen journal cursor and a private demonstration cast."""
        self.queue: deque[tuple[dict, list[dict]]] = deque()
        self.expanded = False
        self.age = 0.0
        self.cast = DemoCast()
        self.last = -1
        self.backdrop = None
        self.preview = False

    @property
    def opening(self):
        """Report whether the leading feature still needs the previous scene beneath its opening."""
        return bool(self.queue and self.queue[0][0]["kind"] in FEATURES and self.age < 0.5)

    def clear(self):
        """Drop active visuals and cached scenery while retaining the last consumed event index."""
        self.queue.clear()
        self.backdrop = None
        self.preview = False
        self.expanded = False
        self.age = 0.0

    def demo(self, key, mode):
        """Replace the current sequence with an isolated preview of the requested card and mode."""
        self.clear()
        self.preview = True
        self.queue.append(demonstration(key, mode, self.cast))

    def accept(self, a, events, silent=False, *, handoff=False):
        """Consume unseen visible events and group reactions with the battle that caused them.

        Reconnects and handoffs advance the cursor without queuing old scenes. With animations
        disabled, deliver audio directly.
        """
        fresh = [e for e in events if e["index"] > self.last]
        if fresh:
            self.last = fresh[-1]["index"]
        a.audio.observe(a.game, fresh, silent)
        if silent or handoff:
            return
        for i, e in enumerate(fresh):
            if e["kind"] not in LENGTH:
                continue
            extra = []
            if e["kind"] == "battle":
                for x in fresh[i + 1 :]:
                    if x["kind"] in ("battle", "turn", "start", "bonus", "ability", "heal", "mice"):
                        break
                    if x["kind"] in ("hit", "death", "dodge", "burn", "push"):
                        extra.append(x)
            if a.opts["animation"]:
                if a.game.get("reason") and e["kind"] in ("control", "push"):
                    continue
                self.queue.append((e, extra))
            else:
                a.audio.cue(e, extra, 0, 1.0)

    def inset(self, a, p):
        """Choose compact playback when a modal or another location needs to remain visible."""
        return (
            not self.expanded
            and not self.preview
            and a.scene != "result"
            and (
                a.scene not in ("board", "point")
                or a.modal
                or (a.scene == "point" and p != -1 and a.point != p)
            )
        )

    def next_age(self, dt):
        """Project elapsed cue time, accelerating long queues by at most a factor of three."""
        return self.age + dt * min(3, 1 + max(0, len(self.queue) - 2) * 0.5)

    @staticmethod
    def progress(kind, age):
        """Return the shutter opening fraction before clamping, relative to the nearest cue edge."""
        fade = 0.46 if kind in ("battle", "mice") else 0.24
        return min(age, LENGTH[kind] - age) / fade

    def covers_scene(self, a, dt):
        """The field is needed behind the shutters and the inset, never behind an opaque frame."""
        if not self.queue:
            return False
        e = self.queue[0][0]
        kind = e["kind"]
        return (
            kind in FEATURES
            and not self.inset(a, e["point"])
            and self.progress(kind, self.next_age(dt)) >= 1
        )

    def show(self, a, dt):
        """Advance the front cue, play crossed audio markers and retire completed visuals."""
        if not self.queue:
            return
        e, rest = self.queue[0]
        kind = e["kind"]
        before = self.age
        self.age = self.next_age(dt)
        if dt > 0:
            a.audio.cue(e, rest, before, self.age, fast=self.preview or len(self.queue) > 2)
        t = min(1.0, self.age / LENGTH[kind])
        u = a.ui
        me = a.game.get("side", 0)
        x, y = center(e["point"], me)
        if kind in FEATURES:
            self.feature(a, e, rest, t, x, y)
        elif kind in ("move", "push") and a.scene == "board":
            ox, oy = center(e["origin"], me)
            if e["origin"] == -1 and a.game["active"] != me:
                ox, oy = 1250, 60
            if e["point"] == -1 and a.game["active"] != me:
                x, y = 1250, 60
            z = ease(t)
            px, py = ox + (x - ox) * z, oy + (y - oy) * z - 65 * sin(pi * z)
            col = COLORS[e["actor"]]
            stage = Stage(u, px, py)
            stage.glow(0, 0, 85, col)
            stage.sparks(0, 0, t, col, 82, 12)
            if e.get("visual") == "hawk":
                stage.wing(0, -42, 96, t, GOLD)
            if e.get("entry"):
                stage.ring(0, 0, 74 * sin(pi * t), t * 2, col, 6)
            if kind == "push":
                stage.burst(ox - px, oy - py, t, GOLD)
            u.picture(e["actor"], (px - 36, py - 45, 72, 90), GOLD)
        elif kind == "control" and a.scene == "board":
            for sign in (-1, 1):
                u.seal(x + sign * (126 + 22 * t), y, 8 + 10 * sin(pi * t), GOLD)
        elif kind == "council":
            width = int(586 * min(1, t * 5))
            left = 720 - width // 2
            u.rect((left, 320, width, 161), "#FAE4B7", GOLD)
            for xend in (left, left + width):
                u.rect((xend - 8, 311, 16, 178), "#803C32", GOLD)
            if t > 0.2:
                u.text("Совет джонинов", 720, 376, 33, INK, True, face="title")
                u.text(e["text"].split(" • ")[0] + "    +60 с", 720, 434, 22, INK, width=533)
        if t >= 1:
            self.queue.popleft()
            self.backdrop = None
            self.age = 0
            self.expanded = False
            self.preview = False

    def feature(self, a, e, rest, t, x, y):
        """Render a duel, ability or reveal inside a clipped stage and restore the previous clip.

        Only static scenery is reused between frames. The underlying player hand and controls
        remain specific to the current view.
        """
        u = a.ui
        kind = e["kind"]
        p = e["point"]
        key = e["actor"]
        small = self.inset(a, p)
        under = None
        progress = 1.0
        if small:
            u.panel((936, 418, 470, 356))
            u.hit((936, 418, 470, 356), "expand")
            stage = Stage(u, 1171, 574, 0.404)
            clip = u.box((944, 480, 454, 207))
        else:
            u.targets.clear()
            if a.opts["animation"]:
                progress = self.progress(kind, self.age)
                if progress < 1:
                    under = u.surface.copy()
            # Only scenery is static. Never cache the previous player's hand, clock or controls.
            if self.backdrop is None or self.backdrop.get_size() != u.surface.get_size():
                u.scene(SCENERY[p] if p >= 0 else ("canopy", "mesa")[CARDS[key].village])
                u.shade(alpha=131)
                u.fade((0, 0, 1440, 298), 227)
                u.fade((0, 520, 1440, 290), 239, reverse=True)
                self.backdrop = u.surface.copy()
            else:
                u.surface.blit(self.backdrop, (0, 0))
            stage = Stage(u, 720, 413)
            clip = u.box((0, 160, 1440, 501))
        old = u.surface.get_clip()
        u.surface.set_clip(clip)
        try:
            if kind in COMBAT:
                cinema.duel(stage, e, rest, self.age)
            elif kind == "ability":
                cinema.ability(stage, e, t)
            else:
                cinema.reveal(stage, key, t)
        finally:
            u.surface.set_clip(old)
        if small:
            u.text(e["text"], 1171, 455, 21, IVORY, True, width=400)
        else:
            label = (
                "ПРОСМОТР В КОЛЛЕКЦИИ"
                if self.preview
                else (POINTS[p] if p >= 0 else "ПОДКРЕПЛЕНИЕ" if kind == "summon" else "БОНУСНАЯ КАРТА")
            )
            label_y = 55 if self.preview or a.game.get("reason") else 43
            label_x = 720 if self.preview or a.game.get("reason") else 215
            u.label(label, label_x, label_y, GOLD, "center", 362)
            u.title(e["text"], 720, 113, 38, "center", 1108)
            if label_x != 720:
                u.label(f"Раунд {a.game['round']}", 1225, 43, GOLD, "center")
            for side in (-1, 1):
                u.line(
                    label_x + side * 165,
                    label_y,
                    label_x + side * (269 if label_x == 720 else 201),
                    label_y,
                    BRASS,
                )
                u.diamond(label_x + side * 165, label_y, 4, GOLD)
            if kind in COMBAT:
                counter = self.age >= 1.33 and any(
                    (v["kind"] == "hit" and v["actor"] == e["target"])
                    or (v["kind"] == "dodge" and v["actor"] == key)
                    for v in rest
                )
                actor = e["target"] if counter else key
                d = CARDS[actor]
                technique = d.technique
                if not counter:
                    skill = {"sacrifice": "keiko", "bind": "ryu", "mice": "jerry"}.get(
                        "mice" if kind == "mice" else e.get("visual")
                    )
                    if skill:
                        technique = CARDS[skill].ability
                receiver = key if counter else e["target"]
                evasion = cinema.reaction(rest, receiver)
                caption = e.get("caption", technique)
                name = ("Ответ  /  " if counter else "") + d.name
                if evasion and (self.preview or self.age >= (1.61 if counter else 0.94)):
                    name = CARDS[receiver].name
                    caption = CARDS[
                        {"hydrate": "kitsu", "invisible": "shu", "bind": "ryu"}.get(evasion, receiver)
                    ].ability
                u.text(name, 720, 684, 20, GOLD, True, width=715)
                u.text(caption, 720, 729, 27, IVORY, True, width=774)
            elif kind == "bonus":
                u.wrap(CARDS[key].description, 331, 683, 778, 19, IVORY, 24)
            elif kind == "summon":
                u.text(CARDS[key].name, 720, 707, 26, IVORY, True)
        if small:
            u.button("Развернуть", (968, 694, 191, 51), "expand")
            u.button("Пропустить", (1178, 694, 196, 51), "skip")
        else:
            u.button("К карте" if self.preview else "Пропустить", (1147, 713, 233, 54), "skip")

        if not small and a.game and not a.game.get("reason"):
            u.shade((617, 3, 206, 74), 191)
            clock(u, a.game, 720, 39)
        if under is not None:
            focus = (x, y) if a.scene == "board" and p >= 0 else None
            reveal(u, under, progress, focus)
