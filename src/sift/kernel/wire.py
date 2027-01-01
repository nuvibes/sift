# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from contextvars import ContextVar
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from sift.kernel.told_outside import path_told, text_told

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.access.catalog import EntityMaker
    from sift.kernel.access.history import Event
    from sift.kernel.access.history import Link as HistoryLinkSource
    from sift.kernel.access.history_line import Detail as HistoryDetailSource
    from sift.kernel.access.sentences import Piece
    from sift.kernel.access.sentences_ledger import Group


class Wire(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


_ADMIN_READS: ContextVar[bool] = ContextVar("sift_admin_reads", default=False)


def reading_as_admin(admin: bool) -> None:
    _ADMIN_READS.set(admin)


def admin_reads() -> bool:
    return _ADMIN_READS.get()


def _for_admins(value: str | None) -> str | None:
    return value if _ADMIN_READS.get() else None


def _record_for_reader(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if record is None or _ADMIN_READS.get():
        return record
    from sift.kernel.records_registry import admins_only_keys

    kept_back = admins_only_keys()
    return {key: value for key, value in record.items() if key not in kept_back}


AdminNote = Annotated[
    str | None, PlainSerializer(_for_admins, return_type=str | None, when_used="json")
]

ReaderRecord = Annotated[
    dict[str, Any] | None,
    PlainSerializer(_record_for_reader, return_type=dict[str, Any] | None, when_used="json"),
]


DiskPath = Annotated[str, PlainSerializer(path_told, return_type=str, when_used="json")]

MayQuoteAPath = Annotated[str, PlainSerializer(text_told, return_type=str, when_used="json")]


class Refused(ValueError):
    pass


class FacetValue(Wire):
    """One value a dimension takes, and how many of the rows on screen carry it."""

    value: str
    count: int
    label: str | None = None


ProblemKind = Literal["value", "too_many"]

PastThe = Literal["filters", "value"]


class FilterProblem(Wire):
    """Why a search answers with nothing: one filter, or for `too_many` all; `reason` is shown."""

    field: str
    value: str
    reason: str
    kind: ProblemKind = "value"


def filter_problems(found: Sequence[tuple[str, str, str, ProblemKind]]) -> list[FilterProblem]:
    return [
        FilterProblem(field=field, value=value, reason=reason, kind=kind)
        for field, value, reason, kind in found
    ]


class FacetCounts(Wire):
    """A wall's rows along one dimension; a value the viewer may not know of is absent."""

    facet: str
    values: list[FacetValue]
    problems: list[FilterProblem] = Field(default=[])


class MadeBy(Wire):
    """Who invented a row, as against who has since described it."""

    kind: str
    via: str | None = None
    act: str | None = None
    box_id: str | None = None
    box_name: str | None = None
    box_slug: str | None = None
    user_name: str | None = None


def made_by_wire(made: EntityMaker) -> MadeBy:
    return MadeBy(
        kind=made.actor.value,
        via=made.via,
        act=made.act,
        box_id=made.box_id,
        box_name=made.box_name,
        box_slug=made.box_slug,
        user_name=made.user_name,
    )


class UndoPoint(Wire):
    """What would take one event back; the kind names which of two doors."""

    kind: str
    id: str


class HistoryLink(Wire):
    """One thing a history sentence names, and where that thing lives."""

    kind: str
    id: str
    name: str
    href: str | None = None
    gone: bool = False


class HistoryPiece(Wire):
    """One run of a history line: plain words, or words standing for a thing."""

    text: MayQuoteAPath
    kind: str | None = None
    id: str | None = None
    href: str | None = None
    gone: bool = False
    rest: list[HistoryPiece] = []
    lead: str = ""


class HistoryAway(Wire):
    """A way OUT of Sift from a History line: its words and the address, opened in a new tab."""

    label: str
    href: str


class HistoryDetail(Wire):
    """One group of things a folded line stands for, headed by the sentence's own words."""

    kind: str
    words: str
    entries: list[HistoryLink] = []


class HistoryEvent(Wire):
    at: int | None = None
    actor: str
    actor_name: str | None = None
    kind: str
    pieces: list[HistoryPiece] = []
    what: MayQuoteAPath
    means: str = ""
    undo: UndoPoint | None = None
    reversed: bool = False
    detail: list[HistoryDetail] = []
    via: str | None = None
    how: str | None = None
    receipt: str | None = None
    since: int | None = None
    away: HistoryAway | None = None
    more: MayQuoteAPath = ""
    more_pieces: list[HistoryPiece] = []
    press: str | None = None
    files: int | None = None


class HistoryFilesPage(Wire):
    """A page of the files one press on many files named, those this viewer may see."""

    items: list[HistoryLink]
    total: int
    offset: int


def link_of(one: HistoryLinkSource) -> HistoryLink:
    return HistoryLink(kind=one.kind, id=one.id, name=one.name, href=one.href, gone=one.gone)


def piece_of(one: Piece) -> HistoryPiece:
    return HistoryPiece(
        text=one.text,
        kind=one.kind,
        id=one.id,
        href=one.href,
        gone=one.gone,
        rest=[piece_of(inner) for inner in one.rest],
        lead=one.lead,
    )


def pieces_of(line: tuple[Piece, ...]) -> list[HistoryPiece]:
    return [piece_of(one) for one in line]


def details_on(groups: Sequence[Group]) -> list[HistoryDetail]:
    from sift.kernel.access.history_ledger import details_of

    return [_detail_of(one) for one in details_of(groups)]


def _detail_of(group: HistoryDetailSource) -> HistoryDetail:
    return HistoryDetail(
        kind=group.kind, words=group.words, entries=[link_of(one) for one in group.links]
    )


def history_event(event: Event) -> HistoryEvent:
    from sift.kernel.access.sentences import means

    return HistoryEvent(
        at=event.at,
        actor=event.actor.value,
        actor_name=event.actor_name,
        kind=event.kind,
        pieces=pieces_of(event.pieces),
        what=event.what,
        means=means(event.kind, event.how, event.actor.value),
        undo=None if event.undo is None else UndoPoint(kind=event.undo.kind, id=event.undo.id),
        reversed=event.reversed,
        detail=[_detail_of(group) for group in event.detail],
        via=event.via,
        how=event.how,
        receipt=event.receipt,
        since=event.since,
        away=None if event.away is None else HistoryAway(label=event.away[0], href=event.away[1]),
        more=event.more,
        more_pieces=pieces_of(event.more_pieces),
        press=None if event.press is None else event.press[0],
        files=None if event.press is None else event.press[1],
    )
