# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.db import Connection, register_schema_invariant
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

CREATE_ASSET_EDITS = """
CREATE TABLE IF NOT EXISTS asset_edits (
  asset_id  TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
  edited_at INTEGER NOT NULL
) WITHOUT ROWID
"""

INDEX_EDITED_AT = "CREATE INDEX IF NOT EXISTS ix_asset_edits_at ON asset_edits(edited_at)"


async def index_the_moments(connection: Connection) -> None:
    await connection.execute(INDEX_EDITED_AT)


EDITED_TABLES: tuple[str, ...] = (
    "people",
    "sites",
    "tags",
    "collections",
    "photo_sets",
    "songs",
    "usernames",
    "loops",
)

_PREFIX = "edited_"

_COVER = ("cover_asset_id", "cover_at_ms", "cover_upload_id", "cover_frame", "cover_cleared_at")


@dataclass(frozen=True)
class _Record:
    table: str
    columns: tuple[str, ...]
    pointers: tuple[tuple[str, str], ...] = ()
    covered: bool = False
    face: bool = False


_RECORDS: tuple[_Record, ...] = (
    _Record(
        "people",
        (
            "name",
            "notes",
            "disambiguation",
            "gender",
            "birth_date",
            "country",
            "ethnicity",
            "eye_color",
            "hair_color",
            "height_cm",
            "measurements",
            "breast_type",
            "career_start_year",
            "career_end_year",
            "tattoos",
            "piercings",
            "pmv_creator",
        ),
        covered=True,
        face=True,
    ),
    _Record("sites", ("name", "notes"), pointers=(("parent_id", "sites"),), covered=True),
    _Record(
        "tags",
        ("name", "description", "category"),
        pointers=(("parent_id", "tags"),),
        covered=True,
    ),
    _Record("collections", ("name",), covered=True),
    _Record("photo_sets", ("name", "notes"), covered=True),
    _Record("songs", ("name", "notes"), covered=True),
    _Record(
        "usernames",
        ("name", "display_name", "url", "number"),
        pointers=(("person_id", "people"), ("site_id", "sites")),
    ),
    _Record("loops", ("name", "start_ms", "end_ms")),
)

NOT_AN_EDIT: dict[str, tuple[str, ...]] = {
    "people": (
        "id",
        "created_at",
        "edited_at",
        "name_sort",
        "created_by_box_id",
        "created_by_kind",
        "created_by_user_id",
        "created_by_via",
        "keep_local",
        "keep_from_swaps",
        "cover_by_default",
    ),
    "sites": (
        "id",
        "created_at",
        "edited_at",
        "name_sort",
        "created_by_box_id",
        "created_by_kind",
        "created_by_user_id",
        "created_by_via",
        "keep_local",
        "keep_from_swaps",
        "cover_by_default",
        "kind",
        "drawn_by_pack",
    ),
    "tags": (
        "id",
        "created_at",
        "edited_at",
        "name_sort",
        "created_by_box_id",
        "created_by_kind",
        "created_by_user_id",
        "created_by_via",
        "created_by_act",
        "keep_local",
        "keep_from_swaps",
        "cover_by_default",
    ),
    "collections": (
        "id",
        "created_at",
        "edited_at",
        "name_sort",
        "owner_id",
        "created_by_kind",
        "created_by_user_id",
        "created_by_via",
        "cover_by_default",
    ),
    "photo_sets": (
        "id",
        "created_at",
        "edited_at",
        "name_sort",
        "origin",
        "origin_url",
        "folder_id",
        "archive_root_id",
        "archive_rel_path",
        "created_by_kind",
        "created_by_user_id",
        "created_by_via",
        "cover_by_default",
    ),
    "songs": (
        "id",
        "created_at",
        "edited_at",
        "name_sort",
        "recording_id",
        "created_by_kind",
        "created_by_user_id",
        "created_by_via",
        "cover_by_default",
    ),
    "usernames": (
        "id",
        "created_at",
        "edited_at",
        "name_sort",
        "number_via",
        "number_agreed",
    ),
    "loops": ("id", "asset_id", "created_by", "created_at", "edited_at"),
}

