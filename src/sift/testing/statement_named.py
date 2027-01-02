# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from sift.testing.fixture_library import FixtureLibrary
from sift.testing.library import seed_claim


@dataclass(frozen=True)
class Named:
    folder: str
    person: str
    tag: str
    photo_set: str
    unscanned: str
    claim: str


OWN_TAG_EVERY = 8
_OWN_TAGGED = (
    ("SELECT id FROM people ORDER BY id", "INSERT INTO person_tags VALUES (?, ?, 0)"),
    ("SELECT id FROM sites ORDER BY id", "INSERT INTO site_tags VALUES (?, ?, 0)"),
    ("SELECT id FROM collections ORDER BY id", "INSERT INTO collection_tags VALUES (?, ?, 0)"),
    ("SELECT id FROM photo_sets ORDER BY id", "INSERT INTO photo_set_tags VALUES (?, ?, 0)"),
)
_ONE_FOLDER = """
SELECT f.name FROM folders f
 WHERE NOT EXISTS (SELECT 1 FROM folders o WHERE o.id <> f.id AND instr(o.name, f.name) > 0)
 ORDER BY (SELECT COUNT(*) FROM asset_locations l WHERE l.folder_id = f.id) DESC, f.id
 LIMIT 1
"""
_NAME_OF = {
    "person": "SELECT name FROM people WHERE id = ?",
    "tag": "SELECT name FROM tags WHERE id = ?",
    "photo_set": "SELECT name FROM photo_sets WHERE id = ?",
}
_UNSCANNED = (
    "SELECT a.id FROM assets a WHERE NOT EXISTS"
    " (SELECT 1 FROM face_scans f WHERE f.asset_id = a.id) ORDER BY a.id LIMIT 1"
)


CLAIM = "01HX0000000000000000000C01"
GROUPS = ("01HX0000000000000000000G01", "01HX0000000000000000000G02")
_UNDER = (
    "SELECT DISTINCT l.asset_id FROM folder_ancestry an"
    " JOIN asset_locations l ON l.folder_id = an.folder_id"
    " WHERE an.ancestor_id = ? ORDER BY l.asset_id LIMIT 3"
)
_A_GROUP = (
    "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
    " VALUES (?, 'open', X'0000803F', ?, 0, 0)"
)
_A_SCAN = (
    "INSERT INTO face_scans (asset_id, status, depth, coverage, frames_sampled, track_count,"
    " identified_count, detector, recognizer, settings_digest, scanned_at)"
    " VALUES (?, 'none_identified', 'fast', 1.0, 1, 1, 0, 'fixture', 'fixture', 'fixture', 0)"
    " ON CONFLICT(asset_id) DO NOTHING"
)
_A_FACE = (
    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, pile_id,"
    " created_at) VALUES (?, ?, 0, 0, 1, 0.8, ?, 0)"
)


def _faces_under(connection: sqlite3.Connection, lib: FixtureLibrary) -> None:
    files = [row[0] for row in connection.execute(_UNDER, (lib.folder,))]
    assert len(files) == 3, "the walk's folder holds fewer than three files"
    first, second = GROUPS
    connection.executemany(_A_GROUP, [(first, 2), (second, 1)])
    connection.executemany(_A_SCAN, [(one,) for one in files])
    connection.executemany(
        _A_FACE,
        [
            (f"01HX0000000000000000000F0{n}", one, pile)
            for n, (one, pile) in enumerate(zip(files, (first, first, second), strict=True))
        ],
    )


def named(db_path: Path, lib: FixtureLibrary) -> Named:
    connection = sqlite3.connect(db_path)
    try:
        with connection:
            for listed, insert in _OWN_TAGGED:
                ids = [row[0] for row in connection.execute(listed)]
                connection.executemany(insert, [(one, lib.tag) for one in ids[::OWN_TAG_EVERY]])
            _faces_under(connection, lib)
        asked = {"person": lib.person, "tag": lib.tag, "photo_set": lib.photo_set}
        names = {
            kind: quote(str(connection.execute(sql, (asked[kind],)).fetchone()[0]))
            for kind, sql in _NAME_OF.items()
        }
        folder = quote(str(connection.execute(_ONE_FOLDER).fetchone()[0]))
        unscanned = str(connection.execute(_UNSCANNED).fetchone()[0])
    finally:
        connection.close()
    seed_claim(db_path, CLAIM, folder_id=lib.folder)
    return Named(folder=folder, unscanned=unscanned, claim=CLAIM, **names)
