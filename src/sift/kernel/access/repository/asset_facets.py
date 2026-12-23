# SPDX-License-Identifier: AGPL-3.0-or-later
"""The facets under the filter bar: what each dimension joins and groups by, and how a value
whose own row is concealed is kept out of the counts."""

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
from sift.kernel.access.loop_reach import loop_shown
from sift.kernel.access.sites import SITE_CONCEALED, SITE_REACH
from sift.kernel.access.visibility_by_media import (
    COLUMN_WHOLE_NOW,
    FILE_WHOLE_NOW,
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

#: The folder column searched by name, read from the folder groups `in:` expands (the named
#: folders and everything below them), then their copies, then each copy's file: a row counts what
#: choosing it returns, and the walk costs those copies once. Only the groups from
#: `:folder_groups_from` on are the searched names; any before are the filter's own.
FOLDER_TREE_START = (
    "\n  FROM in_scope fxs"
    "\n  CROSS JOIN asset_locations fxl ON fxl.folder_id = fxs.folder_id"
    " AND fxs.grp >= :folder_groups_from"
    "\n  CROSS JOIN assets a ON a.id = fxl.asset_id"
)
FOLDER_TREE_VALUE = "fxs.grp"
#: The same groups reached from a file's own copies, for a read that starts from the files a
#: viewer is shown: it costs their files, whatever else the folders hold.
FOLDER_TREE_JOINS = (
    "\n  JOIN asset_locations fxl ON fxl.asset_id = a.id"
    "\n  JOIN in_scope fxs ON fxs.folder_id = fxl.folder_id AND fxs.grp >= :folder_groups_from"
)


def folders_named(folders: Iterable[Folder], text: str, viewer: Viewer) -> dict[str, list[str]]:
    """The ids of the folders whose name holds `text`, ignoring case, by name: from the folders
    the viewer may see, a hidden one only with Hidden open, as `kernel.where` names them. Names
    that differ only in case are one, under the first spelling, as `in:` reads a name."""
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


#: Dimensions only an admin may ask about. Not about access (every file counted is one the asker
#: may see): `sharing` describes the decisions of the person running Sift, not the media.
ADMIN_FACETS = frozenset({"sharing"})


#: What each facet column joins and groups by, chosen by a validated key; every value is the query
#: language's own, so a row's click finds exactly what it counted. Aliases start `fx`.
FACETS: dict[str, tuple[str, str]] = {
    "tags": (
        "\n  JOIN asset_tags fxa ON fxa.asset_id = a.id"
        "\n  JOIN tags fx ON fx.id = fxa.tag_id"
        # A vaulted tag comes off the list entirely: a name listed with a zero beside it still
        # names the thing being hidden.
        "\n  LEFT JOIN tag_user_state fxh ON fxh.tag_id = fx.id AND fxh.user_id = :viewer",
        "fx.name",
    ),
    "people": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fx ON fx.id = fxa.person_id"
        "\n  LEFT JOIN person_user_state fxh ON fxh.person_id = fx.id AND fxh.user_id = :viewer",
        "fx.id",
    ),
    # No `fxh` join: a Site is concealed by anything above it as well, so `_CONCEALED_SITE` walks
    # the chain rather than reading one row.
    "sites": (
        # CROSS JOIN: the files drive the usernames, not the other way round (fresh planner
        # statistics turned it round; round P's ledger gate).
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
    # By the folder's NAME, not its path, because the name is what `in:` reads back: two "2024"
    # folders are one row, as `in:2024` is one filter. A file counts once under every folder above
    # a copy of it, as `in:` takes a folder's subtree, and only under folders the viewer is shown
    # (`:folders_shown`), as `in:` resolves a name.
    "in": (
        "\n  JOIN asset_locations fxl ON fxl.asset_id = a.id"
        "\n  JOIN folder_ancestry fxn ON fxn.folder_id = fxl.folder_id"
        "\n  JOIN folders fx ON fx.id = fxn.ancestor_id"
        "\n  LEFT JOIN folder_user_state fxh ON fxh.folder_id = fx.id AND fxh.user_id = :viewer",
        "fx.name",
    ),
    # A column, or a band computed from one. No sound is the filter `acodec:none`, not a codec.
    "media": ("", "a.media_type"),
    "filetype": ("", "LOWER(a.container)"),
    "vcodec": ("", "LOWER(a.vcodec)"),
    "acodec": ("", "LOWER(a.acodec)"),
    # The track a file is set to, as a name: not lowered, and a locked tile counts under none, as
    # its track can name a hidden song.
    "music": ("", "CASE WHEN :reveal_named = 1 OR v.concealed = 0 THEN a.music END"),
    # What was decided on THIS FILE, the question `sharing:` asks of the same table. A file shared
    # with one user and withheld from another is under both rows; `COUNT(DISTINCT a.id)` counts it
    # once in each. Admin-only, at the route (`ADMIN_FACETS`).
    "sharing": (
        "\n  JOIN acl_grants fx ON fx.object_type = 'item' AND fx.object_id = a.id"
        " AND fx.effect IN ('share', 'restrict')",
        "CASE fx.effect WHEN 'share' THEN 'shared' ELSE 'restricted' END",
    ),
    # The O counter, per user, one row per count (`o_count:3` is the filter). A LEFT join: a file
    # this user never touched has no state row and counts under nought.
    "o_count": (
        "\n  LEFT JOIN asset_user_state fxo ON fxo.asset_id = a.id AND fxo.user_id = :viewer",
        "CAST(COALESCE(fxo.o_count, 0) AS TEXT)",
    ),
    # Stars are per user: the asking viewer's own row and nobody else's.
    "rating": (
        # CROSS JOIN: the files drive the opinions (fresh planner statistics turned it round).
        "\n  CROSS JOIN asset_user_state fx ON fx.asset_id = a.id AND fx.user_id = :viewer"
        " AND fx.rating IS NOT NULL",
        "CAST(fx.rating AS TEXT)",
    ),
    # Opened or not, per user, off `last_viewed_at` as `viewed:` reads it. A LEFT join, because
    # "not opened" is the absence of a state row. Three states and a file is in exactly one:
    # `none` never touched, `continue` part-way through (the player's own resume rule, from
    # `user_state`, first in the ladder), `done` opened with nowhere to go back to. `done` and not
    # `yes`, because `yes` is the wider word and the row would not return what it counted. With
    # resuming off, `:resume_min_ms` binds NULL and the column reads two values.
    "viewed": (
        "\n  LEFT JOIN asset_user_state fxv ON fxv.asset_id = a.id AND fxv.user_id = :viewer",
        "CASE WHEN "
        + RESUMING.format(
            duration="a.duration_ms", position="fxv.resume_ms", minimum=":resume_min_ms"
        )
        + " THEN 'continue'"
        " WHEN fxv.last_viewed_at IS NOT NULL THEN 'done' ELSE 'none' END",
    ),
    # Bands rather than numbers, where no two files share a value.
    "resolution": ("", resolution_band("a.width", "a.height")),
    # RANGES, each naming exactly its band, and HALF-OPEN (`A..<B`) because the cuts are `<`: a
    # closed range would claim back the file sitting on a cut. The value stays the language's; what
    # a row is called is the client's table, held to this CASE by `test_one_name_per_filter.py`.
    # Any other range typed or kept still parses and returns exactly its files.
    "duration": (
        "",
        "CASE WHEN a.duration_ms IS NULL THEN NULL"
        " WHEN a.duration_ms < 60000 THEN '0s..<1m'"
        " WHEN a.duration_ms < 180000 THEN '1m..<3m'"
        " WHEN a.duration_ms < 300000 THEN '3m..<5m'"
        " WHEN a.duration_ms < 900000 THEN '5m..<15m'"
        " WHEN a.duration_ms < 1800000 THEN '15m..<30m'"
        " WHEN a.duration_ms < 3600000 THEN '30m..<60m'"
        " ELSE '60m+' END",
    ),
    # Six half-open bands, as `duration`'s.
    "size": ("", size_band("a.size_bytes")),
    # The three words `orientation:` takes; NULL, left out of the column, for a file never measured.
    "orientation": ("", orientation("a.width", "a.height")),
    # How a file came to be enriched without a person doing it, one row per way and per box with a
    # word (a file recognised by two boxes is under both), each arm reading the tables its
    # `enriched:` predicate reads. The username arms are FILINGS, not namings. A box Sift has no
    # word for is under no row, since no filter could name it; `enriched:stash` still finds it. A
    # LEFT join, so a file nothing wrote to is under `none`.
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
    # Who made the file, one answer each: the expression `created:` reads.
    "created": ("", FILE_MADE_BY),
    # Whether THIS user hearted the file (`fav:`); a LEFT join, as `viewed` takes one.
    "fav": (
        "\n  LEFT JOIN asset_user_state fxf ON fxf.asset_id = a.id AND fxf.user_id = :viewer",
        "CASE WHEN COALESCE(fxf.favorite, 0) = 1 THEN 'yes' ELSE 'no' END",
    ),
    # Whether a Loop this viewer is shown (`loop_reach`) is marked in the file: `loops:any` or
    # `loops:none`. Another User's Loop marks nothing here.
    "loops": (
        "",
        splice(
            "CASE WHEN EXISTS (SELECT 1 FROM loops fxl WHERE fxl.asset_id = a.id"
            " AND {{SHOWN}}) THEN 'any' ELSE 'none' END",
            SHOWN=loop_shown("fxl"),
        ),
    ),
    # Which of Sift's products gave up on the file (`left_out:`). A transient verdict is a retry
    # still to come, so it is not counted.
    "left_out": (
        "\n  JOIN file_verdicts fx ON fx.asset_id = a.id AND fx.transient = 0"
        # The probe and the identity are verdicts of their own, not products.
        " AND fx.product NOT IN ('"
        + VerdictProduct.PROBE
        + "', '"
        + VerdictProduct.IDENTITY
        + "')",
        "fx.product",
    ),
    # WHEN a file was last put to a box outside this machine, one row per file (`enriched` above is
    # WHO wrote to it). Kept local is a row of its own, first, so a file held back never reads as
    # one nobody got round to. `now` is read in the statement, which is built once; the bands are
    # days, so "this week" is the last seven. It reads `stash_box_scans`, one row per box asked
    # whatever came back, so "never" means never asked.
    "enrichment": (
        "\n  LEFT JOIN (SELECT asset_id, MAX(scanned_at) AS at FROM stash_box_scans"
        " GROUP BY asset_id) fx ON fx.asset_id = a.id",
        "CASE WHEN " + KEPT_LOCAL_HERE + " THEN 'local'"
        " WHEN fx.at IS NULL THEN 'never'" + ASKED_BANDS.format(at="fx.at"),
    ),
    # The release year. A file with no date is NULL and left out of the column.
    "released": ("", "substr(a.release_date, 1, 4)"),
    # The network a file was put out by: the root of its Site's `parent_id` chain, by ID because
    # two networks may share a name (`FACET_LABELS` names it). A root is a Site with no parent and
    # at least one Site within it; its own files count under it, as `network:<id>` selects them. A
    # standalone Site is no network. UNION, so a parent loop terminates and drops out. The root's
    # name is carried down the recursion: joined back to `sites`, the planner drives the whole
    # statement from that small table.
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
    # What the people on a file are like: six words off a person's record and two bands. UPPER, as
    # the predicates fold, so two boxes' spellings are one row. A concealed person's attributes are
    # counted, unlike their name: the word names nobody, and `hair:` returns their files too.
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
    # The same expression the `height:` and `age:` predicates compare against, from `constraints`.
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
    # The year somebody on the file started out, one row per year, as the People wall offers it.
    "career": (
        "\n  JOIN asset_people fxa ON fxa.asset_id = a.id"
        "\n  JOIN people fxp ON fxp.id = fxa.person_id",
        "CAST(fxp.career_start_year AS TEXT)",
    ),
    # By name, case aside, as `usernames:` matches: one name on two Sites is one row.
    "usernames": (
        "\n  CROSS JOIN asset_usernames fxa ON fxa.asset_id = a.id"
        "\n  JOIN usernames fx ON fx.id = fxa.username_id",
        "fx.name COLLATE NOCASE",
    ),
    # Who the file's song credits; a hidden song's credits are concealed with it.
    "artists": (
        "\n  JOIN song_files fxs ON fxs.asset_id = a.id"
        "\n  JOIN song_artists fxsa ON fxsa.song_id = fxs.song_id"
        "\n  JOIN artists fx ON fx.id = fxsa.artist_id"
        "\n  LEFT JOIN song_user_state fxh ON fxh.song_id = fxs.song_id AND fxh.user_id = :viewer",
        "fx.name",
    ),
    # A flag, as `pmv:` reads it: `yes` when anybody on the file makes PMVs, every other file `no`.
    # The files are found once from the few creators, not asked about once per file.
    "pmv": (
        "",
        "CASE WHEN a.id IN (SELECT fxa.asset_id FROM people fxp JOIN asset_people fxa"
        " ON fxa.person_id = fxp.id WHERE fxp.pmv_creator = 1) THEN 'yes' ELSE 'no' END",
    ),
}

#: The named-thing columns that also count `any` and `none`: the link `tags:any` reads, joined bare,
#: and the same test of what it may count, so a row counts the wall it opens.
_PRESENCE_LINKS: dict[str, tuple[str, str]] = {
    "tags": ("asset_tags", ""),
    "people": ("asset_people", ""),
    "sites": ("asset_usernames", "\n  JOIN usernames fxc ON fxc.id = fxa.username_id"),
    # As `collections:any` reads it: a guest's own collection is counted by nobody.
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

#: The same link as a test of one file, for a Has row counted beside other columns: the file once,
#: however many links it carries.
FACET_HAS: dict[str, str] = {
    name: "\n   AND EXISTS (SELECT 1 FROM "  # noqa: S608 (module constants only)
    + table
    + " fxa"
    + more
    + " WHERE fxa.asset_id = a.id)"
    for name, (table, more) in _PRESENCE_LINKS.items()
}

#: A name spelled as a presence word cannot be filtered to by name (`tags:none` asks presence).
PRESENCE_WORDS = frozenset({"any", "none"})

#: The other spellings a dimension answers to: whatever its filter answers to. The kernel may not
#: import the search slice's own table, so `test_a_renamed_facet_agrees_with_the_renamed_token`
#: holds the two together.
FACETS_RENAMED: dict[str, str] = {
    "folder": "in",
    "file_type": "filetype",
    "video_codec": "vcodec",
    "audio_codec": "acodec",
}

#: The dimensions whose value is an ID, since two networks or two people may share a name, and the
#: name on the row whose primary key IS the value, so the grouping never has two answers.
FACET_LABELS: dict[str, str] = {"network": "fx.root_name", "people": "fx.name"}

#: Which facets hide a value whose own row this viewer may not be told about. A scalar has no row.
_NAMED_FACETS = frozenset(
    {"tags", "people", "sites", "collections", "photo_sets", "songs", "in", "network", "artists"}
)

#: Leaves a concealed name out of the grouping, off the per-user state each joins as `fxh`.
_CONCEALED_VALUE = "\n   AND (:reveal_named = 1 OR COALESCE(fxh.hidden, 0) = 0)"

#: ...except a Site, concealed by anything above it too. `network` groups by the root, which has
#: nothing above it, so it reads its own row.
_CONCEALED_SITE = "\n   AND (:reveal_named = 1 OR NOT " + SITE_CONCEALED.format(site="fx.id") + ")"

#: ...and a guest's own collection, which is a name nobody else is told, an admin included.
_FOREIGN_SHELF = "\n   AND NOT " + foreign_owner("fx.owner_id")

#: How many links could give a column read through them a value, counted no further than `:most`.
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
    "sharing": "SELECT COUNT(*) AS n FROM (SELECT 1 FROM acl_grants"
    " WHERE object_type = 'item' LIMIT :most)",
    "network": "SELECT COUNT(*) AS n FROM (SELECT 1" + IN_A_NETWORK + " LIMIT :most)",  # noqa: S608
}

#: ...and a username, concealed by its Site.
_CONCEALED_USERNAME = (
    "\n   AND (:reveal_named = 1 OR NOT " + SITE_CONCEALED.format(site="fx.site_id") + ")"
)

#: ...and a folder the viewer is not shown, whose name `in:` would not resolve to it.
FOLDERS_SHOWN = "folders_shown"
_SHOWN_FOLDER = "\n   AND +fx.id IN (SELECT value FROM json_each(:folders_shown))"

_CONCEALED_BY_FACET: dict[str, str] = {
    name: (_CONCEALED_SITE if name == "sites" else _CONCEALED_VALUE) for name in _NAMED_FACETS
} | {
    "collections": _CONCEALED_VALUE + _FOREIGN_SHELF,
    "usernames": _CONCEALED_USERNAME,
    "in": _CONCEALED_VALUE + _SHOWN_FOLDER,
}


def concealed_value(facet: str) -> str:
    """The clause that keeps a name this viewer may not be told about out of the grouping, or the
    empty string for a dimension nothing conceals."""
    return _CONCEALED_BY_FACET.get(facet, "")


# --- the columns read off the stored counts, for a question that narrows nothing ----------------

#: One stored count row (`c`) by the page's two vault rules: what a column counts of its files.
_SHOWN = (
    "CASE WHEN :hidden_only = 1 THEN CASE WHEN :reveal = 1 THEN c.concealed ELSE 0 END"
    " ELSE c.permitted - CASE WHEN :reveal = 1 THEN 0 ELSE c.concealed END END"
)

#: Per value: the kind its count is kept under, the table naming it, the hiding per user, the
#: column both key it by, and the memberships two values sharing one name are counted from.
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
    # Hidden by its Site, not by a row of its own.
    "usernames": ("username", "usernames", "", "username_id", "asset_usernames"),
}

