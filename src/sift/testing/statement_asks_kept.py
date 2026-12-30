# SPDX-License-Identifier: AGPL-3.0-or-later
"""More areas of the statement ledger's walk (`statement_asks`): Loops, what is stored twice, the
stash-boxes, Import and Backup.

Not asked: a route that puts its question to a stash-box, which the walk has none of.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping

from sift.kernel.records import FoundRecord, Subject
from sift.slices.stash_boxes.adapter import as_json
from sift.testing.fixture_library import FixtureLibrary

_BOX = "01HX0000000000000000000B01"
_LOOP = "01HX0000000000000000000L01"
_GUESTS_LOOP = "01HX0000000000000000000L02"

#: A row for each so many of a library's files or names, so each list grows with the library.
_EVERY = 50

_MADE_BOX = (
    "INSERT INTO stash_boxes (id, name, endpoint, created_at)"
    " VALUES (?, 'Fixture box', 'https://stash-box.invalid/graphql', 0)"
)
_MADE_LOOP = (
    "INSERT INTO loops (id, asset_id, start_ms, end_ms, name, created_by, created_at)"
    " VALUES (?, ?, 0, 1000, 'Fixture loop', ?, 0)"
)
_MORE_LOOPS = """
INSERT INTO loops (id, asset_id, start_ms, end_ms, name, created_by, created_at)
SELECT 'L' || substr(id, 2), id, 0, 1000, 'Fixture loop', ?, 0 FROM assets WHERE rowid % ? = 0
"""
_TAGGED_LOOPS = "INSERT INTO loop_tags (loop_id, tag_id, added_at) SELECT id, ?, 0 FROM loops"
_SECOND_COPIES = """
INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename, status,
                             first_seen_at, last_seen_at)
SELECT 'C' || substr(id, 2), asset_id, root_id, folder_id, rel_path || '.second',
       filename || '.second', status, 0, 0
  FROM asset_locations WHERE asset_id IN (SELECT value FROM json_each(?))
"""
_MATCHED = """
INSERT INTO asset_stash_box_matches
       (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)
