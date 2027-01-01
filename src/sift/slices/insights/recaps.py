# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import date

from sift.kernel.access import Viewer
from sift.kernel.access.sentences import capitalized, said, text_of
from sift.kernel.content import ContentStore
from sift.kernel.db import Connection, Database, in_clause
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_INSIGHTS, Subject
from sift.slices.insights import statements, store
from sift.slices.insights.recaps_cards import (
    BUILDERS,
)
from sift.slices.insights.recaps_draw import (
    _head,
    _named_as,
    _open_all,
    kept_cards,
    still_hue,
)
from sift.slices.insights.recaps_models import (
    KeptCard,
    Recap,
    RecapHead,
)
from sift.slices.insights.recaps_periods import (
    ANNOUNCED_DAYS,
    ANNOUNCED_FOR_DAYS,
    FLOOR_SITTINGS,
    LONGEST_FIRST,
    PREV,
    SETTING_KEYS,
    USUAL,
    Period,
    PeriodKind,
    due,
    period_from_key,
    period_of,
    source,
    title_of,
)
from sift.slices.insights.recaps_recipes import (
    DECK_MOST,
    DECKS,
    body_of,
    build,
)
from sift.slices.insights.store import RecapRow

log = get_logger(__name__)

__all__ = [
    "ANNOUNCED_DAYS",
    "ANNOUNCED_FOR_DAYS",
    "BUILDERS",
    "DECKS",
    "DECK_MOST",
    "FLOOR_SITTINGS",
    "LONGEST_FIRST",
    "PREV",
    "SETTING_KEYS",
    "USUAL",
    "Period",
    "PeriodKind",
    "announced",
    "body_of",
    "build",
    "dismissed",
    "due",
    "heads",
    "kept_cards",
    "kinds_on",
    "left_out",
    "make_due",
    "opened",
    "period_from_key",
    "period_of",
    "remake_behind",
    "source",
    "title_of",
]


_SWITCHES = "SELECT key, value FROM user_settings WHERE user_id = ? AND key IN (?*)"


async def kinds_on(database: Database, user_id: str) -> list[PeriodKind]:
    sql, keys = in_clause(_SWITCHES, list(SETTING_KEYS.values()))
    rows = await database.fetch_all(sql, [user_id, *keys])
    off = {str(row["key"]) for row in rows if _is_false(str(row["value"]))}
    return [kind for kind, key in SETTING_KEYS.items() if key not in off]


def _is_false(stored: str) -> bool:
    try:
        return json.loads(stored) is False
    except ValueError:
        return False


async def _hued(content: ContentStore | None, cards: list[KeptCard]) -> list[KeptCard]:
    of = cards[0].accent_of if cards else None
    hue = None if content is None or of is None else await still_hue(content, of)
    if hue is None:
        return cards
    return [card.model_copy(update={"accent_hue": hue}) for card in cards]


async def make_due(
    database: Database, user_id: str, today: date, *, content: ContentStore | None = None
) -> list[RecapRow]:
    reached = await store.added_up_to(database, user_id)
    await remake_behind(database, user_id, today, reached, content=content)
    periods = due(today, reached, await kinds_on(database, user_id))
    if not periods:
        return []
    made_before = {row.period for row in await store.recaps_of(database, user_id)}
    made: list[RecapRow] = []
    for period in periods:
        if period.key in made_before:
            continue
        cards = await build(database, user_id, period, today=today)
        if cards is None:
            continue
        cards = await _hued(content, cards)
        made.append(await store.write_recap(database, user_id, period.key, body_of(cards)))
        log.info("insights.recap_made", period=period.key, cards=len(cards))
    return made


def _recounted(recap_id: str, period: Period) -> Callable[[Connection], Awaitable[object]]:

    async def record(connection: Connection) -> object:
        return await record_event(
            connection,
            actor=Actor.sift(VIA_INSIGHTS),
            verb="recounted",
            subject=Subject("recap", recap_id, f"{period.span} recap"),
        )

    return record


async def remake_behind(
    database: Database,
    user_id: str,
    today: date,
    reached: date | None,
    *,
    content: ContentStore | None = None,
) -> list[str]:
    remade: list[str] = []
    for row in await store.recaps_behind(database, user_id):
        period = period_from_key(row.period)
        if period is None or reached is None or period.last > reached:
            continue
        cards = await _hued(
            content, await build(database, user_id, period, today=today, floor=False) or []
        )
        if await store.remake_recap(  # pragma: no branch
            database,
            user_id,
            row.id,
            body_of(cards),
            made_at=row.made_at,
            then=_recounted(row.id, period),
        ):
            remade.append(row.period)
    return remade


async def heads(
    database: Database, viewer: Viewer, *, today: date | None = None, now: float | None = None
) -> tuple[list[RecapHead], RecapHead | None]:
    on = today or store.local_today(now)
    rows = [
        row
        for row in await store.recaps_of(database, viewer.id)
        if period_from_key(row.period) is not None
    ]
    drawn = await _open_all(database, viewer, rows, on, only_counting=True)
    listed = [_head(one, on) for one in drawn]
    return listed, announced(listed, now=time.time() if now is None else now)


def announced(listed: Sequence[RecapHead], *, now: float) -> RecapHead | None:

    def kind(head: RecapHead) -> PeriodKind:
        return PeriodKind(head.period.partition(":")[0])

    fresh = [
        head
        for head in listed
        if head.seen_at is None and head.made_at >= now - ANNOUNCED_DAYS[kind(head)] * 24 * 3600
    ]
    return max(
        fresh,
        key=lambda head: (-LONGEST_FIRST.index(kind(head)), head.made_at, head.id),
        default=None,
    )


async def opened(
    database: Database,
    viewer: Viewer,
    recap_id: str,
    *,
    today: date | None = None,
    hours: statements.Clock = "12",
) -> Recap | None:
    on = today or store.local_today()
    row = await store.recap(database, viewer.id, recap_id)
    if row is None:
        return None
    found = await _open_all(database, viewer, [row], on, hours=hours)
    if not found:
        return None
    one = found[0]
    await store.mark_seen(database, viewer.id, recap_id)
    title, span = _named_as(one, on)
    count = len(one.drawn.cards)
    cards = "1 card" if count == 1 else f"{count} cards"
    heading = (
        text_of(capitalized(said(f"{statements.named_period(one.period.said_on(on))}, in {cards}")))
        if one.period is not None
        else title
    )
    line = (
        text_of(statements.some_hidden(one.period.said_on(on)))
        if one.drawn.something_hidden and one.period is not None
        else None
    )
    return Recap(
        id=row.id,
        period=row.period,
        title=title,
        span=span,
        heading=heading,
        made_at=row.made_at,
        cards=one.drawn.cards,
        hidden_line=line,
        first_day="" if one.period is None else one.period.first.isoformat(),
    )


async def left_out(database: Database, viewer: Viewer, recap_id: str, ids: Sequence[str]) -> bool:
    row = await store.recap(database, viewer.id, recap_id)
    if row is None or not await _open_all(database, viewer, [row], store.local_today()):
        return False
    named = {one for card in kept_cards(row.body) for one in card.hidden_things}
    return await store.leave_out(
        database, viewer.id, recap_id, [one for one in ids if one in named]
    )


async def dismissed(database: Database, viewer: Viewer, recap_id: str) -> bool:
    row = await store.recap(database, viewer.id, recap_id)
    if row is None:
        return False
    if not await _open_all(database, viewer, [row], store.local_today()):
        return False
    await store.mark_seen(database, viewer.id, recap_id)
    return True
