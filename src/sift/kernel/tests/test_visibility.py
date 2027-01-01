# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

import pytest

from sift.kernel.access import (
    Effect,
    ObjectType,
    Repository,
    sites,
    visibility,
    visibility_due,
    visibility_newest,
    visibility_settled,
    visibility_verdict,
)
from sift.kernel.access.visibility import VERSION
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import VAULT_CASES, VaultCase, conceal
from sift.testing.fixtures import Actors, World, hide

pytestmark = pytest.mark.integration


async def _nothing_differs(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        found = await visibility.differences(connection)
    assert found == [], f"the stored verdict disagrees with the facts: {found[:5]}"


async def test_a_fresh_world_is_stored_exactly(temp_db: Database, world: World) -> None:
    await _nothing_differs(temp_db)


@pytest.mark.parametrize("case", VAULT_CASES, ids=[case.name for case in VAULT_CASES])
async def test_every_way_of_concealing_is_stored_exactly(
    case: VaultCase, temp_db: Database, world: World, actors: Actors
) -> None:
    await conceal(temp_db, world, case, actors)
    await _nothing_differs(temp_db)
    target = world.object_id(case.target)
    assert target is not None
    await hide(temp_db, case.kind, target, actors.admin.id, hidden=False)
    await _nothing_differs(temp_db)


@pytest.mark.parametrize(
    ("object_type", "named"),
    [
        (ObjectType.GLOBAL, None),
        (ObjectType.ROOT, "root"),
        (ObjectType.FOLDER, "mid"),
        (ObjectType.ITEM, "solo"),
        (ObjectType.TAG, "tag"),
        (ObjectType.PERSON, "person"),
        (ObjectType.COLLECTION, "collection"),
        (ObjectType.PHOTO_SET, "photo_set"),
        (ObjectType.SITE, "site"),
    ],
    ids=lambda value: value.value if isinstance(value, ObjectType) else str(value),
)
async def test_every_kind_of_grant_is_stored_exactly(
    object_type: ObjectType,
    named: str | None,
    temp_db: Database,
    world: World,
    actors: Actors,
    access: Repository,
) -> None:
    object_id = None if named is None else world.object_id(named)
    for effect in (Effect.SHARE, Effect.RESTRICT):
        await access.grant(object_type, object_id, actors.guest.id, effect)
        await _nothing_differs(temp_db)
    for effect in (Effect.SHARE, Effect.RESTRICT):
        await access.revoke(object_type, object_id, actors.guest.id, effect)
        await _nothing_differs(temp_db)


async def test_copies_and_memberships_coming_and_going_are_stored_exactly(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await temp_db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " status, first_seen_at, last_seen_at)"
        " VALUES ('L-new', ?, ?, ?, 'top/mid/leaf/new.jpg', 'new.jpg', 'present', 0, 0)",
        (world.loose, world.root, world.leaf),
    )
    await _nothing_differs(temp_db)
    await temp_db.execute(
        "UPDATE asset_locations SET folder_id = ? WHERE id = 'L-new'", (world.top,)
    )
    await _nothing_differs(temp_db)
    await temp_db.execute("DELETE FROM asset_locations WHERE id = 'L-new'")
    await _nothing_differs(temp_db)
    await temp_db.execute(
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (world.twin, world.tag)
    )
    await _nothing_differs(temp_db)
    await temp_db.execute(
        "DELETE FROM asset_tags WHERE asset_id = ? AND tag_id = ?", (world.twin, world.tag)
    )
    await _nothing_differs(temp_db)


async def test_a_folder_moved_and_removed_is_stored_exactly(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    await access.grant(ObjectType.FOLDER, world.mid, actors.guest.id, Effect.SHARE)
    await temp_db.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (world.top, world.leaf))
    await _nothing_differs(temp_db)
    await temp_db.execute("UPDATE folders SET parent_id = ? WHERE id = ?", (world.leaf, world.top))
    await _nothing_differs(temp_db)
    assert await access.get_asset(actors.admin, world.solo) is None
    await temp_db.execute("UPDATE folders SET parent_id = NULL WHERE id = ?", (world.top,))
    async with temp_db.write() as connection:
        assert await visibility.differences(connection), "expected the ancestry to be behind"
        await visibility.keep_true(connection)
    await _nothing_differs(temp_db)
    assert await access.get_asset(actors.admin, world.solo) is not None
    await temp_db.execute("DELETE FROM folders WHERE id = ?", (world.leaf,))
    await _nothing_differs(temp_db)


async def test_what_a_foreign_key_takes_away_is_stored_exactly(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await hide(temp_db, "asset", world.twin, actors.admin.id)
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.twin,))
    await _nothing_differs(temp_db)
    await temp_db.execute("DELETE FROM library_roots WHERE id = ?", (world.root_two,))
    await _nothing_differs(temp_db)
    await temp_db.execute("DELETE FROM users WHERE id = ?", (actors.guest.id,))
    await _nothing_differs(temp_db)


async def test_copies_under_a_folder_are_counted_exactly(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    top = await access.get_folder(actors.admin, world.top)
    assert top is not None
    before = await access.folder_file_count(actors.admin, top)
    assert before is not None and before > 0
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ? AND folder_id = ?",
        (world.solo, world.leaf),
    )
    await _nothing_differs(temp_db)
    assert await access.folder_file_count(actors.admin, top) == before
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'present' WHERE asset_id = ? AND folder_id = ?",
        (world.solo, world.leaf),
    )
    await _nothing_differs(temp_db)
    assert await access.folder_file_count(actors.admin, top) == before
    await temp_db.execute("DELETE FROM folders WHERE id = ?", (world.top,))
    await _nothing_differs(temp_db)


async def test_a_user_arriving_and_changing_role_is_stored_exactly(
    temp_db: Database, world: World
) -> None:
    await temp_db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES ('U-new', 'newcomer', 'x', 'guest', 0)"
    )
    await _nothing_differs(temp_db)
    await temp_db.execute("UPDATE users SET role = 'admin' WHERE id = 'U-new'")
    await _nothing_differs(temp_db)
    await temp_db.execute("DELETE FROM users WHERE id = 'U-new'")
    await _nothing_differs(temp_db)


async def test_the_stored_counts_agree_with_the_rows(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    permitted, concealed = await access.visible_counts(actors.admin)
    rows = await temp_db.fetch_all(
        "SELECT COUNT(*) AS n, COALESCE(SUM(concealed), 0) AS c FROM viewer_assets"
        " WHERE user_id = ?",
        (actors.admin.id,),
    )
    assert (permitted, concealed) == (int(rows[0]["n"]), int(rows[0]["c"]))
    assert concealed == 1
    page = await access.visible_assets(actors.admin)
    assert page.total == permitted - concealed
    revealed = replace(actors.admin, show_hidden=True)
    assert (await access.visible_assets(revealed)).total == permitted


async def test_the_repair_drops_a_trigger_an_earlier_build_left(
    temp_db: Database, world: World
) -> None:
    retired = "vis_stats_insert"
    assert retired in visibility.RETIRED_TRIGGERS
    await temp_db.execute(
        "CREATE TRIGGER vis_stats_insert AFTER INSERT ON viewer_assets BEGIN"
        " UPDATE viewer_stats SET permitted = permitted + 1 WHERE user_id = NEW.user_id; END"
    )
    async with temp_db.write() as connection:
        await visibility.keep_true(connection)
    names = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name = ?", (retired,)
    )
    assert names == [], "the retired trigger was left running"
    await _nothing_differs(temp_db)


