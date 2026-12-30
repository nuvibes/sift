# SPDX-License-Identifier: AGPL-3.0-or-later
"""The self-test's stages where they end early or carry on, and the sentences a storage's number is
given."""

from __future__ import annotations

import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from sift.kernel import media
from sift.kernel.config import Settings
from sift.slices.performance import (
    choosing,
    selftest,
    selftest_advice,
    selftest_reads,
    uncached,
)
from sift.slices.performance.choosing import Choice, Figure
from sift.slices.performance.clip import Decode
from sift.slices.performance.selftest import Measurement, StorageCurve, StorageLevel
from sift.slices.performance.selftest_figures import CANT_TELL, how_sure
from sift.slices.performance.tests.test_selftest import Shaped, _zip_of, a_level, measured_by

SHARE = "\\\\nas\\photos\\"


def _level(at_once: int, megabytes: float, seeks: int = 100) -> StorageLevel:
    return StorageLevel(at_once=at_once, seconds=1.0, bytes_read=int(megabytes * 1e6), seeks=seeks)


# --- the sentences --------------------------------------------------------------------------------


def test_a_tie_or_a_number_it_could_not_tell_is_said_so() -> None:
    tie = how_sure(choosing.TIE, sure=True, rounds=3, low=1.0, high=2.0, unit="MB/s")
    assert "read 3 times in turn, between 1 and 2 MB/s" in tie
    assert tie.endswith("so Sift uses the smallest of those numbers.")
    busy = how_sure(choosing.BUSY, sure=False, rounds=3, low=None, high=None, unit="MB/s")
    assert busy.startswith(f" Sift couldn't tell for sure: {CANT_TELL[choosing.BUSY]}.")
    assert "odd reason" in how_sure(
        "odd reason", sure=False, rounds=0, low=None, high=None, unit=""
    )


def test_a_share_chosen_in_turns_says_how_sure_and_why_not_wider() -> None:
    curve = StorageCurve(
        storage=SHARE,
        label="Photos",
        remote=True,
        levels=(_level(1, 40), _level(2, 60), _level(4, 41)),
        chosen=2,
        why=choosing.CLEAR,
        rounds=3,
    )
    best, used = curve.best, curve.used
    assert best is not None and best.at_once == 2 and used == best
    said = selftest_advice._share_said(curve, best, used)
    assert "2 files at the same time" in said
    assert "reading more at the same time delivered less, not more." in said
    assert "Sift is sure of this number, because each number was read 3 times in turn" in said


def test_archived_photos_never_read_alone_get_only_their_share() -> None:
    curve = StorageCurve(storage=SHARE, label="Photos", remote=True, archived_share=0.25)
    [said] = curve.archives_said()
    assert "about 25% of the photos are inside archives" in said


def test_wider_is_worse_where_its_seeks_were_slow_and_unknown_without_an_answer() -> None:
    slow = StorageCurve(
        storage="D:\\", label="D:", remote=False, levels=(_level(1, 50), _level(4, 200, seeks=4))
    )
    assert slow.too_slow is not None and slow.worse_wider, "slow seeks, even reading more"
    unread = StorageCurve(storage="D:\\", label="D:", remote=False)
    assert unread.best is None and not unread.worse_wider


# --- reading wider --------------------------------------------------------------------------------


async def test_a_wider_reading_that_could_not_tell_leaves_the_first_choice() -> None:
    asked: list[tuple[tuple[int, ...], int | None]] = []
    narrow = selftest.STORAGE_FIRST_WIDTHS

    async def chosen_of(widths: Sequence[int], kept: int | None) -> Choice:
        asked.append((tuple(widths), kept))
        if len(asked) == 1:
            last = widths[-1]
            return Choice(last, choosing.CLEAR, (Figure(last, (5.0, 5.0, 5.0)),), rounds=3)
        return Choice(None, choosing.OUT_OF_TIME, (Figure(widths[-1], (1.0,)),), rounds=5)

    widths = tuple(2**at for at in range(narrow + 2))
    choice, figures, rounds = await selftest._first_then_wider(chosen_of, widths, None)
    assert [one[0] for one in asked] == [widths[:narrow], widths[narrow - 1 :]]
    assert (choice.chosen, choice.why, rounds) == (widths[narrow - 1], choosing.CLEAR, 5)
    assert set(figures) == {widths[narrow - 1], widths[-1]}


# --- the encodes ----------------------------------------------------------------------------------


