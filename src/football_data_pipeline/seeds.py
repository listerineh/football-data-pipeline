"""Hand-maintained reference data shipped with the code: city altitudes per team
and team-name aliases."""

import json
from importlib import resources
from typing import TypedDict


class City(TypedDict):
    altitude: int
    teams: list[str]


def city_mappings() -> dict[str, City]:
    data: dict[str, City] = json.loads(resources.files(__package__).joinpath("data/city_mappings.json").read_text())
    return data


def team_aliases() -> dict[str, str]:
    data: dict[str, str] = json.loads(resources.files(__package__).joinpath("data/team_aliases.json").read_text())
    return data


def team_locations() -> dict[str, tuple[str, int]]:
    """team -> (city, altitude in metres)."""
    return {team: (city, c["altitude"]) for city, c in city_mappings().items() for team in c["teams"]}