# A column grouped by NAME: each name one count row answers is read off it; a name two rows share
# (two photo sets of one name) counts its files once, from those rows' memberships alone.
_NAMED_COLUMN = """
WITH named(facet_value, object_id, files) AS (
  SELECT <<NAME>>, c.object_id, <<SHOWN>>
    FROM viewer_entity_counts c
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
"""

# People by id, named beside it.
_PEOPLE_COLUMN = """
SELECT c.object_id AS facet_value, <<SHOWN>> AS files, fx.name AS facet_label
  FROM viewer_entity_counts c
  JOIN people fx ON fx.id = c.object_id
  LEFT JOIN person_user_state fxh ON fxh.person_id = fx.id AND fxh.user_id = :viewer
 WHERE c.user_id = :viewer AND c.kind = 'person'<<CONCEALED>> AND <<SHOWN>> > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
"""

# A column whose value is the count row's own key: the kind of file, a folder's name.
_KEYED_COLUMN = """
SELECT c.object_id AS facet_value, <<SHOWN>> AS files
  FROM viewer_entity_counts c
 WHERE c.user_id = :viewer AND c.kind = '<<KIND>>' AND c.object_id <> '' AND <<SHOWN>> > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
"""

# Sites by id, each named by its own row, whose name is unique: a Site concealed by anything above
# it is left out as the walked column leaves it out (`concealed_value`).
_SITES_COLUMN = """
SELECT fx.name AS facet_value, <<SHOWN>> AS files
  FROM viewer_entity_counts c
  JOIN sites fx ON fx.id = c.object_id
 WHERE c.user_id = :viewer AND c.kind = '<<KIND>>' AND fx.name <> ''<<CONCEALED>>
   AND <<SHOWN>> > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
"""

