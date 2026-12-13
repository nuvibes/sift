# SPDX-License-Identifier: AGPL-3.0-or-later
"""One file's crops put through the two models, with the models stood in for.

No model ships with Sift, so nothing here runs one. What is checked is everything the read decides
around them: where the finder's answer is cut out of the crop, which cuts are too small to be worth
reading, that the reader is only loaded when there is something to read, that a strip read as
nothing is not a line, and that the picture work runs as steps in the step pool and only the
models in the model process, none of it in the server.
"""

from __future__ import annotations

import importlib
from typing import Any

import numpy as np
import pytest

from sift.kernel.config import Settings
from sift.kernel.hardware import HardwareReport
from sift.kernel.ml import shared, steps
from sift.slices.watermarks import reader, spoken, weights
from sift.slices.watermarks.frames import Stacked
from sift.slices.watermarks.reader import Line, Reader

pytestmark = [pytest.mark.anyio]


class Models:
    """The model process with models answering arrays a test chose, and the step pool running its
    steps here; both count what they were asked."""

    def __init__(self, finder: np.ndarray, spoken: np.ndarray | None = None) -> None:
        self._finder = finder
        self._spoken = spoken
        self.loaded: list[str] = []
        self.batches: list[tuple[int, ...]] = []
        self.made: list[shared.SharedBlock] = []
        self.broken: str | None = None
        self.device = "cpu"
        self.unloaded = False

    def load(self, weight: weights.Weight) -> str:
        if weight.id not in self.loaded:
            self.loaded.append(weight.id)
        return weight.id

    def run(self, loaded: str, blob: np.ndarray) -> list[np.ndarray]:
        if loaded == "finder":
            return [self._finder[None, None, ...]]
        self.batches.append(blob.shape)
        assert self._spoken is not None
        return [self._spoken]

    def run_shared(self, loaded: str, blob: Any) -> list[shared.SharedBlock]:
        made = [shared.SharedBlock.create(one) for one in self.run(loaded, blob)]
        self.made.extend(made)
        return made

    def unload(self) -> None:
        self.unloaded = True


class Pool:
    """The step pool, running each step here through the same codec."""

    def __init__(self) -> None:
        self.steps: list[tuple[steps.Step, Any, Any]] = []
        self.made: list[Any] = []

    def run(self, step: steps.Step, picture: Any, params: Any) -> dict[str, Any]:
        self.steps.append((step, picture, params))
        answer = steps.run_here(step, picture, params)
        self.made.extend(shared.blocks_in(answer))
        return answer


def _hardware() -> HardwareReport:
    return HardwareReport(
        cpu_count=4,
        total_ram_bytes=8 << 30,
        worker_concurrency=3,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )


def _reader(settings: Settings, models: Models, pool: Any = None) -> Reader:
    built = Reader(settings, _hardware())
    built._runner = models  # type: ignore[assignment]
    built._pool = pool if pool is not None else Pool()  # type: ignore[assignment]
    return built


def _spoken(*words: str) -> np.ndarray:
    """The reader's answer for one strip per word: one position per letter, sure of each."""
    positions = max(len(word) for word in words) or 1
    scores = np.zeros((len(words), positions, len(spoken.SYMBOLS)), np.float32)
    for row, word in enumerate(words):
        for at in range(positions):
            symbol = 1 + spoken.ALPHABET.index(word[at]) if at < len(word) else 0
            scores[row, at, symbol] = 1.0
    return scores


def _two_lines() -> np.ndarray:
    answer = np.zeros((64, 200), np.float32)
    answer[10:20, 40:160] = 0.9
    answer[40:50, 40:160] = 0.9
    return answer


def _stacked(*crops: tuple[str, int, int]) -> Stacked:
    """Crops of one grey, stacked top down and padded right, as the decoder hands them over."""
    widest = max(width for _, width, _ in crops)
    frame = np.zeros((sum(height for _, _, height in crops), widest, 3), np.uint8)
    at = 0
    for _, width, height in crops:
        frame[at : at + height, :width] = 120
        at += height
    return Stacked(frame=frame, layout=list(crops))


async def test_every_line_found_in_a_files_crops_is_read_in_one_batch(settings: Settings) -> None:
    """Both strips of the band go to the reader together, and a strip it read as nothing at all is
    not a line of text."""
    models = Models(_two_lines(), _spoken("abc", ""))

    lines = await _reader(settings, models).read_frame(_stacked(("band", 200, 64)))

    assert lines == [Line(text="abc", confidence=1.0, crop="band")]
    assert models.loaded == ["finder", "reader"]
    assert len(models.batches) == 1 and models.batches[0][0] == 2


async def test_a_strip_that_shrinks_to_a_few_pixels_in_its_crop_is_not_read(
    settings: Settings,
) -> None:
    """Below a few pixels the reader's own downsampling leaves it nothing, and it answers with an
    empty line, so the cut is dropped before it costs a place in the batch."""
    models = Models(_two_lines(), _spoken("abc", "de"))

    lines = await _reader(settings, models).read_frame(
        _stacked(("band", 200, 64), ("corner", 8, 8))
    )

    assert [line.crop for line in lines] == ["band", "band"]
    assert models.batches[0][0] == 2


async def test_crops_holding_no_text_never_load_the_reader(settings: Settings) -> None:
    """The reader is the larger of the two files, and much of a library carries no mark."""
    models = Models(np.zeros((64, 200), np.float32))

    assert await _reader(settings, models).read_frame(_stacked(("band", 200, 64))) == []
    assert models.loaded == ["finder"]


