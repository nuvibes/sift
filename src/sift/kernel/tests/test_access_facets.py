# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from dataclasses import replace

import pytest

import sift.slices.faces.schema
import sift.slices.music.schema
import sift.slices.stash_boxes.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import (
    AllOf,
    AssetFilter,
    Concealment,
    ConstraintError,
    Effect,
    Enrichment,
    FolderDepth,
    Not,
    ObjectType,
    Repository,
    Role,
    Viewer,
    Where,
    attribute_to_person,
    like_anywhere,
    link_asset_to_site,
    link_username_to_asset,
    link_username_to_asset_on,
    music_filter,
    seed_site_username,
    title_filter,
)
from sift.kernel.access.catalog import (
    MADE_BY_A_PERSON,
    count_files_filed_from,
    filenames_for_nameless_usernames,
    filenames_of_unfiled_files,
    seed_site_username_on,
    set_username_numbers,
)
from sift.kernel.access.constraints import (
    same_music_where,
)
from sift.kernel.access.repository.read_folders import _FILED_COUNTS
from sift.kernel.access.repository.views import _optional_text
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.access_helpers import (
    _EPOCH,
    _a_file_called,
    _a_shelf_of_files,
    _access_ctes,
    _an_asset,
    _migrated,
    _seed_asset,
    _shuffled,
    _somebody,
)
from sift.testing.fixtures import Actors, World, grants_of, hide
from sift.testing.writes import Writes