# How many files carry any of one dimension (`has_<facet>`), for its Has and No rows.
_PRESENCE = """
SELECT <<SHOWN>> AS files
  FROM viewer_entity_counts c
 WHERE c.user_id = :viewer AND c.kind = :presence AND c.object_id = 'any'
"""


# A column under some kinds of file, off the counts kept per kind: each kind's rows a range of its
# own (`kind/value`), summed by value, since a file is of one kind.
_BY_KIND = """
WITH c(value, permitted, concealed) AS (
  SELECT substr(c.object_id, length(k.value) + 2), c.permitted, c.concealed
    FROM json_each(:kinds) k
    CROSS JOIN viewer_entity_counts c
      ON c.user_id = :viewer AND c.kind = '<<KIND>>'
     AND c.object_id > k.value || '/' AND c.object_id < k.value || '0'
),
summed(value, files) AS (
  SELECT value, SUM(<<SHOWN>>) FROM c GROUP BY value
)
"""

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

# How many files of some kinds carry any person, for the people column's Has row.
_PRESENCE_BY_KIND = """
SELECT COALESCE(SUM(<<SHOWN>>), 0) AS files
  FROM json_each(:kinds) k
  CROSS JOIN viewer_entity_counts c
    ON c.user_id = :viewer AND c.kind = '<<KIND>>' AND c.object_id = k.value
"""


