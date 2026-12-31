# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recap drawn for its reader: the vault's rules for each card, and the recaps opened for the
list and the deck.

## What is frozen, and what is decided when it is drawn

A recap is a snapshot of how a period looked when it closed. A cleanup in February does not
rewrite December: the figures a card reads are kept WHOLE in the card's recipe, counted over
everything the User could see, hidden things included, and they never change again. So is the
choice of who the top person was.

What is hidden is NOT frozen. Locking belongs to one browser session and the helper that makes a
recap has none, so there is no such thing as a recap "made while locked": a recap is made whole and
drawn for whoever opens it, in their vault state right now. Hiding a person in November hides them
from September's recap while the vault is locked. The rules, the last
of them in `_draw` and the rest in `_draw_cards`:

  * A card that NAMES a thing hidden for the reader now is absent in Show nothing mode (no
    substitute, no hint) and a locked tile in placeholder mode. There is no next person down:
    choosing one would be a second recap made at draw time, and the recap is the frozen one.
  * A card whose figures carry a hidden part is said with that part taken out: 41 hours unlocked,
    35 locked. The hidden part is worked out when the recap is drawn, from the period's rows
    (`store.rows` re-splits a row whose split is older than the User's stamp), so hiding something
    after the recap was made moves it too.
  * A card left with nothing to say once the hidden part is out is absent. The O card is the one
    that rule was written for: locked, it counts presses on files that are not hidden, and when that
    is zero it is left out, as it is whenever the count is simply zero, so its absence reveals
    nothing. The whole recap follows the same rule: locked, and below the floor on what is not
    hidden, it is not there at all in Show nothing mode.

The WORDS are not frozen either. A card is said when it is drawn, from its recipe, by the same
builders the Insights page uses (`statements.py`): "last week" is true only for the seven days after
a week closed, and a recap is opened again long after.
"""

from __future__ import annotations

import asyncio
import math
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import date
from io import BytesIO
from typing import NamedTuple, cast

from pydantic import TypeAdapter, ValidationError

from sift.kernel.access import Viewer, arrivals
from sift.kernel.access.sentences import said
from sift.kernel.access.viewer import Concealment
from sift.kernel.content import ContentStore, DerivativeKind
from sift.kernel.db import Database
from sift.kernel.log import get_logger
from sift.kernel.threads import in_turn
from sift.kernel.wire import pieces_of
from sift.slices.insights import statements, store
from sift.slices.insights.metrics import WORK, split_file_key
from sift.slices.insights.models import Bar, BarPart, Chart, NamedRow, cover_of
from sift.slices.insights.path import achievement_head
from sift.slices.insights.recaps_cards import (
    BUILDERS,
    FILE_METRICS,
    Said,
    _figure_names,
    _said,
    _spans,
    says,
    span_of,
)
from sift.slices.insights.recaps_models import (
    CardKind,
    KeptCard,
    KeptRecipe,
    NamedThing,
    RecapCard,
    RecapHead,
    Recipe,
)
from sift.slices.insights.recaps_periods import (
    FLOOR_SITTINGS,
    PREV,
    USUAL,
    Period,
    _parts,
    _usual_window,
    period_from_key,
    source,
    title_of,
)
from sift.slices.insights.recaps_recipes import (
    _READS,
    FILES_COUNTED,
    _Totals,
    _totals,
)
from sift.slices.insights.store import RecapRow

log = get_logger(__name__)

_CARDS: TypeAdapter[list[KeptCard]] = TypeAdapter(list[KeptCard])
_RECIPES: TypeAdapter[list[KeptRecipe]] = TypeAdapter(list[KeptRecipe])


def _read[T](cards: TypeAdapter[list[T]], body: str) -> list[T]:
    """What a recap keeps. A body that does not read as cards draws as none, and says so."""
    try:
        return cards.validate_json(body)
    except ValidationError:
        log.warning("insights.recap_unreadable")
        return []


def kept_cards(body: str) -> list[KeptCard]:
    """The cards a recap keeps."""
    return _read(_CARDS, body)


@dataclass(frozen=True, slots=True)
class _Drawn:
    cards: list[RecapCard]
    #: Placeholder mode, locked, and something here is hidden.
    something_hidden: bool


def _stub(kind: str) -> RecapCard:
    """A locked tile: the card is there, and nothing it says is."""
    return RecapCard(id=kind, kind=cast(CardKind, kind), statement=[], hidden=True)


def _draw(
    cards: Sequence[KeptRecipe],
    period: Period | None,
    viewer: Viewer,
    hidden: Mapping[str, int],
    today: date,
    left_out: frozenset[str] = frozenset(),
    *,
    counting: bool = False,
) -> _Drawn | None:
    """THE VAULT RULE FOR A RECAP: the cards this reader may be shown now, or None for a recap that
    is not there at all for them. `hidden` is the hidden part of every source, worked out now.

    `left_out` is what the reader took out of this recap before sharing it (a person, a file): a
    card naming one is absent whatever the vault, as in Show nothing mode, and the cards said
    around a thing (`_SAID_AROUND`) are said without it. `counting` says none of them: each card is
    there and blank.
    """
    locked = not viewer.show_hidden
    below_floor = locked and period is not None and _short(cards, hidden)
    if below_floor and viewer.concealment is not Concealment.PLACEHOLDER:
        return None
    return _draw_cards(
        cards, period, viewer, hidden, today, left_out, below_floor=below_floor, counting=counting
    )


def _draw_cards(
    cards: Sequence[KeptRecipe],
    period: Period | None,
    viewer: Viewer,
    hidden: Mapping[str, int],
    today: date,
    left_out: frozenset[str] = frozenset(),
    *,
    below_floor: bool,
    counting: bool = False,
) -> _Drawn:
    """Each card by the vault rule. `below_floor` is the kept recap's alone (`_draw`): a period
    still going has no floor.

    A card with no recipe (an achievement) is drawn as it was built: it names nothing the vault
    decides, and it carries no figure with a hidden part.
    """
    locked = not viewer.show_hidden
    placeholder = viewer.concealment is Concealment.PLACEHOLDER

    out: list[RecapCard] = []
    something_hidden = below_floor
    for card in cards:
        recipe = card.recipe
        if recipe is None or period is None:
            whole_card = isinstance(card, KeptCard)
            out.append(
                RecapCard(**card.model_dump(exclude=_KEPT_ONLY)) if whole_card else _stub(card.kind)
            )
            continue
        partly = any(hidden.get(name) for name in recipe.sources)
        # A named thing is hidden for this reader now when all of its figure in the period is:
        # the store's split says so for a hidden person or Site, for one whose every file is, and
        # for a hidden file.
        gone_now = [
            one.id
            for one in (recipe.named if partly else ())
            if any(
                (whole := recipe.sources.get(name, 0)) > 0 and hidden.get(name, 0) >= whole
                for name in _naming(one, recipe)
            )
        ]
        # The first-and-last card chooses among its files when it is said (`_first_last`), and
        # the closing card, which every recap keeps, leaves out a figure naming a hidden thing.
        naming = gone_now if card.kind not in _SAID_AROUND else []
        taken = _taken_out(recipe, left_out)
        if taken and card.kind not in _SAID_AROUND:
            continue
        if locked and (naming or (below_floor and card.kind != "closing")):
            something_hidden = True
            _leave_stub(out, card.kind, placeholder)
            continue
        figures = recipe.sources
        if locked and partly:
            something_hidden = True
            figures = {name: _without_hidden(hidden, name, n) for name, n in figures.items()}
        if taken:
            figures = {**figures, **dict.fromkeys(taken, 0)}
        shown = {} if locked else hidden
        say = _counted if counting else _spoken
        drawn = say(card.kind, figures, recipe, period, today, shown)
        if drawn is None:
            # Nothing true left to say once the hidden part is out. The O card is absent in both
            # modes; any other card is a locked tile in placeholder mode, so that mode's gap is
            # where the card was.
            if locked:
                _leave_stub(out, card.kind, placeholder)
            continue
        drawn.hidden_things = [] if locked else gone_now
        out.append(drawn)
    _top_picture(out)
    return _Drawn(out, something_hidden and locked and placeholder)


def _leave_stub(out: list[RecapCard], kind: str, placeholder: bool) -> None:
    """A locked tile where the card was, in placeholder mode; the O card is never one."""
    if placeholder and kind != "o":
        out.append(_stub(kind))


#: The cards whose first picture is the period's most viewed file, in the order they are asked.
_TOP_FILE = ("mosaic", "top_file")


def _top_picture(cards: list[RecapCard]) -> None:
    """The closing card's picture: the most viewed file's, as a card this reader is shown has it,
    and none where that card names something hidden."""
    closing = next((card for card in cards if card.kind == "closing" and card.figures), None)
    shown = {card.kind: card for card in cards if not card.hidden and not card.hidden_things}
    top = next((shown[kind] for kind in _TOP_FILE if kind in shown), None)
    if closing is not None and top is not None:
        closing.cover = top.rows[0].cover if top.rows else top.cover


def _counted(
    kind: str,
    figures: Mapping[str, int],
    recipe: Recipe,
    period: Period,
    today: date,
    _hidden: Mapping[str, int],
) -> RecapCard | None:
    """The card `_spoken` answers, blank."""
    return _stub(kind) if says(kind, figures, recipe, period, today) else None


def _spoken(
    kind: str,
    figures: Mapping[str, int],
    recipe: Recipe,
    period: Period,
    today: date,
    hidden: Mapping[str, int],
) -> RecapCard | None:
    """A card said from its figures now, each figure's hidden part on it (`hidden` empty while
    locked), and the cover card's shares by kind; None when there is nothing true to say."""
    words = BUILDERS[kind](figures, recipe, period, today)
    drawn = _said(kind, words, figures)
    if drawn is None or words is None:
        return None
    _hidden_figures(drawn, words, hidden)
    if kind == "headline":
        drawn.chart = _by_kind(figures)
    return drawn


