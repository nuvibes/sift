# SPDX-License-Identifier: AGPL-3.0-or-later
"""The unscoped reads behind taking back folder-given names: where the names sit, the archives a
file is in, the archives holding a face of somebody, and each library's own folder name."""

from __future__ import annotations

import pytest

import sift.main  # noqa: F401  every table registered, the faces one included
from sift.kernel.content import folder_given
from sift.kernel.db import Database
from sift.kernel.ids import new_id

pytestmark = pytest.mark.integration


async def test_the_reads_answer_from_the_tables(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    root, loose, packed, person = new_id(), new_id(), new_id(), new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, 'm', 'C:/m', 0)",
        (root,),
    )
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, '', 'media')",
        (new_id(), root),
    )
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, 'Nadia Vance', 0)", (person,)
    )
    for asset, rel_path, archive in (
        (loose, "Orla Fennimore/a.jpg", None),
        (packed, "Orla Fennimore/s.zip/b.jpg", "Orla Fennimore/s.zip"),
    ):
        await temp_db.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, 'image', 0)",
            (asset, f"d-{asset}"),
        )
        await temp_db.execute(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, archive_rel_path,"
            " filename, status, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, ?, ?, 'f.jpg', 'present', 0, 0)",
            (new_id(), asset, root, rel_path, archive),
        )
        await temp_db.execute(
            "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
            " VALUES (?, ?, 'folder', 0)",
            (asset, person),
        )
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
        " created_at, person_id, attribution) VALUES (?, ?, 0, 0, 1, 1.0, 0, ?, 'matched')",
        (new_id(), packed, person),
    )

    given = await folder_given.given_by(temp_db, "folder")
    assert sorted(str(row["rel_path"]) for row in given) == [
        "Orla Fennimore/a.jpg",
        "Orla Fennimore/s.zip/b.jpg",
    ]
    zip_of = (root, "Orla Fennimore/s.zip")
    assert await folder_given.archives_of(temp_db, [loose, packed]) == {packed: {zip_of}}
    assert await folder_given.archives_with_a_face(temp_db, person) == {zip_of}
    assert await folder_given.root_folder_names(temp_db) == {root: "media"}
