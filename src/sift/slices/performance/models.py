# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pydantic import Field

from sift.kernel import sizes
from sift.kernel.wire import Wire
from sift.slices.performance.measure_encoder import CardCurve
from sift.slices.performance.measure_models import ModelCurve


class LevelView(Wire):
    """One run at one many-at-once level."""

    at_once: int
    seconds: float
    finished: int
    per_second: float
    responsive: bool


class StorageLevelView(Wire):
    """One run against one storage: this many files read at the same time, and what came back."""

    at_once: int
    seconds: float
    megabytes: float
    megabytes_per_second: float


class DecodeView(Wire):
    """How fast this machine decodes and seeks, measured with the test clip at 720p."""

    frames_per_second: float
    seek_seconds: float


class StorageCurveView(Wire):
    """One storage as more files were read at the same time; `best_at_once` None where nothing was."""

    storage: str
    label: str
    folders: str = ""
    folder_count: int = 0
    remote: bool
    levels: list[StorageLevelView] = Field(default=[])
    failed: str | None = None
    best_at_once: int | None = None
    reads_at_once: int | None = None
    ceiling_mb_per_second: float | None = None
    small_files_per_second: float | None = None
    small_mb_per_second: float | None = None
    listed_per_second: float | None = None
    achieved_mb_per_second: float | None = None
    achieved_percent: int | None = None
    read_megabytes: float | None = None


class MeasurementView(Wire):
    cores: int
    levels: list[LevelView] = Field(default=[])
    failed: str | None = None
    storages: list[StorageCurveView] = Field(default=[])
    decode: DecodeView | None = None


class CardLevelView(Wire):
    """Previews built on the GPU at one width, with the command previews use."""

    at_once: int
    seconds: float
    finished: int
    per_second: float
    responsive: bool
    busy: bool = False
    card_megabytes: int | None = None


class CardView(Wire):
    encoder: str
    decodes_on_card: bool
    levels: list[CardLevelView] = Field(default=[])
    failed: str | None = None
    best_at_once: int | None = None


def card_view(curve: CardCurve | None) -> CardView | None:
    if curve is None:
        return None
    best = curve.best
    return CardView(
        encoder=curve.encoder,
        decodes_on_card=curve.decodes_on_card,
        failed=curve.failed,
        best_at_once=None if best is None else best.at_once,
        levels=[
            CardLevelView(
                at_once=one.at_once,
                seconds=round(one.seconds, 2),
                finished=one.finished,
                per_second=round(one.throughput, 3),
                responsive=one.responsive,
                busy=one.busy,
                card_megabytes=sizes.megabytes(one.card_memory_bytes),
            )
            for one in curve.levels
        ],
    )


class ModelLevelView(Wire):
    at_once: int
    files_per_second: float
    failed: int = 0
    busy: bool = False
    megabytes: int | None = None
    card_megabytes: int | None = None


class ModelView(Wire):
    name: str
    device: str
    levels: list[ModelLevelView] = Field(default=[])
    failed: str | None = None
    best_at_once: int | None = None
    seconds_per_file: float | None = None
    megabytes: int | None = None
    card_megabytes: int | None = None


def model_views(curves: tuple[ModelCurve, ...]) -> list[ModelView]:
    views = []
    for curve in curves:
        best, each = curve.best, curve.seconds_per_file
        views.append(
            ModelView(
                name=curve.name,
                device=curve.device,
                failed=curve.failed,
                best_at_once=None if best is None else best.at_once,
                seconds_per_file=None if each is None else round(each, 2),
                megabytes=sizes.megabytes(curve.memory_bytes),
                card_megabytes=sizes.megabytes(curve.card_memory_bytes),
                levels=[
                    ModelLevelView(
                        at_once=one.at_once,
                        files_per_second=round(one.files_per_second, 3),
                        failed=one.failed,
                        busy=one.busy,
                        megabytes=sizes.megabytes(one.memory_bytes),
                        card_megabytes=sizes.megabytes(one.card_memory_bytes),
                    )
                    for one in curve.levels
                ],
            )
        )
    return views


class RecommendationView(Wire):
    """One setting, and what the measurement says it should be, which Automatic uses by itself."""

    key: str
    label: str
    current: int
    suggested: int
    reason: str
    differs: bool
    sure: bool = True