def _hidden_figures(drawn: RecapCard, words: Said, hidden: Mapping[str, int]) -> None:
    """Each figure's hidden part, for an open vault: nothing while locked (`hidden` empty),
    and none of `WORK`, as `router_blocks.Book.figure` says."""
    hidden = {name: part for name, part in hidden.items() if _parts(name)[1] not in WORK}
    if drawn.figure is not None:
        drawn.figure.hidden_part = sum(hidden.get(name, 0) for name in _figure_names(words))
    for figure, cell in zip(drawn.figures, words.cells, strict=True):
        figure.hidden_part = hidden.get(cell.figure, 0)


def _without_hidden(hidden: Mapping[str, int], name: str, whole: int) -> int:
    return whole - min(hidden.get(name, 0), whole)


def _short(cards: Sequence[KeptRecipe], hidden: Mapping[str, int]) -> bool:
    """Whether the visits this reader may be told of fall under the floor a recap needs."""
    sittings = next(
        (
            card.recipe.sources[source("sittings")]
            for card in cards
            if card.kind == "closing"
            and card.recipe is not None
            and source("sittings") in card.recipe.sources
        ),
        None,
    )
    return (
        sittings is not None
        and _without_hidden(hidden, source("sittings"), sittings) < FLOOR_SITTINGS
    )


