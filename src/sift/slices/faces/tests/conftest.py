# SPDX-License-Identifier: AGPL-3.0-or-later
"""Standing in for the models, so the feature can be tested without any.

The stand-ins count what they were asked to do, since several guarantees are about work not
happening; faces are grey squares with darker marks at known places.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import sift.slices.suggestions.schema  # a test answers a file's folder
import sift.slices.workbench.schema  # noqa: F401  (a scan records a ledger event; the table must exist)
from sift.kernel.access import Repository, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.content.identity_models import Ingested
from sift.kernel.content.library import LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.hardware import HardwareReport
from sift.kernel.ids import new_id
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.ml import child as ml_child
from sift.kernel.ml import runtime, session
from sift.kernel.ml.runtime import DEFAULT_DEVICE
from sift.kernel.sorting import sort_key
from sift.slices.faces import pipeline, prepare, service_weights, weights
from sift.slices.faces import runner as faces_runner
from sift.slices.faces import settings as face_settings
from sift.slices.faces.crop import CHIP_SIZE, Aligned
from sift.slices.faces.models import Box, Description, Detection, Quality, Vector
from sift.slices.faces.recognize import recognisability
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_decisions import RunAnswered
from sift.slices.faces.store import Store

#: How many numbers a stand-in recognizer produces: eight, so a test can read one.
DIMENSION = 8


# --- pictures ------------------------------------------------------------------------------------


def draw_face(frame: np.ndarray, *, x: int, y: int, size: int, shade: int = 200) -> Box:
    """Put a recognizable arrangement into a frame and say where it went."""
    frame[y : y + size, x : x + size] = shade
    eye = max(2, size // 8)
    frame[y + size // 3 : y + size // 3 + eye, x + size // 4 : x + size // 4 + eye] = 20
    frame[y + size // 3 : y + size // 3 + eye, x + 5 * size // 8 : x + 5 * size // 8 + eye] = 20
    frame[y + size // 2 : y + size // 2 + eye, x + size // 2 - eye // 2 : x + size // 2 + eye] = 60
    frame[y + 3 * size // 4 : y + 3 * size // 4 + eye, x + size // 3 : x + 2 * size // 3] = 40
    return Box(x=x, y=y, width=size, height=size)


def landmarks_for(box: Box) -> tuple[tuple[float, float], ...]:
    """The five points, arranged as a front-on face inside a box."""
    return (
        (box.x + box.width * 0.3, box.y + box.height * 0.38),
        (box.x + box.width * 0.7, box.y + box.height * 0.38),
        (box.x + box.width * 0.5, box.y + box.height * 0.55),
        (box.x + box.width * 0.35, box.y + box.height * 0.75),
        (box.x + box.width * 0.65, box.y + box.height * 0.75),
    )


def turned_away(box: Box) -> tuple[tuple[float, float], ...]:
    """The same five points with the nose swung out to a full profile: `frontality` 0.0."""
    points = list(landmarks_for(box))
    drop = box.height * (0.75 - 0.38)
    nose_x, nose_y = points[2]
    points[2] = (nose_x + 0.5 * drop, nose_y)
    return tuple(points)


def noisy_frame(width: int, height: int, seed: int = 0) -> np.ndarray:
    """A frame with texture in it, so a sharpness measurement is not zero everywhere."""
    rng = np.random.default_rng(seed)
    return rng.integers(40, 210, (height, width, 3), dtype=np.uint8)


# --- the stand-ins -------------------------------------------------------------------------------


@dataclass
class FakeDetector:
    """Reports whatever the test placed, counting `detect` and `refine` apart."""

    placed: dict[int, list[tuple[Box, float]]] = field(default_factory=dict)
    detect_calls: int = 0
    refine_calls: int = 0

    def detect(
        self,
        frame: np.ndarray,
        *,
        timestamp_ms: int = 0,
        threshold: float = 0.5,
        retry: bool = True,
    ) -> list[Detection]:
        self.detect_calls += 1
        points = turned_away if self.coarse_first_look else landmarks_for
        return [
            Detection(
                box=box,
                score=score,
                landmarks=points(box),
                timestamp_ms=timestamp_ms,
            )
            for box, score in self.placed.get(timestamp_ms, [])
        ]

    #: The closer look hands back wrong landmarks, which `frontality` reads as zero.
    ruin_refine: bool = False

    #: The first look's landmarks are wrong and the closer one corrects them, the ordinary case.
    coarse_first_look: bool = False

    def find(
        self,
        frame: np.ndarray,
        *,
        timestamp_ms: int = 0,
        threshold: float = 0.5,
        retry: bool = True,
        lift: tuple[float, float] = (1.0, 1.0),
        bar: tuple[int, float, float] | None = None,
    ) -> list[tuple[Detection, float | None]]:
        """`detect`, scored by the same arithmetic the real step runs (`prepare.ranked`)."""
        found = self.detect(frame, timestamp_ms=timestamp_ms, threshold=threshold, retry=retry)
        scores = [None] * len(found) if bar is None else prepare.ranked(frame, found, lift, bar)
        return list(zip(found, scores, strict=True))

    def look_closer(
        self, picture: np.ndarray, detection: Detection, bar: tuple[int, float, float]
    ) -> tuple[Detection, Aligned, Quality]:
        """`refine`, then aligned and measured by the real step's arithmetic."""
        return prepare.looked_closer(picture, detection, bar, self.refine)

    def refine(self, frame: np.ndarray, detection: Detection, *, margin: float = 0.8) -> Detection:
        self.refine_calls += 1
        if self.ruin_refine:
            askew = ((10.0, 10.0), (50.0, 10.0), (50.0, 10.0), (20.0, 40.0), (40.0, 40.0))
            return replace(detection, landmarks=askew)
        if self.coarse_first_look:
            return replace(detection, landmarks=landmarks_for(detection.box))
        return detection


