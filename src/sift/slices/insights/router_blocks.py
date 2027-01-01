# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from sift.kernel.access import (
    MAX_PAGE_SIZE,
    AllOf,
    AssetFilter,
    Concealment,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.access.sentences import Line
from sift.kernel.db import Database
from sift.kernel.jobs.families import FAMILY_LABELS, Family
from sift.kernel.wire import HistoryPiece, pieces_of
from sift.kernel.workbench import Card, Workbench
from sift.slices.insights import statements as st
from sift.slices.insights import store, together
from sift.slices.insights.metrics import MINUTES, WORK, split_file_key
from sift.slices.insights.models import (
    Bar,
    BarPart,
    Calendar,
    Chart,
    DayValue,
    Figure,
    InsightsBlock,
    NamedList,
    NamedRow,
    Unit,
)
from sift.slices.insights.naming import LIST_LENGTH, known, named_list, top
from sift.slices.insights.statements import Moment, Period

COMPARED_METRICS = frozenset({"viewed_ms", "sittings"})


USUAL_DAYS = st.USUAL_DAYS


USUAL_FLOOR_DAYS = st.USUAL_FLOOR_DAYS


TITLES: Mapping[str, str] = {
    "overview": "Overview",
    "most_viewed": "Most viewed",
    "by_kind": "By kind",
    "theater": "Theater",
    "sittings": "Opens",
    "when": "When",
    "opinions": "Opinions",
    "alongside": "Alongside",
    "organizing": "Organizing",
    "arrived": "What was imported",
    "machine": "What Sift did",
}


VIEWING_BLOCKS = ("overview", "most_viewed", "by_kind", "theater", "sittings", "when", "opinions")


@dataclass
class Book:
    locked: bool
    shown: dict[tuple[str, str], int] = field(default_factory=dict)
    hidden: dict[tuple[str, str], int] = field(default_factory=dict)
    daily: dict[str, dict[tuple[str, str], int]] = field(default_factory=dict)
    any_hidden: bool = False
    part_hidden: set[str] = field(default_factory=set)

    @classmethod
    def of(cls, rows: Iterable[store.DayRow], *, locked: bool) -> Book:
        book = cls(locked=locked)
        for row in rows:
            value = row.shown(locked=locked)
            where = (row.metric, row.key)
            book.daily.setdefault(row.day, {})[where] = value
            if row.hidden > 0:
                book.any_hidden = True
                book.part_hidden.add(row.metric)
            if row.metric in MINUTES:
                continue
            book.shown[where] = book.shown.get(where, 0) + value
            if not locked:
                book.hidden[where] = book.hidden.get(where, 0) + row.hidden
        return book

    def total(self, metric: str) -> int:
        return self.shown.get((metric, ""), 0)

    def hidden_of(self, metric: str, key: str = "") -> int:
        return self.hidden.get((metric, key), 0)

    def keyed(self, metric: str) -> dict[str, int]:
        found = {
            key: value for (name, key), value in self.shown.items() if name == metric and value > 0
        }
        return dict(sorted(found.items(), key=lambda one: (-one[1], one[0])))

    def files(self, metric: str) -> tuple[int, int]:
        whole = hidden = 0
        for (name, key), value in self.shown.items():
            if name != metric or value <= 0:
                continue
            whole += 1
            if not self.locked and self.hidden.get((name, key), 0) >= value:
                hidden += 1
        return whole, hidden

    def files_figure(self, label: str, metric: str) -> Figure:
        whole, hidden = self.files(metric)
        return Figure(label=label, value=whole, unit="count", hidden_part=hidden)

    def figure(
        self, label: str, metric: str, unit: Unit, key: str = "", caption: Line | None = None
    ) -> Figure:
        return Figure(
            label=label,
            value=self.shown.get((metric, key), 0),
            unit=unit,
            hidden_part=0 if self.locked or metric in WORK else self.hidden_of(metric, key),
            caption=pieces_of(caption) if caption else [],
        )

    def day_total(self, day: date, metric: str) -> int:
        return self.daily.get(day.isoformat(), {}).get((metric, ""), 0)

    def moments(self, metric: str) -> list[Moment]:
        found: list[Moment] = []
        for day, figures in sorted(self.daily.items()):
            if figures.get(("sittings", ""), 0) <= 0 or (metric, "") not in figures:
                continue
            found.append(Moment(date.fromisoformat(day), figures[(metric, "")]))
        return found