_STEP_VIEWS = "SELECT name FROM sqlite_master WHERE type = 'view' AND name LIKE 'visibility_step_%'"


@pytest.mark.parametrize("with_its_trigger", [True, False], ids=["with its trigger", "alone"])
async def test_the_repair_drops_the_view_a_retired_step_sat_on(
    temp_db: Database, world: World, with_its_trigger: bool
) -> None:
    kept = {str(row["name"]) for row in await temp_db.fetch_all(_STEP_VIEWS)}
    retired = "vis_recompute_fold_answers_things"
    assert retired in visibility.RETIRED_TRIGGERS
    await temp_db.execute(
        "CREATE VIEW visibility_step_fold_answers_things (user_id) AS SELECT NULL WHERE 0"
    )
    if with_its_trigger:
        await temp_db.execute(
            "CREATE TRIGGER vis_recompute_fold_answers_things INSTEAD OF INSERT"
            " ON visibility_step_fold_answers_things BEGIN SELECT 1; END"
        )
    async with temp_db.write() as connection:
        await visibility.keep_true(connection)
    assert {str(row["name"]) for row in await temp_db.fetch_all(_STEP_VIEWS)} == kept
    assert kept, "the steps this build has kept their views"
    await _nothing_differs(temp_db)


async def test_the_repair_rebuilds_what_a_missing_trigger_would_have_missed(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await temp_db.execute("DROP TRIGGER vis_asset_user_state_insert_hidden")
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    async with temp_db.write() as connection:
        assert await visibility.differences(connection), "the drop should have opened a gap"
        await visibility.keep_true(connection)
    await _nothing_differs(temp_db)


async def test_the_rows_check_reads_rows_and_never_a_count(
    temp_db: Database, world: World, actors: Actors
) -> None:
    rows = {"missing", "extra"}
    async with temp_db.write() as connection:
        assert await visibility.row_differences(connection) == []
        await connection.execute(
            "UPDATE viewer_entity_counts SET permitted = permitted + 1"
            " WHERE (user_id, kind, object_id) = (SELECT user_id, kind, object_id"
            " FROM viewer_entity_counts ORDER BY user_id, kind, object_id LIMIT 1)"
        )
        assert await visibility.row_differences(connection) == [], "a count is not a row"
        counted = await visibility.differences(connection)
        assert counted and not {what for what, *_ in counted} & rows

        await connection.execute(
            "UPDATE viewer_assets SET concealed = 1 - concealed WHERE user_id = ? AND asset_id = ?",
            (actors.admin.id, world.solo),
        )
        found = await visibility.row_differences(connection)
        whole = await visibility.differences(connection)
    assert {what for what, *_ in found} == rows
    assert [one for one in whole if one[0] in rows] == found
    assert {what for what, *_ in whole} > rows, "the whole check still says the count"


async def test_the_whole_check_says_a_pair_counted_wrong(
    temp_db: Database, world: World, actors: Actors
) -> None:
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []
        wrong = "UPDATE viewer_pair_counts SET permitted = permitted + 1"
        assert (await connection.execute(wrong)).rowcount > 0
        assert await visibility.differences(connection), "a wrong 'seen with' count goes unsaid"


async def test_a_pair_counts_the_files_two_things_share_and_the_vault_takes_its_part(
    temp_db: Database, world: World, actors: Actors
) -> None:
    rows = await temp_db.fetch_all(
        "SELECT kind_a, id_a, kind_b, id_b, permitted, concealed FROM viewer_pair_counts"
        " WHERE user_id = ? ORDER BY permitted DESC LIMIT 1",
        (actors.admin.id,),
    )
    assert rows, "the admin sees files carrying two things, so there is a pair"
    pair = rows[0]
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    await _nothing_differs(temp_db)
    after = await temp_db.fetch_all(
        "SELECT permitted, concealed FROM viewer_pair_counts WHERE user_id = ? AND kind_a = ?"
        " AND id_a = ? AND kind_b = ? AND id_b = ?",
        (actors.admin.id, pair["kind_a"], pair["id_a"], pair["kind_b"], pair["id_b"]),
    )
    assert int(after[0]["permitted"]) == int(pair["permitted"])


_TABLE = re.compile(r"\b(?:FROM|JOIN)\s+([a-z_]+)\b")

_DECLARED = re.compile(r"\b([a-z_]+)\s*\([^)]*\)\s+AS\s*\(")

_WATCHED_ELSEWHERE = {
    "users": "a user's arrival and role are watched; the rest of the row decides nothing",
    "library_roots": "a root's existence is a copy's existence, and copies are watched",
    "viewer_assets": "the answer",
    "folder_ancestry": "kept by the folder triggers, and checked against the tree at boot",
    "visibility_places": "filled by the recompute that reads it, from tables that are watched",
}


def test_every_table_the_verdict_reads_carries_a_trigger() -> None:
    text = visibility_verdict._VERDICT_ROWS + visibility_verdict._PLACE_ROWS
    read = set(_TABLE.findall(text)) - set(_WATCHED_ELSEWHERE) - set(_DECLARED.findall(text))
    watched = {table for _name, table, _ddl in visibility.triggers()}
    assert "users" in watched
    assert "up" in set(_DECLARED.findall(text))
    assert {"sites", "usernames", "asset_usernames"} <= watched
    missing = sorted(read - watched)
    assert not missing, f"the verdict reads {missing} and no trigger watches them"


def test_the_verdict_is_one_statement_and_every_trigger_is_it() -> None:
    verdict_shape = " ".join(visibility_verdict._VERDICT_ROWS.split()).split("FROM (<<PAIRS>>)")[0]
    built = visibility._built()
    settled = "vis_recompute_" + visibility_settled.SETTLED
    for form, expected in ((built.triggers, 3), (built.version_13_triggers, 40)):
        writers = [
            ddl
            for name, _table, ddl in form
            if ("INSERT INTO viewer_assets" in ddl and name != settled)
            or "INSERT INTO visibility_decided" in ddl
        ]
        assert len(writers) >= expected
        for ddl in writers:
            assert verdict_shape in " ".join(ddl.split()), "a trigger carries a different verdict"
    named = {name for name, _t, ddl in built.triggers if "INSERT INTO viewer_assets" in ddl}
    rows = "vis_recompute_" + visibility_settled.ROWS
    assert named == {rows, "vis_recompute_user", settled}


def test_the_schema_carries_each_step_once() -> None:
    built = visibility._built()
    shared = sum(len(ddl) for _name, _table, ddl in built.triggers)
    in_place = sum(len(ddl) for _name, _table, ddl in built.version_13_triggers)
    assert shared * 10 < in_place, f"{shared} bytes of trigger text against {in_place} in place"
    for name, _table, ddl in built.triggers:
        if not name.startswith("vis_recompute_"):
            assert len(ddl) < 4_000, f"{name} carries a step instead of calling it"


def _present(rows: Sequence[Any]) -> dict[str, str]:
    return {str(row["name"]): visibility._body_of(str(row["sql"])) for row in rows}


_SINCE_56 = ("vis_recompute_withdraw", "vis_recompute_hide_")
_DROP_SINCE_56 = (
    "DROP VIEW visibility_step_withdraw",
    "DROP VIEW visibility_step_hide_root",
    "DROP VIEW visibility_step_hide_folder",
    "DROP VIEW visibility_step_hide_collection",
    "DROP VIEW visibility_step_hide_person",
    "DROP VIEW visibility_step_hide_photo_set",
    "DROP VIEW visibility_step_hide_site",
    "DROP VIEW visibility_step_hide_song",
    "DROP VIEW visibility_step_hide_tag",
)
_VIS_TRIGGERS = "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'vis_%'"


async def _written_as_version_13(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        for _name, _table, ddl in visibility._built().version_13_triggers:
            await connection.execute(ddl)


async def test_the_version_14_step_rewrites_the_triggers_and_keeps_every_answer(
    temp_db: Database, world: World, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    await hide(temp_db, "tag", world.tag, actors.guest.id)
    await _written_as_version_13(temp_db)
    stored = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 13)
    wanted = {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    assert _present(await temp_db.fetch_all(_VIS_TRIGGERS)) == wanted
    after = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    monkeypatch.undo()
    await _nothing_differs(temp_db)
    await hide(temp_db, "tag", world.tag, actors.guest.id, hidden=False)
    await _nothing_differs(temp_db)


async def test_the_version_56_step_calls_what_a_hide_and_a_grant_did_in_place(
    temp_db: Database, world: World, actors: Actors
) -> None:
    called = [name for name, _t, _d in visibility.triggers() if name.startswith(_SINCE_56)]
    assert len(called) == len(_DROP_SINCE_56)
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        for drop in _DROP_SINCE_56:
            await connection.execute(drop)
    rows = "SELECT * FROM viewer_assets ORDER BY user_id, asset_id"
    stored = [tuple(row) for row in await temp_db.fetch_all(rows)]
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 55)
    wanted = {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    assert _present(await temp_db.fetch_all(_VIS_TRIGGERS)) == wanted
    assert [tuple(row) for row in await temp_db.fetch_all(rows)] == stored
    await hide(temp_db, "tag", world.tag, actors.guest.id)
    async with temp_db.write() as connection:
        assert await visibility.differences(connection) == []


async def test_the_version_14_step_rebuilds_where_a_trigger_was_not_as_written(
    temp_db: Database, world: World, actors: Actors
) -> None:
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    await _written_as_version_13(temp_db)
    await temp_db.execute("DROP TRIGGER vis_asset_user_state_insert")
    async with temp_db.write() as connection:
        assert await visibility.differences(connection)
        await visibility.initialize(connection, 13)
    await _nothing_differs(temp_db)


async def test_the_version_24_step_calls_the_shared_parts_of_a_fold_and_keeps_every_answer(
    temp_db: Database, world: World, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    await hide(temp_db, "tag", world.tag, actors.guest.id)
    shared = ["vis_recompute_fold_read", "vis_recompute_fold_answers"]
    assert shared == [
        "vis_recompute_" + step
        for step in (visibility_settled.FOLD_READ, visibility_settled.FOLD_ANSWERS)
    ]
    async with temp_db.write() as connection:
        await connection.execute("DROP TRIGGER vis_recompute_fold_read")
        await connection.execute("DROP TRIGGER vis_recompute_fold_answers")
    stored = await temp_db.fetch_all("SELECT * FROM viewer_entity_counts ORDER BY 1, 2, 3")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 23)
    wanted = {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    present = _present(await temp_db.fetch_all(_VIS_TRIGGERS))
    assert present == wanted
    assert set(shared) <= set(present)
    after = await temp_db.fetch_all("SELECT * FROM viewer_entity_counts ORDER BY 1, 2, 3")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    monkeypatch.undo()
    await hide(temp_db, "tag", world.tag, actors.guest.id, hidden=False)
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    await _nothing_differs(temp_db)


async def test_a_grant_made_again_decides_nothing_and_one_changed_in_place_decides_both(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    await access.grant(ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    await temp_db.execute("INSERT INTO visibility_pending (user_id, asset_id) VALUES ('u', 'a')")
    await access.grant(ObjectType.TAG, world.tag, actors.guest.id, Effect.SHARE)
    left = await temp_db.fetch_all("SELECT user_id FROM visibility_pending")
    assert [row["user_id"] for row in left] == ["u"], "a grant made again ran a recompute"
    await temp_db.execute("DELETE FROM visibility_pending")
    await temp_db.execute(
        "UPDATE acl_grants SET object_type = 'person', object_id = ?"
        " WHERE object_type = 'tag' AND object_id = ?",
        (world.person, world.tag),
    )
    await _nothing_differs(temp_db)
    await temp_db.execute("UPDATE acl_grants SET effect = 'restrict' WHERE object_type = 'person'")
    await _nothing_differs(temp_db)


async def test_a_hide_moved_to_another_thing_is_stored_exactly(
    temp_db: Database, world: World, actors: Actors
) -> None:
    kept = new_id()
    await temp_db.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, 'Odile Fenwick',"
        " 'odile fenwick', 0)",
        (kept,),
    )
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (world.twin, kept)
    )
    await hide(temp_db, "person", world.person, actors.admin.id)
    await _nothing_differs(temp_db)
    await temp_db.execute(
        "UPDATE OR IGNORE person_user_state SET person_id = ? WHERE person_id = ?",
        (kept, world.person),
    )
    await _nothing_differs(temp_db)


async def test_the_folder_move_trigger_keeps_the_ancestry_exact(
    temp_db: Database, world: World
) -> None:
    rows = await temp_db.fetch_all(
        "SELECT ancestor_id, depth FROM folder_ancestry WHERE folder_id = ? ORDER BY depth",
        (world.leaf,),
    )
    assert [(row["ancestor_id"], row["depth"]) for row in rows] == [
        (world.leaf, 0),
        (world.mid, 1),
        (world.top, 2),
    ]


async def _stored(
    temp_db: Database,
) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]], list[tuple[object, ...]]]:
    rows = await temp_db.fetch_all(
        "SELECT user_id, asset_id, concealed FROM viewer_assets ORDER BY user_id, asset_id"
    )
    stats = await temp_db.fetch_all(
        "SELECT user_id, permitted, concealed FROM viewer_stats ORDER BY user_id"
    )
    counts = await temp_db.fetch_all(
        "SELECT user_id, kind, object_id, permitted, concealed FROM viewer_entity_counts"
        " ORDER BY user_id, kind, object_id"
    )
    return [tuple(r) for r in rows], [tuple(r) for r in stats], [tuple(r) for r in counts]


@dataclass(frozen=True)
class Duplicate:
    table: str
    named: str
    give_twin: str
    ignore_insert: str
    nothing_insert: str
    ignore_update: str


DUPLICATES = [
    Duplicate(
        "asset_tags",
        "tag",
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
        "INSERT OR IGNORE INTO asset_tags (asset_id, tag_id) VALUES (?, ?)",
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
        "UPDATE OR IGNORE asset_tags SET asset_id = ? WHERE asset_id = ? AND tag_id = ?",
    ),
    Duplicate(
        "asset_people",
        "person",
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
        "INSERT OR IGNORE INTO asset_people (asset_id, person_id) VALUES (?, ?)",
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
        "UPDATE OR IGNORE asset_people SET asset_id = ? WHERE asset_id = ? AND person_id = ?",
    ),
    Duplicate(
        "collection_items",
        "collection",
        "INSERT INTO collection_items (asset_id, collection_id) VALUES (?, ?)",
        "INSERT OR IGNORE INTO collection_items (asset_id, collection_id) VALUES (?, ?)",
        "INSERT INTO collection_items (asset_id, collection_id) VALUES (?, ?)"
        " ON CONFLICT DO NOTHING",
        "UPDATE OR IGNORE collection_items SET asset_id = ?"
        " WHERE asset_id = ? AND collection_id = ?",
    ),
    Duplicate(
        "photo_set_items",
        "photo_set",
        "INSERT INTO photo_set_items (asset_id, photo_set_id) VALUES (?, ?)",
        "INSERT OR IGNORE INTO photo_set_items (asset_id, photo_set_id) VALUES (?, ?)",
        "INSERT INTO photo_set_items (asset_id, photo_set_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
        "UPDATE OR IGNORE photo_set_items SET asset_id = ? WHERE asset_id = ? AND photo_set_id = ?",
    ),
    Duplicate(
        "asset_usernames",
        "username",
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
        "INSERT OR IGNORE INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
        "UPDATE OR IGNORE asset_usernames SET asset_id = ? WHERE asset_id = ? AND username_id = ?",
    ),
]


@pytest.mark.parametrize("case", DUPLICATES, ids=[case.table for case in DUPLICATES])
async def test_an_ignored_duplicate_membership_write_changes_nothing(
    case: Duplicate, temp_db: Database, world: World, actors: Actors
) -> None:
    obj = world.object_id(case.named)
    await temp_db.execute(case.give_twin, (world.twin, obj))
    await _nothing_differs(temp_db)
    before = await _stored(temp_db)
    assert any(row[1] == world.solo for row in before[0]), "the file has stored rows to lose"
    await temp_db.execute(case.ignore_insert, (world.solo, obj))
    assert await _stored(temp_db) == before, "an ignored insert moved a stored answer"
    await temp_db.execute(case.nothing_insert, (world.solo, obj))
    assert await _stored(temp_db) == before, "a do-nothing insert moved a stored answer"
    await temp_db.execute(case.ignore_update, (world.solo, world.twin, obj))
    assert await _stored(temp_db) == before, "an ignored update moved a stored answer"
    await _nothing_differs(temp_db)


async def test_an_ignored_duplicate_copy_write_changes_nothing(
    temp_db: Database, world: World, actors: Actors
) -> None:
    before = await _stored(temp_db)
    await temp_db.execute(
        "INSERT OR IGNORE INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
        " filename, status, first_seen_at, last_seen_at)"
        " SELECT 'L-dup', asset_id, root_id, folder_id, rel_path, filename, 'present', 0, 0"
        "   FROM asset_locations WHERE asset_id = ?",
        (world.solo,),
    )
    assert await _stored(temp_db) == before, "an ignored copy insert moved a stored answer"
    copies = await temp_db.fetch_all(
        "SELECT id, root_id, rel_path FROM asset_locations WHERE asset_id = ? ORDER BY id",
        (world.twin,),
    )
    assert len(copies) == 2, "the twin has two copies"
    await temp_db.execute(
        "UPDATE OR IGNORE asset_locations SET root_id = ?, rel_path = ? WHERE id = ?",
        (copies[0]["root_id"], copies[0]["rel_path"], copies[1]["id"]),
    )
    assert await _stored(temp_db) == before, "an ignored copy update moved a stored answer"
    await _nothing_differs(temp_db)


async def test_the_declared_keys_are_the_tables_own(temp_db: Database, world: World) -> None:
    for one in visibility.counted():
        declared = {tuple(key) for key in one.keys}
        enforced: set[tuple[str, ...]] = set()
        primary = await temp_db.fetch_all(
            "SELECT name, pk FROM pragma_table_info(?) WHERE pk > 0 ORDER BY pk", (one.table,)
        )
        if primary:
            enforced.add(tuple(str(row["name"]) for row in primary))
        for index in await temp_db.fetch_all(
            'SELECT name FROM pragma_index_list(?) WHERE "unique" = 1', (one.table,)
        ):
            columns = await temp_db.fetch_all(
                "SELECT name FROM pragma_index_info(?) ORDER BY seqno", (index["name"],)
            )
            enforced.add(tuple(str(row["name"]) for row in columns))
        assert declared == enforced, f"{one.table}: declared {declared}, enforced {enforced}"


def test_no_write_replaces_a_row_of_a_watched_table() -> None:
    from pathlib import Path

    watched = "|".join(sorted({table for _name, table, _ddl in visibility.triggers()}))
    replacing = re.compile(
        rf"(?:INSERT\s+OR\s+REPLACE\s+INTO|REPLACE\s+INTO)\s+(?:{watched})\b", re.I
    )
    source = Path(visibility.__file__).parents[2]
    offenders = [
        str(path.relative_to(source))
        for path in source.rglob("*.py")
        if "tests" not in path.parts and replacing.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], f"a REPLACE write into a watched table: {offenders}"


def test_a_counted_kind_is_registered_once_and_has_to_declare_its_keys() -> None:
    before = visibility.counted()
    known = before[0]
    same_kind = visibility.Counted(known.kind, "x", "c", "some_other_table", keys=(("a",),))
    with pytest.raises(ValueError, match="already known"):
        visibility.register_counted(same_kind, component=visibility.COMPONENT)
    other_keys = visibility.Counted(
        "fresh", known.source, known.column, known.table, keys=(("not_its_key",),)
    )
    with pytest.raises(ValueError, match="disagree about the table's keys"):
        visibility.register_counted(other_keys, component=visibility.COMPONENT)
    keyless = visibility.Counted("fresh", "fresh_table", "c", "fresh_table")
    with pytest.raises(ValueError, match="must declare the table's keys"):
        visibility.register_counted(keyless, component=visibility.COMPONENT)
    assert visibility.counted() == before, "a refused registration left something behind"


def test_two_kinds_over_one_table_are_one_watcher_on_both_kinds_columns() -> None:
    first = visibility.Counted("one", "t", "a", "shared", "UPDATE OF asset_id, a", keys=(("id",),))
    second = visibility.Counted("two", "t", "b", "shared", "UPDATE OF asset_id, b", keys=(("id",),))
    lone = visibility.Counted("three", "u", "c", "alone", keys=(("id",),))
    merged = visibility._watching([first, second, lone])
    assert sorted(merged) == ["alone", "shared"]
    assert merged["shared"].update == "UPDATE OF asset_id, a, b"
    assert merged["shared"].keys == (("id",),)
    assert merged["alone"] == visibility.Watched("alone", keys=(("id",),))
    every = visibility.Counted("four", "t", "d", "shared", keys=(("id",),))
    assert visibility._watching([first, every])["shared"].update == "UPDATE"


def test_a_kind_over_several_tables_watches_each_and_only_its_rows_that_say_anything() -> None:
    keys = (("id",),)
    applied = visibility.Watched("answers", "UPDATE OF state", keys, "<<ROW>>.state = 'applied'")
    several = visibility.Counted("one", "t", "a", "first", keys=keys, also=(applied,))
    assert visibility._watching([several])["answers"] == applied
    whole = visibility.Counted("two", "t", "b", "answers", "UPDATE OF other", keys=keys)
    for order in ([several, whole], [whole, several]):
        merged = visibility._watching(order)
        assert sorted(merged) == ["answers", "first"]
        assert merged["answers"].row == ""
        assert set(merged["answers"].update[len("UPDATE OF ") :].split(", ")) == {"state", "other"}
    twice = visibility.Counted("three", "t", "c", "first", keys=keys, also=(applied,))
    assert visibility._watching([several, twice])["answers"].row == applied.row


def test_a_guard_cannot_be_built_over_no_keys() -> None:
    with pytest.raises(ValueError, match="declares no keys"):
        visibility._not_already_held("asset_tags", (), updating=False)


async def test_a_trigger_this_build_has_never_known_is_reported_and_left_running(
    temp_db: Database, world: World
) -> None:
    await temp_db.execute(
        "CREATE TRIGGER vis_from_nowhere AFTER INSERT ON viewer_stats BEGIN SELECT 1; END"
    )
    async with temp_db.write() as connection:
        await visibility.keep_true(connection)
    names = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name = 'vis_from_nowhere'"
    )
    assert [row["name"] for row in names] == ["vis_from_nowhere"], "an unknown trigger was dropped"
    await _nothing_differs(temp_db)
    await temp_db.execute("DROP TRIGGER vis_from_nowhere")


