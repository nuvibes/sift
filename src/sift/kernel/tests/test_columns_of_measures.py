# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Filter panel's video codec, resolution and file size columns read off stored counts, whole
and per kind of file: the same columns the files give after every kind of write, for every viewer,
and filled after start-up from where a stop left them."""

from __future__ import annotations

from typing import Any, cast

import pytest

from sift.kernel.access import AllOf, AssetFilter, Repository, Viewer, Where, visibility
from sift.kernel.access import visibility_by_media as bm
from sift.kernel.access.repository.asset_facets import STORED_COLUMNS
from sift.kernel.access.repository.facets_by_kind import BY_KIND_COLUMNS
from sift.kernel.access.repository.read_files import FileReads
from sift.kernel.access.repository.their_facets import stored_for
from sift.kernel.db import Database
from sift.kernel.tests.test_columns_of_kinds import (
    _ALWAYS,
    _KIND_SETS,
    _Heard,
    _nothing_differs,
    _ways,
    library,
)
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.anyio

_FACETS = ("vcodec", "resolution", "size")

#: (vcodec, width, height, size_bytes), one per file in turn: each band, a mixed-case codec, an
#: empty one and none, and a file never measured.
_MEASURES: tuple[tuple[Any, ...], ...] = (
    ("H264", 1920, 1080, 52_428_800),
    ("hevc", 3840, 2160, 6_442_450_944),
    ("", 1280, 720, 900_000),
    (None, None, None, None),
    ("h264", 7680, 4320, 2_147_483_648),
    ("vp9", 640, 360, 5_000_000),
    ("Av1", 2560, 1440, 209_715_200),
)

_MEASURE = "UPDATE assets SET vcodec = ?, width = ?, height = ?, size_bytes = ? WHERE id = ?"


async def measured(db: Database, access: Repository, world: World, actors: Actors) -> list[str]:
    files = await library(db, access, world, actors)
    for index, asset_id in enumerate(files):
        await db.execute(_MEASURE, (*_MEASURES[index % len(_MEASURES)], asset_id))
    await db.execute("UPDATE assets SET media_type = 'video' WHERE id IN (?, ?)", files[:2])
    await hide(db, "asset", files[1], actors.admin.id)
    return files


async def columns_agree(access: Repository, actors: Actors) -> None:
    """Each column read its own way equals the one the counted statement gives, unfiltered and
    under each set of kinds."""
    asked = [(AssetFilter(), AssetFilter(where=_ALWAYS))]
    for kinds in _KIND_SETS:
        kind = Where("media_type", kinds)
        asked.append((AssetFilter(where=kind), AssetFilter(where=AllOf((kind, _ALWAYS)))))
    for viewer in _ways(actors):
        for hidden_only in (False, True):
            for kept, counted in asked:
                for facet in _FACETS:
                    read = await access.facet_counts(
                        viewer, facet, asset_filter=kept, hidden_only=hidden_only
                    )
                    walked = await access.facet_counts(
                        viewer, facet, asset_filter=counted, hidden_only=hidden_only
                    )
                    assert read == walked, (facet, kept.where, viewer.role, hidden_only)


async def _sent(temp_db: Database, viewer: Viewer, facet: str, asked: AssetFilter) -> list[str]:
    heard = _Heard(temp_db.path)
    try:
        await FileReads(cast(Any, heard), cast(Any, None)).facet_counts(
            viewer, facet, asset_filter=asked
        )
    finally:
        heard.connection.close()
    return heard.sent


async def test_the_columns_are_the_counted_columns_for_every_viewer(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await measured(temp_db, access, world, actors)
    codecs = await access.facet_counts(actors.admin, "vcodec")
    assert "h264" in [one.value for one in codecs] and "" not in [one.value for one in codecs]
    assert {"4k", "1080p"} <= {
        one.value for one in await access.facet_counts(actors.admin, "resolution")
    }
    await columns_agree(access, actors)


async def test_the_columns_read_the_kept_counts_and_no_file(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await measured(temp_db, access, world, actors)
    for viewer in (actors.admin, actors.guest):
        theirs = not viewer.is_admin
        for facet in _FACETS:
            whole = await _sent(temp_db, viewer, facet, AssetFilter())
            assert stored_for(STORED_COLUMNS[facet], theirs=theirs) in whole
            kinds = await _sent(
                temp_db, viewer, facet, AssetFilter(where=Where("media_type", ("image",)))
            )
            assert stored_for(BY_KIND_COLUMNS[facet], theirs=theirs) in kinds
            for sent in (whole, kinds):
                assert not any("FROM assets a" in one for one in sent), facet


async def test_the_counts_are_the_facts_after_every_kind_of_write(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    files = await measured(temp_db, access, world, actors)
    writes: list[tuple[str, tuple[Any, ...]]] = [
        ("UPDATE assets SET vcodec = 'AV1' WHERE id = ?", (files[0],)),
        ("UPDATE assets SET vcodec = NULL WHERE id = ?", (files[4],)),
        ("UPDATE assets SET width = 400, height = 300 WHERE id = ?", (files[2],)),
        ("UPDATE assets SET height = NULL WHERE id = ?", (files[5],)),
        ("UPDATE assets SET size_bytes = 1 WHERE id = ?", (files[6],)),
        ("UPDATE assets SET size_bytes = NULL WHERE id = ?", (files[7],)),
        ("UPDATE assets SET media_type = 'gif' WHERE id = ?", (files[8],)),
        ("DELETE FROM assets WHERE id = ?", (files[9],)),
    ]
    for statement, params in writes:
        await temp_db.execute(statement, params)
        await _nothing_differs(temp_db)
    await hide(temp_db, "asset", files[3], actors.guest.id)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)


async def _unfilled(temp_db: Database) -> None:
    """The counts as an upgraded library has them: none, the fill not begun."""
    async with temp_db.write() as connection:
        for kind in bm.BY_MEASURE_KINDS:
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await connection.execute("UPDATE visibility_by_measure SET upto = '', done = 0")


async def test_the_fill_goes_on_after_a_stop_and_is_exact_when_done(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    files = await measured(temp_db, access, world, actors)
    await _unfilled(temp_db)
    assert STORED_COLUMNS["size"] not in await _sent(temp_db, actors.admin, "size", AssetFilter())
    async with temp_db.write() as connection:
        assert await bm.fill_page(connection, limit=6, fill=bm.BY_MEASURE) is True
    await temp_db.execute("UPDATE assets SET vcodec = 'mpeg4' WHERE id = ?", (files[13],))
    await temp_db.execute("UPDATE assets SET size_bytes = 3 WHERE id = ?", (files[0],))
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    await bm.fill_in_background(temp_db)
    (held,) = await temp_db.fetch_all("SELECT done FROM visibility_by_measure")
    assert int(held["done"]) == 1
    await _nothing_differs(temp_db)
    assert STORED_COLUMNS["size"] in await _sent(temp_db, actors.admin, "size", AssetFilter())


async def test_a_library_at_version_thirty_keeps_its_counts_and_fills_after_start(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The version 31 step: the marker at nothing held, nothing rebuilt, and run again it changes
    nothing; the triggers made again at the start and the fill make the counts whole."""
    await measured(temp_db, access, world, actors)
    async with temp_db.write() as connection:
        for kind in bm.BY_MEASURE_KINDS:
            await connection.execute("DELETE FROM viewer_entity_counts WHERE kind = ?", (kind,))
        await visibility._drop_triggers(connection)
        await connection.execute("DROP TABLE visibility_by_measure")
    stored = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 30)
    async with temp_db.write() as connection:
        await visibility._create_triggers(connection)
    monkeypatch.undo()
    after = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    (held,) = await temp_db.fetch_all("SELECT upto, done FROM visibility_by_measure")
    assert (str(held["upto"]), int(held["done"])) == ("", 0)
    await bm.fill_in_background(temp_db)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)


async def test_a_library_at_version_forty_four_counts_its_sizes_again_in_thousands(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    """The version 45 step: a size counted under the band it was in before is dropped and counted
    again after start-up, and meanwhile the column is read from the files."""
    files = await measured(temp_db, access, world, actors)
    # A gigabyte as it is said on screen, which 1,024s put under the band below.
    await temp_db.execute("UPDATE assets SET size_bytes = 1000000000 WHERE id = ?", (files[3],))
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE viewer_entity_counts SET permitted = 77"
            " WHERE kind = 'size' AND object_id = '1gb..<5gb'"
        )
    async with temp_db.write() as connection:
        await visibility.initialize(connection, 44)
    await _nothing_differs(temp_db)
    await columns_agree(access, actors)
    assert STORED_COLUMNS["size"] not in await _sent(temp_db, actors.admin, "size", AssetFilter())

    await bm.fill_in_background(temp_db)

    await _nothing_differs(temp_db)
    assert STORED_COLUMNS["size"] in await _sent(temp_db, actors.admin, "size", AssetFilter())
    counted = {one.value: one.count for one in await access.facet_counts(actors.admin, "size")}
    assert "1gb..<5gb" in counted and 77 not in counted.values()
    await columns_agree(access, actors)
