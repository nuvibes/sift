# SPDX-License-Identifier: AGPL-3.0-or-later
"""The picture work of a face pass runs beside the models, and answers what it answered in place.

The steps are run here, through the same codec and shared block the model process uses
(`steps.run_here`); the stand-in model's answer is a function of the exact bytes it is handed,
so a blob that changed by one bit finds different faces.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
from collections.abc import AsyncGenerator, Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sift.kernel.ml import steps
from sift.kernel.ml.shared import SharedBlock
from sift.kernel.ml.steps import Picture, Step
from sift.kernel.ml.weights import Weight
from sift.slices.faces import fitting, plain, prepare
from sift.slices.faces import quality as quality_module
from sift.slices.faces.crop import AlignmentError
from sift.slices.faces.detect import AnchorDetector
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import Box, Detection, Finding
from sift.slices.faces.pipeline import Bar, Pipeline
from sift.slices.faces.recognize import Recognizer
from sift.slices.faces.runner import Loaded
from sift.slices.faces.tests.conftest import draw_face, landmarks_for, noisy_frame
from sift.slices.faces.weights import CATALOG

pytestmark = pytest.mark.unit

LOW = Bar(min_pixels=20, min_sharpness=1.0, min_frontality=0.0)


def _seed(array: np.ndarray) -> int:
    return int.from_bytes(hashlib.blake2b(array.tobytes(), digest_size=8).digest(), "big")


def _detector_answer(blob: np.ndarray) -> list[np.ndarray]:
    """A detector's nine outputs, decided by the blob's bytes: a few faces at the middle scale."""
    rng = np.random.default_rng(_seed(blob))
    size = blob.shape[-1]
    scores, edges, marks = [], [], []
    shape = np.array([-1, -1, 1, -1, 0, 0, -0.8, 1.2, 0.8, 1.2], dtype=np.float32)
    for stride in (8, 16, 32):
        count = (size // stride) ** 2 * 2
        score = (rng.random((count, 1)) * 0.3).astype(np.float32)
        if stride == 16:
            score[rng.integers(0, count, 3), 0] = 0.9
        scores.append(score)
        edges.append(rng.uniform(2.0, 6.0, (count, 4)).astype(np.float32))
        marks.append((shape * rng.uniform(1.0, 3.0, (count, 1))).astype(np.float32))
    return [*scores, *edges, *marks]


def _recognizer_answer(blob: np.ndarray) -> list[np.ndarray]:
    return [np.stack([np.random.default_rng(_seed(one)).normal(0, 1, 8) for one in blob])]


class Model:
    """A model process stand-in for a detector: answers each blob and keeps it."""

    def __init__(self, answer: Callable[[np.ndarray], list[np.ndarray]]) -> None:
        self.answer = answer
        self.blobs: list[np.ndarray] = []
        self.handed: list[SharedBlock] = []
        self.answered: list[SharedBlock] = []

    def run(self, loaded: Loaded | None, blob: np.ndarray) -> list[np.ndarray]:
        self.blobs.append(np.array(blob, copy=True))
        return self.answer(blob)

    def run_shared(self, loaded: Loaded | None, blob: SharedBlock) -> list[SharedBlock]:
        """`run`, as the model's process answers: the input mapped from its block, the outputs
        left in blocks of their own, both kept for a test to see they were let go."""
        self.handed.append(blob)
        answer = [SharedBlock.create(one) for one in self.run(loaded, blob.array)]
        self.answered.extend(answer)
        return answer


class Pool:
    """The preparation pool's stand-in: runs each step here, through the same codec, and records
    which were asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def run(
        self, step: Step, picture: Picture, params: Mapping[str, Any], *, timeout: float = 0.0
    ) -> dict[str, Any]:
        self.asked.append(step.function)
        with _inside():
            return steps.run_here(step, picture, params)


class Beside:
    """A model process stand-in for a recognizer: runs its step here and records it, and refuses
    a bare model run, which would mean the server prepared a blob itself."""

    def __init__(self, answer: Callable[[np.ndarray], list[np.ndarray]]) -> None:
        self.answer = answer
        self.asked: list[str] = []
        self.blobs: list[np.ndarray] = []

    def run(self, loaded: Loaded | None, blob: np.ndarray) -> list[np.ndarray]:
        raise AssertionError("a model was run without its step")

    def step(
        self, step: Step, picture: Picture, params: Mapping[str, Any], *, timeout: float = 0.0
    ) -> dict[str, Any]:
        self.asked.append(step.function)

        def infer(
            weight: Weight, blob: np.ndarray, outputs: Sequence[str] | None = None
        ) -> list[np.ndarray]:
            self.blobs.append(blob.copy())
            return self.answer(blob)

        with _inside():
            return steps.run_here(step, picture, params, infer=infer)


_INSIDE: list[bool] = []


class _inside:
    def __enter__(self) -> None:
        _INSIDE.append(True)

    def __exit__(self, *_: object) -> None:
        _INSIDE.pop()


