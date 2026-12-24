# SPDX-License-Identifier: AGPL-3.0-or-later
"""The counts a column of the Filter panel reads where few files carry a value: every column over
the files carrying any person or any username (`visibility_by_thing.CARRYING`), so the column under
No people or No Sites is the stored one less a range of rows; tags and collections per kind of file;
each file's audio codec, release year and running time; Photo Sets by name; and how each file came to
be enriched.

Filled after start-up like the other sets (`visibility_by_media`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sift.kernel.access import visibility_by_thing
from sift.kernel.access.filter_parts import guest_shelf
from sift.kernel.access.visibility_tables import Watched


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


@dataclass(frozen=True)
class NamedBy:
    """The table and column a way's words are read from, and which rows of the way's own table
    use the row `<<ROW>>` of it: a word changed or gone with files under it makes the set stale."""

    table: str
    column: str
    used: str


@dataclass(frozen=True)
class EnrichedWay:
    """One way a file is enriched: the words it gives the file `en.id`, as a SELECT of `via`, and
    the table saying so."""

    words: str
    on: Watched
    named_by: NamedBy | None = field(default=None)


ENRICHED = "enriched"
_FILED_KEYS = (("asset_id", "username_id"),)
#: Every way there is, by its table: the kernel's own, and what the slices have registered.
WAYS: dict[str, EnrichedWay] = {
    way.on.table: way
    for way in (
        EnrichedWay(
            "SELECT 'folder' AS via WHERE EXISTS (SELECT 1 FROM asset_people ep"
            " WHERE ep.asset_id = en.id AND +ep.source = 'folder')",
            Watched("asset_people", keys=(("asset_id", "person_id"),)),
        ),
        EnrichedWay(
            "SELECT eu.source AS via FROM asset_usernames eu WHERE eu.asset_id = en.id"
            " AND +eu.source IN ('folder', 'filename', 'watermark', 'metadata')",
            Watched("asset_usernames", keys=_FILED_KEYS),
        ),
        EnrichedWay(
            "SELECT 'acoustid' AS via WHERE EXISTS (SELECT 1 FROM song_files es"
            " WHERE es.asset_id = en.id AND +es.source = 'acoustid')",
            Watched("song_files", keys=(("asset_id",),)),
        ),
    )
}

#: The slices' tables a file's ways are read off: one in the library that no slice has declared
#: would be uncounted, so the start refuses it (`visibility.keep_true`).
SLICE_TABLES = ("asset_stash_box_matches", "face_tracks")


def enriched_source() -> tuple[str, str]:
    """A file once under each word a way gives it, and under `none` where none gives any. Each
    way is asked of the one file, so a write reads its own files' rows and no other's."""
    words = " UNION ALL ".join(WAYS[table].words for table in sorted(WAYS))
    return (
        "(SELECT en.id AS asset_id, ew.value AS enriched FROM assets en<<KEPT>>"  # noqa: S608
        " CROSS JOIN json_each((SELECT CASE WHEN COUNT(*) THEN json_group_array(DISTINCT via)"
        " ELSE '[\"none\"]' END FROM (" + words + "))) ew)",
        "en.id",
    )


#: Held as it is now by `visibility_by_media.enriched_now`.
ENRICHED_SOURCES: dict[str, tuple[str, str]] = {ENRICHED: enriched_source()}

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
    # Its first way; the rest are watched beside it (`Counted.also`).
    ENRICHED: ("asset_people", "UPDATE", (("asset_id", "person_id"),)),
}

#: Every kind of the four sets, read in a step of its own (`visibility_settled.split_kinds`).
KINDS = frozenset({*SOURCES, *PLACE_SOURCES, *SET_NAME_SOURCES, ENRICHED})
