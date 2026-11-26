"""AWS Lambda entry points. One container image, three handlers selected by
the function's image command (see terraform/modules/jobs and api)."""

import os
from typing import Any

from football_data_pipeline import seeds
from football_data_pipeline.ingest import default_sources, http_fetcher, run_ingest
from football_data_pipeline.storage import from_url
from football_data_pipeline.transform import run_transform


def _storage() -> Any:
    return from_url(os.environ["DATA_URL"])


def ingest(event: dict[str, Any], _context: object) -> dict[str, object]:
    first = int(event.get("first_season", os.environ.get("FIRST_SEASON", 2014)))
    last = int(event.get("last_season", os.environ.get("LAST_SEASON", 2025)))
    manifest = run_ingest(
        _storage(),
        default_sources(first, last),
        http_fetcher(),
        seeds.team_aliases(),
        known_teams=seeds.team_locations().keys(),
    )
    manifest.pop("sources", None)
    if manifest["pages"] == 0:
        raise RuntimeError(f"ingest fetched no pages: {manifest}")
    return manifest


def transform(_event: dict[str, Any], _context: object) -> dict[str, object]:
    return run_transform(_storage())


def _api_handler() -> Any:
    from mangum import Mangum

    from football_data_pipeline.api import create_app

    return Mangum(create_app(_storage()), lifespan="off")


_api: Any = None


def api(event: dict[str, Any], context: object) -> Any:
    global _api
    if _api is None:
        _api = _api_handler()
    return _api(event, context)
