# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from sift.kernel.access.constraints import (
    AGE_YEARS,
    FILE_MADE_BY,
    HEIGHT_BAND,
    IN_A_NETWORK,
    KEPT_LOCAL_HERE,
    PERSON_COLUMNS,
    only_shown,
)
from sift.kernel.access.filter_parts import ASKED_BANDS, foreign_owner, guest_owner
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.loop_reach import loop_shown
from sift.kernel.access.merging import not_going
from sift.kernel.access.photo_sets_deleting import not_being_deleted
from sift.kernel.access.shared_files import SHARING_OF_FILES, SHARING_WORD
from sift.kernel.access.sites import SITE_CONCEALED, SITE_REACH
from sift.kernel.access.visibility_by_link import SET_NAME, duration_band, release_year
from sift.kernel.access.visibility_by_media import (
    COLUMN_WHOLE_NOW,
    ENRICHED_WHOLE_NOW,
    FILE_WHOLE_NOW,
    LINK_WHOLE_NOW,
    MEASURE_WHOLE_NOW,
    nationality,
    orientation,
    resolution_band,
    size_band,
)
from sift.kernel.access.visibility_by_thing import THING_TERMS, kept, kind_of
from sift.kernel.access.visibility_by_viewed import HELD_FROM, HELD_WHERE
from sift.kernel.content.identity import VerdictProduct
from sift.kernel.content.user_state import RESUMING
from sift.kernel.db import point_read
from sift.kernel.sql_splice import splice

if TYPE_CHECKING:
    from sift.kernel.access.repository.views import Folder
    from sift.kernel.access.viewer import Viewer

FOLDER_TREE_START = (
    "\n  FROM in_scope fxs"
    "\n  CROSS JOIN asset_locations fxl ON fxl.folder_id = fxs.folder_id"
    " AND fxs.grp >= :folder_groups_from"
    "\n  CROSS JOIN assets a ON a.id = fxl.asset_id"
)
FOLDER_TREE_VALUE = "fxs.grp"
FOLDER_TREE_JOINS = (
    "\n  JOIN asset_locations fxl ON fxl.asset_id = a.id"
    "\n  JOIN in_scope fxs ON fxs.folder_id = fxl.folder_id AND fxs.grp >= :folder_groups_from"
)


def folders_named(folders: Iterable[Folder], text: str, viewer: Viewer) -> dict[str, list[str]]:
    needle = text.strip().casefold()
    spelled: dict[str, str] = {}
    named: dict[str, list[str]] = {}
    for folder in folders:
        if folder.concealed and not viewer.show_hidden:
            continue
        folded = folder.name.casefold()
        if needle in folded:
            name = spelled.setdefault(folded, folder.name)
            named.setdefault(name, []).append(folder.id)
    return named


ADMIN_FACETS = frozenset({"sharing"})


