# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, NamedTuple, Protocol
from urllib.parse import quote

from sift.kernel.access import AssetView, Repository, Viewer
from sift.kernel.access.sentences import said
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.covers import ChosenCover
from sift.kernel.db import Database, in_clause
from sift.kernel.serving import ART_KEY, face_version
from sift.kernel.wire import pieces_of
from sift.slices.insights import statements as st
from sift.slices.insights.models import NamedList, NamedRow, Unit, cover_of
from sift.slices.insights.recaps_models import RecapCard
from sift.slices.insights.statements import Named

NamedKind = Literal["person", "site", "tag", "collection", "photo_set", "song", "asset", "wall"]

LIST_LENGTH = 5

_COVERED: Mapping[str, NamedKind] = {
    "person": "person",
    "site": "site",
    "tag": "tag",
    "collection": "collection",
    "photo_set": "photo_set",
    "song": "song",
    "asset": "asset",
}

_WALL_NAMES = "SELECT id, name FROM theater_arrangements WHERE user_id = ? AND id IN (?*)"


class Covered(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def name(self) -> str: ...
    @property
    def cover_asset_id(self) -> str | None: ...
    @property
    def cover_upload_id(self) -> str | None: ...
    @property
    def cover_at_ms(self) -> int | None: ...
    @property
    def cover_frame(self) -> CoverFrame | None: ...


@dataclass(frozen=True, slots=True)
class Known:
    name: str
    cover: str | None = None


class Ranked(NamedTuple):
    named: Named
    value: int
    cover: str | None


def cover_token(stamp: int, chosen: ChosenCover) -> str:
    framed = "" if chosen.frame is None else f".{chosen.frame.token}"
    if chosen.upload_id is not None:
        return f"{face_version(stamp)}.{chosen.upload_id}{framed}"
    if chosen.asset_id is not None:
        moment = "" if chosen.at_ms is None else f".{chosen.at_ms}"
        return f"{face_version(stamp)}.{chosen.asset_id}{moment}{framed}"
    return face_version(stamp)


def _addressed(address: str | None, token: str | None) -> str | None:
    if address is None or not token:
        return address
    return f"{address}?{ART_KEY}={quote(token, safe='')}"


def _entity(kind: str, one: Covered, stamp: int) -> Known:
    chosen = ChosenCover(
        asset_id=one.cover_asset_id,
        at_ms=one.cover_at_ms,
        upload_id=one.cover_upload_id,
        frame=one.cover_frame,
    )
    return Known(one.name, _addressed(cover_of(kind, one.id), cover_token(stamp, chosen)))


def file_name(view: AssetView, on_disk: str | None) -> str:
    return view.asset.title or on_disk or view.asset.original_filename or "a file"


async def _entities(
    access: Repository, viewer: Viewer, kind: NamedKind, ids: Sequence[str]
) -> Mapping[str, Covered]:
    if kind == "person":
        return await access.visible_people(viewer, ids)
    if kind == "site":
        return await access.visible_sites(viewer, ids)
    if kind == "tag":
        return await access.visible_tags(viewer, ids)
    if kind == "collection":
        found: list[Covered | None] = [await access.visible_collection(viewer, k) for k in ids]
    elif kind == "photo_set":
        found = [await access.visible_photo_set(viewer, key) for key in ids]
    else:
        found = [await access.visible_song(viewer, key) for key in ids]
    return {one.id: one for one in found if one is not None}


async def known(
    access: Repository, database: Database, viewer: Viewer, kind: NamedKind, ids: Sequence[str]
) -> dict[str, Known]:
    if not ids:
        return {}
    if kind == "asset":
        files = await access.assets_of(viewer, ids)
        on_disk = await access.names_on_disk(viewer, list(files))
        return {
            key: Known(
                file_name(view, on_disk.get(key)),
                _addressed(cover_of(kind, key), None if view.concealed else view.art_version),
            )
            for key, view in files.items()
        }
    if kind == "wall":
        asked, values = in_clause(_WALL_NAMES, list(ids))
        rows = await database.fetch_all(asked, [viewer.id, *values])
        return {str(row["id"]): Known(str(row["name"])) for row in rows}
    stamp = viewer.cache_stamp
    return {
        key: _entity(kind, one, stamp)
        for key, one in (await _entities(access, viewer, kind, ids)).items()
    }


async def top(
    access: Repository,
    database: Database,
    viewer: Viewer,
    kind: NamedKind,
    ranked: Mapping[str, int],
    most: int = LIST_LENGTH,
) -> list[Ranked]:
    wanted = [key for key in ranked if key][: most * 2]
    names = await known(access, database, viewer, kind, wanted)
    found = [
        Ranked(Named(kind, key, names[key].name), ranked[key], names[key].cover)
        for key in wanted
        if key in names
    ]
    return found[:most]


def named_list(title: str, found: Sequence[Ranked], unit: Unit) -> NamedList | None:
    if not found:
        return None
    return NamedList(
        title=title,
        rows=[
            NamedRow(
                piece=pieces_of(said(st.named(one.named)))[0],
                value=one.value,
                unit=unit,
                cover=one.cover,
            )
            for one in found
        ],
    )


async def covered_cards(
    access: Repository, database: Database, viewer: Viewer, cards: Sequence[RecapCard]
) -> list[RecapCard]:
    wanted: dict[NamedKind, set[str]] = {}
    for card in cards:
        for piece in [*card.statement, *(row.piece for row in card.rows)]:
            kind = _COVERED.get(piece.kind or "")
            if kind is not None and piece.id:
                wanted.setdefault(kind, set()).add(piece.id)
    tokened: dict[str, str | None] = {}
    for kind, ids in wanted.items():
        for key, one in (await known(access, database, viewer, kind, sorted(ids))).items():
            bare = cover_of(kind, key)
            if bare is not None:  # pragma: no branch
                tokened[bare] = one.cover
    return [
        card.model_copy(
            update={
                "cover": tokened.get(card.cover, card.cover) if card.cover else card.cover,
                "rows": [
                    row.model_copy(update={"cover": tokened.get(row.cover, row.cover)})
                    if row.cover
                    else row
                    for row in card.rows
                ],
            }
        )
        for card in cards
    ]
