"""End-to-end run of the deployed pipeline on Floci (a local AWS emulator).

Starts the Step Functions state machine, waits for it, reads the run
manifests from S3, then calls the query API through Floci's emulated API
Gateway and measures latency. Writes everything to floci-results/<utc>.json.

usage:
  uv run python scripts/floci_e2e.py --wait-ready      wait until Floci answers
  uv run python scripts/floci_e2e.py [--offline]       run and measure

--offline uploads the committed fixture pages to s3://<bucket>/seed/html/ and
runs the ingest job against them instead of Wikipedia (simulated data).
"""

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import boto3
import httpx

ROOT = Path(__file__).resolve().parents[1]
ENV_DIR = ROOT / "terraform" / "envs" / "floci"
FIXTURES = ROOT / "tests" / "fixtures"
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localhost:4566")
SEED_PREFIX = "seed/html/"


def _guard_local() -> None:
    host = urlparse(ENDPOINT).hostname
    if host not in ("localhost", "127.0.0.1"):
        sys.exit(f"refusing to run against {ENDPOINT}: this script is for a local Floci only")


def _client(service: str) -> Any:
    # boto3-stubs types client() per literal service name; this helper takes any.
    return boto3.client(  # type: ignore[call-overload]
        service,
        endpoint_url=ENDPOINT,
        region_name="us-east-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )


def wait_ready(timeout_s: float = 60) -> float:
    s3 = _client("s3")
    t0 = time.perf_counter()
    while True:
        try:
            s3.list_buckets()
            return time.perf_counter() - t0
        except Exception:
            if time.perf_counter() - t0 > timeout_s:
                raise
            time.sleep(1)


def tf_outputs() -> dict[str, str]:
    tf = os.environ.get("TF", "terraform")
    out = subprocess.run([tf, f"-chdir={ENV_DIR}", "output", "-json"], check=True, capture_output=True, text=True)
    return {k: v["value"] for k, v in json.loads(out.stdout).items()}


def upload_fixtures(bucket: str) -> list[str]:
    s3 = _client("s3")
    keys = []
    for page in sorted(FIXTURES.glob("*.html")):
        key = f"{SEED_PREFIX}{page.name}"
        s3.put_object(Bucket=bucket, Key=key, Body=page.read_bytes(), ContentType="text/html; charset=utf-8")
        keys.append(key)
    return keys


def run_state_machine(arn: str, payload: dict[str, Any], timeout_s: float = 900) -> dict[str, Any]:
    sfn = _client("stepfunctions")
    t0 = time.perf_counter()
    execution = sfn.start_execution(stateMachineArn=arn, input=json.dumps(payload))["executionArn"]
    while True:
        desc = sfn.describe_execution(executionArn=execution)
        if desc["status"] != "RUNNING":
            break
        if time.perf_counter() - t0 > timeout_s:
            raise TimeoutError(f"execution still running after {timeout_s}s")
        time.sleep(1)
    return {
        "status": desc["status"],
        "wall_seconds": round(time.perf_counter() - t0, 2),
        "output": json.loads(desc.get("output") or "null"),
        "error": desc.get("error"),
        "cause": desc.get("cause"),
    }


def latest_manifest(bucket: str, job: str) -> dict[str, Any] | None:
    s3 = _client("s3")
    keys = sorted(o["Key"] for o in s3.list_objects_v2(Bucket=bucket, Prefix=f"runs/{job}/").get("Contents", []))
    if not keys:
        return None
    manifest: dict[str, Any] = json.loads(s3.get_object(Bucket=bucket, Key=keys[-1])["Body"].read())
    manifest.pop("sources", None)
    return manifest


def measure_api(api_id: str, requests: int) -> dict[str, Any]:
    # Floci serves HTTP APIs at {apiId}.execute-api.localhost.floci.io:4566; sending
    # that Host header to localhost avoids depending on wildcard DNS.
    port = urlparse(ENDPOINT).port or 4566
    headers = {"Host": f"{api_id}.execute-api.localhost.floci.io:{port}"}
    paths = ["/stats/altitude", "/matches?season=2024&limit=50", "/teams/Racing%20Club/seasons", "/runs/latest"]
    results: dict[str, Any] = {}
    with httpx.Client(base_url=ENDPOINT, headers=headers, timeout=60) as client:
        t0 = time.perf_counter()
        first = client.get("/health")
        results["first_request_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        results["first_request_status"] = first.status_code
        for path in paths:
            lat, statuses = [], set()
            for _ in range(requests):
                t = time.perf_counter()
                r = client.get(path)
                lat.append((time.perf_counter() - t) * 1000)
                statuses.add(r.status_code)
            q = statistics.quantiles(lat, n=100)
            results[path] = {"statuses": sorted(statuses), "p50_ms": round(q[49], 1), "p95_ms": round(q[94], 1)}
        sample = client.get("/stats/altitude")
        results["altitude_buckets"] = len(sample.json().get("buckets", [])) if sample.status_code == 200 else None
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wait-ready", action="store_true")
    parser.add_argument("--offline", action="store_true", help="use committed fixture pages instead of Wikipedia")
    parser.add_argument("--requests", type=int, default=100, help="API requests per endpoint")
    args = parser.parse_args()
    _guard_local()

    if args.wait_ready:
        print(f"Floci ready after {wait_ready():.1f}s")
        return

    out = tf_outputs()
    bucket, arn, api_id = out["data_bucket_name"], out["state_machine_arn"], out["api_id"]
    payload: dict[str, Any] = {"first_season": 2014, "last_season": 2025}
    uploaded: list[str] = []
    if args.offline:
        uploaded = upload_fixtures(bucket)
        payload = {"html_prefix": SEED_PREFIX}

    execution = run_state_machine(arn, payload)
    report: dict[str, Any] = {
        "date_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "machine": f"{platform.system()} {platform.machine()}",
        "target": "Floci local AWS emulator (not real AWS)",
        "data": "committed fixture pages (simulated)" if args.offline else "live es.wikipedia.org pages",
        "seed_pages": uploaded,
        "execution": {k: v for k, v in execution.items() if k != "output"},
        "ingest": latest_manifest(bucket, "ingest"),
        "transform": latest_manifest(bucket, "transform"),
    }
    if execution["status"] == "SUCCEEDED":
        report["api"] = measure_api(api_id, args.requests)

    results = ROOT / "floci-results"
    results.mkdir(exist_ok=True)
    path = results / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"-> {path}")
    if execution["status"] != "SUCCEEDED":
        sys.exit(1)


if __name__ == "__main__":
    main()
