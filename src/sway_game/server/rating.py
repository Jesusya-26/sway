"""Calculate symmetric rating changes from scored outcomes and time-weighted opponent history."""

from collections.abc import Iterable
from math import sqrt


def pair_factor(history: Iterable[dict], a: int, b: int, now: float) -> float:
    """Reduce rating transfers for concentrated, one-sided series between two players.

    The caller excludes the current match and unscored games. Historical participation decays
    with a seven-day half-life, and the win difference also accounts for result weight.
    """
    games = shared = lead = 0.0
    for row in history:
        weight = 2 ** (-max(0, now - row["finished"]) / 604800)
        pair = {row["a"], row["b"]}
        if pair == {a, b}:
            shared += weight
            games += 2 * weight
            if row["winner"] is not None:
                lead += weight * row["weight"] * (1 if row["winner"] == a else -1)
        elif a in pair or b in pair:
            games += weight
    concentration = 2 * shared / games if games else 0
    return 1 / sqrt(1 + concentration * max(0, abs(lead) - 1))


def change(a: float, b: float, result: float, factor: float, weight: float) -> float:
    """Return the first player's signed Elo change after pair and match weighting.

    Use a result of one for a win, one half for a draw and zero for a loss. Apply the opposite
    delta to the other player.
    """
    expected = 1 / (1 + 10 ** ((b - a) / 400))
    return 32 * (result - expected) * factor * weight


def match_weight(reason: str, round_no: int, loser_actions: int) -> float:
    """Exclude unscored outcomes and discount early surrenders and inactive technical losses."""
    if reason in ("abandoned", "error"):
        return 0
    if reason == "surrender" and round_no <= 2:
        return 0.25
    if reason in ("idle", "disconnect") and not loser_actions:
        return 0.25
    return 1