@dataclass
class FakeRecognizer:
    """Turns a face into numbers by a rule the test sets, counting every call."""

    rule: Any = None
    calls: int = 0
    batches: int = 0
    many_calls: int = 0
    """How many times a whole file's faces were described in one ask, where `calls` is how many
    faces were described at all. The two part company on purpose: one is about the shape of the
    call and the other about the work."""
    revision: str = "test-recognizer"
    dimension: int = DIMENSION
    strength_rule: Any = None
    """How firmly this fake answers, as a function of the picture. `None` answers the same every
    time, and that answer is above any ramp, so a test that is not about strength is not quietly
    affected by it."""
    ramp: tuple[float, float] | None = None
    """Left uncalibrated by default, which is a real state a real family can be in: no entry, no
    term, scores exactly as before. A test that is about the ramp sets one."""

    def embed_many(self, chips: Any) -> list[Description]:
        """A file's faces in one run: `many_calls` counts runs, `calls` counts faces."""
        self.many_calls += 1
        return [self._describe(chip) for chip in chips]

    def embed(self, chip: np.ndarray) -> Description:
        return self._describe(chip)

    async def describe(self, chips: Any) -> list[Description]:
        """On a card: the file's faces in one ask, as the real one gives a file alone."""
        return self.embed_many(chips) if len(chips) > 1 else [self._describe(c) for c in chips]

    def _describe(self, chip: np.ndarray) -> Description:
        self.calls += 1
        strength = 1.0 if self.strength_rule is None else float(self.strength_rule(chip))
        if self.rule is not None:
            return Description(vector=unit(self.rule(chip)), strength=strength)
        # Without a rule, by average brightness, so two crops of one drawn face agree.
        shade = float(chip.mean()) / 255.0
        return Description(
            vector=unit([shade, 1 - shade, *([0.0] * (DIMENSION - 2))]), strength=strength
        )

    def recognisability(self, strength: float) -> float:
        # The real rule, not a second one written here. See `recognize.recognisability`.
        return recognisability(strength, self.ramp)


def unit(values: list[float] | tuple[float, ...]) -> Vector:
    array = np.asarray(values, dtype=np.float32)
    length = float(np.linalg.norm(array))
    return tuple((array / length).tolist()) if length else tuple(array.tolist())


def person_vector(index: int, variant: int = 0) -> Vector:
    """A description close to itself and nearly at right angles to every other index."""
    values = [0.0] * DIMENSION
    values[index % DIMENSION] = 1.0
    values[(index + 1) % DIMENSION] = 0.12 * variant
    return unit(values)


def one_look(index: int) -> Vector:
    """One of several pictures of the same person: alike enough to be her, never a near copy."""
    values = [0.0] * DIMENSION
    values[0] = 1.0
    values[1 + index % (DIMENSION - 1)] = 0.6
    return unit(values)


