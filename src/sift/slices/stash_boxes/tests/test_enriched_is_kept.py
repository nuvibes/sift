# SPDX-License-Identifier: AGPL-3.0-or-later
"""How each file came to be enriched, off the counts kept of it: what the files themselves give, for
every way a viewer and a vault can stand and after every write that moves it, a stash-box's by its
own path; reading no file; and brought into a library from before it was kept."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import pytest

from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Effect,
    ObjectType,
    Repository,
    Viewer,
    Where,
    visibility,
    visibility_refill,
)
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.access.constraints import Not
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.visibility_settled import OWED_FROM
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobContext
from sift.kernel.ledger import Actor
from sift.kernel.tests.test_columns_of_kinds import _ALWAYS, _Heard, _nothing_differs, _ways
from sift.slices.stash_boxes.jobs import STASH_SCAN, scan
from sift.slices.stash_boxes.service import EXACT, StashBoxService
from sift.slices.stash_boxes.settings import AUTO_APPLY_KEY, SCAN_KEY
from sift.slices.stash_boxes.tests.jobs_support import (
    A_KEY,
    _Access,
    _Adapter,
    _Asset,
    _deps,
    _Enricher,
    _found,
    _Settings,
)
from sift.testing.fixtures import Actors, hide

pytestmark = pytest.mark.integration

Scanning = Callable[[str, bool], Awaitable[None]]

_FILES = 12
_FACE = (
    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
    " attribution, created_at) VALUES (?, ?, 0, 0, 1, 1.0, ?, ?, 0)"
)
_COPY = (
    "INSERT INTO asset_locations"
    " (id, asset_id, root_id, rel_path, filename, first_seen_at, last_seen_at)"
    " VALUES (?, ?, 'root', ?, ?, 0, 0)"
)
_PERSON_ON = "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, ?)"
_USERNAME_ON = "INSERT INTO asset_usernames (asset_id, username_id, source) VALUES (?, ?, ?)"
_SONG_ON = "INSERT INTO song_files (asset_id, song_id, source, added_at) VALUES (?, 'song', ?, 0)"


@dataclass
class _Library:
    files: list[str]
    boxes: dict[str, str]
    service: StashBoxService
    scanned: Scanning


@pytest.fixture
async def library(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    context_for: Callable[..., Awaitable[JobContext]],
) -> _Library:
    """Twelve files, one or more under every way: 0 and 1 answered by three boxes, one of them with
    no word, and applied; 2 answered and waiting; 11 enriched by nothing."""
    from sift.kernel.secret_store import SecretStore

    files = sorted(new_id() for _ in range(_FILES))
    adapter = _Adapter([_found(EXACT)])
    service = StashBoxService(temp_db, SecretStore(temp_db), adapter)  # type: ignore[arg-type]
    boxes = {}
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
            [(one, one) for one in files],
        )
        await connection.execute(
            "INSERT INTO library_roots (id, name, abs_path, created_at)"
            " VALUES ('root', 'root', '/library', 0)"
        )
        await connection.executemany(_COPY, [(one, one, one, one) for one in files])
        for name in ("anna", "bryn"):
            await connection.execute(
                "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (name, name)
            )
        await connection.execute("INSERT INTO sites (id, name, created_at) VALUES ('s', 's', 0)")
        for name in ("one", "two"):
            await connection.execute(
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, 's', ?, 0)",
                (name, name),
            )
        await connection.execute(
            "INSERT INTO songs (id, name, name_sort, created_at) VALUES ('song', 'x', 'x', 0)"
        )
    for name, endpoint in (
        ("known", "https://stashdb.org/graphql"),
        ("other", "https://fansdb.cc/graphql"),
        ("wordless", "https://box.example/graphql"),
    ):
        boxes[name] = await service.add(
            name=name, endpoint=endpoint, api_key="a-real-key", master_key=A_KEY
        )

    async def scanned(asset_id: str, applying: bool) -> None:
        settings = _Settings({SCAN_KEY: True, AUTO_APPLY_KEY: applying})
        deps = _deps(_Access([_Asset(asset_id)]), settings, _Enricher(), viewer=actors.admin)
        payload: dict[str, object] = {"asset_id": asset_id, "viewer": actors.admin.id}
        await scan(await context_for(STASH_SCAN, payload), service=service, deps=deps)

    await scanned(files[0], True)
    await scanned(files[1], True)
    await scanned(files[2], False)
    for sql, rows in (
        (_FACE, [(new_id(), files[index], "anna", "matched") for index in (0, 3, 3)]),
        (_FACE, [(new_id(), files[4], "anna", "suggested"), (new_id(), files[5], None, None)]),
        (_PERSON_ON, [(files[3], "anna", "folder"), (files[6], "bryn", None)]),
        (_USERNAME_ON, [(files[3], "one", "folder"), (files[7], "one", "filename")]),
        (_USERNAME_ON, [(files[7], "two", "watermark"), (files[8], "one", "metadata")]),
        (_USERNAME_ON, [(files[9], "one", "download")]),
        (_SONG_ON, [(files[10], "acoustid"), (files[9], None)]),
    ):
        async with temp_db.write() as connection:
            await connection.executemany(sql, rows)
    for one in files[:9]:
        await access.grant(ObjectType.ITEM, one, actors.guest.id, Effect.SHARE)
    await hide(temp_db, "asset", files[1], actors.admin.id)
    await hide(temp_db, "asset", files[7], actors.guest.id)
    await bm.fill_in_background(temp_db)
    return _Library(files, boxes, service, scanned)


async def _column(access: Repository, viewer: Viewer, **asked: Any) -> dict[str, int]:
    columns = await access.facet_columns(viewer, ("enriched",), **asked)
    return {one.value: one.count for one in columns["enriched"]}


async def _agree(access: Repository, actors: Actors, said: str) -> None:
    lacking = Not(Where("has_people"))
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for term in (None, lacking):
                asked = AssetFilter() if term is None else AssetFilter(where=term)
                always = _ALWAYS if term is None else AllOf((term, _ALWAYS))
                read, walked = [
                    await access.facet_columns(
                        viewer, ("enriched",), asset_filter=one, hidden_only=hidden_only
                    )
                    for one in (asked, AssetFilter(where=always))
                ]
                assert read == walked, (said, viewer.role, viewer.show_hidden, hidden_only, term)


async def _sent(db: Database, viewer: Viewer, asked: AssetFilter) -> list[str]:
    heard = _Heard(db.path)
    try:
        await FileReads(cast(Any, heard), cast(Any, None)).facet_columns(
            viewer, ("enriched",), asset_filter=asked
        )
    finally:
        heard.connection.close()
    return heard.sent


async def _walks(db: Database, viewer: Viewer) -> bool:
    """Whether the column read the files, or only what is kept of them."""
    sent = await _sent(db, viewer, AssetFilter())
    return any("stash_boxes" in one or "face_tracks" in one for one in sent)


async def _changed_by(db: Database, sql: str, params: tuple[object, ...]) -> int:
    """How many rows one write changes, its triggers' own among them."""
    async with db.write() as connection:
        before = connection.total_changes
        await connection.execute(sql, params)
        return int(connection.total_changes) - before


