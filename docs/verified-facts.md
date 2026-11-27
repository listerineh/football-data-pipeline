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

_Not run yet._ `make floci-e2e OFFLINE=1` (or the `floci-e2e` workflow) produces the execution status, ingest and transform figures and API latency through the emulated API Gateway. Numbers go here once measured, labelled as emulator figures.

## Not measured yet

- Anything on real AWS: Lambda durations, cold starts, API Gateway latency, monthly cost. Nothing has been deployed.
- `terraform validate`, `tflint` and `terraform test` run in CI only; the local Terraform is 1.5.7, too old for `terraform test` with mocks. `trivy config` passes locally (0 findings after the documented exceptions).
