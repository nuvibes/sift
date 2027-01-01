# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import tempfile
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import sift.slices.faces.schema
import sift.slices.music.schema
import sift.slices.stash_boxes.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import (
    Concealment,
    Effect,
    ObjectType,
    Repository,
    Role,
    Viewer,
    attribute_to_person,
    ensure_site,
    link_username_to_asset,
    schema,
    seed_site_username,
)
from sift.kernel.access.catalog import (
    MADE_BY_A_PERSON,
    by_sift,
    site_home,
)
from sift.kernel.access.constraints import NO_FILTER
from sift.kernel.access.repository.read_folders import _folders_of
from sift.kernel.access.repository.wall_collections import COLLECTION_BY_ID
from sift.kernel.access.repository.wall_photo_sets import PHOTO_SET_BY_ID
from sift.kernel.access.repository.wall_songs import SONG_BY_ID
from sift.kernel.access.repository.walls import ENTITY_SORT_SEEN
from sift.kernel.access.schema import (
    ACCESS_COMPONENT,
    CATALOG_COMPONENT,
    IDENTITY_COMPONENT,
)
from sift.kernel.access.sites import site_address
from sift.kernel.content import ContentStore
from sift.kernel.db import Database, registered_components
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.sql_splice import splice
from sift.kernel.tests.access_helpers import _an_asset, _migrated, _prop_settings, _somebody
from sift.kernel.vocabulary import VIA_DOWNLOAD
from sift.testing.fixtures import Actors, World, build_world, create_user, hide


async def test_folders_follow_the_same_rule_as_the_files_in_them(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access.can_view_folder(actors.guest, world.leaf) is False

    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)
    assert await access.can_view_folder(actors.guest, world.leaf) is True
    assert await access.can_view_folder(actors.guest, world.mid) is True

    await access.grant(ObjectType.FOLDER, world.mid, actors.guest.id, Effect.RESTRICT)
    assert await access.can_view_folder(actors.guest, world.mid) is False
    assert await access.can_view_folder(actors.guest, world.leaf) is False
    assert await access.can_view_folder(actors.guest, world.top) is True


async def test_a_folder_with_both_a_share_and_a_restrict_is_not_visible(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.RESTRICT)
    assert await access.can_view_folder(actors.guest, world.leaf) is False


