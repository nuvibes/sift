# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each installed model, timed through its own process: the ladder, what is not measured, the
memory, the share it advises and the price it gives a fresh library."""

from __future__ import annotations

import asyncio
import ctypes
import json
import threading
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from sift.kernel import device_load, media
from sift.kernel.config import Settings
from sift.kernel.ml.runtime import DeviceUnavailable, Loaded
from sift.kernel.ml.weights import Weight
from sift.slices.performance import measure_models as mm
from sift.slices.performance import selftest
from sift.slices.performance.choosing import Figure
from sift.slices.performance.models import model_views
from sift.slices.performance.rates import (
    measurement_to_json,
    more_from_json,
    numbers_from_json,
    unsure_from_json,
)
from sift.slices.performance.selftest import Measurement
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS


def a_weight(name: str = "finder", role: str | None = None) -> Weight:
    return Weight(
        id=name,
        role=role or name,
        family="small",
        revision="1",
        url="https://models.invalid/finder.onnx",
        digest="0" * 64,
        size_bytes=1,
        archive_member=None,
        licence="MIT",
    )


class Stand:
    """A model process that counts what it was asked."""

    def __init__(self) -> None:
        self.runs: list[tuple[str, tuple[int, ...]]] = []
        self.outputs: list[tuple[str, ...] | None] = []
        self.unloaded = False
        self.committed: int | None = 1_000_000

    def load(self, weight: Weight) -> Loaded:
        return Loaded(weight=weight, session=None, inputs=("in",), outputs=("out",), device="cpu")

    def run(
        self, loaded: Loaded, blob: np.ndarray, *, outputs: Sequence[str] | None = None
    ) -> list[np.ndarray]:
        self.runs.append((loaded.weight.id, blob.shape))
        self.outputs.append(None if outputs is None else tuple(outputs))
        return [blob]

    def peak_memory(self) -> int | None:
        return self.committed

    def unload(self) -> None:
        self.unloaded = True


def a_pass(
    stand: Stand | None = None, *, installed: bool = True, share: bool = False
) -> mm.ModelPass:
    held = stand or Stand()
    return mm.ModelPass(
        name="Faces",
        family="identify",
        device="cpu",
        installed=lambda _weight: installed,
        runner=lambda: held,
        asks=(mm.Ask(a_weight(), (1, 3, 8, 8), times=3), mm.Ask(a_weight("reader"), (2, 3, 4, 4))),
        picture=(16, 8),
        moments=4,
        share_key=mm.RECOGNITION_SHARE_KEY if share else None,
    )


class Quiet:
    def start(self) -> None:
        pass

    def stop(self) -> int | None:
        return 2_000_000


def a_settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


async def _measure(tmp_path: Path, one: mm.ModelPass, **given: Any) -> mm.ModelCurve:
    async def file(*_args: Any, **_kwargs: Any) -> bool:
        return True

    options: dict[str, Any] = {
        "busy": lambda: False,
        "watch": Quiet,
        "file": file,
        "repeats": 1,
    }
    options.update(given)
    return await mm.measure_pass(
        one, source=tmp_path / "clip.mp4", seconds=30, settings=a_settings(tmp_path), **options
    )


async def test_a_model_not_installed_is_not_measured_and_nothing_is_fetched(tmp_path: Path) -> None:
    curve = await _measure(tmp_path, a_pass(installed=False))
    assert curve.failed == mm.NOT_INSTALLED
    assert curve.levels == ()
    assert curve.said() == ["Faces wasn't measured: not installed."]


async def test_no_clip_says_so(tmp_path: Path) -> None:
    curve = await mm.measure_pass(a_pass(), source=None, seconds=30, settings=a_settings(tmp_path))
    assert curve.failed == mm.NO_SOURCE


async def test_a_device_that_will_not_load_is_the_answer(tmp_path: Path) -> None:
    def refused(_one: mm.ModelPass) -> Any:
        raise DeviceUnavailable("The GPU could not open a model.")

    curve = await _measure(tmp_path, a_pass(), load=refused)
    assert curve.failed == "The GPU could not open a model"


async def test_each_width_is_timed_through_one_process_and_the_process_is_ended(
    tmp_path: Path,
) -> None:
    stand = Stand()
    curve = await _measure(tmp_path, a_pass(stand))
    assert [level.at_once for level in curve.levels] == list(mm.MODEL_LEVELS)
    assert all(level.finished == level.at_once and not level.failed for level in curve.levels)
    assert curve.memory_bytes == 1_000_000 and curve.card_memory_bytes == 2_000_000
    assert stand.unloaded


async def test_a_widths_memory_is_the_peak_its_own_runs_set_and_none_where_they_set_none(
    tmp_path: Path,
) -> None:
    """The process's peak only ever rises, so a width is given it only where its own run raised
    it; a later reading that raised nothing keeps what an earlier one found."""
    stand = Stand()
    running = widest = 0

    async def file(*_args: Any, **_kwargs: Any) -> bool:
        nonlocal running, widest
        running += 1
        widest = max(widest, running)
        await asyncio.sleep(0)
        if widest >= 2:
            stand.committed = 5_000_000
        running -= 1
        return True

    curve = await _measure(tmp_path, a_pass(stand), file=file, levels=(1, 2), repeats=2)
    assert curve.memory_bytes == 1_000_000
    assert {one.at_once: one.memory_bytes for one in curve.levels} == {1: None, 2: 5_000_000}


async def test_a_process_whose_memory_cannot_be_read_says_none_never_nought(tmp_path: Path) -> None:
    stand = Stand()
    stand.committed = None
    curve = await _measure(tmp_path, a_pass(stand))
    assert curve.memory_bytes is None
    assert all(one.memory_bytes is None for one in curve.levels)


async def test_a_width_whose_files_fail_is_not_counted_and_said(tmp_path: Path) -> None:
    calls = {"n": 0}

    async def file(*_args: Any, **_kwargs: Any) -> bool:
        calls["n"] += 1
        return calls["n"] not in (6, 7)

    curve = await _measure(tmp_path, a_pass(), file=file)
    four = curve.levels[-1]
    assert (four.failed, four.files_per_second) == (2, 0)
    assert curve.best is not None and curve.best.at_once < 4
    assert curve.said() == [
        f"Faces at 4 at the same time: {four.failed} of the files failed, so Sift didn't use this result."
    ]


LAST = mm.ModelLevel(at_once=4, seconds=2.0, finished=4)


@pytest.mark.parametrize(
    ("figure", "last", "rate", "failed", "busy", "said"),
    [
        (Figure(4, (2.0, 2.1)), LAST, True, 0, False, []),
        (
            Figure(4, (2.0,), 1),
            LAST,
            True,
            0,
            True,
            ["Faces at 4 at the same time was measured while other programs were busy."],
        ),
        (
            Figure(4, unfit="1 of 4 files failed"),
            replace(LAST, finished=3, failed=1),
            False,
            1,
            False,
            ["Faces at 4 at the same time: 1 of the files failed, so Sift didn't use this result."],
        ),
        (
            Figure(4, unfit="4 of 4 files failed"),
            replace(LAST, finished=0, failed=4),
            False,
            4,
            False,
            ["Faces at 4 at the same time: 4 of the files failed, so Sift didn't use this result."],
        ),
        (
            Figure(4, (), 2),
            LAST,
            False,
            0,
            True,
            [
                "Faces at 4 at the same time wasn't measured: the computer running Sift was too "
                "busy."
            ],
        ),
        (
            Figure(4),
            LAST,
            False,
            0,
            False,
            ["Faces at 4 at the same time wasn't measured for long enough to count."],
        ),
        (
            Figure(4, (2.0, 2.1), 1, "1 of 4 files failed"),
            replace(LAST, finished=3, failed=1),
            True,
            1,
            True,
            ["Faces at 4 at the same time: 1 of the files failed, so Sift didn't use this result."],
        ),
    ],
    ids=["timed", "disturbed", "some", "all", "busy", "no time", "timed then failed"],
)
def test_a_level_says_what_came_of_its_width(
    figure: Figure, last: mm.ModelLevel, rate: bool, failed: int, busy: bool, said: list[str]
) -> None:
    level = mm._from_figure(figure, last)
    assert (level.files_per_second > 0, level.failed, level.busy) == (rate, failed, busy)
    curve = mm.ModelCurve("Faces", "identify", "cuda", levels=(level,), chosen=4, why="none_fit")
    assert curve.said() == said
    assert (curve.best is None) == (failed > 0 or not rate)
    kept = measurement_to_json(Measurement(cores=8), models=(curve,))
    assert more_from_json(kept)[1] == (curve,), "read back as measured"


def test_memory_kept_as_0_is_no_reading() -> None:
    nothing = mm.ModelCurve(name="Smart Search", family="search", device="cpu", memory_bytes=0)
    kept = measurement_to_json(Measurement(cores=8), models=(nothing,))
    assert more_from_json(kept)[1][0].memory_bytes is None


def test_an_older_kept_level_claims_no_failure_it_cannot_tell_from_a_width_never_timed() -> None:
    def back(level: mm.ModelLevel) -> mm.ModelLevel:
        curve = mm.ModelCurve("Faces", "identify", "cuda", levels=(level,))
        kept = json.loads(measurement_to_json(Measurement(cores=8), models=(curve,)))
        del kept["models"][0]["levels"][0]["readings"]
        return more_from_json(json.dumps(kept))[1][0].levels[0]

    assert back(mm.ModelLevel(4, 2.0, 0, failed=4)).failed == 0
    assert back(mm.ModelLevel(4, 2.0, 0, failed=1)).failed == 1
    assert back(LAST) == LAST


async def test_a_width_timed_and_then_failing_keeps_both_and_is_never_chosen(
    tmp_path: Path,
) -> None:
    calls = {"n": 0}

    async def file(*_args: Any, **_kwargs: Any) -> bool:
        calls["n"] += 1
        await asyncio.sleep(0.001)
        return calls["n"] < 6

    curve = await _measure(tmp_path, a_pass(), levels=(1,), file=file, repeats=9)
    (one,) = curve.levels
    assert one.failed == 1 and one.files_per_second > 0 and curve.best is None


async def test_a_reading_while_other_programs_were_busy_is_taken_again_and_marked(
    tmp_path: Path,
) -> None:
    answers = iter([False, True])
    curve = await _measure(tmp_path, a_pass(), busy=lambda: next(answers, False))
    assert [level.busy for level in curve.levels] == [True, False, False]
    assert all(level.finished for level in curve.levels), "taken again, so counted"
    assert curve.said() == [
        "Faces at 1 at the same time was measured while other programs were busy."
    ]


async def test_steady_takes_a_level_once_and_marks_it_busy() -> None:
    taken: list[int] = []

    async def take() -> int:
        taken.append(1)
        return len(taken)

    assert await selftest.steady(take, lambda n: -n, lambda: False) == 1
    assert await selftest.steady(take, lambda n: -n, lambda: True) == -2


def test_the_device_load_reader_says_whether_others_are_busy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(device_load.READER, "latest", None)
    assert not selftest.others_busy()
    monkeypatch.setattr(device_load.READER, "latest", device_load.Load(processor=90.0, own=0.0))
    assert selftest.others_busy()
    monkeypatch.setattr(device_load.READER, "latest", device_load.Load(processor=1.0, own=0.0))
    assert not selftest.others_busy()


async def test_one_file_decodes_its_frames_then_makes_its_model_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: dict[str, Any] = {}

    async def frames(_source: Path, moments: Sequence[media.Moment], **kwargs: Any) -> list[bytes]:
        asked.update(kwargs, moments=moments)
        return [b"x"] * len(moments)

    monkeypatch.setattr(media, "raw_moments", frames)
    stand = Stand()
    one = a_pass(stand)
    ready = mm._load(one)
    done = await mm.one_file(ready, one, source=tmp_path, seconds=30, settings=a_settings(tmp_path))
    assert done
    assert asked["filters"] == "scale=16:8" and asked["frame_bytes"] == 16 * 8 * 3
    assert [m.seek for m in asked["moments"]][:2] == [(), ("-ss", media.seconds(7500))]
    assert stand.runs == [("finder", (1, 3, 8, 8))] * 3 + [("reader", (2, 3, 4, 4))]


async def test_a_file_with_a_missing_frame_or_a_refusal_did_not_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def missing(*_args: Any, **_kwargs: Any) -> list[bytes | None]:
        return [None]

    async def refused(*_args: Any, **_kwargs: Any) -> list[bytes]:
        raise media.FFmpegError("no")

    one = a_pass()
    ready = mm._load(one)
    settings = a_settings(tmp_path)
    for answer in (missing, refused):
        monkeypatch.setattr(media, "raw_moments", answer)
        assert not await mm.one_file(ready, one, source=tmp_path, seconds=30, settings=settings)


def test_the_cards_memory_is_how_far_its_use_rose() -> None:
    card = iter([100, 400, 300, 200])
    watch = mm.MemoryWatch(card=lambda: next(card))
    watch.EVERY_SECONDS = 60.0
    watch.start()
    watch._read()
    watch._read()
    assert watch.stop() == 300
    blind = mm.MemoryWatch(card=lambda: None)
    blind.start()
    assert blind.stop() is None


def test_a_rise_between_the_ends_is_caught_by_the_sampler() -> None:
    sampled = threading.Event()
    card = iter([100, 500])

    def reading() -> int:
        found = next(card, 120)
        if found == 500:
            sampled.set()
        return found

    watch = mm.MemoryWatch(card=reading)
    watch.EVERY_SECONDS = 0.001
    watch.start()
    assert sampled.wait(EVENTUALLY_SECONDS)
    assert watch.stop() == 400


def test_a_watch_stopped_before_it_started_measured_nothing() -> None:
    assert mm.MemoryWatch(card=lambda: 100).stop() is None


def test_the_cards_memory_is_none_without_an_nvidia_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_driver(_name: str) -> Any:
        raise OSError("nvml.dll could not be found")

    monkeypatch.setattr(mm, "_WINDOWS", True)
    monkeypatch.setattr(ctypes, "CDLL", no_driver)
    assert mm.card_used() is None
    monkeypatch.setattr(ctypes, "CDLL", lambda _name: Nvml())
    assert mm.card_used() == 5 << 20


def test_the_cards_memory_is_read_on_this_system() -> None:
    used = mm.card_used()
    assert used is None or used >= 0


class Nvml:
    def __init__(self, *refusals: int) -> None:
        self.refusals = [*refusals, 0, 0, 0]
        self.shut = False

    def nvmlInit_v2(self) -> int:
        return self.refusals.pop(0)

    def nvmlDeviceGetHandleByIndex_v2(self, _index: int, _handle: Any) -> int:
        return self.refusals.pop(0)

    def nvmlDeviceGetMemoryInfo(self, _handle: Any, memory: Any) -> int:
        memory._obj.used = 5 << 20
        return self.refusals.pop(0)

    def nvmlShutdown(self) -> int:
        self.shut = True
        return 0


def test_the_cards_memory_comes_from_nvml_and_a_refusal_is_none() -> None:
    assert mm._nvml_used(Nvml()) == 5 << 20
    assert mm._nvml_used(Nvml(1)) is None
    refused = Nvml(0, 1)
    assert mm._nvml_used(refused) is None and refused.shut
    assert mm._nvml_used(Nvml(0, 0, 1)) is None


def a_level(at_once: int, per_second: float, *, failed: int = 0) -> mm.ModelLevel:
    return mm.ModelLevel(
        at_once=at_once,
        seconds=at_once / per_second,
        finished=at_once - failed,
        failed=failed,
        low=per_second * 0.98,
        high=per_second,
    )


def a_curve(*levels: mm.ModelLevel, family: str = "identify", share: bool = True) -> mm.ModelCurve:
    return mm.ModelCurve(
        name="Faces",
        family=family,
        device="nvidia",
        levels=levels,
        share_key=mm.RECOGNITION_SHARE_KEY if share else None,
    )


def test_recognition_share_gives_the_files_at_once_its_model_did_best_at() -> None:
    curve = a_curve(a_level(1, 1.0), a_level(2, 1.9), a_level(4, 1.95))
    found = mm.recommend_share([curve], tasks=20, current={mm.RECOGNITION_SHARE_KEY: 50})
    assert found is not None
    assert (found.key, found.current, found.suggested) == (mm.RECOGNITION_SHARE_KEY, 50, 10)
    assert "with 2 at the same time" in found.reason and "was less than 5% faster" in found.reason
    assert "10% is 2" in found.reason
    gaining = a_curve(a_level(1, 1.0), a_level(4, 3.0))
    assert mm.recommend_share([gaining], tasks=6, current={}) is None
    assert gaining.said() == [
        "Faces was still getting faster at 4 at the same time, the highest number Sift tests, so "
        "Sift doesn't suggest a share."
    ]


def test_a_small_share_is_held_to_the_settings_floor() -> None:
    found = mm.recommend_share([a_curve(a_level(1, 1.0), a_level(2, 1.0))], tasks=40, current={})
    assert found is not None and found.suggested == mm.SHARE_FLOOR


def test_a_width_with_a_failed_file_is_never_the_answer() -> None:
    curve = a_curve(a_level(1, 1.0), a_level(2, 1.9), a_level(4, 3.0, failed=1))
    assert curve.best is not None and curve.best.at_once == 2


def test_no_share_is_advised_without_a_measured_recognition() -> None:
    assert mm.recommend_share([], tasks=8, current={}) is None
    assert mm.recommend_share([a_curve(a_level(1, 1.0), share=False)], tasks=8, current={}) is None
    assert mm.recommend_share([a_curve(a_level(1, 1.0))], tasks=0, current={}) is None


def test_a_fresh_library_gets_a_price_per_file_for_each_family() -> None:
    faces = a_curve(a_level(1, 0.5), a_level(2, 0.9))
    marks = a_curve(a_level(1, 4.0), family="identify", share=False)
    search = a_curve(a_level(1, 2.0), family="semantic", share=False)
    unmeasured = mm.ModelCurve(name="x", family="other", device="cpu", failed="not installed")
    assert faces.seconds_per_file == pytest.approx(2 / 0.9)
    assert mm.prices([faces, marks, search, unmeasured]) == pytest.approx(
        {"identify": 2 / 0.9 + 0.25, "semantic": 0.5}
    )


def test_the_wire_carries_each_model_in_megabytes() -> None:
    curve = mm.ModelCurve(
        name="Smart Search",
        family="semantic",
        device="nvidia",
        levels=(mm.ModelLevel(at_once=1, seconds=2.0, finished=1, memory_bytes=3_000_000),),
        memory_bytes=1_257_000_000,
        card_memory_bytes=None,
    )
    failed = mm.ModelLevel(at_once=1, seconds=0.0, finished=0, failed=1)
    view = model_views((curve, a_curve(failed)))
    assert view[0].megabytes == 1257 and view[0].card_megabytes is None
    assert view[0].levels[0].megabytes == 3 and view[0].best_at_once == 1
    assert view[0].seconds_per_file == 2.0
    assert view[1].best_at_once is None and view[1].seconds_per_file is None
    assert failed.files_per_second == 0.0


async def test_a_cancel_while_the_model_loads_ends_the_process_once_it_is_up() -> None:
    stand = Stand()
    up = threading.Event()
    asked = threading.Event()

    def slow(one: mm.ModelPass) -> Any:
        asked.set()
        up.wait(EVENTUALLY_SECONDS)
        return mm._load(one)

    loading = asyncio.create_task(mm.loaded(a_pass(stand), slow))
    await asyncio.to_thread(asked.wait, EVENTUALLY_SECONDS)
    loading.cancel()
    await asyncio.sleep(0.05)
    up.set()
    with pytest.raises(asyncio.CancelledError):
        await loading
    assert stand.unloaded, "the model process a canceled run started is ended"


async def test_a_cancel_while_the_models_load_stops_the_loading_watch(tmp_path: Path) -> None:
    watches: list[str] = []
    loading, release = threading.Event(), threading.Event()

    class Counting(Quiet):
        def stop(self) -> int | None:
            watches.append("stopped")
            return super().stop()

    def slow(one: mm.ModelPass) -> Any:
        loading.set()
        release.wait(HELD_SECONDS)
        return mm._load(one)

    measuring = asyncio.create_task(_measure(tmp_path, a_pass(), watch=Counting, load=slow))
    await asyncio.to_thread(loading.wait, EVENTUALLY_SECONDS)
    measuring.cancel()
    await asyncio.sleep(0.05)
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await measuring
    assert watches == ["stopped"]


async def test_a_width_canceled_mid_run_stops_its_memory_watch(tmp_path: Path) -> None:
    watches: list[str] = []
    timing = asyncio.Event()

    class Counting(Quiet):
        def start(self) -> None:
            watches.append("started")

        def stop(self) -> int | None:
            watches.append("stopped")
            return super().stop()

    async def file(*_args: Any, **_kwargs: Any) -> bool:
        if len(watches) > 2:
            timing.set()
            await asyncio.Event().wait()
        return True

    measuring = asyncio.create_task(_measure(tmp_path, a_pass(), watch=Counting, file=file))
    await asyncio.wait_for(timing.wait(), EVENTUALLY_SECONDS)
    measuring.cancel()
    with pytest.raises(asyncio.CancelledError):
        await measuring
    assert watches.count("started") == watches.count("stopped") == 2


async def test_a_file_is_timed_as_its_model_runs_and_its_decode_is_priced_from_a_seek(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The test clip's seeks were nine tenths of a timed file, so a file is its model's runs and
    the decode is the decoder's seek for each frame."""

    async def no_decode(*_args: Any, **_kwargs: Any) -> list[bytes]:
        raise AssertionError("a model file decodes nothing")

    monkeypatch.setattr(media, "raw_moments", no_decode)
    stand = Stand()
    one = a_pass(stand)
    ready = mm._load(one)
    done = await mm.model_file(
        ready, one, source=tmp_path, seconds=30, settings=a_settings(tmp_path)
    )
    assert done
    assert stand.runs == [("finder", (1, 3, 8, 8))] * 3 + [("reader", (2, 3, 4, 4))]

    curve = await mm.measure_pass(
        one, source=tmp_path, seconds=30, settings=a_settings(tmp_path), busy=lambda: False,
        watch=Quiet, repeats=1, levels=(1,),
    )  # fmt: skip
    assert curve.frames == 4 and curve.levels[0].finished == 1


