# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping

from sift.testing.fixture_library import FixtureLibrary

Read = tuple[str, str, str]

_ACT = "01HX0000000000000000000A0{}"
_MADE_ACT = """
INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at,
                                 object_kind, object_id, touched)
VALUES (?, 'things', ?, 'Decided', 'Decided.', '{}', 0, ?, ?, ?)
"""
_ABOUT = "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id) VALUES (?, ?, ?)"
_EVERY = 50
_MORE_ABOUT = """
INSERT OR IGNORE INTO workbench_decision_subjects (decision_id, kind, subject_id)
SELECT d.id, t.key, t.value FROM workbench_decisions d CROSS JOIN json_each(?) t
 WHERE d.rowid % ? = 0
"""

_PANELS: Mapping[str, tuple[str, ...]] = {
    "collections": ("cover", "created", "fav", "mine", "rating", "tags"),
    "photo-sets": ("cover", "created", "fav", "rating", "tags"),
    "songs": ("artists", "cover", "created", "fav", "rating"),
    "sites": (
        "cover",
        "created",
        "enriched",
        "fav",
        "linked",
        "parent",
        "rating",
        "tags",
        "usernames",
    ),
    "tags": ("category", "cover", "created", "enriched", "fav", "linked", "parent", "rating"),
}

OWED: Mapping[str, str] = {
    f"{who} GET /api/{path}/{{id}}/history": "reads every row of the thing's for one page of them"
    for who in ("admin", "guest")
    for path in _PANELS
}


def _things(lib: FixtureLibrary) -> dict[str, tuple[str, str]]:
    return {
        "collections": ("collection", lib.collection),
        "photo-sets": ("photo_set", lib.photo_set),
        "songs": ("song", lib.song),
        "sites": ("site", lib.site),
        "tags": ("tag", lib.tag),
    }


def _acts(lib: FixtureLibrary) -> dict[str, tuple[str, str, str]]:
    return {
        path: (_ACT.format(at), kind, one)
        for at, (path, (kind, one)) in enumerate(_things(lib).items())
    }


def seed(connection: sqlite3.Connection, lib: FixtureLibrary) -> None:
    connection.execute(_MORE_ABOUT, (json.dumps(dict(_things(lib).values())), _EVERY))
    files = sorted({lib.asset, lib.video, lib.guest_asset})
    for act, kind, one in _acts(lib).values():
        connection.execute(_MADE_ACT, (act, lib.admin, kind, one, len(files)))
        connection.executemany(_ABOUT, [(act, "asset", file) for file in files])


def things(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    parts = {
        "collections": ("", "/items?limit=60&offset=0", "/made-by", "/tags"),
        "photo-sets": ("", "/made-by", "/tags"),
        "songs": ("", "/made-by"),
        "sites": ("", "/tags"),
    }
    found = []
    for path, (act, _, one) in _acts(lib).items():
        for part in parts.get(path, ()):
            label = f"GET /api/{path}/{{id}}{part.partition('?')[0]}"
            found += [(who, label, f"/api/{path}/{one}{part}") for who in ("admin", "guest")]
        history = f"/api/{path}/{one}/history"
        found += [
            (who, f"GET /api/{path}/{{id}}/history", f"{history}?offset=0&limit=50")
            for who in ("admin", "guest")
        ]
        if path == "tags":
            files, asks = "GET /api/ledger/{act}/files", f"/api/ledger/{act}/files?limit=50"
        else:
            files, asks = f"GET /api/{path}/{{id}}/history/{{act}}/files", f"{history}/{act}/files"
        found.append(("admin", files, asks))
    return found


def panels(_lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    return [
        (who, f"GET /api/{path}/facets {facet}", f"/api/{path}/facets?facet={facet}")
        for who in ("admin", "guest")
        for path, facets in _PANELS.items()
        for facet in (*facets, *(("sharing",) if who == "admin" else ()))
    ]


AREAS = (things, panels)