def _column(template: str, **parts: str) -> str:
    """A stored column's statement: module constants filled with module constants."""
    for name, value in parts.items():
        template = template.replace("<<" + name + ">>", value)
    return template


#: The Has row of a stored column, a seek on one count row.
STORED_PRESENCE = point_read("access.facet_presence", _column(_PRESENCE, SHOWN=_SHOWN))


def name_holds(name: str) -> str:
    """The clause keeping the values whose shown name holds `:match`, ignoring ASCII case as the
    columns' own lookups fold a name."""
    return "\n   AND instr(LOWER(" + name + "), LOWER(:match)) > 0"


#: The columns searched by name over every value, not the top values held: by the expression
#: naming a value in the column's walk (`FACETS`), and the links a file carries a value by with
#: the table naming it, so a walk starts from the files under a matching name. Names first where
#: the links are indexed by name: each name is tested once, not once per file under it.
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
    # A network is named by its root, which each Site within it is walked to, as the column's own.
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


#: The columns whose values are codes the client names, searched by the codes whose names match.
CODED_FACETS = frozenset({"nationality"})


def searched_files(facet: str) -> str:
    """The files under a name holding `:match`, as a list a searched column's walk starts from
    (`SEARCHED_NAMES`): the walk costs the files under those names, not the library."""
    return (
        "\n   AND a.id IN (SELECT fxm.asset_id FROM "  # noqa: S608 (module constants only)
        + SEARCHED_NAMES[facet][1]
        + " WHERE instr(LOWER(fxn.name), LOWER(:match)) > 0)"
    )


