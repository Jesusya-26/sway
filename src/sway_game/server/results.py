"""Write a complete server-side result and its zero-sum rating transfer in one transaction."""

import time
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from sway_game.core.models import GameState
from sway_game.server.rating import change, match_weight, pair_factor


@dataclass(frozen=True)
class MatchResult:
    """Bind the final game to its two ordered seats and original match identifier.

    The room defers rematches until this transaction succeeds, so the state
    remains terminal throughout the write and any retry.
    """

    match_id: str
    ids: tuple[int, int]
    ranked: bool
    state: GameState
    duration: int

    def __post_init__(self) -> None:
        """Reject missing outcomes or ambiguous seats before opening a database connection."""
        if not self.state.reason or len(self.ids) != 2 or self.ids[0] == self.ids[1]:
            raise ValueError("A completed match requires two distinct seats and an outcome")

    @property
    def winner(self) -> int | None:
        """Translate the winning village to its account, keeping draws and abandonments null."""
        side = self.state.winner
        return None if side is None else self.ids[side]

    @property
    def weight(self) -> float:
        """Determine scoring eligibility from the outcome and the losing seat's activity."""
        side = self.state.winner
        actions = 0 if side is None else self.state.players[1 - side].stats["actions"]
        return match_weight(self.state.reason, self.state.round, actions)

    def save(self, db) -> dict:
        """Lock both players in a consistent order, then write once or verify a retry."""
        ratings = {
            row["id"]: row["rating"]
            for row in db.execute(
                "SELECT id, rating FROM players WHERE id IN (%s, %s) ORDER BY id FOR UPDATE", self.ids
            )
        }
        now = time.time()
        inserted = db.execute(
            """INSERT INTO matches (id, a, b, ranked, finished, duration, rounds, winner, reason, weight)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING RETURNING id""",
            (
                self.match_id,
                *self.ids,
                self.ranked,
                now,
                self.duration,
                self.state.round,
                self.winner,
                self.state.reason,
                self.weight,
            ),
        ).fetchone()
        if inserted:
            self._participants(db)
            if self.ranked and self.weight:
                self._transfer(db, ratings, now)
        else:
            self._verify_retry(db)
        receipts = db.execute(
            """SELECT h.player, h.before, h.delta, h.factor, m.weight
               FROM rating_history h JOIN matches m ON m.id=h.match_id WHERE h.match_id=%s""",
            (self.match_id,),
        )
        return {row.pop("player"): row for row in receipts}

    def _verify_retry(self, db) -> None:
        """Never return another match's receipts for a conflicting identifier."""
        existing = db.execute(
            """SELECT 1 FROM matches WHERE id=%s AND a=%s AND b=%s AND ranked=%s
               AND winner IS NOT DISTINCT FROM %s AND reason=%s AND rounds=%s
               AND duration=%s AND weight=%s""",
            (
                self.match_id,
                *self.ids,
                self.ranked,
                self.winner,
                self.state.reason,
                self.state.round,
                self.duration,
                self.weight,
            ),
        ).fetchone()
        if not existing:
            raise ValueError("Match ID already belongs to a different result")

    def _participants(self, db) -> None:
        """Record both perspectives, including unranked games that have no rating receipt."""
        for side, uid in enumerate(self.ids):
            player = self.state.players[side]
            result = "draw" if self.winner is None else "win" if self.winner == uid else "loss"
            db.execute(
                """INSERT INTO match_participants (match_id, player, village, points, stats, result)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (self.match_id, uid, side, player.points, Jsonb(dict(player.stats)), result),
            )

    def _transfer(self, db, ratings: dict[int, float], now: float) -> None:
        """Apply one signed transfer based on pre-match ranks and earlier scored games."""
        a, b = self.ids
        history = db.execute(
            """SELECT a,b,winner,weight,finished FROM matches WHERE id<>%s AND ranked
               AND weight>0 AND (a IN (%s,%s) OR b IN (%s,%s))""",
            (self.match_id, a, b, a, b),
        )
        factor = pair_factor(history, a, b, now)
        score = 0.5 if self.winner is None else int(self.winner == a)
        delta = change(ratings[a], ratings[b], score, factor, self.weight)
        db.execute(
            """UPDATE players SET last_rank=l.position FROM leaderboard l
               WHERE players.id=l.id AND players.id IN (%s,%s)""",
            self.ids,
        )
        for uid, diff in ((a, delta), (b, -delta)):
            db.execute(
                """INSERT INTO rating_history (match_id, player, before, delta, factor)
                   VALUES (%s,%s,%s,%s,%s)""",
                (self.match_id, uid, ratings[uid], diff, factor),
            )
            db.execute(
                """UPDATE players SET rating=rating+%s, peak=greatest(peak,rating+%s),
                   rated=rated+1, wins=wins+%s WHERE id=%s""",
                (diff, diff, int(self.winner == uid), uid),
            )