_CUT_A_MARK = (
    "INSERT INTO loops (id, asset_id, start_ms, end_ms, name, created_by, created_at)"
    " VALUES (?, ?, 0, 1000, NULL, NULL, 0)"
)

_PAIRS_OF_A_MARK = (
    "SELECT kind_a, id_a, permitted, concealed FROM viewer_pair_counts"
    " WHERE user_id = ? AND kind_b = 'loop' AND id_b = ? ORDER BY kind_a, id_a"
)


async def test_a_mark_is_counted_with_every_thing_its_file_carries(
    temp_db: Database, world: World, actors: Actors
) -> None:
    mark = new_id()
    await temp_db.execute(_CUT_A_MARK, (mark, world.solo))
    await _nothing_differs(temp_db)
    rows = await temp_db.fetch_all(_PAIRS_OF_A_MARK, (actors.admin.id, mark))
    reached = {(str(row["kind_a"]), str(row["id_a"])) for row in rows}
    assert {
        ("person", world.person),
        ("tag", world.tag),
        ("collection", world.collection),
        ("username", world.username),
    } <= reached, reached
    assert all(int(row["permitted"]) == 1 and int(row["concealed"]) == 0 for row in rows)

    await hide(temp_db, "asset", world.solo, actors.admin.id)
    await _nothing_differs(temp_db)
    rows = await temp_db.fetch_all(_PAIRS_OF_A_MARK, (actors.admin.id, mark))
    assert rows, "a concealed file's mark is still counted, beside the concealed number"
    assert all(int(row["concealed"]) == 1 for row in rows), "the vault's part was not moved"

    await temp_db.execute("DELETE FROM loops WHERE id = ?", (mark,))
    await _nothing_differs(temp_db)
    assert not await temp_db.fetch_all(_PAIRS_OF_A_MARK, (actors.admin.id, mark))


