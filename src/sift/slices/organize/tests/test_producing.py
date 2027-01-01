# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.ingress import ALLOWED_EXTENSIONS
from sift.kernel.jobs import JobFailedPermanently
from sift.slices.organize.service import (
    WORKING_SUFFIX,
    NotFound,
    Organizer,
    OrganizeRefused,
    working_name,
)
from sift.slices.organize.tests.conftest import Library

pytestmark = pytest.mark.anyio


async def test_a_scratch_name_is_one_the_folder_scan_walks_past() -> None:
    scratch = Path(working_name("01HX0000000000000000000101"))
    assert scratch.suffix.lower() not in ALLOWED_EXTENSIONS
    assert scratch.name.endswith(WORKING_SUFFIX)


async def test_two_at_once_build_in_different_files() -> None:
    first = working_name("01HX0000000000000000000101")
    second = working_name("01HX0000000000000000000102")
    assert first != second


async def test_staging_says_where_to_build_and_what_it_will_be_called(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")

    staged = await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)

    assert staged.filename == "clip-10MB.mp4"
    assert staged.rel_path == "clip-10MB.mp4"
    assert staged.working.parent == managed.path
    assert not staged.working.exists()


async def test_staging_puts_the_scratch_file_beside_the_source_in_a_subfolder(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "2024/clip.mp4")

    staged = await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)

    assert staged.rel_path == "2024/clip-10MB.mp4"
    assert staged.working.parent == managed.path / "2024"


async def test_staging_is_refused_on_a_read_only_folder(
    organizer: Organizer, read_only: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(read_only, "clip.mp4")

    with pytest.raises(OrganizeRefused, match="read-only"):
        await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)


async def test_staging_is_refused_for_a_guest(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], guest: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")

    with pytest.raises(NotFound):
        await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=guest)


async def test_staging_is_refused_for_a_file_that_is_not_there(
    organizer: Organizer, admin: Viewer
) -> None:
    with pytest.raises(NotFound):
        await organizer.stage_beside(
            "01HX0000000000000000000099", filename="clip-10MB.mp4", actor=admin
        )


async def test_staging_refuses_a_name_that_is_a_path(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")

    with pytest.raises(OrganizeRefused, match="slash"):
        await organizer.stage_beside(ingested.asset.id, filename="../outside/clip.mp4", actor=admin)


async def test_staging_refuses_a_name_that_is_already_taken(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    (managed.path / "clip-10MB.mp4").write_bytes(b"somebody else's file")

    with pytest.raises(
        OrganizeRefused, match=r'" already exists in that folder. Choose a different name.'
    ) as refused:
        await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)
    assert isinstance(refused.value, JobFailedPermanently), "no retry frees a name"


async def test_asking_whether_a_name_is_taken_answers_without_staging_anything(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    before = sorted(managed.path.rglob("*"))

    assert (
        await organizer.name_taken_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)
        is False
    )

    (managed.path / "clip-10MB.mp4").write_bytes(b"somebody else's file")
    assert (
        await organizer.name_taken_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)
        is True
    )
    assert sorted(managed.path.rglob("*")) == sorted([*before, managed.path / "clip-10MB.mp4"])


async def test_keeping_gives_the_finished_file_its_real_name(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    staged = await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)
    staged.working.write_bytes(b"the finished bytes")

    placed = await organizer.keep(staged)

    assert placed.path == managed.path / "clip-10MB.mp4"
    assert placed.path.read_bytes() == b"the finished bytes"
    assert not staged.working.exists()


async def test_a_kept_file_carries_no_location_and_the_file_it_came_from_keeps_its_own(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    from PIL import Image

    ingested = await add_file(managed, "clip.mp4")
    source = managed.path / "clip.mp4"
    before = source.read_bytes()
    staged = await organizer.stage_beside(ingested.asset.id, filename="still.jpg", actor=admin)
    exif = Image.Exif()
    exif[0x0110] = "Model Q"
    exif.get_ifd(0x8825)[2] = (48.0, 51.0, 29.17)
    Image.new("RGB", (16, 12)).save(staged.working, format="JPEG", exif=exif)

    placed = await organizer.keep(staged)

    with Image.open(placed.path) as opened:
        assert 0x8825 not in opened.getexif()
        assert opened.getexif()[0x0110] == "Model Q"
    assert source.read_bytes() == before
    assert sorted(one.name for one in managed.path.iterdir() if one.name.startswith(".")) == []


async def test_keeping_cannot_land_on_top_of_something(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    staged = await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)
    staged.working.write_bytes(b"the finished bytes")
    (managed.path / "clip-10MB.mp4").write_bytes(b"arrived while the encode ran")

    with pytest.raises(
        OrganizeRefused, match=r'" already exists in that folder. Choose a different name.'
    ):
        await organizer.keep(staged)

    assert (managed.path / "clip-10MB.mp4").read_bytes() == b"arrived while the encode ran"


async def test_keeping_is_refused_once_the_folder_stops_being_writable(
    organizer: Organizer,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    staged = await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)
    staged.working.write_bytes(b"the finished bytes")
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)

    with pytest.raises(
        OrganizeRefused, match="Sift doesn't have permission to change files in this folder, so"
    ):
        await organizer.keep(staged)


