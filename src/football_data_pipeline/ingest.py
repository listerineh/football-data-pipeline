"""Ingest job: fetch tournament pages, keep the raw HTML, parse, validate and
write staging rows plus a quarantine file and a run manifest.

Layout written to storage:

    raw/html/tournament=<t>/season=<y>/<run_id>.html     every page as fetched
    staging/matches/tournament=<t>/season=<y>/matches.jsonl   valid rows (latest)
    quarantine/tournament=<t>/season=<y>/<run_id>.jsonl  rejected rows + reasons
    runs/ingest/<run_id>.json                            counts, timings, errors
"""

import json
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from football_data_pipeline.parse import parse_page
from football_data_pipeline.quality import validate
from football_data_pipeline.storage import Storage

USER_AGENT = "football-data-pipeline/0.1 (+https://github.com/listerineh/football-data-pipeline)"
URLS = {
    "libertadores": "https://es.wikipedia.org/wiki/Copa_Libertadores_{season}",
    "sudamericana": "https://es.wikipedia.org/wiki/Copa_Sudamericana_{season}",
}


@dataclass(frozen=True)
class Source:
    tournament: str
    season: int

    @property
    def url(self) -> str:
        return URLS[self.tournament].format(season=self.season)

    @property
    def partition(self) -> str:
        return f"tournament={self.tournament}/season={self.season}"


def default_sources(first: int = 2014, last: int = 2025) -> list[Source]:
    return [Source(t, y) for t in URLS for y in range(first, last + 1)]


Fetcher = Callable[[Source], str]


def http_fetcher(min_interval_s: float = 1.0, timeout_s: float = 30.0) -> Fetcher:
    """Polite fetcher: identifies itself and waits between requests."""
    client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout_s, follow_redirects=True)
    last = 0.0

    def fetch(src: Source) -> str:
        nonlocal last
        wait = min_interval_s - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
        last = time.monotonic()
        resp = client.get(src.url)
        resp.raise_for_status()
        return resp.text

    return fetch


def file_fetcher(directory: Path) -> Fetcher:
    """Reads <tournament>_<season>.html from a directory (offline runs, tests)."""

    def fetch(src: Source) -> str:
        return (directory / f"{src.tournament}_{src.season}.html").read_text(encoding="utf-8")

    return fetch


_SEED_NAME = re.compile(r"(?P<tournament>[a-z]+)_(?P<season>\d{4})\.html$")


def storage_fetcher(storage: Storage, prefix: str) -> Fetcher:
    """Reads <prefix><tournament>_<season>.html from the pipeline's own storage.

    This is the simulated-data mode: pages are uploaded once (for example the
    committed test fixtures) and the scheduled run never calls Wikipedia.
    """

    def fetch(src: Source) -> str:
        return storage.get_bytes(f"{prefix}{src.tournament}_{src.season}.html").decode("utf-8")

    return fetch


def sources_from_keys(keys: Iterable[str]) -> list[Source]:
    """Sources for every <tournament>_<season>.html key, ignoring anything else."""
    found = []
    for key in keys:
        m = _SEED_NAME.search(key)
        if m and m["tournament"] in URLS:
            found.append(Source(m["tournament"], int(m["season"])))
    return sorted(set(found), key=lambda s: (s.tournament, s.season))


def _jsonl(rows: Iterable[Mapping[str, object]]) -> bytes:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()


def run_ingest(
    storage: Storage,
    sources: Iterable[Source],
    fetch: Fetcher,
    aliases: Mapping[str, str] | None = None,
    run_id: str | None = None,
    known_teams: Iterable[str] = (),
) -> dict[str, object]:
    known = frozenset(known_teams)
    run_id = run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    started = time.perf_counter()
    per_source: list[dict[str, object]] = []
    totals = {"pages": 0, "rows_in": 0, "valid": 0, "quarantined": 0, "errors": 0}
    reasons: dict[str, int] = {}

    for src in sources:
        t0 = time.perf_counter()
        try:
            html = fetch(src)
        except Exception as exc:  # one bad page must not stop the run
            totals["errors"] += 1
            per_source.append({"source": src.partition, "error": f"{type(exc).__name__}: {exc}"})
            continue
        storage.put_bytes(
            f"raw/html/{src.partition}/{run_id}.html",
            html.encode(),
            "text/html; charset=utf-8",
        )
        report = validate(parse_page(html, src.tournament, src.season, src.url), aliases, known)
        storage.put_bytes(
            f"staging/matches/{src.partition}/matches.jsonl",
            _jsonl(r.to_dict() for r in report.valid),
            "application/x-ndjson",
        )
        if report.quarantined:
            storage.put_bytes(
                f"quarantine/{src.partition}/{run_id}.jsonl",
                _jsonl(q.to_dict() for q in report.quarantined),
                "application/x-ndjson",
            )
        summary = report.summary()
        totals["pages"] += 1
        totals["rows_in"] += len(report.valid) + len(report.quarantined)
        totals["valid"] += len(report.valid)
        totals["quarantined"] += len(report.quarantined)
        for reason, n in report.reason_counts.items():
            reasons[reason] = reasons.get(reason, 0) + n
        per_source.append(
            {
                "source": src.partition,
                **summary,
                "seconds": round(time.perf_counter() - t0, 3),
            }
        )

    manifest: dict[str, object] = {
        "run_id": run_id,
        "job": "ingest",
        "seconds": round(time.perf_counter() - started, 3),
        **totals,
        "quarantine_reasons": reasons,
        "sources": per_source,
    }
    storage.put_bytes(
        f"runs/ingest/{run_id}.json",
        json.dumps(manifest, indent=2).encode(),
        "application/json",
    )
    return manifest