_PARTNERS = (
    "SELECT permitted, shown FROM viewer_partner_counts"
    " WHERE user_id = ? AND kind = ? AND object_id = ? AND partner_kind = ?"
)


async def test_a_pair_crossing_nought_moves_the_partner_totals_of_both_its_sides(
    temp_db: Database, world: World, actors: Actors
) -> None:
    admin = actors.admin.id
    first, second = new_id(), new_id()
    await temp_db.execute(_CUT_A_MARK, (first, world.solo))
    await temp_db.execute(_CUT_A_MARK, (second, world.solo))
    await _nothing_differs(temp_db)
    before = await temp_db.fetch_all(_PARTNERS, (admin, "person", world.person, "loop"))
    assert before, "the person's file carries two marks, so the Person has loop partners"
    whole, shown = int(before[0]["permitted"]), int(before[0]["shown"])
    assert whole >= 2 and shown >= 2
    mark_side = await temp_db.fetch_all(_PARTNERS, (admin, "loop", first, "person"))
    assert [(int(r["permitted"]), int(r["shown"])) for r in mark_side] == [(1, 1)]

    await hide(temp_db, "asset", world.solo, admin)
    await _nothing_differs(temp_db)
    mark_side = await temp_db.fetch_all(_PARTNERS, (admin, "loop", first, "person"))
    assert [(int(r["permitted"]), int(r["shown"])) for r in mark_side] == [(1, 0)]
    after = await temp_db.fetch_all(_PARTNERS, (admin, "person", world.person, "loop"))
    assert (int(after[0]["permitted"]), int(after[0]["shown"])) == (whole, shown - 2)

    await temp_db.execute("DELETE FROM loops WHERE id = ?", (first,))
    await _nothing_differs(temp_db)
    assert not await temp_db.fetch_all(_PARTNERS, (admin, "loop", first, "person"))
    after = await temp_db.fetch_all(_PARTNERS, (admin, "person", world.person, "loop"))
    assert int(after[0]["permitted"]) == whole - 1


