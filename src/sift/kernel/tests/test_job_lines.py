# SPDX-License-Identifier: AGPL-3.0-or-later
"""A task's line keeps ids and says names only to a reader who may be shown them."""

from __future__ import annotations

from dataclasses import replace

import sift.slices.insights.schema
import sift.slices.workbench.schema  # noqa: F401 (registers the tables a delete is recorded in)
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.job_lines import (
    MOST_KEPT,
    Counted,
    Kept,
    RowLines,
    Run,
    kept,
    lines_for,
    plain,
)
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.testing.fixtures import Actors, World, hide

GONE = "01HX0000000000000000000999"
WENT = "INSERT INTO gone_from_hidden (user_id, kind, thing_id) VALUES (?, ?, ?)"


async def _read(
    database: Database, access: Repository, viewer: Viewer, payload: object
) -> RowLines:
    assert isinstance(payload, dict)
    return (await lines_for(database, access, viewer, {"row": payload}))["row"]


async def test_a_file_and_a_folder_are_named_to_who_may_see_them_and_counted_to_the_rest(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    line: list[Run] = [
        "Deleted ",
        Kept("asset", world.solo, "1 file"),
        " in ",
        Kept("folder", world.top, "it"),
    ]
    payload = kept(title=line, which=("asset", [world.solo, world.twin, GONE]), total=5)
    assert "solo" not in str(payload), "a payload travels in backups, so it keeps no name"
    assert plain(line) == "Deleted 1 file in it"

    admin = await _read(temp_db, access, actors.admin, payload)
    linked = [(one.kind, one.id) for one in admin.title if one.id]
    assert linked == [("asset", world.solo), ("folder", world.top)]
    assert "1 file" not in text_of(admin.title)
    (group,) = admin.which
    assert [one.id for one in group.things] == [world.solo, world.twin]
    # The one that is gone, and named nowhere, leaves the count as well.
    assert "4" in group.words

    await access.set_asset_vault(actors.admin, world.solo, vault=True)
    # Shown as a locked tile or not at all, a file in Hidden is counted and never named.
    for reader in (actors.admin, replace(actors.admin, concealment=Concealment.PLACEHOLDER)):
        hidden = await _read(temp_db, access, reader, payload)
        assert text_of(hidden.title).startswith("Deleted 1 file in ")
        assert [one.id for one in hidden.which[0].things] == [world.twin]


async def test_a_reader_who_may_see_none_of_it_gets_the_counts_and_no_list(
    access: Repository, world: World, temp_db: Database
) -> None:
    nobody = Viewer(id="01HX0000000000000000000998", role=Role.GUEST)
    payload = kept(
        note=[Kept("asset", world.solo, "1 file"), " went."], which=("asset", [world.twin])
    )
    row = await _read(temp_db, access, nobody, payload)
    assert text_of(row.note) == "1 file went."
    assert row.which == ()


async def test_a_file_deleted_since_goes_by_the_name_its_history_line_kept_to_an_admin_alone(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    await temp_db.execute(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb)"
        " VALUES ('d1', 'filing', 't', '', '{}', 1, 'deleted')"
    )
    await temp_db.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
        " VALUES ('d1', 'asset', ?, 'clip.mp4')",
        (GONE,),
    )
    payload = kept(title=["Delete ", Kept("asset", GONE, "1 file")])
    admin = await _read(temp_db, access, actors.admin, payload)
    assert text_of(admin.title) == "Delete clip.mp4"
    assert all(one.id is None for one in admin.title), "a deleted file has nowhere to go"
    # Their Hidden held it, which is told only while Hidden is open.
    await temp_db.execute(WENT, (actors.admin.id, "asset", GONE))
    shut = await _read(temp_db, access, actors.admin, payload)
    opened = await _read(temp_db, access, replace(actors.admin, show_hidden=True), payload)
    assert "1 file" in text_of(shut.title) and opened == admin
    guest = await _read(temp_db, access, actors.guest, payload)
    assert text_of(guest.title) == "Delete 1 file"