async def test_a_facet_counts_only_what_the_viewer_could_open(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    everything = await access.facet_counts(actors.admin, "media")
    assert {row.value: row.count for row in everything}["video"] == 3

    assert await access.facet_counts(actors.guest, "media") == []

    tagged = AssetFilter(where=Where("tags", (world.tag,)))
    counted = await access.facet_counts(actors.admin, "media", asset_filter=tagged)
    assert {row.value: row.count for row in counted} == {"video": 1}


async def test_a_walls_total_counts_what_the_filter_finds_for_this_viewer(
    access: Repository, actors: Actors, world: World
) -> None:
    tagged = AssetFilter(where=Where("tags", (world.tag,)))

    assert await access.count_visible(actors.admin, AssetFilter()) == 3
    assert await access.count_visible(actors.admin, tagged) == 1
    page = await access.visible_assets(actors.admin, asset_filter=tagged)
    assert page.total == 1
    assert await access.count_visible(actors.guest, AssetFilter()) == 0


async def test_a_size_band_and_the_filter_it_writes_hold_the_same_files(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE assets SET size_bytes = ? WHERE id = ?", (1024, world.solo))
    await temp_db.execute("UPDATE assets SET size_bytes = ? WHERE id = ?", (10_000_000, world.twin))
    await temp_db.execute(
        "UPDATE assets SET size_bytes = ? WHERE id = ?", (1_000_000_000, world.loose)
    )

    counted = {row.value: row.count for row in await access.facet_counts(actors.admin, "size")}
    assert counted == {"0..<1mb": 1, "10mb..<100mb": 1, "1gb..<5gb": 1}, (
        "the file on the cut is in the wrong band, or a band is counting nothing"
    )

    under = await access.visible_assets(
        actors.admin, asset_filter=AssetFilter(where=Where("size_max", (9_999_999,)))
    )
    assert {item.asset.id for item in under.items} == {world.solo}


async def test_a_filename_filter_matches_the_characters_that_were_typed(
    access: Repository, actors: Actors, world: World
) -> None:
    pattern = like_anywhere("solo")
    found = await access.visible_assets(
        actors.admin, asset_filter=AssetFilter(where=Where("filename", (pattern, pattern)))
    )
    assert {item.asset.id for item in found.items} == {world.solo}

    escaped = like_anywhere("s_lo")
    assert (
        await access.visible_assets(
            actors.admin, asset_filter=AssetFilter(where=Where("filename", (escaped, escaped)))
        )
    ).items == []


async def _person_of(db: Database, username_id: str) -> str | None:
    row = await db.fetch_one("SELECT person_id FROM usernames WHERE id = ?", (username_id,))
    return None if row is None or row["person_id"] is None else str(row["person_id"])


async def test_resolving_a_username_also_says_the_USERNAME_is_that_person(
    temp_db: Database,
) -> None:
    await _migrated(temp_db)
    person = await _somebody(temp_db, "Nerith")
    asset = await _an_asset(temp_db)
    _, username = await seed_site_username(
        temp_db, site="TikTok", name="nerith", made=MADE_BY_A_PERSON
    )

    assert (
        await attribute_to_person(
            temp_db, asset_id=asset, name="nerith", username_id=username, made=MADE_BY_A_PERSON
        )
        == person
    )
    assert await _person_of(temp_db, username) == person


async def test_a_username_that_CREATED_its_person_is_that_person_too(temp_db: Database) -> None:
    await _migrated(temp_db)
    asset = await _an_asset(temp_db)
    _, username = await seed_site_username(
        temp_db, site="TikTok", name="astranger", made=MADE_BY_A_PERSON
    )

    person = await attribute_to_person(
        temp_db,
        asset_id=asset,
        name="astranger",
        username_id=username,
        create_if_unknown=True,
        made=MADE_BY_A_PERSON,
    )
    assert person is not None
    assert await _person_of(temp_db, username) == person


async def test_an_AMBIGUOUS_username_leaves_it_unclaimed(temp_db: Database) -> None:
    await _migrated(temp_db)
    await _somebody(temp_db, "Ines")
    await _somebody(temp_db, "Inessa", "ines")
    asset = await _an_asset(temp_db)
    _, username = await seed_site_username(
        temp_db, site="TikTok", name="Ines", made=MADE_BY_A_PERSON
    )

    assert (
        await attribute_to_person(
            temp_db, asset_id=asset, name="Ines", username_id=username, made=MADE_BY_A_PERSON
        )
        is None
    )
    assert await _person_of(temp_db, username) is None


async def test_a_username_somebody_already_answered_for_is_not_reassigned(
    temp_db: Database,
) -> None:
    await _migrated(temp_db)
    theirs = await _somebody(temp_db, "Someone Else")
    await _somebody(temp_db, "Nerith")
    asset = await _an_asset(temp_db)
    _, username = await seed_site_username(
        temp_db, site="TikTok", name="nerith", made=MADE_BY_A_PERSON
    )
    await temp_db.execute("UPDATE usernames SET person_id = ? WHERE id = ?", (theirs, username))

    await attribute_to_person(
        temp_db, asset_id=asset, name="nerith", username_id=username, made=MADE_BY_A_PERSON
    )
    assert await _person_of(temp_db, username) == theirs


_TITLES = (
    "beach day",
    "BEACH house",
    "my_clip one",
    "myXclip two",
    "50% off",
    'say "hi" now',
    "a*b star",
    "x NEAR y",
    "cats AND dogs",
    "-minus lead",
    "title:foo",
    "ends with beach",
)

_TYPED = (
    "beach",
    "my_clip",
    "50%",
    '"hi"',
    '"',
    "a*b",
    "*",
    "NEAR",
    "x NEAR y",
    "AND dogs",
    "OR",
    "-minus",
    "title:foo",
    "beach\x00 day",
    "%",
    "_",
    "my",
)


async def test_a_title_filter_matches_what_was_typed_literally(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await _a_shelf_of_files(temp_db, world, len(_TITLES) - 3)
    rows = await temp_db.fetch_all("SELECT id FROM assets ORDER BY rowid")
    ids = [str(row["id"]) for row in rows]
    assert len(ids) == len(_TITLES)
    for asset_id, title in zip(ids, _TITLES, strict=True):
        await temp_db.execute("UPDATE assets SET title = ? WHERE id = ?", (title, asset_id))

    for typed in _TYPED:
        asked = title_filter(typed)
        where, _ = asked.predicate()
        literal = typed.replace("\x00", "")
        assert ("asset_titles_fts" in where) is (len(literal) >= 3), typed
        page = await access.visible_assets(actors.admin, limit=50, asset_filter=asked)
        wanted = {
            asset_id
            for asset_id, title in zip(ids, _TITLES, strict=True)
            if literal.lower() in title.lower()
        }
        assert {item.asset.id for item in page.items} == wanted, typed


async def test_a_title_pattern_holding_a_nul_is_answered_by_the_like_alone(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE assets SET title = 'beach day' WHERE id = ?", (world.solo,))
    asked = AssetFilter(where=Where("title", ("%bea\\\x00ch%",)))
    assert "asset_titles_fts" not in asked.predicate()[0]
    page = await access.visible_assets(actors.admin, limit=50, asset_filter=asked)
    assert world.twin not in {item.asset.id for item in page.items}


def test_a_track_filter_narrows_the_music_dimension() -> None:
    where, bound = music_filter("  plain jane  ").predicate()

    assert "music" in where
    assert bound["p0"] == "%plain jane%"


def test_the_same_music_leaf_binds_the_id_and_refuses_anything_else() -> None:
    one = "01HX0000000000000000000001"
    where, bound = AssetFilter(where=same_music_where(f"  {one} ")).predicate()
    assert "music_pairs" in where
    assert one not in where
    assert set(bound.values()) >= {one}
    for wrong in ("beach", "", "01HX000000000000000000000!"):
        with pytest.raises(ConstraintError, match="same_music"):
            same_music_where(wrong)
    with pytest.raises(ConstraintError, match="same_music"):
        Where("same_music", (1, 2, 3))


_A_PAIR = """
INSERT INTO music_pairs (a_id, b_id, ber, offset_s, windows, matching, computed_at)
VALUES (MIN(?, ?), MAX(?, ?), 0.1, 0, 5, 5, 1)
"""


async def test_the_same_music_leaf_is_one_hop_both_ways_and_never_through_a_hidden_file(
    temp_db: Database, access: Repository, actors: Actors, world: World
) -> None:
    for first, second in ((world.solo, world.twin), (world.twin, world.loose)):
        await temp_db.execute(_A_PAIR, (first, second, first, second))

    async def group(viewer: Viewer, of: str, *, negated: bool = False) -> set[str]:
        leaf = same_music_where(of)
        page = await access.visible_assets(
            viewer, limit=50, asset_filter=AssetFilter(where=Not(leaf) if negated else leaf)
        )
        return {item.asset.id for item in page.items}

    assert await group(actors.admin, world.solo) == {world.twin, world.loose}
    assert await group(actors.admin, world.loose) == {world.twin, world.solo}
    assert await group(actors.admin, world.solo, negated=True) == {world.solo}
    assert await group(actors.guest, world.solo) == set()
    await hide(temp_db, "asset", world.twin, actors.admin.id)
    assert await group(actors.admin, world.solo) == set()


def test_both_filters_escape_what_was_typed() -> None:
    assert like_anywhere("my_clip") == "%my\\_clip%"
    assert music_filter("my_clip").predicate()[1]["p0"] == like_anywhere("my_clip")
    bound = title_filter('my_"clip').predicate()[1]
    assert (bound["p0"], bound["p1"]) == ('"my_""clip"', like_anywhere('my_"clip'))


async def test_a_username_renamed_on_the_site_is_the_same_username(temp_db: Database) -> None:
    await _migrated(temp_db)
    _, first = await seed_site_username(
        temp_db,
        site="Instagram",
        name="harlowquin",
        number="40000000001",
        made=MADE_BY_A_PERSON,
    )
    _, again = await seed_site_username(
        temp_db,
        site="Instagram",
        name="harlowq",
        number="40000000001",
        made=MADE_BY_A_PERSON,
    )
    assert again == first, "a rename made a second username"
    row = await temp_db.fetch_one("SELECT name FROM usernames WHERE id = ?", (first,))
    assert row is not None
    assert row["name"] == "harlowq", "the row kept the name it used to have"


async def test_two_numbers_are_two_people_however_alike_the_names_are(temp_db: Database) -> None:
    await _migrated(temp_db)
    _, one = await seed_site_username(
        temp_db,
        site="Instagram",
        name="midnight_ivy",
        number="4000000002",
        made=MADE_BY_A_PERSON,
    )
    _, other = await seed_site_username(
        temp_db,
        site="Instagram",
        name="midnight_ivyy",
        number="40000000003",
        made=MADE_BY_A_PERSON,
    )
    assert one != other


async def test_a_number_learned_later_fills_a_blank_and_never_replaces_one(
    temp_db: Database,
) -> None:
    await _migrated(temp_db)
    _, username_id = await seed_site_username(
        temp_db, site="Instagram", name="someone", made=MADE_BY_A_PERSON
    )
    await seed_site_username(
        temp_db,
        site="Instagram",
        name="someone",
        number="12345",
        made=MADE_BY_A_PERSON,
    )
    row = await temp_db.fetch_one("SELECT number FROM usernames WHERE id = ?", (username_id,))
    assert row is not None
    assert row["number"] == "12345"


async def test_one_sites_number_never_lands_on_another_sites_username(temp_db: Database) -> None:
    await _migrated(temp_db)
    _, on_instagram = await seed_site_username(
        temp_db, site="Instagram", name="pixieoaks", made=MADE_BY_A_PERSON
    )
    _, on_tiktok = await seed_site_username(
        temp_db, site="TikTok", name="pixieoaks", made=MADE_BY_A_PERSON
    )
    filled = await set_username_numbers(temp_db, {on_instagram: "40000000001"})

    assert filled == 1
    numbers = {
        str(row["id"]): row["number"]
        for row in await temp_db.fetch_all("SELECT id, number FROM usernames", ())
    }
    assert numbers[on_instagram] == "40000000001"
    assert numbers[on_tiktok] is None, "the other site's username was given a number it never had"


async def test_a_username_whose_name_has_not_changed_is_left_alone(temp_db: Database) -> None:
    await _migrated(temp_db)
    _, first = await seed_site_username(
        temp_db,
        site="Instagram",
        name="harlowquin",
        number="40000000001",
        made=MADE_BY_A_PERSON,
    )
    _, again = await seed_site_username(
        temp_db,
        site="Instagram",
        name="harlowquin",
        number="40000000001",
        made=MADE_BY_A_PERSON,
    )

    assert again == first
    rows = await temp_db.fetch_all("SELECT name FROM usernames", ())
    assert [str(row["name"]) for row in rows] == ["harlowquin"]


async def test_a_number_with_nothing_to_write_it_on_is_skipped(temp_db: Database) -> None:
    await _migrated(temp_db)
    _, username_id = await seed_site_username(
        temp_db, site="Instagram", name="someone", made=MADE_BY_A_PERSON
    )

    assert await set_username_numbers(temp_db, {username_id: "", "": "40000000001"}) == 0

    row = await temp_db.fetch_one("SELECT number FROM usernames WHERE id = ?", (username_id,))
    assert row is not None
    assert row["number"] is None


async def test_the_upsert_on_a_connection_survives_a_rename_too(temp_db: Database) -> None:
    await _migrated(temp_db)
    async with temp_db.write() as connection:
        _, first = await seed_site_username_on(
            connection,
            site="Instagram",
            name="harlowquin",
            number="40000000001",
            made=MADE_BY_A_PERSON,
        )
    async with temp_db.write() as connection:
        _, again = await seed_site_username_on(
            connection,
            site="Instagram",
            name="harlowq",
            number="40000000001",
            made=MADE_BY_A_PERSON,
        )
    assert again == first
    row = await temp_db.fetch_one("SELECT name FROM usernames WHERE id = ?", (first,))
    assert row is not None
    assert row["name"] == "harlowq"


async def test_a_username_full_of_wildcards_is_still_a_prefix(temp_db: Database) -> None:
    await _migrated(temp_db)
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
        (root_id, "Library", "/library"),
    )
    _, username_id = await seed_site_username(
        temp_db, site="Instagram", name="a_b", made=MADE_BY_A_PERSON
    )
    await _a_file_called(temp_db, root_id, "axb_123456789.jpg")
    await _a_file_called(temp_db, root_id, "a_b_123456789.jpg")

    found = await filenames_for_nameless_usernames(temp_db, 50)
    assert [name for _, _, name in found] == ["a_b_123456789.jpg"]
    assert {got for got, _, _ in found} == {username_id}


async def test_the_unfiled_read_answers_only_files_under_no_site(temp_db: Database) -> None:
    await _migrated(temp_db)
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
        (root_id, "Library", "/library"),
    )
    await _a_file_called(temp_db, root_id, "one.jpg")
    await _a_file_called(temp_db, root_id, "two.jpg")

    before = await filenames_of_unfiled_files(temp_db)
    assert sorted(name for _, name in before) == ["one.jpg", "two.jpg"]

    _, username_id = await seed_site_username(
        temp_db, site="Instagram", name="one", made=MADE_BY_A_PERSON
    )
    filed = next(one for one, name in before if name == "one.jpg")
    await link_username_to_asset(temp_db, asset_id=filed, username_id=username_id)

    after = await filenames_of_unfiled_files(temp_db)
    assert [name for _, name in after] == ["two.jpg"]


async def test_a_file_filed_twice_is_offered_once(temp_db: Database) -> None:
    await _migrated(temp_db)
    root_id = new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
        (root_id, "Library", "/library"),
    )
    await _a_file_called(temp_db, root_id, "one.jpg")
    await _a_file_called(temp_db, root_id, "two.jpg")
    [(asset_id, _name)] = [
        one for one in await filenames_of_unfiled_files(temp_db) if one[1] == "one.jpg"
    ]
    for site in ("Instagram", "Fansly"):
        _, username_id = await seed_site_username(
            temp_db, site=site, name="one", made=MADE_BY_A_PERSON
        )
        await link_username_to_asset(temp_db, asset_id=asset_id, username_id=username_id)

    assert [name for _, name in await filenames_of_unfiled_files(temp_db)] == ["two.jpg"]


async def test_a_filing_on_a_connection_says_whether_it_wrote_anything(temp_db: Database) -> None:
    await _migrated(temp_db)
    asset_id = await _seed_asset(temp_db)
    _, username_id = await seed_site_username(
        temp_db, site="Instagram", name="one", made=MADE_BY_A_PERSON
    )
    async with temp_db.write() as connection:
        first = await link_username_to_asset_on(
            connection, asset_id=asset_id, username_id=username_id, source="filename"
        )
        again = await link_username_to_asset_on(
            connection, asset_id=asset_id, username_id=username_id, source="filename"
        )
    assert (first, again) == (True, False)


async def test_the_count_of_a_pass_s_filings_is_by_the_word_it_wrote(
    temp_db: Database, actors: Actors, world: World
) -> None:
    asset_id = world.solo
    other = world.twin
    for site in ("Instagram", "Fansly"):
        _, username_id = await seed_site_username(
            temp_db, site=site, name="one", made=MADE_BY_A_PERSON
        )
        await link_username_to_asset(
            temp_db, asset_id=asset_id, username_id=username_id, source="filename"
        )
    _, by_hand = await seed_site_username(temp_db, site="Bunkr", name="two", made=MADE_BY_A_PERSON)
    await link_username_to_asset(temp_db, asset_id=other, username_id=by_hand)

    assert await count_files_filed_from(temp_db, actors.admin, ("filename", "metadata")) == 1
    assert await count_files_filed_from(temp_db, actors.admin, ("folder", "folder")) == 0
    assert await count_files_filed_from(temp_db, actors.guest, ("filename", "metadata")) == 0

    await hide(temp_db, "asset", asset_id, actors.admin.id)
    assert await count_files_filed_from(temp_db, actors.admin, ("filename", "metadata")) == 0
    unlocked = replace(actors.admin, show_hidden=True)
    assert await count_files_filed_from(temp_db, unlocked, ("filename", "metadata")) == 1


async def test_a_site_with_no_named_poster_still_has_its_row(temp_db: Database) -> None:
    await _migrated(temp_db)
    asset_id = await _seed_asset(temp_db)
    await link_asset_to_site(temp_db, asset_id=asset_id, site="Bunkr", made=MADE_BY_A_PERSON)
    await link_asset_to_site(temp_db, asset_id=asset_id, site="Bunkr", made=MADE_BY_A_PERSON)
    rows = await temp_db.fetch_all("SELECT name FROM usernames WHERE trim(name) = ''")
    assert len(list(rows)) == 1, "one nameless row per site, and never a second"


async def test_a_username_that_is_only_spaces_is_refused(temp_db: Database) -> None:
    await _migrated(temp_db)
    for nothing in ("", "   "):
        with pytest.raises(ValueError, match="cannot be empty"):
            await seed_site_username(temp_db, site="Instagram", name=nothing, made=MADE_BY_A_PERSON)


async def test_a_by_id_read_handed_nothing_answers_nothing_rather_than_the_first_row(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access.waiting_pile_position(actors.admin, "open", "") is None
    assert await access.set_folder_vault(actors.admin, "", vault=True) is False
    assert await access.visible_username(actors.admin, "") is None
    assert await access.grant_sources(ObjectType.ITEM, "") == []
    assert await access.vault_sources(actors.admin, ObjectType.ITEM, "") == []
    assert await access.vault_sources(actors.admin, ObjectType.FOLDER, "") == []
    assert await access.vault_sources(actors.admin, ObjectType.FOLDER, world.mid) == []


def test_a_row_that_does_not_carry_a_column_reads_it_as_none() -> None:
    assert _optional_text({"note": "kept"}, "note") == "kept"  # type: ignore[arg-type]
    assert _optional_text({"note": None}, "note") is None  # type: ignore[arg-type]
    assert _optional_text({"nothing_like_it": "x"}, "note") is None  # type: ignore[arg-type]


async def test_the_stored_counts_are_nothing_for_a_user_that_has_none(
    access: Repository,
) -> None:
    nobody = Viewer(id=new_id(), role=Role.GUEST)
    assert await access.visible_counts(nobody) == (0, 0)


async def test_standing_of_answers_for_the_files_this_viewer_may_see(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await hide(temp_db, "asset", world.solo, actors.admin.id)
    asked = [world.solo, world.twin, world.loose, world.twin, "not-an-id", new_id()]

    assert await access.standing_of(actors.admin, asked) == {world.twin: False, world.loose: False}
    unlocked = replace(actors.admin, show_hidden=True)
    assert await access.standing_of(unlocked, asked) == {
        world.solo: True,
        world.twin: False,
        world.loose: False,
    }
    placeholders = replace(actors.admin, concealment=Concealment.PLACEHOLDER)
    assert (await access.standing_of(placeholders, asked))[world.solo] is True
    assert await access.standing_of(actors.guest, asked) == {}
    assert await access.standing_of(actors.admin, []) == {}


async def test_visible_folders_of_is_the_batch_form_of_get_folder(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await hide(temp_db, "folder", world.mid, actors.admin.id)
    asked = [world.top, world.mid, world.leaf, world.other, world.top, "not-an-id", new_id()]

    for viewer in (actors.admin, replace(actors.admin, show_hidden=True), actors.guest):
        found = await access.visible_folders_of(viewer, asked)
        one_at_a_time = {
            folder_id: folder
            for folder_id in dict.fromkeys(asked)
            if (folder := await access.get_folder(viewer, folder_id)) is not None
        }
        assert found == one_at_a_time
    assert set(await access.visible_folders_of(actors.admin, asked)) == {world.top, world.other}
    assert await access.visible_folders_of(actors.admin, ["", ""]) == {}


async def test_folder_summaries_count_what_the_viewer_may_see_under_each_folder(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    empty = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (empty, world.root, world.top, "top/empty", "empty"),
    )
    asked = [world.top, world.mid, world.leaf, world.other, empty, world.leaf, "not-an-id"]

    found = await access.folder_summaries(actors.admin, asked)
    assert found == {world.top: 2, world.mid: 2, world.leaf: 2, world.other: 1}
    for folder_id, files in found.items():
        folder = await access.get_folder(actors.admin, folder_id)
        assert folder is not None
        assert files == await access.folder_file_count(actors.admin, folder)

    await hide(temp_db, "asset", world.solo, actors.admin.id)
    assert await access.folder_summaries(actors.admin, [world.leaf]) == {world.leaf: 1}
    unlocked = replace(actors.admin, show_hidden=True)
    assert await access.folder_summaries(unlocked, [world.leaf]) == {world.leaf: 2}
    assert await access.folder_summaries(actors.admin, []) == {}


async def test_folder_covers_pick_the_newest_file_the_viewer_may_see_under_each_folder(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute("UPDATE assets SET added_at = ? WHERE id = ?", (10, world.solo))
    await temp_db.execute("UPDATE assets SET added_at = ? WHERE id = ?", (40, world.twin))
    empty = new_id()
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (empty, world.root, world.top, "top/empty", "empty"),
    )
    asked = [world.top, world.other, empty, "not-an-id"]

    assert await access.folder_covers(actors.admin, asked) == {
        world.top: world.twin,
        world.other: world.twin,
    }
    await hide(temp_db, "asset", world.twin, actors.admin.id)
    assert await access.folder_covers(actors.admin, asked) == {world.top: world.solo}
    unlocked = replace(actors.admin, show_hidden=True)
    assert await access.folder_covers(unlocked, asked) == {
        world.top: world.twin,
        world.other: world.twin,
    }
    assert await access.folder_covers(actors.admin, []) == {}


async def test_forget_items_drops_every_grant_naming_the_files_that_ended(
    access: Repository, actors: Actors, world: World
) -> None:
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.ITEM, world.twin, actors.guest.id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, world.other, actors.guest.id, Effect.RESTRICT)
    assert await access.can_view(actors.guest, world.solo) is True

    await access.forget_items([])
    await access.forget_items([""])
    assert len(await grants_of(access, actors.guest.id)) == 3

    await access.forget_items([world.solo, world.solo, "not-an-id", "", world.twin, new_id()])

    left = await grants_of(access, actors.guest.id)
    assert [(grant.object_type, grant.object_id) for grant in left] == [
        (ObjectType.FOLDER, world.other)
    ]
    assert await access.can_view(actors.guest, world.solo) is False


async def test_forget_items_takes_no_write_where_no_grant_names_the_files(
    access: Repository,
    actors: Actors,
    world: World,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await access.grant(ObjectType.ITEM, world.solo, actors.guest.id, Effect.SHARE)
    writes = Writes(temp_db, monkeypatch)

    await access.forget_items([world.twin, world.loose])
    assert writes.opened == 0

    await access.forget_items([world.twin, world.solo])
    assert writes.opened == 1
    assert await grants_of(access, actors.guest.id) == []


async def test_a_page_continued_after_a_row_is_the_page_the_offset_would_have_given(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    for asset_id, added_at in ((world.solo, 10), (world.twin, 20), (world.loose, 30)):
        await temp_db.execute("UPDATE assets SET added_at = ? WHERE id = ?", (added_at, asset_id))

    first = await access.visible_assets(actors.admin, limit=1, sort="newest")
    assert [item.asset.id for item in first.items] == [world.loose]
    by_offset = await access.visible_assets(actors.admin, limit=1, offset=1, sort="newest")
    continued = await access.visible_assets(actors.admin, limit=1, sort="newest", after=world.loose)
    assert [item.asset.id for item in continued.items] == [world.twin]
    assert [item.asset.id for item in continued.items] == [
        item.asset.id for item in by_offset.items
    ]
    the_rest = await access.visible_assets(actors.admin, sort="oldest", after=world.twin)
    assert [item.asset.id for item in the_rest.items] == [world.loose]


async def test_a_shuffle_continued_after_a_row_is_the_rest_of_that_shuffle(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await _a_shelf_of_files(temp_db, world, 20)
    whole = await _shuffled(access, actors, 4242, limit=50)
    began = await access.visible_assets(actors.admin, sort="random", seed=4242, limit=10)
    first = [item.asset.id for item in began.items]
    assert first == await _shuffled(access, actors, 4242, limit=10)
    by_offset = await _shuffled(access, actors, 4242, limit=10, offset=10)
    width = began.shuffle_width

    continued = await access.visible_assets(
        actors.admin, sort="random", seed=4242, limit=10, after=first[-1], shuffle_width=width
    )
    assert [item.asset.id for item in continued.items] == by_offset

    for index in range(20):
        asset_id = new_id()
        await temp_db.execute(
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
            " VALUES (?, ?, 1, 'video', 0)",
            (asset_id, f"digest-later-{index}-{asset_id}"),
        )
        await temp_db.execute(
            "INSERT INTO asset_locations"
            " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
            " VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
            (new_id(), asset_id, world.root, f"later-{index}.mp4", f"later-{index}.mp4"),
        )
    later = await access.visible_assets(
        actors.admin, sort="random", seed=4242, limit=50, after=first[-1], shuffle_width=width
    )
    afresh = await access.visible_assets(actors.admin, sort="random", seed=4242, limit=1)
    assert afresh.shuffle_width != width, "the arrivals no longer pass a power of two"
    seen_later = {item.asset.id for item in later.items}
    assert not seen_later & set(first)
    assert seen_later & set(whole) == set(whole) - set(first)


async def test_a_page_continued_after_a_row_the_viewer_may_not_see_starts_from_nothing(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await hide(temp_db, "asset", world.loose, actors.admin.id)
    for viewer, after in (
        (actors.admin, world.loose),
        (actors.admin, new_id()),
        (actors.guest, world.solo),
    ):
        page = await access.visible_assets(viewer, limit=1, sort="newest", after=after)
        assert (page.items, page.total) == ([], 0)


async def test_a_wall_with_something_arranged_in_front_of_the_sort_cannot_be_continued(
    access: Repository, actors: Actors, world: World
) -> None:
    continued = await access.visible_assets(
        actors.admin, collection_id=world.collection, after=world.solo
    )
    assert continued.items == []
    for arranged in (
        {"pinned_first": True},
        {"photo_set_id": world.photo_set},
        {"sort": "relevance"},
    ):
        with pytest.raises(ValueError, match="page by offset"):
            await access.visible_assets(actors.admin, after=world.solo, **arranged)


async def test_which_of_the_three_ways_wrote_to_a_file_is_asked_of_one_row(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    assert await access.enriched_by(world.solo) == []

    await temp_db.execute(
        "UPDATE asset_people SET source = 'stash_box' WHERE asset_id = ? AND person_id = ?",
        (world.solo, world.person),
    )
    assert await access.enriched_by(world.solo) == [Enrichment(via="stash")]

    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, 'folder')"
        " ON CONFLICT(asset_id, person_id) DO UPDATE SET source = 'folder'",
        (world.twin, world.person),
    )
    assert await access.enriched_by(world.twin) == [Enrichment(via="folder")]

    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " attribution, created_at) VALUES (?, ?, 0, 0, 1, 0.9, ?, 'matched', 0)",
        (new_id(), world.loose, world.person),
    )
    assert await access.enriched_by(world.loose) == [Enrichment(via="faces")]


async def test_a_stash_box_mark_with_no_answer_behind_it_names_the_box_its_filing_names(
    access: Repository, world: World, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at)"
        " VALUES ('box-fans', 'FansDB', 'https://example.invalid/fans', 'fansdb', 0)"
    )
    await temp_db.execute(
        "UPDATE asset_people SET source = 'stash_box' WHERE asset_id = ? AND person_id = ?",
        (world.solo, world.person),
    )
    assert await access.enriched_by(world.solo) == [Enrichment(via="stash")]

    await temp_db.execute(
        "UPDATE asset_people SET box_id = 'box-fans' WHERE asset_id = ? AND person_id = ?",
        (world.solo, world.person),
    )
    assert await access.enriched_by(world.solo) == [
        Enrichment(via="stash", name="FansDB", box="fansdb")
    ]


async def test_a_stash_box_mark_names_the_box_that_applied_the_match(
    access: Repository, world: World, temp_db: Database
) -> None:
    for box_id, name, slug in (
        ("box-older", "PMVStash", "pmvstash"),
        ("box-newer", "StashDB", None),
    ):
        await temp_db.execute(
            "INSERT INTO stash_boxes (id, name, endpoint, slug, created_at) VALUES (?, ?, ?, ?, 0)",
            (box_id, name, f"https://example.invalid/{box_id}", slug),
        )
    for box_id, decided in (("box-older", 100), ("box-newer", 200)):
        await temp_db.execute(
            "INSERT INTO asset_stash_box_matches"
            " (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)"
            " VALUES (?, ?, 'remote', '[]', 'certain', 'applied', 0, ?)",
            (world.solo, box_id, decided),
        )

    assert await access.enriched_by(world.solo) == [
        Enrichment(via="stash", name="StashDB"),
        Enrichment(via="stash", name="PMVStash", box="pmvstash"),
    ]

    await temp_db.execute(
        "UPDATE asset_stash_box_matches SET state = 'waiting' WHERE asset_id = ?", (world.solo,)
    )
    await temp_db.execute(
        "UPDATE asset_people SET source = 'stash_box' WHERE asset_id = ? AND person_id = ?",
        (world.solo, world.person),
    )
    assert await access.enriched_by(world.solo) == [Enrichment(via="stash")]


async def test_a_file_that_is_not_a_file_is_marked_by_nothing(access: Repository) -> None:
    assert await access.enriched_by("") == []
    assert await access.enriched_by("../../etc/passwd") == []
    assert await access.enriched_by(new_id()) == []


async def test_how_many_of_a_folders_files_a_pass_filed_under_somebody(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, 'folder')"
        " ON CONFLICT(asset_id, person_id) DO UPDATE SET source = 'folder'",
        (world.solo, world.person),
    )

    counts = await access.filed_counts(actors.admin, [(world.top, world.person)])
    assert counts == {(world.top, world.person): 1}
    assert await access.filed_counts(actors.admin, [(world.leaf, world.person)]) == {
        (world.leaf, world.person): 1
    }

    assert await access.filed_counts(actors.guest, [(world.top, world.person)]) == {}


async def test_a_folder_and_its_own_subfolder_count_a_persons_files_once(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, 'folder')"
        " ON CONFLICT(asset_id, person_id) DO UPDATE SET source = 'folder'",
        (world.solo, world.person),
    )
    both = [(world.top, world.person), (world.leaf, world.person)]

    assert sum((await access.filed_counts(actors.admin, both)).values()) == 2
    assert await access.filed_totals(actors.admin, both) == {world.person: 1}
    assert await access.filed_totals(actors.guest, both) == {}
    assert await access.filed_totals(actors.admin, [("../../etc", world.person)]) == {}
    several = [("", world.person), *both, (world.top, new_id())]
    assert await access.filed_totals(actors.admin, several) == {world.person: 1}


async def test_a_filed_count_asked_about_nothing_valid_asks_the_database_nothing(
    access: Repository, actors: Actors, world: World
) -> None:
    assert await access.filed_counts(actors.admin, []) == {}
    assert await access.filed_counts(actors.admin, [("../../etc", world.person)]) == {}
    assert await access.filed_counts(actors.admin, [(world.top, "not-an-id")]) == {}
    assert (
        await access.filed_counts(
            actors.admin, [(world.top, world.person), (world.top, world.person)]
        )
        == {}
    )


async def test_a_filed_count_keeps_the_viewers_verdict_a_filter_and_not_a_join(
    actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.fetch_all(
        _FILED_COUNTS, (json.dumps([[world.top, world.person]]), actors.admin.id)
    )
    where, _, guard = _FILED_COUNTS.partition("EXISTS")
    assert guard, "the filed counts read no longer asks the viewer's verdict as an EXISTS"
    assert "viewer_assets" not in where, (
        "the filed counts read joins viewer_assets, which lets the planner start from one"
        " user's whole library"
    )
    assert "viewer_assets" in guard


async def _pin(database: Database, asset_id: str, viewer: Viewer) -> None:
    await database.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, pinned, updated_at) VALUES (?, ?, 1, ?)"
        " ON CONFLICT(asset_id, user_id) DO UPDATE SET pinned = 1",
        (asset_id, viewer.id, _EPOCH),
    )


async def test_a_wall_that_curates_floats_the_pin_and_counts_it_once(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    ordinary = await access.visible_assets(actors.admin, limit=50, sort="newest")
    everything = [item.asset.id for item in ordinary.items]
    assert len(everything) > 1, "this needs more than one file to say anything"
    last = everything[-1]

    await _pin(temp_db, last, actors.admin)
    curated = await access.visible_assets(actors.admin, limit=50, sort="newest", pinned_first=True)

    shown = [item.asset.id for item in curated.items]
    assert shown[0] == last, "the pinned file did not float"
    assert shown.count(last) == 1, "the pinned file came back twice: once from each read"
    assert sorted(shown) == sorted(everything), "the walk lost or gained a row"
    assert curated.total == ordinary.total


async def test_a_page_that_is_all_pins_never_walks_at_all(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await _pin(temp_db, world.solo, actors.admin)

    page = await access.visible_assets(actors.admin, limit=1, sort="newest", pinned_first=True)

    assert [item.asset.id for item in page.items] == [world.solo]
    assert page.total > 1, "the total is the whole set, not the page"


async def test_a_wall_that_does_not_curate_leaves_the_pin_where_it_was(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    ordinary = await access.visible_assets(actors.admin, limit=50, sort="newest")
    last = [item.asset.id for item in ordinary.items][-1]

    await _pin(temp_db, last, actors.admin)

    again = await access.visible_assets(actors.admin, limit=50, sort="newest")
    assert [item.asset.id for item in again.items][-1] == last


async def test_one_more_condition_carries_everything_the_filter_already_had(
    access: Repository, actors: Actors, world: World
) -> None:
    scoped = AssetFilter(text="clip", folder_scope=((world.leaf,),))
    narrowed = scoped.also(Where("pinned"))

    assert narrowed.text == scoped.text
    assert narrowed.folder_scope == scoped.folder_scope

    where, bound = narrowed.predicate()
    plain, plain_bound = scoped.predicate()
    assert where != plain, "the extra condition was not applied"
    assert len(where) > len(plain), "the extra condition replaced the filter rather than narrowing"
    assert set(plain_bound) <= set(bound)
    assert scoped.predicate()[0] == plain

    assert narrowed.folder_depth == scoped.folder_depth


def _in_folder(folder_id: str, depth: FolderDepth = FolderDepth.SUBTREE) -> AssetFilter:
    return AssetFilter(
        where=AllOf((Where("folder", (0,)),)),
        folder_scope=((folder_id,),),
        folder_depth=depth,
    )


async def test_a_folder_scope_reaches_the_whole_subtree_by_default(
    access: Repository, actors: Actors, world: World
) -> None:
    page = await access.visible_assets(actors.admin, limit=50, asset_filter=_in_folder(world.top))
    assert {item.asset.id for item in page.items} == {world.solo, world.twin}


async def test_a_direct_folder_scope_stops_at_the_folder_it_names(
    access: Repository, actors: Actors, world: World
) -> None:
    empty = await access.visible_assets(
        actors.admin,
        limit=50,
        asset_filter=_in_folder(world.top, FolderDepth.DIRECT),
    )
    assert [item.asset.id for item in empty.items] == []

    here = await access.visible_assets(
        actors.admin,
        limit=50,
        asset_filter=_in_folder(world.leaf, FolderDepth.DIRECT),
    )
    assert {item.asset.id for item in here.items} == {world.solo, world.twin}


async def test_a_direct_folder_scope_narrows_a_wall_of_things_as_well(
    access: Repository, actors: Actors, world: World
) -> None:
    under = {
        tag.id: tag.asset_count
        for tag in (await access.list_tags(actors.admin, asset_filter=_in_folder(world.top))).items
    }
    assert under[world.tag] == 1

    directly = {
        tag.id: tag.asset_count
        for tag in (
            await access.list_tags(
                actors.admin, asset_filter=_in_folder(world.top, FolderDepth.DIRECT)
            )
        ).items
    }
    assert directly.get(world.tag, 0) == 0


async def test_a_direct_scope_matches_a_file_whose_other_copy_is_below(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO asset_locations "
        "(id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at) "
        "VALUES (?, ?, ?, ?, 'mid/twin.mp4', 'twin.mp4', 1, 1)",
        (new_id(), world.twin, world.root, world.mid),
    )

    page = await access.visible_assets(
        actors.admin, limit=50, asset_filter=_in_folder(world.mid, FolderDepth.DIRECT)
    )
    assert {item.asset.id for item in page.items} == {world.twin}


def test_a_depth_nobody_could_read_is_refused_rather_than_defaulted() -> None:
    with pytest.raises(ConstraintError):
        AssetFilter(folder_depth="everything")  # type: ignore[arg-type]


def test_every_folder_expansion_reads_the_depth() -> None:
    found = [body for name, body in _access_ctes() if name == "in_scope"]
    assert len(found) >= 8, "the folder expansion has moved; this count is the thing being held"
    for body in found:
        assert ":folder_depth_direct = 0" in body, "a folder expansion that ignores the depth"