async def test_a_model_file_whose_runs_fail_did_not_finish(tmp_path: Path) -> None:
    class Broken(Stand):
        def run(self, *_args: Any, **_kwargs: Any) -> list[np.ndarray]:
            raise RuntimeError("the device went away")

    one = a_pass(Broken())
    ready = mm._load(one)
    settings = a_settings(tmp_path)
    assert not await mm.model_file(ready, one, source=tmp_path, seconds=30, settings=settings)


async def test_a_files_runs_are_timed_grouped_as_its_feature_groups_them_on_a_card(
    tmp_path: Path,
) -> None:
    """A price stands for the runs a file makes: grouped at the size the model process read
    at its load, never one run a picture where the feature reads them together."""

    class OnACard(Stand):
        def group_size(self, weight: Weight) -> int:
            return 2

    stand = OnACard()
    one = a_pass(stand)
    together = replace(one.asks[0], weight=a_weight(role="recognizer"))
    one = replace(one, asks=(together, one.asks[1]))
    ready = mm._load(one)
    assert await mm.model_file(
        ready, one, source=tmp_path, seconds=30, settings=a_settings(tmp_path)
    )

    # Three frames read two and one; the reader's two strips are one run as before.
    assert stand.runs == [
        ("finder", (2, 3, 8, 8)),
        ("finder", (1, 3, 8, 8)),
        ("reader", (2, 3, 4, 4)),
    ]