def _stored(facet: str, also: str = "") -> str:
    """A stored column's statement, `also` beside its concealed clause."""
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


#: Every column a stored count answers, by facet: the rest are counted from the page's statement.
STORED_COLUMNS: dict[str, str] = {facet: _stored(facet) for facet in _STORED_NAMED} | {
    "people": _stored("people"),
    "media": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="media"),
    # By name, as `in:` reads it. A shut vault leaves out a hidden folder's own name, so where
    # placeholders show what it holds the column is counted from the page's statement instead.
    "in": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="place"),
    "filetype": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="filetype"),
    "sites": _stored("sites"),
    "vcodec": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="vcodec"),
    "resolution": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="resolution"),
    "size": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="size"),
    "orientation": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="orientation"),
    "nationality": _column(_KEYED_COLUMN, SHOWN=_SHOWN, KIND="nationality"),
}

#: The stored columns of `SEARCHED_NAMES`, kept to the names holding `:match`: a seek on the
#: viewer's counts of that kind, each name tested, so the read costs the column's values.
STORED_MATCHED: dict[str, str] = {
    facet: _stored(facet, name_holds("fx.name"))
    for facet in SEARCHED_NAMES
    if facet in STORED_COLUMNS
}

#: The columns whose counts are filled after start-up (`visibility_by_media`), by the statement
#: saying whether their set holds every file: read off them only once it does.
FILLED_LATER: dict[str, str] = {
    "filetype": FILE_WHOLE_NOW,
    "sites": FILE_WHOLE_NOW,
    "vcodec": MEASURE_WHOLE_NOW,
    "resolution": MEASURE_WHOLE_NOW,
    "size": MEASURE_WHOLE_NOW,
    "orientation": COLUMN_WHOLE_NOW,
    "nationality": COLUMN_WHOLE_NOW,
}