#: What a kept card holds that a reader is never sent as it was kept.
_KEPT_ONLY = {"recipe", "hidden_things", "accent_hue", "accent_of"}

#: The cards that leave out what they may not say rather than being locked whole: the Theater
#: wall leaves the cell of such a file empty.
_SAID_AROUND = frozenset({"first_last", "closing", "theater_files"})


def _taken_out(recipe: Recipe, left_out: frozenset[str]) -> set[str]:
    """The sources of the things this card names that the reader took out of the recap."""
    return {name for one in recipe.named if one.id in left_out for name in _naming(one, recipe)}


def _by_kind(figures: Mapping[str, int]) -> Chart | None:
    """The time viewed by kind, as the cover card's one bar of shares; None for a card whose
    recipe keeps no split."""
    parts = [
        BarPart(kind=kind, value=figures.get(source("viewed_ms:kind", kind), 0))
        for kind in (*statements.KINDS, statements.THEATER)
    ]
    if sum(1 for part in parts if part.value > 0) < 2:
        return None
    return Chart(kind="share", unit="ms", bars=[Bar(label="Viewed", parts=parts)])


#: A pixel greyer than this (OKLCH chroma) has no colour to give a card.
_GREY = 0.04
#: The share of a still's pixels that must have a colour for it to give one.
_COLOURED = 0.08


def _oklab(red: int, green: int, blue: int) -> tuple[float, float, float]:
    """An sRGB pixel in OKLab: lightness, then the two axes of colour."""

    def linear(channel: int) -> float:
        c = channel / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = linear(red), linear(green), linear(blue)
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)  # noqa: E741
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (
        0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
        1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
        0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s,
    )


