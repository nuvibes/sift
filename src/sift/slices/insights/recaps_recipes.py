# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import calendar
import json
import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from operator import attrgetter

from sift.kernel.access import arrivals
from sift.kernel.access.merging import staying
from sift.kernel.db import Database, in_clause, sole_row
from sift.kernel.sql_splice import splice
from sift.slices.insights import statements, store, together
from sift.slices.insights.metrics import split_file_key
from sift.slices.insights.recaps_cards import (
    _HOURS,
    _KINDS,
    _TOGETHER,
    _TOGETHER_OVER,
    _WEEKDAYS,
    _WHOLE,
    BUILDERS,
    _said,
    within,
)
from sift.slices.insights.recaps_models import (
    KeptCard,
    NamedThing,
    Recipe,
    Wall,
    WallSlot,
)
from sift.slices.insights.recaps_periods import (
    FLOOR_SITTINGS,
    USUAL,
    Period,
    PeriodKind,
    _usual_window,
    source,
)
from sift.slices.insights.recaps_voice import USUAL_WEEKS

DECK_MOST = 18


_WEEK_DECK = (
    "headline",
    "compared",
    "top_person",
    "top_five",
    "top_site",
    "top_tag",
    "top_song",
    "top_file",
    "new_favourite",
    "rediscovered",
    "first_last",
    "when",
    "session",
    "theater",
    "theater_files",
    "downloads",
    "sift_did",
    "rated",
    "o",
)


DECKS: Mapping[PeriodKind, tuple[str, ...]] = {
    PeriodKind.DAY: (
        "headline",
        "compared",
        "top_person",
        "top_five",
        "top_site",
        "top_tag",
        "top_song",
        "first_last",
        "when",
        "theater",
        "sift_did",
        "rated",
        "o",
        "closing",
    ),
    PeriodKind.WEEK: (*_WEEK_DECK, "closing"),
    PeriodKind.MONTH: (*_WEEK_DECK, "alongside", "closing"),
    PeriodKind.YEAR: (
        "headline",
        "top_person",
        "new_favourite",
        "compared",
        "mosaic",
        "rediscovered",
        "heatmap",
        "top_five",
        "before_after",
        "when",
        "top_site",
        "session",
        "theater",
        "race",
        "alongside",
        "sift_did",
        "first_last",
        "top_song",
        "downloads",
        "theater_files",
        "rated",
        "o",
        "top_tag",
        "top_file",
        "closing",
    ),
}


_READS = frozenset(
    {
        "viewed_ms",
        "viewed_ms:kind",
        "sittings",
        "viewed_ms:person",
        "viewed_ms:site",
        "viewed_ms:tag",
        "viewed_ms:song",
        "sittings:kind",
        "viewed_ms:weekday",
        "viewed_ms:hour",
        "rated",
        "rated:file",
        "starred",
        "starred:file",
        "o",
        "files_added",
        "faces_named",
        "files_filed",
        "decided",
        "sittings:file",
        "first_file",
        "last_file",
        "new_favourites:file",
        "rediscovered:file",
        "session_ms:session",
        "session_pages:session",
        "downloads",
        "download_bytes",
        "theater_files",
    }
)


FILES_COUNTED: Mapping[str, str] = {"rated": "rated:file", "starred": "starred:file"}


_DAY = attrgetter("day")


@dataclass(frozen=True, slots=True)
class _Totals:
    rows: tuple[store.DayRow, ...]

    def between(self, low: str, high: str) -> tuple[store.DayRow, ...]:
        start = bisect_left(self.rows, low, key=_DAY)
        return self.rows[start : bisect_right(self.rows, high, lo=start, key=_DAY)]

    def of(self, first: date | str, last: date | str) -> dict[tuple[str, str], tuple[int, int]]:
        low, high = str(first), str(last)
        out: dict[tuple[str, str], tuple[int, int]] = {}
        for row in self.between(low, high):
            whole, hidden = out.get((row.metric, row.key), (0, 0))
            out[(row.metric, row.key)] = (whole + row.whole, hidden + row.hidden)
        for counted, per_file in FILES_COUNTED.items():
            files = [pair for (metric, _), pair in out.items() if metric == per_file and pair[0]]
            if files:
                out[(counted, "")] = (len(files), sum(1 for whole, hid in files if hid >= whole))
        return out