class SelfTestView(Wire):
    running: bool
    measurement: MeasurementView | None = None
    progress: MeasurementView | None = None
    recommendations: list[RecommendationView] = Field(default=[])
    finished: bool
    rounds: int = 0
    step: str | None = None
    seconds_left: int | None = None
    job_id: str | None = None
    whole_seconds: int = 0
    whole_timed: bool = False
    measured: bool = False
    share_reads_now: int = 0
    notes: list[str] = Field(default=[])
    warnings: list[str] = Field(default=[])
    card: CardView | None = None
    models: list[ModelView] = Field(default=[])
    held_while_measuring: int = 0
    full_while_measuring: int = 0
    stands_from: int | None = None
    whole_to_come: bool = False
    whole_due: bool = False


class GpuCard(Wire):
    """One graphics adapter. Every field independently absent: an older driver reports less."""

    name: str | None = None
    vram_bytes: int | None = None
    can_compute: bool = False


class HardwareView(Wire):
    """The machine, as the startup probe found it.

    Admin-only because it names the processor and the graphics card, which `/health` does not.
    """

    cpu_count: int
    cpu_model: str | None
    total_ram_bytes: int | None
    installed_ram_bytes: int | None = None
    worker_concurrency: int
    gpu_name: str | None
    gpu_driver: str | None
    gpu_vram_bytes: int | None = None
    gpu_cards: list[GpuCard] = Field(default=[])
    cuda: bool
    rocm: bool
    transcode_encoders: list[str]
    warnings: list[str]


class AcceleratorView(Wire):
    """Whether the graphics card can be used, and what it would take.

    ONE SHAPE FOR FOUR STATES, because the screen has to tell them apart and they are easy to
    confuse: no card in the machine at all; a card and no runtime; a runtime downloading; a runtime
    installed. The fourth splits again into working and not, and that last distinction is the one
    that cannot be guessed: a runtime lists every provider it was compiled with, whether or not
    the hardware behind it can be reached.
    """

    card: str | None
    installed: bool
    already_capable: bool
    device_checking: bool = False
    supported: bool
    download_bytes: int
    peak_bytes: int = 0
    version: str
    job_id: str | None


class ModelPieceView(Wire):
    """One feature's part of the press that downloads every model."""

    key: str
    feature: str
    purpose: str
    download_bytes: int
    installed: bool
    note: str
    runs_on: str


class GpuPieceView(Wire):
    """The GPU support the press would take, where a card needs it."""

    card: str
    download_bytes: int
    available: bool


class ModelsOfferView(Wire):
    """The press that downloads every model, as Browse suggests it and Settings keeps it."""

    suggested: bool
    pieces: list[ModelPieceView]
    gpu: GpuPieceView | None
    device_checking: bool = False
    missing_bytes: int
    job_id: str | None
    running: bool
    fell_back: list[str]


class AcceleratorTestView(Wire):
    """What happened when the card was actually asked to run a model."""

    works: bool
    problem: str | None


class RestartView(Wire):
    """That a restart has been arranged. Not that it has happened. See the route."""

    restarting: bool


class RunReportView(Wire):
    """One run as the block of plain text a person copies and passes on."""

    text: str
    hidden_left_out: bool = Field(
        description="Whether Hidden is locked and the text leaves out what the reader may have "
        "hidden, for the screen to say: the text is passed on, so it does not."
    )


class BenchmarkChangeView(Wire):
    """One setting the automatic benchmark set: its key, its name on the screen, and both values.
    0 is automatic, as everywhere on the Performance screen."""

    key: str
    label: str
    before: int
    after: int


class FirstBenchmarkView(Wire):
    """The benchmark Sift runs by itself, as the toasts read it.

    `state` is `none` until one was queued in this process; `job_id` is what a window compares, so
    one run is said once; `said` is Activity's note for the same moment. `measured` lets a window
    stop asking: it's true once nothing more is run by itself."""

    state: str
    job_id: str | None = None
    said: str | None = None
    changes: list[BenchmarkChangeView] = Field(default=[])
    measured: bool
    held: str | None = None
