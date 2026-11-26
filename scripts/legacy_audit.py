"""Run today's quality rules over the JSON written by the original scraper
(github.com/listerineh/soccer-match-scrapper, data/raw/*_matches.json).

usage: uv run python scripts/legacy_audit.py <path/to/libertadores_matches.json> [...]
"""

import json
import sys
from collections import Counter
from pathlib import Path

from football_data_pipeline import seeds
from football_data_pipeline.parse import ParsedMatch, parse_date, parse_score
from football_data_pipeline.quality import validate


def load(path: Path) -> list[ParsedMatch]:
    tournament = path.name.split("_")[0]
    rows = []
    for r in json.loads(path.read_text(encoding="utf-8")):
        season = int(r["year"])
        hg, ag, hp, ap = parse_score(str(r.get("score") or ""))
        rows.append(
            ParsedMatch(
                tournament=tournament,
                season=season,
                stage="unknown",
                phase=str(r.get("phase") or ""),
                date_raw=str(r.get("date") or ""),
                match_date=parse_date(str(r.get("date") or ""), season),
                home_team=str(r.get("home_team") or ""),
                away_team=str(r.get("away_team") or ""),
                score_raw=str(r.get("score") or ""),
                home_goals=hg,
                away_goals=ag,
                home_penalties=hp,
                away_penalties=ap,
                venue=r.get("stadium"),
                source_url="legacy",
            )
        )
    return rows


def main() -> None:
    known = seeds.team_locations().keys()
    for arg in sys.argv[1:]:
        rows = load(Path(arg))
        report = validate(rows, seeds.team_aliases(), known)
        unknown_teams = Counter(
            t for r in report.valid for t in (r.home_team, r.away_team) if t not in seeds.team_locations()
        )
        print(
            json.dumps(
                {
                    "file": Path(arg).name,
                    **report.summary(),
                    "valid_rows_with_team_missing_from_seed": sum(
                        1 for r in report.valid if r.home_team in unknown_teams or r.away_team in unknown_teams
                    ),
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