async def _totals(
    database: Database,
    user_id: str,
    first: date,
    last: date,
    metrics: Iterable[str],
    named: store.Named | None = None,
) -> _Totals:
    figures = await store.rows(database, user_id, first, last, metrics, named)
    return _Totals(tuple(sorted(figures.rows, key=_DAY)))


def _whole(totals: Mapping[tuple[str, str], tuple[int, int]], metric: str, key: str = "") -> int:
    return totals.get((metric, key), (0, 0))[0]


_FIRST_VIEWED = (
    "SELECT MIN(day) AS first FROM insight_days WHERE user_id = ? AND metric = 'sittings'"
)


_PEOPLE_NAMES = splice(
    "SELECT p.id, p.name FROM people p WHERE p.id IN (?*) AND {{STAYS}}",
    STAYS=staying("'person'", "p.id"),
)


_SITE_NAMES = splice(
    "SELECT s.id, s.name FROM sites s WHERE s.id IN (?*) AND {{STAYS}}",
    STAYS=staying("'site'", "s.id"),
)


_TAG_NAMES = "SELECT id, name FROM tags WHERE id IN (?*)"


_SONG_NAMES = "SELECT id, name FROM songs WHERE id IN (?*)"


TOP_FIVE = 5
MOSAIC = 5


async def _names(database: Database, statement: str, ids: Sequence[str]) -> dict[str, str]:
    if not ids:
        return {}
    sql, params = in_clause(statement, list(ids))
    return {str(row["id"]): str(row["name"]) for row in await database.fetch_all(sql, params)}


async def _top(
    database: Database,
    totals: Mapping[tuple[str, str], tuple[int, int]],
    metric: str,
    kind: str,
    names_of: str,
    most: int = 1,
) -> list[NamedThing]:
    ranked = sorted(
        ((whole, key) for (asked, key), (whole, _) in totals.items() if asked == metric and whole),
        key=lambda pair: (-pair[0], pair[1]),
    )
    names = await _names(database, names_of, [key for _, key in ranked[:20]])
    found = [
        NamedThing(kind=kind, id=key, name=names[key]) for _, key in ranked[:20] if key in names
    ]
    return found[:most]


def _sources(
    totals: Mapping[tuple[str, str], tuple[int, int]],
    wanted: Iterable[tuple[str, str]],
    *,
    before: bool = False,
) -> dict[str, int]:
    return {
        source(metric, key, before=before): _whole(totals, metric, key) for metric, key in wanted
    }


Totals = Mapping[tuple[str, str], tuple[int, int]]


async def build(
    database: Database, user_id: str, period: Period, *, today: date, floor: bool = True
) -> list[KeptCard] | None:
    before, (usual_first, _) = period.previous(), _usual_window(period)
    rows = await _totals(database, user_id, min(before.first, usual_first), period.last, _READS)
    totals = rows.of(period.first, period.last)
    if floor and _whole(totals, "sittings") < FLOOR_SITTINGS:
        return None
    recipes = _figure_recipes(totals)
    first = await _first_viewed(database, user_id)
    recipes["compared"] = _compared_recipe(first, rows, period, totals)
    named, person = await _named_recipes(database, totals)
    recipes.update(named)
    _with_usual(recipes, rows, period, first)
    recipes.update(await _file_recipes(database, user_id, rows, period, totals))
    recipes["theater_files"] = await _wall_recipe(
        database, user_id, period, totals, recipes["theater_files"]
    )
    if period.kind is PeriodKind.YEAR:
        recipes.update(_year_recipes(rows, period, totals, recipes))
    alongside = _together_recipe(rows, period, person)
    if alongside is not None:
        recipes["alongside"] = alongside
    return _cards(recipes, period, today, accent_of=_most_viewed_file(recipes))


_LIVE_READS = frozenset({"viewed_ms", "viewed_ms:kind", "sittings"})


async def live_cards(
    database: Database, user_id: str, period: Period, *, today: date
) -> list[KeptCard]:
    before, (usual_first, _) = period.previous(), _usual_window(period)
    first_day = min(before.first, usual_first)
    rows = await _totals(database, user_id, first_day, period.last, _LIVE_READS)
    totals = rows.of(period.first, period.last)
    first = await _first_viewed(database, user_id)
    recipes = {
        "headline": _figure_recipes(totals)["headline"],
        "compared": _compared_recipe(first, rows, period, totals),
    }
    return _cards(recipes, period, today)


