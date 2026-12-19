# SPDX-License-Identifier: AGPL-3.0-or-later
"""The edges of the model side: a refusal from the preparation pool that is not the one a caller
acts on keeps its own type, a block of descriptions that cannot share one shape is refused, a
middle of nothing stays nothing, and either runner hands back blocks the caller owns."""

from __future__ import annotations

from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from sift.kernel.config import Settings
from sift.kernel.ml import steps
from sift.kernel.ml.shared import SharedBlock
from sift.kernel.ml.steps import Picture, Step
from sift.kernel.ml.weights import Weight
from sift.slices.faces import recognize, regroup_steps
from sift.slices.faces import runner as face_runner
from sift.slices.faces.detect import AnchorDetector
from sift.slices.faces.recognize import Recognizer
from sift.slices.faces.runner import ChildRunner, Loaded, Runner
from sift.slices.faces.tests.test_detect import loaded_for as detector_loaded
from sift.slices.faces.tests.test_recognize import a_chip
from sift.slices.faces.tests.test_recognize import loaded_for as recognizer_loaded
from sift.slices.faces.tests.test_runner import machine

pytestmark = pytest.mark.unit


class Refusing:
    """A preparation pool, or a model process, whose step failed with an error of `kind`."""

    def __init__(self, kind: str) -> None:
        self.kind = kind

    def group_size(self, weight: Weight) -> int:
        return 8

    def run(
        self, step: Step, picture: Picture, params: Mapping[str, Any], *, timeout: float = 0.0
    ) -> dict[str, Any]:
        raise steps.StepFailed(self.kind, "the step ran out of room")

    def step(
        self, step: Step, picture: Picture, params: Mapping[str, Any], *, timeout: float = 0.0
    ) -> dict[str, Any]:
        return self.run(step, picture, params, timeout=timeout)


def test_a_detector_step_that_failed_for_another_reason_is_not_dressed_as_a_poor_face() -> None:
    """Only the alignment refusal becomes the caller's own type; anything else stays a failure."""
    detector = AnchorDetector(None, detector_loaded("accurate"), preparer=Refusing("MemoryError"))  # type: ignore[arg-type]

    with pytest.raises(steps.StepFailed) as failure:
        detector.detect(np.zeros((32, 32, 3), dtype=np.uint8), retry=False)

    assert failure.value.kind == "MemoryError"


def test_a_describing_step_that_failed_for_another_reason_is_not_a_batch_refusal() -> None:
    recognizer = Recognizer(Refusing("MemoryError"), recognizer_loaded("accurate"))  # type: ignore[arg-type]

    with pytest.raises(steps.StepFailed) as failure:
        recognizer.embed_many([a_chip()])

    assert failure.value.kind == "MemoryError"
    assert not isinstance(failure.value, ValueError)


def test_descriptions_of_different_lengths_are_refused_one_block() -> None:
    """Two models' descriptions in one block would be read as rows of the wrong width."""
    one = recognize.pack((1.0, 0.0))
    other = recognize.pack((1.0, 0.0, 0.0))

    with pytest.raises(ValueError, match="different lengths"):
        recognize.unpack_rows([one, other])


def test_the_middle_of_descriptions_that_cancel_out_is_left_at_nothing() -> None:
    """Never divided by a length of nothing: the middle stays all zeros, as four-byte floats."""
    block = np.array([[0.6, 0.8], [-0.6, -0.8]], dtype="<f4")

    middle = regroup_steps.middle(block)

    assert middle.dtype == np.dtype("<f4")
    assert middle.tolist() == [0.0, 0.0]


def _answers() -> list[np.ndarray]:
    return [np.arange(6, dtype=np.float32).reshape(2, 3), np.ones(4, dtype=np.float32)]


def test_the_runner_in_this_process_hands_each_answer_back_in_a_block_of_its_own(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.ml.runtime import Runner as KernelRunner

    handed: list[np.ndarray] = []

    def answered(self: object, loaded: Loaded, blob: np.ndarray, **_kwargs: object) -> list[Any]:
        handed.append(np.array(blob, copy=True))
        return _answers()

    monkeypatch.setattr(KernelRunner, "run", answered)
    loaded = SimpleNamespace(weight=SimpleNamespace(id="accurate.detector"))
    with SharedBlock.create(np.full((1, 2), 7, dtype=np.float32)) as picture:
        blocks = Runner(settings, machine()).run_shared(loaded, picture)  # type: ignore[arg-type]

    try:
        # The input crossed as the array its block holds, and every output is a block it owns.
        assert handed[0].tolist() == [[7.0, 7.0]]
        assert [block.array.tolist() for block in blocks] == [one.tolist() for one in _answers()]
        assert not any(block.released for block in blocks)
    finally:
        for block in blocks:
            block.release()


def test_the_runner_in_a_process_of_its_own_hands_back_the_blocks_it_was_answered_in(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.ml.child import ChildRunner as KernelChildRunner

    made = [SharedBlock.create(one) for one in _answers()]

    def answered(self: object, *_args: object, **_kwargs: object) -> list[SharedBlock]:
        return made

    monkeypatch.setattr(KernelChildRunner, "run_shared", answered)
    loaded = SimpleNamespace(weight=SimpleNamespace(id="accurate.detector"))
    try:
        blocks = ChildRunner(settings, machine()).run_shared(loaded, np.zeros(2))  # type: ignore[arg-type]

        assert blocks == made
    finally:
        for block in made:
            block.release()


@pytest.mark.parametrize("in_a_process_of_its_own", [True, False])
def test_a_card_lost_while_answering_in_blocks_names_the_input(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, in_a_process_of_its_own: bool
) -> None:
    """The shared-block answer says what was being worked on, as the plain one does."""
    from structlog.testing import capture_logs

    from sift.kernel.ml.child import ChildRunner as KernelChildRunner
    from sift.kernel.ml.runtime import DeviceLost
    from sift.kernel.ml.runtime import Runner as KernelRunner
    from sift.testing.logs import uncached_log

    def lost(*_args: object, **_kwargs: object) -> list[Any]:
        raise DeviceLost("an NVIDIA graphics card stopped answering")

    if in_a_process_of_its_own:
        monkeypatch.setattr(KernelChildRunner, "run_shared", lost)
        runner: Runner | ChildRunner = ChildRunner(settings, machine(cuda=True), device="nvidia")
    else:
        monkeypatch.setattr(KernelRunner, "run", lost)
        runner = Runner(settings, machine(cuda=True), device="nvidia")
    uncached_log(monkeypatch, face_runner)
    loaded = SimpleNamespace(weight=SimpleNamespace(id="accurate.recognizer"))
    token = face_runner.IN_FLIGHT.set("file asset-2")
    try:
        with capture_logs() as logs, pytest.raises(DeviceLost):
            runner.run_shared(loaded, np.zeros((2, 3), dtype=np.float32))  # type: ignore[arg-type]
    finally:
        face_runner.IN_FLIGHT.reset(token)

    [said] = [one for one in logs if one["event"] == "faces.device.lost_on"]
    assert said["weight"] == "accurate.recognizer"
    assert said["shape"] == [2, 3]
    assert said["input"] == "file asset-2"