async def _kinds_of(access: Repository, viewer: Viewer, ids: Sequence[str]) -> dict[str, str]:
    if not ids:
        return {}
    return {
        key: view.asset.media_type for key, view in (await access.assets_of(viewer, ids)).items()
    }


async def _files_of_person(
    access: Repository, viewer: Viewer, ids: Sequence[str], person_id: str
) -> set[str]:
    wanted = sorted(set(ids))
    found: set[str] = set()
    for start in range(0, len(wanted), MAX_PAGE_SIZE):
        chunk = tuple(wanted[start : start + MAX_PAGE_SIZE])
        page = await access.visible_assets(
            viewer,
            limit=len(chunk),
            asset_filter=AssetFilter(
                where=AllOf((Where("assets", chunk), Where("people", (person_id,))))
            ),
        )
        found.update(item.asset.id for item in page.items)
    return found


async def _files_seen(
    access: Repository, viewer: Viewer, keyed: Mapping[str, int]
) -> tuple[dict[str, int], dict[str, str]]:
    views: dict[str, int] = defaultdict(int)
    kinds: dict[str, str] = {}
    for key, value in keyed.items():
        kind, asset = split_file_key(key)
        views[asset] += value
        if kind:
            kinds[asset] = kind
    unknown = [asset for asset in views if asset not in kinds]
    kinds.update(await _kinds_of(access, viewer, unknown))
    ranked = dict(sorted(views.items(), key=lambda one: (-one[1], one[0])))
    return ranked, kinds