def _loaded(role: str) -> Loaded:
    names = tuple(f"out{index}" for index in range(9)) if role == "detector" else ("embedding",)
    return Loaded(
        weight=CATALOG[f"accurate.{role}"],
        session=None,
        inputs=("input",),
        outputs=names,
        device="cpu",
    )


def _frame() -> np.ndarray:
    frame = noisy_frame(640, 360, seed=5)
    draw_face(frame, x=200, y=100, size=120)
    return frame


# --- values cross the process line exactly ---------------------------------------------------------


def test_a_face_and_its_measure_come_back_exactly_as_they_went() -> None:
    detection = Detection(
        box=Box(x=3, y=4, width=50, height=61),
        score=0.8712345678901234,
        landmarks=((1.1, 2.2), (3.3, 4.4), (5.5, 6.6), (7.7, 8.8), (9.9, 0.1 + 0.2)),
        timestamp_ms=1234,
    )
    measured = quality_module.assess(
        detection.box, detection.landmarks, noisy_frame(112, 112, seed=1), containment=0.75
    )

    echoed = steps.run_here(
        Step("sift.slices.faces.tests.test_prepare", "echo"),
        None,
        {"detection": plain.plain_detection(detection), "quality": plain.plain_quality(measured)},
    )

    assert plain.detection_of(echoed["detection"]) == detection
    assert plain.quality_of(echoed["quality"]) == measured
    assert measured.failed is Finding.TOO_SMALL


def echo(picture: Any, params: Mapping[str, Any], infer: Any) -> dict[str, Any]:
    return dict(params)


def test_a_weight_crosses_to_a_step_with_every_field_its_own_type_and_value() -> None:
    """A step rebuilds the model's record from plain values: an integer arriving as a float, or
    a missing field arriving as a default, would name a different file to verify."""
    for weight in CATALOG.values():
        echoed = steps.run_here(
            Step("sift.slices.faces.tests.test_prepare", "echo"),
            None,
            {"weight": dataclasses.asdict(weight)},
        )
        rebuilt = prepare._weight(echoed)

        assert rebuilt == weight
        for field in dataclasses.fields(weight):
            assert type(getattr(rebuilt, field.name)) is type(getattr(weight, field.name))


# --- each step answers what the work in place answered ---------------------------------------------


def _fine_on_top() -> np.ndarray:
    """Faint texture in the top half and none below, so a face's rank depends on where it is:
    the detail term only saturates on a coarser picture than this."""
    frame = np.full((360, 640, 3), 128, dtype=np.uint8)
    frame[:180] += np.random.default_rng(9).integers(0, 6, (180, 640, 3), dtype=np.uint8)
    return frame


def test_finding_faces_hands_the_model_the_frame_fitted_as_before_and_scores_each_face() -> None:
    frame = _fine_on_top()
    runner = Model(_detector_answer)
    detector = AnchorDetector(runner, _loaded("detector"), preparer=Pool())  # type: ignore[arg-type]

    found = detector.find(frame, timestamp_ms=40, lift=(2.0, 2.0), bar=(100, 1.0, 0.0))

    canvas, scale = fitting.letterbox(frame, 640)
    blob = ((canvas.astype(np.float32) - 127.5) / 128.0).transpose(2, 0, 1)[None]
    assert runner.blobs[0].tobytes() == blob.tobytes()
    faces = fitting.read(
        "accurate", _detector_answer(blob), (), scale=scale, threshold=0.5, timestamp_ms=40
    )
    assert faces and [face for face, _ in found] == faces
    assert len({score for _, score in found if score is not None}) > 1
    for face, score in found:
        if quality_module.own_long_side(face.box, (2.0, 2.0)) < 100:
            assert score is None
        else:
            aligned = fitting.align(frame, face.landmarks)
            assert score == prepare.measure(face, aligned, (100, 1.0, 0.0)).score


def test_the_closer_look_answers_the_square_and_measure_the_work_in_place_gives() -> None:
    frame = _frame()
    pool = Pool()
    detector = AnchorDetector(Model(_detector_answer), _loaded("detector"), preparer=pool)  # type: ignore[arg-type]
    face = Detection(
        box=Box(x=200, y=100, width=120, height=120),
        score=0.9,
        landmarks=landmarks_for(Box(x=200, y=100, width=120, height=120)),
        timestamp_ms=0,
    )

    sharpened, aligned, measured = detector.look_closer(frame, face, LOW.values)

    assert pool.asked == ["fit_closer", "read_closer"]
    in_place = prepare.looked_closer(frame, face, LOW.values, detector.refine)
    assert sharpened == in_place[0]
    assert aligned.chip.dtype == np.uint8
    assert aligned.chip.tobytes() == in_place[1].chip.tobytes()
    assert aligned.containment == in_place[1].containment
    assert measured == in_place[2]


def test_a_face_whose_landmarks_cannot_be_aligned_is_refused_as_it_always_was() -> None:
    detector = AnchorDetector(Model(_detector_answer), _loaded("detector"), preparer=Pool())  # type: ignore[arg-type]
    flat = Detection(
        box=Box(x=10, y=10, width=10, height=10),
        score=0.9,
        landmarks=((15.0, 15.0),) * 5,
        timestamp_ms=0,
    )

    with pytest.raises(AlignmentError, match="same place"):
        detector.look_closer(_frame(), flat, LOW.values)