async def test_a_folder_a_task_deleted_goes_by_the_name_its_history_line_kept(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    """The folder's row is gone with its files, so its name is read off the line of the delete."""
    folder, other = "01HX0000000000000000000931", "01HX0000000000000000000932"
    for decision, key, name in (("d3", folder, "trips/harbor"), ("d4", other, "orchard")):
        await temp_db.execute(
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
            " object_kind, object_id, object_name)"
            " VALUES (?, 'filing', 't', '', '{}', 1, 'deleted', 'folder', ?, ?)",
            (decision, key, name),
        )
    # The first file went with the folder; the second with another one, before the task reached it.
    first, second = GONE, "01HX0000000000000000000997"
    for decision, file in (("d3", first), ("d4", second)):
        await temp_db.execute(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
            " VALUES (?, 'asset', ?, 'clip.mp4')",
            (decision, file),
        )

    def line(held: dict[str, int]) -> dict[str, object]:
        return kept(
            title=[
                "Delete ",
                Kept("folder", folder, "a folder", (first, second)),
                Counted(2, " and the file inside", " and the {n} files inside", held),
            ]
        )

    admin = await _read(temp_db, access, actors.admin, line({}))
    assert text_of(admin.title) == "Delete harbor and the 2 files inside"
    assert all(one.id is None for one in admin.title), "a deleted folder has nowhere to go"
    guest = await _read(temp_db, access, actors.guest, line({}))
    assert "harbor" not in text_of(guest.title) and "a folder" in text_of(guest.title)

    # One file of it in Hidden leaves the folder named; all of them make it a folder in Hidden.
    some = await _read(temp_db, access, actors.admin, line({actors.admin.id: 1}))
    assert "harbor" in text_of(some.title)
    held = line({actors.admin.id: 2})
    shut = await _read(temp_db, access, actors.admin, held)
    assert "harbor" not in text_of(shut.title) and "a folder" in text_of(shut.title)
    opened = await _read(temp_db, access, replace(actors.admin, show_hidden=True), held)
    assert text_of(opened.title) == "Delete harbor and the 2 files inside"


async def test_a_photo_set_is_named_linked_and_counted_while_it_is_in_a_shut_hidden(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    kept_set, hidden = "01HX0000000000000000000901", "01HX0000000000000000000902"
    for key, name in ((kept_set, "harbor"), (hidden, "orchard")):
        await temp_db.execute(
            "INSERT INTO photo_sets (id, name, origin, created_at) VALUES (?, ?, 'manual', 1)",
            (key, name),
        )
    await temp_db.execute(
        "INSERT INTO photo_set_user_state (photo_set_id, user_id, hidden, updated_at) VALUES (?, ?, 1, 0)",
        (hidden, actors.admin.id),
    )
    await temp_db.execute(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb)"
        " VALUES ('d2', 'ledger', 't', '', '{}', 1, 'deleted')"
    )
    await temp_db.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
        " VALUES ('d2', 'photo_set', ?, 'shoot')",
        (GONE,),
    )

    def line(key: str) -> dict[str, object]:
        return kept(note=["Filled ", Kept("photo_set", key, "1 Photo Set"), "."])

    row = await _read(temp_db, access, actors.admin, line(kept_set))
    assert text_of(row.note) == "Filled the Photo Set harbor."
    assert [one.id for one in row.note if one.id] == [kept_set]
    row = await _read(temp_db, access, actors.admin, line(hidden))
    assert text_of(row.note) == "Filled 1 Photo Set."
    opened = replace(actors.admin, show_hidden=True)
    assert "orchard" in text_of((await _read(temp_db, access, opened, line(hidden))).note)

    # Deleted since: by its name alone, to an admin.
    row = await _read(temp_db, access, actors.admin, line(GONE))
    assert text_of(row.note) == "Filled the Photo Set shoot."
    assert all(one.id is None for one in row.note)
    # Their Hidden held it as it went, which is told with Hidden open.
    await temp_db.execute(WENT, (actors.admin.id, "photo_set", GONE))
    row = await _read(temp_db, access, actors.admin, line(GONE))
    assert text_of(row.note) == "Filled 1 Photo Set."
    row = await _read(temp_db, access, opened, line(GONE))
    assert text_of(row.note) == "Filled the Photo Set shoot."
    for key in (kept_set, GONE):
        row = await _read(temp_db, access, actors.guest, line(key))
        assert text_of(row.note) == "Filled 1 Photo Set."