FACETS: dict[str, tuple[str, str]] = {
    "tags": (
        "\n  JOIN asset_tags fxa ON fxa.asset_id = a.id"
        "\n  JOIN tags fx ON fx.id = fxa.tag_id"
        "\n  LEFT JOIN tag_user_state fxh ON fxh.tag_id = fx.id AND fxh.user_id = :viewer",
        "fx.name",
    ),
    "people": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fx ON fx.id = fxa.person_id"
        "\n  LEFT JOIN person_user_state fxh ON fxh.person_id = fx.id AND fxh.user_id = :viewer",
        "fx.id",
    ),
    "sites": (
        "\n  CROSS JOIN asset_usernames fxa ON fxa.asset_id = a.id"
        "\n  JOIN usernames fxc ON fxc.id = fxa.username_id"
        "\n  JOIN sites fx ON fx.id = fxc.site_id",
        "fx.name",
    ),
    "collections": (
        "\n  JOIN collection_items fxa ON fxa.asset_id = a.id"
        "\n  JOIN collections fx ON fx.id = fxa.collection_id"
        "\n  LEFT JOIN collection_user_state fxh ON fxh.collection_id = fx.id"
        " AND fxh.user_id = :viewer",
        "fx.name",
    ),
    "photo_sets": (
        "\n  JOIN photo_set_items fxa ON fxa.asset_id = a.id"
        "\n  JOIN photo_sets fx ON fx.id = fxa.photo_set_id"
        "\n  LEFT JOIN photo_set_user_state fxh ON fxh.photo_set_id = fx.id"
        " AND fxh.user_id = :viewer",
        "fx.name",
    ),
    "songs": (
        "\n  JOIN song_files fxa ON fxa.asset_id = a.id\n  JOIN songs fx ON fx.id = fxa.song_id"
        "\n  LEFT JOIN song_user_state fxh ON fxh.song_id = fx.id AND fxh.user_id = :viewer",
        "fx.name",
    ),
    "in": (
        "\n  JOIN asset_locations fxl ON fxl.asset_id = a.id"
        "\n  JOIN folder_ancestry fxn ON fxn.folder_id = fxl.folder_id"
        "\n  JOIN folders fx ON fx.id = fxn.ancestor_id"
        "\n  LEFT JOIN folder_user_state fxh ON fxh.folder_id = fx.id AND fxh.user_id = :viewer",
        "fx.name",
    ),
    "media": ("", "a.media_type"),
    "filetype": ("", "LOWER(a.container)"),
    "vcodec": ("", "LOWER(a.vcodec)"),
    "acodec": ("", "LOWER(a.acodec)"),
    "music": ("", "CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.music END"),
    "sharing": (
        "\n  LEFT JOIN (" + SHARING_OF_FILES + ") fx ON fx.asset_id = a.id",
        SHARING_WORD,
    ),
    "o_count": (
        "\n  LEFT JOIN asset_user_state fxo ON fxo.asset_id = a.id AND fxo.user_id = :viewer",
        "CAST(COALESCE(fxo.o_count, 0) AS TEXT)",
    ),
    "rating": (
        "\n  LEFT JOIN asset_user_state fxr ON fxr.asset_id = a.id AND fxr.user_id = :viewer",
        "COALESCE(CAST(fxr.rating AS TEXT), 'none')",
    ),
    "viewed": (
        "\n  LEFT JOIN asset_user_state fxv ON fxv.asset_id = a.id AND fxv.user_id = :viewer",
        "CASE WHEN "
        + RESUMING.format(
            duration="a.duration_ms", position="fxv.resume_ms", minimum=":resume_min_ms"
        )
        + " THEN 'continue'"
        " WHEN fxv.last_viewed_at IS NOT NULL THEN 'done' ELSE 'none' END",
    ),
    "resolution": ("", resolution_band("a.width", "a.height")),
    "duration": (
        "",
        duration_band("a.duration_ms"),
    ),
    "size": ("", size_band("a.size_bytes")),
    "orientation": ("", orientation("a.width", "a.height")),
    "enriched": (
        "\n  LEFT JOIN ("
        "SELECT sb.asset_id, b.slug AS via FROM asset_stash_box_matches sb"
        " JOIN stash_boxes b ON b.id = sb.box_id"
        " WHERE sb.state = 'applied' AND b.slug IS NOT NULL"
        " UNION SELECT ft.asset_id, 'faces' FROM face_tracks ft"
        " WHERE ft.person_id IS NOT NULL AND ft.attribution IN ('matched', 'confirmed')"
        " UNION SELECT ep2.asset_id, 'folder' FROM asset_people ep2 WHERE ep2.source = 'folder'"
        " UNION SELECT ea.asset_id, 'folder' FROM asset_usernames ea WHERE ea.source = 'folder'"
        " UNION SELECT ea2.asset_id, 'filename' FROM asset_usernames ea2"
        " WHERE ea2.source = 'filename'"
        " UNION SELECT ea3.asset_id, 'watermark' FROM asset_usernames ea3"
        " WHERE ea3.source = 'watermark'"
        " UNION SELECT ea4.asset_id, 'metadata' FROM asset_usernames ea4"
        " WHERE ea4.source = 'metadata'"
        " UNION SELECT es.asset_id, 'acoustid' FROM song_files es WHERE es.source = 'acoustid'"
        ") fx ON fx.asset_id = a.id",
        "COALESCE(fx.via, 'none')",
    ),
    "created": ("", FILE_MADE_BY),
    "fav": (
        "\n  LEFT JOIN asset_user_state fxf ON fxf.asset_id = a.id AND fxf.user_id = :viewer",
        "CASE WHEN COALESCE(fxf.favorite, 0) = 1 THEN 'yes' ELSE 'no' END",
    ),
    "loops": (
        "",
        splice(
            "CASE WHEN EXISTS (SELECT 1 FROM loops fxl WHERE fxl.asset_id = a.id"
            " AND {{SHOWN}}) THEN 'any' ELSE 'none' END",
            SHOWN=loop_shown("fxl"),
        ),
    ),
    "left_out": (
        "\n  JOIN file_verdicts fx ON fx.asset_id = a.id AND fx.transient = 0"
        " AND fx.product NOT IN ('"
        + VerdictProduct.PROBE
        + "', '"
        + VerdictProduct.IDENTITY
        + "')",
        "fx.product",
    ),
    "enrichment": (
        "\n  LEFT JOIN (SELECT asset_id, MAX(scanned_at) AS at FROM stash_box_scans"
        " GROUP BY asset_id) fx ON fx.asset_id = a.id",
        "CASE WHEN " + KEPT_LOCAL_HERE + " THEN 'local'"
        " WHEN fx.at IS NULL THEN 'never'" + ASKED_BANDS.format(at="fx.at"),
    ),
    "released": ("", release_year("a.release_date")),
    # quirk: SQLite plans a whole statement from one small joined table, and only UNION ends a recursion on a loop
    "network": (
        "\n  JOIN asset_usernames fxa ON fxa.asset_id = a.id"
        "\n  JOIN usernames fxc ON fxc.id = fxa.username_id"
        "\n  JOIN (WITH RECURSIVE network_root(id, root_id, root_name) AS ("
        "SELECT id, id, name FROM sites WHERE parent_id IS NULL"
        " AND EXISTS (SELECT 1 FROM sites fxk WHERE fxk.parent_id = sites.id)"
        " UNION SELECT p.id, r.root_id, r.root_name FROM sites p"
        " JOIN network_root r ON p.parent_id = r.id)"
        " SELECT id, root_id, root_name FROM network_root) fx ON fx.id = fxc.site_id"
        "\n  LEFT JOIN site_user_state fxh ON fxh.site_id = fx.root_id"
        " AND fxh.user_id = :viewer",
        "fx.root_id",
    ),
    "gender": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        "UPPER(fxp.gender)",
    ),
    "hair": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        "UPPER(fxp.hair_color)",
    ),
    "eyes": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        "UPPER(fxp.eye_color)",
    ),
    "ethnicity": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        "UPPER(fxp.ethnicity)",
    ),
    "nationality": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        nationality("fxp"),
    ),
    "breasts": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        "UPPER(fxp.breast_type)",
    ),
    "height": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        HEIGHT_BAND.format(col="fxp.height_cm"),
    ),
    "age": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        AGE_YEARS.format(col="fxp.birth_date"),
    ),
    "career": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        "CAST(fxp.career_start_year AS TEXT)",
    ),
    "usernames": (
        "\n  CROSS JOIN asset_usernames fxa ON fxa.asset_id = a.id"
        "\n  JOIN usernames fx ON fx.id = fxa.username_id",
        "fx.name COLLATE NOCASE",
    ),
    "artists": (
        "\n  JOIN song_files fxs ON fxs.asset_id = a.id"
        "\n  JOIN song_artists fxsa ON fxsa.song_id = fxs.song_id"
        "\n  JOIN artists fx ON fx.id = fxsa.artist_id"
        "\n  LEFT JOIN song_user_state fxh ON fxh.song_id = fxs.song_id AND fxh.user_id = :viewer",
        "fx.name",
    ),
    "pmv": (
        "",
        "CASE WHEN a.id IN (SELECT fxa.asset_id FROM people fxp JOIN asset_people fxa"
        " ON fxa.person_id = fxp.id WHERE fxp.pmv_creator = 1) THEN 'yes' ELSE 'no' END",
    ),
}