@pytest.fixture
def placed(monkeypatch: pytest.MonkeyPatch) -> list[SharedBlock]:
    """Every frame a detector places in a shared block."""
    made: list[SharedBlock] = []
    place = steps.place

    @contextlib.contextmanager
    def placing(array: np.ndarray) -> Iterator[SharedBlock]:
        with place(array) as block:
            made.append(block)
            yield block

    monkeypatch.setattr(steps, "place", placing)
    return made


class _Refused(Model):
    def run(self, loaded: Loaded | None, blob: np.ndarray) -> list[np.ndarray]:
        raise RuntimeError("the model stopped")


def test_each_frame_is_placed_once_and_every_block_is_let_go_on_every_path(
    placed: list[SharedBlock],
) -> None:
    model = Model(_detector_answer)
    detector = AnchorDetector(model, _loaded("detector"), preparer=Pool())  # type: ignore[arg-type]
    found = detector.find(_fine_on_top(), lift=(2.0, 2.0), bar=LOW.values)
    assert found and len(placed) == 1
    detector.look_closer(_frame(), found[0][0], LOW.values)
    assert len(placed) == 2
    flat = Detection(
        box=Box(x=10, y=10, width=10, height=10),
        score=0.9,
        landmarks=((15.0, 15.0),) * 5,
        timestamp_ms=0,
    )
    with pytest.raises(AlignmentError):
        detector.look_closer(_frame(), flat, LOW.values)
    refused = _Refused(_detector_answer)
    with pytest.raises(RuntimeError, match="stopped"):
        AnchorDetector(refused, _loaded("detector"), preparer=Pool()).find(_frame())  # type: ignore[arg-type]

    blocks = [*placed, *model.handed, *model.answered, *refused.handed]
    assert len(model.handed) == 2 and len(placed) == 4 and refused.handed
    assert all(block.released for block in blocks)


def test_describing_hands_the_model_the_squares_arranged_as_before() -> None:
    chips = [noisy_frame(112, 112, seed=seed) for seed in (1, 2)]
    runner = Beside(_recognizer_answer)

    described = Recognizer(runner, _loaded("recognizer")).embed_many(chips)  # type: ignore[arg-type]

    blob = (np.stack([chip.astype(np.float32) for chip in chips]) - 127.5) / 127.5
    assert runner.blobs[0].tobytes() == np.ascontiguousarray(blob.transpose(0, 3, 1, 2)).tobytes()
    raw = _recognizer_answer(runner.blobs[0])[0]
    assert [one.vector for one in described] == [
        tuple((row / float(np.linalg.norm(row))).tolist()) for row in raw
    ]
    assert [one.strength for one in described] == [float(np.linalg.norm(row)) for row in raw]


# --- the pass prepares nothing in the server -------------------------------------------------------


class _Stills:
    """Hands the pass frames already decoded, as the reader does."""

    async def stream(self, path: Path, **_: object) -> AsyncGenerator[Frame]:
        for at in (0, 500, 1000):
            yield Frame(pixels=_frame(), timestamp_ms=at)

    async def windows(self, path: Path, **asked: Any) -> list[None]:
        return [None] * len(asked["wanted"])


@pytest.fixture
def only_inside_a_step(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Every piece of picture work refuses to run outside a step, and says where it was asked."""
    outside: list[str] = []
    for module, name in (
        (fitting, "fit"),
        (fitting, "letterbox"),
        (fitting, "read"),
        (fitting, "add_border"),
        (fitting, "align"),
        (fitting, "warp"),
        (quality_module, "assess"),
        (quality_module, "sharpness"),
    ):
        real = getattr(module, name)

        def guarded(*args: Any, _real: Any = real, _name: str = name, **kwargs: Any) -> Any:
            if not _INSIDE:
                outside.append(_name)
            return _real(*args, **kwargs)

        monkeypatch.setattr(module, name, guarded)
    yield outside


async def test_a_pass_over_a_file_asks_the_steps_and_prepares_nothing_itself(
    only_inside_a_step: list[str],
) -> None:
    pool = Pool()
    recognizer_runner = Beside(_recognizer_answer)
    pipeline = Pipeline(
        _Stills(),  # type: ignore[arg-type]
        AnchorDetector(Model(_detector_answer), _loaded("detector"), preparer=pool),  # type: ignore[arg-type]
        Recognizer(recognizer_runner, _loaded("recognizer")),  # type: ignore[arg-type]
        bar=LOW,
    )

    outcome = await pipeline.run(
        Path("clip.mp4"), media_type="video", width=640, height=360, duration_ms=1500
    )

    assert outcome.appearances
    assert only_inside_a_step == []
    assert pool.asked.count("fit_frame") == pool.asked.count("read_frame") == 3
    assert "fit_closer" in pool.asked and "read_closer" in pool.asked
    assert recognizer_runner.asked and set(recognizer_runner.asked) == {"describe"}
