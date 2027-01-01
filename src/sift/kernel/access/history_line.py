# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from sift.kernel.access import sentences as say
from sift.kernel.access.sentences import Line, Piece
from sift.kernel.where import folder_name


class Actor(StrEnum):
    YOU = "you"
    ANOTHER_USER = "another_user"
    SOMEBODY = "somebody"
    SIFT = "sift"
    STASH_BOX = "stash_box"


@dataclass(frozen=True, slots=True)
class Undo:
    kind: str
    id: str


LINK_KINDS = (
    "files",
    "faces",
    "field",
    "person",
    "site",
    "tag",
    "collection",
    "photo_set",
    "song",
    "folder",
    "asset",
    "face_pile",
    "username",
    "download",
    "login",
    "guest_group",
)


@dataclass(frozen=True, slots=True)
class Link:
    kind: str
    id: str
    name: str
    href: str | None = None
    gone: bool = False


@dataclass(frozen=True, slots=True)
class Detail:
    kind: str
    words: str
    links: tuple[Link, ...]


KeptAnswer = tuple[str, str, str, str]

FaceAnswer = tuple[str, str, str]


@dataclass(frozen=True, slots=True)
class Event:
    at: int | None
    actor: Actor
    actor_name: str | None
    kind: str
    pieces: Line
    undo: Undo | None = None
    reversed: bool = False
    detail: tuple[Detail, ...] = ()
    via: str | None = None
    how: str | None = None
    by_hand: bool | None = None
    wrote: tuple[str, ...] = ()
    grade: str | None = None
    away: tuple[str, str] | None = None
    routine: bool = False
    landed: bool = False
    receipt: str | None = None
    since: int | None = None
    box_id: str | None = None
    source: str | None = None
    kept: tuple[tuple[KeptAnswer, str], ...] = ()
    answer: KeptAnswer | None = None
    faces: tuple[FaceAnswer, ...] = ()
    stored_words: bool = False
    more_pieces: Line = ()
    press: tuple[str, int] | None = None
    unsaid: str | None = None

    @property
    def what(self) -> str:
        return say.text_of(self.pieces)

    @property
    def more(self) -> str:
        return say.text_of(self.more_pieces)

    @property
    def links(self) -> tuple[Link, ...]:
        return tuple(link_of_piece(one) for one in say.things_in(self.pieces))


def link_of_piece(one: Piece) -> Link:
    return Link(kind=one.kind or "", id=one.id or "", name=one.text, href=one.href, gone=one.gone)


def piece_of(link: Link) -> Piece:
    return say.thing(link.kind, link.id, link.name, href=link.href, gone=link.gone)


def by_of(actor: Actor, name: str | None) -> str | None:
    return say.by_word(actor.value, name)


VIAS = (
    "stash",
    "faces",
    "folder",
    "filename",
    "metadata",
    "watermark",
    "facial_fingerprints",
)


KINDS = (
    "added",
    "moved",
    "renamed",
    "undone",
    "decided",
    "named",
    "tagged",
    "filed",
    "enriched",
    "asked",
    "face_run",
    "matched",
    "confirmed",
    "rejected",
    "copied_from",
    "copied_into",
    "shared",
    "watermark",
    "downloaded",
    "ready",
    "left_out",
    "face_off",
    "ruled_out",
    "hidden",
    "kept_mine",
    "taught",
    "removed",
    "revealed",
    "edited",
    "deleted",
    "merged",
    "kept_local",
    "allowed",
    "kept_from_swaps",
    "allowed_in_swaps",
    "scanned",
    "download_failed",
    "saved",
    "wall_sent",
    "paused",
    "resumed",
    "cookies_saved",
    "cookies_replaced",
    "cookies_forgotten",
    "canceled",
    "ran",
    "pressed",
    "song_named",
    "swap_started",
    "swap_ended",
    "swap_waiting",
    "swap_port",
    "swap_undone",
    "swap_asked",
    "swap_withdrawn",
    "swap_declined",
    "swap_put_back",
    "restored",
    "adopted",
    "sharing_turned_on",
    "sharing_turned_off",
    "start_with_windows_on",
    "start_with_windows_off",
    "firewall_opened",
    "storage_moved",
    "update_started",
    "library_opened",
    "restarted",
    "signed_in_outside",
)

CAUSE_ORDER: tuple[tuple[str, ...], ...] = (
    ("downloaded", "download_failed", "paused", "resumed", "canceled", "swap_started"),
    ("added", "copied_from"),
    ("filed",),
    ("renamed", "moved"),
    (
        "named",
        "tagged",
        "song_named",
        "decided",
        "edited",
        "removed",
        "merged",
        "cookies_saved",
        "cookies_replaced",
        "cookies_forgotten",
    ),
    ("ready", "left_out", "watermark", "scanned", "ran", "pressed", "restored", "adopted"),
    (
        "sharing_turned_on",
        "sharing_turned_off",
        "start_with_windows_on",
        "start_with_windows_off",
        "firewall_opened",
        "storage_moved",
        "update_started",
        "library_opened",
        "restarted",
        "signed_in_outside",
    ),
    ("asked", "enriched", "kept_mine"),
    ("face_run",),
    ("matched",),
    ("confirmed", "rejected", "face_off", "ruled_out", "taught"),
    (
        "shared",
        "copied_into",
        "saved",
        "wall_sent",
        "kept_local",
        "allowed",
        "kept_from_swaps",
        "allowed_in_swaps",
        "swap_ended",
        "swap_waiting",
        "swap_port",
        "swap_undone",
        "swap_asked",
        "swap_withdrawn",
        "swap_declined",
    ),
    ("hidden", "revealed", "deleted"),
    ("undone", "swap_put_back"),
)
CAUSE_RANK: Mapping[str, int] = {
    kind: rank for rank, kinds in enumerate(CAUSE_ORDER) for kind in kinds
}


def ordered(events: Iterable[Event]) -> list[Event]:
    return sorted(
        events,
        key=lambda event: (
            event.at is not None,
            event.at or 0,
            CAUSE_RANK.get(event.kind, len(CAUSE_ORDER)),
        ),
    )


DEFAULT_LIMIT = 50
MAX_LIMIT = 500
EVERY_LINE = 1 << 31


@dataclass(frozen=True, slots=True)
class PageOf:
    offset: int
    limit: int

    def among(self, lines: int) -> slice:
        end = max(0, lines - self.offset)
        return slice(max(0, end - self.limit), end)


def found_in(
    events: Sequence[Event], words: str, also: Mapping[str, Sequence[str]] | None = None
) -> list[Event]:
    wanted = words.casefold().split()
    if not wanted:
        return list(events)
    kept: list[Event] = []
    for one in events:
        listed = (link.name for group in one.detail for link in group.links)
        more = (also or {}).get(one.receipt or "", ())
        text = " ".join((one.what, *listed, *more)).casefold()
        if all(word in text for word in wanted):
            kept.append(one)
    return kept


def _unplaced(line: Line) -> Line:
    return say.said(
        *(
            replace(
                one,
                text=folder_name(one.text) if one.kind == "folder" else one.text,
                rest=_unplaced(one.rest),
            )
            for one in line
        )
    )


def without_paths(event: Event) -> Event:
    return replace(
        event,
        pieces=_unplaced(event.pieces),
        more_pieces=_unplaced(event.more_pieces),
        detail=tuple(
            replace(
                group,
                links=tuple(
                    replace(one, name=folder_name(one.name)) if one.kind == "folder" else one
                    for one in group.links
                ),
            )
            for group in event.detail
        ),
    )
