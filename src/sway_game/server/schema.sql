CREATE TABLE IF NOT EXISTS players(
 id bigint PRIMARY KEY, nickname text, nick_key text UNIQUE, avatar text NOT NULL DEFAULT 'shu',
 rating double precision NOT NULL DEFAULT 1000, peak double precision NOT NULL DEFAULT 1000,
 rated integer NOT NULL DEFAULT 0, wins integer NOT NULL DEFAULT 0, last_rank integer
);
ALTER TABLE players ADD COLUMN IF NOT EXISTS photo bytea;
ALTER TABLE players ADD COLUMN IF NOT EXISTS bio text NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS custom_avatar ON players(avatar) WHERE photo IS NOT NULL;
CREATE TABLE IF NOT EXISTS sessions(
 digest text PRIMARY KEY, player bigint NOT NULL REFERENCES players, expires double precision NOT NULL
);
CREATE TABLE IF NOT EXISTS matches(
 id uuid PRIMARY KEY, a bigint NOT NULL REFERENCES players, b bigint NOT NULL REFERENCES players,
 ranked boolean NOT NULL, finished double precision NOT NULL, duration integer NOT NULL,
 rounds integer NOT NULL, winner bigint, reason text NOT NULL, weight double precision NOT NULL,
 CHECK (a <> b)
);
CREATE INDEX IF NOT EXISTS match_a ON matches(a,finished);
CREATE INDEX IF NOT EXISTS match_b ON matches(b,finished);
CREATE TABLE IF NOT EXISTS match_participants(
 match_id uuid REFERENCES matches, player bigint REFERENCES players, village integer NOT NULL,
 points integer NOT NULL, stats jsonb NOT NULL, result text NOT NULL,
 PRIMARY KEY (match_id,player)
);
CREATE INDEX IF NOT EXISTS player_matches ON match_participants(player);
CREATE TABLE IF NOT EXISTS rating_history(
 match_id uuid REFERENCES matches, player bigint REFERENCES players,
 before double precision NOT NULL, delta double precision NOT NULL, factor double precision NOT NULL,
 PRIMARY KEY (match_id,player)
);
CREATE OR REPLACE VIEW leaderboard AS
 SELECT id,nickname,avatar,rating,rated,wins,last_rank,
 row_number() over (ORDER BY rating DESC,rated DESC,id) AS position
 FROM players WHERE rated>=5 AND nickname IS NOT NULL;
CREATE OR REPLACE VIEW player_statistics AS
 SELECT player,ranked,count(*) AS games,count(*) FILTER (WHERE result='win') AS wins,
 count(*) FILTER (WHERE result='draw') AS draws,avg(duration) AS seconds,avg(rounds) AS rounds
 FROM match_participants p JOIN matches m ON m.id=p.match_id WHERE weight>0 GROUP BY player,ranked;
CREATE OR REPLACE VIEW player_village_statistics AS
 SELECT player,ranked,village,count(*) AS games,count(*) FILTER (WHERE result='win') AS wins,
 avg(coalesce((stats->>'earned')::int,0)) AS earned FROM match_participants p
 JOIN matches m ON m.id=p.match_id WHERE weight>0 GROUP BY player,ranked,village;

-- Private reporting for manual review. No automatic penalties.
CREATE OR REPLACE VIEW rating_pair_review AS
 SELECT least(a,b) AS first_id, greatest(a,b) AS second_id,
 count(*) AS games,
 count(*) FILTER (WHERE reason='surrender' AND weight<1) AS early_surrenders,
 count(*) FILTER (WHERE winner=least(a,b)) AS first_wins,
 count(*) FILTER (WHERE winner=greatest(a,b)) AS second_wins,
 sum(h.delta) AS net_first, min(h.factor) AS min_factor
 FROM matches m JOIN rating_history h ON h.match_id=m.id AND h.player=least(a,b)
 WHERE ranked AND finished>=extract(epoch FROM now())-2592000
 GROUP BY 1,2;