SELECT id, ?, 'r' || rowid, ?, 'certain', ?, 0, ? FROM assets WHERE rowid % ? = ?
"""
_LINKED = {
    Subject.PERSON: "INSERT INTO person_stash_box_links SELECT id, ?, 'r' || rowid, ?, 0"
    " FROM people WHERE rowid % 4 = 0 OR id = ?",
    Subject.SITE: "INSERT INTO site_stash_box_links SELECT id, ?, 'r' || rowid, ?, 0"
    " FROM sites WHERE rowid % 4 = 0 OR id = ?",
    Subject.TAG: "INSERT INTO tag_stash_box_links SELECT id, ?, 'r' || rowid, ?, 0"
    " FROM tags WHERE rowid % 4 = 0 OR id = ?",
}
_UNDECIDED = """
INSERT INTO stash_box_undecided (subject, local_id, candidates, seen_at)
SELECT 'person', id, 2, 0 FROM people WHERE rowid % 4 = 1
"""

#: Who asks, what the ask is called, and its path.
Read = tuple[str, str, str]

_PAGE = "limit=50&offset=0"

_EVERY_LOOP = "reads every Loop for one page of them"
_EVERY_ANSWER = "reads every answer the stash-boxes gave for one page of them"

#: This module's part of `statement_asks.OWED`.
OWED: Mapping[str, str] = {
    **{
        f"{who} GET /api/loops{narrowed}": _EVERY_LOOP
        for who in ("admin", "guest")
        for narrowed in ("", " from", " called", " person", " tag", " site", " collection")
    },
    "admin GET /api/stash-boxes/matches": _EVERY_ANSWER,
    "admin GET /api/stash-boxes/matches answered": _EVERY_ANSWER,
    "admin GET /api/stash-boxes/linked": _EVERY_ANSWER,
    "admin GET /api/stash-boxes/linked person": _EVERY_ANSWER,
    "admin GET /api/stash-boxes/undecided": "reads every undecided name for one page of them",
    "admin GET /api/stash-boxes/disagreements": "works out every linked record's differences",
    "admin GET /api/importing/build": "counts what each pass has left by reading every file",
}


def _answer(subject: Subject) -> str:
    """What the box is held to have said of one thing."""
    return as_json(
        [
            FoundRecord(
                source_id=_BOX,
                remote_id="r1",
                subject=subject,
                name="Fixture answer",
                fields={},
                confidence=1.0,
                refs={},
            )
        ]
    )


def seed(connection: sqlite3.Connection, lib: FixtureLibrary) -> None:
    """A stash-box with what it said of a share of the library, loops, and files stored twice."""
    connection.execute(_MADE_BOX, (_BOX,))
    for subject, one in (
        (Subject.PERSON, lib.person),
        (Subject.SITE, lib.site),
        (Subject.TAG, lib.tag),
    ):
        connection.execute(_LINKED[subject], (_BOX, _answer(subject), one))
    said = _answer(Subject.ASSET)
    connection.execute(_MATCHED, (_BOX, said, "waiting", None, _EVERY, 1))
    connection.execute(_MATCHED, (_BOX, said, "applied", 0, _EVERY, 2))
    connection.execute(_UNDECIDED)
    connection.execute(_MADE_LOOP, (_LOOP, lib.video, lib.admin))
    connection.execute(_MADE_LOOP, (_GUESTS_LOOP, lib.guest_video, lib.guests[0]))
    connection.execute(_MORE_LOOPS, (lib.admin, _EVERY))
    connection.execute(_TAGGED_LOOPS, (lib.tag,))
    # A few at any size: many in one write are a large move, which every later read would wait out.
    connection.execute(_SECOND_COPIES, (json.dumps([lib.asset, lib.video, lib.guest_asset]),))


def loops(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """The Loops page as it opens, sorted, searched and narrowed, and one Loop."""
    found = []
    for who, one, video in (
        ("admin", _LOOP, lib.video),
        ("guest", _GUESTS_LOOP, lib.guest_video),
    ):
        asked = {
            "GET /api/loops": f"/api/loops?{_PAGE}",
            "GET /api/loops from": f"/api/loops?{_PAGE}&from={one}",
            "GET /api/loops called": f"/api/loops?{_PAGE}&called=fixture",
            "GET /api/loops of a file": f"/api/loops?{_PAGE}&asset_id={video}",
            "GET /api/loops person": f"/api/loops?{_PAGE}&person={lib.person}",
            "GET /api/loops tag": f"/api/loops?{_PAGE}&tag={lib.tag}",
            "GET /api/loops site": f"/api/loops?{_PAGE}&site={lib.site}",
            "GET /api/loops collection": f"/api/loops?{_PAGE}&collection={lib.collection}",
            "GET /api/loops/{id}": f"/api/loops/{one}",
            "GET /api/loops/{id}/tags": f"/api/loops/{one}/tags",
        }
        found += [(who, label, path) for label, path in asked.items()]
    return found


def stored_twice(_lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """Files kept in more than one place, by hand and by the automatic rule."""
    asked = {
        "GET /api/reclaim": f"/api/reclaim?{_PAGE}",
        "GET /api/reclaim/automatic": f"/api/reclaim/automatic?{_PAGE}",
        "GET /api/reclaim/automatic/count": "/api/reclaim/automatic/count",
    }
    return [("admin", label, path) for label, path in asked.items()]


def stash_boxes(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """What the stash-boxes said, as Sift kept it: what waits, what is linked, and one record's."""
    asked = {
        "GET /api/stash-boxes/matches": f"/api/stash-boxes/matches?{_PAGE}",
        "GET /api/stash-boxes/matches answered": (
            f"/api/stash-boxes/matches?state=answered&{_PAGE}"
        ),
        "GET /api/stash-boxes/matches of a file": (
            f"/api/stash-boxes/matches?asset={lib.asset}&{_PAGE}"
        ),
        "GET /api/stash-boxes/linked": f"/api/stash-boxes/linked?{_PAGE}",
        "GET /api/stash-boxes/linked person": f"/api/stash-boxes/linked?subject=person&{_PAGE}",
        "GET /api/stash-boxes/undecided": f"/api/stash-boxes/undecided?{_PAGE}",
        "GET /api/stash-boxes/creator-sites": f"/api/stash-boxes/creator-sites?{_PAGE}",
        "GET /api/stash-boxes/disagreements": "/api/stash-boxes/disagreements",
    }
    for kind, one in (("person", lib.person), ("site", lib.site), ("tag", lib.tag)):
        for part in ("links", "record", "enrichment", "disagreements"):
            asked[f"GET /api/stash-boxes/{part}/{{id}} {kind}"] = (
                f"/api/stash-boxes/{part}/{kind}/{one}"
            )
    return [("admin", label, path) for label, path in asked.items()]


def import_and_backup(_lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """Import's settings and the Backup page."""
    return [
        ("admin", f"GET {path}", path)
        for path in (
            "/api/importing/build",
            "/api/importing/folders",
            "/api/importing/run-now",
            "/api/backup/contents",
            "/api/backup/kept",
            "/api/backup/schedule",
            "/api/backup/unmarked",
        )
    ]


AREAS = (loops, stored_twice, stash_boxes, import_and_backup)