async def test_every_reader_is_told_what_their_files_say(
    access: Repository, actors: Actors, temp_db: Database, library: _Library
) -> None:
    shut, opened, _placeholders, guest, *_ = _ways(actors)
    ways = {"filename": 1, "watermark": 1, "metadata": 1, "acoustid": 1, "folder": 1, "faces": 2}
    assert await _column(access, shut) == {**ways, "stashdb": 1, "fansdb": 1, "none": 6}
    assert await _column(access, opened) == {**ways, "stashdb": 2, "fansdb": 2, "none": 6}
    assert await _column(access, guest) == {
        "folder": 1,
        "faces": 2,
        "metadata": 1,
        "stashdb": 2,
        "fansdb": 2,
        "none": 4,
    }
    assert not [one for one in _ways(actors) if await _walks(temp_db, one)]
    await _agree(access, actors, "as built")
    await _nothing_differs(temp_db)
    # A file only a box with no word answered has nobody to be told under.
    for box in ("known", "other"):
        await library.service.forget(library.boxes[box])
    await bm.fill_in_background(temp_db)
    assert await _column(access, opened) == {**ways, "none": 7}
    await _agree(access, actors, "wordless")


async def test_nobody_asking_of_files_without_people_reads_a_list_of_the_librarys(
    actors: Actors, temp_db: Database, library: _Library
) -> None:
    """Few files carry a person, so an admin's column is the kept one less those files', listed
    from those files alone; a guest's is their own files'."""
    lacking = AssetFilter(where=Not(Where("has_people")))
    whole = "FROM asset_people ep2 WHERE ep2.source"
    for viewer, listed in ((actors.admin, "ep2.asset_id = fk.id"), (actors.guest, "ep2.asset_id")):
        sent = await _sent(temp_db, viewer, lacking)
        assert [one for one in sent if listed in one], viewer.role
        assert not [one for one in sent if whole in one], viewer.role


