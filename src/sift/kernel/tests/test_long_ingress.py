# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file past Windows' limit is judged, probed, unpacked and brought in as any other."""

from __future__ import annotations

import os
import shutil
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from sift.kernel import archives, heif, ingress, media, naming, webp
from sift.kernel import subprocess as sp
from sift.kernel.config import Settings, vendored_tool
from sift.kernel.content.library import Root, RootKind
from sift.kernel.ingress import Origin
from sift.kernel.long_paths import listed, read_bytes, system_path, system_tree
from sift.kernel.media_frames import Moment
from sift.kernel.ml import steps
from sift.kernel.tests.heif_fixture import grid_heic
from sift.slices.capture import pipeline
from sift.slices.media_edit.orientation import orientation_args
from sift.slices.media_jobs import ffmpeg
from sift.testing.short_paths import long_paths_really_off

CORPUS = Path(__file__).parent / "fixtures" / "ingress"
DEEP = "d" * 110
VENDORED = Path(vendored_tool("webpinfo")).is_absolute()

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the limit is Windows' own")
with_vendored = pytest.mark.skipif(not VENDORED, reason="needs the shipped tools")


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[Path]:
    """A real folder past the limit, in a process Windows refuses long paths."""
    made = tmp_path.resolve() / DEEP / DEEP
    os.makedirs(system_tree(made))
    with long_paths_really_off():
        yield made


def _put(folder: Path, name: str) -> Path:
    shutil.copyfile(CORPUS / name, system_path(folder / name))
    return folder / name


@with_vendored
@pytest.mark.parametrize("name", ["accepted.mp4", "accepted.jpg", "accepted_animated.webp"])
async def test_it_passes_the_gate_and_every_reader_of_it(
    folder: Path, settings: Settings, name: str
) -> None:
    checked = ingress.verify_ingress(_put(folder, name), origin=Origin.SCAN, settings=settings)
    assert checked.path == folder / name
    await ingress.verify_format(checked, settings=settings)
    await ingress.verify_decodable(checked, settings=settings)


@with_vendored
async def test_each_program_opens_it(folder: Path, tmp_path: Path, settings: Settings) -> None:
    clip, moving = _put(folder, "accepted.mp4"), _put(folder, "accepted_animated.webp")
    for argv in (
        ffmpeg.probe_args(clip, settings=settings),
        orientation_args(clip, settings=settings),
    ):
        # Told whole: a program opens it by itself only where the PC has long paths on.
        assert system_tree(clip) in argv
        done = await sp.run(argv, time_limit=60, capture_stdout=True)
        assert done.returncode == 0, done.stderr
    animation = await webp.inspect(moving, settings=settings)
    frames = await webp.dump_frames(
        moving, tmp_path / "frames", settings=settings, animation=animation
    )
    assert len(frames) == animation.frames
    photo = folder / "a.heic"
    shutil.copyfile(grid_heic(tmp_path / "a.heic"), system_path(photo))
    assert system_tree(photo) in heif.decode_args(photo, tmp_path / "whole.jpg")
    made = await heif.decode(photo, tmp_path / "whole.jpg")
    assert made.width > 0


def test_a_model_is_told_a_path_its_own_process_can_open(folder: Path) -> None:
    """Sift's Python child has long paths as the machine has them, so it is told the whole form."""
    picture = folder / "a.jpg"
    with steps.placed(steps.picture_file(picture)) as told:
        assert told == {"file": system_tree(picture)}


def test_a_command_line_is_measured_with_the_path_it_carries(folder: Path) -> None:
    deep = folder / "a.mp4"
    moments = [Moment(seek=("-ss", "1"))] * 200
    named = moments[: media.chunk_size(deep, moments)]
    spent = sum(len(system_tree(deep)) + len("-ss 1 ") + media._PER_MOMENT_OVERHEAD for _ in named)
    assert spent + media._FIXED_OVERHEAD <= media.COMMAND_LINE_BUDGET


def test_a_refused_file_goes_to_quarantine_with_its_note(folder: Path, settings: Settings) -> None:
    refused = _put(folder, "disguised_exe.mp4")
    went = ingress._quarantine(refused, settings, "handle", note={"reason": "test"})
    assert went is not None and went.read_bytes() == (CORPUS / refused.name).read_bytes()
    assert '"reason": "test"' in Path(str(went) + ingress.NOTE_SUFFIX).read_text(encoding="utf-8")
    assert list(listed(folder)) == []


def test_a_deep_archive_is_read_and_a_deep_file_copied_out(
    folder: Path, settings: Settings
) -> None:
    archive = folder / "a.zip"
    with zipfile.ZipFile(system_path(archive), "w") as writing:
        writing.writestr("one.jpg", b"a picture")
    kept = settings.cache_dir / DEEP / DEEP / "one.jpg"
    os.makedirs(system_tree(settings.cache_dir))
    assert [one.path for one in archives.inspect(archive, wanted=frozenset({"jpg", ".jpg"}))] == [
        "one.jpg"
    ]
    size = archives.extract_member(archive, "one.jpg", kept, cache_dir=settings.cache_dir)
    assert (size, read_bytes(kept)) == (9, b"a picture")
    with pytest.raises(archives.ArchiveRefused):
        archives.extract_member(archive, "two.jpg", kept, cache_dir=settings.cache_dir)
    copy = folder / "copy.jpg"
    assert archives.copy_settled(kept, copy, size=9) == 9
    assert sorted(one.name for one, _entry in listed(folder)) == ["a.zip", "copy.jpg"]


def test_an_import_lands_in_a_deep_folder_under_a_free_name(tmp_path: Path, folder: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"the bytes")
    root = Root("one", "Library", str(tmp_path.resolve()), RootKind.LOCAL, 0)
    inside = f"{DEEP}/{DEEP}"
    assert pipeline._nearest_folder(tmp_path, inside) == tmp_path / inside
    landed = [pipeline._copy_into_folder(source, root, inside) for _ in range(2)]
    assert landed == [f"{inside}/clip.mp4", f"{inside}/clip-1.mp4"]
    assert read_bytes(tmp_path / landed[1]) == b"the bytes"
    assert naming.free_name(folder / "other.mp4", "clip") == folder / "clip-2.mp4"
