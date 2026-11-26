"""Ingest -> transform -> API on the two committed fixture pages, local storage."""

import json
from pathlib import Path

import boto3
import duckdb
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from football_data_pipeline import seeds
from football_data_pipeline.api import create_app
from football_data_pipeline.ingest import Source, file_fetcher, run_ingest
from football_data_pipeline.storage import LocalStorage, S3Storage
from football_data_pipeline.transform import run_transform

FIXTURES = Path(__file__).parent / "fixtures"
SOURCES = [
    Source("sudamericana", 2015),
    Source("sudamericana", 2024),
    Source("sudamericana", 1999),
]


@pytest.fixture(scope="module")
def storage(tmp_path_factory: pytest.TempPathFactory) -> LocalStorage:
    st = LocalStorage(tmp_path_factory.mktemp("data"))
    run_ingest(
        st,
        SOURCES,
        file_fetcher(FIXTURES),
        seeds.team_aliases(),
        run_id="t1",
        known_teams=seeds.team_locations().keys(),
    )
    run_transform(st, run_id="t1")
    return st


def test_ingest_manifest_counts_pages_rows_and_errors(storage: LocalStorage) -> None:
    manifest = json.loads(storage.get_bytes("runs/ingest/t1.json"))
    assert manifest["pages"] == 2
    assert manifest["errors"] == 1  # 1999 has no fixture: recorded, not fatal
    assert manifest["rows_in"] == 92 + 157
    assert manifest["valid"] + manifest["quarantined"] == manifest["rows_in"]
    assert storage.exists("raw/html/tournament=sudamericana/season=2024/t1.html")


def test_transform_writes_partitioned_parquet_and_reports_coverage(
    storage: LocalStorage,
) -> None:
    manifest = json.loads(storage.get_bytes("runs/transform/t1.json"))
    assert manifest["matches"] == 92 + 157
    assert sum(manifest["location_status"].values()) == manifest["matches"]
    parts = storage.list("curated/matches/")
    assert any("tournament=sudamericana/season=2024" in p for p in parts)
    con = duckdb.connect()
    n = con.execute(
        f"SELECT count(*) FROM read_parquet('{storage.uri('curated/matches')}/**/*.parquet', hive_partitioning=true)"
    ).fetchone()
    assert n == (249,)


def test_ambiguous_seed_teams_get_no_altitude(storage: LocalStorage) -> None:
    con = duckdb.connect()
    rows = con.execute(
        f"SELECT DISTINCT location_status, home_altitude_m IS NULL OR away_altitude_m IS NULL "
        f"FROM read_parquet('{storage.uri('curated/matches')}/**/*.parquet', hive_partitioning=true) "
        "WHERE home_team = 'Always Ready' OR away_team = 'Always Ready'"
    ).fetchall()
    assert rows == [("ambiguous", True)]


def test_rerunning_transform_does_not_duplicate_rows(storage: LocalStorage) -> None:
    run_transform(storage, run_id="t2")
    con = duckdb.connect()
    n = con.execute(
        f"SELECT count(*) FROM read_parquet('{storage.uri('curated/matches')}/**/*.parquet', hive_partitioning=true)"
    ).fetchone()
    assert n == (249,)


@pytest.fixture(scope="module")
def client(storage: LocalStorage) -> TestClient:
    return TestClient(create_app(storage))


def test_api_matches_filters(client: TestClient) -> None:
    resp = client.get("/matches", params={"season": 2024, "team": "Racing Club", "limit": 50})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] > 0
    assert all("Racing Club" in (m["home_team"], m["away_team"]) for m in body["matches"])
    assert client.get("/matches", params={"tournament": "copa-america"}).status_code == 422


def test_api_team_seasons_and_404(client: TestClient) -> None:
    resp = client.get("/teams/Racing Club/seasons")
    assert resp.status_code == 200
    season = resp.json()["seasons"][0]
    assert season["played"] == season["won"] + season["drawn"] + season["lost"]
    assert client.get("/teams/Nobody FC/seasons").status_code == 404


def test_api_altitude_and_runs(client: TestClient) -> None:
    buckets = client.get("/stats/altitude").json()["buckets"]
    assert buckets and all(0 <= b["home_win_rate"] <= 1 for b in buckets)
    runs = client.get("/runs/latest").json()
    assert runs["ingest"]["run_id"] == "t1" and "sources" not in runs["ingest"]


def test_api_returns_503_before_first_transform(tmp_path: Path) -> None:
    resp = TestClient(create_app(LocalStorage(tmp_path))).get("/stats/altitude")
    assert resp.status_code == 503


def test_local_storage_rejects_path_traversal(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        LocalStorage(tmp_path).put_bytes("../escape.txt", b"x")


@mock_aws
def test_s3_storage_round_trip() -> None:
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="fdp-test")
    st = S3Storage("fdp-test", client=s3)
    st.put_bytes("staging/a.jsonl", b"{}\n")
    st.put_bytes("staging/b.jsonl", b"{}\n")
    assert st.list("staging/") == ["staging/a.jsonl", "staging/b.jsonl"]
    assert st.get_bytes("staging/a.jsonl") == b"{}\n"
    assert st.exists("staging/a.jsonl") and not st.exists("staging/a")
    assert st.uri("curated") == "s3://fdp-test/curated"
