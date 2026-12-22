# SPDX-License-Identifier: AGPL-3.0-or-later
"""The four blocks about using Sift itself: visits and their length, where files were opened from,
the time on each kind of device and on each screen. Each speaks for the reader's own figures only,
and a screen is named by its kind, never by what it was about."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from statistics import median

from sift.kernel.access.sentences import said
from sift.kernel.wire import HistoryPiece, pieces_of
from sift.slices.insights import statements as st
from sift.slices.insights import use_voice
from sift.slices.insights.models import (
    Bar,
    BarPart,
    BlockVoice,
    Calendar,
    Chart,
    DayValue,
    Figure,
    InsightsBlock,
    NamedList,
    NamedRow,
    Unit,
)
from sift.slices.insights.naming import LIST_LENGTH
from sift.slices.insights.recaps_voice import spoken
from sift.slices.insights.router_blocks import Book
from sift.slices.insights.statements import Period
from sift.slices.insights.use_voice import DEVICE_LABELS, Voiced

#: What these blocks read, beside the page's own metrics.
USE_METRICS = frozenset(
    {"session_ms:session", "sittings:opened_from", "session_ms:device", "front_ms:screen"}
)

#: THE BLOCKS, in the order the board draws them, with the words at the head of each.
USE_TITLES: Mapping[str, str] = {
    "use_visits": "Time in Sift",
    "opened_from": "Where you open files",
    "devices": "Your devices",
    "screens": "Your screens",
}

#: Each screen by the key its metric files it under, as the sidebar names it and where it is.
SCREENS: Mapping[str, tuple[str, str]] = {
    "wall:library": ("Browse", "/browse"),
    "wall:search": ("Search", "/browse"),
    "folder": ("Browse", "/browse"),
    "wall:favorites": ("Favorites", "/favorites"),
    "wall:recent": ("Recently viewed", "/recent"),
    "wall:loops": ("Loops", "/loops"),
    "wall:downloads": ("Downloads", "/downloads"),
    "wall:start": ("Start", "/start"),
    "wall:theater": ("Theater", "/theater"),
    "wall:people": ("People", "/people"),
    "person": ("People", "/people"),
    "wall:tags": ("Tags", "/tags"),
    "tag": ("Tags", "/tags"),
    "wall:sites": ("Sites", "/sites"),
    "site": ("Sites", "/sites"),
    "wall:collections": ("Collections", "/collections"),
    "collection": ("Collections", "/collections"),
    "wall:photo_sets": ("Photo Sets", "/photo-sets"),
    "photo_set": ("Photo Sets", "/photo-sets"),
    "wall:songs": ("Music", "/songs"),
    "song": ("Music", "/songs"),
    "settings": ("Settings", "/settings"),
    "organize": ("Organize", "/organize"),
    "insights": ("Insights", "/insights"),
}

#: Each place a file can be opened from (`plays.opened_from`), as `SCREENS` names it. A link and
#: anything else are not a screen, and are left out.
OPENED_FROM: Mapping[str, str] = {
    "library": "wall:library",
    "search": "wall:search",
    "folder": "folder",
    "favorites": "wall:favorites",
    "recent": "wall:recent",
    "loops": "wall:loops",
    "downloads": "wall:downloads",
    "start": "wall:start",
    "person": "person",
    "tag": "tag",
    "site": "site",
    "collection": "collection",
    "photo_set": "photo_set",
    "song": "song",
    "organize": "organize",
    "insights": "insights",
    "hidden": "hidden",
}

_HIDDEN = ("Hidden", "/hidden")

_DEFINES = {
    "opened": "Views outside Theater of files you opened from this screen.",
    "device": "Time in Sift on this kind of device, counting the pages and files on screen.",
    "screen": "Time this screen was in front of you.",
}


def _named(by_key: Mapping[str, int], names: Mapping[str, tuple[str, str]]) -> dict[str, int]:
    """Figures by key summed by the screen each names, largest first; an unknown key is dropped."""
    summed: dict[str, int] = defaultdict(int)
    for key, value in by_key.items():
        found = names.get(key)
        if found is not None and value > 0:
            summed[found[0]] += value
    return dict(sorted(summed.items(), key=lambda one: (-one[1], one[0])))


def _list(title: str, values: Mapping[str, int], unit: Unit, hrefs: Mapping[str, str]) -> NamedList:
    rows = [
        NamedRow(piece=HistoryPiece(text=name, href=hrefs.get(name)), value=value, unit=unit)
        for name, value in list(values.items())[:LIST_LENGTH]
    ]
    return NamedList(title=title, rows=rows)


def _voice(voiced: Voiced) -> list[BlockVoice]:
    return [
        BlockVoice(
            kind="headline",
            headline=pieces_of(said(voiced.headline)),
            context=pieces_of(said(voiced.context)),
        )
    ]


def _quiet(block_id: str) -> InsightsBlock:
    return InsightsBlock(
        id=block_id,
        title=USE_TITLES[block_id],
        floor_reached=False,
        statements=[pieces_of(st.plain(st.NOT_ENOUGH))],
    )


def _block(
    block_id: str, voiced: Voiced, statement: str, figures: Sequence[Figure], **drawn: object
) -> InsightsBlock:
    return InsightsBlock(
        id=block_id,
        title=USE_TITLES[block_id],
        floor_reached=True,
        statements=[pieces_of(said(statement))],
        voices=_voice(voiced),
        figures=list(figures),
        **drawn,  # type: ignore[arg-type]
    )


def visit_lengths(book: Book) -> tuple[list[int], dict[date, int]]:
    """Each visit's time over the period, and how many visits each day held."""
    lengths = [value for value in book.keyed("session_ms:session").values()]
    per_day: dict[date, int] = {}
    for day, figures in book.daily.items():
        count = sum(
            1 for (metric, _), value in figures.items() if metric == "session_ms:session" and value
        )
        if count:
            per_day[date.fromisoformat(day)] = count
    return lengths, per_day


