# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where there is nothing to read or what came back cannot be read: each measure says so plainly
rather than guessing."""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sift.kernel import media
from sift.kernel.config import Settings
from sift.kernel.ml.runtime import Loaded
from sift.kernel.ml.weights import Weight
from sift.slices.performance import (
    choosing,
    clip,
    measure_encoder,
    rates,
    selftest_photos,
    selftest_reads,
    tuning_answers,
    uncached,
)
from sift.slices.performance.budget import Deadline
from sift.slices.performance.choosing import Figure
from sift.slices.performance.measure_models import Ask
from sift.slices.performance.selftest_figures import StorageLevel
from sift.slices.performance.tests.test_tuning import ROW, weight

# --- choosing --------------------------------------------------------------------------------------


def test_lean_falls_back_to_the_best_reading_when_every_candidate_is_beaten() -> None:
    """Paired round by round, the smaller candidate doubles the larger in six rounds of ten, so it
    beats it; its own middle is too far below to stand. The best reading is the answer."""
    rising = (1.0, 2.0, 4.0, 8.0, 16.0, 32.0)
    larger = Figure(2, (*rising, 1000.0, 1000.0, 1000.0, 1000.0), taken=tuple(range(10)))
    smaller = Figure(
        1, (*(2 * one for one in rising), 10.0, 10.0, 10.0, 10.0), taken=tuple(range(10))
    )
    assert choosing.beats(smaller, larger, worth=0.03)
    assert smaller.middle < (1 - choosing.NEAR_LEADER) * larger.middle
    assert choosing.lean([smaller, larger], {}, worth=0.03) == 2


def test_nothing_fit_decides_nothing() -> None:
    assert choosing.decide(
        [Figure(1, (1.0, 1.0), unfit="failed")], least_readings=2, worth=0.03, tolerance=0.05
    ) == (None, choosing.NONE_FIT)


def test_a_first_round_with_nothing_to_compare_is_kept() -> None:
    taking = choosing._Taking(clock=lambda: 0.0, end=10.0, settle=0.05)
    taking.rounds = [{1: 5.0}, {2: 1.0}, {3: 1.0}]
    taking.drop_unsettled()
    assert len(taking.rounds) == 3


async def test_no_candidates_choose_nothing() -> None:
    async def never(_candidate: int) -> tuple[float, float]:
        raise AssertionError("nothing is measured")

    found = await choosing.choose((), never, least_seconds=1.0, seconds=10.0)
    assert (found.chosen, found.why) == (None, choosing.NONE_FIT)


# --- the decoder ----------------------------------------------------------------------------------


async def test_a_decoder_with_no_time_left_to_read_gives_nothing(
    tmp_path: Path, settings: Settings
) -> None:
    ticks = itertools.count(0.0, 1000.0)
    calls: list[str] = []

    async def decode(_source: Path, _settings: Settings) -> float:
        calls.append("decode")
        return 1.0

    async def seek(_source: Path, _ats: Sequence[float], _settings: Settings) -> float:
        calls.append("seek")
        return 1.0

    found = await clip.measure_decode(
        tmp_path / "clip.mp4",
        settings,
        decode=decode,
        seek=seek,
        busy=lambda: False,
        clock=lambda: next(ticks),
    )
    assert found is None


# --- what was kept --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "{}",
        '{"pending": {"cores": "many"}}',
        '{"pending": {"cores": 8, "levels": [{"at_once": "x"}]}}',
        "[]",
        "not json",
    ],
)
def test_a_carried_on_run_that_cannot_be_read_is_none(text: str) -> None:
    assert rates.pending_from_json(text) is None


# --- the card's answers ---------------------------------------------------------------------------


class _Answers:
    def __init__(self, answer: list[np.ndarray]) -> None:
        self.answer = answer

    def load(self, one: Weight) -> Loaded:
        return Loaded(weight=one, session=None, inputs=("in",), outputs=("out",), device="x")

    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]:
        return self.answer

    def unload(self) -> None:
        return None


@pytest.mark.parametrize(
    "card",
    [
        [np.ones((2, 4), np.float32), np.ones((2, 4), np.float32)],
        [np.ones((2, 5), np.float32)],
    ],
    ids=["another_count", "another_shape"],
)
def test_answers_of_another_count_or_shape_do_not_agree(card: list[np.ndarray]) -> None:
    ask = Ask(weight(), (2, *ROW))
    on_cpu = _Answers([np.ones((2, 4), np.float32)])
    assert tuning_answers.answers_agree(on_cpu, on_cpu, ask)
    assert not tuning_answers.answers_agree(_Answers(card), on_cpu, ask)


# --- the drive's counters -------------------------------------------------------------------------


class _Kernel:
    def __init__(self, handle: int, answers: bool) -> None:
        self.handle, self.answers, self.closed = handle, answers, 0

    def CreateFileW(self, *_args: Any) -> int:
        return self.handle

    def DeviceIoControl(self, *_args: Any) -> int:
        return int(self.answers)

    def CloseHandle(self, _handle: int) -> int:
        self.closed += 1
        return 1


@pytest.mark.skipif(not uncached.AVAILABLE, reason="the drive's counters are the Windows ones")
def test_a_drive_that_will_not_open_or_answer_says_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    shut = _Kernel(ctypes.c_void_p(-1).value or 0, True)
    monkeypatch.setattr(uncached, "_kernel32", lambda: shut)
    assert uncached.moved("C:\\") is None and shut.closed == 0
    silent = _Kernel(7, False)
    monkeypatch.setattr(uncached, "_kernel32", lambda: silent)
    assert uncached.moved("C:\\") is None and silent.closed == 1


# --- archived photos -------------------------------------------------------------------------------


async def test_archived_photos_with_no_time_left_say_nothing(tmp_path: Path) -> None:
    async def run_level(files: list[object], *, at_once: int, **_: object) -> StorageLevel:
        return StorageLevel(at_once=at_once, seconds=1.0, bytes_read=1, seeks=len(files))

    photos = [selftest_reads.InArchive(tmp_path / "a.zip", f"{n}.jpg", 1) for n in range(4)]
    assert (
        await selftest_photos.archives_hold(photos, 4, run_level, Deadline("storage", 0.0)) is None
    )


# --- a video's header ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("said", "found"),
    [
        (
            {"format": {"duration": "12.5", "size": "900"}, "streams": [{"codec_name": "hevc"}]},
            (12_500, 900, "hevc"),
        ),
        ({"format": {"duration": "3"}}, (3_000, 0, None)),
        ({"format": {"duration": "0"}}, None),
        ({"format": {}}, None),
        (media.FFmpegError("unreadable"), None),
    ],
)
async def test_a_video_header_gives_its_length_size_and_codec(
    tmp_path: Path,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    said: dict[str, Any] | Exception,
    found: tuple[int, int, str | None] | None,
) -> None:
    path = tmp_path / "a.mkv"
    asked: list[list[str]] = []

    async def run_json(argv: list[str], **_kwargs: Any) -> dict[str, Any]:
        asked.append(argv)
        if isinstance(said, Exception):
            raise said
        return said

    monkeypatch.setattr(media, "run_json", run_json)
    video = await measure_encoder._read_video(path, settings)
    assert asked[0][0] == settings.ffprobe_path and asked[0][-1] == str(path)
    if found is None:
        assert video is None
    else:
        assert video == measure_encoder.Video(path, *found)
