"""Transform job: staging JSONL -> curated Parquet with DuckDB.

Outputs:

    curated/matches/tournament=<t>/season=<y>/*.parquet   one row per match, with altitude
    curated/team_seasons.parquet                           W/D/L and goals per team and season
    curated/altitude_effect.parquet                        home results by altitude difference
    runs/transform/<run_id>.json                           counts, timings, coverage

Team locations come from the seed. A team name that maps to more than one city
(for example "Nacional" in Asunción and Montevideo) is marked ``ambiguous``
and gets no altitude: a wrong altitude is worse than a missing one.
"""

import json
import time
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from football_data_pipeline import seeds
from football_data_pipeline.storage import LocalStorage, Storage, duckdb_connect

STAGING_COLUMNS = {
    "row_id": "VARCHAR",
    "tournament": "VARCHAR",
    "season": "INTEGER",
    "stage": "VARCHAR",
    "phase": "VARCHAR",
    "date_raw": "VARCHAR",
    "match_date": "DATE",
    "home_team": "VARCHAR",
    "away_team": "VARCHAR",
    "score_raw": "VARCHAR",
    "home_goals": "INTEGER",
    "away_goals": "INTEGER",
    "home_penalties": "INTEGER",
    "away_penalties": "INTEGER",
    "venue": "VARCHAR",
    "source_url": "VARCHAR",
}

# Finals since 2019 are single matches at a neutral venue, so "home" means
# nothing there; they are excluded from the altitude analysis.
ALTITUDE_EFFECT_SQL = """
SELECT
    CASE
        WHEN altitude_diff_m < 0 THEN 'home lower'
        WHEN altitude_diff_m < 500 THEN '0-499 m'
        WHEN altitude_diff_m < 1500 THEN '500-1499 m'
        WHEN altitude_diff_m < 2500 THEN '1500-2499 m'
        ELSE '2500+ m'
    END AS home_altitude_advantage,
    min(altitude_diff_m) AS bucket_min_m,
    count(*) AS matches,
    round(avg((result = 'H')::INT), 4) AS home_win_rate,
    round(avg((result = 'D')::INT), 4) AS draw_rate,
    round(avg((result = 'A')::INT), 4) AS away_win_rate,
    round(avg(home_goals - away_goals), 3) AS avg_goal_diff
FROM matches
WHERE location_status = 'ok' AND stage <> 'final'
GROUP BY 1
ORDER BY bucket_min_m
"""


def _load_locations(con: duckdb.DuckDBPyConnection) -> None:
    rows = [
        (team, city, city_data["altitude"])
        for city, city_data in seeds.city_mappings().items()
        for team in city_data["teams"]
    ]
    con.execute("CREATE TABLE seed_locations (team VARCHAR, city VARCHAR, altitude_m INTEGER)")
    con.executemany("INSERT INTO seed_locations VALUES (?, ?, ?)", rows)
    con.execute(
        """
        CREATE TABLE locations AS
        SELECT team,
               CASE WHEN count(DISTINCT city) = 1 THEN any_value(city) END AS city,
               CASE WHEN count(DISTINCT city) = 1 THEN any_value(altitude_m) END AS altitude_m,
               CASE WHEN count(DISTINCT city) = 1 THEN 'ok' ELSE 'ambiguous' END AS status
        FROM seed_locations GROUP BY team
        """
    )


def run_transform(storage: Storage, run_id: str | None = None) -> dict[str, object]:
    run_id = run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    started = time.perf_counter()
    staging_keys = [k for k in storage.list("staging/matches/") if k.endswith(".jsonl")]
    if not staging_keys:
        raise RuntimeError("no staging files: run the ingest job first")

    con = duckdb_connect(storage)
    _load_locations(con)
    con.execute(
        "CREATE TABLE staging AS SELECT * FROM read_json(?, format = 'newline_delimited', columns = ?)",
        [[storage.uri(k) for k in staging_keys], STAGING_COLUMNS],
    )
    con.execute(
        """
        CREATE TABLE matches AS
        SELECT s.row_id, s.tournament, s.season, s.stage, s.phase, s.match_date,
               s.home_team, s.away_team, s.home_goals, s.away_goals,
               s.home_penalties, s.away_penalties, s.venue,
               CASE WHEN s.home_goals > s.away_goals THEN 'H'
                    WHEN s.home_goals < s.away_goals THEN 'A' ELSE 'D' END AS result,
               h.city AS home_city, h.altitude_m AS home_altitude_m,
               a.city AS away_city, a.altitude_m AS away_altitude_m,
               h.altitude_m - a.altitude_m AS altitude_diff_m,
               CASE WHEN h.team IS NULL OR a.team IS NULL THEN 'unmapped'
                    WHEN h.status = 'ambiguous' OR a.status = 'ambiguous' THEN 'ambiguous'
                    ELSE 'ok' END AS location_status,
               s.source_url
        FROM staging s
        LEFT JOIN locations h ON h.team = s.home_team
        LEFT JOIN locations a ON a.team = s.away_team
        """
    )
    con.execute(
        """
        CREATE TABLE team_seasons AS
        WITH sides AS (
            SELECT tournament, season, home_team AS team, home_goals AS gf, away_goals AS ga FROM matches
            UNION ALL
            SELECT tournament, season, away_team, away_goals, home_goals FROM matches
        )
        SELECT team, tournament, season, count(*) AS played,
               count(*) FILTER (WHERE gf > ga) AS won,
               count(*) FILTER (WHERE gf = ga) AS drawn,
               count(*) FILTER (WHERE gf < ga) AS lost,
               sum(gf) AS goals_for, sum(ga) AS goals_against
        FROM sides GROUP BY ALL ORDER BY tournament, season, team
        """
    )
    con.execute(f"CREATE TABLE altitude_effect AS {ALTITUDE_EFFECT_SQL}")

    curated = storage.uri("curated")
    if isinstance(storage, LocalStorage):
        Path(curated).mkdir(parents=True, exist_ok=True)
    con.execute(
        f"COPY matches TO '{curated}/matches' "
        "(FORMAT parquet, PARTITION_BY (tournament, season), OVERWRITE_OR_IGNORE, "
        "FILENAME_PATTERN 'matches_{i}', COMPRESSION zstd)"
    )
    for table in ("team_seasons", "altitude_effect"):
        con.execute(f"COPY {table} TO '{curated}/{table}.parquet' (FORMAT parquet, COMPRESSION zstd)")

    coverage = dict(con.execute("SELECT location_status, count(*) FROM matches GROUP BY 1 ORDER BY 1").fetchall())
    unmapped = [
        r[0]
        for r in con.execute(
            """
            SELECT team FROM (SELECT home_team AS team FROM matches UNION SELECT away_team FROM matches)
            WHERE team NOT IN (SELECT team FROM locations) ORDER BY team
            """
        ).fetchall()
    ]
    ambiguous = [
        r[0] for r in con.execute("SELECT team FROM locations WHERE status = 'ambiguous' ORDER BY team").fetchall()
    ]
    matches_rows = con.execute("SELECT count(*) FROM matches").fetchone()
    manifest: dict[str, object] = {
        "run_id": run_id,
        "job": "transform",
        "seconds": round(time.perf_counter() - started, 3),
        "staging_files": len(staging_keys),
        "matches": matches_rows[0] if matches_rows else 0,
        "location_status": coverage,
        "unmapped_teams": unmapped,
        "ambiguous_seed_teams": ambiguous,
    }
    con.close()
    storage.put_bytes(
        f"runs/transform/{run_id}.json",
        json.dumps(manifest, indent=2).encode(),
        "application/json",
    )
    return manifest
