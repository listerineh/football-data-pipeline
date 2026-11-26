"""Parse CONMEBOL tournament pages from es.wikipedia.org into match rows.

Three table shapes carry matches on these pages:

* Match list (group stage, preliminary rounds): a table whose header row has
  Fecha / Lugar / Local / Resultado / Visitante (or "Equipo local" ...).
  Columns are located by header text, not position, because seasons differ.
* Two-legged ties: Fechas / Local en la ida / Global / Local en la vuelta /
  Ida / Vuelta. Each row becomes two matches; both leg scores are written
  from the first team's point of view, so the return leg is flipped.
* Knockout boxes: one ``table.vevent`` per match with date, home, score,
  away and venue in its first row.

The parser is deliberately permissive: it emits every row that looks like a
match and leaves judgement to ``quality.validate``, so bad rows end up in
quarantine with a reason instead of disappearing.
"""

import hashlib
import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

# Wikipedia editors sometimes type U+02D0 (modifier colon) or an en dash instead of a colon.
_SCORE = re.compile(r"^\s*(\d{1,2})\s*[:\u02d0\u2013-]\s*(\d{1,2})")
_PENALTIES = re.compile(r"\(\s*(\d{1,2})\s*[:\u02d0\u2013-]\s*(\d{1,2})\s*p", re.IGNORECASE)
_DATE = re.compile(r"(\d{1,2})\s+de\s+([a-záéíóú]+)(?:\s+de\s+(\d{4}))?", re.IGNORECASE)
# "13 y 20 de agosto", "30 de julio y 6 de agosto", and the typo "13 y 20 febrero"
_TWO_DATES = re.compile(
    r"(\d{1,2})(?:\s+de\s+([a-záéíóú]+))?\s+y\s+(\d{1,2})\s+(?:de\s+)?([a-záéíóú]+)",
    re.IGNORECASE,
)
_FOOTNOTE = re.compile(r"\[\s*[\w\s]{1,4}\s*\]")
# "( v. )" marks the winner of a two-legged tie; it is not part of the name.
_WINNER_MARK = re.compile(r"\(\s*v\.\s*\)", re.IGNORECASE)
_SPACES = re.compile(r"\s+")

# Checked in order: the first matching rule wins, so specific phrases such as
# "Eliminatoria de octavos" must come before "octavos".
_STAGE_RULES = (
    ("eliminatoria", "playoff"),
    ("play-off", "playoff"),
    ("playoff", "playoff"),
    ("grupo", "group"),
    ("dieciseisavos", "round_of_32"),
    ("octavos", "round_of_16"),
    ("cuartos", "quarterfinal"),
    ("semifinal", "semifinal"),
    ("final", "final"),
    ("preliminar", "qualifying"),
    ("primera fase", "qualifying"),
    ("segunda fase", "qualifying"),
    ("tercera fase", "qualifying"),
)


@dataclass(frozen=True)
class ParsedMatch:
    tournament: str
    season: int
    stage: str
    phase: str
    date_raw: str
    match_date: str | None
    home_team: str
    away_team: str
    score_raw: str
    home_goals: int | None
    away_goals: int | None
    home_penalties: int | None
    away_penalties: int | None
    venue: str | None
    source_url: str

    @property
    def row_id(self) -> str:
        key = "|".join(
            (
                self.tournament,
                str(self.season),
                self.phase,
                self.date_raw,
                self.home_team,
                self.away_team,
                self.score_raw,
            )
        )
        return hashlib.sha1(key.encode()).hexdigest()[:16]

    def to_dict(self) -> dict[str, object]:
        return {"row_id": self.row_id, **asdict(self)}


@dataclass
class _Context:
    tournament: str
    season: int
    source_url: str
    headings: dict[int, str] = field(default_factory=dict)

    def enter(self, level: int, text: str) -> None:
        self.headings = {lvl: t for lvl, t in self.headings.items() if lvl < level}
        self.headings[level] = text

    @property
    def phase(self) -> str:
        return " / ".join(t for _, t in sorted(self.headings.items()) if t)

    @property
    def stage(self) -> str:
        # Most specific heading first: "Final" > "Ida" is final, "Primera fase" > "Zona Sur" is qualifying.
        for _, text in sorted(self.headings.items(), reverse=True):
            stage = stage_of(text)
            if stage != "unknown":
                return stage
        return "unknown"