_PRESENCE_LINKS: dict[str, tuple[str, str]] = {
    "tags": ("asset_tags", ""),
    "people": ("asset_people", ""),
    "sites": ("asset_usernames", "\n  JOIN usernames fxc ON fxc.id = fxa.username_id"),
    "collections": (
        "collection_items",
        "\n  JOIN collections fxo ON fxo.id = fxa.collection_id AND NOT "
        + guest_owner("fxo.owner_id"),
    ),
    "photo_sets": ("photo_set_items", ""),
    "songs": ("song_files", ""),
}

FACET_PRESENCE: dict[str, tuple[str, str]] = {
    name: (
        "\n  JOIN " + table + " fxa ON fxa.asset_id = a.id" + more,
        "\n   AND " + only_shown(name),
    )
    for name, (table, more) in _PRESENCE_LINKS.items()
}

FACET_HAS: dict[str, str] = {
    name: "\n   AND EXISTS (SELECT 1 FROM "  # noqa: S608
    + table
    + " fxa"
    + more
    + " WHERE fxa.asset_id = a.id)"
    for name, (table, more) in _PRESENCE_LINKS.items()
}

PRESENCE_WORDS = frozenset({"any", "none"})

FACETS_RENAMED: dict[str, str] = {
    "folder": "in",
    "file_type": "filetype",
    "video_codec": "vcodec",
    "audio_codec": "acodec",
}

FACET_LABELS: dict[str, str] = {"network": "fx.root_name", "people": "fx.name"}

_NAMED_FACETS = frozenset(
    {"tags", "people", "sites", "collections", "photo_sets", "songs", "in", "network", "artists"}
)

