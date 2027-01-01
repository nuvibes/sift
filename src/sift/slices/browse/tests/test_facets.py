# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response

from sift.kernel.access import Concealment, Role, Viewer
from sift.kernel.access.entity_facets import ENTITY_AMONG_MOST
from sift.kernel.ids import new_id
from sift.slices.auth import current_viewer
from sift.slices.browse.tests.conftest import (
    PASSWORD,
    Library,
    db_path,
    share,
    sign_in,
    write,
)
from sift.slices.stash_boxes.enrich import IMPORTED
from sift.testing.auth import establish_session

pytestmark = pytest.mark.integration


def _tag(client: TestClient, asset_id: str, name: str) -> str:
    tag_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO tags (id, name, created_at) VALUES (?, ?, ?)"
                " ON CONFLICT(name) DO NOTHING",
                (tag_id, name, 0),
            ),
            (
                "INSERT INTO asset_tags (asset_id, tag_id) SELECT ?, id FROM tags WHERE name = ?",
                (asset_id, name),
            ),
        ],
    )
    return tag_id


def _tag_id(client: TestClient, name: str) -> str:
    answer = client.get("/api/tags")
    assert answer.status_code == 200, answer.text
    found = [row["id"] for row in answer.json()["items"] if row["name"] == name]
    assert found, f"no tag called {name}"
    return str(found[0])


_HEADED = frozenset({"tags", "people", "sites", "collections", "photo_sets", "songs"})


def _column(client: TestClient, facet: str, **params: str) -> list[tuple[str, int]]:
    answer = client.get("/api/assets/facets", params={"facet": facet, **params})
    assert answer.status_code == 200, answer.text
    return [(row["value"], row["count"]) for row in answer.json()["values"]]


def _facets(client: TestClient, facet: str, **params: str) -> dict[str, int]:
    rows = _column(client, facet, **params)
    return {value: n for value, n in rows if facet not in _HEADED or value not in ("any", "none")}


def _heads(client: TestClient, facet: str, **params: str) -> dict[str, int]:
    return {value: n for value, n in _column(client, facet, **params) if value in ("any", "none")}


def _reachable(client: TestClient, **params: str) -> int:
    answer = client.get("/api/assets", params={"limit": "200", **params})
    assert answer.status_code == 200, answer.text
    return int(answer.json()["total"])


def test_a_guest_is_counted_what_a_guest_can_open(
    client: TestClient, library: Library, tmp_path: Path
) -> None:
    _tag(client, library.shared, "beach")
    _tag(client, library.private, "private-notes")

    sign_in(client, "admin")
    assert _facets(client, "tags") == {"beach": 1, "private-notes": 1}

    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    sign_in(client, "guest")

    counted = _facets(client, "tags")
    assert counted == {"beach": 1}, (
        "a guest was told about a tag they cannot reach anything through"
    )
    assert sum(counted.values()) == _reachable(client)


def test_a_count_never_exceeds_what_the_account_can_list(
    client: TestClient, library: Library
) -> None:
    _tag(client, library.shared, "beach")
    _tag(client, library.private, "beach")

    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    sign_in(client, "guest")

    counted = _facets(client, "tags")

    assert counted["beach"] == _reachable(client, q="tags:beach")


def test_hiding_something_takes_it_out_of_the_counts(client: TestClient, library: Library) -> None:
    _tag(client, library.shared, "beach")
    _tag(client, library.private, "beach")

    admin = sign_in(client, "admin")
    assert _facets(client, "tags") == {"beach": 2}

    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_user_state (asset_id, user_id, hidden, updated_at)"
                " VALUES (?, ?, 1, 0)"
                " ON CONFLICT(asset_id, user_id) DO UPDATE SET hidden = 1",
                (library.private, admin),
            )
        ],
    )

    assert _facets(client, "tags") == {"beach": 1}
    assert _facets(client, "tags")["beach"] == _reachable(client, q="tags:beach")


def test_a_concealed_name_is_absent_even_where_its_files_are_still_counted(
    client: TestClient, library: Library
) -> None:
    _tag(client, library.private, "private-notes")
    _tag(client, library.shared, "beach")
    user_id = sign_in(client, "admin")
    tag_id = _tag_id(client, "private-notes")

    def placeholder_viewer() -> Viewer:
        return Viewer(
            id=user_id, role=Role.ADMIN, show_hidden=False, concealment=Concealment.PLACEHOLDER
        )

    client.app.dependency_overrides[current_viewer] = placeholder_viewer  # type: ignore[attr-defined]
    try:
        write(
            db_path(client),
            [
                (
                    "INSERT INTO tag_user_state (tag_id, user_id, hidden, hidden_at, updated_at)"
                    " VALUES (?, ?, 1, 0, 0)",
                    (tag_id, user_id),
                )
            ],
        )

        counted = _facets(client, "tags")
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    assert "private-notes" not in counted
    assert counted == {"beach": 1}


def test_the_counts_are_narrowed_by_the_query_they_describe(
    client: TestClient, library: Library
) -> None:
    _tag(client, library.shared, "beach")
    _tag(client, library.private, "city")

    sign_in(client, "admin")

    assert _facets(client, "tags") == {"beach": 1, "city": 1}
    assert _facets(client, "tags", q="tags:beach") == {"beach": 1}


def test_has_and_no_lead_each_named_column_and_open_what_they_counted(
    client: TestClient, library: Library
) -> None:
    _tag(client, library.shared, "beach")
    _tag(client, library.shared, "None")
    sign_in(client, "admin")

    assert _column(client, "tags")[:2] == [("any", 1), ("none", 1)]
    assert _facets(client, "tags") == {"beach": 1}
    for facet in _HEADED:
        heads = _heads(client, facet)
        assert sum(heads.values()) == _reachable(client), facet
        for value, count in heads.items():
            assert _reachable(client, q=f"{facet}:{value}") == count, f"{facet}:{value}"
    assert _heads(client, "people") == {"none": 2}

    assert _heads(client, "tags", q="tags:beach") == {"any": 1}
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.private, guest)
    sign_in(client, "guest")
    assert _heads(client, "tags") == {"none": 1}