async def test_a_frame_that_could_not_be_read_asks_nothing_at_all(settings: Settings) -> None:
    models, pool = Models(np.zeros((64, 200), np.float32)), Pool()
    assert await _reader(settings, models, pool).read_frame(None) == []
    assert pool.steps == [] and models.loaded == []


async def test_the_picture_work_runs_in_the_pool_and_only_the_models_in_the_model_process(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The server hands the frame and its crops' places to the pool, the finder's inputs to the
    model process, its maps back to the pool and the batch to the model process, and does none of
    the picture work itself: a request being answered shares nothing with it."""
    from sift.slices.watermarks import read

    def refused(*_: Any, **__: Any) -> Any:
        raise AssertionError("picture work ran in the server")

    for name in ("stretch_tables", "apply_tables", "for_detector", "strips", "cuts", "for_reader"):
        monkeypatch.setattr(read, name, refused)
    stacked = _stacked(("band", 200, 64), ("corner", 80, 32))
    blobs = [np.full((1, 3, 32, 96), 0.5, np.float32), np.full((1, 3, 32, 64), 0.5, np.float32)]
    tables = [np.zeros((3, 256), np.uint8), np.ones((3, 256), np.uint8)]
    batch = np.zeros((1, 3, 48, 96), np.float32)

    class Canned(Pool):
        def run(self, step: steps.Step, picture: Any, params: Any) -> dict[str, Any]:
            # Blocks are let go once the frame is read, so what they held is copied here.
            maps = [one.array.copy() for one in params.get("answers", [])]
            self.steps.append((step, picture, {**params, "answers": maps}))
            if step == reader.FINDER_INPUTS:
                return {"blobs": blobs, "tables": tables}
            return {"batch": batch, "whose": ["corner"]}

    models, pool = Models(_two_lines(), _spoken("tme")), Canned()
    lines = await _reader(settings, models, pool).read_frame(stacked)

    assert lines == [Line(text="tme", confidence=1.0, crop="corner")]
    (first, picture, asked), (second, again, told) = pool.steps
    assert (first, second) == (reader.FINDER_INPUTS, reader.READER_INPUT)
    assert picture is again and isinstance(picture, shared.SharedBlock)
    assert asked == {"layout": [["band", 200, 64], ["corner", 80, 32]], "answers": []}
    assert told["tables"] is tables and len(told["answers"]) == 2
    assert np.array_equal(told["answers"][0][0, 0], _two_lines())
    assert picture.released and all(one.released for one in models.made)
    assert models.loaded == ["finder", "reader"] and models.batches == [batch.shape]


async def test_every_block_is_let_go_once_the_frame_is_read(settings: Settings) -> None:
    models, pool = Models(_two_lines(), _spoken("abc", "")), Pool()
    await _reader(settings, models, pool).read_frame(_stacked(("band", 200, 64)))
    # The finder's input and the reader's batch, the finder's map, and the frame itself.
    assert len(pool.made) == 2 and len(models.made) == 1
    assert all(one.released for one in [*pool.made, *models.made])
    assert pool.steps[0][1].released


async def test_every_block_is_let_go_when_a_model_fails(settings: Settings) -> None:
    class Failing(Models):
        def run(self, loaded: str, blob: Any) -> list[np.ndarray]:
            if loaded == "reader":
                raise RuntimeError("the model stopped")
            return super().run(loaded, blob)

    models, pool = Failing(_two_lines(), _spoken("abc", "")), Pool()
    with pytest.raises(RuntimeError, match="stopped"):
        await _reader(settings, models, pool).read_frame(_stacked(("band", 200, 64)))
    assert pool.made and all(one.released for one in [*pool.made, *models.made])
    assert pool.steps[0][1].released


async def test_a_reader_asks_the_shared_step_pool_by_default(settings: Settings) -> None:
    assert Reader(settings, _hardware())._pool is steps.POOL


@pytest.mark.parametrize("step", [reader.FINDER_INPUTS, reader.READER_INPUT])
def test_each_step_names_a_function_the_pool_can_import(step: steps.Step) -> None:
    """The server holds only a step's name; a typo would fail every file in the pool."""
    assert callable(getattr(importlib.import_module(step.module), step.function))


def test_a_step_refuses_anything_but_a_decoded_frame() -> None:
    with pytest.raises(steps.StepFailed, match="decoded frame"):
        steps.run_here(reader.FINDER_INPUTS, None, {"layout": []})


def test_the_models_count_as_installed_only_when_both_files_are_on_disk(
    settings: Settings,
) -> None:
    """Existence only: whether they are the RIGHT files is what loading one checks."""
    reader = Reader(settings, _hardware())
    store = weights.store(settings)
    finder, second = weights.working_set()
    assert not reader.installed()
    for count, weight in enumerate((finder, second)):
        path = store.path_of(weight)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not really a model")
        assert reader.installed() is (count == 1)


def test_the_device_stopping_and_switching_off_are_the_runtimes(settings: Settings) -> None:
    models = Models(np.zeros((4, 4), np.float32))
    reader = _reader(settings, models)
    before = reader.broken
    models.broken = "the card stopped answering"
    assert (before, reader.broken) == (None, "the card stopped answering")
    reader.unload()
    assert models.unloaded


def test_a_new_reader_is_driven_in_a_process_of_its_own(settings: Settings) -> None:
    """A device that dies poisons the process it was loaded in, so the one serving the library must
    not be it. Constructing one loads nothing and starts nothing."""
    from sift.kernel.ml.child import ChildRunner

    reader = Reader(settings, _hardware(), device="cpu")
    runner: Any = reader._runner
    assert isinstance(runner, ChildRunner)
    assert runner._child is None