async def test_discarding_clears_the_scratch_file(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    staged = await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)
    staged.working.write_bytes(b"half a video")

    await organizer.discard(staged)

    assert not staged.working.exists()


async def test_discarding_when_there_is_nothing_to_discard_is_silent(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    staged = await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)

    await organizer.discard(staged)


async def test_writability_answers_the_same_question_the_menu_asks(
    organizer: Organizer,
    managed: Library,
    read_only: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    guest: Viewer,
) -> None:
    here = await add_file(managed, "clip.mp4")
    there = await add_file(read_only, "other.mkv", source="accepted.mkv")

    assert await organizer.writable_beside(here.asset.id, actor=admin) is None

    refusal = await organizer.writable_beside(there.asset.id, actor=admin)
    assert refusal is not None
    assert refusal == (await organizer.organizability(there.asset.id, actor=admin)).reason

    with pytest.raises(NotFound):
        await organizer.writable_beside(here.asset.id, actor=guest)


async def test_producing_beside_an_unstorable_path_is_refused(
    organizer: Organizer,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Any,
) -> None:
    added = await add_file(managed, "clip.mp4")
    await temp_db.execute(
        "UPDATE asset_locations SET rel_path = ? WHERE id = ?",
        ("../escape.mp4", added.location.id),
    )

    with pytest.raises(
        OrganizeRefused, match=r"Windows doesn't allow that filename. Choose a different name."
    ):
        await organizer.stage_beside(added.asset.id, filename="escape-10MB.mp4", actor=admin)

    assert not (managed.path.parent / "escape-10MB.mp4").exists()


async def test_a_produced_file_goes_beside_the_copy_named(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    other = await add_file(managed, "copy/clip.mp4")
    assert other.asset.id == ingested.asset.id

    with pytest.raises(OrganizeRefused, match="more than one folder"):
        await organizer.stage_beside(ingested.asset.id, filename="clip-10MB.mp4", actor=admin)
    assert "more than one folder" in (
        await organizer.writable_beside(ingested.asset.id, actor=admin) or ""
    )

    staged = await organizer.stage_beside(
        ingested.asset.id,
        filename="clip-10MB.mp4",
        actor=admin,
        location_id=other.location.id,
    )
    assert staged.rel_path == "copy/clip-10MB.mp4"
    assert staged.location_id == other.location.id
    assert (
        await organizer.writable_beside(
            ingested.asset.id, actor=admin, location_id=other.location.id
        )
        is None
    )


async def test_a_name_is_taken_beside_the_copy_named_and_not_beside_the_other(
    organizer: Organizer, managed: Library, add_file: Callable[..., Any], admin: Viewer
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    other = await add_file(managed, "copy/clip.mp4")
    (managed.path / "copy" / "clip-10MB.mp4").write_bytes(b"there already")

    taken = organizer.name_taken_beside
    assert await taken(
        ingested.asset.id, filename="clip-10MB.mp4", actor=admin, location_id=other.location.id
    )
    assert not await taken(
        ingested.asset.id,
        filename="clip-10MB.mp4",
        actor=admin,
        location_id=ingested.location.id,
    )


async def test_every_copy_is_listed_for_an_admin_and_none_for_a_guest(
    organizer: Organizer,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    guest: Viewer,
    access: Repository,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    await add_file(managed, "copy/clip.mp4")
    await access.grant(ObjectType.ROOT, managed.root.id, guest.id, Effect.SHARE)

    copies = await organizer.copies(ingested.asset.id, actor=admin)
    assert sorted(one.rel_path for one, _why in copies) == ["clip.mp4", "copy/clip.mp4"]
    assert [why for _one, why in copies] == [None, None], "a copy that can move was refused"

    assert await organizer.copies(ingested.asset.id, actor=guest) == []
    assert await organizer.copies("01HX0000000000000000000999", actor=admin) == []
