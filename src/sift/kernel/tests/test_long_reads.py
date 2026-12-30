# SPDX-License-Identifier: AGPL-3.0-or-later
"""A library file past Windows' limit is found, opened, hashed and read as any other."""

from __future__ import annotations

import os
import zipfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.kernel import media_sources, storage_memory
from sift.kernel.content import (
    hashing,
    identity_local_copies,
    identity_paths,
    identity_places,
    library,
    mounts,
    opened,
    still_there,
)
from sift.kernel.long_paths import open_whole, system_path, system_tree
from sift.slices.dedup import copies_pass
from sift.slices.performance import selftest_reads, uncached
from sift.testing.short_paths import long_paths_really_off

DEEP = "d" * 110
BODY = bytes(range(256)) * 1024


@pytest.fixture
def deep(tmp_path: Path) -> Iterator[Path]:
    """A real file past the limit, in a process Windows refuses long paths."""
    folder = tmp_path.resolve() / DEEP / DEEP
    os.makedirs(system_tree(folder))
    assert len(str(folder)) > 260
    with long_paths_really_off():
        with open_whole(folder / "a.mp4", "wb") as writing:
            writing.write(BODY)
        yield folder / "a.mp4"


def _location(**facts: Any) -> Any:
    kept = {"inside_an_archive": False, "archive_rel_path": None, "member_path": None}
    return SimpleNamespace(**{**kept, "rel_path": f"{DEEP}/{DEEP}/a.mp4", "id": "one", **facts})


def test_the_digests_are_those_of_the_same_bytes_anywhere(tmp_path: Path, deep: Path) -> None:
    near = tmp_path / "a.mp4"
    near.write_bytes(BODY)
    size = len(BODY)
    assert hashing._digest_settled(deep, size) == hashing._digest_settled(near, size)
    assert hashing._identity_settled(deep, size) == hashing._identity_settled(near, size)
    assert hashing._digest_of_whole(deep, lambda: None) == hashing._digest_settled(near, size)
    assert hashing._read_both_ends(deep) == hashing._read_both_ends(near) is not None
    assert hashing._digest_cache_file(deep) == hashing._digest_cache_file(near) is not None


@pytest.mark.parametrize("remote", [False, True], ids=["a disk", "a share"])
def test_it_is_confined_and_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, deep: Path, remote: bool
) -> None:
    root = tmp_path.resolve()
    monkeypatch.setattr(opened, "_resolved_root", lambda _root: (root, remote))
    monkeypatch.setattr(identity_paths, "_resolved_root", lambda _root: (root, remote))
    found = opened.open_in_root(deep, root, "one")
    try:
        assert found.path == deep
        assert found.read(0, len(BODY)) == BODY
    finally:
        found.close()
    assert identity_paths._confine_to_root(deep, root, "one") == deep


def test_a_deep_link_on_a_share_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, deep: Path
) -> None:
    """Its look at the file is all that keeps a link on a share inside the library folder."""
    import _winapi

    root = tmp_path.resolve() / DEEP
    outside = tmp_path / "outside"
    outside.mkdir()
    link = deep.with_name("link")
    _winapi.CreateJunction(  # type: ignore[attr-defined, unused-ignore]
        str(outside), system_path(link)
    )
    monkeypatch.setattr(identity_paths, "_resolved_root", lambda _root: (root, True))
    with pytest.raises(ValueError, match="outside its library root"):
        identity_paths._confine_to_root(link, root, "one")


def test_it_is_there_and_a_file_that_is_not_is_gone(tmp_path: Path, deep: Path) -> None:
    assert not still_there.gone(deep, tmp_path)
    assert still_there.gone(deep.with_name("b.mp4"), tmp_path)
    assert identity_places._holds_anything(deep.parent)
    assert identity_paths._confined_cache_file(deep, tmp_path) == deep


async def test_a_picture_in_a_deep_archive_is_still_there(tmp_path: Path, deep: Path) -> None:
    archive = deep.with_name("a.zip")
    with zipfile.ZipFile(system_path(archive), "w") as made:
        made.writestr("one.jpg", b"picture")

    async def container(_location: object) -> Path:
        return archive

    content = cast(Any, SimpleNamespace(container_path_of=container))
    assert await still_there.member_still_there(content, _location(member_path="one.jpg"), tmp_path)
    gone = _location(member_path="two.jpg")
    assert not await still_there.member_still_there(content, gone, tmp_path)


def test_its_folder_is_on_the_storage_its_library_is_on(tmp_path: Path, deep: Path) -> None:
    storage_memory.forget()
    near = mounts.storage_of(tmp_path)
    assert not near.key.startswith("\\\\?\\")
    assert mounts.storage_of(deep.parent) == near
    assert mounts.storage_of(Path(system_tree(deep.parent))) == near
    assert storage_memory.storage_of_folder(str(deep.parent)) == near
    assert not mounts.is_remote(deep.parent)


def test_a_deep_folder_is_placed_by_the_one_above_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, deep: Path
) -> None:
    storage_memory.forget()
    near = storage_memory.storage_of_folder(str(tmp_path))
    monkeypatch.setattr(
        storage_memory, "storage_of_known", lambda _path: pytest.fail("the volume was asked again")
    )
    assert storage_memory.storage_of_folder(str(deep.parent)) == near


def test_a_deep_folder_can_be_a_library_folder(deep: Path) -> None:
    assert library.resolve_directory(deep.parent) == deep.parent


async def test_the_copy_a_pass_reads_is_the_one_that_is_there(tmp_path: Path, deep: Path) -> None:
    async def path_of(_location: object) -> Path:
        return deep

    store = cast(Any, SimpleNamespace(path_of=path_of))
    assert await media_sources._where(store, _location()) == deep
    os.unlink(system_path(deep))
    assert await media_sources._where(store, _location()) == media_sources._GONE


def test_a_copy_kept_in_a_deep_cache_is_found_by_its_ordinary_path(
    tmp_path: Path, deep: Path
) -> None:
    kept = deep.parent / "asset" / "a.mp4"
    scratch = tmp_path / "scratch"
    assert identity_local_copies._copy_bytes(deep, scratch, lambda: None) == len(BODY)
    identity_local_copies._place_copy(scratch, kept)
    assert identity_local_copies._the_copy_in(kept.parent) == kept
    assert [one[1:] for one in identity_local_copies._cached(kept.parent)] == [(len(BODY), kept)]
    assert identity_local_copies._disk_of(kept.parent / "not made")[0] > 0


async def test_an_extra_copy_is_known_for_the_file_it_was(deep: Path) -> None:
    found = os.stat(system_path(deep))
    seen = _location(size_bytes=found.st_size, mtime=found.st_mtime_ns // 1_000_000_000)
    assert await copies_pass._readable(deep, len(BODY))
    assert await copies_pass._as_known(deep, seen)


def test_the_speed_check_finds_and_reads_it(tmp_path: Path, deep: Path) -> None:
    seen, looked = selftest_reads.walk_folders([tmp_path])
    assert (looked, [one.path for one in seen]) == (3, [deep])
    assert selftest_reads.read_photo(deep, salt=0) == len(BODY)
    assert selftest_reads._seek_and_read(deep, salt=0) > 0
    if uncached.AVAILABLE:
        assert selftest_reads.read_photo(deep, salt=0, uncached=True) == len(BODY)
