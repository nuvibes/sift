# SPDX-License-Identifier: AGPL-3.0-or-later
"""More areas of the statement ledger's walk (`statement_asks`): the list of each kind of thing in
its orders, typed into, opened at one of them, narrowed by its Filter panel and by another thing.

People are asked every order and every pick, as the one list that grows with the library; the
others only what each reads in its own way.
"""

from __future__ import annotations

from collections.abc import Mapping

from sift.kernel.access import ENTITY_SORT_KEYS
from sift.testing.fixture_library import FixtureLibrary

#: Who asks, what the ask is called, and its path.
Read = tuple[str, str, str]

#: The shortest page a list opens on, so none is asked for more than its own screen asks.
_PAGE = "limit=16&offset=0"

#: The orders read from more than the list's own row and its kept counts.
_JOINED = ("edited", "favorite")

#: One value of each part of the Filter panel that takes the same words on every list.
_PICKED: Mapping[str, str] = {
    "added": "1970-01-01..",
    "cover": "yes",
    "created": "sift",
    "fav": "no",
    "rating": "none",
}
_BOXED: Mapping[str, str] = {"enriched": "none", "enrichment": "week", "linked": "no"}
#: And each kind's own, by its path.
_OWN: Mapping[str, Mapping[str, str]] = {
    "people": {
        **_PICKED,
        **_BOXED,
        "age": "20-30",
        "gender": "female",
        "tags": "any",
        "usernames": "yes",
    },
    "sites": {"enriched": "none", "tags": "any", "usernames": "yes"},
    "tags": {"enriched": "none", "category": "action"},
    "collections": {"mine": "no", "tags": "any"},
    "photo-sets": {"tags": "any"},
    "songs": {"rating": "none"},
}
#: What else each list is narrowed by: the things on the same files.
_BESIDE: Mapping[str, tuple[str, ...]] = {
    "people": ("tag", "site", "collection", "photo_set", "song", "with_person"),
    "sites": ("person", "tag", "collection", "photo_set", "song"),
    "tags": ("person", "site", "collection", "photo_set", "song"),
    "collections": ("person", "tag", "site", "photo_set", "song"),
    "photo-sets": ("person", "tag", "site"),
    "songs": ("person", "tag", "site", "collection"),
}


def _ones(lib: FixtureLibrary) -> dict[str, str]:
    """One of each kind, by the word a list is narrowed with."""
    return {
        "person": lib.person,
        "with_person": lib.person,
        "tag": lib.tag,
        "site": lib.site,
        "collection": lib.collection,
        "photo_set": lib.photo_set,
        "song": lib.song,
    }


def lists(lib: FixtureLibrary, _names: Mapping[str, str]) -> list[Read]:
    """Every kind's list, past the page it opens on."""
    ones = _ones(lib)
    opened = {
        "people": lib.person,
        "sites": lib.site,
        "tags": lib.tag,
        "collections": lib.collection,
        "photo-sets": lib.photo_set,
        "songs": lib.song,
    }
    found: list[Read] = []
    for path, beside in _BESIDE.items():
        sorts = sorted(ENTITY_SORT_KEYS) if path == "people" else _JOINED
        asked = {f"by {sort}": f"sort={sort}" for sort in sorts}
        asked["typed"] = "prefix=ix&anywhere=true"
        asked["from"] = f"from={opened[path]}&sort=largest"
        asked |= {f"picked {key}": f"{key}={value}" for key, value in _OWN[path].items()}
        asked |= {f"beside {key}": f"{key}={ones[key]}" for key in beside}
        found += [
            (who, f"GET /api/{path} {label}", f"/api/{path}?{more}&{_PAGE}")
            for who in ("admin", "guest")
            for label, more in asked.items()
        ]
        found.append(
            ("admin", f"GET /api/{path} picked sharing", f"/api/{path}?sharing=shared&{_PAGE}")
        )
        found += [
            (
                who,
                f"GET /api/{path}/facets beside {beside[0]}",
                f"/api/{path}/facets?facet=cover&{beside[0]}={ones[beside[0]]}",
            )
            for who in ("admin", "guest")
        ]
    return found


AREAS = (lists,)