#: The columns whose counts kept per kind, under one thing, of what was viewed and whole by name
#: are filled after start-up, by the same statement: read off them only once it says whole.
KEPT_FILLED_LATER: dict[str, str] = {"in": COLUMN_WHOLE_NOW}

# The nationality column's values among the codes asked (`:among`), off the viewer's kept counts:
# a seek per code, whatever the column holds.
NATIONALITIES_AMONG = _column(
    """
SELECT c.object_id AS facet_value, <<SHOWN>> AS files
  FROM json_each(:among) k
  CROSS JOIN viewer_entity_counts c
    ON c.user_id = :viewer AND c.kind = 'nationality' AND c.object_id = k.value
 WHERE <<SHOWN>> > 0
 ORDER BY files DESC, facet_value ASC
 LIMIT :limit
""",
    SHOWN=_SHOWN,
)


def _named_by_kind(facet: str, also: str = "") -> str:
    """The people or Sites column kept per kind, `also` beside its concealed clause."""
    template, kind = (
        (_PEOPLE_BY_KIND, "media_person") if facet == "people" else (_SITES_BY_KIND, "media_site")
    )
    return _column(
        template, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND=kind, CONCEALED=concealed_value(facet) + also
    )


#: The columns kept per kind of file, by facet: a question of kinds alone reads them once whole.
BY_KIND_COLUMNS: dict[str, str] = {
    "people": _named_by_kind("people"),
    "in": _column(_KEYED_BY_KIND, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND="media_place"),
    "filetype": _column(_KEYED_BY_KIND, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND="media_filetype"),
    "sites": _named_by_kind("sites"),
    **{
        facet: _column(_KEYED_BY_KIND, BY_KIND=_BY_KIND, SHOWN=_SHOWN, KIND="media_" + facet)
        for facet in ("vcodec", "resolution", "size")
    },
}