async def test_a_global_share_reveals_folders(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    assert await access.can_view_folder(actors.guest, world.leaf) is True
    assert await access.can_view_folder(actors.guest, world.top) is True


async def test_a_global_restrict_hides_folders(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.RESTRICT)
    assert await access.can_view_folder(actors.guest, world.leaf) is False


async def test_an_admin_walks_the_tree(access: Repository, actors: Actors, world: World) -> None:
    tops = await access.visible_folders(actors.admin, root_id=world.root, top_level=True)
    assert [folder.id for folder in tops] == [world.top]

    children = await access.visible_folders(actors.admin, parent_id=world.top)
    assert [folder.id for folder in children] == [world.mid]


async def test_the_folders_on_a_path_are_the_trees_own_answer_for_it(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.RESTRICT)
    path = (world.root, "top/mid/leaf/solo.mp4")
    for viewer in (actors.admin, actors.guest):
        whole = {folder.id for folder in await access.visible_folders(viewer)}
        on_path = [folder.id for folder in await access.visible_folders_on(viewer, [path, path])]
        assert on_path == [one for one in (world.top, world.mid, world.leaf) if one in whole]
    assert world.leaf not in on_path, "the guest's restrict holds on the path too"
    assert await access.visible_folders_on(actors.admin, [(world.root_two, "top/mid")]) == []
    assert _folders_of("r", "a/b.mp4") == [("r", ""), ("r", "a"), ("r", "a/b.mp4")]


async def test_each_narrowing_selects_a_different_set(
    access: Repository, actors: Actors, world: World
) -> None:
    everything = await access.visible_folders(actors.admin)
    tops = await access.visible_folders(actors.admin, top_level=True)
    one_library = await access.visible_folders(actors.admin, root_id=world.root, top_level=True)
    children = await access.visible_folders(actors.admin, parent_id=world.top)

    assert {folder.id for folder in everything} == {world.top, world.mid, world.leaf, world.other}
    assert {folder.id for folder in tops} == {world.top, world.other}
    assert [folder.id for folder in one_library] == [world.top]
    assert [folder.id for folder in children] == [world.mid]


async def test_the_top_level_folders_are_scoped_like_everything_else(
    access: Repository, actors: Actors, world: World
) -> None:
    tops = await access.visible_folders(actors.admin, top_level=True)
    assert {folder.id for folder in tops} == {world.top, world.other}

    assert await access.visible_folders(actors.guest, top_level=True) == []


async def test_the_whole_tree_is_one_query_and_a_bad_root_id_selects_nothing(
    access: Repository, actors: Actors, world: World
) -> None:
    everything = await access.visible_folders(actors.admin)
    assert {folder.id for folder in everything} == {world.top, world.mid, world.leaf, world.other}

    assert await access.visible_folders(actors.admin, root_id="not an id") == []


async def test_a_vaulted_folder_is_absent_from_the_tree(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await hide(temp_db, "folder", world.mid, actors.admin.id)

    assert await access.visible_folders(actors.admin, parent_id=world.top) == []
    assert await access.get_folder(actors.admin, world.leaf) is None

    unlocked = replace(actors.admin, show_hidden=True)
    revealed = await access.visible_folders(unlocked, parent_id=world.top)
    assert [folder.id for folder in revealed] == [world.mid]
    assert revealed[0].concealed is True


async def test_vaulting_an_asset_conceals_it_and_unlocking_lets_it_be_taken_back_out(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access.set_asset_vault(actors.admin, world.solo, vault=True) is True
    assert await access.get_asset(actors.admin, world.solo) is None

    assert await access.set_asset_vault(actors.admin, world.solo, vault=False) is False
    assert await access.get_asset(actors.admin, world.solo) is None

    unlocked = replace(actors.admin, show_hidden=True)
    assert await access.set_asset_vault(unlocked, world.solo, vault=False) is True
    assert await access.get_asset(actors.admin, world.solo) is not None


async def test_vaulting_a_selection_writes_the_files_it_was_allowed_and_says_why_not_the_rest(
    access: Repository, actors: Actors, world: World
) -> None:
    nowhere = new_id()

    done, moved = await access.set_asset_vault_many(
        actors.admin, [world.solo, world.twin, nowhere], vault=True
    )

    assert set(done.allowed) == set(moved) == {world.solo, world.twin}
    assert done.refused == (nowhere,)
    assert {item.asset.id for item in (await access.visible_assets(actors.admin)).items} == {
        world.loose
    }

    unlocked = replace(actors.admin, show_hidden=True)
    back, moved = await access.set_asset_vault_many(unlocked, [world.solo, world.twin], vault=False)
    assert set(back.allowed) == set(moved) == {world.solo, world.twin}
    assert len((await access.visible_assets(actors.admin)).items) == 3


@pytest.mark.parametrize("vault", [True, False])
async def test_a_file_already_so_is_neither_written_nor_recorded(
    access: Repository, actors: Actors, world: World, temp_db: Database, vault: bool
) -> None:
    unlocked = replace(actors.admin, show_hidden=True)
    both = [world.solo, world.twin]
    if not vault:
        await access.set_asset_vault_many(unlocked, both, vault=True)
    await access.set_asset_vault_many(unlocked, [world.solo], vault=vault)

    async def standing() -> list[tuple[object, ...]]:
        kept = (
            "SELECT id FROM workbench_decisions ORDER BY id",
            "SELECT * FROM asset_user_state ORDER BY asset_id",
            "SELECT id, cache_stamp FROM users ORDER BY id",
        )
        return [tuple(row) for sql in kept for row in await temp_db.fetch_all(sql)]

    done, moved = await access.set_asset_vault_many(unlocked, both, vault=vault)
    assert (set(done.allowed), moved) == (set(both), [world.twin])

    before = await standing()
    assert (await access.set_asset_vault_many(unlocked, both, vault=vault))[1] == []
    assert await standing() == before


async def test_vaulting_a_selection_of_nothing_reachable_writes_nothing_at_all(
    access: Repository, actors: Actors, world: World
) -> None:
    refused, moved = await access.set_asset_vault_many(
        actors.guest, [world.solo, world.twin], vault=True
    )

    assert (refused.allowed, moved) == ((), [])
    assert set(refused.refused) == {world.solo, world.twin}
    assert len((await access.visible_assets(actors.admin)).items) == 3


async def test_vaulting_a_folder_conceals_the_tree_and_unlocking_lets_it_be_taken_back_out(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access.set_folder_vault(actors.admin, world.mid, vault=True) is True
    page = await access.visible_assets(actors.admin)
    assert {item.asset.id for item in page.items} == {world.loose}

    assert await access.set_folder_vault(actors.admin, world.mid, vault=False) is False

    unlocked = replace(actors.admin, show_hidden=True)
    assert await access.set_folder_vault(unlocked, world.mid, vault=False) is True
    assert len((await access.visible_assets(actors.admin)).items) == 3


async def test_hiding_a_folder_writes_what_this_user_thought_before(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    unlocked = replace(actors.admin, show_hidden=True)

    assert await access.set_folder_vault(actors.admin, world.mid, vault=True) is True
    assert await access.set_folder_vault(unlocked, world.mid, vault=False) is True

    rows = await temp_db.fetch_all(
        "SELECT subject_kind, kind, before, after FROM opinions WHERE subject_id = ? ORDER BY id",
        (world.mid,),
    )
    assert [
        (str(row["subject_kind"]), str(row["kind"]), row["before"], row["after"]) for row in rows
    ] == [
        ("folder", "hide", None, 1),
        ("folder", "hide", 1, 0),
    ]


async def test_a_placeholder_is_not_enough_to_take_something_out_of_the_vault(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.set_asset_vault(actors.admin, world.solo, vault=True)
    await access.set_folder_vault(actors.admin, world.mid, vault=True)
    peeking = replace(actors.admin, concealment=Concealment.PLACEHOLDER)

    assert await access.get_asset(peeking, world.solo) is not None
    assert await access.get_folder(peeking, world.mid) is not None
    assert await access.set_asset_vault(peeking, world.solo, vault=False) is False
    assert await access.set_folder_vault(peeking, world.mid, vault=False) is False


async def test_a_guest_cannot_vault_what_they_were_never_shown(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access.set_asset_vault(actors.guest, world.solo, vault=True) is False
    assert await access.set_folder_vault(actors.guest, world.mid, vault=True) is False


async def test_an_id_that_is_not_an_id_writes_nothing(access: Repository, actors: Actors) -> None:
    assert await access.set_asset_vault(actors.admin, "not-an-id", vault=True) is False
    assert await access.set_folder_vault(actors.admin, "not-an-id", vault=True) is False
    assert await access.set_asset_vault(actors.admin, new_id(), vault=True) is False
    assert await access.set_folder_vault(actors.admin, new_id(), vault=True) is False


async def test_a_loop_in_the_folder_tree_conceals_what_is_in_it(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (world.leaf, world.top))
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)

    assert await access.can_view(actors.guest, world.solo) is False
    assert await access.can_view(actors.guest, world.loose) is True


async def test_a_loop_denies_even_when_something_else_shares_the_file(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (world.leaf, world.top))
    await access.grant(ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    unlocked = replace(actors.guest, show_hidden=True)

    assert await access.can_view(unlocked, world.solo) is False


async def test_a_missing_root_denies_even_when_something_else_shares_the_file(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await access.grant(ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    unlocked = replace(actors.guest, show_hidden=True)

    async with temp_db.write() as connection:
        await connection.execute("PRAGMA foreign_keys=OFF")
        await connection.execute(
            "UPDATE asset_locations SET root_id = 'gone' WHERE asset_id = ?", (world.solo,)
        )
        await connection.execute("PRAGMA foreign_keys=ON")

    assert await access.can_view(unlocked, world.solo) is False


async def test_an_unresolvable_chain_is_concealed_from_the_admin_as_well(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (world.leaf, world.top))

    assert await access.get_asset(actors.admin, world.solo) is None

    unlocked = replace(actors.admin, show_hidden=True)
    assert await access.get_asset(unlocked, world.solo) is not None


async def test_a_deep_folder_tree_still_resolves(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    parent = world.leaf
    for depth in range(400):
        child = new_id()
        await temp_db.execute(
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
            (child, world.root, parent, f"deep/{depth}", str(depth)),
        )
        parent = child

    deep_asset = new_id()
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, 'deep', 'video', 1)",
        (deep_asset,),
    )
    await temp_db.execute(
        "INSERT INTO asset_locations "
        "(id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, 'deep/deep.mp4', 'deep.mp4', 1, 1)",
        (new_id(), deep_asset, world.root, parent),
    )

    await access.grant(ObjectType.FOLDER, world.top, actors.guest.id, Effect.SHARE)
    assert await access.can_view(actors.guest, deep_asset) is True

    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.RESTRICT)
    assert await access.can_view(actors.guest, deep_asset) is False


async def test_a_folder_whose_parent_is_in_another_root_inherits_nothing(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (world.other, world.top))
    await access.grant(ObjectType.ROOT, world.root_two, actors.guest.id, Effect.SHARE)

    assert await access.can_view(actors.guest, world.solo) is False
    assert await access.can_view_folder(actors.guest, world.top) is False


async def test_an_asset_whose_root_is_gone_is_not_visible_to_a_guest(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    await temp_db.execute("DELETE FROM asset_locations WHERE asset_id = ?", (world.solo,))

    assert await access.can_view(actors.guest, world.solo) is False


async def test_a_location_pointing_at_a_root_that_does_not_exist_is_denied(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)
    assert await access.can_view(actors.guest, world.solo) is True

    async with temp_db.write() as connection:
        await connection.execute("PRAGMA foreign_keys=OFF")
        await connection.execute(
            "UPDATE asset_locations SET root_id = 'gone' WHERE asset_id = ?", (world.solo,)
        )
        await connection.execute("PRAGMA foreign_keys=ON")

    assert await access.can_view(actors.guest, world.solo) is False


@pytest.mark.parametrize(
    ("table", "column", "values"),
    [
        ("acl_grants", "object_type", {member.value for member in ObjectType}),
        ("acl_grants", "effect", {member.value for member in Effect}),
        ("users", "role", {member.value for member in Role}),
    ],
)
async def test_the_check_constraint_matches_the_enum(
    temp_db: Database, access: Repository, table: str, column: str, values: set[str]
) -> None:
    row = await temp_db.fetch_one("SELECT sql FROM sqlite_master WHERE name = ?", (table,))
    assert row is not None
    ddl = str(row["sql"])

    for value in values:
        assert f"'{value}'" in ddl, f"{column} rejects {value!r}, which the code can produce"


async def test_the_access_tables_are_registered_in_dependency_order() -> None:
    components = registered_components()
    assert components[CATALOG_COMPONENT].depends_on == ("content", IDENTITY_COMPONENT)
    assert components[ACCESS_COMPONENT].depends_on == (IDENTITY_COMPONENT,)


async def test_booting_twice_changes_nothing(temp_db: Database, access: Repository) -> None:
    await temp_db.initialize_schema()
    await temp_db.initialize_schema()

    components = registered_components()
    for component in (IDENTITY_COMPONENT, CATALOG_COMPONENT, ACCESS_COMPONENT):
        assert await temp_db.schema_version(component) == components[component].version


@pytest.mark.parametrize("component", [IDENTITY_COMPONENT, CATALOG_COMPONENT, ACCESS_COMPONENT])
async def test_an_initializer_does_nothing_to_a_database_already_at_its_version(
    temp_db: Database, access: Repository, component: str
) -> None:
    initializers = {
        IDENTITY_COMPONENT: schema.initialize_identity,
        CATALOG_COMPONENT: schema.initialize_catalog,
        ACCESS_COMPONENT: schema.initialize_access,
    }
    at_version = registered_components()[component].version
    async with temp_db.write() as connection:
        await initializers[component](connection, at_version)


async def test_marks_asked_about_nothing_answer_nothing(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access._grant_marks(ObjectType.TAG, []) == {}
    assert await access._folder_marks([]) == {}
    assert await access.visible_marks(actors.admin, ObjectType.ITEM, []) == {}
    assert await access._grant_marks(ObjectType.TAG, ["not-an-id"]) == {}
    assert await access._folder_marks(["not-an-id"]) == {}
    assert await access.visible_marks(actors.guest, ObjectType.ITEM, [world.solo]) == {}


async def test_marks_route_each_kind_to_the_read_that_knows_about_it(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.TAG, world.tag, actors.guest.id, Effect.RESTRICT)

    folders = await access.visible_marks(actors.admin, ObjectType.FOLDER, [world.leaf])
    assert folders[world.leaf].shared is True
    assert folders[world.leaf].shared_here is True

    files = await access.visible_marks(actors.admin, ObjectType.ITEM, [world.twin])
    assert files[world.twin].shared is True
    assert files[world.twin].shared_here is False

    tags = await access.visible_marks(actors.admin, ObjectType.TAG, [world.tag])
    assert tags[world.tag].restricted is True


async def test_a_label_under_a_shared_network_is_marked_shared_and_not_shared_here(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    label = new_id()
    await temp_db.execute(
        "INSERT INTO sites (id, name, name_sort, parent_id, created_at) VALUES (?, ?, ?, ?, 0)",
        (label, "label", sort_key("label"), world.site),
    )
    await access.grant(ObjectType.SITE, world.site, actors.guest.id, Effect.SHARE)

    marks = await access.visible_marks(actors.admin, ObjectType.SITE, [world.site, label])
    assert (marks[world.site].shared, marks[world.site].shared_here) == (True, True)
    assert (marks[label].shared, marks[label].shared_here) == (True, False)

    await access.grant(ObjectType.SITE, label, actors.guest.id, Effect.RESTRICT)
    marks = await access.visible_marks(actors.admin, ObjectType.SITE, [label])
    assert marks[label].shared is False
    assert (marks[label].restricted, marks[label].restricted_here) == (True, True)


async def test_where_a_grant_was_made_is_answered_for_every_kind_of_object(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.SHARE)

    for_file = await access.grant_sources(ObjectType.ITEM, world.solo)
    assert [(source.source_type, source.source_id) for source in for_file] == [
        (ObjectType.FOLDER, world.leaf)
    ]

    for_folder = await access.grant_sources(ObjectType.FOLDER, world.leaf)
    assert [source.source_id for source in for_folder] == [world.leaf]

    assert await access.grant_sources(ObjectType.TAG, world.tag) == []

    assert await access.grant_sources(ObjectType.ITEM, "not-an-id") == []
    assert await access.grant_sources(ObjectType.FOLDER, None) == []


async def test_only_the_sharing_panel_answers_for_a_turned_off_guest(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE users SET disabled = 1 WHERE id = ?", (actors.guest.id,))
    named = await access.grantee(actors.guest.id)
    assert named is not None
    assert (named.id, named.is_admin, named.show_hidden) == (actors.guest.id, False, False)
    assert await access.load_viewer(actors.guest.id) is None
    assert await access.grantee("nobody") is None


async def test_an_entity_is_seen_through_a_file_under_it_with_nothing_said_about_it(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
        (world.twin, world.person),
    )
    assert world.person not in await access.visible_people(actors.guest, [world.person])

    await access.grant(ObjectType.FOLDER, world.leaf, actors.guest.id, Effect.SHARE)

    assert world.person in await access.visible_people(actors.guest, [world.person])
    assert await access.grant_sources(ObjectType.PERSON, world.person) == []


async def test_what_is_hiding_something_is_nothing_when_there_is_nothing_to_ask_about(
    access: Repository, actors: Actors
) -> None:
    assert await access.vault_sources(actors.admin, ObjectType.ITEM, "not-an-id") == []
    assert await access.vault_sources(actors.admin, ObjectType.FOLDER, "not-an-id") == []
    assert await access.vault_sources(actors.admin, ObjectType.GLOBAL, None) == []


async def test_a_page_has_to_be_a_page(access: Repository, actors: Actors, world: World) -> None:
    with pytest.raises(ValueError, match="at least one row"):
        await access.visible_assets(actors.admin, limit=0)
    with pytest.raises(ValueError, match="before the first row"):
        await access.visible_assets(actors.admin, offset=-1)


async def test_a_collection_list_has_to_be_a_list(
    access: Repository, actors: Actors, world: World
) -> None:
    with pytest.raises(ValueError, match="at least one row"):
        await access.visible_collections(actors.admin, limit=0)


async def test_a_page_of_any_wall_has_to_be_a_page(
    access: Repository, actors: Actors, world: World
) -> None:
    for ask in (access.list_tags, access.list_collections, access.list_sites):
        with pytest.raises(ValueError, match="at least one row"):
            await ask(actors.admin, limit=0)
        with pytest.raises(ValueError, match="before the first row"):
            await ask(actors.admin, offset=-1)


async def test_one_collection_by_id_answers_the_same_as_the_list(
    access: Repository, actors: Actors, world: World
) -> None:
    listed = {one.id: one for one in await access.visible_collections(actors.admin)}

    fetched = await access.visible_collection(actors.admin, world.collection)

    assert fetched == listed[world.collection]


async def test_a_collection_id_that_is_not_an_id_matches_nothing(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access.visible_collection(actors.admin, "not-an-id") is None
    assert await access.visible_collection(actors.admin, new_id()) is None


async def test_an_entity_id_that_binds_as_null_matches_nothing(
    access: Repository, actors: Actors, world: World
) -> None:
    for read in (
        access.visible_person,
        access.visible_tag,
        access.visible_site,
        access.visible_collection,
    ):
        assert await read(actors.admin, None) is None, read.__name__  # type: ignore[arg-type]


async def test_a_by_id_statement_bound_null_answers_no_row(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    _where, bound = NO_FILTER.predicate()
    asked = (
        (COLLECTION_BY_ID, access._collection_params(actors.admin, collection_id=None, limit=1)),
        (
            PHOTO_SET_BY_ID,
            access._photo_set_params(
                actors.admin, photo_set_id=None, limit=1, offset=0, sort=ENTITY_SORT_SEEN
            ),
        ),
        (
            SONG_BY_ID,
            access._song_params(
                actors.admin, song_id=None, limit=1, offset=0, sort=ENTITY_SORT_SEEN
            ),
        ),
    )
    for statement, params in asked:
        assert await temp_db.fetch_all(statement, {**bound, **params}) == [], statement.name


async def test_every_entity_by_id_read_answers_the_same_as_its_wall(
    access: Repository, actors: Actors, world: World
) -> None:
    people = {one.id: one for one in (await access.suggest_people(actors.admin)).items}
    tags = {one.id: one for one in await access.suggest_tags(actors.admin)}
    sites = {one.id: one for one in await access.suggest_sites(actors.admin)}

    assert await access.visible_person(actors.admin, world.person) == people[world.person]
    assert await access.visible_tag(actors.admin, world.tag) == tags[world.tag]
    assert await access.visible_site(actors.admin, world.site) == sites[world.site]


async def test_an_id_that_is_shaped_right_and_names_nothing_is_a_miss_on_every_read(
    access: Repository, actors: Actors, world: World
) -> None:
    absent = new_id()

    assert await access.visible_person(actors.admin, absent) is None
    assert await access.visible_tag(actors.admin, absent) is None
    assert await access.visible_site(actors.admin, absent) is None
    assert await access.visible_collection(actors.admin, absent) is None


async def test_a_guest_is_not_shown_a_collection_holding_nothing_for_them(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access.visible_collections(actors.guest) == []
    assert await access.visible_collection(actors.guest, world.collection) is None

    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)

    shown = await access.visible_collections(actors.guest)
    assert [one.id for one in shown] == [world.collection]
    assert shown[0].item_count == 1


async def test_an_unlocked_vault_brings_a_concealed_collection_back(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await hide(temp_db, "collection", world.collection, actors.admin.id)

    assert await access.visible_collections(actors.admin) == []

    unlocked = replace(actors.admin, show_hidden=True)
    assert access.reveals_named_rows(unlocked) is True
    shown = await access.visible_collections(unlocked)
    assert [one.id for one in shown] == [world.collection]
    assert shown[0].vault is True
    assert shown[0].item_count == 1


async def test_get_asset_returns_the_asset_somebody_may_see(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)

    view = await access.get_asset(actors.guest, world.solo)
    assert view is not None
    assert view.asset.id == world.solo
    assert view.concealed is False


_TYPE_OF = {
    "global": ObjectType.GLOBAL,
    "root": ObjectType.ROOT,
    "root_two": ObjectType.ROOT,
    "top": ObjectType.FOLDER,
    "mid": ObjectType.FOLDER,
    "leaf": ObjectType.FOLDER,
    "other": ObjectType.FOLDER,
    "solo": ObjectType.ITEM,
    "twin": ObjectType.ITEM,
    "loose": ObjectType.ITEM,
}

_CHAINS = {
    "solo": [["leaf", "mid", "top", "root", "global"]],
    "twin": [["leaf", "mid", "top", "root", "global"], ["other", "root_two", "global"]],
    "loose": [["root", "global"]],
}


def _expected(asset: str, grants: list[tuple[str, Effect]]) -> bool:
    held: dict[str, set[Effect]] = {}
    for name, effect in grants:
        held.setdefault(name, set()).add(effect)

    item = held.get(asset, set())
    if Effect.RESTRICT in item:
        return False

    if any(Effect.RESTRICT in held.get(name, set()) for chain in _CHAINS[asset] for name in chain):
        return False
    if Effect.SHARE in item:
        return True
    return any(Effect.SHARE in held.get(name, set()) for chain in _CHAINS[asset] for name in chain)


_MADE: dict[str, bytes] = {}


async def _a_library_of_its_own(directory: str) -> Database:
    home = Path(directory)
    if not _MADE:
        first = Database(home / "prop.sqlite3")
        await first.connect()
        try:
            await first.initialize_schema()
        finally:
            await first.close()
        _MADE.update(
            {one.name: one.read_bytes() for one in home.iterdir() if not one.name.endswith("-shm")}
        )
    for name, content in _MADE.items():
        (home / name).write_bytes(content)
    database = Database(home / "prop.sqlite3")
    await database.connect()
    return database


_DRAWN = given(
    asset=st.sampled_from(["solo", "twin", "loose"]),
    grants=st.lists(
        st.tuples(
            st.sampled_from(list(_TYPE_OF)),
            st.sampled_from(list(Effect)),
        ),
        max_size=6,
    ),
)


@pytest.fixture
async def one_library(tmp_path: Path) -> AsyncIterator[tuple[Database, Repository, World]]:
    database = await _a_library_of_its_own(str(tmp_path))
    try:
        await database.initialize_schema()
        world = World(**{name: new_id() for name in World.__slots__})
        await build_world(database, world)
        access = Repository(database, ContentStore(database, _prop_settings(str(tmp_path))))
        yield database, access, world
    finally:
        await database.close()


async def _agrees(
    database: Database,
    access: Repository,
    world: World,
    asset: str,
    grants: list[tuple[str, Effect]],
) -> None:
    guest = await create_user(database, Role.GUEST)

    for name, effect in grants:
        await access.grant(_TYPE_OF[name], world.object_id(name), guest.id, effect)

    asset_id = world.object_id(asset)
    assert asset_id is not None
    assert await access.can_view(guest, asset_id) is _expected(asset, grants)


@_DRAWN
@settings(
    max_examples=250, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
async def test_the_resolver_agrees_with_the_rule_on_any_set_of_grants(
    one_library: tuple[Database, Repository, World], asset: str, grants: list[tuple[str, Effect]]
) -> None:
    await _agrees(*one_library, asset, grants)


@_DRAWN
@settings(max_examples=10, deadline=None)
async def test_the_resolver_agrees_with_the_rule_in_a_library_that_holds_nothing_else(
    asset: str, grants: list[tuple[str, Effect]]
) -> None:
    with tempfile.TemporaryDirectory() as directory:
        database = await _a_library_of_its_own(directory)
        try:
            await database.initialize_schema()
            access = Repository(database, ContentStore(database, _prop_settings(directory)))
            world = World(**{name: new_id() for name in World.__slots__})
            await build_world(database, world)
            await _agrees(database, access, world, asset, grants)
        finally:
            await database.close()


def test_a_viewer_is_closed_by_default() -> None:
    viewer = Viewer(id=new_id(), role=Role.GUEST)
    assert viewer.show_hidden is False
    assert viewer.concealment is Concealment.FULLY_GONE


async def test_seed_creates_a_site_and_a_username(temp_db: Database) -> None:
    await _migrated(temp_db)
    site_id, username_id = await seed_site_username(
        temp_db, site="TikTok", name="@creator", made=MADE_BY_A_PERSON
    )
    assert site_id and username_id
    username = await temp_db.fetch_one("SELECT name FROM usernames WHERE id = ?", (username_id,))
    assert username is not None
    assert username["name"] == "creator"


async def _people_on(db: Database, asset_id: str) -> list[str]:
    rows = await db.fetch_all("SELECT person_id FROM asset_people WHERE asset_id = ?", (asset_id,))
    return [str(row["person_id"]) for row in rows]


async def test_a_username_matching_one_persons_name_files_the_file_under_them(
    temp_db: Database,
) -> None:
    await _migrated(temp_db)
    person = await _somebody(temp_db, "Nerith")
    asset = await _an_asset(temp_db)

    assert (
        await attribute_to_person(temp_db, asset_id=asset, name="nerith", made=MADE_BY_A_PERSON)
        == person
    )
    assert await _people_on(temp_db, asset) == [person]


async def test_a_username_matching_an_alias_counts(temp_db: Database) -> None:
    await _migrated(temp_db)
    person = await _somebody(temp_db, "Grace Hopper", "amazing_grace")
    asset = await _an_asset(temp_db)

    assert (
        await attribute_to_person(
            temp_db, asset_id=asset, name="amazing_grace", made=MADE_BY_A_PERSON
        )
        == person
    )


async def test_a_username_two_people_answer_to_files_it_under_neither(temp_db: Database) -> None:
    await _migrated(temp_db)
    await _somebody(temp_db, "Ines")
    await _somebody(temp_db, "Inessa", "ines")
    asset = await _an_asset(temp_db)

    assert (
        await attribute_to_person(temp_db, asset_id=asset, name="Ines", made=MADE_BY_A_PERSON)
        is None
    )
    assert await _people_on(temp_db, asset) == []


async def test_a_username_naming_nobody_creates_nobody_by_default(temp_db: Database) -> None:
    await _migrated(temp_db)
    asset = await _an_asset(temp_db)

    assert (
        await attribute_to_person(temp_db, asset_id=asset, name="astranger", made=MADE_BY_A_PERSON)
        is None
    )
    assert await _people_on(temp_db, asset) == []


async def test_a_username_naming_nobody_creates_them_when_asked(temp_db: Database) -> None:
    await _migrated(temp_db)
    asset = await _an_asset(temp_db)

    person = await attribute_to_person(
        temp_db, asset_id=asset, name="astranger", create_if_unknown=True, made=MADE_BY_A_PERSON
    )

    assert person is not None
    row = await temp_db.fetch_one("SELECT name FROM people WHERE id = ?", (person,))
    assert row is not None and row["name"] == "astranger"
    assert await _people_on(temp_db, asset) == [person]


async def test_creating_from_a_username_twice_makes_one_person(temp_db: Database) -> None:
    await _migrated(temp_db)
    first = await _an_asset(temp_db)
    second = await _an_asset(temp_db)

    one = await attribute_to_person(
        temp_db, asset_id=first, name="astranger", create_if_unknown=True, made=MADE_BY_A_PERSON
    )
    two = await attribute_to_person(
        temp_db, asset_id=second, name="astranger", create_if_unknown=True, made=MADE_BY_A_PERSON
    )

    assert one == two
    rows = await temp_db.fetch_all("SELECT id FROM people")
    assert len(rows) == 1


async def test_the_same_file_from_the_same_username_twice_links_once(temp_db: Database) -> None:
    await _migrated(temp_db)
    person = await _somebody(temp_db, "Nerith")
    asset = await _an_asset(temp_db)

    await attribute_to_person(temp_db, asset_id=asset, name="Nerith", made=MADE_BY_A_PERSON)
    await attribute_to_person(temp_db, asset_id=asset, name="Nerith", made=MADE_BY_A_PERSON)

    assert await _people_on(temp_db, asset) == [person]


async def test_a_username_that_cleans_away_to_nothing_creates_nobody(temp_db: Database) -> None:
    await _migrated(temp_db)
    asset = await _an_asset(temp_db)

    assert (
        await attribute_to_person(
            temp_db, asset_id=asset, name="\u0000", create_if_unknown=True, made=MADE_BY_A_PERSON
        )
        is None
    )


async def test_seeding_is_idempotent_and_case_folds_the_site(temp_db: Database) -> None:
    await _migrated(temp_db)
    first = await seed_site_username(temp_db, site="TikTok", name="creator", made=MADE_BY_A_PERSON)
    second = await seed_site_username(temp_db, site="tiktok", name="creator", made=MADE_BY_A_PERSON)
    assert first == second


async def test_seeding_fills_absent_fields_and_never_overwrites_one(temp_db: Database) -> None:
    await _migrated(temp_db)
    _, username_id = await seed_site_username(temp_db, site="X", name="a", made=MADE_BY_A_PERSON)

    await seed_site_username(
        temp_db,
        site="X",
        name="a",
        display_name="Alice",
        url="https://x.example/a",
        made=MADE_BY_A_PERSON,
    )
    filled = await temp_db.fetch_one(
        "SELECT display_name, url FROM usernames WHERE id = ?", (username_id,)
    )
    assert filled is not None
    assert filled["display_name"] == "Alice"
    assert filled["url"] == "https://x.example/a"

    await seed_site_username(
        temp_db, site="X", name="a", display_name="Someone Else", made=MADE_BY_A_PERSON
    )
    kept = await temp_db.fetch_one(
        "SELECT display_name FROM usernames WHERE id = ?", (username_id,)
    )
    assert kept is not None
    assert kept["display_name"] == "Alice"


async def test_an_empty_username_is_refused(temp_db: Database) -> None:
    await _migrated(temp_db)
    with pytest.raises(ValueError, match="cannot be empty"):
        await seed_site_username(temp_db, site="X", name="@", made=MADE_BY_A_PERSON)


async def test_ensure_site_is_idempotent(temp_db: Database) -> None:
    await _migrated(temp_db)
    first = await ensure_site(temp_db, "TikTok", made=MADE_BY_A_PERSON)
    second = await ensure_site(temp_db, "tiktok", made=MADE_BY_A_PERSON)
    assert first == second


async def _address_of(db: Database, site_id: str) -> tuple[object, list[str]]:
    row = await db.fetch_one(
        splice(
            "SELECT {{SITE_ADDRESS}} AS url FROM sites s WHERE s.id = ?",
            SITE_ADDRESS=site_address("s"),
        ),
        (site_id,),
    )
    links = await db.fetch_all(
        "SELECT url FROM site_links WHERE site_id = ? ORDER BY id", (site_id,)
    )
    return (row["url"] if row else None), [str(one["url"]) for one in links]


async def test_ensure_site_writes_where_the_site_lives_onto_the_row_it_makes(
    temp_db: Database,
) -> None:
    await _migrated(temp_db)

    site_id = await ensure_site(
        temp_db,
        "Quillhouse",
        made=by_sift(VIA_DOWNLOAD),
        address="https://cdn.Quillhouse.example/v/1.mp4?sig=abc&expires=9",
    )

    assert await _address_of(temp_db, site_id) == (
        "https://cdn.quillhouse.example",
        ["https://cdn.quillhouse.example"],
    )


async def test_ensure_site_never_writes_an_address_onto_a_site_that_exists(
    temp_db: Database,
) -> None:
    await _migrated(temp_db)
    bare = await ensure_site(temp_db, "Marrowvale Studios", made=MADE_BY_A_PERSON)
    addressed = await ensure_site(
        temp_db, "Quillhouse", made=MADE_BY_A_PERSON, address="https://quillhouse.example"
    )

    again = await ensure_site(
        temp_db, "marrowvale studios", made=by_sift(VIA_DOWNLOAD), address="https://mv.example"
    )
    moved = await ensure_site(
        temp_db, "Quillhouse", made=by_sift(VIA_DOWNLOAD), address="https://elsewhere.example"
    )

    assert (again, moved) == (bare, addressed)
    assert await _address_of(temp_db, bare) == (None, [])
    assert await _address_of(temp_db, addressed) == (
        "https://quillhouse.example",
        ["https://quillhouse.example"],
    )


async def test_a_username_seeded_with_its_sites_address_makes_the_site_with_it(
    temp_db: Database,
) -> None:
    await _migrated(temp_db)

    site_id, _ = await seed_site_username(
        temp_db,
        site="Quillhouse",
        name="wren",
        url="https://quillhouse.example/wren",
        made=by_sift(VIA_DOWNLOAD),
        site_address="https://quillhouse.example",
    )

    assert await _address_of(temp_db, site_id) == (
        "https://quillhouse.example",
        ["https://quillhouse.example"],
    )


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("https://www.quillhouse.example/a/b?c=d#e", "https://www.quillhouse.example"),
        ("http://Quillhouse.Example:8080/x", "http://quillhouse.example"),
        ("quillhouse.example/wren", "https://quillhouse.example"),
        ("https://user:secret" + "@" + "quillhouse.example/", "https://quillhouse.example"),
        ("javascript:alert(1)", None),
        ("ftp://quillhouse.example/", None),
        ("https://localhost/", None),
        ("https://[/", None),
        ("   ", None),
        (None, None),
    ],
)
def test_a_sites_address_is_its_scheme_and_host_and_nothing_else(
    given: str | None, kept: str | None
) -> None:
    assert site_home(given) == kept


async def test_linking_a_username_to_an_asset_is_idempotent(temp_db: Database) -> None:
    await _migrated(temp_db)
    _, username_id = await seed_site_username(temp_db, site="X", name="a", made=MADE_BY_A_PERSON)
    asset_id = new_id()
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
        (asset_id, "abc123"),
    )

    await link_username_to_asset(temp_db, asset_id=asset_id, username_id=username_id)
    await link_username_to_asset(temp_db, asset_id=asset_id, username_id=username_id)

    link = await temp_db.fetch_one(
        "SELECT COUNT(*) AS n FROM asset_usernames WHERE asset_id = ? AND username_id = ?",
        (asset_id, username_id),
    )
    assert link is not None
    assert link["n"] == 1
