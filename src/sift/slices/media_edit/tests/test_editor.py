# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue
from sift.slices.media_edit import editor as editor_module
from sift.slices.media_edit import orientation as orientation_module
from sift.slices.media_edit.editor import EDIT, EditService, Shape, walk_steps
from sift.slices.media_edit.models import EditRequest, EditStep
from sift.slices.media_edit.operations import Operation, Turn
from sift.slices.media_edit.orientation import UPRIGHT, Orientation
from sift.slices.media_edit.refusals import NotAllowed, NotFound, Refused
from sift.slices.media_edit.settings import GIF_FORMAT_KEY
from sift.slices.media_edit.tests.conftest import Library
from sift.slices.media_edit.tuning import LONGEST_EXACT_CUT_MS, LONGEST_GIF_MS

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("stub_handlers")]


def asking(**numbers: Any) -> EditRequest:
    return EditRequest(steps=[EditStep(**numbers)])


async def _shape(
    database: Database,
    asset_id: str,
    *,
    width: int | None = 4000,
    height: int | None = 3000,
    duration_ms: int | None = None,
) -> None:
    await database.execute(
        "UPDATE assets SET width = ?, height = ?, duration_ms = ? WHERE id = ?",
        (width, height, duration_ms, asset_id),
    )


async def _share_the_folder(database: Database, ingested: Any, viewer: Viewer) -> None:
    await database.execute(
        "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)"
        " VALUES (?, 'folder', ?, ?, 'share', 0)",
        (new_id(), ingested.location.folder_id, viewer.id),
    )


@pytest.mark.parametrize(
    ("payload", "complaint"),
    [
        ({"operation": "crop", "left": 0, "top": 0, "width": 10}, "rectangle"),
        ({"operation": "resize"}, "width"),
        ({"operation": "rotate"}, "direction"),
        ({"operation": "trim", "start_ms": 0}, "length"),
        ({"operation": "clip", "start_ms": 0}, "length"),
    ],
)
def test_an_operation_without_the_numbers_it_runs_on_is_refused(
    payload: dict[str, Any], complaint: str
) -> None:
    with pytest.raises(ValueError, match=complaint):
        EditStep(**payload)


async def test_a_file_the_account_cannot_see_is_simply_not_there(
    editor: EditService, guest: Viewer
) -> None:
    with pytest.raises(NotFound):
        await editor.verdict(
            "01HX0000000000000000000009",
            asking(operation=Operation.ROTATE, turn=Turn.RIGHT),
            viewer=guest,
        )


async def test_somebody_who_can_see_it_but_may_not_edit_it_is_told_that(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    guest: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id)
    await _share_the_folder(temp_db, original, guest)
    with pytest.raises(NotAllowed, match="admin"):
        await editor.verdict(
            original.asset.id,
            asking(operation=Operation.ROTATE, turn=Turn.RIGHT),
            viewer=guest,
        )


async def test_visibility_is_settled_before_permission(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    guest: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES (?, ?, 1, ?, ?)",
        (original.asset.id, guest.id, 1_700_000_000, 1_700_000_000),
    )
    with pytest.raises(NotFound):
        await editor.verdict(
            original.asset.id,
            asking(operation=Operation.ROTATE, turn=Turn.RIGHT),
            viewer=guest,
        )


async def test_a_photograph_is_not_cut(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id)
    with pytest.raises(Refused, match="not trim it"):
        await editor.verdict(
            original.asset.id,
            asking(operation=Operation.TRIM, start_ms=0, duration_ms=1_000),
            viewer=admin,
        )


async def test_a_video_is_not_cropped(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)
    with pytest.raises(Refused, match="but not crop it"):
        await editor.verdict(
            original.asset.id,
            asking(operation=Operation.CROP, left=0, top=0, width=10, height=10),
            viewer=admin,
        )


async def test_a_gif_is_not_edited_at_all(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "loop.gif", source="accepted.gif")
    await _shape(temp_db, original.asset.id, duration_ms=2_000)
    with pytest.raises(Refused, match=r"You can't trim a GIF\."):
        await editor.verdict(
            original.asset.id,
            asking(operation=Operation.TRIM, start_ms=0, duration_ms=1_000),
            viewer=admin,
        )


@pytest.mark.usefixtures("managed")
async def test_there_are_only_three_kinds_of_file_for_the_editor_to_know_about(
    temp_db: Database,
) -> None:
    with pytest.raises(Exception, match="CHECK constraint failed: media_type"):
        await temp_db.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('x', 'y', 'hologram', 0)"
        )


