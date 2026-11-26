from dataclasses import replace

import pytest

from football_data_pipeline.parse import ParsedMatch
from football_data_pipeline.quality import validate

BASE = ParsedMatch(
    tournament="libertadores",
    season=2024,
    stage="group",
    phase="Fase de grupos / Grupo A",
    date_raw="2 de abril",
    match_date="2024-04-02",
    home_team="Barcelona",
    away_team="Bolívar",
    score_raw="2:1",
    home_goals=2,
    away_goals=1,
    home_penalties=None,
    away_penalties=None,
    venue="Guayaquil",
    source_url="https://es.wikipedia.org/wiki/Copa_Libertadores_2024",
)


@pytest.mark.parametrize(
    ("changes", "reasons"),
    [
        ({}, ()),
        (
            {"home_team": "19 de diciembre de 2023"},
            ("home_team_looks_like_date_or_score",),
        ),
        ({"away_team": "13\u201315 de febrero"}, ("away_team_looks_like_date_or_score",)),
        ({"home_team": ""}, ("home_team_missing",)),
        (
            {"score_raw": "Cancelado", "home_goals": None, "away_goals": None},
            ("not_played",),
        ),
        (
            {"score_raw": "??", "home_goals": None, "away_goals": None},
            ("score_unparsed",),
        ),
        ({"match_date": None}, ("date_unparsed",)),
        ({"match_date": "2025-01-30"}, ()),  # editions can end the following January
        ({"match_date": "2027-01-30"}, ("date_outside_season",)),
        ({"away_team": "Barcelona"}, ("same_team_both_sides",)),
        ({"home_team": "12 de Octubre"}, ()),  # a real club, listed in known_teams
    ],
)
def test_rules(changes: dict[str, object], reasons: tuple[str, ...]) -> None:
    report = validate([replace(BASE, **changes)], known_teams={"12 de Octubre"})  # type: ignore[arg-type]
    got = report.quarantined[0].reasons if report.quarantined else ()
    assert got == reasons


def test_duplicates_are_quarantined_and_aliases_applied() -> None:
    aliased = replace(BASE, home_team="Bahía", away_team="Mineiro")
    report = validate([BASE, BASE, aliased], aliases={"Bahía": "Bahia", "Mineiro": "Atlético Mineiro"})
    assert len(report.valid) == 2
    assert report.quarantined[0].reasons == ("duplicate",)
    assert (report.valid[1].home_team, report.valid[1].away_team) == (
        "Bahia",
        "Atlético Mineiro",
    )
    assert report.summary() == {
        "rows_in": 3,
        "valid": 2,
        "quarantined": 1,
        "reasons": {"duplicate": 1},
    }