async def test_the_counts_follow_every_write_a_stash_box_makes(
    access: Repository, actors: Actors, temp_db: Database, library: _Library
) -> None:
    files, boxes, service = library.files, library.boxes, library.service
    actor = Actor.user(actors.admin.id)

    async def held(value: str) -> int:
        await _nothing_differs(temp_db)
        await _agree(access, actors, value)
        assert not await _walks(temp_db, actors.admin)
        return (await _column(access, _ways(actors)[1])).get(value, 0)

    await library.scanned(files[2], True)
    assert await held("stashdb") == 3
    await service.settle(files[2], boxes["known"], applied=True)
    assert await held("stashdb") == 3, "settled a second time"
    assert await service.reopen(files[2], boxes["known"])
    assert await held("stashdb") == 2
    taken = await service.take_back(
        files[0], boxes["known"], actor=actor, reopen=False, writer=None
    )
    assert taken is not None and await held("stashdb") == 1
    await temp_db.execute("DELETE FROM asset_stash_box_matches WHERE asset_id = ?", (files[1],))
    assert await held("stashdb") == 0
    assert await held("fansdb") == 2


async def test_a_box_taken_away_or_renamed_is_never_told_by_its_old_word(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    library: _Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The counts go stale in the box's own write, are read by nobody until filled again, and are
    then true. A box nothing was applied from makes nothing stale."""
    monkeypatch.setattr(bm, "RUN_FILLS", False)
    unused = await library.service.add(
        name="unused", endpoint="https://unused.example/graphql", api_key=None, master_key=A_KEY
    )
    await library.service.forget(unused)
    assert not await _walks(temp_db, actors.admin)
    renaming = "UPDATE stash_boxes SET slug = ? WHERE id = ?"
    known = library.boxes["known"]
    await temp_db.execute(renaming, ("stashdb", known))
    assert not await _walks(temp_db, actors.admin), "the word it had moves nothing"
    await temp_db.execute(renaming, ("pmvstash", known))
    assert await _walks(temp_db, actors.admin)
    assert (await _column(access, actors.admin))["pmvstash"] == 1
    for act in ("renamed", "gone"):
        if act == "gone":
            await library.service.forget(known)
            assert await _walks(temp_db, actors.admin)
            assert "pmvstash" not in await _column(access, actors.admin)
        await _agree(access, actors, act)
        await bm.fill_in_background(temp_db)
        await _nothing_differs(temp_db)
        assert not await _walks(temp_db, actors.admin), act
        await _agree(access, actors, act)


async def test_a_box_taken_away_has_its_counts_filled_again_by_its_own_write(
    actors: Actors, temp_db: Database, library: _Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bm, "RUN_FILLS", True)
    await library.service.forget(library.boxes["known"])
    filling = bm._FILLING.get(temp_db)
    assert filling is not None, "nothing fills the counts the write left stale"
    await filling
    assert not await _walks(temp_db, actors.admin)
    await _nothing_differs(temp_db)


async def test_the_counts_follow_every_other_way(
    access: Repository, actors: Actors, temp_db: Database, library: _Library
) -> None:
    files = library.files
    face = await temp_db.fetch_one("SELECT id FROM face_tracks WHERE asset_id = ?", (files[4],))
    assert face is not None
    writes: list[tuple[str, tuple[object, ...]]] = [
        ("UPDATE face_tracks SET attribution = 'confirmed' WHERE id = ?", (face["id"],)),
        ("UPDATE face_tracks SET asset_id = ? WHERE id = ?", (files[11], face["id"])),
        ("UPDATE face_tracks SET person_id = NULL WHERE id = ?", (face["id"],)),
        ("DELETE FROM people WHERE id = 'anna'", ()),
        ("UPDATE asset_people SET source = 'folder' WHERE asset_id = ?", (files[6],)),
        ("UPDATE asset_usernames SET source = 'filename' WHERE asset_id = ?", (files[9],)),
        ("DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = 'one'", (files[7],)),
        ("UPDATE song_files SET source = 'acoustid' WHERE asset_id = ?", (files[9],)),
        ("DELETE FROM song_files WHERE asset_id = ?", (files[10],)),
        (_PERSON_ON, (files[8], "bryn", "folder")),
        ("DELETE FROM assets WHERE id = ?", (files[0],)),
        (
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('new', 'n', 'gif', 0)",
            (),
        ),
    ]
    for sql, params in writes:
        await temp_db.execute(sql, params)
        await _nothing_differs(temp_db)
        await _agree(access, actors, sql)
        assert not await _walks(temp_db, actors.admin), sql


async def test_an_answer_nobody_applied_moves_no_count(
    temp_db: Database, library: _Library
) -> None:
    """A scan writes one a file, so it must cost its own row and nothing else."""
    put = (
        "INSERT INTO asset_stash_box_matches"
        " (asset_id, box_id, remote_id, payload, grade, state, found_at)"
        " VALUES (?, ?, 'r', '[]', 'certain', ?, 0)"
    )
    known, file = library.boxes["known"], library.files[11]
    settled = "UPDATE asset_stash_box_matches SET state = ? WHERE asset_id = ? AND box_id = ?"
    assert await _changed_by(temp_db, put, (file, known, "waiting")) == 1
    assert await _changed_by(temp_db, settled, ("refused", file, known)) == 1
    assert await _changed_by(temp_db, settled, ("applied", file, known)) > 1
    await _nothing_differs(temp_db)


async def test_no_count_is_above_the_rows_while_a_large_share_is_taken(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    library: _Library,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    more = [new_id() for _ in range(OWED_FROM + 300)]
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'image', 0)",
            [(one, one) for one in more],
        )
        await connection.executemany(_COPY, [(one, one, one, one) for one in more])
        await connection.executemany(_PERSON_ON, [(one, "bryn", "folder") for one in more])

    async def sampled(viewer: Viewer) -> bool:
        """The column as it stands, never above the files; whether any is owed."""
        counted = "SELECT COUNT(*) AS n FROM viewer_assets WHERE user_id = ?"
        rows = await temp_db.fetch_one(counted, (viewer.id,))
        assert rows is not None
        told = await _column(access, viewer)
        assert all(count <= rows["n"] for count in told.values()), (told, rows["n"])
        walked = await _column(access, viewer, asset_filter=AssetFilter(where=_ALWAYS))
        assert all(count <= walked.get(way, 0) for way, count in told.items()), (told, walked)
        owed = await temp_db.fetch_one("SELECT COUNT(*) AS n FROM visibility_owed")
        return bool(owed and owed["n"])

    async def settled(viewer: Viewer) -> bool:
        owed = await sampled(viewer)
        while await visibility_refill.next_page(temp_db):
            await sampled(viewer)
        walked = await _column(access, viewer, asset_filter=AssetFilter(where=_ALWAYS))
        assert await _column(access, viewer) == walked
        return owed

    opened = _ways(actors)[1]
    await access.grant(ObjectType.PERSON, "bryn", actors.guest.id, Effect.SHARE)
    await settled(actors.guest)
    assert (await _column(access, actors.guest))["folder"] == len(more) + 1
    await access.revoke(ObjectType.PERSON, "bryn", actors.guest.id, Effect.SHARE)
    taken_owed = await settled(actors.guest)
    assert (await _column(access, actors.guest))["folder"] == 1
    await hide(temp_db, "person", "bryn", actors.admin.id)
    hidden_owed = await settled(opened)
    await settled(actors.admin)
    assert (await _column(access, actors.admin))["folder"] == 1
    assert taken_owed or hidden_owed, "nothing was owed: a large loss was not sampled"
    await temp_db.execute("UPDATE OR IGNORE asset_people SET person_id = 'anna'")
    await temp_db.execute("DELETE FROM people WHERE id = 'bryn'")
    await settled(actors.admin)
    await _nothing_differs(temp_db)


def _back_to(path: Path, version: int, *, whole: bool) -> None:
    """The library as version 40 left it: no count of how a file was enriched, nor a mark of its
    fill, and the triggers of the time (dropped here, as the step writes them all anew)."""
    connection = sqlite3.connect(path)
    try:
        for name, _table, _ddl in visibility.triggers():
            connection.execute(f"DROP TRIGGER {name}")  # nosemgrep: sift-no-string-built-sql
        connection.execute("DROP TABLE visibility_by_enriched")
        for table in ("viewer_entity_counts", "viewer_wall_totals"):
            # nosemgrep: sift-no-string-built-sql (the test's own statements and names)
            connection.execute(f"DELETE FROM {table} WHERE kind = 'enriched'")  # noqa: S608
        if not whole:
            connection.execute("UPDATE visibility_by_link SET upto = '', done = 0")
            for kind in bm.BY_LINK.sources:
                connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
                connection.execute("DELETE FROM viewer_wall_totals WHERE kind = ?", (kind,))
        connection.execute(
            "UPDATE schema_version SET version = ? WHERE component = 'visibility'", (version,)
        )
        connection.commit()
    finally:
        connection.close()


@pytest.mark.parametrize("whole", [True, False], ids=["whole at 40", "part filled at 40"])
async def test_a_library_from_before_it_was_kept_is_filled_after_start_up(
    temp_db: Database,
    library: _Library,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    whole: bool,
) -> None:
    counted = (
        "SELECT * FROM viewer_entity_counts WHERE permitted > 0 ORDER BY user_id, kind, object_id"
    )
    wanted = [tuple(row) for row in await temp_db.fetch_all(counted)]
    assert any("enriched" in row for row in wanted)
    await temp_db.close()
    _back_to(temp_db.path, 40, whole=whole)

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    database = Database(temp_db.path)
    await database.connect()
    try:
        await database.initialize_schema()
        held = await database.fetch_one("SELECT upto, done FROM visibility_by_enriched")
        assert held is not None and (held["upto"], held["done"]) == ("", 0)
        link = await database.fetch_one("SELECT done FROM visibility_by_link")
        assert link is not None and bool(link["done"]) is whole
        await bm.fill_in_background(database)
        assert [tuple(row) for row in await database.fetch_all(counted)] == wanted
        await _nothing_differs(database)
    finally:
        await database.close()
