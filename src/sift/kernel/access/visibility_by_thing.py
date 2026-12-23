# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel's counts under one Site or one person: each column's values counted over that
thing's files, kept per user like every other count, so the panel under a Site of any size reads a
range of rows and no file.

Each kind is one thing against one column, its `object_id` the thing and the value
(`<thing>/<value>`): a file under two Sites, or naming two people, counts under each. A Site takes in
the Sites within it, as `sites:` does. Kept by the same triggers and fold as every other count and
filled after start-up (`visibility_by_media.BY_THING`); a column reads them only once whole.
"""

from __future__ import annotations

from sift.kernel.access.filter_parts import guest_shelf
from sift.kernel.access.sites import SITE_REACH

#: How each thing is reached from a file: the tables joined, the file and the thing.
_THINGS: dict[str, tuple[str, str, str]] = {
    "site": (
        "asset_usernames btu JOIN usernames btn ON btn.id = btu.username_id"
        " JOIN (" + SITE_REACH + ") btr ON btr.site_id = btn.site_id",
        "btu.asset_id",
        "btr.ancestor_id",
    ),
    "person": ("asset_people btp", "btp.asset_id", "btp.person_id"),
    # Every file carrying any person, or any username: one thing, whichever they are.
    "with_people": ("asset_people btw", "btw.asset_id", "'any'"),
    "with_sites": ("asset_usernames btw", "btw.asset_id", "'any'"),
}

#: The things that are a dimension carried at all, by the condition asking for it.
CARRYING: dict[str, str] = {"has_people": "with_people", "has_sites": "with_sites"}
#: The one id each is counted under.
ANY_THING = "any"

#: The query word naming one thing, by thing: `sites:` and `people:`.
THING_TERMS: dict[str, str] = {"sites": "site", "people": "person"}

#: What each column joins to the thing's file `{file}`, its value, and what else it asks: the same
#: values the panel's own columns group by.
_COLUMNS: dict[str, tuple[str, str, str]] = {
    "person": (" JOIN asset_people bcp ON bcp.asset_id = {file}", "bcp.person_id", ""),
    # The name of each folder above a copy, as `in:` takes a name's folders with their subtrees.
    "place": (
        " JOIN asset_locations bcl ON bcl.asset_id = {file}"
        " JOIN folder_ancestry bcn ON bcn.folder_id = bcl.folder_id"
        " JOIN folders bcf ON bcf.id = bcn.ancestor_id",
        "bcf.name",
        "",
    ),
    # Each folder above a copy, for a name only some of whose folders a viewer is shown.
    "folder": (
        " JOIN asset_locations bcl ON bcl.asset_id = {file}"
        " JOIN folder_ancestry bcn ON bcn.folder_id = bcl.folder_id",
        "bcn.ancestor_id",
        "",
    ),
    "media": (" JOIN assets bca ON bca.id = {file}", "bca.media_type", ""),
    "tag": (" JOIN asset_tags bct ON bct.asset_id = {file}", "bct.tag_id", ""),
    "filed_site": (
        " JOIN asset_usernames bcu ON bcu.asset_id = {file}"
        " JOIN usernames bcn ON bcn.id = bcu.username_id",
        "bcn.site_id",
        " WHERE bcn.site_id IS NOT NULL",
    ),
    "collection": (" JOIN collection_items bcc ON bcc.asset_id = {file}", "bcc.collection_id", ""),
    "filetype": (
        " JOIN assets bcx ON bcx.id = {file}",
        "LOWER(bcx.container)",
        " WHERE bcx.container <> ''",
    ),
    "has_people": (" JOIN asset_people bch ON bch.asset_id = {file}", "'any'", ""),
    "has_tags": (" JOIN asset_tags bch ON bch.asset_id = {file}", "'any'", ""),
    "has_sites": (" JOIN asset_usernames bch ON bch.asset_id = {file}", "'any'", ""),
    # A guest's own collection is counted by nobody (`visibility_panel`).
    "has_collections": (
        " JOIN collection_items bch ON bch.asset_id = {file}",
        "'any'",
        " WHERE NOT " + guest_shelf("bch.collection_id"),
    ),
}

#: The columns kept under each thing. Not a Site's Has row of Sites, nor a person's of people:
#: every file under the thing has one, so that row is the thing's own count.
_KEPT: dict[str, tuple[str, ...]] = {
    "site": (
        "person",
        "place",
        "media",
        "tag",
        "filed_site",
        "collection",
        "filetype",
        "has_people",
        "has_tags",
        "has_collections",
    ),
    "person": (
        "person",
        "place",
        "media",
        "tag",
        "filed_site",
        "collection",
        "filetype",
        "has_tags",
        "has_sites",
        "has_collections",
    ),
    "with_people": (
        "place",
        "folder",
        "media",
        "tag",
        "filed_site",
        "collection",
        "filetype",
        "has_tags",
        "has_sites",
        "has_collections",
    ),
    "with_sites": (
        "person",
        "place",
        "folder",
        "media",
        "tag",
        "collection",
        "filetype",
        "has_people",
        "has_tags",
        "has_collections",
    ),
}

#: Where a thing ends and the value counted under it begins, in an `object_id`.
SEPARATOR = "/"

#: What each column is kept on, as `visibility_by_media` keeps its own: its table, the columns an
#: update moves it by, and the table's keys.
_PEOPLE_KEYS = (("asset_id", "person_id"),)
_FILE_KEYS = (("id",), ("identity",))
_FILED_KEYS = (("asset_id", "username_id"),)
_TAG_KEYS = (("asset_id", "tag_id"),)
_COLLECTION_KEYS = (("collection_id", "asset_id"),)
_ON_COPIES = (
    "asset_locations",
    "UPDATE OF asset_id, root_id, folder_id",
    (("id",), ("root_id", "rel_path")),
)
_COLUMN_ON: dict[str, tuple[str, str, tuple[tuple[str, ...], ...]]] = {
    "person": ("asset_people", "UPDATE", _PEOPLE_KEYS),
    "place": _ON_COPIES,
    "folder": _ON_COPIES,
    "media": ("assets", "UPDATE OF media_type", _FILE_KEYS),
    "tag": ("asset_tags", "UPDATE", _TAG_KEYS),
    "filed_site": ("asset_usernames", "UPDATE", _FILED_KEYS),
    "collection": ("collection_items", "UPDATE", _COLLECTION_KEYS),
    "filetype": ("assets", "UPDATE OF container", _FILE_KEYS),
    "has_people": ("asset_people", "UPDATE", _PEOPLE_KEYS),
    "has_tags": ("asset_tags", "UPDATE", _TAG_KEYS),
    "has_sites": ("asset_usernames", "UPDATE", _FILED_KEYS),
    "has_collections": ("collection_items", "UPDATE", _COLLECTION_KEYS),
}


def kind_of(thing: str, column: str) -> str:
    """The kind one thing's column is kept under."""
    return thing + "_" + column


