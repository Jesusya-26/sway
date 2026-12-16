"""Card choreography for the field, spectator inset and collection theatre."""

from math import cos, pi, sin, tau

import pygame as pg

from sway_game.client import motifs
from sway_game.client.resources import portrait
from sway_game.client.squadron import airshow, fly
from sway_game.client.ui import BRASS, GOLD, IVORY, NIGHT, ROSE, TEAL
from sway_game.client.vfx import COLORS, CREAM, LILAC, MINT, SKY, SUN, Stage, clamp, ease, polar
from sway_game.content import CARDS


def card(s, key, x, y, width=219, edge=BRASS, broken=0):
    """Draw a scaled portrait, optionally split for a defeat effect, and return its bounds."""
    w = width * s.scale
    h = w * 1.45
    b = (s.x + x * s.scale - w / 2, s.y + y * s.scale - h / 2, w, h)
    if broken <= 0:
        s.u.picture(key, b, edge)
        return b
    rect = s.u.box(b)
    image = portrait(key, rect.size)
    for i in range(48):
        row, col = divmod(i, 6)
        k = clamp(broken * 1.5 - row * 0.065)
        tile = pg.Rect(col * rect.w // 6, row * rect.h // 8, rect.w // 6 + 1, rect.h // 8 + 1)
        if k > 0.02:
            tile.inflate_ip(-round(tile.w * k), -round(tile.h * k))
        pos = (
            rect.x + tile.x + s.px(140) * sin(i * 81) * k,
            rect.y + tile.y - s.px(171) * k * (1 + sin(i * 311) * 0.65),
        )
        if k < 0.97:
            s.screen.blit(image, pos, tile)
            if k > 0.2:
                pg.draw.circle(s.screen, SUN, pos, s.px(2))
    return b


def tag(s, text, x, y, col=IVORY):
    """Fit a short reaction or damage caption to its backing above the stage."""
    w = clamp(len(text) * 12 / 244) * 184 + 70
    if s.scale < 0.7:
        w = max(158, w)
    a = s.x + x * s.scale
    b = s.y + y * s.scale
    h = max(35, 47 * s.scale)
    s.u.rect((a - w * s.scale / 2, b - h / 2, w * s.scale, h), NIGHT)
    s.u.text(text, a, b, max(19, 24 * s.scale), col, True, width=w * s.scale - 6)


DODGES = {"invisible": "Невидимка", "hydrate": "Гидратация", "bind": "Без урона"}


def reaction(rest, key):
    """Find the recorded dodge visual for the specified character, including copied skills."""
    for v in rest:
        if v["kind"] == "dodge" and v["actor"] == key:
            return v.get("visual") or {"shu": "invisible", "kitsu": "hydrate", "ryu": "bind"}.get(
                key, "evade"
            )
    return ""


def fog_targets(rest, main):
    """The first impact is the direct hit. Repeated clone portraits are distinct targets."""
    victims = []
    for j, v in enumerate(rest):
        if v["kind"] == "hit" and v["actor"] == "akemi":
            target = v["target"]
        elif v["kind"] == "dodge" and v["actor"] != "akemi":
            target = v["actor"]
        else:
            continue
        next_event = rest[j + 1] if j + 1 < len(rest) else {}
        dead = next_event.get("kind") == "death" and next_event["actor"] == target
        victims.append((target, v, dead))
    if victims and victims[0][0] == main:
        return victims[0][2], victims[1:]
    return False, victims


def duel(s: Stage, e, rest, age):
    """Render a timed attack, reply or healing sequence using only confirmed consequences.

    The event supplies the participants and the remaining journal entries determine reactions,
    movement and deaths without simulating another combat round.
    """
    DuelFrame(e, rest, age).draw(s)


class DuelFrame:
    """Resolve the shared timing and recorded reactions for one rendered combat frame.

    Both portraits, the technique and the captions consume the same observations.
    Local camera motion must not change the stage used by surrounding overlays.
    """

    def __init__(self, event: dict, effects: list[dict], age: float):
        """Identify the attack and any confirmed reply before placing either portrait."""
        self.event = event
        self.rest = effects
        self.age = age
        self.keys = (event["actor"], event["target"])
        self.phase = (age - 0.68) / 0.65
        self.special = event.get("visual", "")
        self.mice = event["kind"] == "mice"
        self.heal = event["kind"] == "heal"
        self.dodge = [reaction(effects, key) for key in self.keys]
        self.reply = any(
            (v["kind"] == "hit" and v["actor"] == self.keys[1] and v["target"] == self.keys[0])
            or (v["kind"] == "dodge" and v["actor"] == self.keys[0])
            for v in effects
        )

    def draw(self, stage: Stage) -> None:
        """Draw both participants, then layer the appropriate confirmed action on top."""
        s = self._camera(stage)
        for i, key in enumerate(self.keys):
            self._participant(s, i, key)
        if self.mice:
            airshow(s, self.age)
            if self.age > 2.21:
                tag(s, "Стойкость ↓", 256, 151, SUN)
        elif self.heal:
            self._healing(s)
        else:
            self._strike(s, 0)
            if self.reply:
                self._strike(s, 1)
            self._consequences(s)

    def _camera(self, s: Stage) -> Stage:
        """Offset only this frame on impact, leaving heals, fog and evasion steady."""
        attacker = int(self.phase >= 1)
        if self.heal or self.dodge[1 - attacker] or self.keys[attacker] == "akemi":
            return s
        if self.mice:
            pulse = max(0.0, *(1 - abs(self.age - k) / 0.14 for k in (1.41, 1.78, 2.14)))
        else:
            pulse = max(
                0.0,
                1 - abs(self.phase - 0.54) / 0.15,
                (1 - abs(self.phase - 1.54) / 0.15) if self.reply else 0,
            )
        return Stage(
            s.u,
            s.x + 7 * pulse * sin(self.age * 121) * s.scale,
            s.y + 5 * pulse * cos(self.age * 97) * s.scale,
            s.scale,
        )

    def _participant(self, s: Stage, i: int, key: str) -> None:
        """Apply lunge, displacement and reaction timing to the attacker or defender."""
        direction = 1 - 2 * i
        color = COLORS[key]
        step = clamp(self.phase - i) if i == 0 or self.reply else 0
        recoil = clamp((self.phase - (1 - i) - 0.37) * 1.6) if i == 1 or self.reply else 0
        if self.mice or self.heal:
            step = recoil = 0
        close = CARDS[key].tech in ("Кендзюцу", "Тайдзюцу")
        lunge = (116 if close else 43) * sin(pi * step) ** 2
        evade = sin(pi * recoil)
        x = direction * (-256 + lunge - (0 if self.dodge[i] else 20) * evade)
        y = -17 * sin(pi * step)
        if self.special == "bind" and i:
            x = 256
            y = 40 * ease((self.phase - 0.44) * 3)
        pushed = any(v["kind"] == "push" and v["actor"] == key for v in self.rest)
        if pushed:
            launch = ease((self.age - (1.14 if i else 1.77)) / 0.74)
            x -= direction * 658 * launch
            y -= 75 * sin(pi * launch)
            if launch:
                for n in range(7):
                    s.line(
                        (x, y + 34 * (n - 3)), (x + direction * (122 + n * 11), y + 34 * (n - 3)), SUN, 2
                    )
        t = clamp((self.phase - (1 - i) - 0.07) / (0.97 if i and self.reply else 1.65))
        if self.dodge[i] == "invisible" and 0 < t < 1:
            motifs.vanish(s, key, x, y, t, -direction)
            return
        if self.dodge[i] == "hydrate" and 0 < t < 1:
            motifs.hydrate(s, key, x, y, t)
            return
        if self.dodge[i] == "bind" and 0 < t < 1:
            y += 52 * sin(pi * t)
        s.glow(x, y, 196, color)
        dead = any(v["kind"] == "death" and v["actor"] == key for v in self.rest)
        if self.keys[1 - i] == "akemi" and not self.heal and not self.mice:
            dead, _ = fog_targets(self.rest, key)
        broken = clamp((self.age - 1.98) / 0.63) if dead else 0
        old = s.screen.get_clip()
        if self.special == "bind" and i or self.dodge[i] == "bind":
            crop = old.copy()
            crop.height = max(0, s.xy(0, 160)[1] - old.top)
            s.screen.set_clip(old.clip(crop))
        try:
            box = card(s, key, x, y, 219, color, broken)
        finally:
            s.screen.set_clip(old)
        if not self.dodge[i] and 0.02 < recoil < 0.57:
            s.u.shade(box, round(88 * evade), ROSE)
        if dead and broken:
            s.sparks(x, y, broken, SUN, 110, 24, -155)
        if self.special == "bind" and i and self.phase > 0.44 and not dead:
            motifs.earth(s, x, 0, self.phase - 0.44)

    def _healing(self, s: Stage) -> None:
        """Show the confirmed health gain and draw chakra only when it was restored."""
        t = clamp((self.age - 0.21) / 1.33)
        target = 256
        s.ribbon((-173, 0), (target, 0), -105 * sin(pi * t), 16, MINT)
        if self.special == "chakra":
            s.ribbon((-173, 0), (target, 0), 105 * sin(pi * t), 10, SKY)
            if t > 0.53:
                tag(s, "+1 чакра", target, 199, SKY)
        s.ring(target, 0, 131 * sin(pi * t), t * 3, MINT, 12)
        for j in range(22):
            p = (j / 22 + t) % 1
            x = target + sin(11 * j) * 104
            y = 135 - 285 * p
            size = sin(p * pi) * 11
            s.line((x - size, y), (x + size, y), MINT, 4)
            s.line((x, y - size), (x, y + size), MINT, 4)
        s.glow(target, 0, 121 * sin(pi * t), "#53b394")
        if t > 0.35:
            tag(s, f"+{self.event['value']} ХП", target, 147, TEAL)

    def _strike(self, s: Stage, i: int) -> None:
        """Draw a strike and its damage, dodge or push caption from the match journal."""
        key, other = self.keys[i], self.keys[1 - i]
        step = self.phase - i
        if key == "akemi":
            self._fog(s, i, step, other)
        else:
            s.strike(key, 1 - 2 * i, step, self.special if i == 0 else "", bool(self.dodge[1 - i]))
        hit = next(
            (v for v in self.rest if v["kind"] == "hit" and v["actor"] == key and v["target"] == other),
            None,
        )
        pushed = any(v["kind"] == "push" and v["actor"] == other for v in self.rest)
        if pushed and step > 1.17:
            tag(s, "Отброшен", (1 - 2 * i) * 256, 0, SUN)
        if step > 0.51 and (hit or self.dodge[1 - i]):
            tag(
                s,
                f"−{hit['value']} ХП" if hit else DODGES.get(self.dodge[1 - i], "Уклонение"),
                (1 - 2 * i) * 256,
                173 - 28 * ease((step - 0.5) * 3),
                TEAL if self.dodge[1 - i] else ROSE,
            )

    def _fog(self, s: Stage, i: int, step: float, other: str) -> None:
        """Render secondary victims separately, even when two clones share a portrait."""
        _, victims = fog_targets(self.rest, other)
        for j, (k, v, dead) in enumerate(victims[:2]):
            if step < 0.24:
                continue
            sign = 1 - 2 * i
            px = sign * (458 + 56 * (1 - ease((step - 0.24) * 3.1)))
            py = (j - (len(victims) - 1) / 2) * 209
            card(s, k, px, py - 16, 100, LILAC, clamp((self.age - 1.98) / 0.63) if dead else 0)
            if step > 0.55:
                tag(s, f"−{v['value']} ХП" if v["kind"] == "hit" else "Уклонение", px, py + 74, ROSE)
        motion = sin(pi * clamp(step))
        source = ((1 - 2 * i) * (-256 + 43 * motion**2) - 74, 39 - 17 * motion)
        motifs.fog(s, 1 - 2 * i, step / (1.9 if i or not self.reply else 1.49), bool(victims), source)

    def _consequences(self, s: Stage) -> None:
        """Time the post-impact boost, deck loss and movement lock indicators."""
        if self.phase >= 0.58 and self.dodge[1] == "invisible":
            tag(s, "+4 к удару", 256, 198, CREAM)
        if self.phase >= 1.58 and self.dodge[0] == "invisible":
            tag(s, "+4 к удару", -256, 198, CREAM)
        if self.age > 1.91:
            if any(v["kind"] == "burn" for v in self.rest):
                back(s, 0, -12, 100, 1 - ease((self.age - 1.91) / 0.72))
                s.fire(45, -25, self.age, 1)
                tag(s, "Шакутон", 0, 119, SUN)
            if self.special == "bind" and not any(
                v["kind"] == "death" and v["actor"] == self.keys[1] for v in self.rest
            ):
                tag(s, "Обездвижен", 0, 10, SUN)


def back(s, x, y, w, amount=1):
    """Face down throughout, including when a random bonus burns."""
    if amount <= 0:
        return
    cx = s.x + x * s.scale
    cy = s.y + y * s.scale
    width = w * s.scale
    s.u.rect((cx - width / 2, cy - width * 0.72, width, width * 1.44 * amount), "#551d31", GOLD, 2)
    if amount > 0.74:
        s.u.seal(cx, cy, width * 0.25, GOLD)


def reveal(s: Stage, key, t):
    """Individual bonus emblems and the summoned ally's entrance."""
    r = ease(t * 4)
    h = sin(t * pi)
    y = 145 * (1 - r) - 7 * h
    color = {
        "bar": SUN,
        "himera": LILAC,
        "tsunami": motifs.PINK,
        "king_mouse": SUN,
        "ren": "#ed6284",
        "hymn": SUN,
        "turtle": SKY,
        "kin": motifs.PINK,
        "true_medic": MINT,
        "ambitions": "#ff552e",
        "i_leave": LILAC,
        "kubi": MINT,
        "vashte": SKY,
    }[key]
    s.glow(0, 0, 344 * h, color)
    s.ring(0, 0, r * (199 + 21 * h), t * 1.5, color, 12)
    if key == "turtle":
        for i in (-2, -1, 1, 2):
            x = i * 191 * ease(t * 2.7)
            card(s, "clone", x, 48 + 17 * abs(i) + 10 * sin(i + t * 9), 129, SKY)
            s.glow(x, 151, 78, SKY)
    for side in (-1, 1):
        x = side * 277 * r
        if key == "bar":
            for j in range(17):
                p = (j / 17 + t) % 1
                s.dot(x + sin(j * 3 + t * 4) * 80, 165 - p * 310, (4 + j % 9) * sin(pi * p), SUN, 2)
            for j in (-1, 1):
                s.dot(x + j * 37, 0, 49, SUN, 3)
            s.star(x, 0, 24 * h)
            if t > 0.32:
                tag(s, "+1 рядом", x, 114, CREAM)
        elif key == "himera":
            if side < 0:
                card(s, "hiruko", x, 0, 123, LILAC)
            else:
                back(s, x, 0, 123)

            s.spiral(x, 0, t * side, LILAC, 3)
            s.ring(x, 0, 115, -2 * t, LILAC, 3)
        elif key in ("tsunami", "kin"):
            if key == "kin":
                if side < 0:
                    card(s, "benkei", -317, 27, 122, GOLD)
                else:
                    for j in (-1, 0, 1):
                        s.line((317 + j * 47 - 18, 52), (317 + j * 47, 27), SUN, 5)
                        s.line((317 + j * 47 + 18, 52), (317 + j * 47, 27), SUN, 5)
            elif side < 0:
                card(s, "akemi", -317, 27, 122, LILAC)
            else:
                flip = abs(1 - 2 * ease((t - 0.33) * 3.5))
                card(s, "iketani" if t > 0.5 else "kentaru", 317, 27, 122 * flip, GOLD)
            motifs.affection(s, t, side, key == "tsunami" and side < 0)
        elif key == "king_mouse":
            if side < 0:
                card(s, "jerry", x, 24 * (1 - r), 148, GOLD)
                if t > 0.32:
                    tag(s, "В резерв", x, 139, CREAM)
            else:
                fly(s, x, 40 * sin(t * tau), t, 0, side * 17, 0.76, 0)
        elif key == "ren":
            for j in range(4):
                xx = x + ((t * 1.3 + j / 4) % 1 - 0.5) * 151
                s.line((xx - 34, -39), (xx, 0), MINT if side < 0 else color, 5)
                s.line((xx - 34, 39), (xx, 0), MINT if side < 0 else color, 5)
            if t > 0.29:
                tag(s, "Коноха" if side < 0 else "В резерв Ивы", x, 118, MINT if side < 0 else ROSE)
        elif key == "hymn":
            for j in range(3):
                s.dot(x, 0, 125 * ((t + j / 3) % 1), SUN, 3)
            s.poly([(x - 65, -89), (x, -65), (x + 65, -89), (x + 57, 24), (x, 85), (x - 57, 24)], "#823d2d")
            s.poly([(x - 65, -89), (x, -65), (x + 65, -89), (x + 57, 24), (x, 85), (x - 57, 24)], SUN, 4)
            tag(s, "+1 стойкость", x, 0, CREAM)
        elif key == "true_medic":
            s.chains(x + side * 100, 0, t, side)
            s.line((x, -50), (x, 50), MINT, 15)
            s.line((x - 50, 0), (x + 50, 0), MINT, 15)
        elif key == "ambitions":
            if side < 0:
                card(s, "keiko", x, 0, 143, ROSE, ease((t - 0.32) * 1.8))
            else:
                back(s, x, 0, 143, 1 - ease((t - 0.32) * 1.8))
            s.sparks(x, 0, t, SUN, 137, 33, -92)
        elif key == "i_leave":
            if side > 0:
                back(s, x, 0, 127, 1 - ease((t - 0.32) * 1.7))
            else:
                card(s, "hiruko", x, 0, 130, LILAC)
            for j in range(12):
                xx = x + side * sin(j * 4) * 103
                yy = ((j * 74 + t * 222) % 320) - 160
                s.poly([(xx - 12, yy), (xx + 4, yy - 27), (xx + 14, yy - 17), (xx + 1, yy + 11)], LILAC)
        elif key == "kubi":
            for j in range(3):
                s.poly([polar(x, 0, 54 + j * 22, t * side + i * tau / 6) for i in range(6)], MINT, 3)
        elif key == "vashte":
            s.water(x, 56 * sin(pi * t), t, side, "pashke")
    card(s, key, 0, y, 237, GOLD)
    s.sparks(0, 0, t, color, 342, 59, 46)
    if t > 0.26 and key in ("kin", "tsunami"):
        left, right = (
            ("Бенкей", "+1 к урону")
            if key == "kin"
            else ("Призыв закрыт", "Икетани" if t > 0.5 else "Кентару")
        )
        tag(s, left, -317, 163, motifs.PINK)
        tag(s, right, 317, 163, CREAM)
    if t < 0.34:
        s.line((-118, y - 164 + 328 * r), (118, y - 164 + 328 * r), CREAM, 3)
        s.glow(0, y - 164 + 328 * r, 135, SUN)


def ability(s: Stage, e, t):
    """Choose the visual for the committed ability and render it at normalized time t."""
    key = e["actor"]
    visual = e.get("visual") or key
    target = e.get("target")
    h = sin(pi * t)
    x = 202 if target else 0
    card(s, key, -x, 0, 209, GOLD)
    if target:
        card(s, target, x, 0, 209, SKY)
    if visual in ("owl", "hawk"):
        s.wing(400 * ease(t) - 200, -93 * h, 147, t, SKY if visual == "owl" else SUN, visual == "owl")
        if t > 0.42:
            tag(s, "+2 скорости" if visual == "owl" else "Уход за 1 скорость", x, 155, CREAM)
    elif visual == "copy":
        s.ribbon((-196, 24), (196, 24), 98 * sin(t * tau), 23, LILAC)
        s.spiral((1 - 2 * ease(t)) * 196, 0, t, LILAC, 5)
    elif visual == "hiruko":
        for j in range(3):
            back(s, 298 + 6 * j, 7 * j, 131)
        px = 107 + 191 * ease(t * 1.45)
        back(s, px, -98 * h, 131)
        s.spiral(px, -98 * h, t, LILAC, 3)
        tag(s, "Ловушка", 306, 154, LILAC)
    elif visual == "benkei":
        tag(s, "Урон  −2", x, 167, ROSE)
        for i in (-1, 1):
            for j in range(3):
                y = 100 * ((t * 2 + j / 3) % 1) - 45
                s.line((x + i * 150 - 24, y - 17), (x + i * 150, y + 7), SUN, 6)
                s.line((x + i * 150 + 24, y - 17), (x + i * 150, y + 7), SUN, 6)
    else:
        s.ring(x, 0, 153 * h, t * 3, COLORS[key])
        s.sparks(x, 0, t, COLORS[key], 227)
