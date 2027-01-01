# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.content import ContentStore
from sift.kernel.jobs import file_gone
from sift.kernel.ledger import Actor
from sift.slices.organize.service import (
    NotAllowed,
    NotFound,
    Organizer,
    OrganizeRefused,
    check_filename,
    claim_and_move,
)
from sift.slices.organize.transfer import GONE

from .conftest import Library

pytestmark = pytest.mark.anyio


async def test_a_rename_moves_the_file_and_the_index_follows_it(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")

    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)

    assert not (managed.path / "clip.mp4").exists()
    assert (managed.path / "holiday.mp4").exists()
    assert done.filename == "holiday.mp4"

    locations = await content_store.locations(added.asset.id)
    assert [location.rel_path for location in locations] == ["holiday.mp4"]
    assert await content_store.path_of(locations[0]) == managed.path / "holiday.mp4"


async def test_a_name_typed_without_an_extension_keeps_the_files_own(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")

    done = await organizer.rename(added.asset.id, new_name="holiday", actor=admin)

    assert done.filename == "holiday.mp4"
    assert (managed.path / "holiday.mp4").exists()
    assert not (managed.path / "holiday").exists()
    locations = await content_store.locations(added.asset.id)
    assert [location.rel_path for location in locations] == ["holiday.mp4"]

    typed = await organizer.rename(added.asset.id, new_name="holiday.mkv", actor=admin)
    assert typed.filename == "holiday.mkv"


async def test_a_renamed_file_is_still_the_same_file(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")

    await organizer.rename(added.asset.id, new_name="renamed.mp4", actor=admin)

    after = await content_store.get(added.asset.id)
    assert after is not None
    assert after.identity == added.asset.identity
    locations = await content_store.locations(added.asset.id)
    assert [location.id for location in locations] == [added.location.id]


async def test_a_move_puts_the_file_in_another_folder_and_repoints_the_index(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    (managed.path / "sorted").mkdir()
    destination = await library_store.upsert_folder(managed.root.id, "sorted")

    done = await organizer.move(added.asset.id, folder_id=destination.id, actor=admin)

    assert not (managed.path / "clip.mp4").exists()
    assert (managed.path / "sorted" / "clip.mp4").exists()
    assert done.folder_id == destination.id
    locations = await content_store.locations(added.asset.id)
    assert [location.rel_path for location in locations] == ["sorted/clip.mp4"]


async def test_a_move_into_the_folder_it_is_already_in_is_refused(
    organizer: Organizer, library_store: Any, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")
    here = await library_store.root_folder(managed.root.id)

    with pytest.raises(OrganizeRefused, match="already in that folder"):
        await organizer.move(added.asset.id, folder_id=here.id, actor=admin)

    assert (managed.path / "clip.mp4").exists()


async def test_a_move_into_another_library_folder_on_the_same_disk_works(
    organizer: Organizer,
    library_store: Any,
    content_store: Any,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    elsewhere = await library_store.root_folder(second_managed.root.id)

    moved = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)

    assert (second_managed.path / "clip.mp4").is_file()
    assert not (managed.path / "clip.mp4").exists()
    location = next(
        each
        for each in await content_store.locations(added.asset.id)
        if each.id == moved.location_id
    )
    assert (location.root_id, location.rel_path) == (second_managed.root.id, "clip.mp4")


async def test_a_move_to_a_folder_in_another_library_is_refused(
    organizer: Organizer,
    library_store: Any,
    managed: Library,
    read_only: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    elsewhere = await library_store.root_folder(read_only.root.id)

    with pytest.raises(OrganizeRefused, match="read-only"):
        await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)

    assert (managed.path / "clip.mp4").exists()


async def test_a_move_naming_no_folder_at_all_is_told_so(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(OrganizeRefused, match=r"Choose a destination folder."):
        await organizer.move(added.asset.id, folder_id="", actor=admin)


async def test_a_move_to_a_folder_that_is_not_there_is_a_not_found(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(NotFound):
        await organizer.move(added.asset.id, folder_id="01HX0000000000000000000777", actor=admin)


async def test_renaming_in_a_read_only_library_is_refused_at_the_seam(
    organizer: Organizer, read_only: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(read_only, "clip.mp4")

    with pytest.raises(OrganizeRefused, match="read-only"):
        await organizer.rename(added.asset.id, new_name="renamed.mp4", actor=admin)

    assert (read_only.path / "clip.mp4").exists()
    assert not (read_only.path / "renamed.mp4").exists()


async def test_moving_in_a_read_only_library_is_refused_at_the_seam(
    organizer: Organizer, library_store: Any, read_only: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(read_only, "clip.mp4")
    (read_only.path / "sorted").mkdir()
    destination = await library_store.upsert_folder(read_only.root.id, "sorted")

    with pytest.raises(OrganizeRefused, match="read-only"):
        await organizer.move(added.asset.id, folder_id=destination.id, actor=admin)

    assert (read_only.path / "clip.mp4").exists()


async def test_a_file_whose_library_was_removed_is_no_longer_findable(
    organizer: Organizer, library_store: Any, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")
    await library_store.delete_root(managed.root.id, actor=Actor.sift("folder"))

    with pytest.raises(NotFound):
        await organizer.rename(added.asset.id, new_name="renamed.mp4", actor=admin)


async def test_renaming_onto_a_name_that_is_taken_refuses_and_destroys_nothing(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    one = await add_file(managed, "clip.mp4")
    two = await add_file(managed, "other.jpg", source="accepted.jpg")
    occupied = (managed.path / "other.jpg").read_bytes()

    with pytest.raises(
        OrganizeRefused, match=r'" already exists in that folder. Choose a different name.'
    ):
        await organizer.rename(one.asset.id, new_name="other.jpg", actor=admin)

    assert (managed.path / "clip.mp4").exists()
    assert (managed.path / "other.jpg").read_bytes() == occupied
    assert await content_store.get(two.asset.id) is not None


async def test_moving_onto_a_taken_name_in_the_destination_is_refused(
    organizer: Organizer, library_store: Any, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")
    (managed.path / "sorted").mkdir()
    (managed.path / "sorted" / "clip.mp4").write_bytes(b"a file Sift has never seen")
    destination = await library_store.upsert_folder(managed.root.id, "sorted")
    occupied = (managed.path / "sorted" / "clip.mp4").read_bytes()

    with pytest.raises(
        OrganizeRefused,
        match="already exists in the destination folder, so Sift didn't move the file",
    ):
        await organizer.move(added.asset.id, folder_id=destination.id, actor=admin)

    assert (managed.path / "sorted" / "clip.mp4").read_bytes() == occupied


@pytest.mark.parametrize(
    "name",
    [
        "../escape.mp4",
        "..\\escape.mp4",
        "sub/escape.mp4",
        "/etc/passwd",
        "C:clip.mp4",
        "..",
        ".",
        "",
        "   ",
    ],
)
async def test_a_name_that_is_really_a_path_is_refused(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer, name: str
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(OrganizeRefused):
        await organizer.rename(added.asset.id, new_name=name, actor=admin)

    assert (managed.path / "clip.mp4").exists()


async def test_a_name_the_index_could_not_store_never_reaches_the_disk(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(OrganizeRefused):
        await organizer.rename(added.asset.id, new_name="C:clip.mp4", actor=admin)

    # quirk: On Windows joining C:clip.mp4 to a folder on C: gives clip.mp4 inside that folder, without the drive
    assert sorted(one.name for one in managed.path.iterdir()) == ["clip.mp4"]
    locations = await content_store.locations(added.asset.id)
    assert [location.rel_path for location in locations] == ["clip.mp4"]
    assert await content_store.path_of(locations[0]) == managed.path / "clip.mp4"


async def test_a_name_that_is_too_long_is_refused(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(OrganizeRefused, match="too long"):
        await organizer.rename(added.asset.id, new_name="a" * 5000, actor=admin)


@pytest.mark.skipif(
    sys.platform == "win32",
    reason=(
        "Creating a symbolic link needs a privilege an ordinary Windows account does not hold "
        "(WinError 1314). The same escape by the mechanism a Windows user actually has (a "
        "junction, which needs no privilege) is proved by the test below."
    ),
)
async def test_a_symlink_out_of_the_library_does_not_become_a_destination(
    organizer: Organizer,
    library_store: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (managed.path / "escape").symlink_to(outside)
    added = await add_file(managed, "clip.mp4")
    destination = await library_store.upsert_folder(managed.root.id, "escape")

    with pytest.raises(OrganizeRefused):
        await organizer.move(added.asset.id, folder_id=destination.id, actor=admin)

    assert not (outside / "clip.mp4").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="a junction is a Windows reparse point")
async def test_a_junction_out_of_the_library_does_not_become_a_destination(
    organizer: Organizer,
    library_store: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    tmp_path: Path,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(managed.path / "escape"), str(outside)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert made.returncode == 0, made.stderr
    added = await add_file(managed, "clip.mp4")
    destination = await library_store.upsert_folder(managed.root.id, "escape")

    with pytest.raises(OrganizeRefused):
        await organizer.move(added.asset.id, folder_id=destination.id, actor=admin)

    assert not (outside / "clip.mp4").exists()
    assert (managed.path / "clip.mp4").exists()


def test_the_name_check_refuses_a_null_byte() -> None:
    with pytest.raises(OrganizeRefused, match="line breaks"):
        check_filename("clip\x00.mp4")

    with pytest.raises(OrganizeRefused, match="line breaks"):
        check_filename("clip\n.mp4")


def test_the_name_check_refuses_a_drive_qualified_name_in_its_own_words() -> None:
    with pytest.raises(OrganizeRefused, match="Windows doesn't allow that name for a"):
        check_filename("C:clip.mp4")


def test_the_name_check_trims_and_keeps_the_rest() -> None:
    assert check_filename("  holiday.mp4  ") == "holiday.mp4"


async def test_a_guest_cannot_rename_what_they_can_see(
    organizer: Organizer,
    access: Repository,
    managed: Library,
    add_file: Any,
    guest: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await access.grant(ObjectType.ROOT, managed.root.id, guest.id, Effect.SHARE)

    with pytest.raises(NotAllowed):
        await organizer.rename(added.asset.id, new_name="renamed.mp4", actor=guest)

    assert (managed.path / "clip.mp4").exists()


async def test_a_guest_renaming_what_they_cannot_see_is_told_it_is_not_there(
    organizer: Organizer, managed: Library, add_file: Any, guest: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(NotFound):
        await organizer.rename(added.asset.id, new_name="renamed.mp4", actor=guest)


async def test_a_guest_cannot_move_what_they_can_see(
    organizer: Organizer,
    access: Repository,
    library_store: Any,
    managed: Library,
    add_file: Any,
    guest: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    (managed.path / "sorted").mkdir()
    destination = await library_store.upsert_folder(managed.root.id, "sorted")
    await access.grant(ObjectType.ROOT, managed.root.id, guest.id, Effect.SHARE)

    with pytest.raises(NotAllowed):
        await organizer.move(added.asset.id, folder_id=destination.id, actor=guest)

    assert (managed.path / "clip.mp4").exists()


async def test_an_asset_that_does_not_exist_is_a_not_found(
    organizer: Organizer, admin: Viewer
) -> None:
    with pytest.raises(NotFound):
        await organizer.rename("01HX0000000000000000000999", new_name="renamed.mp4", actor=admin)


async def test_a_file_in_two_folders_will_not_be_renamed_by_guesswork(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await add_file(managed, "copy/clip.mp4")

    with pytest.raises(OrganizeRefused, match="more than one folder"):
        await organizer.rename(added.asset.id, new_name="renamed.mp4", actor=admin)

    assert len(await content_store.locations(added.asset.id)) == 2


async def test_naming_the_copy_renames_that_one_and_leaves_the_other(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await add_file(managed, "copy/clip.mp4")

    await organizer.rename(
        added.asset.id, new_name="renamed.mp4", actor=admin, location_id=added.location.id
    )

    assert (managed.path / "renamed.mp4").exists()
    assert (managed.path / "copy" / "clip.mp4").exists()
    paths = sorted(location.rel_path for location in await content_store.locations(added.asset.id))
    assert paths == ["copy/clip.mp4", "renamed.mp4"]


async def test_naming_a_copy_that_is_not_this_asset_is_a_not_found(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(NotFound):
        await organizer.rename(
            added.asset.id,
            new_name="renamed.mp4",
            actor=admin,
            location_id="01HX0000000000000000000888",
        )


async def test_a_file_is_on_its_way_until_the_library_is_told(
    organizer: Organizer,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    content_store: ContentStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored = await add_file(managed, "clip.mp4")
    old = (stored.location.root_id, stored.location.rel_path)
    told = content_store.relocate
    meanwhile: list[bool] = []

    async def telling(*args: Any, **kwargs: Any) -> Any:
        meanwhile.append(file_gone.on_its_way(*old))
        return await told(*args, **kwargs)

    monkeypatch.setattr(content_store, "relocate", telling)
    await organizer.rename(stored.asset.id, new_name="named.mp4", actor=admin)

    assert (meanwhile, file_gone.on_its_way(*old)) == ([True], False)


def test_a_file_gone_before_its_move_is_said_and_leaves_no_placeholder(tmp_path: Path) -> None:
    with pytest.raises(OrganizeRefused) as refused:
        claim_and_move(tmp_path / "gone.mp4", tmp_path / "new.mp4")
    assert str(refused.value) == GONE
    assert list(tmp_path.iterdir()) == []
