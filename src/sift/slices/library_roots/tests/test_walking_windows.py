# SPDX-License-Identifier: AGPL-3.0-or-later
"""On Windows a folder is listed by the large-fetch call, and the walk learns exactly what
`os.scandir` would have told it: the same files with the same sizes and times, the same folders,
no junction followed, and a folder that will not list refused with the same error."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from sift.slices.library_roots import walking

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows' own listing call"),
]


def _a_folder(tmp_path: Path) -> Path:
    import _winapi  # type: ignore[import-not-found, unused-ignore]

    root = tmp_path / "library"
    (root / "a set").mkdir(parents=True)
    (root / "a set" / "clip.MP4").write_bytes(b"x" * 70_000)
    (root / "still.jpg").write_bytes(b"y" * 3)
    (root / "notes.txt").write_bytes(b"z")
    os.utime(root / "still.jpg", ns=(1_600_000_000_123_456_700, 1_600_000_000_123_456_700))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "not ours.mp4").write_bytes(b"w")
    _winapi.CreateJunction(str(elsewhere), str(root / "a junction"))
    return root


def _read(listed: tuple[list[tuple[str, walking.FileFacts]], list[Path]]) -> object:
    files, folders = listed
    return sorted((path, f.st_size, f.st_mtime_ns) for path, f in files), sorted(folders)


def test_the_large_fetch_lists_what_scandir_does(tmp_path: Path) -> None:
    root = _a_folder(tmp_path)

    for folder in (root, root / "a set"):
        assert _read(walking._fetched(folder)) == _read(walking._scanned(folder))
    files, folders = walking._fetched(root)
    assert [Path(path).name for path, _ in files] == ["still.jpg"]
    assert folders == [root / "a set"]
    assert walking._LISTER is walking._fetched


def test_a_folder_that_will_not_list_is_refused_as_scandir_refuses_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError) as scanned:
        walking._scanned(tmp_path / "not there")
    with pytest.raises(FileNotFoundError) as fetched:
        walking._fetched(tmp_path / "not there")

    assert fetched.value.winerror == scanned.value.winerror
    assert walking._list(tmp_path / "not there").error is not None


def test_a_folder_that_fails_part_way_through_its_listing_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ctypes

    from sift.slices.library_roots import walking_windows

    real = walking_windows._calls()

    class _FailsAfterTheFirst:
        FindFirstFileExW = real.FindFirstFileExW
        FindClose = real.FindClose

        @staticmethod
        def FindNextFileW(handle: object, data: object) -> int:
            ctypes.set_last_error(59)  # an unexpected network error
            return 0

    monkeypatch.setattr(walking_windows, "_calls", lambda: _FailsAfterTheFirst)
    (tmp_path / "clip.mp4").write_bytes(b"x")

    assert walking._list(tmp_path).error is not None
