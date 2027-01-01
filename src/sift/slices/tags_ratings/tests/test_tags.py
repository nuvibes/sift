# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Repository
from sift.kernel.db import Database
from sift.slices.tags_ratings.service import TagService
from sift.slices.tags_ratings.tests.conftest import (
    NEVER_EXISTED,
    Library,
    assign,
    db_path,
    grant_on_tag,
    grants_naming,
    make_tag,
    read,
    sign_in,
    write,
)
from sift.testing.auth import TEST_PIN, give_pin
from sift.testing.fixtures import Actors
from sift.testing.library import hidden_row

pytestmark = [pytest.mark.integration]


def test_a_fresh_install_has_no_tags(client: TestClient) -> None:
    sign_in(client)

    assert client.get("/api/tags").json()["items"] == []


def test_the_schema_holds_one_parent_and_nothing_more(client: TestClient) -> None:
    sign_in(client)
    columns = {
        str(row["name"])
        for row in read(db_path(client), "SELECT name FROM pragma_table_info('tags')")
    }

    assert columns == {
        "id",
        "name",
        "name_sort",
        "cover_asset_id",
        "cover_upload_id",
        "cover_at_ms",
        "cover_frame",
        "created_at",
        "description",
        "category",
        "created_by_box_id",
        "created_by_kind",
        "created_by_user_id",
        "created_by_via",
        "keep_local",
        "parent_id",
        "keep_from_swaps",
        "cover_cleared_at",
        "cover_by_default",
        "edited_at",
        "created_by_act",
    }
    assert not columns & {"parent", "path", "depth", "lft", "rgt", "tag_id"}


def test_two_spellings_of_one_name_are_one_tag(client: TestClient) -> None:
    sign_in(client)
    make_tag(client, "Beach")

    clash = client.post("/api/tags", json={"name": "beach"})

    assert clash.status_code == 409
    assert len(client.get("/api/tags").json()["items"]) == 1


def test_a_tag_made_on_the_screen_says_which_account_typed_it(client: TestClient) -> None:
    who = sign_in(client)
    tag_id = make_tag(client, "Beach")

    row = read(
        db_path(client),
        "SELECT created_by_kind, created_by_via, created_by_user_id FROM tags WHERE id = ?",
        (tag_id,),
    )[0]

    assert (row["created_by_kind"], row["created_by_via"], row["created_by_user_id"]) == (
        "user",
        None,
        who,
    )


def test_a_rename_onto_a_name_that_is_taken_is_refused(client: TestClient) -> None:
    sign_in(client)
    make_tag(client, "Beach")
    other = make_tag(client, "Sunset")

    clash = client.put(f"/api/tags/{other}", json={"name": "BEACH"})

    assert clash.status_code == 409
    assert {tag["name"] for tag in client.get("/api/tags").json()["items"]} == {"Beach", "Sunset"}


def test_a_name_is_trimmed_before_it_is_stored(client: TestClient) -> None:
    sign_in(client)
    make_tag(client, "Beach")

    clash = client.post("/api/tags", json={"name": "  beach  "})

    assert clash.status_code == 409


def test_a_name_of_nothing_but_spaces_is_refused(client: TestClient) -> None:
    sign_in(client)

    assert client.post("/api/tags", json={"name": "   "}).status_code == 422


def test_a_tag_can_be_renamed(client: TestClient) -> None:
    sign_in(client)
    tag_id = make_tag(client, "Beech")

    updated = client.put(f"/api/tags/{tag_id}", json={"name": "Beach"})

    assert updated.status_code == 200
    assert updated.json()["name"] == "Beach"


def test_a_tag_can_be_saved_under_its_own_name(client: TestClient) -> None:
    sign_in(client)
    tag_id = make_tag(client, "Beach")

    updated = client.put(f"/api/tags/{tag_id}", json={"name": "Beach", "description": "Sand."})

    assert updated.status_code == 200
    assert updated.json()["name"] == "Beach"