def _visits_block(period: Period, book: Book) -> InsightsBlock:
    lengths, per_day = visit_lengths(book)
    span = (period.end - period.start).days + 1
    voiced = use_voice.visits(lengths, per_day, span)
    if voiced is None:
        return _quiet("use_visits")
    longest = Figure(label="Longest session", value=max(lengths), unit="ms")
    figures = (
        [Figure(label="Your session", value=lengths[0], unit="ms")]
        if len(lengths) == 1
        else [Figure(label="Usual session", value=int(median(lengths)), unit="ms"), longest]
    )
    calendar = None
    if period.span != "day":
        last = min(period.end, period.today)
        days = [period.start + timedelta(days=n) for n in range((last - period.start).days + 1)]
        calendar = Calendar(
            unit="count",
            days=[DayValue(day=one.isoformat(), value=per_day.get(one, 0)) for one in days],
        )
    statement = (
        f"{st.counted(len(lengths), 'session', 'sessions')} in Sift, {spoken(sum(lengths))} in all."
    )
    return _block("use_visits", voiced, statement, figures, calendar=calendar)


def _opened_block(book: Book) -> InsightsBlock:
    names = {**SCREENS, "hidden": _HIDDEN}
    keyed = {OPENED_FROM[key]: value for key, value in book.keyed("sittings:opened_from").items()
             if key in OPENED_FROM}  # fmt: skip
    views = _named(keyed, names)
    voiced = use_voice.opened_from(views)
    if voiced is None:
        return _quiet("opened_from")
    top, most = next(iter(views.items()))
    hrefs = {name: href for name, href in names.values()}
    figure = Figure(
        label=f"Opened from {top}",
        value=most,
        unit="views",
        defines=pieces_of(said(_DEFINES["opened"])),
    )
    statement = (
        f"{st.counted(sum(views.values()), 'view', 'views')} started from one of Sift's screens."
    )
    lists = [_list(USE_TITLES["opened_from"], views, "views", hrefs)]
    return _block("opened_from", voiced, statement, [figure], lists=lists)


def _devices_block(book: Book) -> InsightsBlock:
    time_on = {
        kind: value
        for kind, value in book.keyed("session_ms:device").items()
        if kind in DEVICE_LABELS
    }
    voiced = use_voice.devices(time_on)
    if voiced is None:
        return _quiet("devices")
    top, most = next(iter(time_on.items()))
    figure = Figure(
        label=DEVICE_LABELS[top], value=most, unit="ms", defines=pieces_of(said(_DEFINES["device"]))
    )
    chart = Chart(
        kind="share",
        unit="ms",
        bars=[Bar(label="", parts=[BarPart(kind=kind, value=ms) for kind, ms in time_on.items()])],
    )
    statement = (
        f"{use_voice.capitalized(spoken(sum(time_on.values())))} in Sift, split by the kind "
        "of device you used."
    )
    return _block("devices", voiced, statement, [figure], chart=chart)


def _screens_block(book: Book) -> InsightsBlock:
    time_on = _named(book.keyed("front_ms:screen"), SCREENS)
    voiced = use_voice.screens(time_on)
    if voiced is None:
        return _quiet("screens")
    top, most = next(iter(time_on.items()))
    hrefs = {name: href for name, href in SCREENS.values()}
    figure = Figure(label=top, value=most, unit="ms", defines=pieces_of(said(_DEFINES["screen"])))
    statement = f"{use_voice.capitalized(spoken(sum(time_on.values())))} on Sift's screens."
    lists = [_list("Time on each screen", time_on, "ms", hrefs)]
    return _block("screens", voiced, statement, [figure], lists=lists)


def use_blocks(period: Period, book: Book) -> list[InsightsBlock]:
    """The four blocks, in the board's order, from figures already read for this reader alone."""
    return [
        _visits_block(period, book),
        _opened_block(book),
        _devices_block(book),
        _screens_block(book),
    ]