def _most_viewed_file(recipes: Mapping[str, Recipe]) -> str | None:
    for kind in ("top_file", "mosaic"):
        recipe = recipes.get(kind)
        if recipe is not None and recipe.named:
            return recipe.named[0].id
    return None


def _figure_recipes(totals: Totals) -> dict[str, Recipe]:
    return {
        "headline": Recipe(
            sources=_sources(
                totals,
                [("viewed_ms", ""), ("sittings", "")]
                + [("viewed_ms:kind", kind) for kind in _KINDS],
            )
        ),
        "when": Recipe(
            sources=_sources(
                totals,
                [("viewed_ms", "")]
                + [("viewed_ms:weekday", day) for day in _WEEKDAYS]
                + [("viewed_ms:hour", hour) for hour in _HOURS],
            )
        ),
        "theater": Recipe(
            sources=_sources(
                totals,
                [("viewed_ms:kind", statements.THEATER), ("sittings:kind", statements.THEATER)],
            )
        ),
        "rated": Recipe(sources=_sources(totals, [("rated", ""), ("starred", "")])),
        "o": Recipe(sources=_sources(totals, [("o", "")])),
        "sift_did": Recipe(
            sources=_sources(
                totals,
                [("files_added", ""), ("faces_named", ""), ("files_filed", ""), ("decided", "")],
            )
        ),
        "session": _session_recipe(totals),
        "downloads": Recipe(sources=_sources(totals, [("downloads", ""), ("download_bytes", "")])),
        "theater_files": Recipe(
            sources=_sources(
                totals, [("theater_files", key) for key in _keys(totals, "theater_files")]
            )
        ),
        "closing": Recipe(sources=_sources(totals, [("sittings", "")])),
    }


async def _first_viewed(database: Database, user_id: str) -> str | None:
    row = sole_row(await database.fetch_one(_FIRST_VIEWED, (user_id,)))
    return None if row["first"] is None else str(row["first"])


def _compared_recipe(first: str | None, rows: _Totals, period: Period, totals: Totals) -> Recipe:
    now = _sources(totals, [("viewed_ms", "")])
    if period.kind is PeriodKind.DAY:
        usual_first, usual_last = _usual_window(period)
        earlier = rows.of(usual_first, usual_last)
        counted = (
            0
            if first is None
            else (usual_last - max(usual_first, date.fromisoformat(first))).days + 1
        )
        usual = {
            source(metric, scope=USUAL): _whole(earlier, metric)
            for metric in ("viewed_ms", "sittings")
        }
        return Recipe(
            sources={**now, **usual, source("days", scope=USUAL): max(counted, 0)},
            compares=counted >= statements.USUAL_FLOOR_DAYS
            and _whole(earlier, "sittings") >= FLOOR_SITTINGS,
        )
    before = period.previous()
    earlier = rows.of(before.first, before.last)
    return Recipe(
        sources={**now, **_sources(earlier, [("viewed_ms", "")], before=True)},
        compares=first is not None
        and first <= before.first.isoformat()
        and _whole(earlier, "sittings") >= FLOOR_SITTINGS,
    )


async def _named_recipes(
    database: Database, totals: Totals
) -> tuple[dict[str, Recipe], NamedThing | None]:
    people = await _top(database, totals, "viewed_ms:person", "person", _PEOPLE_NAMES, TOP_FIVE)
    out: dict[str, Recipe] = {}
    if len(people) > 1:
        out["top_five"] = Recipe(
            sources=_sources(totals, [("viewed_ms:person", one.id) for one in people]),
            named=people,
        )
    crowned = [("top_person", people[:1])]
    for kind, names in (("site", _SITE_NAMES), ("tag", _TAG_NAMES), ("song", _SONG_NAMES)):
        crowned.append(
            (f"top_{kind}", await _top(database, totals, f"viewed_ms:{kind}", kind, names))
        )
    for card, found in crowned:
        for one in found:
            out[card] = Recipe(
                sources=_sources(totals, [(f"viewed_ms:{one.kind}", one.id)]), named=[one]
            )
    return out, people[0] if people else None