async def still_hue(content: ContentStore, asset_id: str) -> int | None:
    """The hue of a file's thumbnail, read through the cache's own confinement; None where it has
    none on disk."""
    thumb = next(
        (one for one in await content.derivatives(asset_id) if one.kind is DerivativeKind.THUMB),
        None,
    )
    path = None if thumb is None else await content.derivative_at(thumb.rel_cache_path)
    if path is None:
        return None
    try:
        still = await asyncio.to_thread(path.read_bytes)
    except OSError:
        return None
    return await in_turn(accent_hue, still)


def accent_hue(still: bytes) -> int | None:
    """The hue a still is mostly, in OKLCH degrees, for the card it heads to take its colour
    from: each coloured pixel pulls towards its hue by how coloured it is. None for a still that
    is mostly grey, or that does not open as a picture."""
    # Here and not at the top: the picture library is never loaded while the server starts.
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(BytesIO(still)) as opened:
            raw = opened.convert("RGB").resize((24, 24)).tobytes()
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    across = down = 0.0
    coloured = 0
    pixels = [tuple(raw[at : at + 3]) for at in range(0, len(raw), 3)]
    for red, green, blue in pixels:
        lightness, a, b = _oklab(red, green, blue)
        chroma = math.hypot(a, b)
        if chroma < _GREY or not 0.15 < lightness < 0.95:
            continue
        coloured += 1
        across += a
        down += b
    if coloured < _COLOURED * len(pixels):
        return None
    return round(math.degrees(math.atan2(down, across))) % 360


def _naming(one: NamedThing, recipe: Recipe) -> list[str]:
    """The sources that say whether a thing a card names is hidden: a person's, a Site's, a
    tag's or a song's time, or the rows a file is counted in."""
    if one.kind != "asset":
        return [source(f"viewed_ms:{one.kind}", one.id)]
    return [
        name
        for name in recipe.sources
        if (parts := _parts(name))[1] in FILE_METRICS and split_file_key(parts[2])[1] == one.id
    ]


def _sources_of(cards: Sequence[KeptRecipe]) -> set[str]:
    return {name for card in cards if card.recipe is not None for name in card.recipe.sources}


class _Source(NamedTuple):
    """A source's name read apart, once for every recap that keeps it."""

    scope: str
    metric: str
    key: str
    #: The key its rows are kept under, and the days it is read over where it says its own.
    base: str
    days: tuple[str, str] | None


def _apart(name: str) -> _Source:
    scope, metric, key = _parts(name)
    span = span_of(key)
    if span is None:
        return _Source(scope, metric, key, key, None)
    return _Source(scope, metric, key, span[0], _iso(span[1:]))


def _iso(days: tuple[date, date]) -> tuple[str, str]:
    return days[0].isoformat(), days[1].isoformat()


async def _hidden_parts(
    database: Database, user_id: str, recaps: Sequence[tuple[Period, Sequence[KeptRecipe]]]
) -> list[dict[str, int]]:
    """The hidden part of every source of every recap, NOW, from one read of the rows they span.

    One read for the lot rather than one per recap: a year and the months and weeks inside it
    share their days, so a read per recap would read most days several times. The period before a
    recap's is read only where one of its cards compares with it.
    """
    names = [_sources_of(cards) for _, cards in recaps]
    apart = {name: _apart(name) for name in set().union(*names)}
    metrics = {one.metric for one in apart.values()} & _READS
    metrics |= {FILES_COUNTED[metric] for metric in metrics if metric in FILES_COUNTED}
    if not metrics:
        return [{} for _ in recaps]

    def windows(period: Period, scopes: AbstractSet[str]) -> dict[str, tuple[date, date]]:
        """The days each scope of a recap's sources was read over."""
        before = period.previous()
        spans = {"": (period.first, period.last), PREV: (before.first, before.last)}
        spans[USUAL] = _usual_window(period)
        return {scope: spans[scope] for scope in scopes}

    spans = [
        windows(period, {apart[name].scope for name in of} | {""})
        for (period, _), of in zip(recaps, names, strict=True)
    ]
    first = min(window[0] for span in spans for window in span.values())
    last = max(window[1] for span in spans for window in span.values())
    figures = {(one.metric, one.base) for one in apart.values()}
    named = store.Named(figures, _COUNTED)
    hidden = _Hidden(await _totals(database, user_id, first, last, metrics, named), figures)
    parts: list[dict[str, int]] = []
    for of, span in zip(names, spans, strict=True):
        days = {scope: _iso(window) for scope, window in span.items()}
        parts.append({name: hidden.part(apart[name], days) for name in of})
    return parts