def _source(thing: str, column: str) -> tuple[str, str]:
    """One kind's memberships with `<<KEPT>>` where the files counted so far join, and the file."""
    tables, file, named = _THINGS[thing]
    joins, value, where = _COLUMNS[column]
    kind = kind_of(thing, column)
    # The thing's own rows lead, so the files a statement names are sought there: left to choose,
    # the planner may walk every row of the column's table first (all of `collection_items`).
    joins = joins.replace(" JOIN ", " CROSS JOIN ", 1)
    return (
        f"(SELECT {file} AS asset_id, {named} || '{SEPARATOR}' || {value} AS {kind}"  # noqa: S608
        f" FROM {tables}{joins.format(file=file)}<<KEPT>>{where})",
        file,
    )


#: Every kind, by name: its memberships and the file they are joined on.
SOURCES: dict[str, tuple[str, str]] = {
    kind_of(thing, column): _source(thing, column)
    for thing, columns in _KEPT.items()
    for column in columns
}

#: What each kind is kept on (`_COLUMN_ON`), by kind.
KEPT_ON: dict[str, tuple[str, str, tuple[tuple[str, ...], ...]]] = {
    kind_of(thing, column): _COLUMN_ON[column]
    for thing, columns in _KEPT.items()
    for column in columns
}

#: Every kind counts files: a file reaches one Site through two usernames.
KINDS = frozenset(SOURCES)

#: The folder column under each Site and person, filled with the folder column's other kinds
#: (`visibility_by_media.BY_COLUMN`), not with the rest of these.
PLACE_KINDS = tuple(kind_of(thing, "place") for thing in THING_TERMS.values())

#: The kinds over the files carrying a dimension at all (`visibility_by_link`), by name of folder
#: apart.
CARRYING_PLACE_KINDS = tuple(kind_of(thing, "place") for thing in CARRYING.values())
CARRYING_KINDS = tuple(
    kind_of(thing, column)
    for thing in CARRYING.values()
    for column in _KEPT[thing]
    if column != "place"
)
#: The rest: every other column under one Site or person.
THING_KINDS = tuple(
    kind for kind in SOURCES if kind not in {*PLACE_KINDS, *CARRYING_KINDS, *CARRYING_PLACE_KINDS}
)


def kept(thing: str, column: str) -> bool:
    """Whether one thing's column is kept."""
    return column in _KEPT.get(thing, ())