async def test_a_picture_in_a_format_sift_cannot_write_is_refused(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await temp_db.execute(
        "UPDATE assets SET mime = 'image/tiff' WHERE id = ?", (original.asset.id,)
    )
    with pytest.raises(Refused, match=r"Sift can't save a picture in this format\."):
        await editor.verdict(
            original.asset.id,
            asking(operation=Operation.ROTATE, turn=Turn.RIGHT),
            viewer=admin,
        )


async def test_a_video_in_a_container_sift_cannot_cut_is_refused(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await temp_db.execute(
        "UPDATE assets SET mime = 'video/mpeg' WHERE id = ?", (original.asset.id,)
    )
    with pytest.raises(Refused, match=r"Sift can't trim a file in this format\."):
        await editor.verdict(
            original.asset.id,
            asking(operation=Operation.CLIP, start_ms=0, duration_ms=1_000),
            viewer=admin,
        )


async def test_a_rectangle_that_falls_off_the_edge_is_answered_not_raised(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CROP, left=700, top=0, width=200, height=100),
        viewer=admin,
    )
    assert answer.allowed is False
    assert "800 by 600" in (answer.reason or "")


async def test_a_rectangle_that_exactly_fills_the_picture_is_allowed(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CROP, left=0, top=0, width=800, height=600),
        viewer=admin,
    )
    assert answer.allowed is True
    assert answer.output_filename == "photo-cropped-800x600.jpg"


async def test_making_a_picture_bigger_is_refused_and_says_why(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    answer = await editor.verdict(
        original.asset.id, asking(operation=Operation.RESIZE, width=1600), viewer=admin
    )
    assert answer.allowed is False
    assert "800 pixels wide" in (answer.reason or "")


async def test_making_a_picture_smaller_is_the_ordinary_case(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    answer = await editor.verdict(
        original.asset.id, asking(operation=Operation.RESIZE, width=400), viewer=admin
    )
    assert answer.allowed is True
    assert answer.output_filename == "photo-400px.jpg"


async def test_a_picture_nobody_has_measured_yet_says_to_come_back(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=None, height=None)
    answer = await editor.verdict(
        original.asset.id, asking(operation=Operation.RESIZE, width=400), viewer=admin
    )
    assert answer.allowed is False
    assert "hasn't processed" in (answer.reason or "")


async def test_a_clip_that_runs_past_the_end_is_refused(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CLIP, start_ms=50_000, duration_ms=30_000),
        viewer=admin,
    )
    assert answer.allowed is False
    assert "after the end" in (answer.reason or "")


async def test_a_clip_that_starts_after_the_end_is_refused(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CLIP, start_ms=60_000, duration_ms=1_000),
        viewer=admin,
    )
    assert answer.allowed is False
    assert "after the end" in (answer.reason or "")


async def test_a_video_nobody_has_measured_yet_says_to_come_back(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=None)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CLIP, start_ms=0, duration_ms=1_000),
        viewer=admin,
    )
    assert answer.allowed is False
    assert "hasn't processed" in (answer.reason or "")


async def test_a_clip_from_the_beginning_is_not_described_as_approximate(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CLIP, start_ms=0, duration_ms=15_000),
        viewer=admin,
    )
    assert answer.allowed is True
    assert answer.approximate_start is False
    assert answer.output_filename == "clip-from-0s.mp4"


async def test_a_trim_from_the_middle_says_it_may_begin_early(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=600_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.TRIM, start_ms=90_000, duration_ms=15_000),
        viewer=admin,
    )
    assert answer.approximate_start is True


async def test_a_clip_from_the_middle_does_NOT_say_it_may_begin_early(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=600_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CLIP, start_ms=90_000, duration_ms=15_000),
        viewer=admin,
    )
    assert answer.approximate_start is False
    assert answer.output_filename == "clip-from-1m30s.mp4"


async def test_a_clip_longer_than_the_ceiling_is_refused_and_offered_the_trim(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=3_600_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CLIP, start_ms=0, duration_ms=LONGEST_EXACT_CUT_MS + 1),
        viewer=admin,
    )
    assert answer.allowed is False
    assert "up to 5 minutes" in (answer.reason or "")
    assert "Trim" in (answer.reason or "")


async def test_a_TRIM_of_a_whole_film_is_not_refused(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=3_600_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.TRIM, start_ms=0, duration_ms=3_500_000),
        viewer=admin,
    )
    assert answer.allowed is True


