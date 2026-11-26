"""Row-level data quality: every parsed row is either valid or quarantined
with explicit reasons. Nothing is dropped silently."""

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from football_data_pipeline.parse import MONTHS, ParsedMatch

_HAS_DIGIT = re.compile(r"\d")
_MONTH_WORD = re.compile(r"\b(" + "|".join(MONTHS) + r")\b", re.IGNORECASE)


@dataclass(frozen=True)
class Quarantined:
    row: ParsedMatch
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {**self.row.to_dict(), "reasons": list(self.reasons)}


@dataclass
class QualityReport:
    valid: list[ParsedMatch] = field(default_factory=list)
    quarantined: list[Quarantined] = field(default_factory=list)

    @property
    def reason_counts(self) -> dict[str, int]:
        return dict(Counter(r for q in self.quarantined for r in q.reasons))

    def summary(self) -> dict[str, object]:
        return {
            "rows_in": len(self.valid) + len(self.quarantined),
            "valid": len(self.valid),
            "quarantined": len(self.quarantined),
            "reasons": self.reason_counts,
        }


_NOT_PLAYED = re.compile(r"cancelad|suspendid|anulad|w\.?\s?o\.?|no se jug|aplazad", re.IGNORECASE)


def _team_problems(name: str, side: str, known_teams: frozenset[str]) -> list[str]:
    if not name:
        return [f"{side}_team_missing"]
    if name in known_teams:  # "12 de Octubre" and "2 de Mayo" are real clubs
        return []
    if _HAS_DIGIT.search(name) or _MONTH_WORD.search(name):
        return [f"{side}_team_looks_like_date_or_score"]
    if len(name) > 60:
        return [f"{side}_team_too_long"]
    return []


def normalize_team(name: str, aliases: Mapping[str, str]) -> str:
    return aliases.get(name.strip(), name.strip())


def validate(
    rows: Iterable[ParsedMatch],
    aliases: Mapping[str, str] | None = None,
    known_teams: Iterable[str] = (),
) -> QualityReport:
    """Split rows into valid and quarantined.

    ``known_teams`` (from the city mapping seed) prevents clubs whose names
    contain dates from being mistaken for parse errors.
    """
    aliases = aliases or {}
    known = frozenset(known_teams)
    report = QualityReport()
    seen: set[tuple[str, int, str | None, str, str]] = set()
    for raw in rows:
        row = replace(
            raw,
            home_team=normalize_team(raw.home_team, aliases),
            away_team=normalize_team(raw.away_team, aliases),
        )
        reasons = _team_problems(row.home_team, "home", known) + _team_problems(row.away_team, "away", known)
        if row.home_goals is None or row.away_goals is None:
            reasons.append("not_played" if _NOT_PLAYED.search(row.score_raw) else "score_unparsed")
        if row.match_date is None:
            reasons.append("date_unparsed")
        elif int(row.match_date[:4]) not in (row.season, row.season + 1):
            # 2020 editions finished in January 2021, so season + 1 is legitimate.
            reasons.append("date_outside_season")
        if row.home_team and row.home_team == row.away_team:
            reasons.append("same_team_both_sides")
        key = (row.tournament, row.season, row.match_date, row.home_team, row.away_team)
        if not reasons and key in seen:
            reasons.append("duplicate")
        if reasons:
            report.quarantined.append(Quarantined(row=row, reasons=tuple(reasons)))
        else:
            seen.add(key)
            report.valid.append(row)
    return report
