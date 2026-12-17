"""PostgreSQL persistence. Each public operation owns a short transaction."""

import hashlib
import secrets
import time
from collections import Counter
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from sway_game.server.results import MatchResult


def digest(token: str) -> str:
    """Hash the session secret for indexed lookup without retaining its raw value."""
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    """Persist identities, match results and leaderboard data in PostgreSQL.

    Operations open short-lived connections. The server runs blocking operations away from the
    event loop so database latency does not pause unrelated matches.
    """

    def __init__(self, dsn: str):
        """Keep the connection string for later transactions without opening a connection."""
        self.dsn = dsn

    def connection(self):
        """Open a bounded-time connection returning rows indexed by column name."""
        return psycopg.connect(self.dsn, row_factory=dict_row, connect_timeout=5)

    def init(self):
        """Apply the bundled, repeatable schema before serving player requests."""
        with self.connection() as db:
            db.execute(Path(__file__).with_name("schema.sql").read_text("utf8"))

    def issue(self, uid: int) -> str:
        """Ensure the player exists and return a new 30-day secret after storing its digest."""
        token = secrets.token_urlsafe(32)
        with self.connection() as db:
            db.execute("INSERT INTO players(id) VALUES(%s) ON CONFLICT DO NOTHING", (uid,))
            db.execute("DELETE FROM sessions WHERE expires<=%s", (time.time(),))
            db.execute(
                "INSERT INTO sessions VALUES (%s,%s,%s)", (digest(token), uid, time.time() + 30 * 86400)
            )
        return token

    def session(self, token):
        """Resolve an unexpired session to its player ID or return None for an unknown digest."""
        with self.connection() as db:
            row = db.execute(
                "SELECT player FROM sessions WHERE digest=%s AND expires>%s", (digest(token), time.time())
            ).fetchone()
            return row["player"] if row else None

    def revoke(self, token):
        """Delete a single session digest without affecting other logins for the same player."""
        with self.connection() as db:
            db.execute("DELETE FROM sessions WHERE digest=%s", (digest(token),))

    def edit(self, uid, nick, avatar, photo=None, bio=None):
        """Persist the display name, case-folded uniqueness key and selected portrait atomically."""
        with self.connection() as db:
            updated = db.execute(
                """UPDATE players SET nickname=%s,nick_key=%s,avatar=%s,
                   photo=CASE WHEN avatar=%s THEN photo ELSE %s END, bio=COALESCE(%s,bio)
                   WHERE id=%s AND (%s OR avatar=%s)""",
                (
                    nick,
                    nick.casefold(),
                    avatar,
                    avatar,
                    photo,
                    bio,
                    uid,
                    photo is not None or not avatar.startswith("img-"),
                    avatar,
                ),
            )
            if not updated.rowcount:
                raise ValueError("Unknown portrait")

    def photo(self, key):
        """Return the normalized RGB buffer while it is used by a profile."""
        with self.connection() as db:
            row = db.execute(
                "SELECT photo FROM players WHERE avatar=%s AND photo IS NOT NULL LIMIT 1", (key,)
            ).fetchone()
            return row["photo"] if row else None

    def player(self, uid):
        """Read a player's public fields and rating summary, including optional rank movement."""
        with self.connection() as db:
            return self._player(db, uid)

    @staticmethod
    def _player(db, uid):
        return db.execute(
            """SELECT p.nickname,p.avatar,p.bio,p.rating,p.peak,p.rated,p.wins,l.position,
                p.last_rank-l.position AS movement FROM players p LEFT JOIN leaderboard l ON l.id=p.id WHERE p.id=%s""",
            (uid,),
        ).fetchone()

    def ranks(self, search="", offset=0):
        """Return up to twenty ranked players whose folded nickname contains the literal search."""
        with self.connection() as db:
            return db.execute(
                """SELECT nickname,avatar,rating,rated,wins,position,last_rank-position AS movement
                FROM leaderboard WHERE strpos((SELECT nick_key FROM players WHERE players.id=leaderboard.id),%s)>0 ORDER BY position LIMIT 20 OFFSET %s""",
                (search.casefold(), offset),
            ).fetchall()

    def profile(self, uid, mode="all", offset=0):
        """Combine lifetime counters and village statistics with one page of recent matches.

        Exclude unscored results, apply the mode filter before aggregation and walk the history
        chronologically to compute win streaks.
        """
        with self.connection() as db:
            profile = self._player(db, uid)
            rows = db.execute(
                """SELECT m.finished,m.ranked,m.rounds,m.reason,m.duration,m.weight,p.village,
                p.points,q.points AS rival_points,p.stats,p.result,r.nickname AS rival,h.delta FROM match_participants p
                JOIN matches m ON m.id=p.match_id JOIN match_participants q ON q.match_id=m.id AND q.player<>p.player
                JOIN players r ON r.id=q.player LEFT JOIN rating_history h ON h.match_id=p.match_id AND h.player=p.player
                WHERE p.player=%s AND m.weight>0 AND (%s='all' OR m.ranked=%s)
                ORDER BY m.finished DESC""",
                (uid, mode, mode == "ranked"),
            ).fetchall()
        result = dict(**profile, mode=mode, offset=offset, **self._summary(rows, offset))
        if mode == "all" and offset == 0:
            # Reuse the initial history query for both tabs, preserving newest-first order.
            result["modes"] = {
                mode_name: self._summary([row for row in rows if row["ranked"] == ranked], 0)
                for mode_name, ranked in (("ranked", True), ("friendly", False))
            }
        return result

    @staticmethod
    def _summary(rows, offset):
        stats: Counter[str] = Counter()
        villages: list[Counter[str]] = [Counter(), Counter()]
        for row in reversed(rows):
            won = int(row["result"] == "win")
            stats.update(row["stats"])
            stats.update(
                games=1,
                wins=won,
                losses=int(row["result"] == "loss"),
                draws=int(row["result"] == "draw"),
                technical=int(row["result"] == "loss" and row["reason"] in ("disconnect", "idle")),
                seconds=row["duration"],
                rounds=row["rounds"],
            )
            if won:
                stats[row["reason"]] += 1
            stats["streak"] = (stats["streak"] + 1) * won
            stats["record"] = max(stats["record"], stats["streak"])
            villages[row["village"]].update(games=1, wins=won, earned=row["stats"].get("earned", 0))
        return dict(
            statistics=dict(stats),
            villages=list(map(dict, villages)),
            history=rows[offset : offset + 20],
        )

    def finish(self, mid, ids, ranked, state, duration):
        """Record a terminal match and return each rated participant's change.

        Lock both players in ID order and insert the match only once. A repeated match ID
        returns the existing receipts without changing statistics. Unrated and zero-weight
        results have no rating receipts.
        """
        result = MatchResult(mid, tuple(ids), ranked, state, int(duration))
        with self.connection() as db:
            return result.save(db)
