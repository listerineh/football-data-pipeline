# Verified facts

Only numbers produced by commands in this repo. Machine: Mac, darwin arm64, Python 3.12, DuckDB 2.0.1. Date: 2026-11-26.

## Full local run over 24 live pages

Pages: Copa Libertadores and Copa Sudamericana 2014-2025 from es.wikipedia.org, fetched once with a polite User-Agent at 1 request per second, then `run_ingest` with `file_fetcher` and `run_transform` on local storage.

| Fact | Value |
|---|---|
| Rows parsed | 3,292 |
| Valid rows | 3,290 |
| Quarantined rows | 2 (one match cancelled, one club named like a date that is missing from the seed) |
| Parse + validate time, 24 pages (excludes network) | 0.28 s |
| Transform time (DuckDB, JSONL -> Parquet) | 0.06 s |
| Raw HTML stored | 26.4 MB |
| Staging JSONL | 1.50 MB |
| Curated Parquet (zstd) | 0.25 MB |
| Matches with a known home and away altitude | 2,508 of 3,290 (76%) |
| Matches with a team the seed maps to two or more cities (no altitude assigned) | 544 |
| Matches with a team missing from the seed | 238 |
| Team names the legacy seed maps to more than one city | 23 |

The 2024 Copa Sudamericana parses to exactly the tournament's format: 16 qualifying, 96 group, 16 play-off, 16 round of 16, 8 quarterfinal, 4 semifinal matches and 1 final (asserted in `tests/test_parse.py`).

## Legacy scraper output, audited with the same rules

Command: `uv run python scripts/legacy_audit.py ../soccer-match-scrapper/data/raw/libertadores_matches.json ../soccer-match-scrapper/data/raw/sudamericana_matches.json`

| Fact | Legacy | This pipeline, same seasons |
|---|---|---|
| Libertadores 2014-2024 rows | 2,436 | 1,656 |
| of which duplicates | 1,055 (43%) | 0 |
| unique valid matches | 1,379 | 1,656 |
| Sudamericana 2021-2024 rows | 386 | 628 |

## API latency, in process

`fastapi.testclient` against the curated Parquet above, 200 requests per endpoint after one warm-up call. No network, so this is query time plus framework overhead, not end-to-end latency on AWS.

| Endpoint | p50 | p95 |
|---|---|---|
| `/matches?season=2024&team=Racing Club` | 10.6 ms | 12.3 ms |
| `/matches?tournament=libertadores&limit=500` | 12.7 ms | 14.3 ms |
| `/teams/Barcelona/seasons` | 8.6 ms | 10.2 ms |
| `/stats/altitude` | 8.3 ms | 9.7 ms |

## Altitude table (data, not a causal claim)

Home result rates by how much higher the home city is than the away city; finals and matches without a reliable location excluded.

| Home altitude advantage | Matches | Home win | Draw | Away win | Avg goal diff |
|---|---|---|---|---|---|
| home lower | 1,194 | 55.2% | 22.0% | 22.8% | +0.77 |
| 0-499 m | 542 | 41.0% | 27.5% | 31.6% | +0.20 |
| 500-1,499 m | 396 | 49.8% | 25.8% | 24.5% | +0.52 |
| 1,500-2,499 m | 121 | 44.6% | 27.3% | 28.1% | +0.39 |
| 2,500 m and more | 225 | 56.0% | 24.4% | 19.6% | +0.84 |

## On Floci (local AWS emulator)

**Emulator figures, not AWS.** They describe Floci 2.5.0 on one machine and say nothing about Lambda or API Gateway latency on AWS.

Two runs of `make floci-e2e OFFLINE=1` on 2026-11-27, both on commit `581e355`:
- **CI**: the `floci-e2e` workflow on GitHub Actions `ubuntu-24.04-arm`, Terraform ~1.14 (run 45959352034, job 3 min 27 s including image build and deploy).
- **Mac**: the user's Mac (Darwin arm64), Terraform 1.17.2, Docker Desktop; raw output `floci-results/20261127T074257Z.json` (not committed).

Both runs used the same setup:
- Deploy: the three modules (S3, ECR, both job Lambdas as containers, Step Functions, EventBridge Scheduler, API Gateway v2, IAM, CloudWatch, SNS) applied from a saved `tfplan` after `trivy config`. That is 37 resources.
- Data: the two committed fixture pages uploaded to `s3://…/seed/html/` (simulated data, no Wikipedia).

| | CI | Mac |
|---|---|---|
| state machine | `SUCCEEDED`, 39.11 s | `SUCCEEDED`, 32.19 s |
| ingest | 2 pages, 249 rows, 249 valid, 0 quarantined, 0.062 s | same rows, 0.040 s |
| transform | 249 matches (location ok 160, ambiguous 66, unmapped 23), 0.179 s | same counts, 0.092 s |

API latency through the emulated API Gateway, 100 requests per endpoint after one warm-up call, all `200`. Times are p50 / p95 in ms; the first request is cold.

| endpoint | CI | Mac |
|---|---|---|
| first request (`/health`, cold) | 19,959.5 | 15,693.0 |
| `/stats/altitude` | 47.9 / 56.8 | 24.6 / 30.6 |
| `/matches?season=2024&limit=50` | 52.8 / 61.2 | 26.8 / 32.3 |
| `/teams/Racing%20Club/seasons` | 48.6 / 56.4 | 24.0 / 33.4 |
| `/runs/latest` | 9.9 / 11.1 | 7.6 / 11.2 |

What this shows:
- The same Terraform modules and Lambda image deploy and run end to end on emulated AWS, on two different hosts.
- boto3 and DuckDB httpfs both reach S3 through the endpoint Floci injects.
- The 16–20 s first request is Floci starting the API Lambda container.

## Not measured yet

- Anything on real AWS: Lambda durations, cold starts, API Gateway latency, monthly cost. Nothing has been deployed.
- `tflint` and `terraform test` with mocks have only run in CI. `trivy config` passes locally (0 findings after the documented exceptions). The local deploy above used Terraform 1.17.2 (`hashicorp/tap/terraform`; Homebrew core is stuck at 1.5.7, which `make floci-e2e` rejects).
