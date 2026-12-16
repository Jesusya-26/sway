"""Streaming score, sparse automatic dialogue and dedicated effects channels."""

from __future__ import annotations

import logging
import math
import random
from collections import deque
from functools import lru_cache

import pygame as pg

from sway_game.client.resources import ASSETS

SCORE = ASSETS / "score"
VOICE_GAP = 27.0
ACTOR_GAP = 82.0
DIALOGUE_LIMIT = 3.65
MIX = {"music": 0.92, "effects": 0.83, "voices": 0.74}
VILLAGE_KEYS = ("konoha", "iva")
ALIASES = {"king_mouse": "king_of_mouse", "ambitions": "death_keiko"}
EFFECTS = {
    "move": "move",
    "push": "move",
    "heal": "heal",
    "council": "council",
    "ability": "reveal",
    "bonus": "reveal",
    "summon": "reveal",
}
logger = logging.getLogger(__name__)


@lru_cache(maxsize=24)
def clip(folder, name):
    """Load and cache a decoded Ogg clip from a named score subdirectory."""
    return pg.mixer.Sound(str(SCORE / folder / (name + ".ogg")))


@lru_cache(maxsize=80)
def takes(key):
    """Return existing base and alternate voice takes for a recording stem."""
    return tuple(name for name in (key, key + "1") if (SCORE / "voices" / (name + ".ogg")).is_file())


@lru_cache(maxsize=30)
def samples(key):
    """The collection can play long takes that would interrupt an action in a match."""
    keys: tuple[str, ...] = (ALIASES.get(key, key), "attack_" + key, "heal_" + key, "death_" + key)
    if key == "akito":
        keys += ("owl",)
    return tuple(n for k in keys for n in takes(k))