_CONCEALED_VALUE = "\n   AND (:reveal_named = 1 OR COALESCE(fxh.hidden, 0) = 0)"

_CONCEALED_SITE = "\n   AND (:reveal_named = 1 OR NOT " + SITE_CONCEALED.format(site="fx.id") + ")"

_FOREIGN_SHELF = "\n   AND NOT " + foreign_owner("fx.owner_id")

LINKED_ROWS = {
    **{
        word: "SELECT COUNT(*) AS n FROM (SELECT 1 FROM people p"  # noqa: S608
        f" CROSS JOIN asset_people ap ON ap.person_id = p.id WHERE p.{column} IS NOT NULL"
        " LIMIT :most)"
        for word, column in PERSON_COLUMNS.items()
    },
    "usernames": "SELECT COUNT(*) AS n FROM (SELECT 1 FROM asset_usernames LIMIT :most)",
    "artists": "SELECT COUNT(*) AS n FROM (SELECT 1 FROM song_files s"
    " WHERE s.song_id IN (SELECT song_id FROM song_artists) LIMIT :most)",
    "duration": "SELECT COUNT(*) AS n FROM (SELECT 1 FROM assets"
    " WHERE duration_ms IS NOT NULL LIMIT :most)",
    "left_out": "SELECT COUNT(*) AS n FROM (SELECT 1 FROM file_verdicts"
    " WHERE transient = 0 LIMIT :most)",
    "network": "SELECT COUNT(*) AS n FROM (SELECT 1" + IN_A_NETWORK + " LIMIT :most)",  # noqa: S608
}

_CONCEALED_USERNAME = (
    "\n   AND (:reveal_named = 1 OR NOT " + SITE_CONCEALED.format(site="fx.site_id") + ")"
)

FOLDERS_SHOWN = "folders_shown"
_SHOWN_FOLDER = "\n   AND +fx.id IN (SELECT value FROM json_each(:folders_shown))"

_CONCEALED_BY_FACET: dict[str, str] = {
    name: (_CONCEALED_SITE if name == "sites" else _CONCEALED_VALUE) for name in _NAMED_FACETS
} | {
    "collections": _CONCEALED_VALUE + _FOREIGN_SHELF,
    "photo_sets": _CONCEALED_VALUE + "\n   AND " + not_being_deleted("fx.id"),
    "usernames": _CONCEALED_USERNAME,
    "in": _CONCEALED_VALUE + _SHOWN_FOLDER,
}


_NOT_GOING: dict[str, str] = {
    "people": not_going("'person'", "fx.id"),
    "sites": not_going("'site'", "fx.id"),
    "network": not_going("'site'", "fx.root_id"),
    "songs": not_going("'song'", "fx.id"),
    "usernames": not_going("'username'", "fx.id"),
}


def concealed_value(facet: str) -> str:
    going = _NOT_GOING.get(facet)
    return _CONCEALED_BY_FACET.get(facet, "") + (f"\n   AND {going}" if going else "")


_SHOWN = (
    "CASE WHEN :hidden_only = 1 THEN CASE WHEN :reveal = 1 THEN c.concealed ELSE 0 END"
    " ELSE c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END END"
)

_STORED_NAMED: dict[str, tuple[str, str, str, str, str]] = {
    "tags": ("tag", "tags", "tag_user_state", "tag_id", "asset_tags"),
    "collections": (
        "collection",
        "collections",
        "collection_user_state",
        "collection_id",
        "collection_items",
    ),
    "photo_sets": (
        "photo_set",
        "photo_sets",
        "photo_set_user_state",
        "photo_set_id",
        "photo_set_items",
    ),
    "songs": ("song", "songs", "song_user_state", "song_id", "song_files"),
    "usernames": ("username", "usernames", "", "username_id", "asset_usernames"),
}

_OF_ONE_KIND = kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'<<KIND>>'")

_NAMED_COLUMN = splice(
    """
WITH named(facet_value, object_id, files) AS (
  SELECT <<NAME>>, c.object_id, <<SHOWN>>
    FROM {{KEPT}} c
    JOIN <<TABLE>> fx ON fx.id = c.object_id<<HIDING>>
   WHERE c.user_id = :viewer AND c.kind = '<<KIND>>'<<CONCEALED>>
),
counted(facet_value, object_id, files) AS (
  SELECT facet_value, object_id, files FROM named
   WHERE files > 0 AND facet_value IS NOT NULL AND facet_value <> ''
),
shared(facet_value) AS (
  SELECT facet_value FROM counted GROUP BY facet_value HAVING COUNT(*) > 1
)
SELECT facet_value, files FROM counted
 WHERE facet_value NOT IN (SELECT facet_value FROM shared)
UNION ALL
SELECT s.facet_value, COUNT(DISTINCT m.asset_id)
  FROM shared h CROSS JOIN counted s ON s.facet_value = h.facet_value
  CROSS JOIN <<MEMBERS>> m ON m.<<KEY>> = s.object_id
  CROSS JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = m.asset_id
 WHERE (:reveal = 1 OR v.concealed = 0) AND (:hidden_only = 0 OR v.concealed = 1)
 GROUP BY s.facet_value
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
""",
    KEPT=_OF_ONE_KIND,
)

