"""Command line: run the pipeline locally against a directory or an S3 bucket.

  fdp ingest [--from-html DIR] [--first 2014 --last 2025]
  fdp transform
  fdp serve [--port 8000]

DATA_URL selects storage (default ./data; use s3://bucket for AWS).
"""

import argparse
import json
import os
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="fdp",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--data-url", default=os.environ.get("DATA_URL", "./data"))
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_ing = sub.add_parser("ingest")
    p_ing.add_argument(
        "--from-html",
        type=Path,
        help="read <tournament>_<season>.html files instead of fetching",
    )
    p_ing.add_argument("--first", type=int, default=2014)
    p_ing.add_argument("--last", type=int, default=2025)
    sub.add_parser("transform")
    p_srv = sub.add_parser("serve")
    p_srv.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    from football_data_pipeline import seeds
    from football_data_pipeline.storage import from_url

    storage = from_url(args.data_url)
    if args.cmd == "ingest":
        from football_data_pipeline.ingest import (
            default_sources,
            file_fetcher,
            http_fetcher,
            run_ingest,
        )

        fetch = file_fetcher(args.from_html) if args.from_html else http_fetcher()
        manifest = run_ingest(
            storage,
            default_sources(args.first, args.last),
            fetch,
            seeds.team_aliases(),
            known_teams=seeds.team_locations().keys(),
        )
        manifest.pop("sources", None)
        print(json.dumps(manifest, indent=2))
    elif args.cmd == "transform":
        from football_data_pipeline.transform import run_transform

        print(json.dumps(run_transform(storage), indent=2))
    else:
        import uvicorn

        from football_data_pipeline.api import create_app

        uvicorn.run(create_app(storage), host="127.0.0.1", port=args.port)