def test_a_tag_can_be_recased_without_colliding_with_itself(client: TestClient) -> None:
    sign_in(client)
    tag_id = make_tag(client, "beach")

    updated = client.put(f"/api/tags/{tag_id}", json={"name": "Beach"})

    assert updated.status_code == 200
    assert updated.json()["name"] == "Beach"


def test_more_tags_than_one_call_may_apply_is_refused(client: TestClient, library: Library) -> None:
    sign_in(client)
    tag_id = make_tag(client, "Beach")

    refused = assign(client, [library.shared], [tag_id] * 51)

    assert refused.status_code == 422


def test_renaming_a_tag_that_is_not_there_reads_like_any_other_miss(client: TestClient) -> None:
    sign_in(client)

    assert client.put(f"/api/tags/{NEVER_EXISTED}", json={"name": "Beach"}).status_code == 404
    assert client.delete(f"/api/tags/{NEVER_EXISTED}").status_code == 404


def test_a_tag_deleted_by_somebody_else_mid_delete_reads_like_any_other_miss(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client)
    tag_id = make_tag(client, "Beach")
    real = TagService.assets_with

    async def gone_meanwhile(self: TagService, tag: str) -> list[str]:
        found = await real(self, tag)
        await self._db.execute("DELETE FROM tags WHERE id = ?", (tag,))
        return found

    monkeypatch.setattr(TagService, "assets_with", gone_meanwhile)

    assert client.delete(f"/api/tags/{tag_id}").status_code == 404