_PEOPLE_COLUMN = splice(
    """
SELECT c.object_id AS facet_value, <<SHOWN>> AS files, fx.name AS facet_label
  FROM {{KEPT}} c
  JOIN people fx ON fx.id = c.object_id
  LEFT JOIN person_user_state fxh ON fxh.person_id = fx.id AND fxh.user_id = :viewer
 WHERE c.user_id = :viewer AND c.kind = 'person'<<CONCEALED>> AND <<SHOWN>> > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'person'"),
)

_KEYED_COLUMN = splice(
    """
SELECT c.object_id AS facet_value, <<SHOWN>> AS files
  FROM {{KEPT}} c
 WHERE c.user_id = :viewer AND c.kind = '<<KIND>>' AND c.object_id <> '' AND <<SHOWN>> > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
""",
    KEPT=_OF_ONE_KIND,
)

_SITES_COLUMN = splice(
    """
SELECT fx.name AS facet_value, <<SHOWN>> AS files
  FROM {{KEPT}} c
  JOIN sites fx ON fx.id = c.object_id
 WHERE c.user_id = :viewer AND c.kind = '<<KIND>>' AND fx.name <> ''<<CONCEALED>>
   AND <<SHOWN>> > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
""",
    KEPT=_OF_ONE_KIND,
)

_PRESENCE = splice(
    """
SELECT <<SHOWN>> AS files
  FROM {{KEPT}} c
 WHERE c.user_id = :viewer AND c.kind = :presence AND c.object_id = 'any'
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind=":presence", object_id="'any'"),
)


_PEOPLE_BY_KIND = """<<BY_KIND>>
SELECT s.value AS facet_value, s.files AS files, fx.name AS facet_label
  FROM summed s
  JOIN people fx ON fx.id = s.value
  LEFT JOIN person_user_state fxh ON fxh.person_id = fx.id AND fxh.user_id = :viewer
 WHERE s.files > 0<<CONCEALED>>
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
"""

_KEYED_BY_KIND = """<<BY_KIND>>
SELECT s.value AS facet_value, s.files AS files
  FROM summed s
 WHERE s.value <> '' AND s.files > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
"""

_SITES_BY_KIND = """<<BY_KIND>>
SELECT fx.name AS facet_value, s.files AS files
  FROM summed s
  JOIN sites fx ON fx.id = s.value
 WHERE s.files > 0 AND fx.name <> ''<<CONCEALED>>
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
"""


def _column(template: str, **parts: str) -> str:
    for name, value in parts.items():
        template = template.replace("<<" + name + ">>", value)
    return template


STORED_PRESENCE = point_read("access.facet_presence", _column(_PRESENCE, SHOWN=_SHOWN))


def name_holds(name: str) -> str:
    return "\n   AND instr(LOWER(" + name + "), LOWER(:match)) > 0"


SEARCHED_NAMES: dict[str, tuple[str, str]] = {
    "tags": (
        "fx.name",
        "tags fxn CROSS JOIN asset_tags fxm ON fxm.tag_id = fxn.id",
    ),
    "people": (
        "fx.name",
        "people fxn CROSS JOIN asset_people fxm ON fxm.person_id = fxn.id",
    ),
    "sites": (
        "fx.name",
        "sites fxn CROSS JOIN usernames fxu ON fxu.site_id = fxn.id"
        " CROSS JOIN asset_usernames fxm ON fxm.username_id = fxu.id",
    ),
    "collections": (
        "fx.name",
        "collections fxn CROSS JOIN collection_items fxm ON fxm.collection_id = fxn.id",
    ),
    "photo_sets": (
        "fx.name",
        "photo_sets fxn CROSS JOIN photo_set_items fxm ON fxm.photo_set_id = fxn.id",
    ),
    "songs": (
        "fx.name",
        "songs fxn CROSS JOIN song_files fxm ON fxm.song_id = fxn.id",
    ),
    "usernames": (
        "fx.name",
        "usernames fxn CROSS JOIN asset_usernames fxm ON fxm.username_id = fxn.id",
    ),
    "artists": (
        "fx.name",
        "artists fxn CROSS JOIN song_artists fxj ON fxj.artist_id = fxn.id"
        " CROSS JOIN song_files fxm ON fxm.song_id = fxj.song_id",
    ),
    "network": (
        "fx.root_name",
        "(WITH RECURSIVE fxr(id, name) AS ("
        "SELECT id, name FROM sites WHERE parent_id IS NULL"
        " AND EXISTS (SELECT 1 FROM sites fxj WHERE fxj.parent_id = sites.id)"
        " UNION SELECT p.id, r.name FROM sites p JOIN fxr r ON p.parent_id = r.id)"
        " SELECT id, name FROM fxr) fxn CROSS JOIN usernames fxu ON fxu.site_id = fxn.id"
        " CROSS JOIN asset_usernames fxm ON fxm.username_id = fxu.id",
    ),
}