#: The searched columns kept per kind, kept to the names holding `:match`.
BY_KIND_MATCHED: dict[str, str] = {
    facet: _named_by_kind(facet, name_holds("fx.name")) for facet in ("people", "sites")
}

#: The Has row of a column kept per kind, by facet.
BY_KIND_PRESENCE: dict[str, str] = {
    "people": _column(_PRESENCE_BY_KIND, SHOWN=_SHOWN, KIND="media_has_people"),
    "sites": _column(_PRESENCE_BY_KIND, SHOWN=_SHOWN, KIND="media_has_sites"),
}

# A column under one Site or person (`:thing`), off the counts kept under it: its range of rows
# (`thing/value`), each value once (`visibility_by_thing`).
_THING_RANGE = (
    "c.user_id = :viewer AND c.kind = '<<KIND>>'"
    " AND c.object_id > :thing || '/' AND c.object_id < :thing || '0'"
)
_BY_THING = """
WITH summed(value, files) AS (
  SELECT substr(c.object_id, length(:thing) + 2), <<SHOWN>>
    FROM viewer_entity_counts c
   WHERE <<RANGE>>
)
"""

# The named columns under one thing, as `_NAMED_COLUMN` reads them: a name two rows share counts
# its files once, from those rows' memberships under the thing (`<<UNDER>>`).
_NAMED_BY_THING = """
WITH named(facet_value, object_id, files) AS (
  SELECT fx.name, fx.id, <<SHOWN>>
    FROM viewer_entity_counts c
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
"""