OPINIONS: tuple[str, ...] = (
    "person_user_state",
    "site_user_state",
    "tag_user_state",
    "collection_user_state",
    "photo_set_user_state",
    "song_user_state",
    "asset_user_state",
)

ASSET_RECORD_COLUMNS: tuple[str, ...] = (
    "title",
    "download_url",
    "release_date",
    "details",
    "production_date",
    "site_code",
)


@dataclass(frozen=True)
class _List:
    table: str
    owner: str
    key: str
    other: tuple[str, str] | None = None
    updates: tuple[str, ...] = ()


_ASSET = "asset_edits"

_LISTS: tuple[_List, ...] = (
    _List("people_aliases", "people", "person_id", updates=("alias",)),
    _List("people_links", "people", "person_id", updates=("url", "label")),
    _List("person_tags", "people", "person_id", other=("tags", "tag_id")),
    _List("site_aliases", "sites", "site_id", updates=("alias",)),
    _List("site_links", "sites", "site_id", updates=("url", "label")),
    _List("site_tags", "sites", "site_id", other=("tags", "tag_id")),
    _List("tag_aliases", "tags", "tag_id", updates=("alias",)),
    _List("collection_tags", "collections", "collection_id", other=("tags", "tag_id")),
    _List("photo_set_tags", "photo_sets", "photo_set_id", other=("tags", "tag_id")),
    _List("loop_tags", "loops", "loop_id", other=("tags", "tag_id")),
    _List("asset_tags", _ASSET, "asset_id", other=("tags", "tag_id")),
    _List("asset_people", _ASSET, "asset_id", other=("people", "person_id")),
    _List("song_files", _ASSET, "asset_id", other=("songs", "song_id"), updates=("added_at",)),
    _List("asset_links", _ASSET, "asset_id", updates=("url", "label")),
)


_TRIGGER = (
    "CREATE TRIGGER IF NOT EXISTS {{NAME}} AFTER {{EVENT}} ON {{ON}}{{WHEN}} BEGIN {{BODY}} END"
)
_DROP_TRIGGER = "DROP TRIGGER IF EXISTS {{NAME}}"

_TOUCH = "UPDATE {{TABLE}} SET edited_at = unixepoch() WHERE id = {{ID}};"

_TOUCH_FILE = (
    "UPDATE asset_edits SET edited_at = unixepoch() WHERE asset_id = {{ID}};"
    " INSERT INTO asset_edits (asset_id, edited_at) SELECT {{ID}}, unixepoch()"
    " WHERE NOT EXISTS (SELECT 1 FROM asset_edits WHERE asset_id = {{ID}})"
    " AND EXISTS (SELECT 1 FROM assets WHERE id = {{ID}});"
)

_CHANGED = "OLD.{{COLUMN}} IS NOT NEW.{{COLUMN}}"
_POINTER_CHANGED = (
    "(OLD.{{COLUMN}} IS NOT NEW.{{COLUMN}} AND (NEW.{{COLUMN}} IS NOT NULL"
    " OR EXISTS (SELECT 1 FROM {{INTO}} WHERE id = OLD.{{COLUMN}})))"
)
_STILL_THERE = "EXISTS (SELECT 1 FROM {{TABLE}} WHERE id = OLD.{{COLUMN}})"


def _touch(owner: str, row: str) -> str:
    if owner == _ASSET:
        return splice(_TOUCH_FILE, ID=row)
    return splice(_TOUCH, TABLE=owner, ID=row)


def _any_of(terms: list[str]) -> str:
    return "(" + " OR ".join(terms) + ")"