_USUAL_OF: Mapping[str, tuple[tuple[str, str], ...]] = {
    "theater": (("viewed_ms:kind", statements.THEATER),),
    "sift_did": (("files_added", ""),),
}


def _with_usual(
    recipes: dict[str, Recipe], rows: _Totals, period: Period, first: str | None
) -> None:
    totals = rows.of(period.first, period.last)
    for card in ("top_person", "top_site", "top_tag", "top_song"):
        if card in recipes:
            recipes[card].sources.update(_sources(totals, [("viewed_ms", "")]))
    if not recipes["compared"].compares:
        return
    if period.kind is not PeriodKind.DAY:
        earlier = rows.of(period.previous().first, period.previous().last)
        recipes["when"].sources.update(
            _sources(earlier, [("viewed_ms:hour", hour) for hour in _HOURS], before=True)
        )
        for card, wanted in _USUAL_OF.items():
            recipes[card].sources.update(_sources(earlier, wanted, before=True))
        return
    usual = rows.of(*_usual_window(period))
    recipes["when"].sources.update(
        {
            source("viewed_ms:hour", hour, scope=USUAL): _whole(usual, "viewed_ms:hour", hour)
            for hour in _HOURS
        }
    )
    weekdays = [
        day
        for back in range(1, USUAL_WEEKS + 1)
        if first is not None and (day := period.first - timedelta(weeks=back)).isoformat() >= first
    ]
    for card, wanted in _USUAL_OF.items():
        for metric, key in wanted:
            for day in weekdays:
                whole = _whole(rows.of(day, day), metric, key)
                recipes[card].sources[source(metric, within(key, day, day), scope=USUAL)] = whole


def _cards(
    recipes: Mapping[str, Recipe], period: Period, today: date, *, accent_of: str | None = None
) -> list[KeptCard]:
    cards: list[KeptCard] = []
    for kind in DECKS[period.kind]:
        recipe = recipes.get(kind)
        if recipe is None:
            continue
        card = _said(kind, BUILDERS[kind](recipe.sources, recipe, period, today), recipe.sources)
        if card is None:
            continue
        cards.append(
            KeptCard(
                **card.model_dump(exclude={"hidden_things"}),
                hidden_things=[one.id for one in recipe.named],
                recipe=recipe,
                accent_of=accent_of,
            )
        )
    return cards if len(cards) <= DECK_MOST else [*cards[: DECK_MOST - 1], cards[-1]]


def _keys(totals: Mapping[tuple[str, str], tuple[int, int]], metric: str) -> list[str]:
    return sorted(key for (asked, key), (whole, _) in totals.items() if asked == metric and whole)


def _ranked(totals: Mapping[tuple[str, str], tuple[int, int]], metric: str) -> list[str]:
    found = [
        (whole, key) for (asked, key), (whole, _) in totals.items() if asked == metric and whole
    ]
    return [key for _, key in sorted(found, key=lambda pair: (-pair[0], pair[1]))]


def _session_recipe(totals: Mapping[tuple[str, str], tuple[int, int]]) -> Recipe:
    longest = _ranked(totals, "session_ms:session")[:1]
    wanted = [("session_ms:session", key) for key in longest]
    return Recipe(
        sources=_sources(totals, wanted + [("session_pages:session", key) for key in longest])
    )


async def _names_shown(database: Database, user_id: str, files: Iterable[str]) -> dict[str, str]:
    seen = await store.shown_files(database.fetch_all, user_id, files, hidden_too=True)
    rows = await arrivals.file_names(database.fetch_all, sorted(seen))
    return {str(row["id"]): str(row["name"]) for row in rows}