CODED_FACETS = frozenset({"nationality"})


def searched_files(facet: str) -> str:
    return (
        "\n   AND a.id IN (SELECT fxm.asset_id FROM "  # noqa: S608
        + SEARCHED_NAMES[facet][1]
        + " WHERE instr(LOWER(fxn.name), LOWER(:match)) > 0)"
    )


def _stored(facet: str, also: str = "") -> str:
    if facet in _STORED_NAMED:
        kind, table, hiding, key, members = _STORED_NAMED[facet]
        return _column(
            _NAMED_COLUMN,
            NAME=FACETS[facet][1],
            SHOWN=_SHOWN,
            KIND=kind,
            TABLE=table,
            HIDING=(
                f"\n    LEFT JOIN {hiding} fxh ON fxh.{key} = fx.id AND fxh.user_id = :viewer"
                if hiding
                else ""
            ),
            KEY=key,
            MEMBERS=members,
            CONCEALED=concealed_value(facet) + also,
        )
    if facet == "people":
        return _column(_PEOPLE_COLUMN, SHOWN=_SHOWN, CONCEALED=concealed_value("people") + also)
    return _column(
        _SITES_COLUMN, SHOWN=_SHOWN, KIND="filed_site", CONCEALED=concealed_value(facet) + also
    )


STORED_COLUMNS: dict[str, str] = {facet: _stored(facet) for facet in _STORED_NAMED} | {
    "people": _stored("people"),
    "media": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="media"),
    "in": _column(
        _KEYED_COLUMN.replace(
            _OF_ONE_KIND, kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'place'")
        ),
        SHOWN=_SHOWN,
        KIND="place",
    ),
    "filetype": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="filetype"),
    "sites": _stored("sites"),
    "vcodec": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="vcodec"),
    "resolution": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="resolution"),
    "size": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="size"),
    "orientation": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="orientation"),
    "nationality": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="nationality"),
    **{
        facet: _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND=facet)
        for facet in ("acodec", "released", "duration", "enriched")
    },
}

PHOTO_SETS_BY_NAME = _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND=SET_NAME)

STORED_MATCHED: dict[str, str] = {
    facet: _stored(facet, name_holds("fx.name"))
    for facet in SEARCHED_NAMES
    if facet in STORED_COLUMNS
}

FILLED_LATER: dict[str, str] = {
    "filetype": FILE_WHOLE_NOW,
    "sites": FILE_WHOLE_NOW,
    "vcodec": MEASURE_WHOLE_NOW,
    "resolution": MEASURE_WHOLE_NOW,
    "size": MEASURE_WHOLE_NOW,
    "orientation": COLUMN_WHOLE_NOW,
    "nationality": COLUMN_WHOLE_NOW,
    "acodec": LINK_WHOLE_NOW,
    "released": LINK_WHOLE_NOW,
    "duration": LINK_WHOLE_NOW,
    "enriched": ENRICHED_WHOLE_NOW,
}

KEPT_FILLED_LATER: dict[str, str] = {"in": COLUMN_WHOLE_NOW}

NATIONALITIES_AMONG = _column(
    """
SELECT c.object_id AS facet_value, <<SHOWN>> AS files
  FROM json_each(:among) k
  CROSS JOIN <<KEPT>> c
    ON c.user_id = :viewer AND c.kind = 'nationality' AND c.object_id = k.value
 WHERE <<SHOWN>> > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
""",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'nationality'"),
    SHOWN=_SHOWN,
)


_THING_RANGE = (
    "c.user_id = :viewer AND c.kind = '<<KIND>>'"
    " AND c.object_id > :thing || '/' AND c.object_id < :thing || '0'"
)
_BY_THING = splice(
    """
WITH summed(value, files) AS (
  SELECT substr(c.object_id, length(:thing) + 2), <<SHOWN>>
    FROM {{KEPT}} c
   WHERE <<RANGE>>
)
""",
    KEPT=_OF_ONE_KIND,
)

