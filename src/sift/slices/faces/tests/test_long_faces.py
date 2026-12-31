# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder of people past Windows' path limit is counted, read and imported as any other."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.long_paths import open_whole, system_path, system_tree
from sift.slices.faces import crop, references
from sift.slices.faces.folder_import import STAGED_PREFIX, read_folder
from sift.slices.faces.tests.test_folder_import import Context, Faces, granted, run
from sift.testing.short_paths import long_paths_really_off

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.name != "nt", reason="the limit is Windows' own"),
]

DEEP = "d" * 120


@pytest.fixture(autouse=True)
def really_off() -> Iterator[None]:
    """The whole test, its set-up included, in a process where Windows itself refuses a plain
    path past the limit: what a PC with the setting off is."""
    with long_paths_really_off():
        yield


def _written(path: Path, data: bytes) -> Path:
    os.makedirs(system_tree(path.parent), exist_ok=True)
    with open_whole(path, "xb") as writing:
        writing.write(data)
    return path


@pytest.fixture
def people(really_off: None, tmp_path: Path) -> Path:
    root = tmp_path / DEEP / DEEP / "Gallery"
    _written(root / "Ada Lumen" / "one.jpg", b"one")
    _written(root / "Ada Lumen" / "two.PNG", b"three")
    _written(root / "Ada Lumen" / "notes.txt", b"notes")
    os.mkdir(system_tree(root / "Ada Lumen" / "album.jpg"))
    os.mkdir(system_tree(root / "Ada Lumen" / "more"))
    _written(root / "Wren Halloway" / "one.jpg", b"four")
    _written(root / "people.csv", b'\xef\xbb\xbfName,Aliases\r\nAda Lumen,"ada l, countess"\r\n')
    return root


def test_a_plain_call_past_the_limit_fails_here(people: Path) -> None:
    """What every other test in this file stands on."""
    assert not people.exists()
    with pytest.raises(FileNotFoundError):
        (people / "a").write_bytes(b"")


def test_a_deep_folder_of_people_is_counted_whole(people: Path) -> None:
    listing = read_folder(people)

    assert listing.people == [people / "Ada Lumen", people / "Wren Halloway"]
    assert (listing.pictures, listing.size) == (3, len(b"one" + b"three" + b"four"))
    ada = people / "Ada Lumen"
    assert references.images_in(ada) == [ada / "one.jpg", ada / "two.PNG"]
    assert references.not_photos_in(ada) == [ada / "notes.txt"]
    assert references.picture_digests(ada) == [crop.digest(b"one"), crop.digest(b"three")]


def test_the_pictures_of_a_deep_person_are_not_left_out_without_a_word(tmp_path: Path) -> None:
    """The folder fits and its pictures do not: it was listed, and each picture read as no file."""
    ada = tmp_path / ("w" * (230 - len(str(tmp_path)) - 1))
    picture = _written(ada / ("p" * 40 + ".jpg"), b"one")
    note = _written(ada / ("n" * 40 + ".txt"), b"notes")

    assert references.images_in(ada) == [picture]
    assert references.not_photos_in(ada) == [note]


def test_the_sheet_of_a_deep_folder_is_read(people: Path) -> None:
    assert references.read_sheet(people).aliases == {"Ada Lumen": ("ada l", "countess")}


def test_a_deep_granted_folder_is_imported_under_its_ordinary_name(people: Path) -> None:
    faces = Faces()

    run(Context(granted(people), given=people), faces)

    assert faces.read == ["Ada Lumen", "Wren Halloway"]
    assert faces.sources == ["Gallery", "Gallery"]


def test_a_link_out_of_a_deep_granted_folder_is_refused(people: Path, tmp_path: Path) -> None:
    import _winapi

    outside = tmp_path / "elsewhere"
    (outside / "Somebody").mkdir(parents=True)
    _winapi.CreateJunction(str(outside), system_tree(people / "linked"))
    faces = Faces()
    payload: dict[str, Any] = {"grant": "g0", "within": "linked"}

    with pytest.raises(JobFailedPermanently, match="isn't inside one you gave Sift"):
        run(Context(payload, given=people), faces)

    assert faces.read == []


def test_the_copy_of_an_upload_goes_from_a_deep_cache(tmp_path: Path) -> None:
    scratch = tmp_path / DEEP / DEEP
    _written(scratch / f"{STAGED_PREFIX}one" / "Ada Lumen" / "one.jpg", b"one")
    faces = Faces(scratch=scratch)

    run(Context({"staged": f"{STAGED_PREFIX}one"}), faces)

    assert faces.read == ["Ada Lumen"]
    assert os.listdir(system_tree(scratch)) == []


def test_a_picture_that_may_not_be_looked_at_is_an_error_as_before(
    people: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = os.stat
    refused_one = system_path(people / "Ada Lumen" / "one.jpg")

    def refused(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        if str(path) == refused_one:
            raise PermissionError(13, "Access is denied")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refused)
    monkeypatch.setattr(os.path, "isfile", lambda path: str(path) != refused_one)
    with pytest.raises(PermissionError):
        references.images_in(people / "Ada Lumen")