def test_a_model_that_takes_one_picture_is_never_handed_several() -> None:
    """The face detector takes one picture a run, whatever size the model process keeps for it:
    handed a group it refuses every file, and the pass is never measured."""

    class OnACard(Stand):
        def group_size(self, weight: Weight) -> int:
            return 8

    stand = OnACard()
    one = replace(a_pass(stand), asks=(mm.Ask(a_weight(role="detector"), (1, 3, 8, 8), times=3),))
    mm._ask(mm._load(one), one)
    assert stand.runs == [("finder", (1, 3, 8, 8))] * 3


def test_a_price_adds_a_seek_for_each_frame_a_file_stands_for() -> None:
    faces = replace(a_curve(a_level(1, 0.5)), frames=30)
    marks = replace(a_curve(a_level(1, 4.0), family="identify", share=False), frames=1)
    assert mm.prices([faces, marks]) == pytest.approx({"identify": 2.0 + 0.25})
    assert mm.prices([faces, marks], seek_seconds=0.04) == pytest.approx(
        {"identify": 2.0 + 30 * 0.04 + 0.25 + 0.04}
    )


async def test_a_file_is_priced_on_only_the_outputs_its_feature_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def frames(_source: Path, moments: Sequence[media.Moment], **_kwargs: Any) -> list[bytes]:
        return [b"x"] * len(moments)

    monkeypatch.setattr(media, "raw_moments", frames)
    stand = Stand()
    one = a_pass(stand)
    pooled = replace(one, asks=(replace(one.asks[0], outputs=("pooled",)), one.asks[1]))
    ready = mm._load(pooled)
    assert await mm.one_file(
        ready, pooled, source=tmp_path, seconds=30, settings=a_settings(tmp_path)
    )
    assert set(stand.outputs) == {("pooled",), None}