_NAMED_BY_THING = splice(
    """
WITH named(facet_value, object_id, files) AS (
  SELECT fx.name, fx.id, <<SHOWN>>
    FROM {{KEPT}} c
    JOIN <<TABLE>> fx ON fx.id = substr(c.object_id, length(:thing) + 2)
    LEFT JOIN <<HIDING>> fxh ON fxh.<<KEY>> = fx.id AND fxh.user_id = :viewer
   WHERE <<RANGE>><<CONCEALED>>
),
counted(facet_value, object_id, files) AS (
  SELECT facet_value, object_id, files FROM named
   WHERE files > 0 AND facet_value IS NOT NULL AND facet_value <> ''
),
shared(facet_value) AS (
  SELECT facet_value FROM counted GROUP BY facet_value HAVING COUNT(*) > 1
)
SELECT facet_value, files FROM counted
 WHERE facet_value NOT IN (SELECT facet_value FROM shared)
UNION ALL
SELECT s.facet_value, COUNT(DISTINCT m.asset_id)
  FROM shared h CROSS JOIN counted s ON s.facet_value = h.facet_value
  CROSS JOIN <<MEMBERS>> m ON m.<<KEY>> = s.object_id
  CROSS JOIN viewer_assets v ON v.user_id = :viewer AND v.asset_id = m.asset_id
 WHERE (:reveal = 1 OR v.concealed = 0) AND (:hidden_only = 0 OR v.concealed = 1)
   AND m.asset_id IN (<<UNDER>>)
 GROUP BY s.facet_value
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
""",
    KEPT=_OF_ONE_KIND,
)

_UNDER: dict[str, str] = {
    "site": (
        "SELECT tu.asset_id FROM asset_usernames tu JOIN usernames tn ON tn.id = tu.username_id"  # noqa: S608
        " JOIN (" + SITE_REACH + ") tr ON tr.site_id = tn.site_id WHERE tr.ancestor_id = :thing"
    ),
    "person": "SELECT tp.asset_id FROM asset_people tp WHERE tp.person_id = :thing",
    "with_people": "SELECT tc.asset_id FROM asset_people tc WHERE :thing = 'any'",
    "with_sites": "SELECT tc.asset_id FROM asset_usernames tc WHERE :thing = 'any'",
}

_PRESENCE_BY_THING = splice(
    """
SELECT COALESCE(SUM(<<SHOWN>>), 0) AS files
  FROM {{KEPT}} c
 WHERE c.user_id = :viewer AND c.kind = '<<KIND>>' AND c.object_id = :thing || '/any'
""",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, reader=":viewer", kind="'<<KIND>>'", object_id=":thing || '/any'"
    ),
)

THING_COLUMN_OF: dict[str, str] = {
    "people": "person",
    "in": "place",
    "media": "media",
    "tags": "tag",
    "sites": "filed_site",
    "collections": "collection",
    "filetype": "filetype",
}


def _thing_column(thing: str, facet: str, also: str = "") -> str:
    kind = kind_of(thing, THING_COLUMN_OF[facet])
    by_thing = _column(_BY_THING, RANGE=_THING_RANGE, KIND=kind, SHOWN=_SHOWN)
    if facet in _STORED_NAMED:
        _kind, table, hiding, key, members = _STORED_NAMED[facet]
        return _column(
            _NAMED_BY_THING,
            RANGE=_THING_RANGE,
            KIND=kind,
            SHOWN=_SHOWN,
            TABLE=table,
            HIDING=hiding,
            KEY=key,
            MEMBERS=members,
            UNDER=_UNDER[thing],
            CONCEALED=concealed_value(facet) + also,
        )
    if facet == "people":
        return _column(
            _PEOPLE_BY_KIND, BY_KIND=by_thing, CONCEALED=concealed_value("people") + also
        )
    if facet == "sites":
        return _column(_SITES_BY_KIND, BY_KIND=by_thing, CONCEALED=concealed_value("sites") + also)
    return _column(_KEYED_BY_KIND, BY_KIND=by_thing)


BY_THING_COLUMNS: dict[str, dict[str, str]] = {
    thing: {facet: _thing_column(thing, facet) for facet in THING_COLUMN_OF}
    for thing in THING_TERMS.values()
}

BY_THING_MATCHED: dict[str, dict[str, str]] = {
    thing: {
        facet: _thing_column(thing, facet, name_holds("fx.name"))
        for facet in THING_COLUMN_OF
        if facet in SEARCHED_NAMES
    }
    for thing in THING_TERMS.values()
}