_SITE_COUNT = (
    "SELECT permitted, concealed FROM viewer_entity_counts"
    " WHERE user_id = ? AND kind = 'site' AND object_id = ?"
)


async def _site_count(temp_db: Database, user: str, site: str) -> int:
    rows = await temp_db.fetch_all(_SITE_COUNT, (user, site))
    return int(rows[0]["permitted"]) if rows else 0


async def _a_site(temp_db: Database, name: str, parent: str | None = None) -> str:
    site = new_id()
    await temp_db.execute(
        "INSERT INTO sites (id, name, name_sort, created_at, parent_id) VALUES (?, ?, ?, 0, ?)",
        (site, name, name, parent),
    )
    return site


async def _a_username(temp_db: Database, site: str | None, name: str) -> str:
    username = new_id()
    await temp_db.execute(
        "INSERT INTO usernames (id, site_id, name, name_sort, created_at) VALUES (?, ?, ?, ?, 0)",
        (username, site, name, name),
    )
    return username


async def test_a_sites_files_are_counted_once_through_every_label_and_every_change(
    temp_db: Database, world: World, actors: Actors
) -> None:
    admin = actors.admin.id
    network = await _a_site(temp_db, "network")
    label = await _a_site(temp_db, "label", network)
    other = await _a_site(temp_db, "elsewhere")
    first = await _a_username(temp_db, label, "first")
    second = await _a_username(temp_db, label, "second")
    for username in (first, second):
        await temp_db.execute(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (world.twin, username),
        )
    await _nothing_differs(temp_db)
    assert await _site_count(temp_db, admin, label) == 1
    assert await _site_count(temp_db, admin, network) == 1

    await temp_db.execute("UPDATE usernames SET site_id = ? WHERE id = ?", (other, first))
    await _nothing_differs(temp_db)
    assert await _site_count(temp_db, admin, other) == 1
    assert await _site_count(temp_db, admin, network) == 1

    await temp_db.execute("UPDATE sites SET parent_id = NULL WHERE id = ?", (label,))
    await _nothing_differs(temp_db)
    assert await _site_count(temp_db, admin, network) == 0
    await temp_db.execute("UPDATE sites SET parent_id = ? WHERE id = ?", (network, label))
    await _nothing_differs(temp_db)
    assert await _site_count(temp_db, admin, network) == 1

    await temp_db.execute("DELETE FROM usernames WHERE id = ?", (second,))
    await _nothing_differs(temp_db)
    assert await _site_count(temp_db, admin, label) == 0
    assert await _site_count(temp_db, admin, network) == 0

    third = await _a_username(temp_db, label, "third")
    await temp_db.execute(
        "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)", (world.solo, third)
    )
    assert await _site_count(temp_db, admin, network) == 1
    await temp_db.execute("DELETE FROM sites WHERE id = ?", (label,))
    await _nothing_differs(temp_db)
    assert await _site_count(temp_db, admin, network) == 0

    label = await _a_site(temp_db, "label again", network)
    await temp_db.execute("UPDATE usernames SET site_id = ? WHERE id = ?", (label, third))
    await _nothing_differs(temp_db)
    await temp_db.execute("DELETE FROM sites WHERE id = ?", (network,))
    await _nothing_differs(temp_db)
    assert await _site_count(temp_db, admin, label) == 1


