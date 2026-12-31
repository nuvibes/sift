# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rest of what the statement ledger's walk asks, an area at a time: every read a page of it
makes past its opening one, with the rows each needs to reach its statements.

Not asked: a route that hands over a file's own bytes, since the made library has no files and a
refusal prices nothing; and a file picked at random, whose steps are the pick's own. `OWED` names
the reads that cost the library today, left out until each is mended.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import quote

from sift.testing import (
    statement_asks_kept,
    statement_asks_lists,
    statement_asks_settings,
    statement_asks_things,
    statement_asks_tools,
)
from sift.testing.fixture_library import FixtureLibrary

#: Who asks, what the ask is called, and its path.
Read = tuple[str, str, str]

_GROUP = "01HX0000000000000000000M00"
_MADE_GROUP = "INSERT INTO acl_groups VALUES (?, 'Fixture group', 'fixture group', 0)"
_IN_GROUP = "INSERT INTO acl_group_members VALUES (?, ?, 0)"
#: What the member already holds, but whole library folders, given by the group too: nobody is
#: shown a file more or less, so the stored answers stand and every other figure of the walk with it.
_GROUPS_GRANTS = """
INSERT INTO acl_group_grants
SELECT ?, object_type, object_id, effect, 0, id FROM acl_grants
 WHERE subject_user_id = ? AND object_type <> 'root' AND object_id IS NOT NULL
"""
_GIVEN_BY_IT = """
INSERT INTO acl_grants_by_group
SELECT id FROM acl_grants
 WHERE subject_user_id = ? AND object_type <> 'root' AND object_id IS NOT NULL
"""
_SAVED = """
INSERT INTO saved_searches (id, user_id, kind, name, query, created_at)
VALUES (?, ?, 'asset', 'Fixture search', 'media:video', 0)
"""

_PAGE = "limit=50&offset=0"

_EVERY_PERSON = "reads every person for one page's answer"
_EVERY_REFERENCE = "reads every picture kept of everybody's face"
_PERSONS_ROWS = "reads every row of the person's for one page of them"
_PLACES_ABOVE = "SQLite reads every folder to find the few above one"

#: Reads the walk would fail on growth or on a table read end to end, each with what it costs. A
#: price of its own would call the cost settled; asked, they would hold every other read up. One is
#: taken out as its statement is mended, and the walk asks it from then on.
OWED: Mapping[str, str] = {
    "admin GET /api/sharing/sources folder": _PLACES_ABOVE,
    "admin GET /api/sharing/sources item": _PLACES_ABOVE,
    "guest GET /api/assets/{id}/history": _PLACES_ABOVE,
    "guest GET /api/assets/{id}/similar": "lists every file the guest is shown before it compares",
    **{
        f"{who} GET {label}": why
        for who in ("admin", "guest")
        for label, why in (
            ("/api/search/named", _EVERY_PERSON),
            ("/api/search/suggest person", _EVERY_PERSON),
            ("/api/search/suggest tag", _EVERY_PERSON),
            ("/api/search/suggest people: typed", _EVERY_PERSON),
            ("/api/people/facets tags", _EVERY_PERSON),
            ("/api/people/facets rating", _EVERY_PERSON),
            ("/api/people/facets fav", _EVERY_PERSON),
            ("/api/people/{id}/history", _PERSONS_ROWS),
        )
    },
    "admin GET /api/faces/known": _EVERY_PERSON,
    "admin GET /api/faces/known typed": _EVERY_PERSON,
    "admin GET /api/faces/settings": _EVERY_REFERENCE,
    **statement_asks_kept.OWED,
    **statement_asks_things.OWED,
    **statement_asks_tools.OWED,
}


def _things(lib: FixtureLibrary) -> dict[str, str]:
    """One of everything that can be shared, by its kind."""
    return {
        "root": lib.root,
        "folder": lib.folder,
        "item": lib.asset,
        "tag": lib.tag,
        "person": lib.person,
        "collection": lib.collection,
        "site": lib.site,
        "photo_set": lib.photo_set,
        "song": lib.song,
    }