class Audio:
    """Mix a looping score, effects and a single prioritized speech channel.

    The game loop supplies elapsed time and committed events. Playback remains optional when no
    SDL audio device can be initialized.
    """

    def __init__(self, options):
        """Bind live preferences, reset dialogue timers and reserve the available mixer channels."""
        self.opts = options
        self.current = ""
        self.envelope = 0.0
        self.duck = 1.0
        self.now = 0.0
        self.next_voice = 0.0
        self.actor_ready: dict[str, float] = {}
        self.last_effect: dict[str, float] = {}
        self.index: dict[str, int] = {}
        self.failed: set[str] = set()
        self.enabled = bool(pg.mixer.get_init())
        self.in_match = False
        self.announced: set[int] = set()
        self.pending: deque[tuple[str, str]] = deque()
        self.line = ""
        if self.enabled:
            self.speech, self.action, self.interface, self.accent = (pg.mixer.Channel(i) for i in range(4))

    def level(self, k):
        """Clamp a user volume setting and apply the channel's mix coefficient."""
        return MIX[k] * min(1, max(0, self.opts[k]))

    @property
    def speaking(self):
        """Report whether the shared speech channel is currently occupied."""
        return self.enabled and self.speech.get_busy()

    def effect_level(self, channel):
        """Duck action effects during speech while leaving menu and timer cues audible."""
        # Keep the timer and menu audible, leave space for speech during a hit.
        scale = 0.4 + 0.6 * self.duck if channel is self.action else 1.0
        return self.level("effects") * scale

    def stop_voice(self):
        """Fade the active voice without discarding pending announcements."""
        if self.speaking:
            self.speech.fadeout(105)

    def stop_action(self):
        """Fade transient combat sounds while preserving prioritized announcements."""
        if self.enabled:
            if self.line not in ("intro", "bonus", "lead", "start", "result"):
                self.stop_voice()
            self.action.fadeout(100)

    def handoff(self) -> None:
        """Stop bonus lines at local handoff while preserving announcements."""
        self.pending = deque(pair for pair in self.pending if pair[0] != "bonus")
        if self.line == "bonus":
            if self.enabled:
                self.speech.stop()
            self.line = ""

    def silence(self):
        """Discard queued lines and fade the current voice when commentary is disabled."""
        self.pending.clear()
        self.line = ""
        self.stop_voice()

    def new_match(self, first=None):
        """Reset once-per-match announcements and optionally introduce the opening village."""
        self.silence()
        self.stop_action()
        self.announced.clear()
        self.actor_ready.clear()
        self.next_voice = self.now + 2.0
        self.effect("start")
        if first is not None:
            self.enqueue("start", random.choice((VILLAGE_KEYS[first], VILLAGE_KEYS[first] + "1")))

    def enqueue(self, category, name):
        """Schedule a line according to category, retaining bonuses ahead of results."""
        if not (self.enabled and self.opts["voices"] and self.opts["commentary"]):
            return
        if category == "result":
            self.pending = deque(pair for pair in self.pending if pair[0] == "bonus")
            if self.line != "bonus":
                self.stop_voice()
        if category == "bonus":
            # Keep each reward when the animation queue is accelerated.
            self.pending.insert(sum(kind == "bonus" for kind, _ in self.pending), (category, name))
            if self.line in ("dialogue", "preview"):
                self.stop_voice()
        else:
            self.pending.append((category, name))
        self.pump()

    def pump(self):
        """Start the next queued line only when the speech channel is free."""
        if not self.speaking and self.pending:
            category, name = self.pending.popleft()
            folder = "announcer" if category in ("start", "lead", "result") else "voices"
            if self._say(name, folder=folder):
                self.line = category

    def observe(self, game, fresh, silent):
        """Consume newly visible events and announce each village's first substantial lead.

        Silent synchronization advances lead tracking without replaying speech.
        """
        for event in fresh:
            if not silent and (event["kind"] == "bonus" or event.get("entry")):
                key = event["actor"]
                choices = takes(ALIASES.get(key, key))
                if choices:
                    self.enqueue("bonus" if event["kind"] == "bonus" else "intro", random.choice(choices))
        if not game or game["reason"]:
            return
        first, second = game["players"]
        score = first["points"] - second["points"]
        strength = (
            first["base"]
            - second["base"]
            + sum(1 if card["owner"] == 0 else -1 for card in game["cards"] if card["point"] != -1)
        )
        # Match the original strict thresholds. In a split lead prioritise points.
        diff = score if abs(score) > 35 else strength if abs(strength) > 3 else 0
        if diff:
            side = int(diff < 0)
            if side not in self.announced and not silent:
                self.enqueue("lead", VILLAGE_KEYS[side] + "_lead")
            self.announced.add(side)

    def result(self, winner):
        """End combat audio and queue the winning village or draw announcement."""
        self.stop_action()
        self.effect("end")
        self.enqueue("result", "draw" if winner is None else VILLAGE_KEYS[winner] + "_win")

    def update(self, in_match, dt):
        """Advance speech, volume envelopes and the appropriate looping score by dt seconds."""
        if not self.enabled:
            return
        self.now += dt
        if self.in_match and not in_match:
            self.silence()
            self.stop_action()
            self.accent.fadeout(420)
        self.in_match = in_match
        if not self.opts["voices"]:
            self.pending.clear()
            self.speech.stop()
        elif self.opts["commentary"]:
            self.pump()
        self.speech.set_volume(self.level("voices"))
        target = 0.43 if self.speaking else 1.0
        self.duck += (target - self.duck) * (1 - math.exp(-dt / (0.072 if target < self.duck else 0.48)))
        for channel in (self.action, self.interface, self.accent):
            channel.set_volume(self.effect_level(channel))
        theme = "crossing" if in_match else "dusk"
        self._score(theme, min(dt, 0.1))

    def _score(self, theme, dt):
        """One stream for all match scenes. Change the loop only at zero gain."""
        if theme in self.failed:
            return
        music = pg.mixer.music
        if self.current and self.current != theme:
            self.envelope = max(0, self.envelope - dt / 0.86)
        try:
            if self.current != theme and self.envelope == 0:
                music.load(str(SCORE / (theme + ".ogg")))
                music.set_volume(0)
                music.play(-1)
                self.current = theme
            if self.current == theme:
                self.envelope = min(1.0, self.envelope + dt / 1.48)
            curve = self.envelope**2 * (3 - 2 * self.envelope)
            music.set_volume(self.level("music") * self.duck * curve)
        except (pg.error, OSError):
            self.failed.add(theme)
            self.current = ""
            self.envelope = 0.0
            logger.exception("Could not load score %s", theme)

    def effect(self, name):
        """Choose the effect channel, rate-limit repeated sounds and remember failed assets."""
        if not self.enabled or not self.opts["effects"] or name in self.failed:
            return
        if self.now - self.last_effect.get(name, -10) < (0.28 if name == "move" else 0.095):
            return
        channel = (
            self.interface
            if name in ("tick", "select")
            else self.accent
            if name in ("start", "end", "council")
            else self.action
        )
        try:
            channel.set_volume(self.effect_level(channel))
            channel.play(clip("fx", name))
            self.last_effect[name] = self.now
        except (pg.error, OSError):
            self.failed.add(name)
            logger.exception("Could not play effect %s", name)

    def preview(self, key):
        """Cycle through a card's available recordings or stop an active preview on a second click."""
        choices = samples(key)
        if not choices or not self.enabled or not self.opts["voices"]:
            return
        if self.speech.get_busy():
            self.stop_voice()
            return
        i = self.index.get(key, 0)
        self._say(choices[i % len(choices)])
        self.line = "preview"
        self.index[key] = i + 1

    def _say(self, name, automatic=False, folder="voices"):
        """Play one recording and report success, limiting long clips only for automatic dialogue."""
        if name in self.failed:
            return False
        try:
            sound = clip(folder, name)
            if automatic and sound.get_length() > DIALOGUE_LIMIT:
                return False
            self.speech.set_volume(self.level("voices"))
            self.speech.play(sound, fade_ms=15)
            return True
        except (pg.error, OSError):
            self.failed.add(name)
            logger.exception("Could not play take %s", name)
            return False

    def dialogue(self, kind, actor):
        """Choose an eligible actor line subject to both global and character cooldowns."""
        if not self.enabled or not self.opts["voices"] or not self.opts["commentary"]:
            return
        if (
            self.now < self.next_voice
            or self.now < self.actor_ready.get(actor, 0)
            or self.pending
            or self.speech.get_busy()
        ):
            return
        prefix = {"battle": "attack_", "mice": "attack_", "heal": "heal_"}.get(kind)
        if prefix is None:
            return
        choices = list(takes(prefix + actor))
        random.shuffle(choices)
        if any(self._say(name, True) for name in choices):
            self.line = "dialogue"
            self.next_voice = self.now + VOICE_GAP
            self.actor_ready[actor] = self.now + ACTOR_GAP

    def cue(self, event, extra, before, after, *, fast=False):
        """Trigger sounds whose onset falls within the current animation time interval.

        Use confirmed hit and dodge events to decide whether a counterattack was actually
        shown.
        """
        kind = event["kind"]
        actor = event["actor"]
        if before == 0:
            if kind in EFFECTS:
                self.effect(EFFECTS[kind])
            if not fast:
                self.dialogue(kind, actor)
        if kind == "mice":
            if before == 0:
                self.effect("flypast" if after < 1.0 else "reply")
        if kind != "battle":
            return
        # The transient in each sweep arrives about a quarter second after onset.
        for offset, source, target, fx in (
            (0.73, actor, event["target"], "sweep"),
            (1.33, event["target"], actor, "reply"),
        ):
            if before < offset <= after:
                dodge = any(v["kind"] == "dodge" and v["actor"] == target for v in extra)
                if dodge:
                    self.effect("dodge")
                elif fx == "sweep" or any(v["kind"] == "hit" and v["actor"] == source for v in extra):
                    self.effect(fx)

    def close(self):
        """Stop all mixer channels, release the streaming track and forget decoded clips."""
        if self.enabled:
            pg.mixer.stop()
            pg.mixer.music.stop()
            pg.mixer.music.unload()
        clip.cache_clear()
