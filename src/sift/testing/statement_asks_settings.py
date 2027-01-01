# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3
from collections.abc import Mapping

from sift.testing.fixture_library import FixtureLibrary

Read = tuple[str, str, str]

_EVERY = 50
_PAGE = "limit=50&offset=0"

_SAVED = """
INSERT INTO save_log (id, user_id, asset_id, saved_at)
SELECT 'V' || substr(id, 2), ?, id, rowid FROM assets WHERE rowid % ? = 0
"""
_WAITING = """
INSERT INTO stash_waiting (id, run, kind, stash_id, read_at, user_id, label, label_key, package)
SELECT 'T' || substr(a.id, 2), r.current, 'file', a.rowid, 0, ?, 'Fixture ' || a.rowid,
       'fixture ' || a.rowid, '{}'
  FROM assets a CROSS JOIN stash_waiting_run r WHERE a.rowid % ? = 0
"""
_ITS_FILE = """
INSERT INTO stash_waiting_files (waiting_id, position, path)
SELECT id, 0, 'D:/fixture/' || stash_id || '.mp4' FROM stash_waiting
"""


def seed(connection: sqlite3.Connection, lib: FixtureLibrary) -> None:
    connection.execute(_SAVED, (lib.admin, _EVERY))
    connection.execute(_WAITING, (lib.admin, _EVERY))
    connection.execute(_ITS_FILE)


def settings(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    asked = {
        "GET /api/auth/failed": "/api/auth/failed",
        "GET /api/auth/sessions": "/api/auth/sessions",
        "GET /api/jobs/glance": "/api/jobs/glance",
        "GET /api/jobs/rebuild-previews": "/api/jobs/rebuild-previews",
        "GET /api/jobs/rebuild-thumbnails": "/api/jobs/rebuild-thumbnails",
        "GET /api/photo-sets/zips": f"/api/photo-sets/zips?folder={lib.folder}",
        "GET /api/save-log": f"/api/save-log?{_PAGE}",
        "GET /api/stash-migration/waiting": f"/api/stash-migration/waiting?{_PAGE}",
        "GET /api/tidy/{name}/files gone": "/api/tidy/gone-files/files?limit=50",
        "GET /api/watermarks/status": "/api/watermarks/status",
    }
    return [("admin", label, path) for label, path in asked.items()]


def kept_out(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    return [
        ("admin", f"GET /api/swap/keep-out {kind}", f"/api/swap/keep-out/{kind}/{one}")
        for kind, one in (
            ("asset", lib.asset),
            ("person", lib.person),
            ("site", lib.site),
            ("tag", lib.tag),
        )
    ]


AREAS = (settings, kept_out)