def _writing(service: EditService, gif_format: str) -> None:

    async def stored(key: str) -> object:
        return gif_format if key == GIF_FORMAT_KEY else None

    service._read_app_setting = stored


async def test_a_gif_comes_out_as_a_gif_whatever_the_source_was(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    _writing(editor, "gif")
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.GIF, start_ms=12_000, duration_ms=4_000),
        viewer=admin,
    )
    assert answer.allowed is True
    assert answer.output_filename == "clip-gif-from-12s.gif"
    assert answer.approximate_start is False


async def test_a_gif_longer_than_the_ceiling_is_refused(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    _writing(editor, "gif")
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=600_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.GIF, start_ms=0, duration_ms=LONGEST_GIF_MS["gif"] + 1),
        viewer=admin,
    )
    assert answer.allowed is False
    assert "GIF can be up to 15 seconds long" in (answer.reason or "")


async def test_a_gif_is_named_after_the_format_it_is_about_to_be(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    _writing(editor, "avif")
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.GIF, start_ms=30_000, duration_ms=4_000),
        viewer=admin,
    )
    assert answer.allowed is True
    assert answer.output_filename == "clip-avif-from-30s.avif"


def test_a_ceiling_names_the_format_the_way_the_menu_names_it() -> None:
    for gif_format, opening in (
        ("gif", "A GIF can be up to 15 seconds long."),
        ("webp", "A WebP can be up to 60 seconds long."),
        ("avif", "An AVIF can be up to 60 seconds long."),
    ):
        said = editor_module._too_long(Operation.GIF, LONGEST_GIF_MS[gif_format] + 1, gif_format)
        assert said is not None
        assert said.startswith(opening)


async def test_a_gif_of_a_gif_is_refused(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
) -> None:
    original = await add_file(managed, "already.gif", source="accepted.gif")
    with pytest.raises(Refused):
        await editor.verdict(
            original.asset.id,
            asking(operation=Operation.GIF, start_ms=0, duration_ms=2_000),
            viewer=admin,
        )


async def test_a_photograph_off_a_phone_says_it_is_coming_back_as_a_jpeg(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "phone.heic", source="accepted.heic")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    answer = await editor.verdict(
        original.asset.id, asking(operation=Operation.ROTATE, turn=Turn.LEFT), viewer=admin
    )
    assert answer.allowed is True
    assert answer.converted_from == "heic"
    assert answer.output_filename == "phone-rotated-left.jpg"


async def test_a_picture_keeping_its_own_format_says_nothing_about_converting(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "shot.png", source="accepted.png")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    answer = await editor.verdict(
        original.asset.id, asking(operation=Operation.ROTATE, turn=Turn.RIGHT), viewer=admin
    )
    assert answer.converted_from is None
    assert answer.lossy is False