class _Hidden:
    """The hidden part of any source of these figures over any of its days, from one walk of the rows: each
    figure keeps the days it has one on and their running sum, so a recap costs what its cards name."""

    def __init__(self, rows: _Totals, wanted: AbstractSet[tuple[str, str]]) -> None:
        self._sums: dict[tuple[str, str], tuple[list[str], list[int]]] = {}
        files: list[store.DayRow] = []
        for row in rows.rows:
            if row.metric in _COUNTED:
                files.append(row)
            if not row.hidden or (row.metric, row.key) not in wanted:
                continue
            days, sums = self._sums.setdefault((row.metric, row.key), ([], [0]))
            days.append(row.day)
            sums.append(sums[-1] + row.hidden)
        self._files = _Totals(tuple(files))

    def part(self, one: _Source, windows: Mapping[str, tuple[str, str]]) -> int:
        """`windows` is the days each scope was read over; a source of one part of its period (a
        day, a month) says its own."""
        first, last = one.days or windows[one.scope]
        if one.metric in FILES_COUNTED and one.days is None:
            return self._files.of(first, last).get((one.metric, one.key), (0, 0))[1]
        found = self._sums.get((one.metric, one.base))
        if found is None:
            return 0
        days, sums = found
        low = bisect_left(days, first)
        return sums[bisect_right(days, last, lo=low)] - sums[low]


#: The metrics a count of files is read from: its own and the one that names the files.
_COUNTED = frozenset(FILES_COUNTED) | frozenset(FILES_COUNTED.values())


@dataclass(frozen=True, slots=True)
class _Opened:
    row: RecapRow
    period: Period | None
    drawn: _Drawn


def _named_as(opened: _Opened, today: date) -> tuple[str, str]:
    """(title, span) of a recap: a period's from its days, an achievement's from its learning
    path."""
    if opened.period is not None:
        return title_of(opened.period, today), opened.period.span
    head = achievement_head(opened.row)
    return (head.title, head.span) if head is not None else ("", "")


def _head(opened: _Opened, today: date) -> RecapHead:
    title, span = _named_as(opened, today)
    return RecapHead(
        id=opened.row.id,
        period=opened.row.period,
        title=title,
        span=span,
        made_at=opened.row.made_at,
        seen_at=opened.row.seen_at,
        cards=len(opened.drawn.cards),
    )


async def _open_all(
    database: Database,
    viewer: Viewer,
    rows: Sequence[RecapRow],
    today: date,
    *,
    only_counting: bool = False,
    hours: statements.Clock = "12",
) -> list[_Opened]:
    """These recaps as this reader may be shown them now, the ones not there for them left out.

    `only_counting` is the list's case: an open vault is shown every card as it was made, so where
    all that is wanted is how many there are, an open vault's reader costs no read of the rows.
    """
    # What a card said when it was made is most of a body, and a count reads none of it.
    kept: list[tuple[RecapRow, Period | None, Sequence[KeptRecipe]]] = [
        (
            row,
            _on_clock(period_from_key(row.period), hours),
            _read(_RECIPES, row.body) if only_counting else kept_cards(row.body),
        )
        for row in rows
    ]
    periods = [(period, cards) for _, period, cards in kept if period is not None]
    found: list[dict[str, int]] = (
        [{} for _ in periods]
        if only_counting and viewer.show_hidden
        else await _hidden_parts(database, viewer.id, periods)
    )
    parts = iter(found)
    held = await _files_held(database, viewer, [cards for _, period, cards in kept if period])
    out: list[_Opened] = []
    for row, period, cards in kept:
        hidden = _without(cards, next(parts), held) if period is not None else {}
        left_out = frozenset(row.left_out)
        drawn = _draw(cards, period, viewer, hidden, today, left_out, counting=only_counting)
        if drawn is not None:
            if not only_counting:
                await _month_pictures(database, viewer.id, cards, drawn.cards)
                whole = [card for card in cards if isinstance(card, KeptCard)]
                await _coloured(database, viewer, today, whole, drawn.cards, row.left_out)
            out.append(_Opened(row, period, drawn))
    return out


