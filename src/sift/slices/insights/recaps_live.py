# SPDX-License-Identifier: AGPL-3.0-or-later
"""The board's period in the recap's voice: its cover and its comparison said as a recap's cards
are, drawn for the reader's vault as a recap is, over the days the period has had so far."""

from __future__ import annotations

from datetime import date

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.slices.insights.models import BlockVoice
from sift.slices.insights.recaps_draw import _draw, _hidden_parts
from sift.slices.insights.recaps_periods import PeriodKind, period_of
from sift.slices.insights.recaps_recipes import live_cards

#: The page's spans that are a recap's kind; the whole record is none.
_KINDS = {kind.value: kind for kind in PeriodKind}


async def voices(
    database: Database, viewer: Viewer, span: str, first: date, today: date
) -> list[BlockVoice]:
    """What the overview's tiles lead with for this reader: only the viewer's own days, the
    hidden part out while locked, and none for a card with nothing true to say yet."""
    kind = _KINDS.get(span)
    if kind is None:
        return []
    period = period_of(kind, first)
    cards = await live_cards(database, viewer.id, period, today=today)
    if not cards:
        return []
    [hidden] = await _hidden_parts(database, viewer.id, [(period, cards)])
    drawn = _draw(cards, period, viewer, hidden, today)
    if drawn is None:
        return []
    return [
        BlockVoice(kind=card.kind, headline=card.headline, context=card.context)  # type: ignore[arg-type]
        for card in drawn.cards
        if card.headline and card.context and not card.hidden
    ]