def _by_kind(kinds: Mapping[str, str], ids: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for key in ids:
        kind = kinds.get(key)
        if kind is not None:
            counts[kind] += 1
    return dict(counts)


def _block(
    block_id: str,
    lines: Sequence[Line | None] = (),
    *,
    floor_reached: bool = True,
    figures: Sequence[Figure] = (),
    chart: Chart | None = None,
    lists: Sequence[NamedList | None] = (),
    calendar: Calendar | None = None,
    notes: Sequence[Line | None] = (),
) -> InsightsBlock:
    if not floor_reached:
        return InsightsBlock(
            id=block_id,
            title=TITLES[block_id],
            floor_reached=False,
            statements=[pieces_of(st.plain(st.NOT_ENOUGH))],
        )
    return InsightsBlock(
        id=block_id,
        title=TITLES[block_id],
        floor_reached=True,
        statements=[pieces_of(line) for line in st.statements_of(lines)],
        figures=list(figures),
        chart=chart,
        lists=[one for one in lists if one is not None],
        calendar=calendar,
        notes=[pieces_of(line) for line in st.statements_of(notes)],
    )


def _kind_parts(figures: Mapping[tuple[str, str], int]) -> list[BarPart]:
    return [
        BarPart(kind=kind, value=figures.get(("viewed_ms:kind", kind), 0))
        for kind in (*st.KINDS, st.THEATER)
    ]


def _overview_chart(period: Period, book: Book, hours: st.Clock) -> Chart | None:
    if period.span == "day":
        return _hours_chart(book, hours)
    last = period.end
    if period.span in ("week", "month"):
        bars = []
        days: list[date] = []
        day = period.start
        while day <= last:
            label = st.WEEKDAYS_SHORT[day.weekday()] if period.span == "week" else str(day.day)
            bars.append(Bar(label=label, parts=_kind_parts(book.daily.get(day.isoformat(), {}))))
            days.append(day)
            day += timedelta(days=1)
        return _said_chart(period, bars, days)
    months: dict[str, dict[tuple[str, str], int]] = {}
    for iso, figures in book.daily.items():
        month = months.setdefault(iso[:7], {})
        for where, value in figures.items():
            if where[0] == "viewed_ms:kind":
                month[where] = month.get(where, 0) + value
    bars = []
    firsts: list[date] = []
    cursor = period.start.replace(day=1)
    while cursor <= last:
        key = cursor.strftime("%Y-%m")
        label = cursor.strftime("%b") if period.span == "year" else cursor.strftime("%b %Y")
        bars.append(Bar(label=label, parts=_kind_parts(months.get(key, {}))))
        firsts.append(cursor)
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return _said_chart(period, bars, firsts)


def _trend(period: Period, book: Book, metric: str) -> list[int]:
    if period.span == "day":
        if metric != "viewed_ms":
            return []
        return [book.shown.get(("viewed_ms:hour", f"{hour:02d}"), 0) for hour in range(24)]
    if period.span in ("week", "month"):
        return [
            book.day_total(period.start + timedelta(days=n), metric)
            for n in range((period.end - period.start).days + 1)
        ]
    months: dict[str, int] = defaultdict(int)
    for iso, figures in book.daily.items():
        months[iso[:7]] += figures.get((metric, ""), 0)
    out: list[int] = []
    cursor = period.start.replace(day=1)
    while cursor <= period.end:
        out.append(months.get(cursor.strftime("%Y-%m"), 0))
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return out


def _said_chart(period: Period, bars: list[Bar], starts: Sequence[date]) -> Chart:
    totals = [sum(part.value for part in bar.parts) for bar in bars]
    caption: Line | None = None
    if totals and max(totals) > 0:
        top = totals.index(max(totals))
        caption = st.biggest(period, starts[top], totals[top])
    today: int | None = None
    if period.is_open and starts:
        today = max(at for at, first in enumerate(starts) if first <= period.today)
    return Chart(unit="ms", bars=bars, today=today, caption=pieces_of(caption) if caption else [])


def _hours_chart(book: Book, hours: st.Clock) -> Chart:
    viewed = [book.shown.get(("viewed_ms:hour", f"{hour:02d}"), 0) for hour in range(24)]
    busiest = max(range(24), key=lambda hour: (viewed[hour], -hour))
    caption = st.busiest_hour(busiest, viewed[busiest], hours)
    return Chart(
        unit="ms",
        bars=[
            Bar(label=st.hour_mark(hour, hours), parts=[BarPart(kind="all", value=viewed[hour])])
            for hour in range(24)
        ],
        caption=pieces_of(caption) if caption else [],
    )


def _calendar(period: Period, book: Book) -> Calendar | None:
    if period.span not in ("month", "year"):
        return None
    days: list[DayValue] = []
    day, last = period.start, min(period.end, period.today)
    while day <= last:
        days.append(DayValue(day=day.isoformat(), value=book.day_total(day, "viewed_ms")))
        day += timedelta(days=1)
    return Calendar(unit="ms", days=days)


def _growth(period: Period, book: Book) -> Chart | None:
    if period.span != "all":
        return None
    months: dict[str, int] = {}
    for iso, figures in book.daily.items():
        months[iso[:7]] = months.get(iso[:7], 0) + figures.get(("files_added", ""), 0)
    bars = []
    cursor = period.start.replace(day=1)
    while cursor <= period.end:
        key = cursor.strftime("%Y-%m")
        bars.append(
            Bar(
                label=cursor.strftime("%b %Y"),
                parts=[BarPart(kind="added", value=months.get(key, 0))],
            )
        )
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    return Chart(unit="count", bars=bars, today=len(bars) - 1 if bars else None)


@dataclass
class Page:
    viewer: Viewer
    period: Period
    book: Book
    figures: store.Figures
    hours: st.Clock


async def _compared(database: Database, page: Page, first: date | None) -> Line | None:
    period, book = page.period, page.book
    before = period.previous()
    if before is None or period.is_open or first is None or first > before.start:
        return None
    earlier = await store.rows(database, page.viewer.id, before.start, before.end, COMPARED_METRICS)
    if earlier.missing_days:
        return None
    then = Book.of(earlier.rows, locked=book.locked)
    if then.total("sittings") < st.SITTINGS_FLOOR:
        return None
    return st.compared(period, book.total("viewed_ms"), before, then.total("viewed_ms"))


async def _usual(database: Database, page: Page, first: date | None) -> Line | None:
    period, book = page.period, page.book
    if period.span != "day" or period.is_open or first is None:
        return None
    start = max(period.start - timedelta(days=USUAL_DAYS), first)
    end = period.start - timedelta(days=1)
    counted_days = (end - start).days + 1
    if counted_days < USUAL_FLOOR_DAYS:
        return None
    earlier = await store.rows(database, page.viewer.id, start, end, COMPARED_METRICS)
    if earlier.missing_days:
        return None
    then = Book.of(earlier.rows, locked=book.locked)
    if then.total("sittings") < st.SITTINGS_FLOOR:
        return None
    return st.compared_with_usual(book.total("viewed_ms"), then.total("viewed_ms") // counted_days)


async def _viewing_blocks(
    access: Repository, database: Database, page: Page, first: date | None
) -> list[InsightsBlock]:
    book = page.book
    if book.total("sittings") < st.SITTINGS_FLOOR:
        below = [_block(block_id, floor_reached=False) for block_id in VIEWING_BLOCKS]
        if page.period.span != "day":
            below.append(_block("alongside", floor_reached=False))
        return below
    kinds_ms = {
        kind: value for (metric, kind), value in book.shown.items() if metric == "viewed_ms:kind"
    }
    viewed_ms = book.total("viewed_ms")

    overview, busiest_day = await _overview_block(database, page, first, kinds_ms, viewed_ms)
    most_viewed, files_seen, all_kinds = await _most_viewed_block(access, database, page)
    by_kind = await _by_kind_block(access, database, page, files_seen, all_kinds)
    theater = await _theater_block(access, database, page)
    sittings = await _sittings_block(access, database, page)
    when = await _when_block(page, busiest_day)
    opinions = await _opinions_block(access, database, page)
    blocks = [overview, most_viewed, by_kind, theater, sittings, when, opinions]
    if page.period.span != "day":
        blocks.append(await _alongside_block(access, database, page))
    return blocks


async def _overview_block(
    database: Database, page: Page, first: date | None, kinds_ms: dict[str, int], viewed_ms: int
) -> tuple[InsightsBlock, Line | None]:
    viewer, period, book = page.viewer, page.period, page.book
    compared = (
        await _usual(database, page, first)
        if period.span == "day"
        else await _compared(database, page, first)
    )
    notes: list[Line | None] = []
    if page.figures.missing_days:
        notes.append(st.still_counting())
    if book.locked and viewer.concealment is Concealment.PLACEHOLDER and book.any_hidden:
        notes.append(st.some_hidden(period))
    days = _days_counted(period, first)
    weekdays = book.keyed("viewed_ms:weekday")
    busiest_day: Line | None = None
    if weekdays:
        busiest, busiest_ms = next(iter(weekdays.items()))
        busiest_day = st.busiest_weekday(period, int(busiest), busiest_ms, viewed_ms)
    third = (
        Figure(
            label="First opened at",
            value=min((one.minute for one in book.moments("earliest_start")), default=0),
            unit="minute_of_day",
        )
        if period.span == "day" and book.moments("earliest_start")
        else Figure(
            label="Daily average",
            value=viewed_ms // days,
            unit="ms",
            hidden_part=0 if book.locked else book.hidden_of("viewed_ms") // days,
        )
    )
    overview = _block(
        "overview",
        [st.viewed(period, viewed_ms, kinds_ms), compared, *notes],
        figures=[
            book.figure("Viewed", "viewed_ms", "ms", caption=compared or busiest_day).model_copy(
                update={"trend": _trend(period, book, "viewed_ms")}
            ),
            book.figure("Views", "sittings", "count").model_copy(
                update={"trend": _trend(period, book, "sittings")}
            ),
            third,
        ],
        chart=_overview_chart(period, book, page.hours),
        calendar=_calendar(period, book),
        notes=notes,
    )
    return overview, busiest_day


async def _most_viewed_block(
    access: Repository, database: Database, page: Page
) -> tuple[InsightsBlock, dict[str, int], dict[str, str]]:
    viewer, period, book = page.viewer, page.period, page.book
    files_seen, all_kinds = await _files_seen(access, viewer, book.keyed("sittings:file"))
    people = await top(access, database, viewer, "person", book.keyed("viewed_ms:person"))
    person_line: Line | None = None
    if people:
        leader, leader_ms, _cover = people[0]
        theirs = await _files_of_person(access, viewer, list(files_seen), leader.id)
        person_line = st.most_viewed_person(period, leader, leader_ms, _by_kind(all_kinds, theirs))
    most_viewed = _block(
        "most_viewed",
        [person_line],
        lists=[
            named_list("People", people, "ms"),
            named_list(
                "Sites",
                await top(access, database, viewer, "site", book.keyed("viewed_ms:site")),
                "ms",
            ),
            named_list(
                "Tags",
                await top(access, database, viewer, "tag", book.keyed("viewed_ms:tag")),
                "ms",
            ),
            named_list(
                "Collections",
                await top(
                    access, database, viewer, "collection", book.keyed("viewed_ms:collection")
                ),
                "ms",
            ),
            named_list(
                "Photo Sets",
                await top(access, database, viewer, "photo_set", book.keyed("viewed_ms:photo_set")),
                "ms",
            ),
            named_list(
                "Music",
                await top(access, database, viewer, "song", book.keyed("viewed_ms:song")),
                "ms",
            ),
            named_list("Files", await top(access, database, viewer, "asset", files_seen), "views"),
        ],
    )
    return most_viewed, files_seen, all_kinds


async def _by_kind_block(
    access: Repository,
    database: Database,
    page: Page,
    files_seen: dict[str, int],
    all_kinds: dict[str, str],
) -> InsightsBlock:
    viewer, book = page.viewer, page.book
    came_back = sum(1 for value in files_seen.values() if value >= st.CAME_BACK)
    files_line = st.files_by_kind(_by_kind(all_kinds, files_seen), book.total("sittings"))
    by_kind = _block(
        "by_kind",
        [
            files_line,
            st.came_back(came_back),
            st.photo_sets(len(book.keyed("viewed_ms:photo_set"))),
            st.songs(
                len(
                    await known(
                        access, database, viewer, "song", list(book.keyed("viewed_ms:song"))
                    )
                )
            ),
        ],
        figures=[
            Figure(
                label="Files opened",
                value=len(files_seen),
                unit="count",
                caption=pieces_of(files_line) if files_line else [],
            ),
            Figure(
                label="Files you came back to",
                value=came_back,
                unit="count",
                caption=pieces_of(st.three_times_or_more()),
            ),
            Figure(
                label="Photo Sets looked through",
                value=len(book.keyed("viewed_ms:photo_set")),
                unit="count",
            ),
        ],
        chart=Chart(
            kind="share",
            unit="ms",
            bars=[Bar(label="Viewed", parts=_kind_parts(book.shown))],
        ),
    )
    return by_kind


async def _theater_block(access: Repository, database: Database, page: Page) -> InsightsBlock:
    viewer, book = page.viewer, page.book
    walls = book.keyed("theater_ms:wall")
    named_walls = await top(access, database, viewer, "wall", walls)
    top_wall = named_walls[0] if named_walls else None
    theater_ms = book.shown.get(("viewed_ms:kind", st.THEATER), 0)
    sessions = book.shown.get(("sittings:kind", st.THEATER), 0)
    theater = _block(
        "theater",
        [
            st.theater(
                page.period,
                theater_ms,
                top_wall[0] if top_wall else None,
                top_wall[1] if top_wall else 0,
                sessions,
            )
        ],
        figures=[
            book.figure("In Theater", "viewed_ms:kind", "ms", st.THEATER),
            book.figure("Theater views", "sittings:kind", "count", st.THEATER),
            book.figure("Files in Theater", "theater_files", "count"),
        ],
        lists=[named_list("Saved Layouts", named_walls, "ms")],
    )
    return theater


async def _sittings_block(access: Repository, database: Database, page: Page) -> InsightsBlock:
    viewer, period, book = page.viewer, page.period, page.book
    pickups = book.total("pickups")
    firsts = await top(access, database, viewer, "person", book.keyed("first_opened:person"))
    sittings = _block(
        "sittings",
        [
            st.opened(period, pickups),
            st.opened_first(pickups, firsts[0][0], firsts[0][1]) if firsts else None,
        ],
        figures=[
            book.figure("Times you opened Sift", "pickups", "count").model_copy(
                update={"trend": _trend(period, book, "pickups")}
            )
        ],
        lists=[named_list("First opened", firsts, "times")],
    )
    return sittings


async def _when_block(page: Page, busiest_day: Line | None) -> InsightsBlock:
    period, book = page.period, page.book
    starts = book.moments("earliest_start")
    finishes = book.moments("latest_finish")
    when_lines: list[Line | None] = []
    when_figures: list[Figure] = []
    if starts and finishes:
        earliest = min(starts, key=lambda one: (one.minute, one.day))
        latest = max(finishes, key=lambda one: (one.minute, one.day))
        when_lines.append(st.earliest_and_latest(period, earliest, latest, page.hours))
        for label, moment in (("Earliest start", earliest), ("Latest finish", latest)):
            caption = st.on_the_day(period, moment)
            when_figures.append(
                Figure(
                    label=label,
                    value=moment.minute,
                    unit="minute_of_day",
                    caption=pieces_of(caption) if caption else [],
                )
            )
    when_lines.append(busiest_day)
    when = _block(
        "when",
        when_lines,
        figures=when_figures,
        chart=None if period.span == "day" else _hours_chart(book, page.hours),
    )
    return when


async def _opinions_block(access: Repository, database: Database, page: Page) -> InsightsBlock:
    viewer, period, book = page.viewer, page.period, page.book
    rated, _ = book.files("rated:file")
    starred, _ = book.files("starred:file")
    o_files = await top(access, database, viewer, "asset", book.keyed("o:file"))
    starred_files = await top(access, database, viewer, "asset", book.keyed("starred:file"))
    opinions = _block(
        "opinions",
        [
            st.opinions(rated, starred),
            st.o_count(period, book.total("o")),
        ],
        figures=[
            book.files_figure("Rated", "rated:file"),
            book.files_figure("Added to favorites", "starred:file"),
            book.figure("O count", "o", "count"),
        ],
        lists=[
            named_list("Files you added to favorites", starred_files, "times"),
            named_list("Most O presses", o_files, "presses"),
        ],
    )
    return opinions


async def _alongside_block(access: Repository, database: Database, page: Page) -> InsightsBlock:
    book = page.book
    unit, spans = together.closed_spans(page.period)
    people = await top(access, database, page.viewer, "person", book.keyed("viewed_ms:person"), 1)
    person = people[0][0] if people else None
    series = together.series_of(book.daily, spans, person.id if person else None)
    pairs = together.together_pairs(series)
    if not pairs:
        return _block("alongside", floor_reached=False)
    figures = [
        _measure_figure(measure, series) for pair in pairs for measure in (pair.first, pair.second)
    ]
    return _block(
        "alongside", [together.together(unit, pair, person) for pair in pairs], figures=figures
    )


_MEASURE_LABELS: Mapping[str, str] = {
    "theater": "In Theater",
    "starred": "Added to favorites",
    "viewed": "Viewed",
    "added": "Files imported",
    "sessions": "Views",
    "decided": "Questions answered",
    "o": "O count",
    "person": "Viewed",
}


def _measure_figure(measure: str, series: Mapping[str, Sequence[int]]) -> Figure:
    metric, _key = together.MEASURES[measure]
    unit: Unit = "ms" if metric.startswith("viewed_ms") else "count"
    return Figure(label=_MEASURE_LABELS[measure], value=sum(series.get(measure, ())), unit=unit)


def _days_counted(period: Period, first: date | None) -> int:
    start = max(period.start, first) if first is not None else period.start
    last = min(period.end, period.today)
    return max((last - start).days + 1, 1)


PLACE = "place"


def _by_card(board: Workbench, decided: Mapping[str, int]) -> NamedList | None:
    counts: dict[Card, int] = defaultdict(int)
    for name, value in decided.items():
        card = board.card_of(name)
        if card is not None:
            counts[card] += value
    ranked = sorted(counts.items(), key=lambda one: (-one[1], one[0].title))[:LIST_LENGTH]
    rows = [
        NamedRow(
            piece=HistoryPiece(text=card.title, kind=PLACE, href=f"/organize/{card.name}"),
            value=value,
            unit="count",
        )
        for card, value in ranked
    ]
    return NamedList(title="By Organize card", rows=rows) if rows else None


def _organizing(page: Page, board: Workbench) -> InsightsBlock:
    book = page.book
    if book.total("decided") < st.DECISIONS_FLOOR:
        return _block("organizing", floor_reached=False)
    return _block(
        "organizing",
        [
            st.organized(page.period, book.total("decided")),
            st.named_and_filed(book.total("faces_named"), book.total("files_filed")),
        ],
        figures=[
            book.figure("Questions answered", "decided", "count"),
            book.figure("Faces named", "faces_named", "count"),
            book.figure("Files organized", "files_filed", "count"),
        ],
        lists=[_by_card(board, book.keyed("decided:queue"))],
    )


async def _the_one_imported(access: Repository, database: Database, page: Page) -> st.Named | None:
    if page.book.total("files_added") != 1:
        return None
    viewer = page.viewer
    if not viewer.show_hidden:
        viewer = replace(viewer, concealment=Concealment.FULLY_GONE)
    start, end = store.day_bounds(page.period.start)[0], store.day_bounds(page.period.end)[1]
    between = AllOf((Where("added_from", (start,)), Where("added_to", (end - 1,))))
    found = await access.visible_assets(
        viewer, limit=2, asset_filter=AssetFilter(where=between), count_total=False
    )
    if len(found.items) != 1:
        return None
    asset_id = found.items[0].asset.id
    names = await known(access, database, viewer, "asset", [asset_id])
    return st.Named("asset", asset_id, names[asset_id].name) if asset_id in names else None


async def _arrived(access: Repository, database: Database, page: Page) -> InsightsBlock:
    book = page.book
    sites = await top(access, database, page.viewer, "site", book.keyed("files_added:site"))
    most = st.most_from(sites[0][0], sites[0][1]) if sites else None
    return _block(
        "arrived",
        [
            st.arrived(
                page.period,
                book.total("files_added"),
                await _the_one_imported(access, database, page),
            ),
            st.deleted(book.total("files_removed")),
        ],
        figures=[
            book.figure("Imported", "files_added", "count", caption=most),
            book.figure("Deleted", "files_removed", "count"),
        ],
        chart=_growth(page.period, book),
        lists=[named_list("By Site", sites, "files")],
    )


def _machine(page: Page) -> InsightsBlock:
    book = page.book
    families: dict[str, int] = defaultdict(int)
    for family, value in book.keyed("work_ms:family").items():
        families[_family_words(family)] += value
    rows = [
        NamedRow(
            piece=HistoryPiece(text=words),
            value=value,
            unit="ms",
            cover=None,
        )
        for words, value in sorted(families.items(), key=lambda one: (-one[1], one[0]))
    ]
    fingerprinted = book.figure("Files fingerprinted", "fingerprints_made", "count")
    unsaid = fingerprinted.value == 0 and "fingerprints_made" in book.part_hidden
    return _block(
        "machine",
        [
            st.worked(page.period, sum(families.values())),
            st.found_and_fingerprinted(book.total("faces_found"), book.total("fingerprints_made")),
        ],
        figures=[
            Figure(label="Tasks", value=sum(families.values()), unit="ms"),
            book.figure("Faces found", "faces_found", "count"),
            *([] if unsaid else [fingerprinted]),
        ],
        lists=[NamedList(title="By task", rows=rows) if rows else None],
    )


def _family_words(family: str) -> str:
    try:
        return FAMILY_LABELS[Family(family)]
    except ValueError:
        return FAMILY_LABELS[Family.OTHER]