def _record_trigger(record: _Record) -> tuple[str, str]:
    pointers = dict(record.pointers)
    plain = [
        splice(_POINTER_CHANGED, COLUMN=column, INTO=pointers[column])
        if column in pointers
        else splice(_CHANGED, COLUMN=column)
        for column in (*record.columns, *(c for c, _ in record.pointers if c not in record.columns))
    ]
    watched = [*record.columns, *(c for c, _ in record.pointers if c not in record.columns)]
    if record.covered:
        cover = [*_COVER, *(("cover_track_id",) if record.face else ())]
        cover_terms = [
            splice(_POINTER_CHANGED, COLUMN=column, INTO="assets")
            if column == "cover_asset_id"
            else splice(_CHANGED, COLUMN=column)
            for column in cover
        ]
        plain.append(
            "(OLD.cover_by_default IS NEW.cover_by_default AND " + _any_of(cover_terms) + ")"
        )
        watched.extend(cover)
    name = _PREFIX + record.table
    return name, splice(
        _TRIGGER,
        NAME=name,
        EVENT="UPDATE OF " + ", ".join(watched),
        ON=record.table,
        WHEN=" WHEN " + _any_of(plain),
        BODY=_touch(record.table, "NEW.id"),
    )


def _asset_record_trigger() -> tuple[str, str]:
    name = _PREFIX + "asset_record"
    return name, splice(
        _TRIGGER,
        NAME=name,
        EVENT="UPDATE OF " + ", ".join(ASSET_RECORD_COLUMNS),
        ON="assets",
        WHEN=" WHEN " + _any_of([splice(_CHANGED, COLUMN=c) for c in ASSET_RECORD_COLUMNS]),
        BODY=_touch(_ASSET, "NEW.id"),
    )


def _username_owner_trigger() -> tuple[str, str]:
    name = _PREFIX + "usernames_person"
    return name, splice(
        _TRIGGER,
        NAME=name,
        EVENT="UPDATE OF person_id",
        ON="usernames",
        WHEN=" WHEN OLD.person_id IS NOT NEW.person_id",
        BODY="UPDATE people SET edited_at = unixepoch() WHERE id IN (OLD.person_id, NEW.person_id);",
    )


def _list_triggers(one: _List) -> list[tuple[str, str]]:
    base = _PREFIX + one.table
    made: list[tuple[str, str]] = []
    made.append(
        (
            base + "_in",
            splice(
                _TRIGGER,
                NAME=base + "_in",
                EVENT="INSERT",
                ON=one.table,
                WHEN="",
                BODY=_touch(one.owner, "NEW." + one.key),
            ),
        )
    )
    guards = []
    if one.owner == _ASSET:
        guards.append(splice(_STILL_THERE, TABLE="assets", COLUMN=one.key))
    if one.other is not None:
        guards.append(splice(_STILL_THERE, TABLE=one.other[0], COLUMN=one.other[1]))
    made.append(
        (
            base + "_out",
            splice(
                _TRIGGER,
                NAME=base + "_out",
                EVENT="DELETE",
                ON=one.table,
                WHEN=(" WHEN " + " AND ".join(guards)) if guards else "",
                BODY=_touch(one.owner, "OLD." + one.key),
            ),
        )
    )
    if one.updates:
        made.append(
            (
                base + "_changed",
                splice(
                    _TRIGGER,
                    NAME=base + "_changed",
                    EVENT="UPDATE OF " + ", ".join(one.updates),
                    ON=one.table,
                    WHEN=" WHEN " + _any_of([splice(_CHANGED, COLUMN=c) for c in one.updates]),
                    BODY=_touch(one.owner, "NEW." + one.key),
                ),
            )
        )
    return made


def _every_trigger() -> dict[str, str]:
    built = [_record_trigger(record) for record in _RECORDS]
    built.append(_asset_record_trigger())
    built.append(_username_owner_trigger())
    for one in _LISTS:
        built.extend(_list_triggers(one))
    triggers = dict(built)
    if len(triggers) != len(built):  # pragma: no cover
        raise RuntimeError("two edit triggers share a name")
    return triggers


