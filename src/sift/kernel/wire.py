# SPDX-License-Identifier: AGPL-3.0-or-later
"""The base every model that crosses the wire is built on.

Every key is always sent, so the serialisation schema marks defaulted fields required."""

from __future__ import annotations

from collections.abc import Sequence
from contextvars import ContextVar
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

from sift.kernel.told_outside import path_told, text_told

if TYPE_CHECKING:  # pragma: no cover (an annotation, never imported at run time)
    from sift.kernel.access.catalog import EntityMaker
    from sift.kernel.access.history import Event
    from sift.kernel.access.history import Link as HistoryLinkSource
    from sift.kernel.access.history_line import Detail as HistoryDetailSource
    from sift.kernel.access.sentences import Piece
    from sift.kernel.access.sentences_ledger import Group


class Wire(BaseModel):
    """A shape that crosses the wire in either direction; a gate refuses a bare `BaseModel`."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


# WHAT AN ADMIN WROTE ABOUT A THING (a Details field, a tag's description) reaches no guest. One
# door: the field's type on the wire, so a model added later that carries one is covered by being
# typed so, and a gate refuses one that is not. Closed by default: outside a request from an admin
# (a guest, a share link, no session) the text goes as null.

_ADMIN_READS: ContextVar[bool] = ContextVar("sift_admin_reads", default=False)


def reading_as_admin(admin: bool) -> None:
    """Say whether the request being served is an admin's; set where a session becomes a viewer."""
    _ADMIN_READS.set(admin)


def admin_reads() -> bool:
    """Whether the request being served is an admin's."""
    return _ADMIN_READS.get()


def _for_admins(value: str | None) -> str | None:
    return value if _ADMIN_READS.get() else None


def _record_for_reader(record: dict[str, Any] | None) -> dict[str, Any] | None:
    if record is None or _ADMIN_READS.get():
        return record
    from sift.kernel.records_registry import admins_only_keys

    kept_back = admins_only_keys()
    return {key: value for key, value in record.items() if key not in kept_back}


#: A Details text: words only an admin reads, sent to an admin and as null to anybody else.
AdminNote = Annotated[
    str | None, PlainSerializer(_for_admins, return_type=str | None, when_used="json")
]

#: A record by field key, with the fields only an admin may read left out for anybody else.
ReaderRecord = Annotated[
    dict[str, Any] | None,
    PlainSerializer(_record_for_reader, return_type=dict[str, Any] | None, when_used="json"),
]

# WHERE THINGS SIT ON THE COMPUTER RUNNING SIFT leaves the home network in no answer
# (`kernel.told_outside`), by the field's type as above.

#: A path on the disk: left out of an answer going outside.
DiskPath = Annotated[str, PlainSerializer(path_told, return_type=str, when_used="json")]

#: Words that may quote a path: going outside, each path by its last name alone.
MayQuoteAPath = Annotated[str, PlainSerializer(text_told, return_type=str, when_used="json")]


class Refused(ValueError):
    """A value refused in a sentence for the person, shown beside the field it names."""


class FacetValue(Wire):
    """One value a dimension takes, and how many of the rows on screen carry it."""

    value: str
    count: int
    label: str | None = None


#: `value`: one filter could not be read. `too_many`: the search carries more filters than it may.
ProblemKind = Literal["value", "too_many"]

#: Which of the most a search may hold one is past: its filters, or how long one value is.
PastThe = Literal["filters", "value"]


class FilterProblem(Wire):
    """Why a search answers with nothing: one filter, or for `too_many` all; `reason` is shown."""

    field: str
    value: str
    reason: str
    kind: ProblemKind = "value"


def filter_problems(found: Sequence[tuple[str, str, str, ProblemKind]]) -> list[FilterProblem]:
    """The filter engine's problems as an answer carries them."""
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

    #: The history's five `actor` words.
    kind: str
    via: str | None = None
    act: str | None = None
    #: Null for a forgotten box too, which the screen must not tell apart.
    box_id: str | None = None
    box_name: str | None = None
    box_slug: str | None = None
    #: The Username of another User who made the row, sent to an admin alone.
    user_name: str | None = None


def made_by_wire(made: EntityMaker) -> MadeBy:
    """One kernel maker as the shape that crosses the wire."""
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

    #: An unknown kind is drawn as plain text: an older client is the ordinary case.
    kind: str
    id: str
    name: str
    #: A client screen when not the kind's own page; null means that page.
    href: str | None = None
    #: Gone: drawn struck through, never linked.
    gone: bool = False


class HistoryPiece(Wire):
    """One run of a history line: plain words, or words standing for a thing."""

    text: MayQuoteAPath
    kind: str | None = None
    id: str | None = None
    href: str | None = None
    gone: bool = False
    rest: list[HistoryPiece] = []
    #: What a shut fold is read after (" and "); the opened rest replaces it with the run.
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
    """One thing that happened to a history's subject, ready to draw."""

    at: int | None = None
    actor: str
    actor_name: str | None = None
    #: An unknown kind is drawn as "something happened".
    kind: str
    pieces: list[HistoryPiece] = []
    what: MayQuoteAPath
    #: The tooltip for the row's mark: what kind of act the line is.
    means: str = ""
    undo: UndoPoint | None = None
    #: Kept in place when taken back, or the history reads as if nothing happened.
    reversed: bool = False
    detail: list[HistoryDetail] = []
    #: In the `enriched:` filter's own words, so the mark and the filter agree.
    via: str | None = None
    how: str | None = None
    #: The receipt this line belongs to; a client groups by it, never by sentence.
    receipt: str | None = None
    #: When a line standing for a run began, with `at` its last.
    since: int | None = None
    away: HistoryAway | None = None
    more: MayQuoteAPath = ""
    #: `more` as pieces, so a thing named under a line links as one in the line does.
    more_pieces: list[HistoryPiece] = []
    #: A line counting many files, a press on them or a day of downloads: the act that pages them
    #: (`/{page}/history/{id}/files`), and how many this viewer may see. Null otherwise.
    press: str | None = None
    files: int | None = None


class HistoryFilesPage(Wire):
    """A page of the files one press on many files named, those this viewer may see."""

    items: list[HistoryLink]
    #: How many of the press's files this viewer may see in all.
    total: int
    offset: int


def link_of(one: HistoryLinkSource) -> HistoryLink:
    """One kernel link as the shape that crosses the wire."""
    return HistoryLink(kind=one.kind, id=one.id, name=one.name, href=one.href, gone=one.gone)


def piece_of(one: Piece) -> HistoryPiece:
    """One kernel piece as the shape that crosses the wire, its fold included."""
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
    """A kernel line as the pieces a client draws."""
    return [piece_of(one) for one in line]


def details_on(groups: Sequence[Group]) -> list[HistoryDetail]:
    """What a line's "Show which" opens to, on the wire."""
    from sift.kernel.access.history_ledger import details_of

    return [_detail_of(one) for one in details_of(groups)]


def _detail_of(group: HistoryDetailSource) -> HistoryDetail:
    return HistoryDetail(
        kind=group.kind, words=group.words, entries=[link_of(one) for one in group.links]
    )


def history_event(event: Event) -> HistoryEvent:
    """One kernel event on the wire; `sentences` is imported late, as this base loads first."""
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
