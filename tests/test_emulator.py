"""Code paths used when the pipeline runs on a local AWS emulator (Floci)."""

from pathlib import Path

import boto3
import pytest
from moto import mock_aws

from football_data_pipeline import handlers
from football_data_pipeline.ingest import Source, sources_from_keys, storage_fetcher
from football_data_pipeline.storage import LocalStorage, s3_secret_sql

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, "CREATE OR REPLACE SECRET aws (TYPE s3, PROVIDER credential_chain)"),
        (
            {"AWS_ENDPOINT_URL": "http://floci:4566"},
            "CREATE OR REPLACE SECRET aws (TYPE s3, KEY_ID 'test', SECRET 'test', REGION 'us-east-1', "
            "ENDPOINT 'floci:4566', URL_STYLE 'path', USE_SSL false)",
        ),
        (
            {
                "AWS_ENDPOINT_URL": "https://minio.local",
                "AWS_ACCESS_KEY_ID": "k'1",
                "AWS_SECRET_ACCESS_KEY": "s",
                "AWS_REGION": "eu-west-1",
                "AWS_SESSION_TOKEN": "t",
            },
            "CREATE OR REPLACE SECRET aws (TYPE s3, KEY_ID 'k''1', SECRET 's', REGION 'eu-west-1', "
            "ENDPOINT 'minio.local', SESSION_TOKEN 't', URL_STYLE 'path', USE_SSL true)",
        ),
    ],
)
def test_duckdb_secret_follows_the_endpoint(env: dict[str, str], expected: str) -> None:
    assert s3_secret_sql(env) == expected


def test_sources_from_keys_ignores_unknown_names() -> None:
    keys = [
        "seed/html/sudamericana_2024.html",
        "seed/html/libertadores_2019.html",
        "seed/html/sudamericana_2024.html",
        "seed/html/copa-america_2024.html",
        "seed/html/README.md",
    ]
    assert sources_from_keys(keys) == [Source("libertadores", 2019), Source("sudamericana", 2024)]


def test_storage_fetcher_reads_seed_pages(tmp_path: Path) -> None:
    st = LocalStorage(tmp_path)
    st.put_bytes("seed/html/sudamericana_2024.html", b"<html>ok</html>")
    assert storage_fetcher(st, "seed/html/")(Source("sudamericana", 2024)) == "<html>ok</html>"


@mock_aws
def test_ingest_handler_simulated_data_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("DATA_URL", "s3://fdp-sim")
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket="fdp-sim")
    for page in FIXTURES.glob("*.html"):
        s3.put_object(Bucket="fdp-sim", Key=f"seed/html/{page.name}", Body=page.read_bytes())

    manifest = handlers.ingest({"html_prefix": "seed/html/"}, None)

    assert manifest["pages"] == 2 and manifest["errors"] == 0
    assert manifest["rows_in"] == 92 + 157
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket="fdp-sim", Prefix="staging/")["Contents"]]
    assert "staging/matches/tournament=sudamericana/season=2024/matches.jsonl" in keys