async def test_saving_a_jpeg_says_it_costs_a_generation(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    answer = await editor.verdict(
        original.asset.id, asking(operation=Operation.ROTATE, turn=Turn.RIGHT), viewer=admin
    )
    assert answer.lossy is True


async def test_a_folder_handed_over_read_only_is_not_written_beside(
    editor: EditService,
    read_only: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(read_only, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    answer = await editor.verdict(
        original.asset.id, asking(operation=Operation.RESIZE, width=400), viewer=admin
    )
    assert answer.allowed is False
    assert answer.reason


async def test_a_copy_that_would_land_on_an_existing_name_is_refused_before_it_is_queued(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "video.mkv", source="accepted.mkv")
    await _shape(temp_db, original.asset.id, duration_ms=30_000)

    request = asking(operation=Operation.CLIP, start_ms=1_000, duration_ms=2_000)
    first = await editor.verdict(original.asset.id, request, viewer=admin)
    assert first.allowed is True
    assert first.output_filename

    beside = Path(managed.root.abs_path) / first.output_filename
    beside.write_bytes(b"something somebody already has")

    again = await editor.verdict(original.asset.id, request, viewer=admin)
    assert again.allowed is False
    assert again.reason and first.output_filename in again.reason


async def test_a_cut_into_a_read_only_root_is_refused_too(
    editor: EditService,
    read_only: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(read_only, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)
    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CLIP, start_ms=0, duration_ms=1_000),
        viewer=admin,
    )
    assert answer.allowed is False
    assert answer.reason


async def test_starting_queues_one_job_carrying_everything_it_needs(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    started = await editor.start(
        original.asset.id,
        asking(operation=Operation.CROP, left=10, top=20, width=300, height=200),
        viewer=admin,
    )

    assert started.output_filename == "photo-cropped-300x200.jpg"
    claimed = await job_queue.claim("test")
    assert claimed is not None and claimed.type == EDIT
    assert claimed.payload["steps"] == [
        {
            "operation": "crop",
            "left": 10,
            "top": 20,
            "width": 300,
            "height": 200,
            "turn": None,
            "start_ms": None,
            "duration_ms": None,
        }
    ]
    assert claimed.payload["filename"] == "photo-cropped-300x200.jpg"
    assert claimed.payload["actor_id"] == admin.id
    assert claimed.payload["location_id"] is None


async def test_a_picture_stored_in_two_places_is_saved_beside_the_copy_chosen(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    other = await add_file(managed, "copy/beach.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    turn = EditStep(operation=Operation.ROTATE, turn=Turn.RIGHT)

    unnamed = await editor.verdict(original.asset.id, EditRequest(steps=[turn]), viewer=admin)
    assert unnamed.allowed is False
    assert unnamed.reason and "more than one folder" in unnamed.reason

    chosen = EditRequest(steps=[turn], location_id=other.location.id)
    answer = await editor.verdict(original.asset.id, chosen, viewer=admin)
    assert answer.allowed is True
    assert answer.output_filename and answer.output_filename.startswith("beach")

    (managed.path / "copy" / answer.output_filename).write_bytes(b"there already")
    taken = await editor.verdict(original.asset.id, chosen, viewer=admin)
    assert taken.allowed is False, "the name was looked for beside the other copy"
    assert taken.output_filename == answer.output_filename, "the name to change is still said"
    (managed.path / "copy" / answer.output_filename).unlink()

    await editor.start(original.asset.id, chosen, viewer=admin)
    claimed = await job_queue.claim("test")
    assert claimed is not None and claimed.payload["location_id"] == other.location.id


async def test_the_rules_are_asked_again_when_the_button_is_pressed(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    with pytest.raises(Refused, match="pixels wide"):
        await editor.start(
            original.asset.id, asking(operation=Operation.RESIZE, width=4000), viewer=admin
        )


async def test_nothing_is_queued_when_the_folder_cannot_be_written_to(
    editor: EditService,
    read_only: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    original = await add_file(read_only, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    with pytest.raises(Refused):
        await editor.start(
            original.asset.id, asking(operation=Operation.RESIZE, width=400), viewer=admin
        )
    assert await job_queue.claim("test") is None


async def test_settling_on_its_own_answers_the_same_way_the_verdict_does(
    editor: EditService, guest: Viewer
) -> None:
    with pytest.raises(NotFound):
        await editor.settle("01HX0000000000000000000009", viewer=guest)


async def test_the_rectangle_reported_back_is_the_one_that_will_be_cut(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=1600, height=1200)

    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CROP, left=401, top=301, width=785, height=605),
        viewer=admin,
    )

    assert answer.allowed is True
    assert (answer.left, answer.top, answer.width, answer.height) == (400, 300, 784, 604)
    assert answer.output_filename == "photo-cropped-784x604.jpg"


async def test_the_job_is_queued_the_rectangle_it_was_promised(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=1600, height=1200)

    started = await editor.start(
        original.asset.id,
        asking(operation=Operation.CROP, left=401, top=301, width=785, height=605),
        viewer=admin,
    )

    claimed = await job_queue.claim("test")
    assert claimed is not None
    assert claimed.payload["steps"][0]["width"] == 784
    assert claimed.payload["steps"][0]["height"] == 604
    assert claimed.payload["filename"] == started.output_filename == "photo-cropped-784x604.jpg"


async def test_a_rectangle_of_barely_anything_is_refused_rather_than_cut_to_nothing(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=1600, height=1200)

    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CROP, left=10, top=10, width=1, height=1),
        viewer=admin,
    )

    assert answer.allowed is False
    assert "too small" in (answer.reason or "")


async def test_nothing_but_a_crop_is_touched_on_the_way_through(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=1600, height=1200)

    answer = await editor.verdict(
        original.asset.id, asking(operation=Operation.RESIZE, width=333), viewer=admin
    )

    assert answer.output_filename == "photo-333px.jpg"
    assert answer.width is None


def _compound(*steps: EditStep, filename: str | None = None) -> EditRequest:
    return EditRequest(steps=list(steps), filename=filename)


async def test_a_crop_and_a_turn_together_are_allowed_and_named_once(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)

    answer = await editor.verdict(
        original.asset.id,
        _compound(
            EditStep(operation=Operation.CROP, left=0, top=0, width=400, height=300),
            EditStep(operation=Operation.ROTATE, turn=Turn.RIGHT),
        ),
        viewer=admin,
    )

    assert answer.allowed is True
    assert answer.output_filename == "photo-edited.jpg"
    assert (answer.result_width, answer.result_height) == (300, 400)


async def test_a_list_whose_later_step_is_refused_refuses_the_whole_thing(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)
    asked = _compound(
        EditStep(operation=Operation.CROP, left=0, top=0, width=400, height=300),
        EditStep(operation=Operation.RESIZE, width=800),
    )

    answer = await editor.verdict(original.asset.id, asked, viewer=admin)
    assert answer.allowed is False
    assert "only 400 pixels wide" in (answer.reason or "")

    with pytest.raises(Refused, match="400 pixels wide"):
        await editor.start(original.asset.id, asked, viewer=admin)
    assert await job_queue.claim("test") is None, "a refused list must queue nothing at all"


def test_a_cut_cannot_be_combined_with_anything() -> None:
    with pytest.raises(ValueError, match="on its own"):
        EditRequest(
            steps=[
                EditStep(operation=Operation.TRIM, start_ms=0, duration_ms=1_000),
                EditStep(operation=Operation.ROTATE, turn=Turn.RIGHT),
            ]
        )


def test_a_save_carrying_nothing_is_refused() -> None:
    with pytest.raises(ValueError):
        EditRequest(steps=[])


async def test_a_typed_name_is_used_and_keeps_the_extension_the_copy_really_has(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)

    answer = await editor.verdict(
        original.asset.id,
        _compound(EditStep(operation=Operation.ROTATE, turn=Turn.LEFT), filename="the good one"),
        viewer=admin,
    )

    assert answer.output_filename == "the good one.jpg"


@pytest.mark.parametrize(
    ("typed", "complaint"),
    [
        ("holiday/clip", "slash"),
        ("..", "Windows doesn't allow that name for a"),
        ("   ", "Enter a name for the"),
        ("a" * 199, "too long"),
    ],
)
async def test_a_name_that_is_not_a_name_is_refused_in_the_same_words_renaming_uses(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    typed: str,
    complaint: str,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)

    with pytest.raises(Refused, match=complaint):
        await editor.verdict(
            original.asset.id,
            _compound(EditStep(operation=Operation.ROTATE, turn=Turn.LEFT), filename=typed),
            viewer=admin,
        )


async def test_a_typed_name_is_used_for_a_cut_as_well(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=120_000)

    answer = await editor.verdict(
        original.asset.id,
        _compound(
            EditStep(operation=Operation.CLIP, start_ms=1_000, duration_ms=5_000),
            filename="the bit I wanted",
        ),
        viewer=admin,
    )

    assert answer.output_filename == "the bit I wanted.mp4"


async def test_the_rectangle_is_measured_against_the_picture_as_it_is_seen(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=3000, height=4000)
    monkeypatch.setattr(EditService, "orientation_of", _always(Orientation(quarter_turns=1)))

    answer = await editor.verdict(
        original.asset.id,
        asking(operation=Operation.CROP, left=0, top=0, width=3000, height=4000),
        viewer=admin,
    )

    assert answer.allowed is True
    assert (answer.frame_width, answer.frame_height) == (3000, 4000)


async def test_the_note_is_carried_to_the_job_rather_than_read_again(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=4000, height=3000)
    monkeypatch.setattr(
        EditService, "orientation_of", _always(Orientation(quarter_turns=3, mirrored=True))
    )

    await editor.start(
        original.asset.id,
        asking(operation=Operation.CROP, left=0, top=0, width=300, height=400),
        viewer=admin,
    )

    claimed = await job_queue.claim("test")
    assert claimed is not None
    assert claimed.payload["quarter_turns"] == 3
    assert claimed.payload["mirrored"] is True


def _always(answer: Orientation) -> Callable[..., Any]:

    async def read(self: EditService, asset_id: str) -> Orientation:
        return answer

    return read


async def test_the_frame_is_the_picture_as_it_is_seen(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=3000, height=4000)
    monkeypatch.setattr(EditService, "orientation_of", _always(Orientation(quarter_turns=1)))

    seen = await editor.frame_of(original.asset.id, viewer=admin)

    assert (seen.width, seen.height) == (3000, 4000)


async def test_a_video_is_not_opened_to_ask_which_way_up_it_is(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, width=1920, height=1080, duration_ms=60_000)

    async def refuse(self: EditService, asset_id: str) -> Orientation:
        raise AssertionError("a video must not be opened to read a note")

    monkeypatch.setattr(EditService, "orientation_of", refuse)

    seen = await editor.frame_of(original.asset.id, viewer=admin)

    assert (seen.width, seen.height) == (1920, 1080)


async def test_the_note_is_read_once_and_then_remembered(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=4000, height=3000)
    reads = 0

    async def count(path: Any, *, settings: Any) -> Orientation:
        nonlocal reads
        reads += 1
        return Orientation(quarter_turns=2)

    monkeypatch.setattr(orientation_module, "read_orientation", count)

    first = await editor.orientation_of(original.asset.id)
    second = await editor.orientation_of(original.asset.id)

    assert first == second == Orientation(quarter_turns=2)
    assert reads == 1


async def test_a_photograph_that_cannot_be_opened_is_treated_as_upright(
    editor: EditService,
) -> None:
    assert await editor.orientation_of("01HX0000000000000000000009") == UPRIGHT


def test_a_half_turn_and_a_mirror_leave_the_picture_the_size_they_found_it() -> None:
    shape = Shape(800, 600)
    for turn in (Turn.HALF, Turn.MIRROR, Turn.FLIP):
        _, after = walk_steps([EditStep(operation=Operation.ROTATE, turn=turn)], shape)
        assert after == shape
    _, sideways = walk_steps([EditStep(operation=Operation.ROTATE, turn=Turn.RIGHT)], shape)
    assert sideways == Shape(600, 800)


async def test_what_is_remembered_is_bounded(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "photo.jpg", source="accepted.jpg")
    await _shape(temp_db, original.asset.id, width=800, height=600)

    async def a_turn(path: Any, *, settings: Any) -> Orientation:
        return Orientation(quarter_turns=1)

    monkeypatch.setattr(orientation_module, "read_orientation", a_turn)
    monkeypatch.setattr(editor_module, "_REMEMBERED_ORIENTATIONS", 1)

    assert await editor.orientation_of(original.asset.id) == Orientation(quarter_turns=1)
    editor._orientations.clear()
    editor._orientations["something else"] = UPRIGHT
    assert await editor.orientation_of(original.asset.id) == Orientation(quarter_turns=1)
    assert "something else" not in editor._orientations


async def test_starting_a_cut_does_not_open_the_video_to_ask_which_way_up_it_is(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=120_000)

    async def refuse(self: EditService, asset_id: str) -> Orientation:
        raise AssertionError("a cut must not open the file to read a note")

    monkeypatch.setattr(EditService, "orientation_of", refuse)

    await editor.start(
        original.asset.id,
        asking(operation=Operation.TRIM, start_ms=0, duration_ms=5_000),
        viewer=admin,
    )

    claimed = await job_queue.claim("test")
    assert claimed is not None
    assert claimed.payload["quarter_turns"] == 0
    assert claimed.payload["mirrored"] is False


def test_a_typed_name_longer_than_a_name_can_be_is_turned_away_by_the_shape() -> None:
    with pytest.raises(ValueError):
        EditRequest(
            steps=[EditStep(operation=Operation.ROTATE, turn=Turn.RIGHT)],
            filename="a" * 5_000,
        )


async def test_asking_for_a_loop_carries_the_INTENT_and_never_a_job_name(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)

    await editor.start(
        original.asset.id,
        EditRequest(
            steps=[EditStep(operation=Operation.CLIP, start_ms=0, duration_ms=4_000)],
            as_loop=True,
        ),
        viewer=admin,
    )

    claimed = await job_queue.claim("test")
    assert claimed is not None
    assert claimed.payload["as_loop"] is True
    assert "loop" not in str(claimed.payload).replace("as_loop", "")


async def test_an_ordinary_edit_asks_for_no_loop(
    editor: EditService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
    job_queue: JobQueue,
) -> None:
    original = await add_file(managed, "clip.mp4")
    await _shape(temp_db, original.asset.id, duration_ms=60_000)

    await editor.start(
        original.asset.id,
        asking(operation=Operation.CLIP, start_ms=0, duration_ms=4_000),
        viewer=admin,
    )

    claimed = await job_queue.claim("test")
    assert claimed is not None
    assert claimed.payload["as_loop"] is False
