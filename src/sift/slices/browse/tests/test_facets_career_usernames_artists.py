# SPDX-License-Identifier: AGPL-3.0-or-later
"""Three columns of the file wall read through what a file carries: Career start through the
people on it, Usernames through what it is filed under, Artists through its song. Each row selects
what it counted, the searched column finds a name past the rows shown, and a guest is never
offered, counted or matched a value that sits only on a file they may not open."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.browse.tests.conftest import Library, db_path, share, sign_in, write

pytestmark = pytest.mark.integration


def _column(client: TestClient, facet: str, **params: str) -> dict[str, int]:
    answer = client.get("/api/assets/facets", params={"facet": facet, **params})
    assert answer.status_code == 200, answer.text
    return {row["value"]: row["count"] for row in answer.json()["values"]}


def _reachable(client: TestClient, q: str) -> int:
    answer = client.get("/api/assets", params={"limit": "200", "q": q})
    assert answer.status_code == 200, answer.text
    return int(answer.json()["total"])


def _person(client: TestClient, asset_id: str, name: str, year: int) -> None:
    person = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO people (id, name, created_at, career_start_year) VALUES (?, ?, 0, ?)",
                (person, name, year),
            ),
            ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset_id, person)),
        ],
    )


def _filed(client: TestClient, asset_id: str, name: str) -> None:
    site, username = new_id(), new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO sites (id, name) VALUES (?, ?)", (site, f"{name} site")),
            (
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                (username, site, name),
            ),
            (
                "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                (asset_id, username),
            ),
        ],
    )


def _sung(client: TestClient, asset_id: str, artist: str) -> None:
    song, credited = new_id(), new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO songs (id, name, created_at) VALUES (?, ?, 0)", (song, f"{artist} song")),
            (
                "INSERT INTO artists (id, name, created_at) VALUES (?, ?, 0)",
                (credited, artist),
            ),
            (
                "INSERT INTO song_artists (song_id, artist_id, position) VALUES (?, ?, 0)",
                (song, credited),
            ),
            ("INSERT INTO song_files (asset_id, song_id) VALUES (?, ?)", (asset_id, song)),
        ],
    )


def _as_guest(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    sign_in(client, "guest")


def test_career_start_counts_what_the_filter_returns(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _person(client, library.shared, "Marlo Venn", 2015)
    _person(client, library.private, "Ivy Sarn", 2019)

    assert _column(client, "career") == {"2015": 1, "2019": 1}
    assert _reachable(client, "career:2015") == 1
    assert _reachable(client, "career_start:2019") == 1
    assert _reachable(client, "career:15") == 0

    _as_guest(client, library)
    # The 2019 start is only on a file this guest may not open: neither offered nor found.
    assert _column(client, "career") == {"2015": 1}
    assert _reachable(client, "career:2019") == 0


def test_usernames_are_searched_by_name_and_kept_to_the_guests_files(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _filed(client, library.shared, "harbourlights")
    _filed(client, library.private, "harbourmoon")

    assert _column(client, "usernames") == {"harbourlights": 1, "harbourmoon": 1}
    assert _column(client, "usernames", match="MOON") == {"harbourmoon": 1}
    assert _reachable(client, "usernames:harbourmoon") == 1
    assert _reachable(client, "usernames:HARBOURMOON") == 1
    assert _reachable(client, "usernames:harbour") == 0

    _as_guest(client, library)
    assert _column(client, "usernames") == {"harbourlights": 1}
    assert _column(client, "usernames", match="moon") == {}
    assert _reachable(client, "usernames:harbourmoon") == 0


def test_artists_are_searched_by_name_and_kept_to_the_guests_files(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _sung(client, library.shared, "Tamsin Rowe")
    _sung(client, library.private, "Orrin Vale")

    assert _column(client, "artists") == {"Tamsin Rowe": 1, "Orrin Vale": 1}
    assert _column(client, "artists", match="orrin") == {"Orrin Vale": 1}
    assert _reachable(client, 'artists:"orrin vale"') == 1
    assert _reachable(client, 'artist:"Tamsin Rowe"') == 1

    _as_guest(client, library)
    assert _column(client, "artists") == {"Tamsin Rowe": 1}
    assert _column(client, "artists", match="orrin") == {}
    assert _reachable(client, 'artists:"Orrin Vale"') == 0
