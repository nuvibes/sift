# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import errno
import json
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import library_write
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.history import history_of_asset
from sift.kernel.access.job_lines import MOST_KEPT
from sift.kernel.access.sentences_pieces import text_of
from sift.kernel.content import ContentStore, DerivativeKind, Location
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ledger import MOST_SUBJECTS
from sift.kernel.reach import VAULT_LOCKED
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.delete import service, unwritable
from sift.slices.delete import service as delete_service
from sift.slices.delete.refusals import (
    IN_USE,
    IN_USE_MANY,
    MOVED_MANY,
    NOT_DELETED,
    DeleteRefused,
    Moved,
    NotAllowed,
    NotFound,
    VaultLocked,
)
from sift.slices.delete.service import Deleter, remove_directory
from sift.testing.fixtures import grants_of, hide
from sift.testing.writes import some_files

from .conftest import Library, RecordingPlaybackCache

pytestmark = pytest.mark.integration


async def test_removing_from_sift_leaves_the_file_exactly_as_it_was(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    path = managed.path / "clip.mp4"
    before = path.read_bytes()

    await deleter.remove(added.asset.id, mode="sift", actor=admin)

    assert path.exists()
    assert path.read_bytes() == before
    assert await content_store.get(added.asset.id) is None


async def test_a_file_removed_from_sift_comes_back_as_the_same_asset(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    digest = added.asset.identity

    await deleter.remove(added.asset.id, mode="sift", actor=admin)

    rescanned = await add_file(managed, "clip.mp4")

    assert rescanned.asset.identity == digest
    assert await content_store.resolve_by_identity(digest) is not None


async def test_a_guest_cannot_forget_even_what_they_can_see(
    deleter: Deleter,
    content_store: ContentStore,
    access: Repository,
    managed: Library,
    add_file: Any,
    guest: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await access.grant(ObjectType.ROOT, managed.root.id, guest.id, Effect.SHARE)

    with pytest.raises(NotAllowed):
        await deleter.remove(added.asset.id, mode="sift", actor=guest)

    assert (managed.path / "clip.mp4").exists()
    assert await content_store.get(added.asset.id) is not None


async def test_a_guest_cannot_delete_from_disk_what_they_can_see(
    deleter: Deleter,
    access: Repository,
    managed: Library,
    add_file: Any,
    guest: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await access.grant(ObjectType.ROOT, managed.root.id, guest.id, Effect.SHARE)

    with pytest.raises(NotAllowed):
        await deleter.remove(added.asset.id, mode="disk", actor=guest)

    assert (managed.path / "clip.mp4").exists()


async def test_a_guest_deleting_what_they_cannot_see_is_told_it_is_not_there(
    deleter: Deleter, managed: Library, add_file: Any, guest: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(NotFound):
        await deleter.remove(added.asset.id, mode="disk", actor=guest)
    with pytest.raises(NotFound):
        await deleter.remove(added.asset.id, mode="sift", actor=guest)

    assert (managed.path / "clip.mp4").exists()


async def test_an_asset_that_never_existed_is_not_there_either(
    deleter: Deleter, admin: Viewer
) -> None:
    with pytest.raises(NotFound):
        await deleter.remove("01HX0000000000000000000404", mode="disk", actor=admin)


async def test_naming_a_location_that_is_not_this_assets_is_not_there(
    deleter: Deleter, managed: Library, add_file: Any, admin: Viewer
) -> None:
    mine = await add_file(managed, "mine.mp4")
    other = await add_file(managed, "other.mkv", source="accepted.mkv")

    with pytest.raises(NotFound):
        await deleter.remove(mine.asset.id, mode="disk", actor=admin, location_id=other.location.id)

    assert (managed.path / "other.mkv").exists()


async def test_disk_delete_is_refused_on_a_root_nobody_opted_in_for(
    deleter: Deleter,
    content_store: ContentStore,
    read_only: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(read_only, "clip.mp4")

    with pytest.raises(
        DeleteRefused,
        match=(
            r"Sift doesn't have permission to delete the file. Check the permissions of "
            r"the file and its folder."
        ),
    ):
        await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert (read_only.path / "clip.mp4").exists()
    assert await content_store.get(added.asset.id) is not None


async def test_only_the_files_in_a_folder_sift_may_not_write_in_are_counted(
    deleter: Deleter,
    managed: Library,
    read_only: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    free = await add_file(managed, "clip.mp4")
    held = await add_file(read_only, "one.mkv", source="accepted.mkv")
    also = await add_file(read_only, "two.webm", source="accepted.webm")
    ids = [free.asset.id, held.asset.id, also.asset.id]
    asked: list[str] = []
    real = library_write.check_may_change

    async def counted(folder: Path, **how: Any) -> None:
        asked.append(folder.name)
        await real(folder, **how)

    monkeypatch.setattr(unwritable, "check_may_change", counted)

    found = await deleter.reach(ids, actor=admin)

    assert found.unwritable == 2
    assert (
        "Sift doesn't have permission to delete the file. Check the permissions of "
        "the file and its folder."
    ) in found.refusal
    assert sorted(asked) == sorted([managed.path.name, read_only.path.name])

    monkeypatch.setattr(unwritable, "MOST_FOLDERS_ASKED", 0)
    assert (await deleter.reach(ids, actor=admin)).unwritable == 0


async def test_a_picture_inside_an_archive_is_not_counted_for_its_folder_too() -> None:
    places: Any = {
        "both": [
            SimpleNamespace(id="1", root_id="r", rel_path="a.zip", inside_an_archive=True),
            SimpleNamespace(id="2", root_id="r", rel_path="a.jpg", inside_an_archive=False),
        ],
        "loose": [SimpleNamespace(id="3", root_id="r", rel_path="b.jpg", inside_an_archive=False)],
    }

    async def no(copies: Sequence[Location]) -> dict[str, str]:
        return {one.id: "No." for one in copies}

    assert await unwritable.refused_for_the_folder(places, no) == ({"loose"}, "No.")


async def test_a_file_whose_folder_is_gone_is_not_counted_as_unwritable(
    deleter: Deleter, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "away/clip.mp4")
    (managed.path / "away").rename(managed.path / "renamed")

    assert (await deleter.reach([added.asset.id], actor=admin)).unwritable == 0


async def test_the_copies_a_delete_takes_are_counted_and_not_those_it_leaves(
    deleter: Deleter, managed: Library, read_only: Library, add_file: Any, admin: Viewer
) -> None:
    for name in ("a.mp4", "b.mp4", "c.mp4"):
        twice = await add_file(managed, name)
    once = await add_file(managed, "d.webm", source="accepted.webm")
    held = await add_file(managed, "e.mkv", source="accepted.mkv")
    await add_file(read_only, "e.mkv", source="accepted.mkv")
    ids = [twice.asset.id, once.asset.id, held.asset.id]

    found = await deleter.reach(ids, actor=admin)

    assert (found.unwritable, found.extra_copies) == (1, 2)


async def test_the_safe_tier_still_works_on_a_read_only_root(
    deleter: Deleter,
    content_store: ContentStore,
    read_only: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(read_only, "clip.mp4")

    await deleter.remove(added.asset.id, mode="sift", actor=admin)

    assert (read_only.path / "clip.mp4").exists()
    assert await content_store.get(added.asset.id) is None


async def test_a_managed_root_that_has_since_become_unwritable_is_refused(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added = await add_file(managed, "clip.mp4")

    monkeypatch.setattr("sift.kernel.paths._volume_readonly", lambda path: True)

    with pytest.raises(DeleteRefused, match="read-only"):
        await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert (managed.path / "clip.mp4").exists()


async def test_a_location_pointing_at_a_root_that_is_gone_is_refused(
    deleter: Deleter, managed: Library, add_file: Any
) -> None:
    added = await add_file(managed, "clip.mp4")
    location = replace(added.location, root_id="01HX0000000000000000000404")

    with pytest.raises(
        DeleteRefused, match=r"The folder this file was in isn't in your library anymore."
    ):
        await deleter._writable_path(location)


async def test_losing_one_of_two_locations_leaves_the_asset_and_its_copy(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    first = await add_file(managed, "one.mp4")
    await add_file(managed, "two.mp4")
    assert len(await content_store.locations(first.asset.id)) == 2

    await deleter.remove(first.asset.id, mode="disk", actor=admin, location_id=first.location.id)

    assert await content_store.get(first.asset.id) is not None
    assert [place.rel_path for place in await content_store.locations(first.asset.id)] == [
        "two.mp4"
    ]
    assert not (managed.path / "one.mp4").exists()
    assert (managed.path / "two.mp4").exists()


async def test_losing_the_last_location_is_what_ends_the_asset(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "only.mp4")

    await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert await content_store.get(added.asset.id) is None
    assert not (managed.path / "only.mp4").exists()


async def test_deleting_an_asset_takes_every_copy_when_no_location_is_named(
    deleter: Deleter, managed: Library, add_file: Any, admin: Viewer
) -> None:
    added = await add_file(managed, "one.mp4")
    await add_file(managed, "two.mp4")

    await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert not (managed.path / "one.mp4").exists()
    assert not (managed.path / "two.mp4").exists()


async def test_nothing_is_deleted_when_one_of_several_folders_refuses(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    read_only: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await add_file(read_only, "clip.mp4")

    with pytest.raises(DeleteRefused):
        await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert (managed.path / "clip.mp4").exists()
    assert (read_only.path / "clip.mp4").exists()
    assert await content_store.get(added.asset.id) is not None


async def test_a_delete_from_disk_leaves_nothing_anywhere_to_recover_from(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    tmp_path: Path,
) -> None:
    added = await add_file(managed, "clip.mp4")
    body = (managed.path / "clip.mp4").read_bytes()

    await deleter.remove(added.asset.id, mode="disk", actor=admin)

    survivors = [
        path for path in tmp_path.rglob("*") if path.is_file() and path.read_bytes() == body
    ]
    assert survivors == [], "a delete from disk left a copy of the file somewhere"


async def test_a_file_not_where_sift_saw_it_is_said_to_have_moved_and_keeps_its_entry(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    moved_to = managed.path / "elsewhere.mp4"
    (managed.path / "clip.mp4").rename(moved_to)

    with pytest.raises(
        Moved, match=r"Sift couldn't find that file. If you moved it, scan its new location."
    ):
        await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert await content_store.get(added.asset.id) is not None
    assert moved_to.exists()


async def test_a_file_whose_folder_went_is_said_to_have_moved_not_to_be_read_only(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "inner/clip.mp4")
    (managed.path / "inner").rename(managed.path / "renamed")

    with pytest.raises(Moved):
        await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert await content_store.get(added.asset.id) is not None
    assert (managed.path / "renamed" / "clip.mp4").exists()


async def test_in_a_selection_the_moved_files_stay_counted_and_the_rest_go(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    here = await add_file(managed, "here.mp4")
    folder_went = await add_file(managed, "inner/clip.mp4", source="accepted.webm")
    (managed.path / "inner").rename(managed.path / "renamed")

    done = await deleter.remove_many(
        [here.asset.id, folder_went.asset.id], mode="disk", actor=admin
    )

    assert (done.removed, done.skipped, done.moved, done.reason_many) == (1, 1, 1, MOVED_MANY)
    assert not (managed.path / "here.mp4").exists()
    assert await content_store.get(folder_went.asset.id) is not None
    assert (managed.path / "renamed" / "clip.mp4").exists()


async def test_forgetting_an_asset_takes_its_grants_with_it(
    deleter: Deleter,
    access: Repository,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    guest: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await access.grant(ObjectType.ITEM, added.asset.id, guest.id, Effect.SHARE)

    await deleter.remove(added.asset.id, mode="sift", actor=admin)

    assert await grants_of(access, guest.id) == []


async def test_deleting_from_disk_takes_the_grants_too(
    deleter: Deleter,
    access: Repository,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    guest: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await access.grant(ObjectType.ITEM, added.asset.id, guest.id, Effect.RESTRICT)

    await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert await grants_of(access, guest.id) == []


async def test_losing_one_of_two_locations_keeps_the_grants(
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    guest: Viewer,
) -> None:
    first = await add_file(managed, "one.mp4")
    await add_file(managed, "two.mp4")
    await access.grant(ObjectType.ITEM, first.asset.id, guest.id, Effect.RESTRICT)

    await deleter.remove(first.asset.id, mode="sift", actor=admin, location_id=first.location.id)

    assert await content_store.get(first.asset.id) is not None
    remaining = await grants_of(access, guest.id)
    assert [(grant.object_type, grant.effect) for grant in remaining] == [
        (ObjectType.ITEM, Effect.RESTRICT)
    ]


async def test_deleting_from_disk_takes_the_pictures_made_from_it_too(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    content_store: ContentStore,
) -> None:
    added = await add_file(managed, "clip.mp4")

    thumb = content_store.derivative_path(added.asset.id, DerivativeKind.THUMB, extension="jpg")
    thumb.parent.mkdir(parents=True, exist_ok=True)
    thumb.write_bytes(b"a picture of it")
    await content_store.add_derivative(added.asset.id, DerivativeKind.THUMB, extension="jpg")
    assert thumb.exists()

    await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert not (managed.path / "clip.mp4").exists()
    assert not thumb.exists(), "the picture made from a deleted file is still in the cache"


async def test_a_cache_that_cannot_be_written_does_not_fail_the_delete(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    content_store: ContentStore,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await content_store.add_derivative(added.asset.id, DerivativeKind.THUMB, extension="jpg")

    await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert not (managed.path / "clip.mp4").exists()


async def test_the_transcoded_pieces_of_a_deleted_file_go_with_it(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    playback_cache: RecordingPlaybackCache,
) -> None:
    added = await add_file(managed, "clip.mp4")

    await deleter.remove(added.asset.id, mode="disk", actor=admin)

    assert playback_cache.discarded == [added.asset.id]


async def test_forgetting_a_file_drops_its_pieces_as_well_as_deleting_one(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    playback_cache: RecordingPlaybackCache,
) -> None:
    added = await add_file(managed, "clip.mp4")

    await deleter.remove(added.asset.id, mode="sift", actor=admin)

    assert playback_cache.discarded == [added.asset.id]
    assert (managed.path / "clip.mp4").exists(), "forgetting must not touch the file"


async def test_a_file_that_only_lost_one_of_its_places_keeps_its_pieces(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    playback_cache: RecordingPlaybackCache,
) -> None:
    first = await add_file(managed, "one.mp4")
    await add_file(managed, "two.mp4")

    await deleter.remove(first.asset.id, mode="sift", actor=admin, location_id=first.location.id)

    assert playback_cache.discarded == []


def test_a_directory_that_has_already_gone_counts_as_removed(tmp_path: Path) -> None:
    assert remove_directory(tmp_path / "never-was") is True
    holds_something = tmp_path / "full"
    holds_something.mkdir()
    (holds_something / "notes.txt").write_text("not Sift's", encoding="utf-8")
    assert remove_directory(holds_something) is False, "a folder that still holds something stays"


async def test_a_folder_the_two_stores_disagree_about_is_not_there(
    deleter: Deleter, managed: Library, admin: Viewer, monkeypatch: pytest.MonkeyPatch
) -> None:
    root_folder = await deleter._library.root_folder(managed.root.id)
    assert root_folder is not None
    inside = await deleter._library.upsert_folder(managed.root.id, "clips")

    async def gone(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(deleter._library, "get_folder", gone)

    with pytest.raises(NotFound):
        await deleter.remove_folder(inside.id, actor=admin)


async def test_a_folder_holding_something_the_actor_cannot_see_deletes_nothing(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    temp_db: Any,
) -> None:
    folder = await deleter._library.upsert_folder(managed.root.id, "clips")
    added = await add_file(managed, "clips/one.mp4", folder_id=folder.id)
    await temp_db.execute("UPDATE users SET pin_hash = 'x' WHERE id = ?", (admin.id,))
    await hide(temp_db, "asset", added.asset.id, admin.id)
    assert await deleter._library.locations_in_folder(folder.id), (
        "the file has to be recorded IN that folder, or there is nothing for the vault to hide"
    )

    with pytest.raises(DeleteRefused):
        await deleter.remove_folder(folder.id, actor=admin)

    assert (managed.path / "clips" / "one.mp4").exists(), "nothing may go while something is hidden"


async def test_a_folder_on_a_drive_that_stopped_answering_is_refused_and_keeps_its_files(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = await deleter._library.upsert_folder(managed.root.id, "clips")
    await add_file(managed, "clips/one.mp4", folder_id=folder.id)
    disk = SilentDisk(monkeypatch, library=managed.path)
    disk.hangs(delete_service, "confine", about=managed.path)
    try:
        with pytest.raises(DeleteRefused) as refused:
            await deleter.remove_folder(folder.id, actor=admin)
        assert str(refused.value) == NOT_ANSWERING
    finally:
        await disk.answers()
    assert (managed.path / "clips" / "one.mp4").exists()


async def test_a_file_concealed_by_the_asker_own_vault_says_locked_rather_than_gone(
    deleter: Deleter,
    managed: Library,
    add_file: Callable[[Library, str], Any],
    admin: Viewer,
    temp_db: Any,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    await hide(temp_db, "asset", ingested.asset.id, admin.id)

    refused = await deleter._unreachable(admin, ingested.asset.id)

    assert isinstance(refused, VaultLocked)


async def test_a_file_that_is_simply_not_there_stays_an_undifferentiated_absence(
    deleter: Deleter, admin: Viewer
) -> None:
    refused = await deleter._unreachable(admin, "01M0NOSUCHASSETIDATALL0000")

    assert isinstance(refused, NotFound)


def test_the_vault_is_the_status_a_refusal_carries_and_the_others_keep_their_own() -> None:
    from fastapi import status

    from sift.kernel.reach import ConcealedByVault
    from sift.slices.delete.router import _refusal

    assert _refusal(cast(Any, ConcealedByVault("shut"))).status_code == status.HTTP_423_LOCKED
    assert _refusal(NotFound("no such file")).status_code == status.HTTP_404_NOT_FOUND
    assert _refusal(NotAllowed("not yours")).status_code == status.HTTP_403_FORBIDDEN


async def test_a_guest_is_refused_a_whole_selection_before_any_file_is_read(
    deleter: Deleter, managed: Library, add_file: Any, guest: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(NotAllowed):
        await deleter.remove_many([added.asset.id], mode="sift", actor=guest)

    assert (managed.path / "clip.mp4").exists()


async def test_a_folder_that_refuses_a_disk_delete_is_skipped_and_the_selection_says_why(
    deleter: Deleter,
    content_store: ContentStore,
    read_only: Library,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    kept = await add_file(read_only, "kept.mp4")
    gone = await add_file(managed, "gone.webm", source="accepted.webm")

    done = await deleter.remove_many([kept.asset.id, gone.asset.id], mode="disk", actor=admin)

    assert (done.removed, done.skipped, done.vault_locked) == (1, 1, False)
    assert (
        done.reason is not None
        and (
            "Sift doesn't have permission to delete the file. Check the permissions of "
            "the file and its folder."
        )
        in done.reason
    )
    assert (read_only.path / "kept.mp4").exists()
    assert not (managed.path / "gone.webm").exists()
    assert await content_store.get(kept.asset.id) is not None


async def test_the_vault_keeps_its_sentence_over_a_folders_refusal(
    deleter: Deleter,
    temp_db: Any,
    read_only: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    hidden = await add_file(read_only, "hidden.webm", source="accepted.webm")
    refused = await add_file(read_only, "refused.mp4")
    await hide(temp_db, "asset", hidden.asset.id, admin.id)

    done = await deleter.remove_many([hidden.asset.id, refused.asset.id], mode="disk", actor=admin)

    assert (done.removed, done.skipped, done.vault_locked) == (0, 2, True)
    assert done.reason == VAULT_LOCKED
    assert (read_only.path / "hidden.webm").exists()
    assert (read_only.path / "refused.mp4").exists()


def _refusing(monkeypatch: pytest.MonkeyPatch, name: str, error: OSError) -> None:
    real = service._unlink

    def delete(target: Path) -> None:
        if target.name == name:
            raise error
        real(target)

    monkeypatch.setattr(service, "_unlink", delete)


def _held(code: int) -> OSError:
    error = PermissionError(errno.EACCES, "The process cannot access the file")
    error.winerror = code  # type: ignore[attr-defined,unused-ignore]
    return error


@pytest.mark.parametrize(
    "error", [_held(32), _held(33), OSError(errno.EBUSY, "busy")], ids=["sharing", "lock", "busy"]
)
async def test_a_file_another_process_holds_open_is_skipped_counted_and_the_rest_go(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
    error: OSError,
) -> None:
    held = await add_file(managed, "held.mp4")
    gone = await add_file(managed, "gone.webm", source="accepted.webm")
    _refusing(monkeypatch, "held.mp4", error)

    done = await deleter.remove_many([held.asset.id, gone.asset.id], mode="disk", actor=admin)

    assert (done.removed, done.skipped, done.in_use, done.vault_locked) == (1, 1, 1, False)
    assert done.held == (held.asset.id,)
    assert (done.reason, done.reason_many) == (IN_USE, IN_USE_MANY)
    assert (managed.path / "held.mp4").exists()
    assert not (managed.path / "gone.webm").exists()
    assert await content_store.get(held.asset.id) is not None
    assert await content_store.get(gone.asset.id) is None


async def test_a_file_with_one_copy_held_open_forgets_the_copy_that_went_and_stays(
    deleter: Deleter,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = await add_file(managed, "a/clip.mp4")
    second = await add_file(managed, "b/held.mp4")
    assert first.asset.id == second.asset.id
    _refusing(monkeypatch, "held.mp4", _held(32))

    done = await deleter.remove_many([first.asset.id], mode="disk", actor=admin)

    assert (done.removed, done.in_use, done.held) == (0, 1, (first.asset.id,))
    assert not (managed.path / "a" / "clip.mp4").exists()
    assert [one.filename for one in await content_store.locations(first.asset.id)] == ["held.mp4"]


async def test_any_other_refusal_from_the_disk_is_skipped_with_its_own_reason(
    deleter: Deleter,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kept = await add_file(managed, "kept.mp4")
    _refusing(monkeypatch, "kept.mp4", OSError(errno.EIO, "input/output error"))

    done = await deleter.remove_many([kept.asset.id], mode="disk", actor=admin)

    assert (done.removed, done.skipped, done.in_use, done.reason) == (0, 1, 0, NOT_DELETED)
    assert (managed.path / "kept.mp4").exists()


async def test_a_held_file_leaves_the_vaults_sentence_standing(
    deleter: Deleter,
    temp_db: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hidden = await add_file(managed, "hidden.webm", source="accepted.webm")
    held = await add_file(managed, "held.mp4")
    await hide(temp_db, "asset", hidden.asset.id, admin.id)
    _refusing(monkeypatch, "held.mp4", _held(32))

    done = await deleter.remove_many([hidden.asset.id, held.asset.id], mode="disk", actor=admin)

    assert (done.removed, done.skipped, done.in_use, done.reason) == (0, 2, 1, VAULT_LOCKED)


A_PERSON = "Neve Alder"
A_TAG = "poolside"


async def a_person(database: Any, name: str) -> str:
    person_id = new_id()
    await database.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)", (person_id, name)
    )
    return person_id


async def on_person(database: Any, asset_id: str, person_id: str) -> None:
    await database.execute(
        "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset_id, person_id)
    )


async def subjects_of_events(database: Any) -> list[tuple[str, str]]:
    rows = await database.fetch_all(
        "SELECT s.kind AS kind, s.name AS name FROM workbench_decision_subjects s"
        " JOIN workbench_decisions d ON d.id = s.decision_id"
        " ORDER BY d.id, s.rowid"
    )
    return [(str(row["kind"]), str(row["name"])) for row in rows]


async def test_a_delete_names_what_the_file_was_on(
    deleter: Deleter,
    temp_db: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await on_person(temp_db, added.asset.id, await a_person(temp_db, A_PERSON))
    tag_id = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)", (tag_id, A_TAG)
    )
    await temp_db.execute(
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (added.asset.id, tag_id)
    )

    await deleter.remove(added.asset.id, mode="sift", actor=admin)

    assert await subjects_of_events(temp_db) == [
        ("asset", "clip.mp4"),
        ("person", A_PERSON),
        ("tag", A_TAG),
    ]


async def test_a_file_on_more_than_the_ceiling_names_seven_and_keeps_them_all(
    deleter: Deleter,
    temp_db: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    for at in range(10):
        await on_person(temp_db, added.asset.id, await a_person(temp_db, f"{A_PERSON} {at}"))

    await deleter.remove(added.asset.id, mode="sift", actor=admin)

    named = await subjects_of_events(temp_db)
    assert len(named) == MOST_SUBJECTS
    assert [name for _, name in named[1:]] == [f"{A_PERSON} {at}" for at in range(7)]
    rows = await temp_db.fetch_all("SELECT payload AS payload FROM workbench_decisions")
    said = json.loads(str(rows[0]["payload"]))
    assert said["from"] == "sift"
    assert "more" not in said, "nothing reads how many were left out"
    assert [one["name"] for one in said["people"]] == [f"{A_PERSON} {at}" for at in range(10)]


async def test_a_deleted_file_keeps_what_insights_needs_once_it_is_gone(
    deleter: Deleter,
    temp_db: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    person = await a_person(temp_db, A_PERSON)
    await on_person(temp_db, added.asset.id, person)
    tag_id = new_id()
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES (?, ?, 0)", (tag_id, A_TAG)
    )
    await temp_db.execute(
        "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, ?)", (added.asset.id, tag_id)
    )
    song = new_id()
    await temp_db.execute(
        "INSERT INTO songs (id, name, created_at) VALUES (?, 'Tidewater', 0)", (song,)
    )
    await temp_db.execute(
        "INSERT INTO song_files (asset_id, song_id) VALUES (?, ?)", (added.asset.id, song)
    )
    facts = await temp_db.fetch_all(
        "SELECT size_bytes, media_type, added_at, duration_ms FROM assets WHERE id = ?",
        (added.asset.id,),
    )

    await deleter.remove(added.asset.id, mode="disk", actor=admin)

    rows = await temp_db.fetch_all("SELECT payload AS payload FROM workbench_decisions")
    said = json.loads(str(rows[0]["payload"]))
    assert said["from"] == "disk"
    assert (said["size"], said["kind"], said["arrived"], said["length_ms"]) == tuple(facts[0])
    assert said["song"] == {"id": song, "name": "Tidewater"}
    assert said["people"] == [{"id": person, "name": A_PERSON}]
    assert said["tags"] == [{"id": tag_id, "name": A_TAG}]


async def test_a_delete_over_a_selection_names_each_file_s_own_things(
    deleter: Deleter,
    temp_db: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    one = await add_file(managed, "one.mp4")
    two = await add_file(managed, "two.webm", source="accepted.webm")
    await on_person(temp_db, one.asset.id, await a_person(temp_db, A_PERSON))

    await deleter.remove_many([one.asset.id, two.asset.id], mode="sift", actor=admin)

    assert sorted(await subjects_of_events(temp_db)) == sorted(
        [("asset", "one.mp4"), ("person", A_PERSON), ("asset", "two.webm")]
    )


async def test_a_folder_whose_file_has_a_copy_elsewhere_says_the_file_stays_and_the_folder_went(
    deleter: Deleter,
    access: Repository,
    content_store: ContentStore,
    temp_db: Database,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    folder = await deleter._library.upsert_folder(managed.root.id, "clips")
    inside = await add_file(managed, "clips/one.mp4", folder_id=folder.id)
    await add_file(managed, "two.mp4")
    assert len(await content_store.locations(inside.asset.id)) == 2

    await deleter.remove_folder(folder.id, actor=admin)

    assert not (managed.path / "clips" / "one.mp4").exists()
    assert (managed.path / "two.mp4").exists()
    assert await content_store.get(inside.asset.id) is not None
    assert sorted(await subjects_of_events(temp_db)) == [("asset", "one.mp4"), ("folder", "clips")]
    on_its_page = await history_of_asset(temp_db, access, admin, inside.asset.id)
    [said] = [text_of(one.pieces) for one in on_its_page if one.kind == "deleted"]
    assert said.endswith(
        " from the disk, and the file stays in Sift because another folder has a copy"
    )
    assert "deleted a copy of " in said


@pytest.mark.parametrize("together", [True, False])
@pytest.mark.parametrize("folder_gone", [True, False])
async def test_a_copy_a_scan_found_missing_does_not_keep_a_file_whose_other_copy_was_deleted(
    managed: Library,
    deleter: Deleter,
    add_file: Any,
    content_store: ContentStore,
    admin: Viewer,
    together: bool,
    folder_gone: bool,
) -> None:
    (managed.path / "old").mkdir()
    one = await add_file(managed, "a.mp4")
    await add_file(managed, "old/copy.mp4")
    places = await content_store.locations(one.asset.id)
    (managed.path / "old" / "copy.mp4").unlink()
    if folder_gone:
        (managed.path / "old").rmdir()
    await content_store.mark_missing(next(p.id for p in places if p.rel_path != "a.mp4"))

    if together:
        done = await deleter.remove_many([one.asset.id], mode="disk", actor=admin)
        assert (done.removed, done.moved) == (1, 0)
    else:
        await deleter.remove(one.asset.id, mode="disk", actor=admin)

    assert not (managed.path / "a.mp4").exists()
    assert await content_store.existing_ids([one.asset.id]) == set()


async def test_a_file_whose_every_copy_is_missing_is_said_to_have_moved(
    managed: Library,
    deleter: Deleter,
    add_file: Any,
    content_store: ContentStore,
    admin: Viewer,
) -> None:
    one = await add_file(managed, "a.mp4")
    (managed.path / "a.mp4").rename(managed.path / "elsewhere.bin")
    await content_store.mark_missing((await content_store.locations(one.asset.id))[0].id)

    done = await deleter.remove_many([one.asset.id], mode="disk", actor=admin)

    assert (done.removed, done.moved) == (0, 1)
    assert await content_store.existing_ids([one.asset.id]) == {one.asset.id}
    assert (managed.path / "elsewhere.bin").exists()


async def test_the_standing_of_a_selection_is_an_admins_question(
    deleter: Deleter, managed: Library, add_file: Any, guest: Viewer
) -> None:
    one = await add_file(managed, "a.mp4")

    with pytest.raises(NotAllowed):
        await deleter.standing_of(
            [one.asset.id], actor=guest, tally=service._Tally(0, 0, None, None, False)
        )


async def test_a_later_stretch_keeps_the_sentence_an_earlier_one_gave(
    deleter: Deleter, managed: Library, add_file: Any, admin: Viewer
) -> None:
    one = await add_file(managed, "a.mp4")
    tally = service._Tally(0, 1, "Said first.", "Said first, of many.", False)

    allowed = await deleter.standing_of(
        [new_id(), one.asset.id], actor=admin, tally=tally, drop_gone=False
    )

    assert allowed == [one.asset.id]
    assert (tally.skipped, tally.reason, tally.many) == (2, "Said first.", "Said first, of many.")


async def test_past_the_most_a_row_names_every_file_kept_is_still_counted(
    temp_db: Database, deleter: Deleter, managed: Library, admin: Viewer
) -> None:
    chosen = await some_files(temp_db, MOST_KEPT + 2)
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename,"
            " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 0, 0)",
            [(new_id(), one, managed.root.id, f"{one}.jpg", f"{one}.jpg") for one in chosen],
        )

    done = await deleter.remove_many(chosen, mode="disk", actor=admin)

    assert (done.removed, done.skipped, done.moved) == (0, MOST_KEPT + 2, MOST_KEPT + 2)
    assert done.why == dict.fromkeys(chosen[:MOST_KEPT], "moved")
    assert done.stayed == tuple(chosen[:MOST_KEPT])
    assert done.kept == dict.fromkeys(chosen, "moved")
