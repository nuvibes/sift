# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.access import visibility_by_media, visibility_by_viewed, visibility_panel
from sift.kernel.access.sites import SITE_REACH
from sift.kernel.access.visibility_tables import (
    _BYTES_NOT_SUMMED,
    _BYTES_SUMMED,
    _ENTITY_COUNT_ROWS_ONE,
    _EVERY_ROW,
    _FILES_COUNTED,
    _FILL_ENTITY_COUNTS,
    _MS_SUMMED,
    _ROWS_COUNTED,
    _STAGED_ROWS,
    _USER_SCOPE,
    SCOPE,
    Watched,
    _filled,
)

_FILES_UNDER_FOLDERS = (
    "(SELECT l.asset_id, an.ancestor_id AS folder_id"
    "   FROM asset_locations l JOIN folder_ancestry an ON an.folder_id = l.folder_id)"
)


@dataclass(frozen=True)
class Counted:
    kind: str
    source: str
    column: str
    table: str
    update: str = "UPDATE"
    keys: tuple[tuple[str, ...], ...] = ()
    distinct: bool = False
    sized: bool = False
    also: tuple[Watched, ...] = ()
    moment: str = ""

    def watched(self) -> tuple[Watched, ...]:
        return (Watched(self.table, self.update, self.keys), *self.also)


def _members(one: Counted, rows: str, tail: str = "") -> str:
    if not one.sized:
        template = _JOINED
    elif not one.distinct:
        template = _JOINED_SIZED
    else:
        template = _JOINED_DISTINCT_SIZED
    return _filled(template, ROWS=rows, TABLE=one.source, COLUMN=one.column, TAIL=tail)


_JOINED = "<<ROWS>> JOIN <<TABLE>> m ON m.asset_id = v.asset_id<<TAIL>>"
_JOINED_SIZED = (
    "<<ROWS>> JOIN <<TABLE>> m ON m.asset_id = v.asset_id"
    " JOIN assets a ON a.id = v.asset_id<<TAIL>>"
)
_JOINED_DISTINCT_SIZED = (
    "(SELECT DISTINCT v.user_id, v.asset_id, v.concealed, m.<<COLUMN>>"
    " FROM <<ROWS>> JOIN <<TABLE>> m ON m.asset_id = v.asset_id<<TAIL>>)"
    " v CROSS JOIN assets a ON a.id = v.asset_id"
)


def _member_of(one: Counted) -> str:
    return ("v." if one.sized and one.distinct else "m.") + one.column


_SITE_REACHED = (
    "(SELECT aa.asset_id, reach.ancestor_id AS site_id FROM asset_usernames aa"  # noqa: S608
    " JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN (" + SITE_REACH + ") reach ON reach.site_id = ac.site_id)"
)


_KERNEL_COUNTED: tuple[Counted, ...] = (
    Counted(
        "tag", "asset_tags", "tag_id", "asset_tags", keys=(("asset_id", "tag_id"),), sized=True
    ),
    Counted(
        "person",
        "asset_people",
        "person_id",
        "asset_people",
        keys=(("asset_id", "person_id"),),
        sized=True,
    ),
    Counted(
        "collection",
        "collection_items",
        "collection_id",
        "collection_items",
        keys=(("collection_id", "asset_id"),),
        sized=True,
    ),
    Counted(
        "photo_set",
        "photo_set_items",
        "photo_set_id",
        "photo_set_items",
        keys=(("photo_set_id", "asset_id"),),
        sized=True,
    ),
    Counted(
        "song",
        "song_files",
        "song_id",
        "song_files",
        keys=(("asset_id",),),
        sized=True,
    ),
    Counted(
        "username",
        "asset_usernames",
        "username_id",
        "asset_usernames",
        keys=(("asset_id", "username_id"),),
        sized=True,
    ),
    Counted("loop", "loops", "id", "loops", "UPDATE OF id, asset_id", keys=(("id",),)),
    Counted(
        "folder",
        _FILES_UNDER_FOLDERS,
        "folder_id",
        "asset_locations",
        "UPDATE OF asset_id, root_id, folder_id",
        keys=(("id",), ("root_id", "rel_path")),
        distinct=True,
        sized=True,
    ),
    *visibility_panel.kinds(),
    *visibility_by_media.kinds(),
    *visibility_by_viewed.kinds(),
    Counted(
        "site",
        _SITE_REACHED,
        "site_id",
        "asset_usernames",
        keys=(("asset_id", "username_id"),),
        distinct=True,
        sized=True,
    ),
)

PAIRED: tuple[tuple[str, str], ...] = (
    ("person", "photo_set"),
    ("person", "tag"),
    ("person", "collection"),
    ("person", "username"),
    ("tag", "photo_set"),
    ("tag", "collection"),
    ("tag", "username"),
    ("collection", "username"),
    ("photo_set", "username"),
    ("person", "song"),
    ("tag", "song"),
    ("song", "username"),
    ("collection", "song"),
    ("song", "loop"),
    ("person", "loop"),
    ("tag", "loop"),
    ("collection", "loop"),
    ("username", "loop"),
)

_LOOP_KIND = "loop"

_SITE_KIND = "site"

_FOLDER_KIND = "folder"

WAITING_FACES_KIND = "pile"

_counted: list[Counted] = list(_KERNEL_COUNTED)


def counted() -> tuple[Counted, ...]:
    return tuple(_counted)


def _each_pair(template: str, pairs: Sequence[tuple[Counted, Counted]]) -> list[str]:
    return [
        _filled(
            template,
            KIND_A=a.kind,
            COLUMN_A=a.column,
            TABLE_A=a.source,
            KIND_B=b.kind,
            COLUMN_B=b.column,
            TABLE_B=b.source,
        )
        for a, b in pairs
    ]


def _each_kind(
    template: str, kinds: Sequence[Counted], rows: str = _STAGED_ROWS, tail: str = ""
) -> list[str]:
    return [
        _filled(
            template,
            MEMBERS=_members(one, rows, tail),
            OBJECT=_member_of(one),
            KIND=one.kind,
            COLUMN=one.column,
            TABLE=one.source,
            FILES=(_FILES_COUNTED if one.distinct else _ROWS_COUNTED)[0],
            CONCEALED=(_FILES_COUNTED if one.distinct else _ROWS_COUNTED)[1],
            BYTES=(_BYTES_SUMMED if one.sized else _BYTES_NOT_SUMMED)[0],
            CONCEALED_BYTES=(_BYTES_SUMMED if one.sized else _BYTES_NOT_SUMMED)[1],
            MS=(_MS_SUMMED if one.sized else _BYTES_NOT_SUMMED)[0],
            CONCEALED_MS=(_MS_SUMMED if one.sized else _BYTES_NOT_SUMMED)[1],
        )
        for one in kinds
    ]


_EVERY_USER = "SELECT id FROM users ORDER BY id"
_DROP_ONE_USER_KIND = "DELETE FROM viewer_entity_counts WHERE user_id = ? AND kind = ?"


def _one_user_kind_fill(one: Counted) -> str:
    rows = _every_kind_joined(_ENTITY_COUNT_ROWS_ONE, [one])
    return _filled(_filled(_FILL_ENTITY_COUNTS, ROWS=rows), SCOPE=_USER_SCOPE, USER="?")


def _every_kind_joined(template: str, kinds: Sequence[Counted]) -> str:
    return " UNION ALL ".join(_each_kind(template, kinds, _EVERY_ROW, SCOPE))