async def _file_recipes(
    database: Database,
    user_id: str,
    rows: _Totals,
    period: Period,
    totals: Mapping[tuple[str, str], tuple[int, int]],
) -> dict[str, Recipe]:
    ranked = {kind: _ranked(totals, metric)[:20] for kind, metric in _FILE_CARDS.items()}
    low, high = period.first.isoformat(), period.last.isoformat()
    inside = [row for row in rows.rows if low <= row.day <= high]
    firsts = sorted((row.whole, row.key) for row in inside if row.metric == "first_file")
    lasts = sorted(
        ((row.whole, row.key) for row in inside if row.metric == "last_file"), reverse=True
    )
    ids = {split_file_key(key)[1] for keys in ranked.values() for key in keys}
    ids |= {key for _, key in (*firsts, *lasts)}
    names = await _names_shown(database, user_id, ids)
    out: dict[str, Recipe] = {}
    most = [key for key in ranked["top_file"] if split_file_key(key)[1] in names][:MOSAIC]
    if len(most) > 1:
        out["mosaic"] = Recipe(
            sources=_sources(totals, [("sittings:file", key) for key in most]),
            named=_distinct_named([split_file_key(key)[1] for key in most], names),
        )
    for kind, keys in ranked.items():
        key = next((key for key in keys if split_file_key(key)[1] in names), None)
        if key is not None:
            asset = split_file_key(key)[1]
            out[kind] = Recipe(
                sources=_sources(totals, [(_FILE_CARDS[kind], key)]),
                named=[NamedThing(kind="asset", id=asset, name=names[asset])],
            )
    first = _distinct([(at, key) for at, key in firsts if key in names])
    last = _distinct([(at, key) for at, key in lasts if key in names])
    if first and last:
        out["first_last"] = Recipe(
            sources={
                **{source("first_file", key): at for at, key in first},
                **{source("last_file", key): at for at, key in last},
                **_sources(totals, [("files_added", "")]),
            },
            named=_distinct_named([key for _, key in (*first, *last)], names),
        )
    return out


_WALL_OF = (
    "SELECT a.shape, (SELECT COUNT(*) FROM theater_cells c WHERE c.arrangement_id = a.id) AS cells"
    " FROM theater_arrangements a WHERE a.id = ? AND a.user_id = ?"
)

_WALL_FILES = (
    "SELECT p.asset_id AS asset, COUNT(*) AS plays FROM plays p"
    " JOIN theater_sessions t ON t.user_id = p.user_id AND t.session = p.theater_session"
    " WHERE p.user_id = ? AND t.arrangement_id = ? AND p.screen = 'theater'"
    " AND p.asset_id IS NOT NULL AND p.started_at >= ? AND p.started_at < ?"
    " GROUP BY p.asset_id ORDER BY plays DESC, p.asset_id LIMIT ?"
)

WALL_MOST = 9