class Looks:
    """A recognizer rule describing each picture as the next of `one_look`, in the order read."""

    def __init__(self) -> None:
        self.read = 0

    def __call__(self, _chip: np.ndarray) -> list[float]:
        self.read += 1
        return list(one_look(self.read))


@dataclass
class FakePreferences:
    """The settings, in memory, starting at what a fresh install would have."""

    values: dict[str, Any] = field(default_factory=dict)

    async def get_app(self, key: str) -> Any:
        if key in self.values:
            return self.values[key]
        from sift.kernel.settings_registry import get_registered

        declared = get_registered(key)
        if declared is None:
            raise KeyError(key)
        return declared.default

    def set(self, key: str, value: Any) -> None:
        self.values[key] = value


class RecordingReindexer:
    """The search-index seam, writing down what it was told, `touched` and `touched_many` apart."""

    def __init__(self) -> None:
        self.touched_ids: list[str] = []
        self.bulk_calls: list[tuple[str, ...]] = []

    async def touched(self, asset_id: str) -> None:
        self.touched_ids.append(asset_id)

    async def touched_many(self, asset_ids: Sequence[str]) -> None:

        await self.index_now(asset_ids)

    async def index_now(self, asset_ids: Sequence[str]) -> None:
        self.bulk_calls.append(tuple(asset_ids))
        self.touched_ids.extend(asset_ids)

    async def queue_many(self, asset_ids: Sequence[str]) -> None:  # pragma: no cover (no rename)
        await self.touched_many(asset_ids)

    async def renamed(self) -> None:  # pragma: no cover (nothing here renames a person)
        raise AssertionError("the face feature never renames anybody")


# --- fixtures ------------------------------------------------------------------------------------


@pytest.fixture
def reindexer() -> RecordingReindexer:
    return RecordingReindexer()


@pytest.fixture
def preferences() -> FakePreferences:
    """Switched on; tests about the switch turn it off themselves."""
    return FakePreferences({face_settings.ENABLED_KEY: True})


@pytest.fixture
def detector() -> FakeDetector:
    return FakeDetector()


@pytest.fixture
def recognizer() -> FakeRecognizer:
    return FakeRecognizer()


@pytest.fixture
def hardware() -> HardwareReport:
    return HardwareReport(
        cpu_count=4,
        total_ram_bytes=8 << 30,
        worker_concurrency=3,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )


@pytest.fixture
async def store(temp_db: Database, settings: Settings) -> Store:
    await temp_db.initialize_schema()
    return Store(temp_db, data_dir=settings.data_dir)


@pytest.fixture
async def service(
    store: Store,
    content_store: ContentStore,
    access: Repository,
    preferences: FakePreferences,
    settings: Settings,
    hardware: HardwareReport,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    reindexer: RecordingReindexer,
    monkeypatch: pytest.MonkeyPatch,
) -> FaceService:
    """The real service, with the two models stood in for."""
    # The accurate family's recognizer is the fake, so stored and configured stamps agree.
    real_pairing = weights.pairing
    accurate_detector, accurate_recognizer = real_pairing("accurate")
    as_the_fake = (
        accurate_detector,
        replace(accurate_recognizer, revision=recognizer.revision, dimension=recognizer.dimension),
    )
    monkeypatch.setattr(
        weights,
        "pairing",
        lambda family: as_the_fake if family == "accurate" else real_pairing(family),
    )
    built = FaceService(
        store=store,
        content=content_store,
        repository=access,
        preferences=preferences,
        settings=settings,
        hardware=hardware,
        reindexer=reindexer,
    )
    # Put in place directly: there is no model file to find.
    built._detector = detector  # type: ignore[assignment]
    built._recognizer = recognizer  # type: ignore[assignment]
    built._loaded_family = "accurate"
    built._loaded_device = DEFAULT_DEVICE
    return built


@pytest.fixture
async def person(temp_db: Database) -> str:
    """One person who already exists. This feature never creates one."""
    return await make_person(temp_db, "Ada Lovelace")


async def make_person(database: Database, name: str) -> str:
    from sift.kernel.ids import new_id

    person_id = new_id()
    await database.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
        (person_id, name),
    )
    return person_id