def clean_text(node: Node) -> str:
    text = node.text(separator=" ", strip=True)
    text = _FOOTNOTE.sub("", text)
    text = _WINNER_MARK.sub("", text)
    return _SPACES.sub(" ", text).strip()


def parse_score(raw: str) -> tuple[int | None, int | None, int | None, int | None]:
    m = _SCORE.match(raw)
    if not m:
        return None, None, None, None
    pens = _PENALTIES.search(raw)
    hp, ap = (int(pens.group(1)), int(pens.group(2))) if pens else (None, None)
    return int(m.group(1)), int(m.group(2)), hp, ap


def _iso(day: int, month_name: str, year: int) -> str | None:
    month = MONTHS.get(month_name.lower())
    if month is None or not 1 <= day <= 31:
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def parse_date(raw: str, season: int) -> str | None:
    m = _DATE.search(raw)
    if not m:
        return None
    return _iso(int(m.group(1)), m.group(2), int(m.group(3)) if m.group(3) else season)


def split_leg_dates(raw: str, season: int) -> tuple[str | None, str | None]:
    m = _TWO_DATES.search(raw)
    if not m:
        return None, None
    first_month = m.group(2) or m.group(4)
    return _iso(int(m.group(1)), first_month, season), _iso(int(m.group(3)), m.group(4), season)


def stage_of(phase: str) -> str:
    p = phase.lower()
    for needle, stage in _STAGE_RULES:
        if needle in p:
            return stage
    return "unknown"


def _rows(table: Node) -> Iterator[Node]:
    """Direct rows of a table, not rows of tables nested inside it."""
    for child in table.iter():
        if child.tag == "tr":
            yield child
        elif child.tag in ("tbody", "thead"):
            yield from (row for row in child.iter() if row.tag == "tr")


def _cells(row: Node) -> list[str]:
    return [clean_text(c) for c in row.iter() if c.tag in ("td", "th")]


def _find(texts: list[str], predicate: "re.Pattern[str]") -> int | None:
    for i, t in enumerate(texts):
        if predicate.search(t.lower()):
            return i
    return None


_H_DATE = re.compile(r"^fechas?$")
_H_VENUE = re.compile(r"^(lugar|estadio|sede|ciudad)")
_H_HOME = re.compile(r"^(equipo )?local$")
_H_SCORE = re.compile(r"^(resultado|marcador)$")
_H_AWAY = re.compile(r"^(equipo )?visitante$")
_H_LEG1_TEAM = re.compile(r"local en (la )?ida")
_H_LEG2_TEAM = re.compile(r"local en (la )?vuelta")
_H_AGG = re.compile(r"^global$")
_H_LEG1 = re.compile(r"^ida$")
_H_LEG2 = re.compile(r"^vuelta$")


def _match_list(texts: list[str]) -> dict[str, int] | None:
    cols = {
        "date": _find(texts, _H_DATE),
        "venue": _find(texts, _H_VENUE),
        "home": _find(texts, _H_HOME),
        "score": _find(texts, _H_SCORE),
        "away": _find(texts, _H_AWAY),
    }
    if cols["home"] is None or cols["score"] is None or cols["away"] is None:
        return None
    return {k: v for k, v in cols.items() if v is not None}


def _tie_list(texts: list[str]) -> dict[str, int] | None:
    cols = {
        "date": _find(texts, _H_DATE),
        "team1": _find(texts, _H_LEG1_TEAM),
        "team2": _find(texts, _H_LEG2_TEAM),
        "leg1": _find(texts, _H_LEG1),
        "leg2": _find(texts, _H_LEG2),
        "aggregate": _find(texts, _H_AGG),
    }
    if any(cols[k] is None for k in ("team1", "team2", "leg1", "leg2")):
        return None
    return {k: v for k, v in cols.items() if v is not None}