async def test_an_ignored_move_of_a_username_onto_a_taken_name_changes_nothing(
    temp_db: Database, world: World, actors: Actors
) -> None:
    elsewhere = await _a_site(temp_db, "elsewhere")
    await _a_username(temp_db, elsewhere, "handle")
    await temp_db.execute(
        "UPDATE OR IGNORE usernames SET site_id = ? WHERE id = ?", (elsewhere, world.username)
    )
    await _nothing_differs(temp_db)
    assert await _site_count(temp_db, actors.admin.id, world.site) == 1


async def test_a_library_already_at_the_version_is_left_exactly_as_it_is(temp_db: Database) -> None:
    before = await temp_db.fetch_all(
        "SELECT type, name, sql FROM sqlite_master ORDER BY type, name"
    )
    async with temp_db.write() as connection:
        await visibility.initialize(connection, VERSION)
    after = await temp_db.fetch_all("SELECT type, name, sql FROM sqlite_master ORDER BY type, name")
    assert [tuple(row) for row in after] == [tuple(row) for row in before]


_STORED_SIZE = (
    "SELECT permitted, concealed, permitted_bytes, concealed_bytes FROM viewer_entity_counts"
    " WHERE user_id = ? AND kind = ? AND object_id = ?"
)
_STORED_LIBRARY_SIZE = "SELECT permitted_bytes, concealed_bytes FROM viewer_stats WHERE user_id = ?"


async def _sized(temp_db: Database, user: str, kind: str, object_id: str) -> tuple[int, int]:
    rows = await temp_db.fetch_all(_STORED_SIZE, (user, kind, object_id))
    return (int(rows[0]["permitted_bytes"]), int(rows[0]["concealed_bytes"])) if rows else (0, 0)


async def test_the_stored_sizes_are_the_sizes_of_exactly_the_files_counted(
    temp_db: Database, world: World, actors: Actors
) -> None:
    admin = actors.admin.id
    sizes = {world.solo: 1_000, world.twin: 20_000, world.loose: 300_000}
    for asset, size in sizes.items():
        await temp_db.execute("UPDATE assets SET size_bytes = ? WHERE id = ?", (size, asset))
    await _nothing_differs(temp_db)
    library = await temp_db.fetch_all(_STORED_LIBRARY_SIZE, (admin,))
    assert int(library[0]["permitted_bytes"]) == sum(sizes.values())
    assert await _sized(temp_db, admin, "person", world.person) == (1_000, 0)

    label = await _a_site(temp_db, "label")
    for name in ("first", "second"):
        username = await _a_username(temp_db, label, name)
        await temp_db.execute(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (world.twin, username),
        )
    await _nothing_differs(temp_db)
    assert await _sized(temp_db, admin, "site", label) == (20_000, 0)

    await hide(temp_db, "asset", world.solo, admin)
    await _nothing_differs(temp_db)
    assert await _sized(temp_db, admin, "person", world.person) == (1_000, 1_000)
    library = await temp_db.fetch_all(_STORED_LIBRARY_SIZE, (admin,))
    assert int(library[0]["concealed_bytes"]) == 1_000

    await temp_db.execute("UPDATE assets SET size_bytes = ? WHERE id = ?", (5_000, world.solo))
    await _nothing_differs(temp_db)
    assert await _sized(temp_db, admin, "person", world.person) == (5_000, 5_000)

    mark = new_id()
    await temp_db.execute(_CUT_A_MARK, (mark, world.solo))
    await _nothing_differs(temp_db)
    assert await _sized(temp_db, admin, "loop", mark) == (0, 0)