async def _files_held(
    database: Database, viewer: Viewer, recaps: Sequence[Sequence[KeptRecipe]]
) -> frozenset[str]:
    """The files these recaps name that a locked reader is not shown now, from one read."""
    if viewer.show_hidden:
        return frozenset()
    named = {
        one.id
        for cards in recaps
        for card in cards
        if card.recipe is not None
        for one in card.recipe.named
        if one.kind == "asset"
    }
    return await store.not_shown_now(database.fetch_all, viewer.id, named)


def _without(
    cards: Sequence[KeptRecipe], hidden: Mapping[str, int], held: frozenset[str]
) -> Mapping[str, int]:
    """The hidden parts, with every figure that names a held file hidden whole: a name is the
    wall's question asked now, whatever the day's rows still say."""
    if not held:
        return hidden
    whole = {
        name: card.recipe.sources[name]
        for card in cards
        if card.recipe is not None
        for one in card.recipe.named
        if one.id in held
        for name in _naming(one, card.recipe)
    }
    return {**hidden, **whole}


async def _coloured(
    database: Database,
    viewer: Viewer,
    today: date,
    kept: Sequence[KeptCard],
    cards: Sequence[RecapCard],
    left_out: Sequence[str],
) -> None:
    """The cards' colour, the hue of the period's most-viewed file: never one a locked reader may
    not be shown now, nor one the reader took out of the recap."""
    first = kept[0] if kept else None
    if first is None or first.accent_hue is None or first.accent_of in (None, *left_out):
        return
    files = [str(first.accent_of)]
    if not viewer.show_hidden and await store.hidden_files(
        database.fetch_all, viewer.id, today, files
    ):
        return
    for card in cards:
        if not card.hidden:
            card.accent_hue = first.accent_hue


#: How many of each month's files the first-and-last-month card draws.
MONTH_PICTURES = 3


async def _month_pictures(
    database: Database, user_id: str, kept: Sequence[KeptRecipe], cards: Sequence[RecapCard]
) -> None:
    """The first and last month's most viewed files beside their shares, as many of each, read
    when the card is drawn from those months' own rows. Never a file with any hidden part, nor one
    since gone or no longer the reader's to see, so the card names nothing hidden for any reader."""
    card = next((one for one in cards if one.kind == "before_after" and not one.hidden), None)
    recipe = next((one.recipe for one in kept if one.kind == "before_after" and one.recipe), None)
    if card is None or recipe is None:
        return
    months: list[dict[str, int]] = []
    for first, last in _spans(recipe, "viewed_ms:kind"):
        read = await store.rows(database, user_id, first, last, ("sittings:file",))
        views: dict[str, list[int]] = {}
        for row in read.rows:
            pair = views.setdefault(split_file_key(row.key)[1], [0, 0])
            pair[0] += row.whole
            pair[1] += row.hidden
        ranked = sorted(
            ((whole, asset) for asset, (whole, hidden) in views.items() if not hidden),
            key=lambda one: (-one[0], one[1]),
        )
        months.append({asset: whole for whole, asset in ranked[: MONTH_PICTURES * 2]})
    seen = await store.shown_files(
        database.fetch_all, user_id, {asset for month in months for asset in month}
    )
    ids = sorted(seen)
    names = {
        str(one["id"]): str(one["name"])
        for one in await arrivals.file_names(database.fetch_all, ids)
    }
    shown = [[asset for asset in month if asset in names][:MONTH_PICTURES] for month in months]
    most = min((len(month) for month in shown), default=0)
    card.rows = [
        _file_row(asset, names[asset], month[asset])
        for month, picked in zip(months, shown, strict=True)
        for asset in picked[:most]
    ]


def _file_row(asset: str, name: str, views: int) -> NamedRow:
    line = said(statements.named(statements.Named("asset", asset, name)))
    return NamedRow(
        piece=pieces_of(line)[0], value=views, unit="views", cover=cover_of("asset", asset)
    )


def _on_clock(period: Period | None, hours: statements.Clock) -> Period | None:
    """The period with the clock its cards say a time of day on."""
    return None if period is None else replace(period, hours=hours)