async def test_an_encode_of_a_batch_stops_after_its_frames(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[list[str]] = []

    async def run(argv: list[str], **_kwargs: Any) -> None:
        ran.append(argv)

    monkeypatch.setattr(media, "run", run)
    clip = tmp_path / "clip.mp4"
    assert await selftest._encode_once(clip, tmp_path, 3, settings, threads=2, frames=40)
    argv = ran[0]
    assert argv[argv.index(str(clip)) + 1 :][-5:] == [
        "-threads",
        "2",
        "-frames:v",
        "40",
        str(tmp_path / "encoded-3.mp4"),
    ]


class Failing(Shaped):
    async def encode(
        self, _s: Path, _i: Path, index: int, _st: Settings, _t: int, frames: int = 0
    ) -> bool:
        await super().encode(_s, _i, index, _st, _t, frames)
        return False


async def test_an_encoder_that_never_finishes_is_a_failure_not_a_slow_device(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never(*_args: object, **_kwargs: object) -> Decode | None:
        raise AssertionError("nothing past a failed encoder is measured")

    failing = Failing(lambda width: float(width))
    measured = await measured_by(
        failing, tmp_path, settings, monkeypatch, levels=(1, 2), measure_decoder=never
    )
    assert measured.failed == "the video encoder couldn't be run"
    assert measured.chosen is None and all(one.finished == 0 for one in measured.levels)


async def test_a_carried_on_run_keeps_its_encodes_and_decoder(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never(*_args: object, **_kwargs: object) -> Decode | None:
        raise AssertionError("the decoder was measured already")

    decode = Decode(frames_per_second=300.0, seek_seconds=0.05)
    levels = (a_level(1, 1.0), a_level(2, 1.0))
    done = Measurement(
        cores=64, levels=levels, chosen=2, why=choosing.BUSY, sure=False, decode=decode
    )
    shaped = Shaped(lambda width: float(width))
    measured = await measured_by(
        shaped, tmp_path, settings, monkeypatch, done=done, measure_decoder=never
    )
    assert shaped.widths == [], "nothing encoded again"
    assert (measured.chosen, measured.why, measured.decode) == (2, choosing.BUSY, decode)


# --- the sample -----------------------------------------------------------------------------------


def test_each_kind_s_share_of_the_sample_adds_up_to_what_was_wanted() -> None:
    """Over many mixes: every kind first gets one, none more than it has, and the total is what
    was wanted or all there is."""
    numbers = random.Random(5)
    for _ in range(500):
        found = {(f".k{at}", 0): numbers.randint(1, 40) for at in range(numbers.randint(1, 7))}
        wanted = numbers.randint(0, 120)
        counts = selftest_reads._shares(found, wanted)
        assert sum(counts.values()) == min(wanted, sum(found.values()))
        assert all(0 < counts[kind] <= found[kind] for kind in counts)
        assert all(kind in counts for kind in list(found)[:wanted])
    assert selftest_reads._shares({(".a", 0): 1, (".b", 0): 3}, 3) == {(".a", 0): 1, (".b", 0): 2}


def test_one_archive_among_many_loose_photos_still_gives_the_sample_one_photo(
    tmp_path: Path,
) -> None:
    zipped = _zip_of(tmp_path / "one.zip", 1)
    archive = selftest_reads.Seen(zipped, zipped.stat().st_size, ".zip", str(tmp_path))
    loose = [
        selftest_reads.Seen(tmp_path / f"{at}.jpg", 4096, ".jpg", str(tmp_path)) for at in range(99)
    ]
    taken, share = selftest_reads.photo_sample(loose, [archive], 10)
    assert share == pytest.approx(0.01)
    assert len(taken) == 10
    assert sum(isinstance(one, selftest_reads.InArchive) for one in taken) == 1


@pytest.mark.parametrize(("remote", "past_the_cache"), [(False, True), (True, False)])
async def test_a_disk_is_read_past_the_cache_where_a_share_cannot_be(
    monkeypatch: pytest.MonkeyPatch, remote: bool, past_the_cache: bool
) -> None:
    """Where the system is not Windows: read from memory, a disk measures as fast as memory."""
    asked: list[bool] = []

    async def read_level(
        _files: Sequence[Path], *, at_once: int, uncached: bool, **_rest: object
    ) -> StorageLevel:
        asked.append(uncached)
        return _level(at_once, 10.0)

    monkeypatch.setattr(selftest, "UNCACHED_ON_SHARES", False)
    monkeypatch.setattr(uncached, "AVAILABLE", True)
    monkeypatch.setattr(selftest, "_read_level", read_level)
    one = selftest.StorageToMeasure(storage="s", label="Clips", remote=remote, roots=())

    await selftest.measure_storage(one, levels=(1,), files=[Path(f"f{i}") for i in range(4)])

    assert set(asked) == {past_the_cache}