async def test_a_library_at_version_ten_is_given_its_sizes(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await temp_db.execute("UPDATE assets SET size_bytes = ? WHERE id = ?", (7_000, world.solo))
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        await visibility_due.write_views(connection, ())
        for table in ("viewer_stats", "viewer_entity_counts"):
            for column in ("permitted_bytes", "concealed_bytes"):
                # nosemgrep: sift-no-string-built-sql
                await connection.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        await visibility.initialize(connection, 10)
    await _nothing_differs(temp_db)
    assert await _sized(temp_db, actors.admin.id, "person", world.person) == (7_000, 0)


@pytest.mark.parametrize("on_disk", [10, 11, 12])
async def test_each_step_that_counts_a_new_kind_rebuilds_every_stored_answer(
    temp_db: Database, world: World, actors: Actors, on_disk: int
) -> None:
    await hide(temp_db, "tag", world.tag, actors.guest.id)
    async with temp_db.write() as connection:
        await connection.execute("DELETE FROM viewer_entity_counts")
        assert await visibility.differences(connection)
        await visibility.initialize(connection, on_disk)
    await _nothing_differs(temp_db)


async def test_the_library_total_says_the_size_of_what_it_counts(
    temp_db: Database, world: World, actors: Actors, access: Repository
) -> None:
    admin = actors.admin
    sizes = {world.solo: 1_000, world.twin: 20_000, world.loose: 300_000}
    for asset, size in sizes.items():
        await temp_db.execute("UPDATE assets SET size_bytes = ? WHERE id = ?", (size, asset))
    whole = await access.visible_assets(admin, limit=1)
    assert (whole.total, whole.total_bytes) == (3, 321_000)
    await hide(temp_db, "asset", world.solo, admin.id)
    shut = await access.visible_assets(admin, limit=1)
    assert (shut.total, shut.total_bytes) == (2, 320_000)
    opened = await access.visible_assets(replace(admin, show_hidden=True), limit=1)
    assert (opened.total, opened.total_bytes) == (3, 321_000)


_STORED_TIME = (
    "SELECT permitted_ms, concealed_ms FROM viewer_entity_counts"
    " WHERE user_id = ? AND kind = ? AND object_id = ?"
)


async def _timed(temp_db: Database, user: str, kind: str, object_id: str) -> tuple[int, int]:
    rows = await temp_db.fetch_all(_STORED_TIME, (user, kind, object_id))
    return (int(rows[0]["permitted_ms"]), int(rows[0]["concealed_ms"])) if rows else (0, 0)


async def test_the_stored_running_time_is_of_exactly_the_files_counted(
    temp_db: Database, world: World, actors: Actors
) -> None:
    admin = actors.admin.id
    for asset, ms in ((world.solo, 1_000), (world.twin, 20_000)):
        await temp_db.execute("UPDATE assets SET duration_ms = ? WHERE id = ?", (ms, asset))
    await _nothing_differs(temp_db)
    assert await _timed(temp_db, admin, "person", world.person) == (1_000, 0)

    label = await _a_site(temp_db, "label")
    for name in ("first", "second"):
        username = await _a_username(temp_db, label, name)
        await temp_db.execute(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, ?)",
            (world.twin, username),
        )
    await _nothing_differs(temp_db)
    assert await _timed(temp_db, admin, "site", label) == (20_000, 0)

    await hide(temp_db, "asset", world.solo, admin)
    await _nothing_differs(temp_db)
    assert await _timed(temp_db, admin, "person", world.person) == (1_000, 1_000)

    await temp_db.execute("UPDATE assets SET duration_ms = NULL WHERE id = ?", (world.solo,))
    await _nothing_differs(temp_db)
    assert await _timed(temp_db, admin, "person", world.person) == (0, 0)

    mark = new_id()
    await temp_db.execute("UPDATE assets SET duration_ms = 3000 WHERE id = ?", (world.solo,))
    await temp_db.execute(_CUT_A_MARK, (mark, world.solo))
    await _nothing_differs(temp_db)
    assert await _timed(temp_db, admin, "loop", mark) == (0, 0)


async def test_a_library_at_version_fourteen_is_given_its_running_times(
    temp_db: Database, world: World, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    async with temp_db.write() as connection:
        await visibility._drop_triggers(connection)
        await visibility_due.write_views(connection, ())
        for column in ("permitted_ms", "concealed_ms"):
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(f"ALTER TABLE viewer_entity_counts DROP COLUMN {column}")
    for asset, ms in ((world.solo, 7_000), (world.twin, 2_000)):
        await temp_db.execute("UPDATE assets SET duration_ms = ? WHERE id = ?", (ms, asset))
    stored = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 14)
    monkeypatch.undo()
    after = await temp_db.fetch_all("SELECT * FROM viewer_assets ORDER BY user_id, asset_id")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    wanted = {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    assert _present(await temp_db.fetch_all(_VIS_TRIGGERS)) == wanted
    await _nothing_differs(temp_db)
    admin = actors.admin.id
    assert await _timed(temp_db, admin, "person", world.person) == (7_000, 7_000)
    assert await _timed(temp_db, admin, "folder", world.leaf) == (9_000, 7_000)
    await temp_db.execute("UPDATE assets SET duration_ms = 9000 WHERE id = ?", (world.solo,))
    await _nothing_differs(temp_db)


_COUNT_ROWS_WRITTEN = (
    "CREATE TEMP TRIGGER {name} AFTER {event} ON viewer_assets"
    " BEGIN UPDATE rows_written SET n = n + 1; END"
)


async def test_a_share_that_changes_no_answer_rewrites_no_row(
    temp_db: Database, world: World, actors: Actors
) -> None:
    grant = (
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, ?, ?, ?, ?, 0)"
    )
    await temp_db.execute(grant, (new_id(), "root", world.root, actors.guest.id, "share"))
    async with temp_db.write() as connection:
        await connection.execute("CREATE TEMP TABLE rows_written (n INTEGER NOT NULL)")
        await connection.execute("INSERT INTO rows_written (n) VALUES (0)")
        for name, event in (("written_in", "INSERT"), ("written_out", "DELETE")):
            # nosemgrep: sift-no-string-built-sql
            await connection.execute(_COUNT_ROWS_WRITTEN.format(name=name, event=event))
        await connection.execute(grant, (new_id(), "folder", world.top, actors.guest.id, "share"))
        written = list(await connection.execute_fetchall("SELECT n FROM rows_written"))
        assert written[0][0] == 0
        await connection.execute(
            grant, (new_id(), "folder", world.mid, actors.guest.id, "restrict")
        )
        written = list(await connection.execute_fetchall("SELECT n FROM rows_written"))
        assert written[0][0] > 0
    await _nothing_differs(temp_db)


async def test_a_boot_before_the_filing_existed_has_nothing_deferred_to_file(
    temp_db: Database,
) -> None:
    async with temp_db.write() as connection:
        await visibility_settled.leave_what_is_deferred(connection)
        tables = await connection.execute_fetchall(
            "SELECT name FROM sqlite_master WHERE name LIKE 'visibility%'"
        )
    assert list(tables) == []


_FIRST_STATE = (
    "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, last_viewed_at, hidden,"
    " updated_at) VALUES (?, ?, ?, ?, ?, ?, 0)"
)


async def _held_apart(temp_db: Database, world: World, actors: Actors) -> None:
    grant = (
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, ?, ?, ?, ?, 0)"
    )
    await temp_db.execute(grant, (new_id(), "root", world.root, actors.guest.id, "share"))
    await temp_db.execute(grant, (new_id(), "site", world.site, actors.guest.id, "restrict"))
    await hide(temp_db, "person", world.person, actors.admin.id)
    await hide(temp_db, "folder", world.other, actors.guest.id)


