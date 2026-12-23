# SPDX-License-Identifier: AGPL-3.0-or-later
"""The counts a column of the Filter panel reads where few files carry a value: every column over
the files carrying any person or any username (`visibility_by_thing.CARRYING`), so the column under
No people or No Sites is the stored one less a range of rows; tags and collections per kind of file;
each file's audio codec, release year and running time; and Photo Sets by name.

Filled after start-up like the other sets (`visibility_by_media`).
"""

from __future__ import annotations

from sift.kernel.access import visibility_by_thing
from sift.kernel.access.filter_parts import guest_shelf


def duration_band(ms: str) -> str:
    """The `duration` column's band of a file: half-open, each naming exactly its range."""
    return (
        f"CASE WHEN {ms} IS NULL THEN NULL"
        f" WHEN {ms} < 60000 THEN '0s..<1m'"
        f" WHEN {ms} < 180000 THEN '1m..<3m'"
        f" WHEN {ms} < 300000 THEN '3m..<5m'"
        f" WHEN {ms} < 900000 THEN '5m..<15m'"
        f" WHEN {ms} < 1800000 THEN '15m..<30m'"
        f" WHEN {ms} < 3600000 THEN '30m..<60m'"
        " ELSE '60m+' END"
    )


def release_year(date: str) -> str:
    """The `released` column's year of a file."""
    return f"substr({date}, 1, 4)"


_PER_KIND = {
    "media_tag": (
        "(SELECT lt.asset_id, la.media_type || '/' || lt.tag_id AS media_tag"
        " FROM asset_tags lt JOIN assets la ON la.id = lt.asset_id<<KEPT>>)",
        "lt.asset_id",
    ),
    "media_has_tags": (
        "(SELECT lt.asset_id, la.media_type AS media_has_tags"
        " FROM asset_tags lt JOIN assets la ON la.id = lt.asset_id<<KEPT>>)",
        "lt.asset_id",
    ),
    "media_collection": (
        "(SELECT lc.asset_id, la.media_type || '/' || lc.collection_id AS media_collection"
        " FROM collection_items lc JOIN assets la ON la.id = lc.asset_id<<KEPT>>)",
        "lc.asset_id",
    ),
    # A guest's own collection is counted by nobody (`visibility_panel`).
    "media_has_collections": (
        "(SELECT lc.asset_id, la.media_type AS media_has_collections"  # noqa: S608
        " FROM collection_items lc JOIN assets la ON la.id = lc.asset_id<<KEPT>>"
        " WHERE NOT " + guest_shelf("lc.collection_id") + ")",
        "lc.asset_id",
    ),
}

_ROW_VALUES = {
    "acodec": (
        "(SELECT lw.id AS asset_id, LOWER(lw.acodec) AS acodec FROM assets lw<<KEPT>>"
        " WHERE lw.acodec <> '')",
        "lw.id",
    ),
    "released": (
        "(SELECT lr.id AS asset_id, "  # noqa: S608
        + release_year("lr.release_date")
        + " AS released FROM assets lr<<KEPT>> WHERE lr.release_date <> '')",
        "lr.id",
    ),
    "duration": (
        "(SELECT ld.id AS asset_id, "  # noqa: S608
        + duration_band("ld.duration_ms")
        + " AS duration FROM assets ld<<KEPT>> WHERE ld.duration_ms IS NOT NULL)",
        "ld.id",
    ),
}

#: The fifth set: no rename moves a value of it.
SOURCES: dict[str, tuple[str, str]] = {
    **{kind: visibility_by_thing.SOURCES[kind] for kind in visibility_by_thing.CARRYING_KINDS},
    **_PER_KIND,
    **_ROW_VALUES,
}

#: The folder column by name over the same files, which a folder renamed makes stale.
PLACE_SOURCES: dict[str, tuple[str, str]] = {
    kind: visibility_by_thing.SOURCES[kind] for kind in visibility_by_thing.CARRYING_PLACE_KINDS
}

#: A file once under each name of a Photo Set it is in, which a Photo Set renamed makes stale.
SET_NAME = "photo_set_name"
SET_NAME_SOURCES: dict[str, tuple[str, str]] = {
    SET_NAME: (
        "(SELECT ln.asset_id, lp.name AS photo_set_name FROM photo_set_items ln"
        " JOIN photo_sets lp ON lp.id = ln.photo_set_id<<KEPT>> WHERE lp.name <> '')",
        "ln.asset_id",
    )
}

#: The kinds here counted per file, not per row.
ONCE_A_FILE = frozenset({"media_has_tags", "media_has_collections", SET_NAME})

_TAG_KEYS = (("asset_id", "tag_id"),)
_COLLECTION_KEYS = (("collection_id", "asset_id"),)
_FILE_KEYS = (("id",), ("identity",))
#: As `visibility_by_media` keeps its own: the table, the columns an update moves it by, its keys.
KEPT_ON: dict[str, tuple[str, str, tuple[tuple[str, ...], ...]]] = {
    "media_tag": ("asset_tags", "UPDATE", _TAG_KEYS),
    "media_has_tags": ("asset_tags", "UPDATE", _TAG_KEYS),
    "media_collection": ("collection_items", "UPDATE", _COLLECTION_KEYS),
    "media_has_collections": ("collection_items", "UPDATE", _COLLECTION_KEYS),
    "acodec": ("assets", "UPDATE OF acodec", _FILE_KEYS),
    "released": ("assets", "UPDATE OF release_date", _FILE_KEYS),
    "duration": ("assets", "UPDATE OF duration_ms", _FILE_KEYS),
    SET_NAME: ("photo_set_items", "UPDATE", (("photo_set_id", "asset_id"),)),
}

#: Every kind of the three sets, read in a step of its own (`visibility_settled.split_kinds`).
KINDS = frozenset({*SOURCES, *PLACE_SOURCES, *SET_NAME_SOURCES})
