# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a recorded copy is on the disk: only a definite "no" is one."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.content import still_there


class _Content:
    """The two questions asked of the store, answered with one path."""

    def __init__(self, path: Path) -> None:
        self.path = path

    async def path_of(self, _location: object) -> Path:
        return self.path

    async def container_path_of(self, _location: object) -> Path:
        return self.path


def _location(member: str | None = None) -> Any:
    return type("Location", (), {"member_path": member, "inside_an_archive": member is not None})()


async def test_a_file_on_the_disk_is_there_and_a_deleted_one_is_not(tmp_path: Path) -> None:
    one = tmp_path / "a.mp4"
    one.write_bytes(b"x")
    assert await still_there.still_there(_Content(one), _location(), tmp_path)
    one.unlink()
    assert not await still_there.still_there(_Content(one), _location(), tmp_path)


def test_being_refused_a_look_is_not_gone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(_path: object) -> None:
        raise PermissionError(13, "access denied")

    monkeypatch.setattr("sift.kernel.content.still_there.os.stat", refused)
    assert not still_there.gone(tmp_path / "a.mp4", tmp_path)


async def test_a_picture_is_asked_of_its_archive(tmp_path: Path) -> None:
    archive = tmp_path / "set.zip"
    with zipfile.ZipFile(archive, "w") as made:
        made.writestr("1.jpg", b"x")
    content = _Content(archive)
    assert await still_there.still_there(content, _location("1.jpg"), tmp_path)
    assert not await still_there.still_there(content, _location("2.jpg"), tmp_path)
    # An archive that will not open says nothing about what is in it.
    archive.write_bytes(b"not an archive")
    assert await still_there.still_there(content, _location("2.jpg"), tmp_path)
    archive.unlink()
    assert not await still_there.still_there(content, _location("1.jpg"), tmp_path)
