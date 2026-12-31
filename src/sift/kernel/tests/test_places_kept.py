# SPDX-License-Identifier: AGPL-3.0-or-later
"""The copies without their place, kept one per version of a file and bounded together."""

from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from sift.kernel import places, places_kept
from sift.kernel.tests.silent_disk import SilentDisk
from sift.kernel.tests.test_places import _png, _text

pytestmark = pytest.mark.unit


def _placed(folder: Path, name: str, words: bytes = b"48.8577 2.2945") -> Path:
    path = folder / name
    path.write_bytes(_png(_text("GPSPosition", words)))
    return path


def _files(scratch: Path) -> list[Path]:
    return [one for one in scratch.rglob("*") if one.is_file()]


def test_a_file_asked_for_again_is_answered_from_the_same_copy(tmp_path: Path) -> None:
    scratch = tmp_path / "outgoing"
    source = _placed(tmp_path, "a.png")
    first = places_kept.kept_copy(source, scratch)
    assert first is not None
    assert places_kept.kept_copy(source, scratch) == first
    assert _files(scratch) == [first]
    assert places.places_in(first) == 0


def test_a_changed_file_is_a_new_copy(tmp_path: Path) -> None:
    scratch = tmp_path / "outgoing"
    source = _placed(tmp_path, "a.png")
    first = places_kept.kept_copy(source, scratch)
    _placed(tmp_path, "a.png", b"40.7128 74.0060 and more")
    os.utime(source, ns=(time.time_ns() + 10**9, time.time_ns() + 10**9))
    assert places_kept.kept_copy(source, scratch) != first


def test_a_file_with_no_place_is_never_copied(tmp_path: Path) -> None:
    plain = tmp_path / "b.png"
    plain.write_bytes(_png())
    assert places_kept.kept_copy(plain, tmp_path / "outgoing") is None
    assert not (tmp_path / "outgoing").exists() or not _files(tmp_path / "outgoing")


def test_the_copies_used_longest_ago_go_first_past_the_bound(tmp_path: Path) -> None:
    scratch = tmp_path / "outgoing"
    made = [places_kept.kept_copy(_placed(tmp_path, f"{n}.png"), scratch) for n in range(3)]
    long_ago = time.time() - 3600
    for n, one in enumerate(made):
        assert one is not None
        os.utime(one, (long_ago + n, long_ago + n))
    size = made[0].stat().st_size  # type: ignore[union-attr]
    places_kept.keep_within(scratch, most=size * 2)
    assert sorted(_files(scratch)) == sorted(made[1:])  # type: ignore[type-var]


def test_a_copy_just_handed_out_is_not_taken_from_under_its_answer(tmp_path: Path) -> None:
    scratch = tmp_path / "outgoing"
    made = places_kept.kept_copy(_placed(tmp_path, "a.png"), scratch)
    places_kept.keep_within(scratch, most=0)
    assert _files(scratch) == [made]


def test_a_start_empties_what_an_earlier_run_left(tmp_path: Path) -> None:
    scratch = tmp_path / "outgoing"
    places_kept.kept_copy(_placed(tmp_path, "a.png"), scratch)
    left = places.remove_places(_placed(tmp_path, "b.png"), scratch)
    assert left is not None
    (scratch / "not-ours").mkdir()
    places_kept.sweep(scratch)
    assert [one.name for one in scratch.iterdir()] == ["not-ours"]
    places_kept.sweep(tmp_path / "never-made")


def test_a_folder_that_cannot_be_listed_has_nothing_to_drop(tmp_path: Path) -> None:
    places_kept.keep_within(tmp_path / "never-made", most=0)
    assert not (tmp_path / "never-made").exists()


def test_a_copy_that_would_not_go_still_counts_against_the_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scratch = tmp_path / "outgoing"
    made = [places_kept.kept_copy(_placed(tmp_path, f"{n}.png"), scratch) for n in range(2)]
    for one in made:
        assert one is not None
        os.utime(one, (time.time() - 3600,) * 2)
    asked: list[Path] = []
    monkeypatch.setattr(places_kept, "_remove", asked.append)
    places_kept.keep_within(scratch, most=0)
    assert len(asked) == 2


def test_a_drive_that_stops_answering_holds_up_no_other_drives_copies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As many copies as are made at one time hang on one drive; another drive's is still made."""
    disks = SilentDisk(monkeypatch, silent=tmp_path / "silent", well=tmp_path / "well")
    monkeypatch.setattr(places_kept, "_MAKING", {})
    for name in ("silent", "well"):
        (tmp_path / name).mkdir()
    disks.hangs(places, "remove_places", about=tmp_path / "silent")
    scratch = tmp_path / "outgoing"
    quiet = [_placed(tmp_path / "silent", f"{n}.png") for n in range(2)]
    with ThreadPoolExecutor(3) as pool:
        stuck = [pool.submit(places_kept.kept_copy, one, scratch) for one in quiet]
        try:
            well = _placed(tmp_path / "well", "a.png")
            made = pool.submit(places_kept.kept_copy, well, scratch).result(timeout=3)
            assert made is not None
            assert not any(one.done() for one in stuck)
        finally:
            disks.release()
        assert all(one.result(timeout=10) is not None for one in stuck)
