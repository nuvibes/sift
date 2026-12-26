# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two filters of the file wall on the walls of things: Added, a span over when a thing was
created, on every wall; and Asked a stash-box, bands over when a box was last read for it, on the
People, Sites and Tags walls. Neither lets a guest count what they may not see."""

from __future__ import annotations

import time
from datetime import date

import pytest
from fastapi.testclient import TestClient

from sift.kernel.when import day_bounds
from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    share,
    sign_in,
    write,
)

#: Every wall of things, by the path of its list.
WALLS = ("people", "sites", "tags", "collections", "photo-sets", "songs")

_CREATED = "UPDATE people SET created_at = ? WHERE id = ?"
_BOX = "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at) VALUES (?, ?, ?, ?, 0)"
_LINK = (
    "INSERT INTO person_stash_box_links (person_id, box_id, remote_id, payload, fetched_at)"
    " VALUES (?, 'box-fans', ?, '{}', ?)"
)


def _ids(client: TestClient, noun: str, **params: object) -> list[str]:
    response = client.get(f"/api/{noun}", params={"limit": "50", **params})
    assert response.status_code == 200, response.text
    return sorted(one["id"] for one in response.json()["items"])


def _facets(client: TestClient, noun: str, facet: str, **params: object) -> list[tuple[str, int]]:
    response = client.get(f"/api/{noun}/facets", params={"facet": facet, **params})
    assert response.status_code == 200, response.text
    return sorted((one["value"], one["count"]) for one in response.json()["values"])


def _noon(day: str) -> int:
    start, end = day_bounds(date.fromisoformat(day))
    return (start + end) // 2


@pytest.mark.parametrize("noun", WALLS)
def test_every_wall_of_things_narrows_by_added_and_never_counts_it(
    client: TestClient, noun: str
) -> None:
    """Each wall and its counts take the span; asked as a column of its own it is refused."""
    sign_in(client)
    assert _ids(client, noun, added="2020-01-01..2020-01-31") == []
    assert _facets(client, f"{noun}", "rating", added="2020-01-01..") == []
    refused = client.get(f"/api/{noun}/facets", params={"facet": "added"})
    assert refused.status_code == 422, refused.text


def test_added_is_a_span_of_days_on_the_servers_clock(client: TestClient, library: Library) -> None:
    """Both ends are whole days and either may be open; an unreadable span matches nothing; a
    guest's wall and counts hold only the people they may see."""
    sign_in(client)
    early, late, hidden = (
        make_person(client, name) for name in ("Neve Arbor", "Wren Halloway", "Cass Ivory")
    )
    assign(client, [library.shared], [early, late])
    assign(client, [library.private], [hidden])
    write(
        db_path(client),
        [
            (_CREATED, (_noon("2026-03-01"), early)),
            (_CREATED, (_noon("2026-05-20"), late)),
            (_CREATED, (_noon("2026-03-02"), hidden)),
        ],
    )

    assert _ids(client, "people", added="2026-03-01..2026-03-02") == sorted([early, hidden])
    assert _ids(client, "people", added="2026-03-01") == [early]
    assert _ids(client, "people", added="2026-05-01..") == [late]
    assert _ids(client, "people", added="..2026-03-01") == [early]
    assert _ids(client, "people", added="1969-01-01..2026-03-01") == [early]
    assert _ids(client, "people", added="not a day") == []
    # Repeated, as every facet is, each span is an "or".
    assert _ids(client, "people", added=["2026-03-01", "2026-05-20"]) == sorted([early, late])

    guest = sign_in(client, "guest")
    sign_in(client)
    share(client, library.shared, guest)
    sign_in(client, "guest")
    assert _ids(client, "people", added="2026-03-01..2026-03-02") == [early]
    assert _facets(client, "people", "fav", added="2026-03-01..2026-03-02") == [("no", 1)]


@pytest.mark.parametrize("span", ["2026-02-31", "2026-02-01..2026-02-31", "2026-13-01.."])
def test_added_on_a_day_no_calendar_has_matches_nobody(client: TestClient, span: str) -> None:
    """Written as a day is, so it is told from words only by asking the calendar."""
    sign_in(client)
    one = make_person(client, "Neve Arbor")
    write(db_path(client), [(_CREATED, (_noon("2026-02-10"), one))])
    assert _ids(client, "people", added="2026-02-01..2026-02-28") == [one]

    assert _ids(client, "people", added=span) == []
    assert _facets(client, "people", "fav", added=span) == []


def test_asked_a_stash_box_bands_a_person_by_the_last_box_read(
    client: TestClient, library: Library
) -> None:
    """Today, this week, this month or older, by the newest link; a person no box knows is in no
    band; a guest counts only the people they may see."""
    sign_in(client)
    today, month, never, hidden = (
        make_person(client, name)
        for name in ("Neve Arbor", "Wren Halloway", "Cass Ivory", "Juno Pell")
    )
    assign(client, [library.shared], [today, month, never])
    assign(client, [library.private], [hidden])
    now = int(time.time())
    write(
        db_path(client),
        [
            (_BOX, ("box-fans", "FansDB", "https://fans.test/graphql", "fansdb")),
            (_LINK, (today, "r1", now - 3600)),
            (_LINK, (month, "r2", now - 10 * 86400)),
            (_LINK, (hidden, "r3", now - 3600)),
        ],
    )

    assert _facets(client, "people", "enrichment") == [("month", 1), ("today", 2)]
    assert _ids(client, "people", enrichment="today") == sorted([today, hidden])
    assert _ids(client, "people", enrichment="-today") == sorted([month, never])

    guest = sign_in(client, "guest")
    sign_in(client)
    share(client, library.shared, guest)
    sign_in(client, "guest")
    assert _facets(client, "people", "enrichment") == [("month", 1), ("today", 1)]
    assert _ids(client, "people", enrichment="today") == [today]


@pytest.mark.parametrize("noun", ["sites", "tags"])
def test_sites_and_tags_are_banded_by_when_a_box_was_asked(client: TestClient, noun: str) -> None:
    """The other two walls a box describes answer the same column; nothing linked, nothing in it."""
    sign_in(client)
    assert _facets(client, noun, "enrichment") == []
    assert _ids(client, noun, enrichment="today") == []


@pytest.mark.parametrize("noun", ["collections", "photo-sets", "songs"])
def test_a_wall_no_box_describes_refuses_asked_a_stash_box(client: TestClient, noun: str) -> None:
    sign_in(client)
    refused = client.get(f"/api/{noun}/facets", params={"facet": "enrichment"})
    assert refused.status_code == 422, refused.text