BY_THING_PRESENCE: dict[str, dict[str, str | None]] = {
    thing: {
        facet: (
            _column(_PRESENCE_BY_THING, SHOWN=_SHOWN, KIND=kind_of(thing, "has_" + facet))
            if kept(thing, "has_" + facet)
            else None
        )
        for facet in FACET_PRESENCE
        if facet in THING_COLUMN_OF
    }
    for thing in THING_TERMS.values()
}

_BY_VIEWER = splice(
    """
WITH c(value, permitted, concealed) AS (
  SELECT substr(c.object_id, length(:viewer) + 2), c.permitted, c.concealed
    FROM {{KEPT}} c
   WHERE c.user_id = :viewer AND c.kind = '<<KIND>>'
     AND c.object_id > :viewer || '/' AND c.object_id < :viewer || '0'
  UNION ALL
  <<HELD>>
),
summed(value, files) AS (
  SELECT value, SUM(<<SHOWN>>) FROM c GROUP BY value
)
""",
    KEPT=_OF_ONE_KIND,
)

_HELD_ROWS = {
    "media": "SELECT ha.media_type, 1, hv.concealed<<FROM>><<WHERE>>",
    "people": (
        "SELECT hp.person_id, 1, hv.concealed<<FROM>>"
        " CROSS JOIN asset_people hp ON hp.asset_id = hs.asset_id<<WHERE>>"
    ),
    "in": (
        "SELECT name, 1, concealed FROM (SELECT DISTINCT hs.asset_id, hf.name, hv.concealed<<FROM>>"
        " CROSS JOIN asset_locations hl ON hl.asset_id = hs.asset_id"
        " CROSS JOIN folder_ancestry hn ON hn.folder_id = hl.folder_id"
        " CROSS JOIN folders hf ON hf.id = hn.ancestor_id<<WHERE>>)"
    ),
    "has_people": (
        "SELECT 'any', 1, hv.concealed<<FROM>><<WHERE>>"
        " AND EXISTS (SELECT 1 FROM asset_people hh WHERE hh.asset_id = hs.asset_id)"
    ),
    "filetype": (
        "SELECT LOWER(ha.container), 1, hv.concealed<<FROM>><<WHERE>> AND ha.container <> ''"
    ),
    "sites": (
        "SELECT site_id, 1, concealed FROM (SELECT DISTINCT hs.asset_id, hu.site_id, hv.concealed"
        "<<FROM>> CROSS JOIN asset_usernames hn ON hn.asset_id = hs.asset_id"
        " CROSS JOIN usernames hu ON hu.id = hn.username_id<<WHERE>> AND hu.site_id IS NOT NULL)"
    ),
    "has_sites": (
        "SELECT 'any', 1, hv.concealed<<FROM>><<WHERE>>"
        " AND EXISTS (SELECT 1 FROM asset_usernames hhs WHERE hhs.asset_id = hs.asset_id)"
    ),
}


def _by_viewer(kind: str, held: str) -> str:
    rows = _column(_HELD_ROWS[held], FROM=HELD_FROM, WHERE=HELD_WHERE)
    return _column(_BY_VIEWER, KIND=kind, HELD=rows, SHOWN=_SHOWN)


BY_VIEWED_COLUMNS: dict[str, str] = {
    "media": _column(_KEYED_BY_KIND, BY_KIND=_by_viewer("viewed_media", "media")),
    "people": _column(
        _PEOPLE_BY_KIND,
        BY_KIND=_by_viewer("viewed_person", "people"),
        CONCEALED=concealed_value("people"),
    ),
    "in": _column(_KEYED_BY_KIND, BY_KIND=_by_viewer("viewed_place", "in")),
    "filetype": _column(_KEYED_BY_KIND, BY_KIND=_by_viewer("viewed_filetype", "filetype")),
    "sites": _column(
        _SITES_BY_KIND,
        BY_KIND=_by_viewer("viewed_site", "sites"),
        CONCEALED=concealed_value("sites"),
    ),
}

BY_VIEWED_PRESENCE: dict[str, str] = {
    facet: _column(
        "<<BY_KIND>>SELECT COALESCE(SUM(files), 0) AS files FROM summed",
        BY_KIND=_by_viewer("viewed_has_" + facet, "has_" + facet),
    )
    for facet in ("people", "sites")
}

BY_VIEWED_TOTAL = _column(
    "<<BY_KIND>>SELECT COALESCE(SUM(files), 0) AS files FROM summed",
    BY_KIND=_by_viewer("viewed_media", "media"),
)