def wall_of(stored: object, cells: int) -> Wall | None:
    try:
        held = json.loads(stored) if isinstance(stored, str) else None
        wall = Wall.model_validate(held) if isinstance(held, dict) else None
    except ValueError:
        wall = None
    if wall is not None and 0 < len(wall.slots) <= WALL_MOST:
        return wall
    count = min(cells, WALL_MOST)
    if count <= 0:
        return None
    cols = math.ceil(math.sqrt(count))
    return Wall(
        rows=math.ceil(count / cols),
        cols=cols,
        slots=[
            WallSlot(row=at // cols, col=at % cols, row_span=1, col_span=1) for at in range(count)
        ],
    )


async def _wall_recipe(
    database: Database, user_id: str, period: Period, totals: Totals, recipe: Recipe
) -> Recipe:
    used = [key for key in _ranked(totals, "theater_files") if key]
    found = await database.fetch_one(_WALL_OF, (used[0], user_id)) if used else None
    wall = None if found is None else wall_of(found["shape"], int(found["cells"]))
    if wall is None:
        return recipe
    start, end = store.day_bounds(period.first)[0], store.day_bounds(period.last)[1]
    shown = [
        str(row["asset"])
        for row in await database.fetch_all(
            _WALL_FILES, (user_id, used[0], start, end, len(wall.slots))
        )
    ]
    names = await _names_shown(database, user_id, shown)
    keys = [key for key in _keys(totals, "sittings:file") if split_file_key(key)[1] in names]
    return Recipe(
        sources={**recipe.sources, **_sources(totals, [("sittings:file", key) for key in keys])},
        named=_distinct_named([one for one in shown if one in names], names),
        wall=wall,
    )


_FILE_CARDS: Mapping[str, str] = {
    "top_file": "sittings:file",
    "new_favourite": "new_favourites:file",
    "rediscovered": "rediscovered:file",
}


def _distinct(moments: Sequence[tuple[int, str]], most: int = 2) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for at, key in moments:
        if key not in {one for _, one in out}:
            out.append((at, key))
    return out[:most]


def _distinct_named(keys: Sequence[str], names: Mapping[str, str]) -> list[NamedThing]:
    return [NamedThing(kind="asset", id=key, name=names[key]) for key in dict.fromkeys(keys)]


def _together_recipe(rows: _Totals, period: Period, person: NamedThing | None) -> Recipe | None:
    if period.kind not in _TOGETHER_OVER:
        return None
    daily: dict[str, dict[tuple[str, str], int]] = {}
    for row in rows.rows:
        daily.setdefault(row.day, {})
        daily[row.day][(row.metric, row.key)] = (
            daily[row.day].get((row.metric, row.key), 0) + row.whole
        )
    _, spans = together.closed_spans(period.said_on(period.last + timedelta(days=1)))
    pairs = together.together_pairs(
        together.series_of(daily, spans, None if person is None else person.id)
    )
    if not pairs:
        return None
    best = pairs[0]
    totals = rows.of(period.first, period.last)
    sources = {f"{_TOGETHER}{best.first}|{best.second}": best.n}
    for measure in (best.first, best.second):
        metric, key = together.MEASURES[measure]
        key = person.id if measure == "person" and person is not None else key
        sources[source(metric, key)] = _whole(totals, metric, key)
        sources[_WHOLE + source(metric, key)] = _whole(totals, metric, key)
    named = [person] if person is not None and "person" in (best.first, best.second) else []
    return Recipe(sources=sources, named=named)


def _daily(
    rows: _Totals, period: Period, metric: str, keys: set[str]
) -> dict[tuple[str, date], int]:
    low, high = period.first.isoformat(), period.last.isoformat()
    out: dict[tuple[str, date], int] = {}
    for row in rows.rows:
        if row.metric == metric and row.key in keys and low <= row.day <= high and row.whole:
            at = (row.key, date.fromisoformat(row.day))
            out[at] = out.get(at, 0) + row.whole
    return out


def _monthly(daily: Mapping[tuple[str, date], int]) -> dict[tuple[str, int], int]:
    out: dict[tuple[str, int], int] = {}
    for (key, day), whole in daily.items():
        out[(key, day.month)] = out.get((key, day.month), 0) + whole
    return out


def _month(period: Period, month: int) -> tuple[date, date]:
    year = period.first.year
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def _year_recipes(
    rows: _Totals, period: Period, totals: Totals, recipes: Mapping[str, Recipe]
) -> dict[str, Recipe]:
    days = {
        source("viewed_ms", within("", day, day)): whole
        for (_, day), whole in sorted(_daily(rows, period, "viewed_ms", {""}).items())
    }
    out: dict[str, Recipe] = {"heatmap": Recipe(sources=days)} if days else {}
    kinds = _monthly(_daily(rows, period, "viewed_ms:kind", set(_KINDS)))
    months = sorted({month for (_, month), whole in kinds.items() if whole})
    if len(months) > 1:
        out["before_after"] = Recipe(
            sources={
                source("viewed_ms:kind", within(kind, *_month(period, month))): kinds.get(
                    (kind, month), 0
                )
                for month in (months[0], months[-1])
                for kind in _KINDS
            }
        )
    five = recipes.get("top_five")
    if five is not None:
        people = _monthly(_daily(rows, period, "viewed_ms:person", {one.id for one in five.named}))
        out["race"] = Recipe(
            sources={
                **five.sources,
                **{
                    source("viewed_ms:person", within(key, *_month(period, month))): whole
                    for (key, month), whole in sorted(people.items())
                },
            },
            named=five.named,
        )
    out["closing"] = _summary_recipe(totals, recipes, days)
    return out


def _summary_recipe(
    totals: Totals, recipes: Mapping[str, Recipe], days: Mapping[str, int]
) -> Recipe:
    named = [
        one for card in ("top_person", "top_site") if card in recipes for one in recipes[card].named
    ]
    return Recipe(
        sources={
            **_sources(totals, [("sittings", ""), ("viewed_ms", ""), ("files_added", "")]),
            **{
                source(f"viewed_ms:{one.kind}", one.id): _whole(
                    totals, f"viewed_ms:{one.kind}", one.id
                )
                for one in named
            },
            **days,
        },
        named=named,
    )


def body_of(cards: Sequence[KeptCard]) -> str:
    return "[" + ",".join(card.model_dump_json() for card in cards) + "]"