def test_a_facet_nobody_offers_is_refused(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    assert client.get("/api/assets/facets", params={"facet": "shoe_size"}).status_code == 422


def test_a_file_counts_once_however_many_values_it_carries(
    client: TestClient, library: Library
) -> None:
    _tag(client, library.shared, "beach")
    _tag(client, library.shared, "sunset")

    sign_in(client, "admin")

    counted = _facets(client, "tags")

    assert counted == {"beach": 1, "sunset": 1}


def test_seen_and_not_seen_are_counted_and_agree_with_the_filter(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    answer = client.post(
        f"/api/assets/{library.shared}/view", json={"watch_ms": 30_000, "position_ms": 0}
    )
    assert answer.status_code in {200, 204}, answer.text

    assert _facets(client, "viewed") == {"done": 1, "none": 1}

    assert _reachable(client, viewed="done") == 1
    assert _reachable(client, viewed="none") == 1
    assert _reachable(client, viewed="yes") == 1


def test_what_you_are_partway_through_is_its_own_answer_and_the_count_is_the_filter(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")

    write(
        db_path(client),
        [
            ("UPDATE assets SET duration_ms = 3600000 WHERE id = ?", (library.shared,)),
            (
                "INSERT INTO asset_user_state"
                " (asset_id, user_id, view_count, watched_ms, resume_ms, last_viewed_at,"
                " updated_at)"
                " VALUES (?, ?, 1, 1200000, 1200000, 1, 1)",
                (library.shared, admin),
            ),
        ],
    )

    assert _facets(client, "viewed") == {"continue": 1, "none": 1}

    assert _reachable(client, viewed="continue") == 1
    assert _reachable(client, q='viewed:"continue watching"') == 1
    assert _reachable(client, viewed="yes") == 1
    assert _reachable(client, viewed="any") == 1
    assert _reachable(client, viewed="done") == 0


def test_a_finished_video_is_not_something_to_continue(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")

    write(
        db_path(client),
        [
            ("UPDATE assets SET duration_ms = 3600000 WHERE id = ?", (library.shared,)),
            (
                "INSERT INTO asset_user_state"
                " (asset_id, user_id, view_count, watched_ms, resume_ms, last_viewed_at,"
                " completed_at, updated_at)"
                " VALUES (?, ?, 1, 3600000, 3599000, 1, 1, 1)",
                (library.shared, admin),
            ),
        ],
    )

    assert _facets(client, "viewed") == {"done": 1, "none": 1}
    assert _reachable(client, viewed="continue") == 0
    assert _reachable(client, viewed="done") == 1


def test_folders_are_counted_and_the_count_is_the_filter(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    assert _facets(client, "in") == {"clips": 2}
    assert _reachable(client, q='in:"clips"') == 2


def test_a_guest_is_counted_only_the_folders_they_can_reach(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    sign_in(client, "guest")

    assert _reachable(client) == 1
    assert _facets(client, "in") == {}
    assert _facets(client, "in", q="clip") == {}


def test_a_concealed_folder_is_absent_from_the_column(client: TestClient, library: Library) -> None:
    user_id = sign_in(client, "admin")

    def placeholder_viewer() -> Viewer:
        return Viewer(
            id=user_id, role=Role.ADMIN, show_hidden=False, concealment=Concealment.PLACEHOLDER
        )

    client.app.dependency_overrides[current_viewer] = placeholder_viewer  # type: ignore[attr-defined]
    try:
        write(
            db_path(client),
            [
                (
                    "INSERT INTO folder_user_state"
                    " (folder_id, user_id, hidden, hidden_at, updated_at)"
                    " VALUES (?, ?, 1, 0, 0)"
                    " ON CONFLICT(folder_id, user_id) DO UPDATE SET hidden = 1",
                    (library.folder, user_id),
                )
            ],
        )

        assert "clips" not in _facets(client, "in")
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def _nested(client: TestClient, library: Library) -> dict[str, str]:
    ids = {name: new_id() for name in ("Bunnies", "Images", "Videos", "Hutch")}
    folders = [
        (ids["Bunnies"], None, "Bunnies", "Bunnies"),
        (ids["Images"], ids["Bunnies"], "Bunnies/Images", "Images"),
        (ids["Videos"], ids["Bunnies"], "Bunnies/Videos", "Videos"),
        (ids["Hutch"], None, "Hutch", "Hutch"),
    ]
    copies = [
        (library.shared, "Images", "Bunnies/Images/a.mp4"),
        (library.private, "Videos", "Bunnies/Videos/b.mp4"),
        (library.shared, "Hutch", "Hutch/c.mp4"),
    ]
    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
                (folder_id, library.root, parent, rel_path, name),
            )
            for folder_id, parent, rel_path, name in folders
        ]
        + [
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), asset, library.root, ids[folder], rel_path, rel_path.rsplit("/")[-1]),
            )
            for asset, folder, rel_path in copies
        ],
    )
    return ids


def test_the_folder_box_finds_a_folder_holding_only_folders(
    client: TestClient, library: Library
) -> None:
    _nested(client, library)
    sign_in(client, "admin")

    assert _facets(client, "folder")["Bunnies"] == 2
    assert _column(client, "folder", match="unni") == [("Bunnies", 2)]
    assert _reachable(client, q='in:"Bunnies"') == 2
    assert _column(client, "folder", match="IMAGES") == [("Images", 1)]
    assert _column(client, "folder", match="hutch", media="image") == []
    assert _column(client, "folder", match="hutch", media="video") == [("Hutch", 1)]
    assert _column(client, "folder", match="nothing like it") == []
    assert _column(client, "folder", match=" ") == _column(client, "folder")