async def test_every_write_of_a_state_row_keeps_every_answer_and_count_exactly(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _held_apart(temp_db, world, actors)
    for user in (actors.admin.id, actors.guest.id):
        other = actors.guest.id if user == actors.admin.id else actors.admin.id
        writes: list[tuple[str, tuple[object, ...]]] = [
            (_FIRST_STATE, (world.solo, user, 1, None, None, 0)),
            ("UPDATE asset_user_state SET rating = 4 WHERE user_id = ?", (user,)),
            ("UPDATE asset_user_state SET last_viewed_at = 5 WHERE user_id = ?", (user,)),
            ("UPDATE asset_user_state SET hidden = 1 WHERE user_id = ?", (user,)),
            (
                "UPDATE asset_user_state SET hidden = 0, last_viewed_at = NULL WHERE user_id = ?",
                (user,),
            ),
            ("UPDATE asset_user_state SET asset_id = ? WHERE user_id = ?", (world.twin, user)),
            ("UPDATE asset_user_state SET last_viewed_at = 9 WHERE user_id = ?", (user,)),
            ("UPDATE asset_user_state SET asset_id = ? WHERE user_id = ?", (world.loose, user)),
            ("UPDATE asset_user_state SET hidden = 1, last_viewed_at = NULL", ()),
            ("UPDATE asset_user_state SET asset_id = ? WHERE user_id = ?", (world.solo, user)),
            ("UPDATE asset_user_state SET user_id = ? WHERE user_id = ?", (other, user)),
            ("DELETE FROM asset_user_state", ()),
            (_FIRST_STATE, (world.twin, user, 0, 3, None, 0)),
            ("DELETE FROM asset_user_state", ()),
            (_FIRST_STATE, (world.twin, user, 0, None, 7, 0)),
            (_FIRST_STATE, (world.solo, user, 0, None, None, 1)),
            ("DELETE FROM asset_user_state", ()),
        ]
        for statement, params in writes:
            await temp_db.execute(statement, params)
            await _nothing_differs(temp_db)


_STATE_TRIGGERS = (
    "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'asset_user_state'"
    " AND name LIKE 'vis_%'"
)


def _without_state_triggers(path: Any) -> Any:
    copy = path.with_name("bare.sqlite3")
    source, target = sqlite3.connect(path), sqlite3.connect(copy)
    try:
        source.backup(target)
        for (name,) in target.execute(_STATE_TRIGGERS).fetchall():
            target.execute(f'DROP TRIGGER "{name}"')  # nosemgrep: sift-no-string-built-sql
        target.commit()
    finally:
        source.close()
        target.close()
    return copy


def _write_steps(
    path: Any, statement: str, params: tuple[object, ...], *, bare: bool = False
) -> int:
    where = _without_state_triggers(path) if bare else path
    connection = sqlite3.connect(where, isolation_level=None)
    steps = 0

    def step() -> int:
        nonlocal steps
        steps += 1
        return 0

    try:
        connection.execute("PRAGMA recursive_triggers = ON")
        connection.execute("SELECT count(*) FROM sqlite_master").fetchall()
        connection.execute("BEGIN")
        connection.execute("SAVEPOINT prepared")
        connection.execute(statement, params)
        connection.execute("ROLLBACK TO prepared")
        connection.set_progress_handler(step, 1)
        connection.execute(statement, params)
        connection.set_progress_handler(None, 1)
        connection.execute("ROLLBACK")
    finally:
        connection.close()
    return steps


def _trigger_steps(path: Any, statement: str, params: tuple[object, ...]) -> int:
    return _write_steps(path, statement, params) - _write_steps(path, statement, params, bare=True)


async def test_a_first_heart_or_rating_runs_no_trigger_program(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _held_apart(temp_db, world, actors)
    user = actors.admin.id
    path = temp_db.path
    hiding = _trigger_steps(path, _FIRST_STATE, (world.solo, user, 0, None, None, 1))
    viewing = _trigger_steps(path, _FIRST_STATE, (world.solo, user, 0, None, 5, 0))
    assert hiding < viewing // 3, (hiding, viewing)
    most = viewing // 5
    heart = (world.solo, user, 1, 4, None, 0)
    assert _trigger_steps(path, _FIRST_STATE, heart) < min(most, hiding), (hiding, viewing)
    await temp_db.execute(_FIRST_STATE, heart)
    for statement, params in (
        ("UPDATE asset_user_state SET rating = 2, favorite = 0 WHERE user_id = ?", (user,)),
        ("UPDATE asset_user_state SET asset_id = ? WHERE user_id = ?", (world.twin, user)),
        ("DELETE FROM asset_user_state WHERE user_id = ?", (user,)),
    ):
        assert _trigger_steps(path, statement, params) < most, statement


async def test_the_version_26_step_narrows_the_state_triggers_and_keeps_every_answer(
    temp_db: Database, world: World, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _held_apart(temp_db, world, actors)
    async with temp_db.write() as connection:
        for name, table, ddl in visibility.triggers():
            if table == "asset_user_state":
                # nosemgrep: sift-no-string-built-sql
                await connection.execute(f'DROP TRIGGER "{name}"')
                await connection.execute(re.sub(r" WHEN .* BEGIN\n", " BEGIN\n", ddl, count=1))
        await visibility_newest.find_page(connection)
    stored = await temp_db.fetch_all("SELECT * FROM viewer_entity_counts ORDER BY 1, 2, 3")

    async def no_rebuild(_connection: object) -> None:
        raise AssertionError("the step rebuilt the stored answers")

    monkeypatch.setattr(visibility, "refresh_everything", no_rebuild)
    for _ in range(2):
        async with temp_db.write() as connection:
            await visibility.initialize(connection, 25)
    wanted = {name: visibility._body_of(ddl) for name, _t, ddl in visibility.triggers()}
    assert _present(await temp_db.fetch_all(_VIS_TRIGGERS)) == wanted
    after = await temp_db.fetch_all("SELECT * FROM viewer_entity_counts ORDER BY 1, 2, 3")
    assert [tuple(row) for row in after] == [tuple(row) for row in stored]
    monkeypatch.undo()
    await temp_db.execute(_FIRST_STATE, (world.solo, actors.guest.id, 1, None, 3, 1))
    await _nothing_differs(temp_db)


async def test_a_sites_files_are_walked_from_its_usernames_never_every_filing(
    temp_db: Database, world: World
) -> None:
    await temp_db.execute("ANALYZE")
    for table, index, stat in (
        ("asset_usernames", "ix_asset_usernames_username", "186451 1622"),
        ("asset_usernames", "ix_asset_usernames_source", "186451 37291 1567 1"),
        ("asset_usernames", "sqlite_autoindex_asset_usernames_1", "186451 1 1"),
        ("usernames", "ix_usernames_site", "116 24"),
        ("usernames", "sqlite_autoindex_usernames_2", "116 24 1"),
        ("usernames", "sqlite_autoindex_usernames_1", "116 1"),
        ("sites", "ix_sites_parent", "5 5"),
        ("sites", "sqlite_autoindex_sites_1", "5 1"),
    ):
        await temp_db.execute("DELETE FROM sqlite_stat1 WHERE tbl = ? AND idx = ?", (table, index))
        await temp_db.execute("INSERT INTO sqlite_stat1 VALUES (?, ?, ?)", (table, index, stat))
    members = sites.FILES_SITES_REACH.format(ancestors="= ?")
    connection = sqlite3.connect(temp_db.path)
    try:
        connection.execute("ANALYZE sqlite_schema")
        # nosemgrep: sift-no-string-built-sql
        found = connection.execute("EXPLAIN QUERY PLAN " + members, (world.site,)).fetchall()
    finally:
        connection.close()
    plan = " | ".join(str(row[3]) for row in found)
    assert "SEARCH ac USING" in plan and "(site_id=?)" in plan, plan
    assert "SEARCH aa USING" in plan and "(username_id=?)" in plan, plan
    assert "SCAN aa" not in plan and "SCAN ac" not in plan, plan


def test_a_widening_alone_is_filed_after_its_press_and_takes_nothing_away() -> None:
    halves = visibility._built().recompute
    plain = visibility_settled.owing(halves, "SELECT 1", row="NEW")
    both = visibility_settled.owing(
        halves, "SELECT 1", row="NEW", widening="NEW.effect = 'share'", narrowing="NEW.x = 1"
    )
    alone = visibility_settled.owing(halves, "SELECT 1", row="NEW", widening="NEW.effect = 'share'")
    assert len(alone) == len(plain) + 1 < len(both)
    assert "NEW.effect = 'share'" in alone[0] and "NEW.x = 1" not in "".join(alone)