async def test_a_line_that_names_nothing_keeps_nothing_and_a_long_list_is_cut(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    assert kept(title=["Deleted 3 files"]) == {}
    listed = kept(which=("asset", [f"{n}" for n in range(MOST_KEPT + 5)]))["said"]["which"]
    assert (len(listed["ids"]), listed["total"]) == (MOST_KEPT, MOST_KEPT + 5)
    assert await lines_for(temp_db, access, actors.admin, {"a": None, "b": {"mode": "x"}}) == {}


async def test_people_sites_and_tags_are_named_to_who_may_see_them_and_counted_to_the_rest(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    named = "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)"
    for key, name in (
        ("01HX0000000000000000000911", "Neve Arbor"),
        ("01HX0000000000000000000912", "Ines Dray"),
    ):
        await temp_db.execute(named, (key, name, name.lower()))
    await temp_db.execute(
        "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        ("01HX0000000000000000000913", "Northlight", "northlight"),
    )
    people = ["01HX0000000000000000000911", "01HX0000000000000000000912"]
    payload = kept(
        note=["Sift couldn't look up ", Kept("site", "01HX0000000000000000000913", "1 Site"), "."],
        which=("person", people),
    )
    admin = await _read(temp_db, access, actors.admin, payload)
    assert text_of(admin.note) == "Sift couldn't look up the Site Northlight."
    (group,) = admin.which
    assert group.words == "2 people"
    assert {one.text for one in group.things} == {"Neve Arbor", "Ines Dray"}
    guest = await _read(temp_db, access, actors.guest, payload)
    assert text_of(guest.note) == "Sift couldn't look up 1 Site."
    assert guest.which == ()


async def test_a_tag_is_named_to_who_may_see_it_and_counted_to_the_rest(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    tag = "01HX0000000000000000000921"
    await temp_db.execute(
        "INSERT INTO tags (id, name, name_sort, created_at) VALUES (?, 'harbor', 'harbor', 0)",
        (tag,),
    )
    payload = kept(note=["Sift couldn't look up ", Kept("tag", tag, "1 tag"), "."])
    admin = await _read(temp_db, access, actors.admin, payload)
    assert text_of(admin.note) == "Sift couldn't look up the tag harbor."
    assert [(one.kind, one.id) for one in admin.note if one.id] == [("tag", tag)]
    guest = await _read(temp_db, access, actors.guest, payload)
    assert text_of(guest.note) == "Sift couldn't look up 1 tag."


async def test_a_folder_in_a_shut_hidden_is_not_named(
    access: Repository, actors: Actors, world: World, temp_db: Database
) -> None:
    payload = kept(title=["Scan ", Kept("folder", world.top, "1 folder")])
    named = await _read(temp_db, access, actors.admin, payload)
    assert [one.id for one in named.title if one.id] == [world.top]

    await hide(temp_db, "folder", world.top, actors.admin.id)
    # Drawn as a locked tile or not at all, it keeps its name to itself.
    for reader in (actors.admin, replace(actors.admin, concealment=Concealment.PLACEHOLDER)):
        shut = await _read(temp_db, access, reader, payload)
        assert text_of(shut.title) == "Scan 1 folder"
    opened = await _read(temp_db, access, replace(actors.admin, show_hidden=True), payload)
    assert opened == named


async def test_a_collection_and_a_song_are_named_to_who_may_see_them_and_to_nobody_else(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    shelf, own, song = (f"01HX00000000000000000009{n}" for n in (41, 42, 43))
    made = (
        "INSERT INTO collections (id, name, name_sort, owner_id, created_at) VALUES (?, ?, ?, ?, 0)"
    )
    await temp_db.execute(made, (shelf, "harbor", "harbor", actors.admin.id))
    await temp_db.execute(made, (own, "orchard", "orchard", actors.guest.id))
    await temp_db.execute(
        "INSERT INTO songs (id, name, name_sort, created_at) VALUES (?, 'dunes', 'dunes', 0)",
        (song,),
    )
    ours, theirs, played = (
        kept(title=["Add to ", Kept(kind, key, otherwise)])
        for kind, key, otherwise in (
            ("collection", shelf, "a Collection"),
            ("collection", own, "a Collection"),
            ("song", song, "a song"),
        )
    )

    async def said(viewer: Viewer, payload: object) -> str:
        return text_of((await _read(temp_db, access, viewer, payload)).title)

    assert await said(actors.admin, ours) == "Add to the Collection harbor"
    assert await said(actors.admin, played) == "Add to the song dunes"
    linked = (await _read(temp_db, access, actors.admin, ours)).title
    assert [(one.kind, one.id) for one in linked if one.id] == [("collection", shelf)]
    # A guest's own is told to the guest and not to an admin.
    assert await said(actors.guest, theirs) == "Add to the Collection orchard"
    assert await said(actors.admin, theirs) == "Add to a Collection"
    assert await said(actors.guest, ours) == "Add to a Collection"
    assert await said(actors.guest, played) == "Add to a song"

    for kind, key in (("collection", shelf), ("song", song)):
        await hide(temp_db, kind, key, actors.admin.id)
    opened = replace(actors.admin, show_hidden=True)
    for reader in (actors.admin, replace(actors.admin, concealment=Concealment.PLACEHOLDER)):
        assert await said(reader, ours) == "Add to a Collection"
        assert await said(reader, played) == "Add to a song"
    assert await said(opened, ours) == "Add to the Collection harbor"


async def test_a_guest_is_named_to_an_admin_and_to_no_guest(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    payload = kept(title=["Share with ", Kept("login", actors.guest.id, "a guest")])
    [row] = await temp_db.fetch_all("SELECT username FROM users WHERE id = ?", (actors.guest.id,))
    admin = await _read(temp_db, access, actors.admin, payload)
    assert text_of(admin.title) == f"Share with guest {row['username']}"
    guest = await _read(temp_db, access, actors.guest, payload)
    assert text_of(guest.title) == "Share with a guest"