def test_the_folder_list_counts_what_choosing_a_name_returns(
    client: TestClient, library: Library
) -> None:
    ids = _nested(client, library)
    again = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
                (again, library.root, ids["Hutch"], "Hutch/Images", "Images"),
            ),
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), library.private, library.root, again, "Hutch/Images/d.mp4", "d.mp4"),
            ),
        ],
    )
    sign_in(client, "admin")

    listed = _facets(client, "folder")
    for name in ("Bunnies", "Images", "Hutch", "Videos"):
        assert listed[name] == dict(_column(client, "folder", match=name))[name]
        assert listed[name] == _reachable(client, q=f'in:"{name}"')
    assert listed["Bunnies"] == 2
    assert listed["Images"] == 2


def test_the_folder_box_tells_a_guest_only_the_folders_they_may_see(
    client: TestClient, library: Library
) -> None:
    ids = _nested(client, library)
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    shared = client.put(
        "/api/sharing",
        json={
            "object_type": "folder",
            "object_id": ids["Images"],
            "subject_user_id": guest,
            "effect": "share",
        },
    )
    assert shared.status_code == 200, shared.text
    sign_in(client, "guest")

    assert _column(client, "folder", match="imag") == [("Images", 1)]
    assert _column(client, "folder", match="bunnies") == []