def seed(db_path: Path, lib: FixtureLibrary) -> None:
    """A group a guest holds grants through, and a saved search of the admin's and of a guest's."""
    member = lib.guests[2]
    connection = sqlite3.connect(db_path)
    try:
        with connection:
            connection.execute(_MADE_GROUP, (_GROUP,))
            connection.execute(_IN_GROUP, (_GROUP, member))
            connection.execute(_GROUPS_GRANTS, (_GROUP, member))
            connection.execute(_GIVEN_BY_IT, (member,))
            for at, who in enumerate((lib.admin, lib.guests[0]), start=1):
                connection.execute(_SAVED, (f"01HX0000000000000000000S0{at}", who))
            statement_asks_kept.seed(connection, lib)
            statement_asks_settings.seed(connection, lib)
            statement_asks_things.seed(connection, lib)
            statement_asks_tools.seed(connection, lib)
    finally:
        connection.close()


def sharing(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """The Sharing pages: who is shown one of each kind, through what, and what each guest and
    group is shown."""
    found = [
        ("admin", "GET /api/sharing/users", "/api/sharing/users"),
        ("admin", "GET /api/sharing/groups", "/api/sharing/groups"),
        ("admin", "GET /api/sharing/groups/{id}", f"/api/sharing/groups/{_GROUP}"),
        (
            "admin",
            "GET /api/sharing/groups/{id}/things",
            f"/api/sharing/groups/{_GROUP}/things?{_PAGE}",
        ),
        (
            "admin",
            "GET /api/sharing/groups/{id}/losing",
            f"/api/sharing/groups/{_GROUP}/losing?{_PAGE}",
        ),
        ("admin", "GET /api/sharing/granted", f"/api/sharing/granted?user={lib.guests[0]}"),
        (
            "admin",
            "GET /api/sharing/granted in a group",
            f"/api/sharing/granted?user={lib.guests[2]}",
        ),
        ("admin", "GET /api/sharing global", "/api/sharing?object_type=global"),
        (
            "guest",
            "GET /api/sharing/hidden-by item",
            f"/api/sharing/hidden-by?object_type=item&object_id={lib.guest_asset}",
        ),
    ]
    for kind, one in _things(lib).items():
        of = f"object_type={kind}&object_id={one}"
        found += [
            ("admin", f"GET /api/sharing{route} {kind}", f"/api/sharing{route}?{of}")
            for route in ("", "/sources", "/groups/on", "/hidden-by")
        ]
        if kind != "item":
            found.append(
                ("guest", f"GET /api/sharing/hidden-by {kind}", f"/api/sharing/hidden-by?{of}")
            )
    for kind in ("root", "folder", "person", "tag", "collection", "site"):
        for effect in ("share", "restrict"):
            found.append(
                (
                    "admin",
                    f"GET /api/sharing/granted/things {kind} {effect}",
                    f"/api/sharing/granted/things?user={lib.guests[0]}"
                    f"&kind={kind}&effect={effect}&{_PAGE}",
                )
            )
    return found


def search(lib: FixtureLibrary, names: Mapping[str, str]) -> list[Read]:
    """The search box: saved searches, what it suggests for a word and for each field, and the
    names of what a search already holds."""
    asked = {
        "GET /api/search/saved": "/api/search/saved",
        "GET /api/search/suggest": "/api/search/suggest?q=",
        "GET /api/search/suggest person": f"/api/search/suggest?q={names['person'][:4]}",
        "GET /api/search/suggest tag": f"/api/search/suggest?q={names['tag'][:3]}",
        "GET /api/search/named": "/api/search/named?q="
        + "{}{}%22 {}{}%22".format(
            quote('people:"'), names["person"], quote('tags:"'), names["tag"]
        ),
        "GET /api/search/parse": "/api/search/parse?q=" + quote("media:video fav:yes word"),
    }
    for field, typed in (
        ("people", names["person"][:4]),
        ("tags", names["tag"][:3]),
        ("in", names["folder"][:4]),
        ("sites", ""),
        ("collections", ""),
        ("photo_sets", ""),
        ("songs", ""),
        ("username", ""),
        ("media", ""),
    ):
        asked[f"GET /api/search/suggest {field}:"] = (
            f"/api/search/suggest?q={field}:&field={field}&prefix="
        )
        if typed:
            asked[f"GET /api/search/suggest {field}: typed"] = (
                f"/api/search/suggest?q=x&field={field}&prefix={typed}"
            )
    for kind, one in _things(lib).items():
        if kind not in ("root", "folder", "item"):
            asked[f"GET /api/search/names-now {kind}"] = (
                f"/api/search/names-now?kind={kind}&id={one}"
            )
    return [(who, label, path) for who in ("admin", "guest") for label, path in asked.items()]


def assets(lib: FixtureLibrary, names: Mapping[str, str]) -> list[Read]:
    """A file's own page past its first reads: its History, its lookalikes and where it is."""
    found = []
    for who, one, video in (
        ("admin", lib.asset, lib.video),
        ("guest", lib.guest_asset, lib.guest_video),
    ):
        asked = {
            "GET /api/assets/{id}/history": f"/api/assets/{one}/history?offset=0&limit=50",
            "GET /api/assets/{id}/similar": f"/api/assets/{one}/similar",
            "GET /api/assets/{id}/hls/master.m3u8": f"/api/assets/{video}/hls/master.m3u8",
            "GET /api/assets/{id}/hls/index.m3u8": f"/api/assets/{video}/hls/index.m3u8",
        }
        if who == "admin":
            asked["GET /api/assets/{id}/where"] = f"/api/assets/{one}/where"
        found += [(who, label, path) for label, path in asked.items()]
    return found


def people(lib: FixtureLibrary, names: Mapping[str, str]) -> list[Read]:
    """The People page's Filter panel, and a person's page past its first read."""
    asked = {
        **{
            f"GET /api/people/facets {facet}": f"/api/people/facets?facet={facet}"
            for facet in ("tags", "rating", "fav")
        },
        "GET /api/people/resolve": f"/api/people/resolve?term={names['person']}",
        "GET /api/people/{id}/history": f"/api/people/{lib.person}/history?offset=0&limit=50",
        **{
            f"GET /api/people/{{id}}/{part}": f"/api/people/{lib.person}/{part}"
            for part in ("aliases", "links", "notes", "recognition", "tags")
        },
    }
    found = [(who, label, path) for who in ("admin", "guest") for label, path in asked.items()]
    found.append(("admin", "GET /api/people/facets sharing", "/api/people/facets?facet=sharing"))
    return found


#: The areas asked with the screens, before the presses.
AREAS = (
    sharing,
    search,
    assets,
    people,
    *statement_asks_kept.AREAS,
    *statement_asks_things.AREAS,
    *statement_asks_lists.AREAS,
    *statement_asks_settings.AREAS,
    *statement_asks_tools.AREAS,
)


def reads(lib: FixtureLibrary, names: Mapping[str, str]) -> list[Read]:
    return _paid([read for area in AREAS for read in area(lib, names)])


def _paid(asked: list[Read]) -> list[Read]:
    """What is asked today: everything but the reads owed a mend."""
    return [read for read in asked if f"{read[0]} {read[1]}" not in OWED]


def faces(lib: FixtureLibrary, names: Mapping[str, str]) -> list[Read]:
    """The Faces pages, which answer only where recognition can run."""
    pile = names["pile"]
    page = "limit=24&offset=0"
    asked = {
        "GET /api/faces/fingerprints/offers": "/api/faces/fingerprints/offers",
        "GET /api/faces/fingerprints/waiting": "/api/faces/fingerprints/waiting",
        "GET /api/faces/groups": f"/api/faces/groups?status=open&{page}",
        "GET /api/faces/groups/{id}": f"/api/faces/groups/{pile}?{page}",
        "GET /api/faces/groups/{id}/tracks": f"/api/faces/groups/{pile}/tracks",
        "GET /api/faces/identified/people/{id}": (
            f"/api/faces/identified/people/{lib.person}?{page}"
        ),
        "GET /api/faces/known": f"/api/faces/known?{page}",
        "GET /api/faces/known typed": f"/api/faces/known?q={names['person'][:4]}&{page}",
        **{
            f"GET /api/faces/{part}": f"/api/faces/{part}"
            for part in (
                "packs",
                "references/strength",
                "settings",
                "starters",
                "subscriptions",
                "work-left",
            )
        },
    }
    return _paid([("admin", label, path) for label, path in asked.items()])