def test_deleting_a_tag_takes_its_assignments_and_leaves_the_files(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    tag_id = make_tag(client, "Beach")
    assign(client, [library.shared, library.private], [tag_id])

    assert client.delete(f"/api/tags/{tag_id}").status_code == 204

    assert read(db_path(client), "SELECT * FROM asset_tags WHERE tag_id = ?", (tag_id,)) == []
    remaining = read(db_path(client), "SELECT id FROM assets")
    assert {str(row["id"]) for row in remaining} == {library.shared, library.private}
    assert library.path_of("shared").exists()
    assert library.path_of("private").exists()


def test_deleting_a_tag_forgets_every_grant_that_named_it(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client)
    tag_id = make_tag(client, "Beach")
    grant_on_tag(client, tag_id, guest, "share")
    grant_on_tag(client, tag_id, guest, "restrict")
    assert len(grants_naming(client, tag_id)) == 2

    assert client.delete(f"/api/tags/{tag_id}").status_code == 204

    assert grants_naming(client, tag_id) == [], "grants outlived the tag they named"


def _stamp_of(client: TestClient, user_id: str) -> int:
    rows = read(db_path(client), "SELECT cache_stamp FROM users WHERE id = ?", (user_id,))
    assert rows, "no such account"
    return int(str(rows[0]["cache_stamp"]))


def test_untagging_reaches_the_guest_the_tag_was_shared_with(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    admin = sign_in(client)
    tag_id = make_tag(client, "Beach")
    assert assign(client, [library.shared], [tag_id]).status_code == 200
    grant_on_tag(client, tag_id, guest, "share")
    before_guest = _stamp_of(client, guest)
    before_admin = _stamp_of(client, admin)

    assert assign(client, [library.shared], [tag_id], add=False).status_code == 200

    assert _stamp_of(client, guest) > before_guest, (
        "the guest's picture addresses still work after the tag that reached them was taken off"
    )
    assert _stamp_of(client, admin) == before_admin, (
        "the admin's whole grid was thrown away for a change to somebody else's access"
    )


def test_tagging_something_that_already_carries_it_costs_nobody_anything(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client)
    tag_id = make_tag(client, "Beach")
    assert assign(client, [library.shared], [tag_id]).status_code == 200
    grant_on_tag(client, tag_id, guest, "share")
    before = _stamp_of(client, guest)

    assert assign(client, [library.shared], [tag_id]).status_code == 200

    assert _stamp_of(client, guest) == before, "a repeated tag invalidated everybody's pictures"


def _receipts(client: TestClient) -> list[object]:
    rows = read(
        db_path(client),
        "SELECT id FROM workbench_decisions WHERE queue = 'tags_on_files' ORDER BY id",
    )
    return [row["id"] for row in rows]


def test_tagging_moves_no_file_and_changes_no_location(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    tag_id = make_tag(client, "Beach")
    before_bytes = library.path_of("shared").read_bytes()
    before_locations = read(db_path(client), "SELECT * FROM asset_locations ORDER BY id")

    assert assign(client, [library.shared], [tag_id]).json() == {
        "changed": 1,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "job_id": None,
        "only": {"id": library.shared, "name": "shared.mp4"},
        "decision_ids": _receipts(client),
        "tag": None,
    }

    assert library.path_of("shared").read_bytes() == before_bytes
    assert library.path_of("shared").exists()
    assert read(db_path(client), "SELECT * FROM asset_locations ORDER BY id") == before_locations
    assert [row["asset_id"] for row in read(db_path(client), "SELECT * FROM asset_tags")] == [
        library.shared
    ]


def test_one_call_tags_a_whole_selection(client: TestClient, library: Library) -> None:
    sign_in(client)
    first, second = make_tag(client, "Beach"), make_tag(client, "Sunset")

    done = assign(client, [library.shared, library.private], [first, second])

    assert done.json() == {
        "changed": 4,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "job_id": None,
        "only": None,
        "decision_ids": _receipts(client),
        "tag": None,
    }
    assert len(read(db_path(client), "SELECT * FROM asset_tags")) == 4


def test_tagging_something_twice_changes_nothing_the_second_time(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    tag_id = make_tag(client, "Beach")
    assign(client, [library.shared], [tag_id])

    assert assign(client, [library.shared], [tag_id]).json() == {
        "changed": 0,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "job_id": None,
        "only": None,
        "decision_ids": [],
        "tag": None,
    }
    assert len(read(db_path(client), "SELECT * FROM asset_tags")) == 1


def test_a_tag_can_be_taken_off_again(client: TestClient, library: Library) -> None:
    sign_in(client)
    tag_id = make_tag(client, "Beach")
    assign(client, [library.shared], [tag_id])

    assert assign(client, [library.shared], [tag_id], add=False).json() == {
        "changed": 1,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "job_id": None,
        "only": {"id": library.shared, "name": "shared.mp4"},
        "decision_ids": [],
        "tag": None,
    }

    assert read(db_path(client), "SELECT * FROM asset_tags") == []
    assert library.path_of("shared").exists()


def test_assigning_a_tag_that_does_not_exist_is_a_miss(
    client: TestClient, library: Library
) -> None:
    sign_in(client)

    assert assign(client, [library.shared], [NEVER_EXISTED]).status_code == 404


def test_the_chips_on_an_asset_come_back_in_name_order(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    sunset, beach = make_tag(client, "Sunset"), make_tag(client, "beach")
    assign(client, [library.shared], [sunset, beach])

    chips = client.get(f"/api/assets/{library.shared}/tags").json()

    assert [chip["name"] for chip in chips] == ["beach", "Sunset"]


def test_the_tag_list_carries_a_count_and_orders_by_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    busy, quiet = make_tag(client, "busy"), make_tag(client, "quiet")
    assign(client, [library.shared, library.private], [busy])
    assign(client, [library.shared], [quiet])

    listed = client.get("/api/tags").json()["items"]

    assert [(tag["name"], tag["asset_count"]) for tag in listed] == [("busy", 2), ("quiet", 1)]


def test_the_suggester_matches_a_prefix_in_any_case(client: TestClient) -> None:
    sign_in(client)
    make_tag(client, "Beach")
    make_tag(client, "Sunset")

    assert [tag["name"] for tag in client.get("/api/tags?prefix=be").json()["items"]] == ["Beach"]
    assert [tag["name"] for tag in client.get("/api/tags?prefix=BE").json()["items"]] == ["Beach"]
    assert client.get("/api/tags?prefix=zz").json()["items"] == []


def test_the_wall_of_tags_matches_words_anywhere_in_a_name(client: TestClient) -> None:
    sign_in(client)
    make_tag(client, "Beach")
    make_tag(client, "Sunset")

    assert client.get("/api/tags?prefix=set").json()["items"] == []
    found = client.get("/api/tags?prefix=SET&anywhere=true").json()["items"]
    assert [tag["name"] for tag in found] == ["Sunset"]
    counted = client.get("/api/tags/facets?facet=created&prefix=set&anywhere=true").json()
    assert sum(one["count"] for one in counted["values"]) == 1


def test_a_name_carrying_a_control_character_is_cleaned_rather_than_refused(
    client: TestClient,
) -> None:
    sign_in(client)

    made = client.post("/api/tags", json={"name": "be\x00ach"})

    assert made.status_code == 201
    assert made.json()["name"] == "beach"


def test_a_name_that_is_only_control_characters_is_refused_as_blank(client: TestClient) -> None:
    sign_in(client)

    refused = client.post("/api/tags", json={"name": "\x00\x01"})

    assert refused.status_code == 422
    assert "blank" in refused.text


def test_a_double_quote_is_refused_out_loud(client: TestClient) -> None:
    sign_in(client)

    refused = client.post("/api/tags", json={"name": 'say "hi"'})

    assert refused.status_code == 422
    assert "double quote" in refused.text


def test_an_apostrophe_is_kept(client: TestClient) -> None:
    sign_in(client)

    made = client.post("/api/tags", json={"name": "O'Brien"})

    assert made.status_code == 201
    assert made.json()["name"] == "O'Brien"


def test_a_tag_has_no_colour_to_write_or_to_read(client: TestClient) -> None:
    sign_in(client)

    made = client.post("/api/tags", json={"name": "beach", "color": "tag-3"})

    assert made.status_code == 201
    assert "color" not in made.json()
    renamed = client.put(f"/api/tags/{made.json()['id']}", json={"name": "shore", "color": "tag-1"})
    assert renamed.status_code == 200
    assert "color" not in renamed.json()
    assert all("color" not in one for one in client.get("/api/tags").json()["items"])


def _set_vault(client: TestClient, tag_id: str, vault: bool) -> int:
    return int(client.put(f"/api/tags/{tag_id}/vault", json={"vault": vault}).status_code)


def _tag_ids(client: TestClient) -> list[str]:
    return [tag["id"] for tag in client.get("/api/tags").json()["items"]]


def test_a_vaulted_tag_is_absent_from_the_list(client: TestClient, library: Library) -> None:
    user_id = sign_in(client)
    give_pin(db_path(client), user_id)
    tag_id = make_tag(client, "private")
    assign(client, [library.shared], [tag_id])

    assert _set_vault(client, tag_id, True) == 204

    assert _tag_ids(client) == []


def test_a_vaulted_tag_conceals_every_file_carrying_it(
    client: TestClient, library: Library
) -> None:
    user_id = sign_in(client)
    give_pin(db_path(client), user_id)
    tag_id = make_tag(client, "private")
    assign(client, [library.shared], [tag_id])

    _set_vault(client, tag_id, True)

    shown = [item["id"] for item in client.get("/api/assets").json()["items"]]
    assert library.shared not in shown
    assert library.private in shown, "the untagged file went too, so this hid the whole library"


def test_a_vaulted_tag_cannot_be_taken_back_out_while_the_vault_is_locked(
    client: TestClient, library: Library
) -> None:
    user_id = sign_in(client)
    give_pin(db_path(client), user_id)
    tag_id = make_tag(client, "private")
    _set_vault(client, tag_id, True)

    assert _set_vault(client, tag_id, False) == 404
    assert _tag_ids(client) == [], "still concealed after the refused write"


def test_a_vaulted_tag_answers_every_write_the_way_an_unknown_id_does(
    client: TestClient, library: Library
) -> None:
    user_id = sign_in(client)
    give_pin(db_path(client), user_id)
    tag_id = make_tag(client, "private")
    _set_vault(client, tag_id, True)

    for concealed in (tag_id, NEVER_EXISTED):
        assert _set_vault(client, concealed, True) == 404, concealed
        assert _set_vault(client, concealed, False) == 404, concealed


def test_an_unlocked_vault_brings_the_tag_and_its_files_back(
    client: TestClient, library: Library
) -> None:
    user_id = sign_in(client)
    give_pin(db_path(client), user_id)
    tag_id = make_tag(client, "private")
    assign(client, [library.shared], [tag_id])
    _set_vault(client, tag_id, True)

    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200

    assert _tag_ids(client) == [tag_id]
    shown = [item["id"] for item in client.get("/api/assets").json()["items"]]
    assert library.shared in shown

    assert _set_vault(client, tag_id, False) == 204


def test_hiding_a_tag_needs_a_pin_to_exist_first(client: TestClient, library: Library) -> None:
    sign_in(client)
    tag_id = make_tag(client, "private")

    assert _set_vault(client, tag_id, True) == 409
    assert _tag_ids(client) == [tag_id]


@pytest.fixture
async def tag_service(temp_db: Database, access: Repository) -> TagService:
    return TagService(temp_db, access)


async def test_hiding_a_tag_that_is_not_there_answers_nothing(
    tag_service: TagService, actors: Actors
) -> None:
    assert await tag_service.set_vault(actors.admin, NEVER_EXISTED, vault=True) is None


def test_a_tags_other_name_finds_the_tag_and_not_only_its_files(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    tag = make_tag(client, "Beach")
    assign(client, [library.shared], [tag])
    saved = client.put(f"/api/tags/{tag}", json={"name": "Beach", "aliases": ["seaside"]})
    assert saved.status_code == 200, saved.text

    found = client.get("/api/search/suggest", params={"field": "tags", "prefix": "seasi"})

    assert found.status_code == 200, found.text
    offered = found.json()["matches"]
    assert [one["value"] for one in offered] == ["Beach"]
    assert offered[0]["detail"] == "seaside"


def test_the_tags_own_name_still_wins_and_says_nothing_extra(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    tag = make_tag(client, "Beach")
    assign(client, [library.shared], [tag])
    client.put(f"/api/tags/{tag}", json={"name": "Beach", "aliases": ["seaside"]})

    offered = client.get("/api/search/suggest", params={"field": "tags", "prefix": "bea"}).json()

    assert [one["value"] for one in offered["matches"]] == ["Beach"]
    assert offered["matches"][0]["detail"] is None


def test_a_selection_with_one_file_in_the_vault_tags_the_rest_and_says_what_it_left(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client)
    tag_id = make_tag(client, "Keepers")
    write(db_path(client), [hidden_row("asset", library.private, admin)])

    answer = assign(client, [library.shared, library.private], [tag_id])

    assert answer.status_code == 200
    assert answer.json() == {
        "changed": 1,
        "skipped": 1,
        "reason": "This item is hidden. Unlock Hidden to include it.",
        "reason_many": "These items are hidden. Unlock Hidden to include them.",
        "vault_locked": True,
        "job_id": None,
        "only": {"id": library.shared, "name": "shared.mp4"},
        "decision_ids": _receipts(client),
        "tag": None,
    }
    tagged = {
        str(row["asset_id"]) for row in read(db_path(client), "SELECT asset_id FROM asset_tags")
    }
    assert tagged == {library.shared}, (
        "the hidden file must not be tagged, which was never at issue"
    )


def test_the_same_selection_tags_everything_once_the_vault_is_open(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client)
    tag_id = make_tag(client, "Keepers")
    write(db_path(client), [hidden_row("asset", library.private, admin)])
    give_pin(db_path(client), admin)
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code == 200

    answer = assign(client, [library.shared, library.private], [tag_id])

    assert answer.json()["skipped"] == 0
    assert answer.json()["vault_locked"] is False
    tagged = {
        str(row["asset_id"]) for row in read(db_path(client), "SELECT asset_id FROM asset_tags")
    }
    assert tagged == {library.shared, library.private}
