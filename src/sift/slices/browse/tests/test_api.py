# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import AssetFilter, Concealment, Role, Viewer
from sift.kernel.access.repository.asset_orders import ordering_for
from sift.kernel.access.repository.assets import DEFAULT_SORT, RELEVANCE, SIMILARITY
from sift.kernel.content import DerivativeKind
from sift.kernel.jobs.failure_words import VERDICT_WORDS
from sift.kernel.mp4 import NEEDS_REPAIR_BYTES
from sift.slices.auth import current_viewer
from sift.slices.browse.tests.conftest import (
    Library,
    db_path,
    give_derivative,
    share,
    sign_in,
    write,
)
from sift.slices.performance import REPAIR_PLAYBACK_KEY
from sift.slices.search.filter_fields import MAX_TERMS
from sift.testing.auth import TEST_PIN, give_pin, hide_for_caller

pytestmark = [pytest.mark.integration]


def test_the_pin_orders_a_wall_that_asks_for_it_and_no_other(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    plain = [item["id"] for item in client.get("/api/assets").json()["items"]]
    assert len(plain) == 2
    last = plain[-1]

    assert client.put(f"/api/assets/{last}/pin", json={"pinned": True}).status_code == 200

    assert [item["id"] for item in client.get("/api/assets").json()["items"]] == plain

    floated = client.get("/api/assets", params={"pinned_first": True}).json()["items"]
    assert [item["id"] for item in floated] == [last, plain[0]]
    assert floated[0]["pinned"] is True

    anchored = client.get("/api/assets", params={"pinned_first": True, "from": last}).json()[
        "items"
    ]
    assert anchored[0]["id"] == last


def test_the_pins_are_read_first_and_the_rest_of_the_page_walks_the_index(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    plain = [item["id"] for item in client.get("/api/assets").json()["items"]]
    last = plain[-1]
    assert client.put(f"/api/assets/{last}/pin", json={"pinned": True}).status_code == 200

    first = client.get("/api/assets", params={"pinned_first": True, "limit": 1}).json()
    second = client.get(
        "/api/assets", params={"pinned_first": True, "limit": 1, "offset": 1}
    ).json()

    assert [item["id"] for item in first["items"]] == [last]
    assert [item["id"] for item in second["items"]] == [plain[0]]
    assert first["total"] == second["total"] == len(plain)
    assert client.put(f"/api/assets/{last}/pin", json={"pinned": False}).status_code == 200
    unpinned = client.get("/api/assets", params={"pinned_first": True}).json()["items"]
    assert [item["id"] for item in unpinned] == plain


def test_a_page_narrowed_by_a_value_nobody_could_act_on_says_so(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    page = client.get("/api/assets", params={"q": "rating:4+x"}).json()
    assert page["total"] == 0 and page["items"] == []
    assert page["problems"] == [
        {
            "field": "rating",
            "value": "4+x",
            "reason": "a rating is a number of stars",
            "kind": "value",
        }
    ]
    assert client.get("/api/assets").json()["problems"] == []


def test_the_admin_sees_the_whole_library(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    body = client.get("/api/assets").json()

    assert {item["id"] for item in body["items"]} == {library.shared, library.private}
    assert body["total"] == 2


def test_a_guest_sees_nothing_until_something_is_shared(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "guest")
    body = client.get("/api/assets").json()

    assert body["items"] == []
    assert body["total"] == 0


def test_a_guest_sees_only_what_was_shared_and_the_total_agrees(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    body = client.get("/api/assets").json()
    assert [item["id"] for item in body["items"]] == [library.shared]
    assert body["total"] == 1, "the total counted rows the viewer cannot see"


def test_the_page_can_be_ordered_and_an_unknown_order_is_refused(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    az = [
        item["id"] for item in client.get("/api/assets", params={"sort": "name_az"}).json()["items"]
    ]
    za = [
        item["id"] for item in client.get("/api/assets", params={"sort": "name_za"}).json()["items"]
    ]

    assert az == [library.private, library.shared]
    assert za == list(reversed(az))

    default = client.get("/api/assets").json()["items"]
    assert {item["id"] for item in default} == {library.shared, library.private}

    assert client.get("/api/assets", params={"sort": "by-vibes"}).status_code == 422


def test_favorites_can_be_ordered_by_when_each_heart_was_pressed(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    def wall(order: str) -> list[str]:
        answer = client.get("/api/assets", params={"fav": "yes", "sort": order})
        assert answer.status_code == 200, answer.text
        return [item["id"] for item in answer.json()["items"]]

    client.put(f"/api/assets/{library.shared}/favorite", json={"favorite": True})
    client.put(f"/api/assets/{library.private}/favorite", json={"favorite": True})
    assert wall("favorited") == [library.private, library.shared]
    assert wall("favorited_oldest") == [library.shared, library.private]

    client.put(f"/api/assets/{library.shared}/favorite", json={"favorite": False})
    client.put(f"/api/assets/{library.shared}/favorite", json={"favorite": True})
    assert wall("favorited") == [library.shared, library.private]
    assert wall("favorited_oldest") == [library.private, library.shared]


def test_which_shuffle_is_a_parameter_the_edge_bounds(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    assert client.get("/api/assets", params={"sort": "random", "seed": -1}).status_code == 422
    assert (
        client.get("/api/assets", params={"sort": "random", "seed": 2_147_483_647}).status_code
        == 422
    )

    seeded = client.get("/api/assets", params={"sort": "random", "seed": 2_147_483_646})
    assert seeded.status_code == 200
    assert {item["id"] for item in seeded.json()["items"]} == {library.shared, library.private}

    stale = client.get("/api/assets", params={"sort": "name_az", "seed": 4242})
    assert stale.status_code == 200
    assert [item["id"] for item in stale.json()["items"]] == [library.private, library.shared]


def test_a_shuffled_page_names_its_width_and_a_later_one_takes_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    def width(**sent: object) -> object:
        answer = client.get("/api/assets", params={"sort": "random", "seed": 7, **sent})
        assert answer.status_code == 200
        return answer.json()["shuffle_width"]

    first = width()
    assert isinstance(first, int)
    assert width(shuffle_width=20, offset=1) == 20
    assert width(shuffle_width=64) == 31
    assert client.get("/api/assets", params={"shuffle_width": 65}).status_code == 422
    plain = client.get("/api/assets", params={"sort": "name_az", "shuffle_width": 20})
    assert plain.json()["shuffle_width"] is None


def test_the_page_is_bounded(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    assert client.get("/api/assets", params={"limit": 0}).status_code == 422
    assert client.get("/api/assets", params={"offset": -1}).status_code == 422
    assert client.get("/api/assets", params={"from": "x", "near": -1}).status_code == 422
    assert client.get("/api/assets", params={"limit": 10_000}).status_code == 422


def test_paging_walks_the_library_without_repeating_itself(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    first = client.get("/api/assets", params={"limit": 1, "offset": 0}).json()
    second = client.get("/api/assets", params={"limit": 1, "offset": 1}).json()

    assert len(first["items"]) == len(second["items"]) == 1
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert first["total"] == second["total"] == 2


def test_a_page_past_the_end_still_reports_the_real_total(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    body = client.get("/api/assets", params={"limit": 10, "offset": 99}).json()

    assert body["items"] == []
    assert body["total"] == 2


def test_a_page_asked_for_its_rows_alone_counts_nothing_past_them(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    counted = client.get("/api/assets", params={"limit": 1}).json()
    alone = client.get("/api/assets", params={"limit": 1, "counted": "false"}).json()

    assert [item["id"] for item in alone["items"]] == [item["id"] for item in counted["items"]]
    assert counted["total"] == 2
    assert alone["total"] == 1


def test_a_page_starts_where_the_link_says(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    second = client.get("/api/assets", params={"limit": 1, "offset": 1}).json()["items"][0]["id"]

    body = client.get("/api/assets", params={"limit": 1, "from": second}).json()

    assert [item["id"] for item in body["items"]] == [second]
    assert body["offset"] == 1


def test_the_offset_that_comes_back_is_where_it_actually_started(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    last = client.get("/api/assets", params={"limit": 1, "offset": 1}).json()["items"][0]["id"]

    assert client.get("/api/assets", params={"from": last}).json()["offset"] == 1


def test_a_link_to_a_file_that_has_gone_opens_at_the_top(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    body = client.get("/api/assets", params={"from": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}).json()

    assert body["offset"] == 0
    assert len(body["items"]) == 2


def test_a_link_to_a_file_this_viewer_may_not_see_opens_at_the_top(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    private = client.get("/api/assets", params={"from": library.private}).json()
    missing = client.get("/api/assets", params={"from": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}).json()

    assert private["offset"] == missing["offset"] == 0
    assert private["items"] == missing["items"]
    assert private["total"] == missing["total"] == 1


def test_an_anchor_that_is_not_an_id_opens_at_the_top(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    for nonsense in ("", "  ", "../../etc/passwd", "1 OR 1=1", "\N{SUPERSCRIPT TWO}"):
        body = client.get("/api/assets", params={"from": nonsense})
        assert body.status_code == 200
        assert body.json()["offset"] == 0


def test_an_anchor_is_a_place_in_the_ORDER_that_was_asked_for(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    az = client.get("/api/assets", params={"sort": "name_az", "from": library.shared}).json()
    za = client.get("/api/assets", params={"sort": "name_za", "from": library.shared}).json()

    assert az["offset"] == 1
    assert za["offset"] == 0
    assert az["items"][0]["id"] == za["items"][0]["id"] == library.shared


def test_an_anchor_is_a_place_in_the_FILTERED_set(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    whole = client.get("/api/assets", params={"from": library.shared}).json()
    narrowed = client.get(
        "/api/assets", params={"filename": "shared", "from": library.shared}
    ).json()

    assert narrowed["total"] == 1
    assert narrowed["offset"] == 0
    assert whole["total"] == 2


def test_an_asset_a_guest_may_not_see_answers_like_one_that_is_not_there(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "guest")

    denied = client.get(f"/api/assets/{library.private}")
    missing = client.get("/api/assets/01HX0000000000000000000000")

    assert denied.status_code == missing.status_code == 404
    assert denied.json() == missing.json()


def test_a_thumbnail_is_refused_for_an_asset_the_viewer_may_not_open(
    client: TestClient, library: Library
) -> None:
    give_derivative(client, library.private)
    sign_in(client, "guest")

    assert client.get(f"/api/assets/{library.private}/thumb").status_code == 404


def test_a_thumbnail_that_was_never_built_is_the_same_answer_as_a_refused_one(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    assert client.get(f"/api/assets/{library.shared}/thumb").status_code == 404


def test_a_tile_reports_whether_its_thumbnail_has_been_built(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    def tile(asset_id: str) -> dict[str, Any]:
        items = client.get("/api/assets").json()["items"]
        return next(item for item in items if item["id"] == asset_id)

    assert tile(library.shared)["thumb"] is False

    give_derivative(client, library.shared)
    assert tile(library.shared)["thumb"] is True


def test_one_file_opened_by_its_id_says_what_its_tile_says_about_its_pictures(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    def detail() -> Any:
        return client.get(f"/api/assets/{library.shared}").json()

    assert (detail()["thumb"], detail()["preview"]) == (False, False)
    give_derivative(client, library.shared)
    assert (detail()["thumb"], detail()["preview"]) == (True, False)
    give_derivative(client, library.shared, DerivativeKind.PREVIEW, extension="mp4")
    assert (detail()["thumb"], detail()["preview"]) == (True, True)


def test_a_tile_reports_whether_its_hover_clip_has_been_built(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    def tile(asset_id: str) -> dict[str, Any]:
        items = client.get("/api/assets").json()["items"]
        return next(item for item in items if item["id"] == asset_id)

    assert tile(library.shared)["preview"] is False

    give_derivative(client, library.shared)
    assert tile(library.shared)["thumb"] is True
    assert tile(library.shared)["art"] is not None
    assert tile(library.shared)["preview"] is False

    give_derivative(client, library.shared, DerivativeKind.PREVIEW, extension="mp4")
    assert tile(library.shared)["preview"] is True


def test_a_tile_whose_still_will_never_come_carries_the_verdicts_reason(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    def tile(asset_id: str) -> dict[str, Any]:
        items = client.get("/api/assets").json()["items"]
        return next(item for item in items if item["id"] == asset_id)

    assert tile(library.shared)["verdict"] is None
    write(
        db_path(client),
        [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'thumbnails', 'no_frame', ?, 0, 1)",
                (library.shared, "ffmpeg read the file but found no frame it could decode"),
            ),
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'thumbnails', 'unreadable', ?, 1, 1)",
                (library.private, "This file could not be read just now."),
            ),
        ],
    )
    assert tile(library.shared)["verdict"] == VERDICT_WORDS["no_frame"]
    assert tile(library.private)["verdict"] is None


def test_a_wall_of_the_files_a_product_left_out_says_under_each_why(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    write(
        db_path(client),
        [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'thumbnails', 'not_decodable', ?, 0, 1)",
                (library.shared, "this file could not be decoded (Invalid NAL unit size)"),
            ),
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'faces', 'no_frame_decoded', ?, 0, 1)",
                (library.shared, "No moment of this file could be decoded."),
            ),
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'thumbnails', 'unreadable', ?, 1, 1)",
                (library.private, "This file could not be read just now."),
            ),
        ],
    )

    def wall(query: str) -> list[tuple[str, str | None]]:
        page = client.get(f"/api/assets?{query}").json()
        assert page["total"] == len(page["items"])
        return [(item["id"], item["left_out"]) for item in page["items"]]

    assert wall("left_out=thumbnails") == [(library.shared, "Sift couldn't open the file.")]
    assert wall("q=left_out:thumbnails") == [(library.shared, "Sift couldn't open the file.")]
    assert wall("left_out=any") == [
        (library.shared, f"Sift couldn't open the file. {VERDICT_WORDS['no_frame_decoded']}")
    ]
    assert wall("left_out=meaning") == []
    assert {left for _, left in wall("")} == {None}
    assert wall("left_out=-thumbnails") == [(library.private, None)]


def test_a_shared_asset_serves_its_thumbnail(client: TestClient, library: Library) -> None:
    give_derivative(client, library.shared)
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    answer = client.get(f"/api/assets/{library.shared}/thumb")
    assert answer.status_code == 200
    assert answer.content == b"jpeg-bytes"


def test_a_thumbnail_is_not_cached_by_anything_shared(client: TestClient, library: Library) -> None:
    give_derivative(client, library.shared)
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/thumb")
    assert "private" in answer.headers["cache-control"]


def test_a_thumbnail_already_held_is_not_sent_again(client: TestClient, library: Library) -> None:
    give_derivative(client, library.shared)
    sign_in(client, "admin")

    first = client.get(f"/api/assets/{library.shared}/thumb")
    assert first.status_code == 200
    again = client.get(
        f"/api/assets/{library.shared}/thumb", headers={"If-None-Match": first.headers["etag"]}
    )

    assert again.status_code == 304
    assert again.content == b""
    assert "private" in again.headers["cache-control"]


def test_a_thumbnail_whose_bytes_are_known_may_be_kept_without_asking(
    client: TestClient, library: Library
) -> None:
    give_derivative(client, library.shared, digest="0123456789abcdef")
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/thumb?v=whatever-the-client-was-told")

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "private, max-age=604800, immutable"


def test_the_same_thumbnail_asked_for_bare_is_checked_every_time(
    client: TestClient, library: Library
) -> None:
    give_derivative(client, library.shared, digest="0123456789abcdef")
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/thumb")

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "private, no-cache"


def test_a_thumbnail_nothing_is_known_about_is_still_checked_every_time(
    client: TestClient, library: Library
) -> None:
    give_derivative(client, library.shared)
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/thumb")

    assert answer.headers["cache-control"] == "private, no-cache"


def test_a_hidden_asset_is_never_given_a_keepable_address(
    client: TestClient, library: Library
) -> None:
    give_derivative(client, library.shared, digest="0123456789abcdef")
    give_pin(db_path(client), sign_in(client, "admin"))
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200
    assert (
        client.put(f"/api/assets/{library.shared}/vault", json={"vault": True}).status_code == 204
    )

    answer = client.get(f"/api/assets/{library.shared}/thumb")

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "private, no-cache"


def test_hiding_something_changes_the_token_on_everything_else(
    client: TestClient, library: Library
) -> None:
    give_derivative(client, library.shared, digest="0123456789abcdef")
    give_derivative(client, library.private, digest="fedcba9876543210")
    give_pin(db_path(client), sign_in(client, "admin"))
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200

    def token_for(asset_id: str) -> str | None:
        rows = client.get("/api/assets").json()["items"]
        return str(next(item["art"] for item in rows if item["id"] == asset_id))

    before = token_for(library.shared)
    assert before is not None

    assert (
        client.put(f"/api/assets/{library.private}/vault", json={"vault": True}).status_code == 204
    )

    assert token_for(library.shared) != before


def test_the_detail_carries_the_same_picture_token_the_tile_does(
    client: TestClient, library: Library
) -> None:
    give_derivative(client, library.shared, digest="0123456789abcdef")
    sign_in(client, "admin")

    tile = next(
        item for item in client.get("/api/assets").json()["items"] if item["id"] == library.shared
    )
    detail = client.get(f"/api/assets/{library.shared}").json()

    assert detail["art"] == tile["art"]
    assert detail["art"] is not None


def test_a_thumbnail_is_still_refused_to_somebody_who_may_not_see_it_however_they_ask(
    client: TestClient, library: Library
) -> None:
    give_derivative(client, library.private)
    sign_in(client, "admin")
    tag = client.get(f"/api/assets/{library.private}/thumb").headers["etag"]

    guest = sign_in(client, "guest")
    del guest
    assert (
        client.get(
            f"/api/assets/{library.private}/thumb", headers={"If-None-Match": tag}
        ).status_code
        == 404
    )


def test_signed_out_gets_nothing(client: TestClient, library: Library) -> None:
    for path in (
        "/api/assets",
        f"/api/assets/{library.shared}",
        f"/api/assets/{library.shared}/thumb",
        f"/api/assets/{library.shared}/preview",
        f"/api/assets/{library.shared}/save-to-device",
        "/api/save-log",
    ):
        assert client.get(path).status_code == 401, path


def test_the_detail_view_describes_the_asset(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    body = client.get(f"/api/assets/{library.shared}").json()

    assert body["id"] == library.shared
    assert (body["width"], body["height"]) == (1920, 1080)
    assert body["duration_ms"] == 4000
    assert body["original_filename"] == "shared.mp4"


def test_the_detail_view_carries_the_same_marks_the_tile_does(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    admin = sign_in(client, "admin")
    del admin
    share(client, library.shared, guest)

    marked = client.get(f"/api/assets/{library.shared}").json()
    assert marked["shared"] is True
    assert marked["shared_here"] is True
    assert marked["restricted"] is False

    plain = client.get(f"/api/assets/{library.private}").json()
    assert plain["shared"] is False


def _sprite(client: TestClient, asset_id: str, **params: object) -> Path:
    return give_derivative(
        client,
        asset_id,
        DerivativeKind.SPRITE,
        body=b"sheet-bytes",
        params={"columns": 5, "rows": 6, "tile_width": 320, **params},
    )


def test_a_shared_asset_serves_its_scrub_strip(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _sprite(client, library.shared)

    answer = client.get(f"/api/assets/{library.shared}/sprite")

    assert answer.status_code == 200
    assert answer.content == b"sheet-bytes"
    assert answer.headers["content-type"] == "image/jpeg"
    assert answer.headers["cache-control"] == "private, no-cache"


def test_a_scrub_strip_is_refused_for_an_asset_the_viewer_may_not_open(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _sprite(client, library.private)

    sign_in(client, "guest")
    assert client.get(f"/api/assets/{library.private}/sprite").status_code == 404


def test_a_scrub_strip_that_was_never_built_is_the_same_answer_as_a_refused_one(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    assert client.get(f"/api/assets/{library.shared}/sprite").status_code == 404


def test_the_detail_view_reports_the_strips_layout(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _sprite(client, library.shared)

    body = client.get(f"/api/assets/{library.shared}").json()

    assert body["sprite"] == {"columns": 5, "rows": 6, "tile_width": 320, "frames": 8}


def test_the_layout_says_how_many_cells_hold_a_frame(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _sprite(client, library.shared)

    layout = client.get(f"/api/assets/{library.shared}").json()["sprite"]

    assert layout["frames"] == 8
    assert layout["frames"] < layout["columns"] * layout["rows"]


def test_the_frame_count_can_never_run_past_the_grid(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _sprite(client, library.shared)
    write(
        db_path(client),
        [("UPDATE assets SET duration_ms = 60000 WHERE id = ?", (library.shared,))],
    )

    layout = client.get(f"/api/assets/{library.shared}").json()["sprite"]

    assert layout["frames"] == layout["columns"] * layout["rows"]


def test_an_asset_with_no_strip_reports_no_layout(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    body = client.get(f"/api/assets/{library.shared}").json()

    assert body["sprite"] is None


def test_a_strip_filed_under_something_unreadable_reports_no_layout(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    give_derivative(
        client,
        library.shared,
        DerivativeKind.SPRITE,
        body=b"sheet-bytes",
        params={"columns": 5},
    )

    body = client.get(f"/api/assets/{library.shared}").json()

    assert body["sprite"] is None
    assert client.get(f"/api/assets/{library.shared}/sprite").status_code == 200


def _plant_sprite_row(client: TestClient, asset_id: str, *, params: str, rel_path: str) -> None:
    from sift.kernel.ids import new_id

    write(
        db_path(client),
        [
            (
                "INSERT INTO derivatives "
                "(id, asset_id, kind, rel_cache_path, params, size_bytes, created_at) "
                "VALUES (?, ?, 'sprite', ?, ?, 4, 0)",
                (new_id(), asset_id, rel_path, params),
            )
        ],
    )


@pytest.mark.parametrize(
    "params",
    [
        pytest.param("not json at all", id="unparseable"),
        pytest.param('"a string"', id="parses, but is not a set of settings"),
        pytest.param('{"columns": 5, "rows": 6}', id="a layout with a piece missing"),
        pytest.param(
            '{"columns": 0, "rows": 6, "tile_width": 320}',
            id="numbers that cannot describe a sheet",
        ),
    ],
)
def test_a_strip_filed_under_something_that_is_not_settings_reports_no_layout(
    client: TestClient, library: Library, params: str
) -> None:
    _plant_sprite_row(client, library.shared, params=params, rel_path="ab/cd/x/sprite.jpg")
    sign_in(client, "admin")

    assert client.get(f"/api/assets/{library.shared}").json()["sprite"] is None


@pytest.mark.parametrize(
    "rel_path",
    [
        pytest.param("../../../etc/shadow", id="a path that escapes the cache"),
        pytest.param("ab/cd/gone/sprite.jpg", id="a path inside it with no file there"),
    ],
)
def test_a_strip_that_cannot_be_read_is_a_miss_not_a_crash(
    client: TestClient, library: Library, rel_path: str
) -> None:
    _plant_sprite_row(client, library.shared, params='{"columns":5}', rel_path=rel_path)
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/sprite")

    assert answer.status_code == 404
    assert answer.json() == {"detail": "Sift couldn't find this file"}


def test_the_newest_strip_wins_where_a_file_was_rebuilt(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _sprite(client, library.shared, columns=4, rows=3, tile_width=160)
    write(db_path(client), [("UPDATE derivatives SET created_at = 1 WHERE kind = 'sprite'", ())])
    _sprite(client, library.shared, columns=5, rows=6, tile_width=320)
    write(
        db_path(client),
        [
            (
                "UPDATE derivatives SET created_at = 2"
                " WHERE kind = 'sprite' AND params LIKE '%\"tile_width\":320%'",
                (),
            )
        ],
    )

    body = client.get(f"/api/assets/{library.shared}").json()

    assert body["sprite"] == {"columns": 5, "rows": 6, "tile_width": 320, "frames": 8}


def test_the_detail_view_does_not_carry_the_stored_mime_type(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    write(
        db_path(client),
        [("UPDATE assets SET mime = ? WHERE id = ?", ("video/mp4", library.shared))],
    )

    body = client.get(f"/api/assets/{library.shared}").json()

    assert "mime" not in body
    assert body["container"] is None or isinstance(body["container"], str)


def test_the_detail_says_a_heic_is_a_picture_some_browsers_cannot_draw(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    assert client.get(f"/api/assets/{library.shared}").json()["browser_may_not_draw"] is False

    write(
        db_path(client),
        [("UPDATE assets SET mime = ? WHERE id = ?", ("image/heic", library.shared))],
    )

    assert client.get(f"/api/assets/{library.shared}").json()["browser_may_not_draw"] is True


def test_the_detail_view_says_what_the_file_is_called_now(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    write(
        db_path(client),
        [
            (
                "UPDATE asset_locations SET rel_path = ?, filename = ? WHERE asset_id = ?",
                ("clips/renamed.mp4", "renamed.mp4", library.shared),
            )
        ],
    )

    body = client.get(f"/api/assets/{library.shared}").json()

    assert body["filename"] == "renamed.mp4"
    assert body["original_filename"] == "shared.mp4"


def test_an_asset_with_no_reachable_copy_reports_no_current_name(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    write(
        db_path(client),
        [
            (
                "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?",
                (library.shared,),
            )
        ],
    )

    body = client.get(f"/api/assets/{library.shared}").json()

    assert body["filename"] is None
    assert body["original_filename"] == "shared.mp4"


def test_the_grid_carries_no_path_at_all(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    page = client.get("/api/assets").text

    assert "rel_path" not in page
    assert "abs_path" not in page
    assert "/media" not in page


def test_where_a_file_is_the_full_path_for_an_admin_and_never_for_a_guest(
    client: TestClient, library: Library
) -> None:
    from sift.kernel.ids import new_id

    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, NULL, '', 'library')",
                (new_id(), library.root),
            )
        ],
    )
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    _grant(client, library.shared, guest, "share")

    where = client.get(f"/api/assets/{library.shared}").json()["where"]

    assert where == os.sep.join([str(library.media), "clips", f"{Path(where).name}"])
    assert where.endswith(".mp4")
    assert "abs_path" not in client.get(f"/api/assets/{library.shared}").text

    sign_in(client, "guest")
    answer = client.get(f"/api/assets/{library.shared}")

    assert answer.json()["where"] is None
    assert str(library.media) not in answer.text, "the absolute path leaked"
    assert answer.json()["filename"], "the file's own name is told"


def test_where_a_file_inside_an_archive_is_names_the_archive(
    client: TestClient, library: Library
) -> None:
    from sift.kernel.ids import new_id

    asset = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, NULL, '', 'library')",
                (new_id(), library.root),
            ),
            (
                "INSERT INTO assets (id, identity, media_type, width, height, duration_ms, "
                "size_bytes, original_filename, added_at) "
                "VALUES (?, 'digest-member', 'video', 1920, 1080, 4000, 14, 'member.mp4', 0)",
                (asset,),
            ),
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, "
                "filename, archive_rel_path, member_path, first_seen_at, last_seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0)",
                (
                    new_id(),
                    asset,
                    library.root,
                    library.folder,
                    "clips/set.zip/member.mp4",
                    "member.mp4",
                    "clips/set.zip",
                    "member.mp4",
                ),
            ),
        ],
    )
    sign_in(client, "admin")

    where = client.get(f"/api/assets/{asset}").json()["where"]

    assert where == os.sep.join([str(library.media), "clips", "set.zip", "member.mp4"])


def test_a_derivative_row_pointing_outside_the_cache_is_a_miss_not_a_crash(
    client: TestClient, library: Library
) -> None:
    from sift.kernel.ids import new_id

    write(
        db_path(client),
        [
            (
                "INSERT INTO derivatives "
                "(id, asset_id, kind, rel_cache_path, params, size_bytes, created_at) "
                "VALUES (?, ?, 'thumb', ?, '{}', 4, 0)",
                (new_id(), library.shared, "../../../etc/shadow"),
            )
        ],
    )
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/thumb")

    assert answer.status_code == 404
    assert answer.json() == {"detail": "Sift couldn't find this file"}


def _grant(client: TestClient, asset_id: str, subject: str, effect: str) -> None:
    response = client.put(
        "/api/sharing",
        json={
            "object_type": "item",
            "object_id": asset_id,
            "subject_user_id": subject,
            "effect": effect,
        },
    )
    assert response.status_code == 200, response.text


def test_an_admin_is_told_which_files_carry_a_sharing_decision(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    _grant(client, library.shared, guest, "share")
    _grant(client, library.private, guest, "restrict")

    items = {row["id"]: row for row in client.get("/api/assets").json()["items"]}

    assert (items[library.shared]["shared"], items[library.shared]["restricted"]) == (True, False)
    assert (items[library.private]["shared"], items[library.private]["restricted"]) == (False, True)


def test_a_guest_is_told_nothing_about_grants(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    _grant(client, library.shared, guest, "share")

    sign_in(client, "guest")
    items = client.get("/api/assets").json()["items"]

    assert items and all(not row["shared"] and not row["restricted"] for row in items)


def _verdict(client: TestClient, asset_id: str, *, transient: int) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'fingerprints', 'not_decodable', ?, ?, 1)",
                (asset_id, "this file could not be decoded (Invalid NAL unit size)", transient),
            )
        ],
    )


def test_a_file_that_cannot_be_fingerprinted_says_why_on_its_own_record(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _verdict(client, library.shared, transient=0)

    detail = client.get(f"/api/assets/{library.shared}").json()

    assert detail["fingerprint_verdict"] == VERDICT_WORDS["not_decodable"]
    assert "Invalid NAL unit size" not in detail["fingerprint_verdict"]


def test_a_file_that_was_merely_away_says_nothing_about_its_fingerprints(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _verdict(client, library.shared, transient=1)

    assert client.get(f"/api/assets/{library.shared}").json()["fingerprint_verdict"] is None


def test_an_ordinary_file_says_nothing_about_its_fingerprints(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    assert client.get(f"/api/assets/{library.shared}").json()["fingerprint_verdict"] is None


def _measure(client: TestClient, asset_id: str, gap: int) -> None:
    write(db_path(client), [("UPDATE assets SET interleave_gap = ? WHERE id = ?", (gap, asset_id))])


def test_a_well_made_file_says_nothing_about_repair(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _measure(client, library.shared, NEEDS_REPAIR_BYTES - 1)

    detail = client.get(f"/api/assets/{library.shared}").json()

    assert detail["playback_repair"] is None


def test_an_unmeasured_file_says_nothing_about_repair(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    detail = client.get(f"/api/assets/{library.shared}").json()

    assert detail["playback_repair"] is None


def test_a_file_awaiting_repair_says_so(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _measure(client, library.shared, NEEDS_REPAIR_BYTES)

    detail = client.get(f"/api/assets/{library.shared}").json()

    assert detail["playback_repair"] == "pending"


def test_a_repaired_file_says_it_is_repaired(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    _measure(client, library.shared, NEEDS_REPAIR_BYTES + 1)
    give_derivative(client, library.shared, DerivativeKind.REMUX, extension="mp4", body=b"copy")

    detail = client.get(f"/api/assets/{library.shared}").json()

    assert detail["playback_repair"] == "repaired"


def test_a_file_that_needs_repair_says_so_when_the_repair_is_switched_off(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _measure(client, library.shared, NEEDS_REPAIR_BYTES)

    assert (
        client.put("/api/settings", json={"values": {REPAIR_PLAYBACK_KEY: False}}).status_code
        == 204
    )
    assert client.get(f"/api/assets/{library.shared}").json()["playback_repair"] == "off"

    client.put("/api/settings", json={"values": {REPAIR_PLAYBACK_KEY: True}})
    assert client.get(f"/api/assets/{library.shared}").json()["playback_repair"] == "pending"


def test_turning_the_repair_off_keeps_every_copy_and_the_file_says_so(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    _measure(client, library.shared, NEEDS_REPAIR_BYTES + 1)
    give_derivative(client, library.shared, DerivativeKind.REMUX, extension="mp4", body=b"copy")
    assert client.get(f"/api/assets/{library.shared}").json()["playback_repair"] == "repaired"

    client.put("/api/settings", json={"values": {REPAIR_PLAYBACK_KEY: False}})

    assert client.get(f"/api/assets/{library.shared}").json()["playback_repair"] == "repaired"


def test_turning_the_repair_back_on_says_the_copy_is_waited_for_and_queues_nothing(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    client.put("/api/settings", json={"values": {REPAIR_PLAYBACK_KEY: False}})
    _measure(client, library.shared, NEEDS_REPAIR_BYTES + 1)
    assert client.get(f"/api/assets/{library.shared}").json()["playback_repair"] == "off"

    client.put("/api/settings", json={"values": {REPAIR_PLAYBACK_KEY: True}})

    assert client.get(f"/api/assets/{library.shared}").json()["playback_repair"] == "pending"
    assert client.get("/api/jobs", params={"type": "remux"}).json()["jobs"] == []


def test_randomize_answers_with_something_from_the_library(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    answer = client.get("/api/assets/random")

    assert answer.status_code == 200
    assert answer.json()["id"] in {library.shared, library.private}


def test_randomize_reaches_past_whatever_is_on_screen(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    client.put(f"/api/assets/{library.shared}/favorite", json={"favorite": True})
    narrowed = client.get("/api/assets", params={"fav": "1"}).json()
    assert [item["id"] for item in narrowed["items"]] == [library.shared]

    reached = {client.get("/api/assets/random").json()["id"] for _ in range(25)}

    assert library.private in reached, "randomize never left the filtered view"


def test_a_filtered_draw_never_answers_with_a_file_outside_the_filter(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    write(
        db_path(client),
        [("UPDATE assets SET media_type = 'image' WHERE id = ?", (library.private,))],
    )

    answers = {
        client.get("/api/assets/random", params={"media": "video|gif"}).json()["id"]
        for _ in range(25)
    }

    assert answers == {library.shared}


def test_a_draw_from_a_search_with_too_many_filters_is_refused_in_the_searchs_words(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    most = " ".join(["media:video"] * MAX_TERMS)
    assert client.get("/api/assets/random", params={"q": most}).status_code == 200

    answer = client.get("/api/assets/random", params={"q": f"{most} media:video"})

    assert answer.status_code == 422
    assert f"up to {MAX_TERMS} filters" in answer.json()["detail"]


def test_a_draw_from_a_filter_nothing_can_read_finds_nothing_rather_than_any_file(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    asked = {"q": "like:beach"}
    said = client.get("/api/assets/facets", params={"facet": "media", **asked}).json()
    assert [one["kind"] for one in said["problems"]] == ["value"]

    assert client.get("/api/assets/random", params=asked).status_code == 404


def test_a_filtered_draw_still_prefers_not_to_answer_with_what_is_already_open(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    client.put(f"/api/assets/{library.shared}/favorite", json={"favorite": True})
    client.put(f"/api/assets/{library.private}/favorite", json={"favorite": True})

    answers = {
        client.get("/api/assets/random", params={"fav": "1", "avoiding": library.shared}).json()[
            "id"
        ]
        for _ in range(15)
    }

    assert answers == {library.private}


def test_a_filter_matching_nothing_is_the_ordinary_miss(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    answer = client.get("/api/assets/random", params={"filetype": "mkv"})

    assert answer.status_code == 404
    assert answer.json() == {"detail": "Sift couldn't find this file"}


def test_randomize_never_answers_with_something_out_of_scope(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    answers = {client.get("/api/assets/random").json()["id"] for _ in range(25)}

    assert answers == {library.shared}


def test_randomize_never_answers_with_a_concealed_file(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    hide_for_caller(client, "asset", library.private)

    answers = {client.get("/api/assets/random").json()["id"] for _ in range(25)}

    assert answers == {library.shared}


def test_randomize_skips_a_placeholder_as_well(client: TestClient, library: Library) -> None:
    user_id = sign_in(client, "admin")

    def placeholder_viewer() -> Viewer:
        return Viewer(
            id=user_id,
            role=Role.ADMIN,
            show_hidden=False,
            concealment=Concealment.PLACEHOLDER,
        )

    client.app.dependency_overrides[current_viewer] = placeholder_viewer  # type: ignore[attr-defined]
    try:
        hide_for_caller(client, "asset", library.private)

        answers = {client.get("/api/assets/random").json()["id"] for _ in range(25)}

        assert answers == {library.shared}
    finally:
        client.app.dependency_overrides.pop(current_viewer, None)  # type: ignore[attr-defined]


def test_randomize_gives_up_when_everything_it_can_see_is_a_placeholder(
    client: TestClient, library: Library
) -> None:
    user_id = sign_in(client, "admin")

    def placeholder_viewer() -> Viewer:
        return Viewer(
            id=user_id,
            role=Role.ADMIN,
            show_hidden=False,
            concealment=Concealment.PLACEHOLDER,
        )

    client.app.dependency_overrides[current_viewer] = placeholder_viewer  # type: ignore[attr-defined]
    try:
        hide_for_caller(client, "asset", library.shared)
        hide_for_caller(client, "asset", library.private)

        assert client.get("/api/assets/random").status_code == 404
    finally:
        client.app.dependency_overrides.pop(current_viewer, None)  # type: ignore[attr-defined]


def test_randomize_prefers_not_to_answer_with_what_is_already_open(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    answers = {
        client.get("/api/assets/random", params={"avoiding": library.shared}).json()["id"]
        for _ in range(15)
    }

    assert answers == {library.private}


def test_randomize_will_repeat_the_only_file_there_is(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    answer = client.get("/api/assets/random", params={"avoiding": library.shared})

    assert answer.status_code == 200
    assert answer.json()["id"] == library.shared


def test_randomize_answers_the_ordinary_miss_when_there_is_nothing(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "guest")

    answer = client.get("/api/assets/random")

    assert answer.status_code == 404
    assert answer.json() == {"detail": "Sift couldn't find this file"}


def test_the_wall_narrows_to_one_username_and_the_narrowing_folds_into_the_query(
    client: TestClient, library: Library
) -> None:
    from sift.kernel.ids import new_id

    sign_in(client, "admin")
    site_id, username_id = new_id(), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO sites (id, name) VALUES (?, ?)",
                (site_id, "SomeSite"),
            ),
            (
                "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, 0)",
                (username_id, site_id, "esmewrenfield"),
            ),
            (
                "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
                (library.shared, username_id),
            ),
        ],
    )

    body = client.get("/api/assets", params={"username": username_id}).json()

    assert [one["id"] for one in body["items"]] == [library.shared]
    assert body["total"] == 1
    named = {"id": username_id, "username": "esmewrenfield", "site": "SomeSite", "person_id": None}
    assert body["username"] == named
    assert client.get("/api/assets").json()["username"] is None

    both = client.get("/api/assets", params={"username": username_id, "q": "nothing-like-this"})
    assert both.json()["items"] == []


def test_a_username_nothing_was_posted_under_narrows_to_nothing(
    client: TestClient, library: Library
) -> None:
    from sift.kernel.ids import new_id

    sign_in(client, "admin")

    body = client.get("/api/assets", params={"username": new_id()}).json()

    assert body["items"] == []
    assert body["total"] == 0


def test_a_file_with_no_readable_copy_is_marked_on_the_wall(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    asset = library.shared

    listed = client.get("/api/assets").json()["items"]
    assert [one["unreachable"] for one in listed if one["id"] == asset] == [False]

    write(
        db_path(client),
        [("UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (asset,))],
    )

    listed = client.get("/api/assets").json()["items"]
    assert [one["unreachable"] for one in listed if one["id"] == asset] == [True]
    assert client.get(f"/api/assets/{asset}").json()["unreachable"] is True


def test_one_readable_copy_is_enough(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    asset = library.shared
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, size_bytes, mtime, first_seen_at, last_seen_at, status)"
                " SELECT 'second-copy', asset_id, root_id, folder_id, 'elsewhere/copy.mp4',"
                " 'copy.mp4', size_bytes, mtime, first_seen_at, last_seen_at, 'missing'"
                " FROM asset_locations WHERE asset_id = ?",
                (asset,),
            )
        ],
    )

    listed = client.get("/api/assets").json()["items"]

    assert [one["unreachable"] for one in listed if one["id"] == asset] == [False]


def test_a_hover_clip_built_to_an_older_shape_is_still_served(
    client: TestClient, library: Library
) -> None:
    give_derivative(
        client,
        library.shared,
        DerivativeKind.PREVIEW,
        extension="mp4",
        body=b"an-older-clip",
        params={"clip_ms": 3000, "cut_ms": 3000, "v": 0},
    )
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/preview")

    assert answer.status_code == 200
    assert answer.content == b"an-older-clip"


def test_the_newest_hover_clip_is_the_one_served(client: TestClient, library: Library) -> None:
    give_derivative(
        client,
        library.shared,
        DerivativeKind.PREVIEW,
        extension="mp4",
        body=b"the-old-one",
        params={"clip_ms": 3000, "cut_ms": 3000, "v": 0},
    )
    give_derivative(
        client,
        library.shared,
        DerivativeKind.PREVIEW,
        extension="mp4",
        body=b"the-new-one",
        params={"clip_ms": 10000, "cut_ms": 2000, "v": 1},
    )
    sign_in(client, "admin")

    assert client.get(f"/api/assets/{library.shared}/preview").content == b"the-new-one"


def test_a_still_serving_no_clip_is_still_a_miss(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    assert client.get(f"/api/assets/{library.shared}/preview").status_code == 404


def test_a_query_with_words_asks_for_the_closest_match() -> None:
    assert ordering_for(None, AssetFilter(text="a face")) == RELEVANCE


def test_an_order_somebody_asked_for_wins_over_the_words() -> None:
    assert ordering_for("name_za", AssetFilter(text="a face")) == "name_za"
    assert ordering_for("newest", AssetFilter(text="a face")) == "newest"


def test_a_query_with_no_words_is_still_newest_first() -> None:
    assert ordering_for(None, AssetFilter()) == DEFAULT_SORT
    assert ordering_for(None, AssetFilter(text=None)) == DEFAULT_SORT
    assert ordering_for(None, AssetFilter(text="")) == DEFAULT_SORT


def test_a_wall_of_files_similar_to_one_is_closest_first() -> None:
    ranked = (("a", 0.1), ("b", 0.2))
    assert ordering_for(None, AssetFilter(neighbours=ranked)) == SIMILARITY
    assert ordering_for(None, AssetFilter(text="a face", neighbours=ranked)) == RELEVANCE
    assert ordering_for("newest", AssetFilter(neighbours=ranked)) == "newest"


def test_closest_match_on_a_wall_of_lookalikes_is_closeness_to_the_file() -> None:
    ranked = (("a", 0.1), ("b", 0.2))
    assert ordering_for(RELEVANCE, AssetFilter(neighbours=ranked)) == SIMILARITY
    assert ordering_for(RELEVANCE, AssetFilter(text="a face", neighbours=ranked)) == RELEVANCE
    assert ordering_for(RELEVANCE, AssetFilter()) == RELEVANCE


def test_an_unnamed_order_that_cannot_be_continued_is_refused_not_failed(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    first = client.get("/api/assets", params={"limit": 1}).json()["items"][0]["id"]

    continued = client.get("/api/assets", params={"after": first, "q": "beach"})

    assert continued.status_code == 422


def test_a_wall_that_cannot_be_continued_from_a_row_is_told_so(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    first = client.get("/api/assets", params={"limit": 1}).json()["items"][0]["id"]

    continued = client.get("/api/assets", params={"after": first, "pinned_first": True})

    assert continued.status_code == 422
    assert "continued" in continued.json()["detail"]


def test_the_detail_carries_the_view_tally_under_one_name(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    body = client.get(f"/api/assets/{library.shared}").json()
    assert "views" in body
    assert "view_count" not in body