def test_only_a_column_of_names_is_searched(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    refused = client.get("/api/assets/facets", params={"facet": "media", "match": "a"})
    assert refused.status_code == 422
    too_long = client.get("/api/assets/facets", params={"facet": "folder", "match": "a" * 101})
    assert too_long.status_code == 422


def _photo_set(client: TestClient, name: str, *asset_ids: str) -> str:
    set_id = new_id()
    made: list[tuple[str, tuple[object, ...]]] = [
        ("INSERT INTO photo_sets (id, name, created_at) VALUES (?, ?, 0)", (set_id, name))
    ]
    write(
        db_path(client),
        made
        + [
            ("INSERT INTO photo_set_items (photo_set_id, asset_id) VALUES (?, ?)", (set_id, one))
            for one in asset_ids
        ],
    )
    return set_id


def test_the_people_box_finds_a_person_below_the_values_held(
    client: TestClient, library: Library
) -> None:
    elina = _a_person(client, "Elina Sorrel")
    esme = _a_person(client, "Esme Wrenfield")
    for asset in (library.shared, library.private):
        _filed_by(client, asset, elina, None)
    _filed_by(client, library.private, esme, None)
    sign_in(client, "admin")

    assert _facets(client, "people", limit="1") == {elina: 2}
    assert _column(client, "people", match="wren", limit="1") == [(esme, 1)]
    assert _reachable(client, q=f"people:{esme}") == 1
    assert _column(client, "people", match="SORREL") == [(elina, 2)]
    assert _column(client, "people", match="e", limit="1") == [(elina, 2)]
    assert _column(client, "people", match="e", media="video") == [(elina, 2), (esme, 1)]
    assert _column(client, "people", match="wren", q=f"people:{elina}") == [(esme, 1)]
    assert _column(client, "people", match="wren", q="tags:any") == []
    assert _column(client, "people", match="nobody of that name") == []
    labels = client.get("/api/assets/facets", params={"facet": "people", "match": "wren"})
    assert labels.json()["values"][0]["label"] == "Esme Wrenfield"


def test_the_photo_sets_box_finds_a_set_below_the_values_held(
    client: TestClient, library: Library
) -> None:
    _photo_set(client, "dunes", library.shared, library.private)
    _photo_set(client, "harbour", library.private)
    _photo_set(client, "harbour", library.private, library.shared)
    _photo_set(client, "harbourside", library.shared)
    sign_in(client, "admin")

    assert _facets(client, "photo_sets", limit="1") == {"dunes": 2}
    assert _column(client, "photo_sets", match="RBOURS", limit="1") == [("harbourside", 1)]
    assert _column(client, "photo_sets", match="harb") == [("harbour", 2), ("harbourside", 1)]
    assert _reachable(client, q='photo_sets:"harbour"') == 2
    assert _column(client, "photo_sets", match="harb", media="video") == [
        ("harbour", 2),
        ("harbourside", 1),
    ]
    assert _column(client, "photo_sets", match="harb", q="photo_sets:dunes") == [
        ("harbour", 2),
        ("harbourside", 1),
    ]


def test_a_searched_column_tells_a_guest_only_the_names_they_may_see(
    client: TestClient, library: Library
) -> None:
    elina = _a_person(client, "Elina Sorrel")
    esme = _a_person(client, "Esme Wrenfield")
    _filed_by(client, library.shared, elina, None)
    _filed_by(client, library.private, esme, None)
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    sign_in(client, "guest")

    assert _column(client, "people", match="e") == [(elina, 1)]
    assert _column(client, "people", match="wren") == []
    assert _column(client, "people", match="wren", media="video") == []


def test_a_hidden_name_stays_out_of_the_search_with_hidden_shut(
    client: TestClient, library: Library
) -> None:
    _tag(client, library.private, "private-notes")
    _tag(client, library.shared, "private-beach")
    user_id = sign_in(client, "admin")
    write(
        db_path(client),
        [
            (
                "INSERT INTO tag_user_state (tag_id, user_id, hidden, hidden_at, updated_at)"
                " VALUES (?, ?, 1, 0, 0)",
                (_tag_id(client, "private-notes"), user_id),
            )
        ],
    )

    def viewer(show_hidden: bool) -> Viewer:
        return Viewer(
            id=user_id,
            role=Role.ADMIN,
            show_hidden=show_hidden,
            concealment=Concealment.PLACEHOLDER,
        )

    client.app.dependency_overrides[current_viewer] = lambda: viewer(False)  # type: ignore[attr-defined]
    try:
        shut = _column(client, "tags", match="private")
        shut_video = _column(client, "tags", match="private", media="video")
        shut_alone = _column(client, "tags", match="private", q="people:none")
        client.app.dependency_overrides[current_viewer] = lambda: viewer(True)  # type: ignore[attr-defined]
        opened = _column(client, "tags", match="notes")
        opened_alone = _column(client, "tags", match="notes", q="people:none")
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    assert shut == [("private-beach", 1)]
    assert shut_video == [("private-beach", 1)]
    assert shut_alone == [("private-beach", 1)]
    assert opened == [("private-notes", 1)]
    assert opened_alone == [("private-notes", 1)]


_RESTRICT_ITEM = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, 'item', ?, ?, 'restrict', 0)
ON CONFLICT DO NOTHING
"""


_SHARING_VALUES = ("shared", "restricted", "none")


def _restrict(client: TestClient, asset_id: str, user_id: str) -> None:
    write(db_path(client), [(_RESTRICT_ITEM, (new_id(), asset_id, user_id))])


def _another_guest(client: TestClient) -> str:
    user_id, _token, _csrf = establish_session(
        db_path(client), role="guest", username="browse-guest-two", password=PASSWORD
    )
    return user_id


def test_sharing_counts_what_was_decided_of_every_file(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    admin = sign_in(client, "admin")
    share(client, library.shared, guest)
    _restrict(client, library.private, guest)

    assert _facets(client, "sharing") == {"shared": 1, "restricted": 1}
    assert admin


def test_a_file_shared_with_several_people_counts_once(
    client: TestClient, library: Library
) -> None:
    first = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, first)
    share(client, library.shared, _another_guest(client))

    assert _facets(client, "sharing") == {"shared": 1, "none": 1}


def test_a_file_both_shared_and_withheld_is_under_both(
    client: TestClient, library: Library
) -> None:
    first = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, first)
    _restrict(client, library.shared, _another_guest(client))

    assert _facets(client, "sharing") == {"shared": 1, "restricted": 1, "none": 1}


def test_a_row_selects_exactly_the_files_it_counted(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)

    column = _facets(client, "sharing")
    assert set(column) == {"shared", "none"}
    for value, count in column.items():
        assert count == _reachable(client, q=f"sharing:{value}"), value


def test_a_press_in_the_sharing_sheet_moves_the_column_and_its_filters(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")

    def told() -> dict[str, int]:
        column = _facets(client, "sharing")
        walls = {one: _reachable(client, q=f"sharing:{one}") for one in _SHARING_VALUES}
        assert {one: files for one, files in walls.items() if files} == column
        return column

    def press(path: str, effect: str) -> None:
        grant = {
            "object_type": "item",
            "object_id": library.shared,
            "subject_user_id": guest,
            "effect": effect,
        }
        method = "PUT" if path == "/api/sharing" else "POST"
        pressed = client.request(method, path, json=grant)
        assert pressed.status_code < 300, pressed.text

    assert told() == {"none": 2}
    press("/api/sharing", "share")
    assert told() == {"none": 1, "shared": 1}
    press("/api/sharing", "restrict")
    assert told() == {"none": 1, "restricted": 1}
    press("/api/sharing/revoke", "restrict")
    press("/api/sharing/revoke", "share")
    assert told() == {"none": 2}


def test_not_rated_is_every_file_less_the_rated_ones(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    total = _reachable(client)
    assert _facets(client, "rating") == {"none": total}
    rated = client.put(f"/api/assets/{library.shared}/rating", json={"rating": 6})
    assert rated.status_code < 300, rated.text
    assert _facets(client, "rating") == {"none": total - 1, "6": 1}
    assert _reachable(client, q="rating:none") == total - 1


def _measured(client: TestClient, asset_id: str, width: int | None, height: int | None) -> None:
    write(
        db_path(client),
        [("UPDATE assets SET width = ?, height = ? WHERE id = ?", (width, height, asset_id))],
    )


def test_orientation_counts_the_three_ways_up_and_agrees_with_the_filter(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _measured(client, library.shared, 1920, 1080)
    _measured(client, library.private, 1080, 1920)

    assert _facets(client, "orientation") == {"landscape": 1, "portrait": 1}
    assert _reachable(client, orientation="portrait") == 1
    assert _reachable(client, orientation="tall") == 1


def test_a_square_picture_is_square_and_not_either_of_the_others(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _measured(client, library.shared, 1080, 1080)
    _measured(client, library.private, None, None)

    assert _facets(client, "orientation") == {"square": 1}
    assert _reachable(client, orientation="square") == 1


def test_a_file_never_measured_is_in_no_orientation(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _measured(client, library.shared, None, None)
    _measured(client, library.private, None, None)

    assert _facets(client, "orientation") == {}
    assert _reachable(client, orientation="landscape") == 0


def _a_person(client: TestClient, name: str) -> str:
    person_id = new_id()
    write(
        db_path(client),
        [("INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person_id, name))],
    )
    return person_id


def _filed_by(client: TestClient, asset_id: str, person_id: str, source: str | None) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, ?)",
                (asset_id, person_id, source),
            )
        ],
    )


def _face_matched(client: TestClient, asset_id: str, person_id: str, attribution: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
                " person_id, attribution, created_at) VALUES (?, ?, 0, 1000, 1, 0.9, ?, ?, 0)",
                (new_id(), asset_id, person_id, attribution),
            )
        ],
    )


def test_enriched_counts_each_author_and_agrees_with_the_filter(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    anna = _a_person(client, "Anna")
    _filed_by(client, library.shared, anna, "folder")
    _face_matched(client, library.private, anna, "matched")

    assert _facets(client, "enriched") == {"folder": 1, "faces": 1}
    assert _reachable(client, enriched="folder") == 1
    assert _reachable(client, enriched="faces") == 1
    assert _reachable(client, enriched="stash") == 0
    assert _reachable(client, enriched="any") == 2
    assert _reachable(client, enriched="none") == 0


def test_a_person_somebody_named_by_hand_enriched_nothing(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    anna = _a_person(client, "Anna")
    _filed_by(client, library.shared, anna, None)
    _face_matched(client, library.private, anna, "suggested")

    assert _facets(client, "enriched") == {"none": 2}
    assert _reachable(client, enriched="none") == 2


def test_a_stash_box_that_put_a_person_on_the_file_counts_as_the_stash_box(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    anna = _a_person(client, "Anna")
    _filed_by(client, library.shared, anna, IMPORTED)

    assert _facets(client, "enriched") == {"none": 2}
    assert _reachable(client, enriched="stash") == 1


def test_each_stash_box_counts_under_its_own_word_and_the_union_is_no_longer_a_row(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    anna = _a_person(client, "Anna")
    _filed_by(client, library.private, anna, IMPORTED)
    write(
        db_path(client),
        [
            (
                "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at)"
                " VALUES (?, ?, ?, ?, 0)",
                (box, name, f"https://{box}.test/graphql", slug),
            )
            for box, name, slug in (
                ("box-known", "FansDB", "fansdb"),
                ("box-nameless", "Somebody's Own", None),
            )
        ]
        + [
            (
                "INSERT INTO asset_stash_box_matches"
                " (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)"
                " VALUES (?, ?, 'remote', '[]', 'certain', ?, 0, 0)",
                (asset, box, state),
            )
            for asset, box, state in (
                (library.shared, "box-known", "applied"),
                (library.shared, "box-nameless", "applied"),
                (library.private, "box-known", "waiting"),
            )
        ],
    )

    assert _facets(client, "enriched") == {"fansdb": 1, "none": 1}
    assert _reachable(client, enriched="fansdb") == 1
    assert _reachable(client, enriched="stash") == 2
    assert _reachable(client, enriched="pmvstash") == 0


def test_a_file_two_authors_wrote_to_is_under_both_and_counts_once_each(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    anna = _a_person(client, "Anna")
    _filed_by(client, library.shared, anna, "folder")
    _face_matched(client, library.shared, anna, "confirmed")
    _face_matched(client, library.shared, anna, "matched")

    assert _facets(client, "enriched") == {"folder": 1, "faces": 1, "none": 1}
    assert _reachable(client, enriched="any") == 1


def test_a_guest_is_told_there_is_no_such_dimension(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    invented = client.get("/api/assets/facets", params={"facet": "shoe_size"})

    sign_in(client, "guest")
    refused = client.get("/api/assets/facets", params={"facet": "sharing"})

    assert refused.status_code == 422
    assert refused.status_code == invented.status_code


def test_the_file_itself_says_how_it_was_enriched_in_the_filters_own_words(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    anna = _a_person(client, "Anna")
    _filed_by(client, library.shared, anna, "folder")
    _face_matched(client, library.shared, anna, "matched")

    shared = client.get(f"/api/assets/{library.shared}")
    private = client.get(f"/api/assets/{library.private}")

    assert shared.status_code == 200
    assert shared.json()["enriched_by"] == [
        {"via": "faces", "name": None, "box": None},
        {"via": "folder", "name": None, "box": None},
    ]
    assert private.json()["enriched_by"] == []


def test_the_file_names_the_stash_box_that_recognised_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    for box_id, name, slug, decided in (
        ("older", "PMVStash", "pmvstash", 100),
        ("newer", "StashDB", None, 200),
    ):
        write(
            db_path(client),
            [
                (
                    "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at)"
                    " VALUES (?, ?, ?, ?, 0)",
                    (box_id, name, f"https://example.invalid/{box_id}", slug),
                ),
                (
                    "INSERT INTO asset_stash_box_matches (asset_id, box_id, remote_id, payload,"
                    " grade, state, found_at, decided_at)"
                    " VALUES (?, ?, 'remote', '[]', 'certain', 'applied', 0, ?)",
                    (library.shared, box_id, decided),
                ),
            ],
        )

    named = client.get(f"/api/assets/{library.shared}").json()["enriched_by"]

    assert named == [
        {"via": "stash", "name": "StashDB", "box": None},
        {"via": "stash", "name": "PMVStash", "box": "pmvstash"},
    ]

    write(
        db_path(client),
        [("DELETE FROM asset_stash_box_matches WHERE asset_id = ?", (library.shared,))],
    )
    _filed_by(client, library.shared, _a_person(client, "Anna"), IMPORTED)

    unnamed = client.get(f"/api/assets/{library.shared}").json()["enriched_by"]

    assert unnamed == [{"via": "stash", "name": None, "box": None}]


def _person_like(client: TestClient, name: str, **columns: object) -> str:
    person_id = _a_person(client, name)
    for column, value in columns.items():
        write(
            db_path(client),
            [(f"UPDATE people SET {column} = ? WHERE id = ?", (value, person_id))],  # noqa: S608
        )
    return person_id


def test_a_persons_word_is_counted_on_the_file_and_the_row_is_the_filter(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _filed_by(client, library.shared, _person_like(client, "Marlo Venn", hair_color="BLONDE"), None)
    _filed_by(client, library.private, _person_like(client, "Ivy Sarn", hair_color="RED"), None)

    assert _facets(client, "hair") == {"BLONDE": 1, "RED": 1}
    assert _reachable(client, q="hair:blonde") == 1
    assert _reachable(client, hair_colour="blonde") == 1
    assert _reachable(client, hair_color="blonde") == 1


def test_a_word_does_not_find_its_neighbour(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _filed_by(client, library.shared, _person_like(client, "Ivy Sarn", hair_color="RED"), None)

    assert _reachable(client, q="hair:blonde") == 0
    assert _reachable(client, q="hair:red") == 1


def test_two_people_of_one_kind_on_one_file_count_it_once(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _filed_by(client, library.shared, _person_like(client, "Marlo Venn", hair_color="BLONDE"), None)
    _filed_by(client, library.shared, _person_like(client, "Dell Quay", hair_color="BLONDE"), None)

    assert _facets(client, "hair") == {"BLONDE": 1}
    assert _reachable(client, q="hair:blonde") == 1


def test_every_word_a_person_carries_is_its_own_column(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    person = _person_like(
        client,
        "Marlo Venn",
        gender="FEMALE",
        eye_color="BROWN",
        ethnicity="ASIAN",
        country="US",
        breast_type="NATURAL",
    )
    _filed_by(client, library.shared, person, None)

    assert _facets(client, "gender") == {"FEMALE": 1}
    assert _facets(client, "eyes") == {"BROWN": 1}
    assert _facets(client, "ethnicity") == {"ASIAN": 1}
    assert _facets(client, "nationality") == {"US": 1}
    assert _facets(client, "breasts") == {"NATURAL": 1}
    assert _reachable(client, q="nationality:us") == 1
    assert _reachable(client, q="eyes:brown") == 1


def test_a_column_of_codes_is_searched_among_the_codes_its_names_match(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _filed_by(client, library.shared, _person_like(client, "Marlo Venn", country="US"), None)
    _filed_by(client, library.private, _person_like(client, "Dell Quay", country="FR"), None)

    def among(codes: list[str], **more: str) -> Response:
        params: dict[str, str | list[str]] = {"facet": "nationality", "among": codes, **more}
        answer: Response = client.get("/api/assets/facets", params=params)
        return answer

    found = among(["US", "UA"])
    assert found.status_code == 200, found.text
    assert [(one["value"], one["count"]) for one in found.json()["values"]] == [("US", 1)]
    assert [one["value"] for one in among(["US", "FR"], q="nationality:fr").json()["values"]] == [
        "FR"
    ]
    assert among(["US"], match="united").status_code == 422
    assert among(["US"], facet="tags").status_code == 422
    assert among(["US"] * (ENTITY_AMONG_MOST + 1)).status_code == 422


def test_a_band_row_returns_exactly_the_files_it_counted(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _filed_by(client, library.shared, _person_like(client, "Marlo Venn", height_cm=165), None)
    _filed_by(client, library.private, _person_like(client, "Dell Quay", height_cm=178), None)

    assert _facets(client, "height") == {"160-169": 1, "170-179": 1}
    assert _reachable(client, q="height:160-169") == 1
    assert _reachable(client, height_cm="170-179") == 1
    assert _reachable(client, q="height:165") == 0


def test_an_age_is_worked_out_from_a_birthdate_and_round_trips(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    born = "date('now', '-27 years')"
    person = _a_person(client, "Marlo Venn")
    write(
        db_path(client),
        [(f"UPDATE people SET birth_date = {born} WHERE id = ?", (person,))],  # noqa: S608
    )
    _filed_by(client, library.shared, person, None)

    assert _facets(client, "age") == {"27": 1}
    assert _reachable(client, q="age:27") == 1
    assert _reachable(client, q="age:28") == 0
    assert _reachable(client, q="age:25-29") == 1
    assert _reachable(client, q="age:30-34") == 0


def test_a_year_is_counted_off_the_files_own_date_and_round_trips(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    write(
        db_path(client),
        [
            ("UPDATE assets SET release_date = ? WHERE id = ?", ("2021-06-04", library.shared)),
            ("UPDATE assets SET release_date = ? WHERE id = ?", ("2019-01-30", library.private)),
        ],
    )

    assert _facets(client, "released") == {"2021": 1, "2019": 1}
    assert _reachable(client, q="released:2021") == 1
    assert _reachable(client, release_date="2019") == 1
    assert _reachable(client, q="-released:2021") == 1


def _site(client: TestClient, name: str, parent_id: str | None = None) -> str:
    site_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO sites (id, name, parent_id) VALUES (?, ?, ?)",
                (site_id, name, parent_id),
            )
        ],
    )
    return site_id


def _posted_on(client: TestClient, asset_id: str, site_id: str, name: str) -> None:
    username_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                (username_id, site_id, name),
            ),
            (
                "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                (asset_id, username_id),
            ),
        ],
    )


def _facet_rows(client: TestClient, facet: str) -> list[dict[str, object]]:
    answer = client.get("/api/assets/facets", params={"facet": facet})
    assert answer.status_code == 200, answer.text
    return list(answer.json()["values"])


def test_a_network_counts_every_label_under_it_and_carries_its_name(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    network = _site(client, "Tidecrest")
    label = _site(client, "Tidecrest Blue", network)
    _posted_on(client, library.shared, label, "one")
    _posted_on(client, library.private, network, "two")

    rows = _facet_rows(client, "network")

    assert rows == [{"value": network, "count": 2, "label": "Tidecrest"}]
    assert _reachable(client, q=f"network:{network}") == 2


def test_the_network_box_finds_a_network_by_its_name_and_counts_its_labels(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    network = _site(client, "Tidecrest")
    label = _site(client, "Tidecrest Blue", network)
    _posted_on(client, library.shared, label, "one")
    _posted_on(client, library.private, network, "two")

    found = client.get("/api/assets/facets", params={"facet": "network", "match": "DECR"})
    assert found.json()["values"] == [{"value": network, "count": 2, "label": "Tidecrest"}]
    assert _column(client, "network", match="blue") == []
    assert _column(client, "network", match="tide", media="video") == [(network, 2)]
    assert _column(client, "network", match="tide", media="image") == []
    assert _column(client, "sites", match="blue") == [("Tidecrest Blue", 1)]
    assert _column(client, "sites", match="blue", q="tags:none") == [("Tidecrest Blue", 1)]


def test_two_people_with_one_name_are_two_rows_each_counting_its_own_wall(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    busy = _a_person(client, "Esme Wrenfield")
    namesake = _a_person(client, "Esme Wrenfield")
    _filed_by(client, library.shared, busy, "folder")
    _filed_by(client, library.private, busy, "folder")
    _filed_by(client, library.private, namesake, "folder")

    rows = [row for row in _facet_rows(client, "people") if row["value"] not in ("any", "none")]

    assert rows == [
        {"value": busy, "count": 2, "label": "Esme Wrenfield"},
        {"value": namesake, "count": 1, "label": "Esme Wrenfield"},
    ]
    for row in rows:
        assert _reachable(client, people=str(row["value"])) == row["count"]


def test_a_site_with_nothing_within_it_is_no_network(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    alone = _site(client, "Harrowgate")
    _posted_on(client, library.shared, alone, "one")

    assert _facets(client, "network") == {}


def test_a_scalar_facet_carries_no_label(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _filed_by(client, library.shared, _person_like(client, "Marlo Venn", hair_color="BLONDE"), None)

    assert _facet_rows(client, "hair") == [{"value": "BLONDE", "count": 1, "label": None}]


@pytest.mark.parametrize("value", ["shared", "restricted", "none", "any"])
def test_a_guest_who_types_a_sharing_filter_is_shown_nothing(
    client: TestClient, library: Library, value: str
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    sign_in(client, "guest")
    assert _reachable(client) == 1
    assert _reachable(client, q=f"sharing:{value}") == 0


def test_a_guest_may_narrow_by_what_the_people_in_it_are_like(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    share(client, library.shared, guest)
    _filed_by(client, library.shared, _person_like(client, "Marlo Venn", hair_color="BLONDE"), None)
    _filed_by(client, library.private, _person_like(client, "Dell Quay", hair_color="BLONDE"), None)

    sign_in(client, "guest")
    assert _facets(client, "hair") == {"BLONDE": 1}
    assert _reachable(client, q="hair:blonde") == 1


_CLIP_EPOCH = 1_700_000_000


def _clip(
    client: TestClient,
    library: Library,
    *,
    duration_ms: int | None = None,
    shorter_side: int = 1080,
) -> str:
    asset_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO assets (id, identity, media_type, width, height, duration_ms,"
                " size_bytes, original_filename, added_at)"
                " VALUES (?, ?, 'video', ?, ?, ?, 14, ?, ?)",
                (
                    asset_id,
                    f"digest-{asset_id}",
                    shorter_side * 2,
                    shorter_side,
                    duration_ms,
                    f"{asset_id}.mp4",
                    _CLIP_EPOCH,
                ),
            ),
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), asset_id, library.root, library.folder, f"clips/{asset_id}", "x.mp4"),
            ),
        ],
    )
    return asset_id


def _opinion(
    client: TestClient,
    asset_id: str,
    user_id: str,
    *,
    last_viewed_at: int | None = None,
    resume_ms: int | None = None,
    completed_at: int | None = None,
) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_user_state (asset_id, user_id, view_count, watched_ms,"
                " resume_ms, last_viewed_at, completed_at, updated_at)"
                " VALUES (?, ?, 1, 0, ?, ?, ?, 0)",
                (asset_id, user_id, resume_ms, last_viewed_at, completed_at),
            )
        ],
    )


def _row_selects_what_it_counted(client: TestClient, facet: str) -> None:
    counted = dict(_column(client, facet))
    assert counted, f"the {facet} column produced no rows to check"
    for value, count in counted.items():
        assert _reachable(client, q=f"{facet}:{value}") == count, f"{facet}:{value}"


def test_every_duration_band_selects_exactly_what_it_counted(
    client: TestClient, library: Library
) -> None:
    for duration in (
        0,
        1,
        59_999,
        60_000,
        179_999,
        180_000,
        299_999,
        300_000,
        899_999,
        900_000,
        1_799_999,
        1_800_000,
        3_599_999,
        3_600_000,
        5_000_000,
    ):
        _clip(client, library, duration_ms=duration)

    sign_in(client, "admin")
    _row_selects_what_it_counted(client, "duration")


def test_every_resolution_band_selects_exactly_what_it_counted(
    client: TestClient, library: Library
) -> None:
    for side in (1, 479, 480, 719, 720, 1079, 1080, 1439, 1440, 2159, 2160, 4319, 4320, 8000):
        _clip(client, library, duration_ms=1000, shorter_side=side)

    sign_in(client, "admin")
    _row_selects_what_it_counted(client, "resolution")


def test_every_view_state_selects_exactly_what_it_counted(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    never = _clip(client, library, duration_ms=600_000)
    opened = _clip(client, library, duration_ms=600_000)
    finished = _clip(client, library, duration_ms=600_000)
    resuming = _clip(client, library, duration_ms=600_000)
    resuming_unseen = _clip(client, library, duration_ms=600_000)
    assert never

    _opinion(client, opened, admin, last_viewed_at=100)
    _opinion(client, finished, admin, last_viewed_at=100, completed_at=100)
    _opinion(client, resuming, admin, last_viewed_at=100, resume_ms=300_000)
    _opinion(client, resuming_unseen, admin, resume_ms=300_000)

    assert _facets(client, "viewed")["continue"] == 2
    _row_selects_what_it_counted(client, "viewed")


def _asked(client: TestClient, asset_id: str, *, at: int, found: bool) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT OR IGNORE INTO stash_boxes (id, name, endpoint, created_at)"
                " VALUES ('box-1', 'Quillbox', 'https://example.invalid/graphql', 0)",
                (),
            ),
            (
                "INSERT INTO stash_box_scans (asset_id, box_id, scanned_at, found)"
                " VALUES (?, 'box-1', ?, ?)",
                (asset_id, at, 1 if found else 0),
            ),
        ],
    )


def test_the_asks_column_counts_asks_and_not_enrichments(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _asked(client, library.shared, at=int(time.time()), found=False)

    assert _facets(client, "enrichment") == {"today": 1, "never": 1}
    _row_selects_what_it_counted(client, "enrichment")


def test_kept_local_counts_the_whole_rule_including_what_a_file_is_filed_under(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    site = new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO sites (id, name) VALUES (?, 'Quillhouse')", (site,)),
            (
                "INSERT INTO usernames (id, site_id, name, created_at)"
                " VALUES ('acct-1', ?, 'quillwright', 0)",
                (site,),
            ),
            (
                "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, 'acct-1')",
                (library.shared,),
            ),
            ("UPDATE sites SET keep_local = 1 WHERE id = ?", (site,)),
        ],
    )

    assert _facets(client, "enrichment") == {"local": 1, "never": 1}
    _row_selects_what_it_counted(client, "enrichment")


def _made(client: TestClient, statements: list[tuple[str, tuple[object, ...]]]) -> None:
    write(db_path(client), statements)


def test_created_counts_each_file_under_one_maker_and_the_row_is_the_filter(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    compressed = _clip(client, library, duration_ms=1)
    edited = _clip(client, library, duration_ms=1)
    fetched = _clip(client, library, duration_ms=1)
    swapped = _clip(client, library, duration_ms=1)
    found_again = _clip(client, library, duration_ms=1)
    event = new_id()
    _made(
        client,
        [
            (
                "INSERT INTO produced_files (id, asset_id, operation, produced_at)"
                " VALUES (?, ?, 'compress', 0)",
                (new_id(), compressed),
            ),
            (
                "INSERT INTO produced_files (id, asset_id, operation, produced_at)"
                " VALUES (?, ?, 'trim', 0)",
                (new_id(), edited),
            ),
            (
                "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at)"
                " VALUES (?, 'https://example.invalid/one', ?, 'done', ?, ?)",
                (new_id(), new_id(), fetched, _CLIP_EPOCH - 5),
            ),
            (
                "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at)"
                " VALUES (?, 'https://example.invalid/two', ?, 'done', ?, ?)",
                (new_id(), new_id(), found_again, _CLIP_EPOCH + 3600),
            ),
            (
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " verb, actor_kind, actor_id) VALUES (?, 'ledger', '', '', '{}', 0, 'added',"
                " 'sift', 'swap')",
                (event,),
            ),
            (
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
                " VALUES (?, 'asset', ?)",
                (event, swapped),
            ),
        ],
    )

    assert _facets(client, "created") == {
        "compress": 1,
        "edit": 1,
        "download": 1,
        "swap": 1,
        "library": 3,
    }
    _row_selects_what_it_counted(client, "created")
    assert _reachable(client, q="created_by:download") == 1


def test_favorites_loops_left_out_and_photo_sets_count_and_each_row_is_the_filter(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    album = new_id()
    _made(
        client,
        [
            (
                "INSERT INTO asset_user_state (asset_id, user_id, favorite, updated_at)"
                " VALUES (?, ?, 1, 0)",
                (library.shared, admin),
            ),
            (
                "INSERT INTO loops (id, asset_id, start_ms, end_ms, created_at)"
                " VALUES (?, ?, 0, 1000, 0)",
                (new_id(), library.private),
            ),
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, at)"
                " VALUES (?, 'thumbnails', 'unreadable', 'no frame', 0)",
                (library.private,),
            ),
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, at, transient)"
                " VALUES (?, 'faces', 'busy', 'try again', 0, 1)",
                (library.shared,),
            ),
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, at)"
                " VALUES (?, 'probe', 'unreadable', 'no header', 0)",
                (library.shared,),
            ),
            (
                "INSERT INTO photo_sets (id, name, created_at) VALUES (?, 'Shoreline', 0)",
                (album,),
            ),
            (
                "INSERT INTO photo_set_items (photo_set_id, asset_id) VALUES (?, ?)",
                (album, library.shared),
            ),
        ],
    )

    assert _facets(client, "fav") == {"yes": 1, "no": 1}
    assert _facets(client, "loops") == {"any": 1, "none": 1}
    assert _facets(client, "left_out") == {"thumbnails": 1}
    assert _facets(client, "photo_sets") == {"Shoreline": 1}
    for facet in ("fav", "loops", "left_out", "photo_sets"):
        _row_selects_what_it_counted(client, facet)


def test_an_o_count_is_one_row_per_number_and_each_row_is_the_filter(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    _made(
        client,
        [
            (
                "INSERT INTO asset_user_state (asset_id, user_id, o_count, updated_at)"
                " VALUES (?, ?, 3, 0)",
                (library.shared, admin),
            )
        ],
    )

    assert _facets(client, "o_count") == {"0": 1, "3": 1}
    _row_selects_what_it_counted(client, "o_count")
    assert _reachable(client, q="o_count:2..4") == 1
