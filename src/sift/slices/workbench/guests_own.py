# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's own Collection in an admin's App History: counted in its line, never named or linked.

An admin is told of a guest's own Collection on asking and by no list, and the feed is a list."""

from __future__ import annotations

from collections.abc import Iterator, Sequence

from sift.kernel.access.history_unshown import guests_own
from sift.kernel.access.sentences import A_THING, KIND_BEFORE
from sift.kernel.db import Database
from sift.kernel.wire import HistoryPiece
from sift.slices.workbench.models import LedgerEventView, LedgerThingView

KIND = "collection"


def _pieces(line: Sequence[HistoryPiece]) -> Iterator[HistoryPiece]:
    for one in line:
        yield one
        yield from _pieces(one.rest)


def _named(view: LedgerEventView) -> set[str]:
    """The Collections a line names, wherever in it."""
    found = {
        one.id for one in (*view.subjects, view.object) if one is not None and one.kind == KIND
    }
    found |= {
        one.id or "" for one in _pieces((*view.pieces, *view.more_pieces)) if one.kind == KIND
    }
    found |= {one.id for group in view.detail for one in group.entries if one.kind == KIND}
    return found - {""}


def _nameless(line: Sequence[HistoryPiece], held: set[str]) -> list[HistoryPiece]:
    """The line with each held Collection in a stranger's words, its kind said once."""
    out: list[HistoryPiece] = []
    before = KIND_BEFORE[KIND].casefold()
    for one in line:
        if one.rest:
            out.append(one.model_copy(update={"rest": _nameless(one.rest, held)}))
        elif one.kind == KIND and one.id in held:
            if out and out[-1].kind is None and out[-1].text.casefold().endswith(before):
                out[-1] = out[-1].model_copy(update={"text": out[-1].text[: -len(before)]})
            out.append(HistoryPiece(text=A_THING[KIND], lead=one.lead))
        else:
            out.append(one)
    return out


def _thing(one: LedgerThingView | None, held: set[str]) -> LedgerThingView | None:
    if one is None or one.kind != KIND or one.id not in held:
        return one
    return LedgerThingView(kind=KIND, id="", name=A_THING[KIND])


async def unnamed(database: Database, items: list[LedgerEventView]) -> list[LedgerEventView]:
    """The feed's lines with every guest's own Collection left nameless and unlinked."""
    asked = sorted({one for view in items for one in _named(view)})
    held = await guests_own(database, asked) if asked else set()
    if not held:
        return items
    return [
        view.model_copy(
            update={
                "subjects": [_thing(one, held) for one in view.subjects],
                "object": _thing(view.object, held),
                "pieces": _nameless(view.pieces, held),
                "more_pieces": _nameless(view.more_pieces, held),
                "detail": [
                    group.model_copy(
                        update={
                            "entries": [
                                one.model_copy(
                                    update={
                                        "kind": "",
                                        "id": "",
                                        "name": A_THING[KIND],
                                        "href": None,
                                        "pictured": None,
                                        "cover_asset_id": None,
                                        "cover_upload_id": None,
                                        "cover_at_ms": None,
                                        "cover_frame": None,
                                        "art": None,
                                    }
                                )
                                if one.kind == KIND and one.id in held
                                else one
                                for one in group.entries
                            ]
                        }
                    )
                    for group in view.detail
                ],
            }
        )
        for view in items
    ]