def test_a_pass_read_too_scattered_is_never_priced_from_it() -> None:
    steady = mm.ModelLevel(at_once=1, seconds=2.0, finished=2, low=0.95, high=1.05)
    scattered = replace(steady, low=0.3, high=5.0)
    curve = mm.ModelCurve("Faces", "identify", "cuda", levels=(steady,))
    assert mm.prices([curve]) == {"identify": 1.0}
    assert mm.prices([replace(curve, levels=(scattered,))]) == {}


async def test_the_widths_are_chosen_by_the_measuring_core_and_a_failing_one_is_unfit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two files side by side are twice as quick as one; at four, files fail. The core reads
    the widths in turns, two is chosen and four, with its failures, is never the answer."""
    active = [0]
    # A played clock: files begun together end together, with no timer's step in the reading.
    gone = [0.0]
    monkeypatch.setattr(mm, "time", SimpleNamespace(monotonic=lambda: gone[0]))

    async def file(*_args: Any, **_kwargs: Any) -> bool:
        active[0] += 1
        width = active[0]
        begun = gone[0]
        await asyncio.sleep(0)
        gone[0] = max(gone[0], begun + 0.01)
        await asyncio.sleep(0)
        active[0] -= 1
        return width < 3

    curve = await _measure(tmp_path, a_pass(), file=file)
    assert curve.why is not None and curve.chosen == 2
    four = next(level for level in curve.levels if level.at_once == 4)
    assert four.failed and not four.finished
    assert mm.prices([curve]) and curve.best is not None and curve.best.at_once == 2


def test_the_width_priced_is_the_one_the_core_chose_not_the_nearest_best() -> None:
    one = mm.ModelLevel(at_once=1, seconds=1.0, finished=1)
    two = mm.ModelLevel(at_once=2, seconds=1.94, finished=2)
    curve = mm.ModelCurve("Faces", "identify", "cuda", levels=(one, two), chosen=2, why="clear")
    assert curve.best is two
    assert replace(curve, why=None).best is not None


class StepStand(Stand):
    """A model process the feature hands decoded frames to through a step."""

    def __init__(self, group: int) -> None:
        super().__init__()
        self.group = group
        self.steps: list[tuple[str, tuple[int, ...], str]] = []

    def group_size(self, _weight: Weight) -> int:
        return self.group

    def step(self, step: Any, picture: Any, params: Any) -> dict[str, Any]:
        frames = np.asarray(picture.array)
        self.steps.append((step.function, frames.shape, str(frames.dtype)))
        many = frames if frames.ndim == 4 else frames[None]
        return {"vectors": np.ones((len(many), 4), dtype=np.float32)}


def test_a_feature_that_hands_frames_to_a_step_is_timed_through_that_step() -> None:
    """Five pictures a file, read four together: a step of four frames and the one left alone
    to its own step, the frames as decoded bytes; the model is never run directly."""
    from sift.kernel.ml.steps import Step

    many, alone = Step("sift.probe", "describe_many"), Step("sift.probe", "describe")
    stand = StepStand(group=4)
    ask = mm.Ask(
        a_weight("pictures", "picture reader"),
        (1, 3, 8, 8),
        times=5,
        step=many,
        single=alone,
        params=(("family", "standard"),),
        frame=(8, 8, 3),
    )
    one = replace(a_pass(stand), asks=(ask,))
    ready = mm._load(one)
    mm._ask(ready, one)
    assert stand.runs == []
    assert stand.steps == [
        ("describe_many", (4, 8, 8, 3), "uint8"),
        ("describe", (8, 8, 3), "uint8"),
    ]
    with pytest.raises(ValueError, match="not run by a step"):
        mm.stepped(stand, mm.Ask(a_weight(), (1, 3, 8, 8)), np.zeros((1, 8, 8, 3), np.uint8))


@pytest.mark.parametrize("text", ["not json", "[]", '{"numbers": 3, "unsure": 3}'])
def test_a_kept_benchmark_that_cannot_be_read_claims_nothing(text: str) -> None:
    assert numbers_from_json(text) == {}
    assert unsure_from_json(text) is None
