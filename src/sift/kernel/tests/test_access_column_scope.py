# SPDX-License-Identifier: AGPL-3.0-or-later
"""A column of the file wall is read, for anybody but an admin, from their own files: its work
never follows what the files they may not see carry."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Concealment,
    Effect,
    Not,
    ObjectType,
    Repository,
    Viewer,
    Where,
)
from sift.kernel.access.repository.asset_facets import ADMIN_FACETS, FACETS
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.db import Connection, Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors, hide
from sift.testing.steps import Counted

_SHOWN, _KEPT = 30, 60

#: The columns grouped from the viewer's own files, whichever filter is beside them. Who made a
#: file is read from tables a feature owns, which this library does not hold.
_COLUMNS = tuple(sorted(set(FACETS) - ADMIN_FACETS - {"created"}))

_FILTERS: dict[str, AssetFilter] = {
    "nothing": AssetFilter(),
    "a kind": AssetFilter(where=AllOf((Where("media_type", ("video",)),))),
    "a file's own row": AssetFilter(where=AllOf((Where("container", ("mp4",)),))),
    "a mark of theirs": AssetFilter(where=AllOf((Where("favorite"),))),
    "none of a thing": AssetFilter(where=AllOf((Not(Where("has_tags")),))),
}

_PERSON = (
    "INSERT INTO people (id, name, created_at, gender, hair_color, eye_color, ethnicity, country,"
    " breast_type, height_cm, birth_date, career_start_year, pmv_creator, keep_local)"
    " VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_OWN_ROW = (
    "UPDATE assets SET media_type = 'video', container = ?, vcodec = ?, acodec = ?, music = ?, release_date = ?,"
    " width = ?, height = ?, duration_ms = ?, size_bytes = ?, keep_local = ? WHERE id = ?"
)
_MARKED = (
    "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, o_count, last_viewed_at,"
    " pinned, updated_at) VALUES (?, ?, 1, ?, ?, 1700000000, 0, 0)"
)


async def _file(db: Database | Connection, root: str, kind: str = "video") -> str:
    asset_id = new_id()
    await db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, ?, ?)",
        (asset_id, f"digest-{asset_id}", kind, _EPOCH),
    )
    await db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
        (new_id(), asset_id, root, asset_id, "f.mp4", _EPOCH, _EPOCH),
    )
    return asset_id


async def _files(db: Database, root: str, count: int, kind: str = "video") -> list[str]:
    """`count` more files, in one write."""
    async with db.write() as write:
        return [await _file(write, root, kind) for _ in range(count)]


async def _carry(db: Database, files: list[str], word: str, by: str, site: str = "") -> str:
    """Every file of `files` given one of each thing a column reads, named by `word`, its
    Username on `site` or on a Site made here, all in one write. Returns the Site."""
    async with db.write() as write:
        made = {kind: new_id() for kind in ("person", "tag", "username", "collection")}
        made |= {kind: new_id() for kind in ("photo_set", "song", "artist")}
        made["site"] = site or new_id()
        spoken = (word, word, word, word, word[:2], word, 205, "1912-06-01", 1871, 1, 1)
        await write.execute(_PERSON, (made["person"], word, *spoken))
        if not site:
            await write.execute(
                "INSERT INTO sites (id, name, created_at, parent_id) VALUES (?, ?, 0, 'over')",
                (made["site"], word),
            )
        for kind in ("tag", "collection", "photo_set", "song", "artist"):
            await write.execute(
                # The table is one of the five named above; every value is bound.
                # nosemgrep: sift-no-string-built-sql
                f"INSERT INTO {kind}s (id, name, created_at) VALUES (?, ?, ?)",  # noqa: S608
                (made[kind], word, _EPOCH),
            )
        await write.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, ?)",
            (made["username"], made["site"], word, _EPOCH),
        )
        await write.execute(
            "INSERT INTO song_artists (song_id, artist_id, position) VALUES (?, ?, 0)",
            (made["song"], made["artist"]),
        )
        links = {
            "asset_people (asset_id, person_id, source, decided_at)": (made["person"], "folder", 0),
            "asset_tags (asset_id, tag_id, source, decided_at)": (made["tag"], "folder", 0),
            "asset_usernames (asset_id, username_id, source, decided_at)": (
                made["username"],
                "watermark",
                0,
            ),
            "collection_items (asset_id, collection_id, added_at)": (made["collection"], 0),
            "photo_set_items (asset_id, photo_set_id, added_at)": (made["photo_set"], 0),
            "song_files (asset_id, song_id, source, added_at)": (made["song"], "acoustid", 0),
            "file_verdicts (asset_id, product, code, reason, transient, at)": (
                "faces",
                "x",
                "x",
                0,
                0,
            ),
            "stash_box_scans (asset_id, box_id, scanned_at, found, id)": ("box", 0, 1, None),
            "loops (asset_id, start_ms, end_ms, created_by, created_at, id)": (
                0,
                1000,
                by,
                0,
                None,
            ),
        }
        row = ("mp4", word, word, word, "1871-01-01", 7777, 3333, 99999999, 1 << 36, 1)
        for asset_id in files:
            for into, link in links.items():
                filled = tuple(new_id() if value is None else value for value in link)
                marks = ", ".join("?" * (len(link) + 1))
                # The table and columns are the keys of `links` above; every value is bound.
                # nosemgrep: sift-no-string-built-sql
                await write.execute(f"INSERT INTO {into} VALUES ({marks})", (asset_id, *filled))  # noqa: S608
            await write.execute(_OWN_ROW, (*row, asset_id))
    return made["site"]


@pytest.fixture
async def library(access: Repository, actors: Actors, temp_db: Database) -> dict[str, Any]:
    """Thirty files shared with the guest, each carrying one of everything and half of them
    marked by the guest, and five that carry nothing, beside sixty kept ones of another kind
    that carry nothing yet. One more kept file,
    made last, carries its own from the start: a read of a file's links then ends on a row
    whatever the sixty come to carry, never once on the end of the table."""
    root = new_id()
    async with temp_db.write() as write:
        await write.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
            (root, "root", "/library", _EPOCH),
        )
        await write.execute("INSERT INTO sites (id, name, created_at) VALUES ('over', 'over', 0)")
        await write.execute(
            "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at)"
            " VALUES ('box', 'box', 'https://box.invalid/graphql', 'box', 0)"
        )
        shown = [await _file(write, root) for _ in range(_SHOWN)]
        bare = [await _file(write, root) for _ in range(5)]
        kept = [await _file(write, root, "image") for _ in range(_KEPT)]
        last = [await _file(write, root)]
    site = await _carry(temp_db, shown, "seen", actors.admin.id)
    await _carry(temp_db, last, "last", actors.admin.id, site)
    for n, asset_id in enumerate(shown + bare):
        await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
        if n % 2:
            await temp_db.execute(_MARKED, (asset_id, actors.guest.id, 1 + n % 5, n % 3))
    return {"kept": kept + last, "new": kept, "site": site}


async def _read(
    db: Database, viewer: Viewer, asked: AssetFilter, columns: tuple[str, ...] = _COLUMNS
) -> dict[str, tuple[int, object]]:
    """Each column's steps and answer, read as a panel reads one: the kept list, then the column.
    Then all of them as a panel reads several, in one walk."""
    found: dict[str, tuple[int, object]] = {}
    counted = Counted(db.path)
    try:
        for column in columns:
            reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
            words = await reads.word_matches(viewer, asked)
            rows = await reads.facet_counts(viewer, column, asset_filter=asked, words=words)
            found[column] = (counted.steps - began, [(row.value, row.count) for row in rows])
        reads, began = FileReads(cast(Any, counted), cast(Any, None)), counted.steps
        words = await reads.word_matches(viewer, asked)
        every = await reads.facet_columns(viewer, columns, asset_filter=asked, words=words)
        counts = {facet: [(row.value, row.count) for row in rows] for facet, rows in every.items()}
        found["every column in one read"] = (counted.steps - began, counts)
    finally:
        counted.connection.close()
    return found


def _moved(before: dict[str, tuple[int, object]], after: dict[str, tuple[int, object]]) -> Any:
    return {
        column: (before[column][0], after[column][0])
        for column in before
        if before[column] != after[column]
    }


#: Statistics kept from when a library was a few files, read after it grew.
_STALE = (
    ("assets", "sqlite_autoindex_assets_1", "20 1"),
    ("viewer_assets", "viewer_assets", "20000 9000 1"),
)

_LARGE = (
    ("viewer_assets", "viewer_assets", "101742 20349 1"),
    ("assets", "sqlite_autoindex_assets_1", "101742 1"),
    ("asset_people", "sqlite_autoindex_asset_people_1", "44502 1 1"),
    ("asset_people", "ix_asset_people_person", "44502 58"),
    ("people", "sqlite_autoindex_people_1", "1086 1"),
    ("asset_usernames", "sqlite_autoindex_asset_usernames_1", "8987 1 1"),
    ("usernames", "sqlite_autoindex_usernames_1", "220 1"),
    ("collection_items", "sqlite_autoindex_collection_items_1", "66 4 1"),
    ("song_files", "sqlite_autoindex_song_files_1", "134 1"),
)


_STATISTICS = ["as built", "a large library's", "gone stale"]


async def _told(db: Database, statistics: str) -> None:
    """The planner told what `statistics` names of the library."""
    if statistics == "as built":
        return
    await db.execute("ANALYZE")
    for table, index, stat in _STALE if statistics == "gone stale" else _LARGE:
        await db.execute("DELETE FROM sqlite_stat1 WHERE tbl = ? AND idx = ?", (table, index))
        await db.execute("INSERT INTO sqlite_stat1 VALUES (?, ?, ?)", (table, index, stat))


@pytest.mark.parametrize("statistics", _STATISTICS)
@pytest.mark.parametrize("asked", sorted(_FILTERS))
async def test_a_column_costs_a_guest_the_same_whatever_kept_files_carry(
    actors: Actors, library: dict[str, Any], temp_db: Database, asked: str, statistics: str
) -> None:
    await _told(temp_db, statistics)
    before = await _read(temp_db, actors.guest, _FILTERS[asked])
    admin = await _read(temp_db, actors.admin, _FILTERS[asked])

    # On the Site there is: the tree of Sites is read whole wherever one is asked about.
    await _carry(temp_db, library["new"], "zqxv", actors.admin.id, library["site"])

    assert _moved(before, await _read(temp_db, actors.guest, _FILTERS[asked])) == {}
    # The admin, shown the kept files, reads them: the columns are not simply unread.
    assert asked == "a mark of theirs" or _moved(
        admin, await _read(temp_db, actors.admin, _FILTERS[asked])
    )


@pytest.mark.parametrize("statistics", _STATISTICS)
async def test_a_column_read_from_what_the_other_kinds_hold_costs_a_guest_the_same(
    actors: Actors, library: dict[str, Any], temp_db: Database, statistics: str
) -> None:
    """Before the counts kept per kind are filled, a column under some kinds is the whole
    column less what the other kinds hold."""
    await _told(temp_db, statistics)
    await temp_db.execute("UPDATE visibility_by_media SET upto = '', done = 0")
    before = await _read(temp_db, actors.guest, _FILTERS["a kind"])

    await _carry(temp_db, library["new"], "zqxv", actors.admin.id, library["site"])

    assert _moved(before, await _read(temp_db, actors.guest, _FILTERS["a kind"])) == {}


@pytest.mark.parametrize("statistics", _STATISTICS)
@pytest.mark.parametrize("asked", ["nothing", "a kind"])
async def test_a_site_only_kept_files_are_under_costs_a_guests_columns_nothing(
    actors: Actors, library: dict[str, Any], temp_db: Database, asked: str, statistics: str
) -> None:
    await _told(temp_db, statistics)
    before = await _read(temp_db, actors.guest, _FILTERS[asked])

    await _carry(temp_db, library["new"], "zqxv", actors.admin.id)

    assert _moved(before, await _read(temp_db, actors.guest, _FILTERS[asked])) == {}


async def test_a_guest_who_hides_a_site_pays_nothing_for_the_sites_they_are_not_shown(
    actors: Actors, library: dict[str, Any], temp_db: Database
) -> None:
    """Behind placeholders, a hidden name is asked up from each Site a file is under, never over
    every Site."""
    bare = await temp_db.fetch_all(_BARE, (actors.guest.id,))
    hidden = await _carry(temp_db, [str(bare[0][0])], "veil", actors.admin.id)
    await hide(temp_db, "site", hidden, actors.guest.id)
    locked = replace(actors.guest, concealment=Concealment.PLACEHOLDER)
    # Asked of their own marks, so the columns are grouped from the files, not read off counts.
    marked = _FILTERS["a mark of theirs"]
    before = await _read(temp_db, locked, marked)

    await _carry(temp_db, library["new"], "zqxv", actors.admin.id)

    assert _moved(before, await _read(temp_db, locked, marked)) == {}


async def test_a_guests_columns_count_their_own_files_as_an_admins_count_them(
    access: Repository, actors: Actors, library: dict[str, Any], temp_db: Database
) -> None:
    """The same values and counts an admin reads over the same files."""
    async with temp_db.write() as write:
        for asset_id in library["kept"]:
            await write.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
    await temp_db.execute("DELETE FROM asset_user_state")
    for column in _COLUMNS:
        theirs = await access.facet_counts(actors.guest, column, limit=200)
        every = await access.facet_counts(actors.admin, column, limit=200)
        assert theirs == every, column
        # Their own marks are gone, and nobody but an admin is told a folder's name.
        assert theirs or column in {"rating", "in"}, column


async def test_a_site_hidden_or_kept_local_from_above_reads_for_a_guest_as_for_an_admin(
    access: Repository, actors: Actors, library: dict[str, Any], temp_db: Database
) -> None:
    """The Site over the files' own is hidden by each of the two and kept local: behind
    placeholders both are told the same names, and both read the files as kept local."""
    async with temp_db.write() as write:
        for asset_id in library["kept"]:
            await write.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
    await temp_db.execute("DELETE FROM asset_user_state")
    await temp_db.execute("UPDATE people SET keep_local = 0")
    await temp_db.execute("UPDATE assets SET keep_local = 0")
    await temp_db.execute("UPDATE sites SET keep_local = 1 WHERE id = 'over'")
    local = await access.facet_counts(actors.guest, "enrichment", limit=200)
    assert local == await access.facet_counts(actors.admin, "enrichment", limit=200)
    assert {row.value: row.count for row in local} == {"local": _SHOWN, "never": 5}

    for viewer in (actors.admin, actors.guest):
        await temp_db.execute(
            "INSERT INTO site_user_state (site_id, user_id, hidden, updated_at)"
            " VALUES ('over', ?, 1, 1)",
            (viewer.id,),
        )
    locked = [
        replace(one, concealment=Concealment.PLACEHOLDER) for one in (actors.admin, actors.guest)
    ]
    for column in ("sites", "usernames", "network", "tags"):
        every, theirs = [await access.facet_counts(one, column, limit=200) for one in locked]
        assert theirs == every, column
        named = {"seen", "over"} & {row.value for row in theirs}
        assert named == ({"seen"} if column == "tags" else set()), column


_BARE = (
    "SELECT v.asset_id FROM viewer_assets v WHERE v.user_id = ? AND NOT EXISTS"
    " (SELECT 1 FROM asset_usernames u WHERE u.asset_id = v.asset_id) ORDER BY v.asset_id"
)


async def test_a_network_is_the_top_of_a_sites_chain_for_a_guest_as_for_an_admin(
    access: Repository, actors: Actors, library: dict[str, Any], temp_db: Database
) -> None:
    """A Site two below the top counts under the top, and a Site alone is no network."""
    async with temp_db.write() as write:
        for asset_id in library["kept"]:
            await write.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
    bare = [str(row[0]) for row in await temp_db.fetch_all(_BARE, (actors.guest.id,))]
    await temp_db.execute(
        "INSERT INTO sites (id, name, created_at, parent_id) VALUES ('deep', 'deep', 0, ?)",
        (library["site"],),
    )
    await temp_db.execute("INSERT INTO sites (id, name, created_at) VALUES ('alone', 'alone', 0)")
    for site, files in (("deep", bare[:2]), ("alone", bare[2:4])):
        await temp_db.execute(
            "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
            (site, site, site),
        )
        for asset_id in files:
            await temp_db.execute(
                "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at)"
                " VALUES (?, ?, 'watermark', 0)",
                (asset_id, site),
            )

    theirs = await access.facet_counts(actors.guest, "network", limit=200)

    assert theirs == await access.facet_counts(actors.admin, "network", limit=200)
    assert {row.value: row.count for row in theirs} == {"over": _SHOWN + 2}


#: A second thing of one name, and a file put under it, by column.
_TWINS = {
    "photo_sets": (
        "INSERT INTO photo_sets (id, name, created_at) VALUES (?, 'seen', ?)",
        "INSERT INTO photo_set_items (asset_id, photo_set_id, added_at) VALUES (?, ?, 0)",
    ),
    "collections": (
        "INSERT INTO collections (id, name, created_at) VALUES (?, 'seen', ?)",
        "INSERT INTO collection_items (asset_id, collection_id, added_at) VALUES (?, ?, 0)",
    ),
}


@pytest.mark.parametrize("column", sorted(_TWINS))
async def test_a_name_two_things_share_costs_a_guest_the_same_whatever_kept_files_sit_under_them(
    actors: Actors, library: dict[str, Any], temp_db: Database, column: str
) -> None:
    """Two things of one name are counted once from their files: a guest's count reads the files
    they are shown, however many kept files sit under either."""
    create, put = _TWINS[column]
    twin = new_id()
    shown = await temp_db.fetch_one(
        "SELECT object_id FROM acl_grants WHERE subject_user_id = ? ORDER BY id LIMIT 1",
        (actors.guest.id,),
    )
    assert shown is not None
    await temp_db.execute(create, (twin, _EPOCH))
    await temp_db.execute(put, (str(shown["object_id"]), twin))
    before = await _read(temp_db, actors.guest, AssetFilter(), (column,))
    assert ("seen", _SHOWN) in cast(Any, before[column][1])

    for asset_id in library["new"]:
        await temp_db.execute(put, (asset_id, twin))

    assert _moved(before, await _read(temp_db, actors.guest, AssetFilter(), (column,))) == {}