#: The files under each thing, for a name two rows share: a Site with the Sites within it.
_UNDER: dict[str, str] = {
    "site": (
        "SELECT tu.asset_id FROM asset_usernames tu JOIN usernames tn ON tn.id = tu.username_id"  # noqa: S608
        " JOIN (" + SITE_REACH + ") tr ON tr.site_id = tn.site_id WHERE tr.ancestor_id = :thing"
    ),
    "person": "SELECT tp.asset_id FROM asset_people tp WHERE tp.person_id = :thing",
}

# How many files under one thing carry any of a dimension, for its Has row.
_PRESENCE_BY_THING = """
SELECT COALESCE(SUM(<<SHOWN>>), 0) AS files
  FROM viewer_entity_counts c
 WHERE c.user_id = :viewer AND c.kind = '<<KIND>>' AND c.object_id = :thing || '/any'
"""

#: Each panel column a thing keeps, by the column kept (`visibility_by_thing`).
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


#: The columns kept under one Site or person, by thing and facet: a question of that one thing
#: alone reads them once whole.
BY_THING_COLUMNS: dict[str, dict[str, str]] = {
    thing: {facet: _thing_column(thing, facet) for facet in THING_COLUMN_OF}
    for thing in THING_TERMS.values()
}

#: The searched columns kept under one thing, kept to the names holding `:match`.
BY_THING_MATCHED: dict[str, dict[str, str]] = {
    thing: {
        facet: _thing_column(thing, facet, name_holds("fx.name"))
        for facet in THING_COLUMN_OF
        if facet in SEARCHED_NAMES
    }
    for thing in THING_TERMS.values()
}

#: The Has row of a column kept under one thing, by thing and facet. None where every file under
#: the thing carries it, a Site's Sites and a person's people: that row is the thing's own count.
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

# A column under what the viewer opened, off the counts of what each user viewed: the viewer's own
# range of them (`user/value`), and the files opened by a resume point alone read with it.
_BY_VIEWER = """
WITH c(value, permitted, concealed) AS (
  SELECT substr(c.object_id, length(:viewer) + 2), c.permitted, c.concealed
    FROM viewer_entity_counts c
   WHERE c.user_id = :viewer AND c.kind = '<<KIND>>'
     AND c.object_id > :viewer || '/' AND c.object_id < :viewer || '0'
  UNION ALL
  <<HELD>>
),
summed(value, files) AS (
  SELECT value, SUM(<<SHOWN>>) FROM c GROUP BY value
)
"""

# Each column's held files, as rows of (value, permitted, concealed) like the counts' own.
_HELD_ROWS = {
    "media": "SELECT ha.media_type, 1, hv.concealed<<FROM>><<WHERE>>",
    "people": (
        "SELECT hp.person_id, 1, hv.concealed<<FROM>>"
        " CROSS JOIN asset_people hp ON hp.asset_id = hs.asset_id<<WHERE>>"
    ),
    # A file once under the name of each folder above any copy of it, as `in:` takes a name.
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
    # A file once under a Site, however many of its usernames are filed there.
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


#: The columns kept per viewer under `opened`, by facet: read whole, never by the files.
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

#: The Has row of a column kept per viewer, by facet.
BY_VIEWED_PRESENCE: dict[str, str] = {
    facet: _column(
        "<<BY_KIND>>SELECT COALESCE(SUM(files), 0) AS files FROM summed",
        BY_KIND=_by_viewer("viewed_has_" + facet, "has_" + facet),
    )
    for facet in ("people", "sites")
}

#: How many files the viewer opened, for a column's No row: each file is of exactly one kind.
BY_VIEWED_TOTAL = _column(
    "<<BY_KIND>>SELECT COALESCE(SUM(files), 0) AS files FROM summed",
    BY_KIND=_by_viewer("viewed_media", "media"),
)