@pytest.fixture
def chip() -> np.ndarray:
    """One aligned square, with structure in it so a sharpness measurement is not zero."""
    frame = noisy_frame(CHIP_SIZE, CHIP_SIZE, seed=3)
    draw_face(frame, x=8, y=8, size=CHIP_SIZE - 16)
    return frame


@pytest.fixture
def face_root(settings: Settings) -> Iterator[Path]:
    yield settings.data_dir / "faces"


@pytest.fixture(autouse=True)
def models_in_this_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """The runtime in this process, where these tests' stubs reach it."""
    monkeypatch.setattr(service_weights, "ChildRunner", faces_runner.Runner)
    monkeypatch.setattr(runtime, "loader", session)
    monkeypatch.setattr(ml_child, "DEVICES", ml_child.DeviceQuestion(session.providers))


#: `Pipeline.run` as the module defines it, read once when this folder's tests are collected.
_PIPELINE_RUN = pipeline.Pipeline.run


@pytest.fixture(autouse=True)
def restore_pipeline() -> Iterator[None]:
    """`install_reader` replaces `Pipeline.run` on the class for the whole process; every test
    starts and ends with the module's own, so scripted frames never reach the next test."""
    pipeline.Pipeline.run = _PIPELINE_RUN  # type: ignore[method-assign]
    yield
    pipeline.Pipeline.run = _PIPELINE_RUN  # type: ignore[method-assign]


#: The ingress corpus the kernel's tests keep: real small files a scan would accept.
CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


@pytest.fixture
async def library(library_store: LibraryStore, tmp_path: Path) -> Root:
    directory = tmp_path / "library"
    directory.mkdir()
    return await library_store.create_root(name="Clips", abs_path=directory)


@pytest.fixture
async def clip(content_store: ContentStore, library: Root, settings: Settings) -> Ingested:
    target = Path(str(library.abs_path)) / "clip.mp4"
    target.write_bytes((CORPUS / "accepted.mp4").read_bytes())
    checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
    return await content_store.ingest(checked, root_id=library.id, rel_path="clip.mp4")


@pytest.fixture
async def other_clip(content_store: ContentStore, library: Root, settings: Settings) -> Ingested:
    """A second, different file. What it takes to ask a question about a BATCH of them."""
    target = Path(str(library.abs_path)) / "other.webm"
    target.write_bytes((CORPUS / "accepted.webm").read_bytes())
    checked = verify_ingress(target, origin=Origin.SCAN, settings=settings)
    return await content_store.ingest(checked, root_id=library.id, rel_path="other.webm")


async def many_files(database: Database, library: Root, count: int) -> list[str]:
    """`count` file rows in the library's top folder, for a test about a press's or a pass's size:
    rows only, nothing on disk."""
    folder = await database.fetch_one(
        "SELECT id FROM folders WHERE root_id = ? AND rel_path = ''", (library.id,)
    )
    assert folder is not None
    assets = [new_id() for _ in range(count)]
    async with database.write() as connection:
        for at, asset_id in enumerate(assets):
            name = f"clip-{at}.mp4"
            await connection.execute(
                "INSERT INTO assets (id, identity, identity_version, media_type, width, height,"
                " duration_ms, size_bytes, original_filename, filename_sort, added_at)"
                " VALUES (?, ?, 1, 'video', 640, 360, 1000, 10, ?, ?, 0)",
                (asset_id, f"digest-{asset_id}", name, sort_key(name)),
            )
            await connection.execute(
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                " filename, first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), asset_id, library.id, folder["id"], name, name),
            )
    return assets


async def reject_named(
    service: FaceService, viewer: Viewer, person_id: str, *, only: Sequence[str] | None = None
) -> RunAnswered:
    """No over a person's named faces, read and refused as the route does it in a request."""
    standing = await service.standing_to_refuse(viewer, person_id, named=True, only=only)
    return await service.refuse_standing(viewer, person_id, standing)


async def reject_look_alikes(
    service: FaceService, viewer: Viewer, person_id: str, *, only: Sequence[str] | None = None
) -> RunAnswered:
    """No over a person's proposals, read and refused as the route does it in a request."""
    standing = await service.standing_to_refuse(viewer, person_id, named=False, only=only)
    return await service.refuse_standing(viewer, person_id, standing)