def _table(table: Node, ctx: _Context) -> Iterator[ParsedMatch]:
    match_cols: dict[str, int] | None = None
    tie_cols: dict[str, int] | None = None
    for row in _rows(table):
        texts = _cells(row)
        if match_cols is None and tie_cols is None:
            tie_cols = _tie_list(texts)
            if tie_cols is None:
                match_cols = _match_list(texts)
            continue
        if match_cols is not None and len(texts) > max(match_cols.values()):
            yield _make(
                ctx,
                texts[match_cols["date"]] if "date" in match_cols else "",
                texts[match_cols["home"]],
                texts[match_cols["score"]],
                texts[match_cols["away"]],
                texts[match_cols["venue"]] if "venue" in match_cols else None,
            )
        elif tie_cols is not None and len(texts) > max(tie_cols.values()):
            yield from _legs(ctx, texts, tie_cols)


def _legs(ctx: _Context, texts: list[str], cols: dict[str, int]) -> Iterator[ParsedMatch]:
    dates = texts[cols["date"]] if "date" in cols else ""
    d1, d2 = split_leg_dates(dates, ctx.season)
    team1, team2 = texts[cols["team1"]], texts[cols["team2"]]
    yield _make(ctx, dates, team1, texts[cols["leg1"]], team2, None, match_date=d1, leg="ida")
    # The return-leg score is written as team1:team2 although team2 is at home.
    # A shoot-out, when there was one, is shown in the aggregate column.
    g1, g2, _, _ = parse_score(texts[cols["leg2"]])
    _, _, p1, p2 = parse_score(texts[cols["aggregate"]]) if "aggregate" in cols else (None, None, None, None)
    flipped = texts[cols["leg2"]]
    if g1 is not None and g2 is not None:
        flipped = f"{g2}:{g1}" + (f" ({p2}:{p1} p.)" if p1 is not None and p2 is not None else "")
    yield _make(ctx, dates, team2, flipped, team1, None, match_date=d2, leg="vuelta")


def _knockout_box(table: Node, ctx: _Context) -> Iterator[ParsedMatch]:
    first = next(_rows(table), None)
    if first is None:
        return
    texts = [clean_text(c) for c in first.iter() if c.tag == "td"]
    if len(texts) < 4:
        return
    yield _make(
        ctx,
        texts[0],
        texts[1],
        texts[2],
        texts[3],
        texts[4] if len(texts) > 4 else None,
    )


def _make(
    ctx: _Context,
    date_raw: str,
    home: str,
    score: str,
    away: str,
    venue: str | None,
    match_date: str | None = None,
    leg: str | None = None,
) -> ParsedMatch:
    hg, ag, hp, ap = parse_score(score)
    return ParsedMatch(
        tournament=ctx.tournament,
        season=ctx.season,
        stage=ctx.stage,
        phase=ctx.phase + (f" / {leg}" if leg else ""),
        date_raw=date_raw,
        match_date=match_date if leg else parse_date(date_raw, ctx.season),
        home_team=home,
        away_team=away,
        score_raw=score,
        home_goals=hg,
        away_goals=ag,
        home_penalties=hp,
        away_penalties=ap,
        venue=(venue.split(",")[0].strip() or None) if venue else None,
        source_url=ctx.source_url,
    )


def parse_page(html: str, tournament: str, season: int, source_url: str) -> list[ParsedMatch]:
    tree = HTMLParser(html)
    root = tree.css_first("div.mw-parser-output") or tree.body
    if root is None:
        return []
    ctx = _Context(tournament=tournament, season=season, source_url=source_url)
    matches: list[ParsedMatch] = []
    for node in root.traverse():
        if node.tag in ("h2", "h3", "h4", "h5"):
            ctx.enter(int(node.tag[1]), clean_text(node).removesuffix("[editar]").strip())
        elif node.tag == "table":
            classes = (node.attributes.get("class") or "").split()
            if "vevent" in classes:
                matches.extend(_knockout_box(node, ctx))
            else:
                matches.extend(_table(node, ctx))
    return matches
