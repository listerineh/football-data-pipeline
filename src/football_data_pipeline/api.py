"""Read-only query API over the curated Parquet files.

DuckDB queries Parquet in place (local path or s3://), so there is no database
to run: the API is stateless and fits in a Lambda function.
"""

import json
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any

import duckdb
from fastapi import FastAPI, HTTPException, Query

from football_data_pipeline.storage import Storage, duckdb_connect, from_url

Tournament = Annotated[str | None, Query(pattern="^(libertadores|sudamericana)$")]
Season = Annotated[int | None, Query(ge=2000, le=2100)]


def create_app(storage: Storage | None = None) -> FastAPI:
    store = storage or from_url(os.environ.get("DATA_URL", "./data"))
    base = store.uri("curated")
    local = threading.local()

    @contextmanager
    def cursor() -> Iterator[duckdb.DuckDBPyConnection]:
        con: duckdb.DuckDBPyConnection | None = getattr(local, "con", None)
        if con is None:
            con = duckdb_connect(store)
            local.con = con
        yield con.cursor()

    def rows(sql: str, params: list[Any]) -> list[dict[str, Any]]:
        with cursor() as cur:
            try:
                rel = cur.execute(sql, params)
            except duckdb.IOException as exc:
                raise HTTPException(status_code=503, detail="curated data not available yet") from exc
            cols = [d[0] for d in rel.description or []]
            return [dict(zip(cols, r, strict=True)) for r in rel.fetchall()]

    matches_src = f"read_parquet('{base}/matches/**/*.parquet', hive_partitioning = true)"

    app = FastAPI(title="football-data-pipeline", version="0.1.0")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/matches")
    def matches(
        tournament: Tournament = None,
        season: Season = None,
        team: Annotated[str | None, Query(max_length=80)] = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> dict[str, Any]:
        where: list[str] = ["TRUE"]
        params: list[Any] = []
        if tournament:
            where.append("tournament = ?")
            params.append(tournament)
        if season:
            where.append("season = ?")
            params.append(season)
        if team:
            where.append("(home_team = ? OR away_team = ?)")
            params += [team, team]
        sql = (
            "SELECT tournament, season, stage, phase, match_date, home_team, away_team, home_goals, away_goals, "
            "home_penalties, away_penalties, venue, home_altitude_m, away_altitude_m, altitude_diff_m, "
            f"location_status FROM {matches_src} WHERE {' AND '.join(where)} "
            "ORDER BY match_date, home_team LIMIT ?"
        )
        data = rows(sql, [*params, limit])
        return {"count": len(data), "matches": data}

    @app.get("/teams/{team}/seasons")
    def team_seasons(team: str, tournament: Tournament = None) -> dict[str, Any]:
        sql = f"SELECT * FROM read_parquet('{base}/team_seasons.parquet') WHERE team = ?"
        params: list[Any] = [team]
        if tournament:
            sql += " AND tournament = ?"
            params.append(tournament)
        data = rows(sql + " ORDER BY season, tournament", params)
        if not data:
            raise HTTPException(status_code=404, detail="team not found")
        return {"team": team, "seasons": data}

    @app.get("/stats/altitude")
    def altitude() -> dict[str, Any]:
        data = rows(
            f"SELECT * EXCLUDE (bucket_min_m) FROM read_parquet('{base}/altitude_effect.parquet')",
            [],
        )
        return {
            "note": "Home result rates by how much higher the home city is than the away city. "
            "Excludes finals (neutral venue) and matches whose team location is unknown or ambiguous.",
            "buckets": data,
        }

    @app.get("/runs/latest")
    def latest_runs() -> dict[str, Any]:
        out: dict[str, Any] = {}
        for job in ("ingest", "transform"):
            keys = [k for k in store.list(f"runs/{job}/") if k.endswith(".json")]
            if keys:
                manifest = json.loads(store.get_bytes(keys[-1]))
                manifest.pop("sources", None)
                out[job] = manifest
        return out

    return app
