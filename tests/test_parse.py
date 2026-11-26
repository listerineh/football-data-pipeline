from collections import Counter
from pathlib import Path

import pytest

from football_data_pipeline.parse import (
    parse_date,
    parse_page,
    parse_score,
    split_leg_dates,
    stage_of,
)

FIXTURES = Path(__file__).parent / "fixtures"


def _page(name: str, season: int) -> list:  # type: ignore[type-arg]
    html = (FIXTURES / f"sudamericana_{season}.html").read_text(encoding="utf-8")
    return parse_page(html, "sudamericana", season, f"https://es.wikipedia.org/wiki/{name}")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0:1", (0, 1, None, None)),
        ("1:1 (0:0)", (1, 1, None, None)),
        ("0:0 (3:4 p. )", (0, 0, 3, 4)),
        ("0\u02d01", (0, 1, None, None)),  # U+02D0 typed by an editor
        ("2\u20131", (2, 1, None, None)),
        ("Cancelado", (None, None, None, None)),
        ("", (None, None, None, None)),
    ],
)
def test_parse_score(raw: str, expected: tuple[int | None, ...]) -> None:
    assert parse_score(raw) == expected


@pytest.mark.parametrize(
    ("raw", "season", "expected"),
    [
        ("2 de abril", 2024, "2024-04-02"),
        ("14 de agosto, 19:00 (UTC-3)", 2024, "2024-08-14"),
        ("30 de enero de 2021, 17:00", 2020, "2021-01-30"),
        ("Preliminar", 2024, None),
        ("40 de mayo", 2024, None),
    ],
)
def test_parse_date(raw: str, season: int, expected: str | None) -> None:
    assert parse_date(raw, season) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("13 y 20 de agosto", ("2015-08-13", "2015-08-20")),
        ("26 de agosto y 16 de septiembre", ("2015-08-26", "2015-09-16")),
        ("13 y 20 febrero", ("2015-02-13", "2015-02-20")),
        ("sin fecha", (None, None)),
    ],
)
def test_split_leg_dates(raw: str, expected: tuple[str | None, str | None]) -> None:
    assert split_leg_dates(raw, 2015) == expected


@pytest.mark.parametrize(
    ("phase", "stage"),
    [
        ("Grupo A", "group"),
        ("Eliminatoria de octavos de final", "playoff"),
        ("Octavos de final", "round_of_16"),
        ("Semifinales", "semifinal"),
        ("Final", "final"),
        ("Fase preliminar", "qualifying"),
        ("Zona Sur", "unknown"),
    ],
)
def test_stage_of(phase: str, stage: str) -> None:
    assert stage_of(phase) == stage


def test_2024_page_matches_the_real_tournament_format() -> None:
    matches = _page("Copa_Sudamericana_2024", 2024)
    # 16 national play-offs, 8 groups x 12, 8 knockout play-off ties, then 16/8/4 and a single final.
    assert Counter(m.stage for m in matches) == {
        "qualifying": 16,
        "group": 96,
        "playoff": 16,
        "round_of_16": 16,
        "quarterfinal": 8,
        "semifinal": 4,
        "final": 1,
    }
    final = next(m for m in matches if m.stage == "final")
    assert (final.home_team, final.home_goals, final.away_goals, final.away_team) == (
        "Racing Club",
        3,
        1,
        "Cruzeiro",
    )
    assert final.match_date == "2024-11-23"
    assert all(m.home_goals is not None and m.match_date for m in matches)


def test_2015_two_legged_ties_expand_and_flip_the_return_leg() -> None:
    matches = _page("Copa_Sudamericana_2015", 2015)
    assert len(matches) == 92
    legs = [m for m in matches if {m.home_team, m.away_team} == {"Emelec", "Juventud"}]
    first, second = sorted(legs, key=lambda m: m.match_date or "")
    assert (first.home_team, first.home_goals, first.away_goals) == ("Emelec", 0, 0)
    assert (second.home_team, second.away_team) == ("Juventud", "Emelec")
    # The aggregate column says Emelec won 3:2 on penalties, from Emelec's side.
    assert (second.home_penalties, second.away_penalties) == (2, 3)
    assert second.match_date == "2015-09-17"


def test_winner_marker_is_stripped_from_team_names() -> None:
    names = {t for m in _page("Copa_Sudamericana_2015", 2015) for t in (m.home_team, m.away_team)}
    assert not any("(" in n for n in names)


def test_row_ids_are_unique_and_stable() -> None:
    a = _page("Copa_Sudamericana_2024", 2024)
    b = _page("Copa_Sudamericana_2024", 2024)
    assert len({m.row_id for m in a}) == len(a)
    assert [m.row_id for m in a] == [m.row_id for m in b]
