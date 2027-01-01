# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from datetime import date

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.slices.insights.models import BlockVoice
from sift.slices.insights.recaps_draw import _draw_cards, _hidden_parts
from sift.slices.insights.recaps_periods import PeriodKind, period_of
from sift.slices.insights.recaps_recipes import live_cards

_KINDS = {kind.value: kind for kind in PeriodKind}


async def voices(
    database: Database, viewer: Viewer, span: str, first: date, today: date
) -> list[BlockVoice]:
    kind = _KINDS.get(span)
    if kind is None:
        return []
    period = period_of(kind, first)
    cards = await live_cards(database, viewer.id, period, today=today)
    if not cards:
        return []
    [hidden] = await _hidden_parts(database, viewer.id, [(period, cards)])
    drawn = _draw_cards(cards, period, viewer, hidden, today, below_floor=False)
    return [
        BlockVoice(kind=card.kind, headline=card.headline, context=card.context)  # type: ignore[arg-type]
        for card in drawn.cards
        if card.headline and card.context and not card.hidden
    ]