TRIGGERS: dict[str, str] = _every_trigger()

_ON: tuple[str, ...] = tuple(
    sorted(
        {record.table for record in _RECORDS}
        | {"assets", "asset_edits"}
        | {o.table for o in _LISTS}
    )
)

_TRIGGERS_PRESENT = "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE ?"


def _normal(ddl: str) -> str:
    # quirk: SQLite keeps the text of a CREATE without its IF NOT EXISTS
    return " ".join(ddl.replace("IF NOT EXISTS ", "").split())


async def keep_true(connection: Connection) -> None:
    for table in _ON:
        if not await table_exists(connection, table):
            return
    rows = await connection.execute_fetchall(_TRIGGERS_PRESENT, (_PREFIX + "%",))
    present = {str(row[0]): _normal(str(row[1])) for row in rows}
    wanted = {name: _normal(ddl) for name, ddl in TRIGGERS.items()}
    gone = sorted(name for name in present if name not in wanted)
    repaired = sorted(name for name in wanted if present.get(name) != wanted[name])
    if not gone and not repaired:
        return
    log.info("edited.triggers_written", written=len(repaired), dropped=len(gone))
    for name in (*gone, *repaired):
        await connection.execute(splice(_DROP_TRIGGER, NAME=name))
    for name in repaired:
        await connection.execute(TRIGGERS[name])


register_schema_invariant("catalog_edited_at", keep_true)


_RECORD_VERBS = "('edited','renamed','linked','unlinked','removed','merged','enriched','named')"

_KINDS: tuple[tuple[str, str], ...] = (
    ("people", "person"),
    ("sites", "site"),
    ("tags", "tag"),
    ("collections", "collection"),
    ("photo_sets", "photo_set"),
    ("songs", "song"),
    ("usernames", "username"),
)

_FROM_THE_LEDGER = (
    "UPDATE {{TABLE}} SET edited_at = e.at FROM ("
    " SELECT s.subject_id AS id, MAX(d.decided_at) AS at"
    " FROM workbench_decision_subjects s JOIN workbench_decisions d ON d.id = s.decision_id"
    " WHERE s.kind = '{{KIND}}' AND d.verb IN {{VERBS}} GROUP BY s.subject_id) e"
    " WHERE e.id = {{TABLE}}.id AND {{TABLE}}.edited_at IS NULL"
)

_FILES_FROM_THE_LEDGER = (
    "INSERT INTO asset_edits (asset_id, edited_at)"
    " SELECT s.subject_id, MAX(d.decided_at)"
    " FROM workbench_decision_subjects s JOIN workbench_decisions d ON d.id = s.decision_id"
    " JOIN assets a ON a.id = s.subject_id"
    " WHERE s.kind = 'asset' AND (d.verb = 'edited'"
    " OR (d.verb IN ('linked','unlinked') AND d.object_kind IN ('person','tag','song')))"
    " AND NOT EXISTS (SELECT 1 FROM asset_edits x WHERE x.asset_id = s.subject_id)"
    " GROUP BY s.subject_id"
)


async def backfill(connection: Connection) -> dict[str, int]:
    filled: dict[str, int] = dict.fromkeys([table for table, _ in _KINDS] + ["assets"], 0)
    ledger = await table_exists(connection, "workbench_decisions") and await table_exists(
        connection, "workbench_decision_subjects"
    )
    if ledger:
        for table, kind in _KINDS:
            cursor = await connection.execute(
                splice(_FROM_THE_LEDGER, TABLE=table, KIND=kind, VERBS=_RECORD_VERBS)
            )
            filled[table] = max(cursor.rowcount, 0)
        cursor = await connection.execute(_FILES_FROM_THE_LEDGER)
        filled["assets"] = max(cursor.rowcount, 0)
    log.info("edited.backfilled", **filled)
    return filled
